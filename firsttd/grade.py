"""Grades finished games against the last file written before kickoff and updates the "live" part of record.json.

    python -m firsttd.grade
"""
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl

from sim.timeutil import UTC, utc

from . import backtest, export, joint, store


def outcome(first):
    """(who, side) that scored first: who is a player's gsis_id, 'dst', 'none' or None when nobody is named."""
    if first["unit"] == "none":
        return "none", None
    return ("dst" if first["unit"] != "offense" else first["gsis_id"]), first["team"]


def grade(f, first, scorers, played):
    """One game's scores. `scorers` holds everyone with an offensive touchdown, `played` everyone with a snap."""
    who, team = outcome(first)
    side = None if team is None else "home" if export.abbr(team) == f["meta"]["home"]["abbr"] else "away"
    players, base = {p["id"]: p for p in f["players"]}, f["baseline"]
    if who == "none":
        p, b = f["team"]["none"], base[6]
    elif who == "dst":
        p, b = f["other"][side]["dst"], base[4 + (side == "away")]
    elif who in players:
        p, b = players[who]["game_first"], players[who]["base"]
    else:
        i = 0 if side == "home" else 2
        p, b = f["other"][side]["game_first"], base[i] + base[i + 1] - sum(x["base"] for x in f["players"] if x["team"] == side)
    top = [x["id"] for x in sorted(f["players"], key=lambda x: -x["game_first"])[:3]]
    rows = [(joint.given_active(x["game_first"], x["p_active"]), x["id"] == who, joint.given_active(x["anytime"], x["p_active"]), x["id"] in scorers) for x in f["players"] if x["id"] in played]
    # The file rounds to five places, so a tiny chance can read as zero.
    return {"week": f["meta"]["week"], "log_loss": -np.log(max(p, 1e-4)), "baseline": -np.log(max(b, 1e-4)), "top3": who in top, "rows": rows}


def files(season, out=export.OUT):
    return [json.loads(p.read_text(encoding="utf-8")) for d in sorted(out.glob(f"{season}-wk*")) for p in sorted(d.glob("*.json"))]


def summary(graded):
    if not graded:
        return {"games": 0, "log_loss_model": None, "log_loss_baseline": None, "top3": None, "calibration": [], "weeks": []}
    rows = np.array([r for g in graded for r in g["rows"]], float).reshape(-1, 4)
    mean = lambda gs, k: round(float(np.mean([g[k] for g in gs])), 4)
    weeks = []
    for w in sorted({g["week"] for g in graded}):
        gs = [g for g in graded if g["week"] == w]
        weeks.append({"week": w, "games": len(gs), "top3_hits": int(sum(g["top3"] for g in gs)), "log_loss": mean(gs, "log_loss"), "log_loss_baseline": mean(gs, "baseline")})
    return {"games": len(graded), "log_loss_model": mean(graded, "log_loss"), "log_loss_baseline": mean(graded, "baseline"), "top3": mean(graded, "top3"),
            "calibration": backtest.buckets(rows[:, 0], rows[:, 1], backtest.FIRST_BUCKETS), "calibration_anytime": backtest.buckets(rows[:, 2], rows[:, 3], backtest.ANY_BUCKETS), "weeks": weeks}


def main(out=export.OUT):
    index = Path(out) / "index.json"
    if not index.exists():
        return print("nothing to grade yet")
    now, st = datetime.now(UTC), store.load()
    season = json.loads(index.read_text())["season"]
    first = {r["game_id"]: r for r in st.table("first").filter(pl.col("game_id").str.starts_with(str(season))).iter_rows(named=True)}
    tds, snaps = st.table("touchdowns").filter((pl.col("unit") == "offense") & (pl.col("season") == season)), st.table("snaps").filter((pl.col("season") == season) & (pl.col("offense_snaps") > 0))
    kick, graded, late = dict(st.table("schedule").select("game_id", "kickoff").iter_rows()), [], []
    for f in files(season, Path(out)):
        m = f["meta"]
        # A game can be moved earlier after its file was written, so the schedule's own time counts too.
        if utc(m["as_of"]) >= min(utc(m["kickoff"]), kick.get(m["game_id"]) or utc(m["kickoff"])):
            late.append(m["game_id"])
            continue
        played = set(snaps.filter(pl.col("game_id") == m["game_id"])["gsis_id"])
        # Snap counts arrive a day or so after the play-by-play. Until then a game is not graded, because void bets are unknown.
        if m["game_id"] in first and played and now > utc(m["kickoff"]):
            graded.append(grade(f, first[m["game_id"]], set(tds.filter(pl.col("game_id") == m["game_id"])["gsis_id"]), played))
    backtest.save_part("live", summary(graded))
    print(f"{len(graded)} games graded" + (f"; left out because the file was written after kickoff: {', '.join(late)}" if late else ""))


if __name__ == "__main__":
    main()
