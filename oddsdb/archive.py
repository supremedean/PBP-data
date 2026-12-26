"""Finished games move from SQLite to Parquet, get verified, get backed up, and only then leave hot storage.

    home/odds.db                                                          hot storage (db.py)
    home/archive/league=nfl/season=2026/date=2026-12-27/<source>-<event>.parquet         every tick of one game, self-contained
    home/archive_polls/league=nfl/season=2026/date=2026-12-27/<source>-<event>.parquet   every request for that game, so freshness survives
    home/config.json                                                      {"backup": folder, "keep_days": 30, "allow_same_volume": false}

The ticks file carries its polls file's sha256 in its metadata, so archive.sha256 vouches for both.
A file is replaced by writing `.<name>.tmp`, noting the new sha256, then renaming; a crash in between is finished on the next run.

    python -m oddsdb.archive daily|check|backup|restore-check [--home DIR] [--target DIR]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import polars as pl

from sim.timeutil import EASTERN

from . import db as odds
from .match import season_of

ZSTD = 9                          # size.py compares 3, 9 and 15: they differ by under 2% and in well under a second a game
KEEP_DAYS = 30
FINISHED = 12 * 3600              # a game this long after its start is over
CAT = pl.Categorical
SIDES = pl.Enum(["over", "under", "home", "away", "draw", "yes", "no"])
HOWS = pl.Enum(["id", "name", "alias", "review", "unmatched", "ambiguous"])
SCHEMA = {"source": CAT, "source_event": pl.String, "espn_id": pl.String, "home": CAT, "away": CAT, "home_abbr": CAT, "away_abbr": CAT, "start_at": pl.UInt32,
          "book": CAT, "market": CAT, "raw_market": CAT, "period": CAT, "alternate": pl.Boolean, "player_espn_id": pl.String, "source_player": CAT,
          "player_match": HOWS, "team": CAT, "side": SIDES, "slot": pl.Int32, "line": pl.Int32, "price": pl.Int32, "status": pl.UInt8, "live": pl.Boolean,
          "seen_at": pl.UInt32, "updated_at": pl.UInt32}
IDENTITY = ("book", "raw_market", "source_player", "team", "side", "slot")        # one selection within one game's file
ORDER = ("market", "raw_market", "source_player", "team", "side", "slot", "book", "seen_at")
POLL_SCHEMA = {"source": CAT, "source_event": pl.String, "at": pl.UInt32, "ok": pl.Boolean, "ms": pl.Int32, "bytes": pl.Int32, "rows": pl.Int32,
               "changed": pl.Int32, "gone": pl.Int32, "cost": pl.Int32, "error": pl.String, "books": CAT, "markets": CAT}
HIVE = {"league": pl.String, "season": pl.Int32, "date": pl.Date}

_DESCRIBE = """o.key, r.ref, e.espn_id, r.home, r.away, e.home, e.away, coalesce(e.start_at, r.start_at), b.key, m.key, w.name, w.period, w.alternate,
    p.espn_id, n.name, n.how, s.team, s.side, nullif(s.slot, %d)""" % odds.NO_SLOT
_JOINS = """JOIN event_ref r ON r.id = s.event_ref_id LEFT JOIN event e ON e.id = r.event_id JOIN source o ON o.id = r.source_id
    JOIN book b ON b.id = s.book_id JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id
    LEFT JOIN player_ref n ON n.id = s.player_ref_id LEFT JOIN player p ON p.id = n.player_id WHERE s.event_ref_id = ?"""


class ArchiveError(Exception):
    pass


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _matches(path, digest):
    return Path(path).is_file() and sha(path) == digest


def _fsync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _tmp(path):
    return path.with_name(f".{path.name}.tmp")


def _rename(tmp, path):
    os.replace(tmp, path)
    _fsync(path.parent)


def _settle(path, digest):
    """Finishes a replacement that stopped between noting the new sha256 and renaming."""
    if not _matches(path, digest) and _matches(_tmp(path), digest):
        _rename(_tmp(path), path)
    return _matches(path, digest)


def _polls_path(path):
    return Path(str(path).replace("/archive/league=", "/archive_polls/league="))


def _polls_sha(path):
    return pl.read_parquet_metadata(path).get("polls_sha256")


def _safe(text):
    clean = re.sub(r"[^A-Za-z0-9._-]", "_", text)
    return clean if clean == text else f"{clean}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"


def _ref(db, ref_id):
    row = db.execute("""SELECT r.id, r.league, r.ref, o.key AS source, coalesce(e.start_at, r.start_at) AS start_at
        FROM event_ref r JOIN source o ON o.id = r.source_id LEFT JOIN event e ON e.id = r.event_id WHERE r.id = ?""", (ref_id,)).fetchone()
    if row is None:
        raise ArchiveError(f"no game {ref_id}")
    return row


def relative(ref):
    day = datetime.fromtimestamp(ref["start_at"], EASTERN).date().isoformat()
    return f"archive/league={ref['league']}/season={season_of(ref['league'], ref['start_at'])}/date={day}/{_safe(ref['source'])}-{_safe(ref['ref'])}.parquet"


def _frame(rows, schema):
    return pl.DataFrame([tuple(r) for r in rows], schema=schema, orient="row", strict=False)


def _ticks(db, ref_id):
    return _frame(db.execute(f"SELECT {_DESCRIBE}, t.line, t.price, t.status, t.live, t.seen_at, t.updated_at FROM tick t JOIN selection s ON s.id = t.selection_id {_JOINS}", (ref_id,)), SCHEMA)


def _polls(db, ref_id):
    return _frame(db.execute("""SELECT o.key, r.ref, p.at, p.ok, p.ms, p.bytes, p.rows, p.changed, p.gone, p.cost, p.error, a.books, a.markets FROM poll p
        JOIN event_ref r ON r.id = p.event_ref_id JOIN source o ON o.id = p.source_id LEFT JOIN ask a ON a.id = p.ask_id WHERE p.event_ref_id = ?""", (ref_id,)), POLL_SCHEMA)


def _read(path):
    return pl.read_parquet(path, hive_partitioning=False)


def _archive_row(db, ref_id):
    return db.execute("SELECT * FROM archive WHERE event_ref_id=?", (ref_id,)).fetchone()


def _old(db, home, row):
    """The files already written for a game, checked. Anything wrong stops the rewrite: they may hold the only copy."""
    path = Path(home) / row["file"]
    if not _settle(path, row["sha256"]):
        raise ArchiveError(f"{row['file']} is missing or changed; restore it from the backup before archiving again")
    polls = _polls_path(path)
    if not _settle(polls, _polls_sha(path)):
        raise ArchiveError(f"the polls file of {row['file']} is missing or changed; restore it from the backup before archiving again")
    return path, _read(path), _read(polls)


def write(db, ref_id, home, level=ZSTD):
    """Writes one finished game. Returns the file's path, or None when there is nothing to save.

    A second write keeps every row of the first, even those already pruned from the database. It clears verified_at.
    """
    home, ref = Path(home), _ref(db, ref_id)
    row = _archive_row(db, ref_id)
    with odds.transaction(db):                      # one consistent read
        ticks, polls = _ticks(db, ref_id), _polls(db, ref_id)
        named = [tuple(r) for r in db.execute(f"SELECT {_DESCRIBE} FROM selection s {_JOINS}", (ref_id,))]
    old_path = None
    if row:
        old_path, old_ticks, old_polls = _old(db, home, row)
        # Rows only the file still has take today's names, so a player settled after pruning is settled here too.
        names = list(SCHEMA)[:-6]
        now = {tuple(r[names.index(c)] for c in IDENTITY): r for r in _frame(named, {c: SCHEMA[c] for c in names}).rows()}
        have = {tuple(r[c] for c in IDENTITY) + (r["seen_at"],) for r in ticks.iter_rows(named=True)}
        kept = []
        for r in old_ticks.iter_rows(named=True):
            key = tuple(r[c] for c in IDENTITY)
            if key + (r["seen_at"],) not in have:
                kept.append(tuple(now.get(key, [r[c] for c in names])) + tuple(r[c] for c in list(SCHEMA)[-6:]))
        ticks = pl.concat([ticks, _frame(kept, SCHEMA)])
        seen = set(polls.rows())
        polls = pl.concat([polls, _frame([p for p in old_polls.rows() if p not in seen], POLL_SCHEMA)])
    if ticks.is_empty():
        return None
    rel = relative(ref)
    path = home / rel
    poll_path = _polls_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    poll_path.parent.mkdir(parents=True, exist_ok=True)
    polls.sort("at").write_parquet(_tmp(poll_path), compression="zstd", compression_level=level)
    _fsync(_tmp(poll_path))
    ticks.sort(ORDER, nulls_last=False).write_parquet(_tmp(path), compression="zstd", compression_level=level, metadata={"polls_sha256": sha(_tmp(poll_path))})
    _fsync(_tmp(path))
    with odds.transaction(db):
        db.execute("""INSERT INTO archive(event_ref_id, file, sha256, ticks, written_at, verified_at) VALUES(?,?,?,?,?,NULL) ON CONFLICT(event_ref_id)
            DO UPDATE SET file=excluded.file, sha256=excluded.sha256, ticks=excluded.ticks, written_at=excluded.written_at, verified_at=NULL""",
                   (ref_id, rel, sha(_tmp(path)), ticks.height, int(time.time())))
    _rename(_tmp(poll_path), poll_path)
    _rename(_tmp(path), path)
    if old_path and old_path != path:               # the game moved to another day
        old_path.unlink(missing_ok=True)
        _polls_path(old_path).unlink(missing_ok=True)
    return path


def _missing(db, ref_id, path):
    """What the database holds for a game that its files don't: (ticks, polls)."""
    return (len(set(_ticks(db, ref_id).rows()) - set(_read(path).rows())),
            len(set(_polls(db, ref_id).rows()) - set(_read(_polls_path(path)).rows())))


