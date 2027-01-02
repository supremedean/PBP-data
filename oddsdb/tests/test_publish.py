"""The website's price files: what goes in, who is matched, and how they are pushed."""
import dataclasses
import json
from datetime import datetime, timezone
import subprocess
from pathlib import Path

import pytest

from oddsdb import publish
from oddsdb.adapters.common import Error, Meta
from oddsdb.quote import Look, Quote
from sim.timeutil import utc

NOW = utc("2026-12-26T21:00:00Z").timestamp()
ROW = {"espn": "1", "game": "g", "file": "g.json", "kickoff": "2026-12-27T18:00:00Z", "home": {"name": "Las Vegas Raiders"}, "away": {"name": "Tennessee Titans"}}
GAME = {"players": [{"id": "00-1", "name": "Cam Ward", "team": "away", "stats": {"PASSY": {}, "TD": {}}},
                    {"id": "00-2", "name": "Dont'e Thornton Jr.", "team": "home", "stats": {"RECY": {}}}]}
Q = lambda market, side, price, line=None, player="Cameron Ward", book="fanduel": Quote(book, market, side, price, line, player=player)


def look(*quotes, league="nfl", **more):
    return Look(**{"source": "propline", "league": league, "ref": "r", "home": "Las Vegas Raiders", "away": "Tennessee Titans", "start_at": int(NOW + 21 * 3600),
                   "seen_at": int(NOW), "asked": [], "books": [], "quotes": list(quotes), **more})


class Source:
    name = "propline"

    def __init__(self, looks, left=900, fail=()):
        self.looks, self.left, self.fail, self.asked = looks, left, fail, []

    def odds(self, league, markets, books, links=False, main=False):
        assert links and main
        self.asked.append((league, markets, books))
        if league in self.fail:
            raise Error("refused with 500", 500, True, Meta(left=self.left))
        return [x for x in self.looks if x.league == league], Meta(left=self.left)


@pytest.fixture
def root(tmp_path):
    for folder, rows in (("sim", [ROW]), ("sim-nba", [])):
        d = tmp_path / "site" / "data" / folder
        d.mkdir(parents=True)
        (d / "index.json").write_text(json.dumps({"games": rows}))
        (d / "g.json").write_text(json.dumps(GAME))
    return tmp_path / "site"


def test_yes_only_markets_get_no_agreement():
    three = look(*(Q("player_anytime_td", "yes", p, book=b) for b, p in (("fanduel", 160), ("draftkings", 300), ("betmgm", 200))))
    assert "agree" not in publish.game_file(three, ROW, GAME)


def test_whether_the_books_agree():
    row = lambda book, line, over=-110, under=-110: [book, line, over, under]
    three = [row("a", 24.5), row("b", 24.5), row("c", 24.5)]
    assert publish.agreement(three[:2]) is None
    assert publish.agreement(three + [row("d", 25.5)]) == ["agree", 24.5, 3, 4, None]        # within 5% of the line
    assert publish.agreement(three + [row("d", 27.5)]) == ["one", 24.5, 3, 4, "d"]
    assert publish.agreement(three + [row("d", 24.5, -150, 120)]) == ["one", 24.5, 4, 4, "d"]  # same line, another price
    assert publish.agreement(three + [row("d", 27.5), row("e", 21.5)]) == ["split", 24.5, 3, 5, None]
    assert publish.agreement([row("a", 4.5), row("b", 5.5), row("c", 6.5)]) == ["split", 5.5, 1, 3, None]


def test_rows_hold_book_line_over_and_under():
    page = publish.game_file(look(Q("player_pass_yds", "over", -115, 220.5), Q("player_pass_yds", "under", -105, 220.5), Q("player_1st_td", "yes", 900)), ROW, GAME)
    assert page["players"] == {"00-1": {"PASSY": [["fanduel", 220.5, -115, -105]], "FIRST_TD": [["fanduel", None, 900, None]]}}
    assert page["books"] == {"fanduel": "FanDuel"} and page["at"] == "2026-12-26T21:00:00Z" and page["kickoff"] == ROW["kickoff"]


