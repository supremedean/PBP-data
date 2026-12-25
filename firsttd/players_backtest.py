"""Fits and tests the shared player usage model in sim/features/scoring.py.

    python -m firsttd.players_backtest --fit    choose every setting on 2017 to 2020, write sim/params/scoring.json
    python -m firsttd.players_backtest --refine search the settings that --fit leaves alone, on the same seasons
    python -m firsttd.players_backtest          walk forward over 2018 to 2025 with those settings and score it

Every projection sees one second before its own kickoff for rosters, inactives, injuries and depth charts, and the
first kickoff of that day for everything else. Before 2020 the source has no inactive list, so those seasons use
who took a snap of any kind instead; they are only used for fitting and as warm-up.
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl
from scipy.optimize import minimize

from sim.features import scoring as sc
from sim.ingest.store import Store
from sim.timeutil import pregame

from . import store as fs
from .fit import paired

OUT = Path(__file__).resolve().parent / "cache" / "backtest"
FIT, TEST = (2017, 2020), (2021, 2025)              # 2026 is left to firsttd/holdout.py
KINDS = ("rush", "pass")
P_REST = 0.97               # a day off as the only reason: all 27 such players to 2020 played, too few to fit, so set by hand
START = {"snap_half_life": 3.0, "rate_half_life": 8.0, "total_half_life": 6.0, "last_season": 0.6, "partial_weight": 0.25, "old_team": 0.2, "new_team": 0.3, "snap_games": 0.7, "bench": 0.3, "refill": 0.8, "inherit": 0.5, "prior_snaps": [150.0] * 4,
         "group_total": [1.0, 1.05, 2.6, 1.25], "recent_games": 4, "lean_half_life": 8.0, "lean_prior": 8.0, "lean_mean": 0.367, "p_limited": 0.04, "snap_spread": 0.3}


class Day:
    """Small per-game stores, so a game's own view does not scan ten seasons of rosters."""

    def __init__(self, store):
        self.store = store
        self.by_game = {t: {k: g for (k,), g in store.table(t).group_by("game_id", maintain_order=True)} for t in ("rosters", "injuries", "gameday", "schedule")}
        self.depth = {k: g.sort("as_of") for k, g in store.table("depth").with_columns(pl.col("as_of").dt.offset_by("-6mo").dt.year().alias("y")).group_by("team", "y", maintain_order=True)}
        self.empty = {t: store.table(t).head(0) for t in ("rosters", "injuries", "gameday", "schedule", "depth")}

    def view(self, game_id, kickoff):
        at, season = pregame(kickoff), int(game_id[:4])
        g = self.by_game["schedule"][game_id]
        depth = []
        for t in (g["home_team"][0], g["away_team"][0]):
            d = self.depth.get((t, season))
            if d is not None:
                d = d.filter(pl.col("as_of") <= at)
                depth.append(d.filter(pl.col("as_of") == d["as_of"][-1]).drop("y") if len(d) else d.drop("y"))
        tabs = {t: self.by_game[t].get(game_id, self.empty[t]) for t in ("rosters", "injuries", "gameday", "schedule")}
        return Store({**tabs, "depth": pl.concat(depth) if depth else self.empty["depth"]}).view(at)


def games_of(store, lo, hi):
    done = store.table("first").select("game_id")
    return store.table("schedule").filter((pl.col("season") >= lo) & (pl.col("season") <= hi)).join(done, on="game_id", how="semi").sort("kickoff", "game_id")


_day = None


def collect(args):
    """Raw inputs and baselines for each club in each game of one season."""
    global _day
    season, params = args
    store = fs.load()
    # Only the recent past can matter, and small tables make thousands of views quick.
    lo = season - 2
    tables = {t: store.table(t).filter(pl.col("season") >= lo) for t in ("schedule", "snaps", "rosters", "injuries", "touchdowns", "plays")}
    keep = tables["schedule"].select("game_id")
    tables |= {t: store.table(t).join(keep, on="game_id", how="semi") for t in ("opps", "gameday")}
    tables["depth"] = store.table("depth").filter(pl.col("as_of").dt.year() >= season)
    small = Store(tables)
    day = Day(small)
    games = games_of(store, season, season).with_columns(pl.col("kickoff").dt.convert_time_zone("America/New_York").dt.date().alias("date"))
    any_snap = {k: set(g["gsis_id"]) for (k,), g in small.table("snaps").filter(pl.col("season") == season).group_by("game_id")}
    out = []
    for (_,), slate in games.group_by("date", maintain_order=True):
        use = sc.Usage(small.view(pregame(slate["kickoff"].min())), params)
        for g in slate.iter_rows(named=True):
            v = day.view(g["game_id"], g["kickoff"])
            for t in (g["home_team"], g["away_team"]):
                raw = use.raw(g["game_id"], t, v)
                played = np.array([i in any_snap.get(g["game_id"], ()) for i in raw["ids"]], dtype=bool)
                if season < 2020:
                    raw["p_active"] = np.where(np.isin(raw["status"], ["ACT"]), played.astype(float), 0.0)
                out.append({"game_id": g["game_id"], "season": season, "week": g["week"], "team": t, "raw": raw, "played": played, "lean": use.lean(t)})
    return out


