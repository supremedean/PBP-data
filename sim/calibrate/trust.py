"""The final calibration step for player props: how far to believe the simulator when it disagrees with the book.

    python -m sim.calibrate.trust projections_2026.parquet    # refit on a season's projections and save

At the book's own line the raw chances are too confident: disagreements are right far less often than they claim. Two numbers
fitted on finished props fix that. Each prop with a line has its whole distribution slid until its chance of going over that
line is the corrected one, so the chart, the ranges and every other line still agree. Props without a line stay as simulated.
"""
import json
import sys
from pathlib import Path

import numpy as np
import polars as pl

from . import distribution as ds

PATH = Path(__file__).resolve().parents[1] / "params" / "trust.json"


def load(path=PATH):
    return json.loads(path.read_text())


def apply(low, probs, line, settings):
    """(low, probs) after the correction. `line` is the book's current line, or None."""
    if line is None:
        return low, probs
    return ds.toward_line(low, np.asarray(probs, float), line, settings["lift"], settings["trust"])


def refit(projections, store, before=None):
    """Fits on every graded prop whose game kicked off before `before`, a UTC time. None means all of them."""
    from ..backtest.props import actuals, book_lines, check, grade, settled

    check(projections, store)
    rows = grade(projections, actuals(store, sorted(set(projections["game_id"].str.slice(0, 4).cast(pl.Int32)))), book_lines(store))
    if before is not None:
        rows = rows.filter(pl.col("kickoff") < before)
    d = settled(rows, "last")
    lift, trust = ds.fit_trust(d["p_last"], d["hit"])
    return {"lift": round(float(lift), 4), "trust": round(float(trust), 4), "props": len(d), "last_kickoff": rows["kickoff"].max().isoformat()}


if __name__ == "__main__":
    from ..ingest.store import Store

    found = refit(pl.read_parquet(sys.argv[1]), Store())
    PATH.write_text(json.dumps(found, indent=1) + "\n")
    print(found)
