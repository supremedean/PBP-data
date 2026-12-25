// Which plays get an alert. Run: node --test sim/tests/alerts.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const A = createRequire(import.meta.url)("../../alerts.js"), at = Date.parse("2026-12-25T20:00:00Z"), iso = min => new Date(at + min * 60000).toISOString();

test("only plays that just happened, since alerts were turned on, get a banner", () => {
  assert.equal(A.fresh(iso(1), true, at, at + 2 * 60000), true, "a play since opening counts even on the first look");
  assert.equal(A.fresh(iso(-1), true, at, at + 60000), false, "a play from before opening is old news");
  assert.equal(A.fresh(iso(1), false, at, at + 30 * 60000), false, "coming back later doesn't replay the half");
  assert.equal(A.fresh("", true, at, at), false); assert.equal(A.fresh("", false, at, at), true, "with no time, only a play that wasn't there last look");
});

test("college games need a ranked team, except bowls", () => {
  const game = (ranks, type = 2) => ({ season: { type }, competitions: [{ competitors: ranks.map(current => ({ curatedRank: { current } })) }] });
  assert.equal(A.wanted("nfl", game([99, 99])), true); assert.equal(A.wanted("cbb", game([99, 25])), true); assert.equal(A.wanted("cbb", game([99, 0])), false);
  assert.equal(A.wanted("cfb", game([99, 99])), false); assert.equal(A.wanted("cfb", game([99, 99], 3)), true); assert.equal(A.wanted("cbb", game([99, 99], 3)), false);
});

test("soccer goals keep their identity when ESPN changes the scorer", () => {
  const game = { home: { id: "363", name: "Chelsea" }, away: { id: "362", name: "Aston Villa" } }, goal = (team, who, more = {}) => ({ scoringPlay: true, team: { id: team }, clock: { displayValue: "9'" }, athletesInvolved: who ? [{ displayName: who }] : [], ...more });
  const a = A.soccerPlays(game, [goal("362", ""), { yellowCard: true, team: { id: "362" } }, goal("363", "Cole Palmer", { penaltyKick: true }), { redCard: true, team: { id: "363" }, athletesInvolved: [{ displayName: "Levi Colwill" }] }, goal("362", "X", { shootout: true })]);
  assert.deepEqual(a.map(p => [p.tag, p.tx, p.as, p.hs]), [["GOAL", "Aston Villa", 1, 0], ["PENALTY GOAL", "Cole Palmer (Chelsea)", 1, 1], ["RED CARD", "Levi Colwill (Chelsea)", 1, 1]]);
  assert.equal(a[0].id, A.soccerPlays(game, [goal("362", "Alysson")])[0].id);
});

test("periods read the way each sport says them", () => {
  assert.deepEqual([A.period("nfl", 4, "3:45"), A.period("nba", 5, "1:00"), A.period("cbb", 2, "0:10"), A.period("nhl", 3, "5:00")], ["Q4 3:45", "OT 1:00", "H2 0:10", "P3 5:00"]);
});
