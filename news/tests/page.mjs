// The News & Updates section in a real browser, on made-up news for games from the saved schedule and simulator files.
// By hand: python3 -m http.server 8123, then node news/tests/page.mjs http://localhost:8123/index.html [folder for screenshots]
// Nothing leaves the computer: ESPN and data/news are answered here.
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import "../model.js";
import "../providers/espn.js";

const { chromium } = createRequire(import.meta.url)("playwright"), url = process.argv[2], shots = process.argv[3];
assert.ok(url, "give the address of the site");
if (shots) mkdirSync(shots, { recursive: true });
const E = globalThis.NewsEspn, root = new URL("../../", import.meta.url), file = p => JSON.parse(readFileSync(new URL(p, root), "utf8"));
const window = {}; new Function("window", readFileSync(new URL("data/schedule.js", root), "utf8"))(window);
const data = Object.assign({}, ...window.PBP_DATA), list = { nfl: "nflWeeks", nba: "nbaDays", nhl: "nhlDays", cfb: "cfbWeeks", cbb: "cbbDays" };
const games = lg => Object.values(data[list[lg]]).flat().sort((a, b) => a.startUtc.localeCompare(b.startUtc));

// One game for each league, and the moment to pretend it is: three hours before it starts.
function pick(lg) {
  const sim = lg === "nfl" || lg === "nba" ? file(`data/sim${lg === "nba" ? "-nba" : ""}/index.json`) : null;
  const row = sim && [...sim.games].reverse().find(r => games(lg).some(g => g.id === String(r.espn)));
  const g = row ? games(lg).find(g => g.id === String(row.espn)) : games(lg).filter(g => g.statusName === "STATUS_SCHEDULED").at(lg === "cbb" ? 40 : 0);
  return { lg, g, row, sim, now: Date.parse(g.startUtc) - 3 * 36e5 };
}

