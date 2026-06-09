#!/usr/bin/env python3
"""
Download a CSV of MLB batter/hitter regular-season statistics for a user-specified
year range.

Default source: MLB.com/BAM bdfed stats endpoint used behind MLB.com stats pages.
Default output: mlb_batter_stats.csv

Usage:
    python download_mlb_batter_stats.py --start-year 2015

Optional examples:
    python download_mlb_batter_stats.py --start-year 2015 --end-year 2026
    python download_mlb_batter_stats.py --start-year 2015 --output mlb_batting.csv
    python download_mlb_batter_stats.py --start-year 2015 --delay 0.5
    python download_mlb_batter_stats.py --start-year 2015 --continue-on-error

Notes:
  - Requires internet access.
  - Pulls MLB regular-season batter/hitter season totals, playerPool=ALL.
  - Completed seasons return final regular-season totals.
  - The current season returns year-to-date totals as of the time you run the script.
  - The endpoint is paginated; this script keeps requesting offsets until no more rows are returned.
  - Output is a flattened CSV. Nested JSON fields become dot-separated columns.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

DEFAULT_END_YEAR = datetime.now().year
DEFAULT_OUTPUT = Path("mlb_batter_stats.csv")
LIMIT = 1000

BASE_URL = "https://bdfed.stitch.mlbinfra.com/bdfed/stats/player"

BASE_PARAMS = {
    "stitch_env": "prod",
    "sportId": "1",          # MLB
    "stats": "season",
    "group": "hitting",
    "playerPool": "ALL",
    "gameType": "R",         # Regular season
    "limit": str(LIMIT),
    "sortStat": "onBasePlusSlugging",
    "order": "desc",
}

USER_AGENT = "Mozilla/5.0 (compatible; mlb-batter-season-csv-generator/1.0)"


def fetch_json(url: str, retries: int = 3, timeout: int = 60) -> Dict[str, Any]:
    """Fetch JSON with a small retry loop for transient network/API issues."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json,text/plain,*/*",
                "Referer": "https://www.mlb.com/stats/",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.load(response)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < retries:
                sleep_for = 1.5 * attempt
                print(
                    f"Request failed on attempt {attempt}/{retries}; retrying in {sleep_for:.1f}s: {exc}",
                    file=sys.stderr,
                )
                time.sleep(sleep_for)
            else:
                break
    assert last_error is not None
    raise last_error


def flatten(value: Any, prefix: str = "") -> Dict[str, Any]:
    """Flatten nested dictionaries. Lists are JSON-encoded strings."""
    out: Dict[str, Any] = {}
    if isinstance(value, dict):
        for key, subvalue in value.items():
            new_key = f"{prefix}.{key}" if prefix else str(key)
            out.update(flatten(subvalue, new_key))
    elif isinstance(value, list):
        out[prefix] = json.dumps(value, ensure_ascii=False)
    else:
        out[prefix] = value
    return out


def normalize_row(row: Dict[str, Any], year: int, fetched_at_utc: str, source_url: str) -> Dict[str, Any]:
    flat = flatten(row)
    # Keep the requested/source season explicit even if the endpoint field name changes.
    flat.setdefault("season", year)
    # Provide a stable import key name expected by downstream systems.
    flat["mlb_id"] = flat.get("playerId") or flat.get("player.id")
    flat["source_season"] = year
    flat["fetched_at_utc"] = fetched_at_utc
    flat["source_url"] = source_url
    return flat


def build_url(year: int, offset: int) -> str:
    params = dict(BASE_PARAMS)
    params["season"] = str(year)
    params["offset"] = str(offset)
    return BASE_URL + "?" + urllib.parse.urlencode(params)


