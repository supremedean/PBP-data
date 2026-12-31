"""What reaches the site: chances that match the price, sensible files, and runs at the right times."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from nba import export, feed, health, live, record, sample

AT = datetime(2027, 1, 9, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def files():
    return sample.files(1500)


def total(d):
    return sum(d["n"])


def test_files_are_complete(files):
    for main, row, _, past in files:
        assert not live.problems(main)
        assert len(json.dumps(main)) < 300_000
        assert main["win"]["home"] + main["win"]["away"] == pytest.approx(1, abs=2e-4)
        assert sum(map(sum, main["joint"]["n"])) == main["meta"]["sims"]
        for p in main["players"]:
            sizes = {total(d) for d in p["stats"].values()}
            assert len(sizes) == 1 and sizes.pop() == pytest.approx(p["p_play"] * main["meta"]["sims"], abs=1.5)
        assert past["props"]


def test_games_land_on_the_line(files):
    for main, *_ in files:
        m = main["meta"]["market"]
        assert main["margin"]["mean"] == pytest.approx(m["home_by"], abs=1.5) and main["total"]["mean"] == pytest.approx(m["total"], abs=2)


def test_steps_add_up_to_the_projection(files):
    for main, *_ in files:
        f = main["factors"]
        assert sum(f["margin"]) == pytest.approx(main["margin"]["mean"], abs=.05) and sum(f["total"]) == pytest.approx(main["total"]["mean"], abs=.05)
        stats = {p["id"]: p["stats"] for p in main["players"]}
        for pid, moves in f["players"].items():
            for s, v in moves.items():
                assert sum(v) == pytest.approx(stats[pid][s]["mean"], abs=.05), (pid, s)


def test_chances_sit_between_the_price_and_the_simulator(files):
    seen = 0
    for main, *_ in files:
        for p in main["players"]:
            for d in p["stats"].values():
                x = d.get("line")
                if x:
                    shown, low, high = x["over"] / (1 - x["push"]), *sorted((x["raw"], x["book_over"]))
                    assert low - .03 <= shown <= high + .03
                    assert abs(shown - x["book_over"]) <= abs(shown - x["raw"]) + .06
                    seen += 1
    assert seen > 30


def test_lineups_and_doubts_reach_the_file(files):
    first, second = files[0][0], files[1][0]
    assert first["meta"]["lineups"] and not second["meta"]["lineups"]
    assert all("starter" in p["reasons"][0] or "starting five" in p["reasons"][0] for p in first["players"])
    doubt = [p for p in second["players"] if p["status"]]
    assert len(doubt) == 2 and all(p["p_play"] == pytest.approx(.6, abs=.06) for p in doubt)
    assert [o["name"] for o in first["meta"]["out"]] == ["Player B6", "Player A6"]


def test_what_a_projection_still_waits_for(files):
    first, second = files[0][0], files[1][0]
    assert first["meta"]["waiting"] == {w: {"report": False, "players": []} for w in ("home", "away")} and not any("waiting" in p for p in first["players"])
    open_ = second["meta"]["waiting"]
    assert open_["home"]["report"] and not open_["away"]["report"]
    assert all("report" in p["waiting"] for p in second["players"] if p["team"] == "home")
    [name] = [p["name"] for p in open_["away"]["players"]]
    away = {p["name"]: p.get("waiting") for p in second["players"] if p["team"] == "away"}
    assert away.pop(name) == ["own"] and set(map(tuple, away.values())) == {("teammate",)}


def test_waiting_by_chance_and_minutes():
    def ask(told=True, lineups=False, minutes=None, **chance):
        rows = [{"player": i, "name": n} for i, n in enumerate(chance)]
        feats = [{"first": 1.} if lineups else {} for _ in rows]
        facts = {i: {"chance": c} for i, c in enumerate(chance.values())}
        sides = [(1, rows, feats), (2, [{"player": 9, "name": "Z"}], [{"first": 1.} if lineups else {}])]
        return export.waiting(sides, facts | {9: {"chance": 1.}}, {"home": told, "away": True}, {i: 30 for i in facts} | {9: 30} | (minutes or {}))[1]
    assert ask(A=1., B=.9) == {}                                      # probable is as good as sure
    assert ask(A=1., B=.55) == {0: ["teammate"], 1: ["own"]} and ask(A=1., B=.55, minutes={1: 10}) == {1: ["own"]}
    assert ask(A=1., B=.05) == {1: ["own"]}                           # his teammates already count him as out
    assert ask(told=False, A=1.) == {0: ["report"]} and ask(told=False, lineups=True, A=1., B=.55) == {}


def test_book_chances():
    line, book, alts = export.book_line({"line": 20.5, "open": 19.5, "over": -110, "under": -110, "alts": [[20, -150], [25, 200]]}, "now")
    assert line["value"] == 20.5 and book == .5 and alts == [(19.5, -150), (24.5, 200)]
    line, book, _ = export.book_line({"line": None, "over": None, "under": None, "alts": [[5, -400], [8, 110]]}, "now")
    assert line["value"] == 7.5 and line["price"] == [110, None] and .42 < book < .48
    assert export.book_line({"line": None, "alts": []}, "now")[0] is None


# ---- when runs happen

def game(i, tip, spread=-3.):
    return {"game_id": i, "tip": tip, "spread": spread}


def done(i, tip, as_of, lineups=False):
    return {"games": [{"espn": str(i), "game": f"nba-{i}", "kickoff": live.iso(tip), "as_of": live.iso(as_of), "lineups": lineups}]}


NONE = {"games": []}


def test_a_game_waits_for_its_line():
    g = game(1, AT + timedelta(hours=9))
    assert [j.kind for j in live.due([g], NONE, AT, None)] == ["planned"]
    assert live.due([game(1, g["tip"], None)], NONE, AT, None) == []
    assert live.due([g], done(1, g["tip"], AT - timedelta(minutes=10)), AT, None) == []
    assert live.due([g], done(1, g["tip"], AT - timedelta(hours=6)), AT, None)  # the 10-hour run came since


def test_a_fix_runs_every_game_made_before_it_once_more(monkeypatch):
    g = game(1, AT + timedelta(hours=8))
    old, new = (done(1, g["tip"], AT - timedelta(minutes=m)) for m in (30, 5))
    monkeypatch.setattr(live, "REDO", AT - timedelta(minutes=10))
    assert [j.kind for j in live.due([g], old, AT, None)] == ["redo"]
    assert live.due([g], new, AT, None) == []
    assert live.due([game(1, AT + timedelta(minutes=3))], old, AT, None) == []  # too close to the tip
    monkeypatch.setattr(live, "REDO", AT + timedelta(minutes=10))
    assert live.due([g], old, AT, None) == []  # the fix isn't live yet


def test_lineups_start_the_last_run_once():
    tip = AT + timedelta(minutes=25)
    g, old = game(1, tip), done(1, tip, AT - timedelta(hours=1))
    assert [j.kind for j in live.due([g], old, AT, lambda g: True)] == ["lineups"]
    assert live.due([g], old, AT, lambda g: False) == []
    assert [j.kind for j in live.due([g], old, tip - timedelta(minutes=10), lambda g: False)] == ["late"]
    assert live.due([g], done(1, tip, AT, True), AT, lambda g: True) == []
    assert live.due([g], old, tip - timedelta(minutes=3), lambda g: True) == []


def test_a_run_stays_for_lineups_and_then_ends():
    clock, tip, index, kinds = [AT], AT + timedelta(hours=2), {"games": []}, []

    def work(jobs):
        kinds.extend(j.kind for j in jobs)
        index["games"] = done(1, tip, clock[0], jobs[0].kind == "lineups")["games"]
        return index["games"]

    def sleep(s):
        clock[0] += timedelta(seconds=s)

    out = tip - timedelta(minutes=27)
    assert live.loop(320, work, lambda at: ([game(1, tip)], index), lambda g: clock[0] >= out, lambda: clock[0], sleep) is False
    assert kinds == ["planned", "lineups"] and out <= clock[0] < tip - timedelta(minutes=15)


def test_a_waiting_run_answers_news_in_seconds_and_a_second_change_when_it_may():
    tip, clock, runs, asked = AT + timedelta(hours=5), [AT], [], []
    index = done(1, tip, AT - timedelta(hours=1))
    told = [AT + timedelta(minutes=3, seconds=4), AT + timedelta(minutes=7)]

    def work(jobs):
        runs.append(clock[0] - AT)
        index["games"] = done(1, tip, clock[0])["games"]
        clock[0] += timedelta(seconds=40)
        return index["games"]

    def news(at):      # as news.changes.pending: only what is newer than the projection, and never within SPACING of it
        asked[:] = [t for t in told if t <= at]
        made = live.utc(index["games"][0]["as_of"])
        new = [t for t in told if made < t <= at]
        return {"1": [{"seen": live.iso(t)} for t in new]} if new and at - made >= live.changes.SPACING else {}

    def sleep(s):
        clock[0] += timedelta(seconds=s)
    live.loop(320, work, lambda at: ([game(1, tip)], index), lambda g: False, lambda: clock[0], sleep, news=news, arrived=lambda: any(t <= clock[0] and t not in asked for t in told))
    assert timedelta(0) <= runs[0] - (told[0] - AT) <= live.changes.POLL
    assert runs[1:2] == [runs[0] + live.changes.SPACING]


def test_a_failing_game_is_not_tried_forever():
    tries = []
    live.loop(0, lambda jobs: tries.append(1) or [], lambda at: ([game(1, AT + timedelta(hours=9))], NONE), lambda g: False, lambda: AT, lambda s: None)
    assert len(tries) <= 2


def test_new_code_hands_over_to_a_fresh_run():
    versions, work = iter(["a", "b"]), []
    assert live.loop(320, work.append, lambda at: ([game(1, AT + timedelta(hours=9))], NONE), None, lambda: AT, None, lambda: next(versions)) is True
    assert work == []


def test_nothing_is_published_after_the_tip(tmp_path, files):
    main, row, replay, past = files[0]
    live.save(tmp_path / "raw", main, row, replay, past)
    live.take([row], tmp_path / "raw", tmp_path / "site", live.utc(row["kickoff"]) + timedelta(minutes=1))
    assert live.read_index(tmp_path / "site")["games"] == []
    live.take([row], tmp_path / "raw", tmp_path / "site", live.utc(row["kickoff"]) - timedelta(minutes=9))
    assert (tmp_path / "site" / row["file"]).exists()
    live.take([], tmp_path / "raw", tmp_path / "site", live.utc(row["kickoff"]) + timedelta(days=4))
    index, day = live.read_index(tmp_path / "site"), live.lists.group(row)
    assert index["games"] == [] and index["past"] == {day: [row["game"]]} and (tmp_path / "site" / "lists" / f"{day}.json").exists()
    assert (tmp_path / "site" / row["file"]).exists() and not (tmp_path / "site" / row["replay"]).exists() and (tmp_path / "site" / "past" / "900.json").exists()


# ---- who is available

def test_injury_reports_decide_who_is_available(monkeypatch):
    names = {i: (f"P{i}", "G") for i in range(1, 12)}
    monkeypatch.setattr(feed, "squad", lambda t: names)
    monkeypatch.setattr(feed, "sheet", lambda g, t: (set(range(1, 11)), set()))
    hurt = {1: ("Out", "Left Knee", "2027-03-01"), 2: ("Day-To-Day", "Back", None), 3: ("Day-To-Day", "Back", None), 4: ("Out", "Foot", "2027-01-05")}
    lines = {(p, "PTS"): {} for p in (2, 5, 6, 7, 8)}
    rows, facts, out = feed.available({"game_id": 1, "tip": AT}, 9, hurt, lines)
    assert {o["player"] for o in out} == {1}          # 11 was signed after ESPN wrote this game's roster, which isn't final yet
    assert 11 in facts
    assert facts[2]["chance"] == feed.LISTED and facts[3]["chance"] == feed.UNLISTED and facts[4]["chance"] == feed.DUE and facts[5]["chance"] == 1
    assert facts[2]["status"] == "Day-To-Day (back)" and "first" not in facts[2]
    monkeypatch.setattr(feed, "sheet", lambda g, t: (set(range(2, 11)), {2, 5, 6, 7, 8}))
    _, facts, out = feed.available({"game_id": 1, "tip": AT}, 9, hurt, lines)
    assert {o["player"] for o in out} == {1, 11}          # with the starters marked it is final, and whoever isn't on it sits
    assert facts[2] == {"chance": 1., "status": None, "first": 1.} and facts[9]["first"] == 0


@pytest.mark.parametrize("text, want", [
    ("Embiid (ankle) is listed as questionable for Sunday's game versus the Clippers.", ("questionable", "2026-12-27")),
    ("LeVert (knee) is probable for Sunday\u2019s game against Orlando.", ("probable", "2026-12-27")),
    ("Wembanyama (ankle) is listed as doubtful for Sunday's game, Matthew Tynan reports.", ("doubtful", "2026-12-27")),
    ("Dieng, who was listed as questionable, won't play Monday versus the Magic.", ("out", "2026-12-28")),
    ("Jaquez (ankle) has been ruled out for Saturday's game.", ("out", "2026-12-26")),
    ("Smith (hip), who was listed as questionable, will play Sunday.", None), ("Smith was upgraded from doubtful and is available for Sunday's game.", None),
    ("Smith hasn't been ruled out for Sunday's game.", None), ("Smith was questionable but has been ruled out for Sunday's game.", ("out", "2026-12-27")),
    ("Jackson underwent a procedure Wednesday to repair his foot.", None), ("Collins (ankle) won't return to Saturday's game.", None), (None, None)])
def test_a_note_says_which_game_it_is_about(text, want):
    assert feed.said(text, "2026-12-27T02:16Z") == want          # still Saturday evening in the East


def test_a_note_after_midnight_is_about_the_game_just_played():
    assert feed.said("Garland (ankle) is listed as out for Saturday's game versus Memphis.", "2026-12-27T06:01Z") == ("out", "2026-12-26")
    assert feed.said("He is questionable for Friday's game.", "2026-12-27T17:00Z") == ("questionable", "2027-01-01")


def test_the_note_about_this_game_beats_the_general_status(monkeypatch):
    names, tip = {i: (f"P{i}", "G") for i in range(1, 12)}, AT.astimezone(feed.EASTERN).date().isoformat()
    monkeypatch.setattr(feed, "squad", lambda t: names)
    monkeypatch.setattr(feed, "sheet", lambda g, t: (set(), set()))
    later = "2027-03-01"
    hurt = {1: ("Out", "Ankle", later, ("questionable", tip)), 2: ("Out", "Knee", None, ("probable", tip)), 3: ("Day-To-Day", "Ankle", tip, ("doubtful", tip)),
            4: ("Day-To-Day", "Back", tip, ("out", tip)), 5: ("Out", "Hip", later, ("questionable", "2020-01-01")), 6: ("Out", "Hip", later, None)}
    rows, facts, out = feed.available({"game_id": 1, "tip": AT}, 9, hurt, {})
    assert {o["player"] for o in out} == {4, 5, 6}
    assert [facts[p]["chance"] for p in (1, 2, 3)] == [feed.CHANCE[k] for k in ("questionable", "probable", "doubtful")] and facts[1]["status"] == "Questionable (ankle)"


def test_injury_reports_are_kept_and_compared_with_who_played(tmp_path, files):
    hurt = {1: ("Out", "Left Knee", "2027-03-01"), 2: ("Day-To-Day", "Back", None), 99: ("Out", "Foot", None)}
    lines = {(p, "PTS"): {} for p in (2, 5, 6, 7, 8)}
    seen = health.seen(set(range(1, 11)), hurt, {2: {"chance": .85}}, lines, "t")
    assert seen == {"1": ["t", "Out", "Left Knee", "2027-03-01", 0, 0.], "2": ["t", "Day-To-Day", "Back", None, 1, .85]}
    assert health.seen({1, 2}, hurt, {2: {"chance": .6}}, {(2, "PTS"): {}}, "t")["2"][4:] == [None, .6]

    main, row, replay, past = files[0]
    tip = live.utc(row["kickoff"])
    ago = lambda hours: live.iso(tip - timedelta(hours=hours))

    def publish(hours, reports):
        live.save(tmp_path / "raw", main, row, replay, past | {"as_of": ago(hours), "health": {p: [ago(hours), *v] for p, v in reports.items()}})
        live.take([row], tmp_path / "raw", tmp_path, tip - timedelta(hours=hours))
        return json.loads((tmp_path / "past" / f"{row['espn']}.json").read_text())["health"]

    day, out = ["Day-To-Day", "Back", None, 1, .85], ["Out", "Back", None, 0, 0.]
    publish(36, {"2": day, "3": day})
    assert publish(10, {"2": day, "3": day}) == {"2": [[ago(36), *day]], "3": [[ago(36), *day]]}  # nothing changed
    kept = publish(3, {"2": out})
    assert kept == {"2": [[ago(36), *day], [ago(3), *out]], "3": [[ago(36), *day], [ago(3), None, "", None, None, None]]}
    assert publish(.3, {"3": day})["3"][-1] == [ago(.3), *day]
    # The newest report from two hours before the tip counts, and a player off the list by then doesn't.
    assert health.cases(tmp_path, {int(row["espn"]): {2: 20.}}) == [("Out", 0, 0., True)]
    assert health.cases(tmp_path, {}) == []
    due = json.loads((tmp_path / "past" / f"{row['espn']}.json").read_text()) | {"health": {"4": [[ago(3), "Out", "Back", None, 1, .85]]}}
    (tmp_path / "past" / f"{row['espn']}.json").write_text(json.dumps(due))
    assert health.cases(tmp_path, {int(row["espn"]): {2: 20.}}) == [("Out, due back", 1, .85, False)]
    assert health.table([("Out", 0, 0., False), ("Day-To-Day", 1, .85, True), ("Day-To-Day", 1, .85, False)]) == [("Day-To-Day", 1, 2, .85, .5), ("Out", 0, 1, 0., 0.)]


# ---- the track record

def test_a_finished_game_is_graded_once(tmp_path, files):
    main, row, replay, past = files[0]
    live.save(tmp_path / "raw", main, row, replay, past)
    live.take([row], tmp_path / "raw", tmp_path, live.utc(row["kickoff"]) - timedelta(minutes=9))
    real = {int(p["id"]): {s: 6 for s in record.STATS} for p in main["players"][:3]}
    old = {(900, p["name"], s, d["line"]["value"]): .5 for p in main["players"] for s, d in p["stats"].items() if d.get("line")}
    got = record.grade_live(tmp_path, {}, {900: ((110, 100), real)}, old)["900"]
    n = sum(1 for p in main["players"][:3] for s, d in p["stats"].items() if s in record.STATS and d.get("line") and d["line"]["price"][1] is not None)
    assert got["props"]["all"]["n"] == n > 0 and got["props"]["all"]["old"] == pytest.approx(n / 4)
    assert record.grade_live(tmp_path, {"900": got}, {900: ((110, 100), real)}, old) == {}
    # A stat correction grades it again, unless the older model has no lines for the game any more.
    fixed = {**real, int(main["players"][0]["id"]): {s: 60 for s in record.STATS}}
    again = record.grade_live(tmp_path, {"900": got}, {900: ((110, 100), fixed)}, old)["900"]
    assert again["props"]["all"]["n"] == n and again["props"] != got["props"] and again["games"] == got["games"]
    assert record.grade_live(tmp_path, {"900": got}, {900: ((110, 100), fixed)}, {}) == {}
    page = record.record(json.loads(record.BACKTEST.read_text()) + [got], "2027-01-10T00:00:00Z")
    assert page["bets"]["games"] == (past["bets"] is not None) and page["bets"]["past"] is None
    assert page["weeks"][-1]["live"] and not page["weeks"][0]["live"] and page["games"]["n"] == 300


def test_graded_games_are_looked_at_again_for_three_days(tmp_path, monkeypatch, capsys):
    rows = [{"game": f"nba-{i}", "espn": str(i), "kickoff": live.iso(AT - timedelta(hours=h))} for i, h in ((1, 20), (2, 71), (3, 73), (4, 73), (5, 2), (6, 10))]
    (tmp_path / "index.json").write_text(json.dumps({"games": rows}))
    monkeypatch.setattr(record, "now", lambda: AT)
    monkeypatch.setattr(record, "finished", lambda e: {}["down"] if e == "2" else "box")
    assert record.results(tmp_path, {"1": 0, "2": 0, "3": 0}) == {1: "box", 4: "box", 6: "box"} and "nba-2 not looked at again" in capsys.readouterr().out
    with pytest.raises(KeyError):
        record.results(tmp_path, {})


def test_a_box_score_with_missing_minutes_is_not_graded(monkeypatch):
    row = lambda i, m: {"player": i, "minutes": m, "two_m": 1, "three_m": 0, "ftm": 0, "orb": 1, "drb": 1, "ast": 0, "stl": 0, "blk": 0}
    box = {1: [row(i, 48.) for i in range(5)], 2: [row(i, 48.) for i in range(5, 10)]}
    head = {"status": {"type": {"completed": True}}, "competitors": [{"homeAway": "home", "score": "110"}, {"homeAway": "away", "score": "100"}]}
    monkeypatch.setattr(feed, "ask", lambda url: {"header": {"competitions": [head]}})
    monkeypatch.setattr(feed, "box_rows", lambda s: box)
    final, real = record.finished("1")
    assert final == (110, 100) and len(real) == 10 and real[0]["REB"] == 2
    box[2][0]["minutes"] = 0.
    assert record.finished("1") is None


def test_odds_from_the_scoreboard():
    side = lambda x: {"close": {"odds": x}}
    o = {"pointSpread": {"home": side("-107"), "away": side("-113")}, "moneyline": {"home": side("EVEN"), "away": side("+101")}, "total": {"over": side("-108"), "under": side("-112")}}
    assert feed.prices(o) == {"home_spread_odds": -107, "away_spread_odds": -113, "home_moneyline": 100, "away_moneyline": 101, "over_odds": -108, "under_odds": -112}
    assert feed.prices(o | {"total": {"over": side("OFF"), "under": side("-112")}}) is None and feed.prices({}) is None


def test_liked_bets_are_kept_and_settled():
    odds = {"home_spread_odds": -110, "away_spread_odds": -110, "home_moneyline": -200, "away_moneyline": 170, "over_odds": -110, "under_odds": -110}
    score = np.array([[110, 100]] * 80 + [[100, 104]] * 20)  # the home team wins 80% and covers 5; 80% land on 210, 20% on 204
    game = {"spread": -5., "total": 208., "prices": odds}
    bets = export.liked(game, score)
    assert [(b["market"], b["side"]) for b in bets] == [("spread", 0), ("win", 0), ("total", 0)] and all(b["said"] > 0 for b in bets)
    assert export.liked(game | {"prices": None}, score) is None
    assert [b["got"] for b in record.settle(bets, (108, 105))] == [-1., .5, .9091]  # won by 3, on 213
    assert [b["got"] for b in record.settle(bets, (106, 101))] == [0., .5, -1.]  # won by exactly 5, on 207
    out = record.followed(record.settle(bets, (108, 105)))
    assert out["all"]["n"] == 3 and out["win"]["record"] == [1, 0, 0] and out["favorites"]["n"] == 1 and record.followed([])["all"] == {"n": 0}


# ---- replays

def test_replays_add_up_to_their_final_scores(files):
    from sim.export.replay import ALPHABET
    for _, row, x, _ in files:
        assert len(json.dumps(x)) < 80_000 and set(x["featured"]) >= {"typical", "blowout"}
        for s in x["sims"]:
            events = [(*x["codes"][ALPHABET.index(k)], ALPHABET.index(a)) for k, a in zip(s["k"], s["a"])]
            score = [0, 0]
            for side, kind, n, who in events:
                assert x["names"][who][1] == ("home", "away")[side]
                score[side] += n if x["kinds"][kind] == "MAKE" else n % 10 if x["kinds"][kind] == "FT" else 0
            assert score == [s["home"], s["away"]] and sum(s["periods"]) == len(events) == len(s["w"]) == len(s["c"])
            assert (ALPHABET.index(s["w"][-1]) > 45) == (score[0] > score[1])
        upset = x["sims"][x["featured"]["upset"]]
        assert (upset["home"] > upset["away"]) != (row["win"]["home"] > row["win"]["away"])


def test_win_chance_follows_the_lead_and_the_clock():
    from nba import replay
    from nba.engine import Sim
    from nba.tests.test_engine import league_teams
    sim = Sim(league_teams(1), 3000, 5, log=True).run()
    curve = replay.win_curve(replay.events(sim), (sim.score[:, 0] > sim.score[:, 1]).astype(float), 3000)
    at = lambda left, lead: float(replay.chances(curve, np.array([left]), np.array([lead]))[0])
    assert at(2880., 0) == pytest.approx(.5, abs=.05)
    assert at(1440., 10) < at(300., 10) < at(30., 10) and at(1440., 10) > .65 and at(30., 10) > .97
    assert at(600., -5) < .5 < at(600., 5)


def test_the_saved_board_is_read_as_lines_and_prices(tmp_path):
    entry = {"name": "A", "team": "NY", "moves": []}
    lines = [entry | {"id": "7", "stat": "PTS", "line": 20.5, "open": 19.5, "over": -110, "under": -120, "alts": [[25, 180]]},
             entry | {"id": "8", "stat": "STL", "line": None, "open": None, "over": None, "under": None, "alts": [[1, -236]]}]
    file = tmp_path / "props.json"
    file.write_text(json.dumps({"updated": "2026-12-26T11:31:46.458Z", "games": {"5": {"lg": "nba", "at": "2026-12-26T18:00Z", "lines": lines}, "6": {"lg": "nfl", "at": "2026-12-26T18:00Z", "lines": lines}}}))
    at, board = feed.board(file)
    assert at == "2026-12-26T11:31:46.458Z" and list(board) == [5] and set(board[5]) == {(7, "PTS"), (8, "STL")}
    assert board[5][7, "PTS"] == {"line": 20.5, "open": 19.5, "over": -110, "under": -120, "alts": [[25, 180]]}
    assert board[5][8, "STL"]["line"] is None and board[5][8, "STL"]["alts"] == [[1, -236]]
    assert feed.board(tmp_path / "none.json") == (None, {})


def test_old_lines_are_not_a_sign_of_who_plays(tmp_path):
    """When the line update fails, the saved board can be hours old, and a player ruled out since is still on it."""
    file = tmp_path / "props.json"
    file.write_text(json.dumps({"updated": "2026-12-27T20:00:00.000Z", "read": {"5": "2026-12-27T15:29:20.006Z", "6": "2026-12-27T20:00:00.000Z"}, "games": {}}))
    assert feed.read_times(file) == {5: "2026-12-27T15:29:20.006Z", 6: "2026-12-27T20:00:00.000Z"}
    assert feed.read_times(tmp_path / "none.json") == {}
    file.write_text(json.dumps({"updated": "2026-12-27T20:00:00.000Z", "games": {}}))   # saved before read times
    assert feed.read_times(file) == {}
    at = datetime(2026, 12, 27, 20, 5, tzinfo=timezone.utc)
    assert live.lines_fresh("2026-12-27T20:00:00.000Z", at) and live.lines_fresh(live.iso(at - live.LINES_OLD), at)
    assert not live.lines_fresh("2026-12-27T15:29:20.006Z", at) and not live.lines_fresh(None, at) and not live.lines_fresh("soon", at)


def test_dashes_in_a_box_score_are_nothing_not_a_crash():
    """ESPN wrote "-" for a stat on 2026-12-26, and both the NBA run and the game reports failed."""
    names = ["MIN", "FG", "3PT", "FT", "OREB", "DREB", "AST", "STL", "BLK", "TO", "PF"]
    athlete = lambda stats: {"athlete": {"id": "1", "displayName": "A"}, "stats": stats}
    summary = {"boxscore": {"players": [{"team": {"id": "2"}, "statistics": [{"names": names, "athletes": [athlete(["-", "--", "-", "-", "-", "-", "-", "-", "-", "-", "-"]),
                                                                                                             athlete(["12", "3-7", "1-2", "0-0", "1", "2", "-", "0", "0", "1", "2"])]}]}]}}
    empty, played = feed.box_rows(summary)[2]
    assert empty["minutes"] == 0 and empty["two_a"] == 0 and empty["ast"] == 0
    assert (played["minutes"], played["two_m"], played["three_m"], played["ast"]) == (12, 2, 1, 0)


def test_one_unreadable_box_score_does_not_stop_the_others(monkeypatch):
    games = [{"game_id": str(i), "state": "STATUS_FINAL", "home_id": 1, "away_id": 2} for i in (1, 2)]
    full = {t: [{"minutes": 240}] for t in (1, 2)}
    monkeypatch.setattr(feed, "events", lambda *d: games)
    monkeypatch.setattr(feed, "ask", lambda url: url[-1])
    monkeypatch.setattr(feed, "box_rows", lambda s: full if s == "2" else {}[s])
    assert [g["game_id"] for g, _ in feed.finished(AT, set())] == ["2"]


def test_every_box_score_failing_stops_the_run(monkeypatch):
    games = [{"game_id": str(i), "state": "STATUS_FINAL", "home_id": 1, "away_id": 2} for i in (1, 2)]
    monkeypatch.setattr(feed, "events", lambda *d: games)
    monkeypatch.setattr(feed, "ask", lambda url: {}["down"])
    with pytest.raises(RuntimeError, match="none of 2"):
        feed.finished(AT, set())


# ---- the NBA's own injury report

def report_file(tmp_path, rows, at="2026-12-27T17:45:00.000Z"):
    path = tmp_path / "nba-report.json"
    path.write_text(json.dumps({"schema": 1, "at": at, "days": {"2026-12-27": {"OKC": rows}}}))
    return path


def test_an_old_missing_or_broken_report_says_nothing(tmp_path):
    now, row = datetime(2026, 12, 27, 18, tzinfo=timezone.utc), {"7": {"name": "A", "status": "Out", "to": "out", "reason": "Knee", "since": "2026-12-27T17:00:00.000Z"}}
    assert feed.official(now, report_file(tmp_path, row)) == {7: {"2026-12-27": ("Out", "Knee", now - timedelta(hours=1), False, now - timedelta(minutes=15))}}
    assert feed.official(now + timedelta(hours=3), report_file(tmp_path, row)) == {}
    assert feed.official(now, report_file(tmp_path, {"7": {**row["7"], "reason": "G League - Two-Way"}})) == {}
    assert feed.official(now, tmp_path / "none.json") == {}
    for text in ("", "[]", "{}", '{"at": null}', '{"at": "2026-12-27T17:45:00Z", "days": {"x": 3}}'):
        (tmp_path / "bad.json").write_text(text)
        assert feed.official(now, tmp_path / "bad.json") == {}


def test_without_a_report_the_injury_list_reads_as_before(monkeypatch):
    list_ = {"injuries": [{"injuries": [{"status": "Out", "date": "2026-12-27T17:00Z", "shortComment": "He is questionable for Sunday's game.", "details": {"type": "Knee", "returnDate": "2027-01-05"},
                                         "athlete": {"links": [{"href": "https://x/id/7/a"}]}}]}]}
    monkeypatch.setattr(feed, "ask", lambda url: list_)
    monkeypatch.setattr(feed, "official", lambda at=None: {})
    hurt = feed.injuries()
    assert hurt[7][:4] == ("Out", "Knee", "2027-01-05", ("questionable", "2026-12-27")) and hurt.keys() == {7}
    assert feed.word(hurt[7], "2026-12-27") == ("Questionable", "Knee", None, False)
    assert feed.word(hurt[7], "2026-12-29") == ("Out", "Knee", "2027-01-05", False)


def test_the_newer_of_the_report_and_espn_decides(monkeypatch):
    day, t = AT.astimezone(feed.EASTERN).date().isoformat(), AT - timedelta(hours=5)
    names = {i: (f"P{i}", "G") for i in range(1, 12)}
    monkeypatch.setattr(feed, "squad", lambda team: names)
    monkeypatch.setattr(feed, "sheet", lambda g, team: (set(), set()))
    says = lambda status, listed=False, at=t + timedelta(minutes=45): {day: (status, "Foot", t, listed, at)}
    m = timedelta(minutes=1)
    hurt = {1: (None, "", None, None, None, says("Out")), 2: ("Out", "Knee", day, None, t - m, says("Out")), 3: ("Out", "Knee", None, None, t - m, says("Available")),
            4: ("Day-To-Day", "Knee", None, ("questionable", day), t + 10 * m, says("Out")), 5: ("Day-To-Day", "Knee", None, ("questionable", day), t + 40 * m, says("Out")),
            6: ("Out", "Knee", None, ("out", day), t + m, says("Questionable")), 7: (None, "", None, None, None, says("Questionable", True)), 8: ("Day-To-Day", "Knee", None, None, t - m, says("Doubtful")),
            9: ("Out", "Knee", None, None, t, {"2020-01-01": ("Available", "Foot", t, False, t)}), 10: (None, "", None, None, None, says("Questionable"))}
    game = {"game_id": 1, "tip": AT}
    rows, facts, out = feed.available(game, 9, hurt, {})
    assert {o["player"]: o["injury"] for o in out} == {1: "Foot", 2: "Knee", 4: "Knee", 6: "Knee", 9: "Knee"}
    assert {p: facts[p]["chance"] for p in (3, 5, 7, 8, 10)} == {3: 1., 5: .55, 7: 1., 8: .05, 10: .55} and facts[3]["status"] is None and facts[10]["status"] == "Questionable (foot)"
    # The league repeats its Out well after ESPN's word, so it stands. It doesn't repeat a man who came back.
    assert feed.word((*hurt[5][:5], says("Out", at=t + 71 * m)), day)[0] == "Out" and feed.word((*hurt[5][:5], says("Out", at=t + 70 * m)), day)[0] == "Questionable"
    # Posted props still move a questionable player, and marked starters still win over both.
    lines = {(p, "PTS"): {} for p in (3, 7, 8, 10, 11)}
    assert feed.available(game, 9, hurt, lines)[1][10]["chance"] == feed.LISTED
    monkeypatch.setattr(feed, "sheet", lambda g, team: (set(range(1, 12)), {1, 3, 7, 10, 11}))
    assert feed.available(game, 9, hurt, lines)[1][1]["chance"] == 1.
    # The record says when the word was the report's.
    seen = health.seen(set(names), hurt, facts, {}, "t", day)
    assert seen["1"] == ["t", "Out", "Foot", None, None, 0., "report"] and seen["3"][1] == "Available" and seen["5"][1:3] == ["Day-To-Day", "Knee"] and len(seen["5"]) == 6 and "7" not in seen
