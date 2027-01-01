"""Checks on the players: totals that add up, sensible hand-overs, and nothing learned from the future."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from sim.backtest.partial import compare, coverage
from sim.engine import cast as ca
from sim.engine import game as gm
from sim.ingest.store import ROOT, Store
from sim.models import usage as us
from sim.models.league import League
from sim.timeutil import UTC, pregame

SIMS = 400


class Squad:
    """Two made-up teams, so these checks need no downloaded data."""

    def __init__(self, qb_active=(1.0, 1.0), leaves=False, **change):
        self.table = {g: np.tile((np.arange(2 * us.SHARE_BINS)[:, None] % us.SHARE_BINS + 0.5) / us.SHARE_BINS * 1000, (1, 1000)).astype(int) for g in us.SKILL}
        self.table["QB"] = np.full((2, 1000), 500 if leaves else 1000)
        self.qb_active, self.change = qb_active, change

    def team(self, game_id, team):
        base = {"p_active": 1.0, "share_usual": 1.0, "last_partial": False, "targets_per_snap": 0.1, "carries_per_snap": 0.02, "close_targets_factor": 1.0, "close_carries_factor": 1.0}
        rows = [{**base, "gsis_id": f"{team}-QB{i}", "group": "QB", "snap_share": 0.97, "carries_per_snap": 0.06, "p_active": p} for i, p in enumerate(self.qb_active)]
        rows += [{**base, "gsis_id": f"{team}-{g}{i}", "group": g, "snap_share": s, "carries_per_snap": 0.3 if g == "RB" else 0.01} for g, i, s in (("RB", 1, 0.6), ("RB", 2, 0.4), ("WR", 1, 0.9), ("WR", 2, 0.8), ("WR", 3, 0.6), ("TE", 1, 0.7), ("TE", 2, 0.4))]
        rows = [{**r, **self.change.get(r["gsis_id"].split("-")[1], {})} for r in rows]
        return pl.DataFrame(rows), len(self.qb_active)

    def kicker(self, game_id, team):
        return None


@pytest.fixture(scope="module")
def league():
    return League()


def play(league, squad, effects=None, sims=SIMS, seed=3):
    c = ca.Cast(squad, effects or {}, {}, [("g", "H", "A")], sims, seed)
    g = gm.Game(league, sims, seed, shifts={"sack": np.zeros(2)}, cast=c)
    log = g.play()
    return c, g, log, ca.box_score(g, log)


def slot(c, name, side=0):
    return next(i for i, r in enumerate(c.players[0][side]) if r["gsis_id"].endswith(name))


@pytest.mark.parametrize("squad", [Squad(), Squad(leaves=True), Squad(qb_active=(0.5, 1.0)), Squad(RB1={"p_active": 0.5}, WR1={"p_active": 0.0})])
def test_player_totals_equal_team_totals(league, squad):
    c, g, log, box = play(league, squad)
    k, off, sim, y = log["kind"], log["off"].astype(int), log["sim"].astype(int), log["yards"].astype(int)
    team = lambda m, w=None: np.bincount(off[m] * SIMS + sim[m], None if w is None else w[m], minlength=2 * SIMS).reshape(2, SIMS)
    throw, caught, run = k == gm.PASS, (k == gm.PASS) & np.isin(log["result"], [gm.COMPLETE, gm.FUMBLE_LOST]), np.isin(k, [gm.RUN, gm.SCRAMBLE, gm.KNEEL])
    for stat, want in (("pass_att", team(throw | (k == gm.SPIKE))), ("targets", team(throw & (log["result"] != gm.THROWAWAY))), ("receptions", team(caught)), ("completions", team(caught)), ("rec_yards", team(caught, y)), ("pass_yards", team(caught, y)), ("carries", team(run)), ("rush_yards", team(run, y)),
                       ("rec_td", team(caught & (log["scored"] == gm.TOUCHDOWN))), ("rush_td", team(run & (log["scored"] == gm.TOUCHDOWN)))):
        assert (box[stat].sum(1) == want).all(), stat
    assert (box["pass_td"].sum(1) == box["rec_td"].sum(1)).all()


def test_counts_are_possible(league):
    c, g, log, box = play(league, Squad(leaves=True, RB1={"p_active": 0.6}))
    for stat in ca.BOX:
        assert stat in ("rec_yards", "rush_yards", "pass_yards") or (box[stat] >= 0).all(), stat
    assert (box["receptions"] <= box["targets"]).all() and (box["completions"] <= box["pass_att"]).all() and (box["rec_td"] <= box["receptions"]).all()
    assert (box["long_rec"] <= np.maximum(box["rec_yards"] + 200, 0)).all()
    idle = c.share[:, :, :] == 0
    qbs = c.passers[0, 0]
    assert box["targets"][:, qbs:][idle[:, qbs:]].sum() == 0 and box["carries"][:, qbs:][idle[:, qbs:]].sum() == 0


def test_an_inactive_players_work_goes_to_team_mates(league):
    c, _, _, full = play(league, Squad(), sims=1500)
    d, _, _, out = play(league, Squad(RB1={"p_active": 0.0}), sims=1500)
    assert out["snaps"][0, slot(d, "RB1")].max() == 0 and out["carries"][0, slot(d, "RB1")].max() == 0
    assert out["carries"][0, slot(d, "RB2")].mean() > 1.5 * full["carries"][0, slot(c, "RB2")].mean()


def test_the_backup_takes_over_when_the_starter_leaves(league):
    c, _, log, box = play(league, Squad(leaves=True))
    first, second = box["pass_att"][0, 0], box["pass_att"][0, 1]
    assert first.mean() > 8 and second.mean() > 8
    d, _, _, hurt = play(league, Squad(qb_active=(0.0, 1.0)))
    assert hurt["pass_att"][0, 0].max() == 0 and hurt["pass_att"][0, 1].min() > 0
    on = log["passer"] >= 0
    for s in range(20):
        used = log["passer"][on & (log["sim"] == s) & (log["off"] == 0)]
        assert (np.diff(used) >= 0).all()  # no going back to a starter who left


def test_a_worse_quarterback_costs_points(league):
    bad = {("qb", "complete", "H-QB0"): -0.4, ("qb", "intercept", "H-QB0"): 0.4, ("qb", "sack", "H-QB0"): 0.4}
    bad.update({("qb", n, None): 0.0 for n in ("complete", "intercept", "sack", "scramble", "air", "after_catch")})
    _, normal, _, _ = play(league, Squad(), {("qb", n, None): 0.0 for n in ("complete", "intercept", "sack", "scramble", "air", "after_catch")}, sims=2500)
    _, worse, _, _ = play(league, Squad(), bad, sims=2500)
    assert worse.score[0].mean() < normal.score[0].mean() - 2
    # The other team gains a little from the extra turnovers and short fields, but never loses by it.
    assert -1 < worse.score[1].mean() - normal.score[1].mean() < 4


def test_same_seed_same_box_score(league):
    a, b = play(league, Squad(leaves=True))[3], play(league, Squad(leaves=True))[3]
    assert all((a[k] == b[k]).all() for k in ca.BOX)


def test_distributions_match_the_sims(league):
    c, _, _, box = play(league, Squad(WR1={"p_active": 0.7}))
    d = ca.distributions(c, box, [("g", "H", "A")], datetime(2026, 1, 1, tzinfo=UTC))
    r = d.filter((pl.col("gsis_id") == "H-WR1") & (pl.col("stat") == "RECY")).row(0, named=True)
    on = box["snaps"][0, slot(c, "WR1")] > 0
    assert abs(sum(r["probs"]) - 1) < 1e-5 and abs(r["p_play"] - on.mean()) < 1e-9
    assert abs(np.dot(r["probs"], r["low"] + np.arange(len(r["probs"]))) - box["rec_yards"][0, slot(c, "WR1")][on].mean()) < 1e-3


def history(shares, days=7):
    start = datetime(2024, 9, 1, tzinfo=UTC)
    n = len(shares)
    d = pl.DataFrame({"gsis_id": ["p"] * n, "game_id": [f"g{i}" for i in range(n)], "kickoff": [start + timedelta(days=days * i) for i in range(n)], "team": ["H"] * n, "season": [2024] * n, "offense_pct": shares})
    return us.history(d.with_columns(offense_snaps=pl.col("offense_pct") * 65, targets=pl.col("offense_pct") * 6.5, carries=pl.lit(0.0), close_targets=pl.lit(0.0), close_carries=pl.lit(0.0)), 3, 7)


def test_a_short_game_is_weighed_by_its_snaps():
    """Six of 65 snaps is six snaps of evidence: the per-snap rate must not move and the game must be marked as partial."""
    d = history([0.8] * 8 + [6 / 65, None])
    last = d.tail(1).row(0, named=True)
    assert last["last_partial"] and abs(last["m_targets"] / last["m_offense_snaps"] - 0.1) < 1e-9 and last["share_usual"] == 0.8
    assert not history([0.8] * 9 + [None]).tail(1)["last_partial"][0]


def test_history_never_sees_its_own_game():
    a, b = history([0.8] * 6 + [0.7, None]), history([0.8] * 6 + [0.1, None])
    seen = ["share_usual", "share_recent", "share_last", "m_targets", "m_offense_snaps", "last_partial"]
    assert a[6].select(seen).equals(b[6].select(seen)) and not a[7].select(seen).equals(b[7].select(seen))


def test_recent_runs_compare_a_back_with_what_was_expected_of_him():
    """Two backs expected to split the runs evenly. The first got 15 of 20, then a game with too few runs to count, then the next game."""
    start, rows = datetime(2024, 9, 1, tzinfo=UTC), []
    for i, runs in enumerate([(15, 5), (3, 0), (None, None)]):
        rows += [{"game_id": f"g{i}", "team": "H", "gsis_id": p, "group": "RB", "season": 2024, "kickoff": start + timedelta(days=7 * i), "p_active": 1.0, "snap_share": 0.5, "carries_per_snap": 0.3, "carries": r, "played_game": r is not None} for p, r in zip("ab", runs)]
    d = us.recent_runs(pl.DataFrame(rows, schema_overrides={"carries": pl.Float64})).sort("gsis_id", "game_id")
    assert d["run_part"].to_list() == [0.5] * 6
    assert d["run_miss"].to_list() == [0, 0.25, 0.25, 0, -0.25, -0.25]


def test_only_a_usual_lead_back_in_his_first_game_back_gets_the_lift():
    """Five team games, then two to come. "back" missed the last one, "light" too but rarely runs, "there" played it, "moved" came from another team."""
    start, rows = datetime(2024, 9, 1, tzinfo=UTC), []
    for who, runs, teams in (("back", [15, 14, 16, 3, None], "HHHHH"), ("light", [4, 5, 4, 3, None], "HHHHH"), ("there", [12, 11, 14, 12, 13], "HHHHH"), ("moved", [15, 14, 16, 15, None], "AAAAH")):
        for i in range(7):
            ran = runs[i] if i < 5 else None
            rows.append({"game_id": f"g{i}", "team": teams[i] if i < 5 else "H", "gsis_id": who, "group": "RB", "season": 2024, "kickoff": start + timedelta(days=7 * i), "offense_snaps": None if ran is None else 40, "carries": ran, "played_game": i < 5})
    d = us.lead_back(pl.DataFrame(rows, infer_schema_length=None))
    assert d.rows() == [("g5", "back", us.BACK_AGAIN)]


@pytest.mark.skipif(not (ROOT / "schedule.parquet").exists(), reason="no local store")
def test_only_backs_missing_a_regular_teammate_get_the_recent_split(monkeypatch):
    store, game = Store(), "2024_15_BUF_DET"
    view = store.view(pregame(store.table("schedule").filter(pl.col("game_id") == game)["kickoff"][0]))
    monkeypatch.setattr(us, "TREE_PART", 0.0)   # the trees move everyone's part
    now = us.Usage(view, 2024, first_season=2022).players
    monkeypatch.setattr(us, "RUN_PULL", 0.0)
    d = now.join(us.Usage(view, 2024, first_season=2022).players.select("game_id", "gsis_id", plain="carries_per_snap"), on=["game_id", "gsis_id"])
    moved = d.filter(pl.col("carries_per_snap") != pl.col("plain"))
    assert len(moved) and (moved["group"] == "RB").all() and moved["regular_out"].all()


def test_the_trees_move_the_split_but_not_the_playing_time():
    """Even rates by our own count, 3 to 1 by the trees. The quarterback's runs and a player who is out are left alone."""
    who = [("q", "QB", 1.0), ("a", "WR", 1.0), ("b", "WR", 1.0), ("out", "WR", 0.0)]
    d = pl.DataFrame([{"game_id": "g", "team": "H", "gsis_id": i, "group": g, "p_active": p, "snap_share": 0.5, "targets_per_snap": 0.2, "carries_per_snap": 0.2} for i, g, p in who])
    trees = pl.DataFrame({"game_id": ["g"] * 3, "gsis_id": ["a", "b", "out"], "tree_targets": [0.75, 0.25, 0.9], "tree_carries": [0.0, 0.0, 0.0]})
    x = us.shared_out(d, trees)
    assert x["targets_per_snap"].to_list() == pytest.approx([0.2, 0.25, 0.15, 0.2])   # halfway from a half to three quarters, and to one quarter
    assert x["carries_per_snap"].to_list() == [0.2] * 4 and x.select(d.columns).drop("targets_per_snap").equals(d.drop("targets_per_snap"))


