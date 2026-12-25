"""Grades simulated scores against closing spreads, totals and moneylines.

    python -m sim.backtest.lines sim/cache/backtest/market/scores_market_*.parquet

A score file has one row per game: game_id, season, week, as_of, home, away, where home and away list the score of every sim.
"""
import argparse

import numpy as np
import polars as pl

from ..calibrate import distribution as ds
from ..ingest.store import Store
from .scoring import brier, buckets, log_loss


def chance(price):
    """What an American price says before the book's cut is taken out."""
    price = np.asarray(price, float)
    return np.where(price < 0, np.abs(price), 100) / (100 + np.abs(price))


def fair(a, b):
    """Two-way price without the book's cut, shared evenly."""
    x, y = chance(a), chance(b)
    return x / (x + y)


def grade(scores, store):
    """One row per finished game: what was simulated, what happened, and what the closing line said."""
    late = scores.join(store.table("schedule").select("game_id", "kickoff"), on="game_id", how="left").filter(pl.col("kickoff").is_null() | pl.col("as_of").is_null() | (pl.col("as_of") >= pl.col("kickoff")))
    if len(late):
        raise ValueError(f"{len(late)} games were not simulated from before kickoff, such as {late['game_id'][0]}")
    d = scores.join(store.table("results").select("game_id", "home_score", "away_score"), on="game_id").join(store.table("lines").drop("as_of"), on="game_id", how="left").sort("game_id")
    out = []
    for r in d.iter_rows(named=True):
        home, away = np.array(r["home"]), np.array(r["away"])
        row = {"win": float((home > away).mean() + (home == away).mean() / 2)}
        for name, x, real, line in (("margin", home - away, r["home_score"] - r["away_score"], r["spread_line"]), ("total", home + away, r["home_score"] + r["away_score"], r["total_line"])):
            low, p = ds.from_sims(np.rint(x).astype(int))
            row |= {name: float(x.mean()), f"{name}_median": float(np.median(x)), f"{name}_sd": float(x.std()), f"{name}_real": real, f"{name}_below": ds.at_most(low, p, real - 1), f"{name}_through": ds.at_most(low, p, real),
                    f"{name}_crps": ds.crps(low, p, real), f"{name}_over": None if line is None else ds.over(low, p, line)}
        out.append(row)
    d = pl.concat([d.drop("home", "away"), pl.DataFrame(out, infer_schema_length=None)], how="horizontal")
    price = d["home_moneyline"].is_not_null() & d["away_moneyline"].is_not_null()
    return d.with_columns(pl.when(price).then(pl.Series(fair(d["home_moneyline"].fill_null(100), d["away_moneyline"].fill_null(100)))).alias("line_win"))


def record(d, name, line):
    """Won, lost, pushed when always taking the side of the line the simulator likes better."""
    x = d.filter(pl.col(line).is_not_null() & (pl.col(f"{name}_over") != 0.5))
    over, real, book = x[f"{name}_over"].to_numpy() > 0.5, x[f"{name}_real"].to_numpy(), x[line].to_numpy()
    push = real == book
    won = ((real > book) == over) & ~push
    return [int(won.sum()), int((~won & ~push).sum()), int(push.sum())]


def summary(d):
    out = {"n": len(d)}
    for name, line in (("margin", "spread_line"), ("total", "total_line")):
        real, a, b = d[f"{name}_real"], d[f"{name}_below"].to_numpy(), d[f"{name}_through"].to_numpy()
        settled = d.filter(pl.col(line).is_not_null() & (pl.col(line) != pl.col(f"{name}_real")))
        p, hit = settled[f"{name}_over"].to_numpy(), (settled[f"{name}_real"] > settled[line]).to_numpy()
        out[name] = {"sim": (d[f"{name}_median"] - real).abs().mean(), "line": (d[line] - real).abs().mean(), "sim_rmse": ((d[name] - real) ** 2).mean() ** 0.5, "line_rmse": ((d[line] - real) ** 2).mean() ** 0.5,
                     "crps": d[f"{name}_crps"].mean(), "bias": (real - d[name]).mean(), "mean_less_line": (d[name] - d[line]).mean(), "mean_less_median": (d[name] - d[f"{name}_median"]).mean(),
                     "inside50": float(ds.inside(a, b, 0.25, 0.75).mean()), "inside80": float(ds.inside(a, b, 0.1, 0.9).mean()), "sd": d[f"{name}_sd"].mean(),
                     "over_brier": brier(p, hit), "over": float(hit.mean()), "forecast_over": float(p.mean()), "record": record(d, name, line)}
    decided = d.filter(pl.col("margin_real") != 0)
    won = (decided["margin_real"] > 0).to_numpy()
    out["win"] = {"brier": brier(decided["win"], won), "log_loss": log_loss(decided["win"], won), "calibration": buckets(decided["win"], won)}
    priced = decided.filter(pl.col("line_win").is_not_null())
    won = (priced["margin_real"] > 0).to_numpy()
    out["win"] |= {"line_brier": brier(priced["line_win"], won), "line_log_loss": log_loss(priced["line_win"], won), "line_gap": (priced["win"] - priced["line_win"]).abs().mean()} if len(priced) else {"line_brier": None, "line_log_loss": None, "line_gap": None}
    return out


def show(d, label):
    s = summary(d)
    print(f"\n{label}: {s['n']} games")
    for name in ("margin", "total"):
        v = s[name]
        print(f"  {name:7} miss {v['sim']:.2f} (line {v['line']:.2f})  RMSE {v['sim_rmse']:.2f} ({v['line_rmse']:.2f})  CRPS {v['crps']:.2f}  real minus sim {v['bias']:+.2f}  sim minus line {v['mean_less_line']:+.2f}  mean minus median {v['mean_less_median']:+.2f}")
        print(f"          in 50% range {v['inside50']:.3f}  in 80% range {v['inside80']:.3f}  over the line {v['over']:.3f} (forecast {v['forecast_over']:.3f}), Brier {v['over_brier']:.4f}, picks {'-'.join(map(str, v['record']))}")
    w = s["win"]
    print(f"  win     Brier {w['brier']:.4f} (moneyline {w['line_brier']:.4f})  log loss {w['log_loss']:.4f} ({w['line_log_loss']:.4f})  average gap to the moneyline {100 * w['line_gap']:.1f} points")
    print("          " + "  ".join(f"{f:.2f}:{h:.2f} ({n})" for _, _, n, f, h in w["calibration"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    d = grade(pl.concat([pl.read_parquet(f) for f in a.files]), Store())
    for label, pick in [(str(s), pl.col("season") == s) for s in sorted(set(d["season"]))] + [("2021 to 2023", pl.col("season") <= 2023), ("2024 to 2026", pl.col("season") >= 2024)]:
        if len(x := d.filter(pick)):
            show(x, label)


if __name__ == "__main__":
    main()
