import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { addNotes, due, listed, nap, pause, pressing, stillThere, stuck, untilReport, watched, write } from "../collect.mjs";
import { boards, compare } from "../clock.mjs";
import { pdf } from "./report-pdf.mjs";

const here = path.dirname(fileURLToPath(import.meta.url)), COLLECT = path.join(here, "../collect.mjs");
const file = name => fs.readFileSync(path.join(here, "fixtures", name), "utf8");
const NOW = Date.parse("2026-12-26T16:00Z"), MIN = 6e4;

// A small ESPN: the NFL has the fixtures, every other league has empty lists. `answer` replaces one.
async function site() {
  const answer = {}, server = http.createServer((req, res) => {
    const url = req.url.split("?")[0], nfl = url.startsWith("/football/nfl/"), kind = url.split("/").at(-1);
    let body = answer[url];
    if (body === undefined && url.startsWith("/report/")) body = 403;
    if (body === undefined && url === "/nflcom") body = "";
    if (body === undefined) body = url === "/club" ? file("club.csv") : kind === "news" ? nfl ? file("news.json") : '{"articles":[]}' : kind === "injuries" ? nfl ? file("injuries.json") : '{"injuries":[]}' : nfl ? file("transactions.json") : '{"transactions":[]}';
    if (typeof body === "number") { res.statusCode = body; return res.end("no"); }
    res.end(body);
  });
  await new Promise(r => server.listen(0, r));
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "news-")), base = `http://127.0.0.1:${server.address().port}/`;
  const run = (now, args = ["--out", out], env = {}) => new Promise(done => execFile(process.execPath, [COLLECT, ...args], { env: { ...process.env, GITHUB_ACTIONS: "", ESPN_API: base, CLUB_URL: base + "club", INJURY_URL: base + "nflcom", REPORT_URL: base + "report/", PBP_DATA: path.join(here, "fixtures/data"), NOW: String(now), ...env } }, (err, stdout, stderr) => done({ code: err?.code || 0, stdout, stderr })));
  const doc = lg => JSON.parse(fs.readFileSync(path.join(out, lg + ".json"), "utf8"));
  const close = () => { server.close(); fs.rmSync(out, { recursive: true, force: true }); };
  return { answer, out, run, doc, close };
}
const injuries = change => { const d = JSON.parse(file("injuries.json")); change(d.injuries[0].injuries); return JSON.stringify(d); };
const INJ = "/football/nfl/injuries", NEWS = "/football/nfl/news";

test("first read, then a change, the club's report and no comment text", async () => {
  const s = await site();
  try {
    assert.equal((await s.run(NOW)).code, 0);
    let d = s.doc("nfl");
    assert.equal(d.changes.length, 0);
    assert.deepEqual(Object.keys(d.players), ["101", "102", "103"]);
    // The club says Out where ESPN says Questionable: both are kept.
    assert.equal(d.players[101].club.status, "Out");
    assert.equal(d.players[101].conflict, true);
    assert.equal(d.players[101].status, "Questionable");
    assert.equal(d.players[102].conflict, false);
    // Only entries from the last 3 days are shown on a first read.
    assert.deepEqual(d.items.filter(i => i.id.startsWith("i")).map(i => i.players[0].id).sort(), ["101", "102"]);
    assert.equal(s.doc("cfb").sources.injuries.coverage, "none");

    s.answer[INJ] = injuries(rows => { rows[0].status = "Out"; });
    await s.run(NOW + 10 * MIN);
    d = s.doc("nfl");
    assert.deepEqual(d.changes.map(c => [c.player, c.from, c.to]), [["101", "questionable", "out"]]);
    const item = d.items.find(i => i.change === d.changes[0].id);
    assert.equal(item.title, "Alan Able out (left knee)");
    assert.equal(item.breaking, true);
    const log = fs.readFileSync(path.join(s.out, "log/nfl-2026-12.jsonl"), "utf8").trim().split("\n");
    assert.equal(log.length, 1);
    const everything = fs.readdirSync(s.out, { recursive: true }).filter(f => f.includes(".")).map(f => fs.readFileSync(path.join(s.out, f), "utf8")).join("");
    assert.ok(!/elephant|Zebra/.test(everything));
  } finally { s.close(); }
});

