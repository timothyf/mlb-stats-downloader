# MLB Stats Downloader

A collection of dependency-free Python scripts for downloading MLB statistics
to CSV files.

The project supports:

- Season-level batter statistics
- Season-level pitcher statistics
- Batter and pitcher statistics in one run
- Pitch-by-pitch Statcast data

Season-level statistics are downloaded from the MLB.com stats endpoint. Pitch
data is downloaded from Baseball Savant's Statcast search endpoint.

## Requirements

- Python 3.10 or newer
- Internet access

The scripts use only the Python standard library, so no packages need to be
installed.

## Usage

Run commands from the project directory. Create an output directory first if
you want to keep generated CSV files separate:

```bash
mkdir -p output
```

### Batter Statistics

Download regular-season batter totals for one or more seasons:

```bash
python3 download_mlb_batter_stats.py \
  --start-year 2020 \
  --end-year 2025 \
  --output output/mlb_batter_stats_2020-2025.csv
```

`--end-year` defaults to the current year when omitted.

### Pitcher Statistics

Download regular-season pitcher totals for one or more seasons:

```bash
python3 download_mlb_pitcher_stats.py \
  --start-year 2020 \
  --end-year 2025 \
  --output output/mlb_pitcher_stats_2020-2025.csv
```

### Batter and Pitcher Statistics

Download separate batter and pitcher CSV files in one run:

```bash
python3 download_mlb_batter_pitcher_stats.py \
  --start-year 2020 \
  --end-year 2025 \
  --batter-output output/mlb_batter_stats_2020-2025.csv \
  --pitcher-output output/mlb_pitcher_stats_2020-2025.csv
```

### Pitch-by-Pitch Data

Download Baseball Savant Statcast pitch data for a date range:

```bash
python3 download_mlb_pitch_data.py \
  --start-date 2025-04-01 \
  --end-date 2025-04-30 \
  --output output/mlb_pitch_data_april_2025.csv
```

Regular-season games are downloaded by default. To download postseason game
types, pass a comma-separated list:

```bash
python3 download_mlb_pitch_data.py \
  --start-date 2025-10-01 \
  --end-date 2025-11-01 \
  --game-types F,D,L,W \
  --output output/mlb_pitch_data_postseason_2025.csv
```

Pitch requests are split into seven-day chunks by default to reduce endpoint
timeouts. Use `--chunk-days` to change the request size:

```bash
python3 download_mlb_pitch_data.py \
  --start-date 2025-04-01 \
  --end-date 2025-09-28 \
  --chunk-days 3 \
  --output output/mlb_pitch_data_2025.csv
```

## Common Options

- `--delay SECONDS`: Wait between requests to reduce load on the data source.
- `--continue-on-error`: Continue downloading later seasons or date chunks
  when a request fails.
- `--help`: Display all options supported by a script.

Example:

```bash
python3 download_mlb_batter_stats.py --help
```

## Output

Each script writes a CSV file containing the fields returned by its data
source, along with source and fetch metadata.

The season-level scripts include fields such as:

- Player and team identifiers
- Games played and plate appearances or innings pitched
- Common batting or pitching totals and rate statistics
- Source season, URL, and fetch timestamp

The pitch-data script writes one row per pitch and includes fields such as:

- Game, pitcher, batter, inning, and count
- Pitch type, velocity, spin rate, movement, and location
- Plate appearance result and batted-ball measurements
- Source date range and fetch timestamp

Large pitch-data date ranges can produce very large CSV files.

## Data Notes

- Current-season totals are year-to-date as of the download time.
- Season-level scripts request regular-season MLB data for all players.
- Statcast pitch data is generally available from 2008 onward and is more
  complete from 2015 onward.
- The upstream MLB and Baseball Savant endpoints are not controlled by this
  project and may change or temporarily reject requests.
