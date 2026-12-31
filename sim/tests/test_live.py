"""The run planner, the publishing rules, inputs for coming games, and grading what was published."""
import json
import subprocess
from dataclasses import replace
from datetime import timedelta

import numpy as np
import polars as pl
import pytest

from sim import grade, live, plan
from sim.ingest import live as inputs
from sim.ingest.store import Store
from sim.plan import Game, Job, due, slots
from sim.timeutil import iso, utc

SUNDAY = utc("2026-12-27T18:00Z")   # 1 pm Eastern
minutes = lambda n: timedelta(minutes=n)


# ---- when to run

def test_planned_times_follow_eastern_clock_through_daylight_saving():
    # Clocks go back on 2026-11-01, between these daily runs for one game.
    times = [t for t, kind in slots(Game("1", utc("2026-11-01T18:00Z"))) if kind == "daily"]
    assert utc("2026-10-31T12:00Z") in times and utc("2026-11-01T13:00Z") in times
    evenings = [t for t, kind in slots(Game("1", utc("2026-11-08T18:00Z"))) if kind == "injuries"]
    assert evenings == [utc("2026-11-05T01:30Z"), utc("2026-11-06T01:30Z"), utc("2026-11-07T01:30Z")]


def test_a_london_morning_game_gets_its_pregame_runs():
    kickoff = utc("2026-10-11T13:30Z")   # 9:30 am Eastern
    pregame = [t for t, kind in slots(Game("1", kickoff, inactives=True)) if kind == "pregame"]
    assert pregame == [kickoff - minutes(90), kickoff - minutes(30)]
    # The 8 am daily run falls inside that window and stays in order.
    assert [t for t, _ in slots(Game("1", kickoff))] == sorted(t for t, _ in slots(Game("1", kickoff)))


def test_a_late_start_catches_up_once():
    start = utc("2026-12-27T19:19Z") - timedelta(days=1)   # a Saturday run that is hours late
    g = Game("1", SUNDAY, done=utc("2026-12-26T01:40Z"))
    [job] = due([g], start)
    assert (job.kind, job.slot, job.sims) == ("daily", utc("2026-12-26T13:00Z"), plan.FULL_SIMS)
    assert due([Game("1", SUNDAY, done=start)], start + minutes(60)) == []


def test_missing_inactives_are_looked_for_again():
    at = SUNDAY - minutes(79)
    assert due([Game("1", SUNDAY, done=at - minutes(10))], at)[0].kind == "pregame"
    assert due([Game("1", SUNDAY, done=at - minutes(10), inactives=True)], at) == []
    assert due([Game("1", SUNDAY, done=at, inactives=True)], SUNDAY - minutes(30))


def test_nothing_runs_at_or_after_kickoff_and_the_last_minutes_are_quick():
    assert due([Game("1", SUNDAY)], SUNDAY) == [] and due([Game("1", SUNDAY)], SUNDAY + minutes(5)) == []
    assert due([Game("1", SUNDAY)], SUNDAY - minutes(6))[0].sims == plan.QUICK_SIMS


def test_replays_are_only_written_near_the_game_and_not_by_every_pregame_run():
    daily = lambda day: due([Game("1", SUNDAY)], utc(f"2026-12-{day}T13:05Z"))[0].replay
    assert not daily(24) and daily(26)
    assert due([Game("1", SUNDAY)], SUNDAY - minutes(30))[0].replay
    assert not due([Game("1", SUNDAY, replay=True)], SUNDAY - minutes(30))[0].replay


def test_reads_the_site_schedule(tmp_path):
    game = lambda i, t, **k: {"id": i, "startUtc": t, "statusName": "STATUS_SCHEDULED", "statusText": "", **k}
    week = [game("1", "2026-12-27T18:00Z"), game("2", "2026-12-27T18:00Z", timeTbd=True), game("3", "2027-01-10T18:00Z"), game("4", "2026-12-27T18:00Z", statusName="STATUS_FINAL")]
    (tmp_path / "s.js").write_text("(x=[]).push(" + json.dumps({"nflWeeks": {"16": week}}) + ")")
    index = {"games": [{"espn": "1", "as_of": "2026-12-26T00:00:00Z", "inactives": True, "replay": None}]}
    assert plan.games(utc("2026-12-26T12:00Z"), index, tmp_path / "s.js") == [Game("1", SUNDAY, utc("2026-12-26T00:00Z"), True, False)]


# ---- the waiting loop, on a pretend clock

class Clock:
    def __init__(self, at):
        self.at = utc(at)

    def __call__(self):
        return self.at

    def sleep(self, seconds):
        self.at += timedelta(seconds=seconds)


def play(start, kickoffs, length, works=lambda j: True, begun=None):
    clock, last, runs = Clock(start), dict(begun or {}), []

    def work(jobs):
        for j in jobs:
            runs.append((iso(clock())[11:16], j.espn, j.kind))
        good = {j.espn: {} for j in jobs if works(j)}
        last.update({e: clock() for e in good})
        clock.sleep(120)
        return good

    state = lambda at: [Game(e, k, last.get(e), at >= k - minutes(90), False) for e, k in kickoffs.items() if k > at]
    return live.loop(length, work, state, clock, clock.sleep), runs, clock, last


