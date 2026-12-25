"""Nothing published after the as-of time may change a projection. The real-data checks need `python -m firsttd.store`."""
import json
from datetime import datetime, timedelta, timezone

import polars as pl
import pytest

from firsttd import export, grade, schedule_check, store
from sim.ingest.store import LeakError, Store
from sim.timeutil import iso, pregame, utc

real = pytest.mark.skipif(not (store.ROOT / "schedule.parquet").exists(), reason="no local store")
# London, Germany, the Super Bowl, a Thursday game, and one from each side of the change in how depth charts are published.
GAMES = ["2022_05_NYG_GB", "2023_09_MIA_KC", "2024_22_KC_PHI", "2026_12_CAR_TB"]
KEYS = {"as_of", "game_id", "gsis_id", "team", "season", "week", "kickoff", "home_team", "away_team", "posteam", "defteam", "opp", "game_type", "location", "stadium_id", "play_id", "espn"}


@pytest.fixture(scope="module")
def st():
    s = store.load()
    for f in store.ROOT.glob("*.parquet"):
        s.table(f.stem)
    return s


def game(st, gid):
    return st.table("schedule").filter(pl.col("game_id") == gid).row(0, named=True)


def run(st, at, gid, **kw):
    return json.dumps(export.compute(st, at, [game(st, gid)], **kw), sort_keys=True)


def poisoned(st, at):
    """Every number, flag and label published after `at` replaced by nonsense."""
    out, late = {}, pl.col("as_of") > at
    for name, df in st.tables.items():
        change = [pl.when(late).then(pl.lit(987).cast(t)).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in KEYS and t.is_numeric()]
        change += [pl.when(late).then(pl.lit("POISON")).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in KEYS and t == pl.String]
        change += [pl.when(late).then(~pl.col(c)).otherwise(pl.col(c)).alias(c) for c, t in df.schema.items() if c not in KEYS and t == pl.Boolean]
        out[name] = df.with_columns(change)
    return Store(out, st.root)


@real
@pytest.mark.parametrize("gid", GAMES)
def test_future_rows_never_change_a_projection(st, gid):
    at = pregame(game(st, gid)["kickoff"])
    a = run(st, at, gid)
    assert "POISON" not in a and len(json.loads(a)[0]["players"]) > 15
    assert a == run(poisoned(st, at), at, gid)


