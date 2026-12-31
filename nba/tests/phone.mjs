// Taps through every NBA view of the Simulator tab on phone-sized screens. Needs Playwright and a served copy of the site.
// Run: python -m nba.sample, copy nba/cache/sample to data/sim-nba of the copy, then node nba/tests/phone.mjs http://localhost:8123/index.html
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), url = process.argv[2], browser = await chromium.launch();
await Promise.all([320, 390].map(async width => {
  const page = await (await browser.newContext({ viewport: { width, height: 780 }, hasTouch: true, isMobile: true })).newPage(), errors = [], tap = s => page.locator(".sim " + s).first().tap();
  page.on("pageerror", e => errors.push(e.message));
  const fits = async name => assert.deepEqual(await page.evaluate(() => {
    const out = [];
    if (document.documentElement.scrollWidth > innerWidth) out.push("page scrolls sideways");
    for (const s of document.querySelectorAll(".sim svg:not(.has)")) { const a = s.getBoundingClientRect(); for (const t of s.querySelectorAll("text")) { const b = t.getBoundingClientRect(); if (b.left < a.left - 1.5 || b.right > a.right + 1.5) out.push("cut off: " + t.textContent); } }
    for (const b of document.querySelectorAll(".sim button,.sim select")) if (b.getBoundingClientRect().height < 43) out.push("small button: " + b.textContent);
    if (/NaN|undefined|null/.test(document.querySelector(".sim").innerText)) out.push("broken text");
    return out;
  }), [], `${name} at ${width}px`);
  await page.goto(url + "#sim"); await page.waitForSelector(".sim [data-league=nba]");
  await tap("[data-league=nba]"); await page.waitForSelector(".sim [data-league=nba][aria-pressed=true]");
  assert.equal(new URL(page.url()).hash, "#sim/nba");
  await tap("[data-slot='2027-01-09']"); await page.waitForSelector(".sim [data-game^=nba-]"); await fits("games");   // the made-up games' own day
  await tap("[data-game^=nba-]"); await page.waitForSelector(".sim [data-chart=joint] svg"); await fits("game");
  await tap('[data-run="1"]'); await page.waitForSelector(".sim [data-live=field] svg"); assert.match(await page.locator("[data-live=score]").innerText(), /Final/); await fits("your own game");
  assert.match(await page.locator(".sim .smRun").evaluate(e => e.parentElement.innerText), /won, \d+–\d+/); assert.doesNotMatch(await page.locator("#simView").innerText(), /kickoff|snap|weather/i);
  await tap("[data-play]"); await page.waitForFunction(() => +document.querySelector("[data-seek]").value > 1); await tap("[data-play]"); await fits("watching your own game");
  await tap('[data-run="1000"]'); await page.waitForSelector(".sim [data-chart=mine] svg"); await fits("your 1,000 games"); await tap("[data-tab=game]");
  await tap("[data-tab=box]"); await page.waitForSelector(".sim [data-player]"); await fits("box"); await tap("[data-mode=range]"); await fits("ranges");
  await tap("[data-player]"); await page.waitForSelector(".sim [data-chart=player] svg"); await fits("player");
  for (const s of await page.locator(".sim [data-pick]").evaluateAll(l => l.map(b => b.dataset.pick))) { await tap(`[data-pick="${s}"]`); await page.waitForSelector(`.sim [data-pick="${s}"][aria-pressed=true]`); await fits("player " + s); }
  await tap("[data-back]"); await tap("[data-tab=why]"); await page.waitForSelector(".sim [data-chart=why] svg"); await fits("why");
  await tap("[data-tab=replay]"); await page.waitForSelector(".sim [data-live=field] svg"); await fits("replay");
  await tap("[data-feature=upset]"); await page.waitForSelector(".sim [data-feature=upset][aria-pressed=true]"); await page.selectOption("[data-speed]", "4");
  await tap("[data-play]"); await page.waitForFunction(() => +document.querySelector("[data-seek]").value > 4); await tap("[data-play]"); await fits("replay playing");
  await tap('[data-go="drive1"]'); await tap("[data-drive] >> nth=9"); await fits("replay mid-game");
  await page.locator("[data-seek]").evaluate(e => { e.value = e.max; e.dispatchEvent(new Event("input", { bubbles: true })); }); assert.match(await page.locator("[data-live=score]").innerText(), /Final/); await fits("replay end");
  await tap("[data-random]"); await page.waitForSelector(".sim [data-random][aria-pressed=true]");
  // Build a Line, on the made-up league: rule the best player out, give another more minutes, set the game lines, and come back to it.
  await page.goto("about:blank"); await page.goto(url + "#sim/nba/whatif/BBB/AAA"); const ran = () => page.waitForFunction(() => document.querySelector(".wiProps") && !/Simulating/.test(document.querySelector("[data-wi=go]").textContent)); await ran(); await fits("build a line");
  await tap("[data-wi-fold=AAA] summary"); await page.selectOption('[data-wi=player][data-id="100"]', "out"); await page.fill('[data-wi=dial][data-id="101"]', "40"); await page.selectOption("[data-wi=lines]", "own"); await page.fill("[data-wi=by]", "7"); await page.locator("[data-wi=by]").blur();
  await tap("[data-wi=go]"); await page.waitForSelector(".wiProps th:nth-child(4)"); await ran(); assert.match(await page.locator("[data-part=lines]").innerText(), /7[^]*Player 1-0 is out/); assert.match(await page.locator(".wiProps").innerText(), /Player 1-0[^]*Now out/); await fits("your own line");
  for (const s of ["PRA", "S+B"]) { await tap(`[data-wi=stat][data-v="${s}"]`); await fits("your own " + s); }
  await tap("[data-wi=reset]"); assert.equal(await page.locator(".wiProps th:nth-child(4)").count(), 0); await tap("[data-wi=field][data-v='1']"); await page.waitForFunction(() => /neutral/.test(location.hash)); await ran();
  // The Board, the leaders and the record sit behind the site's own navigation, so open them by address. A changed address alone doesn't move an open page, so load it afresh.
  await page.goto("about:blank"); await page.goto(url + "#sim/nba/plays/2027-01-09"); await page.waitForSelector(".sim .smLeaders"); await fits("leaders");
  await page.goto("about:blank"); await page.goto(url + "#sim/nba/record/accuracy"); await page.waitForSelector(".sim [data-chart=calibration] svg"); await fits("track record");
  await tap("[data-league=nfl]"); await page.waitForFunction(() => location.hash === "#sim/record/accuracy"); await page.waitForSelector(".sim [data-chart=calibration] svg"); await fits("NFL record");
  await page.goBack(); await page.waitForFunction(() => location.hash === "#sim/nba/record/accuracy"); await page.waitForSelector(".sim [data-league=nba][aria-pressed=true]");
  assert.deepEqual(errors, []); console.log(`${width}px: every NBA view works`);
}));
await browser.close();
