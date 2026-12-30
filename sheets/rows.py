"""One game's rows: every prop and game line with all that is tracked about it, and the simulator's picks. No files are written here.

Players have an ESPN id in the odds database and all NBA files, a league id in all NFL files, and only a name when the odds database couldn't match
them. So a player is his name within the game, and two spellings are one player when they share an id.
"""
from datetime import datetime
from itertools import groupby

import polars as pl

from oddsdb import archive, registry
from oddsdb.db import OPEN
from oddsdb.probability import implied, no_vig
from openers.lines import ours_at, together
from openers.record import units
from pricerun.combine import SHAPES
from sim.ingest.ids import normalize
from sim.timeutil import EASTERN, utc

GAME = ("SPREAD", "TOTAL", "ML")
KINDS = {"spread": "SPREAD", "total": "TOTAL", "winner": "ML", "first_td": "FIRST_TD", "first_basket": "FIRST_BASKET", "double_double": "DOUBLE_DOUBLE"}
SIDES = (("over", "under"), ("home", "away"), ("yes", "no"))
PRICES = """SELECT b.key AS book, m.key AS market, p.espn_id AS player, coalesce(p.name, n.name) AS name, s.id AS selection, s.side, t.line, t.price, t.status, t.seen_at
    FROM selection s JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id JOIN book b ON b.id = s.book_id JOIN tick t ON t.selection_id = s.id
    LEFT JOIN player_ref n ON n.id = s.player_ref_id LEFT JOIN player p ON p.id = n.player_id
    WHERE s.event_ref_id = ? AND w.period = 'game' AND w.alternate = 0 AND m.kind <> 'team' AND t.seen_at < ? ORDER BY t.seen_at"""


def eastern(at):
    return (datetime.fromtimestamp(at, EASTERN) if isinstance(at, (int, float)) else utc(at).astimezone(EASTERN)) if at else None


def _saved(db, home, ref, start):
    """This game's main prices before its start, oldest first, from the database or from its archive once they have left it."""
    found = [dict(r) for r in db.execute(PRICES, (ref, start))]
    row = None if found else db.execute("SELECT file FROM archive WHERE event_ref_id=?", (ref,)).fetchone()
    if row and (home / row["file"]).exists():
        t = archive._read(home / row["file"]).filter((pl.col("period") == "game") & ~pl.col("alternate") & (pl.col("market") != "TEAM_TOTAL") & (pl.col("seen_at") < start)).sort("seen_at")
        found = [{"book": r["book"], "market": r["market"], "player": r["player_espn_id"], "name": r["source_player"], "selection": (r["raw_market"], r["slot"]), "side": r["side"], "line": r["line"],
                  "price": r["price"], "status": r["status"], "seen_at": r["seen_at"]} for r in t.iter_rows(named=True)]
    return found


def first_last(found):
    """{(player id, name, market): {book: [first, last]}}, each [time, line, price, other price] of a moment when the book offered both sides at one line,
    or of its one side when it never offered two. A spread's line is the home team's."""
    out, offers = {}, {}
    for at, group in groupby(found, key=lambda r: r["seen_at"]):
        touched = {}
        for r in group:
            pair = next((p for p in SIDES if r["side"] in p), None)
            if not pair:
                continue
            line = None if r["line"] is None else -r["line"] / 100 if r["market"] == "SPREAD" and r["side"] == "away" else r["line"] / 100
            key = ((r["player"], r["name"], r["market"]), r["book"])
            touched[key] = offers.setdefault(key, [None, None])
            touched[key][pair.index(r["side"])] = (line, r["price"]) if r["status"] == OPEN and r["price"] is not None else None
        for (key, book), (a, b) in touched.items():
            if not a and not b:
                continue
            two = bool(a and b and a[0] == b[0])
            read = [at, a[0], a[1], b[1] if two else None] if a else [at, b[0], None, b[1]]
            books = out.setdefault(key, {})
            if book not in books or two and None in books[book][0][2:]:
                books[book] = [read, read]
            elif two or None in books[book][1][2:]:
                books[book][1] = read
    return out


