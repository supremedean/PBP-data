"""The odds database: SQLite, append-only, storing a price only when it changes. README.md explains the design.

    selection   one thing you can bet on: a game, source, book, market, period, player or team, side, and for an alternate its line
    tick        what that selection showed from `seen_at` on. A new row only when the line, price or availability changes
    poll        every request, changed or not. A price is known to have held until the last good poll that asked for its market

Times are whole seconds since 1970 in UTC, lines are hundredths, prices are American. The database file never belongs in this repo.
"""
import json
import os
import sqlite3
import time
from pathlib import Path

from . import registry

NO_SLOT = -10_000_000            # a main market has no fixed line, so all its lines share one selection
OPEN, GONE = 0, 1
SIDES = ("over", "under", "home", "away", "draw", "yes", "no")
SCHEMA = 1
DEFAULT = Path(os.environ.get("PBP_ODDS_HOME", "~/PlayByPlay/odds")).expanduser()
TABLES = """
CREATE TABLE source(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, origin TEXT, rights TEXT);
CREATE TABLE book(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL);
CREATE TABLE market(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('game','team','player')));
CREATE TABLE raw_market(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES source, league TEXT NOT NULL, name TEXT NOT NULL,
    market_id INTEGER REFERENCES market, period TEXT, alternate INTEGER, UNIQUE(source_id, league, name));
CREATE TABLE event(id INTEGER PRIMARY KEY, league TEXT NOT NULL, season INTEGER NOT NULL, espn_id TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    start_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'scheduled', UNIQUE(league, espn_id));
CREATE TABLE event_ref(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES source, league TEXT NOT NULL, ref TEXT NOT NULL, home TEXT NOT NULL,
    away TEXT NOT NULL, start_at INTEGER NOT NULL, event_id INTEGER REFERENCES event, UNIQUE(source_id, ref));
CREATE TABLE start_change(event_ref_id INTEGER NOT NULL REFERENCES event_ref, seen_at INTEGER NOT NULL, was INTEGER NOT NULL, start_at INTEGER NOT NULL,
    PRIMARY KEY(event_ref_id, seen_at)) WITHOUT ROWID;
CREATE TABLE player(id INTEGER PRIMARY KEY, league TEXT NOT NULL, espn_id TEXT, name TEXT NOT NULL, folded TEXT NOT NULL, team TEXT, UNIQUE(league, espn_id));
CREATE INDEX player_name ON player(league, folded);
CREATE TABLE player_ref(id INTEGER PRIMARY KEY, event_ref_id INTEGER NOT NULL REFERENCES event_ref, name TEXT NOT NULL, player_id INTEGER REFERENCES player,
    how TEXT NOT NULL CHECK(how IN ('id','name','alias','review','unmatched','ambiguous')), UNIQUE(event_ref_id, name));
CREATE TABLE selection(id INTEGER PRIMARY KEY, event_ref_id INTEGER NOT NULL REFERENCES event_ref, book_id INTEGER NOT NULL REFERENCES book,
    raw_market_id INTEGER NOT NULL REFERENCES raw_market, player_ref_id INTEGER NOT NULL DEFAULT 0, team TEXT NOT NULL DEFAULT '',
    side TEXT NOT NULL CHECK(side IN ('over','under','home','away','draw','yes','no')), slot INTEGER NOT NULL,
    first_at INTEGER NOT NULL, last_at INTEGER NOT NULL, line INTEGER, price INTEGER, status INTEGER NOT NULL,
    UNIQUE(event_ref_id, book_id, raw_market_id, player_ref_id, team, side, slot));
CREATE TABLE tick(selection_id INTEGER NOT NULL REFERENCES selection, seen_at INTEGER NOT NULL, line INTEGER,
    price INTEGER CHECK(price IS NULL OR abs(price) >= 100), status INTEGER NOT NULL CHECK(status IN (0,1)), live INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER, PRIMARY KEY(selection_id, seen_at)) WITHOUT ROWID;
CREATE TABLE ask(id INTEGER PRIMARY KEY, books TEXT NOT NULL, markets TEXT NOT NULL, UNIQUE(books, markets));
CREATE TABLE poll(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES source, event_ref_id INTEGER REFERENCES event_ref, ask_id INTEGER REFERENCES ask,
    at INTEGER NOT NULL, ok INTEGER NOT NULL, ms INTEGER, bytes INTEGER, rows INTEGER, changed INTEGER, gone INTEGER, cost INTEGER, error TEXT);
CREATE INDEX poll_event ON poll(event_ref_id, at);
CREATE INDEX poll_time ON poll(at);
CREATE TABLE issue(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, detail TEXT NOT NULL, first_at INTEGER NOT NULL, last_at INTEGER NOT NULL,
    times INTEGER NOT NULL DEFAULT 1, done INTEGER NOT NULL DEFAULT 0, UNIQUE(kind, detail));
CREATE TABLE batch(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES source, file TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, at INTEGER NOT NULL,
    looks INTEGER, ticks INTEGER, note TEXT);
CREATE TABLE archive(event_ref_id INTEGER PRIMARY KEY REFERENCES event_ref, file TEXT NOT NULL, sha256 TEXT NOT NULL, ticks INTEGER NOT NULL,
    written_at INTEGER NOT NULL, verified_at INTEGER);
CREATE TRIGGER tick_never_changes BEFORE UPDATE ON tick BEGIN SELECT RAISE(ABORT, 'a saved price is never changed'); END;
CREATE TRIGGER tick_kept_until_archived BEFORE DELETE ON tick WHEN NOT EXISTS (SELECT 1 FROM selection s JOIN archive a USING(event_ref_id)
    WHERE s.id = OLD.selection_id AND a.verified_at IS NOT NULL) BEGIN SELECT RAISE(ABORT, 'a price is only removed after its archive is verified'); END;
-- Every saved price with its names and the numbers that follow from it. The no-vig chance needs both sides, so probability.py gives it.
CREATE VIEW observation AS
SELECT t.selection_id, r.league, e.season, e.id AS event_id, e.espn_id, r.ref AS source_event, coalesce(e.home, r.home) AS home, coalesce(e.away, r.away) AS away, coalesce(e.start_at, r.start_at) AS start_at,
    o.key AS source, b.key AS book, m.key AS market, m.name AS market_name, m.kind, w.name AS raw_market, w.period, w.alternate,
    p.id AS player_id, p.espn_id AS player_espn_id, n.name AS source_player, n.how AS player_match, s.team, s.side, t.line / 100.0 AS line, t.price,
    CASE WHEN t.price > 0 THEN 1 + t.price / 100.0 ELSE 1 - 100.0 / t.price END AS decimal_odds,
    CASE WHEN t.price > 0 THEN 100.0 / (100 + t.price) ELSE t.price / (t.price - 100.0) END AS implied,
    t.status, t.live, t.seen_at, t.updated_at
FROM tick t JOIN selection s ON s.id = t.selection_id JOIN event_ref r ON r.id = s.event_ref_id LEFT JOIN event e ON e.id = r.event_id
    JOIN source o ON o.id = r.source_id JOIN book b ON b.id = s.book_id JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id
    LEFT JOIN player_ref n ON n.id = s.player_ref_id LEFT JOIN player p ON p.id = n.player_id;
"""