function world({ lg, g, row, sim, now }) {
  const iso = back => new Date(now - back * 6e4).toISOString(), teams = [g.away, g.home], byId = Object.fromEntries(teams.map(t => [t.id, t.abbr]));
  const gameFile = row && file(`data/sim${lg === "nba" ? "-nba" : ""}/${row.file}`);
  // The player the story is about: a simulated one where there is a simulator.
  const sims = gameFile ? gameFile.players.filter(p => p.team === "away").slice(0, 3) : [];
  const names = sims.length ? sims.map(p => p.name) : ["Alex Example", "Blair Sample", "Casey Test"], abbr = g.away.abbr;
  const article = (id, headline, back, team) => ({ id, headline, published: iso(back), type: "Story", links: { web: { href: "https://www.espn.com/story/" + id } }, categories: [{ type: "team", teamId: +team.id }] });
  const noList = lg === "cfb" || lg === "cbb";
  const hurt = (name, i, status) => ({ status, date: iso(60 + i), athlete: { displayName: name, team: { abbreviation: abbr }, position: { abbreviation: "WR" }, links: [{ href: `https://www.espn.com/x/player/_/id/${900 + i}/p` }] }, details: { side: "Left", type: "Knee", returnDate: "2027-01-05" }, shortComment: "" });
  const players = noList ? {} : E.players(lg, { injuries: [{ injuries: [hurt(names[0], 0, "Out"), hurt(names[1], 1, "Questionable")] }] });
  if (lg === "nfl") players["900"].club = { status: "Questionable", practice: "Limited", at: iso(120) }, players["900"].conflict = true;
  const change = noList ? null : { id: "900-out-test", at: iso(30), seen: iso(30), player: "900", name: names[0], team: abbr, pos: "WR", from: "questionable", to: "out", status: "Out", injury: "Left Knee", by: "Test Reporter", url: "https://www.espn.com/r", confirmed: false };
  const items = [
    ...(change ? [E.injuryItem(lg, change, "900", now, change)] : []),
    ...E.items(lg, { articles: [1, 2, 3, 4, 5, 6].map(i => article(i, `${g.away.name} note number ${i}`, 90 * i, g.away)).concat([article(7, `${g.home.name} sign a backup`, 200, g.home), article(8, `${names[2]} <img src=x onerror=alert(1)> to start`, 40, g.away), article(9, `${names[2]} could sign elsewhere, trade considered`, 400, g.away)]) }, byId, now),
    { id: "bad", kind: "news", tags: [], title: "A link we must not follow", at: iso(5), seen: iso(5), confidence: "reported", source: { name: "Bad", url: "javascript:alert(1)" }, teams: [abbr], players: [], game: null, change: null }
  ];
  const source = (coverage = "full", ago = 5) => ({ ok: true, at: coverage === "none" ? null : iso(ago), tried: iso(ago), error: null, count: 2, coverage });
  const news = { schema: 1, lg, updated: iso(5), sources: { news: source(), injuries: source(noList ? "none" : "full"), moves: source(noList ? "none" : "full") }, items, players, changes: change ? [change] : [] };
  const out = { news, headlines: { articles: [article(50, `${g.away.name} fresh from ESPN`, 2, g.away)] }, names };
  out.summary = { injuries: noList ? [] : teams.map((t, side) => ({ team: { abbreviation: t.abbr }, injuries: [{ athlete: { displayName: side ? "Home Regular" : names[0], position: { abbreviation: "WR" } }, status: side ? "Doubtful" : "Out", details: { type: "Knee", returnDate: "2027-01-05" } }] })), gameInfo: { weather: { temperature: 41, gust: 12, precipitation: 10, link: { href: "https://weather.example/x" } } }, header: { id: g.id, competitions: [{ competitors: teams.map((t, i) => ({ homeAway: i ? "home" : "away", team: { id: t.id, abbreviation: t.abbr } })) }] }, goalies: { homeTeam: { athletes: [{ displayName: "Home Keeper", starter: true }] }, awayTeam: { athletes: [{ displayName: "Away Keeper" }] } } };
  if (row) {
    const [a, b, c] = sims, stat = lg === "nba" ? "PTS" : Object.keys(b.stats).find(k => /RECY|RUSHY|PASSY/.test(k)) || Object.keys(b.stats)[0];
    const mean = p => p.stats[stat]?.mean ?? 10;
    const update = { at: iso(20), why: change ? [change] : [], line: [[row.home_by, row.total], [row.home_by + 1.5, row.total - 1]], score: [[row.score[0], row.score[1]], [row.score[0] + 1.2, row.score[1] - 2.1]], win: [row.win.home, row.win.home + .05], before_at: iso(300), players: [[a.id, a.name, g.away.abbr, stat, mean(a), 0], [b.id, b.name, g.away.abbr, stat, mean(b), mean(b) + 9], [c.id, c.name, g.away.abbr, stat, mean(c), mean(c) + 2]] };
    out.updates = { schema: 1, game: row.game, updates: [update], baseline: { at: iso(300), home_by: row.home_by, total: row.total, score: row.score, win: row.win.home, players: Object.fromEntries(sims.map(p => [p.id, { name: p.name, team: g.away.abbr, stats: { [stat]: mean(p) } }])) } };
    out.index = { ...sim, sample: false, games: sim.games.map(r => r.game === row.game ? { ...r, updates: `updates/${r.game}.updates.json` } : r) };
    out.game = { ...gameFile, scenarios: [{ id: b.id, name: b.name, team: "away", p: .6, players: [[b.id, b.name, stat, mean(b), 0], [a.id, a.name, stat, mean(a), mean(a) + 1], [c.id, c.name, stat, mean(c), mean(c) + 3]] }] };
    out.row = row;
  }
  return out;
}

