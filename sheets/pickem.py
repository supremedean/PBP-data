"""The file that sets our opening projections beside a pick'em app's lines. Private like the other sheets: the app's lines never go on the site or in the repo."""
import io

from .files import NAMES, _book_of, _color, _open_on, _table, _time, tab
from .rows import eastern

APPS = {"nba": ("prizepicks", "PrizePicks")}
HELP = ["Our line and average are our opening projection, saved before the sportsbooks post. Compare our line with theirs: an average sits above the middle for most stats.",
        "Our chance of More is our own chance that the player goes over PrizePicks' first line, leaving out ties. Our side is More above 50% and Less below. It is blank when their line is too far from ours to say.",
        "First line is the first one we saw and Last line is the last one before the start. We look as often as for the sportsbooks, and began at the end of December 2026, so lines already up then are not their true opening.",
        "Won and Lost ask whether our side was right at PrizePicks' first line. The Record tab counts only props where ours was saved first.",
        "Moved to us says whether PrizePicks' last line was closer to our side than their first one.",
        "Only PrizePicks' standard lines are here, not goblins or demons. Some standard lines can only be picked as More.",
        "This hasn't been shown to win. PrizePicks pays by how many picks of an entry hit, so being right a little over half the time isn't enough to profit."]


def side(r):
    p = r["pickem"]["chance"]
    return None if p is None or p == .5 else "More" if p > .5 else "Less"


def result(r):
    ours, line = side(r), r["pickem"]["first"][1]
    if r.get("void"):
        return "Void"
    if ours is None or r.get("actual") is None:
        return None
    return "Push" if r["actual"] == line else "Won" if (r["actual"] > line) == (ours == "More") else "Lost"


def moved(r):
    """Whether the line went towards our side after its first look: Yes, No, or None when it didn't move."""
    first, last = r["pickem"]["first"][1], r["pickem"]["last"][1]
    return None if side(r) is None or first == last else "Yes" if (last > first) == (side(r) == "More") else "No"


COLUMNS = [("Start (ET)", 9, "text", lambda g, r: eastern(g["start"]).strftime("%-I:%M %p")), ("Game", 12, "text", lambda g, r: f"{g['away']} @ {g['home']}"), ("Player", 22, "text", lambda g, r: r["player"]),
           ("Team", 6, "text", lambda g, r: r["team"]), ("Market", 18, "text", lambda g, r: NAMES.get(r["stat"], r["stat"])),
           ("Our line", 7, "num", lambda g, r: r["ours"]["line"]), ("Our average", 8, "one", lambda g, r: r["ours"]["avg"]), ("PrizePicks first line", 10, "num", lambda g, r: r["pickem"]["first"][1]),
           ("Ours minus theirs", 8, "num", lambda g, r: r["ours"]["line"] - r["pickem"]["first"][1]), ("Our chance of More", 9, "pct", lambda g, r: r["pickem"]["chance"]), ("Our side", 7, "text", lambda g, r: side(r)),
           ("PrizePicks last line", 10, "num", lambda g, r: r["pickem"]["last"][1]), ("Moved to us", 8, "text", lambda g, r: moved(r)), ("Actual", 8, "num", lambda g, r: "Did not play" if r.get("void") else r.get("actual")),
           ("Result", 8, "text", lambda g, r: result(r)), ("Ours was first", 8, "text", lambda g, r: "Yes" if r["pickem"]["before"] else "No"), ("Ours saved (ET)", 16, "text", lambda g, r: _time(r["ours"]["at"])),
           ("Their first line seen (ET)", 16, "text", lambda g, r: _time(r["pickem"]["first"][0])), ("Their last change (ET)", 16, "text", lambda g, r: _time(r["pickem"]["last"][0]))]
RECORD = [("Day", 12, "text"), ("Props compared", 10, ""), ("Average gap between lines", 10, "num"), ("Ours was first", 9, ""), ("Won", 7, ""), ("Lost", 7, ""), ("Win rate", 8, "pct"),
          ("Line moved to us", 9, ""), ("Line moved away", 9, ""), ("Their lines without one of ours", 12, "")]


def _tally(day, rows, alone):
    counted = [r for r in rows if r["pickem"]["before"]]
    won, lost = (sum(result(r) == k for r in counted) for k in ("Won", "Lost"))
    yes, no = (sum(moved(r) == k for r in counted) for k in ("Yes", "No"))
    gap = sum(abs(r["ours"]["line"] - r["pickem"]["first"][1]) for r in rows) / len(rows)
    return [day, len(rows), gap, len(counted), won, lost, won / (won + lost) if won + lost else None, yes, no, alone]


def compare(league, games, today):
    """The file for a month, as bytes. A tab for each day, the props we differ on most first."""
    stream, days, alone = io.BytesIO(), {}, {}
    book, (_, app) = _book_of(stream), APPS[league]
    for g in games:
        days.setdefault(g["day"], []).extend((g, r) for r in g["props"] if r.get("pickem"))
        alone[g["day"]] = alone.get(g["day"], 0) + g.get("pickem_alone", 0)
    record, sheets, lines, every = book.add_worksheet("Record"), {}, [], []
    for day in sorted((d for d in days if days[d]), reverse=True):
        found = sorted(days[day], key=lambda x: (-abs((x[1]["pickem"]["chance"] if x[1]["pickem"]["chance"] is not None else .5) - .5), x[1]["player"], x[1]["stat"]))
        rows = [[c[3](g, r) for c in COLUMNS] for g, r in found]
        ws = sheets[day] = book.add_worksheet(tab(day))
        _table(ws, book, COLUMNS, rows, frozen=5)
        _color(ws, book, COLUMNS, rows)
        every += [r for _, r in found]
        lines.append(_tally(day, [r for _, r in found], alone[day]))
    if every:
        lines.append(_tally("All days", every, sum(alone.values())))
    record.write_string(0, 0, f"Our {league.upper()} opening projections against {app}, day by day", book.bold)
    _table(record, book, RECORD, lines, top=3, frozen=1)
    for i, text in enumerate(HELP):
        record.write_string(4 + len(lines) + i, 0, text)
    _open_on(sheets, today)
    book.close()
    return stream.getvalue()
