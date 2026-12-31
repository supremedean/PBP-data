import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { parse } from "../providers/nfl-report.mjs";
import { clubPage, clubReport } from "../collect.mjs";

// The page's own markup with made-up players, cut down to what is read.
const PAGE = fs.readFileSync(new URL("./fixtures/nfl-injuries.html", import.meta.url), "utf8");
const DNP = "Did Not Participate In Practice", LIMITED = "Limited Participation in Practice", FULL = "Full Participation in Practice";

test("every club's practice and game status, and a club with nothing yet", () => {
  const r = parse(PAGE);
  assert.deepEqual([r.season, r.week], [2026, 16]);
  assert.deepEqual(r.rows.map(x => [x.team, x.name, x.injury, x.practice, x.status]), [
    ["CHI", "Alan Able", "Knee, Illness", DNP, "Doubtful"], ["CHI", "Ben Baker", "", LIMITED, null], ["CHI", "Cal O'Dell Jr.", "Hip", null, null], ["WSH", "Dan Dover", "Ankle", FULL, "Questionable"]]);
});

test("a page that changed is refused, never half read", () => {
  const change = (a, b) => () => parse(PAGE.replace(a, b));
  assert.throws(() => parse(""), /not the injury page/);
  assert.throws(change("<span>Packers", "<span>Oilers"), /unknown team/);
  assert.throws(change("<span>Packers", "<span>Bears"), /twice/);
  assert.throws(change("<th>Game Status</th>", ""), /other columns/);
  assert.throws(change(">Doubtful<", ">Maybe<"), /can't be read/);
  assert.throws(change(FULL, "Rested"), /can't be read/);
  assert.throws(() => parse(PAGE.slice(0, PAGE.lastIndexOf("</table>"))), /cut off/);
});

test("NFL.com's word counts over nflverse's for the same week, and an older page doesn't", () => {
  const file = clubReport(fs.readFileSync(new URL("./fixtures/club.csv", import.meta.url), "utf8")), page = parse(PAGE);
  assert.equal(file.week, 16);
  const both = clubPage(page, file);
  assert.deepEqual(both["alanable|CHI"], { status: "Doubtful", practice: DNP });
  assert.deepEqual(both["calodell|CHI"], { status: null, practice: null });
  assert.equal(clubPage({ ...page, week: 15 }, file), file.players);
  assert.equal(clubPage({ ...page, week: 17 }, { week: 16, players: { "old|CHI": {} } })["old|CHI"], undefined);
  assert.deepEqual(Object.keys(clubPage(page, null)).length, 4);
});
