"""The closing files: when they are written, what a later read may change, and that no book can be read from them."""
import json

import pytest

from oddsdb import closes, publish
from oddsdb.closing import close as score
from pricerun.combine import split
from sim.timeutil import utc

R = lambda line, over=-110, under=-110, books="abcd": [[b, line, over, under] for b in books]


def page(at, rows=(), game=None, stat="PTS", kickoff="2026-12-27T00:00:00Z"):
    return {"at": f"2026-12-26T{at}:00Z", "kickoff": kickoff, "game": game or {}, "players": {"7": {stat: list(rows)}} if rows else {}}


def saved(tmp_path):
    path = tmp_path / "close/nba/1.json"
    return json.loads(path.read_text()) if path.exists() else None


def test_only_the_last_45_minutes_are_a_close(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:14", R(24.5)))
    assert saved(tmp_path) is None
    closes.add(tmp_path, "nba", "1", page("23:15", R(24.5)))
    assert saved(tmp_path)["players"]["7"]["PTS"][-1] == 45
    before = saved(tmp_path)
    closes.add(tmp_path, "nba", "1", {**page("23:59", R(30.5)), "at": "2026-12-27T00:00:00Z"})      # it has started
    assert saved(tmp_path) == before


def test_the_newest_read_wins_and_a_pulled_prop_stays(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:40", R(24.5)))
    closes.add(tmp_path, "nba", "1", page("23:50", R(25.5)))
    closes.add(tmp_path, "nba", "1", page("23:55", R(26.5, books="ab")))          # two books are no close
    line, over, mean, books, early = saved(tmp_path)["players"]["7"]["PTS"]
    assert (line, over, books, early) == (25.5, 50.0, 4, 10)


@pytest.mark.parametrize("line", [22.5, 24, 24.5, 27.5])
def test_the_mean_prices_any_line_as_closing_does(tmp_path, line):
    rows = R(24.5, -125, 100, "abc") + R(25.5, -105, -115, "de")
    closes.add(tmp_path, "nba", "1", page("23:55", rows))
    file = saved(tmp_path)
    ours = split(file["players"]["7"]["PTS"][2], file["shapes"]["PTS"], line)
    theirs = score("nba", "PTS", rows, line, "over", -110, "2026-12-26T23:55:00Z", "2026-12-27T00:00:00Z")
    assert ours == pytest.approx((theirs["chance"], theirs["push"]), abs=.004)


def test_game_lines_and_yes_markets(tmp_path):
    game = {"ML": [[b, None, -150, 130] for b in "abc"], "SPREAD": R(-3.5, books="abc") + R(-3, books="d") + R(-4, -105, -115, "ef")}
    closes.add(tmp_path, "nba", "1", page("23:55", [[b, None, 300, None] for b in "abc"], game, "DOUBLE_DOUBLE"))
    file = saved(tmp_path)
    assert file["game"] == {"ML": {"early": 5, "lines": [[None, 58.0, 3]]}, "SPREAD": {"early": 5, "lines": [[-3.5, 50.0, 3], [-4, 48.9, 2]]}}
    assert file["yes"] == {"7": {"DOUBLE_DOUBLE": [25.0, 3, 5]}} and file["players"] == {}


def test_no_book_can_be_read_from_it(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:55", R(24.5, books=["fanduel", "draftkings", "betmgm"]), {"TOTAL": R(220.5, books=["fanduel", "draftkings", "betmgm"])}))
    text = (tmp_path / "close/nba/1.json").read_text()
    assert not any(b in text for b in ("fanduel", "draftkings", "betmgm", "-110"))


def test_a_game_put_back_or_a_damaged_file_starts_again(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:55", R(24.5)))
    closes.add(tmp_path, "nba", "1", page("23:56", R(5.5), stat="REB", kickoff="2026-12-27T00:30:00Z"))
    assert list(saved(tmp_path)["players"]["7"]) == ["REB"]
    (tmp_path / "close/nba/1.json").write_text("{")
    closes.add(tmp_path, "nba", "1", page("23:57", R(24.5)))
    assert list(saved(tmp_path)["players"]["7"]) == ["PTS"]


def test_old_and_damaged_files_go(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:55", R(24.5)))
    start = utc("2026-12-27T00:00:00Z").timestamp()
    (tmp_path / "close/nba/2.json").write_text("[]")
    closes.tidy(tmp_path, start + closes.KEEP - 1)
    assert [p.name for p in (tmp_path / "close/nba").iterdir()] == ["1.json"]
    closes.tidy(tmp_path, start + closes.KEEP)
    assert not list((tmp_path / "close/nba").iterdir())


def test_the_price_files_leave_it_alone(tmp_path):
    closes.add(tmp_path, "nba", "1", page("23:55", R(24.5)))
    publish.tidy(tmp_path, utc("2026-12-28T00:00:00Z").timestamp())
    assert saved(tmp_path)
