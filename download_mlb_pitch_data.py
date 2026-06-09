#!/usr/bin/env python3
"""
Download pitch-by-pitch MLB Statcast data for a user-specified date range.

Default source: Baseball Savant Statcast search CSV endpoint.
Default output: mlb_pitch_data.csv

Usage:
    python download_mlb_pitch_data.py --start-date 2026-04-01 --end-date 2026-04-07

Optional examples:
    python download_mlb_pitch_data.py --start-date 2025-03-27 --end-date 2025-09-28
    python download_mlb_pitch_data.py --start-date 2025-10-01 --end-date 2025-11-01 --game-types F,D,L,W
    python download_mlb_pitch_data.py --start-date 2026-04-01 --end-date 2026-04-30 --chunk-days 3
    python download_mlb_pitch_data.py --start-date 2026-04-01 --end-date 2026-04-30 --continue-on-error

Notes:
  - Requires internet access.
  - Pulls one row per pitch from Baseball Savant's Statcast search endpoint.
  - Regular-season games are downloaded by default. Use --game-types to change that.
  - Statcast data is generally available from 2008 onward and is more complete from 2015 onward.
  - Requests are split into small date chunks to reduce endpoint timeouts.
  - Temporary chunk files are merged into one CSV without holding the full result in memory.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Sequence, Tuple

DEFAULT_OUTPUT = Path("mlb_pitch_data.csv")
DEFAULT_CHUNK_DAYS = 7
BASE_URL = "https://baseballsavant.mlb.com/statcast_search/csv"
USER_AGENT = "Mozilla/5.0 (compatible; mlb-pitch-data-csv-generator/1.0)"
VALID_GAME_TYPES = frozenset({"R", "S", "F", "D", "L", "W"})

BASE_PARAMS = {
    "all": "true",
    "type": "details",
    "player_type": "pitcher",
}

METADATA_COLUMNS = [
    "source_start_date",
    "source_end_date",
    "fetched_at_utc",
]

PREFERRED_COLUMNS = METADATA_COLUMNS + [
    "game_date",
    "game_pk",
    "game_type",
    "home_team",
    "away_team",
    "inning",
    "inning_topbot",
    "at_bat_number",
    "pitch_number",
    "pitcher",
    "player_name",
    "batter",
    "stand",
    "p_throws",
    "pitch_type",
    "pitch_name",
    "description",
    "events",
    "balls",
    "strikes",
    "outs_when_up",
    "release_speed",
    "release_spin_rate",
    "release_extension",
    "release_pos_x",
    "release_pos_y",
    "release_pos_z",
    "pfx_x",
    "pfx_z",
    "plate_x",
    "plate_z",
    "zone",
    "launch_speed",
    "launch_angle",
    "hit_distance_sc",
    "bb_type",
    "estimated_ba_using_speedangle",
    "estimated_woba_using_speedangle",
    "woba_value",
    "delta_run_exp",
    "bat_score",
    "fld_score",
    "post_bat_score",
    "post_fld_score",
    "sv_id",
]


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {value!r}") from exc


def parse_game_types(value: str) -> Sequence[str]:
    game_types = [item.strip().upper() for item in value.split(",") if item.strip()]
    invalid = sorted(set(game_types) - VALID_GAME_TYPES)
    if not game_types:
        raise argparse.ArgumentTypeError("at least one game type is required")
    if invalid:
        raise argparse.ArgumentTypeError(
            f"unsupported game type(s): {', '.join(invalid)}; "
            f"choose from {', '.join(sorted(VALID_GAME_TYPES))}"
        )
    return game_types


def validate_date_range(start_date: date, end_date: date) -> None:
    if start_date < date(2008, 1, 1):
        raise ValueError("Statcast pitch data is not available before 2008")
    if end_date < start_date:
        raise ValueError("end-date must be greater than or equal to start-date")


def date_chunks(start_date: date, end_date: date, chunk_days: int) -> Iterator[Tuple[date, date]]:
    if chunk_days < 1:
        raise ValueError("chunk-days must be at least 1")

    chunk_start = start_date
    while chunk_start <= end_date:
        chunk_end = min(chunk_start + timedelta(days=chunk_days - 1), end_date)
        yield chunk_start, chunk_end
        chunk_start = chunk_end + timedelta(days=1)


def build_url(start_date: date, end_date: date, game_types: Sequence[str]) -> str:
    params = dict(BASE_PARAMS)
    params["game_date_gt"] = start_date.isoformat()
    params["game_date_lt"] = end_date.isoformat()
    params["hfGT"] = "".join(f"{game_type}|" for game_type in game_types)
    return BASE_URL + "?" + urllib.parse.urlencode(params)


def fetch_csv(url: str, retries: int = 3, timeout: int = 120) -> str:
    """Fetch a Statcast CSV with a small retry loop for transient failures."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/csv,text/plain,*/*",
                "Referer": "https://baseballsavant.mlb.com/statcast_search",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                text = response.read().decode(charset, errors="replace")
                content_type = response.headers.get_content_type()
                if content_type == "text/html" or text.lstrip().lower().startswith("<!doctype html"):
                    raise ValueError("Baseball Savant returned HTML instead of CSV")
                return text
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            UnicodeError,
            ValueError,
        ) as exc:
            last_error = exc
            if attempt < retries:
                sleep_for = 1.5 * attempt
                print(
                    f"Request failed on attempt {attempt}/{retries}; "
                    f"retrying in {sleep_for:.1f}s: {exc}",
                    file=sys.stderr,
                )
                time.sleep(sleep_for)
            else:
                break

    assert last_error is not None
    raise last_error


