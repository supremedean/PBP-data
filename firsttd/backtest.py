"""Scores the walk-forward predictions as whole-game forecasts and writes data/firsttd/record.json.

    python -m firsttd.backtest [--no-write]

Reads what the team and player walk-forward runs saved in firsttd/cache/backtest: team.parquet, players.parquet, counts.parquet.
Every prediction there was made from data public before that game's kickoff. This file only joins and scores them.
"""
import argparse
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
from scipy.optimize import minimize, minimize_scalar

from sim.timeutil import UTC, iso, utc

from . import joint, market, odds, store
from .fit import blend, paired

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache" / "backtest"
RECORD = HERE.parent / "data" / "firsttd" / "record.json"
CALIBRATION = HERE / "params" / "calibration.json"
SEASONS = (2021, 2025)           # developed on. 2026 is scored once, by firsttd/holdout.py, and never here
FIRST_BUCKETS, ANY_BUCKETS = [0, .03, .06, .10, .15, 1], [0, .03, .06, .10, .15, .25, .40, 1]
SHARES = ["rush", "pass", "rush_full", "pass_full", "ret", "base_rush_td", "base_pass_td", "base_rush_volume", "base_pass_volume", "base_rush", "base_pass"]
# The yardstick: the closing line's team chances times the average of a player's season touchdown share and his share of the last
# five games' carries or targets. The average beat both of its parts on 2018 to 2020, before the test seasons.
BASELINE = "Closing-line totals with average touchdown and recent usage shares"


def load(seasons=SEASONS, cache=CACHE):
    """(games, rows) for the seasons from the first to the last given: one row per game with team probabilities, and one per player plus an 'Other' row per club."""
    team, rows, counts = (pl.read_parquet(Path(cache) / f"{n}.parquet").filter(pl.col("season").is_between(*seasons)) for n in ("team", "players", "counts"))
    s = store.load()
    sides = s.table("schedule").select("game_id", "home_team", "away_team", "kickoff")
    games = team.drop([c for c in ("home_team", "away_team", "kickoff") if c in team.columns]).join(sides, on="game_id").sort("kickoff", "game_id")
    for side in ("home", "away"):
        c = counts.select("game_id", pl.col("team").alias(f"{side}_team"), pl.col("mu_rush").alias(f"{side}_mu_rush"), pl.col("mu_pass").alias(f"{side}_mu_pass"))
        games = games.join(c, on=["game_id", f"{side}_team"], how="inner")
    games = games.with_row_index("g")
    rows = rows.with_columns(((pl.col(f"base_{k}_td") + pl.col(f"base_{k}_volume")) / 2).alias(f"base_{k}") for k in ("rush", "pass"))
    listed = rows.filter(pl.col("gsis_id").is_not_null()).select("game_id", "team", "gsis_id", "pos", "p_active", "played", *[pl.col(c).fill_null(0).cast(pl.Float64) for c in SHARES])
    # Whatever the listed players leave belongs to "Other".
    other = listed.group_by("game_id", "team").agg(((1 - pl.col(c).sum()).clip(0, 1) if c != "ret" else pl.lit(0.0)).alias(c) for c in SHARES)
    other = other.with_columns(pl.lit(None, dtype=pl.String).alias("gsis_id"), pl.lit("other").alias("pos"), pl.lit(1.0).alias("p_active"), pl.lit(True).alias("played"))
    rows = pl.concat([listed.with_columns(pl.col("p_active").cast(pl.Float64), pl.col("played").cast(pl.Boolean)), other.select(listed.columns)], how="vertical_relaxed")
    rows = rows.join(games.select("game_id", "g", "season", "home_team"), on="game_id").with_columns((pl.col("team") != pl.col("home_team")).cast(pl.Int64).alias("side"))
    # What happened. Interception and fumble returns belong to the defense. Kick and punt returns go to the returner only if
    # the player model gives returners a share of them; otherwise they count for the defense and special teams.
    units = ["offense", "special"] if rows["ret"].max() > 0 else ["offense"]
    own = s.table("touchdowns").filter(pl.col("game_id").is_in(games["game_id"].implode()))
    credit = own.filter(pl.col("unit").is_in(units))
    first_own = own.sort("game_id", "n").unique(["game_id", "team"], keep="first").filter(pl.col("unit").is_in(units)).select("game_id", "team", "gsis_id", pl.lit(True).alias("hit_team"))
    first = own.filter((pl.col("n") == 0) & pl.col("unit").is_in(units)).select("game_id", "team", "gsis_id", pl.lit(True).alias("hit_game"))
    rows = rows.join(first, on=["game_id", "team", "gsis_id"], how="left").join(first_own, on=["game_id", "team", "gsis_id"], how="left")
    rows = rows.join(credit.group_by("game_id", "team", "gsis_id").agg(pl.lit(True).alias("hit_any")), on=["game_id", "team", "gsis_id"], how="left")
    return games, rows.with_columns(pl.col("hit_game", "hit_team", "hit_any").fill_null(False)).sort("g", "side", "gsis_id")


