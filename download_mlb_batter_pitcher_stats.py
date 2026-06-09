#!/usr/bin/env python3
"""
Download MLB regular-season batter and pitcher statistics CSVs for a user-specified
year range.

Default source: MLB.com/BAM bdfed stats endpoint used behind MLB.com stats pages.
Default outputs:
    - mlb_batter_stats.csv
    - mlb_pitcher_stats.csv

Usage:
    python download_mlb_batter_pitcher_stats.py --start-year 2015

Optional examples:
    python download_mlb_batter_pitcher_stats.py --start-year 2015 --end-year 2026
    python download_mlb_batter_pitcher_stats.py --start-year 2015 --batter-output mlb_batting.csv
    python download_mlb_batter_pitcher_stats.py --start-year 2015 --pitcher-output mlb_pitching.csv
    python download_mlb_batter_pitcher_stats.py --start-year 2015 --delay 0.5
    python download_mlb_batter_pitcher_stats.py --start-year 2015 --continue-on-error

Notes:
  - Requires internet access.
  - Pulls MLB regular-season season totals for playerPool=ALL.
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
DEFAULT_BATTER_OUTPUT = Path("mlb_batter_stats.csv")
DEFAULT_PITCHER_OUTPUT = Path("mlb_pitcher_stats.csv")
LIMIT = 1000

BASE_URL = "https://bdfed.stitch.mlbinfra.com/bdfed/stats/player"

BASE_PARAMS = {
    "stitch_env": "prod",
    "sportId": "1",  # MLB
    "stats": "season",
    "playerPool": "ALL",
    "gameType": "R",  # Regular season
    "limit": str(LIMIT),
}

STAT_CONFIGS = {
    "batter": {
        "group": "hitting",
        "sortStat": "onBasePlusSlugging",
        "order": "desc",
        "referer": "https://www.mlb.com/stats/",
        "user_agent": "Mozilla/5.0 (compatible; mlb-batter-season-csv-generator/1.0)",
        "preferred_columns": [
            "source_season",
            "season",
            "fetched_at_utc",
            "stat_type",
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
        ],
    },
    "pitcher": {
        "group": "pitching",
        "sortStat": "earnedRunAverage",
        "order": "asc",
        "referer": "https://www.mlb.com/stats/pitching/",
        "user_agent": "Mozilla/5.0 (compatible; mlb-pitcher-season-csv-generator/1.0)",
        "preferred_columns": [
            "source_season",
            "season",
            "fetched_at_utc",
            "stat_type",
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
            "wins",
            "losses",
            "earnedRunAverage",
            "gamesPlayed",
            "gamesStarted",
            "completeGames",
            "shutouts",
            "saves",
            "saveOpportunities",
            "inningsPitched",
            "hits",
            "runs",
            "earnedRuns",
            "homeRuns",
            "hitByPitch",
            "baseOnBalls",
            "intentionalWalks",
            "strikeOuts",
            "whip",
            "avg",
            "battersFaced",
            "numberOfPitches",
            "strikePercentage",
            "groundOuts",
            "airOuts",
            "groundIntoDoublePlay",
            "source_url",
        ],
    },
}


def fetch_json(
    url: str,
    user_agent: str,
    referer: str,
    retries: int = 3,
    timeout: int = 60,
) -> Dict[str, Any]:
    """Fetch JSON with a small retry loop for transient network/API issues."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json,text/plain,*/*",
                "Referer": referer,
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


def normalize_row(
    row: Dict[str, Any],
    year: int,
    fetched_at_utc: str,
    source_url: str,
    stat_type: str,
) -> Dict[str, Any]:
    flat = flatten(row)
    # Keep requested season and stat type explicit even if endpoint fields change.
    flat.setdefault("season", year)
    # Provide a stable import key name expected by downstream systems.
    flat["mlb_id"] = flat.get("playerId") or flat.get("player.id")
    flat["source_season"] = year
    flat["stat_type"] = stat_type
    flat["fetched_at_utc"] = fetched_at_utc
    flat["source_url"] = source_url
    return flat


def build_url(year: int, offset: int, stat_type: str) -> str:
    config = STAT_CONFIGS[stat_type]
    params = dict(BASE_PARAMS)
    params["group"] = config["group"]
    params["sortStat"] = config["sortStat"]
    params["order"] = config["order"]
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


