"""The market blend, the distribution tools and the graders, on made-up data with known answers."""
import json
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from sim.backtest import edges, lines, props, record, scoring
from sim.calibrate import distribution as ds
from sim.calibrate.market import blend, fit_weight, fit_weights
from sim.ingest.store import Store
from sim.timeutil import UTC, pregame

KICK = datetime(2026, 10, 4, 17, tzinfo=UTC)


# -- market blend ---------------------------------------------------------------------------------------------------

LINE = {"source": "nflverse", "home_by": 3.0, "total": 47.0}


def test_blend_moves_from_the_market_to_our_rating():
    assert blend((20, 24), LINE, {"margin": 0, "total": 0}) == (25, 22)
    assert blend((20, 24), LINE, {"margin": 1, "total": 1}) == (20, 24)
    h, a = blend((20, 24), LINE, {"margin": 0.5, "total": 0.5})
    assert h - a == pytest.approx(-0.5) and h + a == pytest.approx(45.5)


def test_without_a_public_line_our_own_points_come_back_unchanged():
    assert blend((20.1, 24.3), {"source": "none"}) == (20.1, 24.3)


def market_games(share, n=20000):
    """Games whose true margin and total sit `share` of the way from the line to our rating."""
    rng, d = np.random.default_rng(0), {}
    for what, col, sd in (("margin", "spread_line", 6), ("total", "total_line", 4)):
        line = rng.normal(0, sd, n)
        ours = line + rng.normal(0, 3, n)
        d |= {col: line, f"our_{what}": ours, what: line + share * (ours - line) + rng.normal(0, 13, n)}
    return pl.DataFrame(d)


def test_fitted_weight_finds_the_true_one_and_needs_evidence():
    assert fit_weight(market_games(0.4), "margin")[0] == pytest.approx(0.4, abs=0.08)
    assert fit_weights(market_games(0.4))["total"] == pytest.approx(0.4, abs=0.08)
    assert fit_weights(market_games(-0.3)) == {"margin": 0.0, "total": 0.0}


# -- distributions --------------------------------------------------------------------------------------------------

def test_over_leaves_pushes_out():
    low, p = ds.from_sims([0, 1, 2, 2, 3])
    assert ds.over(low, p, 2) == pytest.approx(1 / 3) and ds.over(low, p, 1.5) == pytest.approx(3 / 5)
    assert ds.over(*ds.from_sims([2, 2]), 2) is None


def test_crps_matches_the_sample_formula():
    rng = np.random.default_rng(1)
    x = rng.integers(-5, 30, 400)
    low, p = ds.from_sims(x)
    for y in (-20, -5, 7, 29, 60):
        assert ds.crps(low, p, y) == pytest.approx(np.abs(x - y).mean() - np.abs(x[:, None] - x).mean() / 2)
    assert ds.crps(*ds.from_sims([4]), 9) == 5


def draws(rng, lam, n):
    v = rng.poisson(lam, n)
    low, p = ds.from_sims(rng.poisson(lam, 200_000))
    return low, p, np.array([ds.at_most(low, p, x - 1) for x in v]), np.array([ds.at_most(low, p, x) for x in v])


def test_range_coverage_is_exact_for_small_counts():
    _, _, a, b = draws(np.random.default_rng(2), 1.1, 20_000)
    assert ds.inside(a, b, 0.1, 0.9).mean() == pytest.approx(0.8, abs=0.01)
    assert ds.inside(a, b, 0.25, 0.75).mean() == pytest.approx(0.5, abs=0.01)


