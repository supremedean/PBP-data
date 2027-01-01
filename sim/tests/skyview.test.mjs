import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url), V = require("../../skyview.js"), S = require("../../soccer-page.js");

test("the pitch flags each goal with its scorer and draws every other shot as a dot", () => {
  const T = { home: { c: "#e9edf7" }, away: { c: "#c8102e" } };
  const svg = V.pitch(740, 440, true, T, "t", [{ side: "home", x: 90, y: 50, on: true, goal: true, label: "Barnes 10'" }, { side: "away", x: 80, y: 40, on: false, goal: false, label: "5' Delap, shot blocked" }, { side: "away", x: 85, y: 55, on: true, goal: false, label: "9' <b>" }]);
  assert.match(svg, /BARNES 10&#39;/);
  assert.equal(svg.match(/<title>/g).length, 2);
  assert.ok(!svg.includes("<b>"), "labels are escaped");
  assert.ok(!/NaN|undefined/.test(svg));
});

test("home shots sit toward the right goal and away shots toward the left", () => {
  const T = { home: { c: "#111111" }, away: { c: "#c8102e" } }, x = s => +V.pitch(740, 440, false, T, "t", [s]).match(/<circle cx="([\d.]+)"[^>]*><title>/)[1];
  assert.ok(x({ side: "home", x: 90, y: 50, label: "a" }) > 370);
  assert.ok(x({ side: "away", x: 90, y: 50, label: "a" }) < 370);
});

test("a court takes its surface's color, and an unknown surface still draws", () => {
  assert.ok(V.court(492, 500, false, "Clay", "c", ["Cobolli", "Zverev"]).includes(V.surf("Clay")[0]));
  assert.match(V.court(492, 500, true, null, "c", ["A", "B"]), /^<svg/);
  assert.notEqual(V.surf("Grass")[0], V.surf("Hard")[0]);
});

test("team colors stay readable and two close colors are told apart", () => {
  assert.equal(V.paint("000000", true), "#e9edf7");
  assert.equal(V.paint("000000", false), "#000000");
  assert.equal(V.apart("#c8102e", "#d0142f"), false);
  assert.equal(V.apart("#c8102e", "#1d4ed8"), true);
});

test("a soccer play keeps its side, player and place", () => {
  const side = (homeAway, name) => ({ homeAway, score: "0", team: { displayName: name, abbreviation: name.slice(0, 3), color: "ff0000" }, linescores: [{ displayValue: "0" }, { displayValue: "0" }] });
  const d = S.read({ header: { league: { name: "L" }, competitions: [{ date: "2026-12-30T19:30Z", status: { type: { state: "in" } }, competitors: [side("home", "Home"), side("away", "Away")] }] }, gameInfo: { venue: { fullName: "Ground", address: { city: "Town" } }, attendance: 100 },
    commentary: [{ sequence: 1, time: { displayValue: "2'" }, text: "Saved.", play: { type: { text: "Shot On Target" }, team: { displayName: "Away" }, participants: [{ athlete: { displayName: "A Player" } }], fieldPositionX: 85.4, fieldPositionY: 57.6 } }] });
  assert.deepEqual([d.lines[0].side, d.lines[0].who, d.lines[0].x, d.lines[0].y], ["away", "A Player", 85.4, 57.6]);
  assert.equal(d.venue, "Ground, Town");
  assert.deepEqual(d.home.halves, ["0", "0"]);
});

test("penalties count as shots, but a penalty foul or a goal kick does not", () => {
  const l = type => S.isShot({ x: 88.5, y: 50, side: "away", type });
  for (const t of ["Penalty - Scored", "Penalty - Saved", "Penalty - Missed", "Goal", "Shot Off Target"]) assert.ok(l(t), t);
  for (const t of ["Penalty Conceded", "Goal Kick", "Own Goal", "Foul"]) assert.ok(!l(t), t);
});

test("flags of goals close together do not cover each other", () => {
  const T = { home: { c: "#1b3fd8" }, away: { c: "#e02424" } }, g = (x, y, label) => ({ side: "away", x, y, on: true, goal: true, label });
  for (const shots of [[g(91.3, 33.2, "Brooks 72'"), g(88.5, 50, "Kluivert 90'+2'")], [g(88.5, 50, "A 10'"), g(88.5, 50, "B 20'"), g(88.5, 50, "C 30'")]]) {
    const r = [...V.pitch(740, 440, true, T, "t", shots).matchAll(/<rect x="([\d.-]+)" y="([\d.-]+)" width="([\d.]+)" height="26"/g)].map(m => m.slice(1).map(Number));
    assert.equal(r.length, shots.length);
    for (let i = 0; i < r.length; i++) for (let j = 0; j < i; j++) assert.ok(r[i][0] >= r[j][0] + r[j][2] || r[j][0] >= r[i][0] + r[i][2] || Math.abs(r[i][1] - r[j][1]) >= 26, "flags overlap");
  }
});
