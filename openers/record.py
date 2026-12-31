"""The daily tracking: our openers against the books' openers, their closing lines, the results, and whether betting the openers paid.

Only lines the books opened after ours was saved count. The marks for a bet, an expected profit of 0, 3 and 6%, were fixed on 2026-12-27
before any result, so nobody can pick the best one afterwards. Every bet is 1 unit at the first price seen, one bet for each line.
"""
import math

from sim.timeutil import EASTERN, iso, utc

from .lines import GAME, over_by, won

MARKS = (0.0, 0.03, 0.06)
RECENT = 200
EDGES = (0.0, 0.03, 0.06, 0.10, 0.15)      # our chance minus the one the price implies, in steps fixed on the same day
CORRECTED = (0.0, 0.01, 0.02, 0.03, 0.04)  # corrected edges, "or more", fixed on the same day too
TOP = (10, 25)
BET = ["day", "game", "player", "name", "stat", "side", "line", "book", "price", "chance", "gain", "edge", "result", "units", "corrected", "corrected_edge",
       "read_at", "model", "fair_open", "fair_close", "close_gain", "group"]


def day(page):
    return utc(page["kickoff"]).astimezone(EASTERN).date().isoformat()


def rows(page):
    """(player or None, stat, row) for every line of a game."""
    for stat, row in page["market"].items():
        yield None, stat, row
    for row in page["props"]:
        yield row["player"], row["stat"], row


def units(b, stat, actual):
    """Profit of a 1 unit bet."""
    w = won(stat, actual, b[2] or 0, b[1])
    return 0.0 if w is None else -1.0 if not w else b[3] / 100 if b[3] > 0 else 100 / -b[3]


def spread(values, games):
    """(sum, half the width of its 95% range with a game as one piece of evidence, or None)."""
    by = {}
    for v, g in zip(values, games):
        by[g] = by.get(g, 0.0) + v
    k, mean = len(by), sum(by.values()) / len(by) if by else 0
    return sum(values), 1.96 * math.sqrt(k / (k - 1) * sum((v - mean) ** 2 for v in by.values())) if k > 1 else None


def paid(bets):
    """{mark: result} of [(game, stat, bet, actual)]."""
    out = {}
    for mark in MARKS:
        some = [(g, units(b, s, y)) for g, s, b, y in bets if b[5] >= mark]
        total, half = spread([u for _, u in some], [g for g, _ in some])
        out[f"{mark:.0%}"] = {"n": len(some), "won": sum(u > 0 for _, u in some), "lost": sum(u < 0 for _, u in some), "push": sum(u == 0 for _, u in some), "units": round(total, 2),
                              "range": None if half is None else [round(total - half, 2), round(total + half, 2)]}
    return out


def said(bets, chance=4):
    """How often we said these bets would win against how often they did, pushes left out."""
    some = [(b[chance], w) for _, s, b, y in bets if (w := won(s, y, b[2] or 0, b[1])) is not None]
    return {"said": average([a for a, _ in some]), "hit": average([w for _, w in some])}


def by_edge(bets):
    """The bets split by how far our chance was above the one the price implies."""
    out = []
    for low, high in zip(EDGES, (*EDGES[1:], None)):
        some = [x for x in bets if x[2][7] >= low and (high is None or x[2][7] < high)]
        out.append({"from": low, "to": high, **paid(some)["0%"], **said(some)})
    return out


def by_corrected(bets):
    """The same bets by their corrected edge, or None where none has one."""
    bets = [x for x in bets if x[2][9] is not None]
    return [{"from": low, **paid(some)["0%"], **said(some, 8)} for low in CORRECTED for some in [[x for x in bets if x[2][9] >= low]]] if bets else None


def pick_top(pages, days):
    """Locks the day's biggest player prop edges once its first game has started: {day: {locked, bets: [[game, player, stat], ...]}}.

    One line a player, by expected profit at the opening price, from bets made before that first game. A day that is there stays as it is."""
    slates = {}
    for page in pages:
        slates.setdefault(day(page), []).append(page)
    for key, slate in slates.items():
        first = min(utc(p["kickoff"]) for p in slate)
        found = {}
        for page in slate:
            for r in page["props"]:
                b = r.get("bet")
                if b and utc(b[6]) < first and (r["player"] not in found or b[5] > found[r["player"]][0]):
                    found[r["player"]] = (b[5], [page["game"], r["player"], r["stat"]])
        if key not in days and found:
            best = sorted(found.values(), key=lambda x: (-x[0], x[1]))[:max(TOP)]
            days[key] = {"locked": iso(first), "bets": [x for _, x in best]}
    return days


