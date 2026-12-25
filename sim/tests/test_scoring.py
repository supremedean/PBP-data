"""The shared usage module: made-up clubs first, then the real store when it has been built."""
from datetime import timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from sim.features import scoring as sc
from sim.ingest.store import Store
from sim.timeutil import pregame

P = sc.load_params()
REAL = Path(__file__).resolve().parents[2] / "firsttd" / "cache" / "store"
real = pytest.mark.skipif(not (REAL / "opps.parquet").exists(), reason="no local store")
GAME, TEAM, DATED = "2026_12_CAR_TB", "TB", ["snaps", "opps", "plays", "touchdowns", "rosters", "injuries", "depth", "gameday"]


def club(**over):
    """Two quarterbacks, three backs, four receivers, two tight ends. Rates are decayed totals over the snaps counted."""
    who = ["QB1", "QB2", "RB1", "RB2", "RB3", "WR1", "WR2", "WR3", "WR4", "TE1", "TE2"]
    group = np.array([0, 0, 1, 1, 1, 2, 2, 2, 2, 3, 3])
    share = np.array([1, 0, .65, .35, .05, .9, .8, .6, .2, .8, .4])
    prior = np.array(P["rate_prior"])
    order = np.array([0, 1, 0, 1, 2, 0, 1, 2, 3, 0, 1])
    snaps = share * 400
    raw = {"ids": who, "group": group, "order": order, "qb_rank": np.where(group == 0, order, 99), "weight": np.full(11, 4.0), "share": share * 4.0, "snaps": snaps, "rates": snaps[:, None] * prior[group, 0], "p_active": np.ones(11), "recent": np.ones(11, bool), "total": np.array([1.0, 1.05, 2.5, 1.2]), "fresh": np.ones(11)}
    raw["p_active"][1] = 1.0
    return {**raw, **over}


def test_shares_add_to_one_whoever_plays():
    rng = np.random.default_rng(3)
    for _ in range(40):
        s = sc.shares(club(p_active=rng.choice([0, 0.02, 0.4, 0.7, 1.0], 11)), P)
        for k in sc.SHARES:
            assert s[k].sum() == pytest.approx(1, abs=1e-9) and (s[k] >= 0).all()


def test_an_absent_player_gets_nothing_and_his_share_goes_to_the_next_man():
    before = sc.shares(club(), P)["rush"]
    out = np.ones(11)
    out[2] = 0
    after = sc.shares(club(p_active=out), P)["rush"]
    gain = after - before
    assert after[2] == 0 and after.sum() == pytest.approx(1)
    assert gain[3] == max(gain) and gain[3] > 0.4 * before[2]
    quarterback = np.ones(11)
    quarterback[0] = 0
    assert sc.shares(club(p_active=quarterback), P)["rush"][1] > 3 * before[1]


def test_a_doubtful_player_is_between_playing_and_sitting():
    share = lambda p: sc.shares(club(p_active=np.r_[1, 1, p, np.ones(8)]), P)["rush"]
    lo, mid, hi = share(0.0), share(0.5), share(1.0)
    assert mid == pytest.approx((lo + hi) / 2)


def test_backup_with_a_lucky_touchdown_does_not_look_like_a_starter():
    raw = club()
    raw["snaps"][4], raw["share"][4], raw["weight"][4] = 8, 0.12, 1.0
    raw["rates"][4] = 0
    for name, v in (("x_rush", 0.6), ("carries", 2), ("carries_5", 2), ("rush_tds", 1)):
        raw["rates"][4, sc.RATES.index(name)] = v
    s = sc.shares(raw, P)["rush"]
    assert s[4] < 0.4 * s[2] and s[4] < s[3]


def log(shares, touches):
    """One player's game log, with everything summarize() reads."""
    n = len(shares)
    snaps = np.round(np.array(shares) * 65)
    base = {"gsis_id": ["p"] * n, "team": ["AAA"] * n, "season": [2026] * n, "game_id": [str(i) for i in range(n)], "offense_snaps": snaps, "offense_pct": np.array(shares, float), "back": list(range(n - 1, -1, -1)), "partial": [s < 0.25 for s in shares]}
    return pl.DataFrame({**base, **{c: (np.array(touches, float) if c in ("carries", "x_rush") else np.zeros(n)) for c in sc.RATES}})


