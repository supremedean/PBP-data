"""Missing linemen and defenders: counted right, from public data only, and moving the right team the right way."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from sim.backtest import absent as bt
from sim.features import absent as ab
from sim.features.context import absences
from sim.ingest.store import AS_OF, ROOT, Store
from sim.models import absent as model
from sim.timeutil import UTC

needs_store = pytest.mark.skipif(not (ROOT / "snaps.parquet").exists(), reason="no local store")
GAMES = ["2021_09_TEN_LA", "2022_12_BUF_DET", "2023_15_LAC_LV", "2024_11_CIN_LAC", "2025_16_LA_SEA"]


def made_up(status_last="RES", report=None):
    """Six weekly games. Left tackle a and guard b start all of them, then a's status changes for the sixth."""
    kick = [datetime(2025, 9, 7, 17, tzinfo=UTC) + timedelta(days=7 * i) for i in range(6)]
    t = lambda xs: pl.Series(xs, dtype=AS_OF)
    games = pl.DataFrame({"game_id": [f"g{i}" for i in range(6)], "team": "X", "kickoff": t(kick), "at": t([k - timedelta(hours=1) for k in kick])})
    rows = [(f"g{i}", "X", p, "G/T" if p == "b" else "T", 1.0, 0.0, kick[i], kick[i] + timedelta(hours=36)) for i in range(5) for p in "ab"]
    snaps = pl.DataFrame(rows, schema={"game_id": pl.String, "team": pl.String, "gsis_id": pl.String, "position": pl.String, "offense_pct": pl.Float64, "defense_pct": pl.Float64, "kickoff": AS_OF, "as_of": AS_OF}, orient="row")
    rosters = pl.DataFrame([(f"g{i}", "X", p, status_last if (i, p) == (5, "a") else "ACT", kick[i] - timedelta(hours=24)) for i in range(6) for p in "ab"], schema={"game_id": pl.String, "team": pl.String, "gsis_id": pl.String, "status": pl.String, "as_of": AS_OF}, orient="row")
    injuries = pl.DataFrame([("g5", "X", "a", report, kick[5] - timedelta(hours=40))] if report else [], schema={"game_id": pl.String, "team": pl.String, "gsis_id": pl.String, "report_status": pl.String, "as_of": AS_OF}, orient="row")
    return games, snaps, rosters, injuries


def last(*tables):
    return ab.absent(*tables).filter(pl.col("game_id") == "g5").row(0, named=True)


def test_a_starter_who_goes_missing_is_counted_once():
    r = last(*made_up())
    assert r["listed_OL"] == 0 and r["fresh_OL"] == pytest.approx(1) and r["net_OL"] == pytest.approx(1)
    r = last(*made_up("ACT", "Out"))
    assert r["listed_OL"] == 1 and r["fresh_OL"] == pytest.approx(1)
    r = last(*made_up("ACT", "Questionable"))
    assert r["listed_OL"] == r["fresh_OL"] == r["net_OL"] == 0


def test_a_player_who_was_cut_is_not_an_absence():
    assert last(*made_up("CUT"))["fresh_OL"] == 0


def test_long_absences_fade_and_a_return_counts_the_other_way():
    games, snaps, rosters, injuries = made_up()
    gone = (pl.col("gsis_id") == "a") & pl.col("game_id").is_in(["g3", "g4"])
    away = rosters.with_columns(pl.when(gone).then(pl.lit("RES")).otherwise("status").alias("status"))
    r = last(games, snaps.filter(~gone), away, injuries)
    assert 0.4 < r["fresh_OL"] < 0.6 and 0.4 < r["net_OL"] < 0.7
    back = away.with_columns(pl.when(pl.col("game_id") == "g5").then(pl.lit("ACT")).otherwise("status").alias("status"))
    r = last(games, snaps.filter(~gone), back, injuries)
    assert r["fresh_OL"] == 0 and r["net_OL"] < -0.3


