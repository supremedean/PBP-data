import json
from datetime import datetime, timedelta, timezone

import numpy as np
import polars as pl
import pytest

from sim.ingest.build import club_reports, without_repeats
from sim.ingest.ids import IdMap
from sim.ingest.store import AS_OF, Store
from sim.models import midweek as mw
from sim.snapshot import snapshot_injuries
from sim import snapshot

UTC = timezone.utc
KICK = datetime(2026, 11, 8, 18, tzinfo=UTC)                        # a Sunday
WED, THU, SAT = (datetime(2026, 11, d, 1, tzinfo=UTC) for d in (5, 6, 7))    # 8 pm Eastern the day before
DNP, LP, FP = (k for v in ("DNP", "LP", "FP") for k, x in mw.SHORT.items() if x == v)


def setup(reports, status="none"):
    """reports: [(player, practice status, injury, seen, estimated)] for a team with players a and b, both in the last game."""
    side = {"game_id": "g", "team": "A"}
    inj = pl.DataFrame([{**side, "gsis_id": p, "practice_status": s, "report_primary_injury": i, "as_of_estimated": e, "as_of": t} for p, s, i, t, e in reports],
                       schema={"game_id": pl.String, "team": pl.String, "gsis_id": pl.String, "practice_status": pl.String, "report_primary_injury": pl.String, "as_of_estimated": pl.Boolean, "as_of": AS_OF})
    sched = pl.DataFrame([{"game_id": "g", "home_team": "A", "away_team": "B", "home_rest": 7, "away_rest": 7, "as_of": KICK - timedelta(days=90)}]).with_columns(pl.col("as_of").cast(AS_OF))
    df = pl.DataFrame([{**side, "gsis_id": p, "group": "WR", "kickoff": KICK, "report": status, "played_game": False} for p in "ab"])
    last = pl.DataFrame([{**side, "gsis_id": p, "last_code": 3, "later": False} for p in "ab"])
    return lambda at: mw.chances(Store({"injuries": inj, "schedule": sched}).view(at), df, last, np.array([0.7, 0.7]))


def test_each_practice_day_moves_the_chance():
    out, back = (setup([("a", x, "Ankle", WED, False), ("a", y, "Ankle", THU, False)]) for x, y in ((DNP, DNP), (DNP, FP)))
    first, second = out(WED)[0], out(THU)[0]
    assert second < first < 0.7 and second < 0.45 and back(THU)[0] > 0.9
    assert out(THU)[1] == 0.7                                        # not on the report: not ours to say


def test_a_morning_copy_belongs_to_the_day_before():
    again = setup([("a", DNP, "Ankle", WED, False), ("a", DNP, "Ankle", WED + timedelta(hours=11), False)])
    assert again(WED + timedelta(hours=12))[0] == pytest.approx(again(WED)[0])


def test_what_leaves_the_chance_alone():
    assert setup([("a", DNP, None, WED, False)])(WED)[0] == 0.7      # no injury named, mostly a day off
    assert setup([("a", DNP, "Ankle", WED, True)])(WED)[0] == 0.7    # nobody knows when that was public
    assert setup([("a", DNP, "Ankle", WED, False)])(SAT)[0] == 0.7   # game statuses are out
    assert setup([("a", DNP, "Ankle", WED, False)], "out")(WED)[0] == 0.7
    assert setup([("a", DNP, "Ankle", THU, False)])(WED)[0] == 0.7   # not seen yet


def test_rest_and_injury_groups():
    assert mw.injury_group("Not injury related - resting player") == "rest" and mw.injury_group("right Hamstring") == "hamstring" and mw.injury_group("") is None
    assert setup([("a", DNP, "Not injury related - resting player", WED, False)])(WED)[0] > 0.9


