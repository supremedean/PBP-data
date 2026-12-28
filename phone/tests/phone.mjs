// The phone page, the sender in Cloudflare's own runtime and the service worker together, by hand:
//   npx wrangler deploy --dry-run --outdir /tmp/sender
//   MINIFLARE=<folder>/node_modules/miniflare node phone/tests/phone.mjs /tmp/sender/worker.js [folder for pictures]
// The site is this folder, ESPN is real (through curl), and a stand-in plays the push service: it decrypts each message as a phone would
// and hands it to the service worker. Only the trip through Apple's or Google's own servers is left out.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { promisify } from "node:util";
import { b64, unb64 } from "../sender/push.js";

const need = createRequire(import.meta.url), { chromium } = need("playwright"), { Miniflare, Response, convertV4MiniflareOptions } = need(process.env.MINIFLARE || "miniflare"), [script, out] = process.argv.slice(2), curl = promisify(execFile);
const TYPES = { html: "text/html", js: "text/javascript", css: "text/css", json: "application/json", png: "image/png", woff2: "font/woff2", webmanifest: "application/manifest+json" }, notes = { schema: 1, alerts: [] };
const server = createServer(async (q, r) => {
  const path = decodeURIComponent(new URL(q.url, "http://x").pathname).replace(/^\/site\//, "");
  if (path === "data/alerts/nfl.json") return r.setHeader("content-type", "application/json").end(JSON.stringify(notes));
  try { const body = await readFile(new URL("../../" + path, import.meta.url)); r.setHeader("content-type", TYPES[path.split(".").at(-1)] || "text/plain").end(body); } catch { r.statusCode = 404; r.end(); }
}).listen(8123);

// The phone's half of the keys, and the decryption a browser does (RFC 8291).
const curve = { name: "ECDH", namedCurve: "P-256" }, phone = await crypto.subtle.generateKey(curve, true, ["deriveBits"]), auth = crypto.getRandomValues(new Uint8Array(16)), pub = new Uint8Array(await crypto.subtle.exportKey("raw", phone.publicKey)), enc = s => new TextEncoder().encode(s);
const sub = { endpoint: "https://fcm.googleapis.com/fcm/send/stand-in", keys: { p256dh: b64(pub), auth: b64(auth) } }, hkdf = async (salt, ikm, info, n) => new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]), n * 8));
async function decrypt(body) {
  const salt = body.slice(0, 16), theirs = body.slice(21, 86), shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: await crypto.subtle.importKey("raw", theirs, curve, false, []) }, phone.privateKey, 256));
  const ikm = await hkdf(auth, shared, Buffer.concat([enc("WebPush: info\0"), pub, theirs]), 32), key = await crypto.subtle.importKey("raw", await hkdf(salt, ikm, enc("Content-Encoding: aes128gcm\0"), 16), "AES-GCM", false, ["decrypt"]);
  const plain = new Uint8Array(await crypto.subtle.decrypt({ name: "AES-GCM", iv: await hkdf(salt, ikm, enc("Content-Encoding: nonce\0"), 12) }, key, body.slice(86)));
  assert.equal(plain.at(-1), 2); return new TextDecoder().decode(plain.slice(0, -1));
}
const got = [];
const mf = new Miniflare(convertV4MiniflareOptions({
  modules: [{ type: "ESModule", path: "worker.js", contents: await readFile(script, "utf8") }], compatibilityDate: "2026-12-01", port: 8787, durableObjects: { SENDER: { className: "AlertSender", useSQLite: true } }, bindings: { SITE: "http://localhost:8123/site/", SETUP_CODE: "a code" },
  async outboundService(q) {
    const u = new URL(q.url);
    if (u.hostname === "fcm.googleapis.com") {
      const [, token, key] = q.headers.get("authorization").match(/^vapid t=(\S+), k=(\S+)$/), [h, p, s] = token.split("."), claims = JSON.parse(Buffer.from(p, "base64url"));
      assert.ok(await crypto.subtle.verify({ name: "ECDSA", hash: "SHA-256" }, await crypto.subtle.importKey("raw", unb64(key), { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]), unb64(s), enc(h + "." + p)), "signed with the key the phone was given");
      assert.equal(claims.aud, "https://fcm.googleapis.com"); assert.ok(claims.exp * 1000 - Date.now() < 86400000); assert.ok(Number(q.headers.get("ttl")) > 0);
      got.push(await decrypt(new Uint8Array(await q.arrayBuffer()))); return new Response(null, { status: 201 });
    }
    if (u.hostname === "localhost") { const r = await fetch(q.url); return new Response(await r.arrayBuffer(), { status: r.status }); }
    try { return new Response((await curl("curl", ["-sf", "--max-time", "15", q.url], { maxBuffer: 1e8 })).stdout, { status: 200 }); } catch { return new Response("", { status: 502 }); }
  },
}));
await mf.ready;

