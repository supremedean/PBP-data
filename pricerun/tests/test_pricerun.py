import csv
import json
import subprocess
from datetime import datetime, timezone

import pytest

from oddsdb.probability import no_vig
from oddsdb.probability import expected_value
from pricerun import combine as c, grade, run

RECY = c.SHAPES["nfl"]["RECY"]
NOW = datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc).timestamp()


def books(line=50.5, over=-110, under=-110, n=4):
    return [[f"b{i}", line, over, under] for i in range(n)]


@pytest.mark.parametrize("league,stat", [(x, s) for x in run.LEAGUES for s in c.SHAPES[x]])
def test_shape_has_the_right_mean_and_solves_back(league, stat):
    shape = c.SHAPES[league][stat]
    for mean in (0.6, 7.0, 60.0):
        p = c.chances(mean, shape)
        assert p.sum() == pytest.approx(1, abs=1e-6)
        assert (p * range(len(p))).sum() == pytest.approx(mean, rel=1e-4)
    over = c.split(6.0, shape, 5.5)[0]
    assert c.solve(5.5, over, shape) == pytest.approx(6.0, rel=1e-4)


def test_push_only_on_whole_numbers():
    assert c.split(5.0, RECY, 4.5)[1] == 0
    over, push = c.split(5.0, RECY, 5)
    assert 0 < push < 1 and 0 < over < 1
    p = c.chances(5.0, RECY)
    assert push == pytest.approx(p[5]) and over == pytest.approx(p[6:].sum() / (1 - p[5]))


def test_books_in_agreement_give_their_own_chance_and_no_flag():
    p = c.prop(books(over=-130, under=100), RECY)
    assert (p["line"], p["books"], p["same"], p["apart"], p["flags"]) == (50.5, 4, 4, 0, [])
    assert p["over"] == pytest.approx(no_vig(-130, 100), abs=1e-4)


def test_wild_book_is_flagged_against_the_others_and_left_out_of_the_average():
    p = c.prop([*books(n=5), ["wild", 50.5, 130, -160]], RECY)
    assert p["over"] == pytest.approx(0.5)
    assert [f[:3] for f in p["flags"]] == [["wild", "over", 50.5]]
    assert p["flags"][0][3:] == [0.5, 0.15, False]


def test_a_wild_book_does_not_get_the_others_flagged():
    p = c.prop([*books(over=-137, under=111), ["wild", 50.5, 150, -190]], RECY)
    assert {f[0] for f in p["flags"]} == {"wild"}


def test_flag_needs_three_other_books():
    assert c.prop([*books(n=2), ["wild", 50.5, 130, -160]], RECY)["flags"] == []
    assert c.prop([*books(n=3), ["wild", 50.5, 130, -160]], RECY)["flags"]


def test_other_line_is_moved_and_marked():
    p = c.prop([*books(n=4), ["far", 40.5, -110, -110]], RECY)
    assert p["line"] == 50.5 and p["same"] == 4 and p["books"] == 5
    assert [(f[0], f[1], f[5]) for f in p["flags"]] == [("far", "over", True)]


def test_stat_without_a_shape_uses_only_books_at_the_line():
    p = c.prop([*books(7.5), ["x", 8.5, 100, -120]], None)
    assert p["books"] == 4 and p["mean"] is None and p["flags"] == []


def test_bad_or_one_sided_prices_are_ignored():
    assert c.prop([["a", 5.5, -110, None], ["b", None, -110, -110], ["c", 5.5, 0, -110]], RECY) is None


def test_scorer_says_when_the_cut_is_still_in():
    assert c.scorer([["a", None, 100, None], ["b", None, 100, None]]) == [0.5, 2, None]
    assert c.scorer([["a", None, -110, -110]])[2] == 0.5
    assert c.scorer([["a", None, None, None]]) is None


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def index(sim=NOW - 1800, kickoff=NOW + 7200):
    return {"game": "G", "espn": "1", "season": 2026, "week": 17, "kickoff": iso(kickoff), "as_of": iso(sim), "file": "g.json"}


def prices(at=NOW - 60, kickoff=NOW + 7200, rows=None):
    return {"v": 1, "at": iso(at), "kickoff": iso(kickoff), "books": {}, "game": {}, "players": {"p1": {"RECY": rows or books()}}}


