"""What each team still plays for in the last two weeks: seed, playoff and draft chances from the results so far.

Only pages read this, never the model. The rest of the season is played out many times. Ties in the table are broken by the league's own steps down to
net points; the steps after that (touchdowns, a coin flip) are left out, and the draft uses record and strength of
schedule only."""
import random
from collections import defaultdict
from functools import lru_cache

import numpy as np
import polars as pl

DIVISIONS = {
    "AFC East": "BUF MIA NE NYJ", "AFC North": "BAL CIN CLE PIT", "AFC South": "HOU IND JAX TEN", "AFC West": "DEN KC LAC LV",
    "NFC East": "DAL NYG PHI WAS", "NFC North": "CHI DET GB MIN", "NFC South": "ATL CAR NO TB", "NFC West": "ARI LA SEA SF"}
DIVISION = {t: d for d, ts in DIVISIONS.items() for t in ts.split()}
WEEKS = 2            # last weeks of the season that get this
SIMS, FLIPS = 2000, 1500
SPREAD = 13          # points a real margin strays from the expected one
PULL = 4.            # how strongly team ratings are held near average, in games
# What teams did in the last week, seasons 2013 to 2025 (regulars) and 2002 to 2025 (margin). See "Playoff stakes" in sim/REPORTS.md.
# qb: how many usual quarterbacks played under 60% of their snaps, of how many. snaps: share of their usual snaps that
# regular backs, receivers and tight ends played. margin: points against what the season's margins said, and its error.
PAST = {"locked": {"teams": 67, "qb": [23, 26], "snaps": .50, "margin": [-7.5, 1.9]}, "minor": {"teams": 42, "qb": [14, 26], "snaps": .68, "margin": [-2.5, 2.7]},
        "open": {"teams": 286, "qb": [17, 149], "snaps": .91, "margin": [1.4, .8]}, "out": {"teams": 373, "qb": [22, 168], "snaps": .91, "margin": [.5, .7]}}
MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}


class Table:
    """The standings after a list of games (away, home, away points, home points)."""

    def __init__(self, games):
        self.meet = defaultdict(lambda: defaultdict(float))  # points won by one team against another, a tie counts half
        self.met = defaultdict(lambda: defaultdict(int))
        self.made, self.gave = defaultdict(int), defaultdict(int)
        for away, home, x, y in games:
            self.add(away, home, x, y)

    def add(self, away, home, x, y):
        won = 1. if x > y else .5 if x == y else 0.
        self.meet[away][home] += won
        self.meet[home][away] += 1 - won
        self.met[away][home] += 1
        self.met[home][away] += 1
        self.made[away] += x
        self.gave[away] += y
        self.made[home] += y
        self.gave[home] += x

    def share(self, team, against=None):
        """Share of the points won, against some teams only when given; None when they never met."""
        meet, met = self.meet[team], self.met[team]
        rivals = met if against is None else [r for r in met if r in against]
        games = sum(met[r] for r in rivals)
        return round(sum(meet[r] for r in rivals) / games, 6) if games else None

    def settle(self):
        """Works out everything the seeds need once all games are in."""
        self.pct = {t: self.share(t) or 0. for t in DIVISION}
        mates = {d: set(ts.split()) for d, ts in DIVISIONS.items()}
        halves = {c: {t for t, d in DIVISION.items() if d[:3] == c} for c in ("AFC", "NFC")}
        self.div = {t: self.share(t, mates[d]) or 0. for t, d in DIVISION.items()}
        self.conf = {t: self.share(t, halves[d[:3]]) or 0. for t, d in DIVISION.items()}
        won, played = ({t: f(t) for t in DIVISION} for f in (lambda t: sum(self.meet[t].values()), lambda t: sum(self.met[t].values())))
        def strength(t, weights):
            total = sum(weights[r] * played[r] for r in self.met[t])
            return round(sum(weights[r] * won[r] for r in self.met[t]) / total, 6) if total else 0.
        self.sov = {t: strength(t, {r: int(self.meet[t][r]) for r in self.met[t]}) for t in DIVISION}
        self.sos = {t: strength(t, self.met[t]) for t in DIVISION}
        self.rank = {}
        for half in halves.values():
            for t in half:
                self.rank[t] = -sum(self.made[r] > self.made[t] for r in half) - sum(self.gave[r] < self.gave[t] for r in half)
        self.net = {t: self.made[t] - self.gave[t] for t in DIVISION}
        return self

    def _common(self, teams, least):
        """Their record against the teams they all met, when each has at least `least` such games."""
        shared = set.intersection(*(set(self.met[t]) for t in teams))
        if not shared or min(sum(self.met[t][r] for r in shared) for t in teams) < least:
            return None
        return {t: self.share(t, shared) for t in teams}

    def _steps(self, teams, inside):
        """The league's steps for teams level on record, as {team: value}, the best one wins."""
        rivals = {t: [r for r in teams if r != t] for t in teams}
        if inside or len(teams) == 2:
            level = {t: self.share(t, rivals[t]) for t in teams}
            yield level if None not in level.values() else None
        else:  # across divisions three or more teams need a clean sweep of, or loss to, all the others
            yield {t: 1 if all(self.met[t][r] and self.meet[t][r] == self.met[t][r] for r in rivals[t]) else
                   -1 if all(self.met[t][r] and not self.meet[t][r] for r in rivals[t]) else 0 for t in teams}
        if inside:
            yield self.div
            yield self._common(teams, 1)
            yield self.conf
        else:
            yield self.conf
            yield self._common(teams, 4)
        for step in (self.sov, self.sos, self.rank, self.net):
            yield step

    def best(self, teams, inside):
        """The first of these teams. When a step leaves fewer of them level, the steps start over with those."""
        top = max(self.pct[t] for t in teams)
        teams = [t for t in teams if self.pct[t] == top]
        while len(teams) > 1:
            if not inside:  # only the best team of each division takes part
                groups = defaultdict(list)
                for t in teams:
                    groups[DIVISION[t]].append(t)
                if len(groups) < len(teams):
                    teams = [self.best(g, True) for g in groups.values()]
                    continue
            for step in self._steps(teams, inside):
                if step is None:
                    continue
                top = max(step[t] for t in teams)
                left = [t for t in teams if step[t] == top]
                if len(left) < len(teams):
                    teams = left
                    break
            else:
                return min(teams)
        return teams[0]

    def seeds(self, spots=7):
        """{team: seed} for the playoff teams, and the first round's draft order of the others."""
        out = {}
        for half in ("AFC", "NFC"):
            winners = [self.best(ts.split(), True) for d, ts in DIVISIONS.items() if d[:3] == half]
            rest = [t for t, d in DIVISION.items() if d[:3] == half and t not in winners]
            for seed in range(1, spots + 1):
                pool = winners if seed <= 4 else rest
                team = self.best(pool, False)
                pool.remove(team)
                out[team] = seed
        others = sorted((t for t in DIVISION if t not in out), key=lambda t: (self.pct[t], self.sos[t]))
        return out, {t: i + 1 for i, t in enumerate(others)}


