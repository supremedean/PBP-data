import json
import subprocess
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


def test_a_push_is_counted_once_in_the_expected_profit():
    """A fair bet at +100 stays at zero however often it is a push, and an edge shrinks only by the share of pushes."""
    even = {"line": 9.5, "over": .5, "ladder": [[8.5, .54], [9.5, .46]]}
    b = lines.bet(even, [("x", 9, 101, 101)], "t")
    assert b[5] == pytest.approx(.46 * .01, abs=1e-4)
    b = lines.bet({**even, "ladder": [[8.5, .60], [9.5, .52]]}, [("x", 9, -110, -110)], "t")
    assert b[1] == "over" and b[4] == pytest.approx(.52 / .92, abs=1e-4)
    assert b[5] == pytest.approx(.52 * 100 / 110 - .40, abs=1e-4)          # what 1 unit makes when it wins 52% and loses 40%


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
    first["ours"]["who"] = {"7": [1., 0.]}
    saved = run.merge(None, first)
    assert saved["props"] == [] and saved["ours"]["props_at"] is None
    later = page(at=NOW)
    later["ours"]["market"]["TOTAL"]["line"] = 99
    later["ours"]["who"] = {"7": [1., 1.]}      # back since the game lines were made
    saved = run.merge(saved, later)
    assert saved["ours"]["who"] == {"7": [1., 1.]}
    assert saved["market"]["TOTAL"]["line"] == 9.5 and saved["ours"]["at"] == iso(NOW - 3600)
    assert len(saved["props"]) == 1 and saved["ours"]["props_at"] == iso(NOW)
    assert run.merge(json.loads(json.dumps(saved)), page()) == saved


def test_first_and_last_lines_and_the_bet():
    p = run.merge(None, page())
    assert run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110], ["y", 8.5, 120, -140]]), NOW)
    row = p["props"][0]
    assert row["books"]["x"]["open"] == [iso(NOW - 60), 7.5, .5, .6, -110, -110] and "early" not in row["books"]["x"]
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


def test_each_book_is_compared_on_its_own_lines():
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 9.5, -110, -110], ["z", 7.5, -110, -110]], game={"ML": [["x", None, 100, -120]]}), NOW)
    row = p["props"][0]
    assert record.build([p])["by_book"] == []          # nothing graded yet
    row["result"], p["market"]["ML"]["result"] = 12, 5
    x, z = record.build([p])["by_book"]
    ours = abs(12 - row["line"])
    assert (x["book"], z["book"], x["game"], z["game"]) == ("x", "z", None, None)          # a moneyline has no miss
    assert x["props"]["miss"] == {"ours": ours, "open": 2.5, "close": 2.5} and z["props"]["miss"]["open"] == 4.5
    assert x["props"]["lead"] == [2.5 - ours, None, None] and x["props"]["graded"] == x["props"]["games"] == 1
    assert z["props"]["brier"]["book"] == .25
    row["result"] = "void"
    assert record.build([p])["by_book"] == []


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
    assert run.once("nba", League, tmp_path / "prices", out, NOW, root=tmp_path) == 1
    assert run.once("nba", League, tmp_path / "prices", out, NOW + 60, root=tmp_path) == 0
    League.final = {("G", "", "SPREAD"): 5, ("G", "", "ML"): 5, ("G", "", "TOTAL"): 12}
    assert run.once("nba", League, tmp_path / "prices", out, NOW + 34 * 3600, root=tmp_path) == 2          # the game, and its day's top list
    saved = json.loads((out / "nba/games/G.json").read_text())
    assert saved["props"][0]["result"] == "void" and saved["market"]["SPREAD"]["result"] == 5 and saved["graded"]
    rec = json.loads((out / "nba/record.json").read_text())
    month = json.loads((out / "nba" / rec["bet_files"][0]).read_text())
    assert len(month["bets"]) == 4 and all(len(b) == len(month["columns"]) for b in month["bets"])
    assert json.loads((out / "nba/top.json").read_text())["2026-12-30"]["bets"] == [["G", "7", "PTS"]]
    assert rec["all"]["game"]["lines"] == 3 and rec["all"]["game"]["bets"]["0%"]["n"] >= 1 and rec["all"]["props"]["bets"]["0%"]["n"] == 0
    assert rec["days"][0]["day"] == "2026-12-30" and any(b["result"] == "void" and b["units"] == 0 for b in rec["bets"])
    [row] = json.loads((out / "nba/index.json").read_text())["games"]
    assert row["lines"]["SPREAD"][:3] == [-3.5, .5, -2.5]


def test_range_counts_a_game_once():
    total, half = record.spread([1, 1, -1, -1], ["a", "a", "b", "b"])
    assert total == 0 and half == pytest.approx(1.96 * (2 * 8) ** .5)
    assert record.spread([1.], ["a"]) == (1., None)


def test_edge_is_kept_with_the_bet_and_splits_the_record():
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)
    row = p["props"][0]
    assert row["bet"][7] == pytest.approx(.6 - 110 / 210, abs=1e-4)
    row["result"] = 12
    edges = record.build([p])["all"]["props"]["edges"]
    assert [e["n"] for e in edges] == [0, 0, 1, 0, 0] and edges[2]["said"] == .6 and edges[2]["hit"] == 1


def slate(gain_by_player, kickoff=NOW, at=NOW - 3600, game="G"):
    bet = lambda g, t: ["x", "over", 9.5, -110, .6, g, iso(t), .1, None, None]
    rows = [{"player": who, "name": who, "stat": s, "books": {"x": {}}, "open": [iso(at), 9.5, .5, .6, 1], "close": [iso(at), 9.5, .5, .6, 1], "line": 9.5, "bet": bet(g, t)} for who, s, g, t in gain_by_player]
    return {"game": game, "kickoff": iso(kickoff), "ours": {}, "market": {}, "props": rows}