const browser = await chromium.launch(), errors = [];
// broken: which answers fail or change. { file: 404, espn: 500, news(doc) }
async function open(spot, { width = 390, dark = false, broken = {} } = {}) {
  const w = world(spot), context = await browser.newContext({ viewport: { width, height: width > 800 ? 900 : 844 }, deviceScaleFactor: 2, timezoneId: "America/New_York" }), page = await context.newPage(), asked = [];
  await page.clock.setFixedTime(spot.now);
  page.on("pageerror", e => errors.push(String(e)));
  page.on("console", m => { if (m.type() === "error" && !(Object.keys(broken).length && /Failed to load resource/.test(m.text()))) errors.push(m.text()); });
  page.on("dialog", d => { errors.push("dialog: " + d.message()); d.dismiss(); });
  page.on("request", r => asked.push(r.url()));
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
  await page.route(/espn(cdn)?\.com/, route => {
    const u = route.request().url();
    if (/\/news\?team=/.test(u)) return broken.espn ? json(route, {}, broken.espn) : json(route, u.includes(`team=${spot.g.away.id}&`) ? w.headlines : { articles: [] });
    if (/\/summary\?event=/.test(u)) return broken.summary ? json(route, {}, broken.summary) : json(route, w.summary);
    return json(route, {});
  });
  await page.route(/data\/news\/\w+\.json/, route => {
    if (broken.file) return json(route, {}, broken.file);
    const doc = structuredClone(w.news);
    broken.news?.(doc);
    return json(route, route.request().url().endsWith(`/${spot.lg}.json`) ? doc : { ...doc, items: [], players: {} });
  });
  if (w.index) {
    const dir = spot.lg === "nba" ? "data/sim-nba/" : "data/sim/";
    await page.route(u => u.pathname.endsWith(dir + "index.json"), route => json(route, w.index));
    await page.route(u => u.pathname.endsWith(dir + w.row.file), route => json(route, w.game));
    await page.route(u => u.pathname.endsWith(`${dir}updates/${w.row.game}.updates.json`), route => json(route, w.updates));
  }
  await page.goto(url);
  await page.waitForFunction(() => typeof NewsPage !== "undefined" && typeof SimPage !== "undefined");
  return { page, context, asked, w };
}
const go = {
  game: (page, s) => page.evaluate(([lg, id]) => previewGame(lg, pfSchedule(lg).find(g => String(g.id) === id)), [s.lg, s.g.id]),
  team: (page, s) => page.evaluate(([lg, t]) => showClub(lg, t), [s.lg, s.g.away.abbr]),
  player: (page, s, w) => page.evaluate(([lg, name, team]) => pfStart({ lg, name, team }), [s.lg, w.names[0], s.g.away.abbr]),
  sim: async (page, s, w) => { await page.evaluate(id => openSim(false, "#sim/" + id), w.row.game); const summary = page.locator("#simView [data-hub=summary]"); await page.waitForSelector("#simView h1"); if (await summary.count()) await summary.click(); }
};
const section = page => page.locator(".np:visible").first();
const settle = async page => { await section(page).waitFor(); await page.waitForFunction(() => { const el = [...document.querySelectorAll(".np")].find(e => e.offsetParent); return el && !el.classList.contains("npWaiting") && el.querySelector(".npFoot"); }); await page.waitForTimeout(400); };
async function fits(page, where) {
  const wide = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth, ...[...document.querySelectorAll(".np *")].filter(e => e.offsetParent && !e.closest(".chips") && e.getBoundingClientRect().right > innerWidth + 1).map(e => e.className || e.tagName)]);
  assert.ok(wide[0] <= wide[1] && wide.length === 2, `${where} is too wide: ${wide}`);
}
const text = page => section(page).innerText();

