// The address of a matchup on the "Build a Line" page (sim-page.js). The page's own tests are in nba/tests/whatif.test.mjs. Run: node --test sim/tests/whatif.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const { readHash } = createRequire(import.meta.url)("../../sim-page.js");

test("a matchup has its own address", () => assert.deepEqual(readHash("#sim/whatif/NYG/NE/neutral"), { league: "nfl", top: "whatif", wa: "NYG", wh: "NE", wn: true }));
