"""Checks on the real store. Skipped unless `python -m sim.ingest.build` has been run."""
import json
from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from sim.features.build import Slate, features, to_json
from sim.ingest import nflverse
from sim.ingest.ids import IdMap, team
from sim.ingest.store import ROOT, LeakError, Store
from sim.timeutil import pregame, utc

pytestmark = pytest.mark.skipif(not (ROOT / "schedule.parquet").exists(), reason="no local store")
REPO = Path(__file__).resolve().parents[2]
# Seasons before and after the source changes, London, the Super Bowl, a retractable roof, week 1.
GAMES = ["2021_10_JAX_IND", "2022_05_NYG_GB", "2023_01_DET_KC", "2024_15_BUF_DET", "2024_22_KC_PHI", "2025_12_PIT_CHI", "2026_06_HOU_JAX", "2026_12_CAR_TB"]


@pytest.fixture(scope="module")
def store():
    return Store()


def poisoned(store, at):
    """The same store with every number and label published after `at` replaced by nonsense."""
    keep = {"as_of", "game_id", "gsis_id", "team", "season", "week", "kickoff", "home_team", "away_team", "posteam", "defteam", "game_type", "location", "stadium_id", "play_id"}
    out, late = {}, pl.col("as_of") > at
    for f in ROOT.glob("*.parquet"):
        df = store.table(f.stem)
        change = [pl.when(late).then(pl.lit(987).cast(t)).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in keep and t.is_numeric()]
        change += [pl.when(late).then(pl.lit("POISON")).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in keep and t == pl.String]
        out[f.stem] = df.with_columns(change)
    return Store(out)


@pytest.mark.parametrize("game", GAMES)
def test_future_rows_never_change_a_projection(store, game):
    s = store.table("schedule").filter(pl.col("game_id") == game)
    if not len(s):
        pytest.fail(f"{game} is not in the store")
    at = pregame(s["kickoff"][0])
    real = to_json(features(store, game, at))
    assert "POISON" not in real and real == to_json(features(poisoned(store, at), game, at))


@pytest.mark.parametrize("table, column, value", [
    ("plays", "epa", pl.col("epa") * 2), ("snaps", "offense_snaps", pl.col("offense_snaps") + 5), ("player_week", "targets", pl.col("targets") + 1),
    ("injuries", "report_status", pl.lit("Out")), ("lines", "total_line", pl.col("total_line") + 7), ("weather", "wind_kmh", pl.col("wind_kmh") + 20)])
def test_changing_the_past_does_change_a_projection(store, table, column, value):
    """Proves the check above can fail, for each kind of input."""
    game = "2024_15_BUF_DET" if table != "weather" else "2025_12_PIT_CHI"
    at = pregame(store.table("schedule").filter(pl.col("game_id") == game)["kickoff"][0])
    df = store.table(table)
    edited = df.with_columns(pl.when(pl.col("as_of") <= at).then(value.cast(df.schema[column])).otherwise(pl.col(column)).alias(column))
    changed = Store({**{f.stem: store.table(f.stem) for f in ROOT.glob("*.parquet")}, table: edited})
    assert to_json(features(changed, game, at)) != to_json(features(store, game, at))


def test_a_planted_future_row_is_invisible(store):
    game = GAMES[-1]
    at = pregame(store.table("schedule").filter(pl.col("game_id") == game)["kickoff"][0])
    row = store.table("injuries").filter(pl.col("game_id") == game).head(1).with_columns(pl.lit("Out").alias("report_status"), pl.lit("PLANTED").alias("full_name"), pl.lit(at + timedelta(seconds=1)).cast(pl.Datetime("us", "UTC")).alias("as_of"))
    planted = Store({**{f.stem: store.table(f.stem) for f in ROOT.glob("*.parquet")}, "injuries": pl.concat([store.table("injuries"), row])})
    assert to_json(features(planted, game, at)) == to_json(features(store, game, at))
    early = row.with_columns((pl.col("as_of") - timedelta(days=1)).alias("as_of"))
    assert len(Store({"injuries": pl.concat([store.table("injuries"), early])}).view(at).read("injuries").filter(pl.col("full_name") == "PLANTED")) == 1


