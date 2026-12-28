"""db.record, db.board and match."""
import json
import sqlite3

import pytest

from oddsdb import db as odds
from oddsdb import match as matching
from oddsdb.quote import Look, Quote

START = 1_800_000_000
T = START - 86_400
GAMES = [("nba", "1", "Alpha Ants", "Beta Bees", "ALP", "BET", START, "STATUS_SCHEDULED"),
         ("nfl", "2", "Gamma Gulls", "Delta Does", "GAM", "DEL", START, "STATUS_SCHEDULED")]
PLAYERS = {("nba", "ALP"): {("10", "Ann Archer"), ("11", "Luka Dončić"), ("12", "Jaren Jackson Jr."), ("13", "Sam Same"), ("15", "Pat Traded"), ("16", "Mo Twin"), ("17", "Mo Twin")},
           ("nba", "BET"): {("20", "Bob Baker"), ("21", "Sam Same"), ("15", "Pat Traded"), (None, "Nick Nameonly"), ("22", "Lee Half")},
           ("nfl", "GAM"): {("30", "Gus Gale")}}


@pytest.fixture
def db(tmp_path):
    conn = odds.connect(tmp_path / "odds.db")
    yield conn
    conn.close()


@pytest.fixture
def matcher(db):
    return matching.Matcher(db, GAMES, PLAYERS)


def pts(price=-110, line=20.5, player="Ann Archer", side="over", book="draftkings", market="player_points"):
    return Quote(book, market, side, price, line, player)


def look(at, quotes, asked=("player_points",), books=("draftkings",), ref="g1", start=START, league="nba", home="Alpha Ants", away="Beta Bees", live=False):
    return Look("the-odds-api", league, ref, home, away, start, at, list(asked), list(books), list(quotes), live)


def ticks(db):
    return [tuple(r) for r in db.execute("SELECT line, price, status, seen_at FROM tick ORDER BY selection_id, seen_at")]


def issues(db, kind):
    return [r[0] for r in db.execute("SELECT detail FROM issue WHERE kind=?", (kind,))]


def ref_of(db, ref="g1"):
    return db.execute("SELECT id FROM event_ref WHERE ref=?", (ref,)).fetchone()[0]


def who(db, name, ref="g1"):
    return tuple(db.execute("""SELECT p.espn_id, n.how FROM player_ref n LEFT JOIN player p ON p.id = n.player_id WHERE n.name=? AND n.event_ref_id=?""", (name, ref_of(db, ref))).fetchone())


@pytest.mark.parametrize("name, wanted", [
    ("Annabel Archer", ("10", "alias")), ("Ann Archer", ("10", "name")), ("An Archer", (None, "unmatched")), ("Annabel Baker", (None, "unmatched")), ("Robert Baker", (None, "unmatched")),
    ("Bobby Baker", ("20", "alias")), ("Samuel Same", (None, "ambiguous")), ("Lucas Doncic", (None, "unmatched"))])
def test_a_short_first_name_counts_when_only_one_player_fits(db, matcher, name, wanted):
    odds.record(db, look(T, [pts(player=name)]), matcher)
    assert who(db, name) == wanted


def test_only_changes_make_ticks_and_every_look_is_polled(db, matcher):
    assert odds.record(db, look(T, [pts()]), matcher) == {"rows": 1, "changed": 1, "gone": 0}
    assert odds.record(db, look(T + 60, [pts()]), matcher)["changed"] == 0
    assert odds.record(db, look(T + 120, [pts(-120)]), matcher)["changed"] == 1
    assert odds.record(db, look(T + 180, [pts(-120, 21.5)]), matcher)["changed"] == 1          # a main line moves inside one selection
    assert ticks(db) == [(2050, -110, 0, T), (2050, -120, 0, T + 120), (2150, -120, 0, T + 180)]
    assert db.execute("SELECT count(*) FROM poll").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM selection").fetchone()[0] == 1


def test_alternates_keep_one_selection_a_line(db, matcher):
    quotes = [pts(line=x, market="player_points_alternate") for x in (19.5, 24.5)]
    assert odds.record(db, look(T, quotes, asked=("player_points_alternate",)), matcher)["rows"] == 2
    assert db.execute("SELECT count(*) FROM selection").fetchone()[0] == 2 and not issues(db, "two prices")