def test_recalibration_repairs_a_distribution_that_is_too_low_and_too_narrow():
    rng = np.random.default_rng(3)
    v, (low, p) = np.round(rng.normal(60, 20, 4000)).astype(int), ds.from_sims(np.round(rng.normal(50, 12, 200_000)).astype(int))
    score = lambda q: ds.inside(np.array([ds.at_most(low, q, x - 1) for x in v]), np.array([ds.at_most(low, q, x) for x in v]), 0.1, 0.9).mean()
    fit = ds.Recalibration.fit([ds.at_most(low, p, x - 1) for x in v], [ds.at_most(low, p, x) for x in v])
    _, q = fit.apply(low, p)
    assert score(p) < 0.6 and score(q) == pytest.approx(0.8, abs=0.03)
    assert q.sum() == pytest.approx(1) and (q >= 0).all() and fit.stretch < 1 and fit.shift < 0
    assert np.mean([ds.crps(low, q, x) for x in v[:300]]) < np.mean([ds.crps(low, p, x) for x in v[:300]])


def test_recalibration_leaves_a_good_distribution_alone():
    low, p, a, b = draws(np.random.default_rng(4), 5, 5000)
    fit = ds.Recalibration.fit(a, b)
    assert abs(fit.shift) < 0.1 and abs(fit.stretch - 1) < 0.05
    assert np.allclose(ds.Recalibration().apply(low, p)[1], p)


def test_trust_is_high_for_a_model_that_knows_more_than_the_line_and_zero_for_noise():
    rng = np.random.default_rng(5)
    p = rng.uniform(0.2, 0.8, 20_000)
    assert ds.fit_trust(p, rng.random(20_000) < p)[1] == pytest.approx(1, abs=0.07)
    assert ds.fit_trust(p, rng.random(20_000) < 0.5)[1] < 0.05


@pytest.mark.parametrize("line", [58.5, 58.0])
def test_pulling_toward_a_line_hits_the_target_and_keeps_the_ladder_in_order(line):
    low, p = ds.from_sims(np.random.default_rng(6).poisson(70, 50_000))
    raw = ds.over(low, p, line)
    _, q = ds.toward_line(low, p, line, 0.0, 0.5)
    assert ds.over(low, q, line) == pytest.approx(ds.sigmoid(0.5 * ds.logit(raw)), abs=1e-6)
    ladder = [ds.over(low, q, x + 0.5) for x in range(40, 100)]
    assert (np.diff(ladder) <= 1e-12).all() and q.sum() == pytest.approx(1)


# -- scores ---------------------------------------------------------------------------------------------------------

def test_scores_from_one_game_count_as_one_draw():
    d = np.random.default_rng(7).normal(0.1, 1, 50)
    assert scoring.gap(np.repeat(d, 20), np.repeat(np.arange(50), 20))[1] == pytest.approx(scoring.gap(d, np.arange(50))[1])


def test_buckets_put_the_edges_somewhere():
    assert sum(b[2] for b in scoring.buckets([0, 0.1, 0.55, 1], [0, 0, 1, 1])) == 4


# -- player grader --------------------------------------------------------------------------------------------------