def saved(at, sim, paired=True):
    return {"paired": {"sim_at": iso(sim), "at": iso(at)} if paired else None, "last": {"at": iso(at)}}


def test_which_run_is_kept():
    sim = NOW - 1800
    assert run.step(None, index(), prices(), NOW) == ["paired", "last"]
    assert run.step(None, index(sim=NOW - 30), prices(), NOW) == ["last"]                              # prices older than the simulator's run
    assert run.step(saved(NOW - 900, sim), index(), prices(), NOW) == ["last"]                         # already paired with this run
    assert run.step(saved(NOW - 900, sim - 99), index(), prices(), NOW) == ["paired", "last"]          # the simulator ran again
    assert run.step(saved(NOW - 60, sim), index(), prices(), NOW) == []                                # same prices
    far = NOW + 2 * 86400
    assert run.step(saved(NOW - 900, sim), index(kickoff=far), prices(kickoff=far), NOW) == []         # days off: not every look
    assert run.step(saved(NOW - 7 * 3600, sim), index(kickoff=far), prices(kickoff=far), NOW) == ["last"]


def test_nothing_after_kickoff_or_from_old_or_future_prices():
    assert run.step(None, index(kickoff=NOW), prices(), NOW) == []
    assert run.step(None, index(), prices(kickoff=NOW), NOW) == []
    assert run.step(None, index(), prices(at=NOW - 7200), NOW) == []
    assert run.step(None, index(), prices(at=NOW + 60), NOW) == []


def site(tmp_path, row, book):
    s, p = tmp_path / "site/data/sim", tmp_path / "prices/nfl"
    s.mkdir(parents=True)
    p.mkdir(parents=True)
    (s / "index.json").write_text(json.dumps({"games": [row]}))
    (s / "g.json").write_text(json.dumps({"players": [{"id": "p1", "name": "A Player"}]}))
    (p / "1.json").write_text(json.dumps(book))
    return tmp_path / "site", tmp_path / "prices", tmp_path / "out"


