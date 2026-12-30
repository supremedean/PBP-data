"""What a visitor's browser needs to play a game again with nba-engine.js. The layout is in sim/export/FORMAT.md."""
from dataclasses import asdict
from functools import cache

import numpy as np

from .engine import MARGINS, PATH
from .replay import LEFT

FORMAT = 1  # goes up when nba-engine.js needs something the older files don't have


def short(x, digits=5):
    """Plain numbers with a few significant digits, which is far finer than anything a game could show."""
    return [short(v, digits) for v in x] if np.ndim(x) else float(f"{float(x):.{digits}g}")


@cache
def shape():
    z = np.load(PATH)
    return {k: short(z[k], 4) for k in ("durations", "starters", "bench", "blowout")} | {"margins": list(MARGINS)}


def setup(sim, who, curve):
    """The first game of a finished run: its teams after they were aimed at the betting line, the rules and the win chance curve."""
    t = sim.teams
    sides = [{"shot": short(t.shot[0, j]), "turnovers": short(t.turnovers[0, j]), "trips": short(t.trips[0, j]), "threes": short(t.threes[0, j]), "players": []} for j in (0, 1)]
    for _, j, k, row in who:
        if t.minutes[0, j, k] > 0:
            sides[j]["players"].append({"name": row["name"], "minutes": short(t.minutes[0, j, k]), "spread": short(t.spread[0, j, k]), "starter": short(t.starter[0, j, k]), "play": short(t.play[0, j, k]),
                                        "fit": 1 if t.fit is None else short(t.fit[0, j, k]), "rates": short(t.rates[0, j, k])})
    return {"format": FORMAT, "rules": {k: float(v) for k, v in sim.rules.items()}, "noise": asdict(sim.noise), "average": short(t.average), "pace": short(t.pace[0]), "shape": shape(),
            "win": {"left": [int(v) for v in LEFT], "a": short(curve[:, 0]), "b": short(curve[:, 1])}, "sides": sides}