const browser = await chromium.launch({ channel: "chromium" }), errors = [], wait = ms => new Promise(r => setTimeout(r, ms)), until = async (f, what, ms = 15000) => { for (const end = Date.now() + ms; Date.now() < end; await wait(100)) if (await f()) return; assert.fail("waited for " + what); };
async function open({ app, width = 390, ua }) {
  const context = await browser.newContext({ viewport: { width, height: 844 }, timezoneId: "America/New_York", deviceScaleFactor: 2, isMobile: true, hasTouch: true, ...(ua ? { userAgent: ua } : {}) });
  await context.grantPermissions(["notifications"], { origin: "http://localhost:8123" });
  await context.addInitScript(([app, sub]) => {
    if (app) Object.defineProperty(navigator, "standalone", { value: true });
    const fake = { endpoint: sub.endpoint, toJSON: () => sub, unsubscribe: async () => { localStorage.removeItem("test-sub"); return true; } };
    if (window.PushManager) { PushManager.prototype.subscribe = async o => { if (o.applicationServerKey.length !== 65) throw Error("bad key"); localStorage.setItem("test-sub", 1); return fake; }; PushManager.prototype.getSubscription = async () => localStorage.getItem("test-sub") ? fake : null; }
  }, [app, sub]);
  await context.route("https://site.api.espn.com/**", async r => { try { r.fulfill({ body: (await curl("curl", ["-sf", "--max-time", "20", r.request().url()], { maxBuffer: 1e8 })).stdout, contentType: "application/json", headers: { "access-control-allow-origin": "*" } }); } catch { r.abort(); } });
  const page = await context.newPage(); page.on("pageerror", e => errors.push(e.message)); return { context, page };
}
const URL_ = "http://localhost:8123/site/phone.html", fits = p => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), shot = (p, name) => out && p.screenshot({ path: `${out}/${name}.png`, fullPage: true });
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 Mobile/15E148 Safari/604.1";
for (const [name, ua, has, not] of [["iphone", IPHONE, "Add to Home Screen", "Chrome"], ["android", "Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36", "Add to Home screen", "Safari"]]) {
  const { page, context } = await open({ ua, width: 320 }); await page.goto(URL_); await page.locator("h1").waitFor(); await wait(300); const t = await page.locator("#phone").innerText(); assert.ok(t.includes(has) && !t.includes(not), t); assert.ok(await fits(page)); await shot(page, "install-" + name); await context.close();
}

