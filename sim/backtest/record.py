"""Builds the Track record file the site reads. The layout is in sim/export/FORMAT.md.

    python -m sim.backtest.record --props projections.parquet --games scores_*.parquet [--out data/sim/record.json]

Leave --props out and only the game part is filled in. Anything that cannot be measured is null, including the book's
own Brier score, because no free source has NFL prop prices.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

import polars as pl

from ..ingest.store import Store
from ..timeutil import UTC, iso
from . import lines, props

# The site's names for stats that sim.snapshot spells differently.
SITE = {"LONGREC": "LREC", "LONGRUSH": "LRUSH", "FGM": "FG"}


def short(x, n=4):
    return None if x is None or x != x else round(float(x), n)


def bucket_rows(b):
    return [[short(f), short(h), n] for _, _, n, f, h in b]


def stat_entry(stat, new, old, raw, line):
    s, o = props.summary(new, line), props.summary(old, line) if old is not None else None
    both = props.compare(new, old, line) if old is not None else None
    v = props.line_value(raw)
    # With both models present, scores are on the props they share, so they can be compared.
    return {"stat": SITE.get(stat, stat), "n": both["n"] if both else s["n"],
            "brier": {"sim": short(both["brier"] if both else s["brier"]), "old": short(both["brier_other"]) if both else None, "book": None},
            "crps": {"sim": short(both["crps"] if both else s["crps"], 3), "old": short(both["crps_other"], 3) if both else None},
            "inside": {"50": short(s["inside50"], 3), "80": short(s["inside80"], 3)}, "calibration": bucket_rows(s["calibration"]),
            "clv": v and {"n": v["n"], "toward": v["toward"], "away": v["away"], "move": short(v["move"], 3)}} if s else None


def build(rows=None, old=None, games=None, line="last", live=(), now=None, raw=None):
    """rows and old come from props.grade(), games from lines.grade(). If rows were pulled toward the book's lines, pass the
    untouched ones as raw: line movement can only be judged on projections that have not seen the later line. live holds the
    (season, week) pairs graded from projections published before kickoff."""
    out = {"schema": 1, "sample": False, "updated": iso(now or datetime.now(UTC)), "from": None, "to": None, "lines": line, "stats": [], "games": None, "weeks": []}
    if rows is not None:
        d = props.settled(rows, line)
        out["from"], out["to"] = (f"{x:%Y-%m-%d}" for x in (d["kickoff"].min(), d["kickoff"].max()))
        only = lambda x, s: x if s == "all" or x is None else x.filter(pl.col("stat") == s)
        out["stats"] = [e for s in ["all", *sorted(set(d["stat"]))] if (e := stat_entry(s, only(rows, s), only(old, s), only(rows if raw is None else raw, s), line))]
        for season, week in sorted(set(d.select("season", "week").iter_rows())):
            pick = (pl.col("season") == season) & (pl.col("week") == week)
            s, both = props.summary(rows.filter(pick), line), props.compare(rows.filter(pick), old.filter(pick), line) if old is not None else None
            out["weeks"].append({"season": season, "week": week, "n": both["n"] if both else s["n"], "brier": {"sim": short(both["brier"] if both else s["brier"]), "old": short(both["brier_other"]) if both else None}, "live": (season, week) in set(live)})
    if games is not None:
        s = lines.summary(games)
        side = lambda x: {"sim": short(x["sim"], 2), "line": short(x["line"], 2)}
        out["games"] = {"n": s["n"], "margin": side(s["margin"]), "total": side(s["total"]), "win_brier": {"sim": short(s["win"]["brier"]), "line": short(s["win"]["line_brier"])},
                        "ats": s["margin"]["record"], "ou": s["total"]["record"], "calibration": bucket_rows(s["win"]["calibration"])}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--props")
    ap.add_argument("--games", nargs="*")
    ap.add_argument("--line", choices=["last", "open"], default="last")
    ap.add_argument("--out", type=Path, default=Path("data/sim/record.json"))
    a = ap.parse_args()
    store, rows, old = Store(), None, None
    if a.props:
        mine = props.check(pl.read_parquet(a.props), store)
        seasons = sorted(set(mine.join(store.table("schedule").select("game_id", "season"), on="game_id")["season"]))
        truth, book = props.actuals(store, seasons), props.book_lines(store)
        rows, old = props.grade(mine, truth, book), props.grade(props.check(props.old_model(store), store), truth, book)
    games = lines.grade(pl.concat([pl.read_parquet(f) for f in a.games]), store) if a.games else None
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(build(rows, old, games, a.line), separators=(",", ":")))
    print(a.out, a.out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
