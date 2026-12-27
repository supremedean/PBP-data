// When the page hides a game's edges because the book pulled or moved its line (hold.js).
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), H = globalThis.GameHold = need("../../hold.js"), P = need("../../sim-page.js");
// The Thunder at Rockets on 2026-12-26 (UTC): simulated at 22:03 with Houston favored by 8.5.
const meta = { game: "nba-1", league: "nba", espn: "1", kickoff: "2026-12-27T20:30:00Z", as_of: "2026-12-26T22:03:31Z", sims: 10000, home: { abbr: "HOU", name: "Rockets" }, away: { abbr: "OKC", name: "Thunder" }, market: { home_by: 8.5, total: 221.5, book: "DraftKings" } };
const now = Date.parse("2026-12-26T23:30:00Z"), dk = { name: "DraftKings" };
const event = (id, spread, total, state = "pre") => ({ id, status: { type: { state } }, competitions: [{ odds: spread == null ? undefined : [{ provider: dk, spread, overUnder: total }] }] });
const board = (...events) => ({ events }), file = (at, game) => ({ v: 1, at, game });
const lines = (spread, total, fanduel) => ({ SPREAD: [["pinnacle", -14.5, -110, -110], ...(fanduel ? [["fanduel", -14.5, -110, -110]] : []), ...(spread == null ? [] : [["draftkings", spread, -110, -110]])], TOTAL: total == null ? [] : [["draftkings", total, -110, -110]] });
const check = more => H.check(meta, { now, ...more });

test("a jump after the news hides the game, a normal drift does not", () => {
  const held = check({ board: board(event("1", -13.5, 216.5)) });
  assert.equal(held.why, "moved");
  assert.equal(H.text(meta, held), "the spread went from HOU −8.5 to HOU −13.5 and the total went from 221.5 to 216.5");
  assert.equal(check({ board: board(event("1", -7.5, 222.5)) }), null);
  assert.equal(check({ board: board(event("1", -8.5, 225.5)) }).why, "moved");
  assert.equal(H.text(meta, { why: "moved", from: { home_by: 1, total: 220 }, to: { home_by: -2, total: 220 } }), "the spread went from HOU −1 to OKC −2");
});
test("a new simulation on the new line shows the edges again", () => {
  const later = { ...meta, as_of: "2026-12-26T23:39:16Z", market: { home_by: 13.5, total: 216.5 } };
  assert.equal(H.check(later, { now, board: board(event("1", -14.5, 217.5)) }), null);
});
test("a game DraftKings took down is hidden, unless a team is playing or the whole feed is empty", () => {
  const down = board(event("1"), event("2", -3, 220));
  assert.deepEqual(check({ board: down }), { why: "down" });
  assert.equal(check({ board: down, busy: true }), null);
  assert.equal(check({ board: board(event("1"), event("2")) }), null);
  assert.equal(check({ board: board(event("1"), event("2", -3, 220, "in")) }), null);
});
test("the price file counts only when it is newer than the run, and never over a live line", () => {
  assert.deepEqual(check({ file: file("2026-12-26T23:20:00Z", lines(null)) }), { why: "down" });
  assert.equal(check({ file: file("2026-12-26T23:20:00Z", lines(null)), busy: true }), null);
  assert.equal(check({ file: file("2026-12-26T23:20:00Z", lines(null, null, true)) }), null);
  assert.equal(check({ file: file("2026-12-26T21:50:00Z", lines(null)) }), null);
  assert.equal(check({ file: file("2026-12-26T23:28:00Z", lines(-13.5, 216.5)) }).why, "moved");
  assert.equal(check({ file: file("2026-12-26T23:20:00Z", lines(null)), board: board(event("1", -8.5, 221.5)) }), null);
  assert.equal(check({ file: file("2026-12-26T23:28:00Z", lines(-13.5, 216.5)), board: board(event("1")) }).why, "moved");
});
test("nothing is hidden without a line to compare, or after the start", () => {
  assert.equal(check({}), null);
  assert.equal(H.check({ ...meta, market: null }, { now, board: board(event("1", -13.5, 216.5)) }), null);
  assert.equal(H.check(meta, { now: Date.parse(meta.kickoff), board: board(event("1", -13.5, 216.5)) }), null);
  assert.equal(check({ board: { events: [{ id: "1", competitions: [{ odds: [null, { provider: { name: "ESPN BET" }, spread: -20 }] }] }] } }), null);
});
test("a team is busy from its start until its game is final", () => {
  const g = (startUtc, statusName, id = "9") => [{ id, startUtc, statusName, home: { abbr: "OKC" }, away: { abbr: "MIN" } }];
  assert.equal(H.playing(g("2026-12-26T22:00:00Z", "STATUS_SCHEDULED"), meta, now), true);
  assert.equal(H.playing(g("2026-12-26T22:00:00Z", "STATUS_FINAL"), meta, now), false);
  assert.equal(H.playing(g("2026-12-27T00:00:00Z", "STATUS_SCHEDULED"), meta, now), false);
  assert.equal(H.playing(g("2026-12-26T22:00:00Z", "STATUS_IN_PROGRESS", "1"), meta, now), false);
});
test("the saved list drops a held game's picks, but not those already locked", () => {
  const pick = (game, kickoff, name) => ({ game, kickoff, player: name, name, team: "HOU", stat: "PTS", line: 20.5, over: true, win: .6, lose: .4, gap: .1, price: -110, p_play: 1 });
  const soon = new Date(Date.now() + 36e5).toISOString(), past = new Date(Date.now() - 36e5).toISOString(), coming = { ...meta, kickoff: soon };
  const saved = { rows: [pick("nba-1", soon, "Held Player"), pick("nba-2", soon, "Other Player")] }, files = [{ meta: coming }], holds = new Map([["nba-1", { why: "down" }]]);
  const html = P.gapsCard(files, saved, "", null, new Map(), holds);
  assert.ok(!html.includes("Held Player") && html.includes("Other Player") && html.includes("OKC at HOU: DraftKings has taken its lines down."));
  assert.ok(P.gapsCard(files, { rows: [pick("nba-1", past, "Held Player")] }, "", null, new Map(), holds).includes("Held Player"));
  assert.ok(P.gapsCard(files, saved, "", null).includes("Held Player"));
});
test("no list of edges takes a row from a held game", () => {
  const soon = new Date(Date.now() + 36e5).toISOString(), stat = { mean: 24, from: 0, n: Array.from({ length: 50 }, (_, i) => i > 9 ? 1 : 0), line: { value: 20.5, over: .7, push: 0, price: [100, -120] } };
  const d = { meta: { ...meta, kickoff: soon }, players: [{ id: "7", name: "A Player", team: "home", p_play: 1, stats: { PTS: stat } }] };
  assert.equal(P.against([d], null).length, 1);
  assert.equal(P.against([d], null, new Map(), Date.now(), true, new Map([["nba-1", { why: "down" }]])).length, 0);
});
