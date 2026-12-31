import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync(new URL("../../template.html", import.meta.url), "utf8");
const source = page.match(/function pfBookLine\(x,market,period\)\{[\s\S]*?\n\}/)[0];
const load = work => new Function("WORK", source + "; return pfBookLine;")(work);
const pfBookLine = load(false);

const costs = { at: "2026-12-31T17:00:00Z",
  players: { 7: { PTS: [["fanduel", 21.5, -110, -110], ["draftkings", 20.5, -116, -109]], REB: [["betmgm", 4.5, -110, -110], ["fanduel", 5.5, -105, -125]] } },
  q1: { 7: { PTS: [["draftkings", 5.5, -120, -104]], REB: [["betrivers", 1.5, -110, -120], ["hardrock", 2.5, -115, -115]] } } };
const x = { prices: { id: 7, costs }, bookLines: [{ stat: "AST", line: 3.5 }] };

test("the Trends line is DraftKings, else FanDuel, for the stat and period picked", () => {
  assert.equal(pfBookLine(x, "PTS", "all").line, 20.5);
  assert.deepEqual([pfBookLine(x, "REB", "all").book, pfBookLine(x, "REB", "all").line], ["FanDuel", 5.5]);
  assert.equal(pfBookLine(x, "PTS", "1").line, 5.5);
  assert.deepEqual([pfBookLine(x, "REB", "1").book, pfBookLine(x, "REB", "1").line], ["Hard Rock", 2.5]);
  assert.equal(load(true)(x, "PTS", "all"), null);   // nothing on the work site
  assert.equal(pfBookLine(x, "AST", "all").line, 3.5);   // the saved ESPN line, when no price file has it
  for (const [stat, period] of [["AST", "1"], ["PTS", "2"], ["PTS", "h1"], ["STL", "all"]]) assert.equal(pfBookLine(x, stat, period), null);
});
