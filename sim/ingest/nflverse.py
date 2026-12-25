"""Downloads nflverse release files into sim/cache/raw. Finished seasons are fetched once a week."""
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

RAW = Path(__file__).resolve().parents[1] / "cache" / "raw"
BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
SEASONAL = {
    "pbp": ("pbp/play_by_play_{}.parquet", 1999),
    "player_week": ("stats_player/stats_player_week_{}.parquet", 1999),
    "snaps": ("snap_counts/snap_counts_{}.parquet", 2013),
    "injuries": ("injuries/injuries_{}.parquet", 2009),
    "depth": ("depth_charts/depth_charts_{}.parquet", 2001),
    "rosters": ("weekly_rosters/roster_weekly_{}.parquet", 2002),
    "ftn": ("ftn_charting/ftn_charting_{}.parquet", 2022),
}
SINGLE = {"games": "schedules/games.parquet", "players": "players/players.parquet"}
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PBP-Sim/1.0)"}


def get(url, tries=3, timeout=90):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=timeout) as r:
                return r.read(), dict(r.headers)
        except Exception as err:
            if i == tries - 1:
                raise RuntimeError(f"could not download {url}: {err}") from err
            # nflverse replaces files in place, so one can be missing for a moment.
            time.sleep(20 if getattr(err, "code", 0) in (404, 429) else 1.5 * (i + 1))


def path(name, season=None):
    return RAW / (f"{name}_{season}.parquet" if season else f"{name}.parquet")


def download(seasons, current, max_age=3 * 3600):
    RAW.mkdir(parents=True, exist_ok=True)
    jobs = [(path(n), BASE + u, max_age) for n, u in SINGLE.items()]
    for n, (u, first) in SEASONAL.items():
        jobs += [(path(n, s), BASE + u.format(s), max_age if s == current else 7 * 86400) for s in seasons if s >= first]

    def one(job):
        file, url, age = job
        if file.exists() and time.time() - file.stat().st_mtime < age:
            return None
        body, head = get(url)
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(body)
        pl.read_parquet_schema(tmp)  # refuse a broken download
        os.replace(tmp, file)
        return file.name, head.get("Last-Modified") or head.get("last-modified") or ""

    with ThreadPoolExecutor(6) as ex:
        new = dict(x for x in ex.map(one, jobs) if x)
    log = RAW / "versions.json"
    versions = json.loads(log.read_text()) if log.exists() else {}
    versions.update(new)
    log.write_text(json.dumps(versions, indent=1, sort_keys=True))
    return versions


def read(name, season=None, columns=None):
    df = pl.read_parquet(path(name, season), columns=columns)
    # Files disagree on the type of these two.
    return df.with_columns(pl.col(c).cast(pl.Int32) for c in ("season", "week") if c in df.columns)