test("NFL.com's report comes before nflverse's file, and a changed page falls back to it", async () => {
  const s = await site();
  try {
    s.answer["/nflcom"] = file("nfl-injuries.html");
    await s.run(NOW);
    const club = () => { const { status, practice } = s.doc("nfl").players[101].club; return [status, practice]; };
    assert.deepEqual(club(), ["Doubtful", "Did Not Participate In Practice"]);
    assert.equal(s.doc("nfl").players[101].status, "Questionable");
    s.answer["/nflcom"] = "<html>new layout</html>";
    assert.match((await s.run(NOW + 10 * MIN)).stdout, /NFL.com's report skipped/);
    assert.deepEqual(club(), ["Out", "Limited Participation in Practice"]);
  } finally { s.close(); }
});

test("a failed source keeps its old rows and time, and the others go on", async () => {
  const s = await site();
  try {
    await s.run(NOW);
    const before = s.doc("nfl");
    s.answer[INJ] = 500;
    s.answer[NEWS] = "{ this is not json";
    await s.run(NOW + 40 * MIN);
    const d = s.doc("nfl");
    assert.equal(d.sources.injuries.ok, false);
    assert.equal(d.sources.injuries.at, before.sources.injuries.at);
    assert.equal(d.sources.injuries.error, "HTTP 500");
    assert.equal(d.sources.news.error, "not valid JSON");
    assert.equal(d.sources.news.at, before.sources.news.at);
    assert.equal(d.sources.moves.ok, true);
    assert.deepEqual(d.players, before.players);
    assert.ok(d.items.some(i => i.id === "e1"));
    assert.equal(d.changes.length, 0);
    const u = JSON.parse(fs.readFileSync(path.join(s.out, "usage.json"))).days["2026-12-26"];
    assert.equal(u.reads, 2);
    assert.equal(u.failed, 4);
    assert.ok(u.requests > 40 && u.bytes > 0 && u.ms >= 0);
    assert.deepEqual(u.ai, { calls: 0, tokens: 0, usd: 0 });
  } finally { s.close(); }
});

test("an answer of the wrong shape is a failure, not an empty list", async () => {
  const s = await site();
  try {
    await s.run(NOW);
    s.answer[INJ] = "{}";
    await s.run(NOW + 40 * MIN);
    assert.equal(s.doc("nfl").sources.injuries.ok, false);
    assert.equal(Object.keys(s.doc("nfl").players).length, 3);
  } finally { s.close(); }
});

test("a rumor or a headline never makes a change", async () => {
  const s = await site();
  try {
    await s.run(NOW);
    const d = JSON.parse(file("news.json"));
    d.articles.push({ ...d.articles[0], id: 77, headline: "Rumor: Alan Able could leave Bears, reportedly out for season" });
    s.answer[NEWS] = JSON.stringify(d);
    await s.run(NOW + 10 * MIN);
    assert.equal(s.doc("nfl").changes.length, 0);
    assert.equal(s.doc("nfl").items.find(i => i.id === "e77").confidence, "rumor");
    assert.equal(s.doc("nfl").players[101].level, "questionable");
  } finally { s.close(); }
});

test("a file is rewritten for new content or after 30 minutes, not for a new time", async () => {
  const s = await site();
  try {
    await s.run(NOW);
    const first = s.doc("nfl").updated;
    await s.run(NOW + 10 * MIN);
    assert.equal(s.doc("nfl").updated, first);
    await s.run(NOW + 30 * MIN);
    assert.notEqual(s.doc("nfl").updated, first);
  } finally { s.close(); }
});

test("the NBA's report makes a change before ESPN has it, and a bad one changes nothing", async () => {
  const s = await site(), row = (name, status) => [[136, { day: "12/26/2026", time: "07:00 (ET)", matchup: "OKC@HOU", team: "Oklahoma City Thunder", name, status, reason: "Injury/Illness - Right Ankle Sprain" }]];
  const at = m => `/report/Injury-Report_2026-12-26_11_${m}AM.pdf`, title = m => `Injury Report: 12/26/26 11:${m} AM`;
  try {
    s.answer["/basketball/nba/injuries"] = JSON.stringify({ injuries: [{ injuries: [{ status: "Out", date: "2026-12-20T16:00Z", athlete: { id: "9", displayName: "Al Able", team: { abbreviation: "OKC" } } }] }] });
    s.answer["/basketball/nba/teams/undefined/roster"] = JSON.stringify({ athletes: [{ id: "8", displayName: "Bo Best", position: { abbreviation: "G" } }, { id: "9", displayName: "Al Able" }] });
    await s.run(NOW);
    assert.equal(s.doc("nba").changes.length, 0);
    s.answer[at("15")] = pdf(title("15"), [row("Best, Bo", "Out")]);
    await s.run(NOW + 15 * MIN);
    const d = s.doc("nba");
    assert.deepEqual(d.changes.map(c => [c.player, c.team, c.from, c.to, c.by, c.confirmed]), [["8", "OKC", "active", "out", "the NBA's injury report", true]]);
    assert.equal(d.items[0].title, "Bo Best out (right ankle sprain)");
    s.answer[at("30")] = "not a report";
    const r = await s.run(NOW + 30 * MIN);
    assert.match(r.stdout, /injury report was not read/);
    assert.deepEqual(s.doc("nba").players, d.players);
    assert.equal(s.doc("nba-report").at, "2026-12-26T16:15:00.000Z");
    // ESPN drops Able as the league clears him: active at once, not after a second look at ESPN.
    s.answer["/basketball/nba/injuries"] = '{"injuries":[]}';
    s.answer[at("45")] = pdf(title("45"), [row("Able, Al", "Available")]);
    await s.run(NOW + 45 * MIN);
    assert.deepEqual(s.doc("nba").changes.filter(c => c.player === "9").map(c => [c.from, c.to, c.at, c.by]), [["out", "active", "2026-12-26T16:15:00.000Z", "the NBA's injury report"]]);
    assert.equal(s.doc("nba").players[9], undefined);
  } finally { s.close(); }
});

test("a change starts from what a note said of today's game", async () => {
  const s = await site(), list = (status, comment) => JSON.stringify({ injuries: [{ injuries: [{ status, date: "2026-12-26T15:00Z", shortComment: comment, athlete: { id: "9", displayName: "Al Able", team: { abbreviation: "OKC" } } }] }] });
  try {
    s.answer["/basketball/nba/injuries"] = list("Out", "Able (ankle) is questionable for Saturday's game.");
    await s.run(NOW);
    s.answer["/basketball/nba/injuries"] = list("Doubtful", "Able (ankle) is doubtful for Saturday's game.");
    await s.run(NOW + 10 * MIN);
    assert.deepEqual(s.doc("nba").changes.map(c => [c.from, c.to]), [["questionable", "doubtful"]]);
    s.answer["/basketball/nba/injuries"] = list("Out", "Able (ankle) is doubtful for Saturday's game.");
    await s.run(NOW + 20 * MIN);
    assert.deepEqual(s.doc("nba").changes[0].to, "out");
  } finally { s.close(); }
});

test("publishing is refused outside Actions", async () => {
  const s = await site();
  try {
    const r = await s.run(NOW, ["--publish"]);
    assert.notEqual(r.code, 0);
    assert.match(r.stderr, /only in GitHub Actions/);
  } finally { s.close(); }
});

test("three failures in a row are a fault, one or two are not", () => {
  const held = {};
  assert.deepEqual([true, true, false, true, true, true].map(f => stuck(held, "publish", f)), [false, false, false, false, false, true]);
  assert.equal(stuck(held, "nfl", true), false);
});

test("when to commit, how long to sleep, and the size of a file", () => {
  const games = [{ statusName: "STATUS_SCHEDULED", startUtc: new Date(NOW + 80 * MIN).toISOString(), away: { abbr: "CHI" }, home: { abbr: "GB" } }];
  const sched = at => ({ nfl: { games: at }, nba: { games: [] } });
  assert.equal(nap(sched(games), NOW), 5 * MIN);
  assert.equal(nap(sched(games), NOW - 120 * MIN), 10 * MIN);
  // Round the clock: far from any game, after the last one, and with no games at all.
  assert.equal(nap(sched(games), NOW - 600 * MIN), 10 * MIN);
  assert.equal(nap(sched(games), NOW + 200 * MIN), 10 * MIN);
  assert.equal(nap(sched([]), NOW), 10 * MIN);
  assert.equal(pressing("nfl", [{ team: "CHI" }, { team: "DAL" }], games, NOW).length, 1);
  assert.equal(pressing("nhl", [{ team: "CHI" }], games, NOW).length, 0);
  assert.equal(due([], new Date(NOW - 10 * MIN).toISOString(), NOW), false);
  assert.equal(due([], new Date(NOW - 30 * MIN).toISOString(), NOW), true);
  assert.equal(due([1], new Date(NOW).toISOString(), NOW), true);
  const big = Array.from({ length: 3000 }, (_, i) => ({ id: String(i), name: "x".repeat(200) }));
  const text = write({ lg: "nfl", updated: "", sources: {}, items: [], players: {}, changes: big });
  assert.ok(Buffer.byteLength(text) <= 290_000);
  assert.equal(JSON.parse(text).changes[0].id, "0");
});

const lined = (id, home, total, start = "2026-12-26T18:00Z", state = "pre") => ({ id, date: start, status: { type: { state } }, competitions: [{ competitors: [{ homeAway: "home", team: { abbreviation: "H" + id } }, { homeAway: "away", team: { abbreviation: "A" + id } }], odds: home === null ? undefined : [{ provider: { name: "DraftKings" }, spread: home, overUnder: total }] }] });

test("the clock keeps a line's moves and its leaving, each with the look before", () => {
  const last = {}, look = (min, ...events) => compare("nba", { events }, last, NOW + min * MIN);
  assert.deepEqual(look(0, lined("1", -7.5, 220), lined("2", 3, 230)).map(r => [r.game, r.from, r.to, r.first, r.after]), [["1", null, [7.5, 220], true, null], ["2", null, [-3, 230], true, null]]);
  assert.equal(look(1, lined("1", -7.5, 220), lined("2", 3, 230)).length, 0);
  const [gone] = look(2, lined("1", null), lined("2", 3, 230));
  assert.deepEqual([gone.game, gone.from, gone.to, gone.after, gone.seen], ["1", [7.5, 220], null, "2026-12-26T16:01:00.000Z", "2026-12-26T16:02:00.000Z"]);
  assert.deepEqual(look(8, lined("1", -13.5, 214), lined("2", 3, 230)).map(r => [r.from, r.to, r.first]), [[null, [13.5, 214], false]]);
  // No line anywhere: the feed failed. A started game, and one further off, are left alone.
  assert.equal(look(9, lined("1", null), lined("2", null)).length, 0);
  assert.equal(look(10, lined("1", -1, 200, "2026-12-26T18:00Z", "in"), lined("3", -1, 200, "2026-12-27T18:00Z")).length, 0);
  assert.equal(compare("nba", { message: "no" }, last, NOW).length, 0);
  // A board that breaks halfway leaves nothing noted, so the next look still finds the move.
  const broken = { ...lined("9", -2, 200), competitions: [{ odds: [{ provider: { name: "DraftKings" }, spread: -2 }] }] };
  assert.throws(() => look(11, lined("1", -10, 214), broken));
  assert.deepEqual(look(12, lined("1", -10, 214)).map(r => [r.from, r.to]), [[[13.5, 214], [10, 214]]]);
});

test("the clock asks only for days with a game close, and a fault doesn't stop the wait", async () => {
  const g = (startUtc, statusName = "STATUS_SCHEDULED") => ({ startUtc, statusName });
  // A late start in New York belongs to the day before in UTC.
  const sched = { nfl: { games: [g("2026-12-26T18:00Z"), g("2026-12-26T18:30Z"), g("2026-12-26T23:00Z")] }, nba: { games: [g("2026-12-26T17:00Z", "STATUS_FINAL")] } };
  assert.deepEqual(boards(sched, NOW), [["nfl", "20261226"]]);
  assert.deepEqual(boards({ nba: { games: [g("2026-12-27T03:00Z")] } }, Date.parse("2026-12-27T01:00Z")), [["nba", "20261226"]]);
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "clock-")), was = globalThis.fetch, soon = new Date(Date.now() + 36e5).toISOString();
  try {
    let body = JSON.stringify({ events: [lined("1", -3, 44, soon)] });
    globalThis.fetch = async () => ({ ok: true, text: async () => body });
    const now = { nfl: { games: [g(soon)] } }, last = {};
    assert.equal(await pause(20, now, last, out), 1);
    assert.equal(fs.readdirSync(path.join(out, "clock")).length, 1);
    globalThis.fetch = async () => { throw Error("down"); };
    assert.equal(await pause(20, now, last, out), 0);
    body = "";
  } finally { globalThis.fetch = was; fs.rmSync(out, { recursive: true, force: true }); }
});

