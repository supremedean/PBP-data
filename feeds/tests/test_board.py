"""The `prices` branch file as oddsdb/publish.py writes it, read back as quote/1. A made-up read: no request, no real price."""
from feeds import contract, saved
from oddsdb import publish
from oddsdb.quote import Look, Quote
from sim.timeutil import utc

NOW = utc("2026-12-26T21:00:00Z").timestamp()
ROW = {"kickoff": "2026-12-27T18:00:00Z"}
PLAYERS = [{"id": "00-1", "name": "Made Up", "team": "away", "stats": {"PASSY": {}}}]
GAMES = {"1": ("nfl", {"home": {"abbr": "LV"}, "away": {"abbr": "TEN"}})}


def page():
    q = lambda market, side, price, line=None, player="Made Up": Quote("fanduel", market, side, price, line, player=player)
    g = lambda market, side, price, line=None: q(market, side, price, line, player=None)
    quotes = [g("spreads", "home", -115, -3.5), g("spreads", "away", -105, 3.5), g("totals", "over", -108, 44.5), g("totals", "under", -112, 44.5),
              g("h2h", "home", -180), g("h2h", "away", 155), q("player_pass_yds", "over", -115, 220.5), q("player_pass_yds", "under", -105, 220.5),
              q("player_1st_td", "yes", 900)]
    look = Look("propline", "nfl", "r", "Las Vegas Raiders", "Tennessee Titans", int(NOW + 3600), int(NOW), [], [], quotes)
    return publish.game_file(look, ROW, {"players": PLAYERS})


def test_the_published_file_reads_back_as_records():
    found = page()
    assert found["v"] == 1 and set(found) == {"v", "at", "kickoff", "books", "game", "players"}
    records = {r["market"]: r for r in saved.books("1", "nfl", found, GAMES, PLAYERS)}
    assert set(records) == {"SPREAD", "TOTAL", "ML", "PASSY", "FIRST_TD"}
    assert all(contract.problems(r) == [] and r["source"] == "propline" and r["book"] == "fanduel" and r["retrieved_utc"] == "2026-12-26T21:00:00Z" for r in records.values())
    sides = lambda market: [(o["side"], o["line"], o["price"]) for o in records[market]["outcomes"]]
    assert sides("SPREAD") == [("home", -3.5, -115), ("away", 3.5, -105)]
    assert sides("TOTAL") == [("over", 44.5, -108), ("under", 44.5, -112)]
    assert sides("ML") == [("home", None, -180), ("away", None, 155)]
    assert sides("PASSY") == [("over", 220.5, -115), ("under", 220.5, -105)]
    assert sides("FIRST_TD") == [("yes", None, 900), ("no", None, None)]
    assert contract.fair(records["SPREAD"]) and contract.fair(records["PASSY"]) and contract.fair(records["FIRST_TD"]) is None
    who = records["PASSY"]["subject"]
    assert who["ids"] == {"gsis": "00-1"} and who["id"] is None and who["team"] == "TEN" and who["name"] == "Made Up"
    assert records["FIRST_TD"]["flags"] == ["one_sided"]


def test_freshness_comes_from_the_read_time():
    record = saved.books("1", "nfl", page(), GAMES, PLAYERS)[0]
    assert contract.usable(record, "2026-12-26T22:00:00Z")
    assert not contract.usable(record, "2026-12-27T12:00:00Z")


def test_nba_ids_are_espn_ids():
    r, = saved.books("2", "nba", {"v": 1, "at": "2026-12-26T21:00:00Z", "kickoff": ROW["kickoff"], "players": {"42": {"PTS": [["draftkings", 20.5, -110, -110]]}}}, {})
    assert r["subject"]["id"] == "42" and r["subject"]["ids"] == {"espn": "42"} and contract.problems(r) == []
