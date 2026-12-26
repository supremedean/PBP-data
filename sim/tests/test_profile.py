"""The "How they play" part of a game file: plain counts from finished games, and nothing from the future."""
from datetime import datetime, timedelta

import polars as pl
import pytest

from sim.export import profile
from sim.ingest.store import AS_OF, Store
from sim.timeutil import UTC

KICK = [datetime(2026, 9, 13, 17, tzinfo=UTC) + timedelta(days=7 * i) for i in range(5)]
GAME = {"game_id": "g4", "season": 2026, "week": 5, "kickoff": KICK[4], "home_team": "X", "away_team": "Y"}
INTS, FLOATS = ("season", "week", "home_score", "away_score", "targets", "carries", "receiving_yards", "offense_snaps", "n_blitzers"), ("play_id", "qtr", "wp", "half_seconds_remaining", "game_seconds_remaining", "order_sequence", "drive",
                "pass", "rush", "sack", "qb_scramble", "complete_pass", "out_of_bounds", "two_point_attempt", "epa", "yards_gained", "air_yards", "home_timeouts_remaining", "away_timeouts_remaining")


def frame(rows):
    kinds = {k: AS_OF if k in ("as_of", "kickoff") else pl.Int32 if k in INTS else pl.Float64 if k in FLOATS else pl.Boolean if k.startswith("is_") else pl.String for k in rows[0]}
    return pl.DataFrame(rows, schema=kinds)


def store():
    """X beats Y 30 to 10 four times. X passes on 3 of 4 plays while it is close, then runs with the game won. Y only runs."""
    plays, ftn = [], []
    for i in range(4):
        def play(n, team, passed, wp, gain, left, air=None, sack=0):
            other = "Y" if team == "X" else "X"
            plays.append({"game_id": f"g{i}", "play_id": n, "order_sequence": n, "season": 2026, "week": i + 1, "kickoff": KICK[i], "as_of": KICK[i] + timedelta(hours=12), "posteam": team, "defteam": other, "play_type": "pass" if passed else "run",
                          "pass": passed, "rush": 1 - passed, "sack": sack, "qb_scramble": 0, "complete_pass": int(air is not None), "out_of_bounds": 0, "two_point_attempt": 0, "epa": 0, "yards_gained": gain, "air_yards": air, "wp": wp, "qtr": 1, "drive": 1 if team == "X" else 2,
                          "half_seconds_remaining": left - 1800, "game_seconds_remaining": left, "home_timeouts_remaining": 3, "away_timeouts_remaining": 3})
            ftn.append({"game_id": f"g{i}", "play_id": n, "is_play_action": air == 25, "n_blitzers": 1 if sack else 0, "kickoff": KICK[i], "as_of": KICK[i] + timedelta(hours=48)})
        play(1, "X", 1, .5, 25, 3600, air=25), play(2, "X", 1, .5, 5, 3570, air=2), play(3, "X", 1, .5, -6, 3530, sack=1), play(4, "X", 0, .5, 4, 3490)
        play(5, "X", 0, .95, 8, 3450), play(6, "Y", 0, .5, 2, 3400), play(7, "Y", 0, .5, 2, 3360)
    names = {"wr": ("X", "WR"), "te": ("X", "TE"), "rb": ("X", "RB"), "gone": ("X", "WR"), "yb": ("Y", "RB")}
    week = [{"game_id": f"g{i}", "gsis_id": p, "team": names[p][0], "opp": "Y" if names[p][0] == "X" else "X", "targets": t, "carries": r, "receiving_yards": y, "as_of": KICK[i] + timedelta(hours=12)}
            for i in range(4) for p, t, r, y in (("wr", 6, 0, 60), ("te", 2, 0, 20), ("rb", 0, 10, 0), ("gone", 2, 0, 9), ("yb", 1, 5, 3)) if not (p == "te" and i > 1)]
    snaps = [{"game_id": w["game_id"], "team": w["team"], "gsis_id": w["gsis_id"], "offense_snaps": 40, "as_of": w["as_of"]} for w in week]
    rosters = [{"game_id": f"g{i}", "team": t, "gsis_id": p, "full_name": p.upper(), "position": k, "status": "RES" if p == "te" and i == 4 else "ACT", "as_of": KICK[i] - timedelta(hours=24)} for i in range(5) for p, (t, k) in names.items() if not (p == "gone" and i == 4)]
    results = [{"game_id": f"g{i}", "season": 2026, "week": i + 1, "kickoff": KICK[i], "home_team": "X", "away_team": "Y", "home_score": 30, "away_score": 10, "as_of": KICK[i] + timedelta(hours=12)} for i in range(4)]
    gameday = [{"game_id": f"g{i}", "home_qb_id": "qx", "away_qb_id": "old" if i < 3 else "new", "as_of": KICK[i]} for i in range(4)]
    injuries = [{"game_id": "g0", "season": 2026, "team": "X", "gsis_id": "wr", "report_status": "Out", "practice_status": None, "as_of": KICK[0]}]   # an old report, for another game
    return Store({k: frame(v) for k, v in dict(plays=plays, ftn=ftn, player_week=week, snaps=snaps, rosters=rosters, results=results, gameday=gameday, injuries=injuries).items()})


@pytest.fixture(scope="module")
def built():
    return profile.build(store().view(KICK[4] - timedelta(hours=1)), GAME)


def test_counts_on_both_sides(built):
    o, d = built["home"]["offense"], built["away"]["defense"]
    assert built["home"]["games"] == 4 and o["points"][:2] == [30.0, 1] and built["away"]["offense"]["points"][:2] == [10.0, 2]
    assert o["pass_share"][0] == .75             # the run with the game won doesn't count
    assert (o["pass_yards"][0], o["run_yards"][0], o["deep"][0]) == (8.0, 6.0, .5)
    assert (o["sacked"][0], o["play_action"][0]) == (.3333, .3333)
    assert o["pace"][0] == 37.5                  # 30, 40, 40 and 40 seconds
    for a, b in (("pass_yards", "pass_yards"), ("run_yards", "run_yards"), ("sacked", "sacks")):
        assert o[a][0] == d[b][0]
    assert (d["blitz"][0], d["to_WR"][0], d["to_TE"][0]) == (.3333, 69.0, 10.0)
    assert built["home"]["defense"]["to_RB"][0] == 3.0


def test_shares_count_only_games_he_played_and_players_still_here(built):
    wr, te = built["home"]["ball"]["targets"]
    assert (wr["name"], wr["share"], te["games"], te["share"]) == ("WR", .667, 2, .2)
    assert (wr["out"], te["out"]) == (False, True)
    assert built["home"]["ball"]["carries"][0]["share"] == 1.0
    assert built["away"]["starts"] == {"new": 1, "old": 3}


def test_a_team_without_a_number_leaves_only_that_number_out(built):
    # Y never threw, so it has no yards per pass play, but X still does.
    assert "pass_yards" not in built["away"]["offense"] and "pass_yards" in built["home"]["offense"]


def test_nothing_early_or_from_the_future():
    s = store()
    assert profile.build(s.view(KICK[2]), {**GAME, "game_id": "g2"}) is None
    early = profile.build(s.view(KICK[3] - timedelta(hours=1)), {**GAME, "game_id": "g3"})
    assert early["home"]["games"] == 3 and early["away"]["starts"] == {"old": 3}
