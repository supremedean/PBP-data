import gzip
import json
import traceback
import urllib.error
import urllib.parse

import pytest

from oddsdb import registry
from oddsdb.adapters.common import Error
from oddsdb.adapters.propline import PropLine, boards, parse, raw_name, source_key

from .test_the_odds_api import Answer, outcome

KEY = "pl-secret-key-9"
START = "2027-01-03T18:00:00Z"
ASKED = [m for g in registry.PROPLINE_GROUPS.values() for m in g["nfl"]]


def market(key, outcomes, line_type="main", **more):
    return {"key": key, "line_type": line_type, "period": None, "team": None, "last_update": "2027-01-01T00:00:00Z", "outcomes": outcomes, **more}


def event(*markets, book="draftkings"):
    return {"id": 7, "commence_time": START, "home_team": "Home Team", "away_team": "Away Team", "bookmakers": [{"key": book, "markets": list(markets)}]}


def read(*markets, asked=ASKED, book="draftkings", league="nfl"):
    problems = []
    look = parse(event(*markets, book=book), league, asked, ["draftkings"], 100, problems)
    return {(q.raw_market, q.side, q.line, q.player or q.team): q for q in look.quotes}, problems


def test_line_types_periods_and_team_totals():
    got, problems = read(
        market("totals", [outcome("Over", -110, 44.5), outcome("Under", -110, 44.5)]),
        market("totals", [outcome("Over", 150, 50.5)], "alternate"),
        market("totals", [outcome("Over", -105, 20.5)], team="Away Team"),
        market("totals", [outcome("Over", 120, 24.5)], "alternate", team="Home Team"),
        market("h2h", [outcome("Home Team", -120)], period="q1"),
        market("player_receptions", [outcome("Over", 200, 6.5, "A Man")], "alternate"),
        book="thescorebet")
    assert not problems and {q.book for q in got.values()} == {"thescore"}
    assert set(got) == {("totals", "over", 44.5, None), ("totals", "under", 44.5, None), ("alternate_totals", "over", 50.5, None),
                        ("team_totals", "over", 20.5, "away"), ("alternate_team_totals", "over", 24.5, "home"), ("h2h_q1", "home", None, None),
                        ("player_receptions_alternate", "over", 6.5, "A Man")}


def test_milestones_are_overs_only_when_the_count_is_exact():
    got, problems = read(
        market("player_pass_yds", [outcome("300+ Passing Yards", 250, description="A Man"), outcome("1,000+ Passing Yards", 900, description="B Man")], "milestone"),
        market("player_receptions", [outcome("5+", -120, 4.5, "A Man"), outcome("Over", -110, 6.5, "A Man")], "milestone"),
        market("player_2plus_td", [outcome("Yes", 400, description="A Man")], "milestone"),
        market("player_rush_yds", [outcome("Over 50 Rushing Yards", 100, description="A Man"), outcome("100+ Rushing Yards", 300, 101, "A Man")], "milestone"),
        market("player_sacks", [outcome("1+ Sacks", 130, description="A Man")], "milestone"))
    assert set(got) == {("player_pass_yds_milestone", "over", 299.5, "A Man"), ("player_pass_yds_milestone", "over", 999.5, "B Man"),
                        ("player_receptions_milestone", "over", 4.5, "A Man"), ("player_receptions_milestone", "over", 6.5, "A Man"),
                        ("player_2plus_td", "over", 1.5, "A Man")}
    assert len(problems) == 3 and all("can't read the count" in p for p in problems)


def test_unavailable_outcomes_and_unknown_shapes():
    seen = lambda name, at, **more: {**outcome(name, -110, 4.5, "A Man"), "last_seen_at": at, **more}
    got, problems = read(
        market("player_receptions", [seen("Over", "2026-12-31T23:59:00Z"), seen("Under", "2027-01-01T00:00:00Z")]),
        market("player_rush_yds", [seen("Over", "2027-01-01T00:00:00Z", suspended_at="2027-01-01T00:00:00Z")]),
        market("player_points", [outcome("Over", 1, 1.5, "A Man")], "surprise"),
        market("player_reception_yds", [outcome("Over", -110, 10.5, "A Man")], period="first_drive"))
    assert set(got) == {("player_receptions", "under", 4.5, "A Man")} and len(problems) == 2


def test_names_and_groups():
    assert raw_name("totals", "alternate", "h1", "Home Team") == "alternate_team_totals_h1" and raw_name("h2h", "main", "p4", None) is None
    assert {source_key(n) for n in ("alternate_team_totals_q4", "player_points_milestone_q1", "totals_h1")} == {"totals", "player_points"}
    for league, names in registry.SOURCES["propline"].items():
        grouped = [n for g in registry.PROPLINE_GROUPS.values() for n in g[league]]
        assert sorted(grouped) == sorted(names)
        assert {m[0] for m in names.values()} <= set(registry.MARKETS)
    assert "betmgm" in registry.SOURCE_BOOKS["propline"] and not {"caesars", "bet365", "circa"} & set(registry.SOURCE_BOOKS["propline"])