def run(params, seasons, workers=2):
    with ProcessPoolExecutor(workers, get_context("spawn")) as ex:
        return [r for rows in ex.map(collect, [(s, params) for s in seasons]) for r in rows]


def scored(store):
    """{(game, club, kind): [scorer, ...]} in play order, plus who scored each club's first and each game's first."""
    t = store.table("touchdowns").filter(pl.col("unit") == "offense").sort("game_id", "n")
    first = {g: n for g, n in store.table("touchdowns").group_by("game_id").agg(pl.col("n").min()).iter_rows()}
    out, seen = {}, set()
    own_first = {(g, c): n for g, c, n in store.table("touchdowns").group_by("game_id", "team").agg(pl.col("n").min()).iter_rows()}
    for g, c, k, p, n in t.select("game_id", "team", "kind", "gsis_id", "n").iter_rows():
        out.setdefault((g, c, k), []).append((p, n == first[g], n == own_first[(g, c)]))
    return out


# -- fitting ---------------------------------------------------------------------------------------------------------

def priors(rows, store, params):
    """Averages by position and depth-chart order: snap share, and what a player does per snap."""
    now = store.table("snaps").select("game_id", "gsis_id", pl.col("offense_snaps").cast(pl.Float64), "offense_pct").join(store.table("opps").select("game_id", "gsis_id", *sc.RATES), on=["game_id", "gsis_id"], how="left").fill_null(0)
    now = {(r[0], r[1]): r[2:] for r in now.iter_rows()}
    snap, rate, n = np.zeros((4, sc.SLOTS)), np.zeros((4, sc.SLOTS, len(sc.RATES))), np.zeros((4, sc.SLOTS, 2))
    for r in rows:
        raw = r["raw"]
        for i in np.flatnonzero(raw["p_active"] > 0):
            x = now.get((r["game_id"], raw["ids"][i]), (0.0,) * (2 + len(sc.RATES)))
            g, o = raw["group"][i], raw["order"][i]
            snap[g, o] += x[1]
            n[g, o] += (1, x[0])
            rate[g, o] += x[2:]
    pooled = rate.sum(1) / n[:, :, 1].sum(1)[:, None]
    params["snap_prior"] = np.round(snap / np.maximum(n[:, :, 0], 1), 4).tolist()
    params["rate_prior"] = np.round((rate + 500 * pooled[:, None]) / (n[:, :, 1] + 500)[..., None], 6).tolist()


def availability(store):
    """How often players with each final status and last practice report played, 2016 to 2020."""
    s = store.table("snaps").select("game_id", "gsis_id").unique().with_columns(pl.lit(1.0).alias("played"))
    i = store.table("injuries").filter((pl.col("season") <= 2020) & ~pl.col("rest") & pl.col("position").is_in(list(sc.GROUPS))).join(store.table("rosters").filter(pl.col("status").is_in(["ACT", "INA"])).select("game_id", "gsis_id").unique(), on=["game_id", "gsis_id"], how="semi")
    i = i.join(s, on=["game_id", "gsis_id"], how="left").with_columns(pl.col("played").fill_null(0), pl.col("report_status").fill_null("none"), pl.col("practice_status").str.strip_chars().str.slice(0, 1).replace_strict({"D": "dnp", "L": "limited", "F": "full"}, default="none").alias("mark"))
    out = {a: round((x + 1) / (n + 2), 3) for a, x, n in i.group_by("report_status").agg(pl.col("played").sum(), pl.len()).iter_rows()}
    for a, b, x, n in i.group_by("report_status", "mark").agg(pl.col("played").sum(), pl.len().alias("n")).iter_rows():
        out[f"{a}|{b}"] = round((x + 10 * out[a]) / (n + 10), 3)
    # Before the final report a missed practice can still turn into a cleared player or a scratch, and no source keeps the
    # midweek reports of past weeks. This takes the middle between "cleared" and the average of every final status.
    pending = {b: round((out[f"none|{b}"] + x / n) / 2, 3) for b, x, n in i.group_by("mark").agg(pl.col("played").sum(), pl.len().alias("n")).iter_rows() if b != "none"}
    return dict(sorted(out.items())), dict(sorted(pending.items()))


def next_week(store):
    """How often a player still on the roster played the next game, by the final status for the last one. 2016 to 2020."""
    r = store.table("rosters").filter(pl.col("status").is_in(["ACT", "INA"]) & (pl.col("season") <= 2020)).select("game_id", "season", "team", "gsis_id").unique(["game_id", "gsis_id"]).join(store.table("schedule").select("game_id", "kickoff"), on="game_id")
    club = r.select("season", "team", "game_id", "kickoff").unique().sort("kickoff").with_columns(pl.col("game_id").shift(-1).over("season", "team").alias("next")).drop_nulls("next")
    i = store.table("injuries").filter(pl.col("position").is_in(list(sc.GROUPS)) & pl.col("report_status").is_in(["Out", "Doubtful", "Questionable"])).unique(["game_id", "gsis_id"], keep="last", maintain_order=True).select("game_id", "team", "gsis_id", "report_status")
    i = i.join(club.select("game_id", "team", "next"), on=["game_id", "team"]).join(r.select(pl.col("game_id").alias("next"), "gsis_id"), on=["next", "gsis_id"], how="semi")
    played = store.table("snaps").select(pl.col("game_id").alias("next"), "gsis_id").unique().with_columns(pl.lit(1.0).alias("played"))
    return dict(sorted((a, round(x, 3)) for a, x in i.join(played, on=["next", "gsis_id"], how="left").group_by("report_status").agg(pl.col("played").fill_null(0).mean()).iter_rows()))


