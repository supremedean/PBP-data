"""A new correction takes over only after beating the old one on games neither was fitted on."""
from datetime import timedelta

import numpy as np
import pytest

from picks import refit
from sim.timeutil import iso, utc

START = utc("2026-12-29T14:00Z")
week = lambda n: START + timedelta(days=7 * n)
settings = lambda n, **k: {"trust": .25, "last": iso(week(n)), **k}
result = lambda low, high: {"props": 900, "games": 16, "gap": (low + high) / 2, "range": [low, high]}


def run(path, n, found, seen=None):
    def score(new, old, since):
        if seen is not None:
            seen.append(since)
        return found
    return refit.step(path, settings(-1), week(n), lambda: settings(n - .1, trust=.3), score)


def test_a_new_version_waits_then_takes_over_when_it_is_better(tmp_path):
    f, seen = tmp_path / "v.jsonl", []
    assert run(f, 0, None) is None   # nothing to compare yet
    assert [x["event"] for x in refit.read(f)] == ["in use", "new"]
    assert run(f, 1, result(-.002, .001), seen) is None and refit.read(f)[-1]["event"] == "still waiting"
    assert seen == [week(-.1)]       # only games after the newest one it was fitted on
    assert run(f, 2, result(-.003, -.001))["trust"] == .3
    assert refit.read(f)[-1]["event"] == "switched" and refit.read(f)[-1]["replaced"] == settings(-1)


def test_a_version_that_proves_nothing_is_dropped_after_four_weeks(tmp_path):
    f = tmp_path / "v.jsonl"
    for n in range(5):
        assert run(f, n, result(-.002, .001)) is None
    assert [x["event"] for x in refit.read(f)] == ["in use", "new", "still waiting", "still waiting", "still waiting", "dropped", "new"]


def test_the_nfl_correction_is_judged_with_the_numbers_of_each_prop(tmp_path):
    import polars as pl
    rng, stats = np.random.default_rng(2), np.array(["REC", "RECY"] * 3000)
    raw = rng.uniform(.2, .8, 6000)
    hit = rng.random(6000) < refit.sigmoid(np.where(stats == "REC", .8, 0) * refit.logit(raw))
    d = pl.DataFrame({"game_id": [f"g{i // 60}" for i in range(6000)], "kickoff": [week(1)] * 6000, "stat": stats, "p_raw": raw, "hit": hit})
    old = {"lift": 0., "trust": .4, "props": 9, "last_kickoff": iso(week(-2))}
    new = {"lift": 0., "trust": 0., "priced": {"lift": 0., "trust": .8}, "props": 9, "last_kickoff": iso(week(0))}
    f = tmp_path / "v.jsonl"
    assert refit.nfl(f, old, week(0), d, lambda _: new) is None
    assert refit.nfl(f, old, week(2), d, lambda _: new) == new
    f.unlink()
    price = {"price": {"lift": .07, "trust": .2}}      # fitted once: a refit neither drops nor changes it
    assert refit.nfl(f, {**old, **price}, week(0), d, lambda _: new) is None
    assert refit.nfl(f, {**old, **price}, week(2), d, lambda _: new) == {**new, **price}


def test_too_few_games_never_switch():
    d = refit.compare([.9] * 400, [.5] * 400, np.ones(400), np.repeat(range(5), 80))
    assert d["gap"] < 0 and d["range"] is None


def test_the_pull_is_found_again_and_held_by_earlier_evidence():
    rng = np.random.default_rng(1)
    book, raw = rng.normal(0, .3, 60000), rng.normal(0, .5, 60000)
    hit = (rng.random(60000) < refit.sigmoid(book + .3 * (raw - book))).astype(float)
    assert refit.fit_pull(raw, book, hit, .1, 0) == pytest.approx(.3, abs=.05)
    assert refit.fit_pull(raw[:300], book[:300], hit[:300], .1, 27000) == pytest.approx(.1, abs=.02)
