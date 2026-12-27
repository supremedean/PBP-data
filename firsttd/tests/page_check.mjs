// Opens the First TD tab in a real browser with made-up numbers and checks that it works.
//   node firsttd/tests/page_check.mjs [site folder] [--shots folder]
// The site folder defaults to this repo. Nothing is written into it: the page is built from template.html in memory
// and the made-up games are served in place of data/firsttd.
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
const args = process.argv.slice(2), shotAt = args.indexOf("--shots"), shots = shotAt >= 0 ? args.splice(shotAt, 2)[1] : null;
const site = path.resolve(args[0] || new URL("../..", import.meta.url).pathname);
if (shots) fs.mkdirSync(shots, { recursive: true });

// -- Made-up data in the shape of firsttd/SCHEMA.md ---------------------------------------------------------------------
const HOUR = 36e5, now = Date.now(), iso = t => new Date(t).toISOString().replace(/\.\d+Z/, "Z");
const american = p => p >= .5 ? -Math.round(p / (1 - p) * 100) : Math.round((1 - p) / p * 100);
const PLAY = { espn: "401872926", q: 1, clock: "08:54", wall: "2026-09-13T20:34:17Z", scorer: "J.Love" };
function game(id, espn, away, home, { kick, made, priced = false, known = false, flags = [] }) {
  const positions = ["QB", "RB", "RB", "WR", "WR", "WR", "TE", "TE"], weight = [.12, .3, .07, .16, .12, .06, .11, .02], players = [];
  for (const side of ["away", "home"]) positions.forEach((pos, i) => {
    const club = side === "home" ? home : away, off = side === "home" ? .47 : .42, first = off * weight[i], team = Math.min(.95, first * 1.9), any = 1 - (1 - team) * (1 - weight[i] * .9), at = iso(made);
    const book = p => { const price = american(p * 1.25); return { price, novig: p * 1.02 + (i % 3 - 1) * .012, edge: p - (p * 1.02 + (i % 3 - 1) * .012), ev: p * (1 + (price > 0 ? price / 100 : 100 / -price)) - 1, at }; };
    players.push({ id: `00-${club}-${i}`, espn: String(1000 + i), name: i === 4 ? `${club} Longname-Receiver ${i} Jr.` : `${club} Player ${i}`, team: side, pos, game_first: first, team_first: team, anytime: any,
      fair: { game_first: american(first), team_first: american(team), anytime: american(any) }, books: priced && i < 6 ? { DraftKings: { game_first: book(first), anytime: book(any) }, FanDuel: { game_first: book(first * .95) } } : {},
      snaps: [.7 - i * .06, .5 - i * .05, .85 - i * .06], p_active: i === 3 ? .72 : .99, rush_share: weight[i], pass_share: weight[i], goal_line_share: weight[i],
      recent: Array.from({ length: 8 }, (_, w) => ({ game: `g${w}`, week: w + 8, opp: ["DAL", "NYG", "SF", "LAR", "KC", "WSH", "TB", "NE"][w], snaps: w === 5 ? .09 : .62 + (w % 3) * .08, snap_n: w === 5 ? 6 : 42, carries: w * 2, targets: w, rz_carries: w === 5 ? 1 : w % 4, rz_targets: (w + 1) % 3, goal_touches: w === 5 ? 1 : w % 3, tds: w % 2, partial: w === 5 })), reasons: i === 3 ? ["listed questionable", "limited in practice Friday"] : [] });
  });
  const history = club => Array.from({ length: 10 }, (_, i) => i === 0 ? { game_id: "2026_01_ARI_LAC", espn: PLAY.espn, season: 2026, week: 1, opp: "LAC", date: "2026-09-13", unit: "offense", kind: "rush", scorer: PLAY.scorer, qtr: PLAY.q, clock: PLAY.clock, wall: PLAY.wall, yards: 5, game_first: true }
    : i === 3 ? { game_id: "x", espn: "1", season: 2025, week: 18, opp: "KC", date: "2026-01-04", unit: "none", kind: "none", scorer: null, qtr: null, clock: null, wall: null, yards: null, game_first: false }
    : { game_id: "y" + i, espn: String(i), season: 2025, week: 18 - i, opp: "BUF", date: "2025-12-01", unit: i === 5 ? "defense" : "offense", kind: i === 5 ? "return" : "pass", scorer: `${club[0]}.Scorer`, qtr: 2, clock: "03:10", wall: null, yards: 12, game_first: i % 2 === 0 });
  const listed = side => players.filter(p => p.team === side).reduce((n, p) => n + p.game_first, 0);
  return { meta: { game_id: id, espn, week: 16, season: 2026, kickoff: iso(kick), as_of: iso(made), seed: 7, source: "drive model", inactives_known: known, home: { abbr: home, name: home + " Home" }, away: { abbr: away, name: away + " Away" }, spread: 2.5, total: 47.5, versions: {}, rules: { DraftKings: "Void if he doesn't play a snap." }, flags },
    team: { home_offense: .47, away_offense: .42, home_dst: .045, away_dst: .055, none: .01, split: { home: { rush: .19, pass: .28 }, away: { rush: .16, pass: .26 } }, receives: { home: .52, away: .48 }, opening_td: { home: .11, away: .1 }, drives: [.21, .19, .16, .13, .1, .07].map((p, i) => ({ n: i + 1, p })), q1: .55, first_for_team: { home: .94, away: .92 } },
    players, other: { home: { game_first: .47 - listed("home"), team_first: .03 }, away: { game_first: .42 - listed("away"), team_first: .03 } }, history: { home: history(home), away: history(away) } };
}
const GAMES = {
  "2026_16_GB_CHI": game("2026_16_GB_CHI", "401873141", "GB", "CHI", { kick: now + 6 * HOUR, made: now - 2 * HOUR, priced: true }),
  "2026_16_BUF_DEN": game("2026_16_BUF_DEN", "401873142", "BUF", "DEN", { kick: now + 9 * HOUR, made: now - 40 * HOUR }),
  "2026_16_LA_SEA": game("2026_16_LA_SEA", "401873143", "LAR", "SEA", { kick: now - HOUR, made: now - 1.5 * HOUR, known: true, flags: ["The simulator and the drive model disagree on this game."] }),
};
// One player the simulator has too, so his name is a link.
const SIMMED = JSON.parse(fs.readFileSync(path.join(site, "data/sim/2026-wk16/2026_16_BUF_DEN.json"), "utf8")).players.find(p => p.team === "away" && p.stats.TD).id;
GAMES["2026_16_BUF_DEN"].players[4].id = SIMMED;
const bucket = (name, n, predicted, actual) => ({ bucket: name, n, predicted, actual, low: Math.max(0, actual - .02), high: actual + .02 });
const RECORD = { updated: iso(now - 30 * HOUR), backtest: { seasons: [2021, 2022, 2023, 2024, 2025], games: 1421, metrics: [{ name: "First TD by player, log loss", model: 2.6712, baseline: 2.7533, baseline_name: "season touchdown share", note: "" }, { name: "Anytime TD, Brier", model: .1411, baseline: .1476, baseline_name: "season average", note: "18,000 player-games" }],
  calibration: { game_first: [bucket("Under 3%", 21000, .012, .011), bucket("3 to 6%", 5200, .044, .046), bucket("6 to 10%", 2600, .077, .071), bucket("10 to 15%", 1100, .121, .13), bucket("Over 15%", 340, .181, .168)], team_first: [bucket("Under 3%", 15000, .013, .012)], anytime: [] }, market: null, notes: ["No past touchdown prices are free."] }, live: { games: 0 } };
