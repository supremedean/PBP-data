import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const S = createRequire(import.meta.url)("../../soccer-page.js");

const side = (homeAway, name, score) => ({ homeAway, score, team: { displayName: name, abbreviation: name.slice(0, 3).toUpperCase(), color: "ff0000" } });
const play = (sequence, type, text, wallclock) => ({ sequence, time: { displayValue: "4'" }, text, play: { type: { text: type }, wallclock, team: { displayName: "Home" } } });

test("a soccer summary is read newest first, with goals and key moments marked", () => {
  const d = S.read({
    header: { league: { name: "League" }, competitions: [{ date: "2026-12-30T19:30Z", status: { type: { state: "post", shortDetail: "FT" } }, competitors: [side("home", "Home", "1"), side("away", "Away", "0")] }] },
    commentary: [{ sequence: 0, time: { displayValue: "" }, text: "Lineups are announced." }, play(1, "Shot Off Target", "Wide.", "2026-12-30T19:34:00Z"), play(2, "Goal - Header", "Scores.", "2026-12-30T19:35:12Z"), play(3, "Yellow Card", "Booked.", "2026-12-30T19:40:00Z")],
    boxscore: { teams: [{ team: { displayName: "Home" }, statistics: [{ name: "totalShots", displayValue: "7" }] }, { team: { displayName: "Away" }, statistics: [{ name: "totalShots", displayValue: "3" }] }] },
  });
  assert.deepEqual(d.lines.map(l => [l.id, l.goal, l.big]), [["3", false, true], ["2", true, true], ["1", false, false], ["0", false, false]]);
  assert.equal(d.lines[1].at, "2026-12-30T19:35:12Z");
  assert.deepEqual(d.stats, [["Shots", "3", "7"]]);
});

test("a summary without two teams is refused", () => assert.equal(S.read({}), null));
