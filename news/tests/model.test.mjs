import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import "../model.js";
import "../providers/espn.js";
const M = globalThis.NewsModel, E = globalThis.NewsEspn;
const fixture = name => JSON.parse(fs.readFileSync(new URL("fixtures/" + name, import.meta.url)));
const NOW = Date.parse("2026-12-26T16:00Z"), iso = t => new Date(t).toISOString(), HOUR = 36e5;
const state = (level, extra = {}) => ({ name: "P", team: "CHI", pos: "WR", status: level === "active" ? "Active" : level, level, injury: "knee", at: iso(NOW), by: "x", url: "u", ...extra });
const many = n => Object.fromEntries(Array.from({ length: n }, (_, i) => [String(i), state("out")]));

test("sorts a hand-labelled set of real headlines", () => {
  const rows = fixture("headlines.json");
  const miss = rows.filter(([title, type, label]) => { const c = M.classify(title, type); return (c.skip ? "skip" : c.kind) !== label; });
  console.log(`classification: ${rows.length - miss.length} of ${rows.length} (${((1 - miss.length / rows.length) * 100).toFixed(1)}%)`);
  assert.ok(rows.length >= 120);
  assert.ok(1 - miss.length / rows.length >= .9);
});

test("skips by type, and marks linked or expected moves as rumors", () => {
  assert.equal(M.classify("Anything at all", "Recap").skip, true);
  assert.equal(M.classify("Anything at all", "Media").skip, true);
  assert.equal(M.classify("Arsenal linked with Smith transfer", "Story").confidence, "rumor");
  assert.equal(M.classify("Sources: Bears expected to sign Able", "HeadlineNews").confidence, "rumor");
  assert.equal(M.classify("Able expected to miss two weeks with knee injury", "HeadlineNews").confidence, "reported");
  assert.deepEqual(M.classify("Bears fire head coach", "HeadlineNews").tags, ["coaching"]);
});

test("levels", () => {
  for (const [word, want] of [["Active", "active"], ["Probable", "active"], ["Questionable", "questionable"], ["Day-To-Day", "questionable"], ["Doubtful", "doubtful"], ["Out", "out"], ["Suspension", "out"], ["Injured Reserve", "reserve"], ["Something new", "questionable"]]) assert.equal(M.level(word), want, word);
});

test("removes repeats by id and by near-identical title, keeping the earliest", () => {
  const item = (id, title, hours, extra = {}) => ({ id, title, at: iso(NOW - hours * HOUR), seen: iso(NOW), teams: ["CHI"], players: [], kind: "news", ...extra });
  const out = M.mergeItems([item("a", "Bears place Able on injured reserve", 5)], [item("a", "Bears place Able on injured reserve", 5, { seen: "later" }), item("b", "Bears place Able on injured reserve.", 1), item("c", "Bears place Baker on waivers", 1), item("d", "Bears place Able on injured reserve", 1, { teams: ["GB"] }), item("old", "Very old", 24 * 20)], NOW);
  assert.deepEqual(out.map(i => i.id).sort(), ["a", "c", "d"]);
  assert.equal(out.find(i => i.id === "a").seen, iso(NOW));
  const many = kind => Array.from({ length: 200 }, (_, n) => item(kind + n, `${kind} ${n} number ${n * 7}`, n / 100, { kind }));
  const mixed = M.mergeItems([], [...many("injury"), ...many("roster"), item("only", "One headline from last week", 150)], NOW);
  assert.ok(mixed.some(i => i.id === "only"), "a busy injury list doesn't push the headlines out");
  assert.equal(M.mergeItems([], Array.from({ length: 400 }, (_, n) => item("n" + n, `story ${n} number ${n * 7}`, n / 100)), NOW).length, 150);
});

test("the first read makes no changes", () => {
  const r = M.refresh(null, { 1: state("out") }, NOW);
  assert.equal(r.changes.length, 0);
  assert.equal(r.players[1].seen, iso(NOW));
});

