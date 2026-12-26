// The News & Updates section's own rules, without a browser.
// Run: node --test news/tests/page.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import "../model.js";

const P = createRequire(import.meta.url)("../../news-page.js"), now = Date.parse("2026-12-26T18:00:00Z"), back = min => new Date(now - min * 6e4).toISOString();
const item = o => ({ id: "1", kind: "news", tags: [], title: "A headline", at: back(10), confidence: "reported", teams: ["BUF"], players: [], game: null, ...o });

test("only web links are followed", () => {
  assert.equal(P.safeUrl("https://x.example/a"), "https://x.example/a");
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "//x.example", "", null]) assert.equal(P.safeUrl(bad), "");
});

test("how long ago, and the time in Eastern", () => {
  assert.equal(P.ago(back(0), now), "just now");
  assert.equal(P.ago(back(5), now), "5 min ago");
  assert.equal(P.ago(back(200), now), "3 hr ago");
  assert.equal(P.ago(back(1440), now), "1 day ago");
  assert.equal(P.ago(back(5000), now), "3 days ago");
  assert.equal(P.ago("nonsense", now), "");
  assert.match(P.when(back(10), now), /^12:50 PM ET/);
  assert.match(P.when(back(3000), now), /^Dec 24, /);
  assert.equal(P.calendar("2027-01-05"), "Jan 5");
  assert.equal(P.calendar(""), "");
});

test("a word only when it matters", () => {
  assert.equal(P.confidenceWord(item({})), "");
  assert.equal(P.confidenceWord(item({ kind: "injury" })), "Reported");
  assert.equal(P.confidenceWord(item({ confidence: "rumor" })), "Rumor");
  assert.equal(P.confidenceWord(item({ confidence: "confirmed" })), "Confirmed");
});

test("a player's page has only his own news", () => {
  const about = { view: "player", teams: ["BUF"], player: { id: "7", name: "Josh Allen" } };
  assert.ok(P.matches(item({ players: [{ id: "7", name: "Josh Allen" }] }), about));
  assert.ok(P.matches(item({ title: "Josh Allen returns to practice" }), about));
  assert.ok(!P.matches(item({ title: "Bills sign a punter" }), about));
  // Another man with the same name on another team.
  assert.ok(!P.matches(item({ teams: ["JAX"], players: [{ id: "8", name: "Josh Allen" }] }), about));
});

test("team, game and soccer pages", () => {
  assert.ok(P.matches(item({}), { view: "team", teams: ["BUF"] }));
  assert.ok(!P.matches(item({}), { view: "team", teams: ["DEN"] }));
  assert.ok(P.matches(item({ teams: [], game: "5" }), { view: "game", teams: ["DEN"], game: "5" }));
  assert.ok(P.matches(item({ teams: [], id: "x" }), { view: "team", teams: ["DEN"], feed: new Set(["x"]) }));
  assert.ok(P.matches(item({}), { view: "soccer", teams: [] }));
  assert.ok(!P.matches(item({}), { view: "soccer", teams: ["ARS"] }));
});

test("what is highlighted", () => {
  assert.ok(P.hot(item({ kind: "injury", to: "out", at: back(600) }), now));
  assert.ok(!P.hot(item({ kind: "injury", to: "questionable" }), now));
  assert.ok(!P.hot(item({ kind: "injury", to: "out", at: back(3000) }), now));
  assert.ok(P.hot(item({ kind: "roster", title: "Bills sign a guard" }), now));
  assert.ok(!P.hot(item({ kind: "roster", title: "Bills sign a guard", confidence: "rumor" }), now));
});

test("a source that is old, failed or missing says so", () => {
  const s = (min, o = {}) => ({ ok: true, at: back(min), coverage: "full", ...o }), say = (source, soon) => P.sourceNote("nfl", source, "Injury list", now, soon);
  assert.equal(say(s(10)), "");
  assert.match(say(s(200)), /This may be out of date/);
  assert.match(say(s(60), true), /This may be out of date/);
  assert.equal(say(s(60)), "");
  assert.match(say(s(10, { ok: false })), /check failed/);
  assert.match(say({ ok: false, at: null, coverage: "full" }), /not read yet/);
  assert.match(P.sourceNote("cfb", { coverage: "none" }, "Injury list", now), /ESPN keeps no injury list for college football, so check the team\./);
  assert.equal(P.sourceNote("cfb", { coverage: "none" }, "Roster moves", now), "");
});

test("the simulator's changes", () => {
  const players = [["1", "A", "BUF", "RECY", 50, 52], ["2", "B", "BUF", "TD", .2, .9], ["3", "C", "BUF", "PASSY", 250, 250], ["4", "D", "BUF", "PTS", 10, 22]];
  assert.deepEqual(P.topMoves(players, 2).map(p => p[0]), ["4", "2"]);
  assert.ok(!P.topMoves(players).some(p => p[0] === "3"), "no move, not listed");
  assert.equal(P.lineText([3.5, 44], "DEN", "BUF"), "DEN −3.5, total 44");
  assert.equal(P.lineText([-3, 44], "DEN", "BUF"), "BUF −3, total 44");
  assert.ok(!P.lineMoved([[3, 44], [3, 44]]));
  assert.ok(P.lineMoved([[3, 44], [3, 43.5]]));
  const doc = { baseline: { players: { 1: { stats: { RECY: 40 } } } }, updates: [{ why: [{ id: "c1" }], players: [["1", "A", "BUF", "RECY", 40, 50]] }, { why: [{ id: "c2" }], players: [["1", "A", "BUF", "RECY", 50, 60]] }] };
  assert.deepEqual(P.originalVsCurrent(doc), [{ id: "1", name: "A", team: "BUF", stat: "RECY", after: 60, before: 40 }]);
  assert.deepEqual([...P.whyIds(doc)], ["c1", "c2"]);
});