const none = { index: false, prices: true, weeks: false, edges: false };
// A second week with one game: one player out, one listed as doubtful.
const LATER = game("2026_17_KC_LV", "401873160", "KC", "LV", { kick: now + 150 * HOUR, made: now - 2 * HOUR });
LATER.meta.week = 17;
Object.assign(LATER.players[2], { p_active: 0, game_first: 0, team_first: 0, anytime: 0, fair: { game_first: null, team_first: null, anytime: null }, reasons: ["listed out"] });
function fixture(file) {
  if (none.index) return null;
  if (file === "index.json") return { updated: iso(now), season: 2026, weeks: [{ week: 16, dir: "2026-wk16", games: Object.keys(GAMES) }, ...(none.weeks ? [{ week: 17, dir: "2026-wk17", games: ["2026_17_KC_LV"] }] : [])], current: "2026-wk16" };
  if (file === "record.json") return RECORD;
  if (none.weeks && file === "2026-wk17/2026_17_KC_LV.json") return LATER;
  const g = GAMES[file.match(/^2026-wk16\/(.+)\.json$/)?.[1]];
  if (g?.meta) { g.meta.edges_shown = !none.edges; g.meta.market = none.prices ? { books: ["DraftKings", "FanDuel"], model_weight: 0 } : { books: [], model_weight: 1 }; }
  return g && !none.prices ? { ...g, players: g.players.map(p => ({ ...p, books: {} })) } : g;
}
// The one ESPN game the page opens from the history list.
const club = (id, abbr, homeAway) => ({ id, homeAway, score: "7", team: { id, abbreviation: abbr, displayName: abbr, color: "123456" }, linescores: [] });
const play = (id, wallclock, clock, text, scoringPlay = false) => ({ id, wallclock, period: { number: 1 }, clock: { displayValue: clock }, text, scoringPlay, awayScore: scoringPlay ? 6 : 0, homeScore: 0, team: { id: "22" }, type: { text: "Rush" }, start: {} });
const ESPN = { header: { competitions: [{ date: "2026-09-13T20:25Z", competitors: [club("24", "LAC", "home"), club("22", "ARI", "away")], status: { type: { name: "STATUS_FINAL", completed: true, shortDetail: "Final" } } }] },
  drives: { previous: [{ team: { abbreviation: "ARI" }, result: "TD", description: "", plays: [play("p1", "2026-09-13T20:27:00Z", "15:00", "J.Love left end for 4 yards."), play("p2", "2026-09-13T20:34:17Z", "08:54", "J.Love up the middle for 5 yards, TOUCHDOWN.", true)] }] }, boxscore: { players: [], teams: [] } };

