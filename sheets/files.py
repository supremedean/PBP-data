"""Writes the Excel and CSV files from the games' rows."""
import csv
import io
from datetime import date

import xlsxwriter

from oddsdb import registry
from sim.timeutil import utc

from .rows import GAME, eastern

NAMES = {**registry.MARKETS, "ML": "Moneyline"}
BOOKS = list(registry.BOOKS.items())
FORMATS = {"pct": "0.0%", "odds": "+0;-0;0", "money": "$0.00;[Red]-$0.00", "num": "0.##", "one": "0.0", "text": "@", "date": "yyyy-mm-dd", "": "General"}
SIDE = {"over": "Over", "under": "Under", "yes": "Yes"}
EDGE_HELP = ["Edge is the simulator's own chance minus the book's chance with its cut taken out. Where Book chance is blank, the line is counted as even, so that edge can be too big.",
             "Edge after adjusting is our corrected chance minus the chance the price implies. Above zero means it would pay on average if that chance is right.",
             "These edges haven't been shown to win. Big ones often mean the book knows something, such as an injury.",
             "Price is DraftKings' as saved with the pick. Where we had none, it is the best last price at any book for the same line, and Book chance is the average of the books at that line. That makes Profit look a little better than betting at one book.",
             "On spreads and moneylines, Projection and Actual are the home team's margin.",
             "Top 10 is the pick's place in the site's daily list, which counts NFL lines as even, so the order can differ from Edge rank.",
             "Profit is for a $1 bet. A pick locks when its game starts. 'rebuilt' marks picks from before we started saving them live."]


def title(kind, line, side, home, away):
    """The bet in words: Over 25.5, DAL -2.5, PHX."""
    who = {"home": home, "away": away}.get(side, SIDE.get(side, ""))
    return who if line is None else f"{who} {line:+g}" if kind == "SPREAD" else f"{who} {line:g}"


# (heading, width, format, value from (game, pick))
EDGES = [("Edge rank", 6, "", lambda g, p: p["place"]), ("Top 10", 6, "", lambda g, p: p["day_rank"]), ("Start (ET)", 9, "text", lambda g, p: eastern(g["start"]).strftime("%-I:%M %p")),
         ("Game", 12, "text", lambda g, p: f"{g['away']} @ {g['home']}"), ("Player", 22, "text", lambda g, p: p["name"] if p["stat"] not in GAME else ""), ("Team", 6, "text", lambda g, p: p["team"] if p["stat"] not in GAME else ""),
         ("Market", 18, "text", lambda g, p: NAMES.get(p["stat"], p["stat"])), ("Pick", 14, "text", lambda g, p: title(p["stat"], p["line"], p["side"], g["home"], g["away"])),
         ("Price", 7, "odds", lambda g, p: p["price"]), ("Price from", 21, "text", lambda g, p: p["price_from"]), ("Sim chance", 9, "pct", lambda g, p: p["sim"]), ("Book chance", 9, "pct", lambda g, p: p["book"]),
         ("Edge", 8, "pct", lambda g, p: p["edge"]), ("Adjusted chance", 9, "pct", lambda g, p: p["adjusted"]), ("Edge after adjusting", 10, "pct", lambda g, p: p["edge_price"]),
         ("Projection", 10, "one", lambda g, p: p["mean"]), ("Actual", 8, "num", lambda g, p: p["actual"]), ("Result", 8, "text", lambda g, p: (p["result"] or "").capitalize()),
         ("Profit on $1", 9, "money", lambda g, p: p["returned"]), ("Saved", 8, "text", lambda g, p: p["how"])]


def _of(name, *path):
    def value(g, r):
        x = r.get(name)
        for k in path:
            x = x[k] if x else None
        return x
    return value


def _sim(k):
    return lambda g, r: r["sim"][k] if r.get("sim") else None


def _book(book, which, i):
    return lambda g, r: r["books"][book][which][i] if book in r["books"] else None


def _result(g, r):
    b, y = (r.get("ours") or {}).get("bet"), r["ours"].get("returned") if r.get("ours") else None
    return None if not b else "Void" if r.get("void") else None if y is None else "Won" if y > 0 else "Lost" if y < 0 else "Push"


def _gap(g, r):
    o = (r.get("ours") or {}).get("open")
    return o[3] - o[2] if o and o[3] is not None else None


def _time(at):
    return eastern(at).strftime("%b %-d %-I:%M %p") if at else None


