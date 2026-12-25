// Opens every Tennis page on phone and desktop widths. Needs Playwright and a served copy of the site.
// Run: node tennis/tests/phone.mjs http://localhost:8123/index.html [folder for screenshots]
// ESPN is asked once per address and its answers are reused. Live play is made from a finished day, so it can be checked in any season.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright"), [, , site, shots] = process.argv, browser = await chromium.launch(), saved = new Map();
let live = false;
const espn = async url => { if (!saved.has(url)) { const r = await fetch(url); saved.set(url, await r.text()); } return saved.get(url); };
// One finished match goes back to the middle of its second set.
const playing = text => { const d = JSON.parse(text); for (const e of d.events || []) for (const g of e.groupings || []) for (const c of g.competitions) if (c.id === "184599" || c.round?.displayName === "Final") { c.status.type = { ...c.status.type, name: "STATUS_IN_PROGRESS", state: "in", shortDetail: "2nd Set" }; for (const p of c.competitors) { delete p.winner; p.linescores = p.linescores?.slice(0, 2); } } return JSON.stringify(d); };
for (const [width, height] of [[320, 700], [390, 844], [1280, 900]]) {
  const phone = width < 800, page = await (await browser.newContext({ viewport: { width, height }, hasTouch: phone, isMobile: phone, deviceScaleFactor: 2 })).newPage(), errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.route(u => u.host !== new URL(site).host, async r => { const u = r.request().url(); if (!/espn\.com\/.*tennis/.test(u)) return r.abort(); const t = await espn(u); await r.fulfill({ contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: live ? playing(t) : t }); });
  const text = s => page.locator(s).first().innerText(), ready = s => page.waitForSelector("#tennisView " + s, { timeout: 30000 });
  const check = async name => {
    const bad = await page.evaluate(() => { const out = [], v = document.getElementById("tennisView"); if (v.scrollWidth > innerWidth + 1) out.push("wider than the screen"); for (const e of v.children) if (e.getBoundingClientRect().right > innerWidth + 1) out.push("sticks out: " + e.className); if (/undefined|NaN|\[object/.test(v.innerText)) out.push("broken text: " + v.innerText.match(/.{30}(undefined|NaN|\[object).{20}/s)?.[0]); for (const b of v.querySelectorAll("button:not(.tnName)")) if (b.getBoundingClientRect().height < 43) out.push("small button " + b.textContent); return out; });
    assert.deepEqual(bad, [], `${name} at ${width}px`); if (shots) await page.screenshot({ path: `${shots}/${name}-${width}.png`, fullPage: false });
  };
  await page.goto(site + "#nba"); await page.locator(phone ? "#phoneTabs [data-go=tennis]" : "#leagueBtnTennis").click();
  await ready(".tnMatch, #tennisView .smCard"); await check("today"); assert.equal(await page.evaluate(() => location.hash), "#tennis");
  await page.goto(site + "#tennis/day/2026-09-10"); await page.reload(); await ready(".tnPct:not(:empty)"); await check("day");
  await page.locator("[data-sex=wta]").click(); assert.ok(!/Men ·/.test((await text("#tennisView")).replace(/Women/g, ""))); await page.locator("[data-sex=all]").click();
  await page.locator(".tnMatch[data-match]").first().click(); await ready(".smWinText"); await check("match"); assert.match(await text(".smWinText"), /%/);
  const row = page.locator(".tnTable tr", { hasText: "First set total games" }).first(), all = await row.innerText(); await page.locator("[data-court=Clay]").click(); await page.waitForFunction(o => [...document.querySelectorAll(".tnTable tr")].find(r => /First set total games/.test(r.innerText)).innerText !== o, all);
  if (shots) await page.screenshot({ path: `${shots}/match-full-${width}.png`, fullPage: true });
  await page.locator(".tnLinks .tnName").first().click(); await ready("[data-band]"); await page.locator("[data-court=All]").click(); await check("player"); if (shots) await page.screenshot({ path: `${shots}/player-full-${width}.png`, fullPage: true });
  await page.locator("[data-band='50']").click(); await ready("[data-band='50'][aria-pressed=true]"); await page.fill("#tnRank", "12"); await page.locator("#tnRank").blur(); await page.waitForFunction(() => /\/12$/.test(location.hash));
  await page.goBack(); await page.goBack(); await ready(".smWinText"); await page.locator("[data-back]").click(); await ready(".tnGrid");
  await page.locator("[data-top=players]").click(); await ready("#tnFind"); await check("players"); await page.fill("#tnFind", "swiatek"); await page.waitForFunction(() => /Nobody/.test(document.getElementById("tennisView").innerText)); await page.locator("[data-tour=wta]").click(); await page.waitForFunction(() => /Swiatek|Świątek/.test(document.getElementById("tennisView").innerText));
  live = true; await page.goto("about:blank"); await page.goto(site + "#tennis/day/2026-09-13"); await ready(".tnLive"); await check("live"); await page.locator(".tnMatch.on").first().click(); await ready(".smWinText"); await check("live-match"); live = false;
  // Leaving the tab, and the league buttons from it.
  await page.locator(phone ? "#phoneTabs [data-go=nba]" : "#leagueBtnNba").click(); assert.ok(await page.evaluate(() => tennisView.classList.contains("hidden") && !document.body.classList.contains("onTennis") && !scoreboardView.classList.contains("hidden")));
  assert.deepEqual(errors, []); console.log(`${width}px: every tennis page works`); await page.close();
}
await browser.close();