def test_extra_books_and_pick_apps_are_kept_apart():
    both = lambda book, o, u, line=220.5: [Q("player_pass_yds", "over", o, line, book=book), Q("player_pass_yds", "under", u, line, book=book)]
    page = publish.game_file(look(*both("fanduel", -115, -105), *both("novig", 100, 102), *both("underdog", -122, -105, 219.5), *both("sleeper", 100, 100, 218.5),
                                  *both("prizepicks", 100, 100), *both("kalshi", -110, -110)), ROW, GAME)
    assert page["books"] == {"fanduel": "FanDuel"} and page["players"] == {"00-1": {"PASSY": [["fanduel", 220.5, -115, -105]]}}
    assert page["more"]["books"] == {"novig": "Novig", "underdog": "Underdog", "sleeper": "Sleeper"} and page["more"]["pick_apps"] == ["underdog", "sleeper"]
    assert page["more"]["players"] == {"00-1": {"PASSY": [["novig", 220.5, 100, 102], ["underdog", 219.5, -122, -105], ["sleeper", 218.5, None, None]]}}
    assert "more" not in publish.game_file(look(*both("fanduel", -115, -105)), ROW, GAME)


def test_the_extra_books_are_asked_for_in_the_same_request(root, tmp_path):
    source = Source([])
    publish.read(root, tmp_path / "out", source, NOW)
    (_, _, books), = source.asked
    assert {"draftkings", "novig", "underdog"} <= set(books) and not {"prizepicks", "kalshi", "caesars", "bet365", "circa"} & set(books)


def test_links_go_with_the_line_each_row_shows():
    q = lambda side, price, slip, book="fanduel": dataclasses.replace(Q("player_pass_yds", side, price, 220.5, book=book), slip=slip)
    seen = look(q("over", -115, "https://o"), q("under", -105, "https://u"), links={"fanduel": "https://sportsbook.fanduel.com/g", "betmgm": "https://sports.nj.betmgm.com/g"})
    page = publish.game_file(seen, ROW, GAME)
    assert page["slips"] == {"game": {}, "players": {"00-1": {"PASSY": {"fanduel": ["https://o", "https://u"]}}}}
    assert page["links"] == {"fanduel": "https://sportsbook.fanduel.com/g"}          # only books with a price here


def test_alternates_periods_and_stats_the_page_lacks_stay_out():
    page = publish.game_file(look(Q("player_pass_yds_alternate", "over", 300, 280.5), Q("player_pass_yds_h1", "over", -110, 110.5), Q("player_rush_yds", "over", -110, 20.5),
                                  Q("player_pass_yds", "over", None, 220.5)), ROW, GAME)
    assert page["players"] == {} and page["books"] == {}


def test_game_lines_are_kept_from_the_home_side():
    g = lambda market, side, price, line=None: Q(market, side, price, line, player=None)
    page = publish.game_file(look(g("spreads", "away", -105, 3.5), g("spreads", "home", -115, -3.5), g("spreads", "home", 150, -7.5), g("totals", "over", -108, 44.5),
                                  g("totals", "under", -112, 44.5), g("h2h", "home", -180), g("h2h", "away", 155), g("alternate_spreads", "home", 200, -9.5)), ROW, GAME)
    assert page["game"] == {"SPREAD": [["fanduel", -3.5, -115, -105]], "TOTAL": [["fanduel", 44.5, -108, -112]], "ML": [["fanduel", None, -180, 155]]}
    assert page["players"] == {} and page["books"] == {"fanduel": "FanDuel"}
    even = publish.game_file(look(g("spreads", "away", -110, 0), g("spreads", "home", -110, 0)), ROW, GAME)
    assert even["game"]["SPREAD"] == [["fanduel", 0, -110, -110]]


def test_first_quarter_lines_stay_apart_from_the_full_game():
    quotes = [Q(market, side, price, line) for market, line in (("player_pass_yds", 220.5), ("player_pass_yds_q1", 55.5)) for side, price in (("over", -110), ("under", -112))]
    page = publish.game_file(look(*quotes), ROW, GAME)
    assert page["players"]["00-1"]["PASSY"] == [["fanduel", 220.5, -110, -112]] and page["q1"] == {"00-1": {"PASSY": [["fanduel", 55.5, -110, -112]]}}
    assert "q1" not in publish.game_file(look(*quotes[:2]), ROW, GAME)


