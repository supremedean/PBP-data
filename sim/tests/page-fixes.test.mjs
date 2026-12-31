// Fixes to the site's game pages. Run: node --test sim/tests/page-fixes.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url);
globalThis.Prices = need("../../odds.js");
const P = need("../../sim-page.js"), Live = need("../../live-page.js");
const page = readFileSync(new URL("../../template.html", import.meta.url), "utf8");
const fmtSpreadPair = new Function(`return (${page.match(/^function fmtSpreadPair\(g\) \{[\s\S]*?^\}/m)[0]})`)();

test("an NHL puck line comes from the spread, not the moneyline in details", () => {
  const g = (details, spread) => ({ away: { abbr: "SEA" }, home: { abbr: "VAN" }, odds: { details, spread, awayFav: true, homeFav: false } });
  assert.deepEqual(fmtSpreadPair(g("SEA -118", 1.5)), { away: "-1.5", home: "+1.5" });
  assert.deepEqual(fmtSpreadPair(g("VAN -155", -1.5)), { away: "+1.5", home: "-1.5" });
  assert.deepEqual(fmtSpreadPair(g("EVEN", 1.5)), { away: "-1.5", home: "+1.5" });
  assert.deepEqual(fmtSpreadPair(g("SEA -3", 3)), { away: "-3", home: "+3" });
});

test("the list's fair prices leave a tie out, as the game page's do", () => {
  const team = abbr => ({ abbr, name: abbr, color: "#000000" });
  const row = { game: "x", espn: "1", kickoff: "2030-01-01T18:00:00Z", as_of: "2030-01-01T00:00:00Z", home: team("CIN"), away: team("BAL"), win: { home: .8327, away: .1621, tie: .0052 }, score: [27, 17] };
  const html = P.gameRow(row, null), text = Prices.html(row.win.away, row.win.home);
  assert.ok(html.includes(text) && html.includes(Prices.html(row.win.home, row.win.away)), html);
});

test("a blowout shows the chance and no price", () => {
  const teams = [{ abbr: "CHI", color: "#0b1c3a" }, { abbr: "GB", color: "#204e32" }];
  const html = Live.winHtml({}, teams, [{ id: "1", home: .999 }], "1");
  assert.ok(html.includes("&gt;99%") && html.includes("GB &lt;1%"), html);
  assert.ok(!/99900/.test(html), html);
  assert.match(Live.winHtml({}, teams, [{ id: "1", home: .75 }], "1"), /−300/);
});

test("a surname with St. in it is read whole from an NFL play", () => {
  const read = new Function(`${page.match(/^function parseNflYards\(tx\) \{[\s\S]*?^\}/m)[0]}; return (${page.match(/^function extractNflPlay\(tx, cat, sc\) \{[\s\S]*?^\}/m)[0]})`)();
  const pass = read("(14:15) (Shotgun) J.Goff pass short left to A.St. Brown to DET 40 for 9 yards (C.Hood).", "pass", null);
  assert.deepEqual([pass.player, pass.secondary, pass.yds], ["J.Goff", "A.St. Brown", 9]);
  assert.equal(read("A.St. Brown left end to DET 40 for 3 yards.", "rush", null).player, "A.St. Brown");
  assert.equal(read("J.Goff pass short left to S.LaPorta for 9 yards.", "pass", null).secondary, "S.LaPorta");
});
