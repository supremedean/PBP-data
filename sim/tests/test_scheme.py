"""The matchup tests: do they find a real effect, stay quiet without one, and use only what was public?"""
from datetime import timedelta

import numpy as np
import polars as pl
import pytest

from sim.backtest import scheme as st
from sim.features import scheme as sc
from sim.ingest import nflverse
from sim.ingest.store import ROOT, Store

IDEA = ("complete", "air", "two_high")


def made_up(effect, seed=0, games=1200):
    rng = np.random.default_rng(seed)
    a, b, w = rng.normal(size=games), rng.normal(size=games), np.full(games, 7.0)
    e = w * (0.05 * a - 0.05 * b + effect * a * b) + rng.normal(0, w ** 0.5)
    season = np.arange(games) % 6 + 2021
    return pl.DataFrame({"season": season, "week": np.arange(games) // 6 % 18 + 1, "posteam": "A", "defteam": "B", "e_complete": e, "w_complete": w, "off_air": a, "def_two_high": b})


def test_a_real_matchup_is_found_and_pays_off_later():
    t = st.Test(made_up(0.2), IDEA)
    assert t.z(t.season <= 2023) > 4 and t.tune()[0].sum() > 0 and t.check()[0].sum() > 0


def test_two_styles_that_only_add_up_are_not_a_matchup():
    z = [st.Test(made_up(0.0, s), IDEA).z(np.ones(1200, bool)) for s in range(200)]
    assert abs(np.mean(z)) < 0.25 and np.mean(np.abs(z) > 1.96) < 0.11


def test_planting_adds_the_effect_asked_for():
    d = made_up(0.0)
    size = [st.Test(x, IDEA).product(np.ones(1200, bool))[0] for x in (d, st.planted(d, IDEA, 0.1))]
    assert abs(size[1] - size[0] - 0.1) < 1e-6


def test_wrong_partners_stay_in_the_same_week():
    d = made_up(0.0)
    order = st.wrong_partners(d, np.random.default_rng(1))
    assert sorted(order) == list(range(len(d))) and (d["week"].to_numpy()[order] == d["week"].to_numpy()).all() and (d["season"].to_numpy()[order] == d["season"].to_numpy()).all()


@pytest.mark.skipif(not (ROOT / "plays.parquet").exists() or not nflverse.path("ngs").exists(), reason="no local files")
def test_styles_wait_until_their_source_is_public():
    store = Store()
    made = sc.rows(store.table("plays"), store.table("ftn"), [2024, 2025])
    assert set(made) == set(sc.SOURCE.values())
    for name, d in made.items():
        assert len(d) and (d["as_of"] - d["kickoff"]).min() >= sc.LAG.get(name, timedelta(days=15))
        assert d.select(pl.col("^w_.*$").min()).min_horizontal().item() >= 0
    # Coverage charting is only released after the season it describes.
    assert (made["coverage"]["as_of"].dt.year() == made["coverage"]["season"] + 1).all()


@pytest.mark.skipif(not (ROOT / "plays.parquet").exists() or not (st.CACHE / "leftovers_2024.parquet").exists() or not nflverse.path("ngs").exists(), reason="no local files")
def test_a_weeks_styles_ignore_everything_published_later(monkeypatch):
    real = sc.rows
    base = pl.read_parquet(st.CACHE / "leftovers_2024.parquet").filter((pl.col("season") == 2024) & (pl.col("week") == 10))
    first = base["kickoff"].min()

    def poisoned(*args):
        late = pl.col("as_of") >= first
        return {k: v.with_columns(pl.when(late).then(1e4).otherwise(pl.col("^r_.*$")).name.keep()) for k, v in real(*args).items()}

    monkeypatch.setattr(st, "TUNE", (2024,)), monkeypatch.setattr(st, "CHECK", ()), monkeypatch.setattr(st, "LAST", ())
    names = [f"{s}_{n}" for s in ("off", "def") for n in sc.TYPICAL]
    # Only the scale constant is taken over the whole period, so compare after removing it.
    scale = lambda d: d.filter(pl.col("week") == 10).sort("game_id", "posteam").select([pl.col(n) / pl.col(n).abs().max() for n in names]).to_numpy()
    clean = scale(st.assemble())
    monkeypatch.setattr(sc, "rows", poisoned)
    assert np.allclose(clean, scale(st.assemble()), atol=1e-6)
