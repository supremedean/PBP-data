"""Missed and failed runs: what counts as one, when a run is started again, and when an email goes out."""
import json
import subprocess
from datetime import timedelta

import pytest

from sim import watch
from sim.plan import Game
from sim.timeutil import iso, utc

SUNDAY = utc("2026-12-27T18:00Z")   # 1 pm Eastern
minutes = lambda n: timedelta(minutes=n)
hours = lambda n: timedelta(hours=n)


def row(espn="1", kickoff=SUNDAY, done=SUNDAY - minutes(30), inactives=True):
    return {"espn": espn, "kickoff": iso(kickoff), "as_of": iso(done), "inactives": inactives, "away": {"abbr": "GB"}, "home": {"abbr": "CHI"}}


def index(*rows):
    return {"games": list(rows)}


def run(at, conclusion="success", event="schedule", status="completed", number=1):
    return {"id": number, "created_at": iso(at), "conclusion": conclusion, "event": event, "status": status, "html_url": f"https://github.com/x/{number}"}


# ---- what counts as late

def test_an_evening_run_that_never_came_is_late_after_an_hour():
    slot = utc("2026-12-26T01:30Z")   # 8:30 pm Eastern on Friday
    game = Game("1", SUNDAY, done=utc("2026-12-25T15:28Z"))
    assert not watch.nfl_late([game], index(row()), slot + minutes(59))
    [said] = watch.nfl_late([game], index(row()), slot + minutes(61)).values()
    assert "GB at CHI" in said and "Fri Dec 25, 8:30 PM Eastern" in said
    assert not watch.nfl_late([Game("1", SUNDAY, done=slot + minutes(70))], index(row()), slot + minutes(75))


def test_a_late_pregame_run_is_noticed_while_there_is_time_to_run_it():
    done = SUNDAY - hours(5)
    assert not watch.nfl_late([Game("1", SUNDAY, done, True)], index(), SUNDAY - minutes(80))
    assert watch.nfl_late([Game("1", SUNDAY, done, True)], index(), SUNDAY - minutes(75))


def test_one_missed_slot_is_one_entry_however_many_games_it_covers():
    at = utc("2026-12-26T03:00Z")
    found = watch.nfl_late([Game(str(i), SUNDAY, utc("2026-12-25T15:28Z")) for i in range(9)], index(), at)
    assert list(found) == ["nfl 2026-12-26T01:30:00Z"]


def test_a_game_that_started_without_its_pregame_run_is_listed_for_a_day_and_a_half():
    lost = index(row(done=SUNDAY - hours(5)))
    assert not watch.nfl_lost(lost, SUNDAY - minutes(1))
    assert "no pregame run" in watch.nfl_lost(lost, SUNDAY + minutes(5))["nfl lost 1"]
    assert not watch.nfl_lost(lost, SUNDAY + hours(37))
    assert not watch.nfl_lost(index(row()), SUNDAY + minutes(5))
    assert "inactive list" in watch.nfl_lost(index(row(inactives=False)), SUNDAY + minutes(5))["nfl inactives 1"]


def test_nba_games_need_a_run_in_their_last_three_hours():
    game = {"game_id": 1, "tip": SUNDAY, "spread": -3., "away": {"abbr": "NYK"}, "home": {"abbr": "SAS"}}
    old, new = index(row(done=SUNDAY - hours(9))), index(row(done=SUNDAY - hours(2.9)))
    assert not watch.nba_late([game], old, SUNDAY - hours(2.5)) and watch.nba_late([game], old, SUNDAY - hours(2))
    assert watch.nba_late([game], index(), SUNDAY - hours(2)) and not watch.nba_late([game], new, SUNDAY - hours(2))
    assert not watch.nba_late([{**game, "spread": None}], index(), SUNDAY - hours(2))   # without a line there is nothing to run
    assert watch.nba_late([], old, SUNDAY + hours(1)) and not watch.nba_late([], new, SUNDAY + hours(1))


def test_failed_and_stale_workflows():
    at = SUNDAY
    runs = {"sim-run.yml": [run(at - hours(1)), run(at - hours(2), "failure", number=7), run(at - hours(3), "failure", number=6), run(at - hours(30), "failure")]}
    found = watch.workflow_problems(runs, at)
    assert list(found) == ["failed sim-run.yml"] and "2 failed runs" in found["failed sim-run.yml"] and "x/7" in found["failed sim-run.yml"]
    assert not watch.workflow_problems({"sim-run.yml": [run(at - hours(1), "cancelled")]}, at)   # queued starts replace each other all day
    assert list(watch.workflow_problems({"update-pbp.yml": [run(at - hours(10))]}, at)) == ["old update-pbp.yml"]
    assert not watch.workflow_problems({"update-pbp.yml": [run(at, None, status="in_progress"), run(at - hours(10))]}, at)
    own = [run(at - hours(1)), run(at - hours(2), "failure"), run(at - hours(3), "failure")]
    assert not watch.workflow_problems({"watch-runs.yml": own}, at)   # lost runs of this check that it got over
    assert list(watch.workflow_problems({"watch-runs.yml": [*own, run(at - hours(4), "failure")]}, at)) == ["failed watch-runs.yml"]