def forecast(games, rows, power=1.0, tilt=(0.0, 1.0), baseline=False, line=None, shares=None):
    """Adds game_first, team_first and anytime to every row; returns them with each game's leftover defense and special teams.

    baseline  uses the simple rule for both parts. To swap one part at a time: line=True takes the closing line's team chances in
              place of the team model's, "drive" the drive model alone, and shares names the player shares ("base", "base_td" or "base_volume" columns, or "model").
    """
    line, shares = baseline if line is None else line, shares or ("base" if baseline else "model")
    a = lambda *c: games.select(c).to_numpy()
    if line == "blend":
        games = games.with_columns(pl.Series(f"g{i}", c) for i, c in enumerate(blend(a(*[f"d{i}" for i in range(7)]), a(*[f"b{i}" for i in range(7)]), .75).T))
        line = False
    game = a(*[f"{'d' if line == 'drive' else 'b' if line else 'g'}{i}" for i in range(7)])
    team = np.stack([a(*[f"{t}_{k}" for k in ("rush", "pass", "ret", "none")]) for t in ("th", "ta")], 1)
    mu = np.stack([a(f"{s}_mu_rush", f"{s}_mu_pass") for s in ("home", "away")], 1)
    g, side = rows["g"].to_numpy(), rows["side"].to_numpy()
    if shares != "model":
        name = shares.split("_")
        r, p = (rows["_".join([name[0], k, *name[1:]])].to_numpy() for k in ("rush", "pass"))
        shares_ = [r, p, r, p]
    else:
        shares_ = [joint.sharpen(rows[c].to_numpy(), g * 2 + side, power) for c in SHARES[:4]]
    ret = rows["ret"].to_numpy()
    gf, tf, at = joint.players(game, team, mu, g, side, *shares_, ret, 1.0, rows["p_active"].to_numpy(), tuple(tilt))
    dst = game[:, [4, 5]] * (1 - np.bincount(g * 2 + side, ret, 2 * len(game)).reshape(-1, 2))
    total = np.bincount(g, gf, len(game)) + dst.sum(1) + game[:, 6]
    if np.abs(total - 1).max() > 1e-6 or (gf > tf + 1e-9).any() or (tf > at + 1e-9).any():
        raise ValueError(f"hard rule 5 fails: sums off by up to {np.abs(total - 1).max():.2g}")
    return {"game": gf, "team": tf, "any": at, "dst": dst, "none": game[:, 6], "outcome": game}