def test_injured_reserve_is_known_before_the_weeks_roster_is_out():
    games, snaps, rosters, injuries = made_up()
    early = games.with_columns(pl.when(pl.col("game_id") == "g5").then(pl.col("at") - timedelta(days=3)).otherwise("at").alias("at"))
    sick = lambda s: rosters.with_columns(pl.when((pl.col("gsis_id") == "a") & (pl.col("game_id") == "g4")).then(pl.lit(s)).otherwise("status").alias("status"))
    assert last(early, snaps, sick("RES"), injuries)["fresh_OL"] == pytest.approx(1)
    assert last(early, snaps, sick("INA"), injuries)["fresh_OL"] == 0


def test_a_real_effect_is_found_and_a_missing_one_is_not():
    rng, n = np.random.default_rng(3), 3000
    count, w = rng.poisson(0.5, n).astype(float), np.full(n, 8.0)
    d = pl.DataFrame({"season": np.arange(n) % 6 + 2021, "week": 1, "new_qb": 0.0, "off_fresh_OL": count, "e_run_yards": rng.normal(0, w ** 0.5), "w_run_yards": w})
    idea = bt.SHIPPED["run_yards"][0]
    assert not bt.Test(d, idea, "fresh").ships()
    assert bt.Test(bt.planted(d, idea, "fresh", 0.15), idea, "fresh").ships()


@needs_store
@pytest.mark.parametrize("game_id", GAMES)
def test_one_game_matches_the_backtest_and_ignores_later_data(game_id):
    store = Store()
    g = store.table("schedule").filter(pl.col("game_id") == game_id).row(0, named=True)
    at = g["kickoff"] - timedelta(hours=1)
    live = ab.missing(store.view(at), g).sort("team")
    teams = [g["home_team"], g["away_team"]]
    past = ab.history(store).filter(pl.col("game_id") == game_id).sort("team")
    numbers = [c for c in live.columns if c.split("_")[0] in ab.KINDS]
    assert np.allclose(live.select(numbers).to_numpy(), past.select(numbers).to_numpy())
    for team in teams:
        listed = absences(store.view(at), game_id, team)
        assert all(live.filter(pl.col("team") == team)[f"listed_{k}"][0] == listed[k] for k in ab.GROUPS)
    late = pl.col("as_of") > at
    spoiled = Store({"schedule": store.table("schedule"),
                     "snaps": store.table("snaps").with_columns(pl.when(late).then(1.0).otherwise(c).alias(c) for c in ("offense_pct", "defense_pct")),
                     "rosters": store.table("rosters").with_columns(pl.when(late).then(pl.lit("RES")).otherwise("status").alias("status")),
                     "injuries": store.table("injuries").with_columns(pl.when(late).then(pl.lit("Out")).otherwise("report_status").alias("report_status"))})
    clean, again = model.shifts(store.view(at), g), model.shifts(spoiled.view(at), g)
    assert all((clean[k] == again[k]).all() for k in clean)


@needs_store
def test_the_shift_goes_to_the_right_offense():
    store = Store()
    g = store.table("schedule").filter(pl.col("game_id") == GAMES[0]).row(0, named=True)
    view = store.view(g["kickoff"] - timedelta(hours=1))
    assert not any(v.any() for v in model.shifts(store.view(g["kickoff"] - timedelta(days=5)), g).values())
    line = lambda team: view.read("snaps").filter((pl.col("team") == team) & (pl.col("offense_pct") > 0.9) & pl.col("position").is_in(["T", "G", "C"]) & (pl.col("season") == 2021))["gsis_id"].unique().to_list()
    out = lambda ids: Store({n: store.table(n) if n != "rosters" else store.table(n).with_columns(pl.when((pl.col("game_id") == g["game_id"]) & pl.col("gsis_id").is_in(ids)).then(pl.lit("RES")).otherwise("status").alias("status")) for n in ("schedule", "snaps", "rosters", "injuries")}).view(view.at)
    normal, hurt = model.shifts(view, g), model.shifts(out(line(g["home_team"])), g)
    assert set(normal) == {"run_yards", "after_catch"} and all(v.shape == (2,) for v in normal.values())
    assert hurt["run_yards"][0] < normal["run_yards"][0] and hurt["run_yards"][1] == normal["run_yards"][1]
    assert np.allclose(hurt["after_catch"], normal["after_catch"])
