"""The nightly copy of the odds database to Google Drive, run on the Mac that collects.

    python backup.py                 copy now
    python backup.py restore-check   open the newest copy in Drive and check it

Standard library only, so the one file runs without the repo. It only reads ~/PlayByPlay/odds.

What goes to <Drive>/PlayByPlay backup:
- archive/ and archive_polls/: the finished games' files. Each is sent once.
- db/odds-<date>.db.gz: the database without the prices those files already hold, so a night's copy stays small.
- files/files-<date>.tar.gz: tracker/, config.json and ~/PlayByPlay/sheets, which are rewritten in place.

Restore: copy archive/ and archive_polls/ back, unzip the newest db file to odds.db, unpack the newest files copy.

Drive keeps deleted and replaced files for 30 days and counts them, so what was removed is counted against LIMIT too.
Past LIMIT the database is copied weekly instead of nightly; the finished games' files are always copied.
"""

import argparse
import contextlib
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FOLDER = "PlayByPlay backup"
LIMIT = 10_000_000_000      # of the free 15 GB, which mail and photos share
TRASH = timedelta(days=30)
SPARE = 6_000_000_000       # disk to leave free; the collector stops under 5 GB


class BackupError(Exception):
    pass


def drive(root=None):
    """The backup folder in this Mac's Google Drive."""
    if root:
        return Path(root).expanduser()
    found = sorted(Path("~/Library/CloudStorage").expanduser().glob("GoogleDrive-*/My Drive"))
    if not found:
        raise BackupError("Google Drive isn't set up on this Mac (no folder under Library/CloudStorage). Install Drive for desktop here and sign in.")
    used = [f for f in found if (f / FOLDER).is_dir()]
    if len(used or found) > 1:
        raise BackupError("there is more than one Google account in Drive here; say which with --drive")
    return (used or found)[0] / FOLDER


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def send(source, target):
    """Copies through a temporary name and reads it back."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f".{target.name}.part")
    shutil.copyfile(source, part)
    if sha(part) != sha(source):
        part.unlink()
        raise BackupError(f"the copy of {source.name} did not read back the same")
    os.replace(part, target)


def read_only(path):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=60)


def archives(home, target, sent_before, removed, errors):
    """Sends the finished games' files that Drive doesn't have. A local file the database no longer vouches for never replaces a copy.

    `sent_before` is {name: sha256} of what went out, kept on this Mac: reading Drive's copies each night would download them all again."""
    with contextlib.closing(read_only(home / "odds.db")) as db:
        listed = dict(db.execute("SELECT file, sha256 FROM archive").fetchall())
    sent = 0
    for source in sorted([*home.glob("archive/**/*.parquet"), *home.glob("archive_polls/**/*.parquet")]):
        name = source.relative_to(home)
        copy = target / name
        try:
            digest = sha(source)
            if copy.is_file():
                if (sent_before.get(name.as_posix()) or sha(copy)) == digest:
                    sent_before[name.as_posix()] = digest
                    continue
                tick_file = Path("archive", *name.parts[1:])
                if not (home / tick_file).is_file() or sha(home / tick_file) != listed.get(tick_file.as_posix()):
                    raise BackupError("it changed on this Mac without the database saying so; the copy in Drive was kept")
                removed.append(copy.stat().st_size)
            send(source, copy)
            sent_before[name.as_posix()] = digest
            sent += 1
        except (OSError, BackupError) as e:
            errors.append(f"{name}: {e}")
    return sent


def slim(path, target, sent):
    """Takes out of a copy of the database the prices whose game file is in Drive, then shrinks it."""
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA journal_mode=DELETE")
        rows = db.execute("SELECT event_ref_id, file, sha256, ticks FROM archive WHERE verified_at IS NOT NULL").fetchall()
        for ref, file, digest, ticks in rows:
            mine = "FROM tick WHERE selection_id IN (SELECT id FROM selection WHERE event_ref_id=?)"
            held = db.execute(f"SELECT count(*) {mine}", (ref,)).fetchone()[0]
            if held == ticks and held and sent.get(file) == digest and (target / file).is_file():
                db.execute(f"DELETE {mine}", (ref,))
        db.execute("VACUUM")
        found = [r[0] for r in db.execute("PRAGMA quick_check")]
        if found != ["ok"]:
            raise BackupError(f"the copy of the database does not check out: {found[:3]}")
    finally:
        db.close()


def keep(days):
    """The last 3 dated copies and the newest of each of the last 3 weeks."""
    days = sorted(days, reverse=True)
    weekly = {d.isocalendar()[:2]: d for d in reversed(days)}
    return set(days[:3]) | set(sorted(weekly.values(), reverse=True)[:3])


def dated(folder, pattern):
    """{date: path} for the dated copies in a folder."""
    return {date.fromisoformat(re.search(r"\d{4}-\d\d-\d\d", p.name)[0]): p for p in folder.glob(pattern)}


def snapshots(target):
    return dated(target / "db", "odds-????-??-??.db.gz")


def bundle(home, target, work, today):
    """Tonight's copy of the files that are rewritten in place."""
    found = [(p, p.name) for p in (home / "tracker", home / "config.json", home.parent / "sheets") if p.exists()]
    if not found:
        return
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        packed = Path(tmp, "files.tar.gz")
        with tarfile.open(packed, "w:gz") as tar:
            for path, name in found:
                tar.add(path, arcname=name)
        send(packed, target / "files" / f"files-{today.isoformat()}.tar.gz")


