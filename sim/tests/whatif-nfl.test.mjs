// The NFL side of the "What if" page (whatif-nfl.js). Run: node --test sim/tests/whatif-nfl.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const W = createRequire(import.meta.url)("../../whatif-nfl.js"), near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);

const man = (id, group, active, share, more) => ({ id, name: id, pos: group, group, active, share, row: 1, targets: .1, carries: .2, close: [1, 1], shifts: {}, status: null, ...more });
const team = (off, def, quality, moves = {}) => ({ off, def, quality, moves, kicker: "K", players: [man("q1", "QB", .9, .97), man("q2", "QB", .8, .97), man("a", "RB", .95, .7, { row: 20 }), man("b", "RB", .9, .3), man("c", "WR", .9, .5)] });
const file = { schema: 1, as_of: "2026-12-30T00:00:00Z", drift: { air: .1, pace: -.1 }, home: { air: .02 }, quality: { base: 1, home: 2, shifts: { air: .01, sack: -.03 } }, pull: {},
  teams: { H: team({ air: .3 }, { air: -.2 }, [2, -1], { a: { out: { b: [1, .2, .5], c: [0, 0, .1] } }, c: { out: { b: [.5, .1, 0] } } }), A: team({ pace: .4 }, { air: .05 }, [-3, 4]) } };

test("a pair's shifts are the sum of both teams' parts", () => {
  const s = W.shifts(file, "H", "A");
  near(s.air[0], .1 + .3 + .05 + .01 + (1 + 2 + 4 + 1) * .01); near(s.air[1], .1 - .2 - .01 + (1 - 3 - 1 - 1) * .01); near(s.sack[0], 8 * -.03); near(s.pace[1], .3);
  const n = W.shifts(file, "H", "A", true), m = W.shifts(file, "A", "H", true);
  for (const k in n) { near(n[k][0], m[k][1]); near(n[k][1], m[k][0]); }
});

test("team mates pick up the work of someone who sits", () => {
  const t = file.teams.H, by = c => Object.fromEntries(W.squad(t, Object.fromEntries(Object.entries(c).map(([k, play]) => [k, { play }]))).players.map(p => [p.id, p])), now = by({ a: "out" }), both = by({ a: "out", c: "out" });
  assert.equal(now.a.active, 0); assert.equal(by({ a: "in" }).a.active, 1); assert.equal(now.b.active, .9);
  near(now.b.share, 1 / (1 + Math.exp(-(Math.log(.3 / .7) + 1)))); near(now.b.carries, .2 * Math.exp(.5)); assert.equal(now.b.row, 6);
  near(both.b.targets, .1 * Math.exp(.3)); assert.ok(both.b.share > now.b.share);
  assert.deepEqual(W.squad(t, {}).players.map(({ lead, ...p }) => p), t.players);
  assert.equal(by({ q1: "out", q2: "out" }).q2.active, 1);
});

test("snaps typed in come from the others at his position", () => {
  const t = file.teams.H, now = W.squad(t, { a: { play: "in", snaps: 40 } }).players, was = W.squad(t, { a: { play: "in" } }).players, total = v => v.filter(p => p.group === "RB").reduce((s, p) => s + p.share * p.active, 0), of = id => now.find(p => p.id === id);
  near(of("a").share, .4); assert.equal(of("a").row, 16); assert.ok(of("b").share > .3); assert.ok(Math.abs(total(now) - total(was)) < 1e-6); assert.equal(of("c").share, .5);
});

test("a share of the throws or runs typed in is what he gets", () => {
  const match = { file, teams: [{ team: "H" }] }, r = W.roles(match, { a: { play: "in", carries: 80 }, c: { play: "in", targets: 45 } });
  assert.equal(r.a.carries, 80); assert.equal(r.c.targets, 45); assert.equal(W.roles(match, { a: { play: "in", carries: 0 } }).a.carries, 0);
  const two = W.roles(match, { a: { play: "in", carries: 90 }, b: { play: "in", carries: 90 } }); assert.ok(two.a.carries + two.b.carries <= 105);
});

test("the box score counts a kicker's points, whoever scored", () => {
  const box = [{}, {}]; W.count([{ kind: 7, result: 6, scored: 3, who: 0, to: 0 }, { kind: 0, result: 0, scored: 1, extra: 1, who: 9, to: 0 }, { kind: 1, result: 4, scored: 2, extra: 1, to: 1 }, { kind: 0, scored: 1, extra: 2, to: 0 }], box, [0, 1]);
  assert.deepEqual(box, [{ FGM: 1, KPTS: 4 }, { KPTS: 1 }]);
});

