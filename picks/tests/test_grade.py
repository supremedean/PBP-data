"""Results are right, only ever added, and only live picks count in the record."""
import json
from datetime import timedelta

import pytest

from picks import grade, save
from picks.grade import Truth

from .test_save import KICK, PRICES, game, hours, player, publish

LATER = KICK + hours(20)
pick = lambda kind, side, line=None, **k: {"kind": kind, "side": side, "line": line, "player": "1", "stat": "RECY", **k}
truth = lambda home=24, away=20, value=60, **k: Truth(home, away, {("1", "RECY"): value}, {"1"}, **k)


@pytest.mark.parametrize("bet, want", [
    (pick("prop", "over", 58.5), (60, "won")), (pick("prop", "under", 58.5), (60, "lost")), (pick("prop", "under", 60), (60, "push")), (pick("prop", "over", 5, player="9"), (None, "void")),
    (pick("spread", "home", -3.5), (4, "won")), (pick("spread", "away", 3.5), (4, "lost")), (pick("spread", "away", 4), (4, "push")), (pick("spread", "home", -4.5), (4, "lost")),
    (pick("total", "over", 44), (44, "push")), (pick("total", "under", 44.5), (44, "won")), (pick("winner", "home"), (4, "won")), (pick("winner", "away"), (4, "lost"))])
def test_results(bet, want):
    assert grade.settle(bet, truth()) == want


def test_a_tie_returns_the_bet_and_first_touchdowns():
    assert grade.settle(pick("winner", "home"), truth(20, 20)) == (0, "push")
    td = pick("first_td", "yes")
    assert grade.settle(td, truth()) is None   # not known yet, so it is graded later
    assert grade.settle(td, truth(first="1"))[1] == "won" and grade.settle(td, truth(first="2"))[1] == "lost" and grade.settle(td, truth(first=None))[1] == "lost"
    assert grade.settle({**td, "player": "9"}, truth(first="2"))[1] == "void"


def test_returns_use_the_price_and_stay_blank_without_one():
    assert grade.returned("won", 145) == 1.45 and grade.returned("won", -200) == .5 and grade.returned("lost", -200) == -1 and grade.returned("push", -110) == grade.returned("void", -110) == 0
    assert grade.returned("won", None) is None


def test_line_movement_is_judged_from_the_side_first_picked():
    row = lambda side, first, line=58.5, a=None, b=None, kind="prop", now="over", book=None: {"kind": kind, "side": now, "book": book, "first": ["t0", first, .5, a, b, side]}
    assert grade.moved(row("over", 55.5), 58.5, "t1") == 1 and grade.moved(row("under", 55.5), 58.5, "t1") == -1 and grade.moved(row("over", 58.5), 58.5, "t1") == 0
    assert grade.moved(row("under", 55.5, now="under"), 58.5, "t1") == -1   # not where we ended up
    assert grade.moved(row("over", 55.5), 58.5, "t0") is None and grade.moved(row(None, 55.5), 58.5, "t1") is None
    # Same line, but the over went from even to -140.
    assert grade.moved(row("over", 58.5, a=-110, b=-110, book=.56), 58.5, "t1") == 1 and grade.moved(row("over", 58.5, a=-110, b=-110, now="under", book=.44), 58.5, "t1") == 1
    # The home team went from -3 to -4.5.
    assert grade.moved(row("home", -3, kind="spread", now="home"), -4.5, "t1") == 1 and grade.moved(row("home", -3, kind="spread", now="away"), 4.5, "t1") == 1 and grade.moved(row("away", -3, kind="spread", now="away"), 4.5, "t1") == -1


@pytest.fixture
def home(tmp_path):
    publish(tmp_path / "site", game(), game("B", KICK + timedelta(days=3)))
    save.save("nfl", KICK - hours(5), {"A": PRICES}, tmp_path / "picks", tmp_path / "site")
    return tmp_path / "picks"


def values(first="unknown", **k):
    return {"A": Truth(24, 20, {("1", "RECY"): 70, ("2", "RECY"): 40, **k}, {"1", "2"}, first)}


def test_a_game_is_graded_once_and_corrections_are_added(home):
    assert grade.update("nfl", values(), LATER, home) == ["A"]
    table = home / "nfl/results/2026-wk16.csv"
    before = table.read_text()
    assert before.count("\n") == 1 + 5   # a header, two props and three game bets. First touchdowns wait
    assert grade.update("nfl", values(), LATER + hours(24), home) == [] and table.read_text() == before
    grade.update("nfl", values("1"), LATER + hours(24), home)
    assert table.read_text().startswith(before) and table.read_text().count("\n") == 1 + 5 + 2
    later = values("1")
    later["A"].stats["1", "RECY"] = 50
    grade.update("nfl", later, LATER + hours(48), home)
    lines = table.read_text().splitlines()
    assert lines[-1].endswith("correction") and len(lines) == 1 + 5 + 2 + 1
    assert grade.read_results(home, "nfl")["A", "prop|1|RECY"]["result"] == "lost"