test("a note about tonight is kept with what it changed, once", () => {
  const p = (level, to, day = "2026-12-27", more = {}) => ({ level, ...(to ? { note: { to, day } } : {}), ...more });
  const old = { 1: p("out"), 2: p("out", null, null, { back: "2026-12-27" }), 3: p("questionable"), 4: { level: "out", note: { to: "questionable", day: "2026-12-27", from: "out", seen: "x" } } };
  const now = { 1: p("out", "questionable"), 2: p("out", "out"), 3: p("questionable", "questionable"), 4: p("out", "questionable"), 5: p("out") };
  assert.deepEqual(addNotes(now, old, NOW).map(x => [x.note.from, x.note.to]), [["out", "questionable"], ["questionable", "out"]]);
  assert.equal(now[4].note.seen, "x");
  // The NBA's report says out where ESPN's Out had him due back, and stays the source.
  const report = { ...p("out", "out"), back: "2026-12-27" };
  report.note.by = "the NBA's injury report";
  const by = { 2: structuredClone(report) };
  assert.deepEqual(addNotes(by, old, NOW).map(x => [x.note.from, x.note.to, x.note.by]), [["questionable", "out", "the NBA's injury report"]]);
  assert.equal(addNotes({ 2: structuredClone(report) }, by, NOW + 6e4).length, 0);
  // The same player is then ruled out for the same game.
  const later = { 4: p("out", "out") };
  assert.deepEqual(addNotes(later, now, NOW).map(x => [x.note.from, x.note.to]), [["questionable", "out"]]);
});

