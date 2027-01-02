"""The forward log: what goes in, that it never changes, and what it says at the end."""
import json

import pytest

from openers import log, record, run
from openers.tests.test_openers import NOW, iso, page, prices
from sim.timeutil import utc

BOOKS = [["x", 6.5, -110, -110], ["y", 6.5, -110, -110], ["z", 6.5, -115, -105]]
TIP = NOW + 30 * 3600


def book():
    return {"bets": [], "news": {}}


def saved(league="nba", **more):
    return run.merge(None, {**page(**more), "league": league})


def take(p, looked, now, kept, root):
    run.watch(p, looked, now)
    return run.forward(p, looked, kept, root, now)


def test_an_opener_with_a_corrected_edge_goes_in_once(tmp_path):
    p, kept = saved(), book()
    assert take(p, prices(NOW - 60, BOOKS), NOW, kept, tmp_path)
    [x] = kept["bets"]
    assert (x["group"], x["player"], x["stat"], x["side"], x["line"], x["price"]) == ("A", "7", "PTS", "over", 6.5, -110)
    assert x["corrected_edge"] == p["props"][0]["bet"][9] >= log.OPENER_EDGE and x["at"] == iso(NOW - 60)
    before = json.dumps(kept)
    assert not take(p, prices(NOW + 600, [["x", 9.5, 200, -250]]), NOW + 660, kept, tmp_path) and json.dumps(kept) == before


def test_one_bet_a_player_even_when_another_stat_opens_later(tmp_path):
    x = page()
    x["ours"]["props"].append({**x["ours"]["props"][0], "stat": "REB"})
    p, kept = run.merge(None, x), book()
    take(p, prices(NOW - 60, BOOKS), NOW, kept, tmp_path)
    later = prices(NOW + 600, BOOKS)
    later["players"]["7"]["REB"] = [["x", 5.5, -110, -110]]          # a far bigger edge
    take(p, later, NOW + 660, kept, tmp_path)
    assert [b["stat"] for b in kept["bets"]] == ["PTS"]


def test_a_small_corrected_edge_or_an_early_book_stays_out(tmp_path):
    kept = book()
    take(saved(), prices(NOW - 60, [["x", 9.5, 105, -125]]), NOW, kept, tmp_path)
    take(saved(at=NOW + 60), prices(NOW - 60, BOOKS), NOW, kept, tmp_path)
    assert kept["bets"] == []


def test_nfl_unders(tmp_path):
    x = {**page(), "league": "nfl"}
    base = x["ours"]["props"][0]
    x["ours"]["props"] = [{**base, "stat": s} for s in ("RUSHY", "RECY", "REC")]
    p, kept, look = run.merge(None, x), book(), prices(NOW - 60, [])
    look["players"]["7"] = {"RUSHY": [["x", 13.5, -110, -110]], "RECY": [["x", 14.5, -110, -110]], "REC": [["x", 16.5, -110, -110]]}          # 70, 75 and 85% under
    take(p, look, NOW, kept, tmp_path)
    [b] = kept["bets"]
    assert (b["group"], b["stat"], b["side"]) == ("C", "RECY", "under") and b["chance"] == pytest.approx(.75)


def sim(ran=NOW - 600, minutes=33):
    even = {"from": 0, "n": [0] * 5 + [100] * 10}          # 5 to 14, so 9.5 is the middle
    man = lambda i, side: {"id": i, "name": f"P{i}", "team": side, "stats": {"PTS": even, "REB": even}}
    return {"meta": {"as_of": iso(ran), "home": {"abbr": "AA"}, "away": {"abbr": "BB"}, "versions": {"code": "abc"}, "out": [{"team": "home", "name": "Star", "minutes": minutes}]},
            "players": [man("7", "home"), man("8", "home"), man("9", "away")]}


def news(seen=NOW - 1200, **more):
    return {"id": "n1", "player": "1", "name": "Star", "team": "AA", "from": "questionable", "to": "out", "seen": iso(seen), "at": iso(seen - 300), **more}


def react(why, s=None, kept=None, at=NOW - 60, ran=None):
    look = prices(at, [["x", 6.5, -110, -110], ["y", 6.5, 100, -130]])
    look["players"] |= {"9": look["players"]["7"], "8": {"PTS": [["x", 9.5, -110, -110]]}}
    kept = kept or book()
    kept["bets"] += log.after_news(saved(), s or sim(), [{"at": iso(ran or NOW - 600), "why": why}], look, kept["bets"], kept["news"], .331, "c0de")
    return kept


