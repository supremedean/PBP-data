"""Decides whether a newly fitted correction replaces the one in use.

A new version is fitted on every finished prop and then waits. It is compared with the version in use only on games that finished
later, which neither was fitted on. It takes over when it is better by more than luck. After four weeks without that, it is dropped and the
next one starts. Every step is added to data/picks/<league>/versions.jsonl, so any pick can be traced to its version and any version put back.

The NFL calls `step` from sim/grade.py after each finished week. The NBA runs `python -m picks.refit nba [--publish]`, and acts once a week.
"""
import argparse
import json
from datetime import timedelta
from pathlib import Path

import numpy as np

from sim.calibrate.distribution import logit, sigmoid
from sim.priced import numbers
from sim.timeutil import iso, utc

from . import save as picks
from .grade import read_results

WAIT = timedelta(days=28)      # how long a new version gets to prove itself
WEEK = timedelta(days=6)
STRICT = 2.5                   # standard errors. More than the usual 1.96, because each new version is looked at up to four times
FEWEST_GAMES, FEWEST_PROPS = 10, 300
NBA = Path(__file__).resolve().parents[1] / "nba" / "params" / "trust.json"
NBA_INFO = .25 * .15           # rough information about the trust number in one of the props the current value was fitted on


def read(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def compare(new, old, hit, games):
    """The new version's average squared error minus the old one's, with a range that treats each game as one piece of evidence."""
    d = (np.asarray(new) - hit) ** 2 - (np.asarray(old) - hit) ** 2
    ids, at = np.unique(games, return_inverse=True)
    k, m = len(ids), d.mean() if len(d) else 0.
    out = {"props": len(d), "games": k, "gap": round(float(m), 6), "range": None}
    if k >= FEWEST_GAMES and len(d) >= FEWEST_PROPS:
        error = STRICT * np.sqrt(k / (k - 1) * (np.bincount(at, d - m) ** 2).sum()) / len(d)
        out["range"] = [round(float(m - error), 6), round(float(m + error), 6)]
    return out


def step(path, current, at, fit, score):
    """One look. Returns the settings to use from now on, or None to leave them alone.

    `fit()` returns new settings from all finished props, or None if there are too few. `score(new, old, since)` compares two versions on the
    props of games that started after `since`. Settings hold `last`, when the newest game they were fitted on started.
    """
    log = read(path)
    add = lambda **x: log.append({"at": iso(at), **x})
    if not log:
        add(event="in use", settings=current)
    waiting = log[-1] if log[-1]["event"] in ("new", "still waiting") else None
    switch = None
    if waiting:
        new = waiting["settings"]
        found = score(new, current, max(utc(new["last"]), utc(current["last"])))
        if found["range"] and found["range"][1] < 0:
            switch = new
            add(event="switched", settings=new, replaced=current, compared=found)
        elif at - utc(waiting["since"]) >= WAIT:
            add(event="dropped", settings=new, compared=found)
            waiting = None
        else:
            add(event="still waiting", settings=new, since=waiting["since"], compared=found)
    if not waiting:
        new = fit()
        if new and utc(new["last"]) > utc(current["last"]):
            add(event="new", settings=new, since=iso(at))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in log), encoding="utf-8")
    print("correction:", log[-1])
    return switch


# ---- NFL: lift and trust toward an even chance, once for most props and once for those in sim/priced.py

