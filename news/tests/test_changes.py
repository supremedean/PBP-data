import json
import subprocess
from datetime import timedelta

import pytest

from news import changes, effects
from nba import live as nba
from sim import plan
from sim.timeutil import iso, utc

AT = utc("2026-12-27T14:00:00Z")
KICK = "2026-12-27T18:00:00Z"
minutes = lambda n: timedelta(minutes=n)


def player(i, name, team="home", share=.8, p=1., pos="WR", **means):
    return {"id": i, "name": name, "team": team, "pos": pos, "p_play": p, "snap_share": {"projected": share}, "reasons": [], "stats": {k: {"mean": v} for k, v in means.items()}}


def main(players, at, out=()):
    return {"meta": {"game": "g", "as_of": iso(at), "kickoff": KICK, "home": {"abbr": "CIN"}, "away": {"abbr": "BAL"}, "market": {"home_by": 3, "total": 44}, "out": [{"team": "home", "name": n, **k} for n, k in out]},
            "score": {"home": {"mean": 24}, "away": {"mean": 20}}, "win": {"home": .6}, "players": players}


def change(name="Star Man", to="out", was="questionable", seen=AT, team="CIN", i="77"):
    return {"id": f"{i}-{to}", "seen": iso(seen), "at": iso(seen), "player": i, "name": name, "team": team, "pos": "WR", "from": was, "to": to, "status": to, "injury": "knee", "by": "x", "url": None, "confirmed": True}


STAR, MATE = player("00-1", "Star Man Jr.", RECY=80.), player("00-2", "Mate", RECY=40.)


@pytest.fixture
def site(tmp_path):
    def make(file, log, league="nfl"):
        folder, home = tmp_path / "sim", tmp_path / "news"
        (home / "log").mkdir(parents=True, exist_ok=True); folder.mkdir(exist_ok=True)
        (folder / "g.json").write_text(json.dumps(file))
        (home / "log" / f"{league}-2026-12.jsonl").write_text("".join((c if isinstance(c, str) else json.dumps(c)) + "\n" for c in log))
        row = {"game": "g", "espn": "1", "file": "g.json", "kickoff": KICK, "as_of": file["meta"]["as_of"], "home": {"abbr": "CIN"}, "away": {"abbr": "BAL"}}
        return folder, home, row
    return make


def due(site, file, log, at=AT, league="nfl"):
    folder, home, row = site(file, log, league)
    return changes.pending(league, [row], folder, at, home)


def test_a_regular_ruled_out_since_the_last_run_asks_for_one(site):
    assert list(due(site, main([STAR, MATE], AT - minutes(60)), [change()])) == ["1"]


def test_only_the_affected_game_and_only_people_with_a_part(site):
    old = main([STAR, MATE, player("00-3", "Deep Bench", share=.05)], AT - minutes(60))
    assert not due(site, old, [change(team="KC")])
    assert not due(site, old, [change("Deep Bench")])
    assert not due(site, old, [change("Some Lineman")])


def test_nothing_from_after_the_moment_or_before_the_last_run(site):
    old = main([STAR, MATE], AT - minutes(60))
    assert not due(site, old, [change(seen=AT + minutes(1))]), "that would be looking ahead"
    assert not due(site, old, [change(seen=AT - minutes(61))])


def test_out_and_back_in_between_two_runs_is_no_news(site):
    log = [change(was="active", seen=AT - minutes(30)), change(to="active", was="out", seen=AT - minutes(5))]
    assert not due(site, main([STAR], AT - minutes(60)), log)


def test_what_the_projection_already_has_is_not_run_again(site):
    assert not due(site, main([MATE], AT - minutes(60), [("Star Man", {"minutes": 30})]), [change()])
    assert not due(site, main([STAR], AT - minutes(60)), [change(to="active", was="out")])


def test_someone_back_from_injury_counts_by_his_usual_part(site):
    log = [change(to="active", was="out")]
    assert due(site, main([MATE], AT - minutes(60), [("Star Man", {"minutes": 30})]), log, league="nba")
    assert not due(site, main([MATE], AT - minutes(60), [("Star Man", {"minutes": 4})]), log, league="nba")


