"""Invented files in the real shape, for building the page: python -m openers.sample FROM DIR. FROM is a folder openers.run wrote.

The first half of the games get made-up closing lines and results, the rest keep only opening lines. Everything carries "sample": true.
"""
import copy
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from oddsdb.probability import from_decimal
from sim.timeutil import iso, utc

from . import first as basket
from . import record, run
from .lines import GAME, bet, ours_at


def american(chance):
    """A made-up book's price for a fair chance, with a usual cut."""
    return round(from_decimal(1 / min(chance * 1.05, .97)))


def invent(page, rng, finished):
    page["sample"], opened = True, iso(utc(page["ours"]["at"]) + timedelta(hours=11))
    page["ours"] |= {"early": False, "props_early": False}
    for who, stat, row in record.rows(page):
        if not row["books"]:
            continue
        step = .5 if stat in GAME else 1
        for b in row["books"].values():
            b.pop("early", None)
            b["open"][0] = opened
            b["open"] = [*b["open"][:4], *(b["open"][4:] or (american(b["open"][2]), american(1 - b["open"][2])))]
            at, line, fair, *_ = b["open"]
            move = rng.choice((-step, 0, 0, step))
            now = None if line is None else line + move
            b["close"] = [page["kickoff"], now, round(min(max(fair + rng.gauss(0, .02), .05), .95), 4), round(mine[0], 4) if (mine := ours_at(row, now)) else None]
            b["close"] += [american(b["close"][2]), american(1 - b["close"][2])]
        first = next(iter(row["books"].values()))
        row["open"], row["close"] = [*first["open"][:4], len(row["books"])], [*first["close"][:4], len(row["books"])]
        row["bet"] = bet(row, [(name, b["open"][1], *b["open"][4:]) for name, b in row["books"].items()], opened, page["trust"].get("game" if stat in GAME else "props"))
    rows = page.get("first", [])
    for book in ("draftkings", "fanduel") if rows else ():
        ten = sorted(rows, key=lambda r: -r["starts"])[:10]
        full = sum(r["over"] for r in ten)
        for k, at in ((1, opened), (1.04, page["kickoff"])):
            basket.look(rows, {book: {r["player"]: american(min(max(r["over"] / full * k * rng.uniform(.75, 1.3), .03), .5) * 1.1) for r in ten}}, at, page["ours"]["at"], True)
    if finished:
        made = rng.choices(rows, [r["over"] * r["starts"] for r in rows])[0] if rows else None
        for r in rows:
            r["result"] = 1 if r is made else "void" if rng.random() > r["starts"] else 0
        for who, stat, row in record.rows(page):
            row["result"] = round(row.get("avg", 0) * (-1 if stat == "SPREAD" else 1) + rng.gauss(0, 12 if stat in GAME else 3 + row["avg"] / 5)) if rng.random() > .03 or stat in GAME else "void"
            if stat not in GAME and row["result"] != "void":
                row["result"] = max(0, row["result"])
        page["market"]["ML"]["result"] = page["market"]["SPREAD"]["result"] = page["market"]["SPREAD"]["result"] or 1
        page["graded"] = page["kickoff"]
    return page


def renew(page, rng):
    """Pretends that our lines of this game were made again after news. The first ones are half a point to three off."""
    old = copy.deepcopy({k: page[k] for k in ("ours", "market", "props")})
    page["ours"] |= {k: iso(utc(page["ours"]["at"]) + timedelta(hours=5)) for k in ("at", "props_at")}
    for _, stat, row in record.rows(old):
        if stat != "ML":
            by = rng.choice((-1, 1)) * (rng.randint(1, 3) if stat in GAME else 1)
            row["line"], row["avg"], row["ladder"] = row["line"] + by, round(row["avg"] + by, 2), [[x + by, p] for x, p in row["ladder"]]
            for b in row["books"].values():
                for k in ("open", "close"):
                    b[k][3] = round(mine[0], 4) if (mine := ours_at(row, b[k][1])) else None
            for k in ("open", "close"):
                if row.get(k):
                    row[k][3] = round(mine[0], 4) if (mine := ours_at(row, row[k][1])) else None
            if row.get("open"):
                row["bet"] = bet(row, [(name, b["open"][1], *b["open"][4:]) for name, b in row["books"].items()], row["open"][0], page["trust"].get("game" if stat in GAME else "props"))
    who = next(r for r in page["props"])
    brief = lambda rows: {k: [v["line"], v["over"]] for k, v in rows.items()}
    page["versions"] = [old]
    page["reworked"] = [{"at": page["ours"]["at"], "why": [{"player": "0", "name": "Sample Player", "team": who["team"], "from": "questionable", "to": "out", "seen": iso(utc(page["ours"]["at"]) - timedelta(minutes=6)), "by": "ESPN's injury list", "url": None}],
                         "before": brief(old["market"]), "after": brief(page["market"])}]
    return page


def main(source, out):
    rng, now = random.Random(1), datetime.now(timezone.utc).timestamp()
    for league in run.LEAGUES:
        pages = run.load(source, league)
        for i, page in enumerate(pages.values()):
            run.dump(Path(out) / league / "games" / f"{page['game']}.json", (renew if i in (0, len(pages) - 1) else lambda x, _: x)(invent(page, rng, i < len(pages) / 2), rng))
        if pages:
            days = {k: v for k, v in record.pick_top(pages.values(), {}).items() if any(p.get("graded") and record.day(p) == k for p in pages.values())}
            run.dump(Path(out) / league / "top.json", days)
            for month, bets in record.ledger(pages.values()).items():
                run.dump(Path(out) / league / "bets" / f"{month}.json", {"schema": run.SCHEMA, "sample": True, "columns": record.BET, "bets": bets})
            run.index(out, league, pages, now)
            run.dump(Path(out) / league / "record.json", {"league": league, "sample": True, "updated": iso(datetime.now(timezone.utc)), **record.build(pages.values(), days), "first_basket": basket.build(pages.values())})


if __name__ == "__main__":
    main(*sys.argv[1:])
