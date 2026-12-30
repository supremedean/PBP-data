"""Our NBA lines 36 hours before the tip: spread, total, moneyline and every player prop. No book's number goes in (openers/run.py says how it is used).

Major news makes a game again until a book has it up: a player who usually plays REGULAR minutes turns out to be out, or back.

The spread and total come from nba/rating.py. The simulator is then aimed at those two instead of at a book's, and its own chances are kept: the
pull toward DraftKings' price that the site's NBA pages have is left out, and so is the guess at who plays that uses DraftKings' list of props.
"""
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from multiprocessing import get_context

import numpy as np

from nba import features, feed, first, ingest, players, rating
from nba.engine import B
from nba.export import LEAST_MINUTES
from nba.project import PROPS, simulate
from nba.record import finished, opening, week_of
from news import changes
from sim.timeutil import iso, utc

AHEAD, LATEST = timedelta(hours=36), timedelta(hours=1)
SIMS, TRIALS, ROUGH = 10_000, (250, 250, 500, 5000), 3000
STARTS = .05        # nobody less likely than this to start gets a first basket chance
TAIL = .02          # rungs of the ladder with a smaller chance than this on either side are left out
MODEL = "2026-12-30-rates"
REGULAR, SHIFT = 20, .5         # news is major when someone with this many usual minutes is this much more, or less, likely to play
WAIT = timedelta(hours=12)      # how long a finished game waits for its plays, which say who made the first basket
RECHECK = 3 * 86400             # the league corrects box scores in the days after a game
LEVELS = ((.85, "active"), (.5, "questionable"), (.02, "doubtful"), (0, "out"))        # what a chance to play is called
PART = 12                       # who is written down with a game, in usual minutes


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


def page(x, own, p, at, early, who_plays=None, starts=None):
    """One game's page. x is (game, sides, context) and own our (home spread, total)."""
    game, sides, context = x
    aimed = {**game, "spread": own[0], "total": own[1]}
    sides = [(t, rows, [f | {"favored": by, "gap": abs(by)} for f in feats]) for (t, rows, feats), by in zip(sides, (-own[0], own[0]))]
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
    chances = first.of_sim(sim, 0, who, sides, own[0], starts) if starts else {}
    team = {row["player"]: game["away" if j else "home"]["abbr"] for _, j, _, row in who}
    baskets = [{"player": str(k), "name": names[k], "team": team[k], "over": round(c, 4), "starts": round(s, 4)} for k, (c, s) in sorted(chances.items(), key=lambda x: -x[1][0] * x[1][1]) if s >= STARTS and c > 0]
    side = lambda t: {"abbr": t["abbr"], "name": t["name"]}
    return {"league": "nba", "game": f"nba-{game['game_id']}", "espn": str(game["game_id"]), "season": game["season"], "week": week_of(game["tip"]), "kickoff": iso(game["tip"]), "home": side(game["home"]), "away": side(game["away"]),
            "ours": {"at": iso(at), "model": MODEL, "early": early, "market": market, "props": props, "who": who_plays or {}, "first": baskets}}


def price(job):
    """Our spread and total from the ratings and a rough simulation, then the full simulation aimed at them."""
    x, p, expected, rest, at, early, who, starts = job
    g = x[0]
    sim, _ = simulate([x], p, g["game_id"] % 2 ** 31, ROUGH, anchored=False)
    own = rating.lines(rating.params(), expected, sim.score.mean(0, dtype=float), rest, g["neutral"], g["season_type"] == features.PLAYOFFS)
    out = page(x, own, p, at, early, who, starts)
    print(f"{g['away']['abbr']} at {g['home']['abbr']}: ours {own[0]:+.1f} and {own[1]:.1f}, {len(out['ours']['props'])} props{', a book was first' if early else ''}", flush=True)
    return out


def due(games, have, at):
    return [g for g in games if LATEST < g["tip"] - at <= AHEAD and f"nba-{g['game_id']}" not in have]


def make(now, have):
    coming = feed.upcoming(now, 2)
    games = due(coming, have, now)
    return build(games, coming, now) if games else []


def chances(game, team, hurt):
    """{player id: chance to play} of a team, from today's roster and injury list."""
    _, facts, out = feed.available(game, team, hurt, {})
    return {str(p): f["chance"] for p, f in facts.items()} | {str(o["player"]): 0. for o in out}


def major(page, found, today):
    """The changes in `found` that are major. `today` is {player id: chance to play now}."""
    who = page["ours"].get("who") or {}
    return [c for c in found if who.get(c["player"], [0])[0] >= REGULAR and c["player"] in today and abs(today[c["player"]] - who[c["player"]][1]) >= SHIFT]


def ruled_out(page, hurt):
    """Regulars we had playing whom ESPN's list or the NBA's report now has out or doubtful, before the news log has them.

    Only this way around: someone missing from one read of the list isn't back yet, and the log waits for a second one."""
    day = utc(page["kickoff"]).astimezone(feed.EASTERN).date().isoformat()
    status = lambda p: (feed.word(hurt[p], day)[0] or "Available").lower() if p in hurt else "available"
    return [p for p, (usual, chance) in (page["ours"].get("who") or {}).items() if usual >= REGULAR and chance >= SHIFT and status(int(p)) not in ("available", "active", "probable", "questionable", "day-to-day")]


