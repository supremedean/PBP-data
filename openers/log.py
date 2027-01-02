"""The forward log: groups of bets, each fixed before its first one and followed to its closing price and its result. A, B and C on 2026-12-27, D and E a day later, F and G for games from week 18, H for games from 2027-01-01.

LOG.md has the rules. A bet is written down at the look that found it and is never changed or dropped; only its closing value, its result and
its units are filled in later. Nothing is added afterwards, and a new idea needs a new group with its own start.
"""
from oddsdb.closing import FRESH, close
from oddsdb.probability import expected_value, implied, no_vig
from picks.save import rows_of
from sim.timeutil import utc

from . import record
from .lines import corrected, ours_at, usable

RULES = 1
START = "2026-12-27T08:00:00Z"          # nothing read before this goes in, neither news nor prices
NEED = {"A": {"games": 150, "bets": 500}, "B": {"news": 100}, "C": {"season": 2027}, "D": {"games": 50, "bets": 300}, "E": {"graded": 1000}, "F": {"graded": 400}, "G": {"graded": 100}, "H": {"games": 100, "bets": 1000}}      # when a group may be judged, and not before
OPENER_EDGE = .02                       # A: corrected edge
NEWS_GAIN, NEWS_MINUTES = .10, 28       # B: expected profit by the simulator's own chance, and the usual minutes of the man who is out
NEWS_STATS = ("PTS", "REB", "AST", "PRA", "P+R", "P+A", "R+A")
UNDER_CHANCE = .65                      # C: our chance of the under
UNDER_STATS = ("ATT", "CMP", "PASSY", "RECY", "RUSHY", "LONGREC", "LONGRUSH", "RUSHRECY", "PASSRUSHY")
LATE = 3600                             # B: prices read longer than this after the simulator ran aren't a first look
AWAY = ("out", "reserve")
LIST_START = "2026-12-28T08:00:00Z"     # D: the same for the day's ten
WEEK_18 = "2027-01-05T08:00:00Z"        # F and G: the same for these two
CATCHES, CATCHES_LINE = .60, 1.5        # F: our chance of the under, and the smallest line
WIND, WIND_HOURS = 10 * 1.609344, (26, 18)    # G: the forecast in km/h, and how many hours before kickoff the look may be. The forecast is no older than the first of these
FLAG_START = "2027-01-01T08:00:00Z"     # H: games that start before this don't count
FLAG = .06                              # H: the simulator's own chance minus the one the price needs to break even, as in E
BANDS = ((.06, .10), (.10, .15), (.15, 1.01))          # H: shown apart, never judged apart
US = ("draftkings", "fanduel", "betmgm", "caesars", "fanatics", "betrivers", "hardrock")          # D: books that take bets in the US


def entry(group, page, row, b, fair, model, code, **more):
    """One bet. `b` is as in lines.py: [book, side, line, price, chance, gain, read at, edge, corrected chance, corrected edge]."""
    return {"group": group, "rules": RULES, "league": page["league"], "season": page["season"], "game": page["game"], "espn": page["espn"], "kickoff": page["kickoff"], "player": row["player"], "name": row["name"], "team": row["team"],
            "stat": row["stat"], "side": b[1], "line": b[2], "book": b[0], "price": b[3], "at": b[6], "chance": b[4], "fair": round(fair, 4), "gain": b[5], "edge": b[7], "corrected": b[8], "corrected_edge": b[9],
            "model": model, "code": code, "close": None, "result": None, "units": None, **more}


def one_each(found, log, key):
    """The best bet of each player who isn't in the log for that group and game yet."""
    best = {}
    taken = {(x["group"], x["game"], x["player"]) for x in log}
    for x in found:
        if (x["group"], x["game"], x["player"]) not in taken and (x["player"] not in best or key(x) > key(best[x["player"]])):
            best[x["player"]] = x
    return [best[k] for k in sorted(best)]


def opened(page, at, log, code):
    """Groups A and C: opening bets made at this look."""
    found = []
    for row in page["props"]:
        b = row.get("bet")
        if not b or b[6] != at or utc(at) < utc(START):
            continue
        over = row["books"][b[0]]["open"][2]
        fair = over if b[1] == "over" else 1 - over
        if page["league"] == "nba" and b[9] is not None and b[9] >= OPENER_EDGE:
            found.append(entry("A", page, row, b, fair, row.get("model") or page["ours"].get("props_model"), code))
        if page["league"] == "nfl" and row["stat"] in UNDER_STATS and b[1] == "under" and b[4] >= UNDER_CHANCE:
            found.append(entry("C", page, row, b, fair, row.get("model") or page["ours"].get("props_model"), code))
    return one_each(found, log, (lambda x: x["corrected_edge"]) if page["league"] == "nba" else lambda x: x["chance"] - x["fair"])


