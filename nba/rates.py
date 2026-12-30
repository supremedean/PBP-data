"""What a man does a minute today, against his own usual rate: more shots when a star is out, fewer assists against a team that gives few.

Decision trees give a multiplier for each rate (all but steals and fouls). They were fitted by nba/fit_rates.py and are read here without the library that made them. The opponent is among
their facts, so the engine's own opponent effects are off when they are used."""
from functools import cache
from pathlib import Path

import numpy as np

from . import minutes
from .engine import R
from .features import S, STATS

PATH = Path(__file__).resolve().parent / "params" / "rates.json.gz"
RATES = {"two": "two_a", "three": "three_a", "trip": "fta", "ast": "ast", "blk": "blk", "orb": "orb", "drb": "drb", "tov": "tov"}  # name in the engine: name in the box score
FACTS = (*minutes.FACTS, "total", *(f"{k}_{n}" for k in ("own", "against_average", "team") for n in RATES), *(f"{k}_{s}" for k in ("absent", "newly_absent", "allowed") for s in STATS))
TOTAL, LOW, HIGH = 225., .5, 2.


def facts(feats, rates, allowed, total):
    """One row for each player of a team. `rates` are their own usual ones (players.rates), `allowed` what the opponent gives up against the league's average."""
    columns = [R[n] for n in RATES]
    own, usual = np.asarray(rates)[:, columns], np.array([f["slow"] for f in feats])
    base = np.array([[f["base"][S[s]] for s in RATES.values()] for f in feats])
    team = usual @ own / max(1., usual.sum())
    same = np.concatenate([team, feats[0]["absent"], feats[0]["newly_absent"], allowed[:len(STATS)]])
    return np.array([[*(float(f[k]) for k in minutes.FACTS), TOTAL if total is None else total, *own[i], *(own[i] / np.maximum(base[i], 1e-6)), *same] for i, f in enumerate(feats)])


@cache
def load(path=PATH):
    return minutes.unpack(path, FACTS)


def multipliers(feats, rates, allowed, total, trees=None):
    """[player, rate in the engine's order], 1 where there is nothing to say."""
    trees = trees or load()
    x, out = facts(feats, rates, allowed, total), np.ones(np.shape(rates))
    for n in RATES:
        out[:, R[n]] = np.clip(np.exp(minutes.run(trees[n], x, trees["depth"])) * trees["level"][n], LOW, HIGH)
    return out