def connect(path=None, create=True):
    path = Path(path) if path else DEFAULT / "odds.db"
    if not create and not path.exists():
        raise FileNotFoundError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    for p in ("journal_mode=WAL", "synchronous=FULL", "foreign_keys=ON", "busy_timeout=30000", "recursive_triggers=ON"):
        db.execute(f"PRAGMA {p}")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA:
        raise RuntimeError(f"{path} was made by newer code (schema {version})")
    if version == 0:
        try:
            db.executescript("BEGIN IMMEDIATE;" + TABLES + f"PRAGMA user_version={SCHEMA};COMMIT;")
        except sqlite3.OperationalError:     # another program made the same file a moment earlier
            if db.in_transaction:
                db.execute("ROLLBACK")
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                raise
    with transaction(db):
        db.executemany("INSERT INTO market(key, name, kind) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET name=excluded.name",
                       [(k, n, registry.subject_kind(k)) for k, n in registry.MARKETS.items()])
        db.executemany("INSERT INTO book(key, name) VALUES(?,?) ON CONFLICT(key) DO NOTHING", registry.BOOKS.items())
    return db


class transaction:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.db.execute("ROLLBACK" if kind else "COMMIT")


def _id(db, table, **cols):
    """The row with these values, added if new."""
    names = list(cols)
    row = db.execute(f"SELECT id FROM {table} WHERE " + " AND ".join(f"{n} IS ?" for n in names), list(cols.values())).fetchone()
    return row[0] if row else db.execute(f"INSERT INTO {table}({','.join(names)}) VALUES({','.join('?' * len(names))})", list(cols.values())).lastrowid