def catches(page, at, log, code):
    """Group F: unders on catches at DraftKings' first price, whichever bet the page itself shows. `best` is the best US price for that line at the same look."""
    found = []
    for row in page["props"]:
        b = row["books"].get("draftkings")
        if page["league"] != "nfl" or row["stat"] != "REC" or not b or b.get("early") or b["open"][0] != at or utc(at) < utc(WEEK_18):
            continue
        _, line, fair, ours, over, under = b["open"]
        if line < CATCHES_LINE or ours is None or 1 - ours < CATCHES:
            continue
        mine, push = ours_at(row, line)
        chance = 1 - mine
        less = None if (trust := page["trust"].get("REC", page["trust"].get("props"))) is None else corrected(1 - fair, chance, trust)
        same = [(k, v["open"][5]) for k, v in row["books"].items() if k in US and v["open"][0] == at and v["open"][1] == line]
        best = max(same, key=lambda x: -implied(x[1]))
        bet = ["draftkings", "under", line, under, round(chance, 4), round(expected_value(under, chance, push), 4), at, round(chance - implied(under), 4), None if less is None else round(less, 4), None if less is None else round(less - implied(under), 4)]
        found.append(entry("F", page, row, bet, 1 - fair, row.get("model") or page["ours"].get("props_model"), code, best=list(best)))
    return one_each(found, log, lambda x: x["chance"])


def windy(page, sim, prices, log, code):
    """Group G: the under on a windy game's total, at the first look about a day ahead, at the highest line of the US books and the best price for it."""
    air, at = sim["meta"].get("weather"), utc(prices["at"])
    left = lambda t: (utc(page["kickoff"]) - utc(t)).total_seconds() / 3600
    if page["league"] != "nfl" or at < utc(WEEK_18) or not WIND_HOURS[1] <= left(prices["at"]) <= WIND_HOURS[0] or any(x["group"] == "G" and x["game"] == page["game"] for x in log):
        return []
    if sim["meta"].get("roof") != "outdoor" or not air or not utc(air["at"]) <= at or left(air["at"]) > WIND_HOURS[0] or air["wind_kmh"] < WIND:
        return []
    sold = [r for r in usable(prices.get("game", {}).get("TOTAL", []), "TOTAL") if r[0] in US]
    if not sold:
        return []
    book, line, over, under = max(sold, key=lambda r: (r[1], -implied(r[3])))
    bet = [book, "under", line, under, None, None, prices["at"], None, None, None]          # the wind is the reason, not our own number
    return [entry("G", page, {"player": "", "name": None, "team": None, "stat": "TOTAL"}, bet, no_vig(under, over), None, code, wind=air["wind_kmh"], forecast=air["at"])]


def chance_over(dist, line):
    """(chance of over given no push, chance of a push) from a simulator file's {from, n}: how many simulations gave each value."""
    total = sum(dist["n"])
    over = sum(n for k, n in enumerate(dist["n"], dist["from"]) if k > line)
    push = sum(n for k, n in enumerate(dist["n"], dist["from"]) if k == line)
    return (over / (total - push), push / total) if total > push else None


def after_news(page, sim, updates, prices, log, looked, trust, code):
    """Group B: teammates' overs at the first look at the books after the simulator has run again without a regular who was just ruled out.

    updates: the game's reruns, oldest first, each with `at` and the news behind it in `why` (news/effects.py). A routine run isn't one of them.
    looked: {game and news id: ...} already acted on, which this adds to."""
    out = []
    side = {sim["meta"][s]["abbr"]: s for s in ("home", "away")}
    usual = {(o["team"], o["name"]): o.get("minutes") or 0 for o in sim["meta"].get("out") or []}
    for ran, c in ((u["at"], c) for u in updates for c in u["why"]):
        s = side.get(c["team"])
        key = f"{page['game']} {c['id']}"          # one absence can touch two games
        if key in looked or s is None or c["to"] not in AWAY or c["from"] in AWAY or utc(c["seen"]) < utc(START):
            continue
        if not utc(c["seen"]) <= utc(ran) <= utc(sim["meta"]["as_of"]) < utc(prices["at"]) < utc(page["kickoff"]):
            continue
        if usual.get((s, c["name"]), 0) < NEWS_MINUTES:
            continue
        if (utc(prices["at"]) - utc(ran)).total_seconds() > LATE:
            looked[key] = {"game": page["game"], "name": c["name"], "at": prices["at"], "late": True}
            continue
        found, sold = [], 0
        for p in sim["players"]:
            if p["team"] != s:
                continue
            for stat in NEWS_STATS:
                for book, line, over, under in usable(prices["players"].get(p["id"], {}).get(stat, []), stat):
                    got = chance_over(p["stats"][stat], line) if stat in p["stats"] else None
                    if not got:
                        continue
                    sold += 1
                    gain = expected_value(over, *got)
                    if gain >= NEWS_GAIN:
                        fair = no_vig(over, under)
                        less = None if trust is None else corrected(fair, got[0], trust)
                        b = [book, "over", line, over, round(got[0], 4), round(gain, 4), prices["at"], round(got[0] - implied(over), 4), None if less is None else round(less, 4), None if less is None else round(less - implied(over), 4)]
                        row = {"player": p["id"], "name": p["name"], "team": c["team"], "stat": stat}
                        found.append(entry("B", page, row, b, fair, sim["meta"]["versions"]["code"], code, news={k: c.get(k) for k in ("id", "player", "name", "to", "at", "seen")} | {"ran": ran}))
        made = one_each(found, [*log, *out], lambda x: x["gain"])
        looked[key] = {"game": page["game"], "name": c["name"], "at": prices["at"], "prices": sold, "bets": len(made)}      # no bet is an answer too
        out += made
    return out