def test_saves_a_game_without_raw_prices_and_grades_it(tmp_path):
    where = site(tmp_path, index(), prices(rows=[*books(over=-137, under=111), ["wild", 50.5, 150, -190]]))
    [path] = run.once(*where, NOW, ["nfl"])
    assert path.relative_to(where[2]).as_posix() == "nfl/2026-wk17/G.json"
    page = json.loads(path.read_text())
    assert page["paired"] == page["last"] and page["last"]["rows"][0][:3] == ["p1", "A Player", "RECY"]
    assert not any(x in path.read_text() for x in ("-137", "111", "150", "-190"))
    assert run.once(*where, NOW, ["nfl"]) == []

    folder = tmp_path / "picks/nfl/results"
    folder.mkdir(parents=True)
    row = {"game": "G", "id": "prop|p1|RECY", "as_of": iso(NOW - 1800), "side": "under", "line": "50.5", "sim": "0.6", "win": "0.55", "lose": "0.45", "actual": "70", "result": "lost"}

    def results(**new):
        with (folder / "2026-wk17.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, list(row))
            w.writeheader()
            w.writerow({**row, **new})
    results()
    assert grade.update("nfl", tmp_path / "picks", where[2]) == 1
    graded = list(csv.DictReader((where[2] / "nfl/graded.csv").open()))[0]
    assert (graded["over"], graded["sim"], graded["pulled"]) == ("1", "0.4", "0.45")
    rec = json.loads((where[2] / "nfl/record.json").read_text())
    assert rec["all"]["brier"]["sim"] == 0.36 and rec["all"]["better_by"]["sim"][0] > 0 and rec["flags"]["same_line"]["won"] == 1
    # The simulator ran again and no newer prices came: these count for half an hour.
    again = grade.match(page, {("G", row["id"]): {**row, "as_of": iso(NOW)}})[0]
    assert [r[-1] for r in again] == [-1.0]
    assert not grade.match(page, {("G", row["id"]): {**row, "as_of": iso(NOW + 1800)}})[0]
    assert not grade.match(page, {("G", row["id"]): {**row, "actual": "", "result": "void"}})[0]
    late = {**page, "paired": {**page["paired"], "at": iso(NOW + 3600)}}
    assert grade.match(page, {("G", row["id"]): row})[0] and not grade.match(late, {("G", row["id"]): row})[0]
    assert not grade.match(page, {("G", row["id"]): {**row, "line": "70"}})[0]               # a push


def test_nba_game_gets_its_week_and_keeps_yes_only_markets(tmp_path):
    row = {k: v for k, v in index().items() if k != "week"}
    where = site(tmp_path, row, prices())
    for a, b in (("site/data/sim", "site/data/sim-nba"), ("prices/nfl", "prices/nba")):
        (tmp_path / a).rename(tmp_path / b)
    book = prices()
    book["players"] = {"p1": {"PTS": books(20.5), "DOUBLE_DOUBLE": [["a", None, 200, None], ["b", None, 200, -300]]}}
    (tmp_path / "prices/nba/1.json").write_text(json.dumps(book))
    [path] = run.once(*where, NOW, ["nba"])
    assert path.relative_to(where[2]).as_posix() == "nba/2026-wk10/G.json"          # the week its saved picks have
    page = json.loads(path.read_text())
    assert page["week"] == 10 and [r[2] for r in page["last"]["rows"]] == ["PTS"]
    [yes] = page["last"]["yes"]
    assert yes[:4] == ["p1", "A Player", pytest.approx(1 / 3, abs=1e-4), 2] and yes[4] < 1 / 3 and yes[5] == "DOUBLE_DOUBLE"


def test_one_bad_file_does_not_stop_the_rest(tmp_path):
    where = site(tmp_path, index(), {"at": "junk"})
    assert run.once(*where, NOW, ["nfl"]) == []


def git(at, *args):
    return subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_branch_keeps_its_past(tmp_path):
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "far")], check=True)
    subprocess.run(["git", "clone", "-q", str(tmp_path / "far"), str(tmp_path / "here")], check=True, capture_output=True)
    here, out = tmp_path / "here", tmp_path / "out"
    git(here, "config", "user.name", "t")
    git(here, "config", "user.email", "t@example.com")
    (out / "nfl").mkdir(parents=True)
    for text in ("one", "two", "two"):
        (out / "nfl/a.json").write_text(text)
        run.push(here, out, "price-run", text)
    assert git(tmp_path / "far", "log", "--format=%s", "price-run").split() == ["two", "one"]
    assert git(tmp_path / "far", "show", "price-run:nfl/a.json") == "two"


