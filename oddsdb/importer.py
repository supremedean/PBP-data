"""Past odds from a file into the database, through the same db.record as live collection. Nothing is invented.

    python -m oddsdb.importer FILE... --source KEY --league nfl --map MAP.json [--origin TEXT] [--rights TEXT]
                              [--games games.csv] [--players players.csv] [--home DIR]

FILE is CSV, JSON (a list, or one object a line), Parquet, or a historical event answer from The Odds API (no --map needed for those).

MAP.json, everything optional except what says where the needed fields are:
    "columns"  {our field: the file's column}. Fields: event, home, away, start, seen_at, book, market, side, line, price, player, team, updated_at
    "fixed"    {our field: the value for every row}
    "zone"     e.g. "America/New_York", for times written without an offset. Without it such times are refused
    "price_format"  "american" (default) or "decimal"
    "markets"  {their market name: "PTS", or {"key": "PTS", "period": "1H", "alternate": true}}
    "books"    {their book name: our book key}
    "sides"    {their word: over, under, home, away, draw, yes or no}. A team's name already means home or away
    "full_snapshots"  true only when every seen_at holds everything on offer, so that a price that is absent was pulled. Default false
    "time"     "closing" or "opening" when the file has no real times. Such files are refused: there is nowhere honest to put them

The registry only knows its own sources, so the map's market names are added while running to registry.SOURCES[source][league].

games.csv: league, espn_id, home, away, home_abbr, away_abbr, start_utc, status. players.csv: league, team_abbr, espn_id, name.
"""
import argparse
import csv
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

from sim.timeutil import iso, utc

from . import db as odds
from . import match as matching
from . import registry
from .quote import Look, Quote

NEEDED = ("event", "home", "away", "start", "seen_at", "book", "market", "side")
SIDES = ("over", "under", "home", "away", "draw", "yes", "no")
NO_TIME = ("the file gives no time for its prices, only '{}'. The database has no column for that and a time is never made up: "
           "it needs a schema change (a column saying which moment a price stands for) before these can be imported")


class Refused(Exception):
    pass


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip()) or v != v


def when(value, zone=None):
    """Epoch seconds. A time needs its offset, or the map's zone; a date alone is not a time."""
    if _blank(value):
        raise Refused("no time")
    if isinstance(value, str) and value.strip().replace(".", "", 1).isdigit():
        value = float(value)
    if isinstance(value, (int, float)):
        if not 1e8 < value < 1e11:
            raise Refused("time is not epoch seconds")
        return int(value)
    try:
        if not isinstance(value, datetime):
            text = str(value).strip()
            if len(text) <= 10:
                raise Refused("a date without a time of day")
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Refused("unreadable time") from None
    if value.tzinfo is None:
        if not zone:
            raise Refused("time without an offset and the map names no zone")
        z = ZoneInfo(zone)
        a, b = value.replace(tzinfo=z, fold=0), value.replace(tzinfo=z, fold=1)
        if a.utcoffset() != b.utcoffset():
            raise Refused("time falls in a clock change, so it could be either of two moments or none")
        value = a
    return int(utc(value).timestamp())


def price_of(value, form="american"):
    """An American whole number, None when there is no price, Refused when it can't be one."""
    if _blank(value):
        return None
    try:
        v = float(value)
        if form == "decimal":
            if not 1 < v < 100_000:
                raise Refused("impossible price")
            v = round((v - 1) * 100) if v >= 2 else round(-100 / (v - 1))
        if v != int(v) or abs(v) < 100:
            raise Refused("impossible price")
    except (ValueError, TypeError, OverflowError):
        raise Refused("impossible price") from None
    return int(v)


def _line(value):
    if _blank(value):
        return None
    try:
        v = float(value)
        if abs(v) > 100_000:
            raise ValueError
    except (ValueError, TypeError):
        raise Refused("unreadable line") from None
    return v


def load(path):
    """A file's rows as dicts, or its Odds API historical payloads. Returns ("rows"|"history", list)."""
    path = Path(path)
    kind = path.suffix.lower()
    if kind == ".parquet":
        return "rows", pl.read_parquet(path, hive_partitioning=False).to_dicts()
    if kind == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as f:
            return "rows", list(csv.DictReader(f))
    text = path.read_text(encoding="utf-8-sig")
    try:
        data = json.loads(text)
    except ValueError:
        data = [json.loads(x) for x in text.splitlines() if x.strip()]
    data = [data] if isinstance(data, dict) else data
    if not all(isinstance(x, dict) for x in data):
        raise Refused("not a list of objects")
    return ("history" if data and all("timestamp" in x and "data" in x for x in data) else "rows"), data


