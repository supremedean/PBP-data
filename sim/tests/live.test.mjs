// The live card's reading of ESPN's plays. Run: node --test sim/tests/live.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), Live = need("../../live-page.js"), K = need("../../sim-page.js").KINDS;
const home = { id: "3", abbr: "CHI", name: "Chicago Bears", color: "#0b1c3a" }, away = { id: "9", abbr: "GB", name: "Green Bay Packers", color: "#204e32" }, teams = [home, away];
let n = 0;
// [type, start team, start line, down, to go, end team, end line, down, to go]; lines count from Chicago's goal line.
const play = ([k, st, sl, sd, sg, et, el, ed, eg], more = {}) => ({ id: String(++n), k, tx: k, tm: st === "3" ? "CHI" : "GB", dr: 1, hs: 0, as: 0, sc: 0, at: { s: { team: st, line: sl, down: sd, togo: sg }, e: { team: et, line: el, down: ed, togo: eg } }, ...more });
const game = plays => ({ home, away, plays, drives: [{ n: 1, desc: "3 plays, 9 yards, 1:30" }] });
const stats = (m, i = m.items.length - 1) => Object.fromEntries(m.head(i).stats);

test("gains and spots count toward the end zone each team is going for", () => {
  const m = Live.football(game([play(["Rush", "9", 78, 1, 10, "9", 71, 2, 3]), play(["Pass Reception", "9", 71, 2, 3, "9", 58, 1, 10])]), teams);
  assert.deepEqual(m.plays.slice(0, 2).map(p => [p.side, p.y, p.gain, p.kind]), [[1, 78, 7, K.RUN], [1, 71, 13, K.PASS]]);
  assert.deepEqual(stats(m), { Down: "1st & 10", "Ball on": "GB 42", "This drive": "3 plays, 9 yards, 1:30" });
  const h = Live.football(game([play(["Sack", "3", 97, 3, 3, "3", 91, 4, 9])]), teams);
  assert.deepEqual([h.plays[0].y, h.plays[0].gain], [3, -6]); assert.equal(stats(h).Down, "4th & Goal"); assert.equal(stats(h)["Ball on"], "GB 9");
});

test("a punt hands the ball over and starts a new drive", () => {
  const m = Live.football(game([play(["Punt", "3", 47, 4, 12, "9", 91, 1, 10])]), teams);
  assert.equal(m.plays[0].kind, K.PUNT); assert.deepEqual(stats(m), { Down: "1st & 10", "Ball on": "GB 9", "This drive": "Just started" }); assert.match(m.head(0).title, /Green Bay Packers/);
  assert.match(m.draw(0, 400, 0), /GB 9, 1st and 10/);
});

test("interceptions, lost fumbles and scores", () => {
  const td = play(["Passing Touchdown", "3", 99, 1, 1, "3", 100, -1, 0], { sc: 1, hs: 7 }), pick = play(["Pass Interception Return", "9", 33, 2, 15, "3", 21, 1, 10]), lost = play(["Fumble Recovery (Opponent)", "9", 40, 1, 10, "3", 45, 1, 10]);
  const back = play(["Interception Return Touchdown", "9", 33, 2, 15, "3", 100, -1, 0], { sc: 1, hs: 7 }), kick = play(["Field Goal Good", "9", 20, 4, 5, "9", 0, -1, 0], { sc: 1, as: 3 }), short = play(["Field Goal Missed", "9", 20, 4, 5, "3", 27, 1, 10]);
  const read = p => Live.football(game([p]), teams).plays[0];
  assert.deepEqual([read(td).scored, read(td).points], [K.TOUCHDOWN, 7]); assert.equal(read(pick).result, K.INTERCEPTED); assert.equal(read(lost).result, K.FUMBLE_LOST);
  assert.deepEqual([read(back).scored, read(back).to], [K.DEFENSIVE_TOUCHDOWN, 0]); assert.deepEqual([read(kick).scored, read(kick).result, read(kick).points], [K.THREE, K.GOOD, 3]); assert.notEqual(read(short).result, K.GOOD);
  assert.equal(stats(Live.football(game([td]), teams)).Next, "Kickoff");
  for (const p of [td, pick, lost, back, kick, short]) for (const move of [0, 900]) assert.doesNotMatch(Live.football(game([p]), teams).draw(0, 390, move), /NaN|undefined/);
});

