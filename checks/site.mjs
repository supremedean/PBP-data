// Opens the live site at phone width and looks for what a visitor would see broken. Run: node checks/site.mjs [address]
// Fails on a script error, a file of ours that doesn't load, a view that stays empty, or a page wider than the screen.
// What other sites (ESPN and the like) do is left out: it isn't ours to fix and would cry wolf.
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const site = process.argv[2] || "https://supremedean.github.io/PBP-data/", origin = new URL(site).origin;
// [address] or [address, what to tap once it is there]. A tap whose target isn't on the page today is skipped, since games come and go.
const VIEWS = [[""], ["#sim"], ["#sim/plays"], ["#sim/record"], ["#sim/whatif"], ["#sim/nba"], ["#sim/nba/plays"], ["#sim/nba/record"], ["#sim/nba/whatif"],
  ["#tennis"], ["#research"], ["work.html"], ["phone.html"], ["lab/index.html"], ["desk/index.html"],
  ["#sim", "[data-game]"], ["#sim/nba", "[data-game]"],
  ...["nfl", "nba", "nhl", "cfb", "cbb", "soccer"].map(l => ["", `[data-league-tab=${l}]`]),
  ...["players", "record"].map(tab => ["", `[data-go=${tab}]`])];
const browser = await chromium.launch(process.env.PROXY ? { proxy: { server: process.env.PROXY } } : {}), problems = [];
for (const [view, tap] of VIEWS) {
  const name = [view || "home", tap].filter(Boolean).join(" then ");
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, serviceWorkers: "block" });
  const page = await context.newPage(), say = what => problems.push(`${name}: ${what}`);
  page.on("pageerror", e => say(`script error: ${e.message}`));
  page.on("response", r => { if (r.status() >= 400 && r.url().startsWith(origin)) say(`${r.status()} for ${r.url().slice(origin.length)}`); });
  try {
    await page.goto(site + view, { waitUntil: "load", timeout: 60000 });
    await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => {});   // live scores keep some pages busy for good
    await page.waitForTimeout(1500);
    if (tap) {
      const target = page.locator(`${tap}:visible`).first();
      if (await target.count()) { await target.tap(); await page.waitForTimeout(2500); }
      else console.log(`${name}: nothing to tap today`);
    }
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