def register(db, source, league, spec):
    """Adds the map's market names to the registry for this run. A name can't change what it meant: that would relabel saved prices."""
    for name, m in spec.items():
        m = {"key": m} if isinstance(m, str) else m
        entry = (m["key"], m.get("period", "game"), bool(m.get("alternate", False)))
        if entry[0] not in registry.MARKETS or entry[1] not in registry.PERIODS:
            raise Refused(f"map market {name!r}: unknown key or period {entry[:2]}")
        saved = db.execute("""SELECT m.key, w.period, w.alternate FROM raw_market w JOIN source o ON o.id = w.source_id JOIN market m ON m.id = w.market_id
            WHERE o.key=? AND w.league=? AND w.name=?""", (source, league, name)).fetchone()
        known = registry.lookup(source, league, name) or (saved and (saved[0], saved[1], bool(saved[2])))
        if known and tuple(known) != entry:
            raise Refused(f"map market {name!r} is already {tuple(known)} for {source} {league}; it can't become {entry}")
        registry.SOURCES.setdefault(source, {}).setdefault(league, {})[name] = entry


def _from_rows(rows, spec, source, league, report):
    """{(event, seen_at): Look} from mapped rows."""
    columns, fixed = spec.get("columns", {}), spec.get("fixed", {})
    zone, form = spec.get("zone"), spec.get("price_format", "american")
    books = {**registry.SOURCE_BOOKS.get(source, {}), **spec.get("books", {})}
    moment = spec.get("time")
    if moment or not ("seen_at" in columns or "seen_at" in fixed):
        report["refused"][NO_TIME.format(moment or "nothing")] = len(rows)
        return {}
    missing = [f for f in NEEDED if f not in columns and f not in fixed]
    if missing:
        raise Refused(f"the map doesn't say where to find: {', '.join(missing)}")
    absent = sorted({c for c in columns.values() if rows and not any(c in r for r in rows)})
    if absent:
        raise Refused(f"no such column: {', '.join(absent)}")
    looks = {}
    for row in rows:
        get = lambda f: fixed[f] if f in fixed else row.get(columns.get(f))
        text = lambda f: None if _blank(get(f)) else str(get(f)).strip()
        try:
            if any(text(f) is None for f in ("event", "home", "away", "book", "market", "side")):
                raise Refused("a needed value is blank")
            ref, home, away = text("event"), text("home"), text("away")
            start, seen = when(get("start"), zone), when(get("seen_at"), zone)
            either = {home.lower(): "home", away.lower(): "away", "home": "home", "away": "away"}
            side = text("side")
            side = spec.get("sides", {}).get(side) or either.get(side.lower(), side.lower())
            team = text("team")
            team = either.get(team.lower(), team.lower()) if team else None
            updated = None if _blank(get("updated_at")) else when(get("updated_at"), zone)
            quote = Quote(books.get(text("book"), text("book")), text("market"), side, price_of(get("price"), form), _line(get("line")), text("player"), team, updated)
        except Refused as e:
            report["refused"][str(e)] = report["refused"].get(str(e), 0) + 1
            try:
                report["spoiled"].add((str(get("event")).strip(), when(get("seen_at"), zone)))
            except Refused:
                pass
            continue
        look = looks.setdefault((ref, seen), Look(source, league, ref, home, away, start, seen, [], [], live=seen >= start))
        if (look.home, look.away, look.start_at) != (home, away, start):
            report["refused"]["rows of one look disagree about the game"] = report["refused"].get("rows of one look disagree about the game", 0) + 1
            report["spoiled"].add((ref, seen))
            continue
        look.quotes.append(quote)
    return looks


def _from_history(payloads, source, league, report):
    try:
        from .adapters.the_odds_api import parse_history
    except ImportError:
        raise Refused("this is a The Odds API historical answer and oddsdb/adapters/the_odds_api.py has no parser for it") from None
    looks = {}
    for payload in payloads:
        data = payload.get("data") or {}
        markets = sorted({str(m.get("key")) for b in data.get("bookmakers") or [] for m in b.get("markets") or []})
        look, problems = parse_history(payload, league, markets, [])
        report["rows"] += sum(len(m.get("outcomes") or []) for b in data.get("bookmakers") or [] for m in b.get("markets") or [])
        for p in problems:
            report["refused"][p] = report["refused"].get(p, 0) + 1
        if look is None:
            continue
        look.source, look.asked, look.books = source, [], []
        if problems:
            report["spoiled"].add((look.ref, look.seen_at))
        kept = looks.setdefault((look.ref, look.seen_at), look)
        if kept is not look:
            kept.quotes += look.quotes
    return looks