def tiny_store():
    """Three weeks, one game each. A catches passes; B is active but never takes an offensive snap; K kicks."""
    kicks = [KICK + timedelta(weeks=w) for w in range(3)]
    games, late = [f"2026_0{w + 4}_X_Y" for w in range(3)], [k + timedelta(hours=12) for k in kicks]
    base = {"game_id": games, "season": [2026] * 3, "week": [4, 5, 6], "kickoff": kicks}
    as_of = lambda t: pl.Series(t, dtype=pl.Datetime("us", "UTC"))
    stats = ["completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions", "carries", "rushing_yards", "rushing_tds", "receptions", "receiving_yards", "receiving_tds", "fg_made", "pat_made"]
    snap = pl.concat([pl.DataFrame({**base, "gsis_id": [who] * 3, "team": ["X"] * 3, "position": [pos] * 3, "offense_snaps": [off] * 3, "st_snaps": [st] * 3, "as_of": as_of(late)}) for who, pos, off, st in (("A", "WR", 50.0, 0.0), ("B", "WR", 0.0, 9.0), ("K", "K", 0.0, 8.0))])
    week = lambda who, **v: pl.DataFrame({**base, "gsis_id": [who] * 3, "team": ["X"] * 3, "opp": ["Y"] * 3, **{s: pl.Series(v.get(s, [0] * 3), dtype=pl.Int32) for s in stats}, "as_of": as_of(late)})
    # A has no stat row in the third week: he played and caught nothing.
    weekly = pl.concat([week("A", receptions=[5, 3, 0], receiving_yards=[60, 41, 0], receiving_tds=[1, 0, 0])[:2], week("K", fg_made=[2, 1, 0], pat_made=[1, 3, 2])])
    plays = pl.DataFrame({"game_id": [games[0]] * 3, "season": [2026] * 3, "play_type": ["pass", "pass", "no_play"], "complete_pass": [1, 1, 1], "two_point_attempt": [0, 0, 0], "yards_gained": [12, 33, 70],
                          "receiver_player_id": ["A"] * 3, "passer_player_id": ["Q"] * 3, "rusher_player_id": pl.Series([None] * 3, dtype=pl.String), "as_of": as_of([late[0]] * 3)})
    prop = lambda i, who, stat, o, l: [{"espn": str(i), "gsis_id": who, "stat": stat, "kind": k, "line": x, "as_of": kicks[i]} for k, x in (("open", o), ("last", l))]
    prop_rows = prop(0, "A", "RECY", 50.5, 55.5) + prop(1, "A", "RECY", 48.5, 41.0) + prop(2, "A", "RECY", 45.5, 45.5) + prop(0, "B", "RECY", 9.5, 9.5)
    return Store({"schedule": pl.DataFrame({**base, "espn": ["0", "1", "2"], "as_of": as_of([k - timedelta(days=90) for k in kicks])}), "snaps": snap, "player_week": weekly, "plays": plays,
                  "prop_lines": pl.DataFrame(prop_rows, schema_overrides={"as_of": pl.Datetime("us", "UTC")})})


def projection(game, who, stat, sims, as_of):
    low, p = ds.from_sims(sims)
    return pl.DataFrame({"game_id": [game], "gsis_id": [who], "stat": [stat], "as_of": [as_of], "p_play": [1.0], "low": [low], "probs": [p.tolist()]}, schema=props.SCHEMA)


@pytest.fixture(scope="module")
def graded():
    store, sims = tiny_store(), np.random.default_rng(8).poisson(60, 5000)
    games = store.table("schedule")
    mine = pl.concat([projection(g, who, "RECY", sims, pregame(k)) for g, k in games.select("game_id", "kickoff").iter_rows() for who in ("A", "B")])
    return store, mine, props.grade(props.check(mine, store), props.actuals(store, [2026]), props.book_lines(store))


def test_only_players_who_took_a_snap_are_graded_and_a_blank_game_is_zero(graded):
    rows = graded[2]
    assert set(rows["gsis_id"]) == {"A"} and rows["value"].to_list() == [60, 41, 0]


def test_a_result_on_the_line_is_not_a_win_or_a_loss(graded):
    assert props.settled(graded[2]).height == 2 and props.settled(graded[2], "open").height == 3


def test_made_up_lines_come_from_earlier_games_only(graded):
    r = props.made_up_lines(graded[0], [2026], need=1).filter(pl.col("stat") == "RECY").sort("game_id")
    assert r["game_id"].to_list() == ["2026_05_X_Y", "2026_06_X_Y"] and r["last"].to_list() == [60.5, 50.5]


def test_line_moves_count_toward_the_side_the_model_leaned(graded):
    v = props.line_value(graded[2])
    assert (v["n"], v["toward"], v["away"]) == (3, 1, 1)


def test_kicking_and_longest_plays(graded):
    t = {(g, w, s): v for g, w, s, v in props.actuals(graded[0], [2026]).select("game_id", "gsis_id", "stat", "value").iter_rows()}
    assert t["2026_04_X_Y", "K", "KPTS"] == 7 and t["2026_04_X_Y", "A", "LONGREC"] == 33 and t["2026_04_X_Y", "A", "TD"] == 1


