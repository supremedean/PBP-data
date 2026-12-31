"""The site's files: players add up to teams, the packed replay unpacks to the same game, and output is repeatable."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from sim.calibrate import distribution, trust as belief
from sim.engine import game as gm
from sim.engine.cast import CODES, SLOTS
from sim.export.__main__ import by_player, versions
from sim.export import game, replay, sample, stats
from sim.models.league import League

SIMS = 2000


@pytest.fixture(scope="module")
def cast():
    g = sample.GAMES[0]
    log, snaps, usual = sample.cast(gm.Game(League(), SIMS, 3).play(), SIMS, 3, g["out"])
    return stats.ordered(log), snaps, sample.people(g, usual)


@pytest.fixture(scope="module")
def files(cast):
    log, snaps, who = cast
    meta = {"game": "x", "as_of": sample.AS_OF, "seed": 3, "market": {"home_by": 3.0, "total": 46.5}}
    run = lambda: (game.build(log, SIMS, who, meta, sample.lines(log, SIMS, who, snaps), snaps, sample=True), replay.build(log, SIMS, who, meta, sample=True))
    return run(), run()


def test_players_add_up_to_their_team_in_every_sim(cast):
    log, snaps, who = cast
    p, t = stats.player_stats(log, SIMS, len(who), snaps), stats.team_stats(log, SIMS)
    side = np.array([w["team"] == "away" for w in who]).astype(int)
    for s in (0, 1):
        for mine, theirs in (("PASSY", "PASSY"), ("RECY", "PASSY"), ("CMP", "CMP"), ("REC", "CMP"), ("ATT", "ATT"), ("RUSH", "RUSH"), ("RUSHY", "RUSHY")):
            assert np.array_equal(p[mine][side == s].sum(0), t[theirs][s]), mine
        assert np.array_equal(p["PASSTD"][side == s].sum(0), p["RECTD"][side == s].sum(0))
    assert min(v.min() for k, v in p.items() if not k.endswith("Y")) >= 0
    assert np.all(p["TGT"] >= p["REC"]) and np.all(p["LONGREC"] <= np.maximum(p["RECY"], 99))


def test_points_by_quarter_match_the_final_score(cast):
    log = cast[0]
    last = np.r_[log["sim"][1:] != log["sim"][:-1], True]
    score = stats.period_points(log, SIMS).sum(1)
    assert np.array_equal(score[0], log["home"][last]) and np.array_equal(score[1], log["away"][last])


def test_kicker_points_explain_the_kicks(cast):
    log, snaps, who = cast
    p = stats.player_stats(log, SIMS, len(who), snaps)
    tries = np.bincount(log["sim"][(log["scored"] > 0) & (log["scored"] < 3)], (log["try_points"] == 1)[(log["scored"] > 0) & (log["scored"] < 3)], SIMS)
    made = np.bincount(log["sim"][log["scored"] == gm.THREE], minlength=SIMS)
    assert np.array_equal(p["KPTS"].sum(0), 3 * made + tries)


def test_first_touchdown_chances_cover_every_game(cast):
    log, _, who = cast
    each, other, none = stats.first_touchdown(log, SIMS, len(who))
    assert each.sum() + other + none == pytest.approx(1) and other > 0 and none > 0


def test_every_distribution_holds_every_sim(files):
    main = files[0][0]

    def walk(x):
        if isinstance(x, dict):
            if "from" in x and "n" in x:
                yield x
        for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
            yield from walk(v)
    found = list(walk(main))
    assert len(found) > 150
    for d in found:
        assert 0 < sum(d["n"]) <= SIMS and d["n"][0] and d["n"][-1] and d["q"] == sorted(d["q"])
        assert np.dot(np.arange(len(d["n"])) + d["from"], d["n"]) / sum(d["n"]) == pytest.approx(d["mean"], abs=.006)
        if "line" in d:
            over = sum(n for i, n in enumerate(d["n"]) if d["from"] + i > d["line"]["value"]) / sum(d["n"])
            assert over == pytest.approx(d["line"]["over"], abs=1e-4)
    for p in main["players"]:
        assert all(sum(d["n"]) == pytest.approx(p["p_play"] * SIMS, abs=1.1) for d in p["stats"].values())
    assert sum(map(sum, main["joint"]["n"])) == SIMS
    assert sum(main["win"][k] for k in ("home", "away", "tie")) == pytest.approx(1, abs=1e-3)


def unpack(text):
    return np.array([replay.ALPHABET.index(c) for c in text])


def test_replay_unpacks_to_the_same_plays(cast, files):
    log, _, who = cast
    data = files[0][1]
    assert len(data["sims"]) == 200 and {"typical", "upset", "shootout", "blowout"} <= set(data["featured"])
    finals = np.stack([np.bincount(log["sim"], stats.points(log)[0] * (stats.points(log)[1] == s), SIMS) for s in (0, 1)], 1)
    for one in data["sims"][:40]:
        codes = np.array(data["codes"])[unpack(one["k"])]
        got = {"home": 0, "away": 0}
        fake = dict(zip(("off", "kind", "result", "scored", "try_points"), codes.T))
        points, side = stats.points(fake)
        for s, w in enumerate(got):
            got[w] = points[side == s].sum()
        assert (got["home"], got["away"]) == (one["home"], one["away"])
        # The same plays exist in the full log: one sim matches score, length, yards and clock.
        near = [s for s in np.flatnonzero((finals == [one["home"], one["away"]]).all(1)) if (log["sim"] == s).sum() == len(codes) == sum(one["periods"])]
        assert any(np.array_equal(log["yards"][log["sim"] == s] + 50, unpack(one["g"])) and np.array_equal((log["clock"] - log["end_clock"])[log["sim"] == s], unpack(one["c"])) for s in near)


def test_stored_games_cover_the_range(cast, files):
    log = cast[0]
    score = stats.period_points(log, SIMS).sum(1)
    for f in (lambda h, a: h - a, lambda h, a: h + a):
        every, kept = f(*score), np.array([f(x["home"], x["away"]) for x in files[0][1]["sims"]])
        assert np.abs(np.quantile(every, [.1, .25, .5, .75, .9]) - np.quantile(kept, [.1, .25, .5, .75, .9])).max() <= 3


def test_win_probability_matches_how_the_sims_ended():
    """Checked on the sims it was fitted to, so this catches a bad shape, not overfitting."""
    log = stats.ordered(gm.Game(League(), 6000, 21).play())
    score = stats.period_points(log, 6000).sum(1)
    home = np.where(score[0] == score[1], .5, score[0] > score[1])
    w = replay.win_probability(log, home)
    truth = home[log["sim"]]
    for a in np.arange(0, 1, .1):
        m = (w >= a) & (w < a + .1)
        assert abs(w[m].mean() - truth[m].mean()) < .02
    late = (log["qtr"] == 4) & (log["clock"] < 300)
    for a in np.arange(0, 1, .2):
        m = late & (w >= a) & (w < a + .2)
        assert abs(w[m].mean() - truth[m].mean()) < .04


def test_same_seed_gives_identical_files(files):
    text = [json.dumps(f, separators=(",", ":"), ensure_ascii=False) for pair in files for f in pair]
    assert text[0] == text[2] and text[1] == text[3]
    assert all(len(t.encode()) < game.LIMIT for t in text)


def test_a_side_without_a_quarterback_is_refused(cast):
    log, snaps, who = cast
    empty = [{**p, "pos": "K"} if p["team"] == "away" else p for p in who]
    with pytest.raises(ValueError, match="away team has no quarterback"):
        game.build(log, SIMS, empty, {"game": "x"}, snaps=snaps)


def test_steps_end_at_the_projection_and_start_players_where_they_enter():
    """A real game's explanation comes from averages per step. Rarely used players and early steps have none."""
    slots = np.full((2, SLOTS), -1)
    slots[0, :2], slots[1, 0] = [0, 1], 2
    means = {k: np.arange(2.0 * SLOTS).reshape(2, SLOTS) + 1 for parts in CODES.values() for k in parts}
    early = by_player(means, slots, 3)
    assert early["RECY"].tolist() == [1, 2, SLOTS + 1] and early["TD"].tolist() == [2, 4, 2 * (SLOTS + 1)] and by_player(None, slots, 3) is None
    who, kept, share = [{"id": x} for x in "abc"], [["RECY", "SNAPS"]] * 3, [1, 0.4, 0.8]
    steps = [("Average teams", "", 22, 21, None), ("Players", "", 24, 20, early), ("Line", "", 23, 20, early)]
    f = game.factors((), who, kept, share, steps, (3.5, 44, {"RECY": np.array([4, 5, 20])}))
    assert f["from"] == 1 and set(f["players"]) == {"a", "c"} and f["players"]["a"] == {"RECY": [1, 3]}
    assert np.isclose(sum(f["players"]["c"]["RECY"]), 25) and np.isclose(sum(f["margin"]), 3.5) and np.isclose(sum(f["total"]), 44)


