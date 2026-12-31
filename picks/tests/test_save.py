"""Picks are saved before the game, locked at kickoff, and ranked the way the page ranks them."""
import json
from datetime import timedelta

import pytest

from picks import save
from sim.timeutil import iso, utc

KICK = utc("2026-12-27T18:00Z")
hours = lambda n: timedelta(hours=n)
PRICES = {"spread": -3, "total": 44.5, "home_spread": -110, "away_spread": -110, "home": -160, "away": 135, "over": -105, "under": -115, "at": "2026-12-27T12:00:00Z"}


def player(i, raw, line=58.5, p_play=1, stat="RECY", push=0, **more):
    return {"id": i, "name": f"Player {i}", "team": "home", "pos": "WR", "p_play": p_play, "first_td": .1, "stats": {stat: {"mean": 60, "line": {"value": line, "open": 55.5, "over": (.5 + (raw - .5) / 4) * (1 - push), "push": push, "price": None, "raw": raw, **more}}}}


def game(name="A", kickoff=KICK, as_of=None, players=None, **meta):
    margin = {"mean": 3.2, "from": 2, "n": [30, 20, 50]}   # by 2, 3 and 4
    return {"meta": {"game": name, "espn": name, "season": 2026, "week": 16, "kickoff": iso(kickoff), "as_of": iso(as_of or kickoff - hours(6)), "sims": 100, "home": {"abbr": "H"}, "away": {"abbr": "W"}, "market": {"home_by": 3, "total": 44.5}, "trust": None, "versions": {"code": "abc"}, **meta},
            "margin": margin, "total": {"mean": 45, "from": 44, "n": [40, 60]}, "win": {"home": .6, "away": .39, "tie": .01}, "players": players if players is not None else [player("1", .7), player("2", .4)]}


def publish(site, *games):
    (site / "wk").mkdir(parents=True, exist_ok=True)
    for g in games:
        (site / f"wk/{g['meta']['game']}.json").write_text(json.dumps(g))
    (site / "index.json").write_text(json.dumps({"games": [{"game": g["meta"]["game"], "espn": g["meta"]["espn"], "kickoff": g["meta"]["kickoff"], "file": f"wk/{g['meta']['game']}.json"} for g in games]}))


def saved(home, name="A"):
    return {x["id"]: x for x in save.rows_of(json.loads((home / f"nfl/2026-wk16/{name}.json").read_text()))}


def day(home, date="2026-12-27"):
    return json.loads((home / f"nfl/days/{date}.json").read_text())["rows"]


@pytest.fixture
def run(tmp_path):
    def go(at, *games, odds=None, **k):
        publish(tmp_path / "site", *games)
        return save.save("nfl", at, odds, tmp_path / "picks", tmp_path / "site", **k)
    return go, tmp_path / "picks"


def test_a_prop_is_saved_for_the_side_the_simulator_likes(run):
    go, home = run
    go(KICK - hours(5), game())
    x, y = saved(home)["prop|1|RECY"], saved(home)["prop|2|RECY"]
    assert (x["side"], x["sim"], x["win"], x["lose"], x["rank"]) == ("over", .7, .55, .45, 1)
    assert (y["side"], y["sim"], y["win"], y["rank"]) == ("under", .6, .525, 2)
    assert x["price"] is None and x["book"] is None and x["open"] == 55.5


def test_what_still_waited_on_news_is_kept(run):
    go, home = run
    head = lambda: json.loads((home / "nfl/2026-wk16/A.json").read_text())
    go(KICK - hours(6), game())
    assert "waiting" not in head()
    go(KICK - hours(5), game(players=[player("1", .7) | {"waiting": ["report"]}, player("2", .4)], waiting={"home": {"report": True, "players": []}}))
    assert head()["waiting"] == {"1": ["report"]} and len(saved(home)) >= 2
    go(KICK - hours(4), game(waiting={"home": {"report": False, "players": []}}))
    assert head()["waiting"] == {}