def test_gone_only_for_asked_markets_and_books(db, matcher):
    both = [pts(), pts(market="player_rebounds", line=5.5), pts(book="fanduel")]
    odds.record(db, look(T, both, asked=("player_points", "player_rebounds"), books=("draftkings", "fanduel")), matcher)
    assert odds.record(db, look(T + 60, [], asked=("player_points",), books=("draftkings",)), matcher)["gone"] == 1
    state = {(r["book"], r["market"]): r["status"] for r in odds.board(db, ref_of(db), T + 60)}
    assert state == {("draftkings", "PTS"): odds.GONE, ("draftkings", "REB"): odds.OPEN, ("fanduel", "PTS"): odds.OPEN}
    assert odds.record(db, look(T + 120, [], asked=("player_points",)), matcher)["gone"] == 0   # gone once, not again
    assert odds.record(db, look(T + 180, [pts()]), matcher)["changed"] == 1                     # and back
    assert odds.record(db, look(T + 240, [], asked=()), matcher)["gone"] == 0


def test_duplicate_looks_and_out_of_order(db, matcher):
    odds.record(db, look(T + 100, [pts()]), matcher)
    assert odds.record(db, look(T + 100, [pts(), pts()]), matcher) == {"rows": 1, "changed": 0, "gone": 0}
    assert not issues(db, "out of order") and not issues(db, "two prices")
    assert odds.record(db, look(T, [pts(-150)]), matcher)["changed"] == 0
    assert issues(db, "out of order") and ticks(db) == [(2050, -110, 0, T + 100)]


