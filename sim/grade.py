"""Grades what the site published before each game, and rewrites data/sim/record.json when a new week is complete.

    python -m sim.grade [--force] [--publish]
    python -m sim.grade --keep-backtest projections.parquet --games scores_*.parquet

The grades come from the published game files themselves, so the record is of what people saw. Weeks from before the
simulator went live can be filled in from a backtest; --keep-backtest stores its graded rows in data/sim/backtest/, and
the page marks those weeks as a backtest. A week that was published live is never graded from the backtest as well.

The same step refits the final correction (sim/calibrate/trust.py) on every finished prop, from the chances before the correction, which
the exporter saves as line.raw. The new version replaces the one in use only after it did better on later games: see picks/refit.py.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import polars as pl

from picks import refit as correction

from .backtest import lines, props, record
from .calibrate import distribution as ds, trust
from .ingest.store import Store
from .live import DATA, now, only_in_actions, publish, sync
from .timeutil import utc

SCORES = {"game_id": pl.String, "season": pl.Int32, "week": pl.Int32, "as_of": pl.Datetime("us", "UTC"), "home": pl.List(pl.Float64), "away": pl.List(pl.Float64)}
FIRST = {"game_id": pl.String, "gsis_id": pl.String, "stat": pl.String, "open": pl.Float64, "p_open": pl.Float64, "seen": pl.Datetime("us", "UTC")}
RAW = {"game_id": pl.String, "gsis_id": pl.String, "stat": pl.String, "line": pl.Float64, "p_raw": pl.Float64}
VERSIONS = DATA.parent / "picks" / "nfl" / "versions.jsonl"
LEAST_PROPS = 5000   # fewer finished props than this say too little to change the correction
c = pl.col


def published(folder):
    """The last file published for each game: (player projections, scores, first sightings of each line, chances before the correction)."""
    players, scores, first, raw = [], [], [], []
    for f in sorted(folder.glob("*-wk*/*.json")):
        if f.name == "engine.json":  # tables for the page, not a projection
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        if f.name == "first.json":
            first += [(g, *k.split("|"), line, over, utc(t)) for g, rows in d.items() for k, (t, line, over) in rows.items()]
            continue
        if f.name.endswith("-replay.json") or d.get("sample"):
            continue
        m, at = d["meta"], utc(d["meta"]["as_of"])
        # Margins and totals are published as counts. Halving their sum and difference gives scores with exactly those counts.
        margin, total = (np.repeat(np.arange(len(x["n"])) + x["from"], np.rint(x["n"]).astype(int)) for x in (d["margin"], d["total"]))
        scores.append((m["game"], m["season"], m["week"], at, ((total + margin) / 2).tolist(), ((total - margin) / 2).tolist()))
        for p in d["players"]:
            for stat, x in p["stats"].items():
                n = np.asarray(x["n"], float)
                if "raw" in x.get("line", {}):
                    raw.append((m["game"], p["id"], stat, x["line"]["value"], x["line"]["raw"]))
                players.append((m["game"], p["id"], stat, at, p["p_play"], x["from"], (n / n.sum()).tolist()))
    return (pl.DataFrame(players, schema=props.SCHEMA, orient="row"), pl.DataFrame(scores, schema=SCORES, orient="row"), pl.DataFrame(first, schema=FIRST, orient="row"), pl.DataFrame(raw, schema=RAW, orient="row"))


def complete_weeks(store, game_ids):
    """(season, week) pairs with a published game where every game of the week has a final score and snap counts."""
    s = store.table("schedule")
    weeks = s.join(s.filter(c("game_id").is_in(list(game_ids))).select("season", "week").unique(), on=["season", "week"])
    done = store.table("results").select("game_id").join(store.table("snaps").select("game_id").unique(), on="game_id").with_columns(pl.lit(True).alias("done"))
    left = weeks.join(done, on="game_id", how="left").group_by("season", "week").agg(c("done").fill_null(False).all())
    return set(left.filter("done").select("season", "week").iter_rows())


def first_seen(rows, first):
    """rows with the opening line replaced by the line we first published next to, and our chance of the over at that moment."""
    return rows.drop("open", "p_open").join(first.drop("seen"), on=["game_id", "gsis_id", "stat"], how="left")


def together(live, kept):
    """Live rows, plus backtest rows for games that were not published live."""
    if kept is None:
        return live
    return pl.concat([live, kept.join(live.select("game_id").unique(), on="game_id", how="anti")], how="diagonal_relaxed").sort("kickoff" if "kickoff" in live.columns else "game_id", "game_id")


def saved(folder, name):
    files = sorted((folder / "backtest").glob(f"{name}-*.parquet"))
    return pl.concat([pl.read_parquet(f) for f in files], how="diagonal_relaxed") if files else None


def finished_props(live, raw, kept):
    """Every finished prop with the simulator's chance from before the correction: the backtest's, and live ones at the line they were published next to."""
    d = live.join(raw, on=["game_id", "gsis_id", "stat"]).filter(c("value") != c("line")).select("game_id", "kickoff", c("p_raw"), (c("value") > c("line")).alias("hit"))
    if kept is not None:
        old = props.settled(kept).join(live.select("game_id").unique(), on="game_id", how="anti")
        d = pl.concat([d, old.select("game_id", "kickoff", c("p_raw").cast(pl.Float64), "hit")])
    return d


def refit(d):
    """The correction's two numbers from finished props, or None if there are too few."""
    if len(d) < LEAST_PROPS:
        return None
    lift, much = ds.fit_trust(d["p_raw"], d["hit"])
    return {"lift": round(float(lift), 4), "trust": round(float(much), 4), "props": len(d), "last_kickoff": d["kickoff"].max().isoformat()}


