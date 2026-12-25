"""What missing linemen and defenders do to a game, as shifts the engine can add to its team shifts.

    shifts(view, game)     name -> [home offense, away offense]

Two effects held up in sim.backtest.absent: an offense gains less on the ground without its regular linemen, and gains more after
the catch against a defense with starters missing. Shifts are measured from the usual number of absences, so over a normal slate
they come to about zero. A team that has not yet said who is out gets no shift, rather than being taken as healthy. Skill players and quarterbacks are not counted here; the player model covers them.
"""
import json
from pathlib import Path

import numpy as np

from ..features.absent import missing

PATH = Path(__file__).resolve().parents[1] / "params" / "absent.json"


def shifts(view, game, params=None):
    """`game` is a schedule row. Only what is public in `view` counts."""
    rows = {r["team"]: r for r in missing(view, game).iter_rows(named=True)}
    home, away = rows[game["home_team"]], rows[game["away_team"]]
    out = {}
    for name, p in (params or json.loads(PATH.read_text())).items():
        sides = (home, away) if p["side"] == "off" else (away, home)
        out[name] = np.array([p["effect"] * (sum(r[f"{p['count']}_{g}"] for g in p["groups"]) - p["center"]) if r["known"] else 0.0 for r in sides])
    return out