def _middle(books, stat, league, which):
    """[line, fair chance of the over] over the books' first or last prices, or None."""
    reads = [(b, x[which][1], x[which][2], x[which][3]) for b, x in books.items() if x[which][2] is not None and x[which][3] is not None and (stat == "ML" or x[which][1] is not None)]
    found = together(reads, stat, SHAPES.get(league, {}).get(stat))
    return list(found[:2]) if found else None


def _pick(row, page, results):
    done = results.get((page["game"], row["id"]), {})
    num = lambda k: float(done[k]) if done.get(k) not in (None, "") else None
    side, price, book = row["side"], row["price"], row["book"]
    sim, even = row["sim"], .5 if row["kind"] in ("prop", "spread", "total") else None
    against = book if book is not None else even
    clean = row["win"] / (row["win"] + row["lose"]) if row["win"] is not None and row["win"] + row["lose"] > 0 else None
    return {"id": row["id"], "kind": row["kind"], "stat": KINDS.get(row["kind"], row["stat"]), "name": row["name"] or "", "team": row["team"] or "", "side": side,
            "line": row["line"], "home_line": -row["line"] if row["kind"] == "spread" and side == "away" else row["line"], "price": price, "price_from": "DraftKings" if price is not None else None,
            "sim": sim, "book": book, "edge": None if sim is None or against is None else sim - against, "adjusted": clean, "edge_price": None if price is None or clean is None else clean - implied(price),
            "mean": row["mean"], "rank": row["rank"], "day_rank": None, "how": page["how"], "as_of": page["as_of"], "first_line": (row["first"] or [None, None])[1],
            "actual": num("actual"), "result": done.get("result") or None, "returned": num("returned")}


def best(books, pick):
    """(price, book) of the best last price for this pick at its own line."""
    i = 0 if pick["side"] in ("over", "home", "yes") else 1
    found = [(x[1][2 + i], b) for b, x in books.items() if x[1][2 + i] is not None and (pick["stat"] == "ML" or x[1][1] == pick["home_line"] or pick["side"] == "yes")]
    return min(found, default=(None, None), key=lambda f: implied(f[0]))


def fair(books, pick):
    """The average chance of this pick, cut removed, at the books that last had its own line with both prices. None without one."""
    reads = [x[1] for x in books.values() if None not in x[1][2:] and (pick["stat"] == "ML" or x[1][1] == pick["home_line"])]
    if not reads or pick["side"] == "yes":
        return None
    over = sum(no_vig(r[2], r[3]) for r in reads) / len(reads)
    return over if pick["side"] in ("over", "home") else 1 - over


def attach(rows, spelled, opener, lines, aliases, at):
    """Puts the app's first and last line on the rows that have our opening line. Returns how many of its lines have none.

    lines: from aside.first_last, aliases: {name as any book writes it, normalized: ESPN id}, at: when the opener's props were saved."""
    ours, alone = {(r["name"] and normalize(r["name"]), r["stat"]): r for r in opener.get("props", [])}, 0
    for (stat, who), (first, last, up) in lines.items():
        name = normalize(who)
        if (name, stat) not in ours:
            name = spelled.get(aliases.get(name), name)
        r, row = ours.get((name, stat)), rows.get((name, stat))
        if not r or not row:
            alone += 1
            continue
        found = ours_at(r, first[1])
        row["pickem"] = {"first": first, "last": last, "up": up, "chance": found and round(found[0], 4), "before": utc(r.get("at") or at).timestamp() < first[0]}
    return alone


