import io
import json
import logging
import traceback
import urllib.error

import pytest

from oddsdb.adapters.the_odds_api import Error, TheOddsAPI, parse, parse_history

KEY = "secret-key-123"
START = "2027-01-03T18:00:00Z"


class Answer(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body if isinstance(body, bytes) else json.dumps(body).encode())
        self.headers = headers or {}


def outcome(name, price, point=None, description=None):
    return {k: v for k, v in {"name": name, "price": price, "point": point, "description": description}.items() if v is not None}


def event(*markets, book="williamhill_us"):
    return {"id": "e1", "commence_time": START, "home_team": "Home Team", "away_team": "Away Team",
            "bookmakers": [{"key": book, "markets": [{"key": k, "last_update": "2027-01-01T00:00:00Z", "outcomes": o} for k, o in markets]}]}


def test_parse_sides_books_and_problems():
    problems = []
    look = parse(event(("h2h", [outcome("Home Team", -150), outcome("Away Team", 130.0), outcome("Draw", 900), outcome("Nobody", 100)]),
                       ("spreads", [outcome("Home Team", -110, -3.5), outcome("Away Team", -110, 3.5), outcome("Home Team", -110)]),
                       ("totals", [outcome("Over", -105.5, 44.5), outcome("Under", -115, 44.5)]),
                       ("team_totals", [outcome("Over", -105, 20.5, "Away Team")]),
                       ("player_anytime_td", [outcome("Yes", 120, description="A Man")]),
                       ("alternate_totals", [outcome("Over", 200, 50.5), outcome("Over", 300, 55.5)]),
                       ("player_receptions_alternate", [outcome("Over", 200, description="A Man")]),
                       ("player_new_thing", [outcome("Maybe", 120, description="A Man")])), "nfl", ["h2h"], ["caesars"], 100, problems)
    got = {(q.raw_market, q.side, q.line): q for q in look.quotes}
    assert {q.book for q in look.quotes} == {"caesars"}
    assert got["h2h", "away", None].price == 130 and type(got["h2h", "away", None].price) is int
    assert got["h2h", "draw", None] and got["spreads", "away", 3.5] and got["alternate_totals", "over", 55.5]
    assert got["totals", "over", 44.5].price == -105.5                 # passed through for db.record to flag
    assert got["team_totals", "over", 20.5].team == "away"
    assert got["player_anytime_td", "yes", None].player == "A Man"
    assert got["player_new_thing", "maybe", None]                      # unknown markets are kept
    assert len(problems) == 3 and "Nobody" in problems[0] and "spreads" in problems[1] and "alternate without" in problems[2]
    assert look.quotes[0].updated_at == 1798761600 and not look.live


def test_requests_and_meta():
    asked = []

    def opener(address, timeout):
        asked.append(address)
        if "/events/e1/odds" in address:
            return Answer(event(("player_receptions", [outcome("Over", -110, 4.5, "A Man")]), book="draftkings"), {"x-requests-remaining": "97", "x-requests-last": "1"})
        if address.split("?")[0].endswith("/odds"):
            return Answer([event(("h2h", [outcome("Home Team", -150)]))], {"x-requests-remaining": "98", "x-requests-last": "3"})
        return Answer([event()], {"x-requests-remaining": "101"})

    api = TheOddsAPI(KEY, opener, clock=lambda: 500)
    events, meta = api.events("nfl")
    assert events[0]["ref"] == "e1" and meta.left == 101
    looks, meta = api.lines("nfl", ["caesars", "draftkings"])
    assert (meta.cost, meta.left, len(looks), looks[0].seen_at) == (3, 98, 1, 500)
    assert "bookmakers=williamhill_us,draftkings" in asked[-1] and "americanfootball_nfl/odds?" in asked[-1] and "oddsFormat=american" in asked[-1]
    look, meta = api.props("nfl", "e1", ["player_receptions"], ["draftkings"])
    assert look.quotes[0].player == "A Man" and look.asked == ["player_receptions"] and meta.bytes > 0
    empty = TheOddsAPI(KEY, lambda *a, **k: Answer(b"", {"x-requests-last": "0"}))
    assert empty.props("nba", "e1", ["player_points"], ["draftkings"])[0] is None


@pytest.mark.parametrize("code,retry", [(429, True), (500, True), (503, True), (401, False), (403, False), (404, False), (422, False)])
def test_errors_never_show_the_key(code, retry, caplog):
    def opener(address, timeout):
        raise urllib.error.HTTPError(address, code, "no " + address, {"x-requests-remaining": "7"}, None)

    with pytest.raises(Error) as caught:
        TheOddsAPI(KEY, opener).events("nfl")
    e = caught.value
    logging.getLogger().error("failed", exc_info=e)
    text = str(e) + repr(e) + "".join(traceback.format_exception(e)) + caplog.text
    assert (e.code, e.retry, e.meta.left) == (code, retry, 7)
    assert KEY not in text and e.__context__ is None


def test_network_errors_are_retryable_and_quiet():
    for fault in (TimeoutError, urllib.error.URLError, ValueError):
        def opener(address, timeout):
            raise fault(address)
        with pytest.raises(Error) as caught:
            TheOddsAPI(KEY, opener).lines("nfl", ["draftkings"])
        assert caught.value.retry and caught.value.code is None
        assert KEY not in "".join(traceback.format_exception(caught.value))
    with pytest.raises(Error):
        TheOddsAPI(KEY, lambda *a, **k: Answer(b"<html>")).events("nfl")


def test_history():
    payload = {"timestamp": "2026-12-01T12:00:00Z", "data": event(("h2h", [outcome("Home Team", -150)]))}
    look, problems = parse_history(payload, "nfl", ["h2h"], ["caesars"])
    assert (look.source, look.seen_at, problems) == ("the-odds-api", 1796126400, [])
    assert parse_history({"data": {}}, "nfl", [], [])[0] is None