def _refuse(report, reason, look):
    report["refused"][reason] = report["refused"].get(reason, 0) + 1
    report["spoiled"].add((look.ref, look.seen_at))


def _check(db, look, report, seen):
    """Drops repeats and anything db.record would choke on."""
    kept, offers = [], {}
    for q in look.quotes:
        key = (look.ref, look.seen_at, q)
        if key in seen:
            report["duplicates"] += 1
            continue
        seen.add(key)
        known = registry.lookup(look.source, look.league, q.raw_market)
        if not known:
            report["unmatched_markets"].add(q.raw_market)
        else:
            if q.side not in SIDES:
                _refuse(report, f"unknown side {q.side!r}", look)
                continue
            if known[2] and q.line is None:
                _refuse(report, "an alternate without a line", look)
                continue
            if known[0] == "TEAM_TOTAL" and q.team not in ("home", "away"):
                _refuse(report, "a team total that names no team", look)
                continue
            if registry.subject_kind(known[0]) == "player" and not q.player:
                _refuse(report, "a player price without a name", look)
                continue
            if q.price is not None and (type(q.price) is not int or abs(q.price) < 100):
                odds.issue(db, "price", f"{look.source} {look.league} {q.raw_market} {q.book}: {q.price!r}", look.seen_at)
                _refuse(report, "impossible price", look)
                continue
            slot = odds.hundredths(q.line) if known[2] else None
            offers.setdefault((q.book, q.raw_market, q.player, q.team, q.side, slot), set()).add((q.line, q.price))
        if not db.execute("SELECT 1 FROM book WHERE key=?", (q.book,)).fetchone():
            report["unknown_books"].add(q.book)
        kept.append(q)
    report["two_prices"] += sum(len(v) > 1 for v in offers.values())
    look.quotes = kept


def _guard(db, look, report):
    """db.record assumes each look is newer than the last. Prices older than what is saved for the same book and market are left out."""
    row = db.execute("SELECT r.id, r.start_at FROM event_ref r JOIN source o ON o.id = r.source_id WHERE o.key=? AND r.ref=?", (look.source, look.ref)).fetchone()
    if not row:
        return
    latest = db.execute("SELECT max(at) FROM (SELECT max(at) AS at FROM poll WHERE event_ref_id=?1 UNION ALL SELECT max(last_at) FROM selection WHERE event_ref_id=?1)", (row["id"],)).fetchone()[0]
    if latest is None or look.seen_at >= latest:
        return
    saved = {tuple(r) for r in db.execute("SELECT b.key, w.name FROM selection s JOIN book b ON b.id = s.book_id JOIN raw_market w ON w.id = s.raw_market_id WHERE s.event_ref_id=?", (row["id"],))}
    before = len(look.quotes)
    look.quotes = [q for q in look.quotes if (q.book, q.raw_market) not in saved]
    report["older_than_saved"] += before - len(look.quotes)
    look.start_at, look.asked, look.books = row["start_at"], [], []          # an old file doesn't move the start back or pull anything


