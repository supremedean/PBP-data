"""The odds math: conversions, margins, what may be paired, pushes and fitted distributions."""
import numpy as np
import pytest
from scipy.stats import nbinom

from oddsdb import probability as pr
from sim.calibrate.distribution import mean, over


@pytest.mark.parametrize("american, dec, chance", [(-110, 1.909091, .52381), (100, 2, .5), (-100, 2, .5), (150, 2.5, .4), (-250, 1.4, .714286), (2006, 21.06, .047483)])
def test_conversions(american, dec, chance):
    assert pr.decimal(american) == pytest.approx(dec, abs=1e-5) and pr.implied(american) == pytest.approx(chance, abs=1e-5)
    assert pr.from_decimal(pr.decimal(american)) in (american, -american if abs(american) == 100 else american)


@pytest.mark.parametrize("bad", [0, 50, -99, float("nan")])
def test_impossible_prices_are_refused(bad):
    with pytest.raises(ValueError):
        pr.decimal(bad)


@pytest.mark.parametrize("method", pr.METHODS)
def test_no_vig(method):
    assert pr.no_vig(-110, -110, method) == pytest.approx(.5)
    assert pr.no_vig(-200, 160, method) + pr.no_vig(160, -200, method) == pytest.approx(1)
    assert pr.hold([-110, -110]) == pytest.approx(.045455, abs=1e-5)


def row(side, price, line=20.5, checked=100, **kw):
    return {"source": "s", "source_event": "g", "book": "draftkings", "raw_market": "player_points", "market": "PTS", "period": "game", "source_player": "A", "team": "",
            "side": side, "line": line, "price": price, "status": 0, "checked_at": checked, **kw}


def test_only_real_pairs_lose_their_margin():
    good = [row("over", -110), row("under", -110)]
    assert len(pr.fair_board(good)) == 1
    for other in (row("under", -110, line=21.5), row("under", -110, checked=200), row("under", -110, book="fanduel"), row("under", -110, status=1), row("under", None), row("under", -110, source_player="B")):
        assert pr.fair_board([good[0], other]) == []


def test_spread_sides_have_opposite_lines():
    s = dict(market="SPREAD", raw_market="spreads", source_player=None)
    assert len(pr.fair_board([row("home", -110, -3.5, **s), row("away", -110, 3.5, **s)])) == 1
    assert pr.fair_board([row("home", -110, -3.5, **s), row("away", -110, -3.5, **s)]) == []


def test_expected_value_returns_the_stake_on_a_push():
    assert pr.expected_value(-110, .52381) == pytest.approx(0, abs=1e-4)
    assert pr.expected_value(100, .6, push=.1) == pytest.approx(.9 * .2)


def test_consensus():
    assert pr.consensus({"a": .5, "b": .5}) == pytest.approx(.5)
    assert pr.consensus({"a": .6, "b": .4}) == pytest.approx(.5)
    assert pr.consensus({"a": .6, "b": .4}, {"a": 1}) == pytest.approx(.6)
    assert pr.consensus({}) is None


def test_one_sided_margin_comes_from_the_main_line():
    assert pr.one_sided(-110, (-110, -110)) == pytest.approx(.5)
    assert pr.one_sided(400, (-110, -110)) < pr.implied(400)


@pytest.mark.parametrize("mu, size", [(22, 12), (4.2, 8), (1.1, 3), (68, 4)])
def test_distribution_recovers_the_one_behind_the_lines(mu, size):
    probs = nbinom.pmf(np.arange(600), size, size / (size + mu))
    lines = sorted({np.floor(mu * f) + .5 for f in (.4, .7, 1, 1.4, 1.9)})
    low, got, miss = pr.distribution([(x, over(0, probs, x)) for x in lines])
    assert mean(low, got) == pytest.approx(mu, rel=.02) and miss < .02 and got.sum() == pytest.approx(1)


def test_distribution_needs_three_lines():
    assert pr.distribution([(20.5, .5)]) is None and pr.distribution([(20.5, .5), (24.5, .3), (20.5, .51)]) is None
