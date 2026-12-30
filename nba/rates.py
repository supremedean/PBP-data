"""What a man does a minute today, against his own usual rate: more shots when a star is out, fewer assists against a team that gives few.

Decision trees give a multiplier for each rate (all but steals and fouls), and one more set, fitted on points, says how well he shoots. They were fitted by nba/fit_rates.py and are read here without the library that made them. The opponent is among
their facts, so the engine's own opponent effects are off when they are used."""
from functools import cache
from pathlib import Path

import numpy as np

from . import minutes
from .engine import R
from .features import S, STATS, WINDOWS

PATH = Path(__file__).resolve().parent / "params" / "rates.json.gz"
POINTS = PATH.with_name("points.json.gz")
TRIP = .33  # trips to the line for each free throw taken
RATES = {"two": "two_a", "three": "three_a", "trip": "fta", "ast": "ast", "blk": "blk", "orb": "orb", "drb": "drb", "tov": "tov"}  # name in the engine: name in the box score
FACTS = (*minutes.FACTS, "total", *(f"{k}_{n}" for k in ("own", "against_average", "team") for n in RATES), *(f"{k}_{s}" for k in ("absent", "newly_absent", "allowed") for s in STATS),
         *(f"last{w}_{n}" for w in WINDOWS for n in RATES))
STEADY = 60.  # minutes at his usual rate added to each window, so that a few games don't say too much
TOTAL, LOW, HIGH = 225., .5, 2.
# What the points trees see. The spread and total are left out, because the engine already moves shooting with them.
SEEN = [k for k, n in enumerate(FACTS) if n not in ("favored", "gap", "total")]
POINT_FACTS = (*(FACTS[k] for k in SEEN), "fg2", "fg3", "ft", "points", *(f"last{w}_points" for w in WINDOWS))
COLD, HOT = .8, 1.25


def facts(feats, rates, allowed, total):
    """One row for each player of a team. `rates` are their own usual ones (players.rates), `allowed` what the opponent gives up against the league's average."""
    columns = [R[n] for n in RATES]
    own, usual = np.asarray(rates)[:, columns], np.array([f["slow"] for f in feats])
    base = np.array([[f["base"][S[s]] for s in RATES.values()] for f in feats])
    team = usual @ own / max(1., usual.sum())
    same = np.concatenate([team, feats[0]["absent"], feats[0]["newly_absent"], allowed[:len(STATS)]])
    lately = np.array([f["windows"] for f in feats])  # [player, window, minutes and then the box score]
    did = lately[:, :, [1 + S[s] for s in RATES.values()]]
    form = (did + STEADY * own[:, None]) / (lately[:, :, :1] + STEADY) / np.maximum(own, 1e-6)[:, None]
    return np.array([[*(float(f[k]) for k in minutes.FACTS), TOTAL if total is None else total, *own[i], *(own[i] / np.maximum(base[i], 1e-6)), *same, *form[i].ravel()] for i, f in enumerate(feats)])


def scored(rates):
    """(points from the field, from the line) a minute at these rates."""
    r = np.asarray(rates)
    return 2 * r[:, R["two"]] * r[:, R["fg2"]] + 3 * r[:, R["three"]] * r[:, R["fg3"]], r[:, R["trip"]] / TRIP * r[:, R["ft"]]


def point_facts(x, feats, rates):
    """One row for each player: his `facts` x, how he shoots, and his points lately against what `rates`, already changed by the other trees, give him."""
    points = sum(scored(rates))
    lately = np.array([f["windows"] for f in feats])
    did = lately[:, :, [1 + S[s] for s in ("two_m", "three_m", "ftm")]] @ [2., 3., 1.]
    form = (did + STEADY * points[:, None]) / (lately[:, :, 0] + STEADY) / np.maximum(points, 1e-3)[:, None]
    return np.column_stack([x[:, SEEN], np.asarray(rates)[:, [R["fg2"], R["fg3"], R["ft"]]], points, form])


@cache
def load():
    return minutes.unpack(PATH, FACTS), minutes.unpack(POINTS, POINT_FACTS)


def factor(trees, name, x):
    return np.exp(minutes.run(trees[name], x, trees["depth"])) * trees["level"][name]


def volumes(x, rates, trees):
    """[player, rate in the engine's order]: multipliers for what he tries, 1 for how well he shoots."""
    out = np.ones(np.shape(rates))
    for n in RATES:
        out[:, R[n]] = np.clip(factor(trees, n, x), LOW, HIGH)
    return out


def multipliers(feats, rates, allowed, total, trees=None):
    """[player, rate in the engine's order], 1 where there is nothing to say."""
    trees, points = trees or load()
    x = facts(feats, rates, allowed, total)
    out = volumes(x, rates, trees)
    now = rates * out
    field, line = scored(now)
    wanted = factor(points, "points", point_facts(x, feats, now)) * (field + line)
    out[:, R["fg2"]] = out[:, R["fg3"]] = np.clip((wanted - line) / np.maximum(field, 1e-3), COLD, HOT)
    return out