def looks(tmp_path, monkeypatch, minutes=12, **broken):
    """Runs the job with a made-up clock. Returns (exit code, pushes, times each league was graded)."""
    now, pushes, graded = [10.0 ** 9], [], []

    def push(*args):
        pushes.append(args)
        if broken.get("push", lambda n: False)(len(pushes)):
            raise subprocess.CalledProcessError(1, "git")

    def update(league, *args):
        graded.append(league)
        if broken.get("grade", lambda x, n: False)(league, len(graded)):
            raise KeyError("line")
        return 1
    monkeypatch.setattr(run, "refresh", lambda *a: None)
    monkeypatch.setattr(run, "_git", lambda *a, **k: "")
    monkeypatch.setattr(run, "once", lambda site, prices, out, now: run.write(out / "nba/G.json", {}) or ["G"])
    monkeypatch.setattr(run, "coming", lambda *a: [1] if broken.get("coming", True) else [])
    monkeypatch.setattr(run, "push", push)
    monkeypatch.setattr(run.grade, "update", update)
    monkeypatch.setattr(run.time, "time", lambda: now[0])
    monkeypatch.setattr(run.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    return run.main(["--out", str(tmp_path / "o"), "--branch", "price-run", "--minutes", str(minutes)]), len(pushes), graded


def test_grading_that_fails_stops_no_push_and_turns_the_run_red(tmp_path, monkeypatch):
    code, pushes, graded = looks(tmp_path, monkeypatch, grade=lambda league, n: league == "nfl")
    assert (code, pushes, graded.count("nba"), graded.count("nfl")) == (1, 3, 1, 3)


def test_trouble_that_passes_leaves_the_run_green(tmp_path, monkeypatch):
    code, pushes, graded = looks(tmp_path, monkeypatch, grade=lambda league, n: n == 1, push=lambda n: n == 1)
    assert (code, pushes, len(graded)) == (0, 3, 3)


def test_a_failed_push_is_tried_again_even_with_no_games_coming(tmp_path, monkeypatch):
    assert looks(tmp_path, monkeypatch, coming=False, push=lambda n: n == 1)[:2] == (0, 2)
    assert looks(tmp_path, monkeypatch, coming=False, push=lambda n: True)[:2] == (1, 3)
    assert looks(tmp_path, monkeypatch, coming=False)[:2] == (0, 1)


def test_the_log_keeps_each_prop_side_once_at_its_first_and_best():
    row = lambda flags: ["00-1", "Made Up", "RECY", 50.5, 0.5, 50.0, 6, 6, 0.1, flags]
    first = run.log([], [row([["fanduel", "over", 50.5, 0.55, 0.08, False], ["betmgm", "over", 50.5, 0.55, 0.04, False]])], "2026-12-27T12:00:00Z")
    assert first == [["00-1", "Made Up", "RECY", "fanduel", "over", 50.5, 0.55, 0.08, False, "2026-12-27T12:00:00Z"]]
    later = run.log(first, [row([["betmgm", "over", 50.5, 0.6, 0.2, False], ["pinnacle", "under", 50.5, 0.5, 0.05, False]])], "2026-12-27T13:00:00Z")
    assert later[0] == first[0] and [f[3:5] for f in later[1:]] == [["pinnacle", "under"]]


def test_logged_flags_are_graded_at_the_close_without_keeping_a_price():
    paid = 100 / 110                                    # -110
    gain = round(expected_value(-110, 0.56, 0), 4)
    assert abs(grade.odds_paid(0.56, gain, 0) - paid) < 2e-4
    flag = ["00-1", "Made Up", "RECY", "fanduel", "over", 50.5, 0.56, gain, False, "2026-12-27T12:00:00Z"]
    close = ["00-1", "Made Up", "RECY", 50.5, 0.6, 55.0, 6, 6, 0.1, []]
    page = {"league": "nfl", "game": "g", "season": 2026, "week": 16, "kickoff": "2026-12-27T18:00:00Z", "flagged": [flag],
            "last": {"at": "2026-12-27T17:30:00Z", "rows": [close]}}
    found = {("g", "prop|00-1|RECY"): {"result": "won", "actual": "61"}}
    got = dict(zip(grade.BETS, grade.bets(page, found)[0]))
    assert got["close"] == 0.6 and abs(got["value"] - expected_value(-110, 0.6, 0)) < 1e-3 and got["won"] == 1 and abs(got["profit"] - paid) < 1e-3
    early = dict(zip(grade.BETS, grade.bets(page | {"last": {"at": "2026-12-27T12:05:00Z", "rows": [close]}}, found)[0]))
    assert early["close"] is None and early["value"] is None
    total = grade.flagged(grade.bets(page, found))
    assert total["main"]["bets"] == 1 and total["main"]["verdict"] == "too early" and total["moved"]["bets"] == 0


def test_a_group_passes_only_clear_of_zero_after_enough_bets():
    rows = lambda value: [[2026, 16, f"g{i % 60}", "p", "n", "RECY", "fanduel", "over", 50.5, 0.55, 0.05, 0, "t", 0.55, value + (i % 3 - 1) / 100, 60.0, 1, 0.9] for i in range(360)]
    assert grade.judged(rows(0.03))["verdict"] == "passes" and grade.judged(rows(-0.03))["verdict"] == "fails" and grade.judged(rows(0.03)[:200])["verdict"] == "too early"


def test_a_push_is_taken_out_once():
    rows = [*[[f"b{i}", 50, -110, -110] for i in range(4)], ["wild", 50, 120, -150]]
    [flag] = c.Board(rows, RECY).flags()
    book, side, line, chance, gain, moved = flag
    push = grade.push_chance(line, chance, RECY)
    assert book == "wild" and push > 0 and abs(gain - (chance * 1.2 - (1 - chance)) * (1 - push)) < 2e-4
    assert abs(grade.odds_paid(chance, gain, push) - 1.2) < 1e-3
