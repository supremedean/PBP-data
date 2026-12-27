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

// What changed: one game with two updates, then the list's own line.
const ch = (player, name, from, to, extra = {}) => ({ id: player + to, player, name, team: "OKC", from, to, by: "A <b>Reporter</b>", url: "javascript:alert(1)", at: back(30), seen: back(25), ...extra });
const changedGame = (...updates) => ({ lg: "nba", row: { game: "nba-1", espn: "1", home: { abbr: "HOU" }, away: { abbr: "OKC" } }, doc: { updates, baseline: { players: { 1: { stats: { MIN: 34 } }, 2: { stats: { MIN: 31 } }, 3: { stats: { MIN: 11 } } } } } });
const upd = (why, line, min = 20) => ({ at: back(min), why, line, score: [[115, 106.5], [114.5, 101.7]], players: [] });

test("the line under a game names regulars, biggest first, and uses the list's newer line", () => {
  const x = changedGame(upd([ch("3", "Bench Three", "active", "out"), ch("2", "Isaiah Hartenstein", "active", "out"), ch("1", "Shai Gilgeous-Alexander", "active", "out")], [[8.5, 221.5], [13.5, 216.5]]));
  assert.deepEqual(P.reasonFor(x, [15.5, 217.5]), { who: "Out: Gilgeous-Alexander +1", line: "was HOU −8.5" });
  assert.equal(P.reasonFor(x).line, "was HOU −8.5");
  assert.equal(P.reasonFor(x, [8.5, 221]).line, "");
  // Out and back in is no change, and a bench player alone is no reason unless the line moved.
  assert.equal(P.reasonFor(changedGame(upd([ch("1", "Shai Gilgeous-Alexander", "active", "out")], [[3, 220], [3, 220]], 60), upd([ch("1", "Shai Gilgeous-Alexander", "out", "active")], [[3, 220], [3, 220]]))), null);
  assert.equal(P.reasonFor(changedGame(upd([ch("3", "Bench Three", "active", "out")], [[3, 220], [3.5, 220]]))), null);
  assert.equal(P.reasonFor(changedGame(upd([ch("2", "Jaren Jackson Jr.", "out", "active")], [[3, 220], [3, 220]]))).who, "Back: Jackson");
});

test("the line before the news", () => {
  assert.equal(P.wasText([2, 220], [-3, 220], "HOU", "OKC"), "was HOU −2");
  assert.equal(P.wasText([0, 220], [1.5, 220], "HOU", "OKC"), "was even");
  assert.equal(P.wasText([2, 220], [2.5, 217], "HOU", "OKC"), "total was 220");
  assert.equal(P.wasText([2, 220], [2.5, 219], "HOU", "OKC"), "");
  assert.equal(P.wasText(undefined, [NaN, NaN], "HOU", "OKC"), "");
});

test("the feed is newest first, two days at most, and safe", () => {
  const rows = P.feedRows([changedGame(upd([ch("1", "Shai <i>", "active", "out")], [[8.5, 221.5], [13.5, 216.5]], 90), upd([], null, 4000)), changedGame(upd([ch("2", "B", "out", "active")], null, 10))], now);
  assert.deepEqual(rows.map(r => r.u.at), [back(10), back(90)]);
  const html = P.feedHtml(rows, false, now);
  assert.match(html, /HOU −8.5, total 221.5 → <b>HOU −13.5, total 216.5<\/b>/);
  assert.match(html, /OKC 106.5, HOU 115.0 → <b>OKC 101.7, HOU 114.5<\/b>/);
  assert.doesNotMatch(html, /<i>|javascript:|<b>Reporter/);
});

test("hurt players are ordered by playing time, and nobody is dropped", () => {
  const file = { meta: { league: "nfl" }, players: [{ name: "Slot Man", team: "away", pos: "WR", snap_share: { projected: .3, recent: .35 } }], absent: { away: { players: [{ name: "Big Guard", pos: "G", usual: 1 }, { name: "First Passer", pos: "QB", usual: 1 }] } } };
  const list = ["Aaron Unknown", "Slot Man", "Big Guard", "First Passer"].map((name, i) => ({ name, pos: ["LB", "WR", "G", "QB"][i], status: i === 1 ? "Questionable" : "Out" }));
  const r = P.byPart(list, file, "away");
  assert.deepEqual(r.list.map(p => p.name), ["First Passer", "Big Guard", "Slot Man", "Aaron Unknown"]);
  assert.equal(r.show, 3);
  // Without a simulator file it stays by status, with no fold.
  assert.deepEqual(P.byPart(list, null, "away").show, 0);
});

test("a healthy player left inactive is not shown as injured", () => {
  const say = (status, injury, at) => P.hurtWords({ status, injury }, at);
  assert.equal(say("Out", "Coach's Decision", "2026-12-27T19:38:00Z"), "Inactive Dec 27, coach's decision");
  assert.equal(say("Out", "Coach's Decision"), "Inactive, coach's decision");
  assert.equal(say("Out", "Left Knee", "2026-12-27T19:38:00Z"), "Out · Left Knee");
  assert.equal(say("Questionable", ""), "Questionable");
});
