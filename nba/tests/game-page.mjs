// Opens the page of an upcoming NBA game in a real browser and checks the simulator sections. By hand, on a served copy of the site:
//   node nba/tests/game-page.mjs http://localhost:8123/index.html [folder for screenshots]
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), [url, shots] = process.argv.slice(2), browser = await chromium.launch();
const get = async f => (await fetch(new URL("data/sim-nba/" + f, url))).json(), row = (await get("index.json")).games.find(g => !g.lineups), market = (await get(row.file)).meta.market;
const summary = { pickcenter: [{ provider: { name: "DraftKings" }, details: `${row.home.abbr} -${market.home_by}`, spread: -market.home_by, overUnder: market.total, overOdds: -110, underOdds: -110, awayTeamOdds: { favorite: market.home_by < 0, moneyLine: 190, spreadOdds: -110 }, homeTeamOdds: { favorite: market.home_by >= 0, moneyLine: -230, spreadOdds: -110 } }] };
for (const [name, width] of [["small", 320], ["phone", 390], ["desktop", 1280]]) {
  const page = await browser.newPage({ viewport: { width, height: 844 }, deviceScaleFactor: 2 }), errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route(u => u.hostname !== new URL(url).hostname, r => r.request().url().includes("summary?event=" + row.espn) ? r.fulfill({ json: summary, headers: { "access-control-allow-origin": "*" } }) : r.abort());
  await page.goto(url);
  const open = hours => page.evaluate(([id, hours]) => previewGame("nba", { ...pfSchedule("nba").find(g => String(g.id) === id), startUtc: new Date(Date.now() + hours * 36e5).toISOString() }), [String(row.espn), hours]);
  await open(5);
  const odds = page.locator("section:has(.smOdds)"), night = page.locator("section:has(.smNight:not(.smFirsts))"), firsts = page.locator("#previewView section:has(.smFirsts)");
  await page.waitForFunction(() => /odds read/.test(previewView.textContent));
  await odds.locator(".smAgainst summary").click();
  assert.equal(await odds.locator("tbody tr").count(), 6); assert.match(await odds.innerText(), /Warning: bets like these have lost money/); assert.match(await odds.innerText(), /Bet at/);
  assert.equal(await night.locator("tbody tr").count(), 18); assert.match(await night.innerText(), /lineups aren't announced yet/);
  assert.deepEqual(await page.evaluate(() => [document.documentElement.scrollWidth <= innerWidth, [...document.querySelectorAll(":is(.smOdds,.smNight) :is(th,td)")].filter(c => c.scrollWidth > c.clientWidth + 1).map(c => c.textContent)]), [true, []], name);
  assert.match(await firsts.innerText(), /Starters aren't confirmed yet/); assert.ok(await firsts.locator("tbody tr").count() >= 10);
  if (shots) for (const [k, box] of [["odds", odds], ["players", night], ["firsts", firsts]]) await box.screenshot({ path: `${shots}/${k}-${name}.png` });
  await page.locator("#previewView [data-gt=props]").click();
  const player = night.locator(".pvPlayer").first(), who = await player.innerText();
  await player.click(); await page.waitForFunction(who => simView.innerText.includes(who), who); assert.match(page.url(), new RegExp(`#sim/${row.game}/player/`));
  await page.goBack(); await page.locator("#previewView [data-gt=summary]").click(); await odds.locator(".smOurs").click(); await page.waitForSelector(".sim .smHead"); assert.match(page.url(), new RegExp("#sim/" + row.game));
  await open(-1); await page.waitForTimeout(400); assert.equal(await odds.count() + await night.count() + await firsts.count(), 0); assert.deepEqual(errors, []);
  await page.close();
}
console.log("the NBA game page works at 320, 390 and 1280 px"); await browser.close();
