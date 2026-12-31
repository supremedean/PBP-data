"""How good each team is, from results alone, and a spread and total of our own. No betting line goes in.

    python -m nba.rating        # refits params/opener.json on the seasons before this one (about five minutes)

A team's rating is points scored and allowed against an average opponent, moved a little after every game. The spread and total mix it with a
simulation that isn't aimed at any line, which knows who plays. Both are made with what was known 36 hours before the tip.
"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

PATH = Path(__file__).resolve().parent / "params" / "opener.json"
STEP, KEEP, START, HOME = .06, .6, 114., 2.  # how far one game moves a rating, what is left of it after a summer, points a game and home court at first
MADE, FADE = .35, .9995  # how much of a hot or cold night from three is believed, and how slowly the league's share of threes made follows it


class Ratings:
    """`even`, when there is one, is the same from scores with three point shooting evened out. nba/strength.py's total uses it."""
    def __init__(self, even=True):
        self.scores, self.allows, self.average, self.home, self.season = defaultdict(float), defaultdict(float), START, HOME, None
        self.even, self.threes = Ratings(False) if even else None, np.zeros(2)

    def expect(self, home, away, neutral):
        edge = 0 if neutral else self.home / 2
        return self.average + self.scores[home] + self.allows[away] + edge, self.average + self.scores[away] + self.allows[home] - edge

    def add(self, game, home_points, away_points):
        """Takes a finished game. Points are per 48 minutes, so overtime doesn't count as scoring well."""
        if self.season and self.season != game["season"]:
            for table in (self.scores, self.allows):
                for team in table:
                    table[team] *= KEEP
        self.season, h, a = game["season"], game["home_id"], game["away_id"]
        expected = self.expect(h, a, game["neutral"])
        x, y = home_points - expected[0], away_points - expected[1]
        self.scores[h] += STEP * x
        self.allows[a] += STEP * x
        self.scores[a] += STEP * y
        self.allows[h] += STEP * y
        self.average += .005 * (x + y)
        self.home += .004 * (x - y)

    def luck(self, team):
        """What evening out threes does to a team's half of the total: below 0 when the threes have been falling for it and its opponents."""
        side = lambda r: r.scores[team] + r.allows[team] + r.average
        return side(self.even) - side(self)


def inputs(ratings, sims, rest, neutral, playoffs):
    """(what the margin is made of, what the total is made of). ratings and sims are (home, away) points, rest is days since the last game."""
    tired = [float(r < 1.6) for r in rest]
    return ([float(not neutral), ratings[0] - ratings[1], sims[0] - sims[1], *tired, min(rest[0], 4) - min(rest[1], 4)],
            [1., ratings[0] + ratings[1], sims[0] + sims[1], sum(tired), float(playoffs)])


def params():
    return json.loads(PATH.read_text())


def lines(p, *args):
    """(home spread, total) of our own."""
    margin, total = inputs(*args)
    return -float(np.dot(p["margin"], margin)), float(np.dot(p["total"], total))


def points(rows):
    return sum(2 * r["two_m"] + 3 * r["three_m"] + r["ftm"] for r in rows)


def follow(ratings, game, sides):
    """Adds a finished game given as features.load has it: (team, box score rows) for home, then away."""
    length = max(1, sum(r["minutes"] for r in sides[0][1]) / 240)
    game = game | {"neutral": bool(game.get("neutral_site") or game.get("neutral"))}
    scored, threes = [points(rows) for _, rows in sides], np.array([[sum(r[k] for r in rows) for k in ("three_m", "three_a")] for _, rows in sides], float)
    ratings.add(game, *(x / length for x in scored))
    ratings.threes = ratings.threes * FADE + threes.sum(0)
    share = ratings.threes[0] / max(ratings.threes[1], 1)
    ratings.even.add(game, *((x - 3 * (1 - MADE) * (made - taken * share)) / length for x, (made, taken) in zip(scored, threes)))


