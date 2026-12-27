import json

from news import clock

T = 1_798_300_000
GAME = dict(league="nba", game="9", away="AAA", home="BBB", start_at=T + 7200, live=0)


def tick(at, book, market, side, line, status="open", player=None, name=None, price=-110):
    return {**GAME, "seen_at": T + at, "updated_at": T + at, "book": book, "market": market, "player": name, "player_espn_id": player, "team": "", "side": side, "line": line, "price": price, "status": status}


def day(books=("draftkings", "fanduel"), pulled=((1200, "draftkings"), (1080, "fanduel"))):
    ticks = [tick(0, b, "SPREAD", "home", -3.5) for b in books] + [tick(0, b, "PTS", "over", 9.5 + i, player=str(i), name=n) for b in books for i, n in enumerate(("Star One", "Mate Two", "Mate Three", "Mate Four", "Mate Five", "Other Six"))]
    for at, b in pulled:
        ticks += [tick(at, b, "SPREAD", "home", -3.5, "gone"), tick(at + 300, b, "SPREAD", "home", -9.5), tick(at + 300, b, "PTS", "over", 13.5, player="1", name="Mate Two", price=-120)]
        ticks += [tick(at, b, "PTS", "over", 9.5, "gone", player="0", name="Star One")]
    return clock.Prices(ticks, [{"at": T + s, "game": "9", "ok": 1} for s in range(0, 7200, 60)])


def stamp(at):
    return clock.datetime.fromtimestamp(T + at, clock.timezone.utc).isoformat().replace("+00:00", "Z")


CHANGE = {"id": "c", "league": "nba", "name": "Star One", "player": "0", "team": "AAA", "from": "active", "to": "out", "seen": stamp(2400), "at": stamp(1500)}
SIDE = {"away": ["Star One", "Mate Two", "Mate Three", "Mate Four", "Mate Five"], "home": ["Other Six"]}


def main_file(tmp_path):
    f = tmp_path / "g.json"
    f.write_text(json.dumps({"meta": {"away": {"abbr": "AAA"}, "home": {"abbr": "BBB"}, "out": [{"team": "away", "name": "Star One", "minutes": 34}]},
                             "players": [{"id": str(i), "name": n, "team": s, "p_play": 1, "stats": {}, "minutes": {"projected": 30}} for s, l in SIDE.items() for i, n in enumerate(l) if n != "Star One"]}))
    return {"9": f}


def test_a_pull_and_a_move_are_timed_against_our_read(tmp_path):
    p = day()
    row, = clock.clock(p, [CHANGE], {"c": stamp(2520)}, main_file(tmp_path))
    assert row["part"] == 34 and row["rerun"] - row["seen"] == 120
    assert row["books"]["draftkings"] == {"down": (T + 1200, T + 1140), "line": (T + 1500, T + 1440), "own": (T + 1200, T + 1140), "mates": (T + 1500, T + 1440)}
    assert row["books"]["fanduel"]["down"] == (T + 1080, T + 1020)
    text = clock.report([row])
    assert "20.0 min before our read" in text and "-120" not in text


def test_every_book_leaving_at_one_look_is_the_feed(tmp_path):
    row, = clock.clock(day(pulled=((1200, "draftkings"), (1200, "fanduel"))), [CHANGE], {}, main_file(tmp_path))
    assert not any("down" in m for m in row["books"].values())


def test_prices_left_are_his_teammates_and_never_from_the_future(tmp_path):
    p = day(pulled=((2430, "draftkings"),))
    row, = clock.clock(p, [CHANGE], {"c": stamp(2800)}, main_file(tmp_path))
    left = [x for x in clock.left(p, row) if x["book"] == "draftkings" and x["name"] == "Mate Two"]
    assert [(x["moment"], x["line"], x["price"]) for x in left] == [("seen", 10.5, -110), ("rerun", 13.5, -120), ("last", 13.5, -120)]
    assert all(x["look"] <= {"seen": row["seen"], "rerun": row["rerun"], "last": row["start"]}[x["moment"]] for x in left)
    assert {x["name"] for x in clock.left(p, row)} == {"Mate Two", "Mate Three", "Mate Four", "Mate Five"}


def test_a_player_without_a_part_is_left_out_unless_asked(tmp_path):
    files = main_file(tmp_path)
    nobody = {**CHANGE, "name": "Bench Seven", "player": "77"}
    assert clock.clock(day(), [nobody], {}, files) == []
    assert len(clock.clock(day(), [nobody], {}, files, everyone=True)) == 1


def test_an_old_look_is_not_a_price():
    p = day()
    p.looks["9"] = [T, T + 60]
    assert clock.left(p, {"id": "c", "league": "nba", "game": "9", "player": "0", "mates": {"matetwo"}, "seen": T + 5000, "rerun": None, "start": T + 7200}) == []
