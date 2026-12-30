"""How good tonight's lineup is against the ones a team has been playing, for the spread and total of a game with any players in or out.

    python -m nba.strength        # refits params/strength.json on the seasons before this one (about three minutes)

A team's rating comes from its results, so it knows nothing of who is out tonight, and the simulation sees only part of what a star is worth. Here each
player has a worth a minute, a weighted sum of his box score rates. The weights and the mix were fitted on past closing lines, so no line of the game itself goes in.
"""
import json
from pathlib import Path

import numpy as np

from . import players, rating
from .features import STATS

PATH = Path(__file__).resolve().parent / "params" / "strength.json"
PRIOR, FADE, GAMES = 400., .94, 60  # minutes of a position's average mixed in, and how fast and how far back a team's usual lineup goes


def params():
    return json.loads(PATH.read_text())


def base(state):
    return state.league[0] / np.maximum(state.league[1], 1)[:, None]


def rates(sums, minutes, average):
    """A player's box score a minute, pulled toward his position's average."""
    return (np.asarray(sums) + PRIOR * np.asarray(average)) / (minutes + PRIOR)


def usual(state, team):
    """What the lineups of the team's last games would do in 240 minutes, by the players' rates now. None before its first game."""
    average, minutes = base(state), {}
    for k, lineup in enumerate(reversed(state.recent[team][-GAMES:])):
        for p, m in lineup.items():
            minutes[p] = minutes.get(p, 0.) + m * FADE ** k
    if not minutes:
        return None
    return sum(m * rates((x := state.players[p]).sums, x.minutes, average[x.group]) for p, m in minutes.items()) * 240 / sum(minutes.values())


def today(feats, p):
    """The same for the lineup expected today. feats is State.before's or State.expected's, p the players' settings."""
    keep, minutes, play, *_ = players.side(feats, p)
    w = minutes * play
    return np.array([rates(feats[i]["sums"], feats[i]["evidence"], feats[i]["base"]) for i in keep]).T @ w * 240 / w.sum()


def lines(p, change, *args):
    """(home spread, total). change is today's lineup less the usual one, (home, away); the rest is what rating.inputs takes."""
    margin, total = rating.inputs(*args)
    return -float(np.dot(p["margin"], margin) + np.dot(p["worth"][0], change[0] - change[1])), float(np.dot(p["total"], total) + np.dot(p["worth"][1], change[0] + change[1]))


def _fit(x, change, line, ridge=.01):
    a, k = np.c_[x, change], x.shape[1]
    hold = np.r_[np.zeros(k), change.var(0)] * ridge * len(a)
    return np.linalg.lstsq(a.T @ a + np.diag(hold), a.T @ line, rcond=None)[0].round(4).tolist()


def games(first, last, early=36):
    """One row for each regular season game: its own numbers, the change in both lineups, the closing line and the result."""
    from . import features
    state, change = features.State(), {}
    p = players.params()
    now = lambda g, x: today(x[2], p) - (u if (u := usual(state, x[0])) is not None else today(x[2], p))
    made, real, played = rating.replay(first, last, early, state=state, each=lambda g, sides: change.__setitem__(g["game_id"], [now(g, x) for x in sides]))
    keep = [i for i, g in enumerate(played) if g["season_type"] == 2 and g["spread"] is not None and g["total"] is not None]
    d = np.array([change[played[i]["game_id"]] for i in keep])
    return {"season": np.array([played[i]["season"] for i in keep]), "margin": np.array([made[i][0] for i in keep]), "total": np.array([made[i][1] for i in keep]), "change": np.stack([d[:, 0] - d[:, 1], d[:, 0] + d[:, 1]]),
            "line": np.array([[-played[i]["spread"], played[i]["total"]] for i in keep], float), "real": real[keep]}


def refit(t, seasons):
    on, out = np.isin(t["season"], seasons), {"seasons": [int(min(seasons)), int(max(seasons))], "worth": []}
    for k, name in enumerate(("margin", "total")):
        w = _fit(t[name][on], t["change"][k][on], t["line"][on, k]) if k == 0 else _fit(t[name][on][:, :4], t["change"][k][on], t["line"][on, k])
        n = len(w) - len(STATS)
        out[name] = w[:n] + [0.] * k  # playoff games aren't in the fit
        out["worth"].append(w[n:])
    return out | {"games": int(on.sum())}


def score(t, p, season):
    """How far off the closing line and the result our numbers are in one season, beside the ones without lineups (rating.py)."""
    on, old, rms = t["season"] == season, rating.params(), lambda v: round(float(np.sqrt((v ** 2).mean())), 2)
    out = {"games": int(on.sum())}
    for k, name in enumerate(("margin", "total")):
        for label, w, worth in (("before", old[name], np.zeros(len(STATS))), ("now", p[name], p["worth"][k])):
            e = t[name][on] @ np.array(w) + t["change"][k][on] @ np.array(worth)
            out[f"{name} {label}"] = {"to the close": rms(e - t["line"][on, k]), "to the result": rms(e - t["real"][on, k])}
    return out


if __name__ == "__main__":
    from .net import CURRENT
    table = games(CURRENT - 3, CURRENT)
    for season in (CURRENT - 1, CURRENT):
        print(season, "fitted on the seasons before it", score(table, refit(table, range(CURRENT - 3, season)), season))
    fitted = refit(table, range(CURRENT - 3, CURRENT))
    PATH.write_text(json.dumps(fitted, indent=1) + "\n")
    print(fitted)