def daily(page, picks, prices, listed, code):
    """Group D: the simulator's daily ten (data/picks), each prop at the first look after it was on the list, at the best US price for exactly that line.

    picks: the day's file. listed: {game and player: ...} already decided, which this adds to. One a player and game, the first one listed; where
    no US book has that line it is written off, not bet at another line. While no US book has the stat at all it waits."""
    out = []
    if utc(prices["at"]) < utc(LIST_START) or utc(prices["at"]) <= utc(picks["saved"]):
        return out
    for x in picks["rows"]:
        key = f"{page['game']} {x['player']}"
        if x["game"] != page["game"] or key in listed:
            continue
        sold = [r for r in usable(prices["players"].get(x["player"], {}).get(x["stat"], []), x["stat"]) if r[0] in US]
        if not sold:
            continue
        side = "over" if x["over"] else "under"
        same = [(b, line, *((over, under) if x["over"] else (under, over))) for b, line, over, under in sold if line == x["line"]]
        listed[key] = {"game": page["game"], "name": x["name"], "stat": x["stat"], "side": side, "line": x["line"], "at": prices["at"], "books": len(sold), "same": len(same)}
        if not same:
            continue
        book, line, price, other = max(same, key=lambda r: -implied(r[2]))
        win, push = x["win"] / (x["win"] + x["lose"]), max(0.0, 1 - x["win"] - x["lose"])
        b = [book, side, line, price, round(x["sim"], 4), round(expected_value(price, x["sim"], push), 4), prices["at"], round(x["sim"] - implied(price), 4), round(win, 4), round(win - implied(price), 4)]
        out.append(entry("D", page, x, b, no_vig(price, other), None, code, listed={"rank": x["rank"], "as_of": x["as_of"], "saved": picks["saved"], "price": x["price"]}))
    return out


def flagged(page, saved, prices, log, code):
    """Group H: every player prop whose edge reaches FLAG, at the first look at the books where it does, at the best US price for exactly the pick's line.

    saved: the game's picks as the last run left them (picks/README.md). One a player and stat, the first time only."""
    at, out = utc(prices["at"]), []
    if saved["how"] != "live" or utc(page["kickoff"]) < utc(FLAG_START) or not utc(saved["saved"]) < at < utc(page["kickoff"]):
        return out
    taken = {(x["player"], x["stat"]) for x in log if x["group"] == "H" and x["game"] == page["game"]}
    waits = saved.get("waiting")          # the news a projection still waited on; None when the picks don't say
    for x in rows_of(saved):
        if x["kind"] != "prop" or None in (x["sim"], x["win"], x["lose"], x["line"]) or x["side"] not in ("over", "under") or (x["player"], x["stat"]) in taken:
            continue
        sold = usable(prices["players"].get(x["player"], {}).get(x["stat"], []), x["stat"])
        same = [(b, *((over, under) if x["side"] == "over" else (under, over))) for b, line, over, under in sold if b in US and line == x["line"]]
        if not same:
            continue
        book, price, other = max(same, key=lambda r: -implied(r[1]))
        edge = round(x["sim"] - implied(price), 4)
        if edge < FLAG:
            continue
        win, push = x["win"] / (x["win"] + x["lose"]), max(0.0, 1 - x["win"] - x["lose"])
        b = [book, x["side"], x["line"], price, round(x["sim"], 4), round((1 - push) * (x["sim"] / implied(price) - 1), 4), prices["at"], edge, round(win, 4), round(win - implied(price), 4)]
        out.append(entry("H", page, x, b, no_vig(price, other), saved["model"]["code"], code, as_of=saved["as_of"], waiting=waits.get(x["player"], []) if waits is not None else None))
    return out


