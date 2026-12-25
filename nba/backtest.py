"""Replays past games with only what was known before each one, and grades the results.

    python -m nba.backtest 2026 --every 4      # quick look at a quarter of a season
    python -m nba.backtest 2027 --sims 2000 --out nba/cache/test_2027.parquet
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
import polars as pl

from . import features, players
from .engine import B, BOX, Noise
from .project import PROPS, TOP, distributions, simulate

BATCH = 24


def actual(row, stat):
    v = {"PTS": 2 * row["two_m"] + 3 * row["three_m"] + row["ftm"], "REB": row["orb"] + row["drb"], "AST": row["ast"], "3PM": row["three_m"], "STL": row["stl"], "BLK": row["blk"]}
    return int(sum(v[x] for x in PROPS[stat]))


def one(job):
    games, p, seed, sims, kw = job
    sim, who = simulate(games, p, seed, sims, **kw)
    rows, scores = [], []
    for i, j, k, r in who:
        game = games[i][0]
        if r["minutes"] <= 0:
            continue
        dist, box = distributions(sim, i, j, k)
        if not dist:
            continue
        sec = box[:, B["SEC"]] / 60
        for stat, probs in dist.items():
            y = actual(r, stat)
            c = np.cumsum(probs)
            rows.append({"game_id": game["game_id"], "tip": game["tip"], "name": r["name"], "player": r["player"], "stat": stat, "actual": y, "mean": float(probs @ np.arange(TOP + 1)),
                         "crps": float(((c - (np.arange(TOP + 1) >= y)) ** 2).sum()), "below": float(c[y - 1]) if y else 0., "at": float(c[min(y, TOP)]),
                         "minutes": r["minutes"], "sim_minutes": float(sec.mean()), "sd_minutes": float(sec.std()), "probs": probs.astype(np.float32).tolist()})
    for i, (game, _, _) in enumerate(games):
        x = sim.score[i * sims:(i + 1) * sims]
        scores.append({"game_id": game["game_id"], "tip": game["tip"], "home": float(x[:, 0].mean()), "away": float(x[:, 1].mean()), "margin_sd": float((x[:, 0] - x[:, 1]).std()), "total_sd": float(x.sum(1).std()),
                       "win": float((x[:, 0] > x[:, 1]).mean()), "overtime": float((sim.quarters[i * sims:(i + 1) * sims, 4].sum(1) > 0).mean()),
                       "actual_home": game["home_score"], "actual_away": game["away_score"], "spread": game["spread"], "total": game["total"]})
    return rows, scores, sim.box.sum(2).mean((0, 1))


def named(x):
    """The game with its real starting five filled in."""
    game, sides, context = x
    return game, [(t, rows, [f | {"first": float(bool(r["starter"]))} for r, f in zip(rows, feats)]) for t, rows, feats in sides], context


def replay(games, p, sims=400, seed=7, workers=4, **kw):
    jobs = [(games[i:i + BATCH], p, seed + i, sims, kw) for i in range(0, len(games), BATCH)]
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as ex:
        out = list(ex.map(one, jobs))
    return pl.DataFrame([r for x in out for r in x[0]]), pl.DataFrame([r for x in out for r in x[1]], infer_schema_length=None), np.average([x[2] for x in out], axis=0, weights=[len(j[0]) for j in jobs])


def league(games):
    """Real averages per team in the same games."""
    out = np.zeros(len(BOX))
    for _, sides, _ in games:
        for _, rows, _ in sides:
            v = {s: sum(r[s] for r in rows) for s in features.STATS}
            out += [2 * v["two_m"] + 3 * v["three_m"] + v["ftm"], v["orb"] + v["drb"], v["ast"], v["three_m"], v["stl"], v["blk"], v["tov"], v["pf"], v["orb"], v["two_a"] + v["three_a"],
                    v["two_m"] + v["three_m"], v["three_a"], v["fta"], v["ftm"], 60 * sum(r["minutes"] for r in rows)]
    return out / len(games) / 2


def report(rows, scores, floor=12):
    """Accuracy by prop for players expected to play at least `floor` minutes."""
    d = rows.filter(pl.col("sim_minutes") >= floor)
    # Counts are lumpy, so a result on the edge of a range counts for the part of it that falls inside.
    def inside(lo, hi):
        size = pl.max_horizontal(pl.col("at") - pl.col("below"), 1e-9)
        return ((pl.min_horizontal("at", pl.lit(hi)) - pl.max_horizontal("below", pl.lit(lo))).clip(0) / size).mean()
    table = d.group_by("stat", maintain_order=True).agg(pl.len().alias("n"), (pl.col("mean") - pl.col("actual")).mean().round(3).alias("bias"), pl.col("actual").mean().round(2).alias("actual"),
        (pl.col("mean") - pl.col("actual")).abs().mean().round(3).alias("miss"), pl.col("crps").mean().round(4), inside(.1, .9).round(3).alias("in80"), inside(.25, .75).round(3).alias("in50"))
    s = scores.drop_nulls(["spread", "total"]).with_columns(m=pl.col("actual_home") - pl.col("actual_away"), t=pl.col("actual_home") + pl.col("actual_away"))
    games = s.select(pl.len().alias("games"), (pl.col("home") - pl.col("away") - pl.col("m")).abs().mean().alias("margin miss"), (pl.col("m") + pl.col("spread")).abs().mean().alias("line"),
                     (pl.col("home") + pl.col("away") - pl.col("t")).abs().mean().alias("total miss"), (pl.col("t") - pl.col("total")).abs().mean().alias("line total"),
                     pl.col("margin_sd").mean(), (pl.col("m") + pl.col("spread")).std().alias("real margin sd"), pl.col("total_sd").mean(), (pl.col("t") - pl.col("total")).std().alias("real total sd"),
                     pl.col("overtime").mean(), ((pl.col("win") - (pl.col("m") > 0)) ** 2).mean().alias("win brier"))
    return table, games


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("season", type=int)
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--sims", type=int, default=400)
    ap.add_argument("--lineups", action="store_true", help="as if run after both starting lineups were announced, about 30 minutes before tip")
    ap.add_argument("--out")
    a = ap.parse_args()
    p = players.params()
    games = [x for x in features.walk(range(a.season - 2, a.season + 1), a.season)][::a.every]
    if a.lineups:
        games = [named(x) for x in games]
    rows, scores, sim = replay(games, p, a.sims)
    real = league(games)
    pl.Config.set_tbl_rows(40); pl.Config.set_tbl_cols(20); pl.Config.set_tbl_width_chars(200)
    print("  ".join(f"{b} {x:.2f}/{y:.2f}" for b, x, y in zip(BOX, sim, real)))
    table, g = report(rows, scores)
    print(table); print(json.dumps({k: round(v, 3) for k, v in g.to_dicts()[0].items()}))
    d = rows.filter(pl.col("stat") == "PTS")
    print("minutes miss", round((d["minutes"] - d["sim_minutes"]).abs().mean(), 3), "bias", round((d["sim_minutes"] - d["minutes"]).mean(), 3))
    if a.out:
        rows.write_parquet(a.out); scores.write_parquet(a.out.replace(".parquet", "_scores.parquet"))


if __name__ == "__main__":
    main()
