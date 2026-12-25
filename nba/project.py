"""Simulates a list of games and keeps what the page and the tests need."""
import numpy as np

from . import players
from .engine import B, Noise, R, Sim

PROPS = {"PTS": ("PTS",), "REB": ("REB",), "AST": ("AST",), "3PM": ("3PM",), "STL": ("STL",), "BLK": ("BLK",),
         "PRA": ("PTS", "REB", "AST"), "P+R": ("PTS", "REB"), "P+A": ("PTS", "AST"), "R+A": ("REB", "AST")}
TOP = 80  # stats are counted up to this value
SLOPE = 47.  # points a team gains per unit of `shot`


# What each rate shows up as in the box score.
SHOWN = {"two": ("FGA", "3PA"), "three": ("3PA", None), "trip": ("FTA", None), "tov": ("TOV", None), "ast": ("AST", None), "stl": ("STL", None),
         "blk": ("BLK", None), "orb": ("ORB", None), "drb": ("REB", "ORB"), "pf": ("PF", None)}


def share_out(t, aim, aim_minutes, box, sims):
    """Corrects how a team's minutes, shots, passes and rebounds are divided.

    Five men share every chance, so a star who plays with other good players would get less than his own rate, and a reserve
    more. Comparing a trial run with each man's rate, relative to his team, shows by how much; the weights are moved to match.
    """
    total = box.reshape(-1, sims, *box.shape[1:]).sum(1, dtype=float)  # [game, side, player, stat]
    minutes = total[..., B["SEC"]] / 60
    games = (box[..., B["SEC"]].reshape(-1, sims, *box.shape[1:3]) > 0).sum(1)
    here = aim_minutes > 0
    t.minutes = np.where(here, np.clip(t.minutes + np.where(games > 30, aim_minutes - minutes / np.maximum(games, 1), 0), 1, 44), 0)
    for name, (stat, less) in SHOWN.items():
        got = total[..., B[stat]] - (total[..., B[less]] if less else 0)
        want = aim[..., R[name]] * minutes
        want *= got.sum(-1, keepdims=True) / np.maximum(want.sum(-1, keepdims=True), 1e-9)
        t.rates[..., R[name]] *= np.clip((want + 20) / (got + 20), .5, 2)


def anchor(t, spread, total, seed, trials=(250, 250, 250), rules={}, noise=Noise(), pace_share=0.):
    """Shifts both teams' shooting until the average score matches the closing line. Games without a line stay as they are.

    `trials` is how many sims each round of corrections uses. What is left of the last one's luck stays in the result: 250 sims miss
    the line by about a point, which averages out over a season but would show on one game's page.
    """
    aim, aim_minutes = t.rates.copy(), t.minutes.copy()
    known = np.isfinite(spread) & np.isfinite(total)
    want = np.stack([(total - spread) / 2, (total + spread) / 2], 1)
    for k, sims in enumerate(trials):
        s = Sim(t, sims, seed + k, noise, rules).run()
        miss = np.where(known[:, None], want - s.score.reshape(-1, sims, 2).mean(1), 0)
        both = miss.mean(1)
        if k == 0 and pace_share:
            t.pace = t.pace * (1 + pace_share * both / 114)
            miss = miss - pace_share * both[:, None]
        t.shot = t.shot + miss / SLOPE
        share_out(t, aim, aim_minutes, s.box, sims)
    return t


def simulate(games, p, seed=1, sims=1000, noise=None, rules=None, anchored=True, log=False, **kw):
    """(finished Sim, players in order) for games from features.walk."""
    noise, rules = noise or Noise(**p.get("noise", {})), p.get("rules", {}) | (rules or {})
    t, who = players.teams(games, p)
    if anchored:
        lines = np.array([[g["spread"] if g["spread"] is not None else np.nan, g["total"] if g["total"] is not None else np.nan] for g, _, _ in games])
        t = anchor(t, lines[:, 0], lines[:, 1], seed + 1000, rules=rules, noise=noise, pace_share=p.get("pace_share", 0.), **kw)
    return Sim(t, sims, seed, noise, rules, log).run(), who


def distributions(sim, i, side, k):
    """{prop: chance of each value 0..TOP}, for the simulations in which the player got on court. A bet on someone who sits is void."""
    box = sim.box[i * sim.sims:(i + 1) * sim.sims, side, k]
    box = box[box[:, B["SEC"]] > 0]
    return {name: np.bincount(np.minimum(box[:, [B[x] for x in parts]].sum(1), TOP), minlength=TOP + 1) / len(box) for name, parts in PROPS.items()} if len(box) else {}, box
