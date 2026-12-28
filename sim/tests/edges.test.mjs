// The sums behind "Results by edge" (edges-page.js).  node --test sim/tests/edges.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const E = createRequire(import.meta.url)("../../edges-page.js");

const file = { columns: ["game", "stat", "second", "edge", "won", "returned", "price"], games: [["2026-12-25", "a"], ["2026-12-26", "b"]], stats: ["PTS"],
  bets: [[0, 0, 0, 6, 1, 1, 100], [0, 0, 1, 10, 0, -1, 100], [1, 0, 0, -2, 1, 1, 100], [1, 0, 0, 5, null, 0, 100]] };
const bets = E.read(file);

test("bets are cut by edge, side and date", () => {
  const all = { stat: "all", side: "all", from: "", to: "", min: null };
  assert.equal(E.pick(bets, all).length, 4);
  assert.equal(E.pick(bets, { ...all, min: 5 }).length, 3);
  assert.equal(E.pick(bets, { ...all, side: "second" }).length, 1);
  assert.equal(E.pick(bets, { ...all, from: "2026-12-26" }).length, 2);
});

test("a tally leaves pushes out of the win rate and gives no range under five games", () => {
  const t = E.tally(bets);
  assert.deepEqual([t.n, t.games, t.won, t.lost, t.push, t.units], [4, 2, 2, 1, 1, 1]);
  assert.equal(t.rate.mean, 2 / 3);
  assert.equal(t.rate.range, null);
});

test("the range is wider when bets in a game move together", () => {
  const together = [], apart = [];
  for (let g = 0; g < 20; g++) for (let i = 0; i < 5; i++) { together.push({ game: g, won: g % 2 }); apart.push({ game: g, won: (g + i) % 2 }); }
  const width = l => { const r = E.spread(l, x => x.won).range; return r[1] - r[0]; };
  assert.ok(width(together) > 2 * width(apart));
});

test("Kelly stakes by the price, within the caps, from the day's bankroll", () => {
  assert.equal(E.fraction({ price: 100, edge: 6 }), .12);
  assert.equal(E.fraction({ price: 100, edge: -2 }), 0);
  assert.equal(E.fraction({ price: 100, edge: 6 }, .5), .06);
  assert.equal(E.fraction({ price: null, edge: 6 }), null);
  const one = E.kelly(bets.slice(0, 1), { bank: 1000, part: .25, cap: .05, gameCap: .05 });
  assert.equal(Math.round(one.end), 1030);
  // Two bets on one game want 3% and 5%, and the game may have 4%: both shrink by half.
  const linked = E.kelly(bets.slice(0, 2), { bank: 1000, part: .25, cap: .05, gameCap: .04 });
  assert.equal(Math.round(linked.end), 990);
  assert.equal(linked.placed, 2);
});
