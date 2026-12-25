"""Does it help to know what a defense gives up by position and by depth of throw, beyond how good it is overall?

    python -m sim.backtest.funnel      # after sim.backtest.tune

Three questions, each scored week by week from earlier games only, with settings chosen on 2021 to 2023:
    targets       does the defense change who gets the ball, on top of the offense's own habits?
    completions   is a defense (or offense) unusually good or bad against one position, or short or deep, beyond its overall rating?
    after catch   the same for yards after the catch
"""
import json
from datetime import datetime
from multiprocessing import get_context

import numpy as np
import polars as pl

from ..ingest.store import Store
from ..models import league as lg
from ..models.tables import Q
from ..models.teams import SETTINGS, Effects, rank
from ..timeutil import UTC
from .scheme import ratio
from .tune import CACHE, CHECK, LAST, PULL, TUNE

GROUPS = {"RB": pl.col("spot") == "RB", "TE": pl.col("spot") == "TE", "WR": pl.col("spot") == "WR", "short": pl.col("air_yards") < 10, "deep": pl.col("air_yards") >= 10}
KEYS = ["game_id", "posteam", "defteam"]


def prepare(season):
    """Leftovers by group, against a league model fitted before the season."""
    store = Store()
    plays, at = store.table("plays"), datetime(season, 9, 1, tzinfo=UTC)
    p = lg.League(lg.fit(plays.filter(pl.col("as_of") <= at), at))
    plays = plays.filter(pl.col("season").is_between(season - lg.SEASONS, season))
    spots = store.table("rosters").group_by("season", pl.col("gsis_id").alias("receiver_player_id")).agg(pl.col("position").replace({"FB": "RB", "HB": "RB"}).mode().sort().first().alias("spot"))
    sub = {k: v.join(spots, on=["season", "receiver_player_id"], how="left", maintain_order="left") for k, v in lg.subsets(lg.label(plays)).items() if k in ("aimed", "unpicked", "caught")}
    aimed, open_, caught = sub["aimed"], sub["unpicked"], sub["caught"]
    chance = p.complete.predict(*lg.throw_keys(open_))
    yl, air, gain = lg.arrays(caught, "yl", "air_yards", "yards_gained")
    code, scored = lg.catch_code(air, yl - air), gain >= yl
    reach = np.array([np.searchsorted(p.after_catch[c], r, "left") / Q for c, r in zip(code, yl - air)])
    open_ = open_.with_columns(pl.Series("r", open_["complete_pass"].cast(pl.Float64).to_numpy() - chance), pl.Series("w", chance * (1 - chance)))
    caught = caught.with_columns(pl.Series("r", np.where(scored, reach, 2 * rank(p.after_catch, code, gain - air) - 1)), pl.lit(1 / 3).alias("w"))
    out = pl.read_parquet(CACHE / f"leftovers_{season}.parquet")
    for g, where in GROUPS.items():
        level = aimed.filter(pl.col("season") < season).select(where.fill_null(False).mean()).item()
        share = aimed.with_columns((where.fill_null(False).cast(pl.Float64) - level).alias("r"), pl.lit(level * (1 - level)).alias("w"))
        for name, d in (("targets", share), ("complete", open_.filter(where)), ("after_catch", caught.filter(where))):
            out = out.join(d.group_by(KEYS).agg(pl.col("r").sum().alias(f"r_{name}_{g}"), pl.col("w").sum().alias(f"w_{name}_{g}")), on=KEYS, how="left")
    out.with_columns(pl.col("^[rw]_.*$").fill_null(0.0)).sort("kickoff", "game_id", "posteam").write_parquet(CACHE / f"funnel_{season}.parquet")


def predict(e, name, at, season, s):
    o, d, h, c = e.fit(name, at, season, s["half_life"], s["carry"], s["off"], s["def"])
    return c + o[e.off] + d[e.dfn] + h * e.home


def score(seasons, name, base, own):
    """Gain per game and offense from the group's own effects, on top of the base prediction. base and own are settings."""
    out = []
    overall = name.rsplit("_", 1)[0]
    for season in seasons:
        e = Effects(pl.read_parquet(CACHE / f"funnel_{season}.parquet"))
        rows, r, w = e.rows, e.rows[f"r_{name}"].to_numpy(), e.rows[f"w_{name}"].to_numpy()
        for week in range(1, 19):
            m = ((rows["season"] == season) & (rows["week"] == week)).to_numpy()
            if not m.any():
                continue
            at = e.when[m].min() - 0.01
            if overall == "targets":
                z0, z1 = predict(e, name, at, season, base), predict(e, name, at, season, own)
            else:
                e.rows = rows
                overall_z = predict(e, overall, at, season, base)
                e.rows = rows.with_columns(pl.Series(f"r_{name}", r - w * overall_z))
                z0, z1 = (overall_z + predict(e, name, at, season, x) for x in (dict(own, off=None, **{"def": None}), own))
            a, b = ((r * z - 0.5 * w * z * z)[m] for z in (z0, z1))
            out.append(b - a)
    return np.concatenate(out)


def study(job):
    kind, group, side = job
    name = f"{kind}_{group}"
    first = pl.read_parquet(CACHE / f"funnel_{TUNE[-1]}.parquet")
    per = first[f"w_{name}"].mean()
    if kind == "targets":
        # First the offense's own habits, then the defense on top.
        bases = [dict(half_life=h, carry=0.7, off=per * k, **{"def": None}) for h in (16, 40) for k in PULL[:5]]
        flat = dict(half_life=16, carry=0.7, off=None, **{"def": None})
        base = max(bases, key=lambda b: score(TUNE, name, flat, b).sum())
        tries = [dict(base, **{"def": per * k}) for k in PULL]
    else:
        base = json.loads(SETTINGS.read_text())[kind]
        tries = [dict(half_life=40, carry=0.7, off=None, **{"def": None}) | {side: per * k} for k in PULL]
    found = [score(TUNE, name, base, t) for t in tries]
    best = max(range(len(tries)), key=lambda i: found[i].sum())
    late = score(CHECK + LAST, name, base, tries[best])
    return job, PULL[best], found[best], late


def main():
    jobs = [("targets", g, "def") for g in ("RB", "TE", "WR")] + [(k, g, s) for k in ("complete", "after_catch") for g in GROUPS for s in ("def", "off")]
    with get_context("spawn").Pool(4) as pool:
        pool.map(prepare, TUNE + CHECK + LAST)
        found = pool.map(study, jobs, chunksize=1)
    print(f"{'':12}{'group':7}{'side':5}{'pull':>5}{'gain, 2021-23':>15}{'z':>6}{'gain, 2024-26':>15}{'z':>6}")
    for (kind, g, side), pull, early, late in found:
        print(f"{kind:12}{g:7}{side:5}{pull:5}{early.sum():15.2f}{ratio(early):6.2f}{late.sum():15.2f}{ratio(late):6.2f}")


if __name__ == "__main__":
    main()
