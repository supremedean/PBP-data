// Taps through every simulator view on a phone-sized screen. Needs Playwright.
// Run: python -m sim.export.sample && python -m sim.export.preview && node sim/tests/phone.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), page_ = process.argv[2] || new URL("../cache/preview.html", import.meta.url).href;
const browser = await chromium.launch();
for (const width of [320, 390]) {
  const page = await (await browser.newContext({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true })).newPage(), errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const tap = s => page.locator(s).first().tap(), text = s => page.locator(s).first().innerText();
  // Nothing may be wider than the screen, and every chart label must sit inside its chart.
  const fits = async name => {
    const bad = await page.evaluate(() => {
      const out = []; if (document.documentElement.scrollWidth > innerWidth) out.push("page scrolls sideways");
      for (const s of document.querySelectorAll(".sim svg:not(.has)")) { const a = s.getBoundingClientRect(); if (a.width < 200) out.push("tiny chart"); for (const t of s.querySelectorAll("text")) { const b = t.getBoundingClientRect(); if (b.left < a.left - 1.5 || b.right > a.right + 1.5) out.push("cut off: " + t.textContent); if (parseFloat(getComputedStyle(t).fontSize) < 11) out.push("small text"); } }
      for (const b of document.querySelectorAll(".sim button,.sim select")) if (b.getBoundingClientRect().height < 43) out.push("small button: " + b.textContent);
      return out;
    });
    assert.deepEqual(bad, [], `${name} at ${width}px`);
  };
  await page.goto(page_); await page.waitForSelector("[data-game]"); await fits("games");
  await tap("[data-game]"); await page.waitForSelector("[data-chart=joint] svg"); await fits("game");
  await tap("[data-chart=margin] .hit:nth-of-type(8)"); assert.match(await text("#smTip"), /%/);
  await tap("[data-fold=margin] summary"); assert.ok(await page.locator("[data-table=margin] tr").count() > 8);
  // Your own run: one game, another one, then a thousand. The numbers change and the replay works on them.
  await tap(".smGo"); await page.waitForSelector("[data-live=field] svg"); await fits("your run"); assert.match(await text("[data-live=score]"), /Final/); assert.match(await text(".smCard h2"), /\d+–\d+/);
  await tap("[data-play]"); await page.waitForFunction(() => { const v = +document.querySelector("[data-seek]").value; return v > 1 && v < 60; }); await tap("[data-play]"); await fits("your run midway");
  await tap(".smRun [data-run='1']"); await page.waitForFunction(() => /Your 2 single games/.test(document.querySelector(".sim").textContent)); await fits("second run");
  await tap("[data-run='1000']"); await page.waitForSelector("[data-chart=mine] svg", { timeout: 60000 }); await fits("a thousand runs");
  assert.equal(await page.locator("[data-run]:disabled").count(), 0);
  await tap("[data-tab=box]"); await fits("box score");
  const median = await text(".smBox td:nth-child(4)"); await tap("[data-mode=range]"); assert.match(await text(".smBox td:nth-child(4)"), /\d–\d/); assert.notEqual(median, await text(".smBox td:nth-child(4)")); await fits("ranges");
  await tap("[data-stat=RECY]"); await page.waitForSelector("[data-chart=player] svg"); await fits("player");
  const over = await text(".smTiles div:nth-child(2) strong"); await page.fill("#smLine", "5"); await page.locator("#smLine").blur(); await page.waitForFunction(o => document.querySelector(".smTiles div:nth-child(2) strong").textContent !== o, over);
  for (const s of await page.locator("[data-pick]").evaluateAll(l => l.map(b => b.dataset.pick))) { await tap(`[data-pick=${s}]`); await page.waitForSelector(`[data-pick=${s}][aria-pressed=true]`); await fits("player " + s); }
  await tap("[data-back]"); await tap("[data-tab=why]"); await page.waitForSelector("[data-chart=why] svg"); await fits("why");
  await page.selectOption("[data-target]", "total"); await fits("why total");
  await tap("[data-tab=replay]"); await page.waitForSelector("[data-live=field] svg"); await fits("replay");
  for (const f of ["upset", "shootout", "blowout"]) { await tap(`[data-feature=${f}]`); await page.waitForSelector(`[data-feature=${f}][aria-pressed=true]`); }
  await page.selectOption("[data-speed]", "4"); await tap("[data-play]"); await page.waitForFunction(() => +document.querySelector("[data-seek]").value > 3); await tap("[data-play]"); assert.equal(await text("[data-play]"), "Play");
  // Stepping onto a score plays its animation, and dragging to the same play does not.
  const seek = n => page.locator("[data-seek]").evaluate((e, n) => { e.value = n; e.dispatchEvent(new Event("input", { bubbles: true })); }, n), last = +await page.locator("[data-seek]").getAttribute("max");
  const banner = () => page.locator(".smBanner").count(); let scored = 0;
  await seek(0);
  for (let i = 1; i < last && !scored; i++) { await page.locator("[data-go='1']").evaluate(e => e.click()); if (await banner()) scored = i; }
  assert.ok(scored, "no score animation"); await page.waitForTimeout(1000); await fits("score");
  await seek(scored - 1); assert.equal(await banner(), 0); await seek(scored); assert.equal(await banner(), 0);
  await tap("[data-drive] >> nth=5"); await fits("replay mid-game");
  await page.locator("[data-seek]").evaluate(e => { e.value = e.max; e.dispatchEvent(new Event("input", { bubbles: true })); }); assert.match(await text("[data-live=score]"), /Final/); await fits("replay end");
  await tap("[data-random]"); await page.waitForSelector("[data-random][aria-pressed=true]");
  // The Board and the leaders sit behind the site's own navigation, so go by address, as its links do.
  await page.evaluate(() => { location.hash = "sim/plays"; }); await page.waitForSelector("[data-preset=all]"); await tap("[data-preset=all]"); await page.waitForSelector("[data-preset=all][aria-pressed=true]"); await fits("board");
  await tap("[data-top=lists]"); await page.waitForSelector(".smLeaders"); await fits("leaders");
  await tap(".smLeaders [data-player]"); await page.waitForSelector("[data-chart=player] svg"); await page.goBack(); await page.waitForSelector(".smLeaders");
  await page.evaluate(() => { location.hash = "sim/record/accuracy"; }); await page.waitForSelector("[data-chart=calibration] svg"); await fits("track record");
  await page.selectOption("[data-record]", "RECY"); await fits("one stat");
  await page.goBack(); await page.goBack(); await page.goBack(); await page.waitForSelector("[data-tab]");
  assert.deepEqual(errors, []);
  console.log(`${width}px: every view works`);
}
await browser.close();