def test_top_list_locks_one_line_a_player_and_never_changes():
    early, late = NOW - 3600, NOW + 600
    a = slate([(f"p{i}", "PTS", .01 * i, early) for i in range(1, 31)] + [("p30", "REB", .5, early), ("p1", "AST", .9, late)])
    b = slate([("q", "PTS", .4, early)], kickoff=NOW + 7200, game="H")
    days = record.pick_top([a, b], {})
    [(day, got)] = days.items()
    assert len(got["bets"]) == 25 and got["bets"][:2] == [["G", "p30", "REB"], ["H", "q", "PTS"]] and ["G", "p1", "AST"] not in got["bets"]
    b["props"][0]["bet"][5] = 9
    assert record.pick_top([a, b], json.loads(json.dumps(days))) == days
    for r in a["props"]:
        r["result"] = 12
    b["props"][0]["result"] = "void"
    out = record.build([a, b], days)["top"]
    assert out["10"]["n"] == 9 and out["25"]["n"] == 24 and out["10"]["hit"] == 1
    assert out["days"][0]["day"] == day and out["days"][0]["bets"][1]["units"] == 0


def test_a_failed_push_is_tried_again(tmp_path, monkeypatch):
    tries = []

    def push(*args):
        tries.append(1)
        if len(tries) == 1:
            raise OSError("no network")
    looks = iter([1, 0, 0])
    clock = iter(range(0, 10 ** 6, 200))
    monkeypatch.setattr(run, "push", push)
    monkeypatch.setattr(run, "refresh", lambda *a: None)
    monkeypatch.setattr(run, "_git", lambda *a, **k: "")
    monkeypatch.setattr(run, "once", lambda *a: next(looks, 0))
    monkeypatch.setattr(run.time, "sleep", lambda s: None)
    monkeypatch.setattr(run.time, "time", lambda: next(clock))
    assert run.main(["--out", str(tmp_path / "o"), "--branch", "openers", "--leagues", "nba", "--minutes", "40"]) == 0
    assert len(tries) == 2


def test_trouble_with_results_costs_neither_new_lines_nor_the_look_at_the_books(tmp_path):
    def broken(*args):
        raise OSError("no download")
    old = run.merge(None, {**page(kickoff=NOW - 4 * 3600), "game": "OLD", "espn": "2"})
    run.dump(tmp_path / "out/nba/games/OLD.json", old)
    League.pages, League.final = [page()], {}
    source = tmp_path / "prices/nba"
    source.mkdir(parents=True)
    (source / "1.json").write_text(json.dumps(prices(NOW - 60, [["x", 7.5, -110, -110]])))
    trouble = type("Trouble", (), {"make": League.make, "results": staticmethod(broken), "kickoffs": staticmethod(broken)})
    assert run.once("nba", trouble, tmp_path / "prices", tmp_path / "out", NOW, root=tmp_path) == 1
    saved = json.loads((tmp_path / "out/nba/games/G.json").read_text())
    assert saved["ours"]["at"] == iso(NOW - 3600) and saved["props"][0]["open"][1] == 7.5
    trouble.make = staticmethod(broken)
    (source / "1.json").write_text(json.dumps(prices(NOW + 840, [["x", 7.5, -110, -110], ["y", 8.5, -110, -110]])))
    assert run.once("nba", trouble, tmp_path / "prices", tmp_path / "out", NOW + 900, root=tmp_path) == 1


def test_a_bet_saved_without_an_edge_gets_one(tmp_path):
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)
    bet = p["props"][0]["bet"]
    edge, p["props"][0]["bet"] = bet[7], bet[:7]
    run.dump(tmp_path / "nba/games/G.json", p)
    assert run.load(tmp_path, "nba")["G"]["props"][0]["bet"][7:] == [edge, None, None]


def test_lines_that_can_not_be_made_turn_the_run_red_until_they_can(tmp_path, monkeypatch):
    def broken(*args):
        raise OSError("no data")
    broken.__name__ = "make"
    monkeypatch.setattr(run, "TROUBLE", set())
    assert run.attempt(broken, [], "nba") == [] and run.TROUBLE == {("nba", "make")}
    monkeypatch.setattr(run, "refresh", lambda *a: None)
    monkeypatch.setattr(run, "once", lambda *a: 0)
    assert run.main(["--out", str(tmp_path), "--leagues", "nba"]) == 1

    def make():
        return [1]
    assert run.attempt(make, [], "nba") == [1] and not run.TROUBLE
    assert run.main(["--out", str(tmp_path), "--leagues", "nba"]) == 0


