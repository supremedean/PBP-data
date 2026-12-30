import json
from datetime import date

import openpyxl
import pytest

from oddsdb import aside, db as odds
from oddsdb import match as matching
from oddsdb.quote import Look, Quote
from sheets import files, pickem, rows, run, sync

START = 1_800_000_000                    # 2027-01-15 3 AM Eastern
T = START - 86_400
KICKOFF = "2027-01-15T08:00:00Z"
GAMES = [("nba", "1", "Alpha Ants", "Beta Bees", "ALP", "BET", START, "STATUS_SCHEDULED")]
COLUMNS = ["id", "kind", "player", "name", "team", "stat", "side", "line", "price", "other", "sim", "win", "lose", "book", "mean", "own", "p_play", "open", "rank", "model", "first"]


def look(at, quotes):
    return Look("the-odds-api", "nba", "g1", "Alpha Ants", "Beta Bees", START, at, ["player_points", "spreads", "player_points_alternate"], ["draftkings", "fanduel"], [Quote(*q) for q in quotes])


def pts(over, under, line=20.5, book="draftkings", player="Ann Archer"):
    return [(book, "player_points", "over", over, line, player), (book, "player_points", "under", under, line, player)]


@pytest.fixture
def home(tmp_path):
    home = tmp_path / "odds"
    home.mkdir()
    db = odds.connect(home / "odds.db")
    matcher = matching.Matcher(db, GAMES, {("nba", "ALP"): {("10", "Ann Archer")}, ("nba", "BET"): set()})
    odds.record(db, look(T, pts(-110, -110) + pts(100, -120, 21.5, "fanduel") + [("draftkings", "spreads", "home", -110, -3.5, None), ("draftkings", "spreads", "away", -110, 3.5, None),
                                                                              ("draftkings", "player_points_alternate", "over", 900, 40.5, "Ann Archer")]), matcher)
    odds.record(db, look(T + 600, pts(-125, 105, 21.5) + pts(105, -125, 21.5, "fanduel") + [("draftkings", "spreads", "home", -105, -4.5, None), ("draftkings", "spreads", "away", -115, 4.5, None)]), matcher)
    odds.record(db, look(START + 60, pts(-500, 300, 30.5)), matcher)
    db.close()
    base = home / "tracker"
    pick = ["prop|10|PTS", "prop", "10", "Ann Archer", "ALP", "PTS", "under", 21.5, None, None, .6, .55, .45, None, 19.2, 18, 1, 20.5, 1, None, [KICKOFF, 20.5, .4, None, None, "under"]]
    spread = ["spread", "spread", None, None, "BET", None, "away", 4.5, -115, -105, .56, .56, .44, .5, 2.5, None, None, None, None, None, None]
    put(base / "picks/nba/2027-wk13/nba-1.json", {"league": "nba", "game": "nba-1", "espn": "1", "kickoff": KICKOFF, "home": "ALP", "away": "BET", "how": "live", "as_of": KICKOFF, "columns": COLUMNS, "rows": [pick, spread]})
    put(base / "picks/nba/days/2027-01-15.json", {"rows": [{"game": "nba-1", "id": "prop|10|PTS", "rank": 1}]})
    put(base / "price-run/nba/2027-wk13/nba-1.json", {"game": "nba-1", "espn": "1", "kickoff": KICKOFF, "columns": ["player", "name", "stat", "line", "over", "mean", "books", "same", "apart", "flags"], "paired": None,
                                                      "last": {"rows": [["10", "Ann Archer", "PTS", 21.5, .48, 21, 5, 5, .1, [["fanduel", "over", 21.5, .5, .04, False]]]], "yes": [["11", "Bo Back", .05, 2, None, "FIRST_BASKET"]]}})
    read = lambda line, fair, ours, *price: [KICKOFF, line, fair, ours, *price]
    put(base / "openers/nba/games/nba-1.json", {"game": "nba-1", "espn": "1", "kickoff": KICKOFF, "home": {"abbr": "ALP"}, "away": {"abbr": "BET"}, "ours": {"at": KICKOFF, "props_at": KICKOFF}, "market": {}, "props": [
        {"player": "10", "name": "Ann Archer", "team": "ALP", "stat": "PTS", "line": 19.5, "over": .5, "avg": 19.9, "books": {"draftkings": {"open": read(20.5, .5, .45, -110, -110), "close": read(21.5, .53, .4, -125, 105)}},
         "open": read(20.5, .5, .45, 1), "close": read(21.5, .53, .4, 2), "bet": ["draftkings", "under", 20.5, -110, .55, .05, KICKOFF, .026]}]})
    put(base / "openers/nba/top.json", {"2027-01-15": {"bets": [["nba-1", "10", "PTS"]]}})
    return home


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")


