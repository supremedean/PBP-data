"""Reports on finished games: reading box scores, counting, notes, and when a report is due."""
import json
from datetime import timedelta

import pytest

from picks.save import COLUMNS
from reports import build
from sim.timeutil import iso, utc

KICKOFF = utc("2026-12-27T18:00Z")
AS_OF = iso(KICKOFF - timedelta(minutes=30))


def dist(low, high, mean=None):
    """Every value from low to high equally often."""
    n = high - low + 1
    at = lambda p: low + round(p * (n - 1))
    return {"mean": mean if mean is not None else (low + high) / 2, "q": [at(p) for p in (.1, .25, .5, .75, .9)], "from": low, "n": [10] * n}


def player(who, name, team, **stats):
    return {"id": who, "name": name, "team": team, "stats": stats}


@pytest.fixture
def main():
    team = {k: dist(0, 100) for k in build.TEAM["nfl"]}
    return {"meta": {"as_of": AS_OF, "sims": 10000, "home": {"abbr": "CHI", "name": "Chicago Bears", "color": "#000"}, "away": {"abbr": "GB", "name": "Green Bay Packers", "color": "#111"},
                     "inactives": {"home": ["Wrong Listing Jr.", "Truly Out"], "away": []}},
            "win": {"home": .6, "away": .39, "tie": .01, "overtime": .06}, "margin": dist(-20, 26), "total": dist(20, 70), "score": {"home": dist(10, 40), "away": dist(8, 36)}, "team": {"home": team, "away": team},
            "players": [player("q", "A. Passer", "home", PASSY=dist(150, 330), ATT=dist(20, 44)), player("w", "José Wideout II", "away", RECY=dist(0, 80), TGT=dist(0, 10)),
                        player("z", "Quiet End", "away", RECY=dist(0, 50), TGT=dist(0, 8)), player("n", "Never Dressed", "away", RECY=dist(0, 40), TGT=dist(0, 6))]}


def pick(**x):
    base = dict.fromkeys(COLUMNS) | {"win": .55, "lose": .45, "sim": .55, "mean": 30, "p_play": 1}
    return [(base | x)[k] for k in COLUMNS]


def prop(who, stat, side, line, **x):
    return pick(id=f"prop|{who}|{stat}", kind="prop", player=who, name=who, stat=stat, side=side, line=line, **x)


@pytest.fixture
def saved():
    return {"league": "nfl", "game": "g", "how": "live", "as_of": AS_OF, "kickoff": iso(KICKOFF), "columns": COLUMNS,
            "rows": [prop("q", "PASSY", "over", 239.5, rank=1), prop("w", "RECY", "under", 40.5), prop("z", "RECY", "over", 25.5), prop("n", "RECY", "over", 15.5),
                     pick(id="spread", kind="spread", side="away", line=3.5, price=-110), pick(id="total", kind="total", side="under", line=45.5), pick(id="winner", kind="winner", side="home"),
                     pick(id="first_td|w", kind="first_td", player="w", name="José Wideout II", side="yes", sim=.08)]}


def summary(home=21, away=19, first="Jose Wideout 40 Yd pass from B. Thrower (Kick)", completed=True):
    group = lambda name, keys, *rows: {"name": name, "keys": keys, "athletes": [{"athlete": {"id": i, "displayName": n}, "stats": s} for i, n, s in rows]}
    passing, receiving = ["completions/passingAttempts", "passingYards", "passingTouchdowns", "interceptions"], ["receptions", "receivingYards", "receivingTouchdowns", "longReception", "receivingTargets"]
    side = lambda i, w, score: {"team": {"id": i}, "homeAway": w, "score": str(score), "linescores": [{"displayValue": "7"}] * 4}
    return {"header": {"competitions": [{"status": {"type": {"completed": completed}}, "competitors": [side("1", "home", home), side("2", "away", away)]}]},
            "boxscore": {"players": [{"team": {"id": "1"}, "statistics": [group("passing", passing, ("11", "A. Passer", ["17/28", "120", "1", "0"])), group("defensive", ["totalTackles"], ("12", "Wrong Listing", ["3"]))]},
                                     {"team": {"id": "2"}, "statistics": [group("receiving", receiving, ("21", "Jose Wideout", ["6", "105", "1", "40", "9"]))]}],
                         "teams": [{"team": {"id": "1"}, "statistics": [{"name": "totalOffensivePlays", "displayValue": "60"}, {"name": "sacksYardsLost", "displayValue": "2-11"}]}]},
            "scoringPlays": [{"scoringType": {"name": "field-goal"}, "text": "X 30 Yd Field Goal"}] + ([{"scoringType": {"name": "touchdown"}, "text": first}] if first else [])}


