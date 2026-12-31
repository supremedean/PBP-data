// The bet log (bets.js): how a bet is held against the closing price and the final score. Run: node --test sim/tests/bets.test.mjs
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const B = createRequire(import.meta.url)("../../bets.js"), read = f => readFileSync(new URL(f, import.meta.url), "utf8");
const near = (a, b, d = 1e-9, name = "") => assert.ok(Math.abs(a - b) <= d, `${name} ${a} is not ${b}`);
const game = { espn: "401", kickoff: "2027-01-03T18:00:00Z", away: { abbr: "NYG", name: "New York Giants" }, home: { abbr: "DAL", name: "Dallas Cowboys" } };
const bet = (stat, side, line, odds, more = {}) => ({ id: "a", at: "2027-01-02T18:00:00Z", lg: "nfl", game, stat, side, line, odds, stake: 20, book: "fanduel", player: B.LINES[stat] ? null : { id: "00-1", name: "A Back", team: "DAL" }, ...more });
const file = { v: 1, rules: 1, kickoff: game.kickoff, new_field: 1, game: { ML: { early: 5, lines: [[null, 60, 9]] }, SPREAD: { early: 5, lines: [[-3, 49, 6], [-3.5, 46.5, 3]] }, TOTAL: { early: 5, lines: [[47.5, 51, 6]] } },
  players: { "00-1": { RUSHY: [49.5, 50.4, 57.7, 9, 5], KPTS: [6.5, 46.2, null, 4, 5] } }, yes: { "00-1": { TD: [47.9, 8, 5] } }, shapes: { RUSHY: [23.8101, .0003] } };
const on = b => B.grade(b, B.slice(file, b));

test("split gives Python's numbers", () => {
  const { shapes, rows } = JSON.parse(read("bets-split.json"));
  assert.ok(rows.length > 500);
  for (const [lg, stat, mean, line, over] of rows) near(B.split(mean, shapes[lg][stat], line), over, 1e-9, `${lg} ${stat} ${mean} ${line}`);
});

test("the same line uses the close's own chance", () => {
  const over = on(bet("RUSHY", "over", 49.5, 100)), under = on(bet("RUSHY", "under", 49.5, 100));
  assert.ok(B.result(bet("RECY", "under", 20.5, -110, { player: { id: "00-3", name: "C", team: "NYG" } }), { ...report, box: { home: [["00-3", "C", {}]], away: [] } }).ask);
  near(over.chance, .504); near(over.value, .008); assert.equal(over.verdict, "better"); assert.equal(over.moved, false);
  near(under.value, -.008); assert.equal(under.verdict, "worse");
  const ml = on(bet("ML", "home", null, -150)); near(ml.value, 0); assert.equal(ml.verdict, "even");
  near(on(bet("ML", "away", null, 160)).value, .4 * 2.6 - 1);
});

test("another line is priced from the mean and the file's own shape", () => {
  const g = on(bet("RUSHY", "over", 45.5, -110)); assert.equal(g.moved, true); assert.equal(g.line, 49.5);
  near(g.chance, B.split(57.7, [23.8101, .0003], 45.5)); assert.ok(g.chance > .504);
  // Without a shape or a mean there is only the move.
  assert.deepEqual(on(bet("KPTS", "under", 7.5, -110)), { kind: "points", points: 1, line: 6.5 });
  assert.equal(B.grade(bet("RUSHY", "over", 45.5, -110), B.slice({ ...file, shapes: {} }, bet("RUSHY", "over", 45.5, -110))).kind, "points");
});