def test_a_morning_start_waits_and_hands_over_until_the_night_game():
    games = {"early": SUNDAY, "late": utc("2026-12-27T21:25Z"), "night": utc("2026-12-28T01:20Z")}
    start, last, runs, starts = "2026-12-27T13:37Z", {}, [], 0
    while True:
        again, new, clock, last = play(start, games, 320, begun=last)
        runs, start, starts = runs + new, clock() + minutes(2), starts + 1
        if not again:
            break
    assert [r for r in runs if r[2] == "pregame"] == [
        ("16:30", "early", "pregame"), ("17:30", "early", "pregame"), ("19:55", "late", "pregame"), ("20:55", "late", "pregame"), ("23:50", "night", "pregame"), ("00:50", "night", "pregame")]
    assert starts <= 5


def test_one_morning_start_reaches_a_night_game():
    kickoff, last, start, starts, runs = utc("2026-12-29T01:15Z"), {}, "2026-12-28T13:05Z", 0, []
    while True:
        again, new, clock, last = play(start, {"night": kickoff}, 320, begun=last)
        # A run that hands over must have waited, or runs would keep starting each other.
        assert not again or clock() > utc(start) + minutes(5)
        runs, start, starts = runs + new, clock() + minutes(2), starts + 1
        if not again:
            break
    assert [r[0] for r in runs if r[2] == "pregame"] == ["23:45", "00:45"] and starts <= 4


def test_a_game_that_fails_is_tried_twice_then_left_alone():
    again, runs, *_ = play("2026-12-26T13:37Z", {"bad": SUNDAY, "good": SUNDAY}, 320, works=lambda j: j.espn == "good")
    assert [r[1] for r in runs] == ["bad", "good", "bad"] and not again


def test_a_waiting_run_also_does_the_daily_run_on_the_way():
    done = {"night": utc("2026-12-25T07:52Z"), "sunday": utc("2026-12-25T07:52Z")}
    again, runs, *_ = play("2026-12-25T11:30Z", {"night": utc("2026-12-25T18:00Z"), "sunday": SUNDAY}, 320, begun=done)
    assert [r for r in runs if r[2] == "daily"] == [("13:00", "night", "daily"), ("13:00", "sunday", "daily")]
    assert ("16:30", "night", "pregame") in runs


def test_a_start_shortly_before_the_evening_run_waits_for_it():
    # On 2026-12-25 a run ended at 00:45 and left the 01:30 run to a start that might never come.
    done = {"sunday": utc("2026-12-25T15:28Z")}
    again, runs, *_ = play("2026-12-26T00:46Z", {"sunday": SUNDAY}, 320, begun=done)
    assert runs == [("01:30", "sunday", "injuries")] and not again
    # Too far ahead: this start ends, and says there is nothing to do.
    assert play("2026-12-25T20:00Z", {"sunday": SUNDAY}, 320, begun=done)[1] == []
    game = [Game("sunday", SUNDAY, done=done["sunday"])]
    assert live.anything_due(game, utc("2026-12-26T00:46Z")) and not live.anything_due(game, utc("2026-12-25T20:00Z"))


def test_a_crash_does_not_end_a_run_that_later_games_wait_for():
    clock, calls, failed = Clock("2026-12-27T13:37Z"), [], {}

    def work(jobs):
        calls.append(iso(clock())[11:16])
        if len(calls) <= 2:
            raise RuntimeError("could not download")
        last["1"] = clock()
        return {"1": {}}
    last = {}
    state = lambda at: [Game("1", SUNDAY, last.get("1"), at >= SUNDAY - minutes(90))] if at < SUNDAY else []
    live.loop(320, work, state, clock, clock.sleep, failed=failed)
    assert calls == ["13:37", "13:38", "16:30", "17:30"]
    assert failed == {("1", utc("2026-12-27T13:00Z")): 2}   # this is what turns the finished run red


def test_news_ends_a_wait_but_not_the_run():
    # The run waits for the end of its time, to hand over. News in between is answered and the wait goes on.
    clock, last, runs, told = Clock("2026-12-27T01:40Z"), {"1": utc("2026-12-27T01:35Z")}, [], utc("2026-12-27T02:00:05Z")
    heard = []

    def work(jobs):
        runs.append((jobs[0].kind, clock()))
        last["1"] = clock()
        return {"1": {}}

    def news(at):
        heard[:] = [told] if told <= at else []
        return {"1": [{"seen": iso(told)}]} if last["1"] < told <= at else {}
    state = lambda at: [Game("1", utc("2026-12-27T13:30Z"), last["1"])]
    assert live.loop(320, work, state, clock, clock.sleep, news=news, arrived=lambda: told <= clock() and not heard) is True
    assert [k for k, _ in runs] == ["news"] and told <= runs[0][1] <= told + live.changes.POLL
    assert clock() > utc("2026-12-27T06:30Z")


def test_new_code_hands_over_to_a_fresh_run():
    versions, work = iter(["a", "b"]), []
    clock = Clock("2026-12-27T13:37Z")
    assert live.loop(320, work.append, lambda at: [Game("1", SUNDAY)], clock, clock.sleep, version=lambda: next(versions)) is True and work == []


