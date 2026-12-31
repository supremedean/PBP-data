"""The page's sums for a game with any players in or out (whatif-nba.js) must be the ones nba/players.py and openers/nba.py would do."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nba import live, players, sample, strength, whatif
from nba.engine import B, RATES
from nba.project import simulate

ROOT, SIMS = Path(__file__).resolve().parents[2], 6000
CLUB = lambda t: {"id": t, "abbr": sample.CLUBS[t][0], "name": sample.CLUBS[t][1], "color": sample.CLUBS[t][2]}
CODE = """
const W = require(process.argv[1]), fs = require("fs"), dir = process.argv[2], tasks = JSON.parse(process.argv[3]), get = async p => JSON.parse(fs.readFileSync(dir + "/" + p));
(async () => {
  const out = [];
  for (const { home, away, neutral, change, own, count, rest = [2, 2], minutes = {}, lines } of tasks) {
    const m = await W.load(get, home, away, { neutral, rest }), chance = m.teams.map(t => Object.fromEntries(t.players.map(p => [p.id, change[p.id] === "in" ? 1 : change[p.id] === "out" ? 0 : p.chance])));
    const plain = s => ({ pace: s.pace, sides: s.sides.map(x => x.players.map(p => [p.key, p.minutes, p.play, p.fit, p.spread, p.starter, ...p.rates])) });
    const rough = W.setup(m.model, m.home, m.clubs, m.teams, chance, undefined, { rest }), r = { rough: plain(rough), aimed: plain(W.setup(m.model, m.home, m.clubs, m.teams, chance, own, { rest })), lines: W.lines(m.model, m.home, m.clubs, m.teams, rough, [112.5, 108], neutral, rest) };
    if (count) { const p = await W.play(m, { players: Object.fromEntries([...new Set([...Object.keys(change), ...Object.keys(minutes)])].map(k => [k, { play: change[k], minutes: minutes[k] }])), lines }, () => {}, { rough: 4000, trials: [250, 250, 500, 5000], count }), avg = l => l.reduce((a, b) => a + b, 0) / l.length; r.result = { margin: p.margin, total: p.total, score: p.score.map(avg), players: p.players.map(q => [q.id, q.dials.minutes, q.plays, ...["PTS", "REB", "AST", "3PM", "PRA"].map(k => q.stats[k].length ? avg(q.stats[k]) : 0)]) }; }
    out.push(r);
  }
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """The made-up league of nba/sample.py, saved as the page reads it."""
    state, ratings, clubs, everyone, facts = sample.league()
    folder = tmp_path_factory.mktemp("whatif")
    m = whatif.model()
    whatif.save(folder, whatif.build(state, ratings, clubs, sample.TIP), m)
    return state, ratings, everyone, facts, folder


def ours(world, home, away, neutral, change, own, rest=(2, 2)):
    """The game as the simulator takes it, with `change` as the page gives it."""
    state, _, everyone, facts, _ = world
    g = {"game_id": 1, "season": 2027, "tip": sample.TIP, "home_id": home, "away_id": away, "home": CLUB(home), "away": CLUB(away), "neutral": neutral, "spread": own and own[0], "total": own and own[1]}
    now = {p: f | {"chance": {"in": 1., "out": 0.}.get(change.get(str(p)), f["chance"])} for p, f in facts.items()}
    sides = []
    for t in (home, away):
        rows = [r for r in everyone[t] if now[r["player"]]["chance"] > 0]
        sides.append((t, rows, [f | {"back_to_back": rest[t == away] < 1.6} for f in state.expected(g, t, rows, now)]))
    return g, sides, [(t, state.team(state.made, t), state.team(state.allowed, t)) for t in (home, away)]


def model_lines(world, x, sims, rest=(2, 2)):
    """nba/strength.py's spread and total for a game, given a rough simulation's average score."""
    state, ratings = world[:2]
    change = [strength.change(state, t, feats, players.params()) for t, _, feats in x[1]]
    return strength.lines(strength.params(), change, [ratings.luck(t) for t, *_ in x[1]], ratings.expect(x[0]["home_id"], x[0]["away_id"], x[0]["neutral"]), sims, rest, x[0]["neutral"], False)


def page(folder, tasks):
    done = subprocess.run(["node", "-e", CODE, ROOT / "whatif-nba.js", folder, json.dumps(tasks)], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


CHANGES = [{}, {"105": "in"}, {"100": "out"}, {"100": "out", "104": "out", "205": "in"}, {"103": "out", "110": "in", "201": "out", "202": "out"}, {"109": "out", "203": "in", "209": "out"}]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_minutes_and_rates_are_the_simulators_own(world):
    own = [-4.5, 226.5]
    tasks = [{"home": "AAA", "away": "BBB", "neutral": i % 2 == 1, "change": c, "own": own, "rest": [[2, 2], [1, 3]][i % 2]} for i, c in enumerate(CHANGES)]
    for task, got in zip(tasks, page(world[4], tasks)):
        for name, line in (("rough", None), ("aimed", own)):
            t, who = players.teams([x := ours(world, 1, 2, task["neutral"], task["change"], line, task["rest"])], players.params())
            assert got[name]["pace"] == pytest.approx(t.pace[0], rel=1e-4)
            for j in (0, 1):
                mine = {str(r["player"]): [t.minutes[0, j, k], t.play[0, j, k], t.fit[0, j, k], t.spread[0, j, k], t.starter[0, j, k], *t.rates[0, j, k]] for _, side, k, r in who if side == j}
                theirs = {p[0]: p[1:] for p in got[name]["sides"][j]}
                assert mine.keys() == theirs.keys()
                for p in mine:
                    # A number rounded for the file can fall on the other side of a few cuts among thousands.
                    assert theirs[p] == pytest.approx(mine[p], rel=.01), (task["change"], name, p, RATES)
        x = ours(world, 1, 2, task["neutral"], task["change"], None, task["rest"])
        assert got["lines"] == pytest.approx(model_lines(world, x, (112.5, 108), task["rest"]), abs=.02)


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_changed_game_comes_out_like_the_openers_would(world):
    change = {"100": "out", "205": "in"}
    r = page(world[4], [{"home": "AAA", "away": "BBB", "neutral": False, "change": change, "own": [-4.5, 226.5], "count": SIMS}])[0]["result"]
    p, x = players.params(), ours(world, 1, 2, False, change, None)
    rough = simulate([x], p, 3, 4000, anchored=False)[0]
    own = model_lines(world, x, rough.score.mean(0, dtype=float))
    assert -r["margin"] == pytest.approx(own[0], abs=1) and r["total"] == pytest.approx(own[1], abs=1)
    assert r["score"][0] - r["score"][1] == pytest.approx(r["margin"], abs=1) and sum(r["score"]) == pytest.approx(r["total"], abs=1.5)
    sim, who = simulate([ours(world, 1, 2, False, change, own)], p, 5, SIMS, trials=(250, 250, 500, 5000))
    theirs, z = {q[0]: q[1:] for q in r["players"]}, []
    assert "100" not in theirs and "205" in theirs
    for _, j, k, row in who:
        box, got = sim.box[:, j, k].astype(int), theirs[str(row["player"])]
        on = box[:, B["SEC"]] > 0
        assert got[1] == pytest.approx(on.mean(), abs=.04)
        if on.mean() < .1:
            continue
        assert got[0] == pytest.approx(box[on, B["SEC"]].mean() / 60, abs=1.2)
        for i, stat in enumerate((("PTS",), ("REB",), ("AST",), ("3PM",), ("PTS", "REB", "AST"))):
            v = box[on][:, [B[s] for s in stat]].sum(1)
            z.append((got[2 + i] - v.mean()) / (v.std() * (2 / on.sum()) ** .5 + .01 * v.mean()))
    assert max(map(abs, z)) < 4.5 and np.std(z) < 1.5


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_minutes_and_lines_come_out_as_asked(world):
    base = {"home": "AAA", "away": "BBB", "neutral": False, "own": [-4.5, 226.5], "count": 3000}
    usual, r = (v["result"] for v in page(world[4], [base | {"change": {}}, base | {"change": {"104": "out"}, "minutes": {"100": 24, "105": 30}, "lines": {"spread": -9.5, "total": 240}}]))
    before, after = ({p[0]: p[1:] for p in v["players"]} for v in (usual, r))
    assert (r["margin"], r["total"]) == (9.5, 240) and r["score"][0] - r["score"][1] == pytest.approx(9.5, abs=1) and sum(r["score"]) == pytest.approx(240, abs=1.5)
    # The man ruled out before plays when he is given minutes, and nobody else's minutes go missing.
    assert after["100"][0] == pytest.approx(24, abs=1.3) and after["105"][0] == pytest.approx(30, abs=1.3) and "104" not in after
    assert before["100"][0] > 28 and after["100"][2] < before["100"][2] - 3
    assert sum(p[0] * p[1] for k, p in after.items() if k[0] == "1") == pytest.approx(sum(p[0] * p[1] for k, p in before.items() if k[0] == "1"), abs=2)


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_side_needs_eight_men(world):
    with pytest.raises(AssertionError, match="at least eight"):
        page(world[4], [{"home": "AAA", "away": "BBB", "neutral": False, "change": {f"10{k}": "out" for k in range(4)}, "own": [-4.5, 226.5], "count": 10}])


def test_the_files_are_published_only_when_whole(monkeypatch, tmp_path):
    from sim import live as shared
    monkeypatch.setattr(live, "OUT", tmp_path / "made")
    monkeypatch.setattr(live, "DATA", tmp_path / "data")
    sent, clubs = [], [f"T{k}" for k in range(30)]

    def run(*command, timeout):
        folder = Path(command[command.index("--out") + 1]) / "whatif"
        folder.mkdir(parents=True)
        for name in ("index", "model", *clubs):
            (folder / f"{name}.json").write_text(json.dumps({"teams": {k: {} for k in clubs}}))

    def publish(message, change, paths):
        change()
        sent.append(paths)
        return True
    monkeypatch.setattr(shared, "sh", run)
    monkeypatch.setattr(shared, "publish", publish)
    assert live.refresh_whatif() and sent == [("data/sim-nba/whatif",)]
    assert len(list((tmp_path / "data" / "whatif").iterdir())) == 32
    clubs.pop()
    assert not live.refresh_whatif() and len(sent) == 1
