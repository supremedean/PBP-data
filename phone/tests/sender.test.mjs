// The alert sender on a made-up clock, site and push service. Run: node --test phone/tests/sender.test.mjs
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { Sender, clean, dayOf, isQuiet, topTen } from "../sender/core.js";
import { b64, encrypt, newKeys, unb64, validSub } from "../sender/push.js";

const SITE = "https://example.test/", MIN = 60000, START = Date.parse("2026-12-27T17:00:00Z"); // Sunday noon Eastern
const sub = { endpoint: "https://web.push.apple.com/abc", keys: { p256dh: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", auth: "BTBZMqHH6r4Tts7J_aSIgg" } };
const iso = at => new Date(at).toISOString();

function setup({ at = START, code = "right" } = {}) {
  const db = new DatabaseSync(":memory:"), w = { at, files: {}, out: [], status: 201, asked: [] };
  w.sender = new Sender({
    sql: (q, ...v) => db.prepare(q).all(...v), now: () => w.at, site: SITE, code,
    get: async u => { const path = u.replace(/[?&]t=\d+$/, ""); w.asked.push(path); if (!(path in w.files)) throw Object.assign(Error("404"), { status: 404 }); return w.files[path]; },
    push: async (s, m, o) => { w.out.push({ ...m, ttl: o.ttl }); return typeof w.status === "function" ? w.status() : w.status; },
  });
  w.files[SITE + "data/alerts/nfl.json"] = { alerts: [] }; w.files[SITE + "data/alerts/nba.json"] = { alerts: [] };
  w.files[board] = { events: [] };
  w.join = async settings => { const { token } = await w.sender.handle("POST", "/pair", "", { code: "right", sub, settings: { tz: "America/New_York", ...settings } }); w.token = token; return token; };
  w.look = async (ms = 2 * MIN) => { w.at += ms; return w.sender.tick(); };
  w.titles = () => w.out.map(m => m.title);
  return w;
}
const board = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard", plays = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/77/competitions/77/plays?limit=40&page=1";
const team = (id, abbreviation, homeAway) => ({ homeAway, score: "0", team: { id, abbreviation, shortDisplayName: abbreviation } });
const game = (state, last) => ({ id: "77", date: iso(START), season: { type: 2 }, status: { type: { state } }, competitions: [{ situation: { lastPlay: { id: last, text: last } }, competitors: [team("3", "CHI", "home"), team("9", "GB", "away")] }] });
const play = (id, at, more = {}) => ({ id: String(id), text: "J.Love pass deep to M.Golden for 22 yards, TOUCHDOWN.", shortText: "Matthew Golden 22 Yd pass", scoringPlay: true, wallclock: iso(at), period: { number: 2 }, clock: { displayValue: "5:00" }, awayScore: 7 * id, homeScore: 0, ...more });
const hurt = (id, at, more = {}) => ({ id, at: iso(at), league: "nfl", game: "2026_16_GB_CHI", kickoff: iso(START + 180 * MIN), title: `${id} out`, body: "b", ...more });

test("messages are encrypted as in the example in RFC 8291", async () => {
  const raw = unb64("BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"), curve = { name: "ECDH", namedCurve: "P-256" };
  const privateKey = await crypto.subtle.importKey("jwk", { kty: "EC", crv: "P-256", d: "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw", x: b64(raw.slice(1, 33)), y: b64(raw.slice(33)) }, curve, true, ["deriveBits"]);
  const got = await encrypt(sub, "When I grow up, I want to be a watermelon", { privateKey, publicKey: await crypto.subtle.importKey("raw", raw, curve, true, []) }, unb64("DGv6ra1nlYgDCS1FRnbzlw"));
  assert.equal(b64(got), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN");
  assert.equal(unb64((await newKeys()).public).length, 65);
});

test("only real push services are accepted", () => {
  assert.ok(validSub(sub)); assert.ok(validSub({ ...sub, endpoint: "https://fcm.googleapis.com/fcm/send/x" }));
  for (const endpoint of ["http://web.push.apple.com/x", "https://evil.test/x", "https://push.apple.com.evil.test/x", "https://web.push.apple.com:8443/x", "nonsense"]) assert.ok(!validSub({ ...sub, endpoint }), endpoint);
  assert.ok(!validSub({ endpoint: sub.endpoint })); assert.ok(!validSub(null));
});

test("a phone needs the setup code, and wrong codes run out", async () => {
  const w = setup(), go = code => w.sender.handle("POST", "/pair", "", { code, sub });
  for (let i = 0; i < 10; i++) await assert.rejects(go("wrong"), { status: 403 });
  await assert.rejects(go("right"), { status: 429 }); w.at += 61 * MIN; const { token } = await go("right");
  await assert.rejects(w.sender.handle("GET", "/me", "made-up", {}), { status: 401 }); await assert.rejects(w.sender.handle("GET", "/me", "", {}), { status: 401 });
  const me = await w.sender.handle("GET", "/me", token, {}); assert.ok(me.connected); assert.ok(!JSON.stringify(me).includes("apple"), "the push address is never handed back");
  await go("right"); assert.equal(w.sender.phones().length, 1, "signing up again replaces the old entry");
  await assert.rejects(setup({ code: "" }).sender.handle("POST", "/pair", "", { code: "", sub }), { status: 503 });
});

test("wrong codes sent all at once run out too", async () => {
  const w = setup(), guesses = Array.from({ length: 30 }, () => w.sender.handle("POST", "/pair", "", { code: "wrong", sub }).catch(e => e.status));
  const got = await Promise.all(guesses);
  assert.equal(got.filter(s => s === 403).length, 10, "only ten guesses are checked"); assert.equal(got.filter(s => s === 429).length, 20);
  await assert.rejects(w.sender.handle("POST", "/pair", "", { code: "right", sub }), { status: 429 });
});

test("a test alert arrives, and its opening is counted once", async () => {
  const w = setup(); await w.join(); await w.sender.handle("POST", "/test", w.token, {});
  assert.deepEqual(w.titles(), ["Test alert"]); await w.sender.handle("POST", "/opened", "", { id: w.out[0].id }); await w.sender.handle("POST", "/opened", "", { id: "guess" });
  const me = await w.sender.handle("GET", "/me", w.token, {}); assert.equal(me.counts.test.sent, 1); assert.equal(me.counts.test.opened, 1); assert.equal(me.today, 0, "tests don't use up the day's limit");
});

test("injuries go out once, only while the game is ahead, only from after signing up", async () => {
  const w = setup(); await w.join(); const f = w.files[SITE + "data/alerts/nfl.json"].alerts;
  f.push(hurt("old", START - MIN), hurt("new", START + MIN), hurt("begun", START + MIN, { kickoff: iso(START + 90000) }));
  await w.look(); await w.look(); assert.deepEqual(w.titles(), ["new out"]); assert.match(w.out[0].url, /^#sim\/2026_16_GB_CHI$/);
  // A restart forgets nothing that matters.
  w.sender.siteAt = 0; w.sender.games.clear(); await w.look(); assert.equal(w.out.length, 1);
  await w.sender.handle("PUT", "/me", w.token, { settings: { injury: false } }); f.push(hurt("off", w.at)); await w.look(); assert.equal(w.out.length, 1);
  await w.sender.handle("PUT", "/me", w.token, { settings: { injury: true } }); await w.look(); assert.equal(w.out.length, 1, "turning it back on doesn't bring what was missed"); f.push(hurt("later", w.at)); await w.look(); assert.equal(w.out.length, 2);
});

test("quiet hours hold injuries back and let big plays go", async () => {
  assert.ok(isQuiet(clean({ from: "23:30", to: "08:00" }), Date.parse("2026-12-28T04:45:00Z"))); assert.ok(!isQuiet(clean({ from: "23:30", to: "08:00" }), Date.parse("2026-12-27T17:00:00Z")));
  assert.ok(isQuiet(clean({ from: "13:00", to: "14:00" }), Date.parse("2026-12-27T18:30:00Z"))); assert.ok(!isQuiet(clean({ from: "13:00", to: "14:00" }), Date.parse("2026-12-27T19:00:00Z")));
  const w = setup(); await w.join({ from: "12:00", to: "13:00" }); w.files[SITE + "data/alerts/nfl.json"].alerts.push(hurt("star", START + MIN)); w.files[board].events = [game("in", "1")]; w.files[plays] = { pageCount: 1, items: [play(1, START + MIN)] };
  await w.look(); assert.equal(w.out.length, 0); w.at = START + 60 * MIN; await w.look(); assert.deepEqual(w.titles(), ["star out"]);
});

test("big plays use the site's rules, never repeat, and leave room for the rest", async () => {
  const w = setup(); await w.join({ limit: 10 }); w.files[board].events = [game("in", "1")]; const items = [play(1, START - MIN), play(2, START + MIN)]; w.files[plays] = { pageCount: 1, items };
  assert.equal(await w.look(), 30000, "looks every 30 seconds while a game is on"); assert.deepEqual(w.titles(), ["22-YD TOUCHDOWN · GB 14, CHI 0"]);
  assert.equal(w.out[0].body, "Matthew Golden 22 Yd pass (NFL, Q2 5:00)"); assert.equal(w.out[0].url, "#play/nfl/77/2");
  w.sender.games.clear(); await w.look(30000); assert.equal(w.out.length, 1);
  for (let i = 3; i < 12; i++) items.push(play(i, w.at + 1000)); w.files[board].events = [game("in", "9")]; await w.look(30000); assert.equal(w.out.length, 5, "5 of 10 places are kept");
  w.files[SITE + "data/alerts/nfl.json"].alerts.push(...Array.from({ length: 7 }, (_, i) => hurt("p" + i, w.at))); await w.look(); assert.equal(w.out.length, 10); await w.look(); assert.equal(w.out.length, 10);
  const me = await w.sender.handle("GET", "/me", w.token, {}); assert.equal(me.today, 10); assert.equal(me.counts.big.limit, 5); assert.equal(me.counts.injury.limit, 2);
  w.at += 24 * 60 * MIN; assert.equal((await w.sender.handle("GET", "/me", w.token, {})).today, 0);
});

test("a phone that is gone is dropped, and a busy push service is tried again", async () => {
  const w = setup(); await w.join(); const f = w.files[SITE + "data/alerts/nfl.json"].alerts; f.push(hurt("a", START + MIN));
  w.status = 503; await w.look(); w.status = 201; await w.look(); assert.deepEqual(w.titles(), ["a out", "a out"]); assert.equal((await w.sender.handle("GET", "/me", w.token, {})).counts.injury.sent, 1);
  w.status = () => { throw Error("no answer"); }; f.push(hurt("b", w.at)); await w.look(); w.status = 201; await w.look(); assert.equal(w.out.length, 3, "without an answer it may have arrived, so it isn't sent again");
  w.status = 410; f.push(hurt("c", w.at)); await w.look(); assert.equal(await w.look(), null, "nobody left to look for");
  w.status = 201; const me = await w.sender.handle("PUT", "/me", w.token, { sub }); assert.ok(me.connected);
});

test("the top 10 waits for the morning's list, or two hours before the first game", async () => {
  const rows = (n, kickoff) => Array.from({ length: n }, (_, i) => ({ rank: i + 1, name: "Player " + (i + 1), over: i % 2 === 0, line: 18.5, stat: "RUSH", kickoff })), kickoff = "2026-12-27T18:00:00Z", list = (saved, n = 10) => ({ day: "2026-12-27", saved, rows: rows(n, kickoff) }), at = t => Date.parse(`2026-12-27T${t}:00Z`);
  assert.equal(topTen("nfl", list("2026-12-26T22:00:00Z"), at("14:00")), null, "last night's list"); assert.ok(topTen("nfl", list("2026-12-26T22:00:00Z"), at("16:00")));
  const t = topTen("nfl", list("2026-12-27T13:05:00Z"), at("13:06")); assert.match(t.body, /aren't proven.*1\. Player 1 over 18\.5 carries\. 2\. Player 2 under/); assert.equal(t.url, "#sim/plays");
  assert.equal(topTen("nfl", list("2026-12-27T13:05:00Z", 6), at("13:06")), null, "not full yet"); assert.equal(topTen("nfl", list("2026-12-27T13:05:00Z"), at("18:00")), null, "all have started"); assert.equal(topTen("nfl", null, at("14:00")), null);
  const w = setup({ at: at("13:30") }); await w.join(); w.files[SITE + "data/picks/nfl/days/2026-12-27.json"] = list("2026-12-27T13:05:00Z"); await w.look(); await w.look(); assert.deepEqual(w.titles(), ["NFL top 10 props are ready"]);
  assert.equal((await w.sender.handle("GET", "/me", w.token, {})).trouble, null, "a day without NBA games is no trouble"); assert.equal(dayOf(Date.parse("2026-12-28T03:00:00Z"), "America/New_York"), "2026-12-27");
});

test("settings only take sound values", () => {
  const s = clean({ injury: "yes", limit: 9999, from: "25:00", tz: "Mars/Base", leagues: ["nfl", "xfl", "<b>"], sims: "nfl" });
  assert.equal(s.injury, false); assert.equal(s.limit, 20); assert.equal(s.from, "23:30"); assert.equal(s.tz, "America/New_York"); assert.deepEqual(s.leagues, ["nfl"]); assert.deepEqual(s.sims, []);
});

test("one look never reads more than the free plan allows", async () => {
  const w = setup(); await w.join(); w.files[board].events = Array.from({ length: 60 }, (_, i) => ({ ...game("in", "1"), id: String(100 + i) })); await w.look();
  assert.ok(w.asked.length <= 40, String(w.asked.length)); const first = new Set(w.asked); w.asked = []; await w.look(30000); assert.ok(w.asked.filter(u => /plays/.test(u) && !first.has(u)).length > 10, "the rest come next time");
});

// ---- a visitor's own alerts

const CHI = { id: "3", abbr: "CHI", name: "Bears" }, LOVE = { id: "44", name: "Jordan Love" }, GB = { id: "9", abbr: "GB", name: "Packers" }, box = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event=77";
const live = (more = {}, scores = [0, 0], last = "1") => { const g = game("in", last); g.status = { period: 2, displayClock: "5:00", type: { state: "in", name: "STATUS_IN_PROGRESS", shortDetail: "5:00 - 2nd" }, ...more }; g.competitions[0].competitors[0].score = String(scores[0]); g.competitions[0].competitors[1].score = String(scores[1]); return g; };
const passing = yards => ({ boxscore: { players: [{ statistics: [{ name: "passing", keys: ["completions/passingAttempts", "passingYards", "passingTouchdowns", "interceptions"], athletes: [{ athlete: { id: "44" }, stats: ["20/30", String(yards), "2", "0"] }] }] }] } });
const quiet = { big: false, injury: false, top10: false }, add = (w, ...watches) => w.sender.handle("POST", "/watch", w.token, { watches });

test("a team's alerts: start, close, halftime and final, each once", async () => {
  const w = setup(); await w.join(quiet); await add(w, { lg: "nfl", team: CHI, what: ["start", "close", "half", "final"] });
  w.files[board].events = [live({ period: 1, displayClock: "14:00" })]; await w.look(30000); await w.look(30000);
  assert.deepEqual(w.titles(), ["GB at CHI has started"]); assert.equal(w.out[0].url, "#nfl-game-77");
  w.files[board].events = [live({ type: { state: "in", name: "STATUS_HALFTIME", shortDetail: "Halftime" } }, [10, 7])]; await w.look(); await w.look(); assert.equal(w.titles().at(-1), "Halftime: GB 7, CHI 10");
  w.files[board].events = [live({ period: 4, displayClock: "4:10" }, [17, 14])]; await w.look(); w.sender.games.clear(); w.sender.boards.clear(); await w.look(); assert.equal(w.titles().at(-1), "Close late: GB 14, CHI 17"); assert.equal(w.out.length, 3);
  w.files[board].events = [live({ type: { state: "post", completed: true, shortDetail: "Final" } }, [17, 14])]; await w.look(); await w.look(); assert.equal(w.titles().at(-1), "Final: GB 14, CHI 17"); assert.equal(w.out.length, 4);
  assert.ok(!w.asked.includes(box), "no box score is read for a team");
});

test("a bet is followed to its end, during quiet hours too, and then goes away", async () => {
  const w = setup(); await w.join({ ...quiet, quiet: true, from: "11:00", to: "23:00" });
  const until = START + 60 * MIN; await add(w, { lg: "nfl", team: GB, player: LOVE, game: "77", what: [], bet: { stat: "PASSY", line: 249.5, over: true }, until }, { lg: "nfl", team: CHI, game: "77", what: [], bet: { m: "spread", line: 3.5 }, until }, { lg: "nfl", team: CHI, what: ["final"] });
  w.files[board].events = [live({ type: { state: "in", name: "STATUS_HALFTIME", shortDetail: "Halftime" } }, [7, 10])]; w.files[box] = passing(140); await w.look();
  assert.deepEqual(w.out.map(m => m.body), ["Jordan Love over 249.5 passing yards: 140. CHI +3.5: down 3"]);
  w.files[board].events = [live({ period: 4, displayClock: "9:00" }, [20, 24])]; w.files[box] = passing(252); w.at = until - MIN; await w.look(0); await w.look();
  assert.equal(w.titles().at(-1), "Won: Jordan Love over 249.5 passing yards"); assert.equal(w.out.length, 2);
  w.files[board].events = [live({ type: { state: "post", completed: true, shortDetail: "Final" } }, [20, 24])]; w.files[box] = passing(249); await w.look(); await w.look(); await w.look();
  assert.equal(w.out.at(-1).title, "Final: GB 24, CHI 20"); assert.equal(w.out.at(-1).body, "Jordan Love over 249.5 passing yards: 249, lost. CHI +3.5: lost", "the final numbers decide, even after a correction"); assert.equal(w.out.length, 3);
  await w.look(60 * MIN); assert.equal((await w.sender.handle("GET", "/me", w.token, {})).watches.length, 1, "the two with an end are gone");
  const me = await w.sender.handle("GET", "/me", w.token, {}); assert.equal(me.today, 0, "own alerts don't use up the other limit"); assert.equal(me.ownToday, 3);
});

test("a player's plays, and a play that several alerts ask for comes once", async () => {
  const w = setup(); await w.join({ ...quiet, big: true }); await add(w, { lg: "nfl", team: CHI, what: ["score"] }, { lg: "nfl", team: GB, player: LOVE, what: ["big"] });
  const by = (id, type) => ({ type, athlete: { $ref: `http://x/athletes/${id}?lang=en` } }), kick = { text: "M.Santos 30 yard field goal is GOOD.", shortText: "", participants: [by(5, "scorer")] };
  w.files[board].events = [live()]; w.files[plays] = { pageCount: 1, items: [play(1, START + MIN, { participants: [by(44, "passer"), by(5, "patScorer"), by(5, "kicker")] }), play(2, START + MIN, kick)] };
  await w.look(); assert.deepEqual(w.titles(), ["22-YD TOUCHDOWN · GB 7, CHI 0", "FIELD GOAL · GB 14, CHI 0"]);
  await w.sender.handle("POST", "/unwatch", w.token, { id: (await w.sender.handle("GET", "/me", w.token, {})).watches[0].id }); w.files[board].events = [live({}, [0, 0], "4")];
  w.files[plays].items.push(play(3, w.at + 1000, kick), play(4, w.at + 1000, { text: "J.Love pass deep to X for 41 yards", shortText: "", scoringPlay: false, participants: [by(44, "passer")] })); await w.look();
  assert.deepEqual(w.titles().slice(2), ["41-YD CATCH · GB 28, CHI 0"]);
});

test("a box score that can't be read doesn't stop the plays, and the final waits for it", async () => {
  const w = setup(); await w.join({ ...quiet, big: true }); await add(w, { lg: "nfl", team: GB, player: LOVE, bet: { stat: "PASSY", line: 249.5, over: true }, what: [] });
  w.files[board].events = [live()]; w.files[plays] = { pageCount: 1, items: [play(1, START + MIN)] };
  await w.look(); assert.deepEqual(w.titles(), ["22-YD TOUCHDOWN · GB 7, CHI 0"]);
  w.files[board].events = [live({ type: { state: "post", completed: true, shortDetail: "Final" } }, [20, 24])]; await w.look(); await w.look(6 * MIN);
  assert.ok(!w.titles().some(t => t.startsWith("Final")));
  w.files[box] = passing(249); await w.look(); assert.equal(w.out.at(-1).body, "Jordan Love over 249.5 passing yards: 249, lost");
});

test("news about a team or player, only what is new", async () => {
  const w = setup(); await w.join(quiet); await add(w, { lg: "nfl", team: GB, what: ["news"] }, { lg: "nfl", team: GB, player: LOVE, what: ["news"] });
  const item = (id, seen, more) => ({ id, seen: iso(seen), kind: "injury", title: id, teams: ["GB"], players: [], ...more }), url = SITE + "data/news/nfl.json";
  w.files[url] = { items: [item("old", START - MIN), item("trade", START + MIN, { kind: "news" }), item("Love out", START + MIN, { players: [{ id: "44" }] }), item("Bears", START + MIN, { teams: ["CHI"] })] };
  await w.look(); await w.look(); assert.deepEqual(w.out.map(m => [m.title, m.body]), [["Packers: news", "Love out"]]);
});

test("own alerts only take what makes sense", async () => {
  const w = setup(); await w.join(quiet);
  for (const bad of [{ lg: "xfl", what: ["big"] }, { lg: "nfl", team: CHI, what: [] }, { lg: "nhl", team: CHI, player: LOVE, what: ["big"] }, { lg: "nfl", team: CHI, bet: { m: "spread", line: "x" }, what: [] }, { lg: "nfl", team: CHI, player: LOVE, bet: { stat: "PTS", line: 2 } }]) await assert.rejects(add(w, bad), { status: 400 });
  const me = await add(w, { lg: "nfl", team: { ...CHI, name: "<b>Bears" }, what: ["final", "nonsense"], until: START + 900 * 24 * 60 * MIN }); assert.deepEqual(me.watches[0].what, ["final"]); assert.ok(!me.watches[0].team.name.includes("<")); assert.ok(me.watches[0].until <= START + 8 * 24 * 60 * MIN);
  await add(w, { lg: "nfl", what: ["final"] }); assert.equal((await add(w, { lg: "nfl", what: ["final"] })).watches.length, 2, "the same alert twice is kept once");
  await assert.rejects(add(w, ...Array.from({ length: 39 }, (_, i) => ({ lg: "nfl", team: { ...CHI, id: String(i + 100) }, what: ["final"] }))), { status: 409 });
});

test("the widget reads big plays with its own key, even with big play alerts off", async () => {
  const w = setup(); await w.join(quiet); const { key } = await w.sender.handle("POST", "/widget", w.token, {}); assert.equal((await w.sender.handle("POST", "/widget", w.token, {})).key, key);
  await assert.rejects(w.sender.handle("GET", "/widget", "guess", {}), { status: 401 }); await assert.rejects(w.sender.handle("GET", "/me", key, {}), { status: 401 }, "the widget's key opens nothing else");
  assert.deepEqual((await w.sender.handle("GET", "/widget", key, {})).plays, []);
  w.files[board].events = [live()]; w.files[plays] = { pageCount: 1, items: [play(1, START - MIN), play(2, START)] }; await w.look(); w.sender.games.clear(); await w.look();
  const got = await w.sender.handle("GET", "/widget", key, {}); assert.equal(got.plays.length, 2); assert.equal(got.plays[0].score, "GB 14, CHI 0"); assert.equal(got.live, 1); assert.equal(w.out.length, 0, "a feed is not an alert");
  w.asked.length = 0; await w.look(7 * 60 * MIN); assert.ok(!w.asked.includes(board), "nobody looks at the widget any more, so nothing is read for it");
  await w.sender.handle("DELETE", "/me", w.token, {}); await assert.rejects(w.sender.handle("GET", "/widget", key, {}), { status: 401 });
});

test("the widget also gets big plays from before the sender first looked, and from finished games", async () => {
  const w = setup(); await w.join(quiet); const { key } = await w.sender.handle("POST", "/widget", w.token, {}), first = plays.replace("page=1", "page=2");
  w.files[board].events = [live()];
  w.files[plays] = { pageCount: 2, items: [play(0, START - 70 * MIN, { text: "Kickoff", shortText: "Kickoff", scoringPlay: false }), play(1, START - 60 * MIN)] }; w.files[first] = { pageCount: 2, items: [play(2, START - MIN)] };
  await w.sender.handle("GET", "/widget", key, {}); await w.look();
  assert.equal((await w.sender.handle("GET", "/widget", key, {})).plays.length, 2); assert.equal(w.out.length, 0, "old plays are never sent");
  w.asked.length = 0; await w.look(); assert.ok(!w.asked.includes(plays), "earlier pages are read once");
  const v = setup(); await v.join(quiet); const k = (await v.sender.handle("POST", "/widget", v.token, {})).key;
  v.files[board].events = [{ ...game("post", "x"), date: iso(START - 200 * MIN) }]; v.files[plays] = { pageCount: 1, items: [play(1, START - 100 * MIN), play(2, START - 90 * MIN)] };
  await v.sender.handle("GET", "/widget", k, {}); await v.look();
  assert.equal((await v.sender.handle("GET", "/widget", k, {})).plays.length, 2);
});
