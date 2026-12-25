"""The first-touchdown label: made-up plays for each trap, then real games and every stored label."""
import csv
from pathlib import Path

import polars as pl
import pytest

from firsttd import labels as lb
from sim.ingest import nflverse

BASE = {"game_id": "G", "play_id": 0.0, "order_sequence": 0.0, "qtr": 1.0, "time": "10:00", "game_seconds_remaining": 3300.0, "home_team": "HOM", "away_team": "AWY", "posteam": "HOM", "play_type": "run", "touchdown": 0.0,
        "td_team": None, "td_player_id": None, "td_player_name": None, "pass_touchdown": 0.0, "rush_touchdown": 0.0, "pass": 0.0, "rush": 1.0, "yardline_100": 5.0, "two_point_attempt": 0.0, "play_deleted": 0.0,
        "time_of_day": None, "desc": "", "total_home_score": 0.0, "total_away_score": 0.0}
SCHEMA = {k: pl.String if isinstance(v, str) or v is None else pl.Float64 for k, v in BASE.items()}


def plays(*rows):
    return pl.DataFrame([{**BASE, "play_id": float(10 * (i + 1)), "order_sequence": float(10 * (i + 1)), **r} for i, r in enumerate(rows)], schema=SCHEMA)


def rush(who="A.Runner", team="HOM", **kw):
    return {"touchdown": 1.0, "rush_touchdown": 1.0, "td_team": team, "posteam": team, "td_player_name": who, "td_player_id": who, **kw}


def first(*rows):
    return lb.first_touchdowns(plays(*rows)).row(0, named=True)


def test_touchdown_wiped_out_by_a_penalty_is_skipped():
    gone = {"play_type": "no_play", "desc": "26-A.Runner up the middle for 5 yards, TOUCHDOWN NULLIFIED by Penalty. PENALTY on HOM-70, Offensive Holding - No Play."}
    assert first(gone, rush("B.Second"))["td_player_name"] == "B.Second"
    # Even if a source left the touchdown flag on.
    assert first({**rush(), **gone}, rush("B.Second"))["td_player_name"] == "B.Second"


def test_touchdown_overturned_on_review_is_skipped():
    back = {"touchdown": 0.0, "desc": "A.Runner for 5 yards, TOUCHDOWN. The Replay Official reviewed the runner broke the plane ruling, and the play was REVERSED. A.Runner to AWY 1 for 4 yards."}
    assert first(back, rush("B.Second", "AWY"))["td_team"] == "AWY"


def test_defense_and_special_teams():
    pick = {"touchdown": 1.0, "td_team": "AWY", "play_type": "pass", "pass": 1.0, "rush": 0.0, "td_player_name": "C.Corner"}
    assert (lambda r: (r["unit"], r["kind"], r["td_team"]))(first(pick, rush())) == ("defense", "return", "AWY")
    kick = {"touchdown": 1.0, "td_team": "HOM", "posteam": "HOM", "play_type": "kickoff", "rush": 0.0, "td_player_name": "R.Returner"}
    assert first(kick)["unit"] == "special"
    blocked = {"touchdown": 1.0, "td_team": "AWY", "posteam": "HOM", "play_type": "punt", "rush": 0.0, "td_player_name": "S.Gunner"}
    assert first(blocked)["unit"] == "special"


def test_fumble_recovered_in_the_end_zone():
    own = {"touchdown": 1.0, "td_team": "HOM", "td_player_name": "T.Mate"}
    r = first(own)
    assert (r["unit"], r["kind"], r["direct"], r["td_player_name"]) == ("offense", "rush", False, "T.Mate")
    other = {"touchdown": 1.0, "td_team": "AWY", "td_player_name": "L.Backer"}
    assert first(other)["unit"] == "defense"


def test_lateral_goes_to_the_player_who_scored():
    r = first({"touchdown": 1.0, "pass_touchdown": 1.0, "pass": 1.0, "rush": 0.0, "play_type": "pass", "td_team": "HOM", "td_player_name": "L.Taker", "desc": "Q.Back pass short to R.Catcher to AWY 10. Lateral to L.Taker for 10 yards, TOUCHDOWN."})
    assert (r["td_player_name"], r["unit"], r["kind"]) == ("L.Taker", "offense", "pass")


def test_returned_two_point_try_is_not_a_touchdown():
    returned = {"play_type": "pass", "pass": 1.0, "two_point_attempt": 1.0, "td_team": "AWY", "touchdown": 1.0, "td_player_name": "D.Back"}
    kicked = {"play_type": "extra_point", "td_team": "AWY", "touchdown": 1.0, "td_player_name": "D.Back"}
    assert first(returned)["unit"] == "none" and first(kicked)["unit"] == "none"


