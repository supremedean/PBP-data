"""Our own spread: who counts as missing, what a quarterback is worth, and that nothing from a book gets in."""
import json
from datetime import datetime, timedelta

import polars as pl
import pytest

from sim.ingest.store import AS_OF, ROOT, Store
from sim.models.handicap import NAMES, PATH, Handicap, Passers, games_played
from sim.models.strength import Strength, scored
from sim.timeutil import UTC

needs_store = pytest.mark.skipif(not (ROOT / "snaps.parquet").exists(), reason="no local store")
START = datetime(2025, 9, 7, 17, tzinfo=UTC)
FLAT = {"home": 1.5, "points": dict.fromkeys(NAMES, 0.0)}


def season(gain, weeks=12, status=None, report=None):
    """A and B play each other every week. gain(team, week, quarterback) is what a team adds per snap. A's starter is q1 until he gives way to q2 after week 9."""
    plays, snaps, rosters, day, sched, results = [], [], [], [], [], []
    for w in range(1, weeks + 2):
        kick, game = START + timedelta(days=7 * (w - 1)), f"2025_{w:02}_A_B"
        home, away = ("A", "B") if w % 2 else ("B", "A")
        qb = {"A": "q1" if w <= 9 else "q2", "B": "q3"}
        sched.append((game, 2025, w, "REG", kick, home, away, "Home", START - timedelta(days=100)))
        for t, line in (("A", ("lt", "lg", "wr")), ("B", ("lb", "cb"))):
            for p in line:
                rosters.append((game, t, p, (status or {}).get(p, "ACT") if w == weeks + 1 else "ACT", kick - timedelta(days=1)))
        day.append((game, qb[home], qb[away], kick - timedelta(minutes=90)))
        if w > weeks:
            continue
        done, points = kick + timedelta(hours=4), {}
        for t, o in (("A", "B"), ("B", "A")):
            g = gain(t, w, qb[t])
            points[t] = round(21 + 40 * g)
            plays += [(game, 2025, w, kick, home, away, t, o, float(g + (.5 if k % 2 else -.5)), 1.0, 0.0, 0.0, "pass", done) for k in range(60)]
            snaps += [(game, w, t, p, pos, off, dfn, kick, done) for p, pos, off, dfn in ((("lt", "T", 1., 0.), ("lg", "G", 1., 0.), ("wr", "WR", .8, 0.)) if t == "A" else (("lb", "LB", 0., .9), ("cb", "CB", 0., 1.)))]
        plays = [p if len(p) > 14 or p[0] != game else (*p, points[home], points[away]) for p in plays]
        results.append((game, done))
    f = lambda rows, **kinds: pl.DataFrame(rows, schema=kinds, orient="row")
    s, i, x = pl.String, pl.Int64, pl.Float64
    return Store({
        "plays": f(plays, game_id=s, season=i, week=i, kickoff=AS_OF, home_team=s, away_team=s, posteam=s, defteam=s, epa=x, **{"pass": x}, rush=x, two_point_attempt=x, play_type=s, as_of=AS_OF, home_score=i, away_score=i),
        "snaps": f(snaps, game_id=s, week=i, team=s, gsis_id=s, position=s, offense_pct=x, defense_pct=x, kickoff=AS_OF, as_of=AS_OF),
        "rosters": f(rosters, game_id=s, team=s, gsis_id=s, status=s, as_of=AS_OF),
        "gameday": f(day, game_id=s, home_qb_id=s, away_qb_id=s, as_of=AS_OF),
        "schedule": f(sched, game_id=s, season=i, week=i, game_type=s, kickoff=AS_OF, home_team=s, away_team=s, location=s, as_of=AS_OF),
        "injuries": f([(f"2025_{weeks + 1:02}_A_B", "A", p, r, START + timedelta(days=7 * weeks - 2)) for p, r in (report or {}).items()], game_id=s, team=s, gsis_id=s, report_status=s, as_of=AS_OF)})


def model(store, params=None, weeks=12):
    view = store.view(START + timedelta(days=7 * weeks, minutes=-60))
    return view, Handicap(view, 2025, Strength(scored(view.read("plays"))).rate(view.at, 2025), params or FLAT)


NEXT = {"game_id": "2025_13_A_B", "home_team": "A", "away_team": "B"}


def test_only_players_who_usually_play_and_cannot_are_missing():
    even = lambda t, w, q: 0
    view, h = model(season(even))
    assert h.missing(view, [NEXT]) == {("2025_13_A_B", "A"): {}, ("2025_13_A_B", "B"): {}}
    view, h = model(season(even, status={"lt": "RES", "cb": "INA"}, report={"lg": "Out", "wr": "Questionable"}))
    gone = h.missing(view, [NEXT])
    assert gone["2025_13_A_B", "A"] == {"line": 2.0} and gone["2025_13_A_B", "B"] == {"defense": 1.0}


