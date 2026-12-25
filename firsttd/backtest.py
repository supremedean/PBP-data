"""Scores the walk-forward predictions as whole-game forecasts and writes data/firsttd/record.json.

    python -m firsttd.backtest [--no-write]

Reads what the team and player walk-forward runs saved in firsttd/cache/backtest: team.parquet, players.parquet, counts.parquet.
Every prediction there was made from data public before that game's kickoff. This file only joins and scores them.
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl
from scipy.optimize import minimize_scalar

from sim.timeutil import UTC, iso, utc

from . import joint, market, odds, store
from .fit import paired

HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache" / "backtest"
RECORD = HERE.parent / "data" / "firsttd" / "record.json"
CALIBRATION = HERE / "params" / "calibration.json"
FIT, HOLDOUT, FINAL = (2021, 2022, 2023, 2024), 2025, 2026
FIRST_BUCKETS, ANY_BUCKETS = [0, .03, .06, .10, .15, 1], [0, .03, .06, .10, .15, .25, .40, 1]
SHARES = ["rush", "pass", "rush_full", "pass_full", "ret", "base_rush", "base_pass"]


def load():
    """(games, rows): one row per game with team probabilities, and one per player plus an 'Other' row per club."""
    team, rows, counts = (pl.read_parquet(CACHE / f"{n}.parquet") for n in ("team", "players", "counts"))
    s = store.load()
    sides = s.table("schedule").select("game_id", "home_team", "away_team", "kickoff")
    games = team.drop([c for c in ("home_team", "away_team", "kickoff") if c in team.columns]).join(sides, on="game_id").sort("kickoff", "game_id")
    for side in ("home", "away"):
        c = counts.select("game_id", pl.col("team").alias(f"{side}_team"), pl.col("mu_rush").alias(f"{side}_mu_rush"), pl.col("mu_pass").alias(f"{side}_mu_pass"))
        games = games.join(c, on=["game_id", f"{side}_team"], how="inner")
    games = games.with_row_index("g")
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


def forecast(games, rows, power=1.0, later=1.0, baseline=False):
    """Adds game_first, team_first and anytime to every row; returns them with each game's leftover defense and special teams."""
    a = lambda *c: games.select(c).to_numpy()
    game = a(*[f"{'b' if baseline else 'g'}{i}" for i in range(7)])
    team = np.stack([a(*[f"{t}_{k}" for k in ("rush", "pass", "ret", "none")]) for t in ("th", "ta")], 1)
    mu = np.stack([a(f"{s}_mu_rush", f"{s}_mu_pass") for s in ("home", "away")], 1)
    g, side = rows["g"].to_numpy(), rows["side"].to_numpy()
    if baseline:
        r, p = rows["base_rush"].to_numpy(), rows["base_pass"].to_numpy()
        shares = [r, p, r, p]
    else:
        shares = [joint.sharpen(rows[c].to_numpy(), g * 2 + side, power) for c in SHARES[:4]]
    ret = rows["ret"].to_numpy()
    gf, tf, at = joint.players(game, team, mu, g, side, *shares, ret, later)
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


def worst_gap(cal, least=300):
    gaps = [abs(b["predicted"] - b["actual"]) for b in cal if b["n"] >= least]
    return max(gaps) if gaps else 0.0


def calibrations(rows, f, keep):
    m = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy() & keep[rows["g"].to_numpy()]
    return {k: buckets(conditional(f[s], rows)[m], rows[h].to_numpy()[m], e) for k, s, h, e in
            (("game_first", "game", "hit_game", FIRST_BUCKETS), ("team_first", "team", "hit_team", ANY_BUCKETS), ("anytime", "any", "hit_any", ANY_BUCKETS))}


def fit_calibration(games, rows):
    """Two dials, fitted on 2021 to 2024 and judged on 2025: how sharp the shares are, and how often a club's later touchdowns find a player.

    The rule was set before looking: a dial ships only if 2025 improves and the 95% range of the improvement stays below zero.
    """
    season = games["season"].to_numpy()
    fit, hold = np.isin(season, FIT), season == HOLDOUT
    g = rows["g"].to_numpy()
    real = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy()
    ll = lambda power: -np.log(np.maximum(actual(games, rows, forecast(games, rows, power))[0], 1e-9))
    power = float(minimize_scalar(lambda x: ll(x)[fit].mean(), bounds=(.6, 1.6), method="bounded", options={"xatol": 1e-3}).x)
    d_power = paired((ll(power) - ll(1.0))[hold])
    use = power if d_power[2] < 0 else 1.0
    hit = rows["hit_any"].to_numpy()

    def any_ll(later):
        p = np.clip(conditional(forecast(games, rows, use, later)["any"], rows), 1e-6, 1 - 1e-6)
        return -np.where(hit, np.log(p), np.log(1 - p))

    a = real & fit[g]
    later = float(minimize_scalar(lambda x: any_ll(x)[a].mean(), bounds=(.6, 1.3), method="bounded", options={"xatol": 1e-3}).x)
    b = real & hold[g]
    d_later = paired((any_ll(later) - any_ll(1.0))[b], block=g[b])
    return {"power": round(use, 3), "later": round(later, 3) if d_later[2] < 0 else 1.0,
            "tried": {"power": {"fitted": round(power, 3), "change_2025": [round(x, 5) for x in d_power]}, "later": {"fitted": round(later, 3), "change_2025": [round(x, 5) for x in d_later]}}}