def test_the_trees_inputs_never_see_their_own_game():
    from sim.models import split
    start = datetime(2024, 9, 1, tzinfo=UTC)

    def look(last):
        rows = [{"game_id": f"g{i}", "team": "H", "gsis_id": p, "group": "WR", "season": 2024, "week": i + 1, "kickoff": start + timedelta(days=7 * i), "status": "ACT", "played_game": True, "report": "none", "practice": "none", "depth": 1, "p_active": 1.0, "room": 0.0,
                 "offense_pct": 0.8, "targets": float(t), "carries": 0.0, "games": i, "days_off": 7, "missed_last": False, "last_partial": False, "new_team": False, "first_of_season": i == 0, "share_usual": 0.8}
                for i, pair in enumerate([(6, 4), (8, 2), last]) for p, t in zip("ab", pair)]
        d, names = split.columns(pl.DataFrame(rows))
        d = d.filter(pl.col("game_id") == "g2").sort("gsis_id")
        return d.select(names), d["part_targets"].to_list()

    (a, x), (b, y) = look((9, 1)), look((1, 9))
    assert a.equals(b) and (x, y) == ([0.9, 0.1], [0.1, 0.9])
    assert a["part_targets_last"].to_list() == [0.8, 0.2]


def early_week(coming, practice="none"):
    """Forty teams with two finished games and one to come. The second man of each was ruled out of the last finished game."""
    start, rows = datetime(2024, 9, 8, 17, tzinfo=UTC), []
    for t in range(40):
        for g in range(3):
            for p in "abcdefghijkl":
                out = p == "b" and g == 1
                rows.append({"game_id": f"{t}-{g}", "team": f"T{t}", "season": 2024, "kickoff": start + timedelta(days=7 * g), "gsis_id": f"{t}{p}", "status": "INA" if out else "ACT", "played_game": g < 2,
                             "report": "out" if out else coming if g == 2 and p == "b" else "none", "practice": "dnp" if out else practice if g == 2 and p == "b" else "none", "share_usual": 0.8, "partial": False})
    return pl.DataFrame(rows), start + timedelta(days=9)


