// The Player Props tab's reading of simulator files, on the made-up sample games.
// Run: python -m sim.export.sample && node --test sim/tests/props.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import "../../props-model.js";

const M = globalThis.PropModel, dir = new URL("../cache/sample/", import.meta.url), read = p => JSON.parse(readFileSync(new URL(p, dir), "utf8"));
const games = read("index.json").games.map(g => ({ ...read(g.file), sample: false })), HOUR = 36e5;
const near = (a, b, d = 1e-3) => assert.ok(Math.abs(a - b) <= d, `${a} is not ${b}`);
const each = f => { let n = 0; for (const g of games) for (const p of g.players) for (const [stat, d] of Object.entries(p.stats)) { f(g, p, stat, d); n++; } assert.ok(n > 100); };

test("chances match the exporter's, with pushes left out", () => {
  let lines = 0;
  each((g, p, stat, d) => { for (const [line, over, push] of [...(d.line ? [[d.line.value, d.line.over, d.line.push]] : []), ...(d.alts || [])]) if (push < .99) { near(M.simOver(d, line), over / (1 - push), 2e-3); lines++; } });
  assert.ok(lines > 100);
});

test("an N+ chance is the chance of going over N minus a half", () => each((g, p, stat, d) => { for (const n of [1, 5, 40]) near(M.simAtLeast(d, n), M.simOver(d, n - .5), 1e-9); }));

test("steps end at the projection and take their names from the file", () => {
  let seen = 0;
  each((g, p, stat, d) => {
    const x = M.simProject(g, p, stat);
    assert.equal(x.mean, d.mean);
    if (x.steps.length) { near(x.steps.at(-1)[1], d.mean, .05); assert.ok(x.steps.every(s => typeof s[0] === "string")); seen++; }
  });
  assert.ok(seen > 50);
  const [g] = games, p = g.players[0], stat = Object.keys(p.stats)[0];
  assert.deepEqual(M.simProject({ ...g, factors: null }, p, stat).steps, []);
  assert.equal(M.simProject(g, p, "PTS"), null);
});

test("old, sample, unknown and unfinished files are not used", () => {
  const [g] = games, at = Date.parse(g.meta.as_of), kickoff = Date.parse(g.meta.kickoff), on = (file, now = at + HOUR) => M.simUsable(file, now);
  assert.ok(on(g));
  const early = { ...g, meta: { ...g.meta, as_of: new Date(kickoff - 100 * HOUR).toISOString() } };
  assert.ok(on(early, kickoff - 65 * HOUR));
  assert.ok(!on(early, kickoff - 63 * HOUR));
  assert.ok(!on(early, kickoff + HOUR));
  const last = { ...g, meta: { ...g.meta, as_of: new Date(kickoff - HOUR).toISOString() } };
  assert.ok(on(last, kickoff + 500 * HOUR), "a finished game keeps its last run");
  assert.ok(!on({ ...last, meta: { ...last.meta, as_of: g.meta.kickoff } }), "nothing from kickoff or later");
  for (const bad of [null, {}, { ...g, sample: true }, { ...g, schema: 2 }, { ...g, players: null }, { ...g, meta: { ...g.meta, as_of: "soon" } }]) assert.ok(!on(bad));
});

test("players match by side and name, whatever the suffix or accents", () => {
  const p = (name, team, p_play = 1) => ({ id: name + team, name, team, p_play, stats: {} }), file = { players: [p("Aaron Jones", "home"), p("José Ramírez III", "away"), p("Josh Allen", "home", .1), p("Josh Allen", "home", .9)], meta: { out: [{ name: "Hurt Man Jr.", team: "home", pos: "WR", status: "Out" }] } };
  assert.equal(M.simPlayer(file, true, "Aaron Jones Sr.").player.name, "Aaron Jones");
  assert.equal(M.simPlayer(file, false, "Jose Ramirez").player.team, "away");
  assert.equal(M.simPlayer(file, false, "Aaron Jones"), null);
  assert.equal(M.simPlayer(file, true, "Josh Allen").player.p_play, .9);
  assert.deepEqual(M.simPlayer(file, true, "Hurt Man"), { out: true });
});