def too_early(df, built):
    """Rows marked public before their game can be over. Normally that means kickoff plus five hours.

    A score that was already posted when the store was built was public by then, so the build time is accepted too, but
    never less than two and a half hours after kickoff.
    """
    ends = pl.col("kickoff") + timedelta(hours=5)
    posted = pl.max_horizontal(pl.lit(built), pl.col("kickoff") + timedelta(hours=2, minutes=30))
    return df.filter(pl.col("as_of") < pl.min_horizontal(ends, posted))


@pytest.mark.parametrize("name", ["plays", "player_week", "snaps", "ftn", "results"])
def test_nothing_from_a_game_is_public_before_it_ends(store, name):
    built = utc(json.loads((ROOT / "meta.json").read_text())["built"])
    assert len(too_early(store.table(name), built)) == 0


def test_the_early_result_check_still_catches_leaks():
    """Houston at Philadelphia, week 16 of 2026: final at 04:16, store built at 05:01, under five hours after kickoff."""
    kickoff, built = utc("2026-12-25T01:15Z"), utc("2026-12-25T05:01:07Z")
    row = lambda as_of: pl.DataFrame({"kickoff": [kickoff], "as_of": [as_of]})
    second = timedelta(seconds=1)
    assert len(too_early(row(built), built)) == 0
    assert len(too_early(row(built - second), built)) == 1                    # public before anyone could have loaded it
    assert len(too_early(row(kickoff + timedelta(hours=1)), kickoff + timedelta(hours=1))) == 1  # a score from a game still going on
    assert len(too_early(row(kickoff + timedelta(hours=5) - second), built + timedelta(days=30))) == 1  # an old game


def test_observed_weather_is_never_a_pregame_input(store):
    w = store.table("weather").join(store.table("schedule").select("game_id", "kickoff"), on="game_id")
    assert len(w.filter((pl.col("kind") == "stitched") & (pl.col("as_of") <= pl.col("kickoff")))) == 0
    assert len(w.filter((pl.col("kind") == "day_ahead") & (pl.col("as_of") >= pl.col("kickoff")))) == 0


def test_projection_at_kickoff_is_refused(store):
    k = store.table("schedule").filter(pl.col("game_id") == GAMES[-1])["kickoff"][0]
    with pytest.raises(ValueError):
        Slate(store, k).game(GAMES[-1])


def test_playoff_matchups_are_not_known_in_may(store):
    s = store.table("schedule").filter(pl.col("game_type") != "REG")
    assert len(s) and len(s.filter(pl.col("as_of") < pl.col("kickoff") - timedelta(days=15))) == 0


def test_a_playoff_round_is_known_once_the_round_before_is_over(store):
    s = store.table("schedule").filter(pl.col("season") == 2025)
    last = lambda week: s.filter(pl.col("week") == week)["kickoff"].max()
    for week in (19, 20, 21, 22):
        known = s.filter(pl.col("week") == week)["as_of"]
        assert known.n_unique() == 1 and known[0] == last(week - 1) + timedelta(hours=4)
    # The Monday night wild card game can be simulated on Monday morning.
    assert last(19) - known_at(s, 19) > timedelta(days=7)


def known_at(s, week):
    return s.filter(pl.col("week") == week)["as_of"][0]


def test_kickoffs_and_ids_match_espn(store):
    raw = (REPO / "data/schedule.js").read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    ours = {r["espn"]: r for r in store.table("schedule").filter(pl.col("season") == 2026).iter_rows(named=True)}
    site = [g for w in weeks.values() for g in w]
    assert len(site) >= 272 and [g["id"] for g in site if g["id"] not in ours] == []
    for g in site:
        if g["statusText"] != "TBD" and not g.get("timeTbd"):
            assert ours[g["id"]]["kickoff"] == utc(g["startUtc"]), g["id"]
        assert {team(g["home"]["abbr"]), team(g["away"]["abbr"])} == {ours[g["id"]]["home_team"], ours[g["id"]]["away_team"]}