PROPS = [("", [("Date", 10, "text", lambda g, r: g["day"]), ("Start (ET)", 9, "text", lambda g, r: eastern(g["start"]).strftime("%-I:%M %p")), ("Game", 12, "text", lambda g, r: f"{g['away']} @ {g['home']}"),
               ("Player", 22, "text", lambda g, r: r["player"]), ("Team", 6, "text", lambda g, r: r["team"]), ("Market", 18, "text", lambda g, r: NAMES.get(r["stat"], r["stat"])),
               ("Actual", 8, "num", lambda g, r: "Did not play" if r.get("void") else r.get("actual"))]),
         ("Our opening line", [("Line", 7, "num", _of("ours", "line")), ("Over chance", 8, "pct", _of("ours", "over")), ("Average", 8, "one", _of("ours", "avg")), ("Saved (ET)", 16, "text", lambda g, r: _time((r.get("ours") or {}).get("at"))),
                               ("Ours was first", 8, "text", lambda g, r: None if not r.get("ours") or not r["ours"]["open"] else "No" if r["ours"]["early"] else "Yes")]),
         ("All books together", [("First line", 7, "num", _of("open", 0)), ("First over chance", 8, "pct", _of("open", 1)), ("Our chance minus theirs", 9, "pct", _gap), ("Last line", 7, "num", _of("close", 0)),
                                 ("Last over chance", 8, "pct", _of("close", 1))]),
         ("Our bet at the open", [("Pick", 13, "text", lambda g, r: title(r["stat"], (-b[2] if r["stat"] == "SPREAD" and b[1] == "under" and b[2] is not None else b[2]), {"over": "home", "under": "away"}[b[1]] if r["stat"] in ("SPREAD", "ML") else b[1], g["home"], g["away"]) if (b := (r.get("ours") or {}).get("bet")) else None),
                                  ("Book", 21, "text", lambda g, r: registry.BOOKS.get(b[0], b[0]) if (b := (r.get("ours") or {}).get("bet")) else None), ("Price", 7, "odds", _of("ours", "bet", 3)), ("Our chance", 8, "pct", _of("ours", "bet", 4)),
                                  ("Edge", 7, "pct", _of("ours", "bet", 7)), ("Expected profit on $1", 9, "money", _of("ours", "bet", 5)), ("Top 25 rank", 7, "", _of("ours", "top")),
                                  ("Result", 8, "text", _result), ("Profit on $1", 9, "money", lambda g, r: (r.get("ours") or {}).get("returned"))]),
         ("Simulator", [("Pick", 13, "text", lambda g, r: title(r["stat"], r["sim"]["line"], r["sim"]["side"], g["home"], g["away"]) if r.get("sim") else None), ("Price", 7, "odds", _sim("price")), ("Sim chance", 8, "pct", _sim("sim")),
                        ("Book chance", 8, "pct", _sim("book")), ("Edge", 7, "pct", _sim("edge")), ("Adjusted chance", 8, "pct", _sim("adjusted")), ("Projection", 9, "one", _sim("mean")), ("Top 10 rank", 7, "", _sim("day_rank")),
                        ("Result", 8, "text", lambda g, r: (r["sim"]["result"] or "").capitalize() if r.get("sim") else None), ("Profit on $1", 9, "money", _sim("returned"))]),
         ("Price-only run", [("Line", 7, "num", _of("prices", "line")), ("Over chance", 8, "pct", _of("prices", "over")), ("Average", 8, "one", _of("prices", "mean")), ("Books", 6, "", _of("prices", "books")),
                             ("Books out of step", 22, "text", lambda g, r: ", ".join((r.get("prices") or {}).get("flags", [])) or None)])]
PROPS += [(name, [(f"{w} {what}", 7, f, _book(key, i, j)) for i, w in enumerate(("First", "Last")) for j, what, f in ((1, "line", "num"), (2, "over", "odds"), (3, "under", "odds"))] +
           [("Last change (ET)", 16, "text", lambda g, r, key=key: _time(r["books"][key][1][0]) if key in r["books"] else None)]) for key, name in BOOKS]
PROP_HELP = ["First is the first price we saw and Last is the last one before the start, so First can be later than the book's true opening. We have collected book prices since December 26, 2026.",
             "On game lines, over means the home team: its spread, or the home team to win. Actual is then the home team's margin. On yes-only markets the over price is the price for yes.",
             "Our chance minus theirs is at the books' own first line. Our bet at the open is only made when our line was saved before the books'.",
             "Alternate lines, quarters and halves, and every price move in between are kept in the database on the Mac Mini, not here."]


def _table(ws, book, columns, rows, top=1, frozen=0):
    """`columns` are (heading, width, format name), `rows` plain values. `top` is the row under the headings."""
    for x, (heading, width, form, *_) in enumerate(columns):
        ws.set_column(x, x, width)
        ws.write_string(top - 1, x, heading, book.head)
    for y, row in enumerate(rows, top):
        for x, v in enumerate(row):
            if v is None or v == "":
                continue
            if isinstance(v, str):
                ws.write_string(y, x, v)
            else:
                ws.write_number(y, x, v, book.forms[columns[x][2]])
    ws.freeze_panes(top, frozen)
    ws.autofilter(top - 1, 0, top - 1 + max(len(rows), 1), len(columns) - 1)
    ws.set_row(top - 1, 45)


