"""Two made-up NBA games in the page's format, for the page's tests. Needs no downloads.

    python -m nba.sample        # writes nba/cache/sample
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from . import export, features, first, players, rating, whatif
from .live import save, take

OUT = Path(__file__).resolve().parent / "cache" / "sample"
TIP = datetime(2027, 1, 10, 0, 30, tzinfo=timezone.utc)
MINUTES = (36, 34, 32, 31, 28, 21, 18, 16, 12, 8, 4)
CLUBS = {1: ("AAA", "Avalon Aces", "#1d5fd0"), 2: ("BBB", "Bayport Bears", "#b3261e"), 3: ("CCC", "Cedar Comets", "#1f7a4d"), 4: ("DDD", "Dover Dukes", "#6a3fb5")}


def box(rng, team):
    """One finished game for one team."""
    out = []
    for k, m in enumerate(MINUTES):
        m = float(np.clip(m + rng.normal(0, 3), 1, 42))
        n = lambda rate: float(rng.poisson(rate * m * (1.3 if k < 2 else 1)))
        two, three, free = n(.22), n(.15), n(.09)
        out.append({"player": team * 100 + k, "name": f"Player {CLUBS[team][0][0]}{k + 1}", "pos": "GGFFCGFCGFC"[k], "minutes": m, "starter": k < 5, "reason": None, "two_a": two, "two_m": float(rng.binomial(int(two), .54)),
                    "three_a": three, "three_m": float(rng.binomial(int(three), .36)), "fta": free, "ftm": float(rng.binomial(int(free), .78)), "orb": n(.045), "drb": n(.135), "ast": n(.11), "stl": n(.035), "blk": n(.02), "tov": n(.055), "pf": n(.08)})
    scale = 240 / sum(r["minutes"] for r in out)
    return [r | {"minutes": r["minutes"] * scale} for r in out]


def games():
    """What nba.live.prepare gives for two games: one with its lineups announced and one without."""
    rng, state = np.random.default_rng(4), features.State()
    for d in range(12):
        for i, (h, a) in enumerate(((1, 2), (3, 4)) if d % 2 else ((1, 3), (2, 4))):
            state.add({"game_id": d * 2 + i, "season": 2027, "tip": TIP - timedelta(days=26 - 2 * d)}, [(t, box(rng, t)) for t in (h, a)])
    out = []
    for i, (h, a) in enumerate(((1, 2), (3, 4))):
        side = lambda t: {"id": t, "abbr": CLUBS[t][0], "name": CLUBS[t][1], "color": CLUBS[t][2]}
        g = {"game_id": 900 + i, "season": 2027, "tip": TIP + timedelta(hours=i), "home_id": h, "away_id": a, "home": side(h), "away": side(a), "spread": -4.5 + 7 * i, "total": 226.5, "book": "DraftKings", "venue": "Test Arena", "neutral": False}
        sides, facts, outs, lines = [], {}, {}, {}
        for w, t in (("home", h), ("away", a)):
            rows = [r for r in box(rng, t) if r["player"] % 100 != 5]  # the sixth man is out
            for r in rows:
                k = r["player"] % 100
                facts[r["player"]] = {"chance": .6 if k == 3 and i else 1., "status": "Day-To-Day (left ankle)" if k == 3 and i else None} | ({} if i else {"first": float(k < 5)})
                if k < 5:
                    for s, v, step in (("PTS", 15.5, 5), ("REB", 5, 2), ("PRA", 24.5, 5)):
                        lines[r["player"], s] = {"line": v, "open": v + 1, "over": -120, "under": -102, "alts": [[int(v) + 1 + d * step, 150 + 300 * d] for d in range(3)]}
                elif k == 6:
                    lines[r["player"], "PTS"] = {"line": None, "over": None, "under": None, "alts": [[5, -260], [8, 110], [10, 240]]}
            sides.append((t, rows, state.expected(g, t, rows, facts)))
            outs[w] = [{"player": t * 100 + 5, "name": f"Player {CLUBS[t][0][0]}6", "status": "Out", "injury": "Right Knee", "usual": state.regulars(t)[t * 100 + 5]}]
        # Every starter has opened a few games, and each center has jumped in them. Only the second game has book prices.
        starts = first.History()
        for _ in range(12):
            starts.add([[t * 100 + k for k in range(5)] for t in (h, a)], {"firsts": {h * 100, a * 100 + 1}, "shots": {t * 100 + k: 3 - k // 2 for t in (h, a) for k in range(5)}, "tip": (h * 100 + 4, a * 100 + 4)})
        prices = {"first": {t * 100 + k: 450 + 90 * k for t in (h, a) for k in range(5)}, "double": {t * 100 + k: -120 + 400 * (k + 1) for t in (h, a) for k in range(2)}} if i else None
        out.append(((g, sides, [(t, state.team(state.made, t), state.team(state.allowed, t)) for t, _, _ in sides]), facts, outs, lines, {"starts": starts, "prices": prices, "told": {"home": not i, "away": True}}))
    return out


def league():
    """Four made-up teams for the What if page: what nba.whatif.build takes, everyone on each team, and what is known of each player. Player 6 of each team is hurt, player 4 is in doubt, and one man has left his team."""
    rng, state, ratings = np.random.default_rng(4), features.State(), rating.Ratings()
    for d in range(14):
        for i, (h, a) in enumerate(((1, 2), (3, 4)) if d % 2 else ((1, 3), (2, 4))):
            sides = [(t, [r for r in box(rng, t) if not (r["player"] % 100 == 5 and d > 10) and not (r["player"] % 100 == 9 and d in (8, 9, 13))]) for t in (h, a)]
            game = {"game_id": d * 2 + i, "season": 2027, "tip": TIP - timedelta(days=30 - 2 * d), "home_id": h, "away_id": a, "neutral": False}
            state.add(game, sides)
            rating.follow(ratings, game, sides)
    club = lambda t: {"id": t, "abbr": CLUBS[t][0], "name": CLUBS[t][1], "color": CLUBS[t][2]}
    clubs, facts, everyone = [], {}, {}
    for t in CLUBS:
        rows = [{"player": t * 100 + k, "name": f"Player {t}-{k}", "pos": "GGFFCGFCGFC"[k]} for k in range(11) if not (k == 8 and t == 2)]
        out = [r | {"status": "Out", "injury": "knee"} for r in rows if r["player"] % 100 == 5]
        ready = [r for r in rows if r["player"] % 100 != 5]
        known = {r["player"]: {"chance": {3: .55, 10: .05}.get(r["player"] % 100, 1.), "status": None} for r in ready}
        clubs.append((club(t), ready, known, out)); everyone[t] = ready + out
        facts |= known | {r["player"]: {"chance": 0., "status": "Out"} for r in out}
    return state, ratings, clubs, everyone, facts


def files(sims=2000):
    at = (TIP - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [export.build(x, p=players.params(), facts=facts, outs=outs, lines=lines, at=at, sims=sims, seed=7, trust=export.load_trust(), props_at=at, **extras) for x, facts, outs, lines, extras in games()]


if __name__ == "__main__":
    from .record import BACKTEST, record
    rows = []
    for result in files():
        save(OUT / "raw", *result)
        rows.append(result[1])
    take(rows, OUT / "raw", OUT, TIP - timedelta(minutes=50))
    (OUT / "record.json").write_text(json.dumps(record(json.loads(BACKTEST.read_text()), "2026-12-25T00:00:00Z")))
    state, ratings, clubs, _, _ = league()
    whatif.save(OUT, whatif.build(state, ratings, clubs, TIP - timedelta(minutes=50)), whatif.model())
    print(OUT)
