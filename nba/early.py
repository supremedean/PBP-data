"""The chance that a man on no injury list plays, before his team has reported.

    state after finished games -> chances(...) -> the facts openers/nba.py and nba/live.py give to State.expected

Thirty-six hours before a tip 7 to 9% of the men who look healthy end up sitting: a starter on the second night of a back-to-back 16%. The minutes they leave
don't all go to the men we know. About eleven a team go to the end of the bench and to men nobody expected, who are carried as one player in the last place
(`others`, read by players.side). Lowering the chances without him makes everyone's average too high.

The weights in params/early.json were fitted on 80,000 player games of 2023-24 to 2025-26 (healthy at his team's last game known 36 hours before; did he dress or not).
"""
import json
from datetime import timedelta
from functools import cache
from pathlib import Path

import numpy as np

PATH = Path(__file__).resolve().parent / "params" / "early.json"
SECOND = timedelta(days=1.6)  # a game this soon after the last one is the second in two days
REGULAR = 12  # usual minutes from which a game without him counts as an absence


@cache
def params():
    return json.loads(PATH.read_text())


def inputs(usual, started, second, games, last, back):
    """usual: his minutes; started: share of his last starts; second: the team plays the night before too; games: the team's games this season;
    last: his minutes in the team's last known game; back: a regular who missed one of its last three."""
    m, late = (usual - 22) / 8, min(max(games - 60, 0), 22) / 22  # teams rest men, and give up, in the last weeks
    short = usual >= REGULAR and 0 < last < .65 * usual
    return [started, m, min(max(12 - usual, 0), 12) / 12, second, second * started, second * m, late, late * m, short, back, back * second]


def chance(*args):
    p = params()
    return float(1 / (1 + np.exp(-(np.dot(p["weights"], np.array(inputs(*args), float)) + p["constant"]))))


def chances(state, team, facts, second, games):
    """The facts of feed.available with a fairer chance for each man listed nowhere. `sure` keeps the one his status gives.

    Only for a team that hasn't reported yet: the day's report settles nearly all of this."""
    recent = state.recent[team][-min(3, max(games, 1)):]
    if not recent:
        return facts
    out = {}
    for p, f in facts.items():
        x, sure = state.players.get(p), f.get("chance", 1.)
        fair = sure
        if sure == 1 and x and x.sw:
            usual = x.slow / x.sw
            fair = chance(usual, x.started, float(second), games, recent[-1].get(p, 0.), float(usual >= REGULAR and any(p not in g for g in recent)))
        out[p] = f | {"chance": fair, "sure": sure, "others": params()["others"]}
    return out