def unlisted(rows):
    """How often an unlisted player on the 53 is active, by depth-chart order: (small recent role, regular role). From 2020,
    the first full season with inactives. Thin cells lean on the average over both."""
    n = np.zeros((2, 4, sc.SLOTS, 2))
    for r in rows:
        raw = r["raw"]
        for i in range(len(raw["ids"])):
            share = raw["share"][i] / max(raw["weight"][i], 1e-9)
            if raw["status"][i] in ("ACT", "INA") and raw["report"][i] is None and share <= 0.5:
                n[int(share > 0.15), raw["group"][i], raw["order"][i]] += (raw["status"][i] == "ACT", 1)
    both = (n.sum(0)[..., 0] + 4.5) / (n.sum(0)[..., 1] + 5)
    p = np.round((n[..., 0] + 20 * both) / (n[..., 1] + 20), 3)
    return tuple({g: p[j, k].tolist() for k, g in enumerate(sc.NAMES)} for j in (0, 1))


def absent(rows, store, params):
    """Real over projected snap share by club games missed since the last snap, relative to someone who missed none."""
    pct = {(g, p): x for g, p, x in store.table("snaps").select("game_id", "gsis_id", "offense_pct").iter_rows()}
    got = np.zeros((len(sc.ABSENT), 2))
    for r in rows:
        raw = {**r["raw"], "fresh": 1.0}
        own, _ = sc.project_snaps(raw, (raw["p_active"] > 0.5).astype(float), params)
        for i in np.flatnonzero((raw["p_active"] > 0.5) & (raw["group"] > 0)):
            got[np.searchsorted(sc.ABSENT, raw["missed"][i], side="right") - 1] += (pct.get((r["game_id"], raw["ids"][i]), 0.0), own[i])
    ratio = got[:, 0] / got[:, 1]
    return np.round(np.minimum(ratio / ratio[0], 1), 3).tolist()


def with_absent(rows, table):
    for r in rows:
        raw = r["raw"]
        raw["fresh"] = np.where(raw["group"] > 0, np.asarray(table)[np.searchsorted(sc.ABSENT, raw["missed"], side="right") - 1], 1.0)


def expectations(rows, params):
    """What each player is expected to do, with players counted as in or out."""
    out = []
    for r in rows:
        a = (r["raw"]["p_active"] > 0.5).astype(float)
        out.append((a, sc.expected(r["raw"], a, params)[0]))
    return out


def stack(rows, exps, truth, kind):
    """Padded choice-model inputs and touchdown counts: all, the club's first, the game's first."""
    width = max(len(r["raw"]["ids"]) for r in rows)
    x, act = np.zeros((len(rows), width, len(sc.FEATURES[kind]) + 4)), np.zeros((len(rows), width))
    y = np.zeros((3, len(rows), width + 1))
    for j, r in enumerate(rows):
        raw = r["raw"]
        n = len(raw["ids"])
        a, exp = exps[j]
        x[j, :n], act[j, :n] = sc.design(exp, raw["group"], kind), a
        where = {g: i for i, g in enumerate(raw["ids"]) if a[i]}
        for who, game_first, own_first in truth.get((r["game_id"], r["team"], kind), []):
            c = where.get(who, width)
            y[0, j, c] += 1
            y[1, j, c] += own_first
            y[2, j, c] += game_first
    return x, act, y


def fit_choice(x, act, y, ridge=2.0, toward=None, use=None):
    """Conditional logit. `toward` = (beta, other) to shrink to instead of zero; `use` masks inputs."""
    k = x.shape[-1]
    use = np.ones(k) if use is None else use
    center = np.zeros(k + 1) if toward is None else np.r_[toward[0], toward[1]]
    busy = y.sum(1) > 0
    x, act, y = x[busy] * use, act[busy], y[busy]
    n = y.sum(1)

    def loss(b):
        p = sc.choose(x, act, b[:k], b[k])
        d = p * n[:, None] - y
        g = np.r_[np.einsum("gpk,gp->k", x, d[:, :-1]), d[:, -1].sum()]
        pen = np.r_[np.full(k, ridge), 0.01 if toward is None else ridge]
        return -(y * np.log(np.maximum(p, 1e-12))).sum() + 0.5 * (pen * (b - center) ** 2).sum(), g + pen * (b - center)

    start = center.copy()
    if toward is None:
        start[0], start[k] = 0.8, -4.0
    r = minimize(loss, start, jac=True, method="L-BFGS-B")
    return r.x[:k] * use, float(r.x[k])


def nll(x, act, y, beta, other):
    return -(y * np.log(np.maximum(sc.choose(x, act, beta, other), 1e-12))).sum(1)


