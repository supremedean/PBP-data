from datetime import datetime, timezone

import numpy as np
import pytest

from openers import nfl, run

U = timezone.utc
TUE = datetime(2026, 12, 29, 15, 0, tzinfo=U)       # 10 am Eastern
THU17, SUN17 = datetime(2027, 1, 1, 1, 15, tzinfo=U), datetime(2027, 1, 3, 18, tzinfo=U)
WK18, WK19 = datetime(2027, 1, 10, 5, tzinfo=U), datetime(2027, 1, 16, 21, tzinfo=U)
MON = datetime(2026, 12, 28, 11, 0, tzinfo=U)       # 6 am Eastern
GAMES = {"a": THU17, "b": SUN17, "c": WK18, "d": WK19}


def test_tuesday_makes_this_weeks_props_and_next_weeks_market():
    assert nfl.due(TUE, GAMES) == {"a": ["market", "props"], "b": ["market", "props"], "c": ["market"]}
    assert nfl.due(TUE, GAMES, {"a": {"market", "props"}, "b": {"market"}, "c": {"market"}}) == {"b": ["props"]}


def test_only_around_tuesday():
    assert nfl.due(MON.replace(hour=10), GAMES) == {}                       # last Tuesday is too long ago
    assert "a" in nfl.due(TUE.replace(day=30), GAMES)                       # a late start catches up
    assert nfl.due(TUE.replace(day=31, hour=16), GAMES) == {}
    assert nfl.tuesday(datetime(2026, 9, 15, 14, tzinfo=U)) == datetime(2026, 9, 15, 14, tzinfo=U)      # summer time


def test_monday_makes_the_same_games_but_those_of_teams_that_play_that_night():
    assert nfl.due(MON, GAMES) == nfl.due(TUE, GAMES)
    tonight = datetime(2026, 12, 29, 1, 15, tzinfo=U)
    games = [("t", tonight, ("DET", "NYG")), ("a", THU17, ("CIN", "BAL")), ("b", SUN17, ("DAL", "NYG")), ("c", WK18, ("GB", "DET"))]
    wait = nfl.waiting(MON, games)
    assert {"b", "c"} <= wait and "a" not in wait and nfl.waiting(TUE, games) == set()
    assert nfl.due(MON, {**GAMES, "t": tonight}, None, wait) == {"a": ["market", "props"]}          # nothing on the game of that night itself
    assert nfl.due(TUE, GAMES, {"a": {"market", "props"}}, nfl.waiting(TUE, games)) == {"b": ["market", "props"], "c": ["market"]}
    assert nfl.waiting(MON, [x for x in games if x[0] != "t"]) == set()


def test_started_games_are_left_out():
    assert "a" not in nfl.due(TUE, {"a": TUE})


def test_half_splits_most_evenly():
    x = np.array([0] * 30 + [1] * 30 + [2] * 40)
    assert nfl.half(x) == (1.5, .4) or nfl.half(x) == (.5, .7)
    assert nfl.half(np.arange(100))[0] == 49.5


def test_spread_is_written_from_the_home_side():
    rng = np.random.default_rng(0)
    home, away = rng.poisson(27, 5000), rng.poisson(20, 5000)
    m = nfl.market(np.stack([home, away]))
    line, cover, mean, rungs = m["SPREAD"].values()
    assert -8 <= line <= -6 and mean == pytest.approx(-7, abs=.3) and m["ML"]["over"] > .7
    assert cover == pytest.approx(((home - away) > -line).mean(), abs=1e-4)
    assert [r[0] for r in rungs] == sorted(r[0] for r in rungs) and rungs[0][1] < rungs[-1][1]      # more points for home, more covers


def test_market_ladder_has_every_half_point():
    x = np.random.default_rng(1).integers(-30, 31, 5000)
    lines = [r[0] for r in nfl.ladder(x, 99)]
    assert np.diff(lines).tolist() == [1] * (len(lines) - 1)                # 3 and 7 are common margins, so none may be skipped
    assert len(nfl.ladder(np.arange(400))) <= 33