def settle(home):
    put(home / "tracker/picks/nba/results/2027-wk13.csv", "game,id,actual,result,returned\nnba-1,prop|10|PTS,30,won,\nnba-1,prop|10|PTS,18,won,\nnba-1,spread,2,won,0.87\n")
    path = home / "tracker/openers/nba/games/nba-1.json"
    page = json.loads(path.read_text())
    page["props"][0]["result"] = 18
    put(path, page)


def one(home, now=START - 60):
    db = odds.connect(home / "odds.db")
    found = run.League("nba", home, db, now).game("1")
    db.close()
    return found, {(r["player"], r["stat"]): r for r in found["props"]}


def test_a_prop_has_every_source_on_one_row(home):
    settle(home)
    game, found = one(home)
    row = found["Ann Archer", "PTS"]
    assert set(found) == {("Ann Archer", "PTS"), ("Bo Back", "FIRST_BASKET"), ("", "SPREAD")} and game["day"] == "2027-01-15"
    assert row["books"] == {"draftkings": [[T, 20.5, -110, -110], [T + 600, 21.5, -125, 105]], "fanduel": [[T, 21.5, 100, -120], [T + 600, 21.5, 105, -125]]}     # no alternate, nothing after the start
    assert row["ours"]["top"] == 1 and row["ours"]["returned"] == pytest.approx(100 / 110) and row["actual"] == 18
    assert row["prices"]["flags"] == ["FanDuel over 21.5"]
    assert found["", "SPREAD"]["books"]["draftkings"][1][1:] == [-4.5, -105, -115]


def test_a_pick_without_a_price_gets_the_best_one_at_its_line(home):
    settle(home)
    game, _ = one(home)
    pick, spread = game["picks"]
    assert (pick["price"], pick["price_from"], pick["day_rank"], pick["result"]) == (105, "DraftKings", 1, "won")       # the later row of the results counts
    assert pick["edge"] == pytest.approx(.6 - pick["book"]) and .4 < pick["book"] < .55 and pick["returned"] == 1.05
    assert pick["edge_price"] == pytest.approx(.55 - 100 / 205)
    assert spread["home_line"] == -4.5 and spread["price"] == -115 and spread["returned"] == .87


def test_one_side_is_kept_until_both_are_there():
    r = lambda at, side, price, status=0: {"book": "x", "market": "PTS", "player": "1", "name": "A", "side": side, "line": 2050, "price": price, "status": status, "seen_at": at}
    found = rows.first_last([r(1, "over", -110), r(2, "under", -105), r(3, "over", -120), r(4, "over", None, 1), r(4, "under", None, 1)])
    assert found[("1", "A", "PTS")]["x"] == [[2, 20.5, -110, -105], [3, 20.5, -120, -105]]


def test_files_have_a_tab_a_day_and_open_on_today(home, tmp_path):
    settle(home)
    made = run.make(home, tmp_path / "sheets", START)
    assert [f.name for f in made] == ["NBA sim edges 2027-01.xlsx", "NBA all props, week of 2027-01-12.xlsx", "NBA all props 2027-01.csv"]
    book = openpyxl.load_workbook(made[0])
    assert book.sheetnames == ["Record", "Fri Jan 15"] and book.active.title == "Fri Jan 15"
    line = dict(zip([c.value for c in book["Fri Jan 15"][1]], [c.value for c in book["Fri Jan 15"][2]]))
    assert (line["Player"], line["Pick"], line["Result"], line["Actual"], line["Edge rank"]) == ("Ann Archer", "Under 21.5", "Won", 18, 1)
    assert [c.value for c in book["Record"][4]][:6] == ["2027-01-15", 1, 0, 1, 1, 1.05]
    book = openpyxl.load_workbook(made[1])
    assert book.sheetnames == ["Fri Jan 15", "Fri Jan 15 lines", "About"]
    before = made[1].stat().st_ino
    assert run.make(home, tmp_path / "sheets", START + 60)[1].stat().st_ino == before
    assert made[2].read_text(encoding="utf-8-sig").splitlines()[0].startswith("Date,Start (ET),Game,Player")