# ---- starting runs

def test_a_due_run_is_started_once_and_not_while_another_waits():
    at = utc("2026-12-26T01:32Z")
    game, none = Game("1", SUNDAY, done=utc("2026-12-25T15:28Z")), {"sim-run.yml": [], "nba-run.yml": []}
    start = lambda *runs: watch.starts([game], [], index(), {**none, "sim-run.yml": list(runs)}, at)
    assert start() == ["sim-run.yml"] and start(run(at - minutes(5))) == ["sim-run.yml"]
    assert start(run(at - minutes(5), None, status="in_progress")) == [] and start(run(at, None, status="queued")) == []
    assert start(run(at - minutes(20), event="workflow_dispatch")) == [] and start(run(at - minutes(50), event="workflow_dispatch")) == ["sim-run.yml"]
    assert watch.starts([Game("1", SUNDAY, done=at)], [], index(), none, at + minutes(1)) == []


def test_starts_come_faster_close_to_a_game():
    at = SUNDAY - minutes(85)
    runs = {"sim-run.yml": [run(at - minutes(12), "failure", "workflow_dispatch")], "nba-run.yml": []}
    assert watch.starts([Game("1", SUNDAY, done=SUNDAY - hours(5))], [], index(), runs, at) == ["sim-run.yml"]


# ---- the issue

class GitHub:
    def __init__(self):
        self.issue, self.comments = None, []

    def __call__(self, path, method="GET", **body):
        if method == "GET":
            return [self.issue] if self.issue and self.issue["state"] == "open" else []
        if path == "issues":
            self.issue = {"number": 5, "state": "open", **body}
        elif path.endswith("/comments"):
            self.comments.append(body["body"])
        else:
            self.issue |= body


def test_one_issue_is_opened_kept_and_closed():
    hub, look = GitHub(), None
    look = lambda problems: watch.report(problems, SUNDAY, hub, "dean")
    assert look({}) == "no change" and hub.issue is None
    assert look({"a": "A is late."}) == "opened" and hub.issue["assignees"] == ["dean"] and hub.issue["labels"] == ["run-alert"]
    assert look({"a": "A is later."}) == "no change" and hub.comments == []
    assert look({"a": "A is late.", "b": "B failed."}) == "added" and "B failed." in hub.comments[0] and "A is late." not in hub.comments[0]
    assert look({"b": "B failed."}) == "shortened" and len(hub.comments) == 1 and "A is late." not in hub.issue["body"]
    assert look({}) == "closed" and hub.issue["state"] == "closed" and len(hub.comments) == 2
    assert look({"b": "B failed."}) == "opened"


@pytest.mark.parametrize("body", [None, "", "written by hand"])
def test_an_issue_someone_edited_does_not_break_the_check(body):
    assert watch.read_keys(body) == set()


# ---- grading that left something out, and the site itself

def saved_game(home, league, ids, graded, kickoff=SUNDAY):
    folder = home / league / "2026-wk16"
    folder.mkdir(parents=True)
    (folder / "g1.json").write_text(json.dumps({"game": "g1", "kickoff": iso(kickoff), "as_of": iso(kickoff - hours(1)), "saved": iso(kickoff - hours(1)), "how": "live",
                                                "away": "GB", "home": "CHI"}), encoding="utf-8")
    (home / league / "results").mkdir()
    (home / league / "results" / "r.csv").write_text("game,id\n" + "".join(f"g1,{i}\n" for i in graded), encoding="utf-8")


def test_a_game_graded_only_in_part_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(watch.saved_picks, "rows_of", lambda g: [{"id": "a"}, {"id": "b"}])
    saved_game(tmp_path, "nfl", ["a", "b"], graded=["a"])
    assert not watch.ungraded("nfl", SUNDAY + hours(20), tmp_path)   # the morning run may not have happened yet
    said = watch.ungraded("nfl", SUNDAY + hours(45), tmp_path)["ungraded g1"]
    assert "GB at CHI" in said and "1 of 2 saved picks" in said
    (tmp_path / "nfl" / "results" / "r.csv").write_text("game,id\ng1,a\ng1,b\n", encoding="utf-8")
    assert not watch.ungraded("nfl", SUNDAY + hours(45), tmp_path)


def test_a_site_that_does_not_load_is_named():
    def down(url):
        raise OSError("503")
    assert not watch.site_problems(lambda url: "<html></html>")
    assert "503" in watch.site_problems(down)["site"]
    assert "cut off" in watch.site_problems(lambda url: "<html>")["site"]


# ---- the free price services' limits

def test_a_price_service_running_low_is_named():
    at = utc("2026-12-27T20:00Z")
    seen = lambda left, when="2026-12-27T19:50Z": {"at": when, "left": left}
    assert not watch.quota_problems(at, seen(400), 400)
    assert not watch.quota_problems(at, None, None)
    assert "150 of 1000" in watch.quota_problems(at, seen(150), None)["quota propline 2026-12-27"]
    assert not watch.quota_problems(at, seen(60, "2026-12-26T23:50Z"), None)        # yesterday's count, since reset
    assert not watch.quota_problems(utc("2026-12-27T23:00Z"), seen(60), None)      # the reset is an hour away
    assert "120 of 500" in watch.quota_problems(at, None, 120)["quota credits 2026-12"]