test("a timeout is not the last play", () => {
  const m = Live.football(game([play(["Rush", "9", 57, 2, 9, "9", 50, 3, 2]), play(["Timeout", "9", 50, 3, 2, "9", 50, 3, 2]), play(["End Period", "9", 50, 3, 2, "9", 50, 3, 2])]), teams);
  assert.equal(m.items.length, 1); assert.equal(stats(m)["Ball on"], "Midfield"); assert.equal(stats(m).Down, "3rd & 2");
});

test("shots sit where ESPN puts them", () => {
  const shot = more => ({ id: String(++n), k: "Jump Shot", tx: "x", tm: "CHI", q: 1, hs: 0, as: 0, sc: 0, shot: true, worth: 3, at: { x: 25, y: 24 }, ...more }), none = { x: -214748340, y: -214748365 };
  const m = Live.basketball({ plays: [shot(), shot({ sc: 1, scoreValue: 3, hs: 3 }), shot({ k: "Free Throw - 1 of 1", worth: 1, tm: "GB", at: none }), shot({ k: "Defensive Rebound", shot: false }), shot({ k: "Substitution", shot: false, at: none })] }, teams, false);
  assert.equal(m.items.length, 4); assert.deepEqual(stats(m), { GB: "0 of 0", CHI: "1 of 2" });
  assert.deepEqual(Live.hoopPlay(shot(), 0, teams).spot, [29.25, 25]); assert.deepEqual([m.moves(2), m.moves(3)], [true, false]);
  for (let i = 0; i < 4; i++) for (const college of [false, true]) assert.doesNotMatch(Live.basketball({ plays: [shot(), shot()] }, teams, college).draw(i % 2, 390, 900), /NaN|undefined/);
});

test("live player lines pair the over with the under and sit next to what he has", () => {
  need("../../props-model.js");
  const item = (id, type, line, price, open = line) => ({ type: { name: type }, athlete: { $ref: `http://x/athletes/${id}?a` }, current: { target: { value: line } }, open: { target: { value: open } }, odds: price && { american: { value: price } } });
  const lines = PropModel.parseProps("nba", [item(1, "Total Points", 27.5, "-120", 25.5), item(1, "Total Points", 27.5, "-110"), item(2, "Total Points", 30.5, "+100"), item(2, "Total Points", 30.5, "-130"), item(1, "Total Points, Rebounds, and Assists", 42.5, "-110"), item(9, "Total Points", 12.5, "-110")]);
  const names = { 1: { name: "Ann O'Neil", team: "BOS" }, 2: { name: "Bo", team: "MIA" } }, box = { BOS: { "Ann O'Neil": { PTS: 12, REB: 3, AST: 4 } } }, { rows, html } = Live.LiveProps;
  assert.deepEqual(rows(lines, "PTS", names, box).map(r => [r.name, r.line, r.over, r.under, r.has]), [["Bo", 30.5, 100, -130, null], ["Ann O'Neil", 27.5, -120, -110, 12]]);
  assert.equal(rows(lines, "PRA", names, box)[0].has, 19);
  const out = html({ lines, names, at: 0 }, "nba", box, () => "2:55 PM EST"); assert.match(out, /opened 25\.5/); assert.match(out, /Ann O&#39;Neil/); assert.doesNotMatch(out, /undefined|NaN|no NFL prices/);
  assert.equal(html({ lines: {}, names, at: 0 }, "nba", box, () => ""), "");
});