// -- Server and browser --------------------------------------------------------------------------------------------------
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
let tab = true; // the First TD tab is off on the site, so the page is served with it on except where the tests need the site as it is
const server = http.createServer((req, res) => {
  const name = decodeURIComponent(new URL(req.url, "http://x").pathname).slice(1) || "index.html", send = (body, type) => { res.writeHead(200, { "content-type": type, "cache-control": "no-store" }); res.end(body); };
  // One simulated game, so the simulator has something to show whatever week it is.
  if (name === "data/sim/index.json") return send(JSON.stringify({ schema: 1, sample: false, games: [{ game: "2026_16_BUF_DEN", espn: "401873142", season: 2026, week: 16, kickoff: iso(now + 9 * HOUR), as_of: iso(now), sims: 10000, home: { abbr: "DEN", name: "Denver Broncos" }, away: { abbr: "BUF", name: "Buffalo Bills" }, file: "2026-wk16/2026_16_BUF_DEN.json", win: { home: .4, away: .6, tie: 0 }, home_by: -3, total: 52, score: [24, 27] }] }), TYPES[".json"]);
  if (name.startsWith("data/firsttd/")) { const d = fixture(name.slice(13)); if (d) return send(JSON.stringify(d), TYPES[".json"]); res.writeHead(404); return res.end(); }
  const template = path.join(site, "template.html");
  if (name === "index.html" && fs.existsSync(template)) return send(fs.readFileSync(template, "utf8").replace("FIRST_TD_TAB=false", "FIRST_TD_TAB=" + tab).replace("__PBP_HISTORY_MONTHS__", JSON.stringify(fs.readdirSync(path.join(site, "data/history")).filter(n => n.endsWith(".json")).map(n => n.slice(0, -5)).sort())), TYPES[".html"]);
  const file = path.join(site, name);
  if (!file.startsWith(site) || !fs.existsSync(file) || !fs.statSync(file).isFile()) { res.writeHead(404); return res.end(); }
  send(fs.readFileSync(file), TYPES[path.extname(file)] || "application/octet-stream");
});
await new Promise(r => server.listen(0, "127.0.0.1", r));
// Ranks prices from the likeliest to the least likely.
const odds = t => { const v = Number(t.trim().split(/\s/)[0].replace("−", "-").replaceAll(",", "")); return v < 0 ? -100 / v : v / 100; };
const base = `http://127.0.0.1:${server.address().port}/`, browser = await chromium.launch(), failed = [];
let count = 0;
const check = (name, ok, detail = "") => { count++; if (!ok) failed.push(`${name} ${detail}`); console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " " + detail}`); };

async function open(size, dark, zone) {
  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 2, timezoneId: zone, locale: "en-US" }), errors = [];
  await context.route(u => u.hostname !== "127.0.0.1", r => r.request().url().includes(`summary?event=${PLAY.espn}`) ? r.fulfill({ json: ESPN, headers: { "access-control-allow-origin": "*" } }) : r.abort());
  if (dark) await context.addInitScript(() => localStorage.setItem("pbp-appearance", "dark"));
  const page = await context.newPage();
  page.on("pageerror", e => errors.push(e.message));
  page.on("console", m => { if (m.type() === "error" && !/^Failed to load resource/.test(m.text())) errors.push(m.text()); });
  return { page, errors, context };
}
const wide = page => page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
const VIEWS = { board: "#firsttd", games: "#firsttd/games", game: "#firsttd/game/2026_16_GB_CHI", unpriced: "#firsttd/game/2026_16_BUF_DEN", player: "#firsttd/player/2026_16_GB_CHI/00-CHI-1", history: "#firsttd/history", record: "#firsttd/record" };

try {
  for (const [label, size, dark] of [["phone light", { width: 390, height: 844 }, false], ["phone dark", { width: 390, height: 844 }, true], ["desktop light", { width: 1280, height: 900 }, false], ["desktop dark", { width: 1280, height: 900 }, true], ["small phone", { width: 320, height: 640 }, false]]) {
    const { page, errors, context } = await open(size, dark, "America/Los_Angeles");
    for (const [name, hash] of Object.entries(VIEWS)) {
      await page.goto(base + "?" + name + hash);
      await page.waitForSelector("#firsttdView h1"); await page.waitForFunction(() => !/Loading/.test(document.getElementById("firsttdView").textContent));
      const over = await wide(page), bad = await page.evaluate(() => (document.getElementById("firsttdView").textContent.match(/undefined|NaN|\[object/) || [""])[0]);
      check(`${label}, ${name}: fits the screen`, over <= 0, `${over}px too wide`);
      check(`${label}, ${name}: no broken values`, !bad, bad);
      check(`${label}, ${name}: shows its as-of time`, await page.locator("#firsttdView .ftAsOf").count() > 0 || name === "history");
      if (shots) await page.screenshot({ path: path.join(shots, `${label.replace(" ", "-")}-${name}.png`), fullPage: true });
    }
    check(`${label}: no script errors`, !errors.length, errors.join(" | "));
    await context.close();
  }

  const { page, errors, context } = await open({ width: 1280, height: 900 }, false, "Europe/London"), text = s => page.locator(s).first().innerText();
  await page.goto(base + "#sim"); await page.click("#firsttdButton"); await page.waitForSelector(".ftRow [data-player]");
  check("the Research switch opens it", page.url().endsWith("#firsttd") && await page.getAttribute("#firsttdButton", "aria-pressed") === "true");
  const edges = (await page.locator(".ftRow:not(.ftHead) .ftEdge b").allInnerTexts()).map(v => Number(v.replace("−", "-").replace("$", "")));
  check("board is sorted by gain per $1", edges.length > 5 && edges.every((v, i) => !i || v <= edges[i - 1]), edges.join());
  await page.click('[data-market="anytime"]'); await page.selectOption('[data-ft="pos"]', "TE");
  check("bet type and position filters work", (await page.locator(".ftRow:not(.ftHead) small:first-of-type").allInnerTexts()).length > 0 && (await page.locator(".ftRow:not(.ftHead)").count()) === 8);
  await page.click('[data-market="game_first"]'); await page.selectOption('[data-ft="pos"]', "all"); await page.selectOption('[data-ft="book"]', "FanDuel");
  check("book filter works", await page.locator(".ftRow small", { hasText: "FanDuel" }).count() > 0 && await page.locator(".ftRow small", { hasText: "DraftKings" }).count() === 0);
  await page.selectOption('[data-ft="book"]', "");
  await page.fill('[data-ft="q"]', "den"); await page.waitForTimeout(50);
  check("search keeps the cursor and finds a team", await page.evaluate(() => document.activeElement?.dataset.ft) === "q" && await page.locator(".ftRow:not(.ftHead)").count() === 10);
  const input = page.locator('.ftPrice[data-price$="00-DEN-1|game_first"]'); await input.fill("+900"); await input.press("Enter"); await page.waitForTimeout(80);
  check("a typed price shows the gain per $1", /\+\$0\.42/.test(await text(".ftRow:not(.ftHead) .ftEdge")), await text(".ftRow:not(.ftHead) .ftEdge"));
  await page.locator('.ftPrice[data-price$="00-DEN-2|game_first"]').fill("50"); await page.keyboard.press("Tab"); await page.waitForTimeout(80);
  check("a price that isn't American odds is refused", (await page.evaluate(() => Object.keys(JSON.parse(localStorage.getItem("pbp-firsttd-prices-v1"))).length)) === 1);
  await page.reload(); await page.waitForSelector(".ftRow [data-player]");
  check("a typed price is remembered", await page.locator('.ftPrice[data-price$="00-DEN-1|game_first"]').inputValue().catch(() => "") === "+900" || await page.evaluate(() => /DEN-1\|game_first/.test(localStorage.getItem("pbp-firsttd-prices-v1"))));
  await page.click('[data-tab="games"]'); await page.click('[data-open-game="2026_16_BUF_DEN"]');
  check("an old projection is flagged", /40 hours old/.test(await text(".ftWarn")), await text(".ftWarn"));
  check("unknown inactives are flagged", /Inactives aren't known/.test(await text(".ftWarn")));
  await page.locator(".ftLadder button").first().hover(); check("hovering a mark explains it", /model/.test(await text(".ftTip")));
  await page.locator(".ftLadder button").first().click(); check("a ladder row opens the player", page.url().includes("#firsttd/player/2026_16_BUF_DEN/"));
  check("partial games are hollow", await page.locator(".ftBars i.hollow").count() > 0);
  await page.goBack(); check("back returns to the game", page.url().endsWith("#firsttd/game/2026_16_BUF_DEN") && await page.locator(".ftLadder").count() === 1);
  await page.goBack(); await page.waitForTimeout(150); await page.goBack(); await page.waitForTimeout(150); check("back returns to the board", page.url().endsWith("#firsttd") && await page.locator(".ftBoard").count() === 1, page.url());
  await page.goForward(); await page.waitForTimeout(150); check("forward works", page.url().endsWith("#firsttd/games") && await page.locator(".ftGame").count() === 3, page.url());
  await page.goto(base + "?x#firsttd/game/2026_16_LA_SEA"); await page.waitForSelector(".ftWarn");
  check("a started game says so", /has started/.test(await text(".ftWarn")) && /disagree/.test(await text(".ftWarn")));
  check("kickoff is in the reader's time zone", /GMT|BST/.test(await text(".ftWhen")), await text(".ftWhen"));
  await page.click('.ftHist [data-play]'); await page.waitForSelector("#play-row-p2"); await page.waitForTimeout(200);
  check("a first touchdown opens its play", await page.evaluate(() => document.getElementById("play-row-p2").style.outline !== "" && document.getElementById("firsttdView").classList.contains("hidden")));
  await page.goBack(); await page.waitForSelector("#firsttdView:not(.hidden) .ftHist"); check("back from the play returns", page.url().includes("#firsttd/game/"));

  { const old = await context.newPage(); await old.goto(base + "#props/injuries"); check("an old Player Props link lands on the home page", await old.locator("#homeView:visible").count() === 1 && await old.locator("#researchView.hidden").count() === 1 && !old.url().includes("#props")); await old.close(); }
  await page.click("#phoneTabs [data-go=games]"); await page.click("#leagueBtnNfl"); check("the NFL tab still opens", await page.locator("#scoreboardView:not(.hidden)").count() === 1 && await page.locator("#firsttdView.hidden").count() === 1, page.url());
  await page.click("#btnGoHome"); check("Home still opens", await page.locator("#homeView:not(.hidden)").count() === 1);

  await page.goto(base + "?k#firsttd"); await page.waitForSelector(".ftBoard"); await page.focus('#firsttdView [data-tab="games"]'); await page.keyboard.press("Tab"); await page.keyboard.press("Shift+Tab");
  check("keyboard focus is visible", await page.evaluate(() => getComputedStyle(document.activeElement).outlineStyle) === "solid"); await page.keyboard.press("Enter"); await page.waitForURL(/#firsttd\/games$/, { timeout: 3000 }).catch(() => {}); check("the keyboard opens a tab", page.url().endsWith("#firsttd/games"));
  for (const w of [1024, 800]) { await page.setViewportSize({ width: w, height: 800 }); check(`header fits at ${w}px`, await wide(page) <= 0, `${await wide(page)}px`); }
  check("no script errors while clicking around", !errors.length, errors.join(" | ")); await context.close();

  // Edges switched off, which is how the files ship until the final test passes. Neither a book's price nor a typed one may show one.
  none.edges = true;
  for (const [label, size] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1280, height: 900 }]]) {
    const v = await open(size, false, "America/New_York"), all = () => v.page.locator("#firsttdView").innerText(); await v.page.goto(base + "#firsttd"); await v.page.waitForSelector(".ftBoard");
    const model = (await v.page.locator(".ftRow:not(.ftHead)>span:nth-child(2)").allInnerTexts()).map(odds);
    check(`${label}, edges off: ranked by our chance`, model.length > 5 && model.every((x, i) => !i || x >= model[i - 1]) && await v.page.locator(".ftHead", { hasText: "Bet at" }).count() === 1, model.join());
    // A phone hides the typing box on a board that already has prices.
    const f = v.page.locator(".ftPrice").first(); if (label === "desktop") { await f.fill("+900"); await f.press("Enter"); await v.page.waitForTimeout(80); }
    if (label === "desktop") check(`${label}, edges off: a typed price shows no gain`, await v.page.locator(".ftEdge").count() === 0 && !/per \$1/.test(await all()));
    for (const hash of ["#firsttd", "#firsttd/game/2026_16_GB_CHI", "#firsttd/player/2026_16_GB_CHI/00-CHI-1"]) {
      await v.page.goto(base + "?e" + hash.length + hash); await v.page.waitForSelector("#firsttdView .ftAsOf"); const said = await all(), tips = await v.page.evaluate(() => [...document.querySelectorAll("#firsttdView [data-tip]")].map(x => x.dataset.tip).join());
      check(`${label}, edges off, ${hash}: no edge or profit anywhere`, !/per \$1|Sorted by edge/.test(said) && !/edge/.test(tips) && await v.page.locator("#firsttdView .hot").count() === 0 && !/undefined|NaN|null/.test(said + tips) && await wide(v.page) <= 0);
      if (shots) await v.page.screenshot({ path: path.join(shots, `${label}-no-edges-${hash.split("/")[1] || "board"}.png`), fullPage: true });
    }
    await v.context.close();
  }
  none.edges = false;

  // No book prices anywhere, which is today's normal case, and then nothing published at all.
  none.prices = false;
  for (const [label, size] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1280, height: 900 }]]) {
    const v = await open(size, false, "America/New_York"); await v.page.goto(base + "#firsttd"); await v.page.waitForSelector(".ftBoard");
    const model = (await v.page.locator(".ftRow:not(.ftHead)>span:nth-child(2)").allInnerTexts()).map(odds);
    check(`${label}, no prices: ranked by our chance and says why`, model.every((x, i) => !i || x >= model[i - 1]) && /No free source/.test(await v.page.locator("#firsttdView").innerText()) && await v.page.locator(".ftHead", { hasText: "No-vig" }).count() === 0);
    check(`${label}, no prices: a price can be typed`, await v.page.locator(".ftPrice").first().isVisible() && await wide(v.page) <= 0);
    if (label === "phone") { const f = v.page.locator(".ftPrice").first(); await f.fill("+1000"); await f.press("Enter"); await v.page.waitForTimeout(80); await v.page.click('#phoneTabs [data-go="games"]'); check("phone tabs switch away", await v.page.locator("#homeView:not(.hidden)").count() === 1); await v.page.click('#phoneTabs [data-go="lines"]'); await v.page.waitForSelector("#simView:not(.hidden) h1"); check("the Board tab opens the board", /#sim\/plays$/.test(v.page.url())); }
    if (shots) await v.page.screenshot({ path: path.join(shots, `${label}-no-prices.png`) });
    await v.context.close();
  }
  none.weeks = true;
  RECORD.backtest.metrics = [{ name: "Player-level first TD log loss, whole game", model: 2.9376, baseline: 3.0795, note: "difference -0.1419, 95% range -0.1699 to -0.1127" }, { name: "Team-level first TD log loss", model: .8703, baseline: .8706, note: "difference -0.0003, 95% range -0.0047 to +0.0043" }, { name: "First scorer among the top 3 names", model: .347, baseline: .32, note: "difference +0.0274, 95% range +0.0070 to +0.0478" }];
  Object.assign(RECORD.backtest, { metrics_2026: [{ name: "First scorer among the top 3 names", model: .397, baseline: .402, note: "difference -0.0045, 95% range -0.0491 to +0.0402" }], games_2026: 224, calibration_2026: { game_first: [bucket("under 3%", 3408, .013, .011), bucket("3% to 6%", 3, .04, .06)] } });
  for (const size of [{ width: 390, height: 844 }, { width: 1280, height: 900 }]) {
    const v = await open(size, false, "America/New_York"), at = `${size.width}px, two weeks`, rows = () => v.page.locator(".ftRow:not(.ftHead)"), all = () => v.page.locator("#firsttdView").innerText();
    const more = async () => { while (await v.page.locator("[data-more]").count()) await v.page.click("[data-more]"); };
    await v.page.goto(base + "#firsttd"); await v.page.waitForSelector(".ftBoard"); await more();
    check(`${at}: the board has every upcoming game and no started one`, await rows().filter({ hasText: "Wk 17" }).count() > 0 && await rows().filter({ hasText: "GB @ CHI" }).count() > 0 && await rows().filter({ hasText: "LAR" }).count() === 0 && /1 started/.test(await all()), JSON.stringify([await rows().filter({ hasText: "Wk 17" }).count(), await rows().filter({ hasText: "GB @ CHI" }).count(), await rows().filter({ hasText: "LAR" }).allInnerTexts(), (await all()).slice(0, 500)]));
    check(`${at}: a player who is out isn't on the board`, await rows().filter({ hasText: "KC Player 2" }).count() === 0);
    check(`${at}: defense and no touchdown are listed`, await rows().filter({ hasText: "KC defense or special teams" }).count() === 1 && await rows().filter({ hasText: "No touchdown" }).count() === 3);
    if (size.width < 700) await v.page.click("#firsttdView .ppMoreFilters");
    await v.page.selectOption('[data-ft="dir"]', "2026-wk17"); await v.page.waitForFunction(() => /1 game ·/.test(document.getElementById("firsttdView").textContent));
    check(`${at}: a week can be picked`, await rows().filter({ hasText: "GB" }).count() === 0 && await rows().count() > 10);
    await v.page.goto(base + "?w#firsttd/game/2026_17_KC_LV"); await v.page.waitForSelector(".ftLadder"); const game = await all();
    check(`${at}: the game names who is out and says about for the 1st quarter`, /Out: KC Player 2/.test(game) && /about 55%/i.test(game));
    await v.page.goto(base + "?r#firsttd/record"); await v.page.waitForSelector("[data-span]"); const past = await all();
    check(`${at}: the record is in plain words`, /Who scores the game's first touchdown/.test(past) && /Too close to call/.test(past) && /lower is better/.test(past) && !/Player-level/.test(past));
    await v.page.click('[data-span="now"]'); check(`${at}: the record shows 2026 on its own`, /39\.7%/.test(await all()) && await v.page.locator(".ftCal circle").count() === 1);
    check(`${at}: credits, fit and no errors`, /nflverse/.test(await all()) && await wide(v.page) <= 0 && !v.errors.length, v.errors.join()); await v.context.close();
  }
  // The site as it is, with the tab off.
  tab = false;
  { const v = await open({ width: 390, height: 844 }, false, "America/New_York"), at = async hash => { await v.page.goto(base + "?o" + hash.length + hash); await v.page.waitForSelector("#simView:not(.hidden) h1"); return v.page.url(); };
    await v.page.goto(base + "#sim"); await v.page.click('#simView [data-slot="2026-wk16"]'); await v.page.waitForSelector("#simView [data-game]");
    check("Player Props and First TD have no buttons anywhere", await v.page.locator(':is(#researchButton,#firsttdButton,#homeResearch,[data-go=props],[data-go=firsttd]):visible').count() === 0 && !/First TD/.test(await v.page.locator("#simView .smTop").innerText()) && await v.page.locator("#phoneTabs button:visible").count() === 4);
    check("old First TD links open the simulator", (await at("#firsttd/record")).endsWith("#sim") && (await at("#firsttd/game/2026_16_BUF_DEN")).endsWith("#sim/2026_16_BUF_DEN/game") && (await at("#firsttd/player/2026_16_BUF_DEN/" + SIMMED)).endsWith(`#sim/2026_16_BUF_DEN/player/${SIMMED}/TD`) && !v.errors.length, v.errors.join()); await v.context.close(); }
  // The section on a simulated game and on the page of a game that hasn't started.
  for (const [label, size, dark] of [["phone", { width: 390, height: 844 }, false], ["small phone, dark", { width: 320, height: 640 }, true], ["desktop", { width: 1280, height: 900 }, false]]) {
    const v = await open(size, dark, "America/New_York"), box = v.page.locator(".ftSection");
    const upcoming = (id, away, home) => v.page.evaluate(([id, away, home]) => { const g = pfSchedule("nfl").find(g => String(g.id) === id); previewGame("nfl", { ...g, startUtc: new Date(Date.now() + 6 * 36e5).toISOString(), statusName: "STATUS_SCHEDULED", away: { ...g.away, abbr: away }, home: { ...g.home, abbr: home } }); }, [id, away, home]);
    for (const at of ["simulator", "game page"]) {
      await v.page.goto(base + "?s" + at.length + (at === "simulator" ? "#sim/2026_16_BUF_DEN" : ""));
      if (at !== "simulator") { await upcoming("401873142", "BUF", "DEN"); await v.page.locator("#previewView [data-gt=props]").click(); }
      await box.waitFor(); const said = await box.innerText(), model = (await box.locator("tbody td:nth-child(2)").allInnerTexts()).map(odds);
      check(`${label}, ${at}: first touchdown chances for both teams`, model.length === 12 && [0, 6].every(n => model.slice(n, n + 6).every((x, i, l) => !i || x >= l[i - 1])) && /BUF Player 1/.test(said) && /DEN Player 1/.test(said), model.join());
      check(`${label}, ${at}: a player the simulator doesn't have shows a dash`, await box.locator("tbody td").count() === 48 && /Sim as of/.test(said) && (await box.locator("tbody tr").first().locator("td").nth(1).innerText()).trim().startsWith("—"));
      check(`${label}, ${at}: fits, says when it was made and has no broken values`, await wide(v.page) <= 0 && /as of/i.test(said) && /40 hours old/.test(said) && !/undefined|NaN|null/.test(said));
      if (shots) await box.screenshot({ path: path.join(shots, `${label.replace(/\W+/g, "-")}-section-${at.replace(" ", "-")}.png`) });
      if (at === "simulator") { await box.locator("tbody button").click(); await v.page.waitForSelector("#smLine"); check(`${label}: a simulated player's name opens his page`, v.page.url().endsWith(`#sim/2026_16_BUF_DEN/player/${SIMMED}/TD`) && /first touchdown/i.test(await v.page.locator("#simView").innerText()), v.page.url()); await v.page.goBack(); await box.waitFor(); check(`${label}: back returns to the simulator`, v.page.url().includes("#sim/2026_16_BUF_DEN")); }
    }
    await upcoming("401873143", "LAR", "SEA"); await v.page.waitForFunction(() => /LAR Player/.test(document.querySelector(".ftSection")?.textContent)); check(`${label}: a club ESPN shortens differently is found`, true);
    await upcoming("401873142", "NYG", "DET"); await v.page.waitForTimeout(400); check(`${label}: a game without numbers has no section`, await box.count() === 0 && !v.errors.length, v.errors.join());
    await v.context.close();
  }
  none.index = tab = true;
  const v = await open({ width: 390, height: 844 }, false, "America/New_York"); await v.page.goto(base + "#firsttd"); await v.page.waitForSelector("#firsttdView .ppTabs");
  check("nothing published yet is explained", /No games have been published/.test(await v.page.locator("#firsttdView").innerText())); await v.page.click('[data-tab="record"]');
  check("no track record is explained", /hasn't been saved/.test(await v.page.locator("#firsttdView").innerText()) && !v.errors.length, v.errors.join());
} catch (err) { failed.push(String(err)); console.log("FAIL " + err); }
await browser.close(); server.close();
console.log(failed.length ? `\n${failed.length} failed:\n${failed.join("\n")}` : `\nAll ${count} checks passed`);
process.exit(failed.length ? 1 : 0);