def test_results_are_asked_for_again_sooner_after_a_failure(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(run, "TROUBLE", {("nba", "results")})
    monkeypatch.setattr(run, "refresh", lambda *a: None)
    monkeypatch.setattr(run.importlib, "import_module", lambda name: type("M", (), {"GRADE_EVERY": 12 * 3600}))
    now = [10.0 ** 9]
    monkeypatch.setattr(run.time, "time", lambda: now[0])
    monkeypatch.setattr(run.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(run, "once", lambda *a: asked.append(a[5]) or 0)
    run.main(["--out", str(tmp_path), "--leagues", "nba", "--minutes", "62"])
    assert 2 <= sum(asked) <= 3


def test_a_look_or_a_refresh_that_keeps_failing_turns_the_run_red(tmp_path, monkeypatch):
    def broken(*args):
        raise OSError("no")
    monkeypatch.setattr(run, "TROUBLE", set())
    monkeypatch.setattr(run, "refresh", lambda *a: None)
    monkeypatch.setattr(run, "once", broken)
    args = ["--out", str(tmp_path), "--leagues", "nba"]
    assert run.main(args) == 1
    monkeypatch.setattr(run, "once", lambda *a: 0)
    assert run.main(args) == 0
    monkeypatch.setattr(run, "refresh", broken)
    assert run.main(args) == 1


def test_each_book_keeps_its_own_prices_and_the_middle_of_all_books_has_none(tmp_path):
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 7.5, -140, 110], ["y", 7.5, -200, 160]], game={"ML": [["x", None, -150, 130]]}), NOW)
    row, money = p["props"][0], p["market"]["ML"]
    assert row["books"]["x"]["open"][4:] == [-140, 110] and row["books"]["y"]["open"][4:] == [-200, 160]
    assert money["books"]["x"]["open"][1] is None and money["books"]["x"]["open"][4:] == [-150, 130]
    assert len(row["open"]) == 5 and row["open"][4] == 2
    old = row["books"]["x"]["open"] = row["books"]["x"]["open"][:4]          # saved before prices were kept
    t = NOW + 28 * 3600
    assert run.watch(p, prices(t, [["x", 7.5, -160, 125]]), t + 60)
    assert row["books"]["x"]["open"] == old and row["books"]["x"]["close"][4:] == [-160, 125]


def test_book_prices_go_a_week_after_the_game_and_nothing_else_does(tmp_path):
    p = run.merge(None, page())
    run.watch(p, prices(NOW - 60, [["x", 7.5, -140, 110]]), NOW)
    before, League.pages, League.final = json.loads(json.dumps(p)), [], {}
    run.dump(tmp_path / "out/nba/games/G.json", p)
    read = lambda: json.loads((tmp_path / "out/nba/games/G.json").read_text())
    end = NOW + 30 * 3600
    run.once("nba", League, tmp_path, tmp_path / "out", end + 6.9 * 86400)
    assert read()["props"][0] == before["props"][0]
    assert run.once("nba", League, tmp_path, tmp_path / "out", end + 7.1 * 86400) == 1
    row, old = read()["props"][0], before["props"][0]
    assert row["books"]["x"] == {"open": old["books"]["x"]["open"][:4], "close": old["books"]["x"]["close"][:4]}
    assert {k: v for k, v in row.items() if k != "books"} == {k: v for k, v in old.items() if k != "books"} and row["bet"][3] == old["bet"][3]
    assert run.once("nba", League, tmp_path, tmp_path / "out", end + 7.2 * 86400) == 0


def git(at, *args):
    return subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_the_branch_has_no_past_and_never_loses_a_game(tmp_path):
    far, here, out = tmp_path / "far", tmp_path / "here", tmp_path / "out"
    subprocess.run(["git", "init", "-q", "--bare", str(far)], check=True)
    subprocess.run(["git", "clone", "-q", str(far), str(here)], check=True, capture_output=True)
    git(here, "config", "user.name", "t")
    git(here, "config", "user.email", "t@example.com")
    for text in ("one", "two"):
        for f in ("a", "b"):
            run.dump(out / f"nba/games/{f}.json", text)
        run.push(here, out, "openers", text)
        assert git(far, "log", "--format=%s", "openers") == text
    (out / "nba/games/b.json").unlink()
    with pytest.raises(ValueError, match="1 files would be lost"):
        run.push(here, out, "openers", "three")
    assert git(far, "show", "openers:nba/games/b.json") == '"two"'


def test_the_corrected_chance_sits_a_third_of_the_way_from_the_book_to_ours():
    third = lines.corrected(.5, .6, .331)
    assert third == pytest.approx(.5335, abs=1e-4) and lines.corrected(.5, .6, 1) == pytest.approx(.6) and lines.corrected(.5, .6, 0) == pytest.approx(.5)
    assert lines.corrected(.5, .4, .331) == pytest.approx(1 - third)
    assert .5 < lines.corrected(.5, 1.0, .331) < .9


def test_a_prop_bet_has_a_corrected_edge_and_a_game_line_has_none():
    p = run.merge(None, page())
    assert p["trust"] == {"props": .331}
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]], game={"TOTAL": [["x", 7.5, -110, -110]]}), NOW)
    b = p["props"][0]["bet"]
    assert b[4] == .6 and b[7] == pytest.approx(.6 - 110 / 210, abs=1e-4) and b[8] == pytest.approx(.5335, abs=1e-4) and b[9] == pytest.approx(.5335 - 110 / 210, abs=1e-4)
    assert p["market"]["TOTAL"]["bet"][8:] == [None, None]
    q = run.merge(None, page())
    run.watch(q, prices(NOW - 60, [["x", 11.5, -110, -110]]), NOW)          # an under, where the book's own side is one minus its over
    assert q["props"][0]["bet"][1] == "under" and q["props"][0]["bet"][8] == pytest.approx(.5335, abs=1e-4)
    p["props"][0]["result"], p["market"]["TOTAL"]["result"] = 12, 12
    out = record.build([p])["all"]
    assert out["game"]["corrected"] is None and [x["n"] for x in out["props"]["corrected"]] == [1, 0, 0, 0, 0]
    assert out["props"]["corrected"][0]["said"] == b[8] and out["props"]["corrected"][0]["hit"] == 1 and out["props"]["edges"][2]["said"] == .6
    row = dict(zip(record.BET, next(x for v in record.ledger([p]).values() for x in v if x[4] == "PTS"), strict=True))
    assert row["corrected"] == b[8] and row["corrected_edge"] == b[9] and row["edge"] == b[7]