def _book_of(stream):
    book = xlsxwriter.Workbook(stream, {"in_memory": True, "strings_to_urls": False})
    book.head = book.add_format({"bold": True, "text_wrap": True, "valign": "vcenter", "bg_color": "#E8EDF3", "bottom": 1})
    book.group = book.add_format({"bold": True, "align": "left", "bg_color": "#D3DCE8", "left": 1})
    book.bold = book.add_format({"bold": True})
    book.forms = {k: book.add_format({"num_format": v} | ({"align": "center"} if not k else {})) for k, v in FORMATS.items()}
    book.good, book.bad = book.add_format({"bg_color": "#DDF2E0"}), book.add_format({"bg_color": "#F9DEDC"})
    return book


def tab(day):
    return date.fromisoformat(day).strftime("%a %b %-d")


def _color(ws, book, columns, rows, top=1):
    for x, c in enumerate(columns):
        if c[0] == "Result" and rows:
            for word, form in (("Won", book.good), ("Lost", book.bad)):
                ws.conditional_format(top, x, top + len(rows) - 1, x, {"type": "cell", "criteria": "==", "value": f'"{word}"', "format": form})


def _open_on(sheets, today):
    """Opens on today's tab, or the nearest one."""
    if sheets:
        day = min(sheets, key=lambda d: abs((date.fromisoformat(d) - today).days))
        sheets[day].activate()


def _sum(picks):
    paid = [p["returned"] for p in picks if p["returned"] is not None and p["result"] != "void"]
    won, lost = (sum(p["result"] == k for p in picks) for k in ("won", "lost"))
    return [won, lost, won / (won + lost) if won + lost else None, len(paid), sum(paid) if paid else None]


def edges(league, games, today):
    """The simulator edges file, as bytes."""
    stream, days = io.BytesIO(), {}
    book = _book_of(stream)
    for g in games:
        days.setdefault(g["day"], []).extend((g, p) for p in g["picks"])
    record = book.add_worksheet("Record")
    sheets, lines = {}, []
    for day in sorted(days, reverse=True):
        found = sorted(days[day], key=lambda x: (x[1]["edge"] is None, -(x[1]["edge"] or 0), x[1]["name"]))
        for i, (_, p) in enumerate(found, 1):
            p["place"] = i if p["edge"] is not None else None
        rows = [[c[3](g, p) for c in EDGES] for g, p in found]
        ws = sheets[day] = book.add_worksheet(tab(day))
        _table(ws, book, EDGES, rows, frozen=5)
        _color(ws, book, EDGES, rows)
        props = [p for _, p in found if p["kind"] == "prop"]
        lines.append([day, *_sum([p for p in props if p["day_rank"]]), *_sum(props), *_sum([p for _, p in found if p["stat"] in GAME])])
    group = ("Won", "Lost", "Win rate", "Bets with a price", "Profit on $1 each")
    record.write_string(0, 0, f"{league.upper()} simulator edges, day by day", book.bold)
    for x, name in ((1, "Daily top 10"), (6, "All props"), (11, "Spread, total and winner")):
        record.merge_range(1, x, 1, x + 4, name, book.group)
    _table(record, book, [("Day", 12, "text")] + [(n, 9, f) for _ in range(3) for n, f in zip(group, ("", "", "pct", "", "money"))], lines, top=3, frozen=1)
    for i, text in enumerate(EDGE_HELP):
        record.write_string(4 + len(lines) + i, 0, text)
    _open_on(sheets, today)
    book.close()
    return stream.getvalue()


COLUMNS = [c for _, cs in PROPS for c in cs]


def cells(games, lines):
    """Rows of the props table, or of the game lines."""
    return [[c[3](g, r) for c in COLUMNS] for g in games for r in g["props"] if (r["stat"] in GAME) == lines]


def props(league, games, today):
    """The all props file for a week, as bytes."""
    stream, days = io.BytesIO(), {}
    book = _book_of(stream)
    for g in games:
        days.setdefault(g["day"], []).append(g)
    sheets = {}
    for lines in (False, True):
        for day in sorted(days, reverse=True):
            rows = cells(sorted(days[day], key=lambda g: (utc(g["start"]), g["espn"])), lines)
            if not rows:
                continue
            ws = book.add_worksheet(tab(day) + (" lines" if lines else ""))
            if not lines:
                sheets[day] = ws
            x = 0
            for name, cs in PROPS:
                if name:
                    ws.merge_range(0, x, 0, x + len(cs) - 1, name, book.group)
                x += len(cs)
            _table(ws, book, COLUMNS, rows, top=2, frozen=6)
            _color(ws, book, COLUMNS, rows, top=2)
    about = book.add_worksheet("About")
    for i, text in enumerate(PROP_HELP):
        about.write_string(i, 0, text)
    _open_on(sheets, today)
    book.close()
    return stream.getvalue()


def season_csv(league, games, today):
    """The same rows as one flat table, as bytes."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"{name}: {c[0]}" if name else c[0] for name, cs in PROPS for c in cs])
    for lines in (False, True):
        w.writerows([["" if v is None else round(v, 4) if isinstance(v, float) else v for v in row] for row in cells(games, lines)])
    return out.getvalue().encode("utf-8-sig")        # Excel needs the mark at the front to read accents
