import json

import pytest
from datetime import datetime, timedelta, timezone

from sim import lineups
from sim.timeutil import utc

AT = utc("2026-12-27T19:40Z")
ROW = {"espn": "1", "kickoff": "2026-12-27T21:05:00Z", "file": "g.json", "home": {"abbr": "LV", "name": "Las Vegas Raiders"}, "away": {"abbr": "TEN", "name": "Tennessee Titans"}}


def player(name, p_play=1.0, team="away", pos="WR", id="1"):
    return {"id": id, "name": name, "team": team, "pos": pos, "p_play": p_play}


def game(*players, as_of="2026-12-27T19:35:00Z", out=()):
    return {"meta": {"as_of": as_of, "out": list(out)}, "players": list(players)}


def entry(status, at="2026-12-27T17:00Z", note=None, name="Drake London", back=None):
    return {"name": name, "team": "Tennessee Titans", "status": status, "at": at, "note": note, "back": back}


def test_a_ruled_out_player_still_projected_is_reported():
    found = lambda e, p=1.0, **g: lineups.injured(game(**g), [(player("Drake London", p), e)], "2026-12-27", AT, notes=False)
    assert found(entry("out")) == ["Drake London is out but projected (100% to play)"]
    assert found(entry("injured reserve"))
    assert not found(entry("out"), .1)
    assert not found(entry("questionable"), .6)
    assert found(entry("doubtful"), .9)
    # A note about a teammate's absence says nothing about a healthy player.
    teammate = entry("active", note="London starts after Irving was ruled out for Sunday's game.")
    assert not found(teammate)
    assert not lineups.injured(game(), [(player("Drake London"), teammate)], "2026-12-27", AT)


def test_fresh_news_gets_time_to_start_a_rerun():
    new = entry("out", at="2026-12-27T19:30Z")
    one = [(player("Drake London"), new)]
    assert not lineups.injured(game(as_of="2026-12-27T17:00:00Z"), one, "2026-12-27", AT)
    assert lineups.injured(game(as_of="2026-12-27T17:00:00Z"), one, "2026-12-27", utc("2026-12-27T20:05Z"))


def test_nba_note_for_the_day_overrules_the_status():
    note = entry("out", note="Embiid is questionable for Sunday's game.", at="2026-12-27T15:00Z")
    assert lineups.level(note, "2026-12-27") is None
    assert lineups.level(note, "2026-12-30") == "out"
    held = game(out=[{"name": "Joel Embiid", "status": "Out", "per_game": 33}])
    assert lineups.cleared(held, {1: {**note, "name": "Joel Embiid"}}, "2026-12-27", AT) == ["Joel Embiid may play but is projected as out"]


def test_the_listed_passer_must_be_the_quarterback():
    lines = [{"stat": "PASSY", "team": "TEN", "name": "Cam Ward"}]
    assert not lineups.nfl_passers(game(player("Cam Ward", .99, pos="QB")), ROW, lines, {})
    assert "Cam Ward" in lineups.nfl_passers(game(player("Will Levis", .99, pos="QB"), player("Cam Ward", .1, pos="QB")), ROW, lines, {})[0]


def test_only_names_new_since_the_last_game_count_as_inactive():
    def ask(url):
        if url.endswith("/schedule"):
            return {"events": [{"id": "0", "date": "2026-12-20T18:00Z"}]}
        if url.endswith("/teams/10/roster"):
            return {"athletes": [{"items": [{"id": "5", "displayName": "Old Scratch"}, {"id": "6", "displayName": "New Scratch"}]}]}
        if url.endswith("/roster"):
            if "/competitors/10/" not in url:
                return {"entries": []}
            gone = ["5"] if "/events/0/" in url else ["5", "6"]
            return {"entries": [{"playerId": i, "didNotPlay": True} for i in gone]}
        return {"competitors": [{"id": "20", "homeAway": "home"}, {"id": "10", "homeAway": "away"}]}

    found = lineups.nfl_inactives(game(player("Old Scratch"), player("New Scratch")), ROW, ask)
    assert found == ["New Scratch is on the official inactive list but projected (100% to play)"]


def test_one_finding_has_one_key_whatever_the_chances(tmp_path):
    for folder, rows in (("data/sim", [ROW]), ("data/sim-nba", [])):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "index.json").write_text(json.dumps({"games": rows}))
    (tmp_path / "data/props.json").write_text(json.dumps({"games": {}}))
    listed = {"injuries": [{"displayName": "Tennessee Titans", "injuries": [{"status": "Out", "date": "2026-12-27T10:00Z", "athlete": {"displayName": "Drake London", "links": [{"href": "https://x/id/9/y"}]}}]}]}

    def run(p_play):
        (tmp_path / "data/sim/g.json").write_text(json.dumps(game(player("Drake London", p_play), as_of="2026-12-27T17:00:00Z")))
        return lineups.problems(utc("2026-12-27T17:30Z"), tmp_path, lambda url: listed)

    # Hours ahead a rerun comes first, so nothing is said yet.
    assert not run(1.0)


