// The sums behind the Game script page (script-core.js) and the page's own rules (script-page.js). Run: node --test sim/tests/script.test.mjs
// The first tests use made-up games whose answers are known. The last ones play the newest published games, when they can be replayed.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), Core = need("../../script-core.js"), Page = need("../../script-page.js"), Sim = need("../../sim-page.js"), Nba = need("../../nba-engine.js"), Nfl = need("../../sim-engine.js");
const DATA = new URL("../../data/", import.meta.url), load = f => JSON.parse(readFileSync(new URL(f, DATA)));
const near = (a, b, by) => assert.ok(Math.abs(a - b) <= by, `${a} is not within ${by} of ${b}`);
const rand = seed => { let s = seed >>> 0; return () => (s = Math.imul(s ^ s >>> 15, 2246822519) + 0x9e3779b9 >>> 0) / 4294967296; };

// A made-up basketball game: A and B always score the same, C is a coin of his own, D sits in every third game.
const W = Nba.BOX.length, at = k => Nba.BOX.indexOf(k);
const fake = { names: [["A", "home"], ["B", "home"], ["C", "away"], ["D", "away"]], box(seed) {
  const r = rand(seed), box = new Array(4 * W).fill(0), a = Math.floor(r() * 30), c = Math.floor(r() * 30), sits = r() < 1 / 3;
  [a, a, c, sits ? 0 : 10 + a].forEach((v, i) => { box[i * W + at("PTS")] = v; box[i * W + at("SEC")] = i === 3 && sits ? 0 : 1800; });
  return { score: [100 + a, 100 + c], box };
} };
const dist = (from, n) => ({ from, n }), flat = dist(0, Array(30).fill(1));
const file = { meta: { seed: 7 }, players: ["A", "B", "C", "D"].map((name, i) => ({ id: "p" + i, name, team: i < 2 ? "home" : "away", stats: {} })) };
const played = async (games = 6000) => Core.run(Core.start("nba", file, fake, ["p0|PTS", "p1|PTS", "p2|PTS", "p3|PTS", "p9|PTS", "p0|NOPE"]), games);
const over = (key, p) => ({ key, lo: 1 - p, hi: 1.01 }), under = (key, p) => ({ key, lo: 0, hi: p });

test("only known players and stats are kept, and the same games come back every time", async () => {
  const a = await played(500), b = await played(500);
  assert.deepEqual([...a.vals.keys()], ["p0|PTS", "p1|PTS", "p2|PTS", "p3|PTS"]);
  assert.deepEqual([...a.vals.get("p2|PTS").slice(0, 500)], [...b.vals.get("p2|PTS").slice(0, 500)]);
  assert.equal(a.m, 500);
});
test("a pick alone happens exactly as often as the published chance says, ties and all", async () => {
  const s = await played();
  for (const p of [.07, .43, .5, .913]) { near(Core.together(s, [over("p0|PTS", p)]).p, p, 1 / s.m); near(Core.together(s, [under("p2|PTS", p)]).p, p, 1 / s.m); }
  near(Core.together(s, [over("margin", .3)]).p, .3, 1 / s.m);
});
test("results that move together are counted together, and unrelated ones multiply", async () => {
  const s = await played();
  near(Core.together(s, [over("p0|PTS", .4), over("p1|PTS", .4)]).p, .4, .02);          // the same number: both or neither
  assert.equal(Core.together(s, [over("p0|PTS", .4), under("p1|PTS", .4)]).hits < 60, true); // nearly never
  near(Core.together(s, [over("p0|PTS", .4), over("p2|PTS", .5)]).p, .2, .02);          // unrelated
  const cond = Core.together(s, [over("p0|PTS", .4)]).mask, g = Core.given(s, cond, over("p2|PTS", .5));
  near(g.p, .5, 3 * g.se); near(g.base, .5, 1 / s.m);
  near(Core.given(s, cond, over("p1|PTS", .3)).p, .75, .03);
  near(Core.together(s, [over("total", .5), over("p0|PTS", .5)]).p, .5 * .75, .03);    // the total is A plus C
});
test("a player who sits voids the pick instead of losing it", async () => {
  const s = await played(), all = Core.together(s, [over("p3|PTS", .5)]);
  near(all.judged / s.m, 2 / 3, .03); near(all.p, .5, .001);
  near(Core.together(s, [{ plays: "p3", on: false }]).p, 1 / 3, .03);
  const sat = Core.together(s, [{ plays: "p3", on: false }]).mask;
  assert.equal(Core.given(s, sat, over("p3|PTS", .5)).n, 0);
  near(Core.given(s, sat, over("p0|PTS", .5)).p, .5, .05);
});
test("averages are read off the published numbers", async () => {
  const s = await played(), every = new Uint8Array(s.m).fill(1);
  near(Core.average(s, every, "p0|PTS", flat), 14.5, .05);
  near(Core.average(s, every, "p0|PTS", dist(100, [1, 1])), 100.5, .01);                 // whatever the browser's games say
  assert.ok(Core.average(s, Core.together(s, [over("p0|PTS", .5)]).mask, "p1|PTS", flat) > 21);
  assert.deepEqual(Core.shares(dist(3, [1, 2, 1]), 4), { below: .25, at: .5 });
  assert.equal(Core.ladder(dist(3, [1, 2, 1]))(.5), 4);
});
test("prices are read as American odds or not at all", () => {
  near(Page.needs("+450"), 100 / 550, 1e-9); near(Page.needs("−120"), 120 / 220, 1e-9); near(Page.needs(" -120 "), 120 / 220, 1e-9); near(Page.needs("300"), .25, 1e-9);
  for (const bad of ["", "abc", "50", "-99", "1.5"]) assert.equal(Page.needs(bad), null);
});