def test_teammates_overs_after_a_regular_is_ruled_out():
    kept = react([news()])
    [b] = kept["bets"]          # not the man at a fair line, and not the opponent
    assert (b["group"], b["player"], b["side"], b["book"], b["price"], b["news"]["id"]) == ("B", "7", "over", "y", 100, "n1")
    assert b["chance"] == pytest.approx(.8) and b["gain"] == pytest.approx(.6) and b["model"] == "abc" and b["code"] == "c0de"
    assert kept["news"]["G n1"]["bets"] == 1 and kept["news"]["G n1"]["prices"] == 3
    assert len(react([], kept=kept, at=NOW)["bets"]) == 1


@pytest.mark.parametrize("change, s", [
    (news(to="doubtful"), None), (news(**{"from": "reserve"}), None), (news(team="CC"), None),
    (news(), sim(minutes=20)), (news(), sim(ran=NOW)), (news(seen=NOW - 300), None), (news(seen=NOW - 5 * 86400), None)])
def test_other_news_and_runs_from_before_it_do_nothing(change, s):
    kept = react([change], s)
    assert kept == book()


def test_prices_long_after_the_run_are_written_off():
    """A routine run later doesn't make old news new."""
    kept = react([news(seen=NOW - 9000)], sim(ran=NOW - 600), ran=NOW - 8000)
    assert kept["bets"] == [] and kept["news"]["G n1"]["late"] and log.build([], kept["news"])["B"]["news_seen"] == 0


def test_the_last_look_and_the_result_are_filled_in(tmp_path):
    p, kept = saved(), book()
    take(p, prices(NOW - 60, BOOKS), NOW, kept, tmp_path)
    bet = dict(kept["bets"][0])
    for early, line in ((2 * 3600, 5.5), (1800, 8.5), (600, 9.5)):
        look = prices(TIP - early, [["x", line, -110, -110], ["y", line, -110, -110], ["z", line, -110, -110]])
        take(p, look, TIP - early + 60, kept, tmp_path)
        assert (kept["bets"][0]["close"] is None) == (early > 2700)          # two hours out isn't a close
    take(p, prices(TIP + 60, BOOKS), TIP + 120, kept, tmp_path)          # a running game
    [x] = kept["bets"]
    assert x["close"]["ok"] and x["close"]["early"] == 600 and x["close"]["chance"] > .55 and p["props"][0]["worth"] == x["close"]
    assert log.settle(kept["bets"], {("G", "", "TOTAL"): 12, ("G", "7", "PTS"): 12}) and x["result"] == 12 and x["units"] > 0
    assert {k: v for k, v in x.items() if k not in ("close", "result", "units")} == {k: v for k, v in bet.items() if k not in ("close", "result", "units")}
    total = log.build(kept["bets"], kept["news"])["A"]
    assert (total["bets"], total["graded"], total["scored"], total["enough"]) == (1, 1, 1, False) and total["value"] == x["close"]["gain"] and total["value_range"] is None
    p["props"][0]["result"], p["graded"] = 12, True
    [row] = [b for bets in record.ledger([p], kept["bets"]).values() for b in bets]
    row = dict(zip(record.BET, row))
    assert row["group"] == "A" and row["fair_close"] == x["close"]["chance"] and row["close_gain"] == x["close"]["gain"] and row["read_at"] == x["at"] and row["model"] == "m" and .45 < row["fair_open"] < .55


def test_a_man_who_sat_is_void_and_left_out(tmp_path):
    p, kept = saved(), book()
    take(p, prices(NOW - 60, BOOKS), NOW, kept, tmp_path)
    log.settle(kept["bets"], {("G", "", "TOTAL"): 12})
    assert kept["bets"][0]["result"] == "void" and log.build(kept["bets"], {})["A"]["graded"] == 0


