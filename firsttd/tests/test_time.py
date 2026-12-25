"""Kickoffs around the world and around clock changes, and the times on saved prices."""
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import polars as pl
import pytest

from firsttd import odds as od
from firsttd import store
from sim.ingest.ids import team
from sim.timeutil import utc

REPO = Path(__file__).resolve().parents[2]
have_store = pytest.mark.skipif(not (store.ROOT / "schedule.parquet").exists(), reason="no local store")

# game, kickoff in UTC, the stadium's time zone, local time there
KICKOFFS = [
    ("2022_05_NYG_GB", "2022-10-09T13:30Z", "Europe/London", "2022-10-09 14:30"),
    ("2022_08_DEN_JAX", "2022-10-30T13:30Z", "Europe/London", "2022-10-30 13:30"),         # UK clocks back that morning, US a week later
    ("2022_10_SEA_TB", "2022-11-13T14:30Z", "Europe/Berlin", "2022-11-13 15:30"),          # Munich
    ("2023_09_MIA_KC", "2023-11-05T14:30Z", "Europe/Berlin", "2023-11-05 15:30"),          # Frankfurt, the day US clocks go back
    ("2024_10_NYG_CAR", "2024-11-10T14:30Z", "Europe/Berlin", "2024-11-10 15:30"),         # Munich
    ("2025_10_ATL_IND", "2025-11-09T14:30Z", "Europe/Berlin", "2025-11-09 15:30"),         # Berlin
    ("2026_10_NE_DET", "2026-11-15T14:30Z", "Europe/Berlin", "2026-11-15 15:30"),          # Munich
    ("2026_09_CIN_ATL", "2026-11-08T14:30Z", "Europe/Madrid", "2026-11-08 15:30"),
    ("2026_07_PIT_NO", "2026-10-25T13:30Z", "Europe/Paris", "2026-10-25 14:30"),           # clocks back that morning
    ("2025_04_MIN_PIT", "2025-09-28T13:30Z", "Europe/Dublin", "2025-09-28 14:30"),
    ("2024_01_GB_PHI", "2024-09-07T00:15Z", "America/Sao_Paulo", "2024-09-06 21:15"),
    ("2026_03_BAL_DAL", "2026-09-27T20:25Z", "America/Sao_Paulo", "2026-09-27 17:25"),     # Rio de Janeiro
    ("2026_01_SF_LA", "2026-09-11T00:35Z", "Australia/Melbourne", "2026-09-11 10:35"),
    ("2022_11_SF_ARI", "2022-11-22T01:15Z", "America/Mexico_City", "2022-11-21 19:15"),
]


@have_store
@pytest.mark.parametrize("game, at, zone, local", KICKOFFS)
def test_international_kickoffs(game, at, zone, local):
    s = store.load().table("schedule").filter(pl.col("game_id") == game)
    assert len(s) == 1 and s["kickoff"][0] == utc(at)
    assert utc(at).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M") == local


@have_store
def test_early_sunday_games_move_an_hour_when_us_clocks_change():
    s = store.load().table("schedule").filter(pl.col("game_type") == "REG").select("kickoff")
    hours = {}
    for (k,) in s.iter_rows():
        e = k.astimezone(ZoneInfo("America/New_York"))
        if e.weekday() == 6 and (e.hour, e.minute) == (13, 0):
            hours.setdefault(e.date(), set()).add(k.hour)
    assert all(len(h) == 1 for h in hours.values())
    changes = {2021: ("2021-10-31", "2021-11-07"), 2023: ("2023-10-29", "2023-11-05"), 2025: ("2025-10-26", "2025-11-02"), 2026: ("2026-10-25", "2026-11-01")}
    byday = {str(d): next(iter(h)) for d, h in hours.items()}
    for before, after in changes.values():
        assert (byday[before], byday[after]) == (17, 18)


