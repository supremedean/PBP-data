// The Simulator tab on NBA files: every chart and link, on made-up games.
// Run: python -m nba.sample && node --test nba/tests/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const P = createRequire(import.meta.url)("../../sim-page.js"), dir = new URL("../cache/sample/", import.meta.url), read = p => JSON.parse(readFileSync(new URL(p, dir), "utf8"));
const index = read("index.json"), games = index.games.map(g => read(g.file)), near = (a, b, d = 1e-3) => assert.ok(Math.abs(a - b) <= d, `${a} is not ${b}`);

test("chances on the page match the exporter's", () => {
  let lines = 0;
  for (const d of games) for (const x of [d.margin, d.total, ...d.players.flatMap(p => Object.values(p.stats))])
    for (const [line, over, push] of [...(x.line ? [[x.line.value, x.line.over, x.line.push]] : []), ...(x.alts || [])]) { const c = P.split(x, line); near(c.over, over); near(c.push, push); lines++; }
  assert.ok(lines > 100);
});

test("the score map covers every sim and names its lowest band", () => {
  for (const d of games) {
    const c = P.heatmap(360, d.joint, "AAA", "BBB", d.meta.sims, [d.score.home.q[2], d.score.away.q[2]]);
    assert.ok(!/NaN|undefined/.test(c.svg) && c.svg.includes("under 85") && c.svg.includes("150+"));
  }
});

test("NBA links keep the league", () => {
  assert.deepEqual(P.readHash("#sim/nba"), { league: "nba", top: "games", game: null, player: null });
  assert.deepEqual(P.readHash("#sim/nba/record"), { league: "nba", top: "record" });
  assert.equal(P.readHash("#sim/nba-900/box").league, "nba");
  assert.deepEqual(P.readHash("#sim/nba-900/player/102/P+R"), { league: "nba", top: "games", game: "nba-900", tab: "box", player: "102", stat: "P+R" });
  assert.equal(P.readHash("#sim/2026_17_BUF_NE").league, "nfl");
});

test("every explained step has a label", () => {
  for (const d of games) for (const moves of [d.factors.margin, d.factors.total, ...Object.values(d.factors.players).flatMap(p => Object.values(p))]) assert.ok(moves.length <= d.factors.labels.length && moves.length >= 4);
});
