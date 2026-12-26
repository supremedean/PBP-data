"""Buying prop prices: the credit limits, which look is due, and matching prices to our lines. No request leaves the machine."""
import io
import json
import urllib.error
from datetime import timedelta

from sim import prices
from sim.export.__main__ import book_lines
from sim.timeutil import iso, utc

NOW = utc("2026-12-26T14:00Z")
hours = lambda n: timedelta(hours=n)


def answer(*outcomes, market="player_receptions", book="draftkings"):
    return {"bookmakers": [{"key": book, "markets": [{"key": market, "outcomes": [dict(zip(("name", "description", "price", "point"), o)) for o in outcomes]}]}]}


class Reply(io.BytesIO):
    def __init__(self, data, left):
        super().__init__(json.dumps(data).encode())
        self.headers = {"x-requests-remaining": str(left)}


class Fake:
    """The service with `left` credits. It charges for every market asked for."""
    def __init__(self, left, games, fail=False):
        self.left, self.games, self.fail, self.bought = left, games, fail, []

    def __call__(self, address, timeout):
        if "/odds?" not in address:
            return Reply([{"id": e, "home_team": h, "away_team": a, "commence_time": iso(k)} for e, (k, h, a) in self.games.items()], self.left)
        event, markets = address.split("events/")[1].split("/")[0], address.split("markets=")[1].split(",")
        self.left -= len(markets)
        self.bought.append((event, len(markets)))
        if self.fail:
            raise urllib.error.HTTPError(address, 500, "broken", {}, None)
        return Reply(answer(("Over", "A B", -150, 4.5), ("Under", "A B", 120, 4.5)), self.left)


def slate(n, start=NOW + hours(5), gap=hours(0)):
    return {str(i): (start + gap * i, f"H{i}", f"A{i}") for i in range(n)}


def buy(left, games, have=None, now=NOW, **k):
    fake = Fake(left, games, **k)
    return fake, prices.collect(list(games), now, games, have or {}, prices.Service("KEY", fake))


def test_reads_both_sides_of_one_line():
    assert prices.parse(answer(("Over", "A B", -150, 4.5), ("Under", "A B", 120, 4.5))) == [["A B", "REC", 4.5, -150, 120]]
    assert prices.parse(answer(("Over", "A B", -150, 4.5))) == []
    assert prices.parse(answer(("Over", "A B", -150, 4.5), ("Under", "A B", 120, 5.5))) == []
    assert prices.parse(answer(("Over", "A B", -150, 4.5), ("Under", "A B", 120, 4.5), book="fanduel")) == []
    assert prices.parse(answer(("Over", "A B", -150, 4.5), ("Under", "A B", 120, 4.5), market="player_sacks")) == []


def test_one_early_look_and_one_final_look():
    kick = NOW + hours(5)
    assert prices.look(kick, None, NOW) == "early" and prices.look(kick, NOW, NOW + hours(1)) is None
    assert prices.look(kick, NOW, kick - timedelta(minutes=30)) == "final"
    assert prices.look(kick, kick - timedelta(minutes=31), kick - timedelta(minutes=30)) is None
    assert prices.look(kick, None, kick) is None and prices.look(kick, None, kick - hours(37)) is None


def test_the_reserve_and_the_run_limit_hold():
    fake, _ = buy(500, slate(40))
    assert sum(n for _, n in fake.bought) <= prices.RUN_LIMIT
    for left in (0, 49, 50, 53, 58, 59, 80):
        for start in (hours(5), timedelta(minutes=30)):
            fake, _ = buy(left, slate(6, NOW + start))
            assert fake.left >= min(left, prices.RESERVE)


def test_early_looks_leave_every_later_game_its_final_look():
    games = slate(2) | {f"later{i}": (NOW + hours(80), f"L{i}", f"M{i}") for i in range(20)}
    assert buy(50 + 22 * 6, games)[0].bought == []
    assert [n for _, n in buy(50 + 22 * 6 + 9, games)[0].bought] == [9]
    # Next month's games have next month's credits.
    january = slate(1) | {str(i + 1): (utc("2027-01-03T18:00Z"), f"L{i}", f"M{i}") for i in range(20)}
    assert buy(100, january)[0].bought == [("0", 9)]