test("a change of level is recorded, an explicit Active at once", () => {
  const old = { at: iso(NOW - HOUR), players: { 1: state("questionable", { seen: "s" }), 2: state("out") } };
  const r = M.refresh(old, { 1: state("out"), 2: state("active"), 3: state("doubtful"), 4: state("active") }, NOW);
  assert.deepEqual(r.changes.map(c => [c.player, c.from, c.to]), [["1", "questionable", "out"], ["2", "out", "active"], ["3", "active", "doubtful"]]);
  assert.equal(r.players[2], undefined);
});

test("a player who disappears is active only after two good reads 5 minutes apart", () => {
  const old = { at: iso(NOW - HOUR), players: { 1: state("out"), 2: state("out") } };
  const first = M.refresh(old, { 2: state("out") }, NOW);
  assert.equal(first.changes.length, 0);
  assert.equal(first.players[1].gone, iso(NOW));
  const soon = M.refresh({ at: iso(NOW), players: first.players }, { 2: state("out") }, NOW + 4 * 6e4);
  assert.equal(soon.changes.length, 0);
  const later = M.refresh({ at: iso(NOW), players: soon.players }, { 2: state("out") }, NOW + 5 * 6e4);
  assert.deepEqual(later.changes.map(c => [c.player, c.to]), [["1", "active"]]);
  assert.equal(later.players[1], undefined);
  const back = M.refresh({ at: iso(NOW), players: first.players }, { 1: state("out"), 2: state("out") }, NOW + 6e5);
  assert.equal(back.players[1].gone, undefined);
});

test("a player pushed off a full list by newer entries is not cleared", () => {
  const at = min => iso(NOW - min * 6e4), page = n => Object.fromEntries(Array.from({ length: n }, (_, i) => [100 + i, state("active", { at: at(i) })]));
  const before = { 1: state("reserve", { at: at(500) }), 2: state("out", { at: at(5) }), 3: state("out", { at: at(500), team: "ZZZ" }) };
  const run = n => { let o = { at: iso(NOW - HOUR), players: before }; for (const t of [0, 6e5]) { const r = M.refresh(o, page(n), NOW + t); o = { at: iso(NOW + t), players: r.players, changes: r.changes }; } return o; };
  // Player 2's entry is newer than others still on the list, and player 3's team isn't full: those two really left.
  assert.deepEqual(run(25).changes.map(c => c.player), ["2", "3"]);
  assert.deepEqual(Object.keys(run(25).players), ["1"]);
  assert.deepEqual(run(24).changes.map(c => c.player), ["1", "2", "3"]);
  // Pushed off players don't make a good read look short.
  const long = Object.fromEntries(Array.from({ length: 90 }, (_, i) => [1000 + i, state("reserve", { at: at(900) })]));
  assert.equal(M.refresh({ at: iso(NOW - HOUR), players: long }, page(25), NOW).suspect, false);
});

test("a short read is refused", () => {
  const r = M.refresh({ at: iso(NOW), players: many(20) }, many(11), NOW);
  assert.equal(r.suspect, true);
  assert.equal(Object.keys(r.players).length, 20);
  assert.equal(r.changes.length, 0);
  assert.equal(M.refresh({ at: iso(NOW), players: many(20) }, many(12), NOW).suspect, false);
  assert.equal(M.refresh({ at: iso(NOW), players: many(19) }, many(1), NOW).suspect, false);
});

test("stale, unavailable and none", () => {
  const at = m => ({ at: iso(NOW - m * 6e4), coverage: "full" });
  assert.equal(M.freshness(at(44), NOW), "ok");
  assert.equal(M.freshness(at(46), NOW), "ok");
  assert.equal(M.freshness(at(46), NOW, { soon: true }), "stale");
  assert.equal(M.freshness(at(181), NOW), "stale");
  assert.equal(M.freshness({ at: null, coverage: "full" }, NOW), "unavailable");
  assert.equal(M.freshness({ at: null, coverage: "none" }, NOW), "none");
});

