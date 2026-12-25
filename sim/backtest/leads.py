"""Do simulated leads grow like real ones? Fits PULL in engine/game.py.

    python -m sim.backtest.leads [--seasons 2021 2022 2023] [--weeks 4 8 12 16] [--pulls 0 0.3 0.5] [--sims 200]

For each quarter after the first it asks how the margin moves next for each point of margin so far, with the closing spread held fixed.
Real games come from the play-by-play, simulated ones from the full engine aimed at the closing line.
"""
import argparse
from datetime import timedelta
from multiprocessing import get_context

import numpy as np
import polars as pl

from ..engine import game as gm
from ..ingest.store import Store
from ..project import Models


def real(plays, seasons):
    """Home margin at the end of each quarter and at the end of the game, by game_id."""
    d = plays.filter(pl.col("season").is_in(seasons) & (pl.col("week") <= 18)).sort("game_id", "order_sequence").drop_nulls("home_score")
    so_far = [(pl.col("total_home_score").filter(pl.col("qtr") <= q).max() - pl.col("total_away_score").filter(pl.col("qtr") <= q).max()).alias(f"q{q}") for q in (1, 2, 3)]
    return d.group_by("game_id").agg(*so_far, (pl.col("home_score").first() - pl.col("away_score").first()).alias("q4")).drop_nulls().sort("game_id")


def simulated(game, log):
    """The same four margins for every sim."""
    out, order = np.zeros((4, game.n)), np.lexsort((log["step"], log["sim"]))
    sim, qtr, margin = log["sim"][order], log["qtr"][order], (log["home"].astype(int) - log["away"])[order]
    for q in range(4):
        use = qtr <= q + 1 if q < 3 else qtr > 0
        s = sim[use]
        last = np.r_[s[1:] != s[:-1], True]
        out[q, s[last]] = margin[use][last]
    return out


def growth(margins, line):
    """Spread of the margin around the line after each quarter, and the next quarter's move per point of margin with its standard error."""
    x = np.c_[np.ones(len(line)), line]
    spread = [float((m - x @ np.linalg.lstsq(x, m, rcond=None)[0]).std()) for m in margins]
    moves = []
    for now, then in zip(margins[:-1], margins[1:]):
        z = np.c_[x, now]
        c = np.linalg.lstsq(z, then - now, rcond=None)[0]
        left = then - now - z @ c
        moves.append((float(c[2]), float(np.sqrt(left.var() * np.linalg.inv(z.T @ z)[2, 2]))))
    return spread, moves


def week(job):
    """One week's busiest kickoff slot, once for each pull."""
    season, number, pulls, sims = job
    store = Store()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number)).join(store.table("lines").drop_nulls("spread_line").select("game_id", "spread_line"), on="game_id").sort("game_id")
    games = games.filter(pl.col("kickoff") == pl.col("kickoff").mode().min()).to_dicts()
    view = store.view(games[0]["kickoff"] - timedelta(seconds=1))
    models, line, out = Models(view, season), np.repeat([g["spread_line"] for g in games], sims).astype(float), {}
    for pull in pulls:
        gm.PULL = pull
        s = models.prepare(view, games, sims, season * 100 + number)
        game = gm.Game(models.league, sims * len(games), season * 100 + number, shifts=s.shifts, cast=s.cast)
        out[pull] = simulated(game, game.play()), line
    return out


def show(label, spread, moves):
    print(f"{label:16} spread around the line " + " ".join(f"{v:6.2f}" for v in spread) + "   next quarter per point " + " ".join(f"{m:+.3f} ({e:.3f})" for m, e in moves))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs="+", default=[2021, 2022, 2023])
    ap.add_argument("--weeks", type=int, nargs="+", default=[4, 8, 12, 16])
    ap.add_argument("--pulls", type=float, nargs="+", default=[0.0, 0.3, 0.5])
    ap.add_argument("--sims", type=int, default=200)
    a = ap.parse_args()
    from ..ingest import nflverse
    names = ["game_id", "season", "week", "order_sequence", "qtr", "total_home_score", "total_away_score", "home_score", "away_score", "spread_line"]
    plays = pl.concat([pl.read_parquet(nflverse.RAW / f"pbp_{s}.parquet", columns=names) for s in a.seasons], how="vertical_relaxed")
    d = real(plays, a.seasons).join(plays.group_by("game_id").agg(pl.col("spread_line").first()), on="game_id").drop_nulls()
    target = growth([d[f"q{q}"].to_numpy().astype(float) for q in (1, 2, 3, 4)], d["spread_line"].to_numpy().astype(float))
    show(f"real, {len(d)} games", *target)
    with get_context("spawn").Pool(4) as pool:
        done = pool.map(week, [(s, w, a.pulls, a.sims) for s in a.seasons for w in a.weeks], chunksize=1)
    late = []
    for pull in a.pulls:
        spread, moves = growth(np.concatenate([o[pull][0] for o in done], 1), np.concatenate([o[pull][1] for o in done]))
        show(f"pull {pull}", spread, moves)
        late.append(moves[-1][0])
    if len(a.pulls) > 1:
        slope, start = np.polyfit(a.pulls, late, 1)
        print(f"pull that gives the real fourth quarter: {(target[1][-1][0] - start) / slope:.2f} (standard error {target[1][-1][1] / abs(slope):.2f})")


if __name__ == "__main__":
    main()
