// Opens the Matchups page in a real browser and checks the Spotlight cards: the top Nightmare and Trap, runners-up, and the table under them.
//   node sim/tests/matchups-spotlight.mjs [--shots folder]
// Uses the saved lists in data/matchups, so it needs games that haven't started; a league with none is skipped.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
const site = new URL("../..", import.meta.url).pathname, at = process.argv.indexOf("--shots"), shots = at > 0 ? process.argv[at + 1] : null;
if (shots) fs.mkdirSync(shots, { recursive: true });
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".woff2": "font/woff2" };
const server = http.createServer((q, r) => { const f = path.join(site, decodeURIComponent(new URL(q.url, "http://x").pathname).replace(/\/$/, "/index.html")); fs.readFile(f, (e, b) => { r.writeHead(e ? 404 : 200, { "content-type": TYPES[path.extname(f)] || "text/plain" }); r.end(e ? "" : b); }); });
await new Promise(done => server.listen(0, "127.0.0.1", done));
const base = `http://127.0.0.1:${server.address().port}/`, browser = await chromium.launch();
let failed = 0;
const check = (what, ok, more = "") => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : " " + more}`); failed += !ok; };
const left = league => JSON.parse(fs.readFileSync(`${site}data/matchups/${league}.json`, "utf8")).games.some(g => Date.parse(g.kickoff) > Date.now() + 6e5);
for (const league of ["nfl", "nba"]) {
  if (!left(league)) { console.log(`skip ${league}: no games left in the saved list`); continue; }
  for (const [label, width, height] of [["phone", 390, 844], ["desktop", 1280, 900]]) for (const mode of ["dark", "light"]) {
    const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 }), page = await ctx.newPage(), errors = [], name = `${league} ${label} ${mode}`;
    await ctx.addInitScript(m => { if (m === "light") localStorage.setItem("pbp-tape-mode", "light"); }, mode);
    page.on("pageerror", e => errors.push(e.message));
    await page.route(u => u.hostname !== "127.0.0.1", r => r.abort());
    await page.goto(`${base}#sim${league === "nba" ? "/nba" : ""}/matchups`);
    await page.waitForSelector(".spTwo", { state: "attached" });
    if (await page.locator(".spCol.hi .spHero").count() + await page.locator(".spCol.lo .spHero").count() < 2) { const none = await page.locator(".spCol:not(:has(.spHero)) .smNote").count(); check(`${name}: a list with nobody says so`, none > 0 && !errors.length, errors.join()); await ctx.close(); continue; }
    const seen = () => page.locator(".spCol:visible").count();
    check(`${name}: ${label === "phone" ? "one list" : "both lists"} on screen`, await seen() === (label === "phone" ? 1 : 2));
    check(`${name}: each list has one big card`, await page.locator(".spCol.hi .spHero").count() === 1 && await page.locator(".spCol.lo .spHero").count() === 1);
    const scores = async c => (await page.locator(`.spCol.${c} :is(.spScore b,.spNum)`).allInnerTexts()).map(Number);
    const ups = await scores("hi"), downs = await scores("lo");
    check(`${name}: Nightmares at 60 or more, Traps at 40 or less, strongest first`, ups.every(v => v >= 60) && downs.every(v => v <= 40) && ups[0] === Math.max(...ups) && downs[0] === Math.min(...downs), `${ups} / ${downs}`);
    const heroNames = await page.locator(".spCol:visible :is(.spHero,.spRun) .smName").allInnerTexts(), tableNames = await page.locator(".lrCard .lrName").allInnerTexts();
    check(`${name}: runners-up listed, and the table starts after them`, heroNames.length >= 2 && tableNames.length > 0 && tableNames[0] !== heroNames[0], `${heroNames.length} / ${tableNames.length}`);
    check(`${name}: nothing sticks out`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll(".spHero,.spRun li")].every(c => c.scrollWidth <= c.clientWidth + 1)));
    if (shots) await page.screenshot({ path: path.join(shots, `matchups-${league}-${label}-${mode}.png`), fullPage: true });
    if (label === "phone") {
      await page.locator('.lrBar [data-menu="vw"]').click(); await page.locator('.lrMenu [data-slant="down"]').click(); await page.waitForSelector(".spCol.lo:not(.off)");
      check(`${name}: the List switch shows the Traps card`, await page.locator(".spCol.lo").isVisible() && !await page.locator(".spCol.hi").isVisible());
      if (shots) await page.screenshot({ path: path.join(shots, `matchups-${league}-${label}-${mode}-traps.png`), fullPage: true });
    }
    await page.locator(".spCol:visible .spHero .smName").first().click(); await page.waitForFunction(() => location.hash.includes("/player/"));
    check(`${name}: the big card opens the player`, !errors.length, errors.join());
    await ctx.close();
  }
}
{ // The work page has no simulator, so no Matchups page either.
  const page = await browser.newPage(); await page.route(u => u.hostname !== "127.0.0.1", r => r.abort());
  await page.goto(`${base}work.html#sim/matchups`); await page.waitForTimeout(1500);
  check("work page: no Spotlight", await page.locator(".spTwo").count() === 0);
}
await browser.close(); server.close();
process.exit(failed ? 1 : 0);
