"""The shadow run: what the live run saves, what a forecast may know, and how it is graded. Small fake models, no downloads."""
import copy
import json
from datetime import timedelta

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from nba import export, live, players, sample
from nba.challenger import build, fit, shadow

TIP = sample.TIP
ago = lambda hours: live.iso(TIP - timedelta(hours=hours))


def season(games=8):
    """[(game, sides)], two days apart, the last one a day and a half before TIP."""
    rng = np.random.default_rng(1)
    return [({"game_id": i, "season": 2027, "season_type": 2, "tip": TIP - timedelta(days=2 * (games - i) - .5), "home_id": 1, "away_id": 2, "spread": -3., "total": 220.},
             [(t, sample.box(rng, t)) for t in (1, 2)]) for i in range(games)]


def entry(at=ago(3), home_by=4.5, props=None):
    who = {w: [[t * 100 + k, f"P{t}{k}", "GGFFCGF"[k], .6 if k == 6 else 1., None] for k in range(7)] for w, t in (("home", 1), ("away", 2))}
    props = {"100|PTS": [15.5, -120, -102, .55, .52], "101|REB": [5, -110, -110, .4, .45], "200|PRA": [24.5, -130, 100, .6, .55]} if props is None else props
    return {"at": at, "lineups": False, "home_by": home_by, "total": 220., "season": 2027, "season_type": 2, "teams": [1, 2], "who": who,
            "means": {k: 16. for k in props}, "minutes": {k.split("|")[0]: 30. for k in props}, "props": props}


class Fake:
    """A model that gives every player the same spread of counts, and keeps the rows it was asked about."""

    def __init__(self, probs=None):
        self.probs, self.seen = probs or [1 / 31] * 31, []

    def predict(self, d):
        self.seen.append(d)
        mean = float(np.arange(len(self.probs)) @ self.probs)
        return pl.concat([d.select("player").with_columns(stat=pl.lit(s), c_mean=pl.lit(mean), c_minutes=pl.lit(28.), c_probs=pl.lit(pl.Series([self.probs], dtype=pl.List(pl.Float64))).first()) for s in fit.PROPS])


def publish(folder, espn, *entries, tip=TIP):
    (folder / "past").mkdir(parents=True, exist_ok=True)
    (folder / "past" / f"{espn}.json").write_text(json.dumps({"game": f"nba-{espn}", "tip": live.iso(tip), "inputs": list(entries)}))


def go(tmp_path, mark="aaaa", model=None, finished=lambda espn: None, games=None, at=TIP + timedelta(hours=5)):
    model = model or Fake()
    return shadow.run(tmp_path / "data", tmp_path / "out", lambda: ({False: model, True: model}, mark), lambda: build.History(games or season()), finished, at)


def page(tmp_path, espn=900):
    return json.loads((tmp_path / "out" / "games" / f"{espn}.json").read_text())


def ruled(mark):
    """The group a model's forecasts are kept under: the model and the rules they were made by."""
    return f"{mark}-r{shadow.RULES}"


def tallied(tmp_path, mark=ruled("aaaa")):
    return json.loads((tmp_path / "out" / "record.json").read_text())["models"][mark]


def box(**stats):
    """What nba.record.finished gives: {player: stats} for those who played."""
    return (110, 100), {int(k[1:]): {s: v for s in fit.PROPS} | {"MIN": 30.} for k, v in stats.items()}


# ---- what the live run saves

@pytest.fixture(scope="module")
def builds():
    """The first made-up game, built with and without what the run knew."""
    x, facts, outs, lines, extras = sample.games()[0]
    who = {w: live.saw(rows, facts) for w, (_, rows, _) in zip(("home", "away"), x[1])}
    make = lambda **more: export.build(x, p=players.params(), facts=facts, outs=outs, lines=lines, at=ago(1), sims=600, seed=7, trust=export.load_trust(), props_at=ago(1), **extras, **more)
    return make(), make(who=who), who


def test_saving_what_the_run_knew_changes_nothing_else(builds):
    (main, row, replay, past), (main2, row2, replay2, past2), who = builds
    assert json.dumps([main, row, replay]) == json.dumps([main2, row2, replay2])
    inputs = past2["inputs"]
    assert past == {k: v for k, v in past2.items() if k != "inputs"} and "inputs" not in past
    [e] = inputs
    assert e["who"] == who and e["props"] == past["props"] and set(e["means"]) == set(e["props"]) and e["teams"] == [1, 2]
    assert {k.split("|")[0] for k in e["props"]} <= set(e["minutes"])
    assert who["home"][0] == [100, "Player A1", "G", 1., 1.]