def test_nfl_stats_have_their_own_correction_or_none():
    p = run.merge(None, {**page(), "league": "nfl"})
    assert p["trust"]["RUSHY"] == .25 and "REC" not in p["trust"] and "props" not in p["trust"]
    p["trust"] = {**p["trust"], "PTS": .25}         # the page's one prop, as if it were tested
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)
    assert .5 < p["props"][0]["bet"][8] < p["props"][0]["bet"][4]


def test_a_stat_without_a_tested_correction_shows_none():
    p = run.merge(None, {**page(), "league": "nfl"})
    run.watch(p, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW)
    assert p["props"][0]["bet"][7] > 0 and p["props"][0]["bet"][8:] == [None, None]


WHY = [{"player": "9", "name": "A Star", "team": "AA", "from": "active", "to": "out", "seen": iso(NOW + 500), "by": "x", "url": None}]


def newer(at, **more):
    """The game made again after news: a lower total, and a different line on the player."""
    x = {**page(at=at, **more), "why": WHY}
    x["ours"]["market"]["TOTAL"] |= {"line": 5.5, "over": .52}
    x["ours"]["props"][0] |= {"line": 12.5, "ladder": [[k + 3, p] for k, p in LADDER]}
    return x


def news(tmp_path, monkeypatch, fresh):
    """One saved game, and a league whose `rework` gives `fresh`. Returns (look at a time with these prices, what is saved)."""
    monkeypatch.setattr(run, "TROUBLE", set())
    League.pages, League.final = [page()], {}
    asked, source = [], tmp_path / "prices/nba"
    source.mkdir(parents=True)

    def again(now, pages):
        asked.append([p["game"] for p in pages])
        return [x for x in fresh if x["game"] in asked[-1]]
    module = type("News", (), {"make": League.make, "results": League.results, "rework": staticmethod(again)})

    def look(t, price=None):
        if price:
            (source / "1.json").write_text(json.dumps(price))
        return run.once("nba", module, tmp_path / "prices", tmp_path / "out", t)
    return look, lambda: json.loads((tmp_path / "out/nba/games/G.json").read_text()), asked


def test_major_news_replaces_our_lines_and_keeps_the_old_ones(tmp_path, monkeypatch):
    fresh = []
    look, saved, asked = news(tmp_path, monkeypatch, fresh)
    look(NOW)
    first = saved()
    fresh.append(newer(NOW + 600))
    assert look(NOW + 600) == 1
    p = saved()
    assert p["market"]["TOTAL"]["line"] == 5.5 and p["props"][0]["line"] == 12.5 and p["ours"]["at"] == p["ours"]["props_at"] == iso(NOW + 600)
    assert p["versions"] == [{k: first[k] for k in ("ours", "market", "props")}]
    assert p["reworked"][0]["why"] == WHY and p["reworked"][0]["before"]["TOTAL"] == [9.5, .5] and p["reworked"][0]["after"]["TOTAL"] == [5.5, .52]
    [row] = json.loads((tmp_path / "out/nba/index.json").read_text())["games"]
    assert row["reworked"] == iso(NOW + 600) and row["lines"]["TOTAL"][0] == 5.5
    fresh.clear()
    look(NOW + 1200, prices(NOW + 1190, [["x", 9.5, -110, -110]], game={"TOTAL": [["x", 9.5, -110, -110]]}))
    p = saved()
    new, old = p["props"][0], p["versions"][0]["props"][0]
    assert "early" not in new["books"]["x"] and new["bet"][1] == "over" and new["open"][3] == .65 and old["open"][3] == .5 and old["bet"] is None
    League.final = {("G", "", "SPREAD"): 5, ("G", "", "ML"): 5, ("G", "", "TOTAL"): 12, ("G", "7", "PTS"): 15}
    look(NOW + 34 * 3600)
    rec = json.loads((tmp_path / "out/nba/record.json").read_text())
    assert rec["all"]["props"]["lines"] == 1 and rec["all"]["props"]["bets"]["0%"]["n"] == 1
    r = rec["reworked"]
    assert r["games"] == 1 and r["after"]["props"]["miss"]["ours"] == 2.5 and r["before"]["props"]["miss"]["ours"] == 5.5 and r["after"]["props"]["miss"]["open"] == r["before"]["props"]["miss"]["open"]
    look(NOW + 30 * 3600 + 8 * 86400)
    assert all(len(x["props"][0]["books"]["x"]["open"]) == 4 for x in (saved(), saved()["versions"][0]))


def test_nothing_is_reworked_once_any_book_is_up(tmp_path, monkeypatch):
    fresh = [newer(NOW + 600)]
    look, saved, asked = news(tmp_path, monkeypatch, fresh)
    game = {"ML": [["x", None, -110, -110]]}          # a single market of a single book is enough, even at an hour we don't use
    look(NOW, prices(NOW - 7200, [], game=game))
    assert asked == [] and "versions" not in saved()
    look(NOW + 600, prices(NOW + 590, [], game=game))
    look(NOW + 1200)
    assert asked == [] and saved()["market"]["TOTAL"]["line"] == 9.5
    (tmp_path / "prices/nba/1.json").write_text("{")
    assert run.on_sale({"market": {}, "props": []}, tmp_path / "prices/nba/1.json")


@pytest.mark.parametrize("more", [{"early": True}, {"props_early": True}])
def test_a_book_seen_while_reworking_stops_it(more):
    p = run.merge(None, page())
    before = json.dumps(p)
    assert not run.rework(p, newer(NOW, **more)) and json.dumps(p) == before


