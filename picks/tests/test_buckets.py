"""Results by edge: what a bet looks like in the files, and that live and replayed ones can't mix."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from picks import buckets
from sim.timeutil import iso, utc


def row(**more):
    return {"game": "G", "kickoff": "2026-12-28T01:00:00Z", "how": "live", "kind": "prop", "stat": "PTS", "side": "under", "price": "-110", "sim": "0.6", "result": "won", "returned": "0.9091", **more}


def test_live_picks_with_a_price_go_in():
    rows = [row(), row(stat="REB", side="over", price="150", sim="0.3", result="push", returned="0"), row(kind="spread", stat="", side="away", result="lost", returned="-1"),
            row(result="void"), row(price="", returned=""), row(how="rebuilt"), row(kind="first_td", stat="")]
    page = buckets.live("nba", rows, datetime(2026, 12, 28, tzinfo=timezone.utc))
    assert page["games"] == [["2026-12-27", "G"]] and page["unpriced"] == 1 and page["source"] == "live" and "tuned" not in page          # the Eastern day
    named = {page["stats"][b[1]]: b for b in page["bets"]}
    assert named["PTS"] == [0, named["PTS"][1], 1, pytest.approx(100 * (.6 - 110 / 210), abs=.01), 1, .909, -110]
    assert named["REB"][2:] == [0, -10.0, None, 0.0, 150] and named["spread"][2] == 1 and named["spread"][4:] == [0, -1.0, -110]


def test_an_nba_replay_bets_the_side_the_simulator_likes_and_stops_where_live_begins(tmp_path):
    pl = pytest.importorskip("polars")
    start = utc(buckets.LIVE)
    one = lambda game, tip, probs, actual: {"game_id": game, "player": 7, "stat": "PTS", "tip": tip, "probs": probs, "actual": actual}
    pl.DataFrame([one(1, start - timedelta(hours=9), [.5, .2, .3], 0), one(2, start, [.5, .2, .3], 0)]).write_parquet(tmp_path / "r.parquet")
    pl.DataFrame([{"game_id": g, "player": 7, "stat": "PTS", "bad": 0, "line": 1.0, "book": .5, "p1": "EVEN", "p2": "-125"} for g in (1, 2)]).write_parquet(tmp_path / "b.parquet")
    page = buckets.nba_props(tmp_path / "r.parquet", tmp_path / "b.parquet")
    [b] = page["bets"]
    assert page["games"] == [["2026-12-25", "nba-1"]]
    assert b[2:] == [1, pytest.approx(100 * (.5 / .8 - 125 / 225), abs=.01), 1, .8, -125] and page["tuned"]


def test_a_market_gets_one_bet_and_none_when_the_two_agree():
    side = lambda market, side, sim: {"game": "G", "market": market, "side": side, "sim": sim, "book": .5, "price": -110, "got": -1.0 if side else 100 / 110}
    page = buckets.markets("nfl", [side("win", 0, .4), side("win", 1, .6), side("total", 0, .5), side("total", 1, .5)], {"G": "2026-10-01"})
    assert page["stats"] == ["winner"] and page["bets"] == [[0, 0, 1, 7.62, 0, -1.0, -110]]


def test_the_saved_files_keep_replays_out_of_the_live_games():
    for league in ("nfl", "nba"):
        folder = buckets.picks.HOME / league / "edges"
        pages = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in folder.glob("*.json")}
        started = {g for _, g in pages["live"]["games"]}
        for name, page in pages.items():
            assert page["league"] == league and page["source"] == name.split("-")[0] and all((b[5] is None) == (b[6] is None) != page["priced"] for b in page["bets"])
            assert name == "live" or not started & {g for _, g in page["games"]}


def test_trouble_with_this_file_does_not_hold_back_results(tmp_path, monkeypatch):
    from openers.tests.test_picked import finish, pick, write
    write(tmp_path, [pick("7", .65)])
    monkeypatch.setattr(buckets, "live", lambda *a: 1 / 0)
    finish(tmp_path, {"7": 12})
    home = tmp_path / "data/picks/nba"
    assert (home / "record.json").exists() and (home / "locks.jsonl").exists() and not (home / "edges").exists()
