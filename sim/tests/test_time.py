"""Kickoffs, injury reports and line snapshots around time zones and clock changes."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from sim.ingest.weather import stadiums, window
from sim.snapshot import injury_changes, parse_lines, season_of, update_game
from sim.timeutil import UTC, eastern_kickoff, final_injury_report, iso, pregame, utc


@pytest.mark.parametrize("day, eastern, in_utc, stadium, local", [
    ("2026-09-13", "13:00", "2026-09-13T17:00:00Z", "PIT00", "13:00"),   # summer time
    ("2026-11-01", "13:00", "2026-11-01T18:00:00Z", "PIT00", "13:00"),   # the day US clocks go back
    ("2026-10-18", "09:30", "2026-10-18T13:30:00Z", "LON00", "14:30"),   # London, both on summer time
    ("2025-10-26", "09:30", "2025-10-26T13:30:00Z", "LON02", "13:30"),   # London back on GMT, US not yet
    ("2024-11-10", "09:30", "2024-11-10T14:30:00Z", "GER00", "15:30"),   # Munich
    ("2026-11-08", "09:30", "2026-11-08T14:30:00Z", "MAD01", "15:30"),   # Madrid
    ("2026-09-10", "20:35", "2026-09-11T00:35:00Z", "MEL00", "10:35"),   # Melbourne, already the next day
    ("2026-11-22", "20:20", "2026-11-23T01:20:00Z", "MEX00", "19:20"),   # Mexico City has no summer time
    ("2026-10-11", "16:05", "2026-10-11T20:05:00Z", "PHO00", "13:05"),   # Arizona never changes its clocks
])
def test_kickoff_in_utc_and_at_the_stadium(day, eastern, in_utc, stadium, local):
    t = eastern_kickoff(day, eastern)
    assert iso(t) == in_utc
    assert t.astimezone(ZoneInfo(stadiums()[stadium]["tz"])).strftime("%H:%M") == local


def test_missing_kickoff_time_is_not_invented():
    assert eastern_kickoff("2027-01-10", None) is None


def test_times_without_a_zone_are_refused():
    with pytest.raises(ValueError):
        utc("2026-09-13T17:00:00")


@pytest.mark.parametrize("kickoff, public", [
    ("2026-11-15T18:00Z", "2026-11-14T01:00:00Z"),  # Sunday game: Friday 8 pm EST
    ("2026-11-01T18:00Z", "2026-10-31T00:00:00Z"),  # same, but Friday is still on EDT
    ("2026-11-20T01:15Z", "2026-11-19T01:00:00Z"),  # Thursday night: Wednesday 8 pm EST
    ("2026-11-17T01:15Z", "2026-11-15T01:00:00Z"),  # Monday night: Saturday 8 pm EST
])
def test_final_injury_report_time(kickoff, public):
    assert iso(final_injury_report(utc(kickoff))) == public
    assert final_injury_report(utc(kickoff)) < pregame(kickoff)


def test_season_runs_through_february():
    assert season_of(utc("2027-02-14T23:30Z")) == 2026 and season_of(utc("2026-09-10T00:20Z")) == 2026


def test_lines_seen_at_or_after_kickoff_are_not_pregame():
    ko, game = utc("2026-10-18T13:30Z"), {}
    update_game(game, {"1|REC": (4.5, 4.5, "")}, ko - timedelta(hours=4), ko, False)
    update_game(game, {"1|REC": (4.5, 4.5, "")}, ko - timedelta(hours=2), ko, False)
    update_game(game, {"1|REC": (4.5, 5.5, "")}, ko - timedelta(minutes=1), ko, False)
    update_game(game, {"1|REC": (4.5, 9.5, "")}, ko, ko, False)
    assert game["props"]["1|REC"]["m"] == [[int((ko - timedelta(hours=4)).timestamp()) // 60, 4.5], [int((ko - timedelta(minutes=1)).timestamp()) // 60, 5.5]]
    update_game(game, {"1|REC": (4.5, 6.5, "2026-10-18T16:30Z")}, ko + timedelta(hours=5), ko, True)
    assert game["props"]["1|REC"]["l"] == 6.5 and len(game["props"]["1|REC"]["m"]) == 2


def test_line_feed_parsing():
    item = lambda name, value, who="7": {"type": {"name": name}, "athlete": {"$ref": f"http://x/athletes/{who}?a"}, "current": {"target": {"value": value}}, "open": {"target": {"value": 3.5}}, "lastUpdated": "2026-01-01T00:00Z"}
    found = parse_lines([item("Total Receptions (incl. overtime)", 4.5), item("Total Receptions (incl. overtime)", 4.5), item("Longest Rush (incl. overtime)", 11.5),
                         item("1st Half Total Receiving Yards", 20.5), item("Receptions Milestones", 5), item("Total Carries (incl. overtime)", 9.5, "8"), item("Total Carries (incl. overtime)", 10.5, "8")])
    assert set(found) == {"7|REC", "7|LONGRUSH"}  # player 8 has two different lines, so neither is trusted


def test_only_injury_changes_are_saved():
    last, row = {}, ["nflverse", "00-1", 16, None, "Limited Participation in Practice", "Knee", None]
    assert len(injury_changes(last, [row], "t1")) == 1 and injury_changes(last, [row], "t2") == []
    assert injury_changes(last, [row[:3] + ["Out"] + row[4:]], "t3") == [["t3", "nflverse", "00-1", 16, "Out", "Limited Participation in Practice", "Knee", None]]


def test_weather_window_covers_the_game_and_crosses_midnight():
    start = datetime(2026, 12, 25, tzinfo=UTC)
    hours = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(48)]
    hourly = {"time": hours, "temperature_2m": list(range(48)), "wind_speed_10m": [10] * 48, "wind_gusts_10m": list(range(48)), "precipitation": [0.5] * 48, "snowfall": [0] * 48}
    assert window(hourly, utc("2026-12-25T22:15Z")) == {"temp_c": 23.5, "wind_kmh": 10, "gust_kmh": 25, "precip_mm": 2.0, "snow_cm": 0}
    assert window(hourly, utc("2026-12-26T22:15Z")) is None