def test_a_book_that_was_up_before_the_rework_brings_the_older_lines_back():
    p = run.merge(None, page())
    assert run.rework(p, newer(NOW)) and run.rework(p, {**newer(NOW + 1800), "why": WHY})
    assert len(p["versions"]) == 2
    t = NOW + 2000
    assert run.watch(p, prices(NOW + 900, [["x", 9.5, -110, -110]]), t)          # after the first rework and before the second
    assert p["ours"]["at"] == iso(NOW) and [bool(x.get("undone")) for x in p["reworked"]] == [False, True] and len(p["versions"]) == 1
    assert p["versions"][0]["ours"]["at"] == iso(NOW - 3600) and p["props"][0]["bet"] and "early" not in p["props"][0]["books"]["x"]
    n = run.merge(None, page())
    run.rework(n, newer(NOW))
    n["reworked"].append({"at": iso(NOW + 60), "part": "props"})      # props alone were made again after that
    assert run.watch(n, prices(NOW - 900, [["x", 9.5, -110, -110]]), NOW + 100) and [bool(x.get("undone")) for x in n["reworked"]] == [True, False]
    q = run.merge(None, page())
    run.rework(q, newer(NOW))
    run.watch(q, prices(NOW - 60, [["x", 7.5, -110, -110]]), NOW + 60)
    assert q["versions"] == [] and q["props"][0]["line"] == 9.5 and q["props"][0]["bet"] and record.build([q])["reworked"] is None


def test_a_refresh_isn_t_news_and_goes_back_too():
    quiet = lambda at: {k: v for k, v in newer(at).items() if k != "why"}
    p = run.merge(None, page())
    assert run.rework(p, quiet(NOW)) and p["market"]["TOTAL"]["line"] == 5.5 and "reworked" not in p and p["versions"][0]["refreshed"]
    assert run.rework(p, newer(NOW + 1800)) and len(p["versions"]) == 2 and len(p["reworked"]) == 1
    late = json.loads(json.dumps(p))
    assert run.watch(p, prices(NOW - 900, [["x", 9.5, -110, -110]]), NOW + 2000)          # before both
    assert p["ours"]["at"] == iso(NOW - 3600) and p["versions"] == [] and p["reworked"][0]["undone"] and "refreshed" not in p
    assert run.watch(late, prices(NOW + 1900, [["x", 9.5, -110, -110]]), NOW + 2000)          # after both: only the lines from before the news are followed
    assert late["ours"]["at"] == iso(NOW + 1800) and [v["ours"]["at"] for v in late["versions"]] == [iso(NOW)]
    alone = run.merge(None, page())
    run.rework(alone, quiet(NOW))
    run.watch(alone, prices(NOW + 60, [["x", 9.5, -110, -110]]), NOW + 100)
    assert alone["versions"] == [] and record.build([alone])["reworked"] is None


def test_only_the_parts_that_were_made_again_change():
    p = run.merge(None, page())
    x = newer(NOW)
    x["ours"] = {k: v for k, v in x["ours"].items() if k != "props"}
    assert run.rework(p, x) and p["market"]["TOTAL"]["line"] == 5.5 and p["props"][0]["line"] == 9.5 and p["ours"]["props_at"] == iso(NOW - 3600) and p["ours"]["at"] == iso(NOW)


def props_again(at, *rows, **more):
    """News on a game that is up: these props made again."""
    row = lambda who, stat, line, **x: {"player": who, "name": who, "team": "AA", "stat": stat, "line": line, "over": .5, "avg": line, "ladder": [[k + 3, p] for k, p in LADDER], **x}
    return {**page(), "why": WHY, "ours": {"model": "n", "props_at": iso(at), "props_early": False, "who": {"7": [30, 0]}, "props": [row(*r, **more) for r in rows]}}


def three():
    p = page()
    p["ours"]["props"] += [{**p["ours"]["props"][0], "stat": "REB"}, {**p["ours"]["props"][0], "player": "8"}]
    return run.merge(None, p)


def test_a_prop_can_change_until_a_book_has_it_and_the_first_line_stays():
    p = three()
    run.watch(p, prices(NOW - 60, [["x", 9.5, -110, -110]]), NOW)          # points are up, rebounds aren't
    points = json.loads(json.dumps(p["props"][0]))
    assert run.swap(p, props_again(NOW, ("7", "PTS", 12.5), ("7", "REB", 12.5), ("9", "PTS", 4.5)), {("7", "PTS")})
    assert p["props"][0] == points and [(r["player"], r["stat"], r["line"]) for r in p["props"]] == [("7", "PTS", 9.5), ("7", "REB", 12.5), ("9", "PTS", 4.5)]
    assert p["props"][1]["was"][0]["line"] == 9.5 and p["dropped"][0]["player"] == "8" and p["ours"]["props_at"] == iso(NOW - 3600) and p["market"]["TOTAL"]["line"] == 9.5
    look = {**prices(NOW + 600, [["x", 9.5, -110, -110]]), "players": {"7": {"REB": [["x", 9.5, -110, -110]]}}}
    assert run.watch(p, look, NOW + 610)
    new, old = p["props"][1], p["props"][1]["was"][0]
    assert "early" not in new["books"]["x"] and new["open"][3] == .65 and old["open"][3] == .5 and new["bet"] and not old["bet"]
    run.settle([p], {("G", "", "TOTAL"): 12, ("G", "7", "REB"): 13, ("G", "7", "PTS"): 13}, NOW + 40 * 3600)
    r = record.build([p])["reworked"]
    assert r["games"] == 1 and (r["after"]["props"]["miss"]["ours"], r["before"]["props"]["miss"]["ours"]) == (.5, 3.5)
    assert next(b for b in record.ledger([p])[record.day(p)[:7]] if b[4] == "REB")[17] == "n"
    assert run.forget(p) and len(old["books"]["x"]["open"]) == 4