def verify(db, ref_id, home):
    """Reads the files back and compares them with the database. Sets archive.verified_at only when everything agrees."""
    row = _archive_row(db, ref_id)
    if row is None:
        return False
    path = Path(home) / row["file"]
    good = _settle(path, row["sha256"]) and _settle(_polls_path(path), _polls_sha(path))
    with odds.transaction(db):
        good = good and _read(path).height == row["ticks"] and _missing(db, ref_id, path) == (0, 0)
        db.execute("UPDATE archive SET verified_at=? WHERE event_ref_id=?", (int(time.time()) if good else None, ref_id))
    return good


def prune(db, home, keep_days=KEEP_DAYS, target=None, now=None, errors=None):
    """Removes the ticks of games over for more than `keep_days`, when the archive still proves to hold them (and the backup too, if `target`).

    Selections and polls stay. Returns the number of ticks removed; reasons for keeping a game are added to `errors`.
    """
    home, now = Path(home), int(time.time()) if now is None else now
    errors = [] if errors is None else errors
    if target is not None and not Path(target).is_dir():
        errors.append(f"prune: nothing removed, the backup folder {target} is not there")
        return 0
    removed = 0
    due = db.execute("""SELECT a.event_ref_id AS id, a.file, a.sha256 FROM archive a JOIN event_ref r ON r.id = a.event_ref_id LEFT JOIN event e ON e.id = r.event_id
        WHERE a.verified_at IS NOT NULL AND max(r.start_at, coalesce(e.start_at, 0)) < ? AND EXISTS (SELECT 1 FROM selection s JOIN tick t ON t.selection_id = s.id
        WHERE s.event_ref_id = a.event_ref_id)""", (now - FINISHED - keep_days * 86400,)).fetchall()
    for row in due:
        try:
            with odds.transaction(db):              # no tick can arrive between the last look at the file and the delete
                path = home / row["file"]
                if not _matches(path, row["sha256"]) or not _matches(_polls_path(path), _polls_sha(path)):
                    raise ArchiveError("the archive no longer matches its sha256")
                if target is not None:
                    copy = Path(target) / row["file"]
                    if not _matches(copy, row["sha256"]) or not _matches(_polls_path(copy), _polls_sha(path)):
                        raise ArchiveError("the backup copy is missing or differs")
                if _missing(db, row["id"], path)[0]:
                    raise ArchiveError("there are prices newer than the archive")
                removed += db.execute("DELETE FROM tick WHERE selection_id IN (SELECT id FROM selection WHERE event_ref_id=?)", (row["id"],)).rowcount
        except Exception as e:
            errors.append(f"prune {row['file']}: {e}")
    return removed