def test_six_snaps_count_as_six_snaps():
    full, cut = log([.7] * 6, [14] * 6), log([.7] * 5 + [6 / 65], [14] * 5 + [2])
    a, b = (sc.summarize(x, 2026, P).row(0, named=True) for x in (full, cut))
    rate = lambda r: r["carries"] / r["snaps"]
    assert rate(b) == pytest.approx(rate(a), rel=0.03)
    # His projected playing time falls, but nowhere near as far as if it had been a whole game.
    usual, now = a["share"] / a["weight"], b["share"] / b["weight"]
    whole = sc.summarize(cut.with_columns(pl.lit(False).alias("partial")), 2026, P).row(0, named=True)
    assert whole["share"] / whole["weight"] < now < usual and usual - now < 0.6 * (usual - whole["share"] / whole["weight"])


def test_touchdown_counts_and_anytime():
    mu = {"rush": 1.0, "pass": 1.6}
    d = sc.touchdown_counts(mu, P)
    assert d.sum() == pytest.approx(1) and (d * np.arange(len(d))).sum() == pytest.approx(2.6)
    assert sc.anytime(1.0, 1.0, mu, P) == pytest.approx(1 - d[0])
    assert 0 == sc.anytime(0, 0, mu, P) < sc.anytime(0.2, 0.1, mu, P) < sc.anytime(0.3, 0.1, mu, P)


def test_a_long_absence_lowers_a_role_and_teammates_gain():
    fresh = np.ones(11)
    fresh[2] = 0.6
    a, b = sc.shares(club(), P)["snaps"], sc.shares(club(fresh=fresh), P)["snaps"]
    assert b[2] < a[2] and b[3] > a[3]
    assert P["absent"][0] == 1 and all(0 < x <= 1 for x in P["absent"])


def test_a_missed_practice_before_the_final_report_is_not_a_clean_bill():
    p = lambda *a, **k: sc.listed_chance(*a, P, **k)
    miss = "Did Not Participate In Practice"
    assert p("Out", miss, pending=True) < 0.05 and p("Questionable", miss, pending=True) == p("Questionable", miss)
    assert p(None, miss, pending=True) < p(None, "Limited Participation in Practice", pending=True) < p(None, "Full Participation in Practice", pending=True)
    assert p(None, miss, pending=True) < p(None, miss) < p(None, miss, rest=True) == p(None, miss, rest=True, pending=True)
    assert P["p_next"]["Out"] < P["p_next"]["Doubtful"] < P["p_next"]["Questionable"] < 1


# -- the real store --------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def store():
    full = Store(root=REAL)
    names = ["schedule", "lines", "results", *DATED]
    # Two seasons are all the module looks at.
    recent = {n: full.table(n).filter(pl.col("as_of") > pl.datetime(2025, 5, 1, time_zone="UTC")) for n in names}
    return Store({**recent, "schedule": full.table("schedule")})


@pytest.fixture(scope="module")
def kickoff(store):
    return store.table("schedule").filter(pl.col("game_id") == GAME)["kickoff"][0]


def answer(store, at, game=GAME, team=TEAM):
    u = sc.Usage(store.view(at))
    return u.team(game, team), u.team_touchdowns(game, team, 23.0)


def steady(x):
    """The same answer with floats rounded to 12 digits."""
    if isinstance(x, dict):
        return {k: steady(v) for k, v in x.items()}
    return [steady(v) for v in x] if isinstance(x, (list, tuple)) else round(x, 12) if isinstance(x, float) else x


@real
def test_real_shares_add_to_one(store, kickoff):
    rows, mu = answer(store, pregame(kickoff))
    for k in (*sc.SHARES, "return"):
        assert sum(r[k] for r in rows) == pytest.approx(1)
    assert rows[-1]["gsis_id"] is None and len(rows) > 12 and 0.5 < mu["rush"] < 1.6 and 0.8 < mu["pass"] < 2.4
    assert all(0 <= r["snaps"][1] <= r["snaps"][0] <= r["snaps"][2] <= 1 for r in rows)
    logs = [r["usage"]["recent"] for r in rows if r["gsis_id"] and r["usage"]["recent"]]
    assert logs and all(len(x) <= 8 and x == sorted(x, key=lambda g: g["game"][:7]) for x in logs)