def past(games, box, extra=()):
    """The ratings after every finished game. games and box are what features.load gives, extra the (game, sides) it does not have yet."""
    rows = defaultdict(list)
    for r in box.iter_rows(named=True):
        rows[r["game_id"], r["team_id"]].append(r)
    done = [(g, [(t, rows[g["game_id"], t]) for t in (g["home_id"], g["away_id"])]) for g in games.iter_rows(named=True)]
    seen, ratings = {g["game_id"] for g, _ in done}, Ratings()
    for g, sides in sorted(done + [x for x in extra if x[0]["game_id"] not in seen], key=lambda x: (x[0]["tip"], x[0]["game_id"])):
        follow(ratings, g, sides)
    return ratings


def _score(job):
    from .project import simulate
    games, p, seed, sims = job
    return simulate(games, p, seed, sims, anchored=False)[0].score.reshape(len(games), sims, 2).mean(1).tolist()


def replay(first, last, early, sims=300, workers=4, state=None, each=None):
    """What `inputs` gives for each game of the seasons, its result (margin, total) and the game, as known `early` hours before the tip.
    each(game, sides, ratings) is called on the way, when `state` and the ratings know just what could be known then."""
    import heapq
    from concurrent.futures import ProcessPoolExecutor
    from datetime import timedelta
    from multiprocessing import get_context
    from . import features, players
    early, games, real, table, queue, ratings, before = timedelta(hours=early), [], [], [], [], Ratings(), {}
    g, b = features.load(range(first - 1, last + 1))
    box = defaultdict(list)
    for r in b.iter_rows(named=True):
        box[r["game_id"], r["team_id"]].append(r)
    for x in features.walk(range(first - 1, last + 1), state=state, early=early):
        game = x[0]
        while queue and queue[0][0] <= game["tip"] - early:
            follow(ratings, *heapq.heappop(queue)[2:])
        teams = game["home_id"], game["away_id"]
        rest = [min(9., (game["tip"] - before[t]).total_seconds() / 86400) if t in before else 9. for t in teams]
        before |= dict.fromkeys(teams, game["tip"])
        if game["season"] >= first:
            # As for a game without a line: walk gives the real one, and the total would reach the rate trees. `real` keeps the line for who fits on it.
            real.append(game)
            x = game | {"spread": None, "total": None}, *x[1:]
            for r, (_, _, feats) in zip(rest, x[1]):
                for f in feats:
                    f |= {"back_to_back": r < 1.6, "favored": 0., "gap": 6.}
            games.append(x)
            if each:
                each(game, x[1], ratings)
            table.append((ratings.expect(*teams, game["neutral_site"]), rest, game["neutral_site"], game["season_type"] == features.PLAYOFFS))
        heapq.heappush(queue, (game["tip"] + features.OVER, game["game_id"], game, [(t, box[game["game_id"], t]) for t in teams]))
    p = players.params()
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as ex:
        scores = [y for part in ex.map(_score, [(games[i:i + 24], p, i, sims) for i in range(0, len(games), 24)]) for y in part]
    made = [inputs(r, s, *more) for (r, *more), s in zip(table, scores)]
    result = np.array([[g["home_score"] - g["away_score"], g["home_score"] + g["away_score"]] for g in real], float)
    return made, result, real


def refit(first, last, early, **how):
    made, real, _ = replay(first, last, early, **how)
    fit = [np.linalg.lstsq(np.array([m[k] for m in made]), real[:, k], rcond=None)[0].round(4).tolist() for k in (0, 1)]
    return {"seasons": [first, last], "games": len(made), "hours": early, "margin": fit[0], "total": fit[1]}


if __name__ == "__main__":
    from .net import CURRENT
    from .ingest import download
    download(range(CURRENT - 4, CURRENT))
    fitted = refit(CURRENT - 3, CURRENT - 1, 36)
    PATH.write_text(json.dumps(fitted, indent=1) + "\n")
    print(fitted)