def test_a_round_saves_the_log_and_reads_it_back(tmp_path):
    class League:
        make = staticmethod(lambda now, have: [] if have else [page()])
        results = staticmethod(lambda pages: {("G", "", "TOTAL"): 12, ("G", "", "SPREAD"): 5, ("G", "", "ML"): 5, ("G", "7", "PTS"): 12})
    source, out = tmp_path / "prices/nba", tmp_path / "out"
    source.mkdir(parents=True)
    (source / "1.json").write_text(json.dumps(prices(NOW - 60, BOOKS)))
    run.once("nba", League, tmp_path / "prices", out, NOW, root=tmp_path)
    assert len(json.loads((out / "nba/log.json").read_text())["bets"]) == 1
    run.once("nba", League, tmp_path / "prices", out, NOW + 60, root=tmp_path)
    run.once("nba", League, tmp_path / "prices", out, TIP + 4 * 3600, root=tmp_path)
    [x] = json.loads((out / "nba/log.json").read_text())["bets"]
    assert x["result"] == 12 and json.loads((out / "nba/record.json").read_text())["log"]["A"]["graded"] == 1
    # The league takes points away the next day. Without RECHECK nothing looks again, and with it only once a day.
    points = {("G", "", "TOTAL"): 12, ("G", "", "SPREAD"): 5, ("G", "", "ML"): 5, ("G", "7", "PTS"): 1}
    League.results = staticmethod(lambda pages: points)
    read = lambda: (json.loads((out / "nba/log.json").read_text())["bets"][0], json.loads((out / "nba/games/G.json").read_text())["props"][0]["result"])
    assert run.once("nba", League, tmp_path / "prices", out, TIP + 30 * 3600, root=tmp_path) == 0
    League.RECHECK = 3 * 86400
    assert run.once("nba", League, tmp_path / "prices", out, TIP + 20 * 3600, root=tmp_path) == 0 and read()[1] == 12
    run.once("nba", League, tmp_path / "prices", out, TIP + 30 * 3600, root=tmp_path)
    assert read()[0]["result"] == 1 and read()[0]["units"] == -1 and read()[1] == 1
    assert run.once("nba", League, tmp_path / "prices", out, TIP + 80 * 3600, root=tmp_path) == 0          # too late


def test_a_routine_run_after_old_news_adds_nothing(tmp_path):
    """Ruled out two days ago and simulated then; today's planned run and fresh prices are not a first look."""
    games = tmp_path / "data/sim-nba/games"
    games.mkdir(parents=True)
    write = lambda seen, ran: (games / "G.updates.json").write_text(json.dumps({"updates": [{"at": iso(ran), "why": [news(seen=seen)]}]}))
    (games / "G.json").write_text(json.dumps(sim()))
    look = prices(NOW - 60, [["x", 9.5, 150, -190]])          # +25% by the simulator, nothing in it for our opener's own bet
    p, kept = saved(at=NOW), book()
    write(NOW - 40 * 3600, NOW - 39 * 3600)
    run.forward(p, look, kept, tmp_path, NOW)
    assert kept["bets"] == [] and kept["news"]["G n1"]["late"]
    kept = book()
    write(NOW - 1200, NOW - 600)
    assert run.forward(p, look, kept, tmp_path, NOW) and [b["group"] for b in kept["bets"]] == ["B"]


def ten(saved, **more):
    row = {"rank": 3, "id": "prop|7|PTS", "game": "G", "as_of": iso(saved - 60), "player": "7", "name": "A Player", "team": "AA", "stat": "PTS", "over": False, "line": 8.5, "price": -110, "sim": .7, "book": .5, "win": .54, "lose": .46}
    return {"saved": iso(saved), "rows": [{**row, **more}]}


LISTED = utc(log.LIST_START).timestamp() + 3600


def look(picks, rows, at=LISTED + 60, listed=None, **more):
    return log.daily(saved(kickoff=LISTED + 9 * 3600), picks, prices(at, rows, **more), {} if listed is None else listed, "c0de")


def test_a_listed_prop_goes_in_once_at_the_best_us_price_for_its_line():
    listed, rows = {}, [["draftkings", 8.5, -110, -110], ["fanduel", 8.5, -120, 100], ["pinnacle", 8.5, -130, 115], ["betmgm", 9.5, -110, 120]]
    [x] = look(ten(LISTED), rows, listed=listed)
    assert (x["group"], x["side"], x["line"], x["book"], x["price"]) == ("D", "under", 8.5, "fanduel", 100)
    assert x["chance"] == .7 and x["corrected"] == .54 and x["gain"] == pytest.approx(.4) and x["fair"] == pytest.approx(.5 / (.5 + 120 / 220), abs=1e-4) and x["listed"]["rank"] == 3
    assert look(ten(LISTED + 600, line=9.5), rows, LISTED + 900, listed) == []          # the same man again, at another line
    total = log.build([x], {}, listed)["D"]
    assert (total["bets"], total["listed"], total["no_price"]) == (1, 1, 0)


