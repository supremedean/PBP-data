import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { parse } from "../providers/nfl-report.mjs";
import { clubPage, clubReport, practiceReport } from "../collect.mjs";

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

test("every version of a club's report is kept with the time it was first seen", () => {
  const page = parse(PAGE), day = 864e5, first = practiceReport(null, page, 0);
  assert.deepEqual([first.season, first.week, Object.keys(first.teams), first.teams.CHI.length], [2026, 16, ["CHI", "WSH"], 1]);
  assert.deepEqual(first.teams.CHI[0].rows[0], { name: "Alan Able", pos: page.rows[0].pos, injury: "Knee, Illness", practice: DNP, status: "Doubtful" });
  assert.equal(practiceReport(first, page, day), null);
  const next = { ...page, rows: page.rows.map(r => r.name === "Ben Baker" ? { ...r, practice: FULL } : r) }, second = practiceReport(first, next, day);
  assert.deepEqual(second.teams.CHI.map(v => [v.at, v.rows[1].practice]), [["1970-01-01T00:00:00.000Z", LIMITED], ["1970-01-02T00:00:00.000Z", FULL]]);
  assert.equal(second.teams.WSH.length, 1);
  // A server that still has yesterday's page.
  assert.equal(practiceReport(second, page, 2 * day), null);
  assert.equal(practiceReport(second, { ...page, week: 15 }, 2 * day), null);
  const week = practiceReport(second, { ...page, week: 17 }, 7 * day);
  assert.deepEqual([week.week, week.teams.CHI.length], [17, 1]);
});
