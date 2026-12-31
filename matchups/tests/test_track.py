import json

import pytest

from matchups import track
from picks.grade import Truth
from picks.save import COLUMNS
from sim.timeutil import utc

START, BEFORE, AFTER = "2026-12-27T18:00:00Z", utc("2026-12-27T17:00:00Z"), utc("2026-12-28T14:00:00Z")


def said(who, stat, score, avg=20., change=None, game="g1"):
    change = (score - 50) / 200 if change is None else change
    return {"game": game, "id": who, "name": who.upper(), "team": "home", "pos": "G", "stat": stat, "p_play": 1, "avg": avg, "vs": round(avg * (1 + change), 2), "change": change, "score": score, "confidence": "High", "why": [], "against": []}


def page(rows, as_of="2026-12-27T16:59:00Z"):
    return {"as_of": as_of, "games": [{"game": g, "kickoff": START} for g in sorted({r["game"] for r in rows})], "rows": rows}


def prop(who, stat, line, side="over", price=-110, other=-110):
    return [{**dict.fromkeys(COLUMNS), "id": f"prop|{who}|{stat}", "kind": "prop", "side": side, "line": line, "price": price, "other": other, "first": ["", line - 1, .5, None, None, side]}[k] for k in COLUMNS]


def picks_file(home, rows, game="g1"):
    f = home / "nba" / "2027-wk10" / f"{game}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"game": game, "kickoff": START, "as_of": "2026-12-27T16:58:00Z", "saved": "2026-12-27T16:58:30Z", "how": "live", "columns": COLUMNS, "rows": rows}))


def test_a_game_is_rewritten_until_it_starts_and_never_after(tmp_path):
    f = tmp_path / "games" / "nba" / "g1.json"
    assert track.save("nba", page([said("a", "PTS", 90)]), BEFORE, tmp_path) == ["g1"]
    assert track.save("nba", page([said("a", "PTS", 80)]), BEFORE, tmp_path) == ["g1"]
    kept = f.read_text()
    assert json.loads(kept)["rows"][0][5] == 80
    assert track.save("nba", page([said("a", "PTS", 10)]), utc(START), tmp_path) == []
    # A list made after the start is refused, whatever the clock of the run says.
    assert track.save("nba", page([said("a", "PTS", 10)], START), BEFORE, tmp_path) == [] and f.read_text() == kept


def test_nightmares_are_graded_as_overs_and_traps_as_unders(tmp_path):
    track.save("nba", page([said("a", "PTS", 90), said("a", "PRA", 70, 30.), said("b", "REB", 10, 10.), said("c", "AST", 52), said("d", "PTS", 95), said("e", "BLK", 88, 1.), said("f", "PTS", 85)]), BEFORE, tmp_path)
    # The picks can lean the other way, so the over's price has to come from the right side.
    picks_file(tmp_path / "picks", [prop("a", "PTS", 21.5, "under", -120, 100), prop("a", "PRA", 33.5), prop("b", "REB", 9.5), prop("c", "AST", 20.5), prop("d", "PTS", 15.5), prop("f", "PTS", 25)])
    truth = {"g1": Truth(100, 90, {("a", "PTS"): 24, ("a", "PRA"): 30, ("b", "REB"): 11, ("c", "AST"): 25, ("e", "BLK"): 2, ("f", "PTS"): 25}, set("abcef")), "unknown": Truth(1, 0, {}, set())}
    assert track.update("nba", truth, AFTER, tmp_path, tmp_path / "picks") == ["g1"]
    rows = {(r["id"], r["stat"]): r for r in track.read(tmp_path, "nba")}
    assert [rows[k]["result"] for k in (("a", "PTS"), ("a", "PRA"), ("b", "REB"), ("d", "PTS"), ("e", "BLK"), ("f", "PTS"))] == ["over", "under", "over", "void", None, "push"]
    assert (rows["a", "PTS"]["over"], rows["a", "PTS"]["under"], rows["a", "PTS"]["first_line"]) == (100, -120, 20.5)
    d = json.loads((tmp_path / "results" / "nba" / "record.json").read_text())
    up, down = d["lists"]["nightmares"], d["lists"]["traps"]
    assert up["top"]["record"] == [1, 0, 1] and up["top"]["void"] == 1 and up["top"]["n"] == 3   # his PRA is not counted again
    assert up["all"]["record"] == [1, 1, 1] and down["top"]["record"] == [0, 1, 0]
    assert up["top"]["money"] == {"n": 2, "got": .5, "range": None}                               # 1 won at +100, and a push
    assert up["top"]["edge"]["book"] == pytest.approx(.5 / (.5 + 120 / 220), abs=1e-3)
    assert d["rest"]["over"]["record"] == [1, 0, 0] and d["games"] == 1