def scan(home, league=None, season=None):
    """A LazyFrame over every archived tick, with league, season and date from the folders."""
    root = Path(home) / "archive"
    if not any(root.glob("league=*/season=*/date=*/*.parquet")):
        return pl.LazyFrame(schema={**SCHEMA, **HIVE})
    frame = pl.scan_parquet(str(root / "**" / "*.parquet"), hive_partitioning=True, hive_schema=HIVE)
    if league:
        frame = frame.filter(pl.col("league") == league)
    if season:
        frame = frame.filter(pl.col("season") == season)
    return frame


def board_at(home, league, espn_id, at):
    """One game's prices as they stood at `at`, from the files alone. The same fields as db.board(), less the database's own ids."""
    home = Path(home)
    rows = scan(home, league).filter((pl.col("espn_id") == str(espn_id)) & (pl.col("seen_at") <= at)).collect().sort("seen_at")
    last, first, files = {}, {}, set()
    for r in rows.iter_rows(named=True):
        key = (r["source"], r["source_event"], *(r[c] for c in IDENTITY))
        first.setdefault(key, r["seen_at"])
        last[key] = r
        files.add((r["source"], r["source_event"]))
    checked = {}
    for source, event in files:
        for path in (home / "archive_polls").glob(f"league={league}/season=*/date=*/{_safe(source)}-{_safe(event)}.parquet"):
            for p in _read(path).filter(pl.col("ok") & (pl.col("at") <= at)).sort("at").iter_rows(named=True):
                for b in (p["books"] or "").split(","):
                    for m in (p["markets"] or "").split(","):
                        checked[source, event, b, m] = p["at"]
    out = []
    for key, r in last.items():
        price, line, name = r["price"], r["line"], odds.registry.MARKETS.get(r["market"], r["market"])
        out.append({"league": r["league"], "season": r["season"], "espn_id": r["espn_id"], "source_event": r["source_event"], "home": r["home_abbr"], "away": r["away_abbr"],
                    "start_at": r["start_at"], "source": r["source"], "book": r["book"], "market": r["market"], "market_name": name,
                    "kind": odds.registry.subject_kind(r["market"]), "raw_market": r["raw_market"], "period": r["period"], "alternate": int(r["alternate"]),
                    "player_espn_id": r["player_espn_id"], "source_player": r["source_player"], "player_match": r["player_match"], "team": r["team"], "side": r["side"],
                    "line": None if line is None else line / 100.0, "price": price,
                    "decimal_odds": None if price is None else 1 + price / 100.0 if price > 0 else 1 - 100.0 / price,
                    "implied": None if price is None else 100.0 / (100 + price) if price > 0 else price / (price - 100.0),
                    "status": r["status"], "live": int(r["live"]), "seen_at": r["seen_at"], "updated_at": r["updated_at"], "first_at": first[key],
                    "checked_at": checked.get((r["source"], r["source_event"], r["book"], r["raw_market"]))})
    return out


