"""Chooses the settings for team effects on 2021 to 2023 and scores them on later seasons.

    python -m sim.backtest.tune [--write]

Each week is predicted from earlier games only. A setting's score is how much better it explains that week's plays than the
league average does, in log-likelihood. `team rate` is the simple rival: the offense's own rate this season, with last
season's games joining in for the first month.
"""
import argparse
import json
from datetime import datetime
from multiprocessing import get_context

import numpy as np
import polars as pl

from ..ingest.store import ROOT, Store
from ..models.league import SEASONS, League, fit
from ..models.teams import SETTINGS, WHAT, Effects, leftovers
from ..models.strength import scored
from ..timeutil import UTC

TUNE, CHECK, LAST = (2021, 2022, 2023), (2024, 2025), (2026,)
PULL = (2, 4, 8, 16, 32, 64)  # in games of evidence
CACHE = ROOT.parent / "backtest"


def prepare(season):
    """Leftovers measured against a league model fitted before the season started."""
    plays, at = Store().table("plays"), datetime(season, 9, 1, tzinfo=UTC)
    league = League(fit(plays.filter(pl.col("as_of") <= at), at))
    leftovers(plays.filter(pl.col("season").is_between(season - SEASONS, season)), league).write_parquet(CACHE / f"leftovers_{season}.parquet")


def load():
    out = {}
    for s in TUNE + CHECK + LAST:
        rows = pl.read_parquet(CACHE / f"leftovers_{s}.parquet")
        e, weeks = Effects(rows), []
        for w in range(1, 19):
            m = ((rows["season"] == s) & (rows["week"] == w)).to_numpy()
            if m.any():
                weeks.append((e.when[m].min() - 0.01, m, w))
        out[s] = e, weeks
    return out


def gain(data, name, seasons, rival=None, half_life=16, carry=0.7, off=None, dfn=None):
    out = []
    for s in seasons:
        e, weeks = data[s]
        r, w, k = e.rows[f"r_{name}"].to_numpy(), e.rows[f"w_{name}"].to_numpy(), len(e.teams)
        for at, m, week in weeks:
            if rival == "team rate":
                p = (e.when < at) & (e.season >= (s if week > 4 else s - 1))
                rate = np.bincount(e.off[p], r[p], minlength=k) / np.maximum(np.bincount(e.off[p], w[p], minlength=k), 1e-9)
                z = rate[e.off[m]]
            else:
                o, d, h, c = e.fit(name, at, s, half_life, carry, *((None, None) if rival == "league" else (off, dfn)))
                z = c + o[e.off[m]] + d[e.dfn[m]] + h * e.home[m]
            out.append(r[m] * z - 0.5 * w[m] * z * z)
    return np.concatenate(out)


def tune(name):
    data = load()
    per = data[TUNE[-1]][0].rows[f"w_{name}"].mean()
    pulls = [None] + [round(per * g, 2) for g in PULL]
    best = max(((gain(data, name, TUNE, None, hl, c, o, d).sum(), hl, c, o, d) for hl in (8, 16, 40) for c in (0.35, 0.7) for o in pulls for d in pulls), key=lambda b: b[0])
    pick = dict(zip(("half_life", "carry", "off", "dfn"), best[1:]))
    rows = []
    for seasons in (TUNE, CHECK, LAST):
        ours, league, rate = (gain(data, name, seasons, rival, **pick) for rival in (None, "league", "team rate"))
        d = ours - league
        rows.append((ours.sum(), league.sum(), rate.sum(), d.sum() / (d.std() * len(d) ** 0.5 + 1e-9)))
    pick["def"] = pick.pop("dfn")
    return name, pick, rows


def wobble(name):
    """How far offenses stray from their predicted level in single games, once luck on each play is taken out (standard deviation of the shift)."""
    data, s, top, bottom = load(), json.loads(SETTINGS.read_text())[name], 0.0, 0.0
    for season in TUNE:
        e, weeks = data[season]
        r, w = e.rows[f"r_{name}"].to_numpy(), e.rows[f"w_{name}"].to_numpy()
        for at, m, _ in weeks:
            o, d, h, c = e.fit(name, at, season, s["half_life"], s["carry"], s["off"], s["def"])
            left = r[m] - w[m] * (c + o[e.off[m]] + d[e.dfn[m]] + h * e.home[m])
            top, bottom = top + (left ** 2 - w[m]).sum(), bottom + (w[m] ** 2).sum()
    return name, max(top / bottom, 0) ** 0.5