@pytest.fixture
def happened(main):
    return build.nfl_happened(summary(), main, {"11": "q", "23": "z"}, {"11", "21", "23"})


def make(main, saved, happened, graded=()):
    return build.report({"game": "g", "espn": "1"}, main, saved, happened, KICKOFF + timedelta(hours=4), graded)


def test_the_box_score_is_read_by_id_or_by_name(happened):
    t = happened["truth"]
    assert t.stats["q", "PASSY"] == 120 and t.stats["q", "ATT"] == 28
    assert t.stats["w", "RECY"] == 105 and t.stats["w", "TD"] == 1   # no id, and written without the accent and the II
    assert t.first == "w"
    assert happened["team"]["home"]["SACK"] == 2 and happened["team"]["home"]["PASSY"] == 120


def test_playing_without_a_stat_is_zero_and_not_playing_is_no_result(main, saved, happened):
    r = make(main, saved, happened)
    assert {x["id"]: x["actual"] for x in r["players"]} == {"q": 120, "w": 105, "z": 0}
    assert any(t == "Didn't play" and x.startswith("n had") for t, x in r["notes"])
    assert ["z", "Quiet End", {}] in r["box"]["away"]


def test_counts_and_results(main, saved, happened):
    r = make(main, saved, happened)
    p = r["props"]
    assert (p["n"], p["in"], p["decided"], p["right"], p["right_expected"]) == (3, 0, 3, 0, pytest.approx(1.65, abs=.06))
    assert (p["closer"], p["line_closer"]) == (1, 2)   # only the quiet end's 25 beat the line of 25.5
    assert all(b["book"] is None for b in r["bets"])
    assert {b["kind"]: b["result"] for b in r["bets"]} == {"spread": "won", "total": "won", "winner": "won"}
    assert r["favorite"] == {"side": "home", "chance": .6, "won": True}
    assert [x["id"] for x in r["leans"]] == ["q"] and r["best"] == []
    assert {x["id"] for x in r["worst"]} == {"q", "w"}   # the quiet end was never projected for enough to be a big miss


def test_the_biggest_leans_are_chosen_before_the_game(main, saved, happened):
    rows = saved["rows"]
    rows[0], rows[1] = prop("q", "PASSY", "over", 239.5, rank=2, mean=250), prop("w", "RECY", "under", 40.5, rank=3, mean=33)
    rows[3] = prop("n", "RECY", "over", 15.5, rank=1, mean=20)
    got = lambda: [(x["id"], x["result"], x["actual"]) for x in make(main, saved, happened)["leans"]]
    assert got() == [("n", "void", None), ("q", "lost", 120), ("w", "lost", 105)]   # the saved order, and who didn't play keeps his place
    saved["how"] = "rebuilt"
    for i, (who, sim, plays) in enumerate([("q", .55, 1), ("w", .70, 1), ("z", .60, 1), ("n", .9, .3)]):
        rows[i] = prop(who, "PASSY" if who == "q" else "RECY", "over", 30.5, sim=sim, p_play=plays, mean=30)
    assert [x[0] for x in got()] == ["w", "z", "q"]   # the saved list's own rule: furthest from the book, and only likely players


def test_a_game_line_shows_the_books_chance_only_with_both_prices(main, saved, happened):
    rows = saved["rows"]
    rows[4] = pick(id="spread", kind="spread", side="away", line=3.5, price=-102, other=-117, book=.4836)
    rows[5] = pick(id="total", kind="total", side="under", line=45.5, price=-110, book=.5)   # the cut would be a guess
    assert {b["kind"]: b["book"] for b in make(main, saved, happened)["bets"]} == {"spread": .4836, "total": None, "winner": None}


