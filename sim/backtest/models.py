"""Does each league model beat a simpler one on a season it has not seen?

    python -m sim.backtest.models

Fits on plays public before each season and scores that season. Yes-or-no models use log loss per play, against one flat
rate (for run or pass, a rate by down and distance). Yardage and clock tables use CRPS, against one table for every play.
"""
from datetime import datetime
from multiprocessing import get_context

import numpy as np
import polars as pl

from ..ingest.store import Store
from ..models import league as lg
from ..models import situation as sit
from ..models.tables import Q, censored, points, rates
from ..timeutil import UTC

SEASONS = (2022, 2023, 2024, 2025, 2026)


def log_loss(p, hit):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -np.mean(np.where(hit, np.log(p), np.log(1 - p)))


def crps(rows, value):
    """Average CRPS of sorted samples, one row per play. Lower is better; it is in the units of the value."""
    rank = 2 * np.arange(1, Q + 1) - Q - 1
    return np.mean(np.abs(rows - value[:, None]).mean(1) - (rows * rank).sum(1) / Q ** 2)


def score(season):
    plays, at = Store().table("plays"), datetime(season, 9, 1, tzinfo=UTC)
    before = plays.filter((pl.col("as_of") <= at) & (pl.col("season") >= season - lg.SEASONS))
    p = lg.League(lg.fit(before, at))
    old, new = (lg.subsets(lg.label(x)) for x in (before, plays.filter(pl.col("season") == season)))
    out, hit = {}, lambda d, c: d[c].cast(pl.Float64).fill_null(0).to_numpy() == 1
    dd = lambda d: sit.down_distance(*lg.arrays(d, "down", "togo"))
    table = rates(dd(old["called"]), hit(old["called"], "pass"), sit.N_DOWN_DISTANCE)
    out["run or pass"] = log_loss(p.passes.predict(*lg.play_keys(new["called"])), hit(new["called"], "pass")), log_loss(table[dd(new["called"])], hit(new["called"], "pass"))
    for name, model, group, keys, col in (("sack", p.sack, "drop", lg.drop_keys, "sack"), ("scramble", p.scramble, "upright", lg.drop_keys, "qb_scramble"), ("throwaway", p.no_target, "thrown", lg.drop_keys, "no_target"),
                                          ("interception", p.intercept, "aimed", lg.throw_keys, "interception"), ("completion", p.complete, "unpicked", lg.throw_keys, "complete_pass")):
        out[name] = log_loss(model.predict(*keys(new[group])), hit(new[group], col)), log_loss(hit(old[group], col).mean(), hit(new[group], col))
    kicks = [x["snap"].filter((pl.col("play_type") == "field_goal") & (pl.col("yl") <= 52)) for x in (old, new)]
    good = [(k["field_goal_result"] == "made").to_numpy() for k in kicks]
    out["field goal"] = log_loss(p.make.predict(lg.kick_code(kicks[1]["yl"])), good[1]), log_loss(good[0].mean(), good[1])
    went = [f["play_type"].is_in(["pass", "run"]).to_numpy() for f in (old["fourth"], new["fourth"])]
    code = sit.fourth(*lg.arrays(new["fourth"], "qtr", "clock", "diff", "togo", "yl"))
    out["fourth-down go"] = log_loss(1 - p.fourth_punt[code] - p.fourth_field_goal[code], went[1]), log_loss(went[0].mean(), went[1])

    # Gains stop at the goal line, for the forecast and the real play alike.
    def gains(d, tab, code, flat, room, value):
        cut = lambda x: np.minimum(x, room[:, None])
        return crps(cut(tab[code].astype(float)), value), crps(cut(np.broadcast_to(flat.astype(float), (len(d), Q))), value)

    yl, togo, gain = lg.arrays(new["run"], "yl", "togo", "yards_gained")
    a, b = lg.arrays(old["run"], "yl", "yards_gained")
    out["run yards"] = gains(new["run"], p.run_yards, lg.run_code(yl, togo), censored(b, b < a), yl, gain)
    yl, air, gain = lg.arrays(new["caught"], "yl", "air_yards", "yards_gained")
    a, c, b = lg.arrays(old["caught"], "yl", "air_yards", "yards_gained")
    out["yards after catch"] = gains(new["caught"], p.after_catch, lg.catch_code(air, yl - air), censored(b - c, b < a), yl - air, gain - air)
    air = new["aimed"]["air_yards"].to_numpy()
    out["throw depth"] = crps(p.air[lg.air_cell(new["aimed"])].astype(float), air), crps(np.broadcast_to(points(old["aimed"]["air_yards"]).astype(float), (len(air), Q)), air)
    still = [x["moving"].filter(~pl.col("used_off") & ~pl.col("used_def")) for x in (old, new)]
    dt = still[1]["dt"].to_numpy()
    out["seconds between snaps"] = crps(p.dt[lg.moving_code(still[1])].astype(float), dt), crps(np.broadcast_to(points(still[0]["dt"]).astype(float), (len(dt), Q)), dt)
    return out


if __name__ == "__main__":
    with get_context("spawn").Pool(2) as pool:
        found = pool.map(score, SEASONS)
    print(f"{'':22}{'model':>8}{'simple':>8}{'better':>8}  seasons won of {len(SEASONS)}")
    for name in found[0]:
        ours, simple = (np.array([f[name][i] for f in found]) for i in (0, 1))
        print(f"{name:22}{ours.mean():8.4f}{simple.mean():8.4f}{100 * (1 - ours.mean() / simple.mean()):7.1f}%  {(ours < simple).sum()}")