def cross_loss(rows, params, truth, use=None):
    """Loss per touchdown with the choice weights fitted on the other seasons. Lower is better."""
    seasons = np.array([r["season"] for r in rows])
    total, n, exps = 0, 0, expectations(rows, params)
    for kind in KINDS:
        x, act, y = stack(rows, exps, truth, kind)
        for s in np.unique(seasons):
            t = seasons == s
            b, o = fit_choice(x[~t], act[~t], y[0][~t], use=use and use.get(kind))
            total += nll(x[t], act[t], y[0][t], b, o).sum()
            n += y[0][t].sum()
    return float(total / n)


def counts_table(store, rows):
    line = store.table("lines").join(store.table("schedule").select("game_id", "home_team"), on="game_id")
    total = {g: ((t + s) / 2, (t - s) / 2, h) for g, s, t, h in line.select("game_id", "spread_line", "total_line", "home_team").iter_rows()}
    made = {(g, t, k): n for g, t, k, n in store.table("touchdowns").filter(pl.col("unit") == "offense").group_by("game_id", "team", "kind").len().iter_rows()}
    return pl.DataFrame([{"game_id": r["game_id"], "season": r["season"], "week": r["week"], "team": r["team"], "total": total[r["game_id"]][0 if total[r["game_id"]][2] == r["team"] else 1], "lean": r["lean"],
                          **{k: made.get((r["game_id"], r["team"], k), 0) for k in KINDS}} for r in rows if r["game_id"] in total])


def poisson(x, y, ridge=1.0):
    def loss(b):
        eta = x @ b
        return (np.exp(eta) - y * eta).sum() + ridge / 2 * (b[1:] ** 2).sum(), x.T @ (np.exp(eta) - y) + ridge * np.r_[0, b[1:]]
    return minimize(loss, np.zeros(x.shape[1]), jac=True).x


def chances(x, c, params):
    """How many binomial chances give a club's touchdown count its real spread: variance = mean - mean squared / chances."""
    mu, y = sum(np.exp(x @ params["counts"][k]) for k in KINDS), sum(c[k].to_numpy() for k in KINDS)
    return int(round((mu ** 2).sum() / max((mu - (y - mu) ** 2).sum(), 1e-9)))


def fit():
    store, params = fs.load(), dict(START)
    seasons = range(FIT[0], FIT[1] + 1)
    truth = scored(store)
    params["p_active"], params["p_pending"] = availability(store)
    params["p_next"], params["p_rest"], params["absent"] = next_week(store), P_REST, [1.0] * len(sc.ABSENT)
    params["p_unlisted"] = params["p_regular"] = {g: [0.95] * sc.SLOTS for g in sc.NAMES}
    params["snap_prior"] = np.zeros((4, sc.SLOTS)).tolist()
    params["rate_prior"] = np.zeros((4, sc.SLOTS, len(sc.RATES))).tolist()
    rows = run(params, seasons)
    known = [r for r in rows if r["season"] == 2020]
    params["p_unlisted"], params["p_regular"] = unlisted(known)
    priors(rows, store, params)
    best = float(cross_loss(rows, params, truth))
    print(f"start {best:.5f}")
    log = [["start", None, best]]
    table = absent(rows, store, params)
    with_absent(rows, table)
    log.append(["absent", table, float(cross_loss(rows, params, truth))])
    print(log[-1])
    if log[-1][2] < best:
        best, params["absent"] = log[-1][2], table
    else:
        with_absent(rows, params["absent"])
    # Settings that need no new summary first, then the decay rates, then the first group once more.
    inner = {"snap_games": [0.05, 0.15, 0.3, 0.7, 1.5], "bench": [0.0, 0.1, 0.3, 0.8], "refill": [0.0, 0.5, 0.8, 1.0], "inherit": [0.0, 0.5, 1.0]}
    outer = {"rate_half_life": [5.0, 8.0, 12.0, 20.0, 40.0], "snap_half_life": [0.7, 1.0, 1.5, 3.0, 5.0], "last_season": [0.35, 0.6, 1.0], "partial_weight": [0.1, 0.25, 1.0]}

    def tune_inner():
        nonlocal best, params
        for name, values in inner.items():
            for v in values:
                if v != params[name]:
                    try_ = cross_loss(rows, {**params, name: v}, truth)
                    log.append([name, v, try_])
                    if try_ < best - 1e-5:
                        best, params = try_, {**params, name: v}
        for g in range(4):
            for v in (15.0, 30.0, 60.0, 150.0, 350.0):
                k = list(params["prior_snaps"])
                if v != k[g]:
                    k[g] = v
                    try_ = cross_loss(rows, {**params, "prior_snaps": k}, truth)
                    log.append([f"prior_snaps {sc.NAMES[g]}", v, try_])
                    if try_ < best - 1e-5:
                        best, params = try_, {**params, "prior_snaps": k}

    tune_inner()
    for name, values in outer.items():
        for v in values:
            if v != params[name]:
                p = {**params, name: v}
                r = run(p, seasons)
                try_ = cross_loss(r, p, truth)
                log.append([name, v, try_])
                if try_ < best - 1e-5:
                    best, params, rows = try_, p, r
    priors(rows, store, params)
    best = cross_loss(rows, params, truth)
    tune_inner()

    # Which inputs earn their place, and whether early touchdowns need their own weights.
    use = {k: np.ones(len(sc.FEATURES[k]) + 4) for k in KINDS}
    for kind in KINDS:
        names = [*sc.FEATURES[kind], "touchdown record"]
        for i, name in enumerate(names):
            if i == 0:
                continue
            less = {**use, kind: use[kind].copy()}
            less[kind][i] = 0
            without = cross_loss(rows, params, truth, less)
            log.append([f"{kind} without {name}", None, without])
            if without < best + 1e-5:
                best, use = without, less
    seasons_ = np.array([r["season"] for r in rows])
    params["choice"], early, exps = {}, {}, expectations(rows, params)
    for kind in KINDS:
        x, act, y = stack(rows, exps, truth, kind)
        full = fit_choice(x, act, y[0], use=use[kind])
        held = {}
        for ridge in (3.0, 10.0, 40.0, 160.0, 1e6):      # 1e6 means the early weights equal the full-game ones
            total = 0
            for s in np.unique(seasons_):
                t = seasons_ == s
                f = fit_choice(x[~t], act[~t], y[0][~t], use=use[kind])
                total += nll(x[t], act[t], y[1][t], *fit_choice(x[~t], act[~t], y[1][~t], ridge, f, use[kind])).sum()
            held[ridge] = float(total / y[1].sum())
        ridge = min(held, key=held.get)
        early[kind] = {str(k): round(v, 5) for k, v in held.items()}
        e = full if ridge == 1e6 else fit_choice(x, act, y[1], ridge, full, use[kind])
        params["choice"][kind] = {n: {"inputs": [*sc.FEATURES[kind], "touchdown record", "QB", "RB", "TE"], "beta": np.round(b, 4).tolist(), "other": round(o, 4)} for n, (b, o) in (("early", e), ("full", full))}

    c = counts_table(store, rows)
    lean = c["lean"].to_numpy()
    x = np.c_[np.ones(len(c)), np.log(np.maximum(c["total"].to_numpy(), 6) / 22), lean]
    params["counts"] = {k: np.round(poisson(x, c[k].to_numpy()), 4).tolist() for k in KINDS}
    params["count_chances"] = chances(x, c, params)
    params["snap_spread"], params["p_limited"] = spread(rows, store, params)
    params["note"] = {"fitted_on": list(FIT), "loss": round(best, 5), "early_loss_by_ridge": early, "search": [[a, b, round(c, 5)] for a, b, c in log]}
    sc.PATH.write_text(json.dumps(params, indent=1))
    print(json.dumps({k: v for k, v in params.items() if k not in ("note", "rate_prior", "snap_prior")}, indent=0))
    for r in params["note"]["search"]:
        print(r)
    print(early)


