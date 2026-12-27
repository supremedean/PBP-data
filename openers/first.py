"""First basket: our chance for each likely starter against the books' prices. Kept apart from the other props, because books sell only the yes side of it.

A page's `first` is a list of rows like those in lines.py, but without a line or a ladder: `over` is his chance of the first basket if he starts, and `starts` his
chance to start. Books refund a player who doesn't start, so that is a "void". READs and bets have the shape they have in lines.py, with a null line and under.

A book's cut can only be seen from its whole list, which should add up to 1. A list of fewer than ten players uses CUT, DraftKings' average on 427 games of 2026-27.
The marks were fixed on 2026-12-27 before any result. On past prices only bets with 20% or more looked promising, about 100 of them, and that is what this follows.
"""
from oddsdb.probability import expected_value, implied
from pricerun.combine import odds

from .record import average, day, spread

STAT = "FIRST_BASKET"
MARKS = (0.0, 0.10, 0.20)
CUT, WHOLE = 1.17, 10
RECENT = 200


def sold(players):
    """{book: {player id: yes price}} from a price file's players."""
    out = {}
    for who, stats in players.items():
        for book, _, yes, *_ in stats.get(STAT, []):
            if odds(yes):
                out.setdefault(book, {})[who] = yes
    return out


def look(rows, books, at, ours_at, last):
    """Adds one look at the books to a game's rows. The first look at which any book has a player makes his bet. Returns True when something was written."""
    if not books:
        return False
    fair = {b: {who: implied(price) / (sum(map(implied, sells.values())) if len(sells) >= WHOLE else CUT) for who, price in sells.items()} for b, sells in books.items()}
    changed, early = False, at <= ours_at
    for row in rows:
        mine = {b: sells[row["player"]] for b, sells in books.items() if row["player"] in sells}
        if not mine:
            continue
        first, known = not row["books"], row["books"]
        for b, price in mine.items():
            now = [at, None, round(fair[b][row["player"]], 4), row["over"], price, None]
            if b not in known:
                known[b] = {"open": now, "close": now, **({"early": True} if early else {})}
                changed = True
            elif last and known[b]["close"][4:] != now[4:]:
                known[b]["close"] = now
                changed = True
        read = lambda which: [at, None, round(sum(x[which][2] for x in known.values()) / len(known), 4), row["over"], len(known)]
        if first:
            row["open"] = read("open")
            gain, b = max((expected_value(price, row["over"], 0), b) for b, price in mine.items())
            row["bet"] = None if early or gain <= 0 else [b, "over", None, mine[b], row["over"], round(gain, 4), at, round(row["over"] - implied(mine[b]), 4), None, None]
        if first or changed:
            row["close"] = read("close")
    return changed


def units(bet, result):
    return 0.0 if result == "void" else -1.0 if not result else bet[3] / 100 if bet[3] > 0 else 100 / -bet[3]


def total(bets):
    """Totals of [(game, row)] that have a bet and a result."""
    live = [(g, r) for g, r in bets if r["result"] != "void"]
    won, half = spread([units(r["bet"], r["result"]) for _, r in live], [g for g, _ in live])
    reads = [r["books"][r["bet"][0]] for _, r in live]
    moves = [int(x["close"][2] > x["open"][2]) for x in reads if x["close"][2] != x["open"][2]]
    return {"n": len(live), "void": len(bets) - len(live), "won": sum(r["result"] for _, r in live), "said": average([r["over"] for _, r in live]), "hit": average([r["result"] for _, r in live]), "units": round(won, 2),
            "range": None if half is None else [round(won - half, 2), round(won + half, 2)], "moved": len(moves), "toward_us": average(moves),
            # What the same bets would earn on average if the closing price, with the cut out, were right.
            "at_close": average([expected_value(r["bet"][3], x["close"][2], 0) for (_, r), x in zip(live, reads)])}


def build(pages):
    """record.json's `first_basket`, or None before the first result."""
    done, brier, games = [], [], set()
    for page in pages:
        for r in page.get("first", []):
            if r.get("open") and r.get("result") is not None and not any(b.get("early") for b in r["books"].values()):
                done.append((page, r))
                games.add(page["game"])
                if r["result"] != "void":
                    brier.append(((r["over"] - r["result"]) ** 2, (r["open"][2] - r["result"]) ** 2))
    if not done:
        return None
    bets = [(p["game"], r) for p, r in done if r["bet"]]
    at = lambda some: {f"{m:.0%}": total([x for x in some if x[1]["bet"][5] >= m]) for m in MARKS}
    recent = [{"day": day(p), "game": p["game"], "player": r["player"], "name": r["name"], "bet": r["bet"], "result": r["result"], "units": round(units(r["bet"], r["result"]), 3)} for p, r in done if r["bet"]]
    recent.sort(key=lambda x: (x["day"], x["bet"][5]), reverse=True)
    return {"games": len(games), "marks": [f"{m:.0%}" for m in MARKS], "brier": {"ours": average([a for a, _ in brier]), "books": average([b for _, b in brier]), "n": len(brier)}, "bets": at(bets),
            "books": {b: at([x for x in bets if x[1]["bet"][0] == b]) for b in sorted({r["bet"][0] for _, r in bets})}, "recent": recent[:RECENT]}
