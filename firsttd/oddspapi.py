"""Turns first-touchdown price histories saved from OddsPapi into this project's price files.

    python -m firsttd.oddspapi RAW_DIR [--ids FILE] [--out DIR]

RAW_DIR holds odds_<game_id>.json, one historical-odds reply per game with the bookmakers wanted. Nothing here contacts OddsPapi
or needs the key: the download is a separate step on a computer that holds it. OddsPapi names players by its own number, so
--ids gives {OddsPapi number: nflverse gsis_id}. A number that is not in it is kept as "?oddspapi <number>" and reported, never guessed.

The files go to firsttd/cache/oddspapi by default, which git ignores.
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from sim.timeutil import utc

from . import odds, store
from .market import from_decimal

HERE = Path(__file__).resolve().parent
OUT = HERE / "cache" / "oddspapi"
FIRST_TD = "14390"
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM"}


def american(price, active):
    """The American price, or None when the selection was off the board: marked inactive, or at 1.0, which pays nothing."""
    return from_decimal(price) if active and price and price > 1.001 else None


def history(reply, ids, market=FIRST_TD):
    """{book: {selection: [(time seen, American price or None), ...]}} oldest first, and how many histories belong to a player nobody could match."""
    out, unknown = {}, Counter()
    for book, b in ((reply or {}).get("bookmakers") or {}).items():
        board = out.setdefault(BOOKS.get(book, book), {})
        for outcome in (((b.get("markets") or {}).get(market) or {}).get("outcomes") or {}).values():
            for number, seen in (outcome.get("players") or {}).items():
                key = ids.get(str(number))
                if not key:
                    key = f"?oddspapi {number}"
                    unknown[str(number)] += 1
                board.setdefault(key, []).extend((utc(x["createdAt"]), american(x.get("price"), x.get("active"))) for x in seen)
    for board in out.values():
        for seen in board.values():
            seen.sort(key=lambda x: x[0])
    return out, unknown


def add(games, game_id, kickoff, found):
    """Puts one game's histories into the saved format. Only changes are kept, the last one of each minute, and nothing from kickoff on."""
    kickoff, entries = utc(kickoff), 0
    game = {"ko": odds.iso(kickoff), "books": {}}
    for book, board in found.items():
        kept = {}
        for key, seen in board.items():
            past = []
            for at, price in seen:
                if at >= kickoff:
                    break
                m = odds.minute(at)
                if past and past[-1][0] == m:
                    past.pop()
                if (past[-1][1] if past else None) != price:
                    past.append([m, price])
            if past:
                kept[key] = past
                entries += len(past)
        if kept:
            game["books"][book] = {"first": kept}
    if game["books"]:
        games[game_id] = game
    return entries


def convert(raw, ids, kickoffs, out=OUT):
    """Writes one file a week. Returns a short report."""
    weeks, unknown, skipped, entries = {}, Counter(), [], 0
    for file in sorted(Path(raw).glob("odds_*.json")):
        gid = file.stem.removeprefix("odds_")
        reply = json.loads(file.read_text(encoding="utf-8"))
        if not re.fullmatch(r"\d{4}_\d{2}_[A-Z]+_[A-Z]+", gid) or gid not in kickoffs or not reply:
            skipped.append(gid)
            continue
        found, missing = history(reply, ids)
        unknown += missing
        n = add(weeks.setdefault((int(gid[:4]), int(gid[5:7])), {}), gid, kickoffs[gid], found)
        entries += n
        if not n:
            skipped.append(gid)
    for (season, week), games in weeks.items():
        if games:
            odds.save(odds.path(season, week, out), games)
    return {"games": sum(len(g) for g in weeks.values()), "prices": entries, "unmatched": dict(unknown), "skipped": skipped}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("--ids", required=True)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    ids = json.loads(Path(a.ids).read_text(encoding="utf-8"))
    kick = dict(store.load().table("schedule").select("game_id", "kickoff").iter_rows())
    r = convert(a.raw, ids, kick, a.out)
    print(f"{r['games']} games, {r['prices']} price changes saved. {len(r['unmatched'])} players could not be matched and are kept as unknown.")
    if r["skipped"]:
        print("No usable prices:", ", ".join(r["skipped"]))


if __name__ == "__main__":
    main()
