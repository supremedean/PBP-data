"""The "Who's out" part of a game file: counted from public data only, and never mixing up the kinds of games."""
from datetime import datetime, timedelta

import polars as pl
import pytest

from sim.export import out
from sim.ingest.store import AS_OF, Store
from sim.timeutil import UTC

KICK = [datetime(2026, 9, 13, 17, tzinfo=UTC) + timedelta(days=7 * i) for i in range(7)]
SHARES = {"star": [.9, .9, .2, .9, 0, 0], "mate": [.5] * 6, "tackle": [1.0] * 6, "gone": [0] * 6}   # the third game: hurt early
TARGETS = {"star": [8, 9, 1, 10, 0, 0], "mate": [2, 3, 5, 4, 8, 10]}


def table(rows, **types):
    return pl.DataFrame(rows, schema={**{k: pl.String for k in rows[0]}, **types}, infer_schema_length=None) if rows else pl.DataFrame(schema=types)


def store(status="ACT", report="Out"):
    """Six finished games and one to come for club X. The star misses games five and six, both with a backup quarterback in the last."""
    g, base = [f"g{i}" for i in range(7)], {"season": pl.Int32, "week": pl.Int32, "as_of": AS_OF, "kickoff": AS_OF}
    results = [{"game_id": g[i], "season": 2026, "week": i + 1, "kickoff": KICK[i], "home_team": "X" if i % 2 else "Y", "away_team": "Y" if i % 2 else "X", "home_score": 30 if i % 2 else 10, "away_score": 10 if i % 2 else 20, "as_of": KICK[i] + timedelta(hours=12)} for i in range(6)]
    gameday = [{"game_id": g[i], "home_qb_id": "backup" if i == 5 else "q", "away_qb_id": "q", "as_of": KICK[i]} for i in range(6)]
    snaps = [{"game_id": g[i], "team": "X", "gsis_id": p, "name": p, "position": "T" if p == "tackle" else "WR", "offense_snaps": int(60 * v[i]), "offense_pct": v[i], "defense_pct": 0.0, "kickoff": KICK[i], "as_of": KICK[i] + timedelta(hours=36)} for p, v in SHARES.items() for i in range(6) if v[i]]
    # He was a regular elsewhere last season, and hasn't played for X.
    snaps += [{"game_id": f"old{i}", "team": "Z", "gsis_id": "gone", "name": "gone", "position": "CB", "offense_snaps": 0, "offense_pct": 0.0, "defense_pct": .9, "kickoff": KICK[0] - timedelta(days=270 + 7 * i), "as_of": KICK[0] - timedelta(days=260)} for i in range(3)]
    week = [{"game_id": g[i], "gsis_id": p, "targets": v[i], "carries": 0, "as_of": KICK[i] + timedelta(hours=12)} for p, v in TARGETS.items() for i in range(6)]
    plays = [{"game_id": g[i], "posteam": a, "defteam": b, "play_type": "pass", "pass": 1.0, "two_point_attempt": 0.0, "yards_gained": y, "as_of": KICK[i] + timedelta(hours=12)} for i in range(6) for a, b, y in (("X", "Y", 6.0), ("Y", "X", 4.0))]
    said = {"star": status, "gone": "RES", "scratch": "INA"}
    rosters = [{"game_id": g[i], "team": "X", "gsis_id": p, "full_name": p, "position": "CB" if p == "gone" else "WR", "status": said.get(p, "ACT") if i == 6 or p == "gone" else "ACT", "as_of": KICK[i] - timedelta(hours=24)} for i in range(7) for p in (*SHARES, "scratch")]
    injuries = [{"game_id": g[6], "season": 2026, "team": "X", "gsis_id": "star", "report_status": report, "practice_status": None, "report_primary_injury": "Knee", "as_of": KICK[6] - timedelta(hours=40)}]
    num = lambda *names: {k: pl.Float64 for k in names}
    return Store({"results": table(results, **base, home_score=pl.Int32, away_score=pl.Int32), "gameday": table(gameday, as_of=AS_OF), "snaps": table(snaps, as_of=AS_OF, kickoff=AS_OF, offense_snaps=pl.Int32, **num("offense_pct", "defense_pct")),
                  "player_week": table(week, as_of=AS_OF, targets=pl.Int32, carries=pl.Int32), "plays": table(plays, as_of=AS_OF, **num("pass", "two_point_attempt", "yards_gained")),
                  "rosters": table(rosters, as_of=AS_OF), "injuries": table(injuries, season=pl.Int32, as_of=AS_OF),
                  "news": table([{"gsis_id": "gone", "status": "Injured Reserve", "injury": "Ankle", "as_of": KICK[2]}], as_of=AS_OF)})


def seen(s, hours=1):
    return out.team_out(s.view(KICK[6] - timedelta(hours=hours)), {"game_id": "g6", "season": 2026, "kickoff": KICK[6]}, "X")


def test_games_with_without_and_neither():
    t = seen(store())
    star, = t["players"]
    assert (star["name"], star["status"], star["injury"], star["missed"], star["last_week"]) == ("star", "Out", "Knee", 2, 4)
    # X wins every game: 20 to 10 away, 30 to 10 at home.
    assert star["with"] == {"games": 3, "record": [3, 0, 0], "points": 26.7, "allowed": 10.0, "yards_per_play": 6.0, "pass_share": 1.0}
    assert (star["without"]["games"], star["without"]["points"], star["neither"], star["other_qb"]) == (2, 25.0, 1, 1)
    assert star["work"]["own"] == 9.0 and star["work"]["moved"] == [{"id": "mate", "name": "mate", "with": 3.0, "with_games": 3, "without": 9.0, "without_games": 2}]


def test_reserve_all_season_is_listed_apart_and_healthy_scratches_are_not_injuries():
    t = seen(store())
    assert [(x["name"], x["injury"], x["missed"], x["last_week"]) for x in t["long"]] == [("gone", "Ankle", 6, None)]
    assert t["others"] == []


@pytest.mark.parametrize("status, report, label", [("RES", None, "Injured reserve or another list"), ("INA", "Questionable", "Inactive"), ("ACT", "Doubtful", "Doubtful"), ("ACT", "Questionable", None), ("INA", None, None)])
def test_who_counts_as_out(status, report, label):
    assert [x["status"] for x in seen(store(status, report))["players"]] == ([label] if label else [])


def test_nothing_from_the_future():
    early = seen(store(), hours=30)   # after the report, before the last 24 hours, when the week's roster comes out
    assert early["players"] == [] and early["named"]
    s = store()
    before = out.team_games(s.view(KICK[5] + timedelta(hours=20)), 2026, "X")
    assert len(before) == 5            # game six is over, but its snap counts aren't out