def database(home, target, work, today, sent, gone, limit=LIMIT):
    """Sends tonight's copy of the database. Returns its size, or None when the space rule puts it off to a later night."""
    source = home / "odds.db"
    size = sum(f.stat().st_size for f in (source, home / "odds.db-wal") if f.exists())
    work.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(work).free < size * 3 + SPARE:
        raise BackupError("too little free disk on this Mac to make a copy safely")
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        plain, packed = Path(tmp, "odds.db"), Path(tmp, "odds.db.gz")
        # One step of SQLite's own backup: a consistent picture while the collector goes on writing.
        with contextlib.closing(read_only(source)) as live, contextlib.closing(sqlite3.connect(plain)) as copy:
            live.backup(copy)
        slim(plain, target, sent)
        with open(plain, "rb") as f, gzip.open(packed, "wb", compresslevel=6) as z:
            shutil.copyfileobj(f, z, 1 << 20)
        have = snapshots(target)
        stored = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
        size = packed.stat().st_size
        if stored + gone + size > limit and have and today - max(have) < timedelta(days=7):
            return None
        send(packed, target / "db" / f"odds-{today.isoformat()}.db.gz")
        return size


def run(home, target, work, today=None, limit=LIMIT):
    """One night's backup. Returns the report that goes in the status file."""
    home, target, work = Path(home), Path(target), Path(work)
    today = today or datetime.now(timezone.utc).date()
    if not (home / "odds.db").is_file():
        raise BackupError(f"there is no odds database in {home}. This has to run on the Mac that collects.")
    if not target.parent.is_dir():
        raise BackupError("the Google Drive folder is not there. Is Drive for desktop running and signed in?")
    target.mkdir(exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    ledger = work / "removed.json"
    try:
        old = json.loads(ledger.read_text())
    except (OSError, ValueError):
        old = []
    old = [(d, n) for d, n in old if today - date.fromisoformat(d) < TRASH]
    errors, removed = [], []
    record = work / "sent.json"
    try:
        sent_before = json.loads(record.read_text())
    except (OSError, ValueError):
        sent_before = {}
    sent = archives(home, target, sent_before, removed, errors)
    record.write_text(json.dumps(sent_before))
    try:
        bundle(home, target, work, today)
    except (OSError, BackupError, tarfile.TarError) as e:
        errors.append(f"tracker and sheets: {e}")
    size = database(home, target, work, today, sent_before, sum(n for _, n in old) + sum(removed), limit)
    for have in (snapshots(target), dated(target / "files", "files-????-??-??.tar.gz")):
        for day in set(have) - keep(have):
            removed.append(have[day].stat().st_size)
            have[day].unlink()
    ledger.write_text(json.dumps(old + [(today.isoformat(), sum(removed))]))
    stored = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    if size is None:
        errors.append("near the space limit: the database copy is weekly for now")
    return {"ok": not errors, "errors": errors, "database_bytes": size, "game_files_sent": sent, "stored_bytes": stored,
            "newest_database": max(snapshots(target), default=None) and max(snapshots(target)).isoformat()}


def restore_check(target, work):
    """Unzips the newest database copy and opens it. Returns {table: rows}."""
    have = snapshots(Path(target))
    if not have:
        raise BackupError("there is no database copy yet")
    Path(work).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        plain = Path(tmp, "odds.db")
        with gzip.open(have[max(have)], "rb") as z, open(plain, "wb") as f:
            shutil.copyfileobj(z, f, 1 << 20)
        with contextlib.closing(sqlite3.connect(plain)) as db:
            if [r[0] for r in db.execute("PRAGMA integrity_check")] != ["ok"]:
                raise BackupError("the newest copy does not check out")
            return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def notify(message):
    """A Mac notification. The message holds no paths, so it can't carry the account's address."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["osascript", "-e", f'display notification {json.dumps(message)} with title "PlayByPlay backup"'], timeout=30, capture_output=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="backup.py")
    p.add_argument("command", nargs="?", default="run", choices=("run", "restore-check"))
    p.add_argument("--home", type=Path, default=Path(os.environ.get("PBP_ODDS_HOME", "~/PlayByPlay/odds")).expanduser())
    p.add_argument("--work", type=Path, default=Path("~/PlayByPlay/backup-work").expanduser())
    p.add_argument("--drive", help="the folder to back up into; default: PlayByPlay backup in this Mac's Google Drive")
    p.add_argument("--status", type=Path, help="where to write how it went")
    a = p.parse_args(argv)
    try:
        target = drive(a.drive)
        report = restore_check(target, a.work) if a.command == "restore-check" else run(a.home, target, a.work)
    except Exception as e:   # any failure must reach the status file, or last night's "ok" would stand
        report = {"ok": False, "errors": [str(e) if isinstance(e, (BackupError, OSError, sqlite3.Error)) else f"{type(e).__name__}: {e}"]}
    # The account's address is part of the Drive folder's path, and the status file must not hold it.
    if "ok" in report:
        report["errors"] = [re.sub(r"GoogleDrive-[^/']+", "GoogleDrive", e) for e in report.get("errors", [])]
    report["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(json.dumps(report, indent=1))
    if a.status and a.command == "run":
        a.status.parent.mkdir(parents=True, exist_ok=True)
        a.status.write_text(json.dumps(report, indent=1) + "\n")
    if report.get("ok") is False:
        if a.command == "run":
            notify("Last night's backup needs a look. Send Claude backup.json from Public/odds-status.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