def test_one_gzip_request_with_the_key_in_a_header():
    asked = []

    def opener(request, timeout):
        asked.append(request)
        return Answer(gzip.compress(json.dumps([event(market("h2h", [outcome("Home Team", -150)]))]).encode()), {"X-Daily-Remaining": "998"})

    looks, meta = PropLine(KEY, opener, clock=lambda: 500).odds("nfl", ASKED, ["draftkings", "thescore"])
    assert (meta.cost, meta.left, looks[0].seen_at, looks[0].ref) == (1, 998, 500, "7") and meta.bytes < len(meta.raw)
    address = urllib.parse.unquote(asked[0].full_url)
    query = urllib.parse.parse_qs(address.split("?")[1])
    assert address.startswith("https://api.prop-line.com/v1/sports/football_nfl/odds?") and KEY not in address
    assert query["bookmakers"] == ["draftkings,thescorebet"] and query["period"] == ["all"]
    keys = query["markets"][0].split(",")
    assert len(keys) == len(set(keys)) and {"h2h", "spreads", "totals", "player_2plus_td", "player_pass_yds"} <= set(keys)
    assert not any("alternate" in k or "milestone" in k or "team_totals" in k for k in keys)
    assert asked[0].unredirected_hdrs == {"X-api-key": KEY} and asked[0].get_header("Accept-encoding") == "gzip"
    PropLine(KEY, opener).odds("nba", registry.PROPLINE_GROUPS["lines"]["nba"], ["draftkings"])
    assert "period" not in asked[-1].full_url and "line_type" not in asked[-1].full_url      # the collector keeps alternates
    PropLine(KEY, opener).odds("nba", ["h2h"], ["draftkings"], main=True)
    assert asked[-1].full_url.endswith("line_type=main")


@pytest.mark.parametrize("code,body", [(429, "daily_bandwidth_exceeded"), (429, "burst_limit_exceeded"), (503, ""), (401, "")])
def test_errors_carry_the_wait_and_never_the_key(code, body):
    def opener(request, timeout):
        headers = {"Retry-After": "7", "X-Daily-Remaining": "3"}
        raise urllib.error.HTTPError(request.full_url, code, KEY, headers, Answer(gzip.compress(f'{{"error":"{body}","key":"{KEY}"}}'.encode())))

    with pytest.raises(Error) as caught:
        PropLine(KEY, opener).odds("nfl", ["h2h"], ["draftkings"])
    e = caught.value
    assert (e.code, e.after, e.meta.left, e.meta.cost, e.retry) == (code, 7, 3, 1, code != 401)
    assert body in str(e) and KEY not in "".join(traceback.format_exception(e)) and KEY.encode() not in e.meta.raw


def test_bad_answers():
    for body in (b"<html>", b'{"detail": "x"}', b""):
        with pytest.raises(Error):
            PropLine(KEY, lambda *a, **k: Answer(body)).odds("nfl", ["h2h"], ["draftkings"])

    def opener(*a, **k):
        raise ValueError(f"Invalid header value {KEY!r}")

    with pytest.raises(Error) as caught:
        PropLine(KEY, opener).odds("nfl", ["h2h"], ["draftkings"])
    assert KEY not in "".join(traceback.format_exception(caught.value))


def test_the_shapes_real_books_use():
    """Shapes from the first real answer (2026-12-26), with made-up names and prices."""
    side = lambda name, price, where, point=None: {**outcome(name, price, point), "side": where}
    got, problems = read(
        market("spreads", [side("HOM Team", 150, "home", -9.5), side("AWY Team", -180, "away", 9.5)], "alternate"),
        market("player_anytime_td", [outcome("A Man", 300, description="A Man"), outcome("B Man", 400, description="")]),
        market("player_anytime_td", [outcome("Over", 350, 0.5, "C Man"), outcome("Under", -500, 0.5, "C Man")]),
        market("player_1st_td", [outcome("No", -9000, description="A Man")]),
        market("player_2plus_td", [outcome("A Man", 900, description="A Man"), outcome("No", -400, description="B Man")], "milestone"),
        market("player_last_td", [outcome("Yes", 800, description="Yes")], description="D Man - Last Player To Score"),
        market("player_receptions", [outcome("To Make 5+ Catches", 120, description="A Man (HOM)"), outcome("5+ and 60+", 120, description="A Man")], "milestone"))
    assert {k: q.price for k, q in got.items()} == {
        ("alternate_spreads", "home", -9.5, None): 150, ("alternate_spreads", "away", 9.5, None): -180,
        ("player_anytime_td", "yes", None, "A Man"): 300, ("player_anytime_td", "yes", None, "B Man"): 400,
        ("player_anytime_td", "yes", None, "C Man"): 350, ("player_anytime_td", "no", None, "C Man"): -500,
        ("player_1st_td", "no", None, "A Man"): -9000, ("player_2plus_td", "over", 1.5, "A Man"): 900, ("player_2plus_td", "under", 1.5, "B Man"): -400,
        ("player_last_td", "yes", None, "D Man"): 800, ("player_receptions_milestone", "over", 4.5, "A Man"): 120}
    assert len(problems) == 1