def grade(home):
    settle(home)
    path = home / "tracker/openers/nba/games/nba-1.json"
    put(path, json.loads(path.read_text()) | {"graded": KICKOFF})


def test_a_game_is_final_only_with_age_results_and_a_good_sync(home):
    late, kept = START + run.SETTLED + 60, home / "tracker/rows/nba/1.json"

    def look(now, synced=True):
        db = odds.connect(home / "odds.db")
        found = run.League("nba", home, db, now, synced).game("1")
        db.close()
        return found
    look(late)
    assert not kept.exists()                # no results yet
    grade(home)
    look(START + run.SETTLED - 60)
    look(late, synced=False)
    assert not kept.exists()
    found = look(late)
    assert kept.exists() and found["picks"][0]["result"] == "won"
    (home / "tracker/openers/nba/games/nba-1.json").unlink()
    assert run.League("nba", home, None, late).game("1") == json.loads(json.dumps(found))


def test_finished_files_are_left_alone(home, tmp_path):
    grade(home)
    late = START + run.SETTLED + 60
    made = run.make(home, tmp_path / "sheets", late)
    assert len(made) == 3 and run.make(home, tmp_path / "sheets", late + 60) == []
    made[0].unlink()
    assert run.make(home, tmp_path / "sheets", late + 60) == made[:1]


def test_sync_fetches_changes_once_and_keeps_dropped_prices(tmp_path):
    page = lambda price: json.dumps({"market": {}, "props": [{"player": "1", "stat": "PTS", "books": {"x": {"open": ["t", 1.5, .5, .5, *price], "close": ["u", 1.5, .5, .5, *price]}}}]}).encode()
    there, asked = {"openers": {"nba/games/g.json": page([-110, -110])}, "main": {"nba/days/d.json": b"{}"}, "price-run": {}}, []

    def fetch(url):
        asked.append(url)
        for branch, held in there.items():
            if f"/git/trees/{branch}" in url:
                return json.dumps({"tree": [{"path": p, "type": "blob", "sha": sync.fingerprint(d)} for p, d in held.items()] + [{"path": "../x.json", "type": "blob", "sha": "0"}]}).encode()
        branch, path = url.split("PBP-data/")[1].split("/", 1)
        return there[branch][path.removeprefix("data/picks/")]

    assert sync.sync(tmp_path, fetch) == (2, [])
    asked.clear()
    assert sync.sync(tmp_path, fetch) == (0, []) and len(asked) == 3
    there["openers"]["nba/games/g.json"] = page([])
    assert sync.sync(tmp_path, fetch) == (1, [])
    assert json.loads((tmp_path / "openers/nba/games/g.json").read_text())["props"][0]["books"]["x"]["open"][4:] == [-110, -110]
    del there["openers"]["nba/games/g.json"]
    assert sync.sync(tmp_path, fetch) == (0, []) and (tmp_path / "openers/nba/games/g.json").exists()

    def broken(url):
        raise OSError("no network")
    assert sync.sync(tmp_path, broken)[0] == 0 and len(sync.sync(tmp_path, broken)[1]) == 3


def test_weeks_start_on_tuesday_and_bets_read_naturally():
    assert run.week("2026-12-28") == "2026-12-22" and run.week("2026-12-29") == "2026-12-29"
    assert files.title("SPREAD", -2.5, "home", "DAL", "PHX") == "DAL -2.5" and files.title("ML", None, "away", "DAL", "PHX") == "PHX" and files.title("PTS", 20.5, "under", "", "") == "Under 20.5"
    assert files.edges("nba", [], date(2027, 1, 1))[:2] == b"PK"