def nfl(path, current, at, d, refit):
    """d: finished props with game_id, kickoff, stat, p_raw (the chance of the over before the correction) and hit. refit(d) returns lift, trust, priced, props and last_kickoff."""
    shape = lambda s: {**{k: s[k] for k in ("lift", "trust", "priced", "price") if k in s}, "props": s["props"], "last": iso(utc(s["last_kickoff"]))}

    def score(new, old, since):
        x = d.filter(d["kickoff"] > since)
        raw, stats = np.clip(logit(x["p_raw"].to_numpy()), -4, 4), x["stat"].to_list()

        def p(s):
            lift, trust = np.array([numbers(s, k) for k in stats], float).reshape(-1, 2).T
            return sigmoid(lift + trust * raw)
        return compare(p(new), p(old), x["hit"].to_numpy().astype(float), x["game_id"].to_numpy())
    fresh = refit(d)
    # The pull toward a price was fitted once (sim/REPORTS.md) and finished props are kept without prices, so it stays as it is.
    kept = {"price": current["price"]} if "price" in current else {}
    switch = step(path, shape(current), at, lambda: fresh and shape({**fresh, **kept}), score)
    return switch and {**{k: v for k, v in switch.items() if k != "last"}, **kept, "last_kickoff": switch["last"]}


# ---- NBA: trust toward the chance in the price, once with announced lineups and once without

def nba_rows(home=picks.HOME):
    rows = [x for x in read_results(home, "nba").values() if x["kind"] == "prop" and x["how"] == "live" and x["result"] in ("won", "lost") and x["book"] != ""]
    return {"game": np.array([x["game"] for x in rows]), "when": np.array([utc(x["kickoff"]).timestamp() for x in rows]), "raw": logit(np.array([float(x["sim"]) for x in rows])), "book": logit(np.array([float(x["book"]) for x in rows])),
            "hit": np.array([x["result"] == "won" for x in rows], float), "trust": np.array([float(x["trust"]) for x in rows])}


def fit_pull(raw, book, hit, start, weight):
    """The trust number that fits best, held near `start` by `weight` props' worth of earlier evidence."""
    x, t, held = raw - book, start, weight * NBA_INFO
    for _ in range(50):
        p = sigmoid(book + t * x)
        change = ((x * (hit - p)).sum() - held * (t - start)) / ((x * x * p * (1 - p)).sum() + held)
        t += change
        if abs(change) < 1e-9:
            break
    return float(np.clip(t, 0, 1))


def nba(path, current, at, d):
    known = {**current, "last": current.get("last") or f"{current['last_tip']}T12:00:00Z"}
    # A pick was corrected with one of the two numbers, which says whether its run had the lineups.
    named = np.abs(d["trust"] - known["lineups"]) < np.abs(d["trust"] - known["trust"])

    def fit():
        new = d["when"] > utc(known["last"]).timestamp()
        if new.sum() < FEWEST_PROPS:
            return None
        one = lambda k, use: round(fit_pull(d["raw"][use], d["book"][use], d["hit"][use], known[k], known["props"]), 4)
        return {"trust": one("trust", new & ~named), "lineups": one("lineups", new & named), "props": int(known["props"] + new.sum()), "last": iso(utc_of(d["when"][new].max()))}

    def score(new, old, since):
        use = d["when"] > since.timestamp()
        p = lambda s: sigmoid(d["book"][use] + np.where(named[use], s["lineups"], s["trust"]) * (d["raw"] - d["book"])[use])
        return compare(p(new), p(old), d["hit"][use], d["game"][use])
    switch = step(path, {k: known[k] for k in ("trust", "lineups", "props", "last")}, at, fit, score)
    return switch and {**switch, "last_tip": switch["last"][:10]}


def utc_of(seconds):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(float(seconds), timezone.utc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league", choices=["nba"])
    ap.add_argument("--publish", action="store_true")
    a = ap.parse_args()
    at, path = picks.now(), picks.HOME / "nba" / "versions.jsonl"
    if a.publish:
        from sim.live import only_in_actions, publish, sync
        only_in_actions()
        sync()
    log = read(path)
    if log and at - utc(log[-1]["at"]) < WEEK:
        return print("the correction was looked at less than a week ago")

    def change():
        found = nba(path, json.loads(NBA.read_text()), at, nba_rows())
        if found:
            NBA.write_text(json.dumps(found, indent=1) + "\n")
    publish("Check the NBA correction against the week's results", change, ("data/picks/nba", "nba/params/trust.json")) if a.publish else change()


if __name__ == "__main__":
    main()