const { page, context } = await open({ app: true, ua: IPHONE }), errorsHere = page.locator(".say");
await page.goto(URL_); await page.locator("input[name=code]").fill("wrong"); await page.locator("input[name=sender]").fill("example.com"); await page.locator("button.go").click(); await until(async () => /ends in workers\.dev/.test(await errorsHere.innerText()), "the wrong address message"); await page.locator("input[name=sender]").fill(" http://localhost:8787/ "); await page.locator("button.go").click(); await until(async () => /isn't right/.test(await errorsHere.innerText()), "the wrong code message");
assert.ok(await fits(page)); await shot(page, "setup");
await page.locator("input[name=code]").fill("a code"); await page.locator("button.go").click(); await page.locator("#test").waitFor(); assert.match(await errorsHere.first().innerText(), /Alerts are on/);

// Own alerts: one built by hand, then a bet slip. The slip is drawn here from tonight's or tomorrow's real games, in two sportsbooks' styles.
const name = l => page.locator(`form [name="${l}"]`), saved = page.locator(".rows [data-drop]");
await page.locator("#addOwn").click(); await until(async () => await name("team").locator("option").count() === 33, "the teams"); await name("team").selectOption({ label: "Kansas City Chiefs" }); await until(async () => await name("player").locator("option").count() > 40, "the players"); await shot(page, "add-team");
await name("player").selectOption({ label: "Patrick Mahomes" }); await name("stat").selectOption("PASSY"); await page.locator("form button.go").click(); await until(async () => /Type the line/.test(await errorsHere.innerText()), "the missing line message"); await name("line").fill("249.5"); assert.ok(await fits(page)); await shot(page, "add-player"); await page.locator("form button.go").click();
await saved.first().waitFor(); assert.match(await page.locator("#phone").innerText(), /Patrick Mahomes \(KC\)\s+Bet: over 249\.5 passing yards/);
const today = d => new Date(Date.now() + d * 864e5).toLocaleDateString("en-CA", { timeZone: "America/New_York" }).replace(/-/g, ""), json = async u => JSON.parse((await curl("curl", ["-sf", "https://site.api.espn.com/apis/site/v2/sports/" + u], { maxBuffer: 1e8 })).stdout);
const soon = async (path, d) => (await Promise.all(Array.from({ length: d + 1 }, (_, i) => json(`${path}/scoreboard?dates=${today(i)}`)))).flatMap(x => x.events).find(e => e.status.type.state === "pre"), men = async (path, team, n) => (await json(`${path}/teams/${team}/roster`)).athletes.flatMap(a => a.items || a).filter(a => /^(QB|WR|TE|RB|G|F|C|PG|SG|SF|PF)$/.test(a.position?.abbreviation)).slice(0, n).map(a => a.displayName);
const nfl = await soon("football/nfl", 6), nba = await soon("basketball/nba", 1), at = e => ["away", "home"].map(k => e.competitions[0].competitors.find(c => c.homeAway === k).team), [fa, fh] = at(nfl), [ba, bh] = at(nba), [q, k] = await men("football/nfl", fa.id, 2), [w1] = await men("football/nfl", fh.id, 1), [g1, g2] = await men("basketball/nba", ba.id, 2);
const SLIPS = {
  dark: { css: "background:#101214;color:#f3f3f3", dim: "#9aa0a6", rows: [["SGPx 5 Picks", "+1450", 1], [`${fa.abbreviation} @ ${fh.abbreviation}`, "", 0], ["Over 24.5", "", 1], [`${q} - Rushing Yards`, "", 0], ["Under 3.5", "", 1], [`${k} - Receptions`, "", 0], ["Anytime Touchdown Scorer", "", 0], [w1, "", 1], [`${ba.abbreviation} @ ${bh.abbreviation}`, "", 0], ["Over 17.5", "", 1], [`${g1} - Points`, "", 0], ["Over 8.5", "", 1], [`${g2} - Pts + Reb + Ast`, "", 0], ["Wager: $10.00", "To Pay: $155.00", 0]], want: [[q, "RUSHY", "24.5", "1"], [k, "REC", "3.5", ""], [w1, "TD", "0.5", "1"], [g1, "PTS", "17.5", "1"], [g2, "PRA", "8.5", "1"]] },
  light: { css: "background:#fff;color:#1b1f23", dim: "#5b6670", rows: [["4 Leg Parlay", "+980", 1], [q, "", 1], ["25+ Rushing Yards", "", 0], [k, "", 1], ["40+ Receiving Yards", "", 0], [g1, "", 1], ["To Score 20+ Points", "", 0], [fh.displayName, "-3.5", 1], ["Spread", "-110", 0], [`${fa.displayName} @ ${fh.displayName}`, "", 0], ["$5.00", "$54.00", 1], ["TOTAL WAGER", "TOTAL PAYOUT", 0]], want: [[q, "RUSHY", "24.5", "1"], [k, "RECY", "39.5", "1"], [g1, "PTS", "19.5", "1"], [fh.displayName, null, "-3.5", null]] },
};
for (const [style, { css, dim, rows, want }] of Object.entries(SLIPS)) {
  const draw = await browser.newPage({ viewport: { width: 393, height: 700 }, deviceScaleFactor: 3 }); await draw.setContent(`<body style="margin:0;padding:22px;font:17px/1.5 -apple-system,Helvetica,Arial,sans-serif;${css}">${rows.map(([l, r, b]) => `<div style="display:flex;justify-content:space-between;margin:${b ? 9 : 1}px 0;${b ? "font-weight:700" : `font-size:14px;color:${dim}`}"><span>${l}</span><span>${r}</span></div>`).join("")}</body>`); const pic = await draw.screenshot({ path: out && `${out}/slip-${style}.png` }); await draw.close();
  await page.locator("#addSlip").click(); const from = Date.now(); await page.locator("input[type=file]").setInputFiles({ name: "slip.png", mimeType: "image/png", buffer: pic }); await until(async () => await page.locator("#save").count() || await page.locator(".say.bad").count() && await errorsHere.first().innerText(), "the slip", 90000);
  const legs = await page.locator(".legs fieldset").evaluateAll(els => els.map(e => [e.querySelector("b").textContent, ...["stat", "line", "over"].map(n => e.querySelector(`[name=${n}]`)?.value ?? null)]));
  console.log(style, "slip read in", Math.round((Date.now() - from) / 1000), "s:", JSON.stringify(legs)); assert.deepEqual(legs.map(String).sort(), want.map(String).sort()); assert.ok(await fits(page)); await shot(page, "slip-" + style + "-check");
  const had = style === "dark" ? 1 : 0; if (style === "dark") { await page.locator("#save").click(); await until(async () => await saved.count() === had + want.length, "the saved bets"); await shot(page, "own-alerts"); } else await page.locator("#back").click();
}
await page.setViewportSize({ width: 320, height: 800 }); await page.locator("#addSlip").click(); await page.locator("summary").click(); await page.locator("textarea").fill(`${q}\n25+ Rushing Yards\nSomeone Unknown\n30+ Receiving Yards`); await page.locator("#read").click(); await page.locator("#save").waitFor(); assert.match(await page.locator("#found").innerText(), /no player or team was found: 30\+/); assert.ok(await fits(page), "fits a narrow phone"); await page.locator("#back").click(); assert.ok(await fits(page)); await page.setViewportSize({ width: 390, height: 844 });
await context.grantPermissions(["notifications", "clipboard-read", "clipboard-write"], { origin: "http://localhost:8123" }); await page.locator("#widget").click(); await page.locator("#copy:enabled").click(); await until(async () => await page.locator("#copy").innerText() === "Copied", "the copy"); const code = await page.evaluate(() => navigator.clipboard.readText()); assert.match(code, /SENDER = "http:\/\/localhost:8787", KEY = "\w{48}"/); await shot(page, "widget-steps"); await page.locator("#back").click();
const feed = await (await fetch("http://localhost:8787/widget", { headers: { Authorization: "Bearer " + code.match(/KEY = "(\w+)"/)[1] } })).json(); assert.ok(Array.isArray(feed.plays)); assert.equal((await fetch("http://localhost:8787/widget")).status, 401);
for (let n = await saved.count(); n; n--) { await saved.first().click(); await until(async () => await saved.count() === n - 1, "the removal"); }

// A test alert: sent, decrypted, shown by the service worker, tapped, counted.
const cdp = await context.newCDPSession(page), regs = []; cdp.on("ServiceWorker.workerRegistrationUpdated", e => regs.push(...e.registrations)); await cdp.send("ServiceWorker.enable"); await until(() => regs.length, "the service worker");
const deliver = data => cdp.send("ServiceWorker.deliverPushMessage", { origin: "http://localhost:8123", registrationId: regs.at(-1).registrationId, data }), sw = context.serviceWorkers()[0], shown = () => sw.evaluate(async () => (await self.registration.getNotifications()).map(n => ({ title: n.title, body: n.body, tag: n.tag, data: n.data })));
const before = got.length; await page.locator("#test").click(); await until(() => got.length > before, "the test alert"); await deliver(got.at(-1));
await until(async () => (await shown()).some(n => n.title === "Test alert"), "the notification");
// An injury note, exactly as phone/news.py wrote it for Christmas Day's game, but for a game still to come.
notes.alerts.push({ id: "x|home|1-out", at: new Date().toISOString(), league: "nfl", game: "2026_16_JAX_DAL", kickoff: "2099-01-01T00:00:00Z", title: "CHI: Colston Loveland out", body: "GB at CHI. Colston Loveland was projected for 34 receiving yards. No teammate's projection moved much." });
await page.locator('[name="quiet"]').uncheck(); for (const k of ["nba", "nhl", "cbb"]) await page.locator(`[data-chip=leagues][data-k=${k}]`).click();
await until(() => got.some(m => /Loveland/.test(m)), "the injury alert", 30000);
const hurt = got.find(m => /Loveland/.test(m)); await deliver(hurt); await until(async () => (await shown()).some(n => /Loveland/.test(n.title)), "the injury notification");
const tap = sw.evaluate(async () => { const n = (await self.registration.getNotifications()).find(n => /Loveland/.test(n.title)); self.dispatchEvent(new NotificationEvent("notificationclick", { notification: n })); });
await tap; await until(() => context.pages().some(p => /index\.html\?from=\w+#sim\/2026_16_JAX_DAL/.test(p.url())), "the game's page"); const site = context.pages().find(p => /#sim/.test(p.url()));
await until(async () => /Jaguars|JAX/.test(await site.locator("body").innerText()), "the simulation");
await site.locator("#alertsButton").click(); assert.match(await site.locator("#alertsPanel").innerText(), /Phone alerts also reach you/); await shot(site, "after-tap"); await site.locator("#alertsPanel a").click(); await site.locator("#test").waitFor();
const text = await site.locator("#phone").innerText(); assert.match(text, /Injuries that move a projection\s+1\s+1/, "sent and opened are counted"); assert.match(text, /held back|Latest/); assert.ok(await fits(site)); assert.equal(await site.locator("[name=quiet]").isChecked(), false); await shot(site, "settings");
// The next start goes straight to the site, and disconnecting ends it.
await site.goto(URL_); await site.waitForURL(/index\.html/); await site.goto(URL_ + "#settings"); await site.locator("#off").click(); await site.locator("input[name=code]").waitFor();
console.log("messages the phone got:"); for (const m of got) { const x = JSON.parse(m); console.log(" ", x.title, "|", x.body); }
await browser.close(); await mf.dispose(); server.close(); assert.deepEqual(errors, []); console.log("the phone page holds");
