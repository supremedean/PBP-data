// An old copy of the page script meets newer files: the page must fetch the new script and recover by itself.
// Run on a served copy of the site: node nba/tests/stale.mjs http://localhost:8123/index.html
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), url = process.argv[2], browser = await chromium.launch();
const open = async broken => {
  const page = await browser.newPage(); let loads = 0;
  // The "old" script can't read basketball events. `broken` says for how many loads it is served.
  await page.route("**/sim-page.js", async route => { const r = await route.fetch(), text = await r.text(), old = route.request().resourceType() === "script" && loads++ < broken; await route.fulfill({ response: r, body: old ? text.replace("function hoopPlays(sim, codes, kinds) {", "function hoopPlays(sim, codes, kinds) { throw new TypeError('sim[k] is not iterable');") : text }); });
  await page.goto(url + "#sim/nba/2027-01-09"); await page.locator("[data-game^=nba-]").first().click(); await page.locator("[data-tab=replay]").click();
  return [page, () => loads];
};
{ const [page, loads] = await open(1); await page.waitForSelector("[data-live=field] svg .wood"); assert.equal(loads(), 2); assert.match(page.url(), /\/replay$/); }
{ const [page, loads] = await open(9); await page.waitForSelector("text=The site may have been updated"); await page.waitForTimeout(500); assert.equal(loads(), 2); }
console.log("an out-of-date page recovers once and never loops"); await browser.close();
