"""The market blend: sums, order, incomplete boards, players who may sit, and hidden edges."""
import json

import numpy as np
import pytest

from firsttd import blend, export, market

CLUBS = ["KC", "BUF"]


def game(seed=0, each=8):
    """One made-up game whose model numbers already obey the rules on sums and order."""
    rng = np.random.default_rng(seed)
    names = [f"{s}{i}" for s in "HA" for i in range(each)]
    names.insert(each, None), names.append(None)
    side = np.repeat([0, 1], each + 1)
    share = np.r_[rng.dirichlet(np.r_[np.linspace(4, .5, each), .3]) * .51, rng.dirichlet(np.r_[np.linspace(4, .5, each), .3]) * .43]
    first = share + rng.uniform(.1, .5) * share * np.where(side == 0, .49, .57)
    return {"names": names, "side": side, "game": share, "team": first, "anytime": first + .4 * (1 - first) * share / share.max(), "dst": np.array([.028, .026]), "none": .006, "clubs": CLUBS, "active": np.ones(len(names))}


def board(g, truth=None, margin=1.22, drop=()):
    p = g["game"] if truth is None else truth
    return {n: market.from_decimal(max(1 / min(x * margin, .95), 1.01)) for n, x in zip(g["names"], p) if n and n not in drop}


def moved(g, seed=1, noise=.5):
    p = g["game"] * np.exp(noise * np.random.default_rng(seed).normal(size=len(g["game"])))
    return p * g["game"].sum() / p.sum()


@pytest.mark.parametrize("weight", [0, .3, 1])
@pytest.mark.parametrize("seed", range(12))
def test_every_game_sums_to_one_in_order(seed, weight):
    g = game(seed)
    b = blend.blend(**g, boards={"a": board(g, moved(g, seed, 1.2)), "b": board(g, moved(g, seed + 50, 1.2), drop=("H1", "A3"))}, weight=weight)
    assert b["game"].sum() + b["dst"].sum() + b["none"] == pytest.approx(1, abs=1e-9)
    assert (b["game"] >= 0).all() and (b["game"] <= b["team"] + 1e-12).all() and (b["team"] <= b["any"] + 1e-12).all() and (b["any"] <= 1).all()
    for s in (0, 1):
        assert b["team"][g["side"] == s].sum() + b["dst"][s] <= 1 + 1e-9


def test_weight_zero_is_the_market_and_one_is_the_model():
    g = game()
    truth = moved(g)
    zero, one = (blend.blend(**g, boards={"a": board(g, truth)}, weight=w) for w in (0, 1))
    listed = np.array([n is not None for n in g["names"]])
    clean = market.devig_first(board(g, truth), unlisted=float(g["game"][~listed].sum()), no_td=g["none"], dst=float(g["dst"].sum()))["p"]
    assert np.allclose(zero["game"][listed], [clean[n] for n in g["names"] if n], atol=1e-9)
    assert np.allclose(zero["game"][~listed], g["game"][~listed], atol=1e-9)
    for k, old in (("game", "game"), ("team", "team"), ("any", "anytime")):
        assert np.allclose(one[k], g[old])


def test_prices_that_agree_with_the_model_change_nothing():
    g = game(3)
    p = g["game"].copy()
    b = blend.follow(p, p, g["team"], g["anytime"], g["side"], *[np.array([p[g["side"] == s].sum() for s in (0, 1)])] * 2)
    assert np.allclose(b[0], g["team"]) and np.allclose(b[1], g["anytime"])


def test_a_player_the_market_likes_more_goes_up_everywhere():
    g = game(4)
    truth = g["game"].copy()
    truth[0], truth[1] = truth[1], truth[0]
    b = blend.blend(**g, boards={"a": board(g, truth)}, weight=0)
    up, down = (0, 1) if truth[0] > g["game"][0] else (1, 0)
    assert all(b[k][up] > g[o][up] and b[k][down] < g[o][down] for k, o in (("game", "game"), ("team", "team"), ("any", "anytime")))


def test_incomplete_and_broken_boards_are_refused():
    g = game()
    top = sorted((n for n in g["names"] if n), key=lambda n: -g["game"][g["names"].index(n)])[:5]
    for prices, why in ((board(g, drop=top), "missing"), (board(g, margin=2.4), "add to"), (board(g, margin=.6), "add to"), ({"H0": 600}, "fewer")):
        b = blend.blend(**g, boards={"a": prices}, weight=0)
        assert b["game"] is None and why in b["refused"]["a"]
    both = blend.blend(**g, boards={"bad": board(g, margin=2.4), "good": board(g)}, weight=0)
    assert both["books"] == ["good"] and "bad" in both["refused"]


