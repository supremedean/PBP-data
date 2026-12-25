"""Simulator hand-over, inactive lists, seasons and keeping unchanged files."""
import copy
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import polars as pl
import pytest

from firsttd import export, joint, schedule_check, seasons, simlink
from sim.engine import game as gm
from sim.timeutil import iso

KICK = datetime(2026, 12, 27, 18, tzinfo=timezone.utc)
GAME = {"game_id": "2026_16_A_B", "season": 2026, "week": 16, "kickoff": KICK}
PLAYERS = {"home": ("00-0000001", "00-0000002"), "away": ("00-0000003", "00-0000004")}


# -- the simulator's file ----------------------------------------------------------------------------------------------

def play_log(sims=20_000, seed=3):
    """One to four touchdowns per sim with named scorers, in the columns a play log has."""
    rng, rows = np.random.default_rng(seed), []
    for i in range(sims):
        rows.append((i, 0, i % 2, gm.KICKOFF, 0, 1, ""))
        for n in range(rng.integers(0, 6)):
            off, u = int(rng.random() < .5), rng.random()
            who = PLAYERS["away" if off else "home"][int(rng.random() < .4)] if rng.random() < .8 else ""
            kind, scored = (gm.PASS if u < .55 else gm.RUN), gm.TOUCHDOWN
            if u > .95:
                scored, who = gm.DEFENSIVE_TOUCHDOWN, ""
            rows.append((i, n + 1, off, kind, scored, 1 + n // 2, who))
    c = list(zip(*rows))
    return {"sim": np.array(c[0]), "step": np.array(c[1]), "off": np.array(c[2]), "kind": np.array(c[3]), "scored": np.array(c[4]), "qtr": np.array(c[5]), "scorer": np.array(c[6], dtype=object)}, sims


@pytest.fixture(scope="module")
def found():
    return simlink.results(*play_log())


def shares():
    def row(g, name, x):
        return {"gsis_id": g, "name": name, "rush": x, "pass": x, "rush_full": x, "pass_full": x, "return": 0.0, "p_active": 1.0}
    return {s: [row(a, "Lead " + s, .5), row(b, "Second " + s, .3), row(None, "Other players", .2)] for s, (a, b) in PLAYERS.items()}


def drive(found):
    return {k: copy.deepcopy(found[k]) for k in ("game", "team", "opening", "drives", "q1", "receives")}


EXPECTED = {"home": (.9, 1.2), "away": (.9, 1.2)}


def test_results_cover_every_first_touchdown_once(found):
    first = sum(p[0] for p in found["players"].values()) + sum(found["other"][s][0] + found["dst"][s] for s in ("home", "away")) + found["game"][6]
    assert first == pytest.approx(1, abs=1e-9) and set(found["players"]) == {*PLAYERS["home"], *PLAYERS["away"]}
    assert all(a <= b <= c for a, b, c in found["players"].values())
    log, sims = play_log(200)
    log.pop("scorer")
    assert simlink.results(log, sims)["players"] == {}


def test_only_a_fresh_file_from_before_kickoff_is_used(found, tmp_path):
    made = KICK - timedelta(hours=5)
    path = simlink.publish(GAME, found, made, False, tmp_path)
    assert path == tmp_path / "2026-wk16" / "2026_16_A_B.json" and path.stat().st_size < 100_000
    got = simlink.published(GAME, KICK - timedelta(hours=1), tmp_path)
    assert got["source"] == "simulator" and got["game"] == found["game"] and got["error"] == found["error"]
    assert simlink.published(GAME, made - timedelta(minutes=1), tmp_path) is None                       # made after our time
    assert simlink.published(GAME, made + timedelta(hours=25), tmp_path) is None                        # too old
    assert simlink.published({**GAME, "game_id": "x"}, KICK, tmp_path) is None
    with pytest.raises(ValueError):
        simlink.publish(GAME, found, KICK, True, tmp_path)
    late = {**json.loads(path.read_text()), "as_of": iso(KICK)}
    path.write_text(json.dumps(late))
    assert simlink.published(GAME, KICK + timedelta(hours=1), tmp_path) is None                         # made after kickoff
    for bad in ("{", "[]", "{}", json.dumps({**late, "as_of": iso(made), "game": [1]})):
        path.write_text(bad)
        assert simlink.published(GAME, KICK, tmp_path) is None


def test_simulator_leads_only_when_told_to(found):
    p, plain = drive(found), joint.table(drive(found), shares(), EXPECTED, {})
    sim = {**simlink.as_prediction("g", found), **{k: found[k] for k in ("players", "other", "dst")}, "as_of": iso(KICK)}
    pick = lambda rows: [[r[k] for k in export.CHANCES] for r in rows]
    alone = export.both_models(p, shares(), EXPECTED, {}, None, True)
    assert alone[0] is p and pick(alone[1]) == pick(plain[0]) and alone[4] == []
    quiet = export.both_models(p, shares(), EXPECTED, {}, sim, False)
    assert quiet[0] is p and pick(quiet[1]) == pick(plain[0])
    q, rows, dst, _, _ = export.both_models(p, shares(), EXPECTED, {}, sim, True)
    assert q is sim and {r["gsis_id"]: [r[k] for k in export.CHANCES] for r in rows if r["gsis_id"]} == found["players"]
    assert sum(r["game_first"] for r in rows) + sum(dst.values()) + q["game"][6] == pytest.approx(1, abs=1e-9)
    mc = export.monte_carlo(q, rows)
    top = max(v[0] for v in found["players"].values())
    assert mc["sims"] == 20_000 and len(mc["error"]) == 7 and mc["top_player_error"] == pytest.approx((top * (1 - top) / 20_000) ** .5, abs=1e-5)


def test_club_numbers_alone_are_split_with_the_shared_usage(found):
    sim = {**simlink.as_prediction("g", found), "players": {}, "as_of": iso(KICK)}
    q, rows, dst, _, flags = export.both_models(drive(found), shares(), EXPECTED, {}, sim, True)
    assert q is sim and flags == [] and sum(r["game_first"] for r in rows) + sum(dst.values()) + q["game"][6] == pytest.approx(1, abs=1e-9)


def test_a_simulator_file_that_breaks_a_rule_is_left_out(found):
    good = {**simlink.as_prediction("g", found), **{k: found[k] for k in ("players", "other", "dst")}, "as_of": iso(KICK)}
    who = PLAYERS["home"][0]
    a, b, c = good["players"][who]
    stranger = {("00-0009999" if k == who else k): v for k, v in good["players"].items()}               # not on this run's list
    for players in ({**good["players"], who: [a, a / 2, c]}, {**good["players"], who: [a + .01, b + .01, c]}, stranger):
        p = drive(found)
        got = export.both_models(p, shares(), EXPECTED, {}, {**good, "players": players}, True)
        assert got[0] is p and len(got[4]) == 1 and "left out" in got[4][0]


def test_disagreements_name_the_player(found):
    p = drive(found)
    p["game"] = [found["game"][0] + .05, *found["game"][1:6], found["game"][6] - .05]
    p["team"]["home"] = [p["team"]["home"][0] + .05, *p["team"]["home"][1:3], p["team"]["home"][3] - .05]
    sim = {**simlink.as_prediction("g", found), **{k: found[k] for k in ("players", "other", "dst")}, "as_of": iso(KICK)}
    flags = export.both_models(p, shares(), EXPECTED, {}, sim, False)[4]
    assert 0 < len(flags) <= 6 and all("disagree" in f and "00-0" not in f for f in flags) and any("club first" in f or "No touchdown" in f for f in flags)


# -- inactives ---------------------------------------------------------------------------------------------------------

def entry(i, out, status="Out"):
    return {"status": status, "date": iso(out), "athlete": {"links": [{"href": f"https://www.espn.com/nfl/player/_/id/{i}/x"}]}}


def test_injury_feed_counts_once_the_list_is_out():
    out = lambda m: KICK - timedelta(minutes=m)
    team = lambda *rows: {"injuries": [{"id": "21", "injuries": list(rows)}, {"id": "9", "injuries": [entry(99, out(86)), entry(98, out(86))]}]}
    feed = team(entry(1, KICK - timedelta(days=1)), entry(2, out(87)), entry(3, out(84)), entry(4, out(84), "Active"), entry(5, out(84), "Questionable"))
    assert export.posted_inactives(feed, "21", KICK, out(75)) == {"1", "2", "3"}                        # one was out since yesterday
    assert export.posted_inactives(feed, "21", KICK, out(83)) == set()                                  # still arriving
    assert export.posted_inactives(feed, "21", KICK, out(85)) == set()                                  # only one seen so far
    early = team(*(entry(i, out(95)) for i in range(6)))
    assert export.posted_inactives(early, "21", KICK, out(60)) == set() and export.posted_inactives({}, "21", KICK, out(60)) == set()


@pytest.mark.parametrize("source", ["feed", "roster", "neither", "one club"])
def test_live_inactives_reach_the_roster(monkeypatch, tmp_path, source):
    from sim.ingest import nflverse
    from sim.ingest.store import AS_OF, Store
    clubs = {"KC": range(0, 50), "BUF": range(100, 150)}
    gid = lambda i: f"00-{i:07d}"
    monkeypatch.setattr(nflverse, "read", lambda name: pl.DataFrame({"espn_id": [i for r in clubs.values() for i in r], "gsis_id": [gid(i) for r in clubs.values() for i in r]}))
    old = pl.DataFrame([{"game_id": "2026_16_A_B", "season": 2026, "week": 16, "team": t, "gsis_id": gid(i), "status": "ACT", "as_of": KICK - timedelta(hours=24)} for t, r in clubs.items() for i in r], schema_overrides={"as_of": AS_OF})
    old.write_parquet(tmp_path / "rosters.parquet")
    game = {**GAME, "home_team": "KC", "away_team": "BUF", "espn": "1"}
    sites, now = {"1": {"home": {"id": "12"}, "away": {"id": "2"}}}, KICK - timedelta(minutes=70)

    def fetch(url):
        if url == export.INJURIES:
            has = {"feed": ("12", "2"), "one club": ("12",)}.get(source, ())
            return {"injuries": [{"id": c, "injuries": [entry(b + i, KICK - timedelta(minutes=86)) for i in range(7)]} for c, b in (("12", 0), ("2", 100)) if c in has]}
        if source != "roster":
            raise OSError("404")
        base = 0 if "/12/" in url else 100
        return {"entries": [{"playerId": base + i, "valid": i >= 7, "didNotPlay": i < 7} for i in range(50)] + [{"playerId": 900 + i, "valid": False, "didNotPlay": False} for i in range(15)]}

    st, done = export.with_live_inactives(Store(root=tmp_path), [game], sites, now, fetch)
    new = st.table("rosters").filter(pl.col("as_of") == now)
    if source in ("neither", "one club"):
        assert not done and not len(new)
        return
    assert done == {"2026_16_A_B"} and set(new.filter(pl.col("status") == "INA")["gsis_id"]) == {gid(b + i) for b in (0, 100) for i in range(7)} and len(new) == 100
    assert export.with_live_inactives(Store(root=tmp_path), [game], sites, KICK - timedelta(minutes=91), fetch)[1] == set()     # never before the deadline


# -- files that have not changed ---------------------------------------------------------------------------------------

def test_a_game_with_no_news_keeps_its_file(tmp_path):
    def file(at, total=44.5):
        return {"meta": {"game_id": "2026_16_A_B", "season": 2026, "week": 16, "kickoff": iso(KICK), "as_of": iso(at), "total": total, "versions": {"store": iso(at)}}, "players": [{"range": (0.1, 0.2)}]}
    now, path = KICK - timedelta(days=2), tmp_path / "2026-wk16" / "2026_16_A_B.json"
    assert export.write([file(now)], now, tmp_path)
    before = {f: f.read_bytes() for f in tmp_path.rglob("*.json")}
    soon = now + timedelta(hours=2)
    assert export.write([file(soon)], soon, tmp_path) == [] and {f: f.read_bytes() for f in tmp_path.rglob("*.json")} == before
    assert export.write([file(soon, 45.5)], soon, tmp_path) and json.loads(path.read_text())["meta"]["as_of"] == iso(soon)
    day = soon + timedelta(hours=13)
    assert export.write([file(day, 45.5)], day, tmp_path) and json.loads(path.read_text())["meta"]["as_of"] == iso(day)          # checked again, so say so
    assert export.write([], day + timedelta(days=60), tmp_path) == []


# -- seasons and the run-or-rest check ---------------------------------------------------------------------------------

def test_current_season():
    at = lambda y, m, d: schedule_check.current_season(datetime(y, m, d, tzinfo=timezone.utc))
    assert [at(2026, 12, 25), at(2027, 1, 10), at(2027, 7, 31), at(2027, 8, 1), at(2027, 9, 9)] == [2026, 2026, 2026, 2027, 2027] and seasons.default_seasons().startswith("2016-20")


def schedule(*starts, text="1:00 PM"):
    return "x.push(" + json.dumps({"nflWeeks": {"1": [{"startUtc": s, "statusText": text} for s in starts]}}) + ");"


@pytest.mark.parametrize("kick", ["2026-10-04T13:30Z", "2026-10-25T17:00Z", "2026-11-01T14:30Z", "2026-11-01T18:00Z", "2026-12-25T18:00Z", "2026-12-25T21:30Z", "2026-12-26T01:15Z", "2026-12-26T21:30Z", "2026-12-29T01:15Z", "2027-02-14T23:30Z"])
def test_every_kickoff_gets_a_run_after_the_inactives_are_out(kick):
    """London before and after the clocks change, Christmas, a Saturday, a Monday night and the Super Bowl, with runs up to 15 minutes late."""
    raw, start = schedule(kick), datetime.fromisoformat(kick.replace("Z", "+00:00"))
    months, hours = {9, 10, 11, 12, 1, 2}, {0, 1, *range(12, 24)}
    for late in (0, 15):
        runs = [t + timedelta(minutes=late) for h in range(-4, 2) for m in (7, 37) if (t := (start + timedelta(hours=h)).replace(minute=m)).hour in hours and t.month in months]
        due = [r for r in runs if schedule_check.games_within(raw, r, 1.75)]
        assert due and all(r < start for r in due) and sum(start - r <= timedelta(minutes=80) for r in due) >= 2


def test_daily_run_rests_in_the_offseason():
    raw, at = schedule("2026-09-10T00:20Z", "2027-02-14T23:30Z", text="TBD"), lambda *d: datetime(*d, tzinfo=timezone.utc)
    assert [schedule_check.in_season(raw, at(*d)) for d in ((2026, 8, 20), (2026, 9, 2), (2027, 2, 18), (2027, 3, 1))] == [False, True, True, False]


def test_a_file_that_is_not_out_yet_reads_as_empty(monkeypatch, tmp_path):
    from sim.ingest import nflverse
    monkeypatch.setattr(nflverse, "RAW", tmp_path)
    old, out = pl.DataFrame({"season": [2026], "week": [1], "x": ["a"]}), {"snaps"}

    def fake(years, current, max_age=0):
        for s in years:
            for n in nflverse.SEASONAL:
                if not nflverse.path(n, s).exists():
                    assert s < 2027 or n in out, f"{n} {s} would be a 404"
                    old.with_columns(pl.lit(s).alias("season")).write_parquet(nflverse.path(n, s))
        return {"v": "1"}

    monkeypatch.setattr(nflverse, "download", fake)
    monkeypatch.setattr(seasons, "missing", lambda url: not any(f"{n}_" in url or n in url for n in ("snap_counts",)) if "snaps" in out else True)
    assert seasons.download(2026, 2027) == {"v": "1"}
    assert nflverse.read("pbp", 2027).columns == old.columns and len(nflverse.read("pbp", 2027)) == 0 and len(nflverse.read("snaps", 2027)) == 1
    out.add("pbp")
    monkeypatch.setattr(seasons, "missing", lambda url: "play_by_play" not in url)
    seasons.download(2026, 2027)
    assert len(nflverse.read("pbp", 2027)) == 1                              # it came out, so the stand-in is gone


def test_a_bad_connection_is_not_an_empty_season(monkeypatch):
    import urllib.error
    from sim.ingest import nflverse

    def fail(code):
        def get(url, tries=1):
            raise urllib.error.HTTPError(url, code, "", {}, None)
        return get
    monkeypatch.setattr(nflverse, "get", fail(404))
    assert seasons.missing("u")
    monkeypatch.setattr(nflverse, "get", fail(503))
    with pytest.raises(urllib.error.HTTPError):
        seasons.missing("u")