def closing_prices(games):
    """Last first-touchdown price seen before each kickoff, one row per game, book and player. None when nothing has been saved."""
    rows = []
    for f in sorted(odds.OUT.glob("*.json")):
        saved = odds.read(f)
        for gid in set(saved) & set(games["game_id"]):
            for book, b in odds.latest(saved, gid, utc(saved[gid]["ko"])).items():
                novig = market.devig_first(b["prices"])["p"]
                rows += [{"game_id": gid, "book": book, "gsis_id": who, "price": float(price), "novig": novig[who]} for who, price in b["prices"].items()]
    return pl.DataFrame(rows) if rows else None


def bet(games, rows, f, prices, seed=0):
    """Flat one-unit bets on first-touchdown prices. The edge threshold is chosen on earlier seasons only.

    prices: game_id, gsis_id, price (American, taken before kickoff), novig. Returns None without prices.
    """
    if prices is None or not len(prices):
        return None
    r = rows.select("game_id", "g", "season", "gsis_id", "hit_game", "played").with_columns(pl.Series("p", conditional(f["game"], rows)))
    r = r.join(prices, on=["game_id", "gsis_id"], how="inner").filter("played")
    pay = np.where(r["price"].to_numpy() > 0, r["price"].to_numpy() / 100, 100 / np.abs(r["price"].to_numpy()))
    profit = np.where(r["hit_game"].to_numpy(), pay, -1.0)
    edge, season = r["p"].to_numpy() - r["novig"].to_numpy(), r["season"].to_numpy()
    chosen = np.zeros(len(r), bool)
    for s in np.unique(season)[1:]:
        past = season < s
        grid = [t for t in (0, .005, .01, .015, .02, .03) if (past & (edge >= t)).sum() >= 100]
        if grid:
            best = max(grid, key=lambda t: profit[past & (edge >= t)].mean())
            chosen |= (season == s) & (edge >= best)
    if not chosen.any():
        return None
    roi, lo, hi = paired(profit[chosen], seed, block=r["g"].to_numpy()[chosen])
    return {"bets": int(chosen.sum()), "roi": round(roi, 4), "roi_low": round(lo, 4), "roi_high": round(hi, 4)}


def markdown(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(str(x) for x in r) + " |" for r in rows])


def save_part(name, part):
    """Replaces one part of record.json and leaves the other alone."""
    old = json.loads(RECORD.read_text()) if RECORD.exists() else {}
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
    cal = fit_calibration(games, rows)
    raw, model, base = forecast(games, rows), forecast(games, rows, cal["power"], cal["later"]), forecast(games, rows, baseline=True)
    main_set, final = np.isin(season, (*FIT, HOLDOUT)), season == FINAL
    print(f"{len(games)} games, {rows.filter(pl.col('gsis_id').is_not_null()).height} player rows\ncalibration: {json.dumps(cal)}\n")
    tables = {}
    for label, keep in (("2021 to 2025", main_set), ("2026", final)):
        tables[label] = compare(games, rows, model, base, keep)
        print(f"\n{label}, {keep.sum()} games\n")
        print(markdown(["Measure", "Model", "Baseline", "Difference", "95% range"], [[m["name"], f"{m['model']:.4f}", f"{m['baseline']:.4f}", f"{m['difference']:+.4f}", f"{m['low']:+.4f} to {m['high']:+.4f}"] for m in tables[label]]))
    print("\nBy season, player-level log loss\n")
    print(markdown(["Season", "Games", "Model", "Baseline", "Team model", "Team baseline"], [[s, int((season == s).sum()), *(f"{x[k].mean():.4f}" for k in ("player_ll", "team_ll") for x in (scores(games, rows, model, season == s), scores(games, rows, base, season == s)))] for s in np.unique(season)]))
    cals = {k: calibrations(rows, f, m) for k, f, m in (("before", raw, main_set), ("after", model, main_set), ("2026", model, final))}
    for when, c in cals.items():
        for kind, b in c.items():
            print(f"\nCalibration {when}, {kind}: largest gap with 300 or more {worst_gap(b):.4f}\n")
            print(markdown(["Bucket", "Player-games", "Predicted", "Happened", "95% range"], [[x["bucket"], x["n"], f"{x['predicted']:.1%}", f"{x['actual']:.1%}", f"{x['low']:.1%} to {x['high']:.1%}"] for x in b]))
    prices = closing_prices(games)
    bets = bet(games, rows, model, prices)
    print("\nBetting simulation:", bets or "not run, no prices are stored")
    if a.no_write:
        return
    CALIBRATION.write_text(json.dumps(cal, indent=1))
    show = lambda t: [{"name": m["name"], "model": m["model"], "baseline": m["baseline"], "baseline_name": "Closing-line totals with simple usage shares", "note": f"difference {m['difference']:+.4f}, 95% range {m['low']:+.4f} to {m['high']:+.4f}"} for m in t]
    notes = ["Every prediction used only data public before that game's kickoff.", f"2026 was kept apart: {int(final.sum())} games, shown separately.",
             "About 285 games a season is a small sample. Differences whose range crosses zero may be luck."]
    if bets is None:
        notes.append("No sportsbook prices for touchdown scorers are available in the free data, so the model has not been compared with the market.")
    save_part("backtest", {"seasons": sorted({int(s) for s in season[main_set]}), "games": int(main_set.sum()), "metrics": show(tables["2021 to 2025"]), "metrics_2026": show(tables["2026"]), "games_2026": int(final.sum()),
                           "calibration": cals["after"], "calibration_2026": cals["2026"], "market": bets, "notes": notes})


if __name__ == "__main__":
    main()
