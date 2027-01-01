"""Chances to play before a team has reported."""
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from nba import early, export, features, feed, live, players, sample
from nba.engine import B
from nba.project import simulate


def test_who_sits_more_often():
    c = lambda usual=32., started=1., second=0., games=30, last=32., back=0.: early.chance(usual, started, second, games, last, back)
    assert .92 < c() < .97 and .8 < c(second=1.) < .9
    assert c(back=1.) < c() and c(last=12.) < c() and c(games=80) < c() and c(second=1., back=1.) < c(second=1.)
    assert .9 < c(usual=18., started=0., last=18.) < .97 and c(last=0.) == c()          # no minutes last time isn't a short night
    assert min(c(38., 1., 1., 82, 10., 1.), c(5., 0., 1., 82, 0., 0.)) > .2


def test_only_men_on_no_list_change(monkeypatch):
    s = type("S", (), {})()
    man = type("P", (), {"slow": 30., "sw": 1., "started": 1.})()
    s.players, s.recent = {1: man, 2: man}, {9: [{1: 30., 2: 30.}] * 5}
    out = early.chances(s, 9, {1: {"chance": 1., "status": None}, 2: {"chance": .55, "status": "Questionable"}, 3: {"chance": 1.}}, False, 30)
    assert out[1]["chance"] < 1 and out[1]["sure"] == 1 and out[2]["chance"] == out[2]["sure"] == .55 and out[3]["chance"] == 1
    assert {f["others"] for f in out.values()} == {early.params()["others"]}
    s.recent = {9: []}
    assert early.chances(s, 9, {1: {"chance": 1.}}, False, 0) == {1: {"chance": 1.}}


def test_the_minutes_left_go_to_the_bench_and_to_men_nobody_expects():
    (game, sides, context), *_ = sample.games()[1]
    p, usual = players.params(), [[f | {"chance": 1.} for f in feats] for _, _, feats in sides]
    likely = [[f | {"chance": .93, "sure": 1., "others": 11.2} for f in feats] for feats in usual]
    _, before, _, *_ = players.side(usual[0], p)
    keep, after, play, *_ = players.side(likely[0], p)
    assert (after * play).sum() == pytest.approx(240 - 11.2, abs=.1)
    lift = after - before[:len(after)]
    assert abs(lift[before[:len(after)] >= 34]).max(initial=0) < .1 and lift[np.argsort(before[:len(after)])[2:5]].min() > .3
    # Nothing changes without the early facts, and with them one man more takes the floor who isn't in the list of players.
    same = [f | {"sure": f["chance"]} for f in usual[0]]
    assert (players.side(same, p)[1] == before).all()
    x = {**game, "spread": -4., "total": 226.}, [(t, rows, feats) for (t, rows, _), feats in zip(sides, likely)], context
    sim, who = simulate([x], p, 3, 1000)
    listed = [k for _, j, k, _ in who if j == 0]
    rest = sim.box[:, 0, max(listed) + 1]
    assert 6 < rest[:, B["SEC"]].mean() / 60 < 17 and rest[:, B["PTS"]].mean() > 1
    assert (sim.box[..., B["PTS"]].sum(2) == sim.score).all() and sim.score.sum(1).mean() == pytest.approx(226, abs=4)


def test_reported(tmp_path):
    at, tip, path = datetime(2026, 12, 31, 8, 30, tzinfo=timezone.utc), datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc), tmp_path / "r.json"
    path.write_text(json.dumps({"schema": 1, "at": "2026-12-31T08:30:00.000Z", "waiting": {"2026-12-31": ["NO"]}, "days": {"2026-12-31": {"SA": {"1": {}}}}}))
    ask = lambda team, tip=tip, now=at: feed.reported(team, tip, now, path)
    assert ask("SA") and ask("CHA") and not ask("NO")          # CHA has reported that everyone is fine
    assert not ask("SA", tip + timedelta(days=1)) and not ask("SA", now=at + timedelta(hours=4))
    assert not feed.reported("SA", tip, at, tmp_path / "none.json")


def test_live_runs_use_it_only_before_the_report(monkeypatch):
    monkeypatch.setattr(early, "chances", lambda *a: "early")
    facts = {1: {"chance": 1.}}
    assert live.expected(None, 9, facts, False, False, 30, 2) == "early"
    assert live.expected(None, 9, facts, True, False, 30, 2) is facts and live.expected(None, 9, facts, False, False, 30, features.PLAYOFFS) is facts
    assert live.expected(None, 9, facts, False, False, 30, 5) is facts  # the play-in
    named = {1: {"chance": 1., "first": 1.}}
    assert live.expected(None, 9, named, False, False, 30, 2) is named


def test_a_game_file_before_the_report():
    """The men nobody expects play in the replay and in a visitor's own game, and nobody else sees a lower chance."""
    (game, sides, context), facts, outs, lines, extras = sample.games()[1]
    sides = [(t, rows, [f | {"chance": f["chance"] * .93, "sure": f["chance"], "others": 11.2} for f in feats]) for t, rows, feats in sides]
    main, _, plays, _ = export.build((game, sides, context), p=players.params(), facts=facts, outs=outs, lines=lines, at="2027-01-09T12:00:00Z", sims=1500, seed=7, trust=export.load_trust(), props_at="2027-01-09T12:00:00Z", **extras)
    for side, w in zip(main["setup"]["sides"], ("home", "away")):
        assert side["players"][-1]["name"] == "Reserve" and 6 < side["players"][-1]["minutes"] < 17
        assert sum(["Reserve", w] == n for n in plays["names"]) == 1
    assert "Reserve" not in {p["name"] for p in main["players"]}
    chance = {p["id"]: p["p_play"] for p in main["players"]}
    assert all(v > .97 for k, v in chance.items() if facts[int(k)]["chance"] == 1 and next(p for p in main["players"] if p["id"] == k)["minutes"]["projected"] > 20)
    assert all(.5 < v < .7 for k, v in chance.items() if facts[int(k)]["chance"] == .6)
    names, codes = plays["names"], plays["codes"]
    from sim.export.replay import ALPHABET
    for s in plays["sims"]:
        assert all(names[ALPHABET.index(a)][1] == ("home", "away")[codes[ALPHABET.index(k)][0]] for k, a in zip(s["k"], s["a"]))
