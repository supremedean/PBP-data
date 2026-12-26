import copy
import json

import polars as pl
import pytest

from oddsdb import db as odds
from oddsdb import importer, registry
from oddsdb import match as matching

GAMES = [("nba", "1", "Alpha Ants", "Beta Bees", "ALP", "BET", 1_800_000_000, "STATUS_FINAL"),
         ("nba", "2", "Gamma Gulls", "Delta Does", "GAM", "DEL", 1_800_003_600, "STATUS_FINAL"),
         ("nba", "3", "Beta Bees", "Alpha Ants", "BET", "ALP", 1_800_090_000, "STATUS_FINAL")]
PLAYERS = {("nba", "ALP"): {("10", "Ann Archer")}}
START = 1_800_000_000                                    # 2027-01-15T08:00:00Z
MAP = {"columns": {"event": "gid", "home": "h", "away": "a", "start": "tip", "seen_at": "ts", "book": "bk", "market": "mkt", "side": "s", "line": "ln",
                   "price": "odds", "player": "who"},
       "markets": {"Points": "PTS", "Alt Points": {"key": "PTS", "alternate": True}, "Winner": "ML"}, "books": {"DK": "draftkings", "FD": "fanduel"}}


@pytest.fixture(autouse=True)
def own_registry(monkeypatch):
    monkeypatch.setattr(registry, "SOURCES", copy.deepcopy(registry.SOURCES))


@pytest.fixture
def db(tmp_path):
    conn = odds.connect(tmp_path / "odds.db")
    yield conn
    conn.close()


@pytest.fixture
def matcher(db):
    return matching.Matcher(db, GAMES, PLAYERS)


def row(ts="2027-01-14T08:00:00Z", odds_="-110", **kw):
    return {"gid": "e1", "h": "Alpha Ants", "a": "Beta Bees", "tip": "2027-01-15T08:00:00Z", "ts": ts, "bk": "DK", "mkt": "Points", "s": "Over", "ln": "20.5",
            "odds": odds_, "who": "Ann Archer", **kw}


def csv_file(path, rows):
    pl.DataFrame(rows, infer_schema_length=None).write_csv(path)
    return path


def run(db, matcher, files, spec=MAP, source="old"):
    return importer.run(db, files, source, "nba", spec, matcher, origin="a test", rights="none")


def test_import_in_time_order_once(db, matcher, tmp_path):
    f = csv_file(tmp_path / "a.csv", [row("2027-01-14T09:00:00Z", "-130"), row(), row(), row(s="Under", odds_=""), row(who="Zed Zero"),
                                      row(mkt="Dunks"), row(bk="XB"), row(mkt="Winner", s="Alpha Ants", ln="", who="")])
    [r] = run(db, matcher, [f])
    assert (r["rows"], r["looks"], r["duplicates"]) == (8, 2, 1)
    assert r["unmatched_players"] == ["Zed Zero"] and r["unmatched_markets"] == ["Dunks"] and r["unknown_books"] == ["XB"] and not r["unmatched_games"]
    assert r["range"] == ["2027-01-14T08:00:00Z", "2027-01-14T09:00:00Z"] and r["ticks"] == 5 and r["gaps"] == []
    assert [x[0] for x in db.execute("SELECT t.price FROM tick t JOIN selection s ON s.id=t.selection_id JOIN player_ref n ON n.id=s.player_ref_id JOIN raw_market w ON w.id=s.raw_market_id JOIN book b ON b.id=s.book_id WHERE s.side='over' AND n.name='Ann Archer' AND w.name='Points' AND b.key='draftkings' ORDER BY t.seen_at")] == [-110, -130]
    assert db.execute("SELECT t.price FROM tick t JOIN selection s ON s.id=t.selection_id WHERE s.side='under'").fetchone()[0] is None
    assert db.execute("SELECT side FROM selection s JOIN raw_market w ON w.id=s.raw_market_id WHERE w.name='Winner'").fetchone()[0] == "home"
    batch = db.execute("SELECT * FROM batch").fetchone()
    assert len(batch["sha256"]) == 64 and batch["looks"] == 2 and tuple(db.execute("SELECT origin, rights FROM source WHERE key='old'").fetchone()) == ("a test", "none")
    n = odds.status(db)
    [again] = run(db, matcher, [f])
    assert again["skipped"] and odds.status(db) == n