# ---- GitHub's own limits

def test_github_limits_are_named():
    old, pages = run(SUNDAY - hours(1)), [run(SUNDAY, "cancelled"), run(SUNDAY - minutes(5))]
    assert not watch.github_problems(SUNDAY, 30_000, pages, [run(SUNDAY - minutes(5), None)])
    found = watch.github_problems(SUNDAY, 800_000, [run(SUNDAY, "cancelled"), run(SUNDAY - minutes(5), "failure")], [old])
    assert set(found) == {"github size", "github pages", "github queue"}


def test_a_long_job_counts_from_when_it_ended():
    long = run(SUNDAY - hours(4)) | {"updated_at": iso(SUNDAY - minutes(30))}
    assert "old news.yml" not in watch.workflow_problems({"news.yml": [long]}, SUNDAY)
    assert not watch.news_quiet([long], SUNDAY)
    assert watch.news_quiet([long], SUNDAY + hours(1))
    assert not watch.news_quiet([run(SUNDAY, None, status="in_progress"), long], SUNDAY + hours(1))


def test_a_quiet_mac_collector_is_reported():
    at = utc("2026-12-27T15:00Z")
    seen = lambda others, left=600, read="2026-12-27T14:45Z": {"at": read, "left": left, "others_at": others}
    assert not watch.mac_problems(at, seen("2026-12-27T14:45Z"))
    assert not watch.mac_problems(at, seen("2026-12-27T13:00Z"))
    assert "since" in watch.mac_problems(at, seen("2026-12-27T11:00Z"))["mac collector"]
    assert not watch.mac_problems(at, seen("2026-12-27T11:00Z", left=100))                       # it may be holding back
    assert watch.mac_problems(at, seen("2026-12-27T11:00Z", left=130))                           # an evening stop is still seen
    assert not watch.mac_problems(at, seen("2026-12-27T06:00Z", read="2026-12-27T09:00Z"))       # the updater hasn't read lately
    assert not watch.mac_problems(at, {"at": "2026-12-27T14:45Z", "left": 600})
    assert not watch.mac_problems(at, None)


def test_an_ended_long_job_is_started_again():
    at = utc("2026-12-27T15:00Z")
    run = lambda status, conclusion=None, created="2026-12-27T09:21:00Z", event="schedule": {"status": status, "conclusion": conclusion, "created_at": created, "event": event}
    assert watch.stopped([run("completed", "success")], at)
    assert watch.stopped([run("completed", "failure")], at)
    assert not watch.stopped([run("in_progress")], at)
    assert not watch.stopped([run("completed", "cancelled"), run("in_progress")], at)
    assert not watch.stopped([run("completed", "skipped")], at)                                             # switched off
    assert not watch.stopped([run("completed", "failure", "2026-12-27T14:40:00Z", "workflow_dispatch")], at)   # just tried
    assert not watch.stopped([], at)


def test_a_short_job_is_started_when_its_timetable_has_been_missed():
    every = watch.EVERY["nba-challenger.yml"]
    assert not watch.overdue([run(SUNDAY - hours(2))], SUNDAY, every)
    assert watch.overdue([run(SUNDAY - hours(3))], SUNDAY, every)
    assert not watch.overdue([run(SUNDAY - hours(5), None, status="in_progress")], SUNDAY, every)
    assert not watch.overdue([run(SUNDAY - hours(5), "skipped")], SUNDAY, every)
    assert not watch.overdue([], SUNDAY, every)


def test_a_start_that_fails_is_listed_and_one_for_a_switched_off_job_is_not():
    said = []
    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", said.pop(0))
    problems = {}
    said[:] = ["HTTP 502", "Cannot trigger a 'workflow_dispatch' on a disabled workflow"]
    watch.dispatch("sim-run.yml", problems, run=run)
    watch.dispatch("tennis.yml", problems, run=run)
    assert list(problems) == ["start sim-run.yml"]


def test_a_game_never_given_a_score_is_named():
    game = lambda start, status: {"startUtc": start, "statusName": status, "away": {"abbr": "AAA"}, "home": {"abbr": "BBB"}}
    data = {"cfbWeeks": {"Bowls": [game("2026-12-24T19:30Z", "STATUS_SCHEDULED"), game("2026-12-25T19:30Z", "STATUS_FINAL"),
                                   game("2026-12-30T23:00Z", "STATUS_SCHEDULED")]}}
    said = watch.unscored(utc("2026-12-31T02:00Z"), read=lambda: data)
    assert said["unscored"].startswith("The site still shows 1 game as not started")


def test_a_wrong_looking_projection_is_one_entry_a_game(monkeypatch):
    monkeypatch.setattr(watch.doubts, "coming", lambda folder, at: {"2026_17_A_B": ["one", "two"]})
    found = watch.doubt_problems(None)
    assert list(found) == ["doubt 2026_17_A_B"] and "one; two." in found["doubt 2026_17_A_B"]
