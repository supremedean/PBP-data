"""Reading OddsPapi's saved price histories, on made-up replies."""
import json
from datetime import datetime, timedelta

from firsttd import odds, oddspapi
from sim.timeutil import UTC

KICK = datetime(2026, 10, 4, 17, tzinfo=UTC)
GID = "2026_04_BUF_KC"


def at(minutes, price, active=True, seconds=0):
    return {"createdAt": (KICK - timedelta(minutes=minutes) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z"), "price": price, "active": active}


def reply(players, book="draftkings", market="14390"):
    return {"bookmakers": {book: {"markets": {market: {"outcomes": {"1": {"players": players}}}}}}}


def test_prices_become_american_and_off_the_board_becomes_null():
    found, unknown = oddspapi.history(reply({"11": [at(300, 1.0, False), at(200, 7.5), at(100, 7.0, False), at(50, 1.8)]}), {"11": "00-1"})
    assert [p for _, p in found["DraftKings"]["00-1"]] == [None, 650, None, -125] and not unknown


def test_a_player_nobody_can_match_is_kept_and_reported():
    found, unknown = oddspapi.history(reply({"11": [at(9, 7.5)], "12": [at(9, 9.0), at(8, 9.5)]}), {"11": "00-1"})
    assert set(found["DraftKings"]) == {"00-1", "?oddspapi 12"} and unknown == {"12": 1}


def test_other_markets_and_empty_replies_are_ignored():
    assert oddspapi.history(reply({"11": [at(9, 7.5)]}, market="999"), {"11": "00-1"})[0] == {"DraftKings": {}}
    assert oddspapi.history(None, {}) == ({}, {})


def test_nothing_from_kickoff_on_is_saved_and_only_changes_are():
    games = {}
    found, _ = oddspapi.history(reply({"11": [at(5, 8.0), at(60, 7.5), at(60, 7.0, seconds=20), at(30, 7.0), at(0, 2.0), at(-3, 1.5)]}), {"11": "00-1"})
    oddspapi.add(games, GID, KICK, found)
    k = odds.minute(KICK)
    assert games[GID]["books"]["DraftKings"]["first"]["00-1"] == [[k - 60, 600], [k - 5, 700]]


def test_the_close_is_the_last_full_board():
    """The book takes everyone down two minutes before kickoff, and one longshot forty minutes before."""
    games, ids = {}, {str(i): f"00-{i}" for i in range(10)}
    players = {str(i): [at(500, 8.0 + i), at(10, 9.0 + i), at(2, 9.0 + i, False)] for i in range(9)}
    players["9"] = [at(500, 60.0), at(40, 60.0, False)]
    oddspapi.add(games, GID, KICK, oddspapi.history(reply(players), ids)[0])
    assert odds.latest(games, GID, KICK) == {}
    close = odds.closing(games, GID)["DraftKings"]["prices"]
    assert len(close) == 9 and close["00-0"] == 800
    assert odds.closing(games, "nothing") == {}


def test_files_round_trip(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / f"odds_{GID}.json").write_text(json.dumps(reply({"11": [at(60, 7.5)]})))
    (raw / "odds_2026_04_XX_YY.json").write_text(json.dumps(reply({"11": [at(60, 7.5)]})))
    (raw / "odds_2026_04_LA_SF.json").write_text("null")
    r = oddspapi.convert(raw, {"11": "00-1"}, {GID: KICK, "2026_04_LA_SF": KICK}, tmp_path / "out")
    assert r["games"] == 1 and sorted(r["skipped"]) == ["2026_04_LA_SF", "2026_04_XX_YY"]
    saved = odds.read(odds.path(2026, 4, tmp_path / "out"))
    assert odds.latest(saved, GID, KICK)["DraftKings"]["prices"] == {"00-1": 650}
