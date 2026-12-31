import test from "node:test";
import assert from "node:assert/strict";
import { address, keep, over, parse, slots, fresh } from "../providers/nba-report.mjs";
import { pdf } from "./report-pdf.mjs";

const TITLE = "Injury Report: 12/27/26 12:45 PM";
const ROWS = [[
  [136, { day: "12/27/2026", time: "03:30 (ET)", matchup: "OKC@HOU", team: "Oklahoma City Thunder", name: "Gilgeous- Alexander, Shai", status: "Out", reason: "Injury/Illness - Right Ankle Sprain" }],
  [153, { reason: "Injury/Illness - Left Knee" }], [160, { name: "Smith Jr., Al", status: "Questionable" }], [167, { reason: "Surgery (left)" }],
  [180, { team: "Houston Rockets", reason: "NOT YET SUBMITTED" }],
  [200, { day: "12/28/2026", time: "07:00 (ET)", matchup: "CHA@NYK", team: "Charlotte Hornets", name: "Reid, Naz", status: "Out", reason: "Injury/Illness - Right Patellar" }]
], [
  [90, { reason: "Tendinopathy" }],
  [110, { name: "Two, Way", status: "Out", reason: "G League - Two-Way" }],
  [130, { team: "New York Knicks", name: "Able, Bo", status: "Available", reason: "Personal Reasons" }]
]];

test("the report's rows, days, teams and long reasons", () => {
  const r = parse(pdf(TITLE, ROWS));
  assert.equal(r.at, "2026-12-27T17:45:00.000Z");
  assert.deepEqual(r.rows.map(x => [x.day.slice(8), x.team, x.name, x.to, x.reason]), [
    ["27", "OKC", "Shai Gilgeous-Alexander", "out", "Right Ankle Sprain"], ["27", "OKC", "Al Smith Jr.", "questionable", "Left Knee Surgery (left)"],
    ["28", "CHA", "Naz Reid", "out", "Right Patellar Tendinopathy"], ["28", "CHA", "Way Two", "out", "G League - Two-Way"], ["28", "NY", "Bo Able", "active", "Personal Reasons"]]);
  assert.deepEqual(r.waiting, [{ day: "2026-12-27", team: "HOU" }]);
});