def saved(tmp_path, monkeypatch, looks):
    """What the update job keeps from several looks at the file, as rows for setup(). looks: [(time, {player: (club, practice status)})]"""
    monkeypatch.setattr(snapshot, "espn_injuries", lambda: [])
    for at, file in looks:
        monkeypatch.setattr(snapshot, "nflverse_injuries", lambda season: ([["nflverse", p, 9, None, s, "Ankle", None] for p, (_, s) in file.items()], {p: c for p, (c, _) in file.items()}))
        snapshot_injuries(tmp_path, at)
    rows = [json.loads(x) for f in sorted((tmp_path / "data/sim/injuries").glob("*.jsonl")) for x in f.read_text().splitlines()]
    return [(p, s, i, datetime.fromisoformat(t.replace("Z", "+00:00")), False) for t, _, p, _, _, s, i, _ in rows]


def test_the_same_status_two_days_in_a_row_is_two_reports(tmp_path, monkeypatch):
    morning, next_ = (datetime(2026, 11, d, 12, tzinfo=UTC) for d in (5, 6))      # 7 am Eastern
    rows = saved(tmp_path, monkeypatch, [(morning, {"a": ("A", DNP), "b": ("A", LP), "z": ("Z", LP)}), (morning + timedelta(hours=4), {"a": ("A", DNP), "b": ("A", LP), "z": ("Z", LP)}),
                                         (next_, {"a": ("A", DNP), "b": ("A", LP), "z": ("Z", FP)}), (next_ + timedelta(hours=4), {"a": ("A", DNP), "b": ("A", LP), "z": ("Z", FP)})])
    assert len(rows) == 6                                             # once a day each, though no one at club A changed
    want = setup([(p, s, "Ankle", t, False) for t in (WED, THU) for p, s in (("a", DNP), ("b", LP))])(next_)
    assert setup(rows)(next_) == pytest.approx(want) and want[0] < setup(rows)(morning)[0]


def test_only_clubs_that_reported_again_count_in_the_evening(tmp_path, monkeypatch):
    evening = datetime(2026, 11, 5, 23, tzinfo=UTC)                   # Thursday 6 pm Eastern, club A's report is not in the file yet
    first = {"a": ("A", DNP), "y": ("Z", LP), "z": ("Z", LP)}
    rows = saved(tmp_path, monkeypatch, [(WED + timedelta(hours=11), first), (evening, {**first, "z": ("Z", FP)})])
    assert sorted(r[0] for r in rows) == ["a", "y", "y", "z", "z"]
    rows = saved(tmp_path, monkeypatch, [(evening + timedelta(hours=13), {**first, "z": ("Z", FP)})])
    assert sorted(r[0] for r in rows) == ["a", "a", "y", "y", "z", "z"]


def test_a_file_that_did_not_change_is_not_a_new_report(tmp_path, monkeypatch):
    file = {"a": ("A", DNP), "z": ("Z", LP)}
    assert len(saved(tmp_path, monkeypatch, [(datetime(2026, 11, d, 12, tzinfo=UTC), file) for d in (5, 6)])) == 2


def test_news_from_espn_is_no_practice_report():
    news = datetime(2026, 11, 5, 22, tzinfo=UTC)
    with_news = setup([("a", DNP, "Ankle", WED, False), ("b", LP, "Ankle", WED, False), ("b", LP, "Ankle", news, True)])
    assert with_news(news)[0] == pytest.approx(with_news(WED)[0]) and with_news(news)[1] == pytest.approx(with_news(WED)[1])


