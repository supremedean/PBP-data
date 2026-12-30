"""The mixed openers: what the challenger may know, what is compared, and how it is judged. Small fake models, no downloads."""
import json
from datetime import timedelta

import numpy as np
import pytest

from nba import live, sample
from nba.challenger import build, openers
from nba.challenger.tests.test_shadow import Fake, season

TIP = sample.TIP  # 10 January 2027
ago = lambda hours: live.iso(TIP - timedelta(hours=hours))


def prop(player=100, stat="PTS", result=20, **more):
    book = {"open": [ago(20), 15.5, .5, .55, -110, -110], "close": [ago(.2), 15.5, .56, .55, -130, 110]}
    return {"player": str(player), "name": f"P{player}", "team": "AAA", "stat": stat, "line": 15.5, "over": .55, "ladder": [[k + .5, round(1 - (k + 1) / 34, 4)] for k in range(1, 32)],
            "books": {"x": book}, "open": [ago(20), 15.5, .5, .55, 1], "close": [ago(.2), 15.5, .56, .55, 3], "bet": None, "result": result} | more


def page(props, espn=900, **more):
    who = {str(t * 100 + k): [30., 1.] for t in (1, 2) for k in range(8)}
    return {"game": f"nba-{espn}", "espn": str(espn), "season": 2027, "kickoff": live.iso(TIP), "graded": ago(-5), "props": props, "ours": {"at": ago(30), "model": "m", "early": False, "who": who}} | more


def go(tmp_path, *pages, model=None):
    folder = tmp_path / "source/nba/games"
    folder.mkdir(parents=True, exist_ok=True)
    for p in pages:
        (folder / f"{p['game']}.json").write_text(json.dumps(p))
    model = model or Fake()
    past = season() + [({**season()[0][0], "game_id": int(p["espn"]), "tip": TIP}, season()[0][1]) for p in pages]
    failed = openers.forecasts(tmp_path / "source", tmp_path / "out", lambda: (model, "aaaa"), lambda: past)
    openers.tally(tmp_path / "out")
    return failed, model


def test_a_game_is_compared_once_and_keeps_no_other_price(tmp_path):
    failed, model = go(tmp_path, page([prop(), prop(101, "REB", "void"), prop(102, "PTS", 9, books={"x": {**prop()["books"]["x"], "early": True}})]))
    saved = json.loads((tmp_path / "out/games/nba-900.json").read_text())
    assert failed == 0 and saved["model"] == "aaaa-r1" and [r[0] for r in saved["rows"]] == ["100"]
    row = dict(zip(openers.COLUMNS, saved["rows"][0]))
    ours, theirs = 1 - 16 / 34, 15 / 31
    assert row["live"] == pytest.approx(ours, abs=1e-3) and row["challenger"] == pytest.approx(theirs, abs=1e-3) and row["blend"] == pytest.approx((ours + theirs) / 2, abs=1e-3)
    assert "-130" not in json.dumps(saved) and len(model.seen) == 1
    go(tmp_path, page([prop(result=3)]), model=model)
    assert len(model.seen) == 1 and json.loads((tmp_path / "out/games/nba-900.json").read_text()) == saved


def test_the_model_sees_no_line_and_nothing_after_our_own_lines_were_made(tmp_path):
    _, model = go(tmp_path, page([prop()], ours={"at": ago(40), "model": "m", "early": False, "who": {str(t * 100 + k): [30., .05 if k == 0 else 1.] for t in (1, 2) for k in range(8)}}))
    d = model.seen[0]
    assert not set(openers.LINE) & set(d.columns)
    assert d["n_hist"].max() == 7          # the eighth game ended after our lines were made
    assert 100 not in d["player"].to_list() and d["b2b"].to_list() == [1.] * len(d)          # but the schedule said they'd play the day before


def test_bets_need_a_corrected_edge_and_get_their_value_from_a_fresh_close(tmp_path):
    many = Fake([0.] * 20 + [1 / 11] * 11)          # always over 15.5
    go(tmp_path, page([prop()]), model=many)
    bets = json.loads((tmp_path / "out/games/nba-900.json").read_text())["bets"]
    assert bets["live"] == [] and len(bets["blend"]) == 0          # their ladder starts above the line, so there is nothing to say
    wide = Fake([.01] * 16 + [.84 / 15] * 15)
    rows, bets = openers.compared(page([prop()]), {("100", "PTS"): openers.ladder(wide.probs)})
    assert [b[:6] for b in bets["blend"]] == [["100", "PTS", "over", 15.5, "x", -110]] and bets["blend"][0][8] == pytest.approx(100 / 110, abs=1e-3)
    assert bets["blend"][0][7] == pytest.approx(.56 * (1 + 100 / 110) - 1, abs=2e-3)
    for close in ([ago(3), 15.5, .56, .55, 3], [ago(.2), 15.5, .56, .55, 2]):          # too old, or too few books
        assert openers.compared(page([prop(close=close)]), {("100", "PTS"): openers.ladder(wide.probs)})[1]["blend"][0][7] is None


