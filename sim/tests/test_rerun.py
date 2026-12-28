"""Games played in the visitor's browser (sim-engine.js) must come out like the engine's own."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from sim.engine import game as gm
from sim.engine.cast import box_score
from sim.export import rerun, sample
from sim.models.league import League

ROOT, SIMS, TIMES = Path(__file__).resolve().parents[2], 10_000, 2
BOX = {"ATT": "pass_att", "CMP": "completions", "PASSY": "pass_yards", "PASSTD": "pass_td", "INT": "interceptions", "TGT": "targets", "REC": "receptions", "RECY": "rec_yards", "LONGREC": "long_rec", "RUSH": "carries", "RUSHY": "rush_yards", "RUSHTD": "rush_td"}
CODE = """
const [E, P, engine, setup, n, live] = [require(process.argv[1]), require(process.argv[2]), require(process.argv[3]), require(process.argv[4]), +process.argv[5], JSON.parse(process.argv[6])], g = E.prepare(engine, setup, live), sum = {}, sq = {};
const add = (c, k, v = 1) => { c[k] = (c[k] || 0) + v; };
for (let i = 0; i < n; i++) {
  const r = g.play(i * 7919 + 1), c = { home: r.score[0], away: r.score[1], margin: r.score[0] - r.score[1], total: r.score[0] + r.score[1], homeWin: +(r.score[0] > r.score[1]), square: (r.score[0] - r.score[1]) ** 2 };
  for (const p of r.plays) { add(c, `kind ${p.kind} ${p.side}`); add(c, `result ${p.kind} ${p.result}`); add(c, `scored ${p.scored}`); add(c, `quarter ${p.quarter}`); add(c, `yards ${p.kind}`, p.gain); add(c, `clock ${p.kind}`, p.used); add(c, "win", p.win); }
  for (const [w, b] of P.boxOf(r.plays)) for (const k in b) c[`${g.names[w][0]} ${k}`] = b[k];
  for (const k in c) { add(sum, k, c[k]); add(sq, k, c[k] ** 2); }
}
console.log(JSON.stringify([sum, sq]));
"""


def python_side(game, log, setup):
    """The same totals per sim from the engine's log."""
    log, n, out = {k: v.astype(np.int64) for k, v in log.items()}, game.n, {}
    count = lambda m, w=None: np.bincount(log["sim"][m], None if w is None else w[m], minlength=n).astype(float)
    h, a = game.score
    out |= {"home": h, "away": a, "margin": h - a, "total": h + a, "homeWin": h > a, "square": (h - a) ** 2}
    for k in range(len(gm.KINDS)):
        here = log["kind"] == k
        out |= {f"kind {k} {s}": count(here & (log["off"] == s)) for s in (0, 1)} | {f"result {k} {r}": count(here & (log["result"] == r)) for r in range(8)}
        out |= {f"yards {k}": count(here, log["yards"]), f"clock {k}": count(here, log["clock"] - log["end_clock"])}
    out |= {f"scored {s}": count(log["scored"] == s) for s in range(5)} | {f"quarter {q}": count(log["qtr"] == q) for q in range(1, 8)}
    box = box_score(game, log)
    for s, team in enumerate(setup["sides"]):
        for j, p in enumerate(team["players"]):
            out |= {f"{p['name']} {k}": box[v][s, j] for k, v in BOX.items()}
    return out


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
@pytest.mark.parametrize("playoff, live", [(False, False), (True, False), (False, True)], ids=["regular", "playoff", "under way"])
def test_browser_games_match_the_engine(playoff, live, tmp_path):
    g, league, rng = sample.GAMES[playoff], League(), np.random.default_rng(6)
    cast, usage = sample.dressed(g, SIMS, 8)
    # Every shift the engine reads, plus weather that differs from sim to sim. The page keeps 100 versions of it, so the engine gets the same 100.
    names = ["passes", "sack", "scramble", "air", "intercept", "complete", "after_catch", "run_yards", "go", "try_kick", "pace", "flag", "make", "punt", "extra_point"]
    shifts = {k: np.repeat(rng.normal(0, .15, (2, 1)), SIMS, 1) for k in names}
    for k in ("complete", "make", "punt"):
        shifts[k] = shifts[k] + np.tile(rng.normal(0, .2, (2, rerun.DRAWS)), SIMS // rerun.DRAWS)
    setup = rerun.setup("engine.json", playoff, shifts, [rerun.side(cast, s) for s in (0, 1)], [None] * 21)
    assert setup["weather"]["names"] == ["complete", "make", "punt"]
    for name, data in (("engine", rerun.engine_file(league, usage.table, sample.AS_OF)), ("setup", setup)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    start, now = None, None
    if live:
        # Third quarter, 8:00 left, the away team at the home team's 38, a backup quarterback in for the home team.
        state, seen = {"score": [10, 14], "timeouts": [2, 3], "clock": 1380, "off": 1, "down": 2, "togo": 7, "yl": 38, "kick": 0}, {"targets": [{"WR 1": 9, "TE 1": 4}, {"WR 3": 8}], "carries": [{"RB 2": 11}, {"RB 1": 3, "RB 2": 9}]}
        names = [[p["name"] for p in s["players"]] for s in setup["sides"]]
        full = lambda side, short: next(n for n in names[side] if n.endswith(short))
        now = {"start": {**state, "quarter": 3, "secondHalf": 0}, "sides": [{"qb": full(s, q), "seen": {full(s, p): {k: seen[k][s].get(p, 0) for k in seen} for p in {**seen["targets"][s], **seen["carries"][s]}}} for s, q in ((0, "QB 2"), (1, "QB 1"))]}
        cast.resume(0, 2220, [names[0].index(full(0, "QB 2")), names[1].index(full(1, "QB 1"))], {k: [[next((v for p, v in seen[k][s].items() if full(s, p) == n), 0) for n in names[s]] for s in (0, 1)] for k in seen})
        start = {**state, "qtr": 3, "second_half": 0}
    n = SIMS * TIMES
    run = subprocess.Popen(["node", "-e", CODE, ROOT / "sim-engine.js", ROOT / "sim-page.js", tmp_path / "engine.json", tmp_path / "setup.json", str(n), json.dumps(now)], stdout=subprocess.PIPE, text=True)
    game = gm.Game(league, SIMS, 12, playoff, shifts, cast, start=start)
    ours = python_side(game, game.play(), setup)
    text, _ = run.communicate(timeout=300)
    assert run.returncode == 0
    total, square = json.loads(text)
    assert total.pop("win") > 0
    z = {}
    for k, x in ours.items():
        mean, seen = total.get(k, 0) / n, np.mean(x) * SIMS + total.get(k, 0)
        if seen >= 50:
            z[k] = (np.mean(x) - mean) / np.sqrt(np.var(x) / SIMS + max(square.get(k, 0) / n - mean ** 2, 0) / n)
    assert len(z) > (120 if live else 200)
    assert {k: round(float(v), 1) for k, v in z.items() if abs(v) > 4.5} == {}
    # Chance alone gives a spread of 1. A small difference in many places would widen it.
    assert np.std(list(z.values())) < 1.25


def test_a_week_file_is_written_once_and_again_when_its_format_changes(tmp_path):
    f, made = tmp_path / "engine.json", []
    make = lambda: made.append(1) or {"format": rerun.FORMAT, "n": len(made)}
    rerun.write_once(f, make)
    rerun.write_once(f, make)
    assert json.loads(f.read_text())["n"] == 1 and list(tmp_path.iterdir()) == [f]
    f.write_text('{"format": 0}')
    rerun.write_once(f, make)
    assert json.loads(f.read_text())["n"] == 2


def test_rows_are_packed_without_loss():
    league = League()
    packed = rerun.curves(league.dt)
    back = np.array([np.repeat(r[::2], r[1::2]) for r in packed["rows"]])[packed["at"]]
    assert np.array_equal(back, league.dt)
    punts = rerun.engine_file(league, {}, "")["events"]["punt"]
    assert [sum(r[-1] for r in spot) for spot in punts] == np.diff(league.punt_start).tolist()
