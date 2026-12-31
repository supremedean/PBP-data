"""Profiles on made-up plays and box scores: nothing published later may move them, and a missing source is never guessed."""
from datetime import datetime, timedelta, timezone

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from matchups import nba, nfl

c = pl.col
UTC = timezone.utc
AT = datetime(2026, 10, 1, tzinfo=UTC)
TEAMS = ("AAA", "BBB")


def season(year, weeks=3, coverage=True):
    """Raw files of a small season: every week each team defends 20 dropbacks and 10 runs."""
    games, plays, part, ftn = [], [], [], []
    for week in range(weeks):
        game, kick = f"{year}_{week}", datetime(year, 9, 10, 17, tzinfo=UTC) + timedelta(weeks=week)
        games.append({"game_id": game, "season": year, "kickoff": kick})
        for t, defense in enumerate(TEAMS):
            for i in range(30):
                run, pid = i >= 20, t * 100 + i
                plays.append({"game_id": game, "play_id": pid, "season_type": "REG", "posteam": TEAMS[1 - t], "defteam": defense, "qb_scramble": 0, "qb_spike": 0, "two_point_attempt": 0, "down": 1,
                              "receiver_player_id": None if run else ("wr1" if i % 4 else "wr2"), "rusher_player_id": "rb" if run else None, "rb": run, "play_type": "run" if run else "pass", "qb_dropback": int(not run), "yardline_100": 50})
                part.append({"nflverse_game_id": game, "play_id": float(pid), "offense_players": "wr1;wr2", "defense_man_zone_type": "MAN_COVERAGE" if i < 5 + t * 5 else "ZONE_COVERAGE", "defense_coverage_type": "COVER_1" if i < 10 else "COVER_2"})
                ftn.append({"nflverse_game_id": game, "nflverse_play_id": pid, "n_blitzers": int(i < 4), "n_defense_box": 6 if i < 25 else 8})
    frame = lambda rows: pl.DataFrame(rows, infer_schema_length=None)
    return frame(plays), pl.DataFrame(games), frame(part) if coverage else None, frame(ftn)


def data(*seasons):
    drops, runs = (pl.concat(t) for t in zip(*[nfl.tables(*s) for s in seasons]))
    pfr = drops.select("game_id", c("posteam").alias("team")).unique().with_columns(pl.lit(5).alias("times_pressured"))
    return {"drops": drops, "runs": runs, "pfr": nfl.pressures(drops, pfr), "positions": pl.DataFrame({"player": ["wr1", "wr2"], "position": ["WR", "WR"]})}


PAST, NOW = season(2025), season(2026, coverage=False)


def test_a_missing_coverage_season_is_last_seasons_and_labelled():
    d = nfl.defenses(AT, 2026, data(PAST, NOW))
    old = d.filter(c("trait").is_in(["man", "two_high"]))
    assert old["status"].unique().to_list() == ["observed last season only"] and old["season"].unique().to_list() == [2025]
    new = d.filter(~c("trait").is_in(["man", "two_high"]))
    assert new["status"].unique().to_list() == ["observed this season"] and set(new["trait"]) == {"blitz", "pressure", "light_box", "heavy_box"}
    man = {r["team"]: (r["value"], r["place"], r["league"]) for r in d.filter(c("trait") == "man").iter_rows(named=True)}
    assert man == {"AAA": (.25, 2, .375), "BBB": (.5, 1, .375)}
    # No coverage file for either season: no row, not a guess.
    assert not set(nfl.defenses(AT, 2026, data(season(2025, coverage=False), NOW))["trait"]) & {"man", "two_high"}


def test_coverage_is_not_known_before_march():
    d = data(PAST)
    assert "man" not in set(nfl.defenses(datetime(2026, 2, 28, tzinfo=UTC), 2025, d)["trait"])
    assert "man" in set(nfl.defenses(datetime(2026, 3, 1, tzinfo=UTC), 2025, d)["trait"])
    assert nfl.players(datetime(2026, 2, 28, tzinfo=UTC), data=d).height == 0


