"""Scoring, the betting simulation and the market comparison, on made-up seasons where the truth is known."""
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from firsttd import backtest as bt
from firsttd import market, odds
from sim.timeutil import UTC

PLAYERS = 8                                     # per club, plus "Other"
SEASONS = (2023, 2024, 2025)


def league(seed=0, per=400):
    """(games, rows): outcomes are drawn from the very probabilities the model gives."""
    rng = np.random.default_rng(seed)
    n = per * len(SEASONS)
    p = rng.dirichlet(np.array([20, 30, 17, 27, 3, 3, .6]), n)
    club = lambda a: np.c_[a, 1 - a.sum(1)]
    g = {f"g{i}": p[:, i] for i in range(7)} | {f"b{i}": p[:, i] for i in range(7)}
    for name, idx in (("th", [0, 1, 4]), ("ta", [2, 3, 5])):
        own = club(p[:, idx] + (1 - p[:, idx].sum(1, keepdims=True)) * .85 * p[:, idx] / p[:, idx].sum(1, keepdims=True))
        g |= {f"{name}_{k}": own[:, i] for i, k in enumerate(("rush", "pass", "ret", "none"))}
    g |= {f"{s}_mu_{k}": np.full(n, 1.2) for s in ("home", "away") for k in ("rush", "pass")}
    season = np.repeat(SEASONS, per)
    ids = [f"{s}_{i:04d}" for i, s in enumerate(season)]
    kick = [datetime(int(s), 10, 1, 17, tzinfo=UTC) + timedelta(hours=i % 1000) for i, s in enumerate(season)]
    y = (rng.random(n)[:, None] > p.cumsum(1)).sum(1).clip(0, 6)
    games = pl.DataFrame({"game_id": ids, "season": season, "week": 1, "home_team": "KC", "away_team": "BUF", "kickoff": kick, "y": y, **g}).with_row_index("g")
    k = PLAYERS + 1
    share = {c: rng.dirichlet(np.r_[np.linspace(4, .5, PLAYERS), .3], (n, 2)) for c in ("rush", "pass")}
    who = np.array([(rng.random() > share["rush" if a in (0, 2) else "pass"][i, a // 2].cumsum()).sum() if a < 4 else -1 for i, a in enumerate(y)])
    gi, side, j = (a.ravel() for a in np.meshgrid(np.arange(n), (0, 1), np.arange(k), indexing="ij"))
    hit = (who[gi] == j) & (y[gi] // 2 == side) & (y[gi] < 4)
    base = np.full(len(gi), 1 / k)
    rows = pl.DataFrame({"game_id": np.array(ids)[gi], "g": gi, "season": season[gi], "side": side, "gsis_id": [None if b == PLAYERS else f"{'HA'[a]}{b}" for a, b in zip(side, j)], "p_active": 1.0, "played": True, "ret": 0.0,
                         **{c: share[c.split("_")[0]].ravel() for c in ("rush", "pass", "rush_full", "pass_full")}, "base_rush": base, "base_pass": base, "hit_game": hit, "hit_team": hit, "hit_any": hit})
    return games, rows.with_columns(pl.col("g").cast(pl.UInt32))


@pytest.fixture(scope="module")
def world():
    games, rows = league()
    return games, rows, bt.forecast(games, rows)


def book(world, noise, margin=1.25, seed=1, close=False):
    """Prices for every listed player: the truth, blurred by `noise`, with a margin on top."""
    games, rows, f = world
    rng = np.random.default_rng(seed)
    t = rows.select("game_id", "gsis_id").with_columns(pl.Series("true", f["game"])).filter(pl.col("gsis_id").is_not_null())
    p = t["true"].to_numpy() * np.exp(noise * rng.normal(size=len(t)) - noise ** 2 / 2)
    price = [float(market.from_decimal(max(1 / min(x * margin, .9), 1.02))) for x in p]
    t = t.with_columns(pl.Series("price", price), pl.Series("novig", p), pl.lit("a").alias("book"))
    if close:
        t = t.with_columns(pl.Series("close", [float(market.from_decimal(1 / min(x * margin, .9))) for x in t["true"]]), pl.col("true").alias("close_novig"))
    return t.drop("true")


def test_scores_match_a_plain_loop(world):
    games, rows, f = world
    p, sq = bt.actual(games, rows, f)
    d = rows.with_columns(pl.Series("p", f["game"]))
    for i in range(0, 60):
        mine, y = d.filter(pl.col("g") == i), games["y"][i]
        full = [*mine["p"], *f["dst"][i], f["none"][i]]
        what = mine["hit_game"].arg_max() if y < 4 else len(mine) + y - 4
        assert sum(full) == pytest.approx(1) and p[i] == pytest.approx(full[what])
        assert sq[i] == pytest.approx(sum((x - (k == what)) ** 2 for k, x in enumerate(full)))


def test_a_true_forecast_is_calibrated_and_beats_a_flat_one(world):
    games, rows, f = world
    keep = np.ones(len(games), bool)
    m = bt.compare(games, rows, f, bt.forecast(games, rows, baseline=True), keep)
    ll = next(x for x in m if x["key"] == "player_ll")
    assert ll["high"] < 0 and next(x for x in m if x["key"] == "team_ll")["difference"] == 0
    assert bt.worst_gap(bt.calibrations(rows, f, keep)["game_first"]) < .02


def test_no_prices_no_result(world):
    assert bt.bet(*world, None) is None and bt.versus_market(*world, None) is None and bt.saved_prices(*world, root="/nonexistent") is None


def test_an_exact_book_takes_its_margin_and_a_loose_one_loses(world):
    """Against exact prices every bet loses the margin. When the book is wrong and the model right, the same bets win."""
    exact = bt.bet(*world, book(world, 0.0))
    assert exact["bets"] > 5000 and exact["roi_low"] < 1 / 1.25 - 1 < exact["roi_high"]
    loose = bt.bet(*world, book(world, .6, close=True))
    assert loose["roi_low"] > 0 and loose["clv_low"] > 0 and loose["beat_close"] > .5
    assert loose["thresholds"][2024] in bt.THRESHOLDS and 2023 not in loose["thresholds"]


def test_threshold_never_sees_its_own_season(world):
    """Changing what happened in the last season must not change the threshold used in it."""
    games, rows, f = world
    prices = book(world, .3)
    a = bt.bet(games, rows, f, prices)
    b = bt.bet(games, rows.with_columns(pl.when(pl.col("season") == 2025).then(~pl.col("hit_game")).otherwise(pl.col("hit_game")).alias("hit_game")), f, prices)
    assert a["thresholds"] == b["thresholds"] and a["roi"] != b["roi"]
    assert bt.bet(games, rows, f, prices, least=10 ** 6)["bets"] == 0


def test_voids_are_not_bets_and_the_best_price_is_taken(world):
    games, rows, f = world
    prices = book(world, .3)
    out = (pl.col("gsis_id") == "H0") & ~pl.col("hit_game")
    gone = bt.bet(games, rows.with_columns(pl.when(out).then(False).otherwise(pl.col("played")).alias("played")), f, prices)
    assert gone["void"] == rows.filter(out).height and gone["bets"] < bt.bet(games, rows, f, prices)["bets"]
    worse = prices.with_columns(pl.col("price") - 20, pl.lit("b").alias("book")).filter(pl.col("price") >= 100)
    one, two = bt.bet(games, rows, f, prices), bt.bet(games, rows, f, pl.concat([worse, prices]))
    assert one == two


def test_saved_history_to_result(world, tmp_path):
    """From price snapshots on disk to the market comparison. A price seen in the last hour is only ever the close."""
    games, rows, f = world
    some = pl.concat([games.filter(pl.col("season") == s).head(60) for s in SEASONS])
    prices = book(world, .3)
    saved = {}
    for g in some.iter_rows(named=True):
        board = dict(prices.filter(pl.col("game_id") == g["game_id"]).select("gsis_id", pl.col("price").cast(pl.Int64)).iter_rows())
        first = {**board, "DST:KC": 2500, "DST:BUF": 2500, "NO_TD": 12500}
        odds.add(saved, g["game_id"], g["kickoff"], "a", "first", first, g["kickoff"] - timedelta(hours=5))
        odds.add(saved, g["game_id"], g["kickoff"], "a", "first", {**first, "H0": first["H0"] + 100, "H1": None}, g["kickoff"] - timedelta(minutes=30))
        assert not odds.add(saved, g["game_id"], g["kickoff"], "a", "first", {"H0": 10_000}, g["kickoff"] + timedelta(minutes=1))
    odds.save(tmp_path / "2023-wk01.json", saved)
    got = bt.saved_prices(games, rows, f, root=tmp_path)
    assert len(got) == len(some) * (2 * PLAYERS + 3)
    lead, off = got.filter(pl.col("gsis_id") == "H0"), got.filter(pl.col("gsis_id") == "H1")
    assert (lead["close"] - lead["price"] == 100).all() and off["close"].is_null().all() and off["novig"].is_not_null().all()
    # Everything priced, plus the model's chance for players the board leaves out, is the whole market.
    gid = some["game_id"][0]
    rest = float(sum(p for p, a, w in zip(f["game"], rows["game_id"], rows["gsis_id"]) if a == gid and w is None))
    assert got.filter(pl.col("game_id") == gid)["novig"].sum() == pytest.approx(1 - rest)
    v = bt.versus_market(games, rows, f, got)
    assert v["games"] == len(some) and v["log_loss_model"] > 0 and v["blend_weight"] is not None
    b = bt.bet(games, rows, f, got, least=20)
    assert b["bets"] > 0 and {"roi", "roi_low", "roi_high", "clv", "beat_close"} <= set(b)


def test_versus_market_favors_whoever_is_right(world):
    v = bt.versus_market(*world, book(world, .8).with_columns((pl.col("novig") / pl.col("novig").sum().over("game_id") * .92)))
    assert v["difference"][2] < 0 and v["blend_weight"] > .7


def test_a_dial_ships_only_when_it_helps_later_seasons(world):
    """Shares that are too flat need sharpening, and honest ones do not. No season is corrected by a dial that saw it."""
    games, rows, _ = world
    assert bt.fit_calibration(games, rows)["power"] == 1.0
    k = rows["g"].to_numpy() * 2 + rows["side"].to_numpy()
    flat = rows.with_columns(pl.Series(c, bt.joint.sharpen(rows[c].to_numpy(), k, .5)) for c in ("rush", "pass", "rush_full", "pass_full"))
    cal = bt.fit_calibration(games, flat)
    assert cal["tried"]["power"]["ships"] and 1.5 < cal["power"] <= 1.6 and cal["walk"]["2023"]["power"] == 1.0
    changed = flat.with_columns(pl.when(pl.col("season") == 2025).then(pl.col("rush").reverse().over("g", "side")).otherwise(pl.col("rush")).alias("rush"))
    assert bt.fit_calibration(games, changed)["walk"]["2025"] == cal["walk"]["2025"]
    f = bt.walk_forecast(games, flat, cal)
    first = (games["season"] == 2023).to_numpy()[rows["g"].to_numpy()]
    assert np.allclose(f["game"][first], bt.forecast(games, flat)["game"][first]) and not np.allclose(f["game"][~first], bt.forecast(games, flat)["game"][~first])


def test_the_anytime_dial_keeps_the_order(world):
    games, rows, f = world
    for tilt in ((-.5, 1.0), (.5, 1.0), (.8, 1.7)):
        x = bt.forecast(games, rows, tilt=tilt)
        assert np.allclose(x["team"], f["team"]) and (x["any"] >= x["team"] - 1e-12).all() and (x["any"] <= 1).all()
        if tilt[1] == 1:
            assert (x["any"] >= f["any"]).all() if tilt[0] > 0 else (x["any"] <= f["any"]).all()


def test_2026_is_not_part_of_development():
    assert bt.SEASONS == (2021, 2025)