@real
def test_later_rows_change_nothing(store, kickoff):
    at = pregame(kickoff)
    late = pl.col("as_of") > at
    keep = {"as_of", "kickoff", "game_id", "gsis_id", "team", "season", "week"}
    fake = {}
    for n in DATED:
        df = store.table(n)
        fake[n] = df.with_columns([pl.when(late).then(pl.lit(9).cast(t)).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in keep and t.is_numeric()] + [pl.when(late).then(pl.lit("WR")).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in keep and t == pl.String])
    # Sums run on several threads, so the last digit of a number can change from run to run.
    assert steady(answer(Store({**store.tables, **fake}), at)) == steady(answer(store, at))


@real
@pytest.mark.parametrize("table, change", [("opps", pl.col("carries") * 3 * (pl.col("gsis_id").hash() % 2)), ("snaps", pl.col("offense_pct") * 0.5)])
def test_earlier_rows_do_change_it(store, kickoff, table, change):
    at = pregame(kickoff)
    name = "carries" if table == "opps" else "offense_pct"
    old = store.table(table)
    assert answer(Store({**store.tables, table: old.with_columns(change.cast(old.schema[name]).alias(name))}), at) != answer(store, at)


@real
def test_inactives_are_unknown_until_90_minutes_before(store, kickoff):
    named = store.table("rosters").filter((pl.col("game_id") == GAME) & (pl.col("team") == TEAM) & (pl.col("status") == "INA") & pl.col("position").is_in(list(sc.GROUPS)))["gsis_id"].to_list()
    assert named
    chance = lambda at: dict(zip(*(lambda r: (r["ids"], r["p_active"]))(sc.Usage(store.view(at)).raw(GAME, TEAM))))
    before, after = chance(kickoff - timedelta(minutes=91)), chance(kickoff - timedelta(minutes=89))
    assert all(after[p] == 0 for p in named) and any(before[p] > 0 for p in named)
    assert max(after.values()) == 1


@real
def test_ruling_out_a_real_starter_keeps_the_sum(store, kickoff):
    u = sc.Usage(store.view(pregame(kickoff)))
    rows = u.team(GAME, TEAM)
    top = max((r for r in rows if r["pos"] == "RB"), key=lambda r: r["rush"])
    less = u.team(GAME, TEAM, sitting=[top["gsis_id"]])
    share = lambda rs, g: sum(r["rush"] for r in rs if r["gsis_id"] == g)
    assert share(less, top["gsis_id"]) == 0 and sum(r["rush"] for r in less) == pytest.approx(1)
    gains = {r["gsis_id"]: r["rush"] - share(rows, r["gsis_id"]) for r in less if r["gsis_id"]}
    best = max(gains, key=gains.get)
    assert next(r["pos"] for r in less if r["gsis_id"] == best) == "RB"
    assert any("out" in x for r in less if r["gsis_id"] == best for x in r["reasons"])


@real
def test_a_roster_without_inactives_does_not_count_as_the_list(store, kickoff):
    """The source fills in inactives after the game. A roster fetched an hour before kickoff shows all 53 as active."""
    r = store.table("rosters")
    blank = r.with_columns(pl.when(pl.col("game_id") == GAME).then(pl.col("status").replace("INA", "ACT")).otherwise("status").alias("status"))
    named = lambda t: sc.Usage(Store({**store.tables, "rosters": t}).view(pregame(kickoff))).roster(GAME, TEAM)[1]
    assert named(r) and not named(blank)


@real
def test_last_weeks_status_is_used_until_the_first_report(store, kickoff):
    inj = store.table("injuries")
    last = inj.filter((pl.col("team") == TEAM) & (pl.col("game_id") != GAME) & (pl.col("as_of") < kickoff - timedelta(days=5)) & (pl.col("season") == 2026)).sort("as_of")
    last = last.filter(pl.col("game_id") == last["game_id"][-1])
    raw = sc.Usage(store.view(kickoff - timedelta(days=5))).raw(GAME, TEAM)
    was = dict(last.select("gsis_id", "report_status").iter_rows())
    seen = [(raw["p_active"][i], was[g]) for i, g in enumerate(raw["ids"]) if was.get(g) in P["p_next"] and raw["status"][i] == "ACT"]
    assert seen and all(p == P["p_next"][s] for p, s in seen)
    assert not any(sc.Usage(store.view(pregame(kickoff))).raw(GAME, TEAM)["old"])


@real
def test_nobody_gains_from_his_own_absence(store, kickoff):
    rows = sc.Usage(store.view(kickoff - timedelta(days=5))).team(GAME, TEAM)
    assert not any(f"with {r['name']} " in x for r in rows for x in r["reasons"])