# Settings that --fit never searched, with the values --refine tries. The first group changes who gets the touchdowns; the
# second only how many of a club's touchdowns are rushes, so it is judged on the count model instead.
UNSEARCHED = {"old_team": [0.0, 0.2, 0.5, 1.0], "new_team": [0.1, 0.3, 0.6, 1.0], "total_half_life": [3.0, 6.0, 12.0], "recent_games": [2, 4, 8]}
LEAN = {"lean_half_life": [4.0, 8.0, 16.0], "lean_prior": [4.0, 8.0, 16.0]}


def count_loss(rows, params, store):
    """Poisson loss per club game of the rushing and receiving counts, with the weights fitted on the other seasons."""
    c = counts_table(store, rows)
    x = np.c_[np.ones(len(c)), np.log(np.maximum(c["total"].to_numpy(), 6) / 22), c["lean"].to_numpy()]
    season, loss = c["season"].to_numpy(), 0.0
    for k in KINDS:
        y = c[k].to_numpy().astype(float)
        for s in np.unique(season):
            t = season == s
            eta = x[t] @ poisson(x[~t], y[~t])
            loss += (np.exp(eta) - y[t] * eta).sum()
    return float(loss / len(c))


def refit(rows, params, store, truth):
    """The choice weights, count weights and spreads that follow from the settings. Same inputs as the saved ones."""
    exps = expectations(rows, params)
    seasons = np.array([r["season"] for r in rows])
    choice = {}
    for kind in KINDS:
        use = np.r_[np.array([float(b != 0) for b in params["choice"][kind]["full"]["beta"]])]
        x, act, y = stack(rows, exps, truth, kind)
        full, held = fit_choice(x, act, y[0], use=use), {}
        for ridge in (3.0, 10.0, 40.0, 160.0, 1e6):
            held[ridge] = sum(nll(x[t], act[t], y[1][t], *fit_choice(x[~t], act[~t], y[1][~t], ridge, fit_choice(x[~t], act[~t], y[0][~t], use=use), use)).sum() for t in (seasons == s for s in np.unique(seasons)))
        ridge = min(held, key=held.get)
        early = full if ridge == 1e6 else fit_choice(x, act, y[1], ridge, full, use)
        choice[kind] = {n: {"inputs": params["choice"][kind]["full"]["inputs"], "beta": np.round(b, 4).tolist(), "other": round(o, 4)} for n, (b, o) in (("early", early), ("full", full))}
    params = {**params, "choice": choice}
    c = counts_table(store, rows)
    x = np.c_[np.ones(len(c)), np.log(np.maximum(c["total"].to_numpy(), 6) / 22), c["lean"].to_numpy()]
    params["counts"] = {k: np.round(poisson(x, c[k].to_numpy()), 4).tolist() for k in KINDS}
    params["count_chances"] = chances(x, c, params)
    params["snap_spread"], params["p_limited"] = spread(rows, store, params)
    return params