def clean_fieldnames(fieldnames: Iterable[str | None]) -> List[str]:
    return [field.strip() for field in fieldnames if field and field.strip()]


def write_chunk(
    csv_text: str,
    output: Path,
    start_date: date,
    end_date: date,
) -> Tuple[int, List[str]]:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if reader.fieldnames is None:
        return 0, []

    source_columns = clean_fieldnames(reader.fieldnames)
    columns = METADATA_COLUMNS + [column for column in source_columns if column not in METADATA_COLUMNS]
    fetched_at_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row_count = 0

    with output.open("w", newline="", encoding="utf-8") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for raw_row in reader:
            row = {
                key.strip(): value
                for key, value in raw_row.items()
                if key is not None and key.strip()
            }
            if not any(value not in (None, "") for value in row.values()):
                continue
            row["source_start_date"] = start_date.isoformat()
            row["source_end_date"] = end_date.isoformat()
            row["fetched_at_utc"] = fetched_at_utc
            writer.writerow(row)
            row_count += 1

    return row_count, columns


def preferred_columns(all_columns: Iterable[str]) -> List[str]:
    columns = set(all_columns)
    ordered = [column for column in PREFERRED_COLUMNS if column in columns]
    ordered += sorted(columns - set(ordered))
    return ordered


def merge_chunks(chunk_files: Sequence[Path], columns: Sequence[str], output: Path) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    row_count = 0

    with tempfile.NamedTemporaryFile(
        mode="w",
        newline="",
        encoding="utf-8",
        dir=output.parent,
        prefix=f".{output.name}.",
        suffix=".tmp",
        delete=False,
    ) as temp_handle:
        temp_output = Path(temp_handle.name)
        writer = csv.DictWriter(temp_handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()

        for chunk_file in chunk_files:
            with chunk_file.open(newline="", encoding="utf-8") as chunk_handle:
                for row in csv.DictReader(chunk_handle):
                    writer.writerow(row)
                    row_count += 1

    temp_output.chmod(0o644)
    shutil.move(str(temp_output), output)
    return row_count


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download pitch-by-pitch MLB Statcast data CSV for a date range."
    )
    parser.add_argument(
        "--start-date",
        type=parse_date,
        required=True,
        help="First game date to fetch in YYYY-MM-DD format (required).",
    )
    parser.add_argument(
        "--end-date",
        type=parse_date,
        required=True,
        help="Last game date to fetch in YYYY-MM-DD format (required).",
    )
    parser.add_argument("--output", "-o", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--game-types",
        type=parse_game_types,
        default=parse_game_types("R"),
        help="Comma-separated game types (default: R for regular season).",
    )
    parser.add_argument(
        "--chunk-days",
        type=int,
        default=DEFAULT_CHUNK_DAYS,
        help=f"Number of days per request (default: {DEFAULT_CHUNK_DAYS}).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Delay between date-chunk requests in seconds.",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue to later date chunks if one request fails.",
    )
    args = parser.parse_args()

    try:
        validate_date_range(args.start_date, args.end_date)
    except ValueError as exc:
        parser.error(str(exc))
    if args.chunk_days < 1:
        parser.error("--chunk-days must be at least 1")
    if args.delay < 0:
        parser.error("--delay cannot be negative")

    failures: Dict[str, str] = {}
    all_columns = set()
    chunk_files: List[Path] = []
    fetched_rows = 0

    with tempfile.TemporaryDirectory(prefix="mlb_pitch_data_") as temp_dir_name:
        temp_dir = Path(temp_dir_name)
        chunks = list(date_chunks(args.start_date, args.end_date, args.chunk_days))

        for index, (chunk_start, chunk_end) in enumerate(chunks):
            label = f"{chunk_start.isoformat()} to {chunk_end.isoformat()}"
            url = build_url(chunk_start, chunk_end, args.game_types)
            print(f"Fetching pitches for {label}...", file=sys.stderr)

            try:
                csv_text = fetch_csv(url)
                chunk_file = temp_dir / f"chunk_{index:05d}.csv"
                row_count, columns = write_chunk(csv_text, chunk_file, chunk_start, chunk_end)
                fetched_rows += row_count
                all_columns.update(columns)
                if columns:
                    chunk_files.append(chunk_file)
                print(f"Fetched {row_count:,} pitch rows for {label}", file=sys.stderr)
            except Exception as exc:
                failures[label] = repr(exc)
                print(f"ERROR fetching {label}: {exc}", file=sys.stderr)
                if not args.continue_on_error:
                    print("Stopping because --continue-on-error was not supplied.", file=sys.stderr)
                    return 2

            if args.delay > 0 and index < len(chunks) - 1:
                time.sleep(args.delay)

        if not fetched_rows:
            print("No pitch rows returned for the requested dates and game types.", file=sys.stderr)
            return 3

        written_rows = merge_chunks(chunk_files, preferred_columns(all_columns), args.output)

    print(
        f"Wrote {written_rows:,} pitch rows for "
        f"{args.start_date.isoformat()} to {args.end_date.isoformat()} to {args.output}"
    )

    if failures:
        print("\nThe following date chunks failed:", file=sys.stderr)
        for label, error in failures.items():
            print(f"  {label}: {error}", file=sys.stderr)
        print("The CSV was still written for successfully fetched date chunks.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
