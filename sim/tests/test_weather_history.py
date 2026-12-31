"""Finished games' weather is read from the saved file, and only what is missing is asked for. No request leaves the machine."""
import json
from datetime import timedelta

import polars as pl

from sim.ingest import weather
from sim.timeutil import utc

NOW = utc("2026-12-26T12:00Z")
PLACE = next(k for k, v in weather.stadiums().items() if v["roof"] != "dome")
GAMES = pl.DataFrame({"game_id": ["old", "new"], "season": [2025, 2026], "stadium_id": [PLACE, PLACE], "kickoff": [utc("2025-10-05T17:00Z"), utc("2026-12-13T18:00Z")]})


def hours(kickoff, suffix):
    times = [(kickoff + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(weather.HOURS)]
    return {"time": times, **{v + suffix: [2.0] * weather.HOURS for v in weather.VARS}}


def stand_in(monkeypatch, tmp_path, fail=False):
    asked = []

    def fetch(host, stadium, first, last, suffix=""):
        asked.append((host.split(".")[0], first))
        if fail:
            raise RuntimeError("HTTP Error 429: Too Many Requests")
        return hours(utc(f"{first}T{'17' if first.startswith('2025') else '18'}:00Z"), suffix)

    monkeypatch.setattr(weather, "fetch", fetch)
    monkeypatch.setattr(weather, "history", lambda path=tmp_path / "h.csv", real=weather.history: real(path))
    return asked


def test_saved_games_are_not_asked_for_again(monkeypatch, tmp_path):
    asked = stand_in(monkeypatch, tmp_path)
    first = weather.build(GAMES, NOW)
    assert len(asked) == 4 and len(first) == 4
    assert weather.keep(first, GAMES, NOW, tmp_path / "h.csv") == 4
    asked.clear()
    again = weather.build(GAMES, NOW)
    assert asked == [] and again.sort("game_id", "kind").equals(first.sort("game_id", "kind"))


def test_a_game_of_the_last_week_is_not_kept(monkeypatch, tmp_path):
    stand_in(monkeypatch, tmp_path)
    rows = weather.build(GAMES, NOW)
    assert weather.keep(rows, GAMES, utc("2026-12-15T12:00Z"), tmp_path / "h.csv") == 2


def test_over_the_limit_it_stops_asking(monkeypatch, tmp_path):
    asked = stand_in(monkeypatch, tmp_path, fail=True)
    many = pl.DataFrame({"game_id": [f"g{i}" for i in range(40)], "season": [2025] * 40, "kickoff": [utc("2025-10-05T17:00Z")] * 40,
                         "stadium_id": [list(weather.stadiums())[i % len(weather.stadiums())] for i in range(40)]})
    assert len(weather.build(many, NOW)) == 0
    assert len(asked) <= 8   # the ones already running, not all of them


def test_over_the_limit_it_stops_asking_for_coming_games_too(monkeypatch, tmp_path):
    asked = stand_in(monkeypatch, tmp_path, fail=True)
    week = pl.DataFrame({"game_id": [f"g{i}" for i in range(15)], "season": [2026] * 15, "kickoff": [NOW + timedelta(days=1)] * 15, "stadium_id": [PLACE] * 15})
    assert len(weather.build(week, NOW, None)) == 0
    assert len(asked) <= 8