def test_a_rung_offered_twice_keeps_the_better_price():
    problems = []
    rung = lambda price: market("player_receptions", [outcome("5+ Receptions", price, description="A Man")], "milestone")
    look = parse(event(rung(-110), rung(105), rung(-105)), "nfl", ASKED, ["draftkings"], 100, problems)
    assert [q.price for q in look.quotes] == [105] and not problems


def asked(league):
    return [m for g in registry.PROPLINE_GROUPS.values() for m in g[league]]


def test_hockey_shapes():
    """Shapes from the real answer of 2026-12-29, with made-up names and prices."""
    got, problems = read(
        market("h2h", [{**outcome("HOM Team", -120), "side": "home"}], period="p1"),
        market("totals", [outcome("Over", -105, 0.5)], "alternate", period="p3", team="Away Team"),
        market("player_goals", [outcome("A Man (HO)", 150, description="A Man (HO)"), outcome("Yes", 160, description="B Man"), outcome("Over", 170, 0.5, "C Man")]),
        market("player_goals", [outcome("D Man", 700, description="D Man")], period="p1"),
        market("player_goals", [outcome("2+ Goals", 900, description="A Man")], "milestone"),
        market("player_goals_2plus", [outcome("A Man", 950, description="A Man"), outcome("Yes", 960, description="B Man")], "milestone"),
        market("player_points_1plus", [outcome("Yes", -140, description="A Man")], "milestone"),
        market("player_points", [outcome("To Score 1+ Points", -145, description="A Man (HO)")], "milestone"),
        market("player_first_goal", [outcome("A Man", 1200, description="A Man")]),
        market("player_assists", [outcome("Yes", 130, description="A Man"), outcome("Over", 135, 0.5, "B Man")]),
        market("goalie_saves", [outcome("Over", -110, 24.5, "G Man (HO)")]),
        market("goalie_saves", [outcome("20+ Saves", -400, description="G Man")], "milestone"),
        market("total_shots_on_goal", [outcome("Over", -115, 52.5, "Over"), outcome("Under", -105, 52.5, "")]),
        asked=asked("nhl"), league="nhl")
    assert not problems and {k: q.price for k, q in got.items()} == {
        ("h2h_p1", "home", None, None): -120, ("alternate_team_totals_p3", "over", 0.5, "away"): -105,
        ("player_goals", "yes", None, "A Man"): 150, ("player_goals", "yes", None, "B Man"): 160, ("player_goals", "yes", None, "C Man"): 170,
        ("player_goals_p1", "yes", None, "D Man"): 700, ("player_goals_milestone", "over", 1.5, "A Man"): 900,
        ("player_goals_2plus", "over", 1.5, "A Man"): 950, ("player_goals_2plus", "over", 1.5, "B Man"): 960,
        ("player_points_1plus", "over", 0.5, "A Man"): -140, ("player_points_milestone", "over", 0.5, "A Man"): -145,
        ("player_first_goal", "yes", None, "A Man"): 1200, ("player_assists", "over", 0.5, "A Man"): 130, ("player_assists", "over", 0.5, "B Man"): 135,
        ("goalie_saves", "over", 24.5, "G Man"): -110, ("goalie_saves_milestone", "over", 19.5, "G Man"): -400,
        ("total_shots_on_goal", "over", 52.5, None): -115, ("total_shots_on_goal", "under", 52.5, None): -105}
    assert registry.lookup("propline", "nhl", "player_goals_2plus") == ("GOAL", "game", True) and registry.subject_kind("TOTAL_SOG") == "game"
    assert registry.lookup("propline", "nhl", "player_points_3plus_p2") == ("PTS", "2P", True) and registry.lookup("propline", "nhl", "h2h_q1") is None


