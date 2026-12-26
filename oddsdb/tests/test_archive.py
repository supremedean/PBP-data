import json
import shutil
from datetime import date, timedelta

import polars as pl
import pytest

from oddsdb import archive
from oddsdb import db as odds
from oddsdb import match as matching

from .test_db import GAMES, START, T, look, pts

DAY = 86_400
AFTER = START + 40 * DAY


@pytest.fixture
def home(tmp_path):
    (tmp_path / "home").mkdir()
    return tmp_path / "home"


@pytest.fixture
def db(home):
    conn = odds.connect(home / "odds.db")
    yield conn
    conn.close()


@pytest.fixture
def matcher(db):
    return matching.Matcher(db, GAMES, {("nba", "ALP"): {("10", "Ann Archer")}, ("nba", "BET"): {("20", "Bob Baker")}})


def fill(db, matcher):
    """A game with a move, an alternate, a game market, a pulled price, a missing price, a live price and an unmatched player."""
    ask = ("player_points", "player_points_alternate", "h2h")
    quotes = [pts(), pts(side="under"), pts(player="Bob Baker", price=None), pts(player="Who Knows"), pts(market="player_points_alternate", line=29.5, price=40000),
              pts(market="h2h", line=None, player=None, side="home", price=-150)]
    odds.record(db, look(T, quotes, asked=ask), matcher, ms=120, bytes=900)
    odds.record(db, look(T + 600, [pts(-125, 21.5), *quotes[1:]], asked=ask), matcher)
    odds.record(db, look(T + 1200, quotes[1:4], asked=ask), matcher)
    odds.record(db, look(START + 60, [pts(-200, 25.5)], live=True), matcher)
    return db.execute("SELECT id FROM event_ref").fetchone()[0]


def done(db, home, ref):
    path = archive.write(db, ref, home)
    assert archive.verify(db, ref, home)
    return path


def count(db):
    return db.execute("SELECT count(*) FROM tick").fetchone()[0]


def comparable(rows):
    return sorted(([(k, v) for k, v in sorted(r.items()) if k not in ("selection_id", "event_id", "player_id")] for r in rows), key=repr)


def test_write_verify_and_scan(db, home, matcher):
    ref = fill(db, matcher)
    path = done(db, home, ref)
    assert path.relative_to(home).as_posix() == "archive/league=nba/season=2026/date=2027-01-15/the-odds-api-g1.parquet"
    assert (home / "archive_polls/league=nba/season=2026/date=2027-01-15/the-odds-api-g1.parquet").exists()
    frame = archive.scan(home, "nba", 2026).collect()
    assert frame.height == count(db) and frame["date"][0] == date(2027, 1, 15) and frame["price"].max() == 40000
    assert archive.scan(home, "nfl").collect().height == 0
    assert db.execute("SELECT verified_at, ticks FROM archive").fetchone()["verified_at"]
    assert not list(home.rglob("*.tmp"))


def test_scan_of_nothing(home):
    assert archive.scan(home).collect().height == 0


def test_board_at_is_the_database_board(db, home, matcher):
    ref = fill(db, matcher)
    done(db, home, ref)
    for at in (T - 1, T, T + 599, T + 600, T + 1200, START - 1, START + 60, AFTER):
        assert comparable(archive.board_at(home, "nba", "1", at)) == comparable(odds.board(db, ref, at)), at


def test_board_at_survives_pruning(db, home, matcher):
    ref = fill(db, matcher)
    before = comparable(odds.board(db, ref, AFTER))
    done(db, home, ref)
    assert archive.prune(db, home, now=AFTER) > 0 and count(db) == 0
    assert db.execute("SELECT count(*) FROM selection").fetchone()[0] == 6
    assert comparable(archive.board_at(home, "nba", "1", AFTER)) == before


def test_verify_catches_a_changed_file_and_a_new_price(db, home, matcher):
    ref = fill(db, matcher)
    path = archive.write(db, ref, home)
    odds.record(db, look(START + 120, [pts(-300, 26.5)], live=True), matcher)
    assert not archive.verify(db, ref, home)
    path = archive.write(db, ref, home)
    path.write_bytes(path.read_bytes()[:-1] + b"x")
    assert not archive.verify(db, ref, home)
    assert db.execute("SELECT verified_at FROM archive").fetchone()[0] is None


