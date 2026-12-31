"""The line's day files: when a point is added, and that no book can be read from them."""
import json

import pytest

from oddsdb import day, publish
from sim.timeutil import utc

PAGE = lambda at, rows, game=None: {"at": at, "kickoff": "2026-12-27T00:00:00Z", "game": game or {}, "players": {"7": {"PTS": rows}}}
R = lambda line, over=-110, under=-110, books="abcd": [[b, line, over, under] for b in books]


def run(tmp_path, *reads):
    seen = {}
    for at, rows in reads:
        day.add(tmp_path, "nba", "1", PAGE(f"2026-12-26T{at}:00Z", rows), seen)
    path = tmp_path / "day/nba/1.json"
    return json.loads(path.read_text())["players"]["7"]["PTS"] if path.exists() else None


def test_a_point_is_added_only_when_the_middle_moves(tmp_path):
    assert run(tmp_path, ("20:00", R(24.5)), ("20:05", R(24.5)), ("20:10", R(24.5, -112, -108)), ("20:15", R(24.5, -130, 100)), ("20:20", R(25.5))) == [[0, 24.5, 50], [15, 24.5, 53], [20, 25.5, 50]]


def test_a_book_leaving_or_joining_isnt_a_move(tmp_path):
    split = R(24.5, books="abc") + R(25.5, books="de")
    assert run(tmp_path, ("20:00", split), ("20:05", split[2:] + R(25.5, books="f"))) == [[0, 24.5, 50]]


def test_too_few_books_leave_a_gap_and_not_a_flat_line(tmp_path):
    assert run(tmp_path, ("20:00", R(24.5)), ("20:05", R(24.5, books="ab")), ("20:10", []), ("20:15", R(24.5))) == [[0, 24.5, 50], [5, None, None], [15, 24.5, 50]]


def test_nothing_is_written_for_a_prop_one_book_has(tmp_path):
    assert run(tmp_path, ("20:00", R(24.5, books="a"))) is None


def test_one_sided_prices_dont_count():
    assert day.usable([["a", 0.5, 300, None], ["b", 0.5, -110, -110]]) == {"b": (0.5, 0.5)}


def test_a_restart_goes_on_from_the_file(tmp_path):
    run(tmp_path, ("20:00", R(24.5)))
    assert run(tmp_path, ("20:30", R(24.5)), ("20:35", R(26.5))) == [[0, 24.5, 50], [35, 26.5, 50]]


def test_game_lines_and_the_moneyline(tmp_path):
    game = {"ML": [[b, None, -150, 130] for b in "abc"], "SPREAD": [[b, -3.5, -110, -110] for b in "abc"]}
    day.add(tmp_path, "nba", "1", PAGE("2026-12-26T20:00:00Z", [], game), {})
    assert json.loads((tmp_path / "day/nba/1.json").read_text())["game"] == {"ML": [[0, None, 58]], "SPREAD": [[0, -3.5, 50]]}


def test_no_book_or_price_is_in_the_file(tmp_path):
    run(tmp_path, ("20:00", [["fanduel", 24.5, -115, -105], ["betmgm", 24.5, -120, 100], ["bovada", 24.5, -110, -110]]))
    text = (tmp_path / "day/nba/1.json").read_text()
    assert not any(x in text for x in ("fanduel", "betmgm", "bovada", "-115", "-120", "-110"))


def test_files_leave_three_days_after_the_start(tmp_path):
    run(tmp_path, ("20:00", R(24.5)))
    start = utc("2026-12-27T00:00:00Z").timestamp()
    day.tidy(tmp_path, start + day.KEEP - 1)
    assert (tmp_path / "day/nba/1.json").exists()
    day.tidy(tmp_path, start + day.KEEP)
    assert not (tmp_path / "day/nba/1.json").exists()


def test_a_point_is_never_one_book():
    assert day.middle({"a": (22.5, .5), "b": (23.5, .5), "c": (24.5, .5)}) == (None, None)
    assert day.middle({"a": (22.5, .40), "b": (22.5, .50), "c": (22.5, .54)}) == (22.5, 48)


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"kickoff": null}', '{"kickoff": 5}', '{"v": 1, "kickoff": "2026-12-27T00:00:00Z", "from": 0, "game": [], "players": []}'])
def test_a_damaged_file_never_stops_the_prices(tmp_path, text):
    from oddsdb.tests import test_publish as t
    root = t.root.__wrapped__(tmp_path) if hasattr(t.root, "__wrapped__") else t.root.__pytest_wrapped__.obj(tmp_path)
    path = tmp_path / "out/day/nfl/1.json"
    path.parent.mkdir(parents=True)
    path.write_text(text)
    source = t.Source([t.look(t.Q("player_pass_yds", "over", -110, 220.5))])
    assert publish.main(["--root", str(root), "--out", str(tmp_path / "out")], lambda: t.NOW, None, source) == 0
    assert (tmp_path / "out/nfl/1.json").exists() and (tmp_path / "out/usage.json").exists()
