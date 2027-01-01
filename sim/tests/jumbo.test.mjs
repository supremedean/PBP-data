// The Jumbotron feed's rules for which plays are big. Run: node --test sim/tests/jumbo.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

createRequire(import.meta.url)("../../jumbo.js");
const J = globalThis.Jumbo, game = { away: { abbr: "CLE", color: "#472a08" }, home: { abbr: "BAL", color: "#29126f" } };
const nfl = (o, prev = { as: 6, hs: 20 }) => J.of({ as: prev.as, hs: prev.hs, tm: "CLE", cat: "pass", ...o }, prev, game, "nfl");

test("a routine play is not big", () => {
  assert.equal(nfl({ tx: "D.Sampson left guard to BLT 5 for 4 yards (K.Wallace).", k: "Rush", cat: "rush", at: { s: { line: 9, down: 1, togo: 9 } } }), null);
  assert.equal(nfl({ tx: "Timeout #1 by CLV at 01:54.", k: "Timeout", cat: "timeout" }), null);
});

test("a touchdown takes over the feed for the team that scored", () => {
  const td = nfl({ sc: 1, as: 13, tx: "(No Huddle, Shotgun) S.Sanders pass short left to D.Boston for 5 yards, TOUCHDOWN. A.Szmyt extra point is GOOD.", k: "Passing Touchdown", at: { s: { line: 5, down: 2, togo: 5 } } });
  assert.deepEqual([td.tier, td.head, td.sub, td.team.abbr], [3, "Touchdown", "D.Boston · 5-yard catch from S.Sanders", "CLE"]);
  assert.match(td.cam, /^<svg/);
  const ret = J.of({ sc: 1, as: 20, hs: 20, tm: "BAL", cat: "turnover", tx: "D.Henry up the middle to CLV 45 for 5 yards (J.Verse). FUMBLES (J.Verse), touched at 50, RECOVERED by CLV-D.Ward at CLV 47. D.Ward for 53 yards, TOUCHDOWN. A.Szmyt extra point is GOOD.", k: "Fumble Return Touchdown", at: { s: { line: 50, down: 1, togo: 10 } } }, { as: 13, hs: 20 }, game, "nfl");
  assert.deepEqual([ret.sub, ret.team.abbr], ["D.Ward · 53-yard fumble return", "CLE"]);
});

test("key downs, sacks and turnovers get a headline", () => {
  const s = (down, togo) => ({ s: { line: 40, down, togo } });
  assert.equal(nfl({ tx: "S.Sanders up the middle to BLT 9 for 1 yard (N.Madubuike).", k: "Rush", cat: "rush", at: s(4, 1) }).head, "4th & 1 converted");
  assert.equal(nfl({ tx: "S.Sanders pass incomplete short right to T.Wallace.", k: "Pass Incompletion", at: s(4, 2) }).head, "Stopped on 4th & 2");
  // 14 yards on 3rd & 15 is short of the line to gain, so it is not a conversion.
  assert.equal(nfl({ tx: "S.Sanders pass short right to D.Boston to BLT 10 for 14 yards (M.Starks).", k: "Pass Reception", at: s(3, 15) }), null);
  assert.equal(nfl({ tx: "J.Brissett pass deep middle to J.Lane to CLV 25 for 25 yards.", k: "Pass Reception", at: s(3, 17) }).head, "3rd & 17 converted");
  const sack = nfl({ tx: "(Shotgun) J.Brissett sacked at BLT 33 for -5 yards (M.Graham).", k: "Sack", at: s(3, 1) });
  assert.deepEqual([sack.head, sack.tone, sack.num], ["Sack on 3rd & 1", "bad", "−5"]);
  assert.equal(nfl({ tx: "J.Brissett pass deep middle intended for J.Lane INTERCEPTED by E.McNeil-Warren at CLV 16.", k: "Pass Interception Return", cat: "turnover", at: s(1, 10) }).sub, "by E.McNeil-Warren");
  assert.equal(nfl({ tx: "J.Brissett pass incomplete deep right to J.Lane. PENALTY on CLV-M.Harden, Defensive Pass Interference, 17 yards, enforced at BLT 33 - No Play.", k: "Penalty", cat: "penalty", at: s(3, 8) }).head, "Pass interference");
  assert.equal(nfl({ tx: "PENALTY on BLT-N.Vannett, False Start, 5 yards, enforced at CLV 36 - No Play.", k: "Penalty", cat: "penalty", at: s(2, 7) }), null);
  assert.equal(nfl({ sc: 1, hs: 23, tm: "BAL", tx: "T.Loop 44 yard field goal is GOOD.", k: "Field Goal Good", cat: "fg", at: s(3, 15) }).sub, "44 yards");
});

test("basketball is big only when the lead is at stake, or on a dunk", () => {
  const g = { away: { abbr: "HOU", color: "#ce1141" }, home: { abbr: "GS", color: "#ffc72c" } };
  const shot = (o, prev) => J.of({ sc: 1, tx: "makes 25-foot three point jumper", player: "A Player", ...o }, prev, g, "nba");
  assert.equal(shot({ q: 2, clk: "5:00", as: 40, hs: 44 }, { as: 37, hs: 44 }), null);
  assert.equal(shot({ q: 4, clk: "5:57", as: 93, hs: 94 }, { as: 93, hs: 92 }).head, "Takes the lead");
  const win = shot({ q: 4, clk: "12.4", as: 105, hs: 106 }, { as: 105, hs: 103 });
  assert.deepEqual([win.tier, win.head, win.team.abbr], [3, "Go-ahead three", "GS"]);
  assert.equal(shot({ q: 4, clk: "1:10", as: 100, hs: 100 }, { as: 98, hs: 100 }).head, "Ties the game");
  assert.equal(shot({ q: 1, clk: "8:30", as: 7, hs: 11, tx: "makes reverse dunk" }, { as: 7, hs: 9 }).head, "Dunk");
});

test("every hockey goal is big, and a slab's text can be read on its color", () => {
  const g = { away: { abbr: "BUF", color: "#00468b" }, home: { abbr: "FLA", color: "#c8102e" } };
  const goal = J.of({ sc: 1, as: 3, hs: 3, player: "Matthew Tkachuk" }, { as: 3, hs: 2 }, g, "nhl");
  assert.deepEqual([goal.tier, goal.head, goal.sub, goal.team.abbr], [3, "Goal", "Matthew Tkachuk · Ties it", "FLA"]);
  assert.equal(J.paint("#ffb612").ink, "#0a0500");
  assert.equal(J.paint("#000000").ink, "#fff");
  assert.notEqual(J.paint("#000000").bg, "rgb(0 0 0)");
});