def fetch_year(year: int, delay: float, stat_type: str) -> List[Dict[str, Any]]:
    config = STAT_CONFIGS[stat_type]
    fetched_at_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: List[Dict[str, Any]] = []
    offset = 0

    while True:
        url = build_url(year, offset, stat_type)
        print(f"Fetching {stat_type} {year}, offset {offset}...", file=sys.stderr)
        payload = fetch_json(url, user_agent=config["user_agent"], referer=config["referer"])
        batch = extract_rows(payload)

        if not batch:
            break

        rows.extend(normalize_row(row, year, fetched_at_utc, url, stat_type) for row in batch)

        if len(batch) < LIMIT:
            break

        offset += LIMIT
        if delay > 0:
            time.sleep(delay)

    print(f"Fetched {len(rows):,} {stat_type} rows for {year}", file=sys.stderr)
    return rows


def preferred_columns(all_columns: Iterable[str], stat_type: str) -> List[str]:
    cols = list(all_columns)
    first = STAT_CONFIGS[stat_type]["preferred_columns"]
    ordered = [c for c in first if c in cols]
    ordered += sorted(c for c in cols if c not in ordered)
    return ordered


def parse_years(start_year: int, end_year: int) -> Sequence[int]:
    if start_year < 1876:
        raise ValueError("start-year looks too early for modern MLB data")
    if end_year < start_year:
        raise ValueError("end-year must be greater than or equal to start-year")
    return list(range(start_year, end_year + 1))


def write_csv(rows: List[Dict[str, Any]], output: Path, stat_type: str) -> None:
    columns = preferred_columns({key for row in rows for key in row.keys()}, stat_type=stat_type)
    with output.open("w", newline="", encoding="utf-8") as file_handle:
        writer = csv.DictWriter(file_handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def fetch_all_years(
    years: Sequence[int],
    delay: float,
    stat_type: str,
    continue_on_error: bool,
) -> tuple[List[Dict[str, Any]], Dict[int, str], int]:
    rows: List[Dict[str, Any]] = []
    failures: Dict[int, str] = {}

    for year in years:
        try:
            rows.extend(fetch_year(year, delay=delay, stat_type=stat_type))
        except Exception as exc:
            failures[year] = repr(exc)
            print(f"ERROR fetching {stat_type} {year}: {exc}", file=sys.stderr)
            if not continue_on_error:
                print("Stopping because --continue-on-error was not supplied.", file=sys.stderr)
                return rows, failures, 2

    if not rows:
        print(
            f"No {stat_type} rows returned. The MLB endpoint may have changed or blocked the request.",
            file=sys.stderr,
        )
        return rows, failures, 3

    return rows, failures, 0


def report_failures(stat_type: str, failures: Dict[int, str]) -> None:
    if not failures:
        return
    print(f"\nThe following {stat_type} seasons failed:", file=sys.stderr)
    for year, error in failures.items():
        print(f"  {year}: {error}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download MLB batter and pitcher regular-season stats CSVs for a year range."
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
    parser.add_argument("--batter-output", type=Path, default=DEFAULT_BATTER_OUTPUT)
    parser.add_argument("--pitcher-output", type=Path, default=DEFAULT_PITCHER_OUTPUT)
    parser.add_argument("--delay", type=float, default=0.25, help="Delay between paginated requests in seconds.")
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue to later seasons if one season fails; failed seasons are reported at the end.",
    )
    args = parser.parse_args()

    years = parse_years(args.start_year, args.end_year)

    batter_rows, batter_failures, batter_status = fetch_all_years(
        years=years,
        delay=args.delay,
        stat_type="batter",
        continue_on_error=args.continue_on_error,
    )
    if batter_status == 2:
        return 2
    if batter_rows:
        write_csv(batter_rows, args.batter_output, stat_type="batter")
        print(f"Wrote {len(batter_rows):,} batter rows for {args.start_year}-{args.end_year} to {args.batter_output}")

    pitcher_rows, pitcher_failures, pitcher_status = fetch_all_years(
        years=years,
        delay=args.delay,
        stat_type="pitcher",
        continue_on_error=args.continue_on_error,
    )
    if pitcher_status == 2:
        return 2
    if pitcher_rows:
        write_csv(pitcher_rows, args.pitcher_output, stat_type="pitcher")
        print(
            f"Wrote {len(pitcher_rows):,} pitcher rows for {args.start_year}-{args.end_year} to {args.pitcher_output}"
        )

    report_failures("batter", batter_failures)
    report_failures("pitcher", pitcher_failures)

    had_failures = bool(batter_failures or pitcher_failures)
    had_empty = batter_status == 3 or pitcher_status == 3

    if had_empty:
        return 3
    if had_failures:
        print("One or more seasons failed; CSV files were still written for successful seasons.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
