"""Turns what was known before a game into the engine's inputs: minutes, rates and opponent effects."""
import json
from pathlib import Path

import numpy as np

from . import minutes
from .engine import R, RATES, Teams, expit, logit
from .features import S
from .rates import TRIP, multipliers

PATH = Path(__file__).resolve().parent / "params" / "players.json"
LAST = 13  # players carried per team
# Minutes of evidence at which a player's own rate counts as much as his position's average.
PRIOR = {"two": 40, "three": 40, "trip": 60, "tov": 100, "ast": 50, "stl": 200, "blk": 100, "orb": 100, "drb": 80, "pf": 100}
ASSISTED = .627  # the league's assists per basket at which `own2` and `own3` give the right number (fitted on 2024-25)
CLOSER = .97  # the trees miss by this much less than the formula `spread` was fitted on
SHOTS = {"fg2": 60, "fg3": 150, "ft": 20}  # the same for shooting, in attempts


def params():
    return json.loads(PATH.read_text())


def minute_inputs(f):
    fast, slow, mean, started = f["fast"], f["slow"], f["mean"], f["started"]
    a = slow * (48 - slow) / 576
    return [1., fast, slow, mean, started, f["gone_same"] * a, f["gone_other"] * a, f["gone_same"], f["gone_other"], float(f["moved"]), min(f["away_days"], 30) * slow / 30, float(f["back_to_back"]) * slow / 30,
            max(slow - 30, 0), max(fast - 34, 0)]  # heavy minutes rarely get heavier


def lineup_inputs(f):
    """The same with the announced lineup, `first`: 1 if he starts today, 0 if not."""
    a = f["first"]
    return minute_inputs(f) + [a, a * f["started"], a * f["slow"]]


def playoff_inputs(f, named=False):
    """What moves playoff minutes away from the usual formula: starters play more and the bench shrinks."""
    return [1., f["slow"], max(f["slow"] - 24, 0), float(f["first"] if named else f["started"]), f["last_game"], f["five"]]


def play_inputs(f):
    return minute_inputs(f) + [f["played"], f["last_game"]]


def rates(f, prior=PRIOR, shots=SHOTS, trip=TRIP):
    """Per-minute rates and shooting for one player, pulled toward his position's average."""
    v, shot, m, base = np.asarray(f["sums"]), f["shooting"], f["evidence"], np.asarray(f["base"])
    out = np.zeros(len(RATES))

    def rate(stat, k):
        return (v[S[stat]] + k * base[S[stat]]) / (m + k)

    for name, stat in (("two", "two_a"), ("three", "three_a"), ("trip", "fta"), ("tov", "tov"), ("ast", "ast"), ("stl", "stl"), ("blk", "blk"), ("orb", "orb"), ("drb", "drb"), ("pf", "pf")):
        out[R[name]] = rate(stat, prior[name])
    drawn = out[R["trip"]] / max(1e-6, out[R["two"]] + .3 * out[R["three"]])
    out[R["trip"]] *= trip
    for name, made, tried in (("fg2", "two_m", "two_a"), ("fg3", "three_m", "three_a"), ("ft", "ftm", "fta")):
        league = base[S[made]] / max(1e-9, base[S[tried]]) if base[S[tried]] else .5
        out[R[name]] = np.clip((shot[S[made]] + shots[name] * league) / (shot[S[tried]] + shots[name]), .05, .97)
    # Share of his baskets nobody passed for: high for those who handle the ball, which his own assists show.
    handle = out[R["ast"]] * 36
    out[R["own2"]] = np.clip(.24 + .055 * handle, .1, .85)
    out[R["own3"]] = np.clip(.02 + .033 * handle, .02, .6)
    out[R["and1"]] = np.clip(.082 * drawn / .33, .02, .2)
    return out