def test_the_nbas_report_stops_false_alarms_and_raises_its_own():
    at, day = datetime(2026, 12, 27, 18, tzinfo=timezone.utc), "2026-12-27"
    player = lambda i, p: {"id": str(i), "name": f"P{i}", "team": "home", "pos": "G", "p_play": p}
    game = {"meta": {"as_of": "2026-12-27T16:00:00Z", "out": []}, "players": [player(1, .9), player(2, 1.), player(3, 1.), player(4, 1.), player(5, .2)]}
    hurt = {4: {"name": "P4", "at": "2026-12-27T17:20Z"}, 9: {"name": "P9", "at": None}}
    since = at - timedelta(hours=1)
    says = lambda status, when=since: {day: (status, "Knee", when, False, at)}
    report = {1: says("Available"), 2: says("Out"), 3: says("Out", at - timedelta(minutes=10)), 4: says("Out"), 5: says("Doubtful"), 9: says("Out"), 7: {"2026-12-28": ("Out", "Knee", since, False, at)}}
    notes = ["P1 is out but projected (90% to play)", "P9 may play but is projected as out", "P8 may play but is projected as out"]
    assert lineups.nba_report(game, notes, hurt, report, day, at) == ["P8 may play but is projected as out", "P2 is out in the NBA's report but projected (100% to play)"]
    assert lineups.nba_report(game, notes, hurt, {}, day, at) == notes


def test_an_old_or_missing_nba_report_is_told(tmp_path):
    at, path = utc("2026-12-27T18:00Z"), tmp_path / "r.json"
    assert "no usable copy" in lineups.report_stopped(path, at)
    path.write_text(json.dumps({"at": "2026-12-27T17:45:00Z"}))
    assert lineups.report_stopped(path, at) is None
    path.write_text(json.dumps({"at": "2026-12-27T14:00:00Z"}))
    assert "stopped updating" in lineups.report_stopped(path, at)


def test_a_rerun_is_asked_for_twice_at_most_and_only_then_reported(tmp_path, monkeypatch):
    row = {**ROW, "as_of": "2026-12-27T17:00:00Z"}
    for folder, rows in (("data/sim", [row]), ("data/sim-nba", [])):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "index.json").write_text(json.dumps({"games": rows}))
    (tmp_path / "data/props.json").write_text(json.dumps({"games": {}}))
    (tmp_path / "data/sim/g.json").write_text(json.dumps(game(player("Drake London"), as_of=row["as_of"])))
    listed = {"injuries": [{"displayName": "Tennessee Titans", "injuries": [{"status": "Out", "date": "2026-12-27T10:00Z", "athlete": {"displayName": "Drake London", "links": [{"href": "https://x/id/9/y"}]}}]}]}
    ask, key = lambda url: listed, "lineup 1 Drake London is out but projected"
    for attempt, when in enumerate(("2026-12-27T17:30Z", "2026-12-27T17:50Z")):
        at = utc(when)
        assert lineups.requests("nfl", at, tmp_path, ask) == {"1": [{"seen": row["as_of"]}]}, attempt
        assert not lineups.problems(at, tmp_path, ask)
        lineups.tried("nfl", [row], at, tmp_path)
        # A refused push resets the files and applies the change again, which must still count the try.
        written = (tmp_path / "data/sim" / lineups.LEDGER).read_text()
        (tmp_path / "data/sim" / lineups.LEDGER).write_text(json.dumps({"1": json.loads(written)["1"][:-1]}))
        lineups.tried("nfl", [row], at, tmp_path)
        assert (tmp_path / "data/sim" / lineups.LEDGER).read_text() == written
    at = utc("2026-12-27T18:10Z")
    assert not lineups.requests("nfl", at, tmp_path, ask)
    assert "after 2 reruns" in lineups.problems(at, tmp_path, ask)[key]


def test_no_rerun_right_after_a_run_and_a_late_finding_is_told_at_once(tmp_path):
    row = {**ROW, "as_of": "2026-12-27T20:30:00Z"}
    for folder, rows in (("data/sim", [row]), ("data/sim-nba", [])):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "index.json").write_text(json.dumps({"games": rows}))
    (tmp_path / "data/props.json").write_text(json.dumps({"games": {}}))
    (tmp_path / "data/sim/g.json").write_text(json.dumps(game(player("Drake London"), as_of=row["as_of"])))
    listed = {"injuries": [{"displayName": "Tennessee Titans", "injuries": [{"status": "Out", "date": "2026-12-27T10:00Z", "athlete": {"displayName": "Drake London", "links": [{"href": "https://x/id/9/y"}]}}]}]}
    at = utc("2026-12-27T20:35Z")
    assert not lineups.requests("nfl", at, tmp_path, lambda url: listed)
    assert "start is close" in lineups.problems(at, tmp_path, lambda url: listed)["lineup 1 Drake London is out but projected"]
    assert lineups.with_reruns("nfl", {"2": [{"seen": "x"}]}, utc("2026-12-27T18:00Z"), tmp_path / "nowhere") == {"2": [{"seen": "x"}]}


def test_a_hung_espn_cannot_hold_a_run_for_long(monkeypatch):
    calls = []
    monkeypatch.setattr(lineups, "get", lambda url, **how: calls.append(how) or b"{}")
    assert lineups.quick()("u") == {} and calls == [{"tries": 3, "timeout": 10}]
    with pytest.raises(TimeoutError):
        lineups.quick(-1)("u")
    assert len(calls) == 1
