"""How would the NBA's Best plays tab have done? The rules and the summary are in sim/backtest/plays.py.

    python -m nba.backtest 2027 --sims 1000 --out nba/cache/test_2027.parquet
    python -m nba.plays nba/cache/test_2027.parquet      # writes data/sim-nba/plays.json
"""
import sys

import polars as pl

from sim.backtest.plays import save, summary

from . import grade


def main(file, out="data/sim-nba/plays.json"):
    rows, c = pl.read_parquet(file), pl.col
    d = grade.join(rows)[0]
    pay = lambda a: pl.when(c(a) > 0).then(c(a) / 100).otherwise(-100 / c(a))
    props = d.select(c("name").alias("player"), "stat", "tip", c("new").alias("sim"), "book", (c("hit") == 1).alias("hit"),
                     (c("hit") * (pay("over") + 1) - 1).alias("gain_over"), ((1 - c("hit")) * (pay("under") + 1) - 1).alias("gain_under"))
    results = rows.join(d.select("game_id", "name", "stat", "line"), on=["game_id", "name", "stat"], how="left").select(c("name").alias("player"), "stat", "tip", c("actual").cast(pl.Float64).alias("value"), "mean", "line")
    save(summary(props, results), out)


if __name__ == "__main__":
    main(*sys.argv[1:])