def game(league, espn, start, home, away, saved=None, opener=None, picks=None, prices=None, results=None, ranks=None, top=None, pickem=None):
    """{day, props, picks} for one game. `saved` is from `first_last`, the others are the files as they are.

    results: {(game, pick id): row of the results table}, ranks: {(game, pick id): place in the day's ten}, top: {(game, player, stat): place in the openers' 25},
    pickem: (lines, aliases) for attach."""
    results, ranks, top, spelled, rows = results or {}, ranks or {}, top or {}, {}, {}
    for player, name in [(r["player"], r["name"]) for r in (opener or {}).get("props", [])] + [(p, n) for p, n, _ in saved or {} if p]:
        spelled.setdefault(str(player), normalize(name))

    def at(name, stat, player=None):
        name = name or ""
        return rows.setdefault((spelled.get(str(player)) or normalize(name), stat), {"player": name, "team": "", "stat": stat, "books": {}})

    for (player, name, stat), books in (saved or {}).items():
        at(name, stat, player)["books"].update(books)
    for player, stat, r in [(None, k, v) for k, v in (opener or {}).get("market", {}).items()] + [(p["player"], p["stat"], p) for p in (opener or {}).get("props", [])]:
        row = at(r.get("name"), stat, player)
        row.update(player=r.get("name") or "", team=r.get("team") or "")
        ours = opener["ours"]
        row["ours"] = {k: r.get(k) for k in ("line", "over", "avg")} | {"at": ours["props_at"] if player else ours["at"], "open": r["open"], "close": r["close"], "bet": r["bet"],
                                                                 "early": bool(r.get("early") or (ours.get("props_early") if player else ours.get("early")) or any(b.get("early") for b in r["books"].values()))}
        if r.get("result") not in (None, "void"):
            row["actual"] = r["result"]
            if r["bet"]:
                row["ours"]["returned"] = units(r["bet"], stat, r["result"])
        elif r.get("result") == "void":
            row["void"] = True
        row["ours"]["top"] = top.get((opener["game"], str(player), stat))
        if not row["books"]:
            row["books"] = {b: [[utc(x[k][0]).timestamp(), x[k][1], *(x[k][4:6] if len(x[k]) > 4 else (None, None))] for k in ("open", "close")] for b, x in r["books"].items()}
    out = []
    if picks:
        for raw in picks["rows"]:
            raw = dict(zip(picks["columns"], raw))
            p = _pick(raw, picks, results)
            p["day_rank"] = ranks.get((picks["game"], raw["id"]))
            row = at(raw["name"] if p["stat"] not in GAME else "", p["stat"])
            row["team"] = row["team"] or (p["team"] if p["stat"] not in GAME else "")
            row["player"] = row["player"] or (p["name"] if p["stat"] not in GAME else "")
            if p["book"] is None and p["sim"] is not None and (chance := fair(row["books"], p)) is not None:
                p["book"], p["edge"] = chance, p["sim"] - chance
            if p["price"] is None and p["sim"] is not None:
                p["price"], p["price_from"] = best(row["books"], p)
                if p["price"] is not None:
                    p["price_from"] = registry.BOOKS.get(p["price_from"], p["price_from"])
                    p["edge_price"] = None if p["adjusted"] is None else p["adjusted"] - implied(p["price"])
                    if p["returned"] is None and p["result"] in ("won", "lost", "push"):
                        p["returned"] = {"lost": -1.0, "push": 0.0}.get(p["result"], p["price"] / 100 if p["price"] > 0 else 100 / -p["price"])
            row["sim"] = p
            if p["result"] == "void":
                row["void"] = True
            elif p["actual"] is not None:
                row.setdefault("actual", p["actual"])
            out.append(p)
    run = (prices or {}).get("last") or (prices or {}).get("paired")
    for r in (run or {}).get("rows", []):
        r = dict(zip(prices["columns"], r))
        at(r["name"], r["stat"])["prices"] = {k: r[k] for k in ("line", "over", "mean", "books")} | {"flags": ["{} {} {:g}".format(registry.BOOKS.get(f[0], f[0]), f[1], f[2]) for f in r["flags"]]}
    for r in (run or {}).get("yes", []):
        stat = r[5] if len(r) > 5 else "TD"
        at(r[1], stat)["prices"] = {"line": None, "over": r[4] if r[4] is not None else r[2], "mean": None, "books": r[3], "flags": []}
    for (_, stat), row in rows.items():
        row["open"], row["close"] = _middle(row["books"], stat, league, 0), _middle(row["books"], stat, league, 1)
        if row.get("ours"):
            row["open"], row["close"] = (row["ours"][k][1:3] if row["ours"][k] else row[k] for k in ("open", "close"))
    alone = attach(rows, spelled, opener, *pickem, opener["ours"]["props_at"]) if pickem and opener else 0
    order = {k: i for i, k in enumerate(registry.MARKETS)}
    return {"league": league, "espn": espn, "start": start, "day": eastern(start).date().isoformat(), "home": home, "away": away,
            "props": sorted(rows.values(), key=lambda r: (r["stat"] not in GAME, r["team"], r["player"], order.get(r["stat"], 99))), "picks": out} | ({"pickem_alone": alone} if pickem else {})
