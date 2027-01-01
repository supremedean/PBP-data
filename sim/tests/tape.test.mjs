// The sums behind the Record page's season tape (tape-page.js).  node --test sim/tests/tape.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const T = createRequire(import.meta.url)("../../tape-page.js");

const file = { columns: ["day", "rank", "name", "team", "stat", "side", "line", "price", "actual", "result", "returned"], picks: [
  ["2026-12-25", 1, "A", "X", "PTS", "over", 8.5, -110, 9, "won", .9091], ["2026-12-25", 2, "B", "X", "PTS", "under", 8.5, 120, 9, "lost", -1],
  ["2026-12-26", 1, "C", "Y", "REB", "over", 4.5, null, 5, "won", null], ["2026-12-26", 2, "D", "Y", "REB", "over", 4.5, null, 4, "lost", null], ["2026-12-26", 3, "E", "Y", "REB", "over", 4, 100, 4, "push", 0],
  ["2026-12-27", 1, "F", "Z", "AST", "over", 2.5, 150, 3, "won", 1.5]] };

test("days add up the record, units and running total", () => {
  const d = T.days(T.read(file));
  assert.deepEqual(d.map(x => [x.day, x.w, x.l, x.p, x.priced]), [["2026-12-25", 1, 1, 0, 2], ["2026-12-26", 1, 1, 1, 1], ["2026-12-27", 1, 0, 0, 1]]);
  assert.ok(Math.abs(d[0].units + .0909) < 1e-9 && d[1].units === 0 && d[2].units === 1.5);
  assert.ok(Math.abs(d[2].run - 1.4091) < 1e-9 && d[1].run === d[0].run);
});

test("a day is won when it made money, not when more picks won", () => {
  const d = T.days(T.read(file));
  assert.deepEqual(d.map(x => x.res), ["L", "T", "W"]);   // one win and one loss at -110 loses money
  const free = T.days(T.read({ ...file, picks: file.picks.slice(2, 4).concat([["2026-12-26", 3, "G", "Y", "REB", "over", 4.5, null, 5, "won", null]]) }));
  assert.equal(free[0].units, null);
  assert.equal(free[0].res, "W");   // no prices at all: the count decides
});

test("picks without a price count in the record and not in units", () => {
  const t = T.total(T.days(T.read(file)));
  assert.deepEqual([t.w, t.l, t.p, t.n, t.priced], [3, 2, 1, 6, 4]);
  assert.ok(Math.abs(t.units - 1.4091) < 1e-9);
});
