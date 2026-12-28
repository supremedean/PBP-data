import json
import sqlite3
import tarfile
from datetime import date, timedelta

from oddsdb import archive
from oddsdb import db as odds
from oddsdb.mac import backup

from .test_archive import AFTER, count, db, done, fill, home, matcher  # noqa: F401  (fixtures)
from .test_db import START, look, pts

DAY = date(2026, 12, 28)


def paths(tmp_path):
    (tmp_path / "My Drive").mkdir()
    return tmp_path / "My Drive" / backup.FOLDER, tmp_path / "work"


def test_a_night_sends_each_game_file_once_and_a_copy_without_its_prices(db, home, matcher, tmp_path):
    ref = fill(db, matcher)
    done(db, home, ref)
    ticks = count(db)
    (home / "tracker").mkdir()
    (home / "tracker" / "a.json").write_text("{}")
    target, work = paths(tmp_path)
    out = backup.run(home, target, work, DAY)
    assert out["ok"] and out["game_files_sent"] == 2 and out["newest_database"] == "2026-12-28"
    assert backup.restore_check(target, work)["tick"] == 0 and count(db) == ticks      # the live database keeps them
    assert backup.run(home, target, work, DAY + timedelta(1))["game_files_sent"] == 0
    with tarfile.open(target / "files" / "files-2026-12-29.tar.gz") as tar:
        assert "tracker/a.json" in tar.getnames()


def test_prices_stay_in_the_copy_until_their_file_is_in_drive(db, home, matcher, tmp_path):
    fill(db, matcher)
    target, work = paths(tmp_path)
    assert backup.run(home, target, work, DAY)["ok"]
    assert backup.restore_check(target, work)["tick"] == count(db)


def test_a_damaged_game_file_never_replaces_the_copy(db, home, matcher, tmp_path):
    path = done(db, home, fill(db, matcher))
    target, work = paths(tmp_path)
    backup.run(home, target, work, DAY)
    good = path.read_bytes()
    path.write_bytes(good[:-8])
    out = backup.run(home, target, work, DAY + timedelta(1))
    assert not out["ok"] and (target / path.relative_to(home)).read_bytes() == good


def test_old_copies_go_and_near_the_limit_the_database_is_weekly(db, home, matcher, tmp_path):
    fill(db, matcher)
    target, work = paths(tmp_path)
    for n in range(30):
        backup.run(home, target, work, DAY + timedelta(n))
    assert 3 <= len(backup.snapshots(target)) <= 6
    out = backup.run(home, target, work, DAY + timedelta(30), limit=1)
    assert out["database_bytes"] is None and not out["ok"]
    assert max(backup.snapshots(target)) == DAY + timedelta(29)
    assert backup.run(home, target, work, DAY + timedelta(36), limit=1)["database_bytes"]


def test_no_database_means_the_wrong_mac_and_no_address_in_the_status(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(backup, "notify", lambda message: None)
    status = tmp_path / "backup.json"
    gone = tmp_path / "GoogleDrive-someone@example.com" / "My Drive" / backup.FOLDER
    assert backup.main(["--home", str(tmp_path), "--work", str(tmp_path / "w"), "--drive", str(gone), "--status", str(status)]) == 1
    assert "Mac that collects" in json.loads(status.read_text())["errors"][0] and "example.com" not in status.read_text()


def test_any_failure_replaces_the_last_status_and_a_late_price_stays_in_the_copy(db, home, matcher, tmp_path, monkeypatch):
    ref = fill(db, matcher)
    done(db, home, ref)
    target, work = paths(tmp_path)
    backup.run(home, target, work, DAY)
    archive.prune(db, home, now=AFTER)
    odds.record(db, look(START + 120, [pts(-300, 26.5)], live=True), matcher)
    backup.run(home, target, work, DAY + timedelta(1))
    assert backup.restore_check(target, work)["tick"] == count(db) == 1

    status = tmp_path / "backup.json"
    status.write_text('{"ok": true}')
    monkeypatch.setattr(backup, "notify", lambda message: None)
    monkeypatch.setattr(backup, "run", lambda *a: 1 / 0)
    assert backup.main(["--home", str(home), "--drive", str(target), "--status", str(status)]) == 1
    assert json.loads(status.read_text())["ok"] is False
