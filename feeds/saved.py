"""Turns the lines and prices the site already saves into `quote/1` records, and back into what each simulator reads today.

Reads files only: no request is made and nothing is written. CONTRACT.md explains the record and what these files can't tell.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from sim.ingest.ids import normalize, team as nflverse_team
from sim.timeutil import iso, utc

from . import contract

ROOT = Path(__file__).resolve().parents[1]


def schedule(path=ROOT / "data" / "schedule.js"):
    """{ESPN id: (sport, game)} from the site's schedule file."""
    raw = Path(path).read_text(encoding="utf-8")
    data = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])
    return {str(g["id"]): (sport, g) for sport, key in (("nfl", "nflWeeks"), ("nba", "nbaDays")) for group in data.get(key, {}).values() for g in group}


def event_of(espn, start, games):
    g = games.get(espn, (None, {}))[1]
    return {"id": espn, "ids": {"espn": espn}, "home": (g.get("home") or {}).get("abbr"), "away": (g.get("away") or {}).get("abbr"), "start_utc": start or g.get("startUtc")}


def player(espn, name=None, team=None):
    return {"type": "player", "id": espn, "ids": {"espn": espn} if espn else {}, "name": name, "team": team, "match": "id" if espn else "unmatched"}


GAME = {"type": "game", "id": None, "ids": {}, "name": None, "team": None, "match": "id"}


def record(sport, event, subject, market, outcomes, *, read, snapshot, raw_key=None, source="espn", book="draftkings", open_line=None,
           updated=None, alternate=False, flags=()):
    flags = list(flags)
    prices = [o["price"] for o in outcomes]
    if any(p is not None for p in prices) and (len(outcomes) < 2 or None in prices):
        flags.append("one_sided")
    if not read:
        flags.append("no_read_time")
    r = {"schema": contract.SCHEMA, "sport": sport, "event": event, "subject": subject, "market": market, "name": contract.MARKETS.get(market),
         "raw_key": raw_key or market, "alternate": alternate, "period": "game",
         "settlement": {"includes_overtime": True, "push": "refund", "void": "did_not_play" if subject["type"] == "player" else None},
         "book": book, "open_line": open_line, "outcomes": outcomes, "source": source, "source_updated_utc": updated, "retrieved_utc": read,
         "snapshot": snapshot, "flags": flags}
    if read and utc(read) >= utc(event["start_utc"]):
        r["flags"].append("after_start")
    return r


def sides(line, over, under):
    return [{"side": "over", "line": line, "price": over}, {"side": "under", "line": line, "price": under}]


def inferred(over, under):
    """ESPN lists both sides without naming them, and update_props.mjs tells them apart by their order."""
    return ["sides_inferred"] if over is not None and under is not None else []


# ---- data/props.json

def current(saved, games):
    """The board as it stands: one record per prop with a line, then one per alternate "N or more" price."""
    out, times = [], saved.get("read")
    for espn, game in saved.get("games", {}).items():
        # When this game's lines were last read. A file from before read times were saved has only its own time.
        read = times.get(espn) if times is not None else saved.get("updated")
        sport, event, snap = game["lg"], event_of(espn, game["at"], games), f"props@{saved.get('updated')}"
        for x in game["lines"]:
            who = player(x.get("id"), x.get("name"), x.get("team"))
            if x.get("line") is not None:
                out.append(record(sport, event, who, x["stat"], sides(x["line"], x.get("over"), x.get("under")), read=read, snapshot=snap,
                                  open_line=x.get("open"), flags=inferred(x.get("over"), x.get("under"))))
            # "20 or more" pays from 20 up, so it is the same bet as over 19.5.
            out += [record(sport, event, who, x["stat"], [{"side": "over", "line": n - .5, "price": price}], read=read, snapshot=snap, alternate=True)
                    for n, price in x.get("alts") or []]
    return out


def history(saved, games):
    """Every move kept for each prop, oldest first. `retrieved_utc` is when that line and price were first seen."""
    return [record(game["lg"], event_of(espn, game["at"], games), player(x.get("id"), x.get("name"), x.get("team")), x["stat"],
                   sides(line, over, under), read=seen, snapshot=f"props@{seen}", open_line=x.get("open"), flags=inferred(over, under))
            for espn, game in saved.get("games", {}).items() for x in game["lines"] for seen, line, over, under in x["moves"] if line is not None]


# ---- data/schedule.js

def game_lines(games):
    """Spread, total and moneyline of the games still to be played. A missing price stays null."""
    out = []
    for espn, (sport, g) in games.items():
        o = g.get("odds")
        if not o or g.get("statusName") != "STATUS_SCHEDULED":
            continue
        source = "nflverse" if o.get("prov") == "nflverse" else "espn"
        both = lambda market, outcomes: out.append(record(sport, event_of(espn, None, games), GAME, market, outcomes, read=None, snapshot="schedule",
                                                          source=source, book="nflverse" if source == "nflverse" else "draftkings"))
        if o.get("spread") is not None:
            # The file's `spread` is the home team's: negative when the home team gives points.
            both("SPREAD", [{"side": "home", "line": o["spread"], "price": o.get("homeSpOdds")}, {"side": "away", "line": -o["spread"], "price": o.get("awaySpOdds")}])
        if o.get("ou") is not None:
            both("TOTAL", sides(o["ou"], o.get("overOdds"), o.get("underOdds")))
        if o.get("homeML") is not None or o.get("awayML") is not None:
            both("ML", [{"side": "home", "line": None, "price": o.get("homeML")}, {"side": "away", "line": None, "price": o.get("awayML")}])
    return out


