"""Compares simulated games between league-average teams with real regular-season games.

    python -m sim.engine.check [--sims 10000] [--seed 1] [--holdout 2026]

--holdout fits only on plays public before that season and compares with that season.
"""
import argparse
from datetime import datetime

import numpy as np
import polars as pl

from ..models.league import SEASONS, League, fit
from ..timeutil import UTC
from . import game as gm

# Allowed gap from the real average, set in the Phase 0 plan.
TOLERANCE = {"points": 0.7, "plays": 1.0, "dropback_pct": 1.0, "sack_pct": 0.4, "completion_pct": 1.0, "yards_per_play": 0.10, "interceptions": 0.06, "fumbles_lost": 0.06, "touchdowns": 0.10, "fg_pct": 1.5}


def summary(c):
    """c holds totals per team per game."""
    drop = c["pass"] + c["sack"] + c["scramble"]
    plays = drop + c["run"]
    return {"points": c["points"], "plays": plays, "dropback_pct": 100 * drop / plays, "sack_pct": 100 * c["sack"] / drop, "completion_pct": 100 * c["complete"] / c["pass"], "yards_per_play": c["yards"] / plays,
            "interceptions": c["intercepted"], "fumbles_lost": c["fumble_lost"], "touchdowns": c["touchdown"], "fg_pct": 100 * c["fg_made"] / c["fg"],
            "field_goals_tried": c["fg"], "punts": c["punt"], "yards_per_attempt": c["pass_yards"] / c["pass"], "yards_per_run": c["run_yards"] / c["run"], "first_downs": c["first_down"],
            "fourth_downs_gone_for": c["fourth_go"], "third_down_pct": 100 * c["third_made"] / c["third"], "penalties_no_play": c["penalty"], "safeties": c["safety"], "kneels": c["kneel"], "spikes": c["spike"],
            "two_point_tries": c["two"], "defense_and_return_tds": c["other_td"], "timeouts": c["timeouts"], "drives": c["drives"], "points_q1": c["q1"], "points_q2": c["q2"], "points_q3": c["q3"], "points_q4": c["q4"], "overtime_pct": c["overtime"],
            "plays_20_yards": c["big"], "plays_40_yards": c["huge"]}


def simulated(game, log):
    n = 2 * game.n
    k, r, y = log["kind"], log["result"], log["yards"]
    snap = np.isin(k, [gm.RUN, gm.PASS, gm.SACK, gm.SCRAMBLE])
    hits = lambda m: m.sum() / n
    third, fourth = snap & (log["down"] == 3), snap & (log["down"] == 4)
    td = log["scored"] == gm.TOUCHDOWN
    made = (y >= log["togo"]) | td
    kick = np.isin(k, [gm.KICKOFF, gm.FREE_KICK, gm.ONSIDE])
    order = np.lexsort((log["step"], log["sim"]))
    total, sim, q = (log["home"] + log["away"])[order], log["sim"][order], log["qtr"][order]
    gained = np.diff(total, prepend=0)
    gained[np.r_[True, sim[1:] != sim[:-1]]] = total[np.r_[True, sim[1:] != sim[:-1]]]
    # A drive starts whenever a different team, or the same team after a score, snaps the ball.
    s = ~kick[order]
    team, brk = log["off"][order][s], np.cumsum(kick[order])[s]
    new = np.r_[True, (team[1:] != team[:-1]) | (sim[s][1:] != sim[s][:-1]) | (brk[1:] != brk[:-1])]
    c = {"run": hits(k == gm.RUN), "pass": hits(k == gm.PASS), "sack": hits(k == gm.SACK), "scramble": hits(k == gm.SCRAMBLE), "complete": hits(r == gm.COMPLETE) + hits((k == gm.PASS) & (r == gm.FUMBLE_LOST)),
         "intercepted": hits(r == gm.INTERCEPTED), "fumble_lost": hits(r == gm.FUMBLE_LOST), "yards": y[snap].sum() / n, "pass_yards": y[k == gm.PASS].sum() / n, "run_yards": y[k == gm.RUN].sum() / n,
         "touchdown": hits(td | (log["scored"] == gm.DEFENSIVE_TOUCHDOWN)), "other_td": hits((td & kick) | (log["scored"] == gm.DEFENSIVE_TOUCHDOWN)), "fg": hits(k == gm.FIELD_GOAL), "fg_made": hits(r == gm.GOOD),
         "punt": hits(k == gm.PUNT), "first_down": hits(snap & made), "third": hits(third), "third_made": hits(third & made), "fourth_go": hits(fourth), "penalty": hits(k == gm.PENALTY),
         "safety": hits(log["scored"] == gm.SAFETY), "kneel": hits(k == gm.KNEEL), "spike": hits(k == gm.SPIKE), "points": game.score.sum() / n, "two": game.two_tries / n, "timeouts": game.timeouts_used / n, "drives": new.sum() / n,
         "overtime": 100 * (game.qtr >= 5).mean(), "big": hits(snap & (y >= 20)), "huge": hits(snap & (y >= 40))}
    return summary({**c, **{f"q{j}": gained[q == j].sum() / n for j in range(1, 5)}})