def test_a_push_on_a_listed_whole_line_is_counted_once():
    [x] = look(ten(LISTED, line=9, win=.486, lose=.414), [["draftkings", 9, -110, 100]])
    assert x["corrected"] == pytest.approx(.54) and x["gain"] == pytest.approx(.9 * .4, abs=1e-3)


def test_a_listed_line_no_us_book_has_is_written_off_but_a_missing_stat_waits():
    listed = {}
    assert look(ten(LISTED), [["pinnacle", 8.5, -110, -110]], listed=listed) == [] and listed == {}
    assert look(ten(LISTED), [["draftkings", 9.5, -110, -110]], listed=listed) == []
    assert look(ten(LISTED), [["draftkings", 8.5, -110, -110]], LISTED + 900, listed) == [] and log.build([], {}, listed)["D"]["no_price"] == 1


def test_prices_from_before_the_list_or_the_start_dont_count():
    rows = [["draftkings", 8.5, -110, -110]]
    assert look(ten(LISTED), rows, LISTED - 60) == [] and look(ten(LISTED - 7200), rows, LISTED - 3700) == [] and look(ten(LISTED, game="H"), rows) == []


def test_the_run_reads_the_days_list_and_follows_it(tmp_path):
    tip = LISTED + 9 * 3600
    p, kept = saved(kickoff=tip), {"bets": [], "news": {}}          # a log from before group D
    days = tmp_path / "data/picks/nba/days"
    days.mkdir(parents=True)
    (days / f"{record.day(p)}.json").write_text(json.dumps(ten(LISTED)))
    books = [["draftkings", 8.5, -110, -110], ["fanduel", 8.5, -110, -110], ["betmgm", 8.5, -110, -110]]
    assert run.forward(p, prices(LISTED + 60, books, tip), kept, tmp_path, LISTED + 90)
    assert not run.forward(p, prices(LISTED + 400, books, tip), kept, tmp_path, LISTED + 430)
    assert run.forward(p, prices(tip - 600, [[b, 7.5, -110, -110] for b, *_ in books], tip), kept, tmp_path, tip - 570)
    log.settle(kept["bets"], {("G", "", "TOTAL"): 12, ("G", "7", "PTS"): 12})
    [x] = kept["bets"]
    assert x["close"]["ok"] and x["close"]["gain"] > -.05 and x["units"] == -1 and log.build(kept["bets"], {}, kept["listed"])["D"]["scored"] == 1


FLAGS = utc(log.FLAG_START).timestamp() + 3600


def saved_picks(at=FLAGS, how="live", **more):
    row = {"kind": "prop", "player": "7", "name": "A Player", "team": "AA", "stat": "PTS", "side": "under", "line": 8.5, "sim": .6, "win": .52, "lose": .48, **more}
    return {"how": how, "as_of": iso(at - 60), "saved": iso(at), "model": {"code": "m1"}, "columns": list(row), "rows": [list(row.values())]}


def flag(picks, rows, at=FLAGS + 60, kept=(), tip=FLAGS + 9 * 3600):
    return log.flagged(saved(kickoff=tip), picks, prices(at, rows), kept, "c0de")


def test_a_bet_goes_in_when_the_best_us_price_first_makes_it_big_enough():
    short, long = [["draftkings", 8.5, -110, -130], ["pinnacle", 8.5, -130, 115], ["betmgm", 9.5, -110, 120]], [["draftkings", 8.5, -110, -130], ["fanduel", 8.5, -120, 100]]
    assert flag(saved_picks(), short) == []          # 3 points at -130. A book that isn't in the US, or has another line, doesn't count
    [x] = flag(saved_picks(), long)
    assert (x["group"], x["side"], x["line"], x["book"], x["price"], x["edge"], x["model"]) == ("H", "under", 8.5, "fanduel", 100, .1, "m1") and x["gain"] == pytest.approx(.2)
    assert flag(saved_picks(line=9.5), [["draftkings", 9.5, -110, 100]], kept=[x]) == []          # once a player and stat
    assert len(flag(saved_picks(stat="REB"), long, kept=[x])) == 0 and len(flag(saved_picks(player="8"), long, kept=[x])) == 0          # nothing on sale