def test_partial_files_pull_nothing_full_snapshots_do(db, matcher, tmp_path):
    first = csv_file(tmp_path / "a.csv", [row(), row(s="Under")])
    second = csv_file(tmp_path / "b.csv", [row("2027-01-14T09:00:00Z")])
    run(db, matcher, [first, second])
    assert not db.execute("SELECT 1 FROM tick WHERE status=1").fetchone()
    third = csv_file(tmp_path / "c.csv", [row("2027-01-14T10:00:00Z")])
    run(db, matcher, [third], {**MAP, "full_snapshots": True})
    assert db.execute("SELECT count(*) FROM tick WHERE status=1").fetchone()[0] == 1


def test_a_refused_row_stops_that_look_from_pulling(db, matcher, tmp_path):
    spec = {**MAP, "full_snapshots": True}
    run(db, matcher, [csv_file(tmp_path / "a.csv", [row(), row(s="Under")])], spec)
    [r] = run(db, matcher, [csv_file(tmp_path / "b.csv", [row("2027-01-14T09:00:00Z"), row("2027-01-14T09:00:00Z", "-110.5", s="Under")])], spec)
    assert r["refused"] == {"impossible price": 1} and not db.execute("SELECT 1 FROM tick WHERE status=1").fetchone()


def test_nothing_is_marked_pregame_from_the_start_on(db, matcher, tmp_path):
    run(db, matcher, [csv_file(tmp_path / "a.csv", [row("2027-01-15T07:59:59Z"), row("2027-01-15T08:00:00Z", "-200")])])
    assert [tuple(r) for r in db.execute("SELECT live, price FROM tick ORDER BY seen_at")] == [(0, -110), (1, -200)]


@pytest.mark.parametrize("spec", [{**MAP, "time": "closing"}, {**MAP, "time": "opening"}, {**MAP, "columns": {k: v for k, v in MAP["columns"].items() if k != "seen_at"}}])
def test_prices_without_a_time_are_refused(db, matcher, tmp_path, spec):
    f = csv_file(tmp_path / "a.csv", [row(), row(s="Under")])
    [r] = run(db, matcher, [f], spec)
    [(why, n)] = r["refused"].items()
    assert n == 2 and "schema change" in why and not r["looks"]
    assert not db.execute("SELECT 1 FROM tick").fetchone() and not db.execute("SELECT 1 FROM batch").fetchone()


def test_times_need_a_zone(db, matcher, tmp_path):
    rows = [row("2027-01-14 03:00:00", tip="2027-01-15 03:00:00"), row("2027-01-14", tip="2027-01-15 03:00:00"), row("", tip="2027-01-15 03:00:00")]
    [r] = run(db, matcher, [csv_file(tmp_path / "a.csv", rows)])
    assert sum(r["refused"].values()) == 3 and not r["looks"]
    [r] = run(db, matcher, [csv_file(tmp_path / "a.csv", rows)], {**MAP, "zone": "America/New_York"})
    assert r["looks"] == 1 and r["range"][0] == "2027-01-14T08:00:00Z" and not r["unmatched_games"]
    with pytest.raises(importer.Refused):
        importer.when("2026-11-01 01:30:00", "America/New_York")


def test_prices(db):
    assert [importer.price_of(v, "decimal") for v in ("1.909", "2", "2.5", "1.5")] == [-110, 100, 150, -200]
    assert importer.price_of("-110.0") == -110 and importer.price_of("") is None
    for bad in ("-110.5", "50", "0", "even", "nan"):
        with pytest.raises(importer.Refused):
            importer.price_of(bad)
    with pytest.raises(importer.Refused):
        importer.price_of("1.0", "decimal")


def test_rows_db_record_cannot_take_are_refused_first(db, matcher, tmp_path):
    f = csv_file(tmp_path / "a.csv", [row(), row(mkt="Alt Points", ln=""), row(s="maybe"), row(who="")])
    [r] = run(db, matcher, [f])
    assert sum(r["refused"].values()) == 3 and r["ticks"] == 1


def test_two_lines_are_reported(db, matcher, tmp_path):
    [r] = run(db, matcher, [csv_file(tmp_path / "a.csv", [row(), row(ln="22.5")])])
    assert r["two_prices"] == 1 and r["ticks"] == 0


def test_older_files_cannot_rewrite_what_is_saved(db, matcher, tmp_path):
    run(db, matcher, [csv_file(tmp_path / "a.csv", [row()])])
    run(db, matcher, [csv_file(tmp_path / "b.csv", [row("2027-01-14T12:00:00Z")])])          # confirmed, unchanged
    [r] = run(db, matcher, [csv_file(tmp_path / "c.csv", [row("2027-01-14T10:00:00Z", "-150", tip="2027-01-15T07:00:00Z"),
                                                          row("2027-01-14T10:00:00Z", "+120", s="Under", bk="FD", tip="2027-01-15T07:00:00Z")])])
    assert r["older_than_saved"] == 1 and r["ticks"] == 1
    assert [x[0] for x in db.execute("SELECT price FROM tick ORDER BY selection_id")] == [-110, 120]
    assert db.execute("SELECT start_at FROM event_ref").fetchone()[0] == START


