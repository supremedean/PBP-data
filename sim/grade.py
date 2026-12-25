"""Grades what the site published before each game, and rewrites data/sim/record.json when a new week is complete.

    python -m sim.grade [--force] [--publish]
    python -m sim.grade --keep-backtest projections.parquet --games scores_*.parquet

The grades come from the published game files themselves, so the record is of what people saw. Weeks from before the
simulator went live can be filled in from a backtest; --keep-backtest stores its graded rows in data/sim/backtest/, and
the page marks those weeks as a backtest. A week that was published live is never graded from the backtest as well.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import polars as pl

from .backtest import lines, props, record
from .ingest.store import Store
from .live import DATA, only_in_actions, publish, sync
from .timeutil import utc

SCORES = {"game_id": pl.String, "season": pl.Int32, "week": pl.Int32, "as_of": pl.Datetime("us", "UTC"), "home": pl.List(pl.Float64), "away": pl.List(pl.Float64)}
FIRST = {"game_id": pl.String, "gsis_id": pl.String, "stat": pl.String, "open": pl.Float64, "p_open": pl.Float64, "seen": pl.Datetime("us", "UTC")}
c = pl.col


def published(folder):
    """The last file published for each game: (player projections, scores, first sightings of each line)."""
    players, scores, first = [], [], []
    for f in sorted(folder.glob("*-wk*/*.json")):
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
                players.append((m["game"], p["id"], stat, at, p["p_play"], x["from"], (n / n.sum()).tolist()))
    return (pl.DataFrame(players, schema=props.SCHEMA, orient="row"), pl.DataFrame(scores, schema=SCORES, orient="row"), pl.DataFrame(first, schema=FIRST, orient="row"))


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


def grade(store, folder, old_model=props.old_model, force=False):
    """The new record, or None when no further week is complete."""
    mine, scores, first = published(folder)
    weeks = complete_weeks(store, scores["game_id"])
    have = json.loads((folder / "record.json").read_text(encoding="utf-8")) if (folder / "record.json").exists() else {}
    if not weeks - {(w["season"], w["week"]) for w in have.get("weeks", []) if w["live"]} and not (force and weeks):
        return None
    ready = [g for g, *week in store.table("schedule").select("game_id", "season", "week").iter_rows() if tuple(week) in weeks]
    mine, scores = props.check(mine.filter(c("game_id").is_in(ready)), store), scores.filter(c("game_id").is_in(ready))
    seasons = sorted({s for s, _ in weeks})
    truth, book = props.actuals(store, seasons), props.book_lines(store)
    listed = c("last").is_not_null()
    live = props.grade(mine.join(book.filter(listed).select("game_id", "gsis_id", "stat"), on=["game_id", "gsis_id", "stat"], how="semi"), truth, book)
    kept = saved(folder, "props")
    rows, raw = together(live, kept), together(first_seen(live, first), kept)
    if not len(rows):
        raise ValueError("no prop could be graded: check that sim.snapshot saved the lines of the finished games")
    old = props.grade(props.check(old_model(store), store), truth, book)
    games = together(lines.grade(scores, store), saved(folder, "games"))
    return record.build(rows, old, games, live=weeks, raw=raw)


def keep_backtest(store, folder, file, score_files):
    mine = props.check(pl.read_parquet(file), store)
    season = mine.join(store.table("schedule").select("game_id", "season"), on="game_id")["season"].unique().to_list()
    rows = props.grade(mine, props.actuals(store, season), props.book_lines(store)).filter(c("last").is_not_null())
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
        return keep_backtest(store, a.folder, a.keep_backtest, a.games)
    out = grade(store, a.folder, force=a.force)
    if out is None:
        return print("no new week to grade")
    write = lambda: (a.folder / "record.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    publish("Grade the finished week's simulations", write) if a.publish else write()
    print(f"graded {sum(w['live'] for w in out['weeks'])} live weeks, {out['stats'][0]['n']} props in all")


if __name__ == "__main__":
    main()
