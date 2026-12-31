// College basketball in the play-by-play page: halves, and ESPN's one-player-per-play wording.
// Run: node --test sim/tests/cbb.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const page = readFileSync(new URL("../../template.html", import.meta.url), "utf8");
const grab = name => { const at = page.indexOf(`\nfunction ${name}(`); assert.ok(at >= 0, name); return page.slice(at, page.indexOf("\n}", at) + 2); };
const load = (...names) => new Function(`const state={league:"nba"};${names.map(grab).join("")};return {${names.join(",")}}`)();
const { clockToSec, computeNbaMinClient } = load("clockToSec", "computeNbaMinClient");
const { quarterLabel } = load("quarterLabel");
const { matchCanonical, extractNbaPlayers } = load("matchCanonical", "extractNbaPlayers");

const sub = (q, clk, tx) => ({ q, clk, tx, cat: "sub" });
const teams = { "A One": "AAA", "B Two": "AAA" };

test("college minutes use 20-minute halves and the in and out plays", () => {
  const plays = [sub(1, "5:00", "A One subbing out for Alpha State"), sub(1, "5:00", "B Two subbing in for Alpha State"),
    sub(2, "10:00", "B Two subbing out for Alpha State"), sub(2, "10:00", "A One subbing in for Alpha State")];
  const out = computeNbaMinClient(plays, { AAA: ["A One"] }, teams, false, true);
  assert.deepEqual(out, { "A One": { 1: 900, 2: 600 }, "B Two": { 1: 300, 2: 600 } });
});

test("a live college half counts only up to its latest play", () => {
  const out = computeNbaMinClient([{ q: 1, clk: "12:00", tx: "", cat: "miss" }], { AAA: ["A One"] }, teams, true, true);
  assert.equal(out["A One"][1], 480);
});

test("NBA substitutions and 12-minute quarters are unchanged", () => {
  const out = computeNbaMinClient([sub(1, "6:00", "B Two enters the game for A One")], { AAA: ["A One"] }, teams, false);
  assert.deepEqual(out, { "A One": { 1: 360 }, "B Two": { 1: 360 } });
});

test("college periods are halves; other leagues keep their names", () => {
  assert.deepEqual([1, 2, 3, 4].map(q => quarterLabel(q, "cbb")), ["1H", "2H", "OT", "OT2"]);
  assert.equal(quarterLabel(4, "nba"), "Q4");
  assert.equal(quarterLabel(3, "nhl"), "3P");
});

test("college steals, blocks and fouls are credited", () => {
  const roster = ["A One", "B Two"];
  assert.deepEqual([extractNbaPlayers("A One Steal.", roster).own, extractNbaPlayers("B Two Block.", roster).own], ["STL", "BLK"]);
  assert.equal(extractNbaPlayers("Foul on B Two.", roster).player, "B Two");
  assert.equal(extractNbaPlayers("A One bad pass (B Two steals)", roster).secRole, "STL");
});