def extract_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Handle slight response-shape differences."""
    rows = payload.get("stats")
    if rows is None:
        rows = payload.get("data")
    if rows is None:
        rows = payload.get("splits")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise ValueError(f"Expected list of rows, got {type(rows).__name__}")
    return rows


def fetch_year(year: int, delay: float) -> List[Dict[str, Any]]:
    fetched_at_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    offset = 0

    while True:
        url = build_url(year, offset)
        print(f"Fetching {year}, offset {offset}...", file=sys.stderr)
        payload = fetch_json(url)
        batch = extract_rows(payload)

        if not batch:
            break

        rows.extend(normalize_row(row, year, fetched_at_utc, url) for row in batch)

        if len(batch) < LIMIT:
            break

        offset += LIMIT
        if delay > 0:
            time.sleep(delay)

    print(f"Fetched {len(rows):,} batter rows for {year}", file=sys.stderr)
    return rows


def preferred_columns(all_columns: Iterable[str]) -> List[str]:
    cols = list(all_columns)
    first = [
        "source_season",
        "season",
        "fetched_at_utc",
        "mlb_id",
        "playerId",
        "player.id",
        "playerName",
        "player.fullName",
        "lastName",
        "firstName",
        "teamAbbrev",
        "team.abbreviation",
        "teamName",
        "team.name",
        "leagueAbbrev",
        "league.name",
        "positionAbbrev",
        "position.abbreviation",
        "gamesPlayed",
        "plateAppearances",
        "atBats",
        "runs",
        "hits",
        "doubles",
        "triples",
        "homeRuns",
        "rbi",
        "baseOnBalls",
        "intentionalWalks",
        "strikeOuts",
        "stolenBases",
        "caughtStealing",
        "avg",
        "obp",
        "slg",
        "ops",
        "totalBases",
        "hitByPitch",
        "sacBunts",
        "sacFlies",
        "groundIntoDoublePlay",
        "groundOuts",
        "airOuts",
        "leftOnBase",
        "atBatsPerHomeRun",
        "babip",
        "source_url",
    ]
    ordered = [c for c in first if c in cols]
    ordered += sorted(c for c in cols if c not in ordered)
    return ordered


def parse_years(start_year: int, end_year: int) -> Sequence[int]:
    if start_year < 1876:
        raise ValueError("start-year looks too early for modern MLB data")
    if end_year < start_year:
        raise ValueError("end-year must be greater than or equal to start-year")
    return list(range(start_year, end_year + 1))


def write_csv(rows: List[Dict[str, Any]], output: Path) -> None:
    columns = preferred_columns({key for row in rows for key in row.keys()})
    with output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download MLB batter/hitter regular-season stats CSV for a year range."
    )
    parser.add_argument(
        "--start-year",
        type=int,
        required=True,
        help="First season year to fetch (required).",
    )
    parser.add_argument(
        "--end-year",
        type=int,
        default=DEFAULT_END_YEAR,
        help="Last season year to fetch (defaults to the current season year).",
    )
    parser.add_argument("--output", "-o", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--delay", type=float, default=0.25, help="Delay between paginated requests in seconds.")
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue to later seasons if one season fails; failed seasons are reported at the end.",
    )
    args = parser.parse_args()

    years = parse_years(args.start_year, args.end_year)
    rows: List[Dict[str, Any]] = []
    failures: Dict[int, str] = {}

    for year in years:
        try:
            rows.extend(fetch_year(year, delay=args.delay))
        except Exception as exc:
            failures[year] = repr(exc)
            print(f"ERROR fetching {year}: {exc}", file=sys.stderr)
            if not args.continue_on_error:
                print("Stopping because --continue-on-error was not supplied.", file=sys.stderr)
                return 2

    if not rows:
        print("No rows returned. The MLB endpoint may have changed or blocked the request.", file=sys.stderr)
        return 3

    write_csv(rows, args.output)
    print(f"Wrote {len(rows):,} rows for {args.start_year}-{args.end_year} to {args.output}")

    if failures:
        print("\nThe following seasons failed:", file=sys.stderr)
        for year, error in failures.items():
            print(f"  {year}: {error}", file=sys.stderr)
        print("The CSV was still written for successfully fetched seasons.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