# ---------------------------------------------------------------- backup

def keep(days):
    """Which dated copies to keep: the last 7, the newest of each of the last 4 weeks, and the newest of each of the last 3 months.

    Older copies add nothing: every price that has left the database is in the archive files, which are copied once and never dropped."""
    days = sorted(days, reverse=True)
    newest = lambda key: list({key(d): d for d in reversed(days)}.values())
    weeks = sorted(newest(lambda d: d.isocalendar()[:2]), reverse=True)[:4]
    return set(days[:7]) | set(weeks) | set(sorted(newest(lambda d: (d.year, d.month)), reverse=True)[:3])


def _copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, _tmp(target))
    _fsync(_tmp(target))
    if sha(_tmp(target)) != sha(source):
        _tmp(target).unlink()
        raise ArchiveError(f"the copy of {source.name} did not read back the same")
    _rename(_tmp(target), target)


def _integrity(path):
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        found = [r[0] for r in db.execute("PRAGMA integrity_check")]
        if found != ["ok"]:
            raise ArchiveError(f"{path}: integrity_check says {found[:3]}")
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    finally:
        db.close()


def backup(db, home, target, allow_same_volume=False, today=None):
    """A dated copy of the database and a copy of every archive file, at `target`, which must already exist on another volume.

    Returns {"database", "copied", "removed", "errors"}. A local file that no longer matches its sha256 is reported and never copied over a good copy.
    """
    home, target = Path(home), Path(target).expanduser()
    if not target.is_dir():
        raise ArchiveError(f"the backup folder {target} is not there (drive not plugged in?)")
    if not allow_same_volume and os.stat(target).st_dev == os.stat(home).st_dev:
        raise ArchiveError(f"{target} is on the same volume as {home}; set allow_same_volume to accept that")
    today = today or datetime.now(timezone.utc).date()
    folder = target / "db"
    folder.mkdir(exist_ok=True)
    out = folder / f"odds-{today.isoformat()}.db"
    tmp = _tmp(out)
    tmp.unlink(missing_ok=True)
    copy = sqlite3.connect(tmp)
    try:
        db.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
    finally:
        copy.close()
    _integrity(tmp)
    _fsync(tmp)
    _rename(tmp, out)
    result = {"database": str(out), "copied": 0, "removed": 0, "errors": []}
    for row in db.execute("SELECT file, sha256 FROM archive ORDER BY file").fetchall():
        try:
            path = home / row["file"]
            if not _settle(path, row["sha256"]):
                raise ArchiveError("missing or changed here, not copied")
            polls = _polls_sha(path)
            if not _settle(_polls_path(path), polls):
                raise ArchiveError("its polls file is missing or changed here, not copied")
            for source, digest, rel in ((_polls_path(path), polls, _polls_path(target / row["file"])), (path, row["sha256"], target / row["file"])):
                if not _matches(rel, digest):
                    _copy(source, rel)
                    result["copied"] += 1
        except Exception as e:
            result["errors"].append(f"backup {row['file']}: {e}")
    dated = {date.fromisoformat(p.stem[5:]): p for p in folder.glob("odds-????-??-??.db")}
    for day in set(dated) - keep(dated):
        dated[day].unlink()
        result["removed"] += 1
    return result