def test_unmatched_games_keep_prices_and_gaps_are_listed(db, matcher, tmp_path):
    rows = [row(), row(gid="e3", h="Beta Bees", a="Alpha Ants", tip="2027-01-16T09:00:00Z"), row(gid="old", h="Old Owls", tip="2020-01-01T00:00:00Z", ts="2019-12-31T00:00:00Z")]
    [r] = run(db, matcher, [csv_file(tmp_path / "a.csv", rows[:2])])
    assert [g.split()[0] for g in r["gaps"]] == ["2"]
    [r] = run(db, matcher, [csv_file(tmp_path / "b.csv", rows[2:])])
    assert len(r["unmatched_games"]) == 1 and r["ticks"] == 1


def test_more_games_and_players_from_csv(tmp_path):
    games = csv_file(tmp_path / "g.csv", [{"league": "nba", "espn_id": "50", "home": "Old Owls", "away": "Beta Bees", "home_abbr": "OWL", "away_abbr": "BET",
                                          "start_utc": "2020-01-01T00:00:00Z", "status": "final"}])
    players = csv_file(tmp_path / "p.csv", [{"league": "nba", "team_abbr": "OWL", "espn_id": "60", "name": "Ollie Owl"}])
    g, p = importer.extra(GAMES, PLAYERS, games, players)
    assert g[-1][6] == 1_577_836_800 and ("60", "Ollie Owl") in p["nba", "OWL"] and len(GAMES) == 3 and ("nba", "OWL") not in PLAYERS


def test_a_map_cannot_change_what_a_name_means(db, matcher, tmp_path):
    f = csv_file(tmp_path / "a.csv", [row()])
    run(db, matcher, [f])
    registry.SOURCES.pop("old")                      # a new process: only the database remembers
    with pytest.raises(importer.Refused):
        run(db, matcher, [f], {**MAP, "markets": {"Points": "REB"}})
    with pytest.raises(importer.Refused):
        run(db, matcher, [f], {**MAP, "markets": {"player_points": "REB"}}, source="the-odds-api")


def test_json_lines_and_parquet(db, matcher, tmp_path):
    lines = tmp_path / "a.jsonl"
    lines.write_text("\n".join(json.dumps(x) for x in (row(), row("2027-01-14T09:00:00Z", -120, ln=20.5))))
    listed = tmp_path / "b.json"
    listed.write_text(json.dumps([row("2027-01-14T10:00:00Z", "-130")]))
    packed = tmp_path / "c.parquet"
    pl.DataFrame([row("2027-01-14T11:00:00Z", "-140")]).with_columns(pl.col("ts").str.to_datetime(time_zone="UTC")).write_parquet(packed)
    reports = run(db, matcher, [lines, listed, packed, tmp_path / "missing.csv"])
    assert [r["looks"] for r in reports] == [2, 1, 1, 0] and "error" in reports[3]
    assert [x[0] for x in db.execute("SELECT price FROM tick ORDER BY seen_at")] == [-110, -120, -130, -140]


def test_the_odds_api_history(db, matcher, tmp_path):
    payload = {"timestamp": "2027-01-14T08:00:00Z", "data": {"id": "h1", "home_team": "Alpha Ants", "away_team": "Beta Bees", "commence_time": "2027-01-15T08:00:00Z",
               "bookmakers": [{"key": "williamhill_us", "markets": [{"key": "player_points", "last_update": "2027-01-14T07:59:00Z",
                                                                     "outcomes": [{"name": "Over", "description": "Ann Archer", "price": -115, "point": 20.5}]}]}]}}
    f = tmp_path / "h.json"
    f.write_text(json.dumps(payload))
    [r] = run(db, matcher, [f], {}, source="the-odds-api")
    assert (r["rows"], r["looks"], r["ticks"]) == (1, 1, 1)
    board = odds.board(db, db.execute("SELECT id FROM event_ref").fetchone()[0], START)
    assert (board[0]["book"], board[0]["price"], board[0]["player_espn_id"]) == ("caesars", -115, "10")


def test_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(matching, "site", lambda: (GAMES, PLAYERS))
    (tmp_path / "m.json").write_text(json.dumps(MAP))
    f = csv_file(tmp_path / "a.csv", [row()])
    args = [str(f), "--source", "old", "--league", "nba", "--map", str(tmp_path / "m.json"), "--home", str(tmp_path / "home")]
    assert importer.main(args) == 0
    assert json.loads(capsys.readouterr().out)[0]["ticks"] == 1