def test_two_main_lines_keep_the_balanced_one():
    page = publish.game_file(look(*(Q("player_pass_yds", s, p, l) for l, o, u in ((200.5, -250, 190), (220.5, -112, -108), (240.5, 180, None)) for s, p in (("over", o), ("under", u)))), ROW, GAME)
    assert page["players"]["00-1"]["PASSY"] == [["fanduel", 220.5, -112, -108]]


def test_names_match_only_when_one_player_fits():
    people = publish.People([{"id": 1, "name": "Cam Ward"}, {"id": 2, "name": "Dont'e Thornton Jr."}, {"id": 3, "name": "Josh Allen"}, {"id": 4, "name": "Joshua Allen"}, {"id": 5, "name": "D.J. Moore"}])
    assert [people.find(n) for n in ("Cameron Ward", "Dont'e Thornton", "Josh Allen", "Carl Ward", "DJ Moore", "David Moore", "Ward", None and "" or "")] == [1, 2, 3, None, 5, None, None, None]
    assert publish.People([{"id": 1, "name": "Cam Ward"}, {"id": 2, "name": "Cameron Ward II"}, {"id": 3, "name": "Camden Ward"}]).find("Camer Ward") is None


def test_read_writes_only_leagues_with_games(root, tmp_path):
    source = Source([look(Q("player_pass_yds", "over", -110, 220.5))])
    assert publish.read(root, tmp_path / "out", source, NOW) == (1, 900, None)
    assert [a[0] for a in source.asked] == ["nfl"]
    assert not [m for m in source.asked[0][1] if "alternate" in m or m.startswith("team_totals")] and {"h2h", "spreads", "totals"} <= set(source.asked[0][1])
    assert json.loads((tmp_path / "out/nfl/1.json").read_text())["players"]["00-1"]


def test_nfl_games_further_ahead_get_their_game_lines(root, tmp_path):
    team = lambda q, home, away: q._replace(home=home, away=away) if hasattr(q, "_replace") else dataclasses.replace(q, home=home, away=away)
    side = lambda name: {"abbr": name[:3], "name": name}
    game = lambda i, home, away, **k: {"id": i, "startUtc": "2027-01-09T05:00Z", "statusName": "STATUS_SCHEDULED", "home": side(home), "away": side(away), **k}
    weeks = {"nflWeeks": {"18": [game("8", "Buffalo Bills", "New York Jets", statusText="TBD"), game("9", "Denver Broncos", "Las Vegas Raiders", statusText="1/9")]}}
    (root / "data/schedule.js").write_text(f"x.push({json.dumps(weeks)})")
    total = look(Q("totals", "over", -110, 44.5, player=None), Q("totals", "under", -110, 44.5, player=None))
    source = Source([team(total, "Buffalo Bills", "New York Jets"), team(total, "Denver Broncos", "Las Vegas Raiders")])
    assert publish.read(root, tmp_path / "out", source, NOW)[0] == 1 and len(source.asked) == 1
    page = json.loads((tmp_path / "out/nfl/8.json").read_text())             # without a time the teams are enough
    assert page["game"]["TOTAL"] == [["fanduel", 44.5, -110, -110]] and page["players"] == {}
    assert not (tmp_path / "out/nfl/9.json").exists()                         # with one, a game days away is another game


def test_a_failed_or_live_read_leaves_the_old_file(root, tmp_path):
    out = tmp_path / "out"
    publish.read(root, out, Source([look(Q("player_pass_yds", "over", -110, 220.5))]), NOW)
    before = (out / "nfl/1.json").read_text()
    assert publish.read(root, out, Source([], fail=("nfl",)), NOW) == (0, 900, "nfl: refused with 500")
    assert publish.read(root, out, Source([look(Q("player_pass_yds", "over", 500, 1.5), live=True)]), NOW)[0] == 0
    assert (out / "nfl/1.json").read_text() == before
    publish.tidy(out, NOW)
    assert (out / "nfl/1.json").exists()
    publish.tidy(out, utc(ROW["kickoff"]).timestamp())
    assert not (out / "nfl/1.json").exists()


