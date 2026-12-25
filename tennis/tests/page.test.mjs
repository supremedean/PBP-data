// The Tennis page's arithmetic on the published files. Run: node --test tennis/tests/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const T = createRequire(import.meta.url)("../../tennis-page.js"), read = f => JSON.parse(readFileSync(new URL("../../data/tennis/" + f, import.meta.url), "utf8")), index = read("index.json");
const near = (a, b, d = 1e-9) => assert.ok(Math.abs(a - b) <= d, `${a} is not ${b}`);

test("the page and Python use the same formula", () => {
  // Same numbers as tennis/ratings.py gives for these inputs, worked out by hand.
  const model = { weights: [.4, .7, .25], five: 1.2, first: .7 }, a = ["A", "", 4, 0, 1900, 1950, 1880, 1800, 99], b = ["B", "", 30, 0, 1780, 1890, 1700, 1800, 99], z = .4 * .3 + .7 * .15 + .25 * Math.log(7.5);
  near(T.chance(model, a, b, "Hard", 3), 1 / (1 + Math.exp(-z))); near(T.chance(model, a, b, "Hard", 5), 1 / (1 + Math.exp(-1.2 * z)));
  near(T.chance(model, a, b, "Hard", 3) + T.chance(model, b, a, "Hard", 3), 1);
  near(T.chance(model, a, b, null, 3), 1 / (1 + Math.exp(-(.4 * .3 + .7 * .3 + .25 * Math.log(7.5))))); // unknown court: the overall rating stands in
  assert.ok(T.firstSet(model, .8) < .8 && T.firstSet(model, .8) > .5);
});

test("every published match reads the same from both sides", () => {
  for (const tour of ["atp", "wta"]) {
    const f = read(`${tour}-${index.years.at(-2)}.json`), players = read(tour + "-players.json"); let checked = 0;
    for (const m of f.matches.filter((_, i) => i % 97 === 0)) {
      const one = T.historyOf(String(m[5]), [f]).find(x => x.id === String(m[0])), two = T.historyOf(String(m[6]), [f]).find(x => x.id === String(m[0]));
      assert.notEqual(one.won, two.won); if (one.chance != null) near(one.chance + two.chance, 1); assert.equal(one.rank, two.oppRank); assert.ok(players[one.opp] && players[two.opp]);
      one.sets.forEach((s, i) => assert.deepEqual([s[0], s[1]], [two.sets[i][1], two.sets[i][0]]));
      if (!one.retired && !one.short) assert.equal(one.won, one.sets.filter(s => s[0] > s[1]).length > one.sets.filter(s => s[0] < s[1]).length); checked++;
    }
    assert.ok(checked > 30);
  }
});

test("set averages leave out unfinished sets and short formats", () => {
  const m = (sets, o = {}) => ({ won: true, best: 3, sets, ...o }), list = [m([[6, 4], [6, 2]]), m([[7, 6, 3], [2, 1]], { retired: true }), m([[4, 3]], { short: true }), m([[3, 6], [6, 0], [6, 4]])];
  const s = T.setLine(list, 0); assert.equal(s.n, 3); near(s.total, (10 + 13 + 9) / 3); near(s.tie, 1 / 3); near(s.over(9.5), 2 / 3); near(s.won, 2 / 3);
  assert.equal(T.setLine(list, 1).n, 2);
  const g = T.matchLine(list, 3); assert.equal(g.n, 2); near(g.total, (18 + 25) / 2); near(g.sets, 2.5);
  assert.ok(!T.finished([5, 5]) && !T.finished([6, 5]) && T.finished([7, 5]) && T.finished([10, 8]));
});

test("serve stats by set add up to the match", () => {
  for (const tour of ["atp", "wta"]) { let n = 0, off = 0;
    for (const c of read(`${tour}-${index.years.at(-2)}-serve.json`).matches) for (const s of [c[7], c[8]]) { n++; if (s.slice(1).reduce((t, x) => t + x[1], 0) !== s[0][1]) off++; assert.ok(s[0][1] <= s[0][0] && s[0][4] <= s[0][3] && s[0][3] <= s[0][0]); }
    assert.ok(n > 300 && off / n < .01, `${off} of ${n} do not add up`); }
  const v = T.serveLine([{ stats: [[50, 5, 2, 30, 20, 10, 4, 2, 40, 16, 9, 8]] }, { stats: [[100, 7, 4, 50, 30, 30, 0, 0, 60, 20, 9, 8]] }], 0).values;
  assert.equal(v[0], 6); near(v[2], 80 / 150); near(v[3], 50 / 80); near(v[4], 40 / 70); near(v[6], .5);
});

test("filters", () => {
  const l = [{ utc: "2026-12-01T10:00Z", court: "Hard", oppRank: 10, won: true }, { utc: "2025-06-01T10:00Z", court: "Grass", oppRank: 40, won: false }, { utc: "2026-06-01T10:00Z", court: null, oppRank: null, won: true }], now = Date.parse("2026-12-25T00:00Z");
  assert.equal(T.inSpan(l, "52", "All", now).length, 2); assert.equal(T.inSpan(l, "2025", "All", now).length, 1); assert.equal(T.inSpan(l, "all", "Hard", now).length, 1);
  assert.equal(T.near(l, 20, 10).length, 1); assert.equal(T.near(l, 25, 15).length, 2); assert.equal(T.record(l).text, "2–1");
});

test("addresses and days", () => {
  for (const h of ["#tennis", "#tennis/day/2026-09-06", "#tennis/players/wta", "#tennis/player/atp/2375", "#tennis/player/atp/2375/14", "#tennis/match/2026-09-06/184599"]) assert.equal(T.writeHash(T.readHash(h)), h);
  assert.equal(T.writeHash(T.readHash("#tennis/player/x/../..")), "#tennis");
  assert.equal(T.dayOf("2026-09-07T03:30Z"), "2026-09-06"); assert.equal(T.dayOf("2026-01-07T04:30Z"), "2026-01-06"); assert.equal(T.dayOf("2026-01-07T05:00Z"), "2026-01-07");
  assert.equal(T.addDays("2026-03-08", 1), "2026-03-09"); assert.equal(T.addDays("2026-11-01", -1), "2026-10-31"); assert.equal(T.addDays("2026-12-31", 1), "2027-01-01");
});

test("best of five only where men play it", () => {
  assert.equal(T.bestOf("atp", "189-2026", "Round 1"), 5); assert.equal(T.bestOf("atp", "189-2026", "Qualifying 1st Round"), 3); assert.equal(T.bestOf("atp", "188-2026", "Qualifying Final"), 5); assert.equal(T.bestOf("wta", "189-2026", "Final"), 3); assert.equal(T.bestOf("atp", "411-2026", "Final"), 3);
});