# ---- the prices branch (oddsdb/publish.py): each book's current main lines

def books(espn, sport, page, games, players=()):
    """One game's file on the `prices` branch: one record per market, subject and book.

    `players` is the `players` list of the simulator's file for the game, which gives names and teams. The NFL's ids there
    are gsis ids, so those subjects carry `ids.gsis` and no ESPN id. The NBA's are ESPN ids.
    """
    event, read = event_of(espn, page["kickoff"], games), page["at"]
    people = {p["id"]: p for p in players}
    out = []

    def add(subject, market, book, outcomes):
        out.append(record(sport, event, subject, market, outcomes, read=read, snapshot=f"prices@{read}", source="propline", book=book))

    def pair(names, line, first, second, other=None):
        return [{"side": names[0], "line": line, "price": first}, {"side": names[1], "line": line if other is None else other, "price": second}]
    for market, rows in page.get("game", {}).items():
        for book, line, first, second, *_ in rows if market in contract.MARKETS else ():      # a newer file may hold more
            add(GAME, market, book, pair(("over", "under"), line, first, second) if market == "TOTAL" else
                pair(("home", "away"), line, first, second, None if line is None else -line))
    for who, markets in page.get("players", {}).items():
        p = people.get(who, {})
        key = "gsis" if sport == "nfl" else "espn"
        subject = {"type": "player", "id": who if key == "espn" else None, "ids": {key: who}, "name": p.get("name"),
                   "team": event.get(p.get("team")), "match": "id"}
        for market, rows in markets.items():
            for book, line, first, second, *_ in rows if market in contract.MARKETS else ():    # no line: yes-only, its price where the over's goes
                add(subject, market, book, pair(("yes", "no") if line is None else ("over", "under"), line, first, second))
    return out


# ---- data/sim/lines (NFL, lines without prices)

def kept(week, games):
    """The lines sim/snapshot.py keeps for one week: ESPN's opening line, the moves it saw, and ESPN's last line."""
    out = []
    for espn, game in week.items():
        event = event_of(espn, game["ko"], games)
        for key, p in game["props"].items():
            athlete, stat = key.split("|")
            if stat not in contract.MARKETS:     # a few ESPN markets the site never names or shows
                continue

            def add(line, read, updated=None, flags=()):
                out.append(record("nfl", event, player(athlete), stat, sides(line, None, None), read=read, updated=updated, snapshot="sim/lines",
                                  open_line=p.get("o"), flags=flags))
            for minute, line in p.get("m", []):
                add(line, iso(datetime.fromtimestamp(minute * 60, timezone.utc)))
            if p.get("l") is not None:           # ESPN's update time can be after kickoff, and we don't know when it was read
                add(p["l"], None, p.get("u") or None, ["closing_unproven"])
    return out


# ---- back to what the simulators read today

def nfl_lines(records, players, abbr, at):
    """What `sim.export.__main__.book_lines` returns, from the records of `history` for one game."""
    ids, last, names = {(abbr[p["team"]], normalize(p["name"])): p["id"] for p in players}, {}, {}
    for r in records:
        s = r["subject"]
        # The same player and market, as the saved list has it. Its moves are in the order they were seen.
        names[s["id"], r["market"]] = s
        if utc(r["retrieved_utc"]) <= at:
            last[s["id"], r["market"]] = r
    out, missed = {}, set()
    for key, s in names.items():
        who = ids.get((nflverse_team(s["team"]), normalize(s["name"])))
        if not who:
            missed.add(s["name"])
        elif key in last:
            r = last[key]
            over, under = r["outcomes"]
            out[who, r["market"]] = {"value": over["line"], "open": r["open_line"], "at": iso(utc(r["retrieved_utc"])), "book": "DraftKings",
                                     "price": [over["price"], under["price"]] if over["price"] and under["price"] else None}
    return out, sorted(missed)


def nba_board(records):
    """What `nba.feed.board` returns after its time, from the records of `current`: {game: {(player id, market): entry}}."""
    out = {}
    for r in records:
        who = r["subject"]["id"]
        if r["sport"] != "nba" or not str(who).isdigit():
            continue
        x = out.setdefault(int(r["event"]["id"]), {}).setdefault((int(who), r["market"]), {"line": None, "open": None, "over": None, "under": None, "alts": []})
        if r["alternate"]:
            o = r["outcomes"][0]
            x["alts"].append([int(o["line"] + .5), o["price"]])
        else:
            over, under = r["outcomes"]
            x.update(line=over["line"], open=r["open_line"], over=over["price"], under=under["price"])
    return out