def test_the_loop_waits_by_kickoff_and_stops_for_the_collector(root, tmp_path, monkeypatch):
    clock, naps = [NOW], []
    sleep = lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s))
    run = lambda source, minutes: publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", str(minutes)], lambda: clock[0], sleep, source)
    assert run(Source([]), 70) == 0 and naps == [1800, 1800]
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 3600
    priced = look(Q("player_pass_yds", "over", -110, 220.5), start_at=int(utc(ROW["kickoff"]).timestamp()))
    assert run(Source([priced]), 12) == 0 and naps == [300, 300]
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 4 * 3600
    assert run(Source([priced]), 40) == 0 and naps == [900, 900]
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 3600
    share = 1 - clock[0] % publish.DAY / publish.DAY       # too few left for the hours still to come in the day
    assert run(Source([priced], left=int(publish.SPARE + publish.EVEN * share) - 1), 20) == 0 and naps[0] == 900
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 3600
    assert run(Source([priced], left=publish.TIGHT), 40) == 0 and naps == [1800]       # few left, so less often
    naps.clear()
    assert run(Source([priced], left=publish.SPARE), 40) == 0 and naps == [1800]       # the last few go on at the same pace
    naps.clear()
    clock[0] = utc("2026-12-26T23:50:00Z").timestamp()
    assert run(Source([priced], left=publish.TIGHT), 20) == 0 and naps == [660]        # reads again as the count starts over
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 3600
    assert run(Source([], left=publish.STOP), 300) == 0 and naps == []
    assert json.loads((tmp_path / "out/usage.json").read_text())["left"] == publish.STOP
    again = Source([priced])
    assert run(again, 0) == 0 and again.asked == []                                   # the next start leaves the rest alone
    day = clock[0] // 86400 * 86400
    assert publish.spent(tmp_path / "out", day + 86399) and not publish.spent(tmp_path / "out", day + 86400)


def test_a_paid_plan_reads_every_minute_near_games(root, tmp_path):
    clock, naps = [NOW], []
    sleep = lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s))
    run = lambda source, minutes: publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", str(minutes)], lambda: clock[0], sleep, source)
    priced = look(Q("player_pass_yds", "over", -110, 220.5), start_at=int(utc(ROW["kickoff"]).timestamp()))
    for hours, pace, minutes in ((1, 60, 2), (4, 300, 10), (8, 900, 30)):
        naps.clear()
        (tmp_path / "out/nfl/1.json").unlink(missing_ok=True)
        clock[0] = utc(ROW["kickoff"]).timestamp() - hours * 3600
        assert run(Source([priced], left=publish.BIG + 1), minutes) == 0 and naps == [pace, pace]
    naps.clear()
    clock[0] = utc(ROW["kickoff"]).timestamp() - 3600
    assert run(Source([priced], left=publish.BIG), 10) == 0 and naps == [300, 300]


def test_a_paid_plan_reads_often_while_books_open_player_lines(root, tmp_path):
    clock, naps = [utc(ROW["kickoff"]).timestamp() - 20 * 3600], []
    sleep = lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s))
    run = lambda source, minutes: publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", str(minutes)], lambda: clock[0], sleep, source)
    start = int(utc(ROW["kickoff"]).timestamp())
    lines = look(Q("totals", "over", -110, 44.5, player=None), Q("totals", "under", -110, 44.5, player=None), start_at=start)
    props = look(Q("player_pass_yds", "over", -110, 220.5), start_at=start)
    assert run(Source([lines], left=publish.BIG + 1), 4) == 0 and naps == [120, 120]           # no player lines yet
    naps.clear()
    assert run(Source([lines], left=publish.BIG), 30) == 0 and naps == [1800]                  # a small plan doesn't
    source = Source([lines], left=publish.BIG + 1)
    opens = lambda s: (sleep(s), source.looks.__setitem__(0, props))
    naps.clear()
    publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", "150"], lambda: clock[0], opens, source)
    assert set(naps[:61]) == {120} and naps[61] == 900                                        # for two hours after the first ones
    naps.clear()
    assert run(Source([props], left=publish.BIG + 1), 30) == 0 and naps == [900, 900]          # there when the run starts: not new


