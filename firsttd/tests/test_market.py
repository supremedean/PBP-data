"""Prices, margins, settlement and blending."""
import json

import numpy as np
import pytest

from firsttd import market as mk

BOARD = {"a": 450, "b": 600, "c": 700, "d": 1000, "e": 1400, "f": 2500, "g": 5000, "h": 10000, "DST:KC": 2000, "DST:BUF": 2200, "NO_TD": 8000, "i": 650, "j": 800, "k": 900, "l": 1200}


def test_price_conversions():
    assert mk.decimal(150) == 2.5 and mk.decimal(-200) == 1.5 and mk.decimal(100) == mk.decimal(-100) == 2
    assert mk.implied(300) == 0.25
    assert mk.fair(0.25) == 300 and mk.fair(0.5) == 100 and mk.fair(0.75) == -300 and mk.fair(0) is None and mk.fair(1) is None
    for bad in (50, 0, float("nan")):
        with pytest.raises(ValueError):
            mk.decimal(bad)


@pytest.mark.parametrize("method", mk.METHODS)
@pytest.mark.parametrize("total", [1.0, 0.97, 0.8])
def test_margin_removal_adds_up_and_keeps_the_order(method, total):
    q = np.array([mk.implied(v) for v in BOARD.values()])
    p = mk.devig(q, total, method)
    assert p.sum() == pytest.approx(total, abs=1e-9) and (p > 0).all()
    assert (np.argsort(p, kind="stable") == np.argsort(q, kind="stable")).all()


def test_power_and_shin_take_more_off_longshots():
    q = np.array([mk.implied(v) for v in BOARD.values()])
    assert q.sum() > 1.1
    cut = {m: mk.devig(q, 1, m) / q for m in mk.METHODS}
    long, short = q.argmin(), q.argmax()
    assert cut["multiplicative"][long] == pytest.approx(cut["multiplicative"][short])
    for m in ("power", "shin"):
        assert cut[m][long] < cut[m][short]


@pytest.mark.parametrize("method", mk.METHODS)
def test_odd_books_still_solve(method):
    assert mk.devig([0.2, 0.3], 1, method).sum() == pytest.approx(1)               # sums below 1
    assert mk.devig([0.5, 0.5], 1, method) == pytest.approx([0.5, 0.5])
    assert mk.devig([0.9, 0.9, 0.9], 1, method) == pytest.approx([1 / 3] * 3)
    assert mk.devig(np.full(60, 0.05), 1, method).sum() == pytest.approx(1)
    assert len(mk.devig([], 1, method)) == 0
    assert mk.devig([0.97, 0.3], 0.9, method).sum() == pytest.approx(0.9)


def test_shin_recovers_known_probabilities():
    p, z = np.array([0.5, 0.3, 0.15, 0.05]), 0.03
    q = np.sqrt((z * p + (1 - z) * p ** 2))                                         # Shin's prices, up to scale
    q = q * q.sum()
    assert mk.devig(q, 1, "shin") == pytest.approx(p, abs=1e-6)


def test_unlisted_outcomes_get_the_leftover():
    full = mk.devig_first(BOARD, unlisted=0.02)
    assert full["leftover"] == pytest.approx(0.02) and sum(full["p"].values()) == pytest.approx(0.98) and full["hold"] > 0
    some = mk.devig_first({k: v for k, v in BOARD.items() if k != "NO_TD" and not k.startswith("DST")}, unlisted=0.02, no_td=0.005, dst=0.05)
    assert some["leftover"] == pytest.approx(0.075) and set(some["assumed"]) == {"unlisted", "no_td", "dst"}
    assert "d" not in mk.devig_first({**BOARD, "d": None})["p"]


def test_what_the_book_leaves_out_comes_from_the_model():
    left = mk.unpriced({"a": 500, "DST:KC": 2000, "b": None}, {"a": .2, "b": .1, "c": .05}, .02, {"KC": .03, "BUF": .025}, .006)
    assert left == pytest.approx({"unlisted": .1 + .05 + .02 + .025, "no_td": .006, "dst": .055})
    board = mk.devig_first({"a": 500, "DST:KC": 2000}, **left)
    assert board["leftover"] == pytest.approx(.195 + .006)                          # a defense is priced, so dst is not added again
    assert mk.unpriced({"a": 500}, {"a": .2}, .02, {"KC": .03, "BUF": .025}, .006)["unlisted"] == pytest.approx(.02)


def test_closing_value():
    assert mk.closing_value(1000, 1 / 11) == pytest.approx(0) and mk.closing_value(1200, .1) == pytest.approx(.3)


