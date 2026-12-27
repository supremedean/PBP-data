"""The daily tracking: our openers against the books' openers, their closing lines, the results, and whether betting the openers paid.

Only lines the books opened after ours was saved count. The marks for a bet, an expected profit of 0, 3 and 6%, were fixed on 2026-12-27
before any result, so nobody can pick the best one afterwards. Every bet is 1 unit at the first price seen, one bet for each line.
"""
import math

from sim.timeutil import EASTERN, utc

from .lines import GAME, over_by, won

MARKS = (0.0, 0.03, 0.06)
RECENT = 200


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
            "brier": {"ours": average([a for a, _ in brier]), "books": average([b for _, b in brier]), "n": len(brier)} if brier else None, "bets": paid(bets)}


def build(pages):
    """record.json of a league."""
    found, early, recent = [], 0, []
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
    days, stats = sorted({d for d, *_ in found}, reverse=True), [s for s in dict.fromkeys(s for _, _, s, _ in found)]
    recent.sort(key=lambda x: (x["day"], x["bet"][5]), reverse=True)
    return {"schema": 1, "marks": [f"{m:.0%}" for m in MARKS], "early": early, "games": len({g for _, g, _, _ in found}),
            "all": {"game": of(lambda d, s: s in GAME), "props": of(lambda d, s: s not in GAME)}, "stats": {s: of(lambda d, x: x == s) for s in stats},
            "days": [{"day": k, "game": of(lambda d, s: d == k and s in GAME), "props": of(lambda d, s: d == k and s not in GAME)} for k in days], "bets": recent[:RECENT]}
