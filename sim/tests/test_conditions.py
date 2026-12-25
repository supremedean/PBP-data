"""Weather, venue and rest effects."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from sim.engine.game import Game
from sim.ingest.gamebook import observed
from sim.ingest.store import ROOT, Store
from sim.ingest.weather import stadiums
from sim.models import conditions as cn
from sim.models.league import League
from sim.timeutil import UTC

needs_store = pytest.mark.skipif(not (ROOT / "schedule.parquet").exists(), reason="no local store")
PLACES = stadiums()
CALM, WINDY, WET = ({"temp_c": 15.0, "wind_kmh": w, "precip_mm": p} for w, p in ((5.0, 0.0), (45.0, 0.0), (5.0, 15.0)))


@pytest.fixture(scope="module")
def store():
    return Store()


def row(store, game_id):
    return store.table("schedule").filter(pl.col("game_id") == game_id).row(0, named=True)


def look(store, game_id, sims=4000, seed=1, weather=None, before=timedelta(minutes=1)):
    g = row(store, game_id)
    return cn.project(store.view(g["kickoff"] - before), g, sims, seed, weather)


@pytest.mark.parametrize("text, wind, rain, snow", [
    ("Rain Temp: 40° F, Humidity: 90%, Wind: NW 12 mph", 12, 1, 0), ("No chance of rain Temp: 70° F, Humidity: 40%, Wind: S 5 mph", 5, 0, 0),
    ("10% Chance of Rain Temp: 70° F, Humidity: 40%, Wind: S 10-20 mph", 15, 0, 0), ("Snow showers Temp: 20° F, Humidity: 80%, Wind: W 18 mph gusts to 30", 18, 0, 1),
    ("Cloudy, light rain Temp: 50° F, Humidity: 80%, Wind: Calm mph", 2, 1, 0), ("Temp: -1° F, Humidity: 80%, Wind: 9 mph", 9, None, None)])
def test_stadium_notes_are_read_correctly(text, wind, rain, snow):
    r = observed(pl.DataFrame({"game_id": ["a"], "weather": [text]})).row(0, named=True)
    assert (r["wind_mph"], r["rain"], r["snow"]) == (wind, rain, snow)
    assert r["temp_f"] == float(text.split("Temp: ")[1].split("°")[0])


def test_weather_counts_for_nothing_indoors():
    assert all(v == 0 for v in cn.weather_terms(0.0, 10.0, 40.0, 1.0).values())


def test_venue_and_rest_terms():
    kickoff = datetime(2026, 11, 8, 18, tzinfo=UTC)  # 1 pm in New York, 10 am in Los Angeles
    t = cn.side_terms(PLACES["BUF00"], PLACES["BUF00"], PLACES["SEA00"], kickoff, 14, 7, False)
    assert list(t["zones_edge"]) == [-3, 3] and list(t["early_edge"]) == [-1, 1] and list(t["bye_edge"]) == [1, -1] and list(t["rest_edge"]) == [1, -1]
    t = cn.side_terms(PLACES["DEN00"], PLACES["DEN00"], PLACES["MIA00"], kickoff, 7, 7, False)
    assert list(t["altitude_edge"]) == [1, -1] and t["altitude"][0] == t["altitude"][1] > 1.5
    # Las Vegas sits at 665 m, which is not thin air.
    assert not cn.side_terms(PLACES["VEG00"], PLACES["VEG00"], PLACES["MIA00"], kickoff, 7, 7, False)["altitude"].any()
    # Melbourne is 16 hours ahead of New York in November, which is 8 zones the short way round.
    assert cn.side_terms(PLACES["MEL00"], PLACES["MEL00"], PLACES["NYC01"], kickoff, 7, 7, True)["zones_edge"][1] == 8


def test_settings_come_from_earlier_seasons():
    m = cn.Model()
    assert m.p["note"]["fitted_on"][1] < 2024 and m.season("forecast", 2025) == m.p["forecast"]["2025"]
    assert m.season("center", 2040) == m.p["center"]["2027"]  # the newest there is


@needs_store
def test_wind_and_rain_do_what_they_should(store):
    calm, windy, wet = (look(store, "2025_12_PIT_CHI", weather=w) for w in (CALM, WINDY, WET))
    for bad in (windy, wet):
        assert bad.total < calm.total - 2
        assert all((bad.mean[k] < calm.mean[k]).all() for k in ("passes", "complete"))
    assert (windy.mean["make"] < calm.mean["make"]).all() and (windy.mean["try_kick"] < calm.mean["try_kick"]).all()


@needs_store
def test_a_dome_ignores_the_forecast(store):
    a, b = (look(store, "2024_15_BUF_DET", weather=w) for w in (CALM, WINDY))
    assert all(np.array_equal(a.shifts[k], b.shifts[k]) for k in a.shifts) and a.used["source"] == "indoors"


@needs_store
def test_an_unannounced_roof_is_a_mix_of_open_and_closed(store):
    early, late = (look(store, "2024_10_NYJ_ARI", weather=WINDY, before=b) for b in (timedelta(days=2), timedelta(minutes=30)))
    assert 0 < early.used["p_outdoors"] < 1 and late.used["p_outdoors"] in (0, 1)
    closed = early.shifts["make"][0] == early.shifts["make"][0].max()
    assert abs(closed.mean() - (1 - early.used["p_outdoors"])) < 0.05


@needs_store
def test_the_same_seed_gives_the_same_draws(store):
    a, b, c = (look(store, "2025_12_PIT_CHI", seed=s) for s in (1, 1, 2))
    assert np.array_equal(a.shifts["complete"], b.shifts["complete"]) and not np.array_equal(a.shifts["complete"], c.shifts["complete"])


@needs_store
def test_near_observed_weather_is_never_used(store):
    """Removing it changes nothing, and before any forecast exists the usual weather for the month is used."""
    clean = Store({n: store.table(n) for n in ("schedule", "gameday", "results")} | {"weather": store.table("weather").filter(pl.col("kind") != "stitched")})
    for game in ("2025_12_PIT_CHI", "2022_05_NYG_GB"):
        assert np.array_equal(look(store, game).shifts["complete"], look(clean, game).shifts["complete"])
    assert look(store, "2025_12_PIT_CHI").used["source"] == "day_ahead"
    assert look(store, "2025_12_PIT_CHI", before=timedelta(days=30)).used["source"] == "none"


@needs_store
def test_effects_average_out_over_a_season(store):
    games = store.table("schedule").filter((pl.col("season") == 2025) & (pl.col("game_type") == "REG"))
    seen = [cn.Model().project(store.view(g["kickoff"] - timedelta(minutes=1)), g, 200) for g in games.iter_rows(named=True)]
    assert abs(np.mean([s.total for s in seen])) < 0.6
    assert all(abs(np.mean([s.mean[k].mean() for s in seen])) < 0.05 for k in seen[0].mean)


@needs_store
def test_the_engine_accepts_the_shifts(store):
    league, scores = League(), []
    for w in (CALM, WET):
        g = Game(league, 20000, 3, shifts=look(store, "2025_12_PIT_CHI", 20000, weather=w).shifts)
        g.play()
        scores.append(g.score.sum(0).mean())
    assert scores[1] < scores[0] - 1.5