def test_the_sites_update_job_is_started_once_when_overdue(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/site")
    created, started = [utc("2026-12-25T02:00Z")], []

    def run(*command, **k):
        if command[1] == "workflow":
            started.append(command)
            created.append(at)
        return type("Done", (), {"stdout": iso(created[-1]) + "\n"})

    for at in (utc("2026-12-25T07:00Z"), utc("2026-12-25T07:01Z"), utc("2026-12-25T07:31Z"), utc("2026-12-25T12:01Z")):
        live.start_site_job(at, run)
    assert started == [("gh", "workflow", "run", "update-pbp.yml", "--ref", "main")]

    def broken(*command, **k):
        raise OSError("no network")
    assert live.start_site_job(utc("2026-12-26T12:00Z"), broken) is False


def test_the_first_touchdown_model_runs_after_each_pregame_run():
    started, job = [], lambda kind: Job("1", SUNDAY, SUNDAY, kind, 10_000, False)
    run = lambda *command, **k: started.append(command)
    assert live.start_first_td([job("daily"), job("pregame")], run) and not live.start_first_td([job("daily")], run)
    assert started == [("gh", "workflow", "run", "firsttd.yml", "--ref", "main")]

    def broken(*command, **k):
        raise OSError("no network")
    assert live.start_first_td([job("pregame")], broken) is False


def test_a_quiet_start_does_nothing():
    games = [Game("1", SUNDAY, done=utc("2026-12-23T13:05Z"))]
    assert not live.anything_due(games, utc("2026-12-23T14:37Z"))
    assert live.anything_due(games, utc("2026-12-24T13:00Z"))
    assert live.anything_due([Game("1", SUNDAY, done=utc("2026-12-27T13:05Z"))], utc("2026-12-27T13:37Z"))


# ---- what gets published

def result(game="A", kickoff=SUNDAY, line=58.5, over=0.48, at="2026-12-26T13:00:00Z", players=8):
    people = [{"id": f"{w}{i}", "team": w, "pos": "QB" if i == 0 else "WR", "p_play": 1, "stats": {"RECY": {"mean": 1, "q": [0] * 5, "from": 50, "n": [52, 0, 48], "line": {"value": line, "over": over, "push": 0}}}}
              for w in ("home", "away") for i in range(players)]
    return {"schema": 1, "sample": False, "meta": {"game": game, "season": 2026, "week": 16, "as_of": at, "kickoff": iso(kickoff), "home": {"abbr": "H"}, "away": {"abbr": "W"}}, "players": people,
            "margin": {"from": -3, "n": [1, 0, 0, 0, 0, 0, 2]}, "total": {"from": 41, "n": [1, 0, 1, 1]}}


def put(folder, main, replay=True):
    (folder / "wk").mkdir(parents=True, exist_ok=True)
    row = {**{k: main["meta"][k] for k in ("game", "season", "week", "kickoff")}, "file": f"wk/{main['meta']['game']}.json", "replay": f"wk/{main['meta']['game']}-replay.json" if replay else None}
    (folder / row["file"]).write_text(json.dumps(main))
    if replay:
        (folder / row["replay"]).write_text("{}")
    return row


def test_a_game_that_kicked_off_is_not_published(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "now", lambda: SUNDAY)
    rows = [put(tmp_path / "out", result("A")), put(tmp_path / "out", result("B", SUNDAY + minutes(200)))]
    live.copy(tmp_path / "out", tmp_path / "site", rows)
    assert [g["game"] for g in live.read_index(tmp_path / "site")["games"]] == ["B"] and not (tmp_path / "site/wk/A.json").exists()


def test_a_run_without_a_replay_keeps_the_old_one_and_old_games_leave_the_list(tmp_path, monkeypatch):
    out, site = tmp_path / "out", tmp_path / "site"
    monkeypatch.setattr(live, "now", lambda: SUNDAY - minutes(100))
    live.copy(out, site, [put(out, result())])
    live.copy(out, site, [put(out, result(at="2026-12-27T16:31:00Z"), replay=False)])
    [row] = live.read_index(site)["games"]
    assert row["replay"] == "wk/A-replay.json" and json.loads((site / row["file"]).read_text())["meta"]["as_of"] == "2026-12-27T16:31:00Z"
    live.write_index(site, live.read_index(site), SUNDAY + timedelta(days=5))
    index, [kept] = live.read_index(site), json.loads((site / "lists/2026-wk16.json").read_text())["games"]
    assert index["games"] == [] and (site / "wk/A.json").exists() and not (site / "wk/A-replay.json").exists()
    assert index["past"] == {"2026-wk16": ["A"]} and kept == {**row, "replay": None}
    live.write_index(site, index, SUNDAY + timedelta(days=6))
    assert live.read_index(site)["past"] == index["past"]


def test_the_tables_for_playing_a_game_again_are_published_once_a_week(tmp_path):
    out, site = tmp_path / "out", tmp_path / "site"
    index = {"games": []}
    for name, text in (("A", '{"format": 1, "n": 1}'), ("B", '{"format": 1, "n": 2}')):
        row = put(out, result(name))
        (out / "wk/engine.json").write_text(text)
        live.take(row, out, site, index)
    assert json.loads((site / "wk/engine.json").read_text())["n"] == 1


def test_the_first_line_we_saw_is_never_overwritten(tmp_path):
    for line, over in ((58.5, 0.48), (61.5, 0.40)):
        row = put(tmp_path, result(line=line, over=over))
        live.keep_first(tmp_path / row["file"])
    assert json.loads((tmp_path / "wk/first.json").read_text())["A"]["home1|RECY"] == ["2026-12-26T13:00:00Z", 58.5, 0.48]


def test_results_without_players_or_from_after_kickoff_are_refused():
    assert live.problems(result()) == []
    assert "only 0 players for H" in live.problems(result(players=0))[0]
    assert live.problems(result(at=iso(SUNDAY))) == ["not from before kickoff"]


def test_publishing_is_refused_outside_github(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(SystemExit, match="only runs inside"):
        live.only_in_actions()


def test_the_switch_stops_publishing(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(plan, "LIVE", False)
    with pytest.raises(SystemExit, match="switched off"):
        live.only_in_actions()
    monkeypatch.setattr(plan, "LIVE", True)
    live.only_in_actions()


# ---- pushing, on a small made-up repo

def test_a_refused_push_is_redone_on_top_of_the_other_change(tmp_path, monkeypatch):
    def git(where, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=where, check=True, capture_output=True, text=True).stdout
    server, mine, other = (tmp_path / n for n in ("server", "mine", "other"))
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(server))
    git(tmp_path, "clone", "-q", str(server), str(other))
    git(other, "checkout", "-q", "-b", "main")
    (other / "schedule.txt").write_text("old")
    git(other, "add", "."), git(other, "commit", "-qm", "start"), git(other, "push", "-q", "origin", "main")
    git(tmp_path, "clone", "-q", str(server), str(mine))
    git(mine, "config", "user.name", "t"), git(mine, "config", "user.email", "t@example.com")
    monkeypatch.setattr(live, "ROOT", mine)
    monkeypatch.setattr(live.time, "sleep", lambda s: None)
    calls = []

    def change():
        calls.append(1)
        (mine / "data/sim").mkdir(parents=True, exist_ok=True)
        (mine / "data/sim/index.json").write_text("{}")
        (mine / "schedule.txt").write_text("a download that must not be committed")
        if len(calls) == 1:   # the site's update job pushes in between
            (other / "schedule.txt").write_text("new")
            git(other, "commit", "-qam", "update"), git(other, "push", "-q", "origin", "main")
    assert live.publish("Update simulations", change) and len(calls) == 2
    git(other, "pull", "-q", "origin", "main")
    assert (other / "schedule.txt").read_text() == "new" and (other / "data/sim/index.json").exists()
    assert git(other, "log", "--format=%s").split("\n")[:2] == ["Update simulations", "update"]
    assert not live.publish("Nothing new", lambda: None)


# ---- inputs for coming games

@pytest.fixture(scope="module")
def store():
    return Store()


def without_week(store, season, week):
    """The store as it looks before a week's rosters exist, with everything later removed."""
    s = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == week) & (pl.col("game_type") == "REG"))
    at = s["kickoff"].min() - timedelta(days=3)
    later = store.table("schedule").filter(pl.col("kickoff") > at)["game_id"]
    before = {n: store.table(n).filter(~pl.col("game_id").is_in(later.implode())) for n in ("rosters", "gameday")}
    return Store({"schedule": store.table("schedule"), **before}), at, s


