from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from nba import features, rating
from openers import nba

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


def test_our_line_has_the_home_team_favored_when_it_is_better():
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