def source_id(db, key, origin=None, rights=None):
    db.execute("INSERT INTO source(key, origin, rights) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET origin=coalesce(excluded.origin, origin), rights=coalesce(excluded.rights, rights)", (key, origin, rights))
    return db.execute("SELECT id FROM source WHERE key=?", (key,)).fetchone()[0]


def issue(db, kind, detail, at):
    db.execute("INSERT INTO issue(kind, detail, first_at, last_at) VALUES(?,?,?,?) ON CONFLICT(kind, detail) DO UPDATE SET last_at=max(last_at, excluded.last_at), times=times+1", (kind, detail, at, at))


def log_poll(db, source, at, ok, ref_id=None, ask_id=None, **more):
    """One request, whether or not it worked. `more`: ms, bytes, rows, changed, gone, cost, error."""
    more = {"source_id": source_id(db, source), "at": at, "ok": int(ok), "event_ref_id": ref_id, "ask_id": ask_id, **more}
    return db.execute(f"INSERT INTO poll({','.join(more)}) VALUES({','.join('?' * len(more))})", list(more.values())).lastrowid


def hundredths(line):
    return None if line is None else round(line * 100)


def event_ref(db, look, match):
    """The source's game. `match(league, home, away, start_at)` gives our event id or None; a changed start is kept in start_change."""
    src = source_id(db, look.source)
    row = db.execute("SELECT * FROM event_ref WHERE source_id=? AND ref=?", (src, look.ref)).fetchone()
    if row is None:
        event = match.event(look.league, look.home, look.away, look.start_at)
        return db.execute("INSERT INTO event_ref(source_id, league, ref, home, away, start_at, event_id) VALUES(?,?,?,?,?,?,?)",
                          (src, look.league, look.ref, look.home, look.away, look.start_at, event)).lastrowid
    newest = db.execute("SELECT max(at) FROM poll WHERE event_ref_id=? AND ok=1", (row["id"],)).fetchone()[0]
    if row["start_at"] != look.start_at and look.seen_at >= (newest or 0):
        db.execute("INSERT OR IGNORE INTO start_change VALUES(?,?,?,?)", (row["id"], look.seen_at, row["start_at"], look.start_at))
        db.execute("UPDATE event_ref SET start_at=? WHERE id=?", (look.start_at, row["id"]))
    if row["event_id"] is None:
        event = match.event(look.league, look.home, look.away, look.start_at)
        if event:
            db.execute("UPDATE event_ref SET event_id=? WHERE id=?", (event, row["id"]))
    return row["id"]


