// The What if page with players in or out: its sums and its rows, on the made-up league. Run: python -m nba.sample && node --test nba/tests/whatif.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), W = need("../../whatif-nba.js"), P = need("../../whatif-page.js"), S = need("../../sim-page.js");
const get = async p => JSON.parse(readFileSync(new URL("../cache/sample/" + p, import.meta.url), "utf8"));

test("a line is the half point that splits the games most evenly", () => {
  assert.equal(P.lineOf([10, 11, 12, 13]), 11.5); assert.equal(P.lineOf([0, 0, 0, 1]), .5); assert.equal(P.lineOf([3, 3, 3, 3, 9]), 3.5); assert.equal(P.lineOf([5, 5, 6, 7, 7]), 5.5);
});

test("luck alone isn't called a change", () => {
  const run = (mean, n = 2000) => ({ mean, n, spread: 49 });
  assert.ok(!P.real(run(20), run(20.4))); assert.ok(P.real(run(20), run(20.5)));
});

test("an NBA pair has its own address", () => {
  assert.deepEqual(S.readHash("#sim/nba/whatif/HOU/GS"), { league: "nba", top: "whatif", wa: "HOU", wh: "GS", wn: false });
  assert.equal(S.readHash("#sim/nba/whatif/<b>/GS").wa, null); assert.equal(S.readHash("#sim/whatif/HOU/GS").wh, null);
});

test("ruling the best player out moves his teammates' lines up and the team's chances down", async () => {
  const match = await W.load(get, "AAA", "BBB"), seen = [], before = await W.play(match, {}, v => seen.push(v)), after = await W.play(match, { players: { 100: { play: "out" } } });
  assert.ok(seen.length > 10 && seen.every((v, i) => v <= 1 && (!i || v >= seen[i - 1]))); assert.equal(before.score[0].length, W.GAMES);
  assert.ok(after.margin < before.margin - 1); assert.ok(P.winOf(after) < P.winOf(before) - .02);
  const list = P.rows(before, after, "PTS"), him = list[0], mates = list.filter(r => r.side === 0 && r.id !== him.id);
  assert.equal(him.id, "100"); assert.ok(him.swap && him.before && !him.after);
  assert.ok(mates.some(r => r.change > .5)); assert.ok(mates.reduce((n, r) => n + r.change, 0) > 5);
  // Whoever comes or goes is first: him, and by luck a man who plays in about 3 games of 100, the fewest that are shown.
  const stay = list.filter(r => !r.swap); assert.ok(stay.length > list.length - 4);
  for (let i = 1; i < stay.length; i++) assert.ok(Math.abs(stay[i].change) <= Math.abs(stay[i - 1].change));
  assert.ok(P.rows(before, null, "PTS").every(r => !r.change && !r.swap)); assert.ok(P.rows(before, null, "PTS")[0].before.mean > 12);
  // The other way: a man expected out who plays.
  const back = P.rows(before, await W.play(match, { players: { 105: { play: "in" } } }), "PTS")[0]; assert.equal(back.id, "105"); assert.ok(back.swap && !back.before && back.after.mean > 1);
});

test("a team without enough players says so", async () => {
  const match = await W.load(get, "AAA", "BBB", { neutral: true }), out = Object.fromEntries(match.teams[0].players.slice(0, 5).map(p => [p.id, { play: "out" }]));
  await assert.rejects(W.play(match, { players: out }), /need at least eight players/);
});

test("a player set to Out has no line of his own", async () => {
  const { createRequire } = await import("node:module"), Page = createRequire(import.meta.url)("../../whatif-page.js");
  const run = v => ({ players: [{ id: "1", name: "A", side: 0, plays: 1, stats: { PTS: v } }, { id: "2", name: "B", side: 0, plays: 1, stats: { PTS: [10, 12] } }] });
  const [a, b] = Page.rows(run([20, 22]), run([28, 30]), "PTS", new Set(["1"]));
  assert.deepEqual([a.id, a.after, a.swap, a.before.n], ["1", null, true, 2]); assert.equal(b.after.n, 2);
});
