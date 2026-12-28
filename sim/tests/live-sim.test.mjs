// Reading a live game from ESPN's summary and playing the rest of it. Run: python -m sim.export.sample && node --test sim/tests/live-sim.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), Live = need("../../live-sim.js"), ROOT = new URL("../cache/sample/", import.meta.url), load = f => JSON.parse(readFileSync(new URL(f, ROOT)));
const row = load("index.json").games[0], file = load(row.file), engine = load(file.setup.engine);
const HOME = "3", AWAY = "22", club = (id, abbreviation, location) => ({ id, team: { id, abbreviation, location, displayName: location + " Club" } });
let n = 0;
// [drive's team, type, text, quarter, clock, home score, away score, end: [team, yards to the end zone, down, to go], more]
const play = ([, type, text, q, clock, h, a, end, more = {}]) => ({ id: String(++n), type: { text: type }, text, period: { number: q }, clock: { displayValue: clock }, homeScore: h, awayScore: a, scoringPlay: false, start: { down: 1, team: { id: HOME } }, end: end ? { team: { id: end[0] }, yardsToEndzone: end[1], down: end[2], distance: end[3] } : { down: 0 }, ...more });
const summary = (plays, players = [], status = {}) => ({ header: { competitions: [{ competitors: [{ homeAway: "home", ...club(HOME, "CHI", "Chicago") }, { homeAway: "away", ...club(AWAY, "ARI", "Arizona") }], status: { type: { state: "in" }, ...status } }] }, boxscore: { players }, drives: { previous: plays.map((p, i) => ({ id: String(i), team: { id: p[0] }, plays: [play(p)] })) } });
const kickoff = [AWAY, "Kickoff", "C.Santos kicks 65 yards.", 1, "15:00", 0, 0, [AWAY, 70, 1, 10]], state = (...plays) => Live.read(summary([kickoff, ...plays]));

test("score, clock, ball and who gets the second half kickoff", () => {
  const s = state([AWAY, "Rush", "J.Conner left end to ARZ 41 for 11 yards.", 3, "8:12", 10, 14, [AWAY, 59, 1, 10], { start: { down: 1, team: { id: AWAY } } }]).state;
  assert.deepEqual([s.score, s.quarter, s.clock, s.off, s.yl, s.down, s.togo, s.kick, s.secondHalf], [[10, 14], 3, 900 + 492, 1, 59, 1, 10, 0, 0]);
  assert.equal(s.running, true);
  const goal = state([HOME, "Pass Incompletion", "C.Williams pass incomplete.", 4, "0:40", 10, 14, [HOME, 6, 3, 10]]).state;
  assert.deepEqual([goal.togo, goal.running], [6, false]);
});

test("after a score the other team receives, and a try still to come is played", () => {
  const made = state([HOME, "Passing Touchdown", "C.Williams pass for 9 yards, TOUCHDOWN. C.Santos extra point is GOOD.", 2, "3:00", 7, 0, null, { scoringPlay: true }]).state, fresh = state([HOME, "Passing Touchdown", "C.Williams pass for 9 yards, TOUCHDOWN.", 2, "3:00", 6, 0, null, { scoringPlay: true }]).state;
  assert.deepEqual([made.kick, made.off, made.touchdown], [1, 1, undefined]); assert.equal(fresh.touchdown, 0);
  const safety = state([HOME, "Safety", "C.Williams sacked in End Zone, SAFETY.", 2, "3:00", 0, 2, null, { scoringPlay: true }]).state;
  assert.deepEqual([safety.kick, safety.off], [2, 1]);
});

test("halftime starts with the second half kickoff, and a finished game can't be run", () => {
  const half = state([HOME, "Rush", "D.Swift up the middle.", 2, "0:09", 7, 3, [HOME, 50, 2, 9]], [HOME, "End of Half", "END QUARTER 2", 2, "0:00", 7, 3, null]).state;
  assert.deepEqual([half.quarter, half.clock, half.kick, half.off, half.timeouts], [3, 1800, 1, 0, [3, 3]]);
  assert.match(state([HOME, "Rush", "Kneels.", 4, "0:20", 7, 3, [HOME, 50, 2, 9]], [HOME, "End of Game", "END GAME", 4, "0:00", 7, 3, null]).why, /over/);
});

test("a new period named before its first play, and a touchdown as time runs out", async () => {
  const plays = [kickoff, [HOME, "Rush", "D.Swift up the middle.", 2, "0:04", 7, 3, [HOME, 50, 2, 9]]], third = Live.read(summary(plays, [], { period: 3, displayClock: "15:00" })).state;
  assert.deepEqual([third.quarter, third.clock, third.kick, third.off], [3, 1800, 1, 0]);
  const late = q => Live.read(summary([kickoff, [HOME, "Rush", "D.Swift up the middle.", q, "0:04", 7, 13, [HOME, 5, 2, 5]], [HOME, "Passing Touchdown", "C.Williams pass for 5 yards, TOUCHDOWN.", q, "0:00", 13, 13, null, { scoringPlay: true }]]));
  assert.match(Live.read(summary([kickoff, [HOME, "Rush", "Kneels.", 4, "0:04", 7, 7, [HOME, 50, 2, 9]]], [], { period: 5, displayClock: "10:00" })).why, /Overtime/);
  const end = await Live.play(engine, file.setup, late(4), {}, 300, undefined, seeds.slice(0, 300)); assert.ok(end.win[0] > .9, String(end.win));
  const half = await Live.play(engine, file.setup, late(2), {}, 300, undefined, seeds.slice(0, 300)); assert.ok(half.win[0] < .8 && half.score[0].mean > 18);
});