def test_what_group_h_leaves_out():
    rows = [["fanduel", 8.5, -120, 100]]
    assert flag(saved_picks(how="rebuilt"), rows) == [] and flag(saved_picks(at=FLAGS + 90), rows) == [] and flag(saved_picks(), rows, at=FLAGS + 9 * 3600) == []
    assert flag(saved_picks(at=FLAGS - 7000), rows, at=FLAGS - 6000, tip=FLAGS - 3700) == []          # a game from before the start
    assert flag(saved_picks(kind="double_double"), rows) == [] and flag(saved_picks(sim=None), rows) == []


def test_the_run_follows_flagged_bets_and_splits_them_up(tmp_path):
    tip = FLAGS + 9 * 3600
    p, kept = saved(kickoff=tip), {"bets": [], "news": {}}
    week = tmp_path / "data/picks/nba/2027-wk11"
    week.mkdir(parents=True)
    (week / "G.json").write_text(json.dumps(saved_picks()))
    books = [["draftkings", 8.5, -120, 100], ["fanduel", 8.5, -120, 100], ["betmgm", 8.5, -120, 100]]
    assert run.forward(p, prices(FLAGS + 60, books, tip), kept, tmp_path, FLAGS + 90)
    assert run.forward(p, prices(tip - 600, [[b, 7.5, -110, -110] for b, *_ in books], tip), kept, tmp_path, tip - 570)
    log.settle(kept["bets"], {("G", "", "TOTAL"): 12, ("G", "7", "PTS"): 6})
    total = log.build(kept["bets"], {})["H"]
    assert (total["bets"], total["scored"], total["beat"], total["enough"], total["look"]) == (1, 1, 1, False, None) and total["value"] > 0
    waiting = [dict(x, result=None, units=None) for x in kept["bets"] if x["group"] == "H"]  # a final price but no result yet
    assert log.build(kept["bets"] + waiting, {})["H"]["beat"] == 1
    assert [b[1]["bets"] for b in total["bands"]] == [0, 1, 0] and total["days"] == [[record.day(p), {"bets": 1, "scored": 1, "value": total["value"], "beat": 1, "graded": 1, "units": 1.0}]]


def test_a_flagged_bet_says_whether_its_projection_still_waited_on_news():
    rows = [["fanduel", 8.5, -120, 100]]
    look = lambda **head: flag({**saved_picks(), **head}, rows)
    [old], [settled], [waits] = look(), look(waiting={"8": ["own"]}), look(waiting={"7": ["report", "teammate"]})
    assert (old["waiting"], settled["waiting"], waits["waiting"]) == (None, [], ["report", "teammate"])
    split = log.split_up([old, settled, waits, waits])
    assert (split["settled"]["bets"], split["waiting"]["bets"]) == (1, 2)


def test_the_one_answer_stays_as_it_was():
    bet = lambda g, gain, result=1: {"group": "H", "game": str(g), "close": {"ok": True, "gain": gain}, "result": result, "units": 1}
    slow = [bet(500, -.9, None) for _ in range(20)]          # flagged first, settled last
    some = [bet(g, .02 + .001 * (g % 3)) for g in range(100) for _ in range(10)]
    kept = {"bets": slow + some[:-10], "news": {}}
    assert not log.judge(kept, "a") and "judged" not in kept          # 99 games
    kept["bets"] += some[-10:]
    assert log.judge(kept, "b")
    answer = json.loads(json.dumps(kept["judged"]))
    assert answer["beats"] and (answer["at"], answer["bets"], answer["games"]) == ("b", 1000, 100)
    for x in slow:
        x["result"] = 1
    some[0]["close"]["gain"] = -5
    kept["bets"] += [bet(200, -.9)] * 50
    assert not log.judge(kept, "c") and kept["judged"] == answer
    assert "look" not in log.split_up([]) and log.build([], {}, None, answer)["H"]["look"] == answer and log.build([], {})["H"]["look"] is None


def test_the_answer_is_kept_in_the_saved_log(tmp_path, monkeypatch):
    class module:
        make = staticmethod(lambda at, pages: [])
    (tmp_path / "out" / "nba").mkdir(parents=True)
    path, said = tmp_path / "out" / "nba" / "log.json", {"at": "b", "bets": 1000, "games": 100, "value": .02, "value_range": [.01, .03], "beats": True}
    path.write_text(json.dumps({"schema": 1, "bets": [], "news": {}, "closing": {"g": {}}, "judged": said}))
    run.once("nba", module, tmp_path / "prices", tmp_path / "out", NOW, results=False, root=tmp_path)
    assert json.loads(path.read_text())["judged"] == said
    assert json.loads((tmp_path / "out" / "nba" / "record.json").read_text())["log"]["H"]["look"] == said