def test_props_count_only_games_he_plays_and_skip_unlikely_ones():
    sims = 1000
    players = [{"id": "q", "name": "Q", "team": "A", "pos": "QB"}, {"id": "w", "name": "W", "team": "A", "pos": "WR"}, {"id": "x", "name": "X", "team": "A", "pos": "WR"}]
    zero = np.zeros((3, sims), int)
    stats = {k: zero.copy() for k in ("PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "TD", "FGM", "KPTS")}
    stats["PASSY"][0] = 250
    snaps = np.ones((3, sims), int)
    snaps[1, :400], snaps[2, :600] = 0, 0
    stats["RECY"][1, 400:], stats["RECY"][2, 600:] = 60, 60
    rows = {(r["player"], r["stat"]): r for r in nfl.props(players, stats, snaps)}
    assert rows["w", "RECY"]["avg"] == 60 and ("x", "RECY") not in rows
    assert ("q", "PASSRUSHY") in rows and ("w", "PASSRUSHY") not in rows


def test_a_saved_part_is_not_made_again(monkeypatch):
    monkeypatch.setattr(nfl, "coming", lambda *a: GAMES)
    monkeypatch.setattr(nfl, "slate", lambda *a: [])
    monkeypatch.setattr(nfl, "build", lambda at: pytest.fail("built for nothing"))
    row = {"line": 1}
    have = {k: {"espn": k, "market": {"TOTAL": row}, "props": [row] if k != "c" else []} for k in "abc"}
    assert nfl.make(TUE, have) == []


def saved(who="7", chance=1.0, **more):
    ours = {"at": "2026-12-29T15:05:00Z", "props_at": None, "who": {who: [1.0, chance, "A B", "MIN"]}}
    return {"espn": "c", "kickoff": "2027-01-10T18:00:00Z", "ours": ours, "market": {"TOTAL": {"line": 1}}, "props": [], **more}


def test_a_game_where_both_sides_rest_is_not_made_again_for_its_props(monkeypatch):
    monkeypatch.setattr(nfl, "coming", lambda *a: {"a": THU17})
    monkeypatch.setattr(nfl, "slate", lambda *a: [])
    monkeypatch.setattr(nfl, "build", lambda at: pytest.fail("built for nothing"))
    saved = run.merge(None, {"league": "nfl", "game": "g", "espn": "a", "season": 2026, "week": 18, "kickoff": "2027-01-10T18:00:00Z", "home": {}, "away": {}, "ours": {"rest": ["BUF", "NYJ"], "props_at": "x", "props": []}})
    assert saved["ours"]["rest"] == ["BUF", "NYJ"] and saved["props"] == []
    assert nfl.make(TUE, {"g": {**saved, "market": {"TOTAL": {}}}}) == []


@pytest.fixture
def news(monkeypatch):
    import sim.export.__main__ as export
    from news import changes
    calls, found, after, page, coming = [], [], {}, {}, {"MIN": "b"}
    monkeypatch.setattr(changes, "read", lambda league, after, until: [c for c in found if after < nfl.utc(c["seen"]) <= until])
    monkeypatch.setattr(export, "site_game", lambda espn: {"odds": {}})
    monkeypatch.setattr(nfl, "simulate", lambda jobs, now, sims, gone: calls.append((jobs, gone)) or [{"espn": e, "ours": {"who": after}} for e in jobs])
    monkeypatch.setattr(nfl, "listed", lambda: dict(page))
    monkeypatch.setattr(nfl, "next_games", lambda now: dict(coming))
    monkeypatch.setattr(nfl, "DONE", set())
    monkeypatch.setattr(nfl, "TRIED", {})

    def add(to, player="7", seen="2026-12-30T20:00:00Z", frm="active"):
        found.append({"player": player, "name": "A B", "team": "MIN", "from": frm, "to": to, "seen": seen, "by": "ESPN's injury list", "url": None})
    add.after, add.page, add.next = after, page, coming
    return add, calls


LATER = datetime(2026, 12, 30, 21, tzinfo=U)


def test_a_starter_on_injured_reserve_makes_the_game_again_once(news):
    add, calls = news
    add("reserve")
    page, = nfl.rework(LATER, [saved()])
    assert page["why"][0]["to"] == "reserve" and calls == [({"c": ["market"]}, {"7"})]
    assert nfl.rework(LATER, [saved()]) == [] and len(calls) == 1


@pytest.mark.parametrize("to, player, seen", [("out", "7", "2026-12-30T20:00:00Z"), ("reserve", "8", "2026-12-30T20:00:00Z"), ("reserve", "7", "2026-12-29T15:00:00Z")])
def test_other_news_changes_nothing(news, to, player, seen):
    add, calls = news
    add(to, player, seen)
    assert nfl.rework(LATER, [saved()]) == [] and not calls


PROPS = [{"player": "00-7", "name": "A B", "team": "MIN", "stat": "RECY", "line": 50.5}]


def test_someone_ruled_out_of_the_next_game_counts_there_only(news):
    add, calls = news
    add("out")
    add.next["MIN"] = "c"
    page, = nfl.rework_props(LATER, [saved(props=PROPS)])
    assert page["why"][0]["to"] == "out" and calls == [({"c": ["props"]}, set())]


def test_espns_list_counts_before_the_news_log_has_him(news):
    add, calls = news
    add.next["MIN"] = "c"
    add.page["7"] = ("out", nfl.utc("2026-12-29T15:04:00Z"))          # in our lines already
    assert nfl.rework_props(LATER, [saved(props=PROPS)]) == []
    add.page["7"] = ("out", nfl.utc("2026-12-30T20:00:00Z"))
    page, = nfl.rework_props(LATER, [saved(props=PROPS)])
    assert (page["why"][0]["name"], page["why"][0]["by"]) == ("A B", "ESPN's injury list")
    assert nfl.rework_props(LATER, [saved(chance=0., props=PROPS)]) == [] and len(calls) == 1


def test_someone_who_comes_back_counts_and_the_model_has_the_last_word(news):
    add, calls = news
    add.next["MIN"] = "c"
    add("active", frm="out")
    assert nfl.rework_props(LATER, [saved(chance=0., props=PROPS)]) == [] and len(calls) == 1          # still 0 in the model
    nfl.DONE.clear()
    add.after["7"] = [1.0, .9]
    assert len(nfl.rework_props(LATER, [saved(chance=0., props=PROPS)])) == 1
    assert nfl.rework_props(LATER, [saved(props=PROPS)]) == []          # we had him playing all along


def test_regulars_are_written_down_with_their_chance():
    row = lambda i, g, usual, on: {"gsis_id": i, "group": g, "share_usual": usual, "snap_share": usual, "p_active": on, "full_name": i.upper()}
    q = row("q", "QB", 1., 1.)
    assert nfl.regulars([q, row("w", "WR", .8, 1.)], [q, row("w", "WR", .8, 1.), row("out", "RB", .6, 0.), row("few", "TE", .3, 1.), row("new", "WR", None, 1.)], "MIN") == {"q": [1., 1., "Q", "MIN"], "w": [.8, 1., "W", "MIN"], "out": [.6, 0., "OUT", "MIN"]}


def test_back_off_reserve_before_we_look_changes_nothing(news):
    add, calls = news
    add("reserve")
    add("active", seen="2026-12-30T20:30:00Z")
    assert nfl.rework(LATER, [saved()]) == [] and not calls


def test_a_line_on_espn_blocks_it(news, monkeypatch):
    import sim.export.__main__ as export
    add, calls = news
    add("reserve")
    monkeypatch.setattr(export, "site_game", lambda espn: {"odds": {"details": "MIN -3"}})
    assert nfl.rework(LATER, [saved()]) == [] and not calls


def test_games_saved_without_starters_are_left_alone(news):
    add, calls = news
    add("reserve")
    old = saved()
    del old["ours"]["who"]
    assert nfl.rework(LATER, [old]) == [] and not calls
