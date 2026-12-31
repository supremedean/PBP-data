import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const file = f => readFileSync(new URL("../../desk/" + f, import.meta.url), "utf8");
const BD = { mean: d => d, mainLine: rows => rows?.[0]?.[1] ?? null, game: () => game };
const BDPast = new Function("BD", file("past.js") + "; return BDPast;")(BD);
const player = (id, side, pos, st) => ({ id, side, pos, pp: 1, st });
const game = { px: { SPREAD: [["x", 3.5]] }, players: [
  player("q", "away", "QB", { PASSY: 250, RUSHY: 20 }), player("w2", "away", "WR", { REC: 4 }), player("w1", "away", "WR", { REC: 6 }), player("r", "away", "RB", { RUSH: 15 }) ] };
const market = (pid, code, line) => ({ gid: "g", kind: "player", pid, code, dist: line, rows: [["x", line]] });

test("players get the backtest's names, and the side the spread favors is A", () => {
  assert.equal(BDPast.name(market("q", "PASSY", 249.5), { line: 249.5 }), "A_QB_PASSY");   // the away team gives points here
  assert.equal(BDPast.name(market("q", "RUSHY", 18.5), { line: 18.5 }), "A_QB_QRUSHY");
  assert.equal(BDPast.name(market("w1", "REC", 5.5), { line: 5.5 }), "A_WR1_REC");
  assert.equal(BDPast.name(market("w2", "REC", 3.5), { line: 3.5 }), "A_WR2_REC");
  assert.equal(BDPast.name(market("q", "PASSY", 249.5), { line: 324.5 }), null);          // far from an ordinary line
  assert.equal(BDPast.name({ gid: "g", kind: "game", code: "TOTAL" }, { line: 44.5 }), null);
});

test("the count agrees with the backtest's own links", () => {
  const t = JSON.parse(file("past.json"));
  // A passer and their top receiver: the backtest found a link of 0.29 between their overs (2015-24), which at even lines is about 1.29 times.
  const c = BDPast.count({ ...t, games: t.since2025 }, [{ name: "A_QB_PASSY", side: 0 }, { name: "A_WR1_RECY", side: 0 }]);
  assert.ok(c.games > 2500 && Math.abs(c.times - 1.29) < .03, `${c.games} games, ${c.times} times`);
  const under = BDPast.count(t, [{ name: "A_QB_PASSY", side: 0 }, { name: "A_WR1_RECY", side: 1 }]);
  assert.ok(under.times < .8);
});