def judge(book, at):
    """Group H's one answer, written into the log at the first save that fills NEED. It is never worked out again, whatever settles or is corrected later."""
    some = [x for x in book["bets"] if x["group"] == "H" and x["close"] and x["close"]["ok"] and isinstance(x["result"], (int, float))]
    games = len({x["game"] for x in some})
    if "judged" in book or len(some) < NEED["H"]["bets"] or games < NEED["H"]["games"]:
        return False
    total, half = record.spread([x["close"]["gain"] for x in some], [x["game"] for x in some])
    book["judged"] = {"at": at, "bets": len(some), "games": games, "value": round(total / len(some), 4), "value_range": [round((total - half) / len(some), 4), round((total + half) / len(some), 4)], "beats": total > half}
    return True


def split_up(bets):
    """Group H by size of the edge, by whether the projection still waited on news, and by Eastern day, for the page: closed bets, their value, how many beat the close, and what the settled ones returned."""
    def total(some):
        closed = [x["close"]["gain"] for x in some if x["close"] and x["close"]["ok"] and x["result"] != "void"]
        done = [x["units"] for x in some if isinstance(x["result"], (int, float))]
        return {"bets": len(some), "scored": len(closed), "value": round(sum(closed) / len(closed), 4) if closed else None, "beat": sum(v > 0 for v in closed), "graded": len(done), "units": round(sum(done), 2)}
    days = {}
    for x in bets:
        days.setdefault(record.day(x), []).append(x)
    return {"bands": [[low, total([x for x in bets if low <= x["edge"] < high])] for low, high in BANDS],
            "waiting": total([x for x in bets if x.get("waiting")]), "settled": total([x for x in bets if x.get("waiting") == []]), "days": [[d, total(days[d])] for d in sorted(days)]}


def worth(league, stat, rows, line, side, price, at, kickoff):
    """What a bet is worth at the newest prices, or None when they are too early to be the last ones."""
    if not 0 < utc(kickoff).timestamp() - utc(at).timestamp() <= FRESH:
        return None
    x = close(league, stat, rows, line, side, price, at, kickoff)
    return x if x["chance"] is not None else None


def follow(log, page, prices):
    """Fills in the closing value of this game's bets. The last look before the start stays. Returns True when something changed."""
    changed = False
    for x in log:
        if x["game"] == page["game"] and x["result"] is None:
            x["kickoff"] = page["kickoff"]
            now = worth(x["league"], x["stat"], prices["players"].get(x["player"], {}).get(x["stat"], []), x["line"], x["side"], x["price"], prices["at"], page["kickoff"])
            if now and now != x["close"]:
                x["close"], changed = now, True
    return changed


def settle(log, found):
    """Fills in results, except those of group E, which come with its bets (picked.py). `found` can have a game again, after a stat correction."""
    changed = False
    for x in log:
        if x["group"] != "E" and (x["game"], "", "TOTAL") in found and x["result"] != (y := found.get((x["game"], x["player"], x["stat"]), "void")):
            x["result"], x["units"], changed = y, 0.0 if y == "void" else round(record.units([None, x["side"], x["line"], x["price"]], x["stat"], y), 3), True
    return changed


def build(log, looked, listed=None, judged=None):
    """Totals by group for record.json. `value` is the answer: the average profit per unit if the closing prices were right, voids left out."""
    out = {}
    for g, need in NEED.items():
        bets = [x for x in log if x["group"] == g]
        done = [x for x in bets if isinstance(x["result"], (int, float))]
        scored = [x for x in done if x["close"] and x["close"]["ok"]]
        total, half = record.spread([x["close"]["gain"] for x in scored], [x["game"] for x in scored])
        units, wide = record.spread([x["units"] for x in done], [x["game"] for x in done])
        n, k = len(scored), len(done)
        have = {"games": len({x["game"] for x in scored}), "bets": n, "graded": k, "news": len({x["news"]["id"] for x in scored if x.get("news")})}
        out[g] = {"bets": len(bets), "graded": k, "scored": n, "games": have["games"], "need": need, **({"beat": sum(x["close"]["gain"] > 0 for x in scored)} if g == "H" else {}), "enough": all(have.get(q, 0) >= v for q, v in need.items() if q != "season") and "season" not in need,
                  "value": round(total / n, 4) if n else None, "value_range": [round((total - half) / n, 4), round((total + half) / n, 4)] if half is not None else None,
                  "units": round(units, 2), "units_range": [round(units - wide, 2), round(units + wide, 2)] if wide is not None else None, **({"news": have["news"], "news_seen": sum(not x.get("late") for x in looked.values())} if g == "B" else {})}
    out["H"] |= {"look": judged, **split_up([x for x in log if x["group"] == "H"])}
    out["D"] |= {"listed": len(listed or {}), "no_price": sum(not x["same"] for x in (listed or {}).values())}
    return out
