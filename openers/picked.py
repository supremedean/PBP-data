"""Group E of the forward log: every saved player prop whose edge is big enough, at the price saved with it. LOG.md has the rules, fixed on 2026-12-28.

The picks come from `data/picks` (picks/README.md), so a game doesn't need a page of our openers. While a game is about to start, `closing` keeps what its
picks are worth at the newest prices, because those are gone once it has begun. When the pick has its result, `graded` writes the bet down with both.
"""
from pathlib import Path

from oddsdb.probability import implied
from picks import save as picks
from picks.grade import read_results
from sim.timeutil import utc

from . import log, record

EDGE = .06                              # the simulator's own chance minus the one the price needs to break even
START = log.LIST_START                  # games that start before this don't count
LOOKS = (1000, 2000, 4000)              # settled bets in a league at which it is judged, and at no other time
SURE = 2.5                              # standard errors from zero that count as an answer, as in picks/refit.py, because it is looked at more than once
COVER = .5                              # share of the bets that need a closing price before the close can say anything


def edge(sim, price):
    return round(float(sim) - implied(float(price)), 4)


def big(kind, price, sim):
    return kind == "prop" and price not in (None, "") and sim not in (None, "") and edge(sim, price) >= EDGE


def name(x):
    """One bet as saved. A later run can change the side, line or price, and then an older look at the close isn't about it."""
    return f"{x['id']}|{x['side']}|{float(x['line']):g}|{float(x['price']):g}"


def closing(league, root, prices, held, now):
    """Keeps the newest closing value of each big enough pick in games about to start: held = {game: {name: what log.worth says}}. True when something changed."""
    changed = False
    for file in sorted((Path(root) / "data/picks" / league).glob("*-wk*/*.json")):
        g = picks.load(file)
        left = utc(g["kickoff"]).timestamp() - now
        look = picks.load(Path(prices) / league / f"{g['espn']}.json") if 0 < left <= 2 * log.FRESH and utc(g["kickoff"]) >= utc(START) else None
        if not look or utc(look["at"]).timestamp() > now:
            continue
        for x in picks.rows_of(g):
            if big(x["kind"], x["price"], x["sim"]):
                got = log.worth(league, x["stat"], look["players"].get(x["player"], {}).get(x["stat"], []), x["line"], x["side"], x["price"], look["at"], g["kickoff"])
                if got and got != held.get(g["game"], {}).get(name(x)):
                    held.setdefault(g["game"], {})[name(x)], changed = got, True
    return changed


def graded(league, root, bets, held, code):
    """Writes down the bets of graded games, and takes over a result that was corrected. True when something changed."""
    changed, known, heads = False, {(x["game"], x["player"], x["stat"]): x for x in bets if x["group"] == "E"}, {}
    home = Path(root) / "data/picks"
    for (game, key), x in read_results(home, league).items():
        if x["how"] != "live" or utc(x["kickoff"]) < utc(START):
            continue
        heads.setdefault(game, None)
        if not big(x["kind"], x["price"], x["sim"]):
            continue
        _, player, stat = key.split("|")
        void = x["result"] == "void"
        result, units = "void" if void else float(x["actual"]), 0.0 if void else round(float(x["returned"]), 3)
        old = known.get((game, player, stat))
        if old:
            if (old["result"], old["units"]) != (result, units):
                old["result"], old["units"], changed = result, units, True
            continue
        page = heads[game] = heads[game] or picks.load(next((home / league).glob(f"*-wk*/{game}.json")))
        sim, price, win, lose = (float(x[k]) for k in ("sim", "price", "win", "lose"))
        shown = win / (win + lose)
        b = ["saved", x["side"], float(x["line"]), int(price), sim, round((1 - max(0.0, 1 - win - lose)) * (sim / implied(price) - 1), 4), x["as_of"], edge(sim, price), round(shown, 4), round(shown - implied(price), 4)]
        row = {"player": player, "name": x["name"], "team": x["team"], "stat": stat}
        bets.append(log.entry("E", page, row, b, float(x["book"] or 0), x["model"], code) | {"fair": float(x["book"]) if x["book"] else None, "close": held.get(game, {}).get(name(x)), "result": result, "units": units})
        changed = True
    for game in heads:
        changed |= held.pop(game, None) is not None
    return changed


def looks(bets):
    """What each look said, from exactly the games that had filled it. They count in the order they were written down, so a game graded late can't change an earlier look."""
    done, out, some = {}, [], []
    for x in bets:
        if isinstance(x["result"], (int, float)):
            done.setdefault(x["game"], []).append(x)
    for game in done.values():
        some += game
        if len(out) < len(LOOKS) and len(some) >= LOOKS[len(out)]:
            out.append({"at": LOOKS[len(out)], **judge(some)})
    return out


def judge(bets):
    money, value = part([x["units"] for x in bets], bets), None
    scored = [x for x in bets if x["close"] and x["close"]["ok"]]
    if len(scored) >= COVER * len(bets):
        value = part([x["close"]["gain"] for x in scored], scored)
    lost = lambda x: x is not None and x[1] is not None and x[0] + x[1] < 0
    good = money[1] is not None and money[0] - money[1] > 0 and value is not None and value[0] > 0
    return {"bets": len(bets), "games": len({x["game"] for x in bets}), "return": money[0], "give": money[1], "value": value and value[0], "answer": "pays" if good else "loses" if lost(money) or lost(value) else "not settled"}


def part(values, bets):
    """(average, how far either way it could be off). A game counts as one piece of evidence."""
    total, half = record.spread(values, [x["game"] for x in bets])
    return round(total / len(values), 4), None if half is None else round(half / 1.96 * SURE / len(values), 4)
