"""Simulates a list of games and keeps what the page and the tests need."""
import numpy as np

from . import players
from .engine import BOX, B, Noise, Sim, Teams

PROPS = {"PTS": ("PTS",), "REB": ("REB",), "AST": ("AST",), "3PM": ("3PM",), "STL": ("STL",), "BLK": ("BLK",),
         "PRA": ("PTS", "REB", "AST"), "P+R": ("PTS", "REB"), "P+A": ("PTS", "AST"), "R+A": ("REB", "AST")}
TOP = 80  # stats are counted up to this value
SLOPE = 47.  # points a team gains per unit of `shot`


def anchor(t, spread, total, seed, sims=300, rounds=2, rules={}, noise=Noise(), pace_share=0.):
    """Shifts both teams' shooting until the average score matches the closing line. Games without a line stay as they are."""
    known = np.isfinite(spread) & np.isfinite(total)
    want = np.stack([(total - spread) / 2, (total + spread) / 2], 1)
    for k in range(rounds):
        s = Sim(t, sims, seed + k, noise, rules).run()
        miss = np.where(known[:, None], want - s.score.reshape(-1, sims, 2).mean(1), 0)
        both = miss.mean(1)
        if k == 0 and pace_share:
            t.pace = t.pace * (1 + pace_share * both / 114)
            miss = miss - pace_share * both[:, None]
        t.shot = t.shot + miss / SLOPE
    return t


def simulate(games, p, seed=1, sims=1000, noise=None, rules=None, anchored=True, **kw):
    """(finished Sim, players in order) for games from features.walk."""
    noise, rules = noise or Noise(**p.get("noise", {})), p.get("rules", {}) | (rules or {})
    t, who = players.teams(games, p)
    if anchored:
        lines = np.array([[g["spread"] if g["spread"] is not None else np.nan, g["total"] if g["total"] is not None else np.nan] for g, _, _ in games])
        t = anchor(t, lines[:, 0], lines[:, 1], seed + 1000, rules=rules, noise=noise, pace_share=p.get("pace_share", 0.), **kw)
    return Sim(t, sims, seed, noise, rules).run(), who


def distributions(sim, i, side, k):
    """{prop: chance of each value 0..TOP}, for the simulations in which the player got on court. A bet on someone who sits is void."""
    box = sim.box[i * sim.sims:(i + 1) * sim.sims, side, k]
    box = box[box[:, B["SEC"]] > 0]
    return {name: np.bincount(np.minimum(box[:, [B[x] for x in parts]].sum(1), TOP), minlength=TOP + 1) / len(box) for name, parts in PROPS.items()} if len(box) else {}, box