// The newest published game of each league that can be replayed. Finished weeks leave the list, so these may have nothing to do.
const o = { split: Sim.split, label: k => k };
const newest = (dir, league) => { if (!existsSync(new URL(dir + "index.json", DATA))) return null; for (const g of load(dir + "index.json").games.slice().reverse()) { if (g.sample || !g.file || !existsSync(new URL(dir + g.file, DATA))) continue; const f = load(dir + g.file); if (f.setup && (league === "nba" || existsSync(new URL(dir + f.setup.engine, DATA)))) return f; } return null; };
for (const [league, dir] of [["nfl", "sim/"], ["nba", "sim-nba/"]]) test(`a published ${league} game: picks keep their published chances and the page's rules hold`, async t => {
  const f = newest(dir, league); if (!f) return t.skip("no published game can be replayed");
  const { rows } = Page.rowsOf(f, league, o), legs = Page.gameLegs(f, league), game = league === "nba" ? Nba.prepare(f.setup) : Nfl.prepare(load(dir + f.setup.engine), f.setup);
  assert.ok(rows.length > 5, "player lines"); assert.ok(legs.some(l => l.code === "w.h") || legs.some(l => l.code === "s.h"), "something to pick about the game");
  const s = await Core.run(Core.start(league, f, game, rows.map(r => r.key)), 3000, undefined, Sim.boxOf), ctx = { file: f, rows, game: legs, o };
  assert.equal(s.vals.size, rows.length, "every line on the page is counted in the browser's games");
  for (const l of legs) { assert.ok(l.p > .03 && l.p < .97); near(Core.together(s, [l]).p, l.p, .002); }
  for (const r of rows) for (const side of ["o", "u"]) { const l = Page.legOf(`p.${r.p.id}.${r.stat}.${side}`, ctx), all = Core.together(s, [l]); near(all.p, l.p, 2 / Math.max(1, all.judged)); }
  // Over and under of one line never happen together, and the published win chance comes back from the margin.
  const r = rows[0]; assert.equal(Core.together(s, [Page.legOf(`p.${r.p.id}.${r.stat}.o`, ctx), Page.legOf(`p.${r.p.id}.${r.stat}.u`, ctx)]).hits, 0);
  assert.equal(Page.legOf("p.nobody.PTS.o", ctx), null); assert.equal(Page.legOf("z.1", ctx), null);
  // A team's win goes with its own scoring: the home side's top line by average can't fall when it wins big.
  const big = legs.find(l => l.code === "m.h") || legs.find(l => l.code === "w.h");
  if (big) { const cond = Core.together(s, [big]).mask, top = rows.filter(x => x.p.team === "home" && ["TD", "PTS"].includes(x.stat)).sort((a, b) => b.x.mean - a.x.mean)[0]; if (top) assert.ok(Core.given(s, cond, { key: top.key, lo: 1 - top.c.over, hi: 1.01 }).p > top.c.over - .02); }
});

test("picks become the Bet desk's slip legs, and what it can't price is named", () => {
  const row = { key: "7|PASSTD", stat: "PASSTD", line: 2.5, p: { id: "7" } };
  const { legs, left } = Page.deskLegs([{ code: "p.7.PASSTD.u", row }, { code: "w.a" }, { code: "s.h", at: 3.5 }, { code: "m.h", at: 14 }, { code: "m.a", at: 14 },
    { code: "g.hi", at: 58 }, { code: "g.lo", at: 44 }, { code: "t.u", at: 51.5 }, { code: "m.c", label: "Decided by 8 or less" }, { code: "x.7.0", label: "A sits" }]);
  assert.deepEqual(legs.map(l => [l.code, l.side, l.line]), [["PASSTD", 1, 2.5], ["ML", 1, null], ["SPREAD", 0, -3.5], ["SPREAD", 0, -13.5], ["SPREAD", 1, 13.5], ["TOTAL", 0, 57.5], ["TOTAL", 1, 44.5], ["TOTAL", 1, 51.5]]);
  assert.equal(legs[0].pid, "7");
  assert.deepEqual(left, ["Decided by 8 or less", "A sits"]);
});