@pytest.mark.parametrize("spoil", ["late", "sum", "twice", "column"])
def test_bad_projection_files_are_refused(graded, spoil):
    store, mine, _ = graded
    bad = {"late": lambda: mine.with_columns(pl.lit(KICK + timedelta(weeks=9)).cast(pl.Datetime("us", "UTC")).alias("as_of")), "sum": lambda: mine.with_columns(pl.col("probs").list.eval(pl.element() * 2)),
           "twice": lambda: pl.concat([mine, mine]), "column": lambda: mine.drop("p_play")}[spoil]()
    with pytest.raises(ValueError):
        props.check(bad, store)


@pytest.mark.parametrize("change", [props.trust_lines, lambda r, p: props.recalibrate(r, p, minimum=1)])
def test_calibration_never_uses_the_week_it_adjusts_or_later_ones(graded, change):
    store, mine, rows = graded
    spoiled = rows.with_columns(*[pl.when(pl.col("week") >= 5).then(v).otherwise(pl.col(k)).alias(k) for k, v in (("value", 500), ("below", 0.999), ("through", 1.0))])
    pick = lambda d: d.join(rows.filter(pl.col("week") <= 5).select("game_id", "gsis_id"), on=["game_id", "gsis_id"], how="semi")["probs"].to_list()
    assert pick(change(rows, mine)) == pick(change(spoiled, mine))
    assert change(rows, mine)["probs"].to_list() != change(spoiled, mine)["probs"].to_list()


def test_comparing_a_model_with_itself_finds_nothing(graded):
    r = props.compare(graded[2], graded[2])
    assert r["difference"] == 0 and r["n"] == 2


def test_negative_binomial_has_the_mean_it_was_given():
    p = props.negative_binomial(62, 1.86)
    assert p.sum() == pytest.approx(1) and ds.mean(0, p) == pytest.approx(62, rel=1e-3)


# -- game grader and the site's file ----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def games():
    stamp = lambda t: pl.Series([t], dtype=pl.Datetime("us", "UTC"))
    store = Store({"schedule": pl.DataFrame({"game_id": ["g"], "kickoff": stamp(KICK), "as_of": stamp(KICK - timedelta(days=90))}),
                   "results": pl.DataFrame({"game_id": ["g"], "home_score": [27], "away_score": [20], "as_of": stamp(KICK + timedelta(hours=12))}),
                   "lines": pl.DataFrame({"game_id": ["g"], "spread_line": [3.5], "total_line": [47.0], "home_moneyline": [-150], "away_moneyline": [130], "as_of": stamp(pregame(KICK))})})
    scores = pl.DataFrame({"game_id": ["g"], "season": [2026], "week": [4], "as_of": stamp(pregame(KICK)), "home": [[30, 24, 17, 20]], "away": [[20, 14, 27, 20]]})
    return store, scores


def test_game_grades(games):
    store, scores = games
    r = lines.grade(scores, store).row(0, named=True)
    assert r["win"] == pytest.approx(0.625) and r["margin"] == 2.5 and r["margin_over"] == 0.5 and r["line_win"] == pytest.approx(0.6 / (0.6 + 100 / 230))
    assert lines.summary(lines.grade(scores, store))["total"]["record"] == [0, 0, 1]
    with pytest.raises(ValueError):
        lines.grade(scores.with_columns(pl.lit(KICK).cast(pl.Datetime("us", "UTC")).alias("as_of")), store)


def test_edges_are_paid_at_the_price(games):
    store, scores = games  # home by 10, 10, -10 and 0, final 27-20
    prices = pl.DataFrame({"game_id": ["g"], "home_score": [27], "away_score": [20], "spread_line": [7.0], "total_line": [47.0], "home_spread_odds": [-110], "away_spread_odds": [-110], "home_moneyline": [-150], "away_moneyline": [130], "over_odds": [100], "under_odds": [None]})
    bets, n = edges.replay(scores, prices, store)
    assert n == 1 and bets["market"].to_list() == ["spread", "spread", "win", "win"]  # a total with one price is left out
    assert bets["got"].to_list() == [0, 0, pytest.approx(2 / 3), -1] and bets["sim"].to_list() == [0.5, 0.5, pytest.approx(2 / 3), pytest.approx(1 / 3)]
    assert bets["said"][2] == pytest.approx(0.5 * 2 / 3 - 0.25) and bets["book"][2] + bets["book"][3] == pytest.approx(1)  # a simulated tie returns the bet
    assert edges.summary(bets)["record"] == [1, 1, 2]
    with pytest.raises(ValueError):
        edges.replay(scores.with_columns(pl.lit(KICK).cast(pl.Datetime("us", "UTC")).alias("as_of")), prices, store)