def refine():
    """Searches the settings --fit left at hand-picked values, on the fitting seasons only, and saves every try."""
    store, params, seasons = fs.load(), sc.load_params(), range(FIT[0], FIT[1] + 1)
    truth, log = scored(store), []
    use = {k: np.array([float(b != 0) for b in params["choice"][k]["full"]["beta"]]) for k in KINDS}
    judge = {"scorer": lambda rows, p: cross_loss(rows, p, truth, use), "counts": lambda rows, p: count_loss(rows, p, store)}
    rows = run(params, seasons, 4)
    for name, table in (("scorer", UNSEARCHED), ("counts", LEAN)):
        best = judge[name](rows, params)
        log.append([f"start {name}", None, round(best, 5)])
        for key, values in table.items():
            for v in values:
                if v == params[key]:
                    continue
                p = {**params, key: v}
                r = run(p, seasons, 4)
                got = judge[name](r, p)
                log.append([key, v, round(got, 5)])
                print(log[-1], flush=True)
                if got < best - 1e-5:
                    best, params, rows = got, p, r
    params = refit(rows, params, store, truth)
    params["note"] = {**params["note"], "refined_on": list(FIT), "refine_search": log}
    sc.PATH.write_text(json.dumps(params, indent=1))
    print({k: params[k] for k in (*UNSEARCHED, *LEAN)})


def spread(rows, store, params):
    """How far real snap shares land from the projection, in units of sqrt(m(1-m)), and how often a regular leaves early."""
    pct = {(g, p): x for g, p, x in store.table("snaps").select("game_id", "gsis_id", "offense_pct").iter_rows()}
    z, short, n = [], 0, 0
    for r in rows:
        raw = r["raw"]
        _, m = sc.expected(raw, (raw["p_active"] > 0.5).astype(float), params)
        for i in np.flatnonzero((m > 0.2) & (raw["group"] > 0)):
            got = pct.get((r["game_id"], raw["ids"][i]), 0.0)
            z.append((got - m[i]) / np.sqrt(max(m[i] * (1 - m[i]), 0.0025)))
            if m[i] >= 0.5:
                n += 1
                short += got < 0.4 * m[i]
    return round(float((np.quantile(z, 0.9) - np.quantile(z, 0.1)) / 2.5), 3), round(short / n, 3)


# -- walk forward ----------------------------------------------------------------------------------------------------

class Simple:
    """The two simple rules the model has to beat, counted from the same past games."""

    def __init__(self, read):
        """read: store.table, or view.read to see only what was known at the time."""
        o = read("opps").join(read("schedule").select("game_id", "season"), on="game_id").sort("kickoff")
        self.club = {}
        for (t, s), g in o.group_by("team", "season", maintain_order=True):
            self.club[(t, s)] = g.select("game_id", "kickoff", "gsis_id", "carries", "targets", "rush_tds", "rec_tds")
        self.kick = dict(read("schedule").select("game_id", "kickoff").iter_rows())

    def shares(self, r):
        """(share of the club's touchdowns this season, smoothed by position; share of its last five games' carries or targets)."""
        raw, k = r["raw"], self.kick[r["game_id"]]
        n = len(raw["ids"])
        a = np.array(raw["p_active"])
        out = {}
        past = [self.club[(r["team"], s)].filter(pl.col("kickoff") < k) for s in (r["season"] - 1, r["season"]) if (r["team"], s) in self.club]
        both = pl.concat(past) if past else None
        for kind, vol, td, pos in (("rush", "carries", "rush_tds", [0.16, 0.42, 0.012, 0.004]), ("pass", "targets", "rec_tds", [0.001, 0.07, 0.2, 0.11])):
            prior = np.array(pos)[raw["group"]] / (1 + raw["order"])
            tds, touches = np.zeros(n), np.zeros(n)
            if both is not None and len(both):
                here = past[-1].group_by("gsis_id").agg(pl.col(td).sum())
                last = both.unique("game_id", keep="last", maintain_order=True)["game_id"][-5:]
                recent = both.filter(pl.col("game_id").is_in(last.implode())).group_by("gsis_id").agg(pl.col(vol).sum())
                d, v = dict(here.iter_rows()), dict(recent.iter_rows())
                tds, touches = np.array([d.get(i, 0.0) for i in raw["ids"]]), np.array([v.get(i, 0.0) for i in raw["ids"]])
            for name, w in (("td", tds + 6 * prior), ("volume", touches + 4 * prior)):
                w = w * a
                out[(kind, name)] = np.r_[w / max(w.sum(), 1e-9) * 0.97, 0.03]
        return out


