from datetime import datetime, timezone

import pytest

from oddsdb import schedule
from oddsdb.schedule import DAY, HOUR

NOW = int(datetime(2026, 12, 2, tzinfo=timezone.utc).timestamp())


def test_gap_bands():
    g = schedule.preset("full")["groups"]["lines"]
    assert [schedule.gap(s, g) for s in (2 * DAY, DAY, 7 * HOUR, 6 * HOUR, 2 * HOUR, HOUR, 30, 0, -5)] == [3600, 900, 900, 300, 300, 60, 60, None, None]
    assert schedule.gap(-5, {**g, "live": 30}) == 30
    props = schedule.preset("full")["groups"]["props"]
    assert schedule.gap(8 * DAY, props) is None and schedule.gap(6 * DAY, props) == 3600


def test_next_due():
    g = schedule.preset("standard")["groups"]["props"]
    start = NOW + 10 * DAY
    assert schedule.next_due(None, start, g, NOW) == start - 2 * DAY           # waits for the window
    assert schedule.next_due(None, NOW + HOUR, g, NOW) == NOW
    assert schedule.next_due(NOW, NOW + DAY, g, NOW) == NOW + 6 * HOUR
    assert schedule.next_due(NOW, NOW + 7 * HOUR, g, NOW) == NOW + 2 * HOUR    # the nearer band, once its own gap has passed
    slow = schedule.preset("free")["groups"]["lines"]
    assert schedule.next_due(NOW, NOW + 5 * HOUR, slow, NOW) == NOW + 5 * HOUR - 600
    assert schedule.next_due(NOW, NOW - 1, g, NOW) is None


@pytest.mark.parametrize("name", list(schedule.PRESETS))
def test_each_preset_fits_with_a_tenth_to_spare(name):
    config = schedule.preset(name)
    assert not config["enabled"]
    got = schedule.month(config)
    assert 0 < got["total"] <= 0.9 * schedule.PRESETS[name]["size"]
    each = sum(schedule.cost_per_game(lg, config) * schedule.GAMES[lg] for lg in config["leagues"])
    assert each == pytest.approx(got["total"], abs=2)


def test_full_is_the_target_table():
    groups = schedule.preset("full")["groups"]
    assert all(g["on"] and g["bands"] == schedule.TARGET for g in groups.values()) and set(groups) == set(schedule.ORDER)


def test_load_merges_over_the_preset():
    config = schedule.load({"preset": "lean", "books": ["draftkings"], "groups": {"props": {"on": False}}})
    assert config["books"] == ["draftkings"] and not config["groups"]["props"]["on"] and config["groups"]["props"]["open"]
    assert schedule.regions(["a"] * 11) == 2
    with pytest.raises(ValueError):
        schedule.load({"preset": "huge"})
    assert "standard" in schedule.table()


def test_budget_keeps_the_last_looks():
    config = schedule.preset("standard")
    rich = schedule.Budget(config, 1_000_000, NOW)
    assert rich.allow(100) and all(f == 1 for f in rich.factors.values())
    short = schedule.Budget(config, rich.keep + config["reserve"] + 50, NOW)
    assert short.allow(50) and not short.allow(51)
    assert short.allow(short.keep + 50, last_look=True) and not short.allow(short.keep + 51, last_look=True)
    assert not schedule.Budget(config, None, NOW).allow(1, last_look=True)
    assert schedule.month_end(NOW) == int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp())


def test_budget_widens_far_games_first():
    config = schedule.preset("standard")
    factors = schedule.Budget(config, 75_000, NOW).factors
    order = sorted(factors, key=lambda w: -(w or 1e12))
    assert factors[order[0]] > 1 and factors[order[-1]] == 1
    assert [factors[w] > 1 for w in order] == sorted((factors[w] > 1 for w in order), reverse=True)