def test_a_run_that_reads_nothing_ends_red(root, tmp_path, capsys):
    clock, naps = [NOW], []
    sleep = lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s))
    run = lambda source, minutes: publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", str(minutes)], lambda: clock[0], sleep, source)
    assert run(Source([], fail=("nfl",)), 0) == 1 and "nfl: refused with 500" in capsys.readouterr().out
    assert run(Source([], fail=("nfl",)), 300) == 1 and sum(naps) == publish.PATIENCE    # it tries for an hour first
    clock[0] = utc(ROW["kickoff"]).timestamp() - 5 * 3600
    assert run(Source([]), 0) == 1 and "about to start" in capsys.readouterr().out       # answers we can't use are a fault too


def test_a_short_outage_doesnt_end_the_run(root, tmp_path):
    clock, source = [NOW], Source([look(Q("player_pass_yds", "over", -110, 220.5))])
    states = iter([(), ("nfl",), (), ("nfl",), ("nfl",)])
    source.fail = next(states)
    sleep = lambda s: (clock.__setitem__(0, clock[0] + s), setattr(source, "fail", next(states)))
    assert publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--minutes", "130"], lambda: clock[0], sleep, source) == 0
    assert len(source.asked) == 5


def test_a_git_hiccup_doesnt_end_the_run(root, tmp_path, monkeypatch, capsys):
    clock, calls, down = [NOW], [], set()

    def git(root, *args, **more):
        step = next(x for x in args if not x.startswith("--"))
        calls.append(step)
        if step in down or "once" in down and step == "fetch":
            down.discard("once")
            raise subprocess.CalledProcessError(128, args, stderr="fatal: unable to access\n")
        return ""
    monkeypatch.setattr(publish, "_git", git)
    sleep = lambda s: clock.__setitem__(0, clock[0] + s)
    source = Source([look(Q("player_pass_yds", "over", -110, 220.5))])
    run = lambda minutes: publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--branch", "prices", "--minutes", str(minutes)], lambda: clock[0], sleep, source)
    down.add("fetch")                                   # the games list can't be renewed: the prices still go out
    assert run(70) == 0 and calls.count("push") == 3 and "checkout" not in calls and "GitHub refused renew: fatal: unable to access" in capsys.readouterr().out
    down.clear()
    calls.clear()
    monkeypatch.setattr(publish, "fetch", lambda *a: None)
    down.add("once")                                    # the second try works
    assert run(40) == 0 and calls.count("fetch") == 2 and calls.count("checkout") == 1 and "refused" not in capsys.readouterr().out
    down.add("push")                                    # prices that never reach the site end the run red after an hour
    assert run(300) == 1 and "GitHub refused push" in capsys.readouterr().out