def average(values):
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


def tally(found):
    """Totals of [(game, stat, row)]."""
    out, gap, theirs, near, moved, closer, brier, bets = {"lines": len(found)}, [], [], [], [], [], [], []
    for game, stat, r in found:
        o, c, y = r["open"], r["close"], r.get("result")
        if o[3] is not None:
            gap.append(abs(o[3] - o[2]))
        if stat != "ML":
            theirs.append(abs(o[1] - c[1]))
            near.append(abs(r["line"] - c[1]))
            if o[1] != c[1]:
                closer.append((game, int((c[1] > o[1]) == (r["line"] > o[1])) if r["line"] != o[1] else None))
            elif o[3] is not None and abs(c[2] - o[2]) >= .01:
                closer.append((game, int((c[2] > o[2]) == (o[3] > o[2]))))
        elif abs(c[2] - o[2]) >= .01:
            closer.append((game, int((c[2] > o[2]) == (o[3] > o[2]))))
        if isinstance(y, (int, float)):
            if stat != "ML":
                moved.append((abs(over_by(stat, y, r["line"])), abs(over_by(stat, y, o[1])), abs(over_by(stat, y, c[1]))))
            hit = won(stat, y, o[1] or 0, "over")
            if hit is not None and o[3] is not None:
                brier.append(((o[3] - hit) ** 2, (o[2] - hit) ** 2))
            if r.get("bet"):
                bets.append((game, stat, r["bet"], y))
    toward = [x for _, x in closer if x is not None]
    return {**out, "graded": len(moved) if moved else len(brier), "chance_gap": average(gap), "open_to_close": average(theirs), "ours_to_close": average(near),
            "moved": len(toward), "toward_us": average(toward), "miss": dict(zip(("ours", "open", "close"), (average(x) for x in zip(*moved)))) if moved else None,
            "brier": {"ours": average([a for a, _ in brier]), "books": average([b for _, b in brier]), "n": len(brier)} if brier else None, "bets": paid(bets), "edges": by_edge(bets), "corrected": by_corrected(bets)}


def top(pages, days):
    """Results of the locked lists: totals for the 10 and the 25 biggest, and every list."""
    lines = {(p["game"], who, stat): r for p in pages for who, stat, r in rows(p)}
    bets, lists = {n: [] for n in TOP}, []
    for key in sorted(days, reverse=True):
        shown = []
        for rank, (game, who, stat) in enumerate(days[key]["bets"], 1):
            r = lines.get((game, who, stat))
            if not r:
                continue
            y = r.get("result")
            shown.append({"rank": rank, "game": game, "player": who, "name": r.get("name"), "stat": stat, "bet": r["bet"], "close": r["close"][1:3], "result": y,
                          "units": None if y is None else 0.0 if y == "void" else round(units(r["bet"], stat, y), 3)})
            if isinstance(y, (int, float)):
                for n in TOP:
                    if rank <= n:
                        bets[n].append((game, stat, r["bet"], y))
        lists.append({"day": key, "locked": days[key]["locked"], "bets": shown})
    return {**{str(n): {**paid(b)["0%"], **said(b)} for n, b in bets.items()}, "days": lists}


def ledger(pages, log=()):
    """{month: every graded bet of its games}, small enough for a page to filter. `log` has the bets of the three groups (log.py)."""
    out, group = {}, {(x["game"], x["player"], x["stat"], x["at"]): x["group"] for x in log}
    for page in sorted(pages, key=lambda p: (p["kickoff"], p["game"])):
        for who, stat, r in rows(page):
            b, y = r.get("bet"), r.get("result")
            if b and y is not None and not any(x.get("early") for x in r["books"].values()):
                out.setdefault(day(page)[:7], []).append([day(page), page["game"], who, r.get("name"), stat, b[1], b[2], b[0], b[3], b[4], b[5], b[7], y, 0.0 if y == "void" else round(units(b, stat, y), 3), b[8], b[9],
                                                            b[6], r.get("model") or page["ours"].get("props_model" if who else "model"), fair_open(r), *worth(r), group.get((page["game"], who, stat, b[6]))])
    return out


def fair_open(row):
    """The chance of our side by the book we bet at, its cut removed."""
    b, over = row["bet"], (row["books"].get(row["bet"][0]) or {}).get("open")
    return None if not over else over[2] if b[1] == "over" else round(1 - over[2], 4)


def worth(row):
    """(fair chance of our side at the close, expected profit at our price), or nothing when the last prices weren't good enough to say."""
    x = row.get("worth")
    return (x["chance"], x["gain"]) if x and x["ok"] else (None, None)