def restore_check(target):
    """Opens the newest database copy and checks it. Returns {"database", "rows": {table: count}}."""
    copies = sorted(Path(target).expanduser().glob("db/odds-????-??-??.db"))
    if not copies:
        raise ArchiveError(f"no database copy under {target}")
    return {"database": str(copies[-1]), "rows": _integrity(copies[-1])}


def check(home):
    """Hashes every archived file again. Returns {"checked", "bad": [file], "unlisted": [file]}."""
    home = Path(home)
    db = odds.connect(home / "odds.db", create=False)
    bad, listed = [], set()
    rows = db.execute("SELECT file, sha256 FROM archive ORDER BY file").fetchall()
    for row in rows:
        path = home / row["file"]
        listed.add(path)
        if not _matches(path, row["sha256"]):
            bad.append(row["file"])
        elif not _matches(_polls_path(path), _polls_sha(path)):
            bad.append(str(_polls_path(path).relative_to(home)))
    db.close()
    unlisted = [str(p.relative_to(home)) for p in sorted(home.glob("archive/**/*.parquet")) if p not in listed]
    return {"checked": len(rows), "bad": bad, "unlisted": unlisted}


def config_of(home):
    path = Path(home) / "config.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def daily(db, home, config=None, now=None):
    """Archives and verifies finished games, backs up if `backup` is set, then prunes. One failure doesn't stop the rest."""
    home, now = Path(home), int(time.time()) if now is None else now
    config = config_of(home) if config is None else config
    out = {"archived": 0, "verified": 0, "backup": None, "pruned": 0, "errors": []}
    refs = [r[0] for r in db.execute("""SELECT r.id FROM event_ref r LEFT JOIN event e ON e.id = r.event_id
        WHERE max(r.start_at, coalesce(e.start_at, 0)) < ? ORDER BY r.start_at""", (now - FINISHED,))]
    for ref_id in refs:
        try:
            row = _archive_row(db, ref_id)
            if not db.execute("SELECT 1 FROM selection s JOIN tick t ON t.selection_id = s.id WHERE s.event_ref_id=? LIMIT 1", (ref_id,)).fetchone():
                if row is None or row["verified_at"] is not None:
                    continue
            path = home / row["file"] if row else None
            if row is None or not _matches(path, row["sha256"]) or _missing(db, ref_id, path) != (0, 0):
                if write(db, ref_id, home) is None:
                    continue
                out["archived"] += 1
            elif row["verified_at"] is not None:
                continue
            if verify(db, ref_id, home):
                out["verified"] += 1
            else:
                out["errors"].append(f"verify game {ref_id}: the archive does not match the database")
        except Exception as e:
            out["errors"].append(f"archive game {ref_id}: {e}")
    target = config.get("backup")
    if target:
        try:
            out["backup"] = backup(db, home, target, config.get("allow_same_volume", False))
            out["errors"] += out["backup"]["errors"]
        except Exception as e:
            out["errors"].append(f"backup: {e}")
    try:
        out["pruned"] = prune(db, home, config.get("keep_days", KEEP_DAYS), Path(target).expanduser() if target else None, now, out["errors"])
    except Exception as e:
        out["errors"].append(f"prune: {e}")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m oddsdb.archive")
    p.add_argument("command", choices=("daily", "check", "backup", "restore-check"))
    p.add_argument("--home", type=Path, default=odds.DEFAULT)
    p.add_argument("--target", help="backup folder; default: `backup` in config.json")
    a = p.parse_args(argv)
    config = config_of(a.home)
    if a.target:
        config["backup"] = a.target
    try:
        if a.command in ("backup", "restore-check") and not config.get("backup"):
            raise ArchiveError("no backup folder: give --target or set `backup` in config.json")
        if a.command == "check":
            out = check(a.home)
        elif a.command == "restore-check":
            out = restore_check(config["backup"])
        else:
            db = odds.connect(a.home / "odds.db", create=False)
            out = daily(db, a.home, config) if a.command == "daily" else backup(db, a.home, config["backup"], config.get("allow_same_volume", False))
    except (ArchiveError, OSError, sqlite3.Error) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1))
    return 1 if out.get("errors") or out.get("bad") else 0


if __name__ == "__main__":
    sys.exit(main())