def test_the_books_lines_are_the_saved_ones_or_the_closing_ones(main, saved, happened):
    last = {"spread": -3.5, "total": 47.5, "home_spread": -103, "away_spread": -116, "home": -183, "away": 153, "over": -110, "under": -109}
    entry = {"provider": {"id": "100"}, "spread": -3.5, "overUnder": 47.5, "overOdds": -110.0, "underOdds": -109.0, "homeTeamOdds": {"moneyLine": -183, "spreadOdds": -103.0}, "awayTeamOdds": {"moneyLine": 153, "spreadOdds": -116.0}}
    assert build.closing({"pickcenter": [entry]}) == last and build.closing({}) is None
    got = lambda: make(main, saved, happened)["lines"]
    assert (got()["spread"], got()["total"], got()["chance"], got()["source"]) == (-3.5, 45.5, None, "saved")   # no closing lines either
    happened["closing"] = last
    assert got() == last | {"chance": .6206, "source": "closing"}
    saved["rows"][4] = pick(id="spread", kind="spread", side="away", line=3, price=-105, other=-115)
    saved["rows"][6] = pick(id="winner", kind="winner", side="away", price=130, other=-150)
    assert got() == {"spread": -3, "total": 45.5, "home_spread": -115, "away_spread": -105, "home": -150, "away": 130, "over": None, "under": None, "chance": .5798, "source": "saved"}


def test_the_sportsbooks_lean_needs_both_prices(main, saved, happened):
    saved["rows"][0] = prop("q", "PASSY", "over", 239.5, price=120, other=-150, book=.43)    # it liked the under, and 120 yards is under
    saved["rows"][1] = prop("w", "RECY", "under", 40.5, price=-110, other=-110, book=.5)
    saved["rows"][2] = prop("z", "RECY", "over", 25.5, price=-130, book=.53)                 # only one side priced
    r = make(main, saved, happened)
    assert {x["id"]: x["book"] for x in r["players"]} == {"q": {"side": "under", "chance": .57, "result": "won"}, "w": {"side": "even", "chance": .5, "result": None}, "z": None}
    assert r["props"]["book_lean"] == {"n": 1, "right": 1, "ours": 0}


def test_our_lean_is_the_likelier_side_even_when_the_pick_is_the_other_one(main, saved, happened):
    saved["rows"][0] = prop("q", "PASSY", "over", 239.5, price=180, other=-220, book=.34, sim=.42, win=.38, lose=.62)
    r = make(main, saved, happened)
    x = next(x for x in r["players"] if x["id"] == "q")
    assert (x["side"], x["result"]) == ("over", "lost") and x["lean"] == {"side": "under", "chance": .58, "result": "won"} and x["book"]["result"] == "won"
    assert r["props"]["right"] == 1 and r["props"]["book_lean"] == {"n": 1, "right": 1, "ours": 1}


def test_an_older_kind_of_report_is_written_again(site, happened):
    sites, home = site
    at = KICKOFF + timedelta(hours=4)
    build.write(build.make(at, sites, home, {"nfl": lambda *a: happened})[0], sites)
    f = sites["nfl"] / "reports" / "index.json"
    assert not build.due("nfl", at, sites, home)
    f.write_text(f.read_text().replace(f'"format":{build.FORMAT}', '"format":1'))
    assert build.due("nfl", at, sites, home)


def test_notes_say_what_the_files_show(main, saved, happened):
    said = dict(make(main, saved, happened)["notes"])
    assert "We gave the Chicago Bears a 60% chance to win. They won by 2. A win by 2 or more came up in" in said["The winner"]
    assert "Most of the miss came from yards per throw (4.3 against our 7.5)." in said["The biggest player misses"]
    assert "Wrong Listing Jr. (CHI) played after being listed as out. Our run left that player out." in said["Wrong absences"] and "Truly Out" not in said["Wrong absences"]
    assert "an 8% chance. That was number 1 of the 1 players on our list." in said["First touchdown"]
    assert "Overtime" not in said