def test_every_box_score_name_resolves():
    ids = IdMap(nflverse.read("players"), nflverse.read("rosters", 2026))
    raw = (REPO / "data/schedule.js").read_text(encoding="utf-8")
    nfl = {g["id"] for w in json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"].values() for g in w}
    names = {(n, t) for f in (REPO / "data/history").glob("*.json") for g, box in json.loads(f.read_text(encoding="utf-8"))["teamLines"].items() if g in nfl for t, ps in box.items() for n in ps}
    missing = sorted(x for x in names if ids.by_name(*x) is None)
    assert len(names) > 400 and missing == []


def test_snap_rows_keep_their_players(store):
    raw = sum(len(nflverse.read("snaps", s, ["game_id"])) for s in range(2021, 2027))
    assert len(store.table("snaps").filter(pl.col("season") >= 2021)) >= raw - 5


def test_prop_lines_have_players(store):
    lines = store.table("prop_lines")
    assert len(lines) > 30000 and lines["gsis_id"].null_count() / len(lines) < 0.01


def test_every_game_can_be_built(store):
    """One week from each season, all at once per slate, with no missing essentials."""
    s = store.table("schedule").filter((pl.col("week") == 8) & (pl.col("season") >= 2021))
    for season in s["season"].unique():
        week = s.filter(pl.col("season") == season)
        slate = Slate(store, pregame(week["kickoff"].min()))
        for g in week["game_id"]:
            f = slate.game(g)
            for side in ("home", "away"):
                assert f["teams"][side]["off_pass_epa"] is not None and f["venue"]["known_venue"]
                assert sum(p["group"] == "QB" for p in f["players"][side]) >= 1, (g, side)


def test_average_teams_play_like_the_league(store):
    """The Phase 2 targets: ten league averages, each within its allowed gap."""
    from sim.engine import check, game
    from sim.models.league import SEASONS, League
    plays = store.table("plays")
    g = game.Game(League(), 6000, 1)
    rows = check.compare(check.simulated(g, g.play()), check.real(plays.filter(pl.col("season") > plays["season"].max() - SEASONS)))
    assert sum(ok is not None for *_, ok in rows) == 10
    assert [r[:4] for r in rows if r[-1] is False] == []


def test_league_fit_ignores_later_plays(store):
    """Fitting as of September 2025 gives the same answer whether or not later seasons exist."""
    from datetime import datetime
    import numpy as np
    from sim.models.league import fit
    from sim.timeutil import UTC
    at = datetime(2025, 9, 25, tzinfo=UTC)
    a = fit(store.view(at).read("plays"), at)
    b = fit(Store({"plays": store.table("plays").filter(pl.col("season") <= 2025)}).view(at).read("plays"), at)
    assert all(np.array_equal(a[k], b[k]) for k in a)


def test_team_models_ignore_later_games(store):
    """The whole team pipeline, from raw plays to simulated scores, with everything after the moment replaced by nonsense."""
    from sim.project import project
    game = "2024_15_BUF_DET"
    at = pregame(store.table("schedule").filter(pl.col("game_id") == game)["kickoff"][0])
    a, b = (project(s, game, at, sims=300, seed=4, step_sims=0) for s in (store, poisoned(store, at)))
    assert (a.game.score == b.game.score).all() and all((a.box[k] == b.box[k]).all() for k in a.box)
    with pytest.raises(ValueError):
        project(store, game, at + timedelta(seconds=1), sims=10)


def test_the_current_model_can_be_graded_on_real_lines(store):
    from sim.backtest import props

    old = props.check(props.old_model(store), store)
    rows = props.settled(props.grade(old, props.actuals(store, [2026]), props.book_lines(store)))
    # Phase 0 counted 5,252 of these by separate code, through week 15.
    assert len(rows) > 5200 and set(rows["stat"]) == set(props.FLOOR) and rows["p_last"].is_between(0, 1).all()
