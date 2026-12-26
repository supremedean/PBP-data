// Opens the page of an upcoming NFL game in a real browser and checks the simulator's tile.
//   node sim/tests/odds-phone.mjs [--shots folder]
// Uses the newest simulated game in data/sim, with made-up odds in place of ESPN's.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
const site = new URL("../..", import.meta.url).pathname, at = process.argv.indexOf("--shots"), shots = at > 0 ? process.argv[at + 1] : null;
if (shots) fs.mkdirSync(shots, { recursive: true });
const row = JSON.parse(fs.readFileSync(site + "data/sim/index.json", "utf8")).games.at(-1), market = JSON.parse(fs.readFileSync(site + "data/sim/" + row.file, "utf8")).meta.market;
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".woff2": "font/woff2" };
const server = http.createServer((q, r) => { const f = path.join(site, decodeURIComponent(new URL(q.url, "http://x").pathname).replace(/\/$/, "/index.html")); fs.readFile(f, (e, b) => { r.writeHead(e ? 404 : 200, { "content-type": TYPES[path.extname(f)] || "text/plain" }); r.end(b); }); });
await new Promise(done => server.listen(0, "127.0.0.1", done));
const base = `http://127.0.0.1:${server.address().port}/`, browser = await chromium.launch();
let failed = 0;
const check = (what, ok, more = "") => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : " " + more}`); failed += !ok; };
// The home team giving 3.5 points more than the run was aimed at, so the page has a moved line to explain.
const odds = move => { const by = market.home_by + move; return { pickcenter: [{ provider: { name: "DraftKings" }, details: `${by >= 0 ? row.home.abbr : row.away.abbr} -${Math.abs(by)}`, spread: -by, overUnder: market.total, overOdds: -110, underOdds: -110, awayTeamOdds: { favorite: by < 0, moneyLine: 900, spreadOdds: -110 }, homeTeamOdds: { favorite: by >= 0, moneyLine: -1400, spreadOdds: -110 } }] }; };
for (const [label, width, height] of [["phone", 390, 844], ["desktop", 1280, 900]]) for (const move of [0, 3.5]) {
  const page = await (await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 2 })).newPage(), errors = [], name = `${label}, line moved ${move}`;
  page.on("pageerror", e => errors.push(e.message));
  await page.route(u => u.hostname !== "127.0.0.1", r => r.request().url().includes("summary?event=" + row.espn) ? r.fulfill({ json: odds(move), headers: { "access-control-allow-origin": "*" } }) : r.abort());
  await page.goto(base);
  const open = hours => page.evaluate(([id, hours]) => previewGame("nfl", { ...pfSchedule("nfl").find(g => String(g.id) === id), startUtc: new Date(Date.now() + hours * 36e5).toISOString() }), [row.espn, hours]);
  await open(30);
  const box = page.locator("section:has(> .smOurs)");
  await page.waitForFunction(() => document.querySelector("#previewView .smOurs") && /900/.test(document.querySelector("#previewView .book")?.textContent));
  const said = await box.innerText();
  check(`${name}: both teams with our score and a fair price to win`, await box.locator(".smTeam .p b").count() === 2 && (await box.locator(".smTeam .p b").allInnerTexts()).every(t => /^[+−]\d/.test(t)), said);
  check(`${name}: no edge next to the book's odds`, !/Bet at|Per \$1|would pay/.test(said) && /haven't been shown to beat the book/.test(said), said);
  check(`${name}: a moved line is explained, and only then`, /Since this simulation ran, the spread went/.test(said) === (move > 0), said);
  check(`${name}: the book's own lines are on the page`, /\+900/.test(await page.locator("#previewView .book").innerText()));
  check(`${name}: nothing sticks out`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll(".smOurs span")].every(c => c.scrollWidth <= c.clientWidth + 1 || getComputedStyle(c).display === "inline") && [...document.querySelectorAll(".smOurs *")].every(c => c.getBoundingClientRect().right <= c.closest(".smOurs").getBoundingClientRect().right)));
  if (shots) await box.screenshot({ path: path.join(shots, `odds-${label}-${move}.png`) });
  await box.locator(".smOurs").click(); await page.waitForSelector(".sim .smHead");
  check(`${name}: the button opens that game's simulation`, page.url().includes("#sim/" + row.game), page.url());
  await page.goBack(); await box.waitFor(); check(`${name}: back returns to the game page`, true);
  await open(-1); await page.waitForTimeout(400);
  check(`${name}: hidden once the game has started`, await box.count() === 0 && !errors.length, errors.join());
}
await browser.close(); server.close();
console.log(failed ? `${failed} failed` : "all passed"); process.exitCode = failed ? 1 : 0;