def test_next_weeks_rosters_are_carried_forward(store):
    early, at, games = without_week(store, 2025, 10)
    inputs.carry_rosters(early, at)
    real = store.table("rosters").filter(pl.col("game_id").is_in(games["game_id"].implode()) & (pl.col("status") == "ACT")).select("game_id", "gsis_id").unique()
    mine = early.table("rosters").filter(pl.col("game_id").is_in(games["game_id"].implode())).with_columns(pl.col("as_of").alias("t"))
    assert mine["game_id"].n_unique() == len(games) and (mine["t"] == at).all() and "INA" not in set(mine["status"])
    assert not mine.select("game_id", "gsis_id").is_duplicated().any()
    assert len(real.join(mine, on=["game_id", "gsis_id"])) / len(real) > 0.9
    before = early.table("rosters").height
    inputs.carry_rosters(early, at)
    assert early.table("rosters").height == before


def entries(out, dressed, qb):
    ref = lambda n: {"$ref": f"http://x/positions/{n}?lang=en"}
    return [{"playerId": p, "didNotPlay": True, "starter": False, "position": ref(1)} for p in out] + [{"playerId": p, "didNotPlay": False, "starter": p == qb, "position": ref(8 if p == qb else 1)} for p in dressed]


def test_an_unfinished_inactive_list_is_not_used():
    full = {"home": entries(range(6), range(10, 58), 10), "away": entries(range(100, 106), range(110, 158), 110)}
    assert inputs.parse_sheet(full)["home"]["qb"] == "10"
    assert inputs.parse_sheet({**full, "away": entries([], range(110, 163), 110)}) is None
    assert inputs.parse_sheet({**full, "away": []}) is None


def test_a_player_is_out_only_if_the_injury_page_agrees(monkeypatch):
    sheet = {"9": {"home": {"out": ["1", "2", "3", "4"], "in": ["5"], "qb": "5"}, "away": {"out": ["6"], "in": [], "qb": None}}}
    news = {p: (status, "Knee", None) for p, status in (("1", "Out"), ("2", "Active"), ("3", "Questionable"), ("6", "Injured Reserve"))}
    kept, dropped = inputs.confirmed(sheet, news)
    assert dropped == 3 and kept["9"]["home"] == {"out": ["1"], "in": ["5"], "qb": "5"} and kept["9"]["away"]["out"] == ["6"]
    assert inputs.confirmed(sheet, None) == (sheet, 0)
    monkeypatch.setattr(inputs, "espn_injuries", lambda: iter([["espn", "1", None, "Out", None, "Knee", "2026-12-25T16:35Z", None], ["espn", "2", None, "Active", None, None, None, None]]))
    assert inputs.fresh_news() == {"1": ("Out", "Knee", inputs.utc("2026-12-25T16:35Z"), None)}
    monkeypatch.setattr(inputs, "espn_injuries", lambda: 1 / 0)
    assert inputs.fresh_news() is None