def test_college_basketball_names_given_backwards():
    got, problems = read(
        market("player_points", [outcome("Over", -110, 12.5, "Grace, King"), outcome("Over", -120, 9.5, "Ty Man, Jr.")]),
        market("player_points", [outcome("10+ Points", -200, description="Van Man, Thomas")], "milestone"),
        asked=asked("ncaab"), league="ncaab")
    assert not problems and {k[3] for k in got} == {"King Grace", "Ty Man, Jr.", "Thomas Van Man"}
    assert registry.lookup("propline", "ncaab", "player_first_basket") is None and registry.lookup("propline", "ncaab", "spreads_h2") == ("SPREAD", "2H", False)
    old, _ = read(market("player_assists", [outcome("Yes", 130, description="A Man")]), asked=asked("nba"), league="nba")
    assert set(old) == {("player_assists", "yes", None, "A Man")}                        # only hockey's Yes is known to mean one or more


def test_pickem_lines_stay_apart_from_the_books():
    pp = lambda name, line, kind="standard", who="A Man", **more: {**outcome(name, 100, line, who), "dfs_odds_type": kind, **more}
    game = event(market("player_points", [outcome("Over", -110, 20.5, "A Man"), outcome("Under", -110, 20.5, "A Man")]))
    game["bookmakers"].append({"key": "prizepicks", "markets": [
        market("player_points", [pp("Over", 21), pp("Under", 21), pp("Over", 9.5, who="B Man (HOM)"), pp("Over", 7.5, who="C Man", suspended_at="2027-01-01T00:00:00Z")]),
        market("player_points", [pp("Over", 25.5, "demon"), pp("Over", 15.5, "goblin")], "alternate"), market("player_points", [pp("Over", 5.5)], period="q1"),
        market("player_rebounds", [pp("Over", 3.5, "promo")]), market("spreads", [pp("Home Team", 3.5)]), market("player_dunks", [pp("Over", 1.5)])]})
    asked = []

    def opener(request, timeout):
        asked.append(urllib.parse.unquote(request.full_url))
        return Answer(json.dumps([game, {"id": 8, "bookmakers": [{"key": "prizepicks", "markets": None}]}, {"id": 9, "commence_time": START, "home_team": "X", "away_team": "Y", "bookmakers": [{"key": "prizepicks", "markets": [3]}]}]).encode())

    looks, meta = PropLine(KEY, opener).odds("nba", ["player_points", "player_points_alternate"], ["draftkings"], aside=["prizepicks"])
    assert [(b.app, b.ref, b.lines) for b in meta.aside] == [("prizepicks", "7", {("PTS", "A Man"): 21, ("PTS", "B Man"): 9.5})]
    assert {q.book for x in looks for q in x.quotes} == {"draftkings"} and looks[0].books == ["draftkings"] and "bookmakers=draftkings,prizepicks" in asked[0]
    assert "nba prizepicks: AttributeError" in meta.problems and not any("prizepicks" in p for p in meta.problems if "AttributeError" not in p)
    PropLine(KEY, lambda request, timeout: asked.append(request.full_url) or Answer(b"[]")).odds("nba", ["player_points"], ["draftkings"])
    assert "prizepicks" not in asked[1] and boards({"bookmakers": None}, "nba", ["prizepicks"]) == []


def test_a_pick_apps_easier_and_harder_lines_are_left_out():
    got, problems = read(market("player_pass_yds", [outcome("Over", 100, 220.5, "A Man"), {**outcome("Over", 100, 180.5, "A Man"), "dfs_odds_type": "goblin"},
                                                    {**outcome("Over", 100, 260.5, "A Man"), "dfs_odds_type": "demon"}]), book="underdog")
    assert not problems and [line for _, _, line, _ in got] == [220.5]


def test_bet_links_stay_on_the_books_own_sites():
    pick = {**outcome("Over", -110, 220.5, "A Man"), "book_outcome_id": "734.1:50291", "book_market_id": "42.448600011"}
    look = parse({**event(), "bookmakers": [{"key": "fanduel", "link": "https://sportsbook.fanduel.com/nfl/x-1", "markets": [market("player_pass_yds", [pick])]},
                                            {"key": "draftkings", "link": "https://sportsbook.draftkings.com/event/9", "markets": [market("player_pass_yds", [{**pick, "book_outcome_id": "0QA#1"}])]},
                                            {"key": "betmgm", "link": "https://betmgm.com.evil.test/x", "markets": []},
                                            {"key": "bovada", "link": "javascript:alert(1)", "markets": []}]}, "nfl", ASKED, ["fanduel"], 100, [])
    assert look.links == {"fanduel": "https://sportsbook.fanduel.com/nfl/x-1", "draftkings": "https://sportsbook.draftkings.com/event/9"}
    assert [q.slip for q in look.quotes] == ["https://sportsbook.fanduel.com/addToBetslip?marketId=42.448600011&selectionId=50291",
                                             "https://sportsbook.draftkings.com/event/9?outcomes=0QA%231"]