def test_anytime_is_marked_as_assumed():
    r = mk.devig_anytime({"a": -150, "b": 120, "c": 250, "d": 400, "e": 900}, 1.5)
    assert r["assumed"] is True and sum(r["p"].values()) == pytest.approx(1.5) and max(r["p"].values()) < 1
    assert mk.devig_anytime({"a": -150}, 3)["p"] == {}
    assert 3.5 < mk.expected_scorers(45) < 4.5 and mk.expected_scorers(50) > mk.expected_scorers(40)


def test_team_view():
    v = mk.team_view({"a": 0.3, "b": 0.2, "DST:KC": 0.03, "NO_TD": 0.01, "x": 0.1}, {"a": "KC", "b": "BUF"})
    assert v == pytest.approx({"KC": 0.3, "BUF": 0.2, "KC dst": 0.03, "none": 0.01, "unknown": 0.1})


BOOKS = {"yes": {"returner_credited_to_player": {"value": True, "verified": True}, "enters_after_first_td": {"value": "void", "verified": True}},
         "loss": {"returner_credited_to_player": {"value": False, "verified": True}, "enters_after_first_td": {"value": "loss", "verified": True}},
         "guess": {"returner_credited_to_player": {"value": True, "verified": False}, "enters_after_first_td": {"value": "void", "verified": False}}}


def test_each_book_settles_by_its_own_rules():
    s = lambda b: mk.settle_first(b, 0.10, 0.01, 0.2, 0.05, BOOKS)
    assert (s("yes")["win"], s("yes")["void"]) == pytest.approx((0.11, 0.25)) and s("yes")["notes"] == []
    assert (s("loss")["win"], s("loss")["void"]) == pytest.approx((0.10, 0.20)) and s("loss")["notes"] == []
    for unknown in ("guess", "not a book"):                                         # nothing unconfirmed helps the bet, and it says so
        assert (s(unknown)["win"], s(unknown)["void"]) == pytest.approx((0.10, 0.20)) and len(s(unknown)["notes"]) == 2
    for b in BOOKS:
        assert sum(s(b)[k] for k in ("win", "void", "lose")) == pytest.approx(1)


def test_expected_value():
    assert mk.value(900, 0.1) == pytest.approx(0) and mk.value(1000, 0.1) == pytest.approx(0.1)
    assert mk.value(900, 0.05, void=0.5) == pytest.approx(0)                        # half the bets are refunded
    assert mk.value(900, 0, void=1) == 0
    q = mk.quote(900, {"win": 0.06, "void": 0.5}, novig=0.09, at="t")
    assert q["edge"] == pytest.approx(0.03) and q["ev"] == pytest.approx(0.1) and q["price"] == 900


def test_blend_weight_finds_the_better_source():
    rng = np.random.default_rng(3)
    good, bad = [], []
    for _ in range(600):
        truth = rng.dirichlet(np.ones(8))
        noise = mk.pool(truth, rng.dirichlet(np.ones(8)), 0.4)
        y = rng.choice(8, p=truth)
        good.append((truth, noise, y))
        bad.append((noise, truth, y))
    a, b = mk.learn_weight(good), mk.learn_weight(bad)
    assert a["w"] > 0.7 and b["w"] < 0.3
    for r in (a, b):
        assert r["loss"] <= min(r["loss_model"], r["loss_market"]) + 1e-9
    assert mk.learn_weight(good[:10])["w"] is None
    assert mk.pool([0.5, 0.5], [0.9, 0.1], 0).tolist() == pytest.approx([0.9, 0.1])


def test_method_comparison_scores_each_method():
    r = mk.compare_methods([(BOARD, "a"), (BOARD, "someone else")])
    assert set(r) == set(mk.METHODS) and all(v > 0 for v in r.values())


def test_rules_file_never_hides_a_guess():
    books = mk.rules()
    fields = {"overtime_counts", "dst_counts", "special_teams_in_dst", "returner_credited_to_player", "void_if", "enters_after_first_td", "no_td_listed"}
    assert {"draftkings", "fanduel", "caesars", "betmgm", "fanatics", "kalshi"} <= set(books)
    for name, b in books.items():
        assert fields <= set(b) and b["source"].startswith("https://") and b["checked"]
        for f in fields:
            assert isinstance(b[f]["verified"], bool)
            assert not (b[f]["value"] is None and b[f]["verified"]), (name, f)
    assert mk.rule("fanduel", "special_teams_in_dst") == (False, True) and mk.rule("nobody", "void_if") == (None, False)
    json.dumps(books)
