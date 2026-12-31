// The alert sender on Cloudflare's free plan. One small object with its own storage holds the phones and wakes itself: every 30 seconds
// while games are on, every 2 minutes otherwise. phone/README.md says how to set it up.
import { DurableObject } from "cloudflare:workers";
import { Sender } from "./core.js";
import { sendPush } from "./push.js";
import { guard, price } from "./sgp.js";

async function get(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(10000) });
  if (!res.ok) { await res.body?.cancel(); throw Object.assign(Error(`${new URL(url).hostname} answered ${res.status}`), { status: res.status }); }
  return res.json();
}

export class AlertSender extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sender = new Sender({ sql: (q, ...v) => ctx.storage.sql.exec(q, ...v).toArray(), get, push: sendPush, site: env.SITE, code: env.SETUP_CODE });
  }
  async call(method, path, token, body) {
    try {
      const data = await this.sender.handle(method, path, token, body);
      if (method === "POST" && ["/pair", "/watch"].includes(path) || method === "PUT") await this.ctx.storage.setAlarm(Date.now() + 1000);
      return { status: 200, data };
    } catch (e) {
      if (!e.status) console.error(e);
      return { status: e.status || 500, data: { error: e.status ? e.message : "Something went wrong in the sender." } };
    }
  }
  // Counted here because this object is the one thing with storage.
  async parlay(code, body) {
    try {
      await guard(this.ctx.storage, this.env.SGP_CODE, code, Date.now());
      return { status: 200, data: await price({ fetch: (...a) => fetch(...a), key: this.env.PROPLINE_API_KEY }, body) };
    } catch (e) {
      if (!e.status) console.error(e.message);
      return { status: e.status || 500, data: { error: e.status ? e.message : "Something went wrong getting the price." } };
    }
  }
  async alarm() {
    let wait = 120000;
    try { wait = await this.sender.tick(); } catch (e) { console.error(e); }
    if (wait) await this.ctx.storage.setAlarm(Date.now() + wait);
  }
  // Called by the clock, in case the object ever stopped waking itself.
  async wake() {
    const at = await this.ctx.storage.getAlarm();
    if (!at || at < Date.now() - 300000) await this.ctx.storage.setAlarm(Date.now() + 1000);
  }
}

const sender = env => env.SENDER.get(env.SENDER.idFromName("main"));

export default {
  async fetch(request, env) {
    const url = new URL(request.url), allowed = new URL(env.SITE).origin, headers = { "Access-Control-Allow-Origin": allowed, "Access-Control-Allow-Headers": "authorization, content-type", "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE", "Access-Control-Max-Age": "86400", "Cache-Control": "no-store", Vary: "Origin" };
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers });
    if (url.pathname === "/") return new Response("Play by Play alert sender. It is running.", { headers });
    let body = {};
    if (request.method === "POST" || request.method === "PUT") {
      const text = await request.text();
      try { if (text.length > 20000) throw 0; body = JSON.parse(text || "{}") || {}; } catch { return Response.json({ error: "Bad request" }, { status: 400, headers }); }
    }
    const token = (request.headers.get("Authorization") || "").replace(/^Bearer /, "");
    const { status, data } = url.pathname === "/sgp" && request.method === "POST" ? await sender(env).parlay(token, body) : await sender(env).call(request.method, url.pathname, token, body);
    return Response.json(data, { status, headers });
  },
  async scheduled(event, env) { await sender(env).wake(); },
};
