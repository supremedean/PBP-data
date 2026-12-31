// Opens the live site at phone width and looks for what a visitor would see broken. Run: node checks/site.mjs [address]
// Fails on a script error, a file of ours that doesn't load, a view that stays empty, or a page wider than the screen.
// What other sites (ESPN and the like) do is left out: it isn't ours to fix and would cry wolf.
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const site = process.argv[2] || "https://supremedean.github.io/PBP-data/", origin = new URL(site).origin;
const VIEWS = ["", "#sim", "#sim/plays", "#sim/record", "#sim/nba", "#sim/nba/plays", "#sim/nba/record", "#tennis", "#research", "work.html", "phone.html"];
const browser = await chromium.launch(process.env.PROXY ? { proxy: { server: process.env.PROXY } } : {}), problems = [];
for (const view of VIEWS) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  const page = await context.newPage(), say = what => problems.push(`${view || "home"}: ${what}`);
  page.on("pageerror", e => say(`script error: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400 && r.url().startsWith(origin)) say(`${r.status()} for ${r.url().slice(origin.length)}`); });
  try {
    await page.goto(site + view, { waitUntil: "load", timeout: 60000 });
    await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});   // live scores keep some pages busy for good
    await page.waitForTimeout(1500);
    const seen = await page.evaluate(() => {
      // The site clips sideways overflow, which hides it from scrollWidth, so the clip comes off before measuring.
      // innerWidth can't be used either: a phone browser zooms out to fit, and it grows with the page.
      for (const e of [document.documentElement, document.body]) e.style.overflowX = "visible";
      return { wide: document.documentElement.scrollWidth - 390, text: (document.querySelector("main:not([hidden]):not(.hidden)") || document.body).innerText.trim().length };
    });
    if (seen.wide > 2) say(`the page is ${seen.wide}px wider than the screen`);
    if (seen.text < 40) say("the page stayed empty");
  } catch (e) { say(`did not load: ${e.message.split("\n")[0]}`); }
  await context.close();
}
await browser.close();
const found = [...new Set(problems)];
console.log(found.length ? found.map(p => `::error::${p}`).join("\n") : `${VIEWS.length} views are fine at phone width`);
process.exit(found.length ? 1 : 0);