def record(db, look, match, **poll):
    """Saves one Look and its poll in one transaction. Returns {"rows", "changed", "gone"}.

    A selection the look asked for but didn't get back is marked gone, so a pulled market is never read as a live price.
    Nothing is dropped quietly: an unknown market or book, a double line or an impossible price becomes an issue.
    """
    count = {"rows": 0, "changed": 0, "gone": 0}
    with transaction(db):
        ref = event_ref(db, look, match)
        if db.execute("SELECT event_id FROM event_ref WHERE id=?", (ref,)).fetchone()[0] is None and look.league not in registry.NO_ROSTERS:
            issue(db, "game", f"{look.source} {look.league}: {look.away} at {look.home}", look.seen_at)
        src, books, markets, players, seen, refused = source_id(db, look.source), {}, {}, {}, {}, set()
        for q in look.quotes:
            if q.raw_market not in markets:
                known = registry.lookup(look.source, look.league, q.raw_market)
                key = db.execute("SELECT id FROM market WHERE key=?", (known[0],)).fetchone()[0] if known else None
                row = _id(db, "raw_market", source_id=src, league=look.league, name=q.raw_market)
                if known:
                    was = tuple(db.execute("SELECT market_id, period, alternate FROM raw_market WHERE id=?", (row,)).fetchone())
                    if was[0] is None:
                        db.execute("UPDATE raw_market SET market_id=?, period=?, alternate=? WHERE id=?", (key, known[1], int(known[2]), row))
                    elif was != (key, known[1], int(known[2])):
                        raise ValueError(f"{look.source} {look.league} {q.raw_market} already means something else in this database")
                markets[q.raw_market] = (row, known)
            market, known = markets[q.raw_market]
            where = f"{look.source} {look.league} {q.raw_market}"
            if not known:
                issue(db, "market", where, look.seen_at)
                continue
            if q.side not in SIDES:
                issue(db, "side", f"{where} {q.book}: {q.side!r}", look.seen_at)
                continue
            if known[2] and q.line is None:
                issue(db, "line", f"{where} {q.book}: an alternate without a line", look.seen_at)
                continue
            if q.book not in books:
                row = db.execute("SELECT id FROM book WHERE key=?", (q.book,)).fetchone()
                if row is None:
                    issue(db, "book", f"{look.source}: {q.book}", look.seen_at)
                books[q.book] = row and row[0]
            if books[q.book] is None:
                continue
            who = 0
            if q.player:
                if q.player not in players:
                    players[q.player] = match.player_ref(ref, q.player, look.seen_at)
                who = players[q.player]
            elif registry.subject_kind(known[0]) == "player":
                issue(db, "player", f"{where}: a price without a name", look.seen_at)
                continue
            line = hundredths(q.line)
            key = (books[q.book], market, who, q.team or "", q.side, line if known[2] else NO_SLOT)
            if q.price is not None and (type(q.price) is not int or abs(q.price) < 100):
                # It was offered, so it isn't gone, but we can't say at what price.
                issue(db, "price", f"{where} {q.book}: {q.price!r}", look.seen_at)
                refused.add(key)
                continue
            seen.setdefault(key, []).append((line, q.price, q.updated_at))
        have = {(s["book_id"], s["raw_market_id"], s["player_ref_id"], s["team"], s["side"], s["slot"]): s for s in db.execute("SELECT * FROM selection WHERE event_ref_id=?", (ref,))}
        for key in refused:
            have.pop(key, None)
        checked = {}                         # (book, market) to the newest good look that asked for it
        for a in db.execute("SELECT a.books, a.markets, max(p.at) AS at FROM poll p JOIN ask a ON a.id = p.ask_id WHERE p.event_ref_id=? AND p.ok=1 GROUP BY a.id", (ref,)):
            for b in a["books"].split(","):
                for m in a["markets"].split(","):
                    checked[b, m] = max(checked.get((b, m), 0), a["at"])
        book_of, market_of = ({r["id"]: r[c] for r in db.execute(f"SELECT id, {c} FROM {t}")} for t, c in (("book", "key"), ("raw_market", "name")))
        newest = lambda key: checked.get((book_of[key[0]], market_of[key[1]]), 0)
        for key, offers in seen.items():
            if len({o[:2] for o in offers}) > 1:
                # A main market with two lines: we can't tell which is current, so neither is saved and the old one is left to the gap check.
                issue(db, "two prices", f"{look.source} {look.league} game {look.ref} selection {key}", look.seen_at)
                have.pop(key, None)
                continue
            line, price, updated = offers[0]
            count["rows"] += 1
            count["changed"] += _tick(db, ref, key, have.pop(key, None), look, line, price, OPEN, updated, newest(key))
        asked = {markets[m][0] for m in look.asked if m in markets} | {r[0] for r in db.execute("SELECT id, name FROM raw_market WHERE source_id=? AND league=?", (src, look.league)) if r[1] in set(look.asked)}
        asked_books = {r[0] for r in db.execute("SELECT id, key FROM book") if r[1] in set(look.books)}
        for key, s in have.items():
            if s["status"] == OPEN and key[1] in asked and key[0] in asked_books:
                count["gone"] += _tick(db, ref, key, s, look, None, None, GONE, None, newest(key))
        ask = _id(db, "ask", books=",".join(sorted(look.books)), markets=",".join(sorted(look.asked)))
        log_poll(db, look.source, look.seen_at, True, ref, ask, **count, **poll)
    return count