def test_nothing_published_later_changes_a_profile():
    clean = data(PAST, NOW)
    later = season(2026, weeks=8, coverage=True)
    poison = later[0].with_columns(pl.lit("wr2").alias("receiver_player_id")).filter(c("game_id") > "2026_2")
    bad = data(PAST, NOW, (poison, later[1], later[2], later[3].with_columns(pl.lit(3).alias("n_blitzers"), pl.lit(9).alias("n_defense_box"))))
    at = datetime(2026, 9, 29, tzinfo=UTC)
    assert bad["drops"].height > clean["drops"].height
    assert_frame_equal(nfl.defenses(at, 2026, bad), nfl.defenses(at, 2026, clean))
    assert_frame_equal(nfl.players(at, data=bad), nfl.players(at, data=clean))


def test_players():
    p = nfl.players(AT, data=data(PAST))
    one = p.filter((c("player") == "wr1") & (c("trait") == "man"))
    assert one["snaps"].sum() == 120 and one["targets"].sum() == 90
    assert p["split"].is_between(.8, 1.2).all() and p["reliability"].is_between(0, 1).all() and (p["effective"] <= p["snaps"]).all()


def box_scores(games, points=lambda game: 10):
    """Ten identical players, five a side, every night."""
    out, tips = [], []
    for g in range(games):
        tips.append({"game_id": g, "season": 2026, "tip": datetime(2025, 11, 1, tzinfo=UTC) + timedelta(days=g)})
        for i in range(10):
            out.append({"game_id": g, "team_id": 1 + i // 5, "opponent_team_id": 2 - i // 5, "athlete_id": i, "athlete_display_name": str(i), "athlete_position_abbreviation": "G", "minutes": 48.,
                        "points": points(g), "three_point_field_goals_attempted": 4, "three_point_field_goals_made": 2, "free_throws_attempted": 3, "offensive_rebounds": 1, "defensive_rebounds": 4, "assists": 2, "turnovers": 1, "blocks": 1})
    shot = [{"game_id": g, "shooter_player_id": i, "is_field_goal": True, "is_end_period_heave": False, "text": "", "shot_distance": d, "coordinate_x": 0., "coordinate_y": 0., "points_attempted": 3 if d > 22 else 2,
             "is_made_shot": True, "is_pullup": d == 15, "is_transition": False, "is_driving": False} for g in range(games) for i in range(10) for d in (2., 15., 25., 25.)]
    return nba.joined(pl.DataFrame(tips), pl.DataFrame(out), pl.DataFrame(shot), 2026)


def test_opponent_ratios_are_1_when_everyone_does_their_usual():
    o = nba.opponents(datetime(2025, 12, 1, tzinfo=UTC), 2026, box_scores(6))
    assert o.height == 2 * len(nba.STATS)
    assert o["ratio"].to_list() == pytest.approx([1.0] * o.height) and o["games"].unique().to_list() == [5]  # the first night has nothing to compare with


def test_diets():
    d = nba.diets(datetime(2025, 12, 1, tzinfo=UTC), box_scores(3))
    r = d.row(0, named=True)
    assert (r["rim"], r["mid"], r["three"], r["pull_up"], r["attempts"]) == pytest.approx((.25, .25, .5, .25, 12))
    assert 11 < r["effective"] <= 12


def test_a_game_is_known_after_it_ends_and_later_ones_change_nothing():
    clean, bad = box_scores(5), box_scores(9, points=lambda g: 10 if g < 5 else 60)
    at = datetime(2025, 11, 5, 3, 30, tzinfo=UTC)  # the fifth game is just over
    assert_frame_equal(nba.opponents(at, 2026, bad), nba.opponents(at, 2026, clean))
    assert_frame_equal(nba.diets(at, bad), nba.diets(at, clean))
    assert nba.opponents(at, 2026, clean)["games"].max() == 4 and nba.opponents(at - timedelta(minutes=1), 2026, clean)["games"].max() == 3


def test_a_league_wide_drop_is_not_the_defenses_doing():
    b = box_scores(12)
    late = b["tip"] > sorted(b["tip"].unique())[len(b["tip"].unique()) // 2]
    low = b.with_columns(pts=pl.when(late).then(pl.col("pts") * .8).otherwise(pl.col("pts")))
    o = nba.opponents(datetime(2025, 12, 31, tzinfo=UTC), 2026, low).filter(pl.col("stat") == "pts")
    assert abs(o["ratio"].mean() - 1) < 1e-9