def test_a_prop_a_book_already_had_goes_back_to_the_line_before():
    p = three()
    p["ours"]["rest"] = ["BUF"]
    assert run.swap(p, props_again(NOW, ("7", "PTS", 12.5), ("7", "REB", 12.5)), set())
    assert "rest" not in p["ours"]      # the newest props know who may rest
    assert run.swap(p, props_again(NOW + 1800, ("7", "PTS", 13.5), ("7", "REB", 13.5)), set()) and [x["line"] for x in p["props"][0]["was"]] == [9.5, 12.5]
    look = {**prices(NOW + 900, [["x", 9.5, -110, -110]])}
    look["players"]["8"] = {"PTS": [["x", 9.5, -110, -110]]}
    run.watch(p, look, NOW + 2000)          # after the first change and before the second
    assert (p["props"][0]["line"], p["props"][1]["line"]) == (12.5, 13.5) and "early" not in p["props"][0]["books"]["x"] and p["props"][0]["was"][0]["line"] == 9.5
    assert len(p["dropped"]) == 1          # his came after we took it off
    look["at"] = iso(NOW - 60)
    q = three()
    run.swap(q, props_again(NOW, ("7", "PTS", 12.5)), set())
    run.watch(q, look, NOW + 10)
    assert {(r["player"], r["stat"]): r["line"] for r in q["props"]} == {("7", "PTS"): 9.5, ("8", "PTS"): 9.5} and "was" not in q["props"][0] and q["props"][0]["bet"] is None


def test_props_seen_at_a_book_while_making_them_stay():
    p = three()
    before = json.dumps(p)
    assert not run.swap(p, props_again(NOW, ("7", "PTS", 12.5), ("7", "REB", 12.5), ("8", "PTS", 12.5), early=True), set()) and json.dumps(p) == before


def test_a_look_asks_only_about_games_that_are_up_with_props_left(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "TROUBLE", set())
    League.pages, League.final, asked = [page()], {}, []
    source = tmp_path / "prices/nba"
    source.mkdir(parents=True)
    again = lambda now, pages: asked.append(len(pages)) or [props_again(NOW, ("7", "PTS", 12.5))]
    again.__name__ = "rework_props"
    module = type("P", (), {"make": League.make, "results": League.results, "rework_props": staticmethod(again)})
    look = lambda t, props: ((source / "1.json").write_text(json.dumps(prices(t - 10, props, game={"ML": [["x", None, -110, -110]]}))), run.once("nba", module, tmp_path / "prices", tmp_path / "out", t))
    look(NOW, [])
    look(NOW + 600, [["x", 9.5, -110, -110]])
    p = json.loads((tmp_path / "out/nba/games/G.json").read_text())
    assert not run.TROUBLE and p["props"][0]["line"] == 12.5 and p["props"][0]["was"][0]["line"] == 9.5 and asked == [1]


@pytest.mark.parametrize("minutes,then,today,spread,want", [(30, 1, 0, None, True), (30, .6, 0, None, True), (30, 0, .6, None, True), (30, 1, .6, None, False), (30, 1, 1, None, False),
                                                            (15, 1, 0, None, False), (30, 1, 0, -4.5, False)])
def test_what_counts_as_major_in_the_nba(monkeypatch, minutes, then, today, spread, want):
    from datetime import timedelta

    from openers import nba
    now = datetime.fromtimestamp(NOW, timezone.utc)
    p = {**run.merge(None, page()), "game": "nba-1"}
    p["ours"]["who"] = {"9": [minutes, then]}
    change = {"player": "9", "name": "A Star", "team": "AA", "from": "active", "to": "out", "seen": iso(NOW - 60)}
    game = {"game_id": 1, "tip": now + timedelta(hours=30), "home_id": 1, "away_id": 2, "spread": spread}
    monkeypatch.setattr(nba.changes, "read", lambda *a: [change])
    monkeypatch.setattr(nba.feed, "upcoming", lambda *a: [game])
    monkeypatch.setattr(nba.feed, "injuries", lambda: {})
    monkeypatch.setattr(nba, "chances", lambda g, t, hurt: {"9": today} if t == 1 else {})
    monkeypatch.setattr(nba, "build", lambda games, coming, at: [{"game": f"nba-{g['game_id']}"} for g in games])
    got = nba.rework(now, [p])
    assert [x["why"][0]["name"] for x in got] == (["A Star"] if want else [])
    monkeypatch.setattr(nba.changes, "read", lambda *a: [{**change, "seen": iso(NOW - 7200)}])          # known when our lines were made
    assert nba.rework(now, [p]) == []


def listed(status, since=60):
    """One entry of nba.feed.injuries: what ESPN's list says."""
    return (status, "Rest", None, None, datetime.fromtimestamp(NOW - since, timezone.utc), None)


def night(monkeypatch, hurt, log=(), spread=None, who=None):
    """nba.rework at NOW for a game tomorrow. `hurt` is today's list, which also decides who can play."""
    from datetime import timedelta

    from openers import nba
    now = datetime.fromtimestamp(NOW, timezone.utc)
    p = {**run.merge(None, page()), "game": "nba-1"}
    p["ours"]["who"] = who or {"7": [30, 1.], "8": [30, 1.], "9": [12, 1.]}
    game = {"game_id": 1, "tip": now + timedelta(hours=30), "home_id": 1, "away_id": 2, "spread": spread}
    out = {str(k) for k, v in hurt.items() if v[0] == "Out"}
    monkeypatch.setattr(nba.changes, "read", lambda *a: list(log))
    monkeypatch.setattr(nba.feed, "upcoming", lambda *a: [game])
    monkeypatch.setattr(nba.feed, "injuries", lambda: hurt)
    monkeypatch.setattr(nba, "chances", lambda g, t, hurt: {x: 0. if x in out else 1. for x in p["ours"]["who"]} if t == 1 else {})
    monkeypatch.setattr(nba, "build", lambda games, coming, at: [{"game": f"nba-{g['game_id']}"} for g in games])
    return nba.rework(now, [p])


