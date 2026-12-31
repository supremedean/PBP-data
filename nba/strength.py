"""How good tonight's lineup is against the ones a team has been playing, for the spread and total of a game with any players in or out.

    python -m nba.strength        # refits params/strength.json on the seasons before this one (about three minutes)

A team's rating comes from its results, so it knows nothing of who is out tonight, and the simulation sees only part of what a star is worth. Here each
player has a worth a minute, a weighted sum of his box score rates. The total also gets back most of what hot and
cold three point shooting did to the ratings, because it is mostly luck. The weights and the mix were fitted on past closing lines, so no line of the game itself goes in.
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


def change(state, team, feats, p):
    """Today's lineup less the usual one. Nothing before a team's first game."""
    before = usual(state, team)
    return np.zeros(len(STATS)) if before is None else today(feats, p) - before


def lines(p, change, luck, *args):
    """(home spread, total). change is today's lineup less the usual one and luck is Ratings.luck, both (home, away); the rest is what rating.inputs takes."""
    margin, total = rating.inputs(*args)
    return -float(np.dot(p["margin"], margin) + np.dot(p["worth"][0], change[0] - change[1])), float(np.dot(p["total"], total) + np.dot(p["worth"][1], change[0] + change[1]) + p["luck"] * sum(luck))


def _fit(x, change, line, ridge=.01):
    a, k = np.c_[x, change], x.shape[1]
    hold = np.r_[np.zeros(k), change.var(0)] * ridge * len(a)
    return np.linalg.lstsq(a.T @ a + np.diag(hold), a.T @ line, rcond=None)[0].round(4).tolist()


def games(first, last, early=36):
    """One row for each regular season and playoff game: its own numbers, the change in both lineups, the closing line and the result."""
    from . import features
    state, seen = features.State(), {}
    p = players.params()
    made, real, played = rating.replay(first, last, early, state=state, each=lambda g, sides, ratings: seen.__setitem__(g["game_id"], ([change(state, t, feats, p) for t, _, feats in sides], sum(ratings.luck(t) for t, *_ in sides))))
    keep = [i for i, g in enumerate(played) if g["season_type"] in (2, features.PLAYOFFS) and g["spread"] is not None and g["total"] is not None]
    d = np.array([seen[played[i]["game_id"]][0] for i in keep])
    return {"season": np.array([played[i]["season"] for i in keep]), "playoffs": np.array([played[i]["season_type"] == features.PLAYOFFS for i in keep]), "luck": np.array([seen[played[i]["game_id"]][1] for i in keep]),
            "margin": np.array([made[i][0] for i in keep]), "total": np.array([made[i][1] for i in keep]), "change": np.stack([d[:, 0] - d[:, 1], d[:, 0] + d[:, 1]]),
            "line": np.array([[-played[i]["spread"], played[i]["total"]] for i in keep], float), "real": real[keep]}


def refit(t, seasons):
    on, n = np.isin(t["season"], seasons) & ~t["playoffs"], len(STATS)
    margin = _fit(t["margin"][on], t["change"][0][on], t["line"][on, 0])
    total = _fit(t["total"][on][:, :4], np.c_[t["change"][1], t["luck"]][on], t["line"][on, 1])
    out = {"seasons": [int(min(seasons)), int(max(seasons))], "games": int(on.sum()), "margin": margin[:-n], "total": total[:4] + [0.], "worth": [margin[-n:], total[4:-1]], "luck": total[-1]}
    # Playoff games score less. They get the same weights and a step of their own.
    late = np.isin(t["season"], seasons) & t["playoffs"]
    if late.any():
        out["total"][4] = round(float((t["line"] - ours(t, out))[late, 1].mean()), 4)
    return out


def ours(t, p):
    """[margin, total] of every row."""
    return np.c_[t["margin"] @ np.array(p["margin"]) + t["change"][0] @ np.array(p["worth"][0]), t["total"] @ np.array(p["total"]) + t["change"][1] @ np.array(p["worth"][1]) + t["luck"] * p["luck"]]


def score(t, p, season, playoffs=False):
    """How far off the closing line and the result our numbers are in one season, beside the ones without lineups (rating.py)."""
    on, old, rms = (t["season"] == season) & (t["playoffs"] == playoffs), rating.params(), lambda v: round(float(np.sqrt((v ** 2).mean())), 2)
    made = {"before": np.c_[t["margin"] @ np.array(old["margin"]), t["total"] @ np.array(old["total"])], "now": ours(t, p)}
    return {"games": int(on.sum())} | {f"{name} {label}": {"to the close": rms((e - t["line"])[on, k]), "to the result": rms((e - t["real"])[on, k])}
                                      for k, name in enumerate(("margin", "total")) for label, e in made.items()}


if __name__ == "__main__":
    from .net import CURRENT
    table = games(CURRENT - 3, CURRENT)
    for season in (CURRENT - 1, CURRENT):
        print(season, "fitted on the seasons before it", score(table, refit(table, range(CURRENT - 3, season)), season))
    fitted = refit(table, range(CURRENT - 3, CURRENT))
    PATH.write_text(json.dumps(fitted, indent=1) + "\n")
    print(fitted)
