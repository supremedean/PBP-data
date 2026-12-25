"""Replays past weeks: fits on what was public before each week, simulates its games and compares with results and closing lines.

    python -m sim.backtest.games --seasons 2024 2025 [--sims 2000] [--out folder]

Everything for a week is fitted at the first kickoff of that week. Real results are read only to grade it.
"""
import argparse
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from ..engine import game as gm
from ..engine.game import Game
from ..ingest.store import Store
from ..models.league import SEASONS, League, fit
from ..models.strength import Strength, anchor, scored
from ..models.teams import matchup, team_effects


def season_margin(results, schedule, season, at):
    """The simple baseline: average point margin this season, filled in with three games of last season's, plus home field."""
    g = results.join(schedule.select("game_id", "season", "home_team", "away_team"), on="game_id").filter(pl.col("season") >= season - 1)
    rows = pl.concat([g.select("season", pl.col(a).alias("team"), (pl.col(f"{x}_score") - pl.col(f"{y}_score")).alias("m"), (pl.col("home_score") + pl.col("away_score")).alias("t")) for a, x, y in (("home_team", "home", "away"), ("away_team", "away", "home"))])
    old = dict(rows.filter(pl.col("season") == season - 1).group_by("team").agg(pl.struct(pl.col("m").mean(), pl.col("t").mean())).iter_rows())
    out = {}
    for team in old:
        now = rows.filter((pl.col("season") == season) & (pl.col("team") == team))
        n = len(now)
        out[team] = tuple((now[k].sum() + 3 * old[team][k]) / (n + 3) for k in ("m", "t"))
    return out, (g["home_score"] - g["away_score"]).mean()


STATS = ["plays", "attempts", "completions", "pass_yards", "carries", "rush_yards", "sacks"]


def simulated_stats(log, sims, games):
    """Average team totals: one array per stat, games by [home, away]. Scrambles count as carries, as in a box score."""
    k, slot = log["kind"], (log["sim"] // sims) * 2 + log["off"]
    count = lambda m, w=None: np.bincount(slot[m], None if w is None else w[m], minlength=2 * games).reshape(games, 2) / sims
    throw, caught = k == gm.PASS, (k == gm.PASS) & np.isin(log["result"], [gm.COMPLETE, gm.FUMBLE_LOST])
    carry = np.isin(k, [gm.RUN, gm.SCRAMBLE, gm.KNEEL])
    y = log["yards"].astype(float)
    return dict(zip(STATS, (count(np.isin(k, [gm.RUN, gm.PASS, gm.SACK, gm.SCRAMBLE])), count(throw), count(caught), count(caught, y), count(carry), count(carry, y), count(k == gm.SACK))))


def real_stats(plays):
    """The same totals from real games."""
    p = plays.filter((pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("down").is_not_null() & pl.col("play_type").is_in(["pass", "run", "qb_kneel"]))
    one = lambda e: e.fill_null(False).cast(pl.Float64)
    throw = (pl.col("pass") == 1) & (pl.col("sack") == 0) & (pl.col("qb_scramble") == 0)
    carry = pl.col("play_type").is_in(["run", "qb_kneel"])
    return p.group_by("game_id", pl.col("posteam").alias("team")).agg(
        pl.col("season").first(), one(pl.col("play_type") != "qb_kneel").sum().alias("plays"), one(throw).sum().alias("attempts"), one(throw & (pl.col("complete_pass") == 1)).sum().alias("completions"),
        (one(throw) * pl.col("yards_gained").fill_null(0)).sum().alias("pass_yards"), one(carry).sum().alias("carries"), (one(carry) * pl.col("yards_gained").fill_null(0)).sum().alias("rush_yards"), one(pl.col("sack") == 1).sum().alias("sacks"))


def season_stats(stats, season):
    """The simple baseline: a team's average this season, filled in with three games of last season's."""
    a = stats.filter(pl.col("season") == season - 1).group_by("team").agg(pl.col(STATS).mean())
    b = stats.filter(pl.col("season") == season).group_by("team").agg(pl.len().alias("n"), pl.col(STATS).sum())
    j = a.join(b, on="team", how="left", suffix="_now").fill_null(0)
    return {r["team"]: {s: (r[f"{s}_now"] + 3 * r[s]) / (r["n"] + 3) for s in STATS} for r in j.iter_rows(named=True)}


def week(job):
    season, number, sims = job
    store = Store()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number) & (pl.col("game_type") == "REG")).sort("kickoff", "game_id")
    at = games["kickoff"].min() - timedelta(seconds=1)
    view = store.view(at)
    plays = view.read("plays").filter(pl.col("season") > season - SEASONS)
    league = League(fit(plays, at))
    effects = team_effects(plays, league, at, season)
    strength = Strength(scored(view.read("plays"))).rate(at, season)
    simple, edge = season_margin(view.read("results"), store.table("schedule"), season, at)
    games = games.to_dicts()
    pairs = [(g["home_team"], g["away_team"], g["location"] == "Neutral") for g in games]
    targets = [strength.expect(*p) for p in pairs]
    shifts, quality = anchor(league, [matchup(effects, *p) for p in pairs], targets, seed=season * 100 + number)
    every = Game(league, sims * len(games), season * 1000 + number, shifts={k: np.repeat(np.stack([s[k] for s in shifts], 1), sims, 1) for k in shifts[0]})
    stats = simulated_stats(every.play(), sims, len(games))
    # The same games with overall strength but no team style, to see whether style earns its place.
    bare, _ = anchor(league, [{} for _ in pairs], targets, seed=season * 100 + number)
    plain = Game(league, sims * len(games), season * 1000 + number, shifts={k: np.repeat(np.stack([s[k] for s in bare], 1), sims, 1) for k in bare[0]})
    plain = simulated_stats(plain.play(), sims, len(games))
    usual, actual = season_stats(real_stats(plays), season), real_stats(store.table("plays").filter((pl.col("season") == season) & (pl.col("week") == number)))
    actual = {(r["game_id"], r["team"]): r for r in actual.iter_rows(named=True)}
    rows = []
    for j, (g, (h, a, neutral)) in enumerate(zip(games, pairs)):
        score = every.score[:, j * sims:(j + 1) * sims]
        m, t = score[0] - score[1], score.sum(0)
        rows.append({"game_id": g["game_id"], "season": season, "week": number, "margin": m.mean(), "total": t.mean(), "win": (m > 0).mean() + 0.5 * (m == 0).mean(), "margin_sd": m.std(), "total_sd": t.std(),
                     "target_margin": targets[j][0] - targets[j][1], "target_total": sum(targets[j]), "quality_home": quality[j][0], "quality_away": quality[j][1],
                     "simple_margin": (simple[h][0] - simple[a][0]) + (0 if neutral else edge), "simple_total": (simple[h][1] + simple[a][1]) / 2,
                     **{f"{side}_{s}_{who}": float(v) for i, (side, team) in enumerate((("home", h), ("away", a))) for s in STATS
                        for who, v in (("sim", stats[s][j, i]), ("plain", plain[s][j, i]), ("usual", usual[team][s]), ("real", actual.get((g["game_id"], team), {}).get(s, np.nan)))}})
    return rows