def test_two_lines_in_a_main_market_save_neither_and_pull_neither(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    done = odds.record(db, look(T + 60, [pts(line=19.5), pts(line=22.5)]), matcher)
    assert done == {"rows": 0, "changed": 0, "gone": 0} and issues(db, "two prices") and len(ticks(db)) == 1


@pytest.mark.parametrize("price", [-110.5, 50, 0, -99, "-110"])
def test_bad_prices_are_refused_and_reported(db, matcher, price):
    assert odds.record(db, look(T, [pts(price)]), matcher)["rows"] == 0
    assert issues(db, "price") and not ticks(db)


def test_missing_price_stays_missing(db, matcher):
    odds.record(db, look(T, [pts(None)]), matcher)
    assert ticks(db) == [(2050, None, 0, T)]


def test_unknown_market_book_and_nameless_player(db, matcher):
    odds.record(db, look(T, [pts(market="player_dunks"), pts(book="nobody"), pts(player=None)]), matcher)
    assert issues(db, "market") and issues(db, "book") and issues(db, "player") and not ticks(db)


def test_matching_accents_suffixes_and_refusals(db, matcher):
    names = ["Luka Doncic", "Jaren Jackson", "Sam Same", "Mo Twin", "Pat Traded", "Nobody Here", "Nick Nameonly"]
    odds.record(db, look(T, [pts(player=n) for n in names]), matcher)
    assert who(db, "Luka Doncic") == ("11", "name")
    assert who(db, "Jaren Jackson") == ("12", "name")
    assert who(db, "Sam Same") == (None, "ambiguous")           # one on each team
    assert who(db, "Mo Twin") == (None, "ambiguous")            # two on one team
    assert who(db, "Pat Traded") == ("15", "name")              # one man on two rosters
    assert who(db, "Nobody Here") == (None, "unmatched")
    assert who(db, "Nick Nameonly") == (None, "name") and db.execute("SELECT count(*) FROM player WHERE name='Nick Nameonly'").fetchone()[0] == 1
    assert len(ticks(db)) == len(names)                         # unmatched prices are kept
    assert {r["name"] for r in matching.review(db)} == {"Sam Same", "Mo Twin", "Nobody Here"}


def test_unmatched_is_tried_again_and_resolve_settles(db, matcher):
    odds.record(db, look(T, [pts(player="New Guy")]), matcher)
    later = matching.Matcher(db, GAMES, {**PLAYERS, ("nba", "ALP"): PLAYERS["nba", "ALP"] | {("99", "New Guy")}})
    odds.record(db, look(T + 60, [pts(player="New Guy")]), later)
    assert who(db, "New Guy") == ("99", "name")
    odds.record(db, look(T + 120, [pts(player="Sam Same")]), later)
    row = next(r for r in matching.review(db) if r["name"] == "Sam Same")
    matching.resolve(db, row["id"], later.known("nba", "21", "Sam Same", "BET"))
    assert who(db, "Sam Same") == ("21", "review")


def test_initials_aliases_and_names_of_nobody(db, matcher, monkeypatch):
    monkeypatch.setattr(matching, "ALIASES", {("nba", "Robert Baker"): "Bob Baker", ("nba", "Ann Archer"): "Lee Half"})
    names = ["A. Archer", "M. Twin", "S. Same", "Robert Baker", "Ann Archer", "BET Bees D/ST", "Beta Bees Defense", "No Touchdown Scorer", "No 2nd Half Touchdown Scorer", "Add outcomes", "X. Archer"]
    odds.record(db, look(T, [pts(player=n) for n in names]), matcher)
    assert who(db, "A. Archer") == ("10", "alias") and who(db, "Robert Baker") == ("20", "alias")
    assert who(db, "Ann Archer") == ("10", "name")              # his own name comes before an alias
    assert who(db, "M. Twin") == who(db, "S. Same") == (None, "ambiguous") and who(db, "X. Archer") == (None, "unmatched")
    assert {r["name"] for r in matching.review(db)} == {"M. Twin", "S. Same", "X. Archer"} and len(ticks(db)) == len(names)


def test_again_settles_a_game_that_gets_no_more_looks(db, matcher):
    odds.record(db, look(T, [pts(player="New Guy"), pts(player="Nobody Here")]), matcher)
    before = ticks(db)
    later = matching.Matcher(db, GAMES, {**PLAYERS, ("nba", "ALP"): PLAYERS["nba", "ALP"] | {("99", "New Guy")}})
    assert later.again() == 1 and who(db, "New Guy") == ("99", "name") and who(db, "Nobody Here") == (None, "unmatched")
    assert later.again() == 0 and ticks(db) == before


def test_the_simulators_players_fill_an_old_roster(tmp_path):
    folder = tmp_path / "data" / "sim"
    folder.mkdir(parents=True)
    (tmp_path / "data/schedule.js").write_text("x.push({});")
    (tmp_path / "data/props.json").write_text('{"games":{}}')
    (tmp_path / "data/core.js").write_text('x.push({"playerTeamsNFL":{"Drew Oak":["GAM"],"Justin Elm":["GAM"],"Gus Gale":["GAM"]}});')
    (folder / "index.json").write_text(json.dumps({"games": [{"file": "a.json", "kickoff": "2027-01-15T18:00:00Z"}, {"file": "gone.json", "kickoff": "2027-01-15T18:00:00Z"}, {"file": "../../x.json", "kickoff": "2027-01-15T18:00:00Z"}]}))
    (folder / "a.json").write_text(json.dumps({"meta": {"home": {"abbr": "GAM"}, "away": {"abbr": "DEL"}},
                                               "players": [{"name": n, "team": t} for n, t in (("Andrew Oak", "home"), ("Justin Elm", "home"), ("Patrick Elm", "home"), ("New Man", "away"))]}))
    players = matching.site(tmp_path)[1]
    assert players["nfl", "DEL"] == {(None, "New Man")}
    assert players["nfl", "GAM"] == {(None, "Drew Oak"), (None, "Justin Elm"), (None, "Gus Gale"), (None, "Patrick Elm")}          # Andrew may be Drew
    assert matching.simulated(tmp_path) == ["data/sim/a.json", "data/sim/gone.json"]
    assert matching.simulated(tmp_path, START) and not matching.simulated(tmp_path, START + 90 * 86400)


def test_game_matching_and_rescheduled_start(db, matcher):
    odds.record(db, look(T, [pts()], start=START + 3600), matcher)
    event = db.execute("SELECT event_id FROM event_ref").fetchone()[0]
    assert event
    odds.record(db, look(T + 60, [pts()], start=START + 3 * 86_400), matcher)
    assert tuple(db.execute("SELECT event_id, start_at FROM event_ref").fetchone()) == (event, START + 3 * 86_400)
    assert tuple(db.execute("SELECT was, start_at FROM start_change").fetchone()) == (START + 3600, START + 3 * 86_400)
    odds.record(db, look(T, [pts()], ref="g2", start=START + 13 * 3600), matcher)
    assert db.execute("SELECT event_id FROM event_ref WHERE ref='g2'").fetchone()[0] is None and issues(db, "game")
    assert matcher.event("nba", "Beta Bees", "Alpha Ants", START) is None


def test_ticks_are_append_only(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE tick SET price=-200")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM tick")
    assert ticks(db) == [(2050, -110, 0, T)]


def test_board_sees_nothing_from_later(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    odds.record(db, look(T + 600, [pts(-130), pts(market="player_rebounds", line=5.5)], asked=("player_points", "player_rebounds")), matcher)
    odds.record(db, look(T + 1200, [], asked=("player_points",)), matcher)
    ref = ref_of(db)
    assert odds.board(db, ref, T - 1) == []
    early = odds.board(db, ref, T + 599)
    assert [(r["price"], r["seen_at"], r["checked_at"], r["first_at"]) for r in early] == [(-110, T, T, T)]
    assert {(r["market"], r["price"], r["status"], r["checked_at"]) for r in odds.board(db, ref, T + 1200)} == {("PTS", None, 1, T + 1200), ("REB", -110, 0, T + 600)}
    assert {r["price"] for r in odds.last_pregame(db, ref)} == {None, -110}
    for at in (T, T + 600, T + 900, T + 1200):
        assert all(r["seen_at"] <= at and r["checked_at"] <= at for r in odds.board(db, ref, at))


# ---------------------------------------------------------------- faults found in review, now fixed

def test_refused_price_does_not_mark_the_selection_gone(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    assert odds.record(db, look(T + 60, [pts(-110.5)]), matcher)["gone"] == 0


def test_late_look_never_becomes_current(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    odds.record(db, look(T + 200, [pts()]), matcher)           # confirmed: still -110
    odds.record(db, look(T + 100, [pts(-150)]), matcher)       # arrives late
    assert odds.board(db, ref_of(db), T + 200)[0]["price"] == -110


def test_old_look_does_not_move_the_start(db, matcher):
    odds.record(db, look(T + 100, [pts()], start=START + 3600), matcher)
    odds.record(db, look(T, [pts()], start=START), matcher)
    assert db.execute("SELECT start_at FROM event_ref").fetchone()[0] == START + 3600


def test_alternate_without_line_keeps_the_rest(db, matcher):
    assert odds.record(db, look(T, [pts(line=None, market="player_points_alternate"), pts()]), matcher)["rows"] == 1
    assert db.execute("SELECT count(*) FROM issue").fetchone()[0] == 1


def test_unknown_side_keeps_the_rest(db, matcher):
    assert odds.record(db, look(T, [pts(side="maybe"), pts()]), matcher)["rows"] == 1
    assert db.execute("SELECT count(*) FROM issue").fetchone()[0] == 1


def test_replace_cannot_overwrite_a_tick(db, matcher):
    odds.record(db, look(T, [pts()]), matcher)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT OR REPLACE INTO tick SELECT selection_id, seen_at, line, -500, status, live, updated_at FROM tick")


def test_same_name_both_teams_one_id(db):
    m = matching.Matcher(db, GAMES, {("nba", "ALP"): {("40", "Joe Both")}, ("nba", "BET"): {(None, "Joe Both")}})
    odds.record(db, look(T, [pts(player="Joe Both")]), m)
    assert who(db, "Joe Both") == (None, "ambiguous")


def test_clippers_match_both_spellings(db):
    m = matching.Matcher(db, [("nba", "9", "LA Clippers", "Beta Bees", "LAC", "BET", START, "STATUS_SCHEDULED")], {})
    assert m.event("nba", "Los Angeles Clippers", "Beta Bees", START)


def test_unmatched_game_keeps_its_teams(db, matcher):
    odds.record(db, look(T, [pts()], ref="gx", home="Nowhere", away="Beta Bees"), matcher)
    row = odds.board(db, ref_of(db, "gx"), T)[0]
    assert row["home"] and row["league"]
