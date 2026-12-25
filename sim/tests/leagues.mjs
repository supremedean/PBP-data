// Every league button must open that league's games from every other page. By hand: node sim/tests/leagues.mjs http://localhost:8123/index.html
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), url = process.argv[2], browser = await chromium.launch();
const leagues = ["nba", "nfl", "nhl", "cfb", "cbb", "soccer"];
for (const [width, bar] of [[1280, "#leagueTabsBar [data-league-tab="], [390, "#phoneTabs [data-go="]]) {
  const page = await browser.newPage({ viewport: { width, height: 844 } });
  for (const lg of leagues) for (const from of ["home", "today", "sim", "sim/nba"]) {
    await page.goto("about:blank"); await page.goto(url + "#" + from);
    await page.evaluate(lg => { state.league = lg; }, lg); // the league that was selected before this page was opened
    if (from.startsWith("sim")) await page.waitForSelector("#simView [data-game]");
    await page.locator(`${bar}${lg}]`).click();
    assert.deepEqual(await page.evaluate(() => [state.view, state.league, simView.classList.contains("hidden")]), ["scoreboard", lg, true], `${width}px, ${lg} from ${from}`);
  }
  await page.close();
}
console.log("every league button works from every page"); await browser.close();