def real(plays):
    p = plays.filter(pl.col("season_type") == "REG").sort("game_id", "order_sequence", "play_id")
    n = 2 * p["game_id"].n_unique()
    snap = p.filter(pl.col("play_type").is_in(["pass", "run"]) & (pl.col("two_point_attempt") == 0) & pl.col("down").is_not_null())
    count = lambda df: len(df) / n
    is_ = lambda c: pl.col(c) == 1
    passes = snap.filter(is_("pass") & ~is_("sack") & ~is_("qb_scramble"))
    runs = snap.filter(~is_("pass"))
    offense_td = is_("touchdown") & (pl.col("td_team") == pl.col("posteam"))
    td = p.filter(is_("touchdown") & pl.col("td_team").is_not_null() & (pl.col("two_point_attempt") == 0))
    made = snap.filter((pl.col("yards_gained") >= pl.col("ydstogo")) | offense_td)
    fg = p.filter(pl.col("play_type") == "field_goal")
    points = {}
    tries = (pl.col("extra_point_result") == "good").cast(pl.Int32).fill_null(0) + 2 * (pl.col("two_point_conv_result") == "success").cast(pl.Int32).fill_null(0)
    p2 = p.with_columns((6 * (is_("touchdown") & pl.col("td_team").is_not_null() & (pl.col("two_point_attempt") == 0)).cast(pl.Int32).fill_null(0) + tries + 3 * (pl.col("field_goal_result") == "made").cast(pl.Int32).fill_null(0) + 2 * is_("safety").cast(pl.Int32).fill_null(0)).alias("got"))
    for j in range(1, 5):
        points[f"q{j}"] = p2.filter(pl.col("qtr") == j)["got"].sum() / n
    final = p.group_by("game_id").agg(pl.col("home_score").first(), pl.col("away_score").first(), pl.col("qtr").max())
    halves = p.with_columns((pl.col("qtr") > 2).alias("h")).group_by("game_id", "h").agg(pl.col("home_timeouts_remaining").min().alias("a"), pl.col("away_timeouts_remaining").min().alias("b"))
    d = p.filter(pl.col("play_type").is_in(["pass", "run", "punt", "field_goal", "qb_kneel", "qb_spike", "no_play"]) & pl.col("down").is_not_null()).select("game_id", "drive").unique()
    c = {"run": count(runs), "pass": count(passes), "sack": count(snap.filter(is_("sack"))), "scramble": count(snap.filter(is_("pass") & is_("qb_scramble"))), "complete": count(passes.filter(is_("complete_pass"))),
         "intercepted": count(snap.filter(is_("interception"))), "fumble_lost": count(snap.filter(is_("fumble_lost"))), "yards": snap["yards_gained"].sum() / n, "pass_yards": passes["yards_gained"].sum() / n, "run_yards": runs["yards_gained"].sum() / n,
         "touchdown": count(td), "other_td": count(td.filter((pl.col("td_team") != pl.col("posteam")) | (pl.col("play_type") == "kickoff"))), "fg": count(fg), "fg_made": count(fg.filter(pl.col("field_goal_result") == "made")),
         "punt": count(p.filter(pl.col("play_type") == "punt")), "first_down": count(made), "third": count(snap.filter(pl.col("down") == 3)), "third_made": count(made.filter(pl.col("down") == 3)), "fourth_go": count(snap.filter(pl.col("down") == 4)),
         "penalty": count(p.filter((pl.col("play_type") == "no_play") & is_("penalty") & pl.col("down").is_not_null())), "safety": count(p.filter(is_("safety"))), "kneel": count(p.filter(pl.col("play_type") == "qb_kneel")), "spike": count(p.filter(pl.col("play_type") == "qb_spike")),
         "points": (final["home_score"].sum() + final["away_score"].sum()) / n, "two": count(p.filter(is_("two_point_attempt"))), "timeouts": (6 - halves["a"] - halves["b"]).sum() / n, "drives": len(d) / n,
         "overtime": 100 * (final["qtr"] >= 5).mean(), "big": count(snap.filter(pl.col("yards_gained") >= 20)), "huge": count(snap.filter(pl.col("yards_gained") >= 40)), **points}
    return summary(c)


def compare(sim, actual):
    rows = []
    for k, v in actual.items():
        gap = sim[k] - v
        rows.append((k, v, sim[k], gap, TOLERANCE.get(k), None if k not in TOLERANCE else abs(gap) <= TOLERANCE[k]))
    return rows


if __name__ == "__main__":
    from ..ingest.store import Store
    ap = argparse.ArgumentParser()
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--holdout", type=int)
    a = ap.parse_args()
    plays = Store().table("plays")
    if a.holdout:
        at = datetime(a.holdout, 9, 1, tzinfo=UTC)
        league, target = League(fit(plays.filter(pl.col("as_of") <= at), at)), plays.filter(pl.col("season") == a.holdout)
    else:
        league, target = League(), plays.filter(pl.col("season") > plays["season"].max() - SEASONS)
    game = gm.Game(league, a.sims, a.seed)
    log = game.play()
    print(f"{'':24}{'real':>9}{'sim':>9}{'gap':>8}  allowed")
    for k, r, s, gap, tol, ok in compare(simulated(game, log), real(target)):
        print(f"{k:24}{r:9.2f}{s:9.2f}{gap:+8.2f}  " + ("" if tol is None else f"{tol:<5} {'ok' if ok else 'OUT'}"))
    m, t = game.score[0] - game.score[1], game.score.sum(0)
    print(f"margin sd {m.std():.1f}, total sd {t.std():.1f}, ties {100 * (m == 0).mean():.2f}%, home wins {100 * (m > 0).mean():.1f}%")