def test_picks_that_changed_after_grading_are_refused(home):
    grade.update("nfl", values(), LATER, home)
    f = home / "nfl/2026-wk16/A.json"
    f.write_text(f.read_text().replace("58.5", "48.5"))
    with pytest.raises(ValueError, match="changed after"):
        grade.update("nfl", values(), LATER, home)


def test_picks_saved_after_kickoff_are_refused(home):
    f = home / "nfl/2026-wk16/A.json"
    f.write_text(f.read_text().replace('"saved":"2026-12-27T13', '"saved":"2026-12-27T19'))
    with pytest.raises(ValueError, match="after kickoff"):
        grade.games(home, "nfl")


def test_the_record(home):
    grade.update("nfl", values("1"), LATER, home)
    d = json.loads((home / "nfl/record.json").read_text())
    day, bets = d["groups"]["day"]["all"], d["groups"]["games"]
    assert day["record"] == [2, 0, 0] and "money" not in day and "book" not in day and day["range"] is None   # no prices, and one game says nothing about luck
    assert bets["all"]["record"] == [2, 1, 0] and bets["all"]["money"]["n"] == 3 and set(bets["stats"]) == {"spread", "total", "winner"}
    assert set(d["groups"]["props"]["sides"]) == {"over", "under"} and d["first_td"]["won"] == 1 and d["games"] == 1


def test_the_season_tape_lists_the_daily_picks_in_order(home):
    grade.update("nfl", values("1"), LATER, home)
    d = json.loads((home / "nfl/tape.json").read_text())
    rows = [dict(zip(d["columns"], x)) for x in d["picks"]]
    assert len(rows) == 2 and [x["rank"] for x in rows] == sorted(x["rank"] for x in rows) and {x["result"] for x in rows} == {"won"}
    assert all(x["day"] == save.day_of(KICK.isoformat()) and x["returned"] is None and x["price"] is None for x in rows)   # no prices here, so no units


def test_rebuilt_picks_never_count(home):
    f = home / "nfl/2026-wk16/A.json"
    f.write_text(f.read_text().replace('"how":"live"', '"how":"rebuilt"'))
    grade.update("nfl", values(), LATER, home)
    assert json.loads((home / "nfl/record.json").read_text())["groups"] == {} and len(grade.read_results(home, "nfl")) == 5


def test_bets_on_one_game_count_as_one_piece_of_evidence():
    same, apart = grade.spread_of([1, 1, 0, 0] * 5, [i // 2 for i in range(20)]), grade.spread_of([1, 1, 0, 0] * 5, list(range(20)))
    assert same[0] == apart[0] == .5 and same[1][1] - same[1][0] > 1.3 * (apart[1][1] - apart[1][0])
    assert grade.spread_of([1, 0], [1, 2])[1] is None


def test_which_games_are_looked_at():
    files = {"A": (None, {"game": "A", "kickoff": "2026-12-27T18:00:00Z"})}
    ask = lambda at, done=(): bool(grade.due(files, {(g, "x"): 1 for g in done}, "nfl", at))
    assert not ask(KICK + hours(2)) and ask(LATER) and ask(LATER, "A") and not ask(KICK + timedelta(days=9), "A") and ask(KICK + timedelta(days=9))


def test_first_baskets_and_double_doubles():
    row = lambda kind, who: {**pick(kind, "yes"), "player": who}
    stats = {(who, s): v for who, line in (("1", (12, 10, 3, 0, 0)), ("2", (30, 9, 9, 1, 0))) for s, v in zip(("PTS", "REB", "AST", "STL", "BLK"), line)}
    t = Truth(100, 90, stats, {"1", "2"}, "2", starters={"2"})
    assert [grade.settle(row("first_basket", w), t) for w in "12"] == [(None, "void"), (None, "won")]  # the first came off the bench
    assert [grade.settle(row("double_double", w), t) for w in "123"] == [(2, "won"), (1, "lost"), (None, "void")]
    assert grade.settle(row("first_basket", "2"), Truth(100, 90, stats, {"2"}, starters={"2"})) is None  # the plays aren't out yet