def test_nfl_waits_for_the_club_on_questionable_and_the_nba_does_not(site):
    log = [change(to="questionable", was="active")]
    assert not due(site, main([STAR], AT - minutes(60)), log)
    assert due(site, main([STAR], AT - minutes(60)), log, league="nba")


def test_a_burst_makes_one_run_and_a_started_game_none(site):
    assert not due(site, main([STAR], AT - minutes(4)), [change()])
    assert not due(site, main([STAR], AT - minutes(60)), [change()], at=utc(KICK))


def test_broken_lines_and_missing_files_never_stop_a_run(site, tmp_path):
    assert due(site, main([STAR], AT - minutes(60)), ["{half", "[]", '{"seen": 5}', change()])
    assert changes.safe("nfl", [{"bad": 1}], tmp_path, AT) == {}
    assert changes.read("nfl", AT, AT, tmp_path / "nowhere") == []


def test_two_players_with_one_name_are_left_to_the_planned_run(site):
    twins = [STAR, {**STAR, "id": "00-9"}]
    assert not due(site, main(twins, AT - minutes(60)), [change()])


def test_planned_runs_come_first_and_news_fills_the_gap():
    kick, news = utc(KICK), {"1": [change()]}
    old = plan.Game("1", kick, done=AT - minutes(30))
    [job] = plan.due([old], AT, news)
    assert job.kind == "news" and job.slot == AT and not plan.due([old], AT) and not plan.due([old], AT, {"2": news["1"]})
    [job] = plan.due([plan.Game("1", kick, done=AT - timedelta(days=1))], AT, news)
    assert job.kind == "daily"
    assert not plan.due([old], kick, news)


def test_nba_news_between_the_last_planned_run_and_lineups():
    tip = AT + timedelta(hours=2)
    game = {"game_id": 1, "tip": tip, "spread": -3.}
    index = {"games": [{"espn": "1", "as_of": iso(AT - minutes(50)), "lineups": False}]}
    assert not nba.due([game], index, AT, None)
    assert [j.kind[:4] for j in nba.due([game], index, AT, None, {"1": [change()]})] == ["news"]
    assert not nba.due([game], index, tip - minutes(3), lambda g: False, {"1": [change()]}), "too late to publish"


def test_a_waiting_run_wakes_for_news_and_goes_on_waiting():
    clock, runs, tip = [AT], [], AT + timedelta(hours=2)
    row = {"espn": "1", "as_of": iso(AT - minutes(50)), "lineups": False}
    def work(jobs):
        runs.append((clock[0], jobs[0].kind[:4]))
        row["as_of"], row["lineups"] = iso(clock[0]), jobs[0].kind == "lineups"
        return [{"espn": "1"}]
    def news(at):
        return {"1": [change(seen=AT + minutes(25))]} if at >= AT + minutes(25) > utc(row["as_of"]) else {}
    assert nba.loop(320, work, lambda at: ([{"game_id": 1, "tip": tip, "spread": -3.}], {"games": [row]}), lambda g: True, lambda: clock[0], lambda s: clock.__setitem__(0, clock[0] + timedelta(seconds=s)), news=news) is False
    assert [k for _, k in runs] == ["news", "line"] and runs[0][0] <= AT + minutes(35)


def record(site, old, new, log, league="nfl"):
    folder, home, row = site(old, log, league)
    fresh = folder.parent / "fresh"; fresh.mkdir(exist_ok=True)
    (fresh / "g.json").write_text(json.dumps(new))
    row = {**row, "kickoff": "2099-01-01T00:00:00Z"}
    effects.record(league, [row], fresh, folder, home)
    f = folder / "g.updates.json"
    return row, json.loads(f.read_text()) if f.exists() else None, folder


