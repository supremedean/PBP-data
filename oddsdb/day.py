"""Each line's day: where the middle of the books stood at every read, for a small chart on the site.

publish.py calls `add` with the page it just wrote, so this costs no request. One file per game, day/<league>/<ESPN id>.json on the `prices` branch:

    {"v": 1, "kickoff": ..., "from": 1798700000, "game": {"TOTAL": [[0, 226.5, 50], [95, 228, 49]]}, "players": {id: {"PTS": [[0, 24.5, 52], [40, null, null]]}}}

A point is [minutes since `from`, line, chance of the over in percent without the cut] and holds until the next one. A spread and a moneyline give the
home team's chance, and a moneyline's line is null. A point with neither line nor chance means fewer than BOOKS books had a price, or no two had the same line.

It is only ever the middle of several books. No book's name or price goes in, and nothing here is a history of any one book.
"""
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

from sim.timeutil import utc

BOOKS = 3                 # with fewer the middle is one book's price
STEP = 1.5                # points of chance. Smaller moves at the same line are left out
KEEP = 3 * 86400          # seconds a game's file stays after its start
SKIP = ("TD", "FIRST_TD", "FIRST_BASKET", "DOUBLE_DOUBLE")          # mostly sold on one side, so there is no fair chance to follow


def _fair(first, second):
    a, b = (100 / (100 + p) if p > 0 else -p / (100 - p) for p in (first, second))
    return a / (a + b)


def usable(rows):
    """{book: (line, fair chance)} of the books that price both sides."""
    return {b: (line, _fair(x, y)) for b, line, x, y in rows if x is not None and y is not None and abs(x) >= 100 and abs(y) >= 100}


def middle(books):
    """(line, chance): the line most books use, the one nearest the middle on a tie, and the average chance of the books using it, two or more."""
    if len(books) < BOOKS:
        return None, None
    count = Counter(line for line, _ in books.values())
    centre = 0 if None in count else median(line for line, _ in books.values())
    line = min(count, key=lambda x: (-count[x], abs((x or 0) - centre), x or 0))
    if count[line] < 2:                    # or the point would be one book's
        return None, None
    return line, round(100 * mean(p for x, p in books.values() if x == line))


def moved(a, b):
    return (a[0], a[1] is None) != (b[0], b[1] is None) or a[1] is not None and abs(a[1] - b[1]) >= STEP


def step(points, before, rows, minute):
    """Adds a point to `points` when the middle moved, and returns the books it was measured on.

    before: those books at the last point, or None after a restart. A book that joins or leaves must not look like a move, so the books that were
    there both times have to have moved as well.
    """
    now = usable(rows)
    at, last = middle(now), points[-1][1:] if points else None
    if last is None:
        if at[1] is None:
            return None
    else:
        if not moved(last, at):
            return before if before is not None else now
        both = {b for b in now if b in before} if before else set()
        if len(both) >= BOOKS and at[1] is not None and last[1] is not None and not moved(middle({b: before[b] for b in both}), middle({b: now[b] for b in both})):
            return before
    if points and points[-1][0] == minute:
        points.pop()
    points.append([minute, *at])
    return now


def add(out, league, espn, page, seen):
    """Adds one read of a game to its file. seen: {} kept by the caller between reads."""
    path = Path(out) / "day" / league / f"{espn}.json"
    now = int(utc(page["at"]).timestamp())
    day = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"v": 1, "kickoff": None, "from": now, "game": {}, "players": {}}
    day["kickoff"], minute = page["kickoff"], max(0, (now - day["from"]) // 60)
    had = {(None, stat) for stat in day["game"]} | {(who, stat) for who, stats in day["players"].items() for stat in stats}
    rows = {(None, stat): r for stat, r in page["game"].items()} | {(who, stat): r for who, stats in page["players"].items() for stat, r in stats.items() if stat not in SKIP}
    for who, stat in sorted(had | set(rows), key=str):
        home = day["game"] if who is None else day["players"].get(who, {})
        points, key = home.get(stat, []), (league, espn, who, stat)
        seen[key] = step(points, seen.get(key), rows.get((who, stat), []), minute)
        if points:
            (day["game"] if who is None else day["players"].setdefault(who, {}))[stat] = points
    if day["game"] or day["players"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(day, separators=(",", ":")), encoding="utf-8")


def tidy(out, now):
    """Takes away the games that started KEEP ago, and any file that can't be read."""
    for path in Path(out).glob("day/*/*.json"):
        try:
            old = utc(json.loads(path.read_text(encoding="utf-8"))["kickoff"]).timestamp() + KEEP <= now
        except Exception:                  # a damaged file would come back with the branch at every start
            old = True
        if old:
            path.unlink(missing_ok=True)
