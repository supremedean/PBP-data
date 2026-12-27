import json
from datetime import datetime, timezone

import pytest

from openers import lines, record, run

NOW = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc).timestamp()
LADDER = [[k + .5, round(1 - (k + 1) / 20, 4)] for k in range(0, 19)]          # 0.5 -> .95 ... 18.5 -> .05


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ours(at=NOW - 3600, **more):
    return {"at": iso(at), "model": "m", "market": {"SPREAD": {"line": -3.5, "over": .5, "avg": 3.5, "ladder": [[-5.5, .4], [-4.5, .45], [-3.5, .5], [-2.5, .56], [-1.5, .6]]},
            "TOTAL": {"line": 9.5, "over": .5, "avg": 10, "ladder": LADDER}, "ML": {"line": None, "over": .6, "avg": 3.5}},
            "props": [{"player": "7", "name": "A Player", "team": "AA", "stat": "PTS", "line": 9.5, "over": .5, "avg": 10, "ladder": LADDER}], **more}


def page(kickoff=NOW + 30 * 3600, **more):
    return {"league": "nba", "game": "G", "espn": "1", "season": 2027, "week": 11, "kickoff": iso(kickoff), "home": {"abbr": "AA"}, "away": {"abbr": "BB"}, "ours": ours(**more)}


def prices(at, props, kickoff=NOW + 30 * 3600, game=None):
    return {"v": 1, "at": iso(at), "kickoff": iso(kickoff), "game": game or {}, "players": {"7": {"PTS": props}}}


def test_our_chance_at_any_line():
    row = {"line": 9.5, "over": .5, "ladder": LADDER}
    assert lines.ours_at(row, 7.5) == (.6, 0)
    win, push = lines.ours_at(row, 8)          # over 8.5 or under 7.5; 8 itself is a push
    assert push == pytest.approx(.05) and win == pytest.approx(.55 / .95)
    assert lines.ours_at(row, 19.5) is None and lines.ours_at(row, None) == (.5, 0)
    assert .55 < lines.ours_at({"ladder": [[5.5, .7], [9.5, .5]]}, 7.5)[0] < .65


def test_push_on_a_spread():
    row = ours()["market"]["SPREAD"]
    win, push = lines.ours_at(row, -3)          # home by 4 or more wins, by 3 is a push
    assert push == pytest.approx(.06) and win == pytest.approx(.5 / .94)


@pytest.mark.parametrize("stat,actual,line,side,want", [("SPREAD", 4, -3.5, "over", 1), ("SPREAD", 3, -3, "over", None), ("SPREAD", -2, 3.5, "under", 0), ("TOTAL", 220, 219.5, "over", 1), ("ML", -1, 0, "over", 0), ("PTS", 9, 9.5, "under", 1)])
def test_who_won(stat, actual, line, side, want):
    assert lines.won(stat, actual, line, side) is want or lines.won(stat, actual, line, side) == want


def test_units():
    assert record.units(["b", "over", 9.5, 150, .5, .1], "PTS", 12) == 1.5
    assert record.units(["b", "over", 9.5, -200, .5, .1], "PTS", 12) == .5
    assert record.units(["b", "over", 9, -200, .5, .1], "PTS", 9) == 0
    assert record.units(["b", "under", None, 120, .5, .1], "ML", 3) == -1


def test_ours_never_changes_and_parts_can_come_apart():
    first = {**page(), "ours": {k: v for k, v in ours().items() if k != "props"}}
    saved = run.merge(None, first)
    assert saved["props"] == [] and saved["ours"]["props_at"] is None
    later = page(at=NOW)
    later["ours"]["market"]["TOTAL"]["line"] = 99
    saved = run.merge(saved, later)
    assert saved["market"]["TOTAL"]["line"] == 9.5 and saved["ours"]["at"] == iso(NOW - 3600)
    assert len(saved["props"]) == 1 and saved["ours"]["props_at"] == iso(NOW)
    assert run.merge(json.loads(json.dumps(saved)), page()) == saved


def test_first_and_last_lines_and_the_bet():
    p = run.merge(None, page())
    assert run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110], ["y", 8.5, 120, -140]]), NOW)
    row = p["props"][0]
    assert row["books"]["x"]["open"] == [iso(NOW - 60), 7.5, .5, .6] and "early" not in row["books"]["x"]
    assert row["bet"][:4] == ["y", "over", 8.5, 120] and row["bet"][5] == pytest.approx(.55 * 2.2 - 1, abs=1e-4)
    assert not run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)          # the same look
    t = NOW + 28 * 3600
    assert run.watch(p, prices(t, [["x", 9.5, -110, -110], ["z", 9.5, -110, -110]]), t + 60)
    assert row["books"]["x"]["open"][1] == 7.5 and row["books"]["x"]["close"][1] == 9.5 and row["books"]["z"]["open"][1] == 9.5
    assert row["open"][0] == iso(NOW - 60) and row["close"][1] == 9.5 and row["bet"][0] == "y"