test("another layout, an unknown team or a cut file is refused, never half read", () => {
  assert.throws(() => parse(Buffer.from("not a pdf")));
  assert.throws(() => parse(pdf("Something else", ROWS)));
  const change = f => { const rows = structuredClone(ROWS); f(rows[0]); return pdf(TITLE, rows); };
  assert.throws(() => parse(change(r => { r[0][1].team = "Seattle SuperSonics"; })), /unknown team/);
  assert.throws(() => parse(change(r => { r[0][1].status = "Maybe"; })), /can't be read/);
  const whole = pdf(TITLE, ROWS);
  assert.throws(() => parse(whole.subarray(0, whole.lastIndexOf("endstream") - 20)), /pages/);
});

test("the address of a quarter hour, in Eastern time", () => {
  const t = Date.parse("2026-12-27T05:07:00Z");
  assert.deepEqual(slots(t, 2).map(x => address(x, "")), ["Injury-Report_2026-12-27_12_00AM.pdf", "Injury-Report_2026-12-26_11_45PM.pdf"]);
  assert.equal(address(Date.parse("2026-07-01T21:30:00Z"), ""), "Injury-Report_2026-07-01_05_30PM.pdf");
});

const row = (status, to, reason = "Knee") => ({ day: "2026-12-27", team: "OKC", name: "Al Able", status, to, reason });
const ids = () => ({ id: "7", name: "Al Able", pos: "G" });
const at = t => `2026-12-27T${t}:00.000Z`;

test("since is when the report first said it, and carefully early after a gap", () => {
  const read = (t, r) => ({ at: at(t), rows: [r], waiting: [] }), since = r => r.report.days["2026-12-27"].OKC[7].since;
  const a = keep(null, read("17:00", row("Out", "out")), ids, "u");
  assert.equal(since(a), at("14:00"));
  const b = keep(a.report, read("17:15", row("Out", "out")), ids, "u"), c = keep(b.report, read("17:30", row("Questionable", "questionable")), ids, "u");
  assert.equal(since(b), at("14:00"));
  assert.equal(since(c), at("17:30"));
  assert.equal(since(keep(c.report, read("19:00", row("Out", "out")), ids, "u")), at("17:30"));
  assert.deepEqual(keep(null, read("17:00", row("Out", "out")), () => null, "u").unknown, ["Al Able (OKC)"]);
});

test("the newer of the report and ESPN decides", () => {
  const games = [{ away: { abbr: "OKC" }, home: { abbr: "HOU" }, startUtc: at("20:30") }], now = Date.parse(at("18:00"));
  const report = (to, more = {}, when = "17:45") => ({ at: at(when), url: "u", days: { "2026-12-27": { OKC: { 7: { name: "Al Able", pos: "G", status: { out: "Out", questionable: "Questionable", active: "Available" }[to], to, reason: "Knee", since: at("17:00"), ...more } } } } });
  const espn = (level, t) => ({ 7: { name: "Al Able", team: "OKC", pos: "G", status: level, level, at: at(t), back: "", url: "e" } });
  const get = (players, r, g = games, when = now) => over(players, r, g, when)[7]?.level;
  assert.equal(get({}, report("out")), "out", "ruled out before ESPN has him");
  assert.equal(over({}, report("out"), games, now)[7].confirmed, true);
  assert.equal(get(espn("questionable", "16:00"), report("out")), "out");
  assert.equal(get(espn("questionable", "17:10"), report("out")), "out", "a writer repeating the report before");
  assert.equal(get(espn("questionable", "17:40"), report("out")), "questionable");
  const repeat = espn("questionable", "17:50");
  repeat[7].note = { to: "doubtful", day: "2026-12-27" };
  const doubtful = report("questionable", { status: "Doubtful", to: "doubtful" });
  assert.equal(get(repeat, doubtful), "doubtful", "Day-To-Day with a note that repeats the report");
  repeat[7].note.to = "out";
  assert.equal(get(repeat, doubtful), "questionable", "a newer note that says something else is left to ESPN");
  // Both say out, but ESPN's may end before the game: the report's word is kept as a note on this game.
  assert.deepEqual(over(espn("out", "16:00"), report("out"), games, now)[7].note, { to: "out", day: "2026-12-27", by: "the NBA's injury report", url: "u" });
  assert.equal(over(espn("out", "17:40"), report("out"), games, now)[7].note.to, "out", "also when ESPN is the newer one");
  assert.equal(get(espn("questionable", "17:14"), report("out", { since: at("12:00") })), "out", "the league has repeated it since");
  assert.equal(get(espn("questionable", "17:16"), report("out", { since: at("12:00") })), "questionable");
  assert.equal(get(espn("out", "17:10"), report("questionable")), "out", "ESPN heard it before the report did");
  assert.equal(get(espn("out", "16:00"), report("active")), "active");
  assert.equal(get({}, report("active")), undefined);
  assert.equal(over({}, report("active"), games, now, espn("questionable", "16:00"))[7].level, "active", "ESPN dropped him as the league cleared him");
  assert.equal(over({}, report("questionable"), games, now, espn("questionable", "16:00"))[7].level, "questionable");
  assert.equal(over({}, report("active", { listed: true }), games, now, espn("questionable", "16:00"))[7], undefined, "cleared before ESPN had him in doubt: ESPN alone decides");
  assert.equal(get({}, report("questionable", { listed: true })), undefined, "ESPN dropped him since");
  assert.equal(get({}, report("out", { listed: true })), "out");
  assert.equal(get({}, report("out", { reason: "G League - Two-Way" })), undefined);
  assert.equal(get({}, report("out", {}, "14:59")), undefined, "too old");
  // His game has begun: the row stays while the report has nothing later.
  assert.equal(get({}, report("out", {}, "21:00"), games, Date.parse(at("21:05"))), "out");
});

test("when each team first reported on a game, also with nobody on it", () => {
  const day = "2026-12-27", read = (t, rows, teams) => ({ at: at(t), rows, waiting: teams.map(team => ({ day, team })) }), told = r => r.report.told[day];
  const a = keep(null, read("17:00", [], ["OKC", "HOU", "DAL"]), ids, "u"), b = keep(a.report, read("17:15", [row("Out", "out")], ["DAL"]), ids, "u"), c = keep(b.report, read("17:30", [], []), ids, "u");
  assert.equal(told(a), undefined);
  assert.deepEqual(told(b), { OKC: at("17:15"), HOU: at("17:15") });
  assert.deepEqual(told(c), { OKC: at("17:15"), HOU: at("17:15"), DAL: at("17:30") });
  assert.deepEqual(fresh(b.report, c.report), [{ team: "DAL", day }]);
  assert.deepEqual(fresh(null, c.report), []);
  // A file from before this was kept.
  const { told: gone, ...old } = b.report, d = keep(old, read("17:30", [row("Out", "out")], ["DAL"]), ids, "u");
  assert.equal(told(d).OKC, at("17:15"));
  assert.deepEqual(fresh(old, d.report), [], "not everybody at once on the first read");
});