def test_the_first_run_with_props_and_the_newest_are_kept(tmp_path, builds):
    main, row, replay, past = builds[1]

    def put(hours, props=past["props"]):
        new = copy.deepcopy(past) | {"as_of": ago(hours)}
        new["inputs"][0] |= {"at": ago(hours), "props": props}
        live.save(tmp_path / "raw", main, row, replay, new)
        live.take([row], tmp_path / "raw", tmp_path / "site", TIP - timedelta(hours=hours))
        return [e["at"] for e in json.loads((tmp_path / "site" / "past" / f"{row['espn']}.json").read_text()).get("inputs", [])]

    assert put(36, {}) == [ago(36)]
    assert put(10) == [ago(10)]
    assert put(3) == [ago(10), ago(3)]
    assert put(1) == [ago(10), ago(1)]


def test_an_old_file_without_inputs_and_a_broken_one_do_not_stop_a_run(tmp_path, builds):
    main, row, replay, past = builds[1]
    old = tmp_path / "site" / "past" / f"{row['espn']}.json"
    for before in (builds[0][3] | {"first": {}}, {"inputs": "nonsense"}):
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text(json.dumps(before))
        live.save(tmp_path / "raw", main, row, replay, past)
        live.take([row], tmp_path / "raw", tmp_path / "site", TIP - timedelta(hours=1))
        assert json.loads(old.read_text())["inputs"] == past["inputs"]


# ---- what a forecast may know

def test_rows_are_what_a_history_cut_at_each_tip_gives(monkeypatch):
    games = season(6)
    monkeypatch.setattr(build, "box", lambda seasons: games)
    whole = build.rows([2027], 2027)
    each = []
    for game, sides in games:
        past = build.History([x for x in games if x[0]["tip"] + build.OVER <= game["tip"]])
        past.until(game["tip"])
        each += past.ask(game, [(t, build.available(rs)) for t, rs in sides])
    assert_frame_equal(whole, pl.DataFrame(each, infer_schema_length=None), check_exact=True)


def test_history_stops_at_the_time_of_the_live_run(tmp_path):
    games = season()
    late = ({"game_id": 99, "season": 2027, "season_type": 2, "tip": TIP - timedelta(hours=6)}, games[0][1])  # over at TIP - 2.5h
    seen = []
    for name, extra in (("before", []), ("after", [late])):
        model = Fake()
        publish(tmp_path / name / "data", 900, entry(ago(3)))
        assert go(tmp_path / name, model=model, games=games + extra) == 0
        seen.append(model.seen[-1])
    assert_frame_equal(*seen)
    model = Fake()
    publish(tmp_path / "later" / "data", 900, entry(ago(2)))
    assert go(tmp_path / "later", model=model, games=games + [late]) == 0
    assert not model.seen[-1].equals(seen[0])


def test_the_spread_is_the_home_teams_line_and_nobody_is_left_out(tmp_path):
    publish(tmp_path / "data", 900, entry(home_by=4.5))  # the home team is favored by 4.5
    model = Fake()
    assert go(tmp_path, model=model) == 0
    d = model.seen[0]
    assert len(d) == 14 and set(d["n_avail"]) == {7}  # likelier to play than not, so he counts too
    assert d.filter(pl.col("home") == 1)["team_spread"].unique().to_list() == [-4.5]
    assert d.filter(pl.col("home") == 0)["team_spread"].unique().to_list() == [4.5]
    assert d.filter(pl.col("home") == 1)["team_total"].unique().to_list() == [112.25]


def test_a_doubtful_player_counts_only_for_himself(tmp_path):
    e = entry(props={"100|PTS": [15.5, -120, -102, .55, .52], "106|PTS": [5.5, -110, -110, .5, .5]})
    for w in ("home", "away"):
        e["who"][w][6][3] = .2  # 106 has a line, 206 has none
    publish(tmp_path / "data", 900, e)
    model = Fake()
    assert go(tmp_path, model=model) == 0
    likely, his = model.seen
    count = lambda d: dict(d.group_by("home").len().iter_rows())
    assert count(likely) == {1: 6, 0: 6} and not {106, 206} & set(likely["player"])
    assert count(his) == {1: 7, 0: 6} and 106 in set(his["player"])
    assert [r[0] for r in page(tmp_path)["entries"][0]["rows"]] == [100, 106]