def side(feats, p, prior=PRIOR, shots=SHOTS):
    """(players kept, minutes if he plays, chance he plays, spread of minutes, chance to start, rates) for one team."""
    named = sum(f.get("first") or 0 for f in feats) == 5  # otherwise no lineup is out yet
    if feats[0].get("playoffs"):  # the trees have seen too few playoff games
        m = np.array([lineup_inputs(f) for f in feats]) @ np.array(p["lineup"]) if named else np.array([minute_inputs(f) for f in feats]) @ np.array(p["minutes"])
        m = np.clip(np.clip(m, 2, 40) + np.array([playoff_inputs(f, named) for f in feats]) @ np.array(p["playoffs"]["lineup" if named else "minutes"]), 2, 40)
    else:
        m = np.clip(minutes.usual(feats, named), 2, 40)
    fit = np.array([f.get("chance", 1.) for f in feats])  # below one for a player listed as doubtful or day to day
    play = expit(np.array([play_inputs(f) for f in feats]) @ np.array(p["play"])) * fit
    if named:
        play = np.where([f["first"] for f in feats], 1., play)
    keep = np.argsort(-m * play, kind="stable")[:LAST]
    m, play = m[keep], play[keep]
    for _ in range(4):  # 240 minutes a side; those in the middle of the range give and take the most
        room = np.maximum(m, 1) * (41 - m)
        m = np.clip(m + room / (room * play).sum() * (240 - (m * play).sum()), 1, 39)
    sd = np.interp(m, p["spread_at"], p["lineup_spread"] if named else p["spread"]) * (1 if feats[0].get("playoffs") else CLOSER)
    st = np.array([np.clip(feats[k]["first"] if named else feats[k]["started"], .001 if named else .02, .999 if named else .98) for k in keep])
    return keep, m, play, sd, st, np.array([rates(feats[k], prior, shots) for k in keep])


def teams(games, p, effects=True):
    """Engine inputs for a list of (game, sides, context) from features.walk, and the players in the order used."""
    G = len(games)
    t = Teams(rates=np.full((G, 2, LAST, len(RATES)), 1e-6), minutes=np.zeros((G, 2, LAST)), spread=np.zeros((G, 2, LAST)), starter=np.full((G, 2, LAST), .02), play=np.zeros((G, 2, LAST)),
              shot=np.zeros((G, 2)), fit=np.ones((G, 2, LAST)), pace=np.ones(G), turnovers=np.ones((G, 2)), trips=np.ones((G, 2)), threes=np.ones((G, 2)), average=np.array(p["average"]))
    who = []
    for i, (game, sides, context) in enumerate(games):
        trees = not sides[0][2][0].get("playoffs")  # they have seen too few playoff games
        for j, (team, rows, feats) in enumerate(sides):
            keep, m, play, sd, st, r = side(feats, p)
            if trees:
                r = r * multipliers(feats, np.array([rates(f) for f in feats]), context[1 - j][2], game["total"])[keep]
                own = [R["own2"], R["own3"]]  # baskets nobody passed for, which get rarer when the league passes more
                r[:, own] = np.clip(1 - (1 - r[:, own]) * (feats[0]["assisted"] or ASSISTED) / ASSISTED, 0, 1)
            n = len(keep)
            fit = np.array([1. if feats[k].get("first") else feats[k].get("chance", 1.) for k in keep])  # `play` counts it already
            t.fit[i, j, :n], play = fit, play / np.maximum(fit, 1e-6)
            t.play[i, j, :n], t.minutes[i, j, :n], t.spread[i, j, :n], t.starter[i, j, :n], t.rates[i, j, :n] = play, m, sd, st, r
            t.rates[i, j, n:, R["ft"]] = .7
            who.append([(i, j, k, rows[x]) for k, x in enumerate(keep)])
        (_, made_h, gave_h), (_, made_a, gave_a) = context
        t.pace[i] = 1 + p["pace"] * (made_h[-1] + made_a[-1] - 2)
        if effects and not trees:
            for j, gave in ((0, gave_a), (1, gave_h)):
                t.turnovers[i, j] = 1 + p["opponent"]["tov"] * (gave[S["tov"]] - 1)
                t.trips[i, j] = 1 + p["opponent"]["fta"] * (gave[S["fta"]] - 1)
                t.threes[i, j] = 1 + p["opponent"]["three_a"] * (gave[S["three_a"]] - 1)
                t.rates[i, j, :, R["ast"]] *= 1 + p["opponent"]["ast"] * (gave[S["ast"]] - 1)
                t.rates[i, j, :, R["orb"]] *= 1 + p["opponent"]["orb"] * (gave[S["orb"]] - 1)
    return t, [x for y in who for x in y]