// "a" gains 10 yards a run while he plays, and "b" gets his run when he sits. The score follows the quality it is given.
const engine = { edges: [1] }, get = async p => p === "whatif-players.json" ? { ...file, engine: "week/engine.json" } : engine;
globalThis.SimEngine = { prepare: (_, setup) => ({ play: () => { const on = setup.sides[0].players[2].active > 0, points = s => 20 - setup.shifts.sack[s] / .03 / 2; return { score: [points(0), points(1)], played: [[true, false, on, true, true], [true, false, true, true, true]], plays: [{ kind: 0, result: 0, scored: 0, who: on ? 2 : 3, gain: 10 }, { kind: 1, result: 1, scored: 1, extra: 1, to: 1, passer: 6, who: 10, gain: 7 }] }; } }) };
const mean = v => v.reduce((a, b) => a + b, 0) / v.length;

test("a run counts each player's games", async () => {
  const g = await W.load(get, "H", "A"), told = [], x = await W.play(g, {}, f => told.push(f)), y = await W.play(g, { players: { a: { play: "out" } } }), man = (r, id, side) => r.players.find(p => p.id === id && p.side === side);
  assert.deepEqual(g.teams.map(s => s.team), ["H", "A"]); assert.equal(x.games, W.GAMES); assert.equal(told.at(-1), 1);
  assert.equal(mean(man(x, "a", 0).stats.RUSHY), 10); assert.equal(man(x, "a", 0).stats.RUSHY.length, W.GAMES); assert.equal(man(y, "a", 0), undefined); assert.equal(mean(man(y, "b", 0).stats.RUSH), 1); assert.equal(mean(man(x, "c", 1).stats.TD), 1);
  assert.ok(Object.keys(man(x, "a", 0).dials).length === 3);
});

test("a typed game line is what the score comes out at", async () => {
  const g = await W.load(get, "H", "A"), own = await W.play(g), both = await W.play(g, { lines: { spread: -6.5, total: 50 } }), one = await W.play(g, { lines: { total: 50 } });
  const total = v => mean(v.score[0]) + mean(v.score[1]); assert.ok(Math.abs(mean(both.score[0]) - mean(both.score[1]) - 6.5) < .4 && Math.abs(total(both) - 50) < .4); assert.equal(both.margin, 6.5); assert.equal(both.total, 50); assert.ok(Math.abs(mean(one.margin) - mean(own.margin)) < .4);
});

test("a reader who leaves stops the games", async () => {
  await assert.rejects(W.play(await W.load(get, "H", "A"), {}, () => { throw new Error("left"); }), /left/);
  await assert.rejects(W.load(get, "H", "H"), /two different/);
});

test("a backup quarterback who is picked starts", async () => {
  const t = { ...file.teams.H, players: [{ ...file.teams.H.players[0], id: "q1", group: "QB", pos: "QB", active: .9 }, { ...file.teams.H.players[0], id: "q2", group: "QB", pos: "QB", active: .8 }] };
  const lead = c => W.squad(t, c).players.filter(p => p.active > 0).map(p => p.id);
  assert.deepEqual(lead({ q2: { play: "in" } }), ["q2"]); assert.deepEqual(lead({ q1: { play: "in" } }), ["q1", "q2"]); assert.deepEqual(lead({ q1: { play: "in" }, q2: { play: "in" } }), ["q1", "q2"]);
  const two = { ...file, engine: "week/engine.json", teams: { ...file.teams, H: t } }, m = await W.load(async p => p === "whatif-players.json" ? two : engine, "H", "A");
  assert.ok(Math.abs(m.teams[0].players[1].chance - .08) < 1e-9);
});

test("a quarterback who is out never takes the field", () => {
  const t = file.teams.H, of = c => Object.fromEntries(W.squad(t, c).players.map(p => [p.id, p.active]));
  assert.deepEqual([of({ q1: { play: "out" } }).q1, of({ q1: { play: "out" } }).q2], [0, 1]);   // the engine falls back on the first one listed
  assert.equal(of({ q2: { play: "in" } }).q1, 0); assert.equal(of({ q2: { play: "out" } }).q1, .9); assert.equal(of({}).q2, .8);
});