def actual(games, rows, f):
    """Probability given to what happened, and the sum of squares, for every game."""
    n, g = len(games), rows["g"].to_numpy()
    hit = rows["hit_game"].to_numpy()
    y = games["y"].to_numpy()
    p = np.bincount(g[hit], f["game"][hit], n)
    named = np.bincount(g[hit], minlength=n) > 0
    other, side = rows["gsis_id"].is_null().to_numpy(), rows["side"].to_numpy()
    who = np.full((n, 2), 0.0)
    who[g[other], side[other]] = f["game"][other]
    fill = np.where(y == 6, f["none"], np.where(y >= 4, f["dst"][np.arange(n), np.clip(y - 4, 0, 1)], who[np.arange(n), np.clip(y // 2, 0, 1)]))
    p = np.where(named, p, fill)
    squares = np.bincount(g, f["game"] ** 2, n) + (f["dst"] ** 2).sum(1) + f["none"] ** 2
    return p, squares - 2 * p + 1


def conditional(p, rows):
    """Chance given that he plays, which is what a bet is graded on."""
    return np.minimum(1, p / np.maximum(rows["p_active"].to_numpy(), 0.02))


def buckets(p, hit, edges, seed=0):
    out = []
    for lo, hi in zip(edges, edges[1:]):
        m = (p >= lo) & (p < hi) if hi < 1 else p >= lo
        n = int(m.sum())
        if not n:
            continue
        x = hit[m].mean()
        z = 1.96  # Wilson range
        mid, half = (x + z * z / 2 / n) / (1 + z * z / n), z * np.sqrt(x * (1 - x) / n + z * z / 4 / n / n) / (1 + z * z / n)
        name = f"under {hi:.0%}" if lo == 0 else f"over {lo:.0%}" if hi == 1 else f"{lo:.0%} to {hi:.0%}"
        out.append({"bucket": name, "n": n, "predicted": round(float(p[m].mean()), 4), "actual": round(float(x), 4), "low": round(float(max(0, mid - half)), 4), "high": round(float(mid + half), 4)})
    return out


def pooled(o):
    return np.c_[o[:, 0] + o[:, 1], o[:, 2] + o[:, 3], o[:, 4] + o[:, 5], o[:, 6]]


def scores(games, rows, f, keep):
    """Every headline number on the games in `keep` (a mask over games)."""
    p, sq = actual(games, rows, f)
    y = np.array([0, 0, 1, 1, 2, 2, 3])[games["y"].to_numpy()]
    t = pooled(f["outcome"])
    g = rows["g"].to_numpy()
    real = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy() & keep[g]
    out = {"player_ll": -np.log(np.maximum(p, 1e-9)), "player_brier": sq, "team_ll": -np.log(t[np.arange(len(y)), y]), "club_brier": ((t - np.eye(4)[y]) ** 2).sum(1)}
    out = {k: v[keep] for k, v in out.items()}
    for k, h in (("game", "hit_game"), ("team", "hit_team"), ("any", "hit_any")):
        out[f"{k}_brier"] = (conditional(f[k], rows)[real] - rows[h].to_numpy()[real]) ** 2
    listed = rows["gsis_id"].is_not_null().to_numpy()
    order = np.lexsort((-np.where(listed, f["game"], -1), g))
    rank = np.arange(len(g)) - np.searchsorted(g[order], g[order])
    top = np.zeros(len(g), bool)
    top[order[rank < 3]] = True
    out["top3"] = (np.bincount(g[top & rows["hit_game"].to_numpy()], minlength=len(games)) > 0)[keep]
    out["real"] = real
    return out


METRICS = [("player_ll", "Player-level first TD log loss, whole game"), ("player_brier", "Player-level first TD Brier, whole game"), ("team_ll", "Team-level first TD log loss"), ("club_brier", "Team-level first TD Brier"),
           ("game_brier", "First TD Brier, per player"), ("team_brier", "Team first TD Brier, per player"), ("any_brier", "Anytime TD Brier, per player"), ("top3", "First scorer among the top 3 names")]


def compare(games, rows, model, base, keep):
    a, b = scores(games, rows, model, keep), scores(games, rows, base, keep)
    block = rows["g"].to_numpy()[a["real"]]
    out = []
    for key, name in METRICS:
        x, y = (v[key].astype(float) for v in (a, b))
        per_player = key in ("game_brier", "team_brier", "any_brier")
        d, lo, hi = paired(x - y, block=block if per_player else None)
        out.append({"key": key, "name": name, "model": round(float(x.mean()), 5), "baseline": round(float(y.mean()), 5), "difference": round(d, 5), "low": round(lo, 5), "high": round(hi, 5)})
    return out


LADDER = [("Closing line, touchdown shares", True, "base_td"), ("Closing line, recent usage shares", True, "base_volume"), ("Closing line, average of both (the baseline)", True, "base"),
          ("Drive model alone, model shares", "drive", "model"), ("Drive model at 75%, model shares", "blend", "model")]


def ladder(games, rows, model, keep):
    """Where the gain comes from: each simpler version's scorer log loss and anytime Brier, and the model's lead over it."""
    a, out = scores(games, rows, model, keep), []
    block = rows["g"].to_numpy()[a["real"]]
    for name, line, shares in LADDER:
        b = scores(games, rows, forecast(games, rows, line=line, shares=shares), keep)
        d, e = paired(a["player_ll"] - b["player_ll"]), paired(a["any_brier"] - b["any_brier"], block=block)
        out.append({"name": name, "log_loss": round(float(b["player_ll"].mean()), 4), "lead": [round(x, 4) for x in d], "anytime_brier": round(float(b["any_brier"].mean()), 5), "anytime_lead": [round(x, 5) for x in e], "top3": round(float(b["top3"].mean()), 3)})
    return out


def worst_gap(cal, least=300):
    gaps = [abs(b["predicted"] - b["actual"]) for b in cal if b["n"] >= least]
    return max(gaps) if gaps else 0.0


def calibrations(rows, f, keep):
    m = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy() & keep[rows["g"].to_numpy()]
    return {k: buckets(conditional(f[s], rows)[m], rows[h].to_numpy()[m], e) for k, s, h, e in
            (("game_first", "game", "hit_game", FIRST_BUCKETS), ("team_first", "team", "hit_team", ANY_BUCKETS), ("anytime", "any", "hit_any", ANY_BUCKETS))}


TILTS = ("power", "tilt")
FLAT = {"power": 1.0, "tilt": [0.0, 1.0]}


def dial_loss(games, rows, dial, value, cal):
    """(loss, block) for one dial: per game for the shares, per player who played for anytime."""
    f = forecast(games, rows, **{**cal, dial: value})
    if dial == "power":
        return -np.log(np.maximum(actual(games, rows, f)[0], 1e-9)), None
    p, hit = np.clip(conditional(f["any"], rows), 1e-6, 1 - 1e-6), rows["hit_any"].to_numpy()
    return -np.where(hit, np.log(p), np.log(1 - p)), rows["g"].to_numpy()


def fit_dial(games, rows, dial, cal, use):
    """The value of one dial that scores best on the games in `use`."""
    g, real = rows["g"].to_numpy(), (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy()
    if dial == "power":
        return round(float(minimize_scalar(lambda x: dial_loss(games, rows, dial, x, cal)[0][use].mean(), bounds=(.6, 1.6), method="bounded", options={"xatol": 1e-3}).x), 3)
    keep = real & use[g]
    best = minimize(lambda x: dial_loss(games, rows, dial, (x[0], float(np.exp(x[1]))), cal)[0][keep].mean(), [0.0, 0.0], method="Nelder-Mead", options={"xatol": 2e-3, "fatol": 1e-7, "initial_simplex": [[0, 0], [.05, 0], [0, .05]]})
    return [round(float(best.x[0]), 3), round(float(np.exp(best.x[1])), 3)]


def fit_calibration(games, rows):
    """Two dials, each a monotone correction: how sharp the shares are inside a club, and the log odds of scoring only later.

    Walk forward: every season after the first is corrected with a dial fitted on the seasons before it, never its own. A dial ships
    only if the 95% range of its improvement over all those seasons stays below zero, a rule set before looking. The shipped value
    is then fitted on every season. "walk" holds what each season would have used, for honest scores.
    """
    season = games["season"].to_numpy()
    g, real = rows["g"].to_numpy(), (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy()
    out, tried = {k: v for k, v in FLAT.items()}, {}
    years = sorted(set(season.tolist()))
    walk = {s: dict(FLAT) for s in years}
    for dial in TILTS:
        base = {k: out[k] for k in TILTS}
        diffs, blocks, fitted = [], [], {}
        for s in years[1:]:
            fitted[s] = fit_dial(games, rows, dial, base, season < s)
            new, block = dial_loss(games, rows, dial, fitted[s], base)
            keep = season == s if block is None else real & (season[g] == s)
            diffs.append((new - dial_loss(games, rows, dial, FLAT[dial], base)[0])[keep])
            blocks.append(np.flatnonzero(keep) if block is None else block[keep])
        change = paired(np.concatenate(diffs), block=np.concatenate(blocks)) if diffs else (0.0, 0.0, 0.0)
        ships = change[2] < 0
        if ships:
            out[dial] = fit_dial(games, rows, dial, base, np.ones(len(games), bool))
            for s, v in fitted.items():
                walk[s][dial] = v
        tried[dial] = {"fitted": {str(k): v for k, v in fitted.items()}, "change": [round(x, 5) for x in change], "ships": bool(ships)}
    return {**out, "tried": tried, "walk": {str(k): v for k, v in walk.items()}}


def walk_forecast(games, rows, cal):
    """Each season's forecast with the dials fitted on earlier seasons only."""
    season, g = games["season"].to_numpy(), rows["g"].to_numpy()
    out = forecast(games, rows)
    for s in np.unique(season):
        dials = cal["walk"].get(str(s), FLAT)
        if dials != FLAT:
            f = forecast(games, rows, **dials)
            for k in out:
                here = season[g] == s if k in ("game", "team", "any") else season == s
                out[k] = np.where(here if out[k].ndim == 1 else here[:, None], f[k], out[k])
    return out


def saved_prices(games, rows, f, hours=1.0, root=None):
    """First-touchdown prices seen by `hours` before each kickoff, with the last ones before kickoff beside them.

    One row per game, book and selection: game_id, book, gsis_id (or "DST:KC", "NO_TD"), price, novig, close, close_novig.
    None when nothing has been saved. An hour out the inactives are known, as the backtest's own forecasts assume.
    """
    index = {gid: i for i, gid in enumerate(games["game_id"])}
    clubs, out = games.select("home_team", "away_team").rows(), []
    who_, g, p = rows["gsis_id"].to_list(), rows["g"].to_numpy(), f["game"]
    for file in sorted(Path(root or odds.OUT).glob("*.json")):
        saved = odds.read(file)
        for gid in sorted(set(saved) & set(index)):
            i, ko = index[gid], utc(saved[gid]["ko"])
            mine = np.flatnonzero(g == i)
            chances = {who_[k]: float(p[k]) for k in mine if who_[k]}
            other = float(sum(p[k] for k in mine if not who_[k]))
            dst = dict(zip(clubs[i], map(float, f["dst"][i])))
            clean = lambda prices: market.devig_first(prices, **market.unpriced(prices, chances, other, dst, f["none"][i]))["p"]
            last = odds.latest(saved, gid, ko)
            for book, b in odds.latest(saved, gid, ko - timedelta(hours=hours)).items():
                end = last.get(book, {}).get("prices") or {}
                novig, close = clean(b["prices"]), clean(end) if end else {}
                out += [{"game_id": gid, "book": book, "gsis_id": who, "price": float(price), "novig": novig[who], "close": None if who not in end else float(end[who]), "close_novig": close.get(who)} for who, price in b["prices"].items()]
    return pl.DataFrame(out, infer_schema_length=None) if out else None


THRESHOLDS = (0, .005, .01, .015, .02, .03)


def bet(games, rows, f, prices, seed=0, least=100):
    """Flat one-unit bets on players to score first. The edge threshold is chosen on earlier seasons only.

    prices: game_id, gsis_id, price (American, seen before kickoff), novig, and optionally book, close and close_novig. A player is bet
    once a game, at the best price shown. A player without a snap is refunded, so he is not a bet. Defenses and "no touchdown"
    are not bet. Returns None without prices, and {"bets": 0} when no earlier season has `least` bets to choose a threshold from.
    """
    if prices is None or not len(prices):
        return None
    r = rows.select("game_id", "g", "season", "gsis_id", "hit_game", "played").with_columns(pl.Series("p", conditional(f["game"], rows)))
    r = r.join(prices, on=["game_id", "gsis_id"], how="inner").with_columns(pl.col("price").map_elements(market.decimal, return_dtype=pl.Float64).alias("pays"))
    void = r.filter(~pl.col("played")).select("game_id", "gsis_id").n_unique()
    r = r.filter("played").sort(["g", "gsis_id", "pays", "novig"], descending=[False, False, True, False]).unique(["g", "gsis_id"], keep="first", maintain_order=True)
    profit = np.where(r["hit_game"].to_numpy(), r["pays"].to_numpy() - 1, -1.0)
    edge, season = r["p"].to_numpy() - r["novig"].to_numpy(), r["season"].to_numpy()
    chosen, used = np.zeros(len(r), bool), {}
    for s in np.unique(season)[1:]:
        past = season < s
        grid = [t for t in THRESHOLDS if (past & (edge >= t)).sum() >= least]
        if grid:
            used[int(s)] = max(grid, key=lambda t: profit[past & (edge >= t)].mean())
            chosen |= (season == s) & (edge >= used[int(s)])
    if not chosen.any():
        return {"bets": 0, "void": void, "thresholds": used}
    g = r["g"].to_numpy()
    roi, lo, hi = paired(profit[chosen], seed, block=g[chosen])
    out = {"bets": int(chosen.sum()), "void": void, "thresholds": used, "roi": round(roi, 4), "roi_low": round(lo, 4), "roi_high": round(hi, 4)}
    if "close_novig" in r.columns:
        there = chosen & r["close_novig"].is_not_null().to_numpy()    # a player taken off the board before kickoff has no close
        if there.any():
            clv = r["pays"].to_numpy()[there] * r["close_novig"].to_numpy()[there].astype(float) - 1
            c, lo, hi = paired(clv, seed, block=g[there])
            better = r["pays"].to_numpy()[there] > np.array([market.decimal(x) for x in r["close"].to_numpy()[there]])
            out |= {"clv": round(c, 4), "clv_low": round(lo, 4), "clv_high": round(hi, 4), "clv_bets": int(there.sum()), "beat_close": round(float(better.mean()), 4)}
    return out


def versus_market(games, rows, f, prices):
    """Model against the no-vig market on the same outcomes: each priced selection, and everything else as one.

    One board per game: the book that lists the most selections. None without prices.
    """
    if prices is None or not len(prices):
        return None
    y, index = games["y"].to_numpy(), {gid: i for i, gid in enumerate(games["game_id"])}
    clubs = games.select("home_team", "away_team").rows()
    model = {(gid, who): p for gid, who, p in zip(rows["game_id"], rows["gsis_id"], f["game"]) if who}
    won = dict(rows.filter(pl.col("hit_game") & pl.col("gsis_id").is_not_null()).select("game_id", "gsis_id").iter_rows())
    ours, theirs, pairs = [], [], []
    for (gid,), board in prices.group_by(["game_id"], maintain_order=True):
        i = index[gid]
        size = board.group_by("book").len().sort(["len", "book"], descending=[True, False])["book"][0]
        board = board.filter(pl.col("book") == size)
        extra = {market.NO_TD: float(f["none"][i]), **{market.DST + c: float(d) for c, d in zip(clubs[i], f["dst"][i])}}
        names = board["gsis_id"].to_list()
        a = np.array([model.get((gid, n), extra.get(n, 0.0)) for n in names])
        b = board["novig"].to_numpy()
        a, b = np.r_[a, max(1 - a.sum(), 0)], np.r_[b, max(1 - b.sum(), 0)]
        what = market.NO_TD if y[i] == 6 else market.DST + clubs[i][y[i] - 4] if y[i] >= 4 else won.get(gid)
        k = names.index(what) if what in names else len(names)
        ours.append(-np.log(max(a[k], 1e-6)))
        theirs.append(-np.log(max(b[k], 1e-6)))
        pairs.append((a, b, k))
    d = paired(np.array(ours) - np.array(theirs))
    return {"games": len(ours), "log_loss_model": round(float(np.mean(ours)), 4), "log_loss_market": round(float(np.mean(theirs)), 4), "difference": [round(x, 4) for x in d], "blend_weight": market.learn_weight(pairs)["w"]}


def markdown(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def save_part(name, part):
    """Replaces one part of record.json and leaves the other alone."""
    old = json.loads(RECORD.read_text()) if RECORD.exists() else {}
    if old.get(name) == json.loads(json.dumps(part)):
        return
    old.update({"updated": iso(datetime.now(UTC)), name: part})
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    tmp = RECORD.with_suffix(".tmp")
    tmp.write_text(json.dumps(old, separators=(",", ":")))
    os.replace(tmp, RECORD)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    games, rows = load()
    season = games["season"].to_numpy()
    label, everyone = f"{SEASONS[0]} to {SEASONS[1]}", np.ones(len(games), bool)
    cal = fit_calibration(games, rows)
    raw, model, base = forecast(games, rows), walk_forecast(games, rows, cal), forecast(games, rows, baseline=True)
    print(f"{len(games)} games, {rows.filter(pl.col('gsis_id').is_not_null()).height} player rows\ncalibration: {json.dumps(cal)}")
    table = compare(games, rows, model, base, everyone)
    print(f"\n{label}\n")
    print(markdown(["Measure", "Model", "Baseline", "Difference", "95% range"], [[m["name"], f"{m['model']:.4f}", f"{m['baseline']:.4f}", f"{m['difference']:+.4f}", f"{m['low']:+.4f} to {m['high']:+.4f}"] for m in table]))
    print("\nBy season, player-level log loss\n")
    print(markdown(["Season", "Games", "Model", "Baseline", "Team model", "Team baseline"], [[s, int((season == s).sum()), *(f"{x[k].mean():.4f}" for k in ("player_ll", "team_ll") for x in (scores(games, rows, model, season == s), scores(games, rows, base, season == s)))] for s in np.unique(season)]))
    cals = {k: calibrations(rows, f, everyone) for k, f in (("before", raw), ("after", model))}
    for when, c in cals.items():
        for kind, b in c.items():
            print(f"\nCalibration {when}, {kind}: largest gap with 300 or more {worst_gap(b):.4f}\n")
            print(markdown(["Bucket", "Player-games", "Predicted", "Happened", "95% range"], [[x["bucket"], x["n"], f"{x['predicted']:.1%}", f"{x['actual']:.1%}", f"{x['low']:.1%} to {x['high']:.1%}"] for x in b]))
    rungs = ladder(games, rows, model, everyone)
    span = lambda v, n: f"{v[0]:+.{n}f} ({v[1]:+.{n}f} to {v[2]:+.{n}f})"
    print(f"\nEvery part swapped out, {label}\n")
    print(markdown(["Other version", "Scorer log loss", "Model's lead", "Anytime Brier", "Model's lead", "Top 3"], [[x["name"], f"{x['log_loss']:.4f}", span(x["lead"], 4), f"{x['anytime_brier']:.4f}", span(x["anytime_lead"], 4), f"{x['top3']:.1%}"] for x in rungs]))
    prices = saved_prices(games, rows, model)
    versus, bets = versus_market(games, rows, model, prices), bet(games, rows, model, prices)
    result = None if versus is None else {**versus, "roi": None, "roi_low": None, "roi_high": None, **bets}
    print("\nMarket comparison and betting simulation:", result or "not run, no prices are stored")
    if a.no_write:
        return
    CALIBRATION.write_text(json.dumps(cal, indent=1))
    show = lambda t: [{"name": m["name"], "model": m["model"], "baseline": m["baseline"], "baseline_name": BASELINE, "note": f"difference {m['difference']:+.4f}, 95% range {m['low']:+.4f} to {m['high']:+.4f}"} for m in t]
    notes = ["Every prediction used only data public before that game's kickoff.", "2026 is left out. It is scored once, after the season, by the final test.",
             "About 285 games a season is a small sample. Differences whose range crosses zero may be luck."]
    if prices is None:
        notes.append("There are no first touchdown prices from before 2026, so these seasons can't be compared with the market.")
    save_part("backtest", {"seasons": sorted({int(s) for s in season}), "games": len(games), "metrics": show(table), "metrics_2026": [], "games_2026": 0,
                           "calibration": cals["after"], "calibration_2026": {}, "market": result, "ladder": rungs, "ladder_2026": [], "notes": notes})


if __name__ == "__main__":
    main()
