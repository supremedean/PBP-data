"""The final calibration step for player props: how far to believe the simulator when it disagrees with the book.

    python -m sim.calibrate.trust projections_2026.parquet    # refit on a season's projections and save

At the book's own line the raw chances are too confident: disagreements are right far less often than they claim. Two numbers fitted on finished props
fix that, with a second pair for the props in sim/priced.py: there the book moves the price more than the line, so the line says less and the
simulator is worth more next to it. When both of its prices are known, such a prop is pulled toward the fair chance in them instead of toward even,
with a third pair ("price") that was fitted once and that the weekly refit leaves alone. Each prop with a line has its whole distribution slid until
its chance of going over that line is the corrected one, so the chart, the ranges and every other line still agree. Props without a line stay as
simulated.
"""
import json
import sys
from pathlib import Path

import numpy as np
import polars as pl

from . import distribution as ds
from ..priced import PRICED, chance, numbers

PATH = Path(__file__).resolve().parents[1] / "params" / "trust.json"


def load(path=PATH):
    return json.loads(path.read_text())


def apply(low, probs, line, settings, stat, price=None):
    """(low, probs) after the correction. `line` is the book's current line, or None. `price` is its [over, under] in American odds, or None."""
    if line is None:
        return low, probs
    book = chance(settings, stat, price)
    pull = numbers(settings, stat) if book is None else (settings["price"]["lift"], settings["price"]["trust"], book)
    return ds.toward_line(low, np.asarray(probs, float), line, *pull)


def fit(p, hit, stat):
    """{"lift", "trust", "priced": {"lift", "trust"}} from finished props: the chance of the over before the correction, whether it came true, and the stat."""
    p, hit, priced = np.asarray(p, float), np.asarray(hit, float), np.isin(np.asarray(stat), PRICED)
    pair = lambda use: dict(zip(("lift", "trust"), (round(float(v), 4) for v in ds.fit_trust(p[use], hit[use])))) if use.any() else {"lift": 0.0, "trust": 0.0}
    return {**pair(~priced), "priced": pair(priced)}


def refit(projections, store, before=None):
    """Fits on every graded prop whose game kicked off before `before`, a UTC time. None means all of them."""
    from ..backtest.props import actuals, book_lines, check, grade, settled

    check(projections, store)
    rows = grade(projections, actuals(store, sorted(set(projections["game_id"].str.slice(0, 4).cast(pl.Int32)))), book_lines(store))
    if before is not None:
        rows = rows.filter(pl.col("kickoff") < before)
    d = settled(rows, "last")
    return {**fit(d["p_last"], d["hit"], d["stat"]), "props": len(d), "last_kickoff": rows["kickoff"].max().isoformat()}


if __name__ == "__main__":
    from ..ingest.store import Store

    found = {**refit(pl.read_parquet(sys.argv[1]), Store()), "price": load()["price"]}
    PATH.write_text(json.dumps(found, indent=1) + "\n")
    print(found)