def test_track_record_has_every_field_the_page_reads(graded, games):
    rows = graded[2]
    r = record.build(rows, rows, lines.grade(games[1], games[0]), live=[(2026, 6)], now=KICK)
    assert set(r) == {"schema", "sample", "updated", "from", "to", "lines", "stats", "games", "weeks"}
    assert [s["stat"] for s in r["stats"]] == ["all", "RECY"] and r["stats"][0]["brier"]["book"] is None
    assert [w["live"] for w in r["weeks"]] == [False, True] and r["weeks"][0]["n"] == 1
    assert "NaN" not in json.dumps(r)
    assert record.build(now=KICK)["stats"] == [] and record.build(now=KICK)["games"] is None


def test_props_the_book_reprices_get_their_own_correction():
    from sim.calibrate import trust
    rng = np.random.default_rng(3)
    n, raw = 20_000, rng.uniform(0.2, 0.8, 40_000)
    stat = np.array(["RECY"] * n + ["REC"] * n)
    real = 1 / (1 + ((1 - raw) / raw) ** np.where(stat == "REC", 0.6, 0.1))
    s = trust.fit(raw, rng.random(2 * n) < real, stat)
    assert s["trust"] == pytest.approx(0.1, abs=0.05) and s["priced"]["trust"] == pytest.approx(0.6, abs=0.06)
    p, over = np.append(np.full(6, 0.05), np.full(15, 0.7 / 15)), lambda stat, s: ds.over(*trust.apply(0, p, 5.5, s, stat), 5.5)
    assert over("REC", s) > over("RECY", s) + 0.05
    old = {"lift": s["lift"], "trust": s["trust"]}  # files from before the split
    assert over("REC", old) == over("RECY", old)


def test_a_repriced_prop_is_pulled_toward_the_chance_in_its_price():
    from sim.calibrate import trust
    s, p = {"lift": 0.0, "trust": 0.1, "priced": {"lift": 0.0, "trust": 0.4}, "price": {"lift": 0.05, "trust": 0.2}}, np.full(20, 0.05)
    over = lambda stat, price, s=s: ds.over(*trust.apply(0, p, 5.5, s, stat, price), 5.5)   # 70% before the correction
    logit = lambda v: np.log(v / (1 - v))
    fair = (160 / 260) / (160 / 260 + 100 / 230)
    assert logit(over("REC", [-160, 130])) == pytest.approx(logit(fair) + 0.05 + 0.2 * (logit(0.7) - logit(fair)), abs=1e-6)
    even = over("REC", None)
    assert logit(even) == pytest.approx(0.4 * logit(0.7), abs=1e-6) and over("REC", [-160, None]) == even
    assert over("RECY", [-160, 130]) == over("RECY", None)                                     # there the book moves the line
    assert over("REC", [-160, 130], {k: v for k, v in s.items() if k != "price"}) == even      # settings from before this
    assert set(trust.load()["price"]) == {"lift", "trust"}


def test_the_saved_trust_correction_keeps_a_whole_distribution():
    from sim.calibrate import trust
    s, p = trust.load(), np.full(21, 1 / 21)
    assert 0 <= s["trust"] <= 1 and abs(s["lift"]) < 0.5
    low, q = trust.apply(0, p, 5.5, s, "RECY")
    raw, now = ds.over(0, p, 5.5), ds.over(low, q, 5.5)
    assert abs(np.sum(q) - 1) < 1e-6 and 0.5 - 0.05 < now < raw  # pulled toward an even chance
    assert trust.apply(0, p, None, s, "RECY")[1] is p  # no line, no change
