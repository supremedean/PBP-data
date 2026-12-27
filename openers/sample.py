"""Invented files in the real shape, for building the page: python -m openers.sample FROM DIR. FROM is a folder openers.run wrote.

The first half of the games get made-up closing lines and results, the rest keep only opening lines. Everything carries "sample": true.
"""
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from oddsdb.probability import from_decimal
from sim.timeutil import iso, utc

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
    if finished:
        for who, stat, row in record.rows(page):
            row["result"] = round(row.get("avg", 0) * (-1 if stat == "SPREAD" else 1) + rng.gauss(0, 12 if stat in GAME else 3 + row["avg"] / 5)) if rng.random() > .03 or stat in GAME else "void"
            if stat not in GAME and row["result"] != "void":
                row["result"] = max(0, row["result"])
        page["market"]["ML"]["result"] = page["market"]["SPREAD"]["result"] = page["market"]["SPREAD"]["result"] or 1
        page["graded"] = page["kickoff"]
    return page


def main(source, out):
    rng, now = random.Random(1), datetime.now(timezone.utc).timestamp()
    for league in run.LEAGUES:
        pages = run.load(source, league)
        for i, page in enumerate(pages.values()):
            run.dump(Path(out) / league / "games" / f"{page['game']}.json", invent(page, rng, i < len(pages) / 2))
        if pages:
            days = {k: v for k, v in record.pick_top(pages.values(), {}).items() if any(p.get("graded") and record.day(p) == k for p in pages.values())}
            run.dump(Path(out) / league / "top.json", days)
            for month, bets in record.ledger(pages.values()).items():
                run.dump(Path(out) / league / "bets" / f"{month}.json", {"schema": run.SCHEMA, "sample": True, "columns": record.BET, "bets": bets})
            run.index(out, league, pages, now)
            run.dump(Path(out) / league / "record.json", {"league": league, "sample": True, "updated": iso(datetime.now(timezone.utc)), **record.build(pages.values(), days)})


if __name__ == "__main__":
    main(*sys.argv[1:])