def test_the_quarterback_who_is_to_start_gets_a_starters_chance():
    def look(reports, depth=(1, 2, 3), named=None, practice="none", public=True):
        d = pl.DataFrame({"game_id": ["g"] * 3, "team": ["X"] * 3, "group": ["QB"] * 3, "depth": depth, "report": reports, "practice": [practice] * 3, "starts_at_qb": [i == named if named is not None else None for i in range(3)]},
                         schema_overrides={"depth": pl.Int32, "starts_at_qb": pl.Boolean})
        return us.Usage.starting(SimpleNamespace(active=[0, 0, 0, 0.99]), d, np.full(3, 0 if public else 4 * us.UNKNOWN), np.full(3, 0.3)).tolist()

    assert look(["none"] * 3) == [0.99, 0.3, 0.3] and look(["out", "none", "none"]) == [0.3, 0.99, 0.3]
    assert look(["questionable", "none", "none"]) == [0.3, 0.3, 0.3] == look(["none"] * 3, practice="limited")      # the club has said something, and the next man isn't up yet
    assert look(["none"] * 3, public=False) == [0.3, 0.3, 0.3] and look(["none"] * 3, public=False, named=2) == [0.3, 0.3, 0.99]
    assert look(["none"] * 3, depth=(None, None, None)) == [0.3, 0.3, 0.3]


