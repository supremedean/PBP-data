// The "What if" page's sums for any two teams (sim-page.js), checked against sim/whatif.py's. Run: node --test sim/tests/whatif.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const { whatif, hash, readHash } = createRequire(import.meta.url)("../../sim-page.js");
const file = { base: 22.871, home: 1.238, spread: 11.95, teams: { NE: { off: -.55, def: -.73 }, NYG: { off: -.56, def: .71 } } };

test("a pair of teams from the file", () => {
  const r = whatif(file, "NYG", "NE");
  assert.equal(r.margin, 2.5); assert.equal(r.total, 44.5); assert.equal(Math.round(r.win * 100), 59);
});

test("neutral ground favors neither side, whichever is listed first", () => {
  const a = whatif(file, "NYG", "NE", true), b = whatif(file, "NE", "NYG", true);
  assert.equal(a.total, b.total); assert.equal(a.margin, -b.margin); assert.ok(Math.abs(a.win + b.win - 1) < 1e-9);
});

test("a matchup has its own address", () => assert.deepEqual(readHash("#sim/whatif/NYG/NE/neutral"), { league: "nfl", top: "whatif", wa: "NYG", wh: "NE", wn: true }));

test("swapping teams on neutral ground never moves the line, even at a half", () => {
  const f = { base: 20, home: 1, spread: 12, teams: { A: { off: 3.75, def: 0 }, B: { off: 0, def: 0 } } };
  assert.equal(whatif(f, "A", "B", true).margin, -whatif(f, "B", "A", true).margin);
});