// Every page of every league, both widths and both themes.
for (const lg of ["nfl", "nba", "nhl", "cfb", "cbb"]) for (const [width, dark] of [[390, false], [390, true], [1280, false], [1280, true]]) {
  const spot = pick(lg), { page, context, asked, w } = await open(spot, { width });
  await page.evaluate(dark => applyTheme(dark), dark);
  assert.ok(!asked.some(u => u.includes("data/news/")), "the home page doesn't read the news");
  for (const view of ["game", "team", "player", ...(w.row ? ["sim"] : [])]) {
    const where = `${lg} ${view} ${width}${dark ? " dark" : ""}`;
    await go[view](page, spot, w);
    await settle(page);
    const body = await text(page);
    assert.match(body, /News & Updates/, where);
    assert.ok(!/undefined|NaN|\[object/.test(body), where + ": " + body);
    assert.ok(!body.includes("—"), where + " has an em dash");
    await fits(page, where);
    const links = await section(page).locator("a").evaluateAll(a => a.map(x => [x.getAttribute("href"), x.target, x.rel]));
    assert.ok(links.every(([h, t, r]) => /^https?:/.test(h) && t === "_blank" && r === "noopener"), where + ": " + JSON.stringify(links));
    // Chips: each one shows only its kind, and a press keeps the focus.
    const chips = section(page).locator("[data-npfilter]"), n = await chips.count();
    for (let i = 0; i < n; i++) {
      await chips.nth(i).click();
      const kind = await chips.nth(i).getAttribute("data-npfilter"), kinds = await section(page).locator(".npKind").allInnerTexts(), count = +(await chips.nth(i).locator("small").innerText());
      assert.equal(await chips.nth(i).getAttribute("aria-pressed"), "true");
      assert.equal(kinds.length, Math.min(5, count), where + " " + kind);
      assert.ok((await chips.nth(i).boundingBox()).height >= 48);
      if (kind !== "all") assert.ok(kinds.every(k => new RegExp(kind === "injury" ? "Injury" : kind === "news" ? "News" : kind === "roster" ? "Roster|Coaching" : "Lineup", "i").test(k)), where + " " + kinds);
    }
    if (n) await chips.first().click();
    if (view === "team" || view === "game") {
      assert.match(body, /fresh from ESPN/, where + " has ESPN's newest");
      if (lg === "cfb" || lg === "cbb") assert.match(body, /ESPN keeps no injury list for college/, where);
      else assert.match(body, /Out · .*Knee[\s\S]*Expected back Jan 5/, where);
    }
    if (view === "game") {
      if (lg === "nhl") assert.match(body, /Starting goalies[\s\S]*Not announced yet[\s\S]*Home Keeper/);
      if (lg === "nba") assert.match(body, /Starters[\s\S]*Not announced yet/);
      if (lg === "cfb") assert.match(body, /Weather[\s\S]*41°F/);
      if (lg === "nba" || lg === "cbb") assert.ok(!/Weather/.test(body), "nothing about weather indoors");
      if (lg === "nfl") assert.match(body, /Inactives/);
    }
    if (w.row) {
      assert.match(body, /Changed the projection|The projection/, where);
      if (view !== "player") {
        assert.match(body, /The betting line also moved from .* to .*, so not all of this is the injury/, where);
        assert.match(body, /Projected score[\s\S]*→[\s\S]*fair price/i, where);
        await section(page).locator("summary").filter({ hasText: "Original and current" }).click();
        await fits(page, where + " open");
      }
      if (view !== "team") assert.match(body, /to play/, where + " scenarios");
    }
    if (lg === "nfl" && view === "player") assert.match(body, /Club report: Questionable, Limited[\s\S]*don't agree/);
    if (view === "player" && !(lg === "cfb" || lg === "cbb")) assert.match(body, /Out Left Knee[\s\S]*Reported by/, where);
    if (shots && (dark ? width === 390 : true)) await section(page).screenshot({ path: `${shots}/${lg}-${view}-${width}${dark ? "-dark" : ""}.png` });
  }
  await context.close();
}

// Show more, and Back brings the same filter back.
{
  const spot = pick("nfl"), { page, context, w } = await open(spot);
  await go.team(page, spot, w); await settle(page);
  const more = section(page).locator("[data-npmore]");
  assert.equal(await section(page).locator(".npRow").count(), 5);
  await more.click();
  assert.ok(await section(page).locator(".npRow").count() > 5);
  assert.equal(await page.evaluate(() => document.activeElement.dataset.npmore), "", "focus stays on the button");
  await section(page).locator("[data-npfilter=roster]").click();
  await go.game(page, spot, w); await settle(page);
  await page.goBack(); await settle(page);
  assert.equal(await section(page).locator("[data-npfilter=roster]").getAttribute("aria-pressed"), "true", "Back keeps the filter");
  await go.game(page, spot, w); await settle(page);
  assert.ok(await page.locator("#previewView .np").isVisible(), "News is on the Summary tab");
  await page.goBack(); await page.goForward(); await settle(page);
  assert.equal(await page.locator("#previewView .np").count(), 1);
  await context.close();
}

// What can go wrong. Never "no injuries" when we can't know.
const never = body => assert.ok(!/lists no injuries|Not on ESPN's injury list|Nothing new in the last/.test(body), body);
const fails = [
  ["saved file missing", { file: 404 }, /Saved news and injury lists aren't available/],
  ["saved file and ESPN fail", { file: 500, espn: 500, summary: 500 }, /We couldn't get any news right now/],
  ["stale", { news: d => { for (const s of Object.values(d.sources)) s.at = new Date(Date.parse(s.at) - 6 * 36e5).toISOString(); d.players = {}; d.items = []; }, espn: 500, summary: 500 }, /Injury list last checked .* This may be out of date/],
  ["source failed", { news: d => { d.sources.injuries.ok = false; d.players = {}; }, summary: 500 }, /The last injury list check failed/],
  ["ESPN unreachable", { espn: 500 }, /Couldn't reach ESPN just now, so these are the saved headlines/]
];
for (const [name, broken, says] of fails) for (const view of ["game", "team", "player"]) {
  const spot = pick("nhl"), { page, context, w } = await open(spot, { broken });
  await go[view](page, spot, w); await settle(page);
  const body = await text(page);
  if (!(name === "source failed" && view === "game")) assert.match(body, says, name + " " + view);
  else assert.match(body, says);
  if (name !== "ESPN unreachable") never(body);
  await fits(page, name);
  if (shots && view === "game") await section(page).screenshot({ path: `${shots}/fail-${name.replaceAll(" ", "-")}.png` });
  await context.close();
}
{
  const spot = pick("nhl"), { page, context, w } = await open(spot, { broken: { news: d => { d.items = []; d.players = {}; }, espn: 500 } });
  await go.player(page, spot, w); await settle(page);
  assert.match(await text(page), /Nothing new in the last two weeks/);
  assert.equal(await section(page).locator("[data-npfilter]").count(), 0, "no chips without news");
  await context.close();
}

// Soccer, under the day's matches, and the Info tab of a game just played.
for (const width of [390, 1280]) {
  const spot = pick("nba"), { page, context } = await open(spot, { width });
  await page.click(width < 761 ? "#phoneTabs [data-go=games]" : "#phoneTabs [data-go=games]");
  await page.click("#scoresBar [data-league-tab=soccer]");
  await settle(page); await fits(page, "soccer");
  assert.match(await text(page), /News & Updates/);
  if (shots) await section(page).screenshot({ path: `${shots}/soccer-${width}.png` });
  const id = await page.evaluate(() => { const g = EMBEDDED_DATA.nba.find(g => pfSchedule("nba").some(s => String(s.id) === String(g.id))); return g && [g.id, pfSchedule("nba").find(s => String(s.id) === String(g.id)).startUtc]; });
  if (id) {
    await page.clock.setFixedTime(Date.parse(id[1]) + 4 * 36e5);
    await page.evaluate(id => { state.league = "nba"; state.gameId = id; state.view = "explorer"; render(); }, id[0]);
    if (width < 761) { assert.ok(!await page.locator("#gameNews .np").isVisible(), "only under Info"); await page.click("#phoneSections [data-tab=info]"); }
    await page.locator("#gameNews .np").waitFor(); await page.waitForTimeout(800); await fits(page, "live game");
    assert.match(await page.locator("#gameNews").innerText(), /News & Updates/);
    if (shots) await page.locator("#gameNews .np").screenshot({ path: `${shots}/live-${width}.png` });
    // An old game has no news to show.
    await page.clock.setFixedTime(Date.parse(id[1]) + 200 * 36e5);
    await page.evaluate(() => render());
    assert.equal(await page.locator("#gameNews .np").count(), 0);
  }
  await context.close();
}

await browser.close();
assert.deepEqual(errors, []);
console.log("News & Updates works on every page");