def test_a_doubtful_man_does_not_change_his_teammates_numbers(tmp_path):
    class Counts(Fake):
        """Gives everyone the number of men available as his average."""
        def predict(self, d):
            return super().predict(d).drop("c_mean").join(d.select("player", c_mean=pl.col("n_avail").cast(pl.Float64)), on="player")
    e = entry(props={"100|PTS": [15.5, -120, -102, .55, .52], "106|PTS": [5.5, -110, -110, .5, .5]})
    e["who"]["home"][6][3] = .2
    publish(tmp_path / "data", 900, e)
    assert go(tmp_path, model=Counts()) == 0
    rows = [dict(zip(shadow.COLUMNS, r)) for r in page(tmp_path)["entries"][0]["rows"]]
    assert {r["player"]: r["challenger_mean"] for r in rows} == {100: 6., 106: 7.}


def test_chances_leave_pushes_out_and_the_blend_is_half_and_half(tmp_path):
    probs = [0.] * 31
    probs[4], probs[5], probs[6] = .2, .5, .3
    publish(tmp_path / "data", 900, entry(props={"101|REB": [5, -110, -110, .4, .45], "100|TOV": [2.5, -110, -110, .5, .5], "200|PTS": [5.5, -300, None, .2, .2]}))
    assert go(tmp_path, model=Fake(probs)) == 0
    rows = [dict(zip(shadow.COLUMNS, r)) for r in page(tmp_path)["entries"][0]["rows"]]
    assert [r["stat"] for r in rows] == ["REB", "PTS"]  # the challenger has no turnovers
    assert rows[0]["challenger"] == .6 and rows[0]["blend"] == .5 and rows[0]["book"] == .5 and rows[0]["live_shown"] == .45
    assert rows[1]["book"] == round(.75 / export.VIG, 4)


# ---- grading

def test_a_player_who_sat_is_void_and_a_push_grades_nothing(tmp_path):
    publish(tmp_path / "data", 900, entry())
    assert go(tmp_path, finished=lambda espn: box(p100=20, p101=5)) == 0  # 101 lands on his line of 5, 200 does not play
    assert set(page(tmp_path)["result"]) == {"100", "101"}
    last = tallied(tmp_path)["last"]
    assert last["props"] == 1 and last["games"] == 1 and list(last["stats"]) == ["PTS"]
    assert last["brier"]["live_raw"] == pytest.approx((.55 - 1) ** 2) and last["brier"]["live_shown"] == pytest.approx((.52 - 1) ** 2)
    assert last["minutes"] == {"n": 2, "miss": {"live": 0., "challenger": 2.}, "challenger-live": [2., 0.]}
    assert tallied(tmp_path)["verdict"] == {"games": 1, "blend": "too early", "challenger": "too early"}


def test_first_and_last_forecasts_are_graded_apart(tmp_path):
    publish(tmp_path / "data", 900, entry(ago(30), props={"100|PTS": [15.5, -110, -110, .9, .8]}))
    assert go(tmp_path) == 0
    publish(tmp_path / "data", 900, entry(ago(30)), entry(ago(1), props={"100|PTS": [15.5, -110, -110, .6, .55]}))
    assert go(tmp_path, finished=lambda espn: box(p100=20)) == 0
    assert [e["at"] for e in page(tmp_path)["entries"]] == [ago(30), ago(1)]
    got = tallied(tmp_path)
    assert got["first"]["brier"]["live_raw"] == pytest.approx(.01) and got["last"]["brier"]["live_raw"] == pytest.approx(.16)


def test_a_correction_is_graded_again_for_three_days(tmp_path):
    publish(tmp_path / "data", 900, entry())
    assert go(tmp_path, finished=lambda espn: box(p100=20)) == 0
    before = tallied(tmp_path)["last"]["brier"]
    assert go(tmp_path, finished=lambda espn: box(p100=10)) == 0
    assert page(tmp_path)["result"]["100"]["PTS"] == 10 and tallied(tmp_path)["last"]["brier"] != before
    assert go(tmp_path, finished=lambda espn: box(p100=30), at=TIP + timedelta(days=4)) == 0
    assert page(tmp_path)["result"]["100"]["PTS"] == 10

    def down(espn):
        raise OSError("ESPN")
    assert go(tmp_path, finished=down) == 0  # a second look that fails changes nothing and is not an error


def made_up(tmp_path, n, challenger, hit=20):
    """n graded games where the live chance is .5, the challenger's is `challenger` and every over comes in."""
    (tmp_path / "out" / "games").mkdir(parents=True, exist_ok=True)
    for i in range(n):
        c = challenger + .001 * (i % 7)
        row = [100, "P", "PTS", 15.5, -110, -110, .5, .5, .5, c, (.5 + c) / 2, 16., 17., 30., 28.]
        (tmp_path / "out" / "games" / f"{1000 + i}.json").write_text(json.dumps({"game": "g", "espn": str(1000 + i), "tip": live.iso(TIP + timedelta(hours=i)), "made": "", "model": ruled("aaaa"),
                                                                           "entries": [{"at": ago(1), "model": ruled("aaaa"), "rows": [row]}], "result": {"100": {"PTS": hit, "MIN": 30}}}))