def reason(page, player, chance, logged, hurt, now):
    """What changed for one player, as the page tells it: from the news log if that agrees with today's list, else from the list itself."""
    level = lambda x: next(name for least, name in LEVELS if x >= least)
    if logged and logged["to"] == level(chance):
        return {k: logged.get(k) for k in ("player", "name", "team", "from", "to", "seen", "by", "url")}
    named = logged or next((r for r in page["props"] if r["player"] == player), {})
    day = utc(page["kickoff"]).astimezone(feed.EASTERN).date().isoformat()
    league = int(player) in hurt and feed.word(hurt[int(player)], day)[3]
    return {"player": player, "name": named.get("name"), "team": named.get("team"), "from": level(page["ours"]["who"][player][1]), "to": level(chance), "seen": iso(now),
            "by": "the NBA's injury report" if league else "ESPN's injury list", "url": None}


def rework(now, pages):
    """Games where a regular was ruled out or came back since our lines were made. `pages` have no book's line on PropLine; ESPN is asked for DraftKings' too.

    The injury list is read at every look, because the news job can be hours apart at night, when coaches say who sits out the next day."""
    since = lambda p: utc(p["ours"]["at"])
    known = changes.read("nba", min(map(since, pages)), now)
    told, hurt = {}, feed.injuries()
    for p in pages:
        teams = {p["home"]["abbr"], p["away"]["abbr"]}
        # First by the saved minutes alone, so that most looks ask ESPN for the injury list and nothing else.
        found = [c for c in changes.net([c for c in known if c["team"] in teams and utc(c["seen"]) > since(p)]) if (p["ours"].get("who") or {}).get(c["player"], [0])[0] >= REGULAR]
        found += [{"player": x} for x in ruled_out(p, hurt) if x not in {c["player"] for c in found}]
        if found:
            told[p["espn"]] = (p, found)
    if not told:
        return []
    coming, why = feed.upcoming(now, 2), {}
    games = [g for g in coming if str(g["game_id"]) in told and g["spread"] is None and g["tip"] - now > LATEST]
    for g in games:
        p, found = told[str(g["game_id"])]
        today = chances(g, g["home_id"], hurt) | chances(g, g["away_id"], hurt)
        if big := major(p, found, today):
            why[p["game"]] = [reason(p, c["player"], today[c["player"]], c if "to" in c else None, hurt, now) for c in big]
    games = [g for g in games if f"nba-{g['game_id']}" in why]
    return [{**x, "why": why[x["game"]]} for x in build(games, coming, now)] if games else []


def build(games, coming, now):
    """A page for each of these games, from what is known at `now`."""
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
    try:
        ingest.download([ingest.CURRENT], names=("pbp",))
        starts = first.current(ingest.CURRENT)
    except Exception as e:          # an extra: without it the lines still go out
        print(f"::warning::no first basket chances: {type(e).__name__} {e}", flush=True)
        starts = None
    p, hurt, jobs = players.params(), feed.injuries(), []
    for g in games:
        sides, rest, who = [], [], {}
        for t in (g["home_id"], g["away_id"]):
            last = max([state.last[t]] * (t in state.last) + [x["tip"] for x in coming if t in (x["home_id"], x["away_id"]) and x["tip"] < g["tip"]], default=None)
            rest.append(min(9., (g["tip"] - last).total_seconds() / 86400) if last else 9.)
            ready, facts, out = feed.available(g, t, hurt, {})
            for o in [*ready, *out]:
                before = state.players.get(o["player"])
                usual = before.slow / before.sw if before and before.sw else 0.
                if usual >= PART:
                    who[str(o["player"])] = [round(usual, 1), facts[o["player"]]["chance"] if o["player"] in facts else 0.]
            # A game may still be on, or to come, before this one.
            sides.append((t, ready, [f | {"back_to_back": rest[-1] < 1.6} for f in state.expected(g, t, ready, facts)]))
        x = ({**g, "spread": None, "total": None}, sides, [(t, state.team(state.made, t), state.team(state.allowed, t)) for t, _, _ in sides])
        jobs.append((x, p, ratings.expect(g["home_id"], g["away_id"], g["neutral"]), rest, now, g["spread"] is not None, who, starts))
    with ProcessPoolExecutor(min(os.cpu_count(), len(jobs)), mp_context=get_context("spawn")) as pool:
        return list(pool.map(price, jobs))


def first_prices(pages):
    """DraftKings' first basket prices from ESPN, because PropLine doesn't have them."""
    found = {x["game"]: feed.specials(x["espn"])["first"] for x in pages}
    return {game: {"draftkings": {str(who): price for who, price in sells.items()}} for game, sells in found.items() if sells}


def results(pages):
    out = {}
    for x in pages:
        try:
            final = finished(x["espn"])
        except OSError:
            continue
        made, started = None, ()
        if final and x.get("first"):
            try:
                made, started = opening(x["espn"])
            except Exception as e:          # an odd list of plays waits like a missing one, and holds up no other game
                print(f"::warning::{x['game']}: no first basket, {type(e).__name__} {e}", flush=True)
        if not final or x.get("first") and not made and datetime.now(timezone.utc) - utc(x["kickoff"]) < WAIT:
            continue
        if made:
            out |= {(x["game"], "", "FIRST_BASKET"): 1} | {(x["game"], str(who), "FIRST_BASKET"): int(who == made) for who in started}
        (home, away), stats = final
        out |= {(x["game"], "", "SPREAD"): home - away, (x["game"], "", "ML"): home - away, (x["game"], "", "TOTAL"): home + away}
        out |= {(x["game"], str(who), stat): y for who, line in stats.items() for stat, y in line.items()}
    return out