def test_a_regular_ruled_out_counts_before_the_news_log_has_him(monkeypatch):
    """2026-12-28: Golden State's coach said who would sit out the next day, and the news job hadn't run for three hours."""
    [got] = night(monkeypatch, {7: listed("Out"), 9: listed("Out")})
    assert got["why"] == [{"player": "7", "name": "A Player", "team": "AA", "from": "active", "to": "out", "seen": iso(NOW), "by": "ESPN's injury list", "url": None}]


def test_news_we_already_had_or_that_is_not_major_changes_nothing(monkeypatch):
    assert night(monkeypatch, {7: listed("Out")}, who={"7": [30, 0.]}) == []
    assert night(monkeypatch, {7: listed("Questionable"), 9: listed("Out")}) == []
    assert night(monkeypatch, {7: listed("Out")}, spread=-4.5) == []          # DraftKings is up on ESPN
    assert night(monkeypatch, {}, who={"7": [30, 0.]}) == []          # gone from one read of the list isn't back: the log waits for a second


def test_the_reason_is_what_the_list_says_now(monkeypatch):
    """An older change in the log said Curry was cleared, but he was ruled out after it."""
    old = {"player": "7", "name": "A Player", "team": "AA", "from": "questionable", "to": "active", "seen": iso(NOW - 60), "by": "the NBA's injury report", "url": "x"}
    [got] = night(monkeypatch, {7: listed("Out")}, [old])
    assert [(w["from"], w["to"], w["by"], w["url"]) for w in got["why"]] == [("active", "out", "ESPN's injury list", None)]
    new = {**old, "from": "active", "to": "out", "url": "y"}
    [got] = night(monkeypatch, {7: listed("Out")}, [new])
    assert got["why"][0]["url"] == "y"


def test_news_right_after_a_rework_makes_the_lines_again_and_the_first_ones_stay(tmp_path, monkeypatch):
    fresh = []
    look, saved, asked = news(tmp_path, monkeypatch, fresh)
    look(NOW)
    first = saved()
    for minutes in (10, 15):          # two pieces of news, five minutes apart
        fresh[:] = [newer(NOW + minutes * 60)]
        assert look(NOW + minutes * 60) == 1
    p = saved()
    assert p["ours"]["at"] == iso(NOW + 900) and [v["ours"]["at"] for v in p["versions"]] == [first["ours"]["at"], iso(NOW + 600)] and len(p["reworked"]) == 2
    fresh[:] = [newer(NOW + 1200)]
    look(NOW + 1200, prices(NOW + 1190, [["x", 9.5, -110, -110]]))          # the first book is up at this look, so the third comes too late
    p = saved()
    assert p["ours"]["at"] == iso(NOW + 900) and [v["ours"]["at"] for v in p["versions"]] == [first["ours"]["at"]]


def test_a_reworked_game_is_followed_to_the_start(tmp_path, monkeypatch):
    """The older lines have no league or kickoff of their own, and that ended every look at such a game once one of their props had a bet."""
    fresh = []
    look, saved, _ = news(tmp_path, monkeypatch, fresh)
    look(NOW)
    fresh.append(newer(NOW + 600))
    look(NOW + 600)
    fresh.clear()
    start = NOW + 30 * 3600
    for t, line in ((NOW + 1200, 7.5), (start - 600, 11.5)):
        look(t, prices(t - 10, [["x", line, -110, -110], ["y", line, -110, -110], ["z", line, -110, -110]]))
    p = saved()
    old = p["versions"][0]["props"][0]
    assert not run.TROUBLE and old["bet"] and p["looked"] == iso(start - 610)
    assert [x["books"]["x"][k][1] for x in (p["props"][0], old) for k in ("open", "close")] == [7.5, 11.5, 7.5, 11.5] and "worth" in old


def test_a_game_that_cannot_be_looked_at_ends_the_run_red(tmp_path, monkeypatch):
    look, saved, _ = news(tmp_path, monkeypatch, [])
    look(NOW, {"at": iso(NOW - 10), "kickoff": iso(NOW + 30 * 3600), "game": {"TOTAL": [["x", 9.5]]}, "players": {}})
    assert run.TROUBLE == {("nba", "G")}
    look(NOW + 600, prices(NOW + 590, [["x", 9.5, -110, -110]]))
    assert not run.TROUBLE


def basket(who, over=.12, starts=.95):
    return {"player": who, "name": who, "team": "AA", "over": over, "starts": starts}


def with_baskets(*rows, **more):
    x = page(**more)
    x["ours"]["first"] = list(rows)
    return x


def yes(at, prices_by_player, book="fd", **more):
    return {"v": 1, "at": iso(at), "kickoff": iso(NOW + 30 * 3600), "game": {}, "players": {who: {"FIRST_BASKET": [[book, None, price, None]]} for who, price in prices_by_player.items()}, **more}


def test_first_basket_prices_are_followed_apart_from_the_other_props():
    p = run.merge(None, with_baskets(basket("7"), basket("8", .10), basket("9", .20)))
    assert run.watch(p, yes(NOW - 60, {"7": 900, "8": 500}), NOW)
    a, b, c = p["first"]
    assert a["bet"] == ["fd", "over", None, 900, .12, pytest.approx(.2), iso(NOW - 60), pytest.approx(.02), None, None] and b["bet"] is None and c["books"] == {}
    assert a["open"] == [iso(NOW - 60), None, round(.1 / 1.17, 4), .12, 1]
    assert not run.watch(p, yes(NOW + 3 * 3600, {"7": 700}), NOW + 3 * 3600)          # quiet hours keep the first price
    t = NOW + 28 * 3600
    assert run.watch(p, yes(t, {"7": 700}), t + 60) and a["books"]["fd"]["close"][4] == 700 and a["bet"][3] == 900
    assert record.build([p])["all"]["props"]["lines"] == 0
    whole = {str(k): 800 for k in range(10)}
    q = run.merge(None, with_baskets(basket("7")))
    run.watch(q, yes(NOW - 60, whole), NOW)
    assert q["first"][0]["open"][2] == .1          # a whole list adds up to 1