def run(db, files, source, league, spec, matcher, origin=None, rights=None):
    """Imports the files, all their looks in time order. Returns one report for each file."""
    with odds.transaction(db):
        src = odds.source_id(db, source, origin, rights)
        register(db, source, league, spec.get("markets", {}))
    reports, looks, hashes = [], [], set()
    for path in files:
        report = {"file": str(path), "rows": 0, "looks": 0, "ticks": 0, "duplicates": 0, "two_prices": 0, "older_than_saved": 0, "refused": {},
                  "unmatched_games": set(), "unmatched_players": set(), "unmatched_markets": set(), "unknown_books": set(), "range": None, "gaps": [], "spoiled": set()}
        reports.append(report)
        try:
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            if digest in hashes or db.execute("SELECT 1 FROM batch WHERE sha256=?", (digest,)).fetchone():
                report["skipped"] = "already imported"
                continue
            hashes.add(digest)
            kind, rows = load(path)
            if kind == "history":
                found = _from_history(rows, source, league, report)
            else:
                report["rows"] = len(rows)
                found = _from_rows(rows, spec, source, league, report)
        except (Refused, OSError, ValueError, pl.exceptions.PolarsError) as e:
            report["error"] = str(e)
            continue
        report["digest"] = digest
        seen, books = set(), {}
        for look in found.values():
            books.setdefault(look.ref, set()).update(q.book for q in look.quotes)
        for look in found.values():
            _check(db, look, report, seen)
            look.books = sorted(books[look.ref])
            if spec.get("full_snapshots") and (look.ref, look.seen_at) not in report["spoiled"]:
                mapped = spec.get("markets", {})
                look.asked = sorted(set(mapped) | {q.raw_market for q in look.quotes})
            looks.append((look, report))
    refs, starts = {}, {}
    for look, report in sorted(looks, key=lambda x: (x[0].seen_at, x[0].ref)):
        _guard(db, look, report)
        if not look.quotes and not look.asked:
            continue
        done = odds.record(db, look, matcher)
        report["looks"] += 1
        report["ticks"] += done["changed"] + done["gone"]
        report["range"] = [min(look.seen_at, (report["range"] or [look.seen_at])[0]), max(look.seen_at, (report["range"] or [0, 0])[1])]
        ref = db.execute("SELECT r.id, r.event_id FROM event_ref r WHERE r.source_id=? AND r.ref=?", (src, look.ref)).fetchone()
        starts.setdefault(id(report), []).append(look.start_at)
        refs.setdefault(id(report), set()).add(ref["id"])
        if ref["event_id"] is None:
            report["unmatched_games"].add(f"{look.away} at {look.home} {iso(datetime.fromtimestamp(look.start_at, timezone.utc))}")
    for report in reports:
        report.pop("spoiled")
        digest = report.pop("digest", None)
        for ref_id in refs.get(id(report), ()):
            report["unmatched_players"].update(r[0] for r in db.execute("SELECT name FROM player_ref WHERE event_ref_id=? AND player_id IS NULL", (ref_id,)))
        if id(report) in starts:
            report["gaps"] = [f"{r['espn_id']} {r['away']} at {r['home']} {iso(datetime.fromtimestamp(r['start_at'], timezone.utc))}" for r in db.execute(
                """SELECT * FROM event e WHERE league=? AND start_at BETWEEN ? AND ? AND NOT EXISTS (SELECT 1 FROM event_ref f JOIN selection s ON s.event_ref_id = f.id
                WHERE f.event_id = e.id) ORDER BY start_at""", (league, min(starts[id(report)]), max(starts[id(report)])))]
        for k in ("unmatched_games", "unmatched_players", "unmatched_markets", "unknown_books"):
            report[k] = sorted(report[k])
        if report["range"]:
            report["range"] = [iso(datetime.fromtimestamp(t, timezone.utc)) for t in report["range"]]
        # A file that gave nothing is not noted, so it can be imported again once the map is fixed.
        if digest and report["looks"]:
            with odds.transaction(db):
                db.execute("INSERT INTO batch(source_id, file, sha256, at, looks, ticks, note) VALUES(?,?,?,?,?,?,?)",
                           (src, report["file"], digest, int(time.time()), report["looks"], report["ticks"], json.dumps(report)))
    return reports


def extra(games, players, games_file=None, players_file=None):
    """The site's games and players with more from the two CSV files."""
    games, players = list(games), {k: set(v) for k, v in players.items()}
    if games_file:
        with open(games_file, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                games.append((r["league"], r["espn_id"], r["home"], r["away"], r["home_abbr"], r["away_abbr"], when(r["start_utc"]), r["status"]))
    if players_file:
        with open(players_file, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                players.setdefault((r["league"], r["team_abbr"]), set()).add((r["espn_id"] or None, r["name"]))
    return games, players


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m oddsdb.importer")
    p.add_argument("files", nargs="+")
    p.add_argument("--source", required=True)
    p.add_argument("--league", required=True, choices=("nfl", "nba"))
    p.add_argument("--map")
    p.add_argument("--origin")
    p.add_argument("--rights")
    p.add_argument("--games")
    p.add_argument("--players")
    p.add_argument("--home", type=Path, default=odds.DEFAULT)
    a = p.parse_args(argv)
    try:
        spec = json.loads(Path(a.map).read_text(encoding="utf-8")) if a.map else {}
        db = odds.connect(a.home / "odds.db")
        matcher = matching.Matcher(db, *extra(*matching.site(), a.games, a.players))
        reports = run(db, a.files, a.source, a.league, spec, matcher, a.origin, a.rights)
    except (Refused, OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(reports, indent=1))
    return 1 if any("error" in r or (r["rows"] and not r["looks"]) for r in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