def test_prune_needs_age_verification_and_the_same_bytes(db, home, matcher):
    ref = fill(db, matcher)
    n = count(db)
    path = archive.write(db, ref, home)
    assert archive.prune(db, home, now=AFTER) == 0                              # not verified
    assert archive.verify(db, ref, home)
    assert archive.prune(db, home, now=START + 20 * DAY) == 0                   # too recent
    good = path.read_bytes()
    path.write_bytes(good + b"x")
    errors = []
    assert archive.prune(db, home, now=AFTER, errors=errors) == 0 and errors and count(db) == n
    path.write_bytes(good)
    assert archive.prune(db, home, now=AFTER) == n


def test_prune_keeps_prices_newer_than_the_archive(db, home, matcher):
    ref = fill(db, matcher)
    done(db, home, ref)
    odds.record(db, look(START + 120, [pts(-300, 26.5)], live=True), matcher)
    errors = []
    assert archive.prune(db, home, now=AFTER, errors=errors) == 0 and "newer" in errors[0]


def test_late_ticks_after_pruning_lose_nothing(db, home, matcher):
    ref = fill(db, matcher)
    n = count(db)
    done(db, home, ref)
    archive.prune(db, home, now=AFTER)
    odds.record(db, look(START + 9000, [pts(-300, 26.5)], live=True), matcher)
    matcher2 = matching.Matcher(db, GAMES, {("nba", "ALP"): {("77", "Who Knows")}})
    who = db.execute("SELECT id FROM player_ref WHERE name='Who Knows'").fetchone()[0]
    matching.resolve(db, who, matcher2.known("nba", "77", "Who Knows", "ALP"))     # settled after pruning
    done(db, home, ref)
    frame = archive.scan(home).collect()
    assert frame.height == n + 1
    assert frame.filter(pl.col("source_player") == "Who Knows")["player_espn_id"].to_list() == ["77", "77"]
    assert pl.read_parquet(next((home / "archive_polls").rglob("*.parquet"))).height == 5
    assert archive.prune(db, home, now=AFTER) == 1
    assert archive.scan(home).collect().height == n + 1


def test_a_damaged_archive_is_never_written_over(db, home, matcher):
    ref = fill(db, matcher)
    path = done(db, home, ref)
    archive.prune(db, home, now=AFTER)
    path.write_bytes(b"ruined")
    with pytest.raises(archive.ArchiveError):
        archive.write(db, ref, home)
    assert path.read_bytes() == b"ruined"


def test_an_interrupted_replacement_is_finished(db, home, matcher, monkeypatch):
    ref = fill(db, matcher)
    done(db, home, ref)
    odds.record(db, look(START + 120, [pts(-300, 26.5)], live=True), matcher)

    def stop(*_):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(archive, "_rename", stop)
        with pytest.raises(KeyboardInterrupt):
            archive.write(db, ref, home)
    assert archive.verify(db, ref, home) and archive.scan(home).collect().height == count(db)


def test_a_moved_game_leaves_no_second_file(db, home, matcher):
    ref = fill(db, matcher)
    first = done(db, home, ref)
    db.execute("UPDATE event SET start_at=? WHERE espn_id='1'", (START + 2 * DAY,))
    second = done(db, home, ref)
    assert first != second and not first.exists() and archive.scan(home).collect().height == count(db)


def test_backup_restore_check_and_check(db, home, matcher, tmp_path):
    ref = fill(db, matcher)
    path = done(db, home, ref)
    target = tmp_path / "usb"
    with pytest.raises(archive.ArchiveError, match="not there"):
        archive.backup(db, home, target, allow_same_volume=True)
    assert not target.exists()
    target.mkdir()
    with pytest.raises(archive.ArchiveError, match="same volume"):
        archive.backup(db, home, target)
    out = archive.backup(db, home, target, allow_same_volume=True)
    assert out["copied"] == 2 and not out["errors"]
    assert archive.backup(db, home, target, allow_same_volume=True)["copied"] == 0
    assert archive.restore_check(target)["rows"]["tick"] == count(db)
    assert archive.check(home) == {"checked": 1, "bad": [], "unlisted": []}
    copy = target / path.relative_to(home)
    copy.write_bytes(b"rot")
    assert archive.backup(db, home, target, allow_same_volume=True)["copied"] == 1 and copy.read_bytes() == path.read_bytes()
    path.write_bytes(b"rot")
    assert archive.check(home)["bad"] == [path.relative_to(home).as_posix()]
    assert archive.backup(db, home, target, allow_same_volume=True)["errors"]
    assert copy.read_bytes() != b"rot"                                          # a bad file never replaces a good copy