def test_our_openers_beside_the_pickem_lines(home, tmp_path):
    path = home / "tracker/openers/nba/games/nba-1.json"
    page = json.loads(path.read_text())
    page["ours"]["props_at"] = "2027-01-13T00:00:00Z"
    page["props"][0]["ladder"] = [[18.5, .6], [19.5, .5], [20.5, .4], [21.5, .3]]
    page["props"].append(page["props"][0] | {"player": "11", "name": "Bo Back"})
    put(path, page)
    folder = aside.folder(home, "prizepicks", "nba")
    put(folder / "other.jsonl", "{}")
    up = lambda at, lines: aside.save(home, aside.Board("prizepicks", "nba", "g1", "Alpha Ants", "Beta Bees", START, lines), at)
    assert up(T, {("PTS", "Ann Archer Jr."): 20.5, ("PTS", "Bo Back"): 40.5, ("TOV", "Ann Archer"): 2.5}) == 3
    assert up(T + 60, {("PTS", "Ann Archer Jr."): 20.5, ("PTS", "Bo Back"): 40.5, ("TOV", "Ann Archer"): 2.5}) == 0
    assert up(T + 120, {("PTS", "Ann Archer Jr."): 20, ("PTS", "Bo Back"): 40.5}) == 2 and up(T + 180, {}) == 0 and up(START, {("PTS", "Bo Back"): 1.5}) == 0
    with open(folder / "g1.jsonl", "a") as f:
        f.write('{"at": 1, "se')                       # the power went out here
    assert up(T + 240, {("PTS", "Ann Archer Jr."): 19.5, ("PTS", "Bo Back"): 40.5}) == 1
    settle(home)
    game, found = one(home)
    row = found["Ann Archer", "PTS"]
    assert row["pickem"] == {"first": [T, 20.5], "last": [T + 240, 19.5], "up": True, "chance": .4, "before": True} and game["pickem_alone"] == 1
    assert set(row["books"]) == {"draftkings", "fanduel"} and found["Bo Back", "PTS"]["pickem"]["chance"] is None
    assert (pickem.side(row), pickem.result(row), pickem.moved(row)) == ("Less", "Won", "Yes")
    made = {f.name: f for f in run.make(home, tmp_path / "sheets", START)}
    book = openpyxl.load_workbook(made["NBA openers vs PrizePicks 2027-01.xlsx"])
    assert book.sheetnames == ["Record", "Fri Jan 15"] and book.active.title == "Fri Jan 15"
    line = dict(zip([c.value for c in book["Fri Jan 15"][1]], [c.value for c in book["Fri Jan 15"][2]]))
    assert (line["Player"], line["Our line"], line["PrizePicks first line"], line["Ours minus theirs"], line["PrizePicks last line"], line["Result"]) == ("Ann Archer", 19.5, 20.5, -1, 19.5, "Won")
    assert [c.value for c in book["Record"][4]] == ["2027-01-15", 2, 11, 2, 1, 0, 1, 1, None, 1] or [c.value for c in book["Record"][4]] == ["2027-01-15", 2, 11, 2, 1, 0, 1, 1, 0, 1]
    for name, file in made.items():
        if "PrizePicks" not in name:
            text = file.read_text(encoding="utf-8-sig") if name.endswith("csv") else str([[c.value for c in r] for ws in openpyxl.load_workbook(file) for r in ws])
            assert "PrizePicks" not in text and "40.5" not in text


def test_pickem_results():
    row = lambda first, last, chance, actual: {"actual": actual, "pickem": {"first": [1, first], "last": [2, last], "chance": chance}}
    assert pickem.result(row(20, 20, .6, 20)) == "Push" and pickem.moved(row(20, 20, .6, 20)) is None
    assert pickem.result(row(20.5, 19.5, .6, 21)) == "Won" and pickem.moved(row(20.5, 19.5, .6, 21)) == "No"
    assert pickem.result(row(20.5, 21.5, .6, 20)) == "Lost" and pickem.result(row(20.5, 20.5, .6, None)) is None and pickem.result(row(20.5, 20.5, None, 3)) is None