def test_who_was_ruled_out_last_game_is_less_likely_to_play_until_the_report():
    # One season earlier, a quarter of such men were back a game later.
    d, at = early_week("none")
    past = d.with_columns(pl.lit(2023, pl.Int64).alias("season"), (pl.col("kickoff") - pl.duration(days=364)).alias("kickoff"), pl.lit(True).alias("played_game"), pl.format("old {}", "game_id").alias("game_id"))
    past = past.with_columns(pl.when((pl.col("gsis_id").str.ends_with("b")) & pl.col("game_id").str.ends_with("-2") & (pl.col("team").str.slice(1).cast(pl.Int64) % 4 > 0)).then(pl.lit("INA")).otherwise("status").alias("status"))

    def chance(x, when, who):
        x = pl.concat([past, x])
        x = x.with_columns(pl.Series("p", us.Usage.before_report(SimpleNamespace(), x, when, np.full(len(x), 0.9))))
        return x.filter((pl.col("season") == 2024) & pl.col("game_id").str.ends_with("-2") & pl.col("gsis_id").str.ends_with(who))["p"].mean()

    assert chance(d, at, "b") < 0.5 < 0.9 < chance(d, at, "a")
    assert chance(early_week("none", "limited")[0], at, "b") < 0.5       # a midweek practice note is not the last word
    assert chance(early_week("none", "full")[0], at, "b") == pytest.approx(0.9)
    assert chance(early_week("questionable", "limited")[0], at, "b") == pytest.approx(0.9)      # the club has spoken
    assert chance(early_week("none", "limited")[0], at + timedelta(days=5), "b") == pytest.approx(0.9)
    # Snap counts come a day late. Until then the inactives, or a ruling out alone, say who missed the game just finished.
    lag = d.with_columns(pl.col("played_game") & ~pl.col("game_id").str.ends_with("-1"))
    assert chance(lag, at, "b") < 0.5 and chance(lag, at, "a") > 0.9
    assert chance(lag.with_columns(pl.when(pl.col("game_id").str.ends_with("-1")).then(pl.lit("ACT")).otherwise("status").alias("status")), at, "b") < 0.5
    # While that game is still on, the one before it counts.
    assert chance(lag, at - timedelta(days=2) + timedelta(hours=3), "b") > 0.9
    # Off a report that names a teammate, he is as likely to play as such men were before: here one in four. A man both opponents had in their last games still gets one row.
    note = lambda x: x.with_columns(pl.when(pl.col("gsis_id").str.ends_with("a") & pl.col("game_id").str.ends_with("-2")).then(pl.lit("limited")).otherwise("practice").alias("practice"))
    named, past = note(d), note(past)
    assert chance(named, at, "b") < 0.5 and chance(named, at, "c") > 0.9
    meet = d.with_columns(pl.when(~pl.col("played_game") & (pl.col("team") == "T1")).then(pl.lit("0-2")).otherwise("game_id").alias("game_id"))
    moved = pl.concat([meet, meet.filter((pl.col("gsis_id") == "0c") & (pl.col("game_id") == "0-1")).with_columns(pl.lit("1-1").alias("game_id"), pl.lit("T1").alias("team"))])
    rows = us.last_game(moved, at).filter(~pl.col("later") & (pl.col("gsis_id") == "0c"))
    assert sorted(rows["team"]) == ["T0", "T1"] and len(us.Usage.before_report(SimpleNamespace(), moved, at, np.full(len(moved), 0.9))) == len(moved)


