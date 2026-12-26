import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { due, nap, pressing, write } from "../collect.mjs";

const here = path.dirname(fileURLToPath(import.meta.url)), COLLECT = path.join(here, "../collect.mjs");
const file = name => fs.readFileSync(path.join(here, "fixtures", name), "utf8");
const NOW = Date.parse("2026-12-26T16:00Z"), MIN = 6e4;

// A small ESPN: the NFL has the fixtures, every other league has empty lists. `answer` replaces one.
async function site() {
  const answer = {}, server = http.createServer((req, res) => {
    const url = req.url.split("?")[0], nfl = url.startsWith("/football/nfl/"), kind = url.split("/").at(-1);
    let body = answer[url];
    if (body === undefined) body = url === "/club" ? file("club.csv") : kind === "news" ? nfl ? file("news.json") : '{"articles":[]}' : kind === "injuries" ? nfl ? file("injuries.json") : '{"injuries":[]}' : nfl ? file("transactions.json") : '{"transactions":[]}';
    if (typeof body === "number") { res.statusCode = body; return res.end("no"); }
    res.end(body);
  });
  await new Promise(r => server.listen(0, r));
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "news-")), base = `http://127.0.0.1:${server.address().port}/`;
  const run = (now, args = ["--out", out], env = {}) => new Promise(done => execFile(process.execPath, [COLLECT, ...args], { env: { ...process.env, GITHUB_ACTIONS: "", ESPN_API: base, CLUB_URL: base + "club", PBP_DATA: path.join(here, "fixtures/data"), NOW: String(now), ...env } }, (err, stdout, stderr) => done({ code: err?.code || 0, stdout, stderr })));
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

test("publishing is refused outside Actions", async () => {
  const s = await site();
  try {
    const r = await s.run(NOW, ["--publish"]);
    assert.notEqual(r.code, 0);
    assert.match(r.stderr, /only in GitHub Actions/);
  } finally { s.close(); }
});

test("when to commit, how long to sleep, and the size of a file", () => {
  const games = [{ statusName: "STATUS_SCHEDULED", startUtc: new Date(NOW + 80 * MIN).toISOString(), away: { abbr: "CHI" }, home: { abbr: "GB" } }];
  const sched = at => ({ nfl: { games: at }, nba: { games: [] } });
  assert.equal(nap(sched(games), NOW), 5 * MIN);
  assert.equal(nap(sched(games), NOW - 120 * MIN), 10 * MIN);
  assert.equal(nap(sched(games), NOW - 600 * MIN), 0);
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
