"""Downloads NBA play-by-play, box scores and schedules (SportsDataverse, CC BY 4.0) and closing lines (ESPN).

    python -m nba.ingest                    # refresh the current season
    python -m nba.ingest --seasons 2023 2027   # a range; seasons are named by the year they end in

Files land in nba/cache/raw and are never committed.
"""
import argparse
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

RAW = Path(__file__).resolve().parent / "cache" / "raw"
BASE = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/"
FILES = {
    "pbp": "espn_nba_pbp/play_by_play_{}.parquet",
    "players": "espn_nba_player_boxscores/player_box_{}.parquet",
    "teams": "espn_nba_team_boxscores/team_box_{}.parquet",
    "schedule": "espn_nba_schedules/nba_schedule_{}.parquet",
}
ODDS = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{0}/competitions/{0}/odds"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PBP-Sim/1.0)"}
CURRENT = 2027
NBA_TEAMS = range(1, 31)  # ESPN ids; anything else is an all-star or exhibition side
GAME_TYPES = (2, 3, 5)  # regular season, playoffs, play-in


def get(url, tries=4, timeout=90):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as err:
            if err.code == 404 or i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(2 ** i)


def path(name, season):
    return RAW / f"{name}_{season}.parquet"


def download(seasons, max_age=3 * 3600):
    RAW.mkdir(parents=True, exist_ok=True)

    def one(job):
        name, season = job
        file, age = path(name, season), max_age if season == CURRENT else 7 * 86400
        if file.exists() and time.time() - file.stat().st_mtime < age:
            return
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(get(BASE + FILES[name].format(season)))
        pl.read_parquet_schema(tmp)  # refuse a broken download
        os.replace(tmp, file)

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, [(n, s) for n in FILES for s in seasons]))


def number(value):
    """ESPN writes a line as {'american': '-4.5'}, 'EVEN' or 'PK'."""
    text = str((value or {}).get("american") or (value or {}).get("alternateDisplayValue") or "")
    if text.upper() in ("EVEN", "PK", "PICK"):
        return 0.0
    m = re.fullmatch(r"[+-]?\d+(\.\d+)?", text)
    return float(text) if m else None


def closing(items):
    """Median closing home spread (negative when the home team is favored) and total over the books listed. Live odds are left out."""
    spreads, totals = [], []
    for it in items:
        if "live" in it["provider"]["name"].lower():
            continue
        s = number(((it.get("homeTeamOdds") or {}).get("close") or {}).get("pointSpread"))
        t = number((it.get("close") or {}).get("total"))
        # No book has opened an NBA game outside these limits; values beyond them are prices in the wrong field.
        if s is not None and abs(s) <= 30:
            spreads.append(s)
        if t is not None and 170 <= t <= 290:
            totals.append(t)
    return (statistics.median(spreads) if spreads else None, statistics.median(totals) if totals else None)


def games(season):
    d = pl.read_parquet(path("schedule", season))
    return d.filter(
        pl.col("season_type").is_in(GAME_TYPES), pl.col("home_id").cast(pl.Int32).is_in(NBA_TEAMS), pl.col("away_id").cast(pl.Int32).is_in(NBA_TEAMS)
    ).select(
        pl.col("game_id").cast(pl.Int32), pl.col("season").cast(pl.Int32), "season_type",
        pl.col("date").str.to_datetime("%Y-%m-%dT%H:%MZ", time_zone="UTC", time_unit="us").alias("tip"),
        pl.col("home_id").cast(pl.Int32), pl.col("away_id").cast(pl.Int32),
        pl.col("home_abbreviation").alias("home"), pl.col("away_abbreviation").alias("away"),
        pl.col("home_score").cast(pl.Int32), pl.col("away_score").cast(pl.Int32),
        "neutral_site", pl.col("status_type_completed").alias("done"),
    ).unique("game_id").sort("tip", "game_id")


def fetch_lines(season, workers=6):
    """Closing lines of finished games, kept in one JSON file per season so each game is asked for once."""
    file = RAW / f"lines_{season}.json"
    have = json.loads(file.read_text()) if file.exists() else {}
    todo = [str(g) for g in games(season).filter("done")["game_id"] if str(g) not in have]

    def one(game):
        try:
            return game, closing(json.loads(get(ODDS.format(game), timeout=20)).get("items", []))
        except urllib.error.HTTPError as err:
            return game, (None, None) if err.code == 404 else None
        except OSError:
            return game, None

    with ThreadPoolExecutor(workers) as ex:
        for game, found in ex.map(one, todo):
            if found:
                have[game] = found
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(have))
    os.replace(tmp, file)
    return have


def lines(season):
    file = RAW / f"lines_{season}.json"
    d = json.loads(file.read_text()) if file.exists() else {}
    return pl.DataFrame([(int(k), v[0], v[1]) for k, v in d.items()], schema={"game_id": pl.Int32, "spread": pl.Float64, "total": pl.Float64}, orient="row")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", nargs=2, type=int, default=(CURRENT, CURRENT))
    a = ap.parse_args()
    seasons = range(a.seasons[0], a.seasons[1] + 1)
    download(seasons)
    for s in seasons:
        found = fetch_lines(s)
        print(s, len(found), "finished games,", sum(v[0] is not None and v[1] is not None for v in found.values()), "with closing lines", flush=True)