def _tick(db, ref, key, old, look, line, price, status, updated, newest):
    """Adds a tick when something changed. Returns 1 if it did. A look older than `newest` changes nothing."""
    if old is None:
        row = db.execute("INSERT INTO selection(event_ref_id, book_id, raw_market_id, player_ref_id, team, side, slot, first_at, last_at, line, price, status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (ref, *key, look.seen_at, look.seen_at, line, price, status)).lastrowid
    else:
        row = old["id"]
        if look.seen_at <= old["last_at"] or look.seen_at < newest:
            now = db.execute("SELECT line, price, status FROM tick WHERE selection_id=? AND seen_at<=? ORDER BY seen_at DESC LIMIT 1", (row, look.seen_at)).fetchone()
            if now is None or tuple(now) != (line, price, status):
                issue(db, "out of order", f"{look.source} {look.league} game {look.ref} at {look.seen_at}", look.seen_at)
            return 0
        if (old["line"], old["price"], old["status"]) == (line, price, status):
            return 0
        db.execute("UPDATE selection SET last_at=?, line=?, price=?, status=? WHERE id=?", (look.seen_at, line, price, status, row))
    db.execute("INSERT INTO tick VALUES(?,?,?,?,?,?,?)", (row, look.seen_at, line, price, status, int(look.live), updated))
    return 1


def board(db, ref_id, at=None):
    """One game's prices as they stood at a moment, each with `checked_at`, the last good poll by then that asked for its market.

    Only what had been read by `at` is used, so this is what a prediction dated `at` may see.
    """
    at = int(time.time()) if at is None else at
    checked = {}
    for p in db.execute("SELECT p.at, a.books, a.markets FROM poll p JOIN ask a ON a.id = p.ask_id WHERE p.event_ref_id=? AND p.ok=1 AND p.at<=? ORDER BY p.at", (ref_id, at)):
        for b in p["books"].split(","):
            for m in p["markets"].split(","):
                checked[b, m] = p["at"]
    rows = db.execute("""SELECT o.*, min(f.seen_at) AS first_at FROM observation o JOIN selection s ON s.id = o.selection_id JOIN tick f ON f.selection_id = s.id
        WHERE s.event_ref_id = ? AND o.seen_at = (SELECT max(seen_at) FROM tick WHERE selection_id = s.id AND seen_at <= ?) GROUP BY s.id""", (ref_id, at))
    return [{**dict(r), "checked_at": checked.get((r["book"], r["raw_market"]))} for r in rows]


def last_pregame(db, ref_id):
    """The last prices seen before the start. Last seen, not proven closing: `checked_at` says how close to the start we looked."""
    start = db.execute("SELECT start_at FROM event_ref WHERE id=?", (ref_id,)).fetchone()[0]
    return board(db, ref_id, start - 1)


def status(db):
    size = lambda q, *a: db.execute(q, a).fetchone()[0]
    return {t: size(f"SELECT count(*) FROM {t}") for t in ("event_ref", "selection", "tick", "poll", "issue")}


if __name__ == "__main__":
    print(json.dumps(status(connect()), indent=1))