def test_last_weeks_list_does_not_overrule_the_injury_page_or_the_listed_passer():
    """2026-12-27, 90 minutes before kickoff: two Falcons who were ruled out stood as dressed, and last week's quarterback as the starter."""
    sheet = {"9": {"home": {"out": ["jones", "zac"], "in": ["dalton", "london", "pitts"], "qb": "dalton"}, "away": {"out": ["x"], "in": ["slovis", "y"], "qb": "slovis"}}}
    news = {p: ("Out", "", None) for p in ("london", "slovis", "x")} | {"jones": ("Active", "", None)}
    kept, _ = inputs.confirmed(sheet, news)
    assert kept["9"]["home"]["in"] == ["dalton", "pitts"] and kept["9"]["away"] == {"out": ["x"], "in": ["y"], "qb": None}
    homes, listed = {"9": ("ATL", "ARI")}, {"9": {"ATL": ("jones", "Jones"), "ARI": ("beck", "Beck"), "TB": ("z", "Z")}}
    got = inputs.with_passers(kept, listed, homes, news)["9"]
    assert got["home"] == {"out": [], "in": ["dalton", "pitts", "jones"], "qb": "jones"} and got["away"]["qb"] == "beck"
    # A listed passer who was ruled out since does not start.
    assert inputs.with_passers(kept, {"9": {"ATL": ("london", "L")}}, homes, news) == kept
    assert inputs.with_passers(kept, {}, homes, None) == kept


def test_a_list_that_dresses_a_ruled_out_player_is_last_weeks():
    kickoff = inputs.utc("2026-12-27T21:25Z")
    side = lambda out, dressed: {"out": out, "in": dressed, "qb": "purdy"}
    old = {"9": {"home": side(["a"], ["b"]), "away": side(["lenoir"], ["evans", "purdy"])}, "8": {"home": side(["c"], ["d"]), "away": side(["e"], ["f"])}}
    news = {"evans": ("Out", "Achilles", None), "d": ("Doubtful", "", None), "f": ("Questionable", "", None)}
    look = lambda sheets, before, n=news: set(inputs.current(sheets, n, {"9": kickoff, "8": kickoff}, kickoff - minutes(before)))
    assert look(old, 90) == {"8"} and look(old, 41) == {"8"}
    assert look(old, 40) == look(old, 90, None) == {"8", "9"}
    today = {**old, "9": {**old["9"], "away": side(["lenoir", "evans"], ["purdy"])}}
    assert look(today, 90) == {"8", "9"}
    # Not used, so the runs at 80, 70, .. minutes look for it again.
    game = plan.Game("9", kickoff, kickoff - minutes(89), inactives=False)
    assert plan.due([game], kickoff - minutes(79))[0].kind == "pregame" and not plan.due([replace(game, inactives=True)], kickoff - minutes(79))


def test_inactives_and_starters_reach_the_projection_only_once_seen(store):
    from sim.models.usage import player_games
    early, at, games = without_week(store, 2025, 10)
    inputs.carry_rosters(early, at)
    g = games.sort("game_id").row(0, named=True)
    team = lambda w: early.table("rosters").filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == g[f"{w}_team"]) & (pl.col("status") == "ACT"))
    qbs = {w: team(w).filter(pl.col("position") == "QB")["gsis_id"].sort().to_list() for w in ("home", "away")}
    seen, sheet = g["kickoff"] - minutes(85), {w: {"out": [f"e{team(w).filter(pl.col('position') == 'WR')['gsis_id'].sort()[0]}"], "in": [], "qb": f"e{qbs[w][-1]}"} for w in qbs}
    everyone = {f"e{p}": p for p in early.table("rosters")["gsis_id"].unique()}
    notes = inputs.add_sheets(early, {g["espn"]: sheet}, everyone, seen)
    assert len(notes[g["game_id"]]["home"]) == 1
    full = Store({**{n: store.table(n) for n in ("snaps", "plays", "injuries", "depth")}, **early.tables})
    status = lambda t: player_games(full.view(t), 2025).filter((pl.col("game_id") == g["game_id"]) & (pl.col("gsis_id") == sheet["home"]["out"][0][1:]))["status"].item()
    assert status(seen - minutes(1)) == "ACT" and status(seen) == "INA"
    assert full.view(seen).read("gameday").filter(pl.col("game_id") == g["game_id"])["home_qb_id"].to_list() == [qbs["home"][-1]]