test("breaking and rank", () => {
  const base = { at: iso(NOW - HOUR), confidence: "reported", teams: ["CHI"], players: [], title: "t", kind: "injury" };
  assert.equal(M.breaking({ ...base, from: "active", to: "out" }, NOW), true);
  assert.equal(M.breaking({ ...base, from: "out", to: "active" }, NOW), true);
  assert.equal(M.breaking({ ...base, from: "questionable", to: "active" }, NOW), false);
  assert.equal(M.breaking({ ...base, from: "active", to: "out", at: iso(NOW - 7 * HOUR) }, NOW), false);
  assert.equal(M.breaking({ ...base, kind: "roster", title: "Bears trade Able" }, NOW), true);
  assert.equal(M.breaking({ ...base, kind: "roster", title: "Bears trade Able", confidence: "rumor" }, NOW), false);
  const list = [{ ...base, id: "news", kind: "news" }, { ...base, id: "roster", kind: "roster" }, { ...base, id: "change", to: "out", players: [{ id: "1" }] }, { ...base, id: "injury" }];
  assert.deepEqual(M.rank(list, { player: "1", team: "CHI", now: NOW }).map(i => i.id), ["change", "injury", "roster", "news"]);
});

test("reads ESPN's lists without keeping its sentences", () => {
  const players = E.players("nfl", fixture("injuries.json"));
  assert.equal(players[101].by, "Ian Writer, Example Network");
  assert.equal(players[101].confirmed, false);
  assert.equal(players[102].confirmed, true);
  assert.equal(players[103].by, "coach Sam Stone");
  assert.equal(players[103].level, "reserve");
  assert.equal(players[104].level, "active");
  assert.ok(!/elephant|Zebra/.test(JSON.stringify(players)));
  assert.equal(E.injuryItem("nfl", players[101], "101", NOW).title, "Alan Able questionable (left knee)");
  assert.equal(E.injuryItem("nba", { ...players[101], status: "Day-To-Day" }, "101", NOW).title, "Alan Able day-to-day (left knee)");
  assert.equal(E.injuryItem("nfl", players[103], "103", NOW).title, "Carl Cole placed on injured reserve (left knee)");
  const moves = E.moves("nfl", fixture("transactions.json"), NOW);
  assert.deepEqual(moves.map(m => m.title), ["Bengals: activated LB Alex Ames from injured reserve", "Bengals: acquired G Jim Roe Jr. from the L.A. Rams", "Bengals: signed S Rex Young to the active roster"]);
  assert.ok(moves.every(m => m.dayOnly && m.confidence === "confirmed"));
  const items = E.items("nfl", fixture("news.json"), { 3: "CHI" }, NOW);
  assert.deepEqual(items.map(i => [i.id, i.confidence]), [["e1", "rumor"]]);
  assert.ok(!/elephant/.test(JSON.stringify(items)));
});

test("a game's summary gives weather and starters, and nothing it doesn't say", () => {
  const header = { id: "900", competitions: [{ competitors: [{ homeAway: "home", team: { id: "9", abbreviation: "GB" } }, { homeAway: "away", team: { id: "3", abbreviation: "CHI" } }] }] };
  const s = E.fromSummary("nfl", { header, gameInfo: { weather: { temperature: 20, gust: 25, precipitation: 10, link: { href: "http://x.test/w" } } } }, NOW);
  assert.equal(s.weather.temp_f, 20);
  assert.equal(s.weather.link, "https://x.test/w");
  assert.equal(s.starters, null);
  const g = E.fromSummary("nhl", { header, goalies: { homeTeam: { athletes: [{ displayName: "A" }] }, awayTeam: { athletes: [] } } }, NOW);
  assert.equal(g.goalies, null);
});

test("the same two files run as plain browser scripts", () => {
  const page = {};
  vm.createContext(page);
  for (const f of ["../model.js", "../providers/espn.js"]) vm.runInContext(fs.readFileSync(new URL(f, import.meta.url), "utf8"), page);
  assert.equal(typeof page.NewsModel.rank, "function");
  assert.equal(typeof page.NewsEspn.items, "function");
});