def test_the_projection_from_before_is_kept_and_never_changes(site):
    old, new = main([STAR, MATE], AT - minutes(60)), main([player("00-2", "Mate", RECY=62.)], AT + minutes(5), [("Star Man", {})])
    row, doc, folder = record(site, old, new, [change()])
    [u] = doc["updates"]
    assert row["updates"] == "g.updates.json" and u["why"][0]["id"] == "77-out" and u["before_at"] == old["meta"]["as_of"]
    assert ["00-2", "Mate", "CIN", "RECY", 40., 62.] in u["players"] and ["00-1", "Star Man Jr.", "CIN", "RECY", 80., 0.] in u["players"]
    # He is back later: a second update, the same baseline.
    row, again, _ = record(site, new, main([STAR, MATE], AT + minutes(70)), [change(), change(to="active", was="out", seen=AT + minutes(60))])
    assert len(again["updates"]) == 2 and again["baseline"] == doc["baseline"] and again["baseline"]["players"]["00-1"]["stats"] == {"RECY": 80.}


def test_a_run_without_news_adds_nothing(site):
    row, doc, _ = record(site, main([STAR], AT - minutes(60)), main([player("00-1", "Star Man", RECY=90.)], AT), [])
    assert doc is None and "updates" not in row


def test_a_report_the_projection_did_not_take_is_not_a_reason(site):
    row, doc, _ = record(site, main([STAR, MATE], AT - minutes(60)), main([STAR, MATE], AT + minutes(5)), [change()])
    assert doc is None


def test_an_absence_read_before_the_collector_saw_it_is_a_reason_too(site):
    _, doc, _ = record(site, main([STAR, MATE], AT - minutes(60)), main([MATE], AT, [("Star Man Jr.", {})]), [])
    assert doc["updates"][0]["why"][0]["to"] == "out"


def test_a_fault_never_stops_publishing(site, capsys):
    folder, home, row = site(main([STAR], AT), [])
    effects.record("nfl", [{**row, "kickoff": "2099-01-01T00:00:00Z"}], folder / "nowhere", folder, home)
    assert "::warning" in capsys.readouterr().out


def test_scenarios_only_count_the_sims():
    import numpy as np
    from sim.export import scenarios
    on = np.arange(1000) % 2 == 0
    all_on = np.ones(1000, bool)
    a = {**player("a", "Doubt", p=.5, RECY=60.), "status": "Questionable"}
    b = {**player("b", "Mate", RECY=50.)}
    c = {**player("c", "Other side", "away", RECY=50.)}
    raw = {"a": {"RECY": on * 60.}, "b": {"RECY": np.where(on, 40., 60.)}, "c": {"RECY": np.where(on, 40., 60.)}}
    [s] = scenarios.build([a, b, c], {"a": on, "b": all_on, "c": all_on}, raw, {"a"})
    assert s["players"] == [["a", "Doubt", "RECY", 60., 0], ["b", "Mate", "RECY", 40., 60.]]
    assert scenarios.build([{**a, "p_play": 1.}, b], {"a": all_on, "b": all_on}, raw, {"a"}) == []
    assert scenarios.build([{**a, "status": None}, b], {"a": on, "b": all_on}, raw, {"a"}) == [], "a healthy player is not in doubt"


def test_lines_from_before_the_news_are_left_out(site):
    folder, home, row = site(main([STAR, MATE], AT - minutes(60)), [change(seen=AT - minutes(30))])
    (folder / "index.json").write_text(json.dumps({"games": [row]}))
    old = lambda read, at=AT, espn=1: changes.outdated("nfl", espn, folder, at, read, home)
    assert old(AT - minutes(40)) == {"home"}
    assert old(AT - minutes(20)) == set(), "read after the news"
    assert old(AT - minutes(40), AT - minutes(35)) == set(), "that would be looking ahead"
    assert old(AT - minutes(40), espn=2) == set()


def test_the_page_is_told_when_lines_were_left_out():
    lined = {**MATE, "stats": {"RECY": {"mean": 40., "line": {"value": 38.5}}}}
    assert effects.unlined(main([STAR, lined], AT), main([MATE], AT)) == ["CIN"]
    assert effects.unlined(main([STAR, lined], AT), main([lined], AT)) == []


def test_an_nfl_report_only_touches_the_next_game(site):
    folder, home, row = site(main([STAR, MATE], AT - minutes(60)), [change()])
    later = {**row, "espn": "2", "kickoff": "2027-01-03T18:00:00Z"}
    assert list(changes.pending("nfl", [later, row], folder, AT, home)) == ["1"]