def test_a_player_who_is_out_gets_nothing_and_a_doubtful_one_is_priced_as_if_he_plays():
    names, model = ["out", "doubt", "sure", "other:0"], np.array([0, .2, .4, .4])
    p, why = blend.complete({"out": 400, "doubt": 200, "sure": 200, "?x": 300}, names, np.array([0, .3, .45, .25]), np.array([0, .5, 1, 1]))
    assert why is None and p[0] == 0 and p.sum() == pytest.approx(1)
    assert p[1] < p[2] * .55                                              # the same price, but half the time his bet is refunded
    assert blend.complete({"out": 400, "doubt": 200}, names, model, np.array([0, .5, 1, 1]))[0] is None


def test_unknown_names_take_their_part_of_the_margin():
    g = game(5)
    names = [n or f"other:{s}" for n, s in zip(g["names"], g["side"])] + ["DST:KC", "DST:BUF", "NO_TD"]
    model = np.r_[g["game"], g["dst"], g["none"]]
    plain, _ = blend.complete(board(g), names, model, np.ones(len(names)))
    odd, _ = blend.complete({**board(g), "?oddspapi 5": 1200}, names, model, np.ones(len(names)))
    assert odd.sum() == pytest.approx(1) and odd[0] < plain[0] and odd[names.index("other:0")] > plain[names.index("other:0")]


def test_settings_ship_with_the_market_in_charge_and_edges_hidden(tmp_path):
    assert blend.settings() == {"model_weight": 0.0, "edges_shown": False}
    assert blend.settings(tmp_path / "none.json") == {"model_weight": 0.0, "edges_shown": False}
    (tmp_path / "x.json").write_text(json.dumps({"model_weight": 1.2}))
    with pytest.raises(ValueError):
        blend.settings(tmp_path / "x.json")


def export_rows(g):
    return [{"gsis_id": n, "side": "home" if s == 0 else "away", "p_active": a, "rush": .5 / 9, "pass": .5 / 9, "return": .02, "game_first": float(x), "team_first": float(y), "anytime": float(z)} for n, s, a, x, y, z in zip(g["names"], g["side"], g["active"], g["game"], g["team"], g["anytime"])]


def test_export_moves_the_team_numbers_with_the_players():
    g = game(6)
    rows, off = export_rows(g), [g["game"][g["side"] == s].sum() for s in (0, 1)]
    p = {"game": [off[0] * .4, off[0] * .6, off[1] * .4, off[1] * .6, *g["dst"], g["none"]]}
    total = sum(p["game"])
    p["game"] = [x / total for x in p["game"]]
    for r in rows:
        for k in export.CHANCES:
            r[k] /= total
    dst, first = {"home": g["dst"][0] / total, "away": g["dst"][1] / total}, {"home": [0, 0, 0, .05], "away": [0, 0, 0, .08]}
    out = export.with_market(rows, dst, p, first, CLUBS, {"a": board(g, moved(g))}, blend.settings())
    assert sum(out["game"]) == pytest.approx(1) and out["books"] == ["a"]
    assert sum(r["game_first"] for r in rows) + sum(out["dst"].values()) + out["game"][6] == pytest.approx(1)
    for i, s in enumerate(export.SIDES):
        scored_first = sum(r["game_first"] for r in rows if r["side"] == s) + out["dst"][s]
        assert out["game"][2 * i] + out["game"][2 * i + 1] + out["game"][4 + i] == pytest.approx(scored_first)
        assert scored_first < out["first_for_team"][s] < 1
    assert any(abs(r["game_first"] - r["model_first"]) > .01 for r in rows)
    alone = export_rows(g)
    same = export.with_market(alone, dst, p, first, CLUBS, {}, blend.settings())
    assert same["books"] == [] and all(r["game_first"] == r["model_first"] for r in alone)


def test_edges_are_left_out_of_the_files():
    r = {"p_active": 1.0, "game_first": .2, "anytime": .5}
    books = {"DraftKings": {"game_first": {"price": 900, "novig": .09, "at": "x"}, "anytime": {"price": 150, "novig": .38, "at": "x"}}}
    shown, hidden = export.priced(books, r, True)["DraftKings"], export.priced(books, r, False)["DraftKings"]
    for k in ("game_first", "anytime"):
        assert {"edge", "ev"} <= set(shown[k]) and not {"edge", "ev"} & set(hidden[k]) and hidden[k]["price"] == shown[k]["price"]