def test_grading_twice_adds_nothing_and_takes_corrections(tmp_path):
    track.save("nba", page([said("a", "PTS", 90)]), BEFORE, tmp_path)
    picks_file(tmp_path / "picks", [prop("a", "PTS", 21.5)])
    grade = lambda points: track.update("nba", {"g1": Truth(1, 0, {("a", "PTS"): points}, {"a"})}, AFTER, tmp_path, tmp_path / "picks")
    grade(22)
    before = (tmp_path / "results/nba/2027-wk10.csv").read_text()
    grade(22)
    assert (tmp_path / "results/nba/2027-wk10.csv").read_text() == before
    grade(21)
    assert [r["result"] for r in track.read(tmp_path, "nba")] == ["under"]


def test_a_small_change_or_a_market_without_a_line_is_not_on_the_list():
    rows = [said("a", "PTS", 90, change=.02), said("b", "TGT", 95), said("b", "RUSHY", 80), said("c", "PTS", 55)]
    assert [track.side(r) for r in rows] == [None, "over", "over", None]
    assert [r["stat"] for r in track.top([r for r in rows if track.side(r)])] == ["RUSHY"]


def test_a_failure_never_stops_the_picks(monkeypatch, capsys):
    monkeypatch.setattr(track, "update", lambda *a: 1 / 0)
    assert track.publish("nba", {}, AFTER) == [] and "::error" in capsys.readouterr().out


def test_trap_unders_takes_one_bet_a_player_and_only_later_games():
    row = lambda who, stat, score, result="under", pos="RB", game="g", kickoff="2027-01-03T18:00:00Z": {"game": game, "kickoff": kickoff, "id": who, "pos": pos, "stat": stat, "score": score, "result": result, "line": 50.5, "under": -110, "over": -110, "book_over": .5, "avg": 50., "vs": 45., "actual": 40.}
    rows = [row("a", "RUSH", 10), row("a", "RUSHY", 10, "over"), row("b", "ATT", 25, pos="QB"), row("b", "CMP", 26, pos="QB"), row("c", "RUSHY", 5, pos="QB"), row("d", "RUSHY", 8, "push"), row("d", "RUSH", 20), row("e", "RUSHY", 8, "void"),
            row("f", "RUSHY", 5, kickoff="2026-12-28T18:00:00Z"), row("g", "TGT", 5)]
    d = track.trap_unders(rows)
    assert d["record"] == [1, 1, 0] and d["state"] == "running"   # a's yards, by the order of markets, and b's attempts
    many = lambda wins, n, price=-110: [{**row(f"p{i:03}", "RUSHY", 20, "under" if i < wins else "over"), "under": price} for i in range(n)]
    assert track.trap_unders(many(174, 300))["state"] == "passed" and track.trap_unders(many(173, 300))["state"] == "failed" and track.trap_unders(many(174, 300, -200))["state"] == "failed"
    assert track.trap_unders(many(79, 150))["state"] == "stopped" and track.trap_unders(many(80, 150))["state"] == "running" and track.trap_unders(many(174, 400))["money"]["n"] == 300


def test_new_nba_scores_are_also_counted_apart():
    rows = [{**said("a", "PTS", 90, game=g), "kickoff": k, "result": "over", "line": 19.5, "over": -110, "under": -110, "book_over": .5, "actual": 25.} for g, k in (("old", "2026-12-28T00:00:00Z"), ("new", "2027-01-01T00:00:00Z"))]
    d = track.record("nba", rows, AFTER)
    assert d["games"] == 2 and d["since"]["games"] == 1 and "trap_unders" not in d
    assert "since" not in track.record("nfl", rows, AFTER)
