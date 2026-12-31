"""The chance to play after a club's first and second practice report of the week, before it gives game statuses.

A limited or missed practice says a lot by itself: of the regulars with an injury who missed the first practice, 39% played (2020 to 2024),
of those who missed the first two 18%, and of those who were limited and then practiced in full 96%.

nflverse keeps only a player's last practice status of the week, so past weeks can't teach this. The numbers in params/midweek.json were
fitted on daily reports of 2020 to 2026 from the clubs' own pages. The practice days of the coming game come from the copies we saved ourselves.
Counts only while no game status can be out and only for a player whose injury is known: a missed practice without one is mostly a day off.
"""
import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import polars as pl

from ..timeutil import EASTERN, final_injury_report

PATH = Path(__file__).resolve().parents[1] / "params" / "midweek.json"
SHORT = {"Did Not Participate In Practice": "DNP", "Limited Participation in Practice": "LP", "Full Participation in Practice": "FP"}
MORNING = timedelta(hours=15)      # a status first seen before 3 pm Eastern is about the day before
SHORT_WEEK = 5                     # days since the last game
INJURIES = (("concussion", ("concus", "head")), ("illness", ("ill", "flu", "covid")), ("hamstring", ("hamst",)),
            ("groin", ("groin", "quad", "thigh", "calf", "oblique", "hip", "abdom", "core", "pec", "bicep", "tricep")), ("ankle", ("ankle",)), ("knee", ("knee",)),
            ("foot", ("foot", "toe", "heel", "achil")), ("upper", ("should", "wrist", "hand", "finger", "thumb", "elbow", "rib", "chest", "neck", "back", "forearm", "stern", "stinger")))


def injury_group(text):
    """One of the groups the numbers were fitted on, or None when nothing is known."""
    s = (text or "").lower()
    if not s.strip():
        return None
    nir = "injury related" in s or "nir" in s
    if "rest" in s and (nir or s.strip() == "rest"):
        return "rest"
    if nir or "personal" in s or "discip" in s:
        return "other"
    return next((k for k, words in INJURIES if any(w in s for w in words)), "misc")


def features(last, group, short, injury, days):
    """What is known about one player as {name: value}. `last` is his `last_code`, `days` his status after each report so far, None when not listed."""
    last = 0 if last is None else last % 20
    did, role = "PSMMM"[last // 4], last % 4      # played, left early, missed
    now, kind = [d for d in days if d][-1], "r" if injury in ("rest", "other") else "i"
    f = {f"now={now}|{kind}": 1, f"state={did}": 1, f"now={now}|{did}": 1, f"role={role}": 1, f"role={role}|{now}": 1, f"inj={injury}": 1, f"inj={injury}|{now}": 1}
    if len(days) > 1:
        f["pat=" + "/".join(d or "-" for d in days) + ("|r" if kind == "r" else "")] = 1
    if group == "QB":
        f[f"qb|{now}"] = 1
    if short:
        f["short"] = f[f"short|{now}"] = 1
    return f


def predict(params, f):
    return 1 / (1 + np.exp(-(params["base"] + sum(params["add"].get(k, 0.0) * v for k, v in f.items()))))


def practice_days(view, games):
    """{(game_id, team): ([days with a report], {gsis_id: {day: status}}, {gsis_id: injury})} from the copies with a time of their own."""
    rows = view.read("injuries").filter(pl.col("game_id").is_in(games)).sort("as_of", maintain_order=True)
    out = {}
    for g, t, p, status, injury, sure, at in rows.select("game_id", "team", "gsis_id", "practice_status", "report_primary_injury", ~pl.col("as_of_estimated"), "as_of").iter_rows():
        days, seen, hurt = out.setdefault((g, t), (set(), {}, {}))
        if injury:
            hurt[p] = injury
        if sure and status in SHORT:
            day = (at.astimezone(EASTERN) - MORNING).date()
            days.add(day)
            seen.setdefault(p, {})[day] = SHORT[status]
    return {k: (sorted(d), s, h) for k, (d, s, h) in out.items()}


def chances(view, df, last, chance, params=None):
    """`chance` with the practice days put to use for players of coming games. `last` is usage.last_game(df, view.at)."""
    params = params or json.loads(PATH.read_text())
    coming = df.select("game_id", "team", "gsis_id", "group", "kickoff", "report", "played_game").with_row_index("row").filter(~pl.col("played_game"))
    early = [k for k in coming["kickoff"].unique() if view.at < final_injury_report(k)]
    coming = coming.filter(pl.col("kickoff").is_in(early) & pl.col("report").is_in(["none", "questionable"]))
    if not len(coming):
        return chance
    code = last.filter(~pl.col("later")).select("game_id", "team", "gsis_id", "last_code")
    coming = coming.join(code, on=["game_id", "team", "gsis_id"], how="left", maintain_order="left")
    k = view.latest("schedule", ["game_id"])
    rest = pl.concat([k.select("game_id", pl.col(f"{s}_team").alias("team"), pl.col(f"{s}_rest").alias("rest")) for s in ("home", "away")])
    coming = coming.join(rest, on=["game_id", "team"], how="left", maintain_order="left")
    found, chance = practice_days(view, coming["game_id"].unique().to_list()), np.array(chance, float)
    for r in coming.iter_rows(named=True):
        days, seen, hurt = found.get((r["game_id"], r["team"]), ([], {}, {}))
        mine, injury = seen.get(r["gsis_id"]), injury_group(hurt.get(r["gsis_id"]))
        days = days[-2:]
        if mine and injury and any(d in mine for d in days):
            f = features(r["last_code"], r["group"], (r["rest"] or 7) <= SHORT_WEEK, injury, [mine.get(d) for d in days])
            chance[r["row"]] = predict(params[str(len(days))], f)
    return chance
