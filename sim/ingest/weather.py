"""Kickoff-window weather from Open-Meteo, only as it was forecast before the game.

day_ahead   the value forecast 24 hours earlier (Previous Runs API; wind, rain and snow from 2024)
live        the current forecast for an upcoming game, fetched now
stitched    near-observed values (Historical Forecast API). Stored with a post-game as_of, so a
            pre-game view never returns them. They exist only to measure weather effects.

A finished game's weather never changes, so it is kept in weather_history.csv and not asked for again. The free service allows 10,000 calls a
day for each address, and a request for a whole season counts as about nine. To add games finished since the file was written:

    python -m sim.ingest.build --no-weather && python -m sim.ingest.weather

Weather data by Open-Meteo.com, CC BY 4.0.
"""
import csv
import json
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import polars as pl

from ..timeutil import UTC
from . import nflverse
from .store import AS_OF

VARS = ["temperature_2m", "wind_speed_10m", "wind_gusts_10m", "precipitation", "snowfall"]
OUT = ["temp_c", "wind_kmh", "gust_kmh", "precip_mm", "snow_cm"]
HOURS = 4  # kickoff to final whistle
FIRST_DAY_AHEAD = 2024
SCHEMA = {"game_id": pl.String, "kind": pl.String, "as_of": AS_OF, **{c: pl.Float64 for c in OUT}}
HISTORY = Path(__file__).with_name("weather_history.csv")
SETTLED = timedelta(days=7)   # how old a game must be before its weather is kept


def stadiums():
    with open(Path(__file__).with_name("stadiums.csv"), encoding="utf-8") as f:
        return {r["stadium_id"]: r for r in csv.DictReader(f)}