def test_overtime_touchdown_counts():
    r = first({}, rush(qtr=5.0, time="04:00"))
    assert (r["unit"], r["qtr"]) == ("offense", 5.0)


def test_game_with_no_touchdown():
    r = first({}, {"play_type": "field_goal"})
    assert (r["unit"], r["td_team"]) == ("none", None)


def test_plays_listed_out_of_order():
    late, early = rush("L.Late", play_id=50.0, order_sequence=900.0), rush("E.Early", play_id=700.0, order_sequence=100.0)
    assert first(late, early)["td_player_name"] == "E.Early"
    # Wall-clock time says otherwise and is ignored.
    late["time_of_day"], early["time_of_day"] = "2026-09-13T17:00:00Z", "2026-09-13T18:00:00Z"
    assert first(late, early)["td_player_name"] == "E.Early"


def test_comparison_finds_differences():
    label = {"unit": "offense", "td_team": "HOM", "home_team": "HOM", "away_team": "AWY", "qtr": 1.0, "time": "10:00", "td_player_name": "A.St. Brown"}
    good = {"team": "HOM", "q": 1, "clock": "9:55", "text": "Amon-Ra St. Brown 5 Yd pass from Jared Goff (Kick)"}
    assert lb.compare_espn(label, good) == []
    assert lb.compare_espn(label, {**good, "team": "AWY", "q": 2, "clock": "1:00"}) == ["team", "quarter", "clock"]
    # The passer's name is in the text too, so only the part before the yardage counts.
    assert lb.compare_espn({**label, "td_player_name": "J.Goff"}, good) == ["scorer"]
    assert lb.compare_espn(label, None) and lb.compare_espn({**label, "unit": "none"}, good)


def test_play_log_reader_uses_the_score():
    log = [["t0", 1, "10:00", "A.Runner for 5 yards, TOUCHDOWN NULLIFIED by Penalty", 0, 0], ["t1", 1, "9:00", "K.Icker 30 yard field goal is GOOD", 0, 3], ["t2", 1, "5:00", "B.Second left end for 1 yard, TOUCHDOWN.", 6, 3]]
    f = lb.log_first(log)
    assert (f["wall"], f["side"]) == ("t2", "away")


# Real plays, one per trap: checked by reading the play text.
REAL = {
    "2025_09_CHI_CIN": ("special", "CIN", "C.Jones"), "2021_15_NO_TB": ("none", None, None), "2023_04_WAS_PHI": ("offense", "WAS", None),
    "2016_16_SD_CLE": ("offense", "LAC", "A.Gates"), "2018_04_CLE_OAK": ("defense", "LV", "G.Conley"),
}


@pytest.mark.parametrize("game", REAL)
def test_real_games(game):
    season = int(game[:4])
    if not nflverse.path("pbp", season).exists():
        pytest.skip("no local play-by-play")
    r = lb.first_touchdowns(nflverse.read("pbp", season, lb.COLUMNS).filter(pl.col("game_id") == game)).row(0, named=True)
    unit, team, who = REAL[game]
    assert (r["unit"], r["td_team"]) == (unit, team) and (who is None or r["td_player_name"] == who)


def test_every_stored_label_is_agreed_or_settled():
    files = sorted(lb.OUT.glob("20*.csv"))
    rows = [r for f in files for r in csv.DictReader(f.open(encoding="utf-8"))]
    assert len(files) >= 11 and len(rows) > 2900
    assert {r["status"] for r in rows} <= {"agreed", "settled", "waiting for play-by-play"}
    assert all(f.stat().st_size < 100_000 for f in files)
    assert Path(lb.SETTLED).exists()


def test_the_command_runs_from_start_to_finish(monkeypatch, tmp_path):
    """The daily job runs this command. It once crashed on a missing import that no other test could see."""
    games = pl.DataFrame({"game_id": ["G"], "season": [2025], "week": [1], "game_type": ["REG"], "espn": ["1"], "gameday": ["2025-09-07"], "home_score": [7]})
    snap = plays({"touchdown": 1.0, "rush_touchdown": 1.0, "td_team": "HOM", "td_player_id": "00-1", "td_player_name": "A.Back"})
    read = lambda name, *a: games if name == "games" else snap
    monkeypatch.setattr(lb.nflverse, "read", read)
    monkeypatch.setattr(lb, "download", lambda lo, hi: None)
    monkeypatch.setattr(lb.espn, "summaries", lambda ids: {})
    monkeypatch.setattr(lb, "OUT", tmp_path)
    monkeypatch.setattr("sys.argv", ["labels", "--seasons", "2025-2025"])
    lb.main()
    row = next(csv.DictReader(open(tmp_path / "2025.csv", encoding="utf-8")))
    assert row["td_player_id"] == "00-1" and row["unit"] == "offense" and row["status"] == "unchecked"