test("a changed injury list ends the wait, an unchanged or broken one doesn't", async () => {
  const soon = new Date(Date.now() + 20 * 36e5).toISOString(), far = new Date(Date.now() + 30 * 36e5).toISOString();
  const sched = { nba: { games: [{ startUtc: soon, statusName: "STATUS_SCHEDULED" }] }, nfl: { games: [{ startUtc: far, statusName: "STATUS_SCHEDULED" }] } };
  assert.deepEqual(watched(sched, Date.now()), ["nba"]);
  const list = (status, comment = "") => JSON.stringify({ injuries: [{ injuries: [{ status, date: "2026-12-26T16:00Z", shortComment: comment, athlete: { id: "7", displayName: "Al Able" } }] }] });
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "list-")), was = globalThis.fetch, last = {};
  const wait = async body => { delete last.early; globalThis.fetch = async url => String(url).endsWith(".pdf") ? { ok: false, status: 403 } : { ok: true, text: async () => body }; const t = Date.now(); await pause(1300, sched, last, out); return Date.now() - t; };
  // What a read does: it keeps the list it got.
  const seen = body => { last["list nba"] = listed(globalThis.NewsEspn.players("nba", JSON.parse(body))); };
  try {
    assert.ok(await wait(list("Out")) > 1000, "the first look has nothing to compare with");
    assert.ok(await wait(list("Out")) > 1000);
    assert.ok(await wait(list("Questionable")) < 1000);
    assert.ok(await wait(list("Questionable")) < 1000, "still open while the read got an older copy");
    seen(list("Questionable"));
    assert.ok(await wait(list("Questionable")) > 1000);
    assert.ok(await wait(list("Questionable", "Able (knee) is doubtful for Sunday's game.")) < 1000, "a new note counts");
    seen(list("Questionable", "Able (knee) is doubtful for Sunday's game."));
    assert.ok(await wait('{"message":"no"}') > 1000);
    assert.ok(await wait(list("Active")) < 1000);
    seen(list("Active"));
    // Two changed answers in a row: the second one waits.
    globalThis.fetch = async url => String(url).endsWith(".pdf") ? { ok: false, status: 403 } : { ok: true, text: async () => list("Out") };
    const t = Date.now();
    await pause(1300, sched, last, out);
    assert.ok(Date.now() - t > 1000);
    seen(list("Out"));
    // A new official report ends the wait once.
    const report = async () => { delete last.early; globalThis.fetch = async url => String(url).endsWith(".pdf") ? { ok: true, arrayBuffer: async () => new ArrayBuffer(8) } : { ok: true, text: async () => list("Out") }; const t = Date.now(); await pause(1300, sched, last, out); return Date.now() - t; };
    assert.ok(await report() < 1000);
    assert.ok(await report() > 1000);
    assert.equal(listed({ 7: { level: "active", status: "Active" } }), "[]");
  } finally { globalThis.fetch = was; fs.rmSync(out, { recursive: true, force: true }); }
});