def test_without_a_key_nothing_happens(root, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PROPLINE_API_KEY", raising=False)
    assert publish.main(["--root", str(root), "--out", str(tmp_path / "out")]) == 1
    assert "no PROPLINE_API_KEY" in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_the_branch_is_one_commit_and_the_checkout_is_untouched(tmp_path):
    git = lambda where, *a: subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
    far, here, out = tmp_path / "far.git", tmp_path / "here", tmp_path / "out"
    subprocess.run(["git", "init", "-q", "--bare", str(far)], check=True)
    subprocess.run(["git", "init", "-q", str(here)], check=True)
    git(here, "config", "user.name", "t"), git(here, "config", "user.email", "t@t"), git(here, "remote", "add", "origin", str(far))
    (here / "a").write_text("a")
    git(here, "add", "a"), git(here, "commit", "-qm", "a")
    for text in ("one", "two"):
        out.mkdir(exist_ok=True)
        (out / "nfl").mkdir(exist_ok=True)
        (out / "nfl/1.json").write_text(text)
        (out / "nfl/old.json").unlink(missing_ok=True)
        publish.push(here, out, "prices")
        (out / "nfl/old.json").write_text("x")
    assert git(far, "rev-list", "--count", "prices") == "1" and git(far, "show", "prices:nfl/1.json") == "two"
    assert git(far, "ls-tree", "-r", "--name-only", "prices") == "nfl/1.json" and git(here, "status", "--porcelain") == ""
    again = tmp_path / "again"
    again.mkdir()
    publish.fetch(here, again, "prices")
    assert (Path(again) / "nfl/1.json").read_text() == "two"
    empty = tmp_path / "empty"
    empty.mkdir()
    publish.fetch(here, empty, "none")                  # no such branch yet
    assert not list(empty.iterdir())
    git(here, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    with pytest.raises(subprocess.CalledProcessError):
        publish.fetch(here, empty, "prices")


def test_a_branch_that_cant_be_read_is_never_replaced(root, tmp_path, monkeypatch, capsys):
    def git(root, *args, **more):
        assert "push" not in args
        raise subprocess.CalledProcessError(128, args, stderr="fatal: unable to access\n")
    monkeypatch.setattr(publish, "_git", git)
    source = Source([look(Q("player_pass_yds", "over", -110, 220.5))])
    assert publish.main(["--root", str(root), "--out", str(tmp_path / "out"), "--branch", "prices"], lambda: NOW, lambda s: None, source) == 1
    assert source.asked == [] and "GitHub refused fetch: fatal: unable to access" in capsys.readouterr().out


def test_requests_beyond_our_own_show_the_collector_is_asking():
    now = utc("2026-12-27T14:45:00Z").timestamp()
    before = {"at": "2026-12-27T14:15:00Z", "left": 600, "others_at": "2026-12-27T11:00:00Z"}
    saw = lambda *a, **k: publish.others_at(*a, **k)["others_at"]
    assert saw(before, 598, 2, now) == "2026-12-27T11:00:00Z"
    assert saw(before, 590, 2, now) == "2026-12-27T14:45:00Z"
    assert saw(before, 598, 2, now, soon=False) == "2026-12-27T14:45:00Z"
    assert saw(None, 590, 2, now) == "2026-12-27T14:45:00Z"
    yesterday = {**before, "at": "2026-12-26T23:45:00Z"}
    assert saw(yesterday, 998, 2, now) == "2026-12-27T11:00:00Z"                  # only ours since the count came back
    assert saw(yesterday, 900, 2, now) == "2026-12-27T14:45:00Z"
    assert saw({**yesterday, "left": 60}, 998, 2, now) == "2026-12-27T14:45:00Z"   # it was waiting for the new day


def test_a_parlay_price_or_two_is_not_the_collector_but_steady_asking_is():
    start = utc("2026-12-27T14:00:00Z").timestamp()
    usage, left = {"at": "2026-12-27T14:00:00Z", "left": 900, "others_at": "2026-12-27T11:00:00Z"}, 900

    def read(minutes, extra):
        nonlocal usage, left
        now, left = start + minutes * 60, left - 2 - extra
        usage = {"at": publish.iso(datetime.fromtimestamp(int(now), timezone.utc)), "left": left, **publish.others_at(usage, left, 2, now)}
        return usage["others_at"]

    assert read(5, 3) == read(70, 3) == read(131, 3) == "2026-12-27T11:00:00Z"     # one price at a time: an hour starts the count again
    assert read(140, 2) == "2026-12-27T16:20:00Z"


def test_the_collector_at_its_quietest_is_still_seen():
    start = utc("2026-12-27T08:00:00Z").timestamp()
    usage = {"at": "2026-12-27T08:00:00Z", "left": 900, "others_at": "2026-12-27T08:00:00Z"}
    for i in range(1, 25):          # one request every ten minutes for four hours, read by the updater every ten
        now = start + i * 600
        seen = publish.others_at(usage, usage["left"] - 3, 2, now)
        usage = {"at": publish.iso(datetime.fromtimestamp(int(now), timezone.utc)), "left": usage["left"] - 3, **seen}
        assert now - utc(usage["others_at"]).timestamp() < 3600