def test_prices_give_the_books_chance_and_pushes_are_kept_apart(run, monkeypatch):
    go, home = run
    go(KICK - hours(5), game(players=[player("1", .6, push=.1, price=[-150, 130])]))
    x = saved(home)["prop|1|RECY"]
    assert (x["side"], x["price"], x["other"]) == ("over", -150, 130) and x["book"] == pytest.approx(.5798, abs=1e-3)
    assert x["win"] + x["lose"] == pytest.approx(.9)
    # The book is above the simulator here, so once prices count the bet is the under, at the under's price.
    monkeypatch.setattr(save, "RANK_WITH_PRICES", True)
    go(KICK - hours(4), game(players=[player("1", .55, price=[-150, 130])]))
    x = saved(home)["prop|1|RECY"]
    assert (x["side"], x["price"], x["sim"]) == ("under", 130, .45)


def test_game_bets_use_the_prices_and_count_pushes(run):
    go, home = run
    go(KICK - hours(5), game(), odds={"A": PRICES})
    s, t, w = (saved(home)[k] for k in ("spread", "total", "winner"))
    assert (s["side"], s["team"], s["line"], s["price"]) == ("home", "H", -3, -110) and (s["win"], s["lose"]) == (.5, .3) and s["sim"] == .625
    assert (t["side"], t["line"], t["price"], t["win"]) == ("over", 44.5, -105, .6)
    assert w["win"] + w["lose"] == pytest.approx(.99) and w["team"] == "H"


def test_an_away_spread_shows_the_away_line(run):
    go, home = run
    go(KICK - hours(5), game(), odds={"A": {**PRICES, "spread": -6.5}})
    s = saved(home)["spread"]
    assert (s["side"], s["team"], s["line"], s["win"]) == ("away", "W", 6.5, 1)


def test_without_prices_nothing_is_assumed(run):
    go, home = run
    go(KICK - hours(5), game())
    assert all(saved(home)[k]["price"] is None and saved(home)[k]["book"] is None for k in ("spread", "total", "winner"))


def test_later_runs_replace_the_pick_but_keep_what_was_first_published(run):
    go, home = run
    go(KICK - hours(5), game())
    go(KICK - hours(1), game(as_of=KICK - hours(2), players=[player("1", .3, line=61.5)]))
    x = saved(home)["prop|1|RECY"]
    assert (x["side"], x["line"]) == ("under", 61.5) and x["first"][:3] == [iso(KICK - hours(6)), 58.5, .55]


def test_a_prop_that_is_gone_for_one_run_keeps_its_first_line(run):
    go, home = run
    whole = lambda h, line: game(as_of=KICK - hours(h), players=[player("1", .7, line=line), player("2", .4)])
    go(KICK - hours(5), whole(6, 58.5))
    before = saved(home)["prop|1|RECY"]["first"]
    go(KICK - hours(4), game(as_of=KICK - hours(4.5), players=[player("2", .4)]))
    assert "prop|1|RECY" not in saved(home)
    go(KICK - hours(3), game(as_of=KICK - hours(3.5), players=[player("2", .4)]))
    go(KICK - hours(1), whole(2, 61.5))
    x = saved(home)["prop|1|RECY"]
    assert x["line"] == 61.5 and x["first"] == before
    assert "gone" not in json.loads((home / "nfl/2026-wk16/A.json").read_text())


def test_nothing_changes_after_kickoff(run):
    go, home = run
    go(KICK - hours(1), game())
    files = lambda: {f: f.read_bytes() for f in home.rglob("*.json")}
    before = files()
    go(KICK, game(players=[player("9", .9)]))
    go(KICK + hours(2), game(kickoff=KICK + hours(3), as_of=KICK - hours(1), players=[player("9", .9)]))   # not even if the listed time moves
    assert files()[home / "nfl/2026-wk16/A.json"] == before[home / "nfl/2026-wk16/A.json"]


def test_a_simulation_from_after_kickoff_is_refused(tmp_path):
    with pytest.raises(ValueError, match="before kickoff"):
        save.save_game("nfl", game(as_of=KICK), None, KICK - hours(1), tmp_path, tmp_path)