test("a spread is read from the bet's side, and an unlisted game line shows only the move", () => {
  near(on(bet("SPREAD", "home", -3, -110)).chance, .49); near(on(bet("SPREAD", "away", 3.5, -110)).chance, .535);
  assert.deepEqual(on(bet("SPREAD", "home", -2.5, -110)), { kind: "points", points: .5, line: -3 });
  assert.deepEqual(on(bet("SPREAD", "away", 2.5, -110)), { kind: "points", points: -.5, line: 3 });
  assert.equal(on(bet("TOTAL", "over", 46.5, -110)).points, 1); assert.equal(on(bet("TOTAL", "under", 46.5, -110)).points, -1);
  // A far line at a short price must not count as beating the close.
  const far = { ...bet("SPREAD", "home", 10.5, -600) }; far.close = B.slice(file, far);
  assert.equal(B.summary([far]).compared, 0); assert.equal(B.summary([far]).value, null); assert.match(B.closeText(far).text, /doesn't count either way/);
});

test("a touchdown is only better or worse, and stays out of the average", () => {
  const g = on(bet("TD", "yes", null, 125)); assert.equal(g.kind, "yes"); assert.equal(g.verdict, "better"); assert.equal(g.value, undefined);
  assert.equal(on(bet("TD", "yes", null, -120)).verdict, "worse");
  const b = bet("TD", "yes", null, 125); b.close = B.slice(file, b);
  const s = B.summary([b]); assert.equal(s.better, 1); assert.equal(s.priced, 0); assert.equal(s.value, null);
});

test("nothing is made up when the close lacks the bet", () => {
  for (const f of [null, {}, { ...file, v: 2 }, { v: 1, rules: 1, kickoff: game.kickoff, game: {}, players: {}, yes: {}, shapes: {} }]) for (const b of [bet("RUSHY", "over", 49.5, -110), bet("ML", "home", null, -110), bet("TD", "yes", null, 125)]) { assert.equal(B.slice(f, b), null); assert.equal(B.grade(b, null), null); assert.equal(B.closeText(b), null); }
  assert.equal(B.slice(file, bet("RECY", "over", 9.5, -110)), null);
});

const report = { espn: "401", home: game.home, away: game.away, final: { home: 24, away: 21 }, box: { home: [["00-1", "A Back", { RUSH: 12, RUSHY: 50 }]], away: [] } };
test("won and lost come from the final score and box score", () => {
  const v = (b, r = report) => B.result(b, r)?.v;
  assert.equal(v(bet("SPREAD", "home", -3, -110)), "push"); assert.equal(v(bet("SPREAD", "home", -2.5, -110)), "won"); assert.equal(v(bet("SPREAD", "away", 2.5, -110)), "lost"); assert.equal(v(bet("SPREAD", "away", 3.5, -110)), "won");
  assert.equal(v(bet("TOTAL", "over", 44.5, -110)), "won"); assert.equal(v(bet("TOTAL", "under", 45, -110)), "push"); assert.equal(v(bet("ML", "away", null, 150)), "lost");
  assert.equal(v(bet("RUSHY", "over", 49.5, -110)), "won"); assert.equal(v(bet("RUSHY", "under", 50, -110)), "push"); assert.equal(v(bet("REC", "under", .5, -110)), "won");
  assert.equal(B.result(bet("ML", "home", null, -110), { ...report, espn: "402" }), null); assert.equal(B.result(bet("ML", "home", null, -110), null), null);
  const nba = (stat, side, line, box) => B.result({ ...bet("ML"), lg: "nba", stat, side, line, odds: 100, player: { id: "9", name: "A" } }, { ...report, box: { home: [], away: [["9", "A", box]] } }).v;
  assert.equal(nba("PRA", "over", 29.5, { MIN: 30, PTS: 20, REB: 10 }), "won"); assert.equal(nba("DOUBLE_DOUBLE", "yes", null, { PTS: 20, REB: 10 }), "won"); assert.equal(nba("DOUBLE_DOUBLE", "yes", null, { PTS: 20, REB: 9 }), "lost");
});

test("what the report can't settle is left to the reader", () => {
  assert.ok(B.result(bet("TD", "yes", null, 125), report).ask); assert.ok(B.result(bet("FIRST_TD", "yes", null, 900), report).ask);
  assert.ok(B.result(bet("RUSHY", "under", 49.5, -110, { player: { id: "00-2", name: "B", team: "NYG" } }), report).ask);
});

test("money", () => {
  const b = (odds, v) => ({ ...bet("ML", "home", null, odds), result: { v, by: "you" } });
  near(B.profit(b(150, "won")), 30); near(B.profit(b(-200, "won")), 10); near(B.profit(b(-200, "lost")), -20); near(B.profit(b(-200, "push")), 0); near(B.profit(b(-200, "void")), 0);
  const s = B.summary([b(150, "won"), b(-110, "lost"), b(-110, "push"), bet("ML", "home", null, 100)]); near(s.money, 10); assert.equal(s.staked, 40); assert.equal(s.open, 1);
});

test("bets survive being copied out and pasted back, and nothing else gets in", () => {
  const b = { ...bet("RUSHY", "over", 45.5, -110), result: { v: "won", by: "site", got: "50", sure: true } }; b.close = B.slice(file, b);
  const home = { ...bet("SPREAD", "home", -3, -110), id: "b" }; home.close = B.slice(file, home); const td = { ...bet("TD", "yes", null, 125), id: "c" }; td.close = B.slice(file, td);
  const back = B.parse(B.write([b, home, td])); assert.equal(back.bad, 0);
  assert.deepEqual(back.bets.map(x => B.grade(x, x.close)), [b, home, td].map(x => B.grade(x, x.close))); assert.deepEqual(back.bets[0].result, b.result);
  assert.deepEqual(B.parse(B.write(back.bets)), back);
  const bad = [{ ...b, odds: 50 }, { ...b, odds: "x" }, { ...b, stake: -1 }, { ...b, stat: "constructor" }, { ...b, side: "home" }, { ...b, line: null }, { ...b, line: 45.3 }, { ...b, id: "<img>" }, { ...b, game: { ...game, espn: "../x" } }, { ...b, player: { id: "a b", name: "x" } }, { ...b, lg: "nhl" }, { ...b, lg: "constructor" }, null, 7];
  assert.deepEqual(B.parse(JSON.stringify({ v: 1, bets: bad })), { bets: [], bad: bad.length });
  for (const t of ["", "hello", "[]", '{"v":2,"bets":[]}']) assert.equal(B.parse(t), null);
  // Restoring an old copy keeps results this browser already has, and fills in ones it lacks.
  const { result, ...open } = back.bets[0]; assert.equal(B.merge([back.bets[0]], [open])[0].result.v, "won"); assert.equal(B.merge([open], [back.bets[0]])[0].result.v, "won"); assert.equal(B.merge([open], [open]).length, 1);
});

test("examples are marked by the same rules, and one is still open", () => {
  const list = B.examples(); assert.ok(list.every(b => /Example|Team/.test(b.player?.name || b.game.home.name)));
  const s = B.summary(list); assert.equal(s.open, 1); assert.ok(s.better && s.worse && s.won && s.lost); assert.ok(list.some(b => b.close && B.grade(b, b.close).kind === "points"));
});

test("a slip fills the form, and what the log can't hold is named", async () => {
  const { gamesNamed, readSlip } = await import("../../phone/slip.js"), t = (abbr, full) => ({ id: abbr, abbr, full, name: full.split(" ").pop() }), g = { id: "401", lg: "nfl", start: 1, away: t("NYG", "New York Giants"), home: t("DAL", "Dallas Cowboys") };
  const men = [{ id: "00-1", name: "CeeDee Lamb", lg: "nfl", team: g.home, game: g }, { id: "00-2", name: "Dak Prescott", lg: "nfl", team: g.home, game: g }];
  const one = "CeeDee Lamb\nOver 75.5 Receiving Yards -115\nNew York Giants @ Dallas Cowboys\nWager $20"; assert.equal(gamesNamed(one, [g]).length, 1);
  const [x] = B.fromSlip(readSlip(one, [g], men).legs, one).legs; assert.deepEqual([x.game, x.who, x.stat, x.side, x.line, x.odds], ["nfl/401", "00-1", "RECY", "over", 75.5, -115]);
  const two = "CeeDee Lamb\nAnytime Touchdown Scorer\nDak Prescott\nPassing + Rushing Yards Over 260.5\n+450\nNew York Giants @ Dallas Cowboys", got = B.fromSlip(readSlip(two, [g], men).legs, two);
  assert.deepEqual(got.legs.map(l => [l.stat, l.side, l.odds]), [["TD", "yes", null]]); assert.deepEqual(got.skip, ["Dak Prescott"]);
});

test("the sample closing files can be read", { skip: !existsSync("/mnt/project-files/odds/research/close-samples") }, () => {
  let n = 0;
  for (const lg of ["nfl", "nba"]) for (const f of readdirSync(`/mnt/project-files/odds/research/close-samples/${lg}`)) {
    const c = JSON.parse(readFileSync(`/mnt/project-files/odds/research/close-samples/${lg}/${f}`));
    for (const [id, stats] of Object.entries(c.players)) for (const [stat, [line, over, mean]] of Object.entries(stats)) {
      const b = { ...bet(stat, "over", line, 100), lg, player: { id, name: "x", team: "x" } }; near(on2(b, c).value, over / 50 - 1); n++;
      if (mean) near(B.split(mean, c.shapes[stat], line), over / 100, .006, `${f} ${stat}`);
    }
  }
  assert.ok(n > 300);
});
const on2 = (b, c) => B.grade(b, B.slice(c, b));
