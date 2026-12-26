// Refreshing keeps the page, the four tabs are there, and live games show the live card. By hand, on a served copy of the site:
// node sim/tests/live.mjs http://localhost:8123/index.html [folder for pictures]
// Live games come from ESPN. With none on, the saved plays of a finished game are shown as if it were still on.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createRequire } from "node:module";
import { promisify } from "node:util";

const { chromium } = createRequire(import.meta.url)("playwright"), [url, out] = process.argv.slice(2), browser = await chromium.launch();
const errors = [], curl = promisify(execFile);
for (const width of process.env.WIDTH ? [Number(process.env.WIDTH)] : [390, 320, 1280]) {
  const page = await browser.newPage({ viewport: { width, height: 844 }, deviceScaleFactor: 2 });
  page.on("pageerror", e => errors.push(width + ": " + e.message));
  // A test browser can't read ESPN from a local copy, so curl fetches its answers.
  await page.route(/^https:\/\/(site\.api|sports\.core\.api)\.espn\.com\//, async r => { try { const { stdout } = await curl("curl", ["-sf", "--max-time", "15", r.request().url()], { maxBuffer: 1e8 }); await r.fulfill({ body: stdout, contentType: "application/json", headers: { "access-control-allow-origin": "*" } }); } catch { await r.abort().catch(() => {}); } });
  const where = () => page.evaluate(() => [state.view, state.league, location.hash]);
  await page.goto(url);
  assert.equal(await page.locator("#todayButton,#todayView").count(), 0); assert.equal(await page.locator("#phoneTabs [data-go]:visible").count(), 4);
  // Scores pages.
  const picks = await page.evaluate(() => ({ nfl: "#nfl-week-3", cfb: "#cfb-" + Object.keys(EMBEDDED_DATA.cfbWeeks)[2], ...Object.fromEntries([["nba", "nbaDays"], ["nhl", "nhlDays"], ["cbb", "cbbDays"]].map(([lg, k]) => [lg, "#" + lg + "-" + Object.keys(EMBEDDED_DATA[k]).sort()[3]])) }));
  for (const [lg, hash] of Object.entries(picks)) {
    await page.goto("about:blank"); await page.goto(url + hash); await page.reload();
    assert.deepEqual(await where(), ["scoreboard", lg, hash]);
    assert.ok(await page.locator("#scoreboardContent").isVisible());
  }
  await page.goto("about:blank"); await page.goto(url + "#today");
  assert.equal((await where())[0], "home"); assert.ok(await page.locator("#phoneTabs [data-go=today][aria-current=page]").isVisible());
  // A finished game that isn't stored in the page, opened the way a visitor does, then refreshed.
  const past = await page.evaluate(() => { const g = EMBEDDED_DATA.nflWeeks["2"][0]; teamOpenGame("nfl", g); return g.id; });
  await page.waitForFunction(() => state.view === "explorer");
  if (width < 761) await page.locator("#phoneSections [data-tab=box]").click();
  await page.reload(); await page.waitForFunction(() => state.view === "explorer");
  assert.deepEqual(await where(), ["explorer", "nfl", "#nfl-game-" + past]);
  if (width < 761) assert.equal(await page.evaluate(() => document.body.dataset.gameTab), "box");
  assert.ok(await page.locator("#livePlay").isHidden(), "a finished game has no live card");
  await page.goBack(); assert.notEqual((await where())[0], "explorer");
  await page.goForward(); await page.waitForFunction(() => state.view === "explorer");
  // Live cards, one per sport.
  for (const [lg, sport] of [["nfl", "football/nfl"], ["nba", "basketball/nba"], ["nhl", "hockey/nhl"], ["cfb", "football/college-football"], ["cbb", "basketball/mens-college-basketball"]]) {
    const id = await page.evaluate(async ([lg, sport]) => {
      const now = (await (await fetch(`https://site.api.espn.com/apis/site/v2/sports/${sport}/scoreboard`)).json()).events.find(e => e.status.type.state === "in" && pfSchedule(lg).some(g => String(g.id) === e.id));
      return now?.id || null;
    }, [lg, sport]);
    if (id) { await page.goto("about:blank"); await page.goto(`${url}#${lg}-game-${id}`); await page.waitForFunction(() => state.view === "explorer"); }
    else {
      await page.evaluate(async lg => { const g = pfSchedule(lg).filter(g => g.statusName === "STATUS_FINAL").sort((a, b) => b.startUtc.localeCompare(a.startUtc))[0]; await teamOpenGame(lg, g); const at = getCurrentGame(); if (!at.plays.some(p => p.k)) { const saved = lg; await (lg === "nhl" ? openNhlDayGame : isFootball() ? openNflWeekGame : openNbaDayGame)({ ...g }, { silent: true, league: saved }); } const game = getCurrentGame(); game.plays = game.plays.slice(0, Math.floor(game.plays.length * .6)); game.statusName = "STATUS_IN_PROGRESS"; game.startUtc = new Date(Date.now() - 36e5).toISOString(); game.feedStatus = null; window.isLiveGame = () => true; refreshOpenGame = async () => {}; phoneGameId = ""; render(); }, lg);
    }
    const card = page.locator("#livePlay");
    await page.waitForFunction(() => document.querySelector("#livePlay .lcPlay p")?.textContent.length > 3);
    await page.waitForTimeout(1300);
    assert.ok(await card.locator(".lcDraw svg").first().isVisible());
    assert.equal(await card.locator(".lcTop i").textContent(), "Last play");
    assert.match(await card.locator("time").textContent(), /\d+:\d\d:\d\d [AP]M/);
    const box = await card.boundingBox(); assert.ok(box.x >= 0 && box.x + box.width <= width, "card fits");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${lg} page scrolls sideways at ${width}`);
    console.log(width, lg, id ? "live" : "made live", (await card.innerText()).replace(/\s+/g, " ").slice(0, 330));
    if (out) await card.screenshot({ path: `${out}/${lg}-${width}.png` });
    if (out && lg === "nfl") await page.screenshot({ path: `${out}/page-${width}.png` });
    if (id && (lg === "nba" || lg === "nfl")) { // Live player lines come down during breaks, so an empty answer is fine.
      const props = page.locator("#liveProps"), up = await props.waitFor({ timeout: 9000 }).then(() => true, () => false);
      if (up) {
        const wide = await props.boundingBox(); assert.ok(wide.x >= 0 && wide.x + wide.width <= width); await props.locator("[data-lp]").nth(1).click(); assert.equal(await props.locator("[data-lp]").nth(1).getAttribute("aria-pressed"), "true");
        await props.locator("[data-lp]").first().click(); if (out) await props.screenshot({ path: `${out}/props-${lg}-${width}.png` });
      }
      console.log(width, lg, "player lines", up ? (await props.innerText()).replace(/\s+/g, " ").slice(0, 260) : "none right now");
    }
    // New plays run through one by one and end on the last.
    if (lg === "nba" || lg === "nfl") {
      await page.evaluate(() => { const g = getCurrentGame(), all = g.plays, on = live => LiveCard.update(livePlay, { game: live, league: state.league, live: true, win: null, time: p => p.clk }); let cut = all.length - 1; while (LiveCard[isFootball() ? "football" : "basketball"]({ ...g, plays: all.slice(0, cut) }, [g.home, g.away]).items.length > LiveCard[isFootball() ? "football" : "basketball"](g, [g.home, g.away]).items.length - 3) cut--; on({ ...g, id: "test", plays: all.slice(0, cut) }); on({ ...g, id: "test" }); });
      assert.equal(await card.locator(".lcTop i").textContent(), "Catching up");
      await page.waitForFunction(() => document.querySelector("#livePlay .lcTop i").textContent === "Last play", null, { timeout: 9000 });
    }
    if (id) { await page.reload(); await page.waitForFunction(() => state.view === "explorer"); assert.equal((await where())[2], `#${lg}-game-${id}`); }
  }
  await page.close();
}
assert.deepEqual(errors, []);
console.log("refresh, live cards and the four tabs all hold"); await browser.close();