@pytest.mark.skipif(not (ROOT / "schedule.parquet").exists(), reason="no local store")
def test_later_rows_never_change_the_players():
    from sim.models.league import SEASONS, fit
    from sim.models.players import player_effects
    from sim.models.teams import team_effects
    from sim.tests.test_data import poisoned
    store, game = Store(), "2024_15_BUF_DET"
    at = pregame(store.table("schedule").filter(pl.col("game_id") == game)["kickoff"][0])

    def look(s):
        view = s.view(at)
        u = us.Usage(view, 2024, first_season=2022)
        plays = view.read("plays").filter(pl.col("season") >= 2024 - SEASONS + 2)
        league = League(fit(plays, at))
        fx = player_effects(plays, league, team_effects(plays, league, at, 2024), at, dict(u.everyone.iter_rows()))
        teams = [u.team(game, t)[0].drop("offense_snaps", "offense_pct", *us.COUNTS, "status") for t in ("DET", "BUF")]
        return teams, {k: v.tolist() for k, v in u.table.items()}, fx

    a, b = look(store), look(poisoned(store, at))
    assert all(x.equals(y) for x, y in zip(a[0], b[0])) and a[1:] == b[1:]
    assert len(a[0][0]) >= 10 and a[0][0]["starts_at_qb"][0]