def test_the_only_listed_passer_starts_even_from_the_practice_squad(store):
    lines = lambda *who: {"games": {"9": {"lines": [{"stat": "PASSY", "team": t, "id": i, "name": n} for t, i, n in who]}}}
    assert inputs.listed_passers(lines(("ATL", 1, "A"), ("TB", 2, "B"), ("TB", 3, "C")), ["9", "8"]) == {"9": {"ATL": ("1", "A")}}
    early, at, games = without_week(store, 2025, 10)
    early.put("injuries", store.table("injuries").filter(pl.col("as_of") <= at))
    inputs.carry_rosters(early, at)
    g = games.sort("game_id").row(0, named=True)
    qbs = early.table("rosters").filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == g["home_team"]) & (pl.col("position") == "QB")).sort("gsis_id")
    who = qbs["gsis_id"][-1]
    early.put("rosters", early.table("rosters").with_columns(pl.when(pl.col("gsis_id") == who).then(pl.lit("DEV")).otherwise("status").alias("status")))
    lost = inputs.add_passers(early, {g["espn"]: {g["home_team"]: ("7", "Him"), g["away_team"]: ("8", "Stranger")}}, {"7": who}, at)
    assert lost == {g["game_id"]: ["Stranger"]}
    assert early.view(at).latest("rosters", ["game_id", "gsis_id"]).filter((pl.col("game_id") == g["game_id"]) & (pl.col("gsis_id") == who))["status"].to_list() == ["ACT"]
    assert early.view(at).read("gameday").filter(pl.col("game_id") == g["game_id"]).select("home_qb_id", "away_qb_id").rows() == [(who, None)]


# ---- grading

def test_published_counts_come_back_exactly(tmp_path):
    folder = tmp_path / "2026-wk16"
    folder.mkdir()
    (folder / "A.json").write_text(json.dumps(result()))
    (folder / "A-replay.json").write_text("{}")
    (folder / "A.updates.json").write_text(json.dumps({"schema": 1, "game": "A", "updates": []}))
    live.keep_first(folder / "A.json")
    players, scores, first, raw = grade.published(tmp_path)
    home, away = (pl.Series(scores[w][0]) for w in ("home", "away"))
    assert sorted(home - away) == [-3, 3, 3] and sorted(home + away) == [41, 43, 44]
    assert players["probs"][0].to_list() == pytest.approx([0.52, 0, 0.48]) and players["low"][0] == 50
    assert first.select("open", "p_open").row(0) == (58.5, 0.48)
    assert len(raw) == 0   # chances that were already corrected must never be used to refit the correction


def test_the_correction_is_refitted_on_uncorrected_chances(monkeypatch):
    rng = np.random.default_rng(0)
    truth = rng.uniform(0.3, 0.7, 6000)          # what really happens
    said = 1 / (1 + ((1 - truth) / truth) ** 4)   # four times too sure of itself
    hit = rng.random(6000) < truth
    live = pl.DataFrame({"game_id": [f"g{i}" for i in range(6000)], "gsis_id": "p", "stat": "RECY", "kickoff": SUNDAY, "value": np.where(hit, 60.0, 50.0), "last": 90.5})
    raw = live.select("game_id", "gsis_id", "stat", pl.lit(55.5).alias("line"), pl.Series("p_raw", said))
    found = grade.refit(grade.finished_props(live, raw, None))
    assert found["trust"] == pytest.approx(0.25, abs=0.05) and found["props"] == 6000
    assert grade.refit(grade.finished_props(live.head(100), raw, None)) is None


def test_a_week_is_graded_once_from_the_published_files(store, tmp_path):
    from sim.export.__main__ import export
    s, snapped = store.table("schedule"), store.table("snaps")["game_id"].unique()
    with_lines = store.table("prop_lines").filter(pl.col("kind") == "last")["espn"].unique()
    done = grade.complete_weeks(store, s.filter((pl.col("season") == 2026) & pl.col("espn").is_in(with_lines.implode()) & pl.col("game_id").is_in(snapped.implode()))["game_id"])
    season, week = max(done)
    g = s.filter((pl.col("season") == season) & (pl.col("week") == week)).sort("game_id").row(0, named=True)
    main, row, *_ = export(store, g["game_id"], g["kickoff"] - minutes(30), 300, 1, tmp_path)
    record, settled = grade.grade(store, tmp_path)
    assert grade.refit(settled) is None
    assert record["weeks"][0] | {"n": 0, "brier": 0} == {"season": season, "week": week, "live": True, "n": 0, "brier": 0}
    assert record["games"]["n"] == 1 and record["stats"][0]["n"] > 10
    (tmp_path / "record.json").write_text(json.dumps(record))
    assert grade.grade(store, tmp_path) is None and grade.grade(store, tmp_path, force=True)
    # A backtest of the same week does not count twice.
    kept = pl.DataFrame({"game_id": [g["game_id"], "other"], "kickoff": [g["kickoff"]] * 2})
    assert grade.together(kept.head(1), kept)["game_id"].to_list() == [g["game_id"], "other"]


def test_a_week_with_a_game_left_is_not_graded(store):
    s = store.table("schedule").filter((pl.col("season") == 2025) & (pl.col("week") == 10))
    short = Store({"schedule": store.table("schedule"), "snaps": store.table("snaps"), "results": store.table("results").filter(pl.col("game_id") != s["game_id"][0])})
    assert grade.complete_weeks(store, s["game_id"]) == {(2025, 10)} and grade.complete_weeks(short, s["game_id"]) == set()


# ---- injury news