def ratings(games):
    """Points each team is better than average, and the home edge, from the season's margins."""
    order = {t: i for i, t in enumerate(DIVISION)}
    x, y = np.zeros((len(games), 33)), np.zeros(len(games))
    for i, (away, home, a, h) in enumerate(games):
        x[i, order[home]], x[i, order[away]], x[i, 32], y[i] = 1, -1, 1, h - a
    b = np.linalg.solve(x.T @ x + np.diag([PULL] * 32 + [.01]), x.T @ y)
    return {t: b[i] for t, i in order.items()}, b[32]


def _game(away, home, margin):
    return away, home, 20 - min(margin, 0), 20 + max(margin, 0)


def _flip(rng, games):
    return [_game(a, h, rng.choice((-14, -10, -7, -3, 3, 7, 10, 14))) for _, a, h, _ in games]


def _draw(rng, games):
    return [_game(a, h, round(rng.gauss(by, SPREAD)) or rng.choice((-3, 3))) for _, a, h, by in games]


@lru_cache(maxsize=4)
def outlook(done, left, week):
    """What the rest of the season can still bring every team, and how a win or a loss in `week` changes it.

    `left` holds (week, away, home, points the home team is expected to win by). `can` is every seed (0 is out) seen when
    each game is a coin flip, so a team with one entry has nothing left to win or lose. `odds` uses the expected margins.
    """
    rng, mine = random.Random(week), {}
    for i, (w, a, h, _) in enumerate(left):
        if w == week:
            mine[a], mine[h] = (i, 0), (i, 1)
    out = {t: {"can": set(), "can_win": set(), "can_lose": set(), "odds": [], "won": [], "pick": []} for t in DIVISION}
    for n in range(FLIPS + SIMS):
        drawn = _flip(rng, left) if n < FLIPS else _draw(rng, left)
        seeds, picks = Table([*done, *drawn]).settle().seeds()
        for t, o in out.items():
            seed = seeds.get(t, 0)
            won = None
            if t in mine:
                i, side = mine[t]
                won = (drawn[i][3] > drawn[i][2]) == bool(side)
            o["can"].add(seed)
            if won is not None:
                o["can_win" if won else "can_lose"].add(seed)
            if n >= FLIPS:
                o["odds"].append(seed)
                o["won"].append(won)
                o["pick"].append(picks.get(t, 0))
    return out


