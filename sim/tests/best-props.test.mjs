// The reasons under "Biggest edges", the player page's best props and the team page's lines. Its games are made up here.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), H = globalThis.GameHold = need("../../hold.js"), P = need("../../sim-page.js");
const now = Date.parse("2026-12-27T12:00:00Z"), kickoff = "2026-12-27T18:00:00Z", as_of = "2026-12-27T10:00:00Z";
// Half of the runs land over 20.5 unless told otherwise.
const stat = (over = 60, line = 20.5) => ({ mean: 20, q: [10, 15, 20, 25, 30], from: 20, n: [100 - over, over], line: { value: line, over: over / 100, push: 0, raw: over / 100, price: [-110, -110], book: "DraftKings" } });
const player = (id, team, stats, more = {}) => ({ id, name: `Player ${id}`, team, pos: "G", p_play: 1, reasons: [], stats, ...more });
const game = players => ({ meta: { game: "nba-1", league: "nba", kickoff, as_of, home: { abbr: "HOU", name: "Rockets" }, away: { abbr: "OKC", name: "Thunder" } }, players });
const costs = players => ({ v: 1, at: "2026-12-27T09:00:00Z", kickoff, books: { draftkings: "DraftKings", fanduel: "FanDuel", betmgm: "BetMGM" }, players });
const pick = (over = true, more = {}) => ({ over, stat: "PTS", as_of, p: { id: "a" }, ...more });