def window(hourly, kickoff, suffix=""):
    """Average temperature and wind, highest gust, total rain and snow over the game."""
    start = kickoff.replace(minute=0, second=0, microsecond=0)
    index = {t: i for i, t in enumerate(hourly["time"])}
    rows = [index.get((start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M")) for h in range(HOURS)]
    if any(r is None for r in rows):
        return None
    out = []
    for var, how in zip(VARS, ("mean", "mean", "max", "sum", "sum")):
        v = [(hourly.get(var + suffix) or [None] * len(hourly["time"]))[r] for r in rows]
        out.append(None if None in v else max(v) if how == "max" else sum(v) / (HOURS if how == "mean" else 1))
    return None if out[0] is None else dict(zip(OUT, out))


def history(path=HISTORY):
    """{(game_id, kind): values} saved for finished games."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {(r["game_id"], r["kind"]): {c: float(r[c]) if r[c] else None for c in OUT} for r in csv.DictReader(f)}


def stamp(kind, kickoff, now):
    """When a value became known. The last game hour of a day-ahead forecast was made 24 hours before it happened."""
    return {"day_ahead": kickoff - timedelta(hours=24 - HOURS), "stitched": kickoff + timedelta(hours=HOURS + 1), "live": now}[kind]


def keep(rows, games, now, path=HISTORY):
    """Adds the fetched values of games old enough to be final to the saved file. Returns how many were new."""
    kickoff, saved = dict(games.select("game_id", "kickoff").iter_rows()), history(path)
    new = {(r["game_id"], r["kind"]): {c: r[c] for c in OUT} for r in rows.iter_rows(named=True)
           if r["kind"] != "live" and kickoff[r["game_id"]] <= now - SETTLED and (r["game_id"], r["kind"]) not in saved}
    if new:
        with open(path, "w", encoding="utf-8", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(["game_id", "kind", *OUT])
            out.writerows([*key, *("" if v[c] is None else round(v[c], 3) for c in OUT)] for key, v in sorted({**saved, **new}.items()))
    return len(new)


def fetch(host, stadium, first, last, suffix=""):
    cache = nflverse.RAW / f"wx_{host.split('.')[0]}_{stadium['stadium_id']}_{first}_{last}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    url = (f"https://{host}/v1/forecast?latitude={stadium['lat']}&longitude={stadium['lon']}&timezone=UTC"
           f"&start_date={first}&end_date={last}&hourly={','.join(v + suffix for v in VARS)}")
    data = json.loads(nflverse.get(url)[0])["hourly"]
    if last < f"{datetime.now(UTC) - timedelta(days=2):%Y-%m-%d}":
        cache.write_text(json.dumps(data))
    return data


def build(games, now, first_season=2022):
    """games: game_id, season, stadium_id, kickoff. Needs nflverse.RAW to exist. Without a first_season, only coming games."""
    places, past, soon, rows, failed, saved = stadiums(), defaultdict(list), [], [], [], history()
    for g in games.iter_rows(named=True):
        if first_season and g["season"] < first_season or g["stadium_id"] not in places or places[g["stadium_id"]]["roof"] == "dome":
            continue
        if first_season and g["kickoff"] <= now - timedelta(hours=6):
            for kind in ("stitched", "day_ahead") if g["season"] >= FIRST_DAY_AHEAD else ("stitched",):
                if (g["game_id"], kind) in saved:
                    rows.append({"game_id": g["game_id"], "kind": kind, "as_of": stamp(kind, g["kickoff"], now), **saved[g["game_id"], kind]})
                else:
                    past[g["stadium_id"], g["season"], kind].append(g)
        elif now < g["kickoff"] < now + timedelta(days=10):
            soon.append(g)
    kept, jobs, limited = len(rows), [], []
    for (sid, season, kind), gs in past.items():
        # One request covers a stadium's games of a season that are not saved yet.
        d0 = f"{min(g['kickoff'] for g in gs):%Y-%m-%d}"
        d1 = f"{max(g['kickoff'] for g in gs) + timedelta(hours=HOURS):%Y-%m-%d}"
        host, suffix = ("historical-forecast-api.open-meteo.com", "") if kind == "stitched" else ("previous-runs-api.open-meteo.com", "_previous_day1")
        jobs.append((host, kind, suffix, gs, places[sid], d0, d1))
    for g in soon:  # First in line, in case the free limit is reached.
        jobs.insert(0, ("api.open-meteo.com", "live", "", [g], places[g["stadium_id"]], f"{g['kickoff']:%Y-%m-%d}", f"{g['kickoff'] + timedelta(hours=HOURS):%Y-%m-%d}"))

    def one(job):
        host, kind, suffix, gs, place, d0, d1 = job
        # Once the service says we are over its limit, asking for more only waits and fails: 160 seconds for a week of coming games on
        # 2026-12-28, in the last two hours before kickoff. A coming game then keeps the forecast it had (sim/ingest/live.py).
        if limited:
            failed.append(f"{gs[0]['game_id']} {kind}: not asked, over the limit")
            return []
        try:
            hourly = fetch(host, place, d0, d1, suffix)
        except Exception as err:
            failed.append(f"{gs[0]['game_id']} {kind}: {err}")
            if "429" in str(err):
                limited.append(True)
            return []
        out = []
        for g in gs:
            w = window(hourly, g["kickoff"], suffix)
            if w:
                out.append({"game_id": g["game_id"], "kind": kind, "as_of": stamp(kind, g["kickoff"], now), **w})
        return out

    start = time.time()
    with ThreadPoolExecutor(4) as ex:
        rows += [r for rs in ex.map(one, jobs) for r in rs]
    print(f"weather: {len(rows)} game windows, {kept} of them saved earlier, {len(jobs)} requests in {time.time() - start:.0f}s" + (f", {len(failed)} failed, first: {failed[0]}" if failed else ""))
    return pl.DataFrame(rows, schema=SCHEMA)


def main():
    """Fetches the finished games the saved file lacks, from 2020, and adds them to it."""
    from .store import Store
    now = datetime.now(UTC)
    games = Store().table("schedule").select("game_id", "season", "stadium_id", "kickoff")
    nflverse.RAW.mkdir(parents=True, exist_ok=True)
    print(f"weather history: {keep(build(games.filter(pl.col('kickoff') <= now - SETTLED), now, 2020), games, now)} values added to {HISTORY.name}")


if __name__ == "__main__":
    main()
