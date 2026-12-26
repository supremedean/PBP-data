// Checks the Player Props tab's NFL projections in a browser, on phone and desktop widths. Needs Playwright.
// Serve two copies of the site, one with simulated games in data/sim and one without data/sim/index.json, then run:
// node sim/tests/props-phone.mjs http://localhost:8123/site/ http://localhost:8123/site_old/ [folder for screenshots]
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), [, , site, plain, shots] = process.argv;
const browser = await chromium.launch();
// Phones keep the league behind the Filters button.
async function league(page, lg = "nfl") { const b = page.locator("#researchView .ppMoreFilters"), phone = await b.isVisible(); if (phone) await b.click(); await page.selectOption("[data-pp=lg]", lg); if (phone) await page.locator("#researchView .sheetOnly[data-filters]").click(); }
async function open(url, width, before) {
  const page = await (await browser.newContext({ viewport: { width, height: 820 }, hasTouch: width < 800, isMobile: width < 800, deviceScaleFactor: 2 })).newPage(), errors = [];
  page.on("pageerror", e => errors.push(e.message));
  // Only the site itself, so ESPN's live lines cannot change the result.
  await page.route(u => u.host !== new URL(url).host, r => r.abort());
  await before?.(page);
  await page.goto(url + "#props"); await page.waitForSelector("[data-pp=lg]", { state: "attached" });
  await league(page); await page.waitForSelector(".ppRow[data-open]", { timeout: 30000 });
  const text = async s => (await page.locator(s).first().innerText());
  const fits = async name => assert.deepEqual(await page.evaluate(wide => [[...document.querySelectorAll("#researchView > *")].some(e => e.getBoundingClientRect().right > wide + 1 && !e.matches(".ppTabs")) ? "runs off the screen" : "", ...[...document.querySelectorAll("#researchView button")].filter(b => b.offsetParent && b.getBoundingClientRect().height < 43).map(b => "small button: " + b.textContent)].filter(Boolean), width), [], `${name} at ${width}px`);
  const rows = () => page.locator(".ppRow[data-open]").evaluateAll(l => l.map(r => [r.dataset.open, r.innerText]));
  return { page, errors, text, fits, rows, shot: name => shots && page.screenshot({ path: `${shots}/${name}-${width}.png` }) };
}
for (const width of [320, 390, 1200]) {
  const { page, errors, text, fits, shot } = await open(site, width);
  assert.match(await text("#researchView"), /simulations of each game/); await fits("board"); await shot("board");
  await page.locator(".ppRow[data-open]").first().click(); await page.waitForSelector(".ppTop");
  assert.match(await text("#researchView"), /simulated games, run/); assert.match(await text(".ppHow"), /Middle half of results/); await fits("detail"); await shot("detail");
  // A typed line changes the chance.
  const old = await text(".ppBig > div:nth-child(3) strong"); await page.fill("#ppLine", "1"); await page.locator("#ppLine").blur(); await page.waitForFunction(o => document.querySelector(".ppBig > div:nth-child(3) strong").textContent !== o, old);
  // Tapped at its place on the screen: at 320 pixels the site's tab bar widens the page, which confuses Playwright's own scrolling.
  await page.locator("[data-sim]").evaluate(b => { b.scrollIntoView({ block: "center", behavior: "instant" }); const r = b.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2; if (document.elementFromPoint(x, y) !== b) throw new Error("the button is covered"); b.click(); }); await page.waitForSelector("#simView [data-chart=player] svg");
  await page.goBack(); await page.waitForSelector(".ppTop"); await page.locator(".ppBack").click();
  await page.locator(".ppTabs [data-tab=record]").click(); assert.match(await text("#researchView"), /Does the simulator work/); await fits("record"); await shot("record");
  await league(page, "nba"); assert.match(await text("#researchView"), /Does the model work/);
  await page.locator(".ppTabs [data-tab=board]").click(); assert.doesNotMatch(await text("#researchView"), /simulat/i);
  assert.deepEqual(errors, []); console.log(`${width}px: simulated games work`);
}
{ // One game missing, one file broken: those two use the older model and the rest do not.
  const { page, errors, rows } = await open(site, 390, async p => { let n = 0; await p.route(/data\/sim\/20.*\.json/, r => n++ === 0 ? r.fulfill({ status: 404, body: "" }) : n === 2 ? r.fulfill({ body: "{oops" }) : r.continue()); });
  for (let i = 0; i < 20 && await page.locator("[data-more]").count(); i++) await page.locator("[data-more]").click();
  const all = await rows(), old = new Set(all.filter(r => /season average/.test(r[1])).map(r => r[0].split("|")[0])), games = new Set(all.map(r => r[0].split("|")[0]));
  assert.equal(old.size, 2); assert.ok(games.size > 10); assert.deepEqual(errors, []); console.log("two broken games: only they fall back");
}
{ // A line that moved after the run is marked, and a newer line in the simulation replaces the saved one.
  const change = updated => p => p.route(/data\/props\.json/, async r => { const d = await (await r.fetch()).json(); d.updated = updated; for (const g of Object.values(d.games)) for (const l of g.lines) if (l.line !== null) l.line += 1; return r.fulfill({ json: d }); });
  const later = await open(site, 390, change("2100-01-01T00:00:00Z")), sooner = await open(site, 390, change("2000-01-01T00:00:00Z"));
  assert.match(await later.text(".ppList"), /· was \d/); assert.doesNotMatch(await sooner.text(".ppList"), /· was \d/);
  assert.deepEqual([...later.errors, ...sooner.errors], []); console.log("moved lines: the newer one is used, and later moves are marked");
}
{ // Files over 36 hours old: the older model everywhere.
  const { errors, text } = await open(site, 390, p => p.route(/data\/sim\/20.*\.json/, async r => { const d = await (await r.fetch()).json(); d.meta.as_of = new Date(Math.min(Date.now(), Date.parse(d.meta.kickoff)) - 37 * 36e5).toISOString(); return r.fulfill({ json: d }); }));
  assert.match(await text("#researchView"), /season averages/); assert.deepEqual(errors, []); console.log("old simulations: older model everywhere");
}
{ // Nothing published: the tab is what it was.
  const { errors, text, shot } = await open(plain, 390);
  assert.match(await text("#researchView"), /season averages/); await shot("fallback"); assert.deepEqual(errors, []); console.log("no simulations: older model everywhere");
}
{ // A shared link opens straight on the player.
  const page = await (await browser.newContext()).newPage(); await page.route(u => u.host !== new URL(site).host, r => r.abort());
  await page.goto(site + "#props"); await page.waitForSelector("[data-pp=lg]", { state: "attached" }); await league(page); await page.waitForSelector(".ppRow[data-open]");
  await page.locator(".ppRow[data-open]").first().click(); await page.waitForSelector(".ppTop"); const url = page.url(), was = await page.locator(".ppBig").innerText();
  const again = await page.context().newPage(); await again.route(u => u.host !== new URL(site).host, r => r.abort()); await again.goto(url); await again.waitForSelector(".ppBig"); assert.equal(await again.locator(".ppBig").innerText(), was); console.log("shared link works");
}
await browser.close();