def test_the_days_list_never_passes_ten_and_locks_started_games(run):
    go, home = run
    crowd = lambda start, base: [player(str(start + i), base - i / 100) for i in range(9)]
    early, late = game("A", players=crowd(0, .9)), game("B", KICK + hours(3), as_of=KICK - hours(6), players=crowd(20, .85))
    go(KICK - hours(1), early, late)
    first = day(home)
    assert len(first) == 10 and [x["rank"] for x in first] == list(range(1, 11))
    assert [x["gap"] for x in first] == sorted((x["gap"] for x in first), reverse=True)
    started = [x for x in first if x["game"] == "A"]
    go(KICK + hours(1), early, game("B", KICK + hours(3), as_of=KICK, players=crowd(40, .99)))
    second = day(home)
    assert [x for x in second if x["game"] == "A"] == started
    assert len(second) == 10 and sorted(x["rank"] for x in second) == list(range(1, 11))
    assert {x["player"] for x in second if x["game"] == "B"} == {str(40 + i) for i in range(10 - len(started))}


def test_one_prop_per_player_and_only_likely_players(run):
    go, home = run
    two = player("1", .7)
    two["stats"]["RUSH"] = {"mean": 5, "line": {"value": 4.5, "over": .6, "push": 0, "raw": .9}}
    go(KICK - hours(5), game(players=[two, player("2", .95, p_play=.4)]))
    assert [(x["player"], x["stat"]) for x in day(home)] == [("1", "RUSH")]
    assert saved(home)["prop|2|RECY"]["rank"] is None   # still saved, not listed


def test_nfl_prices_are_saved_but_change_no_pick_and_no_list(run):
    go, home = run
    make = lambda price, **meta: game(players=[player("1", .55, price=price), player("2", .9, 2.5, stat="REC", price=price), player("3", .4, price=price)], **meta)
    go(KICK - hours(5), make(None))
    bare, before = saved(home), day(home)
    go(KICK - hours(4), make([-150, 130], prices_at="2026-12-27T13:00:00Z"))
    paid, after = saved(home), day(home)
    assert json.loads((home / "nfl/2026-wk16/A.json").read_text())["props_at"] == "2026-12-27T13:00:00Z"
    x = paid["prop|1|RECY"]
    assert (x["side"], x["price"], x["other"]) == ("over", -150, 130) and x["book"] == pytest.approx(.5798, abs=1e-3)
    drop = lambda rows, *keys: [{k: v for k, v in r.items() if k not in keys} for r in rows]
    assert drop(paid.values(), "price", "other", "book") == drop(bare.values(), "price", "other", "book")
    assert drop(after, "price") == drop(before, "price") and [r["price"] for r in after] == [130, -150]


def test_props_the_book_reprices_need_a_price_to_be_listed_once_prices_count(run, monkeypatch):
    monkeypatch.setattr(save, "RANK_WITH_PRICES", True)
    go, home = run
    go(KICK - hours(5), game(players=[player("1", .9, 2.5, stat="REC"), player("2", .9, 1.5, stat="PASSTD"), player("3", .6), player("4", .9, 2.5, stat="REC", price=[-150, 120])]))
    assert [(x["player"], x["stat"]) for x in day(home)] == [("4", "REC"), ("3", "RECY")]
    assert saved(home)["prop|1|REC"]["rank"] is None and saved(home)["prop|1|REC"]["sim"] == .9


def test_only_the_simulated_games_are_rewritten(run):
    go, home = run
    b = game("B")
    go(KICK - hours(5), game(), b)
    before = (home / "nfl/2026-wk16/B.json").read_bytes()
    go(KICK - hours(4), game(), b, only={"A"})
    assert (home / "nfl/2026-wk16/B.json").read_bytes() == before and len(day(home)) == 4


