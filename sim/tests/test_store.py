"""Point-in-time rules, on small made-up tables."""
from datetime import datetime, timedelta

import polars as pl
import pytest

from sim.features import player, team
from sim.ingest.ids import IdMap
from sim.ingest.store import AS_OF, LeakError, Store
from sim.timeutil import UTC

T = datetime(2026, 11, 1, 18, tzinfo=UTC)


def table(rows, **extra):
    return pl.DataFrame(rows, schema_overrides={"as_of": AS_OF, "kickoff": AS_OF, **extra} if rows and "kickoff" in rows[0] else {"as_of": AS_OF, **extra})


def test_view_hides_the_future():
    s = Store({"x": table([{"id": 1, "v": 1, "as_of": T}, {"id": 1, "v": 2, "as_of": T + timedelta(seconds=1)}])})
    assert s.view(T).read("x")["v"].to_list() == [1]
    assert s.view(T).latest("x", ["id"])["v"].to_list() == [1]
    assert s.view(T + timedelta(hours=1)).latest("x", ["id"])["v"].to_list() == [2]


def test_tables_without_a_usable_as_of_are_refused():
    for bad in (pl.DataFrame({"v": [1]}), pl.DataFrame({"v": [1], "as_of": [datetime(2026, 1, 1)]}), table([{"v": 1, "as_of": None}])):
        with pytest.raises(LeakError):
            Store({"x": bad})


def snap(game, days, pct, snaps, who="a", team="NE"):
    k = T - timedelta(days=days)
    return {"game_id": game, "season": 2026, "week": 1, "kickoff": k, "team": team, "opp": "NYJ", "gsis_id": who, "name": who, "position": "WR", "offense_snaps": float(snaps), "offense_pct": pct, "as_of": k + timedelta(hours=36)}


def stat(game, targets, who="a"):
    base = {c: 0 for c in ("attempts", "carries", "completions", "passing_yards", "rushing_yards", "receptions", "receiving_yards", "receiving_air_yards")}
    return {"game_id": game, "gsis_id": who, "season": 2026, "week": 1, "team": "NE", "opp": "NYJ", "kickoff": T, "targets": targets, **base, "as_of": T - timedelta(days=1)}


def usage(snaps, stats):
    return player.usage(Store({"snaps": table(snaps), "player_week": table(stats)}).view(T)).row(0, named=True)


def test_short_game_barely_moves_the_rate():
    full = [snap(f"g{i}", 7 * (6 - i), 0.9, 60) for i in range(5)]
    stats = [stat(f"g{i}", 9) for i in range(5)]
    before = usage(full, stats)
    after = usage(full + [snap("g5", 7, 0.09, 6)], stats)  # left after 6 snaps with no target
    assert after["last_partial"] and not before["last_partial"]
    assert after["targets_per_snap"] == pytest.approx(before["targets_per_snap"], rel=0.03)
    per_game = 9 * 5 / 6 / 9 - 1  # what averaging whole games would have done: down 17%
    assert abs(after["targets_per_snap"] / before["targets_per_snap"] - 1) < abs(per_game) / 5
    assert after["snap_share_usual"] == pytest.approx(0.9)


def test_games_with_no_stat_line_count_as_zeros():
    u = usage([snap("g0", 14, 0.9, 60), snap("g1", 7, 0.9, 60)], [stat("g0", 6)])
    assert u["games"] == 2 and u["targets_per_snap"] < 6 / 60


def test_ridge_finds_the_better_offense():
    rows = pl.DataFrame({"posteam": ["A", "B", "C", "A", "B", "C"] * 4, "defteam": ["B", "C", "A", "C", "A", "B"] * 4, "home": [1.0, 0.0] * 12, "w": [60.0] * 24, "epa": [0.3, 0.0, -0.3] * 8})
    off, dfn, mean = team.ridge(rows, ["A", "B", "C"], "epa")
    assert off[0] > off[1] > off[2] and abs(mean) < 0.15


def test_names_resolve_only_when_one_player_fits():
    cols = ["gsis_id", "display_name", "pfr_id", "espn_id"]
    players = pl.DataFrame([["1", "Josh Palmer", "P1", "11"], ["2", "José Núñez Jr.", "P2", "12"], ["3", "Mike Smith", None, None], ["4", "Mike Smith", None, None]], schema=cols, orient="row")
    rosters = pl.DataFrame([["BUF", "1", "11", "Josh Palmer", "Josh", "Palmer", "Josh"], ["LA", "2", "12", "José Núñez", "José", "Núñez", "José"], ["LA", "3", None, "Mike Smith", "Mike", "Smith", "Mike"], ["LA", "4", None, "Mike Smith", "Mike", "Smith", "Mike"]],
                           schema=["team", "gsis_id", "espn_id", "full_name", "first_name", "last_name", "football_name"], orient="row")
    m = IdMap(players, rosters)
    assert m.by_name("Joshua Palmer", "BUF") == "1" and m.by_name("Jose Nunez", "LAR") == "2"
    assert m.by_name("Mike Smith", "LAR") is None and m.by_name("Nobody", "LAR") is None
    assert m.pfr["P1"] == "1" and m.espn["12"] == "2"