@pytest.mark.parametrize("n, challenger, want", [(149, .7, "too early"), (150, .7, "passes"), (150, .3, "fails")])
def test_the_verdict(tmp_path, n, challenger, want):
    made_up(tmp_path, n, challenger)
    assert shadow.tally(tmp_path / "out") == 0
    v = tallied(tmp_path)["verdict"]
    assert v["blend"] == want and v["challenger"] == want and v["games"] == n


def test_a_verdict_is_given_once(tmp_path):
    made_up(tmp_path, 150, .7)
    shadow.tally(tmp_path / "out")
    made_up(tmp_path, 400, .3)
    shadow.tally(tmp_path / "out")
    assert tallied(tmp_path)["verdict"]["blend"] == "passes" and tallied(tmp_path)["last"]["games"] == 400


def test_one_worse_prop_type_fails_it():
    s = {"blend-live": [-.01, -5], "stats": {"PTS": {"blend-live": [-.02, -6]}, "BLK": {"blend-live": [.01, 2.1]}}, "pra_mean": {"blend-live": [0, 0]}}
    assert not shadow.passes(s, "blend")
    s["stats"]["BLK"]["blend-live"] = [.01, 1.9]
    assert shadow.passes(s, "blend")
    assert not shadow.passes(s | {"pra_mean": {"blend-live": [.3, 2.5]}}, "blend")


# ---- faults

def test_one_broken_game_does_not_stop_the_others(tmp_path, monkeypatch):
    publish(tmp_path / "data", 900, entry())
    publish(tmp_path / "data", 901, entry(props={"999|PTS": [15.5, -110, -110, .5, .5]}))  # a player nobody listed
    (tmp_path / "data" / "past" / "902.json").write_text("{")
    monkeypatch.setattr(shadow.fit, "load_models", lambda folder: ({False: Fake()}, "aaaa"))
    monkeypatch.setattr(shadow, "history", lambda: build.History(season()))
    monkeypatch.setattr(shadow.record, "finished", lambda espn: box(p100=20))
    monkeypatch.setattr(shadow, "now", lambda: TIP + timedelta(hours=5))
    args = ["--out", str(tmp_path / "out"), "--data", str(tmp_path / "data"), "--model", "unused"]
    assert shadow.main(args) == 1
    assert [f.name for f in (tmp_path / "out" / "games").iterdir()] == ["900.json"] and tallied(tmp_path)["last"]["games"] == 1
    (tmp_path / "data" / "past" / "901.json").unlink()
    (tmp_path / "data" / "past" / "902.json").unlink()
    assert shadow.main(args) == 0


def test_a_new_model_starts_its_own_groups(tmp_path):
    publish(tmp_path / "data", 900, entry(ago(30)))
    assert go(tmp_path, "aaaa") == 0
    publish(tmp_path / "data", 900, entry(ago(30)), entry(ago(1)))
    assert go(tmp_path, "bbbb", finished=lambda espn: box(p100=20)) == 0
    assert [e["model"] for e in page(tmp_path)["entries"]] == [ruled("aaaa"), ruled("bbbb")] and page(tmp_path)["model"] == ruled("bbbb")
    for mark in ("aaaa", "bbbb"):
        assert tallied(tmp_path, ruled(mark))["last"]["games"] == 1


def test_a_saved_model_forecasts_the_same(tmp_path):
    rng = np.random.default_rng(0)
    X, m = rng.random((400, 2)), fit.Model()
    tree = lambda y: fit.train(X, y, {"min_data_in_leaf": 5}, 5)
    m.f, m.lineups, m.s = ["a", "b"], False, {"scale": None}
    m.play, m.min, m.q, m.rate = tree(X[:, 0]), tree(30 * X[:, 1]), [tree(20 * X[:, 0] + i) for i in range(10)], {s: fit.train(np.column_stack([X, X[:, 0]]), X[:, 1], {"min_data_in_leaf": 5}, 5) for s in fit.OUT}
    for name in fit.FILES.values():
        m.dump(tmp_path / name)
    models, mark = fit.load_models(tmp_path)
    d = pl.DataFrame(X[:20], schema=["a", "b"])
    for a, b in zip(m.raw(d)[:3], models[True].raw(d)[:3]):
        assert np.array_equal(a, b)
    assert fit.load_models(tmp_path)[1] == mark and len(mark) == 10