def test_lines_pull_a_players_whole_distribution(cast):
    """The correction moves the counts themselves, keeps the raw chance for grading, and leaves everything without a line alone."""
    log, snaps, who = cast
    lines, meta, trust = sample.lines(log, SIMS, who, snaps), {"game": "x"}, {"lift": -.05, "trust": .25, "priced": {"lift": 0, "trust": .5}, "price": {"lift": .05, "trust": .2}}
    cheap = [k for k in lines if k[1] in ("REC", "PASSTD")]
    for k in cheap[::2]:
        lines[k]["price"] = [-160, 130]
    steps = [("Average teams", "", 22, 21, None), ("Players", "", 24, 20, {"RECY": np.ones(len(who))})]
    before, after = (game.build(log, SIMS, who, meta, lines, snaps, steps=steps, trust=t) for t in (None, trust))
    moved = 0
    for p, q in zip(before["players"], after["players"]):
        for k, x in p["stats"].items():
            y = q["stats"][k]
            assert sum(x["n"]) == sum(y["n"]) and np.isclose(sum(after["factors"]["players"].get(p["id"], {}).get(k, [y["mean"]])), y["mean"], atol=.03)
            if "line" not in x:
                assert x == y
                continue
            low, probs = belief.apply(x["from"], np.array(x["n"]) / sum(x["n"]), x["line"]["value"], trust, k, x["line"]["price"])
            assert y["line"]["raw"] == x["line"]["raw"] == pytest.approx(x["line"]["over"] / (1 - x["line"]["push"]), abs=2e-4)
            assert y["line"]["over"] == pytest.approx(1 - distribution.at_most(low, probs, x["line"]["value"]), abs=.5 / sum(x["n"]) + 1e-4)
            assert x["line"]["price"] or abs(y["line"]["over"] - .5) <= abs(x["line"]["over"] - .5) + .03
            moved += x["n"] != y["n"]
    assert cheap and after["meta"]["trust"] == trust and moved > 10 and before["meta"]["trust"] is None and before["margin"] == after["margin"] and before["team"] == after["team"]