def test_a_note_about_tonight_asks_for_a_run_even_when_the_status_stays(site):
    note = lambda to, was, day="2026-12-27", seen=AT: {"schema": 1, "players": {"77": {"name": "Star Man", "team": "CIN", "pos": "C", "status": "Out", "level": "out", "injury": "knee", "url": None, "note": {"to": to, "day": day, "from": was, "seen": iso(seen)}}}}
    away = main([MATE], AT - minutes(60), [("Star Man", {"minutes": 33.})])
    def ask(file, doc, league="nba"):
        folder, home, row = site(file, [], league)
        (home / f"{league}.json").write_text(json.dumps(doc))
        return changes.pending(league, [row], folder, AT, home)
    assert [(c["from"], c["to"]) for c in ask(away, note("questionable", "out"))["1"]] == [("out", "questionable")]
    star = {**STAR, "minutes": {"projected": 33}}
    assert [c["to"] for c in ask(main([{**star, "p_play": .1}], AT - minutes(60)), note("out", "questionable"))["1"]] == ["out"]
    # Another day's game, a note the run has seen, one that changed nothing, and the NFL.
    assert not ask(away, note("questionable", "out", "2026-12-28")) and not ask(away, note("questionable", "out", seen=AT - minutes(61)))
    assert not ask(away, note("out", "out")) and not ask(away, note("questionable", "out"), "nfl")


def test_a_benched_quarterback_is_not_called_out(site):
    qb = lambda i, name, p, yards: player(i, name, p=p, pos="QB", PASSY=yards)
    old, new = main([qb("1", "Old Arm", 1., 220.), qb("2", "New Arm", .11, 200.)], AT - minutes(60)), main([qb("1", "Old Arm", .11, 200.), qb("2", "New Arm", 1., 220.)], AT)
    _, doc, _ = record(site, old, new, [])
    assert {(c["name"], c["from"], c["to"]) for c in doc["updates"][0]["why"]} == {("Old Arm", "starting", "backup"), ("New Arm", "backup", "starting")}
    # One who is hurt is still out.
    hurt = main([qb("2", "New Arm", 1., 220.)], AT, [("Old Arm", {})])
    _, doc, _ = record(site, old, hurt, [])
    assert ("Old Arm", "active", "out") in {(c["name"], c["from"], c["to"]) for c in doc["updates"][-1]["why"]}


def test_a_doubtful_player_is_called_doubtful_not_out(site):
    """2026-12-27: a chance of 20% read as out, so Wembanyama was listed as out, and Embiid at 35% as available."""
    man = lambda p, status: {**player("7", "Star Man", p=p, pos="C"), "minutes": {"projected": 33}, "status": status}
    ask = lambda a, b, out=(): [(c["from"], c["to"]) for c in effects.seen_in_files(main([a] if a else [], AT - minutes(60), out if not a else ()), main([b] if b else [], AT, out if not b else ()))]
    gone = [("Star Man", {"minutes": 33.})]
    assert ask(man(.6, "Day-To-Day (knee)"), man(.2, "Doubtful (knee)")) == ask(man(.6, "Questionable"), man(.204, "Doubtful")) == [("questionable", "doubtful")]
    assert ask(None, man(.35, "Questionable (ankle)"), gone) == [("out", "questionable")]
    assert ask(man(.2, "Doubtful (knee)"), None, gone) == [("doubtful", "out")]
    assert ask(man(1., None), man(.55, "Questionable")) == [] and ask(man(.2, "Doubtful"), man(.204, "Doubtful")) == []
    # Listed as out but due back by this game: he is still among the players, with a chance.
    assert ask(man(1., None), man(.66, "Out (right hamstring)")) == [] and ask(man(1., None), man(.08, "Out (left hip)")) == [("active", "doubtful")]
    assert ask(man(1., None), man(0., "Out (left hip)")) == [("active", "out")]


