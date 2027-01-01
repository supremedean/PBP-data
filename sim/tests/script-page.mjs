// The Game script page in a real browser, at desktop and phone widths, light and dark. By hand, on a served copy of the site:
//   python3 -m http.server 8123 &   then   node sim/tests/script-page.mjs http://localhost:8123/index.html
// It needs at least one upcoming game in data/sim or data/sim-nba that can be replayed. Add a folder as the last argument to keep screenshots.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), url = process.argv[2], shots = process.argv[3], browser = await chromium.launch();
let did = 0;
for (const [width, dark] of [[1440, false], [390, false], [390, true], [320, false]]) for (const league of ["nfl", "nba"]) {
  const page = await browser.newPage({ viewport: { width, height: 844 } }), errors = [];
  page.on("pageerror", e => errors.push(String(e)));
  await page.route(/espn\.com|open-meteo|workers\.dev/, r => r.abort());
  await page.goto("about:blank"); await page.goto(url + (league === "nba" ? "#sim/nba/script" : "#sim/script"));
  if (dark) await page.evaluate(() => document.documentElement.classList.add("afterDark"));
  // "Loading" and "Playing" are notes too, so wait until neither is showing. Over a network the loading takes a while.
  await page.waitForFunction(() => document.querySelector("[data-script]")?.children.length && !document.querySelector("[data-script] .gsBusy"), null, { timeout: 120000 });
  if (!await page.$(".gsMoves")) { console.log(`${league} ${width}: nothing to play, skipped`); await page.close(); continue; }
  const tag = `${league} at ${width}${dark ? " dark" : ""}`, text = sel => page.$eval(sel, n => n.innerText);
  // The Bet desk section shows it as the open half, and the page opened on a game without picks.
  assert.equal(await text("#deskBar [aria-pressed=true]"), "Game script", tag);
  assert.match(await text(".gsScript"), /Nothing picked yet/, tag);
  const rows = await page.$$eval(".gsTable tbody tr", l => l.length); assert.ok(rows > 5, tag + ": player lines");
  // Pick a game result, then a player line. The address keeps both, and the numbers move.
  assert.ok(await page.$$eval(".gsStories button", l => l.length) >= 3, tag + ": stories to start from");
  await page.click(".gsStories button"); await page.waitForSelector(".gsLegs li");
  assert.equal(await page.$eval(".gsStories button", b => b.getAttribute("aria-pressed")), "true", tag);
  assert.match(await page.evaluate(() => location.hash), /script\/[^/]+\/[a-z]\.[a-z]+$/, tag);
  assert.match(await text(".gsTogether"), /fair price/, tag);
  // The stories sit side by side as columns, moves are shaded, and the full list is folded away until asked for.
  assert.ok(await page.$$eval(".gsGrid td.moved", l => l.length) > 0, tag + ": something moves");
  assert.equal(await page.$$eval(".gsGrid thead th.me", l => l.length), 1, tag + ": the picked story's column is marked");
  assert.equal(await page.$eval("[data-gs-all]", d => d.open), false, tag + ": the long list is folded");
  await page.click(".gsGrid tr:has(td.me.moved) .gsAdd button"); await page.waitForFunction(() => document.querySelectorAll(".gsLegs li:not(.clear)").length === 2);
  await page.click("[data-gs-all] > summary"); await page.waitForSelector(".gsMoves .gsTable tr.moved");
  assert.match(await text(".gsTogether"), /If you multiply the picks/, tag);
  assert.match(await text(".gsGrid thead th.me"), /Your script/i, tag + ": two picks get a column of their own");
  assert.ok(await page.$(".gsMoves .gsTable tr.mine"), tag + ": the picked line is marked");
  // The other side of the same line replaces it rather than joining it.
  await page.click(".gsMoves .gsTable tr.mine .gsAdd button[aria-pressed=false]"); await page.waitForFunction(() => document.querySelectorAll(".gsLegs li:not(.clear)").length === 2);
  assert.equal(await page.$eval("[data-gs-all]", d => d.open), true, tag + ": the list stays open once opened");
  // The books' prices arrive after the page. When they do, the card says what it is and never calls anything a pick to make.
  const offers = await page.waitForSelector(".gsOffers", { timeout: 8000 }).catch(() => null);
  if (offers) assert.match(await text(".gsOffers"), /not a list of picks/, tag); else console.log(`${tag}: no price file, so no prices card`);
  assert.ok(await page.$("[data-gs-copy]"), tag + ": a summary to copy");
  // A price is judged against the model, and never called a pick or a lock.
  await page.fill("#gsPrice", "+900"); assert.match(await text("#gsVerdict"), /break even/, tag);
  await page.fill("#gsPrice", "junk"); assert.match(await text("#gsVerdict"), /American odds/, tag);
  assert.doesNotMatch(await text("[data-script]"), /\b(best bet|lock|guaranteed|pick of the day)\b/i, tag);
  // A shared address opens the same script, and nothing is wider than the screen.
  const hash = await page.evaluate(() => location.hash), legs = await page.$$eval(".gsLegs li:not(.clear) span", l => l.map(n => n.textContent));
  if (shots) await page.screenshot({ path: `${shots}/${league}-${width}${dark ? "-dark" : ""}.png`, fullPage: true });
  await page.goto("about:blank"); await page.goto(url + hash); await page.waitForSelector(".gsLegs li");
  await page.waitForFunction(() => !document.querySelector("[data-gs-run] progress"), null, { timeout: 90000 });
  assert.deepEqual(await page.$$eval(".gsLegs li:not(.clear) span", l => l.map(n => n.textContent)), legs, tag + ": shared address");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), tag + ": no sideways scroll");
  const small = await page.$$eval("[data-script] button", l => l.filter(b => b.offsetParent && (b.offsetHeight < 36 || b.offsetWidth < 36)).map(b => b.textContent.trim().slice(0, 20)));
  assert.deepEqual(small, [], tag + ": every button is big enough to tap");
  // Clearing goes back to the plain list, and another game starts clean.
  await page.click("[data-gs-clear]"); assert.match(await text(".gsScript"), /Nothing picked yet/, tag);
  if (await page.$$eval("[data-gs-game]", l => l.length) > 1) { await page.click("[data-gs-game][aria-pressed=false]"); await page.waitForFunction(() => !document.querySelector("[data-gs-run] p") && document.querySelector(".gsMoves"), null, { timeout: 90000 }); assert.equal(await page.$(".gsLegs"), null, tag); }
  assert.deepEqual(errors, [], tag);
  console.log(`${tag}: ok, ${rows} lines`); did++;
  await page.close();
}
// The work page has no betting pages, so no Game script.
const work = await browser.newPage(); await work.route(/espn\.com/, r => r.abort());
await work.goto(url.replace("index.html", "work.html")); await work.waitForTimeout(1500);
assert.equal(await work.evaluate(() => typeof ScriptPage), "undefined", "work.html loads no Game script");
await browser.close();
assert.ok(did > 0, "no league had a game to play");
console.log("Game script page: all checks passed");
