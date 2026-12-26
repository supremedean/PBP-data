"""How would the Best plays tab have done? Replays the season's props the way the tab picks them.

    python -m sim.backtest.plays projections_2026.parquet [--out data/sim/plays.json]

Two questions. Did the biggest gaps between the simulator and the book win? And did players projected well above their season
average beat that average, and the book's line? Both use the simulator's own numbers, before
the pull toward the book, as the tab does. Projection files are described in sim.backtest.props. nba/plays.py asks the
same of the NBA with `summary`. The page's rules are in sim-page.js (`above` and `gaps`); keep the numbers here the same.
"""
import argparse
import json
from pathlib import Path

import polars as pl

from ..priced import PRICED

PICKS = 10     # biggest gaps kept for each day, one per player
GAMES = 3      # games a player needs before his average means something
ABOVE = 0.10   # how far over his average a projection has to be
FLOOR = {"PASSY": 100.0, "RUSHY": 15.0, "RECY": 15.0, "REC": 1.5, "PTS": 8.0, "REB": 3.0, "AST": 2.0, "3PM": 1.0, "PRA": 12.0}  # averages worth listing
LISTED = ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "FGM", "KPTS", "TD"]  # props on the page
c = pl.col


def before(results):
    """Adds `games` and `average`, this season's before each game, to rows of player, stat, tip and value."""
    n = pl.int_range(pl.len())
    return results.sort("tip").with_columns(n.over("player", "stat").alias("games"), ((c("value").cum_sum() - c("value")) / n).over("player", "stat").alias("average"))


def summary(props, results):
    """props: player, stat, tip, sim and book (chances of the over, pushes left out), hit, and optionally the profit on 1 for each side as
    `gain_over` and `gain_under`. results: player, stat, tip, value, mean (the projection) and line, for every player who played."""
    rate = lambda d, col="won": [len(d), round(d[col].mean(), 4) if len(d) else None]
    d = props.with_columns(gap=(c("sim") - c("book")).abs(), over=c("sim") > c("book"), day=c("tip").dt.convert_time_zone("America/New_York").dt.date()).with_columns(won=c("over") == c("hit"))
    d = d.sort("gap", descending=True, maintain_order=True).unique(["day", "player"], keep="first", maintain_order=True).group_by("day", maintain_order=True).head(PICKS)
    edges = {"days": d["day"].n_unique(), "all": rate(d), "over": rate(d.filter("over")), "under": rate(d.filter(~c("over")))}
    if "gain_over" in d.columns:
        g = d.select(pl.when("over").then("gain_over").otherwise("gain_under"))["gain_over"]
        error = 1.96 * g.std() / len(g) ** .5
        edges |= {"got": round(g.mean(), 4), "range": [round(g.mean() - error, 4), round(g.mean() + error, 4)]}
    x = before(results).filter((c("games") >= GAMES) & (c("average") >= c("stat").replace_strict(FLOOR, default=1e9)))
    up, lined = x.filter(c("mean") >= (1 + ABOVE) * c("average")), x.filter(c("line").is_not_null() & (c("line") != c("value"))).with_columns(won=c("value") > c("line"))
    up_lined = lined.filter(c("mean") >= (1 + ABOVE) * c("average"))
    return {"schema": 1, "from": str(d["day"].min()), "to": str(d["day"].max()), "edges": edges,
            "above": {"beat": rate(up.with_columns(won=c("value") > c("average"))), "rest": rate(x.filter(c("mean") < (1 + ABOVE) * c("average")).with_columns(won=c("value") > c("average"))), "line": rate(up_lined), "every": rate(lined)}}


def save(found, out):
    Path(out).write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(found, indent=1))


def main():
    from ..ingest.store import Store
    from .props import actuals, book_lines, check, grade, settled
    ap = argparse.ArgumentParser()
    ap.add_argument("projections")
    ap.add_argument("--out", default="data/sim/plays.json")
    a = ap.parse_args()
    store = Store()
    projections = check(pl.read_parquet(a.projections).filter(c("stat").is_in(LISTED)), store)
    truth = actuals(store, sorted(set(projections["game_id"].str.slice(0, 4).cast(pl.Int32))))
    rows = grade(projections, truth, book_lines(store))
    props = settled(rows).filter(~c("stat").is_in(PRICED)).select(c("gsis_id").alias("player"), "stat", c("kickoff").alias("tip"), c("p_last").alias("sim"), pl.lit(.5).alias("book"), "hit")
    shown = rows.select("game_id", "gsis_id", "stat", "mean", c("last").alias("line"))
    results = truth.join(shown, on=["game_id", "gsis_id", "stat"], how="left").select(c("gsis_id").alias("player"), "stat", c("kickoff").alias("tip"), c("value").cast(pl.Float64), "mean", "line")
    save(summary(props, results), a.out)


if __name__ == "__main__":
    main()