def test_newer_injury_news_reaches_the_next_game_only(store):
    early, at, games = without_week(store, 2025, 10)
    early.put("injuries", store.table("injuries").filter(pl.col("as_of") <= at))
    inputs.carry_rosters(early, at)
    sunday = games.filter(pl.col("kickoff") > at + timedelta(days=5)).sort("game_id").row(0, named=True)
    team = early.table("rosters").filter((pl.col("game_id") == sunday["game_id"]) & (pl.col("team") == sunday["home_team"]) & (pl.col("status") == "ACT"))["gsis_id"].sort().to_list()[:6]
    ids, hour = {f"e{i}": p for i, p in enumerate(team)}, timedelta(hours=1)
    played = early.table("schedule").filter((pl.col("kickoff") < at) & ((pl.col("home_team") == sunday["home_team"]) | (pl.col("away_team") == sunday["home_team"])))["kickoff"].max()
    news = {"e0": ("Out", "Knee", at - hour), "e1": ("Questionable", "Ankle", at - hour), "e2": ("Active", None, at - hour), "e3": ("Out", "Head", played + hour),
            "e4": ("Injured Reserve", "Knee", at - hour), "e5": ("Out", "Toe", at + hour), "e9": ("Out", "Toe", at - hour)}
    said = lambda s, t: dict(s.view(t).latest("injuries", ["game_id", "gsis_id"]).filter(pl.col("gsis_id").is_in(team) & (pl.col("game_id") == sunday["game_id"])).select("gsis_id", "report_status").iter_rows())
    assert inputs.add_news(early, news, ids, at) == 3
    assert said(early, at) == {team[0]: "Out", team[1]: "Questionable", team[4]: "Out"} and said(early, at - minutes(1)) == {}
    assert set(early.table("injuries").filter(pl.col("as_of") == at)["game_id"]) == {sunday["game_id"]}
    # Nothing new to say the second time.
    assert inputs.add_news(early, news, ids, at) == 0


def test_the_clubs_final_report_beats_an_early_questionable_but_not_a_later_out(store):
    s = store.table("schedule").filter((pl.col("season") == 2025) & (pl.col("week") == 10) & (pl.col("game_type") == "REG"))
    g = s.filter(pl.col("kickoff") == s["kickoff"].mode()[0]).sort("game_id").row(0, named=True)
    at = g["kickoff"] - timedelta(hours=20)
    past = {n: store.table(n).filter(pl.col("as_of") <= at) for n in ("rosters", "injuries")}
    team = past["rosters"].filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == g["home_team"]) & (pl.col("status") == "ACT"))
    healthy = team.join(past["injuries"].filter(pl.col("game_id") == g["game_id"]), on="gsis_id", how="anti")["gsis_id"].sort()[0]
    fresh = lambda: Store({"schedule": store.table("schedule"), **past})
    assert inputs.add_news(fresh(), {"e": ("Questionable", "Knee", at - minutes(5))}, {"e": healthy}, at) == 0
    assert inputs.add_news(fresh(), {"e": ("Out", "Knee", at - minutes(5))}, {"e": healthy}, at) == 1


def test_news_is_read_from_old_and_new_rows(tmp_path):
    rows = [["2026-12-25T04:00Z", "espn", "7", None, "Questionable", None, "Knee", "2026-12-24T20:00Z"], ["2026-12-25T04:00Z", "nflverse", "00-1", 16, "Out", None, "Knee", None],
            ["2026-12-26T04:00Z", "espn", "7", None, "Out", None, "Knee", "2026-12-25T20:00Z", "2027-01-03"]]
    (tmp_path / "2026-12.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")
    assert inputs.read_news(tmp_path) == {"7": ("Out", "Knee", utc("2026-12-25T20:00Z"), "2027-01-03")}


def test_the_report_counts_until_the_team_has_its_inactives(store):
    from sim.models.usage import Usage
    early, _, games = without_week(store, 2025, 10)
    g = games.sort("kickoff", "game_id").row(1, named=True)
    at = g["kickoff"] - minutes(89)
    past = early.table("schedule").filter(pl.col("kickoff") < at - timedelta(days=2))["game_id"].implode()
    for name in ("snaps", "plays", "results"):
        early.put(name, store.table(name).filter(pl.col("game_id").is_in(past)))
    inputs.carry_rosters(early, at)
    who = early.table("rosters").filter((pl.col("game_id") == g["game_id"]) & (pl.col("status") == "ACT") & (pl.col("position") == "WR")).sort("gsis_id")
    out = who.filter(pl.col("team") == g["home_team"]).head(1)
    guard = early.table("rosters").filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == g["home_team"]) & (pl.col("status") == "ACT") & (pl.col("position") == "OL")).head(1)
    assert len(guard) == 1
    known = store.table("injuries").filter(pl.col("as_of") < at - timedelta(days=2))
    note = {**{k: out[k][0] for k in ("season", "week", "game_id", "team", "gsis_id", "position", "full_name")}, "report_status": "Out", "report_primary_injury": "Knee",
            "practice_status": "Did Not Participate In Practice", "as_of_estimated": False, "as_of": at}
    early.put("injuries", pl.concat([known, pl.DataFrame([note], schema=known.schema)]))
    chance = lambda: dict(Usage(early.view(at), 2025, first_season=2023).players.filter(pl.col("game_id") == g["game_id"]).select("gsis_id", "p_active").iter_rows())
    assert chance()[out["gsis_id"][0]] < 0.05
    # The list is in once it has any teammate, here a lineman. It doesn't have him, so he dresses. The other team's report still counts.
    before, rosters = chance(), early.table("rosters")
    early.put("rosters", pl.concat([rosters, guard.with_columns(pl.lit("INA").alias("status"))]))
    now, away = chance(), who.filter(pl.col("team") == g["away_team"])["gsis_id"].to_list()
    assert now[out["gsis_id"][0]] == 1
    assert [now[p] for p in away] == [before[p] for p in away] and max(now[p] for p in away) < 1