def test_team_numbers_read_as_plain_english(main, saved, happened):
    assert [build.did(build.TEAM["nfl"][k], n) for k, n in (("RUSH", 1), ("RUSH", 2), ("ATT", 0), ("SACK", 1))] == ["had 1 carry", "had 2 carries", "threw 0 passes", "took 1 sack"]
    assert make(main, saved, happened)["headline"] == "We picked the Chicago Bears to win and they won."


def test_first_scorers_we_did_not_list_and_none_at_all(main, saved):
    said = lambda first: dict(make(main, saved, build.nfl_happened(summary(first=first), main, {}, None))["notes"]).get("First touchdown")
    assert said("Big Defender 30 Yd Interception Return (Kick)") == "Big Defender scored it. That player wasn't on our list."
    assert said(None) == "Nobody scored a touchdown."
    assert said("Something unreadable") is None


def test_official_stats_replace_the_box_score(main, saved, happened):
    row = lambda who, actual, result: {"id": f"prop|{who}|RECY", "kind": "prop", "actual": actual, "result": result}
    r = make(main, saved, happened, [row("w", "101", "lost"), row("z", "", "void")])
    assert r["source"] == "official" and {x["id"]: x["actual"] for x in r["players"]} == {"q": 120, "w": 101}
    assert next(x for x in r["box"]["away"] if x[0] == "w")[2]["RECY"] == 101


def test_a_projection_from_another_run_or_after_kickoff_is_refused(main, saved, happened):
    main["meta"]["as_of"] = iso(KICKOFF - timedelta(hours=5))
    with pytest.raises(ValueError):
        make(main, saved, happened)
    main["meta"]["as_of"] = saved["as_of"] = iso(KICKOFF + timedelta(minutes=1))
    with pytest.raises(ValueError):
        make(main, saved, happened)


@pytest.fixture
def site(tmp_path, main, saved):
    data, home = tmp_path / "sim", tmp_path / "picks"
    (data / "wk").mkdir(parents=True), (home / "nfl" / "2026-wk17").mkdir(parents=True)
    (data / "index.json").write_text(json.dumps({"games": [{"game": "g", "espn": "1", "kickoff": iso(KICKOFF), "file": "wk/g.json"}]}))
    (data / "wk" / "g.json").write_text(json.dumps(main))
    (home / "nfl" / "2026-wk17" / "g.json").write_text(json.dumps(saved))
    return {"nfl": data}, home


def test_a_report_is_due_once_the_game_can_be_over_and_again_with_official_stats(site, happened):
    sites, home = site
    due = lambda h: build.due("nfl", KICKOFF + timedelta(hours=h), sites, home)
    assert not due(2) and due(3)
    reports, failed = build.make(KICKOFF + timedelta(hours=3), sites, home, {"nfl": lambda *a: None})   # still being played
    assert not reports and not failed
    reports, failed = build.make(KICKOFF + timedelta(hours=4), sites, home, {"nfl": lambda *a: happened})
    assert not failed
    before = (home / "nfl" / "2026-wk17" / "g.json").read_bytes()
    build.write(reports, sites)
    assert not due(5)
    index = json.loads((sites["nfl"] / "reports" / "index.json").read_text())
    assert index["games"][0]["final"] == {"home": 21, "away": 19, "overtime": False} and (sites["nfl"] / index["games"][0]["file"]).exists()
    (home / "nfl" / "results").mkdir()
    (home / "nfl" / "results" / "2026-wk17.csv").write_text("game,id,kind,actual,result\ng,prop|w|RECY,prop,105,lost\n")
    assert due(20)
    build.write(build.make(KICKOFF + timedelta(hours=20), sites, home, {"nfl": lambda *a: happened})[0], sites)
    assert not due(21) and (home / "nfl" / "2026-wk17" / "g.json").read_bytes() == before


def test_one_unreadable_game_is_named_and_does_not_stop_the_rest(site):
    sites, home = site
    def broken(*a):
        raise KeyError("boxscore")
    assert build.make(KICKOFF + timedelta(hours=4), sites, home, {"nfl": broken}) == ({}, ["g"])
