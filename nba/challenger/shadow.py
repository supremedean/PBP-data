"""Runs the challenger quietly beside the live model: same games, same moment, nothing shown on the site.

Each live run of a game also saves data/sim-nba/shadow/<ESPN id>.json with the live model's raw chance, the challenger's and
the half-and-half mix for every prop that has a line. `python -m nba.challenger.grade` scores them once games are over.
Nothing here may stop or change a live run: every entry point catches its own errors and only warns.
To switch it off, set ON to False.
"""
import json
import traceback
from pathlib import Path

import numpy as np

ON = True
PARAMS = Path(__file__).resolve().parent / "params"
FOLDER = "shadow"
BASE = ("PTS", "REB", "AST", "3PM", "STL", "BLK")


def warn(what):
    print(f"::warning::challenger shadow run, {what}: {traceback.format_exc(limit=3)}", flush=True)


def start(at):
    """(state, extra history, models) as of now, or None. Called once per live run."""
    if not ON:
        return None
    try:
        from .. import feed, features, ingest
        from . import build, fit
        seasons = range(ingest.CURRENT - 2, ingest.CURRENT + 1)
        known = set(features.load([ingest.CURRENT])[0]["game_id"].to_list())
        state, more = build.latest(seasons, feed.finished(at, known))
        return state, more, {False: fit.Model.load(PARAMS / "model.json.gz"), True: fit.Model.load(PARAMS / "model_lineups.json.gz")}
    except Exception:
        warn("could not start")
        return None


def over(probs, line):
    """Chance to go over, leaving out a result exactly on the line."""
    k = np.arange(len(probs))
    a, u = probs[k > line].sum(), probs[k < line].sum()
    return float(a / max(a + u, 1e-9))


def forecast(x, ready):
    """(lineups known, challenger forecasts for one prepared game). x is (game, sides, context) as the live run built it."""
    from . import build, fit
    state, more, models = ready
    named = all(sum(f.get("first") or 0 for f in feats) == 5 for _, _, feats in x[1])
    return named, models[named].predict(fit.prepare(build.coming(x, state, more)))


def entry(x, ready, main, record):
    """What is saved for one game. `main` is the live game file and `record` the live run's record of every prop."""
    named, d = forecast(x, ready)
    live_minutes = {p["id"]: p["minutes"]["projected"] for p in main["players"]}
    players, probs = {}, {}
    for r in d.iter_rows(named=True):
        pid = str(r["player"])
        probs[pid, r["stat"]] = np.asarray(r["c_probs"], float)
        if r["stat"] in BASE:
            p = players.setdefault(pid, {"name": r["name"], "minutes": [live_minutes.get(pid), round(r["c_minutes"], 1)], "mean": {}})
            p["mean"][r["stat"]] = round(r["c_mean"], 2)
    props = {}
    for key, v in record["props"].items():
        pid, stat = key.split("|")
        if (pid, stat) in probs:
            mine = over(probs[pid, stat], v[0])
            props[key] = [v[0], v[3], round(mine, 4), round((v[3] + mine) / 2, 4)]  # line, live, challenger, mix
    return {"schema": 1, "as_of": record["as_of"], "lineups": named, "players": players, "props": props}


def save(ready, folder, x, result):
    """Called after the live result of a game is saved."""
    if ready is None:
        return
    try:
        main, row, _, record = result
        out = folder / FOLDER / f"{row['espn']}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({**entry(x, ready, main, record), "game": row["game"], "tip": row["kickoff"]}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    except Exception:
        warn(f"game {x[0].get('game_id')}")


def take(row, source, target):
    """Copies a game's quiet record beside the published files, keeping the first numbers saved for each prop."""
    try:
        new, old = source / FOLDER / f"{row['espn']}.json", target / FOLDER / f"{row['espn']}.json"
        if not new.exists():
            return
        d = json.loads(new.read_text(encoding="utf-8"))
        before = json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}
        d["first"] = {k: [d["as_of"], *v] for k, v in d["props"].items()} | before.get("first", {})
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    except Exception:
        warn(f"copying {row.get('espn')}")
