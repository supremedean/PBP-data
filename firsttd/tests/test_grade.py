"""Grading finished games, on made-up files and results."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from firsttd import grade
from sim.timeutil import UTC, iso

KICK = datetime(2026, 9, 13, 17, tzinfo=UTC)


def file(gid, week=1, as_of=KICK - timedelta(hours=1), kickoff=KICK):
    man = lambda i, side, p, base, active=1.0: {"id": i, "team": side, "game_first": p, "team_first": min(1, p * 1.6), "anytime": p * 2.5, "p_active": active, "base": base}
    return {"meta": {"game_id": gid, "week": week, "season": 2026, "as_of": iso(as_of), "kickoff": iso(kickoff), "home": {"abbr": "LAR"}, "away": {"abbr": "BUF"}},
            "team": {"none": .01}, "baseline": [.2, .3, .17, .27, .025, .025, .01],
            "players": [man("h1", "home", .25, .2), man("h2", "home", .15, .1), man("h3", "home", .05, .05, .5), man("a1", "away", .24, .2), man("a2", "away", .1, .1)],
            "other": {"home": {"game_first": .05, "dst": .03}, "away": {"game_first": .1, "dst": .02}}}


def first(gid, unit, who, team):
    return {"game_id": gid, "unit": unit, "gsis_id": who, "team": team}


@pytest.mark.parametrize("unit,who,team,model,base,top", [
    ("offense", "h1", "LA", .25, .2, True), ("offense", "a2", "BUF", .1, .1, False), ("offense", "x", "LA", .05, .15, False), ("offense", "x", "BUF", .1, .14, False),
    ("offense", None, "BUF", .1, .14, False), ("defense", "z", "LA", .03, .025, False), ("special", "a1", "BUF", .02, .025, False), ("none", None, None, .01, .01, False)])
def test_every_kind_of_result(unit, who, team, model, base, top):
    g = grade.grade(file("g"), first("g", unit, who, team), {"h1"}, {"h1", "h2", "h3", "a1", "a2"})
    assert g["log_loss"] == pytest.approx(-np.log(model)) and g["baseline"] == pytest.approx(-np.log(base)) and g["top3"] is top
    assert sum(r[1] for r in g["rows"]) == (unit == "offense" and who in {"h1", "a2"})


def test_only_players_with_a_snap_count_and_doubt_is_removed():
    rows = grade.grade(file("g"), first("g", "offense", "h3", "LA"), {"h3"}, {"h3", "a1"})["rows"]
    assert len(rows) == 2 and rows[0] == (pytest.approx(.1), True, pytest.approx(.25), True)


def test_main(tmp_path, monkeypatch, capsys):
    """Four finished games: one waits for snap counts, and one was moved to before its file was written."""
    for f in (file("2026_01_a"), file("2026_02_b", 2), file("2026_02_c", 2), file("2026_02_d", 2)):
        d = tmp_path / f"2026-wk{f['meta']['week']:02d}"
        d.mkdir(exist_ok=True)
        (d / f"{f['meta']['game_id']}.json").write_text(json.dumps(f))
    (tmp_path / "index.json").write_text(json.dumps({"season": 2026}))
    ids = ["2026_01_a", "2026_02_b", "2026_02_c", "2026_02_d"]
    t = {"first": pl.DataFrame([first(ids[0], "offense", "h1", "LA"), first(ids[1], "offense", "a2", "BUF"), first(ids[2], "offense", "h1", "LA"), first(ids[3], "offense", "h1", "LA")]),
         "touchdowns": pl.DataFrame([{"game_id": g, "season": 2026, "unit": "offense", "gsis_id": w} for g, w in ((ids[0], "h1"), (ids[1], "a2"))]),
         "snaps": pl.DataFrame([{"game_id": g, "season": 2026, "gsis_id": w, "offense_snaps": 20} for g in (ids[0], ids[1], ids[3]) for w in ("h1", "a1", "a2")]),
         "schedule": pl.DataFrame({"game_id": ids, "kickoff": [KICK, KICK, KICK, KICK - timedelta(hours=3)]})}
    monkeypatch.setattr(grade.store, "load", lambda: SimpleNamespace(table=t.__getitem__))
    kept = {}
    monkeypatch.setattr(grade.backtest, "save_part", lambda name, part: kept.update({name: part}))
    grade.main(tmp_path)
    live = kept["live"]
    assert live["games"] == 2 and "2026_02_d" in capsys.readouterr().out
    assert [(w["week"], w["games"], w["top3_hits"]) for w in live["weeks"]] == [(1, 1, 1), (2, 1, 0)]
    assert live["log_loss_model"] == pytest.approx(-(np.log(.25) + np.log(.1)) / 2, abs=1e-4)
    assert live["log_loss_baseline"] == pytest.approx(-(np.log(.2) + np.log(.1)) / 2, abs=1e-4)
    assert sum(b["n"] for b in live["calibration"]) == 6
    json.dumps(live)


def test_nothing_graded_yet():
    assert grade.summary([])["games"] == 0