@have_store
def test_2026_kickoffs_match_the_site():
    raw = (REPO / "data/schedule.js").read_text(encoding="utf-8")
    site = [g for w in json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"].values() for g in w if g["statusText"] != "TBD" and not g.get("timeTbd")]
    ours = dict(store.load().table("schedule").filter(pl.col("season") == 2026).select("espn", "kickoff").iter_rows())
    wrong = [g["id"] for g in site if ours.get(g["id"]) != utc(g["startUtc"])]
    assert len(site) > 240 and wrong == []


# -- saved prices ----------------------------------------------------------------------------------------------------

KO = utc("2026-10-25T13:30Z")


def test_only_prices_seen_before_kickoff_are_saved():
    g = {}
    assert od.add(g, "G", KO, "dk", "first", {"a": 600}, KO - timedelta(minutes=1))
    assert not od.add(g, "G", KO, "dk", "first", {"a": 100}, KO) and not od.add(g, "G", KO, "dk", "first", {"a": 100}, KO + timedelta(hours=1))
    assert [x[1] for x in g["G"]["books"]["dk"]["first"]["a"]] == [600]
    assert od.latest(g, "G", KO + timedelta(days=1))["dk"]["prices"] == {"a": 600}


def test_prices_are_kept_as_they_stood():
    g, t = {}, [KO - timedelta(hours=h) for h in (48, 24, 2, 1)]
    od.add(g, "G", KO, "dk", "first", {"a": 600, "b": 900}, t[0])
    assert not od.add(g, "G", KO, "dk", "first", {"a": 600, "b": 900}, t[1])            # no change, nothing stored
    od.add(g, "G", KO, "dk", "first", {"a": 500}, t[2])                                 # b left the board
    od.add(g, "G", KO, "dk", "first", {"a": 500, "b": 1100}, t[3])
    at = lambda x: od.latest(g, "G", x).get("dk", {}).get("prices")
    assert at(t[0] - timedelta(minutes=1)) is None
    assert (at(t[0]), at(t[1]), at(t[2]), at(t[3])) == ({"a": 600, "b": 900}, {"a": 600, "b": 900}, {"a": 500}, {"a": 500, "b": 1100})
    assert od.latest(g, "G", t[1])["dk"]["at"] == "2026-10-23T13:30:00Z"
    with pytest.raises(ValueError):
        od.add(g, "G", KO, "dk", "first", {"a": 450}, t[1])                             # older than what is saved
    with pytest.raises(ValueError):
        od.add(g, "G", KO, "dk", "first", {"a": 450}, "2026-10-25T13:00:00")            # no time zone


def test_a_postponed_kickoff_reopens_the_board(tmp_path):
    g = {}
    od.add(g, "G", KO, "dk", "first", {"a": 600}, KO - timedelta(hours=1))
    assert od.add(g, "G", KO + timedelta(days=1), "dk", "first", {"a": 700}, KO + timedelta(hours=1))
    f = od.path(2026, 7, tmp_path)
    od.save(f, g)
    assert f.name == "2026-wk07.json" and od.read(f) == g and od.read(tmp_path / "none.json") == {}


IDS = SimpleNamespace(espn={"1": "00-1", "2": "00-2"}, by_name=lambda name, club: {("Josh Allen", "BUF"): "00-1", ("Travis Kelce", "KC"): "00-2"}.get((name, club)))
CLUBS = {"Buffalo Bills": "BUF", "Kansas City Chiefs": "KC"}


def test_espn_prices_are_picked_up_if_they_ever_appear():
    item = lambda who, name="First Touchdown Scorer", **kw: {"type": {"name": name}, "athlete": {"$ref": f"http://x/athletes/{who}?lang=en"}, "current": {}, "open": {}, **kw}
    assert od.espn_prices([item(1), item(2)], IDS) == ({}, 2)                           # today's feed
    found, listed = od.espn_prices([item(1, odds={"american": {"value": "+650"}}), item(2, current={"american": "+900"}), item(2, "Anytime Touchdown Scorer", odds={"american": {"value": "-120"}}),
                                    item(9, odds={"american": {"value": "+5000"}}), item(1, "Last Touchdown Scorer", odds={"american": {"value": "+700"}})], IDS)
    assert found == {"first": {"00-1": 650, "00-2": 900, "?espn 9": 5000}, "anytime": {"00-2": -120}} and listed == 4
    assert od.espn_prices([item(1, odds={"american": {"value": "+650"}}), item(1, odds={"american": {"value": "+800"}})], IDS)[0] == {}


def test_the_paid_plug_in_stays_off(tmp_path):
    assert json.loads(od.CONFIG.read_text())["odds_api"]["enabled"] is False
    on, off = tmp_path / "on.json", tmp_path / "off.json"
    on.write_text('{"odds_api": {"enabled": true, "regions": "us", "markets": ["player_1st_td"]}}')
    off.write_text('{"odds_api": {"enabled": false}}')
    assert od.odds_api(off, {"ODDS_API_KEY": "k"}) is None and od.odds_api(on, {}) is None and od.odds_api(on, {"ODDS_API_KEY": "k"})["key"] == "k"
    for f in (lambda: od.api_events(None), lambda: od.api_event_odds(None, "e"), lambda: od.api_historical_odds(None, "e", "2026-01-01T00:00Z")):
        with pytest.raises(od.Off):
            f()


def test_the_key_never_reaches_an_error_message(monkeypatch):
    def refuse(url, **kw):
        raise OSError(url)
    monkeypatch.setattr(od, "get", refuse)
    with pytest.raises(RuntimeError) as e:
        od.api_events({"key": "SECRET", "regions": "us", "markets": []})
    assert "SECRET" not in str(e.value) and e.value.__cause__ is None


def test_plug_in_reply_to_selections():
    event = {"bookmakers": [{"key": "fanduel", "markets": [{"key": "player_1st_td", "outcomes": [
        {"name": "Yes", "description": "Josh Allen", "price": 650}, {"name": "Yes", "description": "Kansas City Chiefs D/ST", "price": 2500}, {"name": "Yes", "description": "No Touchdown Scorer", "price": 8000},
        {"name": "Yes", "description": "Somebody Else", "price": 9.5}, {"name": "No", "description": "Josh Allen", "price": -1000}]}, {"key": "player_points", "outcomes": [{"name": "Over", "description": "x", "price": 100}]}]}]}
    assert od.api_prices(event, CLUBS, IDS) == {"fanduel": {"first": {"00-1": 650, "DST:KC": 2500, "NO_TD": 8000, "?Somebody Else": 850}}}
