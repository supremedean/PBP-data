// Fixes to the site's game pages. Run: node --test sim/tests/page-fixes.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url);
globalThis.Prices = need("../../odds.js");
const P = need("../../sim-page.js"), Live = need("../../live-page.js");
const page = readFileSync(new URL("../../template.html", import.meta.url), "utf8");
const fmtSpreadPair = new Function(`return (${page.match(/^function fmtSpreadPair\(g\) \{[\s\S]*?^\}/m)[0]})`)();

test("an NHL puck line comes from the spread, not the moneyline in details", () => {
  const g = (details, spread) => ({ away: { abbr: "SEA" }, home: { abbr: "VAN" }, odds: { details, spread, awayFav: true, homeFav: false } });
  assert.deepEqual(fmtSpreadPair(g("SEA -118", 1.5)), { away: "-1.5", home: "+1.5" });
  assert.deepEqual(fmtSpreadPair(g("VAN -155", -1.5)), { away: "+1.5", home: "-1.5" });
  assert.deepEqual(fmtSpreadPair(g("EVEN", 1.5)), { away: "-1.5", home: "+1.5" });
  assert.deepEqual(fmtSpreadPair(g("SEA -3", 3)), { away: "-3", home: "+3" });
});

test("the list's fair prices leave a tie out, as the game page's do", () => {
  const team = abbr => ({ abbr, name: abbr, color: "#000000" });
  const row = { game: "x", espn: "1", kickoff: "2030-01-01T18:00:00Z", as_of: "2030-01-01T00:00:00Z", home: team("CIN"), away: team("BAL"), win: { home: .8327, away: .1621, tie: .0052 }, score: [27, 17] };
  const html = P.gameRow(row, null), text = Prices.html(row.win.away, row.win.home);
  assert.ok(html.includes(text) && html.includes(Prices.html(row.win.home, row.win.away)), html);
});

test("a blowout shows the chance and no price", () => {
  const teams = [{ abbr: "CHI", color: "#0b1c3a" }, { abbr: "GB", color: "#204e32" }];
  const html = Live.winHtml({}, teams, [{ id: "1", home: .999 }], "1");
  assert.ok(html.includes("&gt;99%") && html.includes("GB &lt;1%"), html);
  assert.ok(!/99900/.test(html), html);
  assert.match(Live.winHtml({}, teams, [{ id: "1", home: .75 }], "1"), /−300/);
});

test("a surname with St. in it is read whole from an NFL play", () => {
  const read = new Function(`${page.match(/^function parseNflYards\(tx\) \{[\s\S]*?^\}/m)[0]}; return (${page.match(/^function extractNflPlay\(tx, cat, sc\) \{[\s\S]*?^\}/m)[0]})`)();
  const pass = read("(14:15) (Shotgun) J.Goff pass short left to A.St. Brown to DET 40 for 9 yards (C.Hood).", "pass", null);
  assert.deepEqual([pass.player, pass.secondary, pass.yds], ["J.Goff", "A.St. Brown", 9]);
  assert.equal(read("A.St. Brown left end to DET 40 for 3 yards.", "rush", null).player, "A.St. Brown");
  assert.equal(read("J.Goff pass short left to S.LaPorta for 9 yards.", "pass", null).secondary, "S.LaPorta");
});

test("an address opened in a tab that has the site goes to its own page", () => {
  const grab = name => page.match(new RegExp(`^function ${name}\\([^]*?^\\}`, "m"))[0], went = [];
  const pop = page.match(/^window\.addEventListener\("popstate", \(e\) => \{([\s\S]*?)^\}\);/m)[1];
  const run = new Function("hash", "went", `const say=k=>(...a)=>{went.push([k,...a.filter(x=>typeof x!=="function")]);return true;},WORK=false,SECTIONS={},phoneTabs={children:[]},document={body:{dataset:{}}},history={state:null},location={hash},window={scrollTo(){}},state={view:"team",league:"nba"};
    let appSteps=0,_isPoppingHistory=false;const playPersonQuery=()=>null,replaceAppHistory=()=>{},render=()=>went.push(["render",state.view]),showToast=()=>went.push(["toast"]),withPages=f=>f(),
    openSearch=say("search"),openSim=say("sim"),openTennis=say("tennis"),openResearch=say("research"),readPropsHash=x=>x,openFirstTd=say("firsttd"),readFirstTdHash=x=>x,openMatch=say("match"),openPreviewLink=say("preview"),openSharedPlay=say("play"),showClub=say("team"),pfStart=q=>went.push(["player",q.lg,q.name,q.team]),
    pfClubs=new Map([["nfl:CIN",{}]]),openAddress=h=>/^#nfl-/.test(h)&&went.push(["address",h])>0;
    ${grab("openLink")}(e=>{${pop}})({state:null});return appSteps;`);
  const to = hash => { went.length = 0; assert.equal(run(hash, went), hash === "#main" ? 0 : 1); return structuredClone(went); };
  assert.deepEqual(to("#sim/plays"), [["sim", true, "#sim/plays"]]);
  assert.deepEqual(to("#nfl-game-4017"), [["address", "#nfl-game-4017"]]);
  assert.deepEqual(to("#team-nfl-CIN"), [["team", "nfl", "CIN", true]]);
  assert.deepEqual(to("#player-nfl-Joe%20Burrow-CIN"), [["player", "nfl", "Joe Burrow", "CIN"]]);
  assert.deepEqual(to("#search"), [["search", true]]);
  assert.deepEqual(to("#preview/nba/99"), [["preview", "nba", "99"]]);
  assert.deepEqual(to("#play/nba/1/2").at(-1), ["play", "#play/nba/1/2"]);
  assert.deepEqual(to("#home"), [["render", "home"]]);
  assert.deepEqual(to("#nonsense"), [["render", "home"], ["toast"]]);   // and says so
  assert.deepEqual(to("#main"), []);   // the skip link stays on the page
});

test("a card in a league's list has no team link inside it", () => {
  assert.doesNotMatch(page.match(/^function sportCard\([\s\S]*?^\}/m)[0], /clubName\(/);
});

test("a luck range stays between 0% and 100%", () => {
  const t = { n: 8, games: 6, record: [5, 3, 0], rate: .625, range: [-.02, 1.09], expected: .55, brier: .24 };
  const html = P.savedHtml({ updated: "2026-12-30T12:00:00Z", groups: { day: { all: t, sides: {}, stats: { RUSH: t } } } });
  assert.match(html, /0% to 100%/); assert.doesNotMatch(html, /109%|-2%/);
});