def run(seasons, sims, workers=4):
    jobs = [(s, w, sims) for s in seasons for w in range(1, 19)]
    store = Store()
    done = set(store.table("schedule").join(store.table("results"), on="game_id").select("season", "week").unique().iter_rows())
    # Fresh processes: polars can hang in forked ones.
    with get_context("spawn").Pool(workers) as pool:
        out = pl.DataFrame([r for rows in pool.imap(week, [j for j in jobs if j[:2] in done]) for r in rows])
    return out.join(store.table("results").select("game_id", "home_score", "away_score"), on="game_id").join(store.table("lines").select("game_id", "spread_line", "total_line", "home_moneyline", "away_moneyline"), on="game_id", how="left")


def report(d):
    m, t = d["home_score"] - d["away_score"], d["home_score"] + d["away_score"]
    rows = []
    for name, a, b in (("simulator", "margin", "total"), ("season average", "simple_margin", "simple_total"), ("closing line", "spread_line", "total_line")):
        rows.append((name, (d[a] - m).abs().mean(), ((d[a] - m) ** 2).mean() ** 0.5, (d[b] - t).abs().mean(), ((d[b] - t) ** 2).mean() ** 0.5))
    return rows


def report_stats(d):
    """Average miss per team and game: simulator, simulator without team style, season average."""
    out = []
    for s in STATS:
        real, *guess = (np.concatenate([d[f"{side}_{s}_{who}"].to_numpy() for side in ("home", "away")]) for who in ("real", "sim", "plain", "usual"))
        out.append((s, np.nanmean(real), np.nanmean(guess[0]), *(np.sqrt(np.nanmean((g - real) ** 2)) for g in guess)))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs="+", required=True)
    ap.add_argument("--sims", type=int, default=2000)
    ap.add_argument("--out", default="sim/cache/backtest")
    a = ap.parse_args()
    d = run(a.seasons, a.sims)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    d.write_parquet(Path(a.out) / f"games_{'_'.join(map(str, a.seasons))}.parquet")
    for s in a.seasons + ([None] if len(a.seasons) > 1 else []):
        x = d if s is None else d.filter(pl.col("season") == s)
        print(s or "all", len(x), "games   margin MAE, RMSE   total MAE, RMSE")
        for name, *v in report(x):
            print(f"  {name:15}", "  ".join(f"{i:6.2f}" for i in v))
    won = (d["home_score"] > d["away_score"]).cast(pl.Float64) + 0.5 * (d["home_score"] == d["away_score"]).cast(pl.Float64)
    print("win Brier", round(((d["win"] - won) ** 2).mean(), 4), "mean margin", round(d["margin"].mean(), 2), "real", round((d["home_score"] - d["away_score"]).mean(), 2), "| mean total", round(d["total"].mean(), 1), "real", round((d["home_score"] + d["away_score"]).mean(), 1), "| spread of margins", round(d["margin"].std(), 1), "line", round(d["spread_line"].std(), 1))
    print("team totals: real mean, simulated mean, then RMSE of simulator / without team style / season average")
    for s, *v in report_stats(d):
        print(f"  {s:12}", "  ".join(f"{i:7.2f}" for i in v))