def test_club_reports_from_the_news_job(tmp_path):
    ids = object.__new__(IdMap)
    ids.names = {("WAS", "samsmith"): {"00-1"}, ("WAS", "johndoe"): {"00-2", "00-3"}}
    kicks = pl.DataFrame({"season": [2026], "week": [9], "team": ["WAS"], "game_id": ["g"], "kickoff": [KICK]}).cast({"season": pl.Int32, "week": pl.Int32})
    row = lambda name, practice: {"name": name, "pos": "WR", "injury": "", "practice": practice, "status": None}
    file = tmp_path / "nfl-report.json"
    assert club_reports(kicks, ids, file) is None
    file.write_text(json.dumps({"schema": 1, "season": 2026, "week": 9, "teams": {"WSH": [{"at": "2026-11-05T01:00:00.000Z", "rows": [row("Sam Smith Jr.", DNP), row("John Doe", LP)]},
                                                                                          {"at": "2026-11-06T01:00:00.000Z", "rows": [row("Sam Smith Jr.", LP)]}]}}))
    d = club_reports(kicks, ids, file)
    # Two players of that name: neither is guessed.
    assert d.select("game_id", "gsis_id", "practice_status", "report_primary_injury", "as_of").rows() == [("g", "00-1", DNP, None, WED), ("g", "00-1", LP, None, THU)]
    # A version that only fills in the injury is not another practice.
    page = json.loads(file.read_text())
    page["teams"]["WSH"].append({"at": "2026-11-06T21:00:00.000Z", "rows": [{**row("Sam Smith Jr.", LP), "injury": "Knee"}]})
    file.write_text(json.dumps(page))
    assert club_reports(kicks, ids, file).select("report_primary_injury", "as_of_estimated").rows() == [(None, False), (None, False), ("Knee", True)]
    file.write_text(json.dumps({"schema": 1, "season": 2026, "week": 10, "teams": {}}))
    assert len(club_reports(kicks, ids, file)) == 0


def test_a_newer_report_wins_over_the_file_without_times():
    now, evening = THU + timedelta(hours=1), THU
    schema = {"game_id": pl.String, "gsis_id": pl.String, "report_status": pl.String, "practice_status": pl.String, "as_of_estimated": pl.Boolean, "as_of": AS_OF}
    row = lambda p, practice, sure, at: {"game_id": "g", "gsis_id": p, "report_status": None, "practice_status": practice, "as_of_estimated": not sure, "as_of": at}
    file = pl.DataFrame([row("a", DNP, False, now), row("b", FP, False, now)], schema=schema)          # as new as can be, for want of a time
    saved_ = pl.DataFrame([row("a", LP, True, WED - timedelta(days=1)), row("a", DNP, True, WED), row("b", LP, True, WED)], schema=schema)
    page = pl.DataFrame([row("a", FP, True, evening), row("b", LP, True, evening)], schema=schema)
    d = pl.concat([without_repeats(file, saved_), saved_, page])
    said = dict(Store({"injuries": d}).view(now).latest("injuries", ["game_id", "gsis_id"]).select("gsis_id", "practice_status").iter_rows())
    assert said == {"a": FP, "b": FP}                                 # b's row in the file is news to us, so it is newer than the page
    late = saved_.with_columns(pl.lit(now + timedelta(hours=1)).cast(AS_OF).alias("as_of"))      # first saved after the fact
    assert without_repeats(file, late).equals(file)


def test_starting_quarterback_is_read_from_the_first_pass_play():
    """The games file can name last week's man. The play-by-play wins; a trick pass by a receiver and a game without plays change nothing."""
    from sim.ingest.build import real_starters
    gameday = pl.DataFrame({"game_id": ["g1", "g2"], "home_qb_id": ["stale", "h2"], "away_qb_id": ["a1", "a2"]})
    plays = pl.DataFrame({"game_id": ["g1"] * 4, "play_id": [1.0, 2.0, 3.0, 4.0], "home_team": ["H"] * 4, "away_team": ["A"] * 4, "posteam": ["H", "H", "A", "H"],
                          "passer_player_id": ["wr", "real", "a1", "late"], "pass": [1, 0, 1, 1], "sack": [0, 1, 0, 0]})
    rosters = pl.DataFrame({"game_id": ["g1"] * 5, "gsis_id": ["stale", "real", "late", "a1", "wr"], "position": ["QB", "QB", "QB", "QB", "WR"]})
    out = {r["game_id"]: r for r in real_starters(gameday, plays, rosters).to_dicts()}
    assert out["g1"]["home_qb_id"] == "real" and out["g1"]["away_qb_id"] == "a1"
    assert out["g2"]["home_qb_id"] == "h2" and out["g2"]["away_qb_id"] == "a2"