def test_a_prop_that_was_up_before_ours_says_so_itself():
    x = page()
    x["ours"]["props"][0]["early"] = True
    p = run.merge(None, x)
    run.watch(p, prices(NOW - 60, [["x", 7.5, 150, -190]], game={"TOTAL": [["x", 9.5, -110, -110]]}), NOW)
    assert p["props"][0]["books"]["x"]["early"] and p["props"][0]["bet"] is None
    assert "early" not in p["market"]["TOTAL"]["books"]["x"]


def test_quiet_hours_keep_new_books_only():
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)
    assert not run.watch(p, prices(NOW + 900, [["x", 8.5, -110, -110]]), NOW + 960)
    assert run.watch(p, prices(NOW + 1800, [["x", 8.5, -110, -110], ["z", 9.5, -110, -110]]), NOW + 1860)
    assert p["props"][0]["books"]["x"]["close"][1] == 7.5 and "z" in p["props"][0]["books"]


@pytest.mark.parametrize("more,at", [({}, NOW - 3700), ({"early": True}, NOW - 60)])
def test_a_line_up_before_ours_is_marked_and_never_bet(more, at):
    p = run.merge(None, page(**more))
    if at < NOW - 3600:          # it was up when ours was saved
        assert not run.watch(p, prices(at, [["x", 7.5, -110, -110]]), NOW)          # over an hour old, so not used
        run.watch(p, prices(at, [["x", 7.5, -110, -110]]), at + 60)
    else:
        run.watch(p, prices(at, [["x", 7.5, -110, -110]]), NOW)
    row = p["props"][0]
    assert row["books"]["x"]["early"] and row["bet"] is None
    out = record.build([p])
    assert out["early"] == 1 and out["all"]["props"]["lines"] == 0


def test_nothing_after_kickoff():
    p = run.merge(None, page())
    late = NOW + 31 * 3600
    assert not run.watch(p, prices(late - 60, [["x", 7.5, -110, -110]]), late)


class League:
    pages, final = [], {}
    make = staticmethod(lambda now, have: [p for p in League.pages if p["game"] not in have])
    results = staticmethod(lambda pages: League.final)


def test_a_game_from_opener_to_record(tmp_path):
    League.pages, League.final = [page()], {}
    source, out = tmp_path / "prices/nba", tmp_path / "out"
    source.mkdir(parents=True)
    game = {"SPREAD": [["x", -2.5, -110, -110]], "TOTAL": [["x", 9, -110, -110]], "ML": [["x", None, 100, -120]]}
    (source / "1.json").write_text(json.dumps(prices(NOW - 60, [["x", 7.5, -110, -110]], game=game)))
    assert run.once("nba", League, tmp_path / "prices", out, NOW) == 1
    assert run.once("nba", League, tmp_path / "prices", out, NOW + 60) == 0
    League.final = {("G", "", "SPREAD"): 5, ("G", "", "ML"): 5, ("G", "", "TOTAL"): 12}
    assert run.once("nba", League, tmp_path / "prices", out, NOW + 34 * 3600) == 1
    saved = json.loads((out / "nba/games/G.json").read_text())
    assert saved["props"][0]["result"] == "void" and saved["market"]["SPREAD"]["result"] == 5 and saved["graded"]
    rec = json.loads((out / "nba/record.json").read_text())
    assert rec["all"]["game"]["lines"] == 3 and rec["all"]["game"]["bets"]["0%"]["n"] >= 1 and rec["all"]["props"]["bets"]["0%"]["n"] == 0
    assert rec["days"][0]["day"] == "2026-12-30" and any(b["result"] == "void" and b["units"] == 0 for b in rec["bets"])
    [row] = json.loads((out / "nba/index.json").read_text())["games"]
    assert row["lines"]["SPREAD"][:3] == [-3.5, .5, -2.5]


def test_range_counts_a_game_once():
    total, half = record.spread([1, 1, -1, -1], ["a", "a", "b", "b"])
    assert total == 0 and half == pytest.approx(1.96 * (2 * 8) ** .5)
    assert record.spread([1.], ["a"]) == (1., None)
