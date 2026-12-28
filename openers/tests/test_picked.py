"""Group E of the forward log: which saved picks go in, what they are worth at the close, and when they are judged."""
import json

import pytest

from openers import log, picked, run
from openers.tests.test_openers import iso, prices
from picks import grade, save
from sim.timeutil import utc

TIP = utc(picked.START).timestamp() + 9 * 3600
COLUMNS = ["id", "kind", "player", "name", "team", "stat", "side", "line", "price", "other", "sim", "win", "lose", "book", "mean", "own", "p_play", "open", "rank", "model", "first"]


def pick(who, sim, price=-110, side="over", line=8.5):
    return [f"prop|{who}|PTS", "prop", who, f"Man {who}", "AA", "PTS", side, line, price, -110, sim, .54, .46, .5, 9, 9, 1, line, 1, None, [iso(TIP - 7200), line, .54, price, -110, side]]


def write(root, rows, tip=TIP, game="G"):
    g = {"schema": 1, "league": "nba", "game": game, "espn": "1", "season": 2027, "week": 10, "kickoff": iso(tip), "home": "AA", "away": "BB", "how": "live", "as_of": iso(tip - 7200), "saved": iso(tip - 7100),
         "model": {"code": "c", "params": None, "trust": {}}, "columns": COLUMNS, "rows": rows}
    file = root / "data/picks/nba/2027-wk10" / f"{game}.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(g))
    return g


def finish(root, values, at=None, game="G"):
    from datetime import datetime, timezone
    grade.update("nba", {game: grade.Truth(100, 90, {(p, "PTS"): v for p, v in values.items()}, set(values))}, datetime.fromtimestamp(at or TIP + 4 * 3600, timezone.utc), root / "data/picks")


def shop(root, at, line=8.5, who=("7",)):
    look = prices(at, [], TIP)
    look["players"] = {p: {"PTS": [[b, line, -110, -110] for b in ("x", "y", "z")]} for p in who}
    file = root / "prices/nba/1.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(look))
    return root / "prices"


def test_a_pick_goes_in_at_six_points_over_its_price():
    need = 110 / 210
    assert picked.big("prop", -110, need + .0601) and picked.big("prop", "-110", str(need + .0601)) and not picked.big("prop", -110, need + .0599)
    assert not picked.big("prop", None, .9) and not picked.big("prop", "", ".9") and not picked.big("spread", -110, .9)


def test_the_close_is_kept_until_the_result_and_the_bet_never_changes(tmp_path):
    write(tmp_path, [pick("7", .65), pick("8", .56), pick("9", .7)])
    held, bets = {}, []
    assert not picked.closing("nba", tmp_path, shop(tmp_path, TIP - 7200), held, TIP - 7100)          # too early to be a close
    assert picked.closing("nba", tmp_path, shop(tmp_path, TIP - 1800), held, TIP - 1700) and not picked.closing("nba", tmp_path, tmp_path / "prices", held, TIP - 1600)
    assert picked.closing("nba", tmp_path, shop(tmp_path, TIP - 600, 9.5), held, TIP - 500)
    assert not picked.closing("nba", tmp_path, shop(tmp_path, TIP + 60), held, TIP + 90) and not picked.graded("nba", tmp_path, bets, held, "c0de") and bets == []
    finish(tmp_path, {"7": 12, "8": 12})
    assert picked.graded("nba", tmp_path, bets, held, "c0de") and held == {}
    seven, nine = sorted(bets, key=lambda x: x["player"])          # 8 had too small an edge
    assert (seven["group"], seven["side"], seven["line"], seven["price"], seven["result"], seven["units"]) == ("E", "over", 8.5, -110, 12, .909)
    assert seven["edge"] == pytest.approx(.65 - 110 / 210, abs=1e-4) and seven["close"]["ok"] and seven["close"]["early"] == 600 and seven["close"]["chance"] > .5
    assert (nine["player"], nine["result"], nine["units"], nine["close"]) == ("9", "void", 0, None)
    assert not picked.graded("nba", tmp_path, bets, held, "later")
    log.settle(bets, {("G", "", "TOTAL"): 190})          # the openers' own results leave it alone
    assert seven["result"] == 12
    finish(tmp_path, {"7": 5, "8": 12}, TIP + 30 * 3600)
    assert picked.graded("nba", tmp_path, bets, held, "later") and (seven["result"], seven["units"], seven["code"], len(bets)) == (5, -1, "c0de", 2)