def test_a_final_look_shrinks_to_what_is_fair():
    games = slate(3, NOW + timedelta(minutes=30))
    assert [n for _, n in buy(50 + 13, games)[0].bought] == [4, 4, 5]


def test_a_failed_request_is_counted_and_not_repeated():
    fake, have = buy(100, slate(1), fail=True)
    assert len(fake.bought) == 1 and have == {}
    old = {"0": {"at": iso(NOW - hours(9)), "lines": [["A B", "REC", 4.5, -140, 110]]}}
    assert buy(200, slate(1, NOW + timedelta(minutes=30)), old, fail=True)[1] == old


def test_a_fault_never_stops_a_run_or_prints_the_key(tmp_path, capsys, monkeypatch):
    def broken(address, timeout):
        raise urllib.error.URLError(address)
    monkeypatch.setattr(prices, "schedule", lambda: slate(1))
    real = prices.Service
    monkeypatch.setattr(prices, "Service", lambda key: real(key, broken))
    prices.prepare(["0"], NOW, tmp_path, "SECRET", tmp_path / "c.json")
    out = capsys.readouterr().out
    assert "prices skipped" in out and "SECRET" not in out and json.loads((tmp_path / "c.json").read_text()) == {}


def test_published_prices_are_kept_until_the_next_look(tmp_path):
    line = {"value": 4.5, "price": [-150, 120]}
    main = {"meta": {"prices_at": iso(NOW)}, "players": [{"name": "A B", "stats": {"REC": {"line": line}, "RECY": {"line": {"value": 50.5, "price": None}}, "TD": {}}}]}
    (tmp_path / "g.json").write_text(json.dumps(main))
    (tmp_path / "index.json").write_text(json.dumps({"games": [{"espn": "7", "file": "g.json"}]}))
    prices.prepare(["7"], NOW, tmp_path, "", tmp_path / "c.json")
    assert prices.read("7", NOW, tmp_path / "c.json") == (iso(NOW), {("A B", "REC"): (4.5, -150, 120)})
    assert prices.read("7", NOW - hours(1), tmp_path / "c.json") == (None, {}) and prices.read("8", NOW, tmp_path / "c.json") == (None, {})


def test_a_price_needs_the_same_line_and_one_player_of_that_name(tmp_path):
    lines = [{"id": n, "name": n, "team": "BUF", "stat": "REC", "open": 4.5, "moves": [["2026-12-26T01:00Z", 4.5, None, None]]} for n in ("Al Bo Jr.", "Cy Do", "Ed Fo")]
    (tmp_path / "props.json").write_text(json.dumps({"games": {"7": {"lg": "nfl", "at": "2026-12-27T18:00Z", "lines": lines}}}))
    players = [{"id": i, "name": n, "team": t} for i, n, t in (("1", "Al Bo", "home"), ("2", "Cy Do", "home"), ("3", "Ed Fo", "home"), ("4", "Ed Fo", "away"))]
    found = {("Al Bo", "REC"): (4.5, -150, 120), ("Cy Do", "REC"): (5.5, -110, -110), ("Ed Fo", "REC"): (4.5, -120, 100), ("Al Bo", "INT"): (.5, 105, -135), ("Al Bo", "RECY"): (50.5, -110, -110)}
    out, _ = book_lines("7", players, {"home": "BUF", "away": "NE"}, NOW, tmp_path / "props.json", ("2026-12-26T13:00:00Z", found))
    assert out[("1", "REC")]["price"] == [-150, 120] and out[("2", "REC")]["price"] is None and out[("3", "REC")]["price"] is None
    assert out[("1", "INT")] == {"value": .5, "open": None, "at": "2026-12-26T13:00:00Z", "book": "DraftKings", "price": [105, -135]} and ("1", "RECY") not in out


def test_credits_come_back_on_the_first():
    assert prices.month_end(NOW) == utc("2027-01-01T00:00Z") and prices.month_end(utc("2026-09-30T23:00Z")) == utc("2026-10-01T00:00Z")
