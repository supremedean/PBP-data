"""Grades projections against DraftKings' last listed lines and prices, next to the site's current NBA model.

    python -m nba.grade nba/cache/test_2027.parquet

The same props are used for everyone: players who got on court, with a line and both prices, that both models projected.
Chances are "over, leaving pushes out". The book's own chance is its price with the margin removed.
"""
import io
import subprocess
import sys

import numpy as np
import polars as pl

from sim.calibrate.distribution import logit, sigmoid

from .project import TOP


def chance_over(probs, line):
    v = np.arange(TOP + 1)
    above, under = probs[:, v > line].sum(1), probs[:, v < line].sum(1)
    return above / np.maximum(above + under, 1e-9)


def join(rows):
    out = subprocess.run(["node", "nba/old_model.mjs"], capture_output=True, text=True, check=True).stdout
    book = pl.read_ndjson(io.StringIO(out), infer_schema_length=None).with_columns(pl.col("game_id").cast(pl.Int32))
    d = book.join(rows.select("game_id", "name", "stat", "tip", "mean", "sim_minutes", "probs", pl.col("actual").alias("check")), on=["game_id", "name", "stat"], how="inner")
    p = np.array(d["probs"].to_list())
    line = d["line"].to_numpy()
    new = np.empty(len(d))
    for x in np.unique(line):
        new[line == x] = chance_over(p[line == x], x)
    d = d.drop("probs").with_columns(new=pl.Series(new), hit=(pl.col("actual") > pl.col("line")).cast(pl.Float64))
    return d.filter(pl.col("actual") != pl.col("line"), pl.col("book").is_not_null()), len(book)


def trusted(d, column):
    """Pulls each chance toward the book's, with the amount learned only from earlier days."""
    d = d.with_columns(day=pl.col("tip").dt.convert_time_zone("America/New_York").dt.date()).sort("tip")
    out, day = np.full(len(d), np.nan), d["day"].to_numpy()
    x, b, y = logit(d[column].to_numpy()), logit(d["book"].to_numpy()), d["hit"].to_numpy()
    weight = 0.
    for k in np.unique(day):
        past, now = day < k, day == k
        if past.sum() > 1500:
            weight = fit_weight(x[past] - b[past], b[past], y[past])
        out[now] = sigmoid(b[now] + weight * (x[now] - b[now]))
    return d.with_columns(pl.Series(column + "_trusted", out)), weight


def fit_weight(gap, base, y):
    """One number: how far to move from the book toward the model. 0 keeps the book's chance, 1 takes the model's."""
    w = 0.
    for _ in range(20):
        p = sigmoid(base + w * gap)
        w += ((y - p) @ gap) / max(1e-9, (gap * gap) @ (p * (1 - p)))
    return float(np.clip(w, 0, 1))


def z(d, a, b):
    """How sure we are that `a` scores better than `b`: below -2 is real. Props in one game move together, so games are the unit."""
    s = d.group_by("game_id").agg(((pl.col(a) - pl.col("hit")) ** 2 - (pl.col(b) - pl.col("hit")) ** 2).sum().alias("s"))["s"]
    return float(s.sum() / (np.sqrt(len(s)) * s.std()))


def show(d):
    brier = lambda c: ((pl.col(c) - pl.col("hit")) ** 2).mean()
    names = [c for c in ("new", "old", "book", "new_trusted") if c in d.columns]
    table = d.group_by("stat").agg(pl.len().alias("n"), pl.col("hit").mean().alias("overs"), *[brier(c).alias(c) for c in names]).sort("n", descending=True)
    print(pl.concat([table, d.select(pl.lit("ALL").alias("stat"), pl.len().alias("n"), pl.col("hit").mean().alias("overs"), *[brier(c).alias(c) for c in names])]).with_columns(pl.col(pl.Float64).round(4)))
    print("new against old z %.1f, new against book z %.1f" % (z(d, "new", "old"), z(d, "new", "book")))
    for c in names:
        t = d.with_columns(b=(pl.col(c) * 10).floor().clip(0, 9)).group_by("b").agg(pl.len().alias("n"), pl.col(c).mean().alias("said"), pl.col("hit").mean().alias("was")).sort("b").filter(pl.col("n") >= 100)
        print(c, " ".join(f"{s:.2f}>{w:.2f}({n})" for _, n, s, w in t.iter_rows()))
    pay = lambda a: pl.when(pl.col(a) > 0).then(pl.col(a) / 100).otherwise(-100 / pl.col(a))
    for c in names:
        if c == "book":
            continue
        gap = pl.col(c) - pl.col("book")
        bets = d.with_columns(gap=gap, win=pl.when(gap > 0).then(pl.col("hit")).otherwise(1 - pl.col("hit")), pays=pl.when(gap > 0).then(pay("over")).otherwise(pay("under"))).with_columns(profit=pl.col("win") * (pl.col("pays") + 1) - 1)
        print(c, "return per bet by gap to the book:", " ".join(f">{x:.0%}: {b['profit'].mean():+.3f} ({len(b)})" for x in (0, .05, .1, .15) if len(b := bets.filter(pl.col("gap").abs() > x)) > 50))


def main():
    rows = pl.read_parquet(sys.argv[1])
    d, listed = join(rows)
    print(listed, "lines on players who played;", len(d), "with prices, no push and a simulation;", d["old"].is_not_null().sum(), "of them also projected by the current model")
    print("box scores disagree on", d.filter(pl.col("actual") != pl.col("check")).height)
    d, w = trusted(d, "new")
    print("share of the gap to the book worth believing:", round(w, 3))
    pl.Config.set_tbl_rows(20); pl.Config.set_tbl_cols(12); pl.Config.set_tbl_width_chars(160)
    show(d.filter(pl.col("old").is_not_null()))


if __name__ == "__main__":
    main()