def reworked(pages):
    """Our lines after major news against the ones they replaced, on lines both had. None before the first."""
    now, before, games = [], [], set()
    for page in pages:
        old = {(who, stat): r for who, stat, r in rows(page["versions"][0])} if page.get("versions") else {}
        old |= {(r["player"], r["stat"]): r["was"][0] for r in page["props"] if r.get("was") and (r["player"], r["stat"]) not in old}
        for who, stat, r in rows(page):
            o = old.get((who, stat))
            if o and r.get("open") and o.get("open") and not any(b.get("early") for x in (r, o) for b in x["books"].values()):
                now.append((page["game"], stat, r))
                before.append((page["game"], stat, o))
                games.add(page["game"])
    split = lambda found: {"game": tally([x for x in found if x[1] in GAME]), "props": tally([x for x in found if x[1] not in GAME])}
    return {"games": len(games), "after": split(now), "before": split(before)} if games else None


def by_book(found):
    """Each book's own opener against our line, on the lines that book had: [{book, game, props}], or None where nothing is graded.

    Books don't all sell the same lines, so one book's miss says nothing next to another's. Only `lead`, from the same lines, compares."""
    def one(rows):
        graded = [(g, s, r["line"], x, r["result"]) for g, s, r, x in rows if isinstance(r.get("result"), (int, float))]
        miss = [(g, *(abs(over_by(s, y, line)) for line in (ours, x["open"][1], x["close"][1]))) for g, s, ours, x, y in graded if s != "ML"]
        chance = [((x["open"][3] - hit) ** 2, (x["open"][2] - hit) ** 2) for _, s, _, x, y in graded
                  if x["open"][3] is not None and (hit := won(s, y, x["open"][1] or 0, "over")) is not None]
        if not miss:
            return None
        total, half = spread([book - ours for _, ours, book, _ in miss], [m[0] for m in miss])
        lead = [round(x / len(miss), 4) for x in (total, total - half, total + half)] if half is not None else [round(total / len(miss), 4), None, None]
        return {"lines": len(rows), "graded": len(miss), "games": len({m[0] for m in miss}), "miss": dict(zip(("ours", "open", "close"), (average(x) for x in list(zip(*miss))[1:]))),
                "lead": lead, "brier": {"ours": average([a for a, _ in chance]), "book": average([b for _, b in chance]), "n": len(chance)} if chance else None}
    books = {}
    for game, stat, r in found:
        for name, x in r["books"].items():
            if x.get("open"):
                books.setdefault(name, {"game": [], "props": []})["game" if stat in GAME else "props"].append((game, stat, r, x))
    out = [{"book": name, **{k: one(v) for k, v in books[name].items()}} for name in sorted(books)]
    return [x for x in out if x["game"] or x["props"]]


def build(pages, days=None):
    """record.json of a league, without the forward log. `days` is what pick_top locked."""
    pages, found, early, recent = list(pages), [], 0, []
    for page in pages:
        for who, stat, r in rows(page):
            if not r.get("open"):
                continue
            if any(b.get("early") for b in r["books"].values()):
                early += 1
                continue
            found.append((day(page), page["game"], stat, r))
            if r.get("bet") and "result" in r:
                y = r["result"]
                recent.append({"day": day(page), "game": page["game"], "player": who, "name": r.get("name"), "stat": stat, "bet": r["bet"], "close": r["close"][1:3], "result": y,
                               "units": 0.0 if y == "void" else round(units(r["bet"], stat, y), 3)})
    of = lambda keep: tally([(g, s, r) for d, g, s, r in found if keep(d, s)])
    dates, stats = sorted({d for d, *_ in found}, reverse=True), [s for s in dict.fromkeys(s for _, _, s, _ in found)]
    recent.sort(key=lambda x: (x["day"], x["bet"][5]), reverse=True)
    return {"schema": 1, "marks": [f"{m:.0%}" for m in MARKS], "early": early, "bet_files": [f"bets/{m}.json" for m in sorted(ledger(pages))], "games": len({g for _, g, _, _ in found}),
            "all": {"game": of(lambda d, s: s in GAME), "props": of(lambda d, s: s not in GAME)}, "stats": {s: of(lambda d, x: x == s) for s in stats},
            "days": [{"day": k, "game": of(lambda d, s: d == k and s in GAME), "props": of(lambda d, s: d == k and s not in GAME)} for k in dates], "top": top(pages, days or {}), "reworked": reworked(pages), "by_book": by_book([x[1:] for x in found]), "bets": recent[:RECENT]}