@lru_cache(maxsize=4)
def settled(done, left, week, outer=80, inner=25):
    """Chance that each team's playoff seed can't change any more when `week`, the last one, starts."""
    rng, before, last = random.Random(week), [x for x in left if x[0] < week], [x for x in left if x[0] == week]
    hits = dict.fromkeys(DIVISION, 0)
    for _ in range(outer):
        sofar, seen = [*done, *_draw(rng, before)], defaultdict(set)
        for _ in range(inner):
            seeds, _picks = Table([*sofar, *_flip(rng, last)]).settle().seeds()
            for t in DIVISION:
                seen[t].add(seeds.get(t, 0))
        for t, s in seen.items():
            hits[t] += len(s) == 1 and 0 not in s
    return {t: n / outer for t, n in hits.items()}


def group(can):
    """Which past teams a team in the last week belongs with, from the seeds it can still get."""
    if can == {0}:
        return "out"
    if 0 in can:
        return "open"
    if len(can) == 1:
        return "locked"
    return "minor" if 1 not in can and (max(can) <= 4 or min(can) > 4) else "open"


def _chances(seeds, picks):
    n, seeds = max(len(seeds), 1), np.array(seeds, int)
    made = seeds[seeds > 0]
    return {"playoffs": round(len(made) / n, 3), "division": round(float(np.isin(seeds, (1, 2, 3, 4)).sum()) / n, 3), "bye": round(float((seeds == 1).sum()) / n, 3),
            "seed": int(np.median(made)) if len(made) else None, "first_pick": round(sum(p == 1 for p in picks) / n, 3),
            "pick": round(float(np.mean([p for p in picks if p])), 1) if any(picks) else None}


def season(view, year):
    """(finished games, games left, last week) of a regular season as known at the view's time."""
    plan = view.latest("schedule", ["game_id"]).filter((pl.col("season") == year) & (pl.col("game_type") == "REG"))
    ended = {r["game_id"]: r for r in view.latest("results", ["game_id"]).filter(pl.col("season") == year).iter_rows(named=True)}
    club = lambda t: MOVED.get(t, t)
    done = tuple((club(r["away_team"]), club(r["home_team"]), r["away_score"], r["home_score"]) for r in map(ended.get, plan.sort("game_id")["game_id"]) if r)
    lines = dict(view.latest("lines", ["game_id"]).filter(pl.col("spread_line").is_not_null()).select("game_id", "spread_line").iter_rows())
    level, edge = ratings(done)
    left = tuple((r["week"], club(r["away_team"]), club(r["home_team"]), round(float(lines.get(r["game_id"], level[club(r["home_team"])] - level[club(r["away_team"])] + edge)), 1))
                 for r in plan.sort("game_id").iter_rows(named=True) if r["game_id"] not in ended)
    return done, left, plan["week"].max()


def resting(view, g):
    """The sides of a last-week game that may rest their regulars: nothing left to win, or only small seeds."""
    x = build(view, g)
    return [w for w in ("home", "away") if group(set(x[w]["can"])) in ("locked", "minor") or (x[w]["settled"] or 0) >= .5] if x and x["week"] == x["last"] else []


def build(view, g):
    """The section of a game's page, or None outside the last weeks of the regular season."""
    if g["game_type"] != "REG":
        return None
    done, left, last = season(view, g["season"])
    if g["week"] <= last - WEEKS or not any(x[0] == g["week"] for x in left):
        return None
    seen, final = outlook(done, left, g["week"]), g["week"] == last
    early = final and any(x[0] < last for x in left)  # made before the week before is over
    lock = settled(done, left, last) if early else {}
    table = Table(done).settle()
    out = {"week": g["week"], "last": last, "early": early, "open": sum(x[0] < g["week"] for x in left), "past": PAST}
    for w in ("home", "away"):
        t = MOVED.get(g[f"{w}_team"], g[f"{w}_team"])
        o, games = seen[t], [(x[2], x[3]) if x[0] == t else (x[3], x[2]) for x in done if t in x[:2]]
        part = lambda want: _chances(*map(list, zip(*[(s, p) for s, p, won in zip(o["odds"], o["pick"], o["won"]) if want is None or won is want]))) if any(want is None or x is want for x in o["won"]) else None
        out[w] = {"record": [sum(a > b for a, b in games), sum(a < b for a, b in games), sum(a == b for a, b in games)], "half": DIVISION[t][:3], "division": DIVISION[t],
                  "can": sorted(o["can"]), "win_can": sorted(o["can_win"]), "lose_can": sorted(o["can_lose"]), "now": part(None), "win": part(True), "lose": part(False),
                  "group": group(o["can"]) if final and not early else None, "settled": round(lock[t], 3) if early else None}
    return out
