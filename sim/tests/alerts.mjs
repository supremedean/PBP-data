// The alerts in a browser, by hand, on a served copy of the site:
// node sim/tests/alerts.mjs http://localhost:8123/index.html [folder for pictures]
// Part one plays a made-up game against the page. Part two (LIVE=1) reads the real games on now through curl.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createRequire } from "node:module";
import { promisify } from "node:util";

const { chromium } = createRequire(import.meta.url)("playwright"), [url, out] = process.argv.slice(2), browser = await chromium.launch(), curl = promisify(execFile), errors = [];
const ESPN = /^https:\/\/(site\.api|sports\.core\.api)\.espn\.com\//, headers = { "access-control-allow-origin": "*" };
const real = async r => { try { const { stdout } = await curl("curl", ["-sf", "--max-time", "15", r.request().url()], { maxBuffer: 1e8 }); await r.fulfill({ body: stdout, contentType: "application/json", headers }); } catch { await r.abort().catch(() => {}); } };

for (const width of process.env.WIDTH !== undefined ? process.env.WIDTH.split(",").filter(Boolean).map(Number) : [390, 320, 768, 1280]) {
  const page = await browser.newPage({ viewport: { width, height: 844 }, deviceScaleFactor: 2, hasTouch: width < 800, isMobile: width < 500 }), asked = [];
  page.on("pageerror", e => errors.push(width + ": " + e.message));
  const team = (id, abbreviation, homeAway, score) => ({ id, homeAway, score, curatedRank: { current: 99 }, team: { id, abbreviation, shortDisplayName: abbreviation, displayName: abbreviation } });
  const ago = s => new Date(Date.now() - s * 1000).toISOString();
  const pass = (i, more) => ({ id: String(i), text: `J.Love pass short right to J.Jacobs for ${i % 9} yards.`, shortText: "Jordan Love short pass", wallclock: ago(3000 - i), period: { number: 2 }, clock: { displayValue: "5:00" }, awayScore: 0, homeScore: 0, team: { $ref: "x/teams/9?a" }, ...more });
  const plays = Array.from({ length: 79 }, (_, i) => pass(i + 1)), status = { type: { state: "in", name: "STATUS_IN_PROGRESS", shortDetail: "5:00 - 2nd" } };
  plays[70] = pass(71, { text: "D.Swift left end for 45 yards, TOUCHDOWN.", shortText: "D'Andre Swift 45 Yd Rush", scoringPlay: true, homeScore: 7 }); for (let i = 71; i < 79; i++) plays[i].homeScore = 7;
  const goals = [];
  await page.route(ESPN, async r => {
    const u = new URL(r.request().url()); asked.push(u.pathname);
    if (/football\/leagues\/nfl\/events\/77\/.*\/plays/.test(u.pathname)) { const p = Number(u.searchParams.get("page")); return r.fulfill({ json: { count: plays.length, pageCount: Math.ceil(plays.length / 40), items: plays.slice((p - 1) * 40, p * 40) }, headers }); }
    if (u.pathname.endsWith("football/nfl/scoreboard")) return r.fulfill({ json: { events: [{ id: "77", date: ago(5000), status, season: { type: 2 }, competitions: [{ situation: { lastPlay: { id: plays.at(-1).id, text: plays.at(-1).text } }, competitors: [team("3", "CHI", "home", "7"), team("9", "GB", "away", "0")] }] }] }, headers });
    if (u.pathname.endsWith("soccer/eng.1/scoreboard")) return r.fulfill({ json: { events: [{ id: "88", date: ago(5000), status, competitions: [{ details: goals, competitors: [team("1", "ARS", "home", "0"), team("2", "CHE", "away", "0")] }] }] }, headers });
    return r.fulfill({ status: 404, body: "{}", headers });
  });
  await page.goto(url);
  const bell = page.locator("#alertsButton"), panel = page.locator("#alertsPanel"), alerts = page.locator("#alertStack .alert"), pick = k => panel.locator(`[data-al="${k}"]`);
  await page.waitForTimeout(500); assert.ok(!asked.some(a => /\/plays/.test(a)), "nothing is read until a league is picked"); assert.ok(await panel.isHidden());
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector("header").scrollWidth <= innerWidth), "header fits at " + width);
  await bell.click(); assert.match(await panel.innerText(), /Pick a league/);
  await pick("nfl").click(); await pick("eng.1").click();
  await panel.getByText("Watching 2 live games.").waitFor();
  assert.equal(await pick("nfl").getAttribute("aria-pressed"), "true"); assert.equal(await alerts.count(), 0, "old plays make no banner");
  assert.match(await panel.locator(".alList").innerText(), /45-YD TOUCHDOWN/, "but are listed");
  const box = await panel.boundingBox(); assert.ok(box.x >= 0 && box.x + box.width <= width && box.y + box.height <= 844);
  if (out) await page.screenshot({ path: `${out}/alerts-panel-${width}.png` });
  await page.keyboard.press("Escape"); assert.ok(await panel.isHidden());
  // An ordinary play fills the page, then a touchdown and an interception land on the next one. A goal goes in too.
  const now = more => ({ homeScore: 7, awayScore: 0, wallclock: new Date().toISOString(), ...more });
  plays.push(pass(80, now()), pass(81, now({ text: "J.Love pass deep right to M.Golden for 22 yards, TOUCHDOWN.", shortText: "Matthew Golden 22 Yd pass from Jordan Love", scoringPlay: true, awayScore: 7 })), pass(82, now({ awayScore: 7, text: "C.Williams pass deep left INTERCEPTED by X.McKinney at GB 20.", shortText: "Xavier McKinney Interception" })));
  goals.push({ scoringPlay: true, team: { id: "2" }, clock: { displayValue: "44'" }, athletesInvolved: [{ displayName: "Cole <b>Palmer" }] });
  await page.evaluate(() => Alerts.check()); await alerts.nth(2).waitFor();
  const text = (await page.locator("#alertStack").innerText()).replace(/\s+/g, " ");
  for (const t of ["22-YD TOUCHDOWN", "INTERCEPTION", "GB 7, CHI 7", "Q2 5:00", "Cole <b>Palmer (CHE)", "CHE 1, ARS 0"]) assert.ok(text.includes(t), t + " in " + text);
  assert.equal(await bell.getAttribute("data-count"), "3");
  for (const b of await alerts.all()) { const at = await b.boundingBox(); assert.ok(at.x >= 0 && at.x + at.width <= width); }
  if (out) { await page.waitForTimeout(300); await page.screenshot({ path: `${out}/alerts-banner-${width}.png` }); }
  await page.evaluate(() => Alerts.check()); await page.waitForTimeout(400); assert.equal(await alerts.count(), 3, "no play is announced twice");
  await alerts.first().locator(".alClose").click(); assert.equal(await alerts.count(), 2);
  await page.mouse.move(5, 800); await page.waitForTimeout(12500); assert.equal(await alerts.count(), 0, "banners leave by themselves");
  // The choice survives a refresh, and old plays stay quiet.
  await page.reload(); await page.waitForTimeout(1500); assert.ok(await bell.evaluate(b => b.classList.contains("on"))); assert.equal(await alerts.count(), 0);
  await bell.click(); await panel.locator(".alList .alOpen").first().waitFor(); await pick("nfl").click(); await pick("eng.1").click(); await page.reload();
  asked.length = 0; await page.waitForTimeout(500); assert.ok(!asked.some(a => /\/plays|eng\.1/.test(a)), "off means off");
  await page.close(); console.log(width, "holds");
}
if (process.env.LIVE) {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  page.on("pageerror", e => errors.push("live: " + e.message)); await page.route(ESPN, real); await page.goto(url);
  await page.locator("#alertsButton").click(); for (const k of ["nfl", "nba", "nhl", "cfb", "cbb", "eng.1", "usa.1"]) await page.locator(`#alertsPanel [data-al="${k}"]`).click();
  await page.waitForFunction(() => !/Checking/.test(document.querySelector("#alertsPanel .alNote").textContent), null, { timeout: 60000 }); await page.waitForTimeout(3000);
  console.log((await page.locator("#alertsPanel").innerText()).replace(/\s+/g, " ")); if (out) await page.screenshot({ path: `${out}/alerts-live.png` });
  const end = Date.now() + Number(process.env.LIVE) * 1000, told = new Set(); await page.keyboard.press("Escape");
  while (Date.now() < end) { for (const t of await page.locator("#alertStack .alert").allInnerTexts()) if (!told.has(t)) { told.add(t); console.log(new Date().toISOString(), t.replace(/\s+/g, " ")); if (out) await page.screenshot({ path: `${out}/alerts-real.png` }); } await page.waitForTimeout(3000); }
  await page.locator("#alertsButton").click(); const first = page.locator("#alertsPanel .alList .alOpen").first();
  if (await first.count()) { await first.click(); await page.waitForFunction(() => state.view === "explorer", null, { timeout: 30000 }); await page.waitForTimeout(2500); console.log("opens", await page.evaluate(() => location.hash)); if (out) await page.screenshot({ path: `${out}/alerts-open.png` }); }
}
await browser.close(); assert.deepEqual(errors, []); console.log("the alerts hold");