def test_prune_needs_the_backup_copy(db, home, matcher, tmp_path):
    ref = fill(db, matcher)
    path = done(db, home, ref)
    target = tmp_path / "usb"
    errors = []
    assert archive.prune(db, home, target=target, now=AFTER, errors=errors) == 0 and "not there" in errors[0]
    target.mkdir()
    assert archive.prune(db, home, target=target, now=AFTER) == 0
    archive.backup(db, home, target, allow_same_volume=True)
    copy = target / path.relative_to(home)
    shutil.copy(copy, tmp_path / "good")
    copy.write_bytes(b"rot")
    assert archive.prune(db, home, target=target, now=AFTER) == 0
    shutil.copy(tmp_path / "good", copy)
    assert archive.prune(db, home, target=target, now=AFTER) > 0 and count(db) == 0


def test_retention(db, home, tmp_path):
    days = [date(2026, 1, 1) + timedelta(i) for i in range(120)]
    kept = sorted(archive.keep(days))
    assert set(days[-7:]) <= set(kept)
    assert {date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)} <= set(kept)
    assert {date(2026, 4, 19), date(2026, 4, 12)} <= set(kept) and date(2026, 3, 30) not in kept and date(2026, 1, 31) not in kept and len(kept) < 15
    target = tmp_path / "usb"
    (target / "db").mkdir(parents=True)
    for d in days:
        (target / "db" / f"odds-{d}.db").write_bytes(b"")
    out = archive.backup(db, home, target, allow_same_volume=True, today=date(2026, 5, 1))
    assert out["removed"] > 90 and (target / "db" / "odds-2026-02-28.db").exists() and not (target / "db" / "odds-2026-01-31.db").exists()


def test_daily_goes_on_after_a_failure(db, home, matcher, tmp_path):
    fill(db, matcher)
    odds.record(db, look(T, [pts()], ref="g2"), matcher)
    real = archive.write

    def flaky(conn, ref_id, where, *a):
        if ref_id == 1:
            raise OSError("disk says no")
        return real(conn, ref_id, where, *a)
    archive.write = flaky
    try:
        out = archive.daily(db, home, {"backup": str(tmp_path / "unplugged")}, now=AFTER)
    finally:
        archive.write = real
    assert (out["archived"], out["verified"], out["pruned"]) == (1, 1, 0) and len(out["errors"]) == 3
    target = tmp_path / "usb"
    target.mkdir()
    out = archive.daily(db, home, {"backup": str(target), "allow_same_volume": True}, now=AFTER)
    assert not out["errors"] and out["archived"] == 1 and out["pruned"] > 0 and count(db) == 0
    again = archive.daily(db, home, {}, now=AFTER)
    assert (again["archived"], again["verified"], again["pruned"]) == (0, 0, 0) and not again["errors"]


def test_daily_leaves_games_not_over(db, home, matcher):
    fill(db, matcher)
    assert archive.daily(db, home, {}, now=START + 3600)["archived"] == 0


def test_command_line(db, home, matcher, tmp_path, capsys):
    fill(db, matcher)
    target = tmp_path / "usb"
    target.mkdir()
    (home / "config.json").write_text(json.dumps({"backup": str(target), "allow_same_volume": True}))
    for command in ("daily", "backup", "restore-check", "check"):
        assert archive.main([command, "--home", str(home)]) == 0, command
    (home / "config.json").unlink()
    assert archive.main(["backup", "--home", str(home)]) == 1
    assert "no backup folder" in capsys.readouterr().err