test("the NBA's report is looked for from seconds after the quarter hour, not once a minute", async () => {
  const slot = Date.parse("2026-12-26T16:15:00Z"), at = (s, last = {}) => untilReport(slot + s * 1000, last);
  assert.deepEqual([at(-60), at(0), at(3), at(29)], [63000, 3000, 3000, 3000]);
  assert.equal(at(31), 15 * MIN - 28000, "then it is left to the look of each minute");
  assert.equal(at(5, { report: slot }), 15 * MIN - 2000, "found already");
  // A wait that begins just before the quarter hour asks until the report is there, and no other page twice.
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "report-")), was = globalThis.fetch, now = Date.now, began = now(), asked = [], last = {};
  const sched = { nba: { games: [{ startUtc: "2026-12-27T01:00Z", statusName: "STATUS_SCHEDULED" }] } };
  try {
    Date.now = () => slot + 2500 + now() - began;
    globalThis.fetch = async url => {
      asked.push(String(url).split("/").at(-1).split("?")[0]);
      if (!String(url).endsWith(".pdf")) return { ok: true, text: async () => '{"injuries":[]}' };
      return Date.now() < slot + 5000 ? { ok: false, status: 403 } : { ok: true, arrayBuffer: async () => new ArrayBuffer(8) };
    };
    last.early = Date.now();   // a list that changed seconds ago doesn't hold the report up
    await pause(40000, sched, last, out);
    assert.ok(Date.now() - slot < 10000);
    assert.deepEqual(asked, ["injuries", ...Array(asked.length - 1).fill("Injury-Report_2026-12-26_11_15AM.pdf")]);
    assert.ok(asked.length <= 4);
    assert.equal(last.report, slot);
  } finally { Date.now = now; globalThis.fetch = was; fs.rmSync(out, { recursive: true, force: true }); }
});

