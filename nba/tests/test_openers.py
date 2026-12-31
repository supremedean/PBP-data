from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from nba import features, rating, strength
from nba.features import STATS
from openers import nba
from sim.timeutil import iso

TIP = datetime(2026, 12, 29, 0, 30, tzinfo=timezone.utc)


def game(h, a, n=0, season=2027):
    return {"game_id": n, "home_id": h, "away_id": a, "season": season, "neutral": False, "tip": TIP}


def test_ratings_learn_who_is_better():
    r = rating.Ratings()
    for _ in range(200):
        r.add(game(1, 2), 120, 100)
        r.add(game(2, 1), 100, 120)
    x, y = r.expect(1, 2, True)
    assert x - y == pytest.approx(20, abs=1) and x + y == pytest.approx(220, abs=2)
    before = r.scores[1]
    r.add(game(3, 4, season=2028), 110, 110)
    assert r.scores[1] == pytest.approx(before * rating.KEEP)


def night(made, taken=35, two=30, free=15):
    return [{"minutes": 240., "two_m": two, "three_m": made, "three_a": taken, "ftm": free}]


def test_hot_shooting_from_three_is_mostly_taken_back_from_the_total():
    r = rating.Ratings()
    for _ in range(60):
        for a, b in ((1, 2), (3, 4), (2, 3), (4, 1)):
            rating.follow(r, game(a, b), [(a, night(12)), (b, night(12))])
    assert [r.luck(t) for t in (1, 2, 3, 4)] == pytest.approx([0] * 4, abs=.05)
    for _ in range(5):
        rating.follow(r, game(1, 2), [(1, night(20)), (2, night(12))])
    assert r.luck(1) < -2 and r.luck(2) < -2 and abs(r.luck(3)) < 1.5          # the threes fell for one and against the other
    p, args = strength.params(), ((118, 108), (117, 109), (2, 1), False, False)
    same = [np.zeros(len(STATS))] * 2
    plain, evened = strength.lines(p, same, (0, 0), *args), strength.lines(p, same, (r.luck(1), r.luck(2)), *args)
    assert evened[0] == plain[0] and evened[1] < plain[1] - 1


def test_a_missing_scorer_moves_the_spread_and_total():
    p, args = strength.params(), ((118, 108), (117, 109), (2, 1), False, False)
    none, less = np.zeros(len(STATS)), np.zeros(len(STATS))
    whole = strength.lines(p, [none, none], (0, 0), *args)
    assert -16 < whole[0] < -5 and 215 < whole[1] < 237
    for stat, by in (("three_m", -2.), ("three_a", -4.), ("two_m", -5.), ("two_a", -9.), ("ftm", -5.), ("fta", -6.), ("ast", -5.)):
        less[STATS.index(stat)] = by
    home, away = strength.lines(p, [less, none], (0, 0), *args), strength.lines(p, [none, less], (0, 0), *args)
    assert home[0] > whole[0] + 1 and away[0] < whole[0] - 1 and home[1] == pytest.approx(away[1])
    assert (strength.change(features.State(), 1, [], None) == 0).all()          # a team that hasn't played


def test_the_lines_without_lineups_still_work():
    spread, total = rating.lines(rating.params(), (118, 108), (117, 109), (2, 1), False, False)
    assert -16 < spread < -5 and 215 < total < 237


def test_ladder_and_line():
    x = nba.line(np.arange(20))
    assert x["line"] == 9.5 and x["over"] == .5 and x["ladder"][0][1] > x["ladder"][-1][1]
    margin = nba.line(np.arange(-5, 15), home_line=True)          # home wins by 4.5 on average
    assert margin["line"] == -4.5 and margin["ladder"][0][1] < margin["ladder"][-1][1]
    assert nba.line(np.zeros(100)) is None


def test_due_36_hours_out_and_only_once():
    g = game(1, 2, 5)
    assert not nba.due([g], {}, TIP - timedelta(hours=37))
    assert nba.due([g], {}, TIP - timedelta(hours=36))
    assert not nba.due([g], {"nba-5": 1}, TIP - timedelta(hours=30))
    assert not nba.due([g], {}, TIP - timedelta(minutes=30))


def test_a_replay_never_shows_the_simulator_the_games_own_line(monkeypatch):
    import polars as pl
    from nba import players
    from nba.tests.test_features import game as one, man
    seen = []
    games = [one(k, TIP + timedelta(days=2 * k)) | {"season": 2027, "season_type": 2, "neutral_site": False, "spread": -4.5, "total": 260., "home_score": 110, "away_score": 100} for k in range(3)]
    rows = [r | {"game_id": g["game_id"], "team_id": t} for g in games for t in (1, 2) for r in [man(t * 10 + k) for k in range(10)]]
    monkeypatch.setattr(features, "load", lambda seasons: (pl.DataFrame(games), pl.DataFrame(rows, infer_schema_length=None)))

    class Here:          # runs the jobs in this process
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def map(self, f, jobs): return [seen.extend(j[0]) or [(100., 100.)] * len(j[0]) for j in jobs]
    monkeypatch.setattr("concurrent.futures.ProcessPoolExecutor", Here)
    made, real, played = rating.replay(2027, 2027, 36)
    assert len(seen) == len(made) == 3 and all(x[0]["spread"] is None and x[0]["total"] is None for x in seen)
    assert all(f["favored"] == 0 and f["gap"] == 6 for x in seen for _, _, feats in x[1] for f in feats)
    assert [g["total"] for g in played] == [260.] * 3 and real.tolist() == [[10., 210.]] * 3          # whoever fits on the line still gets it


def test_lines_are_made_again_once_a_team_has_played_or_reported(monkeypatch):
    now = datetime(2026, 12, 31, 5, tzinfo=timezone.utc)
    team, tip = lambda t: {"abbr": t}, now - timedelta(hours=5)
    page = lambda **knew: {"game": "g", "espn": "1", "kickoff": iso(now + timedelta(hours=20)), "home": team("AA"), "away": team("BB"), "ours": {"knew": knew}}
    over = lambda at, state="STATUS_FINAL": {"state": state, "tip": at, "home": team("AA"), "away": team("CC")}
    before, said = iso(tip - timedelta(days=2)), set()
    monkeypatch.setattr(nba.feed, "reported", lambda t, *_: t in said)
    ask = lambda p, *events: bool(nba.stale(now, [p], events))
    old = page(AA=[before, False], BB=[before, False])
    assert ask(old, over(tip)) and not ask(old, over(tip, "STATUS_IN_PROGRESS")) and not ask(old) and not ask(old, over(tip - timedelta(days=2)))
    assert ask(page(AA=[None, False]), over(tip)) and not ask({**old, "ours": {}}, over(tip))
    said.add("BB")
    assert ask(old) and not ask(page(AA=[before, False], BB=[before, True]))
    fresh = lambda a, b: {"ours": {"knew": {"AA": [a, False], "BB": [before, b]}}}
    assert nba.newer(old, fresh(iso(tip), False)) and nba.newer(old, fresh(before, True)) and not nba.newer(old, fresh(before, False))