def test_first_basket_bets_are_graded_and_a_player_who_does_not_start_is_void():
    p = run.merge(None, with_baskets(basket("7", .12), basket("8", .12), basket("9", .11)))
    run.watch(p, yes(NOW - 60, {"7": 900, "8": 900, "9": 900}), NOW)
    t = NOW + 28 * 3600
    run.watch(p, yes(t, {"7": 700, "8": 900, "9": 900}), t + 60)
    final = {("G", "", "TOTAL"): 200, ("G", "", "FIRST_BASKET"): 1, ("G", "7", "FIRST_BASKET"): 1, ("G", "9", "FIRST_BASKET"): 0}
    from openers import first
    assert first.build([p]) is None
    run.settle([p], final, t)
    assert [r["result"] for r in p["first"]] == [1, "void", 0]
    out = first.build([p])
    assert out["bets"]["0%"]["n"] == 2 and out["bets"]["0%"]["void"] == 1 and out["bets"]["0%"]["units"] == 8
    assert out["bets"]["20%"]["n"] == 1 and out["bets"]["20%"]["toward_us"] == 1 and out["bets"]["20%"]["at_close"] == pytest.approx(10 * .125 / 1.17 - 1, abs=1e-3)
    assert list(out["books"]) == ["fd"] and [x["units"] for x in out["recent"]] == [9, 0, -1]
    q = run.merge(None, with_baskets(basket("7")))
    run.watch(q, yes(NOW - 60, {"7": 900}), NOW)
    run.settle([q], {("G", "", "TOTAL"): 200}, t)          # the plays never came
    assert "result" not in q["first"][0] and first.build([q]) is None
    run.forget(p)
    assert len(p["first"][0]["books"]["fd"]["open"]) == 4 and first.build([p])["bets"] == out["bets"]


def test_a_first_basket_price_counts_as_a_book_being_up_and_early_ones_are_not_bet():
    p = run.merge(None, with_baskets(basket("7")))
    assert run.posted(p, yes(NOW, {"5": 900})) and not run.posted(p, yes(NOW, {}))
    early = run.merge(None, with_baskets(basket("7"), at=NOW))
    run.watch(early, yes(NOW - 60, {"7": 900}), NOW + 60)
    assert early["first"][0]["bet"] is None and early["first"][0]["books"]["fd"]["early"]
    assert run.posted(early, None)


def test_a_rework_replaces_the_first_basket_too_and_undo_brings_it_back():
    p = run.merge(None, with_baskets(basket("7", .12)))
    fresh = {**with_baskets(basket("7", .15), basket("8", .1), at=NOW), "why": WHY}
    assert run.rework(p, fresh) and [r["over"] for r in p["first"]] == [.15, .1] and p["versions"][0]["first"][0]["over"] == .12
    assert run.watch(p, yes(NOW - 60, {"5": 900}), NOW + 60) and [r["over"] for r in p["first"]] == [.12] and p["reworked"][0]["undone"]


def test_prices_from_another_source_join_the_same_rows(tmp_path):
    League.pages, League.final = [with_baskets(basket("7"))], {}
    module = type("More", (), {"make": League.make, "results": League.results, "first_prices": staticmethod(lambda pages: {p["game"]: {"draftkings": {"7": 850}} for p in pages})})
    assert run.once("nba", module, tmp_path / "prices", tmp_path / "out", NOW, root=tmp_path) == 1
    saved = json.loads((tmp_path / "out/nba/games/G.json").read_text())
    assert saved["first"][0]["books"]["draftkings"]["open"][4] == 850 and saved["first"][0]["bet"][0] == "draftkings"
    assert run.once("nba", module, tmp_path / "prices", tmp_path / "out", NOW + 600, root=tmp_path) == 0
    assert json.loads((tmp_path / "out/nba/record.json").read_text())["first_basket"] is None


def test_the_nba_says_who_made_the_first_basket_and_waits_for_the_plays(monkeypatch):
    from openers import nba
    p = {**run.merge(None, with_baskets(basket("7"), kickoff=datetime.now(timezone.utc).timestamp() - 3 * 3600)), "espn": "1"}
    monkeypatch.setattr(nba, "finished", lambda e: ((100, 90), {7: {"PTS": 12}}))
    monkeypatch.setattr(nba, "opening", lambda e: (7, {7, 8}))
    got = nba.results([p])
    assert got["G", "7", "FIRST_BASKET"] == 1 and got["G", "8", "FIRST_BASKET"] == 0 and got["G", "", "FIRST_BASKET"] == 1 and got["G", "7", "PTS"] == 12
    monkeypatch.setattr(nba, "opening", lambda e: (None, set()))
    assert nba.results([p]) == {}
    monkeypatch.setattr(nba, "opening", lambda e: {}["plays"])          # an odd feed waits too, and other games go on
    other = {**p, "game": "H", "first": []}
    assert nba.results([p, other])["H", "", "TOTAL"] == 190 and not any(k[0] == "G" for k in nba.results([p, other]))
    p["kickoff"] = iso(datetime.now(timezone.utc).timestamp() - 20 * 3600)
    assert nba.results([p])["G", "", "TOTAL"] == 190 and ("G", "", "FIRST_BASKET") not in nba.results([p])