def test_rebuilt_games_are_marked_and_have_no_ranks(tmp_path):
    site = tmp_path / "site"
    (site / "2026-wk16").mkdir(parents=True)
    (site / "2026-wk16/A.json").write_text(json.dumps(game()))
    (site / "2026-wk16/A.updates.json").write_text(json.dumps({"schema": 1, "game": "A", "updates": []}))
    assert save.rebuild("nfl", KICK + hours(5), tmp_path / "picks", site) == 1
    f = json.loads((tmp_path / "picks/nfl/2026-wk16/A.json").read_text())
    assert f["how"] == "rebuilt" and all(x["rank"] is None for x in save.rows_of(f))
    assert save.rebuild("nfl", KICK + hours(6), tmp_path / "picks", site) == 0


@pytest.fixture
def lost(monkeypatch):
    monkeypatch.setattr(save, "FAILED", {})
    return save.FAILED


def test_a_failure_does_not_stop_publishing(tmp_path, capsys, lost):
    (tmp_path / "index.json").write_text("broken")
    assert save.publish("nfl", [], None, tmp_path, tmp_path) == 0 and "::error" in capsys.readouterr().out
    with pytest.raises(SystemExit) as end:
        save.stop_if_lost()
    assert end.value.code == 1


def test_one_bad_game_stops_neither_the_others_nor_the_list(run, tmp_path, monkeypatch, lost):
    go, home = run
    a, b = game("A", players=[player("1", .8)]), game("B", players=[player("2", .7)])
    go(KICK - hours(5), a, b)
    before = (home / "nfl/2026-wk16/A.json").read_text()
    b2 = game("B", players=[player("2", .9), player("3", .6)])
    publish(tmp_path / "site", a, b2)
    (tmp_path / "site/wk/A.json").write_text("broken")
    monkeypatch.setattr(save, "now", lambda: KICK - hours(4))
    put = lambda *names: save.publish("nfl", [{"game": n} for n in names], None, home, tmp_path / "site")
    assert put("A", "B") == 1 and list(lost) == [("nfl", "A")]
    assert (home / "nfl/2026-wk16/A.json").read_text() == before and "prop|3|RECY" in saved(home, "B")
    assert [(x["rank"], x["game"], x["player"]) for x in day(home)] == [(1, "B", "2"), (2, "A", "1"), (3, "B", "3")]          # A keeps a place
    with pytest.raises(SystemExit):
        save.stop_if_lost()
    publish(tmp_path / "site", a, b2)
    put("B")
    assert lost          # A could be read again, but its new picks are still not saved
    assert put("A") == 1 and not lost
    save.stop_if_lost()


def test_by_hand_it_fails_after_saving_the_rest(run, tmp_path):
    go, home = run
    publish(tmp_path / "site", game("A"), game("B"))
    (tmp_path / "site/wk/A.json").unlink()
    with pytest.raises(save.NotSaved, match="A: "):
        save.save("nfl", KICK - hours(5), None, home, tmp_path / "site")
    assert saved(home, "B") and {x["game"] for x in day(home)} == {"B"}


def test_a_broken_list_does_not_stop_the_next_day(run, lost):
    go, home = run
    (home / "nfl/days").mkdir(parents=True)
    (home / "nfl/days/2026-12-27.json").write_text("broken")
    go(KICK - hours(5), game("A"), game("B", kickoff=KICK + hours(24)), failed=lost)
    assert list(lost) == [("nfl", "2026-12-27")] and day(home, "2026-12-28") and saved(home, "A")


def test_reads_espns_odds():
    x = {"items": [{"provider": {"id": "200"}, "spread": 9}, {"provider": {"id": "100"}, "spread": -4.5, "overUnder": 38.5, "overOdds": -104.0, "underOdds": -115.0, "homeTeamOdds": {"moneyLine": -213, "spreadOdds": -102.0}, "awayTeamOdds": {"moneyLine": 178}}]}
    o = save.parse_odds(x)
    assert o == {"spread": -4.5, "total": 38.5, "home_spread": -102, "away_spread": None, "home": -213, "away": 178, "over": -104, "under": -115}
    assert save.parse_odds({"items": []}) is None
