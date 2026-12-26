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
  const context = await browser.newContext({ viewport: { width, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, ...(ua ? { userAgent: ua } : {}) });
  await context.grantPermissions(["notifications"], { origin: "http://localhost:8123" });
  await context.addInitScript(([app, sub]) => {
    if (app) Object.defineProperty(navigator, "standalone", { value: true });
    const fake = { endpoint: sub.endpoint, toJSON: () => sub, unsubscribe: async () => { localStorage.removeItem("test-sub"); return true; } };
    if (window.PushManager) { PushManager.prototype.subscribe = async o => { if (o.applicationServerKey.length !== 65) throw Error("bad key"); localStorage.setItem("test-sub", 1); return fake; }; PushManager.prototype.getSubscription = async () => localStorage.getItem("test-sub") ? fake : null; }
  }, [app, sub]);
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