def grade(store, folder, old_model=props.old_model, force=False):
    """(the new record, the finished props to judge the correction on), or None when no further week is complete."""
    mine, scores, first, before = published(folder)
    weeks = complete_weeks(store, scores["game_id"])
    kept, file = saved(folder, "props"), folder / "record.json"
    have = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    if not weeks - {(w["season"], w["week"]) for w in have.get("weeks", []) if w["live"]} and not (force and (weeks or kept is not None)):
        return None
    ready = [g for g, *week in store.table("schedule").select("game_id", "season", "week").iter_rows() if tuple(week) in weeks]
    mine, scores = props.check(mine.filter(c("game_id").is_in(ready)), store), scores.filter(c("game_id").is_in(ready))
    seasons = sorted({s for s, _ in weeks} | set([] if kept is None else kept["season"]))
    truth, book = props.actuals(store, seasons), props.book_lines(store)
    listed = book.filter(c("last").is_not_null()).select("game_id", "gsis_id", "stat")
    live = props.grade(mine.join(listed, on=["game_id", "gsis_id", "stat"], how="semi"), truth, book)
    rows = together(live, kept)
    if not len(rows):
        raise ValueError("no prop could be graded: check that sim.snapshot saved the lines of the finished games")
    old, games = props.grade(props.check(old_model(store), store), truth, book), saved(folder, "games")
    if len(scores):
        games = together(lines.grade(scores, store), games)
    # Backtests used news from after the opening lines were posted, so only live games can show whether lines moved toward us.
    return record.build(rows, old, games, live=weeks, raw=first_seen(live, first)), finished_props(live, before, kept)


def keep_backtest(store, folder, file, score_files):
    mine = props.check(pl.read_parquet(file), store)
    season = mine.join(store.table("schedule").select("game_id", "season"), on="game_id")["season"].unique().to_list()
    truth, book = props.actuals(store, season), props.book_lines(store)
    raw = props.grade(mine, truth, book).filter(c("last").is_not_null())
    # Each week is corrected by what the weeks before it showed, as it would have been at the time.
    rows = props.grade(props.trust_lines(raw, mine), truth, book).filter(c("last").is_not_null())
    rows = rows.join(raw.select("game_id", "gsis_id", "stat", c("p_last").alias("p_raw")), on=["game_id", "gsis_id", "stat"])
    rows = rows.drop("team", "position", "as_of").with_columns(pl.selectors.float().round(4).cast(pl.Float32))
    (folder / "backtest").mkdir(parents=True, exist_ok=True)
    name = "-".join(map(str, sorted(season)))
    rows.write_parquet(folder / "backtest" / f"props-{name}.parquet")
    if score_files:
        lines.grade(pl.concat([pl.read_parquet(f) for f in score_files]), store).write_parquet(folder / "backtest" / f"games-{name}.parquet")
    print(f"kept {len(rows)} graded props from the backtest")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", type=Path, default=DATA)
    ap.add_argument("--force", action="store_true", help="grade again even if no new week is complete")
    ap.add_argument("--publish", action="store_true", help="commit the new record to main and push")
    ap.add_argument("--keep-backtest")
    ap.add_argument("--games", nargs="*")
    a = ap.parse_args()
    if a.publish:
        only_in_actions()
        sync()
    store = Store()
    if a.keep_backtest:
        keep_backtest(store, a.folder, a.keep_backtest, a.games)
    out = grade(store, a.folder, force=a.force or bool(a.keep_backtest))
    if out is None:
        return print("no new week to grade")
    out, settled = out

    def write():
        (a.folder / "record.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
        if a.folder == DATA:
            better = correction.nfl(VERSIONS, trust.load(), now(), settled, refit)
            if better:
                trust.PATH.write_text(json.dumps(better, indent=1) + "\n")
    publish("Grade the finished week's simulations", write, ("data/sim", "data/picks/nfl", "sim/params/trust.json")) if a.publish else write()
    print(f"graded {sum(w['live'] for w in out['weeks'])} live weeks, {out['stats'][0]['n']} props in all")


if __name__ == "__main__":
    main()
