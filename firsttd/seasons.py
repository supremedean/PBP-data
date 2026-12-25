"""Which seasons to load, and downloads that cope with a season nflverse has barely started.

In August and early September the schedule is out but play-by-play, snap counts or injuries are not. For each file that does not
exist yet an empty one with last season's columns is saved, so everything that reads it finds no rows instead of failing.
"""
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import polars as pl

from sim.ingest import nflverse

from .schedule_check import current_season

FIRST_SEASON = 2016


def default_seasons():
    return f"{FIRST_SEASON}-{current_season()}"


def empty(path):
    return path.exists() and pl.scan_parquet(path).select(pl.len()).collect().item() == 0


def missing(url):
    """True only for a clear "not there". Any other trouble is raised, so a bad connection never looks like an empty season."""
    try:
        nflverse.get(url, tries=1)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return True
        raise
    return False


def download(lo, hi):
    """nflverse.download for whole seasons, with stand-ins for the newest season's missing files."""
    versions = nflverse.download(range(lo, hi), hi) if hi > lo else {}

    def one(item):
        name, (url, first) = item
        file = nflverse.path(name, hi)
        if hi < first or (file.exists() and not empty(file)):
            return
        if not missing(nflverse.BASE + url.format(hi)):
            file.unlink(missing_ok=True)                                   # it has come out since, so fetch it
        elif nflverse.path(name, hi - 1).exists():
            nflverse.read(name, hi - 1).clear().write_parquet(file)
            print(f"{file.name}: not published yet, taken as empty")

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, nflverse.SEASONAL.items()))
    return nflverse.download(range(lo, hi + 1), hi) or versions