def strength(setting):
    """Walk-forward margin and total predictions from points ratings: season, rating gap, rating sum, real margin, real total."""
    half_life, carry, off, dfn = setting
    rows = scored(Store().table("plays")).with_columns((pl.col("points") - pl.col("points").mean()).alias("r_points"), pl.lit(1.0).alias("w_points"))
    rows = rows.join(rows.select("game_id", pl.col("posteam").alias("defteam"), pl.col("points").alias("allowed")), on=["game_id", "defteam"], maintain_order="left")
    e, out = Effects(rows), []
    for s in TUNE + CHECK + LAST:
        for w in range(1, 19):
            m = ((rows["season"] == s) & (rows["week"] == w) & (rows["posteam"] == rows["home_team"])).to_numpy()
            if m.any():
                o, d, _, _ = e.fit("points", e.when[m].min() - 0.01, s, half_life, carry, off, dfn)
                h, a = o[e.off[m]] + d[e.dfn[m]], o[e.dfn[m]] + d[e.off[m]]
                x, y = rows["points"].to_numpy()[m], rows["allowed"].to_numpy()[m]
                out.append(np.stack([np.full(m.sum(), s), h - a, h + a, x - y, x + y], 1))
    return setting, np.concatenate(out)


def line(x, y, use):
    slope, start = np.polyfit(x[use], y[use], 1)
    return slope, start, y - start - slope * x


def report_strength(results):
    rms = lambda miss, season, group: np.sqrt((miss[np.isin(season, group)] ** 2).mean())
    scored_ = []
    for setting, r in results:
        margin, total = (line(r[:, a], r[:, b], r[:, 0] <= TUNE[-1]) for a, b in ((1, 3), (2, 4)))
        scored_.append((rms(margin[2], r[:, 0], TUNE), setting, margin, total, r[:, 0]))
    _, setting, margin, total, season = min(scored_, key=lambda x: x[0])
    print("points rating: half-life, carry, pull on offense, pull on defense", setting, f"margin scale {margin[0]:.2f}, home edge {margin[1]:.2f}, total scale {total[0]:.2f}")
    print("  margin RMSE", " ".join(f"{rms(margin[2], season, g):.2f}" for g in (TUNE, CHECK, LAST)), " total RMSE", " ".join(f"{rms(total[2], season, g):.2f}" for g in (TUNE, CHECK, LAST)))


def quality():
    """How much each model's shift goes with one more point of team quality. Uses points from the other half of the
    season's weeks, so luck in the same games does not count."""
    points = scored(Store().table("plays")).select("game_id", "posteam", "points")
    x = pl.concat([pl.read_parquet(CACHE / f"leftovers_{s}.parquet").filter(pl.col("season") == s) for s in TUNE]).join(points, on=["game_id", "posteam"])
    x = x.with_columns(pl.col("points") - pl.col("points").mean().over("season"), (pl.col("week") % 2).alias("half"))
    print("shift per point of quality, offense and defense side")
    out = {}
    for side in ("posteam", "defteam"):
        a = x.group_by("season", side, "half").agg(pl.col("points").mean(), *[(pl.col(f"r_{c}").sum() / pl.col(f"w_{c}").sum()).alias(c) for c in WHAT])
        a = a.with_columns([pl.col(c) - pl.col(c).mean().over("season") for c in WHAT])
        m = a.join(a.with_columns(1 - pl.col("half")), on=["season", side, "half"], suffix="_other")
        out[side] = {c: (m[c] * m["points_other"]).mean() / (m["points"] * m["points_other"]).mean() for c in WHAT}
    for c in WHAT:
        print(f"  {c:12} {out['posteam'][c]:+.3f} {out['defteam'][c]:+.3f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="save the chosen settings to sim/params/teams.json")
    a = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    with get_context("spawn").Pool(4) as pool:
        pool.map(prepare, TUNE + CHECK + LAST)
        found = pool.map(tune, list(WHAT), chunksize=1)
        ratings = pool.map(strength, [(hl, c, o, o * f) for hl in (15, 30, 60) for c in (0.4, 0.6, 0.8) for o in (4, 8, 16) for f in (1, 2, 3)], chunksize=9)
    print(f"{'':13}{'half-life':>10}{'carry':>7}  gain over no team effects: ours / team rate, and z against the league, by period (tune, check, last)")
    for name, s, rows in found:
        print(f"{name:13}{s['half_life']:>10}{s['carry']:>7}  " + "   ".join(f"{o - l:7.1f} /{r - l:7.1f} z{z:5.1f}" for o, l, r, z in rows))
    report_strength(ratings)
    print("game-to-game variation (WOBBLE in engine/game.py)", {n: round(v, 2) for n, v in map(wobble, WHAT)})
    quality()
    if a.write:
        SETTINGS.write_text("{\n" + ",\n".join(f' "{n}": {json.dumps(s)}' for n, s, _ in found) + "\n}\n")