def forward(args):
    season, params = args
    store = fs.load()
    simple, rows, out = Simple(store.table), collect((season, params)), []
    c = {(a, b): (t, l, x, y) for a, b, t, l, x, y in counts_table(store, rows).select("game_id", "team", "total", "lean", *KINDS).iter_rows()}
    counts = []
    for r in rows:
        raw = r["raw"]
        s, b = sc.shares(raw, params), simple.shares(r)
        ids, pos = [*raw["ids"], None], [*raw["position"], None]
        for i, who in enumerate(ids):
            last = who is None
            if not last and raw["p_active"][i] == 0:
                continue
            out.append({"game_id": r["game_id"], "season": season, "week": r["week"], "team": r["team"], "gsis_id": who, "pos": pos[i], "rush": s["rush"][i], "pass": s["pass"][i], "rush_full": s["rush_full"][i], "pass_full": s["pass_full"][i], "ret": 1.0 if last else 0.0,
                        "p_active": 1.0 if last else float(raw["p_active"][i]), "snap": 0.0 if last else float(s["snaps"][i]), "played": last or bool(r["played"][i]), **{f"base_{k}_{n}": b[(k, n)][i] for k in KINDS for n in ("td", "volume")}})
        t = c.get((r["game_id"], r["team"]))
        if t:
            x = np.log(max(t[0], 6.0) / 22.0)
            counts.append({"game_id": r["game_id"], "season": season, "week": r["week"], "team": r["team"], **{f"mu_{k}": float(np.exp(np.dot(params["counts"][k], [1, x, t[1]]))) for k in KINDS}, "rush_tds": t[2], "pass_tds": t[3]})
    return pl.DataFrame(out, infer_schema_length=None), pl.DataFrame(counts)


def one_season(season, out):
    """The frozen settings on one season, for the final test. Nothing is fitted or chosen here."""
    out.mkdir(parents=True, exist_ok=True)
    p, c = forward((season, sc.load_params()))
    p.write_parquet(out / "players.parquet")
    c.write_parquet(out / "counts.parquet")


def walk_forward():
    OUT.mkdir(parents=True, exist_ok=True)
    params = sc.load_params()
    with ProcessPoolExecutor(2, get_context("spawn")) as ex:
        parts = list(ex.map(forward, [(s, params) for s in range(2018, TEST[1] + 1)]))
    p, c = pl.concat([a for a, _ in parts], how="vertical_relaxed"), pl.concat([b for _, b in parts])
    # The simpler rule that did best on 2018 to 2020 is the one to beat.
    s = score(p, fs.load(), quiet=True).filter(pl.col("season") <= FIT[1])
    best = {k: min(("td", "volume"), key=lambda n: s.filter(pl.col("kind") == k)[f"base_{n}"].sum()) for k in KINDS}
    p = p.with_columns(pl.col(f"base_{k}_{best[k]}").alias(f"base_{k}") for k in KINDS)
    p.write_parquet(OUT / "players.parquet")
    c.write_parquet(OUT / "counts.parquet")
    print("baseline to beat:", best)
    return p, c


def score(p, store, quiet=False):
    """One row per offensive touchdown: minus log of the share its scorer had, for the model and each simple rule."""
    t = store.table("touchdowns").filter(pl.col("unit") == "offense")
    t = t.join(store.table("touchdowns").group_by("game_id", "team").agg(pl.col("n").min().alias("own")), on=["game_id", "team"]).select("game_id", "team", "kind", "gsis_id", (pl.col("n") == 0).alias("game_first"), (pl.col("n") == pl.col("own")).alias("team_first"))
    q = p.with_columns(pl.col("gsis_id").fill_null("other"))
    known = q.select("game_id", "team", "gsis_id").with_columns(pl.lit(True).alias("in_list"))
    t = t.join(p.select("game_id", "team", "season").unique(), on=["game_id", "team"]).join(known, on=["game_id", "team", "gsis_id"], how="left").with_columns(pl.when(pl.col("in_list")).then(pl.col("gsis_id")).otherwise(pl.lit("other")).alias("gsis_id"))
    cols = {"early": "{k}", "full": "{k}_full", "base_td": "base_{k}_td", "base_volume": "base_{k}_volume"}
    parts = [t.filter(pl.col("kind") == k).join(q.select("game_id", "team", "gsis_id", *[(-pl.col(v.format(k=k)).clip(1e-6, 1).log()).alias(n) for n, v in cols.items()]), on=["game_id", "team", "gsis_id"]) for k in KINDS]
    return pl.concat(parts)


