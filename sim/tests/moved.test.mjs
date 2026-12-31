// A line DraftKings has moved since the run: the page's reading of the file must match what the export would have written at the new line.
// moved-lines.json was made with nba/export.py's toward and sim/calibrate's toward_line on random games: the file at the run's line, and at the new one.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const P = createRequire(import.meta.url)("../../sim-page.js"), cases = JSON.parse(readFileSync(new URL("moved-lines.json", import.meta.url), "utf8"));
const near = (a, b, d, name) => assert.ok(Math.abs(a - b) <= d, `${name}: ${a} is not ${b}`);
const AS_OF = "2026-12-31T00:00:00Z";
const game = c => ({ meta: { league: c.league, trust: c.trust, as_of: AS_OF }, players: [{ id: "1", stats: { [c.stat]: structuredClone(c.run) } }] });
const costs = row => ({ at: "2026-12-31T01:00:00Z", players: { 1: { [row.stat]: [row.row] } } });

test("a moved line reads as the export would have written it", () => {
  for (const c of cases) {
    const got = P.current(game(c), costs(c)).players[0].stats[c.stat], want = c.truth.line;
    assert.equal(got.line.value, want.value, c.name); assert.equal(got.line.was.value, c.run.line.value);
    near(got.line.over, want.over, .004, c.name); near(got.line.push, want.push, .004, c.name); near(got.line.raw, want.raw, .012, c.name);
    near(got.mean, c.truth.mean, c.truth.mean * .02, c.name);
    for (const q of [0, 1, 2, 3, 4]) near(got.q[q], c.truth.q[q], Math.max(1, c.truth.q[q] * .02), c.name);
    for (const [line, over, push] of got.alts || []) { const s = P.split(got, line); near(over, s.over, 1e-9, c.name); near(push, s.push, 1e-9, c.name); }
  }
});

test("a line that hasn't moved, or has no price to go by, is left alone", () => {
  for (const c of cases) {
    const d = game(c);
    assert.equal(P.current(d, costs({ stat: c.stat, row: ["draftkings", c.run.line.value, -110, -110] })), d);
    assert.equal(P.current(d, costs({ stat: c.stat, row: ["fanduel", c.truth.line.value, -110, -110] })), d);
    assert.equal(P.current(d, null), d);
    if (c.league === "nba") assert.equal(P.current(d, costs({ stat: c.stat, row: ["draftkings", c.truth.line.value, -110, null] })), d);
  }
});

test("a price read before the run, or a stat the run never slid, is left alone", () => {
  for (const c of cases) {
    const d = game(c);
    d.meta.as_of = "2026-12-31T02:00:00Z";
    assert.equal(P.current(d, costs(c)), d);
    d.meta.as_of = AS_OF; delete d.players[0].stats[c.stat].line.raw;
    assert.equal(P.current(d, costs(c)), d);
  }
});
