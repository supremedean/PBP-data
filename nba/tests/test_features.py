"""A projection must not see its own game or a later one."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from nba import features as F
from nba import ingest

TIP = datetime(2026, 1, 10, 0, 30, tzinfo=timezone.utc)


def man(i, minutes=24., points=5, reason=None):
    return {"player": i, "name": f"P{i}", "pos": "G", "minutes": minutes, "starter": i % 10 < 5, "reason": reason, "two_a": 2. * points, "two_m": float(points), **{s: 1. for s in F.STATS[2:]}}


def game(i, tip):
    return {"game_id": i, "season": 2026, "tip": tip, "home_id": 1, "away_id": 2}


def fake(monkeypatch, games):
    import polars as pl

    rows = [r | {"game_id": g["game_id"], "team_id": t} for g, points in games for t in (1, 2) for r in [man(t * 10 + k, points=points) for k in range(10)]]
    monkeypatch.setattr(F, "load", lambda seasons: (pl.DataFrame([g for g, _ in games]).sort("tip"), pl.DataFrame(rows, infer_schema_length=None)))
    return {g["game_id"]: sides for g, sides, _ in F.walk([2026])}


def test_later_games_change_nothing(monkeypatch):
    first = [(game(1, TIP), 5), (game(2, TIP + timedelta(days=2)), 5)]
    a = fake(monkeypatch, first + [(game(3, TIP + timedelta(days=4)), 5)])
    b = fake(monkeypatch, first + [(game(3, TIP + timedelta(days=4)), 50)])
    assert str(a) != "" and [f for _, _, f in a[3]] == [f for _, _, f in b[3]]  # not its own result either
    assert [f for _, _, f in a[2]] == [f for _, _, f in b[2]]


def test_a_game_still_being_played_is_not_known(monkeypatch):
    early = fake(monkeypatch, [(game(1, TIP), 5), (game(2, TIP + timedelta(hours=3)), 5)])
    late = fake(monkeypatch, [(game(1, TIP), 5), (game(2, TIP + timedelta(hours=4)), 5)])
    assert early[2][0][2][0]["games"] == 0 and late[2][0][2][0]["games"] == 1


def test_only_the_named_absentees_are_out():
    rows = [man(1), man(2, 0., reason="COACH'S DECISION"), man(3, 0., reason="LEFT ANKLE SPRAIN"), man(4, 0., reason=None)]
    assert [r["player"] for r in F.available(rows)] == [1, 2]


def test_teammates_out_add_minutes():
    s = F.State()
    for k in range(6):
        s.add(game(k, TIP + timedelta(days=2 * k)), [(1, [man(i) for i in range(10, 20)]), (2, [man(i) for i in range(20, 30)])])
    later = game(9, TIP + timedelta(days=14))
    full, short = (s.before(later, 1, [man(i) for i in range(a, 20)]) for a in (10, 12))
    assert full[-1]["gone_same"] == 0 and short[-1]["gone_same"] == pytest.approx(48)


def test_minutes_are_less_certain_after_a_change():
    from nba import players

    s = F.State()
    for k in range(6):
        s.add(game(k, TIP + timedelta(days=2 * k)), [(1, [man(i) for i in range(10, 20)]), (2, [man(i) for i in range(20, 30)])])
    feats = s.before(game(9, TIP + timedelta(days=14)), 1, [man(i) for i in range(10, 20)])
    spread = lambda feats: dict(zip(*(players.side(feats, players.params())[i].tolist() for i in (0, 3))))
    usual, benched, short = spread(feats), spread([f | ({"last_game": 4.} if i == 3 else {}) for i, f in enumerate(feats)]), spread([f | {"new_other": 60.} for f in feats])
    assert benched[3] > 1.03 * usual[3] and all(short[k] > 1.05 * usual[k] for k in usual)
    older = {k: v for k, v in players.params().items() if k != "spread_more"}          # settings from before these weights still work
    assert players.side(feats, older)[3].tolist() == pytest.approx((np.interp(players.side(feats, older)[1], older["spread_at"], older["spread"]) * players.CLOSER).tolist())


def test_closing_line_ignores_live_odds_and_prices():
    book = lambda name, spread, total: {"provider": {"name": name}, "homeTeamOdds": {"close": {"pointSpread": {"american": spread}}}, "close": {"total": {"american": total}}}
    assert ingest.closing([book("A", "-4.5", "230.5"), book("B", "-5.5", "231.5"), book("A - Live Odds", "+20.5", "180.5"), book("C", "-110", "-110")]) == (-5.0, 231.0)
    assert ingest.closing([book("A", "PK", "220")]) == (0.0, 220.0)
    assert ingest.closing([]) == (None, None)


def test_no_available_man_is_dropped_from_240_minutes():
    from nba import players
    s = F.State()
    for k in range(6):
        s.add(game(k, TIP + timedelta(days=2 * k)), [(1, [man(i) for i in range(10, 20)]), (2, [man(i) for i in range(20, 30)])])
    _, m, play, *_ = players.side(s.before(game(9, TIP + timedelta(days=14)), 1, [man(i) for i in range(10, 20)]), players.params())
    assert (m * play).sum() == pytest.approx(240, abs=1) and np.all((0 < play) & (play < 1))


def test_an_announced_lineup_is_used():
    from nba import players

    s = F.State()
    for k in range(6):
        s.add(game(k, TIP + timedelta(days=2 * k)), [(1, [man(i) for i in range(10, 20)]), (2, [man(i) for i in range(20, 30)])])
    feats = s.before(game(9, TIP + timedelta(days=14)), 1, [man(i) for i in range(10, 20)])

    def run(first):
        keep, m, play, _, start, _ = players.side([f | ({"first": float(i in first)} if first else {}) for i, f in enumerate(feats)], players.params())
        return {int(k): (a, b, c) for k, a, b, c in zip(keep, m, play, start)}

    usual, promoted, partial = run(()), run((0, 1, 2, 3, 9)), run((0, 1))
    assert promoted[9][0] > usual[9][0] + 3 and promoted[9][1] == 1 and promoted[9][2] > .99  # a reserve named to start
    assert promoted[4][0] < usual[4][0] and promoted[4][2] < .01  # the man he replaces
    assert partial == usual  # an incomplete lineup is ignored


def test_season_averages_are_plain_and_start_over():
    from nba import sample
    from nba.export import season
    from nba.features import State
    rng, state, games = np.random.default_rng(1), State(), [sample.box(np.random.default_rng(k), 1) for k in range(3)]
    for k, rows in enumerate(games):
        state.add({"game_id": k, "season": 2026 if k == 0 else 2027, "tip": sample.TIP + timedelta(days=2 * k)}, [(1, rows), (2, sample.box(rng, 2))])
    points = lambda r: 2 * r["two_m"] + 3 * r["three_m"] + r["ftm"]
    game = {"game_id": 9, "season": 2027, "tip": sample.TIP + timedelta(days=9)}
    found = season(state.before(game, 1, games[2])[0])
    assert found["games"] == 2 and found["PTS"] == round((points(games[1][0]) + points(games[2][0])) / 2, 2)
    assert season(state.before(game | {"season": 2028}, 1, games[2])[0]) is None


def test_playoff_rotations_are_shorter():
    from nba import players

    s = F.State()
    for k in range(6):
        rows = [[man(i + j, 32. if j < 5 else 16.) for j in range(10)] for i in (10, 20)]
        s.add(game(k, TIP + timedelta(days=2 * k)), [(1, rows[0]), (2, rows[1])])
    later = game(9, TIP + timedelta(days=14))
    usual, regular, late, play_in = (players.side(s.before(later | x, 1, rows[0]), players.params()) for x in ({}, {"season_type": 2}, {"season_type": 3}, {"season_type": 5}))
    by = lambda x: dict(zip(x[0].tolist(), x[1]))
    assert by(usual) == by(regular) == by(play_in)
    assert all(by(late)[k] > by(usual)[k] for k in range(5)) and all(by(late)[k] < by(usual)[k] for k in range(5, 10))
    assert (late[1] * late[2]).sum() == pytest.approx(240, abs=1)


def test_minutes_a_game_stay_while_a_player_is_hurt():
    state = F.State()
    for i in range(8):
        here = [man(k) for k in range(1, 9)] + ([man(9, minutes=36.)] if i < 2 else [man(9, minutes=0.)])
        state.add(game(i, TIP + timedelta(days=i)), [(1, here), (2, [man(k) for k in range(11, 21)])])
    assert state.regulars(1).get(9, 0) == 0 and state.per_game(9, 2026) == pytest.approx(36, rel=.1)
    assert state.per_game(9, 2027) is None and state.per_game(99, 2026) is None


def test_nights_before_the_playoffs_without_the_regulars_are_looked_past():
    """A team that rests its regulars at the end of the season isn't a new team, but only the playoffs look past it."""
    tip = datetime(2027, 3, 1, tzinfo=timezone.utc)
    night = lambda i, kind=2: {"game_id": i, "season": 2027, "season_type": kind, "tip": tip + timedelta(days=2 * i), "home_id": 1, "away_id": 2}
    usual = lambda t: [man(t * 100 + k, 34. if k < 5 else 70 / 5) for k in range(10)]
    bench = [man(100 + k, 48. if k < 9 else 24.) for k in range(5, 10)] + [man(199, 24.)]  # one of them had never played
    done = [(night(i), [(1, bench if i == 11 else usual(1)), (2, usual(2))]) for i in range(12)]
    late = F.closing([g for g, _ in done])
    assert {t for _, t in late} == {1, 2} and {i for i, _ in late} == set(range(12 - F.REST, 12))
    plain, rested = F.State(), F.State(late)
    for x in done:
        plain.add(*x); rested.add(*x)
    at = lambda s, rows: {f["player"]: f for f in s.before(night(12, 3), 1, rows)}
    was, now = at(plain, usual(1)), at(rested, usual(1))
    assert was[105]["fast"] > now[105]["fast"] + 5 and now[105]["fast"] == pytest.approx(14) and was[100]["last_game"] == 0 and now[100]["last_game"] == 34
    assert 199 in rested.players and rested.last == plain.last and (rested.team(rested.made, 1) == plain.team(plain.made, 1)).all()
    assert [f["fast"] for f in rested.before(night(12, 3), 2, usual(2))] == [f["fast"] for f in plain.before(night(12, 3), 2, usual(2))]
    assert F.postseason([night(12, 3), night(13, 5)]) and not F.postseason([night(12)]) and not F.postseason([]) and not F.postseason([night(12), night(13, 5)])