def report(p, c):
    store = fs.load()
    s = score(p, store)
    lines = []
    for label, part in (("game's first TD", s.filter("game_first")), ("club's first TD", s.filter("team_first")), ("all offensive TDs", s)):
        for era, test in (("2021-25", part.filter(pl.col("season").is_between(*TEST))),):
            for kind in KINDS:
                t = test.filter(pl.col("kind") == kind)
                mine = "full" if label.startswith("all") else "early"
                row = {"what": label, "era": era, "kind": kind, "n": len(t), **{k: round(t[k].mean(), 4) for k in ("early", "full", "base_td", "base_volume")}}
                for b in ("base_td", "base_volume"):
                    d, lo, hi = paired((t[mine] - t[b]).to_numpy(), block=t["game_id"].to_numpy())
                    row[f"vs_{b[5:]}"] = f"{d:+.3f} [{lo:+.3f}, {hi:+.3f}]"
                lines.append(row)
    with pl.Config(tbl_rows=60, tbl_cols=20, tbl_width_chars=220, fmt_str_lengths=40):
        print(pl.DataFrame(lines))
        print("by season, all touchdowns and club firsts")
        print(s.group_by("season", "kind").agg(pl.len(), *[pl.col(k).mean().round(4) for k in ("full", "base_td", "base_volume")], *[pl.col(k).filter("team_first").mean().round(4).alias(f"first_{k}") for k in ("early", "full", "base_td", "base_volume")]).sort("season", "kind"))
        a = anytime_rows(p, c, store)
        out = []
        for era, t in (("2018-20, fitted", a.filter(pl.col("season") <= 2020)), ("2021-25", a.filter(pl.col("season").is_between(2021, 2025)))):
            y = t["hit"].to_numpy().astype(float)
            for m in ("model", "base_td", "base_volume"):
                q = np.clip(t[m].to_numpy(), 1e-5, 1 - 1e-5)
                ll = -(y * np.log(q) + (1 - y) * np.log(1 - q))
                out.append({"era": era, "anytime": m, "n": len(t), "brier": round(float(((q - y) ** 2).mean()), 5), "log_loss": round(float(ll.mean()), 5)})
        print(pl.DataFrame(out))
        edges = [0, .03, .06, .1, .15, .25, .35, .5, 1]
        b = a.with_columns(pl.Series("bucket", [f"{100 * edges[i]:.0f} to {100 * edges[i + 1]:.0f}%" for i in np.clip(np.searchsorted(edges, a["model"].to_numpy(), side="right") - 1, 0, len(edges) - 2)]))
        for era, t in (("2018-20, fitted", b.filter(pl.col("season") <= 2020)), ("2021-25", b.filter(pl.col("season").is_between(2021, 2025)))):
            print(era, t.group_by("bucket").agg(pl.len(), pl.col("model").mean().round(4).alias("predicted"), pl.col("hit").mean().round(4).alias("actual")).sort("predicted"))
        x = c.group_by((pl.col("season") >= 2021).alias("test")).agg(*[pl.col(f"mu_{k}").mean().round(3) for k in KINDS], *[pl.col(f"{k}_tds").mean().round(3) for k in KINDS], *[((pl.col(f"{k}_tds") - pl.col(f"mu_{k}")) ** 2 / pl.col(f"mu_{k}")).mean().round(3).alias(f"dispersion_{k}") for k in KINDS],
                                                                     pl.corr(pl.col("rush_tds") - pl.col("mu_rush"), pl.col("pass_tds") - pl.col("mu_pass")).round(3).alias("corr"))
        print(x)
        flat = c.filter(pl.col("season") >= 2021)
        base = c.filter(pl.col("season") <= 2020)
        for k in KINDS:
            y, m, m0 = flat[f"{k}_tds"].to_numpy(), flat[f"mu_{k}"].to_numpy(), base[f"{k}_tds"].mean()
            d = (m - y * np.log(m)) - (m0 - y * np.log(m0))
            print("touchdown count", k, "model minus flat average, Poisson loss:", [round(v, 4) for v in paired(d, block=flat["game_id"].to_numpy())])
        share = p.filter(pl.col("season") >= 2021)
        print("largest share-sum error", max(abs(share.group_by("game_id", "team").agg(pl.col(k).sum())[k] - 1).max() for k in sc.SHARES), "| average 'other' share", share.filter(pl.col("gsis_id").is_null()).select(pl.col("rush", "pass").mean()).row(0),
              "| really scored by unlisted", s.filter(pl.col("season") >= 2021).join(p.select("game_id", "team", "gsis_id"), on=["game_id", "team", "gsis_id"], how="anti").height / s.filter(pl.col("season") >= 2021).height)


def anytime_rows(p, c, store):
    """Rows for players who took a snap: a player who did not is void at every book checked."""
    hit = store.table("touchdowns").filter(pl.col("unit") == "offense").select("game_id", "team", "gsis_id").unique().with_columns(pl.lit(True).alias("hit"))
    a = p.filter(pl.col("gsis_id").is_not_null() & pl.col("played")).join(c.select("game_id", "team", "mu_rush", "mu_pass"), on=["game_id", "team"]).join(hit, on=["game_id", "team", "gsis_id"], how="left").with_columns(pl.col("hit").fill_null(False))
    params, mu = sc.load_params(), {k: a[f"mu_{k}"].to_numpy() for k in KINDS}
    chance = lambda name, r, q: pl.Series(name, sc.anytime(a[r].to_numpy(), a[q].to_numpy(), mu, params))
    return a.with_columns(chance("model", "rush_full", "pass_full"), chance("base_td", "base_rush_td", "base_pass_td"), chance("base_volume", "base_rush_volume", "base_pass_volume"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fit", action="store_true")
    ap.add_argument("--refine", action="store_true")
    a = ap.parse_args()
    if a.fit:
        fit()
    if a.refine:
        refine()
    report(*walk_forward())


if __name__ == "__main__":
    main()