def test_the_quarterback_is_rated_apart_from_his_team():
    view, h = model(season(lambda t, w, q: {"q1": .3, "q2": -.2}.get(q, 0)))
    assert h.usual("A") == ("q2", None)       # three of the last six starts each, and his are the later ones
    assert h.passers.rate("A", "q1") > h.passers.rate("A", "q2") + 3
    assert h.inputs("A", "q1")["backup"] == 1 and h.inputs("A", "q2")["backup"] == 0 and h.inputs("B")["backup"] == 0


def test_a_doubtful_starter_counts_for_as_often_as_he_plays():
    view, h = model(season(lambda t, w, q: {"q1": .3, "q2": -.2}.get(q, 0)), {"home": 1.5, "points": dict.fromkeys(NAMES, 0.0) | {"quarterback_play": .5}})
    good, bad = h.points("A", "q1"), h.points("A", "q2")
    assert h.with_passers("A", [("q1", .6), ("q2", .9)]) == pytest.approx(.6 * good + .4 * bad)
    assert h.with_passers("A", [("q1", .3)]) == good and h.with_passers("A", []) == h.points("A")


def test_better_teams_get_more_points_and_a_neutral_field_takes_home_away():
    p = {"home": 1.5, "points": dict.fromkeys(NAMES, 0.0) | {"points": .5, "form": .3, "quarterback_play": .5}}
    view, h = model(season(lambda t, w, q: .15 if t == "A" else -.15), p)
    assert h.points("A") > 3 > -3 > h.points("B")
    assert h.margin(("A",), ("B",)) - h.margin(("A",), ("B",), True) == pytest.approx(1.5)
    assert h.margin(("A",), ("B",), True) == pytest.approx(-h.margin(("B",), ("A",), True))
    assert h.inputs("A", None, None, 13)["bye"] == 0 and h.inputs("A", None, None, 14)["bye"] == 1


def test_a_playoff_game_counts_as_played_when_looking_for_a_bye():
    view, h = model(season(lambda t, w, q: 0, weeks=19), weeks=19)
    assert h.inputs("A", None, None, 20)["bye"] == 0 and h.inputs("A", None, None, 21)["bye"] == 1


def test_later_games_change_nothing():
    a, b = (season(lambda t, w, q: .2 if t == "A" and w <= 8 else x if w > 8 else 0) for x in (.4, -.4))
    (va, ha), (vb, hb) = model(a, weeks=8), model(b, weeks=8)
    assert ha.inputs("A", None) == hb.inputs("A", None) and games_played(va).equals(games_played(vb))


def test_the_saved_sizes_make_sense():
    p = json.loads(PATH.read_text())
    assert set(p["points"]) == set(NAMES) and 1 < p["home"] < 3
    assert all(p["points"][k] < 0 for k in ("backup", "line", "receivers", "defense")) and all(p["points"][k] > 0 for k in ("quarterback_play", "points", "form"))


@needs_store
def test_no_betting_line_is_read():
    store = Store()
    clean = Store({k: store.table(k) for k in ("plays", "snaps", "rosters", "injuries", "gameday", "schedule")}, root="/nowhere")
    games = store.table("schedule").join(store.table("results").select("game_id"), on="game_id", how="semi").sort("kickoff")
    g = games.row(-1, named=True)
    at = g["kickoff"] - timedelta(hours=1)
    out = []
    for s in (store, clean):
        view = s.view(at)
        h = Handicap(view, g["season"], Strength(scored(view.read("plays"))).rate(view.at, g["season"]))
        gone = h.missing(view, [g])
        out.append(h.margin(*((g[f"{w}_team"], None, gone[g["game_id"], g[f"{w}_team"]], g["week"]) for w in ("home", "away"))))
    assert out[0] == out[1] and abs(out[0]) < 25


def test_only_the_named_side_plays_its_backup():
    from types import SimpleNamespace

    from sim.whatif import Instead
    squad = pl.DataFrame({"gsis_id": ["q1", "q2", "r1"], "p_active": [1.0, .9, .8]})
    usage = SimpleNamespace(table={}, team=lambda game, team: (squad, 2))
    today = SimpleNamespace(usage=usage, games={t: {"game_id": "g"} for t in "AB"}, table={})
    swapped = Instead(today, 1, {("A-B", "A")})
    assert swapped.team("A-B", "A")[0]["p_active"].to_list() == [0, 1, .8] and swapped.team("A-B", "B")[0]["p_active"].to_list() == [1, .9, .8]
    assert Instead(today, 2, {("A-B", "A")}).team("A-B", "A")[0].equals(squad)          # no third one
