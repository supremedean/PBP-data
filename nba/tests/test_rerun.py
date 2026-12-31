"""Games played in the visitor's browser (nba-engine.js) must come out like the engine's own."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from nba import export, players, replay, rerun, sample
from nba.engine import B
from nba.project import simulate

ROOT, SIMS, TIMES = Path(__file__).resolve().parents[2], 10_000, 2
STATS = ("PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", "PF", "FGA", "FTA", "FTM", "SEC", "ON", "OUT")
CODE = """
const [E, setup, n] = [require(process.argv[1]), require(process.argv[2]), +process.argv[3]], g = E.prepare(setup), sum = {}, sq = {};
const add = (c, k, v = 1) => { c[k] = (c[k] || 0) + v; };
for (let i = 0; i < n; i++) {
  const seed = i * 7919 + 1, r = g.play(seed), [h, a] = r.score, c = { home: h, away: a, margin: h - a, total: h + a, homeWin: +(h > a), square: (h - a) ** 2, near: +(Math.abs(h - a) < 4), far: +(Math.abs(h - a) > 19) };
  if (i < 200 && String(g.score(seed)) !== String(r.score)) throw new Error("the short way played another game");
  for (const e of r.events) {
    const p = "p" + e.who + " ", pts = e.kind === "MAKE" ? e.n : e.kind === "FT" ? e.n % 10 : 0, left = e.quarter < 4 || e.end > 120 ? "" : " late";
    add(c, `${e.kind} ${e.n} ${e.side}`); add(c, `points ${e.quarter} ${e.side}${left}`, pts); add(c, "win", e.win); add(c, "clock " + e.quarter, e.end);
    if (pts) add(c, p + "PTS", pts);
    if (e.kind === "ORB" || e.kind === "DRB") add(c, p + "REB");
    if (["AST", "STL", "BLK", "TOV"].includes(e.kind)) add(c, p + e.kind);
    if (e.kind === "MAKE" || e.kind === "MISS") add(c, p + "FGA");
    if (e.kind === "MAKE" && e.n === 3) add(c, p + "3PM");
    if (e.kind === "FT") { add(c, p + "FTA", Math.floor(e.n / 10)); add(c, p + "FTM", e.n % 10); }
  }
  r.seconds.forEach((v, j) => { c[`p${j} SEC`] = v; c[`p${j} ON`] = +(v > 0); });
  r.fouls.forEach((v, j) => { c[`p${j} PF`] = v; c[`p${j} OUT`] = +(v >= 6); });
  // Squares, so that a night's swings are compared too, not only averages.
  for (const k of Object.keys(c)) if (/^p\\d+ (PTS|REB|AST|SEC)$/.test(k)) c[k + " square"] = c[k] ** 2;
  for (const k in c) { add(sum, k, c[k]); add(sq, k, c[k] ** 2); }
}
console.log(JSON.stringify([sum, sq]));
"""


def python_side(sim, who, curve):
    """The same totals per simulation from the engine."""
    e, n, (h, a) = replay.events(sim), sim.n, sim.score.T.astype(int)
    count = lambda m, w=None: np.bincount(e["sim"][m], None if w is None else w[m], n).astype(float)
    out = {"home": h, "away": a, "margin": h - a, "total": h + a, "homeWin": h > a, "square": (h - a) ** 2, "near": abs(h - a) < 4, "far": abs(h - a) > 19}
    clock, pts = np.ceil(e["clock"]), replay.points(e)
    late = (e["period"] >= 4) & (clock <= 120)
    for side in (0, 1):
        for q in range(1, 12):
            for name, m in (("", ~late), (" late", late)):
                out[f"points {q} {side}{name}"] = count((e["period"] == q) & (e["side"] == side) & m, pts)
        for k, kind in enumerate(replay.KINDS):
            for v in np.unique(e["n"][e["kind"] == k]):
                out[f"{kind} {v} {side}"] = count((e["kind"] == k) & (e["n"] == v) & (e["side"] == side))
    out |= {f"clock {q}": count(e["period"] == q, clock) for q in range(1, 12)}
    signed = np.cumsum(pts * np.where(e["side"] == 0, 1, -1))
    first = np.searchsorted(e["sim"], np.arange(n))
    lead = signed - np.r_[0, signed][first][e["sim"]]
    left = np.where(e["period"] <= 4, (4 - e["period"]) * 720. + e["clock"], e["clock"])
    out["win"] = count(np.ones(len(pts), bool), replay.chances(curve, left, lead))
    at = 0
    for _, j, k, _ in sorted(who, key=lambda w: w[1]):
        if not sim.teams.minutes[0, j, k] > 0:
            continue
        box = sim.box[:, j, k].astype(int)
        out |= {f"p{at} {s}": box[:, B[s]] for s in STATS if s in B} | {f"p{at} ON": box[:, B["SEC"]] > 0, f"p{at} OUT": box[:, B["PF"]] >= 6}
        out |= {f"p{at} {s} square": box[:, B[s]] ** 2 for s in ("PTS", "REB", "AST", "SEC")}
        at += 1
    return out


@pytest.fixture(scope="module")
def nights():
    return sample.games()


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("game", [0, 1, 2], ids=["lineups announced", "a player in doubt", "before the report"])
def test_browser_games_match_the_engine(game, nights, tmp_path):
    x = nights[min(game, 1)][0]
    if game == 2:  # what nba/early.py adds: fairer chances, and one man for those nobody expects
        x = x[0], [(t, rows, [f | {"chance": f["chance"] * .93, "sure": f["chance"], "others": 11.2} for f in feats]) for t, rows, feats in x[1]], x[2]
    sim, who = simulate([x], players.params(), 3, SIMS, trials=(250, 250, 500, 5000), log=True)
    who = replay.everyone(sim, who)
    curve = replay.win_curve(replay.events(sim), (sim.score[:, 0] > sim.score[:, 1]).astype(float), SIMS)
    setup, n = rerun.setup(sim, who, curve), SIMS * TIMES
    assert any(p["fit"] < 1 for s in setup["sides"] for p in s["players"]) == bool(game)
    (tmp_path / "setup.json").write_text(json.dumps(setup))
    run = subprocess.run(["node", "-e", CODE, ROOT / "nba-engine.js", tmp_path / "setup.json", str(n)], capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    total, square = json.loads(run.stdout)
    z, ours = {}, python_side(sim, who, curve)
    assert {k for k, v in total.items() if v >= 200} <= set(ours)
    for k, v in ours.items():
        v = np.asarray(v, float)
        mean, seen = total.get(k, 0) / n, v.mean() * SIMS + total.get(k, 0)
        if seen >= 50 and v.var():
            z[k] = (v.mean() - mean) / np.sqrt(v.var() / SIMS + max(square.get(k, 0) / n - mean ** 2, 0) / n)
    print(len(z), np.std(list(z.values())), sorted(((round(float(v), 1), k) for k, v in z.items()), key=lambda t: -abs(t[0]))[:12])
    assert len(z) > 300
    assert {k: round(float(v), 1) for k, v in z.items() if abs(v) > 4.5} == {}
    # Chance alone gives a spread of 1. A small difference in many places would widen it.
    assert np.std(list(z.values())) < 1.25


def test_every_game_file_can_be_played_again(nights):
    x, facts, outs, lines, extras = nights[0]
    main, *_ = export.build(x, p=players.params(), facts=facts, outs=outs, lines=lines, at="2027-01-09T23:30:00Z", sims=300, seed=7, trust=export.load_trust(), props_at="2027-01-09T23:30:00Z", **extras)
    s = main["setup"]
    assert s["format"] == rerun.FORMAT and len(json.dumps(s, separators=(",", ":"))) < 20_000
    for side in s["sides"]:
        assert 8 <= len(side["players"]) <= 20 and abs(sum(p["minutes"] for p in side["players"]) - 240) < 60
        assert all(len(p["rates"]) == 16 for p in side["players"])