test("timeouts are counted from the plays when ESPN leaves them out, lost challenges included", () => {
  const plays = [[HOME, "Rush", "D.Swift up the middle. Arizona challenged the ruling (short of the line), and the play was Upheld. (Timeout #1.)", 3, "9:00", 0, 0, [HOME, 50, 2, 9]], [HOME, "Timeout", "Timeout #2 by ARZ at 08:30.", 3, "8:30", 0, 0, [HOME, 50, 2, 9]], [HOME, "Timeout", "Timeout #1 by CHI at 08:30.", 3, "8:30", 0, 0, [HOME, 50, 2, 9]]];
  assert.deepEqual(state(...plays).state.timeouts, [2, 1]);
  assert.deepEqual(Live.read(summary([kickoff, ...plays]), { homeTimeouts: 1, awayTimeouts: 0 }).state.timeouts, [1, 0]);
});

const labels = { passing: ["C/ATT", "YDS", "AVG", "TD", "INT"], rushing: ["CAR", "YDS", "AVG", "TD", "LONG"], receiving: ["REC", "YDS", "AVG", "TD", "LONG", "TGTS"] };
const box = (id, parts) => ({ team: { id }, statistics: Object.entries(parts).map(([name, list]) => ({ name, labels: labels[name], athletes: list.map(([displayName, ...stats]) => ({ athlete: { displayName }, stats })) })) });
const names = file.setup.sides.map(s => s.players.map(p => p.name)), qbs = file.setup.sides.map(s => s.players.filter(p => p.group === "QB").map(p => p.name)), wr = names[0].find(x => /WR 1$/.test(x));

test("the quarterback who threw last is the one who plays on", () => {
  const players = [box(HOME, { passing: [["Caleb Williams", "10/20", "120", "6", "1", "0"], ["Tyson Bagent", "1/2", "9", "4", "0", "0"]] })], plays = [kickoff, [HOME, "Pass Reception", "(Shotgun) C.Williams pass short left.", 3, "9:00", 0, 0, [HOME, 50, 2, 3]], [HOME, "Pass Reception", "T.Bagent pass short left. CHI-C.Williams was injured during the play.", 3, "8:00", 0, 0, [HOME, 44, 1, 10]]];
  const r = Live.read(summary(plays, players));
  assert.equal(r.sides[0].qb, "Tyson Bagent"); assert.deepEqual(r.sides[0].hurt, ["C.Williams"]); assert.equal(r.sides[0].box["Caleb Williams"].PASSY, 120);
});

const under = () => ({ state: { score: [10, 14], quarter: 4, clock: 240, secondHalf: 0, down: 1, togo: 10, yl: 60, kick: 0, moving: false, drives: 0, timeouts: [2, 3], off: 0, running: true }, at: "Q4 4:00", mark: "1",
  sides: [{ qb: qbs[0][0], hurt: [], box: { [qbs[0][0]]: { PASSY: 200, CMP: 20, ATT: 31, PASSTD: 1, INT: 0 }, [wr]: { REC: 6, RECY: 80, TGT: 9, RECTD: 1 } } }, { qb: qbs[1][0], hurt: [], box: { [qbs[1][0]]: { PASSY: 180, CMP: 15, ATT: 25, PASSTD: 2, INT: 1 } } }] });
const seeds = Array.from({ length: 600 }, (_, i) => i * 7919 + 1), run = (now, change) => Live.play(engine, file.setup, now, change, seeds.length, undefined, seeds);

test("final numbers start from the box score and only grow", async () => {
  const r = await run(under()), qb = r.players.find(p => p.name === qbs[0][0]), catcher = r.players.find(p => p.name === wr);
  assert.ok(r.win[1] > .5 && r.win[1] < .95, `away leads by four: ${r.win}`); assert.ok(Math.abs(r.win[0] + r.win[1] + r.tie - 1) < 1e-9);
  assert.ok(r.scores.every(([h, a]) => h >= 10 && a >= 14)); assert.ok(qb.stats.ATT.q[0] >= 31 && qb.stats.ATT.mean > 32); assert.ok(catcher.stats.REC.q[0] >= 6); assert.equal(catcher.stats.TD.now, 1);
});

test("a new quarterback takes every throw, and a player taken out keeps his numbers", async () => {
  const r = await run(under(), { qb: [qbs[0][1], null], out: [[wr], []] }), get = name => r.players.find(p => p.name === name).stats;
  assert.equal(get(qbs[0][0]).PASSY.mean, 200); assert.ok(get(qbs[0][1]).ATT.mean > 2); assert.deepEqual(get(wr).RECY.q, [80, 80, 80, 80, 80]);
  const stranger = await run({ ...under(), sides: under().sides.map((s, i) => i ? s : { ...s, qb: "Somebody New", box: { ...s.box, "Somebody New": { ATT: 1, CMP: 1, PASSY: 5 } } }) });
  assert.ok(stranger.players.find(p => p.name === "Somebody New").stats.ATT.mean > 3);
});

test("one snap from the end the leader has all but won", async () => {
  const now = under(); Object.assign(now.state, { off: 1, clock: 20, timeouts: [0, 0], down: 1, running: false });
  assert.ok((await run(now)).win[1] > .97);
});