def test_which_games_count(tmp_path):
    early = page([prop()], 901, ours={**page([])["ours"], "early": True})
    go(tmp_path, page([prop()], 902, kickoff="2026-12-30T23:00:00Z"), early, {k: v for k, v in page([prop()], 903).items() if k != "graded"})
    assert not (tmp_path / "out/games").exists()


def test_props_from_before_the_last_news_are_left_out(tmp_path):
    """After news our page has the newest list of who plays, also beside the props a book already had."""
    kept, again = prop(), prop(101, "REB", at=ago(25))
    swapped = page([kept, again], reworked=[{"at": ago(25), "part": "props"}])
    _, model = go(tmp_path, swapped)
    saved = json.loads((tmp_path / "out/games/nba-900.json").read_text())
    assert [r[0] for r in saved["rows"]] == ["101"] and saved["at"] == ago(25)
    ours = page([])["ours"]
    lines_only = page([kept], ours={**ours, "at": ago(25), "props_at": ago(30)}, reworked=[{"at": ago(25)}])
    whole = page([kept], ours={**ours, "at": ago(25), "props_at": ago(25)}, reworked=[{"at": ago(25)}])
    undone = page([kept], reworked=[{"at": ago(25), "undone": True}])
    theirs = {("100", "PTS"): openers.ladder(Fake().probs)}
    assert [len(openers.compared(p, theirs)[0]) for p in (lines_only, whole, undone)] == [0, 1, 1]


def test_a_broken_game_costs_no_other(tmp_path):
    failed, _ = go(tmp_path, page([{"player": "100"}], 904), page([prop()]))
    assert failed == 1 and (tmp_path / "out/games/nba-900.json").exists() and not (tmp_path / "out/games/nba-904.json").exists()


def judged(n, better=True, value=(.01, .02)):
    """n finished games in which the blend is right by a little more than our own chance."""
    out = []
    for i in range(n):
        y = i % 2
        chance = lambda up: .5 + (up if y else -up)
        bet = lambda v: [["1", "PTS", "over", 15.5, "x", -110, .56, v, 0.]]
        out.append({"game": f"g{i:03}", "tip": live.iso(TIP + timedelta(hours=i)), "model": "a-r1", "rows": [["1", "P", "PTS", 15.5, .5, chance(.01), .5, chance(.03 + .001 * (i % 3) if better else -.02), 15 + y]],
                    "bets": {"live": bet(value[0]), "challenger": [], "blend": bet(value[1])}})
    return out


@pytest.mark.parametrize("n, kw, verdict", [(149, {}, "too early"), (150, {}, "passes"), (150, {"better": False}, "fails"), (150, {"value": (.02, .01)}, "fails")])
def test_the_marks(tmp_path, n, kw, verdict):
    (tmp_path / "games").mkdir()
    for p in judged(n, **kw):
        (tmp_path / "games" / f"{p['game']}.json").write_text(json.dumps(p))
    openers.tally(tmp_path)
    assert json.loads((tmp_path / "record.json").read_text())["models"]["a-r1"]["verdict"]["blend"] == verdict


def test_a_verdict_stays(tmp_path):
    (tmp_path / "games").mkdir()
    for p in judged(150):
        (tmp_path / "games" / f"{p['game']}.json").write_text(json.dumps(p))
    openers.tally(tmp_path)
    for f in list((tmp_path / "games").glob("*.json"))[:20]:
        p = json.loads(f.read_text()); p["rows"][0][7] = .5; f.write_text(json.dumps(p))
    first = json.loads((tmp_path / "record.json").read_text())["models"]["a-r1"]["verdict"]
    openers.tally(tmp_path)
    assert json.loads((tmp_path / "record.json").read_text())["models"]["a-r1"]["verdict"] == first


def test_a_ladder_from_counts():
    assert openers.ladder([.25, .25, .5]) == [[.5, .75], [1.5, .5]] and openers.mixed([[.5, .6], [9.5, .1]], [[.5, .8]]) == [[.5, pytest.approx(.7)]]