def test_partial_game_test_compares_with_normal_games_only():
    """Other groups are held against players with a normal game too, never against those off a short one."""
    n = 400
    d = pl.DataFrame({"group": ["WR"] * n, "sim_snaps": np.linspace(20, 60, n), "history": [9] * n, "share_usual": [0.6] * n, "last_partial": [i % 4 == 0 for i in range(n)], "report": ["questionable" if i % 4 == 1 else "none" for i in range(n)]})
    d = d.with_columns(crps_snaps=pl.when("last_partial").then(3.0).when(pl.col("report") == "questionable").then(2.0).otherwise(1.0))
    _, miss, normal, *_ = compare(d, "snaps", 10, rounds=20, who=pl.col("report") == "questionable")
    assert (miss, normal) == (2.0, 1.0)
    assert compare(d, "snaps", 10, rounds=20)[1] == 3.0


def test_short_game_ranges_count_only_short_games():
    d = pl.DataFrame({"group": ["WR"] * 4 + ["QB"], "sim_snaps": [30.0, 30.0, 5.0, 30.0, 60.0], "last_partial": [True, True, True, False, True], "place_snaps": [0.5, 0.95, 0.5, 0.5, 0.5]})
    assert coverage(d, "snaps", 10) == (2, 0.5)


def test_a_last_week_game_the_regulars_sat_out_is_a_rest_game():
    """Team R sits its three regulars in week 18, team P plays as usual, and team H lost one of three to injury."""
    rows = []
    for team, last in (("R", (.1, 0, None)), ("P", (.8, .7, .9)), ("H", (.8, .7, None))):
        for k, final in enumerate(last):
            for week in range(14, 19):
                share = final if week == 18 else .8
                rows.append({"game_id": f"g{week}{team}", "team": team, "gsis_id": f"{team}{k}", "season": 2025, "week": week, "game_type": "REG", "played_game": True, "group": "WR", "offense_pct": share})
            rows.append({"game_id": f"g19{team}", "team": team, "gsis_id": f"{team}{k}", "season": 2025, "week": 19, "game_type": "WC", "played_game": True, "group": "WR", "offense_pct": .1})
    df = pl.DataFrame(rows, schema_overrides={"offense_pct": pl.Float64})
    last = pl.DataFrame({"season": [2025], "last": [18]})
    assert us.rest_games(df, last).rows() == [("g18R", "R")]                # not the playoff game, however little they played in it
    assert us.rest_games(df.filter(pl.col("week") < 18), last).is_empty()   # before the last week is played nothing is known
    # In the middle of a season a game like it is injuries, not rest: week 17 is the newest game played, with week 18 to come.
    early = df.filter(pl.col("week") < 18).with_columns(pl.when((pl.col("week") == 17) & (pl.col("team") == "R")).then(0.0).otherwise(pl.col("offense_pct")).alias("offense_pct"))
    assert us.rest_games(early, last).is_empty()