def test_versions_change_with_any_input(tmp_path):
    (tmp_path / "params").mkdir()
    (tmp_path / "params" / "a.json").write_text("1")

    def at(**dates):
        (tmp_path / "meta.json").write_text(json.dumps({"built": "2026-12-25T05:40:19+00:00", "sources": {"pbp_2021.parquet": "Thu, 17 Dec 2026 17:03:15 GMT", "pbp_2026.parquet": "Fri, 25 Dec 2026 05:31:28 GMT", **dates}}))
        return versions(tmp_path, tmp_path / "params")
    first = at()
    assert first["store"] == "2026-12-25T05:40:19Z" and first["sources"] == {"pbp": "2026-12-25T05:31:28Z"}
    assert at()["inputs"] == first["inputs"] != at(**{"pbp_2021.parquet": "Fri, 18 Dec 2026 17:03:15 GMT"})["inputs"]
    (tmp_path / "params" / "a.json").write_text("2")
    assert at()["params"] != first["params"]


def test_oversized_file_is_refused(tmp_path):
    with pytest.raises(ValueError):
        game.write(tmp_path / "x.json", {"a": "x" * game.LIMIT})
    assert not (tmp_path / "x.json").exists()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_page_counts_the_same_box_score(cast, files, tmp_path):
    """The page rebuilds box scores from the packed plays. They must match the exporter's own count."""
    log, snaps, who = cast
    data = files[0][1]
    score = stats.period_points(log, SIMS).sum(1)
    picked, _ = replay.choose(*score)
    page = Path(game.__file__).parents[2] / "sim-page.js"
    (tmp_path / "r.json").write_text(json.dumps(data), encoding="utf-8")
    code = f"const P=require({json.dumps(str(page))}),r=require({json.dumps(str(tmp_path / 'r.json'))});console.log(JSON.stringify(r.sims.map(s=>[...P.boxOf(P.decode(s,r.codes))])))"
    boxes = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    ours = stats.player_stats(log, SIMS, len(who))
    for s, box in zip(picked, boxes):
        box = {w: b for w, b in box}
        for k in ("PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RUSHTD", "RECY", "REC", "TGT", "LONGREC", "RECTD", "TD", "FGM"):
            assert [box.get(i, {}).get(k, 0) for i in range(len(who))] == ours[k][:, s].tolist(), k


def test_the_own_average_is_the_one_before_the_pull(cast):
    log, snaps, who = cast
    lines = sample.lines(log, SIMS, who, snaps)
    main = game.build(log, SIMS, who, {"game": "x"}, lines, snaps, trust={"lift": -.05, "trust": .25})
    plain = game.build(log, SIMS, who, {"game": "x"}, None, snaps)
    raw, moved = {p["id"]: p["stats"] for p in plain["players"]}, 0
    for p in main["players"]:
        for s, x in p["stats"].items():
            if "line" in x:
                assert x["line"]["own"] == {k: raw[p["id"]][s][k] for k in ("mean", "q")}
                moved += x["mean"] != x["line"]["own"]["mean"]
    assert moved > 5