test("a player pushed off the page is dropped once he left his team", async () => {
  const p = (team, more = {}) => ({ name: "P", team, level: "reserve", status: "Injured Reserve", ...more }), iso = h => new Date(NOW - h * 36e5).toISOString();
  const roster = ids => ({ athletes: [{ items: Array.from({ length: 50 }, (_, i) => ({ id: String(900 + i) })) }, { items: ids.map(id => ({ id })) }] });
  const players = { 1: p("IND"), 2: p("IND"), 3: p("MIN"), 4: p("WSH"), 5: p("NE", { gone: iso(0) }), 6: p("NE", { rostered: iso(2) }), 7: p("NE") }, asked = [];
  const rosterOf = async team => { asked.push(team); if (team === "MIN") throw Error("HTTP 500"); return team === "WSH" ? { athletes: [{ items: [{ id: "9" }] }] } : roster(["1"]); };
  const now = await stillThere(players, { 7: p("NE") }, rosterOf, NOW);
  // Only 2 left. MIN's roster failed and WSH's is too short, so 3 and 4 stay and are asked again. 5 to 7 need no look.
  assert.deepEqual(Object.keys(now), ["1", "3", "4", "5", "6", "7"]);
  assert.deepEqual(asked, ["IND", "MIN", "WSH"]);
  assert.equal(now[1].rostered, new Date(NOW).toISOString());
  assert.equal(now[3].rostered, undefined);
  asked.length = 0;
  await stillThere(now, { 7: p("NE") }, rosterOf, NOW + 36e5);
  assert.deepEqual(asked, ["MIN", "WSH"]);
});