def test_an_old_out_counts_when_he_is_not_back_by_the_next_game(store):
    early, at, games = without_week(store, 2025, 10)
    early.put("injuries", store.table("injuries").filter(pl.col("as_of") <= at))
    inputs.carry_rosters(early, at)
    sunday = games.filter(pl.col("kickoff") > at + timedelta(days=5)).sort("game_id").row(0, named=True)
    team = early.table("rosters").filter((pl.col("game_id") == sunday["game_id"]) & (pl.col("team") == sunday["home_team"]) & (pl.col("status") == "ACT"))["gsis_id"].sort().to_list()[:4]
    day = lambda n: f"{sunday['kickoff'].astimezone(inputs.EASTERN) + timedelta(days=n):%Y-%m-%d}"
    old = at - timedelta(days=9)
    news = {"a": ("Out", "Foot", old, day(1)), "b": ("Out", "Foot", old, day(0)), "c": ("Out", "Foot", old, None), "d": ("Questionable", "Foot", old, day(1))}
    assert inputs.add_news(early, news, dict(zip("abcd", team)), at) == 1
    row = early.table("injuries").filter(pl.col("as_of") == at).row(0, named=True)
    assert (row["gsis_id"], row["game_id"], row["report_status"]) == (team[0], sunday["game_id"], "Out")


# ---- the forecast

def test_a_game_keeps_its_last_forecast_when_the_weather_service_is_down(store, tmp_path):
    games = store.table("schedule").filter((pl.col("season") == 2025) & (pl.col("week") == 10)).sort("game_id").head(3)
    a, b, moved = games.iter_rows(named=True)
    at, seen = games["kickoff"].min() - minutes(90), games["kickoff"].min() - timedelta(days=1)
    sky = {"temp_c": 3.5, "wind_kmh": 30.0, "gust_kmh": 50.0, "precip_mm": 1.2, "snow_cm": 0.0, "at": iso(seen)}
    folder = tmp_path / "2025-wk10"
    folder.mkdir()
    for g, kickoff in ((a, a["kickoff"]), (b, b["kickoff"]), (moved, moved["kickoff"] - timedelta(hours=3))):
        (folder / f"{g['game_id']}.json").write_text(json.dumps({"meta": {"kickoff": iso(kickoff), "weather": sky}}))
    new = {"game_id": b["game_id"], "kind": "live", "as_of": at, "temp_c": 9.0, "wind_kmh": 5.0, "gust_kmh": 9.0, "precip_mm": 0.0, "snow_cm": 0.0}
    short = Store({"schedule": games, "weather": pl.DataFrame([new], schema=store.table("weather").schema)})
    assert inputs.keep_forecasts(short, tmp_path, at) == [a["game_id"]]   # b has a new one, and the third game moved to other hours
    kept = short.view(at).read("weather").filter(pl.col("game_id") == a["game_id"]).row(0, named=True)
    assert kept["as_of"] == seen and kept["wind_kmh"] == 30.0
    assert inputs.keep_forecasts(short, tmp_path / "none", at) == []


def test_matchups_go_out_after_the_games_and_never_stop_a_run(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "ROOT", tmp_path)
    monkeypatch.setattr(live, "MATCHUPS", tmp_path / "made")
    (tmp_path / "made").mkdir()
    sent, kept, rows = [], [], [{"game": "a"}]
    monkeypatch.setattr(live.track, "save", lambda league, found, at: kept.append(league))

    def run(*command, **k):
        if rows is None:
            raise live.subprocess.CalledProcessError(1, command)
        (tmp_path / "made" / "nfl.json").write_text(json.dumps({"rows": rows, "games": []}))

    def publish(message, change, paths):
        change()
        sent.append(paths)
        return True
    monkeypatch.setattr(live, "sh", run)
    monkeypatch.setattr(live, "publish", publish)
    assert live.refresh_matchups("nfl") and sent == [("data/matchups",)] and kept == ["nfl"]
    site = tmp_path / "data" / "matchups" / "nfl.json"
    assert json.loads(site.read_text()) ["rows"] == [{"game": "a"}]
    # Nothing found, or a crash: the last list stays.
    rows = []
    assert not live.refresh_matchups("nfl")
    rows = None
    assert not live.refresh_matchups("nfl")
    assert len(sent) == 1 and json.loads(site.read_text())["rows"]


def test_whatif_numbers_replace_the_old_ones_only_when_every_team_is_there(tmp_path, monkeypatch):
    monkeypatch.setattr(live, "OUT", tmp_path / "out")
    monkeypatch.setattr(live, "DATA", tmp_path)
    monkeypatch.setattr(live, "publish", lambda message, change, paths: (change(), paths)[1])
    teams = {str(i): {} for i in range(32)}
    both = ("whatif.json", "whatif-players.json")
    monkeypatch.setattr(live, "sh", lambda *command, **k: [(tmp_path / "out" / f).write_text(json.dumps({"teams": teams})) for f in both])
    assert live.refresh_whatif() == tuple(f"data/sim/{f}" for f in both) and (tmp_path / both[1]).exists() and len(json.loads((tmp_path / "whatif.json").read_text())["teams"]) == 32
    teams.pop("0")
    assert not live.refresh_whatif() and len(json.loads((tmp_path / "whatif.json").read_text())["teams"]) == 32