@real
@pytest.mark.parametrize("table, column, value", [
    ("drives", "end", pl.lit(0)), ("snaps", "offense_snaps", pl.col("offense_snaps") // 2 + 1), ("opps", "x_rush", pl.col("x_rush") * 2 + pl.col("x_rec")), ("lines", "total_line", pl.col("total_line") + 7),
    ("rosters", "status", pl.lit("INA")), ("kickoffs", "start", pl.lit(50.0))])
def test_changing_the_past_does_change_a_projection(st, table, column, value):
    """Proves the check above can fail, for each kind of input."""
    gid = GAMES[-1]
    at = pregame(game(st, gid)["kickoff"])
    df = st.table(table)
    # Only some rows, so ratios move as well as totals.
    some = (pl.col("as_of") <= at) & (pl.int_range(pl.len()) % 3 == 0)
    edited = df.with_columns(pl.when(some).then(value.cast(df.schema[column])).otherwise(pl.col(column)).alias(column))
    assert run(Store({**st.tables, table: edited}, st.root), at, gid) != run(st, at, gid)


@real
def test_inactives_are_unknown_until_ninety_minutes_before_kickoff(st):
    gid, who = "2026_14_TEN_DET", "Jahmyr Gibbs"         # questionable all week, then sat
    kick, line = game(st, gid)["kickoff"], st.table("lines").filter(pl.col("game_id") == gid).row(0, named=True)
    sites = {game(st, gid)["espn"]: {"odds": {"spread": -line["spread_line"], "ou": line["total_line"]}}}
    before, after = (json.loads(run(st, kick - timedelta(minutes=m), gid, sites=sites))[0] for m in (91, 89))
    assert not before["meta"]["inactives_known"] and after["meta"]["inactives_known"]
    chance = lambda f: next(p["p_active"] for p in f["players"] if p["name"] == who)
    assert 0.3 < chance(before) < 0.9 and chance(after) == 0
    # The closing line is stamped one second before kickoff, so both used the one handed in, with the sign turned round.
    assert before["meta"]["spread"] == line["spread_line"] and "ESPN" in before["meta"]["flags"][0]


@real
def test_ruled_out_players_are_invisible_before_and_gone_after(st):
    """Every club game of 2026: nobody on the inactive list shows as active at T-90, and nothing marks him earlier."""
    r = st.table("rosters").filter(pl.col("season") == 2026).join(st.table("schedule").select("game_id", "kickoff"), on="game_id")
    out = r.filter(pl.col("status") == "INA")
    assert len(out) > 2000 and out.filter(pl.col("as_of") < pl.col("kickoff") - pl.duration(minutes=90)).is_empty()
    late = r.filter(pl.col("as_of") >= pl.col("kickoff") - pl.duration(minutes=90)).join(out.select("game_id", "gsis_id"), on=["game_id", "gsis_id"], how="semi")
    assert set(late["status"]) == {"INA"}
    assert st.table("snaps").join(out.select("game_id", "gsis_id"), on=["game_id", "gsis_id"], how="semi").is_empty()


@real
def test_projection_after_kickoff_is_refused(st):
    with pytest.raises(ValueError):
        run(st, game(st, GAMES[-1])["kickoff"], GAMES[-1])


@real
def test_file_contents(st):
    f = json.loads(run(st, pregame(game(st, GAMES[-1])["kickoff"]), GAMES[-1]))[0]
    t = f["team"]
    assert t["home_offense"] + t["away_offense"] + t["home_dst"] + t["away_dst"] + t["none"] == pytest.approx(1, abs=1e-4)
    everyone = sum(p["game_first"] for p in f["players"]) + sum(sum(f["other"][s][k] for k in ("game_first", "dst")) for s in ("home", "away")) + t["none"]
    assert everyone == pytest.approx(1, abs=5e-4)
    assert all(p["game_first"] <= p["team_first"] <= p["anytime"] <= 1 for p in f["players"])
    assert all(len(h) == 10 and h == sorted(h, key=lambda x: x["date"], reverse=True) and h[0]["date"] < f["meta"]["kickoff"] for h in f["history"].values())
    assert any(x["game_first"] for h in f["history"].values() for x in h) and all(x["wall"] is None or x["wall"].endswith("Z") for h in f["history"].values() for x in h)
    assert len(json.dumps(f)) < export.LIMIT


@real
def test_kickoffs_abroad_and_across_clock_changes(st):
    want = {"2022_05_NYG_GB": "2022-10-09T13:30:00Z", "2023_09_MIA_KC": "2023-11-05T14:30:00Z", "2024_10_NYG_CAR": "2024-11-10T14:30:00Z", "2024_01_GB_PHI": "2024-09-07T00:15:00Z", "2025_09_KC_BUF": "2025-11-02T21:25:00Z"}
    for gid, t in want.items():
        assert iso(game(st, gid)["kickoff"]) == t


def test_a_table_without_times_is_refused():
    with pytest.raises(LeakError):
        Store({"x": pl.DataFrame({"a": [1]})})


def small(gid, kick, as_of):
    return {"meta": {"game_id": gid, "season": 2026, "week": 17, "kickoff": iso(kick), "as_of": iso(as_of), "home": {"abbr": "LAR"}, "away": {"abbr": "DEN"}}}


def test_a_started_game_is_never_rewritten(tmp_path):
    now = datetime(2026, 12, 27, 18, tzinfo=timezone.utc)
    kick = now + timedelta(hours=1)
    assert export.write([small("2026_17_A_B", kick, now)], now, tmp_path) == ["2026_17_A_B"]
    path = tmp_path / "2026-wk17" / "2026_17_A_B.json"
    old = path.read_text()
    assert export.write([small("2026_17_A_B", kick, kick)], kick, tmp_path) == [] and path.read_text() == old
    index = json.loads((tmp_path / "index.json").read_text())
    assert index["current"] == "2026-wk17" and index["weeks"][0]["games"] == ["2026_17_A_B"]


def test_live_inactives_only_from_a_full_list():
    entry = lambda i, valid: {"playerId": i, "valid": valid, "didNotPlay": not valid}
    full = {"entries": [entry(i, i >= 7) for i in range(55)] + [{"playerId": 99, "valid": False, "didNotPlay": False}]}
    assert export.parse_inactives(full) == {str(i) for i in range(7)}
    assert export.parse_inactives({"entries": [entry(i, False) for i in range(55)]}) == set() and export.parse_inactives({"entries": full["entries"][:20]}) == set() and export.parse_inactives({}) == set()


def test_grading():
    f = {"meta": {"week": 1, "home": {"abbr": "LAR"}, "away": {"abbr": "DEN"}}, "team": {"none": .01}, "baseline": [.2, .25, .2, .25, .04, .05, .01], "other": {"home": {"game_first": .02, "dst": .03}, "away": {"game_first": .03, "dst": .02}},
         "players": [{"id": "a", "team": "home", "game_first": .2, "anytime": .5, "p_active": 1, "base": .1}, {"id": "b", "team": "away", "game_first": .1, "anytime": .3, "p_active": .5, "base": .1}]}
    import numpy as np
    g = grade.grade(f, {"unit": "offense", "team": "LA", "gsis_id": "a"}, {"a"}, {"a", "b"})
    assert g["log_loss"] == pytest.approx(-np.log(.2)) and g["top3"] and g["rows"][1][0] == pytest.approx(.2)
    assert grade.grade(f, {"unit": "special", "team": "DEN", "gsis_id": "z"}, set(), {"a"})["log_loss"] == pytest.approx(-np.log(.02))
    assert grade.grade(f, {"unit": "offense", "team": "LA", "gsis_id": "z"}, {"z"}, {"a"})["log_loss"] == pytest.approx(-np.log(.02))
    assert grade.grade(f, {"unit": "none", "team": None, "gsis_id": None}, set(), {"a"})["log_loss"] == pytest.approx(-np.log(.01))
    assert grade.summary([g, g])["games"] == 2 and grade.summary([])["games"] == 0


def test_pregame_check_reads_the_schedule():
    raw = 'x.push({"nflWeeks":{"17":[{"startUtc":"2026-12-27T18:00Z","statusText":"x"},{"startUtc":"2026-12-27T18:30Z","statusText":"TBD"}]}});'
    at = lambda h, m: datetime(2026, 12, 27, h, m, tzinfo=timezone.utc)
    assert schedule_check.games_within(raw, at(16, 20), 1.75) == 1 and schedule_check.games_within(raw, at(16, 0), 1.75) == 0 and schedule_check.games_within(raw, at(18, 1), 1.75) == 0


def test_site_line_sign():
    # The home side favored by 7 is stored as -7 on the site and as an expected margin of +7 here.
    assert export.site_line({"odds": {"spread": -7.0, "ou": 50.5}}) == (7.0, 50.5) and export.site_line({}) is None


def test_play_log_time():
    log = [["2026-09-13T17:37:07Z", 1, "1:13", "C.Rush pass short right to Bi.Robinson for 23 yards, TOUCHDOWN.", 7, 3], ["2026-09-13T19:00:00Z", 3, "1:13", "Bi.Robinson for 3 yards, TOUCHDOWN.", 14, 3]]
    td = {"qtr": 1.0, "td_player_name": "Bi.Robinson", "time_of_day": "2026-09-13T17:37:07.507Z"}
    assert export.log_time(log, td) == "2026-09-13T17:37:07Z" and export.log_time([], td) is None and utc(export.clean_time(td["time_of_day"])).year == 2026


def test_only_prices_seen_by_then_are_used():
    from firsttd import odds
    kick, saved = datetime(2026, 12, 27, 18, tzinfo=timezone.utc), {}
    for hours, a in ((5, 700), (1, 500)):
        odds.add(saved, "G", kick, "book", "first", {"a": a, "b": 900, "DST:LA": 2000}, kick - timedelta(hours=hours))
    early, late = (export.board(saved, "G", kick - timedelta(hours=h), 45, {"a": .2, "b": .1}, .5)["a"]["book"]["game_first"] for h in (3, .5))
    assert (early["price"], late["price"]) == (700, 500) and early["novig"] < late["novig"]
    p = export.priced({"book": {"game_first": late}}, {"game_first": .2, "p_active": 1.0})["book"]["game_first"]
    assert p["ev"] == pytest.approx(.2) and p["edge"] == pytest.approx(.2 - late["novig"], abs=1e-4)
    assert export.board({}, "G", kick, 45, {}) == {}