def test_a_pick_that_changed_after_the_last_look_has_no_close(tmp_path):
    write(tmp_path, [pick("7", .65)])
    held, bets = {}, []
    picked.closing("nba", tmp_path, shop(tmp_path, TIP - 1800), held, TIP - 1700)
    write(tmp_path, [pick("7", .65, side="under")])
    finish(tmp_path, {"7": 12})
    picked.graded("nba", tmp_path, bets, held, None)
    assert bets[0]["side"] == "under" and bets[0]["units"] == -1 and bets[0]["close"] is None


def test_a_price_without_the_other_side_still_goes_in(tmp_path):
    one = pick("7", .65)
    one[COLUMNS.index("book")] = None
    write(tmp_path, [one])
    finish(tmp_path, {"7": 12})
    bets = []
    assert picked.graded("nba", tmp_path, bets, {}, None) and bets[0]["fair"] is None and bets[0]["units"] == .909


def test_games_from_before_the_start_stay_out(tmp_path):
    early = utc(picked.START).timestamp() - 60
    write(tmp_path, [pick("7", .65)], early)
    finish(tmp_path, {"7": 12}, early + 4 * 3600)
    bets = []
    assert not picked.graded("nba", tmp_path, bets, {}, None) and bets == []


def test_a_round_writes_it_without_a_page_of_our_openers(tmp_path):
    class League:
        make = staticmethod(lambda now, have: [])
        results = staticmethod(lambda pages: {})
    write(tmp_path, [pick("7", .65)])
    out, source = tmp_path / "out", shop(tmp_path, TIP - 600)
    read = lambda name: json.loads((out / "nba" / name).read_text())
    assert run.once("nba", League, source, out, TIP - 500, False, tmp_path) == 1 and read("log.json")["closing"]["G"]
    finish(tmp_path, {"7": 12})
    assert run.once("nba", League, source, out, TIP + 5 * 3600, True, tmp_path) == 1 and run.once("nba", League, source, out, TIP + 6 * 3600, True, tmp_path) == 0
    total = read("record.json")["log"]["E"]
    assert (total["bets"], total["graded"], total["scored"], total["enough"], total["looks"]) == (1, 1, 1, False, [])


def lots(n, units, gain, start=0):
    return [{"game": f"g{(start + i) // 10:04}", "kickoff": "2026-12-29T00:00:00Z", "result": 1, "units": units(i), "close": gain and {"ok": True, "gain": gain}} for i in range(n)]


def test_a_look_is_judged_once_on_the_games_that_filled_it():
    win = lambda i: .9 if i % 10 < 7 + i // 10 % 2 else -1.0
    assert picked.looks(lots(990, win, .02)) == []
    [first] = picked.looks(lots(1500, win, .02))
    assert (first["at"], first["bets"], first["games"], first["answer"]) == (1000, 1000, 100, "pays")
    assert picked.looks(lots(2500, win, .02))[0] == first and len(picked.looks(lots(2500, win, .02))) == 2
    late = [{**x, "game": "late", "kickoff": "2026-12-28T20:00:00Z"} for x in lots(10, lambda i: -1.0, .02)]
    assert picked.looks(lots(1500, win, .02) + late) == [first]          # graded last, though it started first
    assert picked.looks(lots(1000, win, None))[0]["answer"] == "not settled"          # no closing prices
    assert picked.looks(lots(1000, lambda i: -win(i), .02))[0]["answer"] == "loses"
    assert picked.looks(lots(1000, lambda i: 1.0 if i // 10 % 2 else -1.0, .02))[0]["answer"] == "not settled"