def test_a_run_made_right_after_the_news_gets_one_more(site):
    out = main([MATE], AT, [("Star Man", {"minutes": 30})])
    def again(seen, at, **k):
        folder, home, row = site(out, [change(seen=seen, **k)], "nba")
        return list(changes.safe("nba", [row], folder, at, home))
    assert again(AT - minutes(1), AT + minutes(10)) == ["1"]
    assert not again(AT - minutes(1), AT + minutes(9)), "not before the books had their time"
    assert not again(AT - minutes(6), AT + minutes(10)), "the run came late enough, as the second one will"
    assert not again(AT - minutes(1), utc(KICK)), "the game has begun"
    assert not again(AT - minutes(1), AT + minutes(10), was="active", to="questionable"), "a doubt moves little"
    folder, home, row = site(out, [change(seen=AT - minutes(1))])
    assert not changes.safe("nfl", [row], folder, AT + minutes(10), home), "an NFL run buys prices"


def test_a_waiting_run_hears_of_its_own_league_only(tmp_path):
    def git(*command, cwd=tmp_path / "far"):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@x", *command], cwd=cwd, check=True, capture_output=True)

    def push(file, text):
        (tmp_path / "far/data/news" / file).write_text(text)
        git("add", "."); git("commit", "-qm", "x")
    notes = lambda to, **more: json.dumps({"players": {"7": {"note": {"day": "2026-12-27", "to": to, "seen": "x"}}, "8": {}}, **more})
    (tmp_path / "far/data/news/log").mkdir(parents=True)
    git("init", "-qb", "main")
    push("log/nba-2026-12.jsonl", "1\n"); push("log/nfl-2026-12.jsonl", "1\n"); push("nba.json", notes("questionable"))
    git("clone", "-q", str(tmp_path / "far"), str(tmp_path / "near"), cwd=tmp_path)
    nba_news, nfl_news = (changes.Arrivals(lg, tmp_path / "near") for lg in ("nba", "nfl"))
    assert not nba_news(), "nothing was read yet"
    nba_news.mark(); nfl_news.mark()
    push("nba.json", notes("questionable", items=["a headline"]))
    assert not nba_news() and not nfl_news()
    push("nba.json", notes("out"))
    assert nba_news() and not nfl_news(), "a note about tonight counts"
    push("log/nfl-2026-12.jsonl", "1\n2\n")
    assert nfl_news() and nfl_news(), "until the run has read it"
    git("reset", "-q", "--hard", "origin/main", cwd=tmp_path / "near")
    nba_news.mark()
    assert not nba_news()
    (tmp_path / "far").rename(tmp_path / "gone")
    assert not nba_news(), "git can't be reached"


def test_a_first_report_runs_a_game_made_before_it_once(tmp_path):
    row = {"espn": 1, "file": "g.json", "as_of": iso(AT - minutes(60)), "kickoff": KICK, "home": {"abbr": "CIN"}, "away": {"abbr": "BAL"}}
    save = lambda told: (tmp_path / "nba-report.json").write_text(json.dumps({"told": told}))
    assert changes.posted([row], AT, tmp_path) == {}, "no report"
    save({"2026-12-27": {"CIN": iso(AT - minutes(2))}, "2026-12-28": {"BAL": iso(AT - minutes(1))}})
    assert changes.posted([row], AT, tmp_path) == {"1": [{"team": "CIN", "seen": iso(AT - minutes(2))}]}
    assert "1" in changes.safe("nba", [row], tmp_path, AT, tmp_path) and not changes.safe("nfl", [row], tmp_path, AT, tmp_path)
    assert not changes.posted([row], AT - minutes(3), tmp_path), "that would be looking ahead"
    assert not changes.posted([{**row, "as_of": iso(AT - minutes(1))}], AT + minutes(30), tmp_path), "it knew"
    assert not changes.posted([row], utc(KICK), tmp_path), "it has begun"
    save({"2026-12-27": {"CIN": iso(AT)}})
    assert not changes.posted([{**row, "as_of": iso(AT - minutes(5))}], AT, tmp_path), "just made: it waits for SPACING"
    (tmp_path / "nba-report.json").write_text("half a fi")
    assert not changes.posted([row], AT, tmp_path)
    for bad in ([1], {"2026-12-27": ["CIN"]}, {"2026-12-27": {"CIN": "soon"}}, "x"):
        save(bad)
        assert changes.safe("nba", [row], tmp_path, AT, tmp_path) == {}
