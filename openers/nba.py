"""Our NBA lines 36 hours before the tip: spread, total, moneyline and every player prop. No book's number goes in (openers/run.py says how it is used).

The spread and total come from nba/rating.py. The simulator is then aimed at those two instead of at a book's, and its own chances are kept: the
pull toward DraftKings' price that the site's NBA pages have is left out, and so is the guess at who plays that uses DraftKings' list of props.
"""
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context

import numpy as np

from nba import features, feed, ingest, players, rating
from nba.engine import B
from nba.export import LEAST_MINUTES
from nba.project import PROPS, simulate
from nba.record import finished, week_of
from sim.timeutil import iso, utc

AHEAD, LATEST = timedelta(hours=36), timedelta(hours=1)
SIMS, TRIALS, ROUGH = 10_000, (250, 250, 500, 5000), 3000
TAIL = .02          # rungs of the ladder with a smaller chance than this on either side are left out
MODEL = "2026-12-27"


def ladder(values, home_line=False):
    """[[half point line, chance of going over]] from simulated results. For a spread the line is the home team's, so the margin turns around."""
    values = np.asarray(values)
    out = []
    for k in range(int(values.min()), int(values.max()) + 1):
        p = float((values > k + .5).mean())
        if TAIL <= p <= 1 - TAIL:
            out.append([-(k + .5) if home_line else k + .5, round(p, 4)])
    return sorted(out)


def line(values, home_line=False):
    """The half point nearest the middle, our chance of the over there, our average, and the ladder. None when every line is lopsided."""
    steps = ladder(values, home_line)
    if not steps:
        return None
    at, p = min(steps, key=lambda x: abs(x[1] - .5))
    return {"line": at, "over": p, "avg": round(float(np.mean(values)) * (-1 if home_line else 1), 2), "ladder": steps}


def page(x, own, p, at, early):
    """One game's page. x is (game, sides, context) and own our (home spread, total)."""
    game, sides, context = x
    aimed = {**game, "spread": own[0], "total": own[1]}
    sim, who = simulate([(aimed, sides, context)], p, game["game_id"] % 2 ** 31, SIMS, trials=TRIALS)
    home, away = sim.score[:, 0].astype(int), sim.score[:, 1].astype(int)
    props, names = [], {r["player"]: r["name"] for _, rows, _ in sides for r in rows}
    for _, j, k, row in who:
        box = sim.box[:, j, k]
        box = box[box[:, B["SEC"]] > 0]
        if len(box) < 500 or box[:, B["SEC"]].mean() / 60 < LEAST_MINUTES:
            continue
        for stat, parts in PROPS.items():
            if found := line(box[:, [B[s] for s in parts]].sum(1)):
                props.append({"player": str(row["player"]), "name": names[row["player"]], "team": game["away" if j else "home"]["abbr"], "stat": stat, **found})
    props.sort(key=lambda x: (x["team"], x["name"]))
    market = {"SPREAD": line(home - away, True), "TOTAL": line(home + away), "ML": {"line": None, "over": round(float((home > away).mean()), 4)}}
    side = lambda t: {"abbr": t["abbr"], "name": t["name"]}
    return {"league": "nba", "game": f"nba-{game['game_id']}", "espn": str(game["game_id"]), "season": game["season"], "week": week_of(game["tip"]), "kickoff": iso(game["tip"]), "home": side(game["home"]), "away": side(game["away"]),
            "ours": {"at": iso(at), "model": MODEL, "early": early, "market": market, "props": props}}


def price(job):
    """Our spread and total from the ratings and a rough simulation, then the full simulation aimed at them."""
    x, p, expected, rest, at, early = job
    g = x[0]
    sim, _ = simulate([x], p, g["game_id"] % 2 ** 31, ROUGH, anchored=False)
    own = rating.lines(rating.params(), expected, sim.score.mean(0, dtype=float), rest, g["neutral"], g["season_type"] == features.PLAYOFFS)
    out = page(x, own, p, at, early)
    print(f"{g['away']['abbr']} at {g['home']['abbr']}: ours {own[0]:+.1f} and {own[1]:.1f}, {len(out['ours']['props'])} props{', a book was first' if early else ''}", flush=True)
    return out


def due(games, have, at):
    return [g for g in games if LATEST < g["tip"] - at <= AHEAD and f"nba-{g['game_id']}" not in have]


def make(now, have):
    coming = feed.upcoming(now, 2)
    games = due(coming, have, now)
    if not games:
        return []
    seasons = range(ingest.CURRENT - 2, ingest.CURRENT + 1)
    ingest.download(seasons, names=("players", "schedule"))
    known, box = features.load(seasons)
    extra = feed.finished(now, set(known.filter(known["season"] == ingest.CURRENT)["game_id"].to_list()))
    state, _ = features.latest(seasons, extra)
    ratings, rows = rating.Ratings(), {}
    for r in box.iter_rows(named=True):
        rows.setdefault((r["game_id"], r["team_id"]), []).append(r)
    past = [(g, [(t, rows[g["game_id"], t]) for t in (g["home_id"], g["away_id"])]) for g in known.iter_rows(named=True)]
    seen = {g["game_id"] for g, _ in past}
    for g, sides in sorted(past + [x for x in extra if x[0]["game_id"] not in seen], key=lambda x: (x[0]["tip"], x[0]["game_id"])):
        rating.follow(ratings, g, sides)
    p, hurt, jobs = players.params(), feed.injuries(), []
    for g in games:
        sides, rest = [], []
        for t in (g["home_id"], g["away_id"]):
            last = max([state.last[t]] * (t in state.last) + [x["tip"] for x in coming if t in (x["home_id"], x["away_id"]) and x["tip"] < g["tip"]], default=None)
            rest.append(min(9., (g["tip"] - last).total_seconds() / 86400) if last else 9.)
            ready, facts, _ = feed.available(g, t, hurt, {})
            # A game may still be on, or to come, before this one.
            sides.append((t, ready, [f | {k: v for k, v in facts[f["player"]].items() if k != "status"} | {"back_to_back": rest[-1] < 1.6} for f in state.before(g, t, ready)]))
        x = ({**g, "spread": None, "total": None}, sides, [(t, state.team(state.made, t), state.team(state.allowed, t)) for t, _, _ in sides])
        jobs.append((x, p, ratings.expect(g["home_id"], g["away_id"], g["neutral"]), rest, now, g["spread"] is not None))
    with ProcessPoolExecutor(min(os.cpu_count(), len(jobs)), mp_context=get_context("spawn")) as pool:
        return list(pool.map(price, jobs))


def results(pages):
    out = {}
    for x in pages:
        try:
            final = finished(x["espn"])
        except OSError:
            continue
        if not final:
            continue
        (home, away), stats = final
        out |= {(x["game"], "", "SPREAD"): home - away, (x["game"], "", "ML"): home - away, (x["game"], "", "TOTAL"): home + away}
        out |= {(x["game"], str(who), stat): y for who, line in stats.items() for stat, y in line.items()}
    return out