WEEK_18 = utc(log.WEEK_18).timestamp() + 3600


def catch_page(over=.35, line=3.5):
    x = {**page(kickoff=WEEK_18 + 90 * 3600, at=WEEK_18 - 7200), "league": "nfl"}
    base = x["ours"]["props"][0]
    x["ours"]["props"] = [{**base, "stat": "REC", "line": line, "over": over, "ladder": [[line - 1, over + .2], [line, over], [line + 1, over - .2]]}]
    return run.merge(None, x)


def catch_look(at, rows):
    return {**prices(at, []), "kickoff": iso(WEEK_18 + 90 * 3600), "players": {"7": {"REC": rows}}}


def test_catches_unders_go_in_at_the_first_draftkings_price(tmp_path):
    p, kept = catch_page(), book()
    take(p, catch_look(WEEK_18, [["fanduel", 3.5, -110, -110]]), WEEK_18 + 30, kept, tmp_path)
    assert not [b for b in kept["bets"] if b["group"] == "F"]          # DraftKings isn't up yet
    take(p, catch_look(WEEK_18 + 600, [["draftkings", 3.5, 110, -140], ["fanduel", 3.5, 100, -120], ["betmgm", 4.5, -120, -110]]), WEEK_18 + 630, kept, tmp_path)
    [b] = [b for b in kept["bets"] if b["group"] == "F"]
    assert (b["side"], b["line"], b["book"], b["price"], b["chance"]) == ("under", 3.5, "draftkings", -140, pytest.approx(.65)) and b["best"][1] in (-120, -140)
    take(p, catch_look(WEEK_18 + 1200, [["draftkings", 3.5, 150, -190]]), WEEK_18 + 1230, kept, tmp_path)
    assert len([b for b in kept["bets"] if b["group"] == "F"]) == 1
    log.settle(kept["bets"], {("G", "", "TOTAL"): 40, ("G", "7", "REC"): 3})
    assert log.build(kept["bets"], {})["F"]["graded"] == 1 and b["units"] == pytest.approx(100 / 140, abs=1e-3)


@pytest.mark.parametrize("over, line", [(.41, 3.5), (.3, .5)])
def test_other_catches_stay_out(tmp_path, over, line):
    p, kept = catch_page(over, line), book()
    take(p, catch_look(WEEK_18, [["draftkings", line, -110, -110]]), WEEK_18 + 30, kept, tmp_path)
    assert not [b for b in kept["bets"] if b["group"] == "F"]


def wind(kickoff, blows=20.0, roof="outdoor", age=3):
    return {"meta": {"roof": roof, "weather": {"wind_kmh": blows, "at": iso(kickoff - (20 + age) * 3600)}}}


def test_the_under_on_a_windy_game_goes_in_once_a_day_ahead():
    kickoff = WEEK_18 + 90 * 3600
    p = catch_page()
    look = lambda hours: {**catch_look(kickoff - hours * 3600, []), "game": {"TOTAL": [["draftkings", 41.5, -110, -110], ["fanduel", 42.5, -108, -112], ["betmgm", 42.5, -115, -105], ["pinnacle", 43.5, -110, -110]]}}
    [b] = log.windy(p, wind(kickoff), look(20), [], "c0de")
    assert (b["group"], b["side"], b["line"], b["book"], b["price"], b["wind"]) == ("G", "under", 42.5, "betmgm", -105, 20.0)
    assert log.windy(p, wind(kickoff), look(19), [b], "c0de") == [] and log.windy(p, wind(kickoff), look(30), [], "c0de") == [] == log.windy(p, wind(kickoff), look(17), [], "c0de")
    for s in (wind(kickoff, 15), wind(kickoff, roof="retractable"), wind(kickoff, age=10), {"meta": {"roof": "dome"}}):
        assert log.windy(p, s, look(20), [], "c0de") == []
    assert log.settle([b], {("G", "", "TOTAL"): 40}) and b["units"] == pytest.approx(100 / 105, abs=1e-3)
    assert log.build([b], {})["G"]["graded"] == 1 and not log.follow([b], p, look(.2))