test("a reason is given only for the side it points to", () => {
  const d = game([player("a", "home", {}, { minutes: { projected: 30, recent: 18 }, reasons: ["Announced as a starter today", "About 5 more minutes with Will Riley out"] })]);
  assert.deepEqual(P.behind(d, pick()), { yes: ["About 5 more minutes with Will Riley out"], no: [] });
  assert.deepEqual(P.behind(d, pick(false)), { yes: [], no: ["About 5 more minutes with Will Riley out"] });
});
test("minutes: numbers when there is no sentence, nothing for a small change or when the two disagree", () => {
  const say = (minutes, reasons = []) => P.behind(game([player("a", "home", {}, { minutes, reasons })]), pick()).yes;
  assert.deepEqual(say({ projected: 30, recent: 25 }), ["Projected for 30 minutes, 25 lately"]);
  assert.deepEqual(say({ projected: 26, recent: 25 }), []);
  const b = P.behind(game([player("a", "home", {}, { minutes: { projected: 36, recent: 32 }, reasons: ["About 1 fewer minute because of who is available and rest"] })]), pick());
  assert.deepEqual(b, { yes: [], no: [] });
});
test("snaps name the missing teammate only when he gets more of them", () => {
  const out = "Xavier Worthy is unlikely to play, usually 58% of snaps", say = (recent, projected) => P.behind(game([player("a", "home", {}, { snap_share: { recent, projected }, reasons: ["Listed questionable, did not practice", out] })]), pick());
  assert.deepEqual(say(.38, .48).yes, ["Snaps up to 48% from 38%", out]);
  assert.deepEqual(say(.48, .38).no, ["Snaps down to 38% from 48%"]);
  assert.deepEqual(say(.48, .49), { yes: [], no: [] });
});
test("the matchup counts by the lists' own cutoffs, and only for the same stat", () => {
  const d = game([player("a", "home", {})]), row = (more = {}) => ({ rows: [{ game: "nba-1", id: "a", stat: "PTS", change: -.1, score: 10, against: ["allows 9% fewer points than usual (fewest)"], ...more }] });
  assert.deepEqual(P.behind(d, pick(false), row()).yes, ["OKC allows 9% fewer points than usual (fewest)"]);
  assert.deepEqual(P.behind(d, pick(false), row({ against: [] })).yes, ["This opponent moves his average −10%"]);
  for (const more of [{ change: -.02 }, { score: 48 }, { stat: "REB" }, { id: "b" }, { game: "nba-2" }]) assert.deepEqual(P.behind(d, pick(false), row(more)), { yes: [], no: [] });
});
test("another run, a missing file or nothing to say leaves the line out", () => {
  const d = game([player("a", "home", {}, { minutes: { projected: 30, recent: 18 } })]), saved = as_ => ({ rows: [{ game: "nba-1", kickoff, player: "a", name: "Player a", team: "HOU", stat: "PTS", over: true, line: 20.5, price: -110, win: .6, lose: .4, gap: .1, p_play: 1, as_of: as_ }] });
  assert.match(P.gapsCard([d], saved(as_of), "", null), /class="smBehind"><td colspan="4"><b>Why<\/b> Projected for 30 minutes, 18 lately\./);
  assert.doesNotMatch(P.gapsCard([d], saved("2026-12-27T08:00:00Z"), "", null), /smBehind/);
  assert.doesNotMatch(P.gapsCard([], saved(as_of), "", null), /smBehind/);
  assert.doesNotMatch(P.gapsCard([game([player("a", "home", {})])], saved(as_of), "", null), /smBehind/);
});
test("a player's lines: biggest edge first, then the markets without a model number", () => {
  const d = game([player("a", "home", { PTS: stat(56), REB: stat(35) })]);
  const c = costs({ a: { FIRST_BASKET: [["fanduel", null, 700, null]], PTS: [["draftkings", 20.5, -110, -110], ["fanduel", 20.5, 105, -130], ["betmgm", 21.5, 120, -150]], REB: [["draftkings", 20.5, -110, -110]], STL: [["fanduel", 1.5, 100, -120], ["betmgm", .5, -200, 150], ["draftkings", 1.5, 105, -125]] } });
  const rows = P.playerLines(d, c, "a", null, now);
  assert.deepEqual(rows.map(r => [r.stat, r.side, r.line]), [["REB", "under", 20.5], ["PTS", "over", 20.5], ["STL", undefined, 1.5], ["FIRST_BASKET", undefined, null]]);
  assert.equal(rows[1].price, 105); assert.equal(rows[1].book, "FanDuel"); assert.equal(rows[1].books.length, 3);
  assert.ok(Math.abs(rows[1].edge - (.56 - 100 / 205)) < 1e-9); assert.ok(Math.abs(rows[1].chance - .56) < 1e-9);
  // While the game is held nothing is compared, and the prices stay.
  assert.ok(P.playerLines(d, c, "a", { why: "down" }, now).every(r => !r.side && r.edge == null));
  assert.deepEqual(P.playerLines(d, costs({}), "b", null, now), []);
});
test("a team's lines: its own players, one line each, none when held or started", () => {
  const d = game([player("a", "home", { PTS: stat(70), REB: stat(65) }), player("b", "home", { PTS: stat(80) }), player("c", "away", { PTS: stat(90) }), player("d", "home", { PTS: stat(50) }), player("e", "home", { PTS: stat(90) }, { p_play: .3 })]), c = costs({});
  assert.deepEqual(P.teamLines(d, c, "home", null, now).map(r => [r.p.id, r.stat]), [["b", "PTS"], ["a", "PTS"]]);
  assert.equal(P.teamLines(d, c, "home", null, now, 1).length, 1);
  assert.deepEqual(P.teamLines(d, c, "home", { why: "moved" }, now), []);
  assert.deepEqual(P.teamLines(d, c, "home", null, Date.parse(kickoff)), []);
});
test("the book table marks the best price at the line and leaves other lines alone", () => {
  const c = costs({ a: { PTS: [["draftkings", 20.5, -110, -110], ["fanduel", 20.5, 105, -130], ["betmgm", 21.5, 120, -150]] } }), html = P.booksTable(P.booksFor(c, "a", "PTS"), 20.5, false);
  assert.equal((html.match(/<tr>/g) || []).length, 4);
  assert.deepEqual(html.match(/smBest">[^<]*/g), ['smBest">−110', 'smBest">+105']);
  assert.equal(P.yesOnly("TD", [{ line: .5 }]), true); assert.equal(P.yesOnly("REC", [{ line: .5 }]), false); assert.equal(P.yesOnly("FIRST_TD", [{ line: null }]), true);
});
