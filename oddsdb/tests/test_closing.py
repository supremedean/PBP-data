"""What a bet was worth at the close, and the daily files for research."""
import json

import polars as pl
import pytest

from oddsdb import closing, extract
from oddsdb import db as odds

from .test_db import START, db, look, matcher, pts, ref_of  # noqa: F401  (fixtures)

EVEN = [["a", 20.5, -110, -110], ["b", 20.5, -110, -110], ["c", 20.5, -110, -110]]
at = lambda rows, line=20.5, side="over", price=100, read=START - 600, stat="PTS": closing.close("nba", stat, rows, line, side, price, read, START)


def test_an_even_close_at_our_line():
    r = at(EVEN)
    assert (r["chance"], r["push"], r["gain"], r["books"], r["same"], r["moved"], r["ok"], r["why"]) == (.5, 0, 0, 3, 3, False, True, None)
    assert at(EVEN, price=-110)["gain"] == pytest.approx(-.0455, abs=1e-4)
    assert r["early"] == 600 and r["at"] == "2027-01-15T07:50:00Z" and r["rules"] == closing.RULES


def test_the_line_moving_our_way_is_worth_something_and_the_other_way_costs():
    up = [[b, 22.5, o, u] for b, _, o, u in EVEN]
    over, under = at(up), at(up, side="under")
    assert over["moved"] and over["same"] == 0 and over["ok"]
    assert over["gain"] > .05 and under["gain"] < -.05
    assert over["chance"] + under["chance"] == pytest.approx(1, abs=2e-4)


def test_a_push_gives_the_stake_back():
    whole = [[b, 20.0, o, u] for b, _, o, u in EVEN]
    r = at(whole, line=20)
    assert 0 < r["push"] < .15 and r["chance"] == .5 and r["gain"] == 0


@pytest.mark.parametrize("found, why", [
    (dict(rows=EVEN[:2]), "few books"), (dict(rows=[]), "no prices"), (dict(rows=EVEN, read=START - 46 * 60), "early"), (dict(rows=EVEN, read=START), "started"),
    (dict(rows=EVEN, stat="FIRST_BASKET"), "market"), (dict(rows=EVEN, stat="SPREAD"), "market"), (dict(rows=[[b, 2.0, o, u] for b, _, o, u in EVEN], line=2, stat="NEW"), "push"),
    (dict(rows=EVEN, line=22.5, stat="NEW"), "no prices")])
def test_a_close_that_cannot_be_trusted_never_counts(found, why):
    r = at(**found)
    assert r["why"] == why and r["ok"] is False
    assert (r["gain"] is None) == (why not in ("few books", "early"))


def test_a_broken_bet_is_refused():
    for wrong in (dict(side="home"), dict(price=50), dict(line=None)):
        with pytest.raises(ValueError):
            at(EVEN, **wrong)


BOOKS = ("draftkings", "fanduel", "betmgm", "bovada")


def both(books, line=20.5, over=-110, under=-110):
    return [pts(p, line, side=s, book=b) for b in books for s, p in (("over", over), ("under", under))]


def test_the_saved_prices_at_the_start_decide(db, matcher):  # noqa: F811
    odds.record(db, look(START - 7200, both(BOOKS), books=BOOKS), matcher)
    odds.record(db, look(START - 300, both(BOOKS[:3], 22.5), books=BOOKS), matcher)            # bovada took it down
    odds.record(db, look(START + 60, both(BOOKS, 30.5), books=BOOKS), matcher)                 # too late to count
    rows, read = closing.last_prices(db, ref_of(db), START, "10", "PTS")
    assert read == START - 300 and [r[0] for r in rows] == ["betmgm", "draftkings", "fanduel"] and {r[1] for r in rows} == {22.5}
    bet = {"league": "nba", "game": "1", "player": "10", "stat": "PTS", "side": "over", "line": 20.5, "price": -110}
    assert closing.score(db, bet)["ok"] and closing.score(db, bet)["gain"] > 0
    assert closing.score(db, {**bet, "game": "999"}) is None
    assert closing.score(db, {**bet, "player": "20"})["why"] == "no prices"


def test_a_player_saved_without_an_id_is_found_by_name(db, matcher):  # noqa: F811
    odds.record(db, look(START - 300, [pts(-110, 9.5, "Nick Nameonly", s, b) for b in BOOKS for s in ("over", "under")], books=BOOKS), matcher)
    bet = {"league": "nba", "game": "1", "player": "77", "stat": "PTS", "side": "over", "line": 9.5, "price": 100}
    assert closing.score(db, bet)["why"] == "no prices" and closing.score(db, {**bet, "name": "Nick Nameonly"})["ok"]


def test_a_day_is_written_once_all_its_games_are_an_hour_old(tmp_path):
    from oddsdb import match as matching

    from .test_db import GAMES, PLAYERS
    conn = odds.connect(tmp_path / "odds.db")
    m = matching.Matcher(conn, GAMES, PLAYERS)
    odds.record(conn, look(START - 600, both(BOOKS[:1]), books=BOOKS[:1]), m)
    odds.record(conn, look(START - 300, [], books=BOOKS[:1]), m)
    conn.close()
    assert extract.daily(tmp_path, now=START + 3599) == {}
    assert extract.daily(tmp_path, now=START + 3600) == {"2027-01-15": {"polls": 2, "ticks": 4}}
    assert extract.daily(tmp_path, now=START + 9999) == {}
    t = pl.read_parquet(tmp_path / "extract" / "2027-01-15" / "ticks.parquet")
    assert t["status"].to_list() == ["open", "open", "gone", "gone"] and t["line"].to_list()[:2] == [20.5, 20.5] and set(t["game"]) == {"1"}
    assert pl.read_parquet(tmp_path / "extract" / "2027-01-15" / "polls.parquet")["gone"].to_list() == [0, 2]


def test_without_a_database_there_is_nothing_to_write(tmp_path):
    assert extract.daily(tmp_path) == {} and not (tmp_path / "extract").exists()


def test_the_command_scores_a_list(tmp_path, capsys):
    odds.connect(tmp_path / "odds.db").close()
    (tmp_path / "bets.jsonl").write_text(json.dumps({"league": "nba", "game": "1", "player": "10", "stat": "PTS", "side": "over", "line": 20.5, "price": -110}) + "\n", encoding="utf-8")
    closing.main([str(tmp_path / "bets.jsonl"), "--home", str(tmp_path)])
    assert json.loads(capsys.readouterr().out)["closing"] is None
