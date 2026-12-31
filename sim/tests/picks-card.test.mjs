// "Our leans" on a game page (picks-card.js).  node --test sim/tests/picks-card.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const P = createRequire(import.meta.url)("../../picks-card.js");

const columns = ["id", "kind", "player", "name", "team", "stat", "side", "line", "price", "sim", "win", "lose", "rank"];
const picks = { columns, home: "DEN", away: "WSH", rows: [
  ["spread", "spread", null, null, "WSH", null, "away", 7, -115, .52, .49, .45, null],
  ["a", "prop", "1", "A", "DEN", "PRA", "under", 16.5, -110, .7, .6, .4, 2],
  ["b", "prop", "2", "B", "DEN", "PTS", "over", 9.5, null, .6, .55, .45, 1],
  ["c", "prop", "3", "C", "MIN", "AST", "over", 2.5, -110, .6, .55, .45, 3],
  ["d", "prop", "4", "D", "MIN", "AST", "over", 2.5, -110, .6, .55, .45, null],
] };
const report = { bets: [{ kind: "spread", result: "push" }], leans: [], box: { home: [["1", "A", { PTS: 9, REB: 5, AST: 2 }]], away: [] }, players: [{ id: "2", stat: "PTS", actual: 8 }] };

test("ranked props in order, graded from the report or the box score", () => {
  const d = P.build(picks, report);
  assert.deepEqual(d.top.map(x => [x.name, x.got, x.result]), [["B", 8, "lost"], ["A", 16, "won"], ["C", null, "void"]]);
  assert.equal(d.lines[0].result, "push");
  assert.equal(P.summary(d), "Game lines 0 won, 0 lost, 1 push · Props 1 won, 1 lost");
});

test("nothing is marked before the report", () => {
  const d = P.build(picks, null);
  assert.ok(d.top.every(x => x.result === null) && d.lines[0].result === null);
  assert.equal(P.summary(d), "");
});

test("pick folders", () => {
  assert.equal(P.folder("nfl", "2026_17_HOU_GB", ""), "2026-wk17");
  assert.equal(P.folder("nba", "nba-1", "2026-12-30T03:30:00Z"), "2027-wk11");
  assert.equal(P.folder("nba", "nba-1", "2027-01-06T01:00:00Z"), "2027-wk12");
});

test("a game line shows the side we made likelier", () => {
  const cols = ["kind", "team", "side", "line", "price", "other", "win", "lose"];
  const d = P.build({ columns: cols, home: "DET", away: "NYG", rows: [["winner", "NYG", "away", null, 277, -350, .29, .71]] }, { bets: [{ kind: "winner", result: "lost" }], leans: [], players: [], box: { home: [], away: [] } });
  assert.deepEqual([d.lines[0].team, d.lines[0].price, d.lines[0].result, Math.round(d.lines[0].chance * 100)], ["DET", -350, "won", 71]);
});

test("the official result replaces the report's, and the last row counts", () => {
  const csv = 'game,id,kind,actual,result,note\ng,b,prop,9,lost,\ng,b,prop,10,won,"correction, late"\nother,a,prop,1,lost,\ng,spread,spread,3,won,\n';
  const graded = P.official(csv, "g");
  const d = P.build({ columns, home: "DEN", away: "WSH", rows: picks.rows }, report, graded);
  assert.deepEqual([d.top[0].got, d.top[0].result, d.top[1].result, d.lines[0].result], [10, "won", "won", "won"]);
});

test("a prop's percent is the model's chance after the lean on the book, as on the Board", () => {
  const d = P.build(picks, null);
  assert.deepEqual(d.top.map(x => x.chance), [.55, .6, .55]);
  assert.match(P.html(d, false), /same as on the Board/);
  // Games from before the lists were saved only have the simulator's own.
  const old = P.build({ columns, home: "DEN", away: "WSH", rows: [] }, { ...report, leans: [{ name: "A", team: "home", home: 1, stat: "PTS", side: "over", line: 9.5, price: null, chance: .7, actual: 8, result: "lost" }], home: { abbr: "DEN" } });
  assert.equal(old.top[0].chance, .7); assert.match(P.html(old, true), /before it leans on the book/);
});
