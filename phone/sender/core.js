// What the alert sender does, apart from Cloudflare: which phones are signed up, what is worth sending, and the limits on it.
// worker.js runs it on Cloudflare. The tests run it on Node with a made-up clock, site and push service.
import Alerts from "../../alerts.js";
import { newKeys, validSub } from "./push.js";

const MINUTE = 60000, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const LIVE = 30000, IDLE = 5 * MINUTE;      // how often to read a league with games on, and one without
const SITE = 2 * MINUTE;                     // how often to look for new injury notes and lists
const FETCHES = 40;                          // Cloudflare's free plan allows 50 for each look, and sending needs some
const RESERVE = 5;                           // of the day's limit, kept for injuries and the top 10
const PHONES = 5, WRONG_CODES = 10;          // sign-ups, and wrong codes allowed in an hour
const ET = "America/New_York";
export const KINDS = ["injury", "top10", "big"];
const DEFAULTS = { injury: true, top10: true, big: true, sims: ["nfl", "nba"], leagues: ["nfl"], limit: 20, quiet: true, from: "23:30", to: "08:00", tz: ET };
const STAT = { PASSY: "passing yards", CMP: "completions", ATT: "pass attempts", PASSTD: "passing TDs", INT: "interceptions", RUSHY: "rushing yards", RUSH: "carries", LONGRUSH: "longest rush", RECY: "receiving yards", REC: "receptions", LONGREC: "longest reception", TD: "touchdowns", FGM: "field goals", KPTS: "kicking points" };
const NBA_STAT = { PTS: "points", REB: "rebounds", AST: "assists", "3PM": "threes", PRA: "points + rebounds + assists", "P+R": "points + rebounds", "P+A": "points + assists", "R+A": "rebounds + assists", STL: "steals", BLK: "blocks", TOV: "turnovers" };

// ---- time

const parts = (at, tz) => Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(at).map(p => [p.type, p.value]));
export const dayOf = (at, tz) => { const p = parts(at, tz); return `${p.year}-${p.month}-${p.day}`; };
export const timeOf = (at, tz) => { const p = parts(at, tz); return `${p.hour}:${p.minute}`; };
export function isQuiet(s, at) {
  if (!s.quiet || s.from === s.to) return false;
  const t = timeOf(at, s.tz);
  return s.from < s.to ? t >= s.from && t < s.to : t >= s.from || t < s.to;
}

// Only known settings, with sound values, whatever the page sent.
export function clean(x, old = DEFAULTS) {
  const v = { ...old, ...(x && typeof x === "object" ? x : {}) }, clock = (t, d) => /^([01]\d|2[0-3]):[0-5]\d$/.test(t) ? t : d;
  let tz = old.tz;
  try { new Intl.DateTimeFormat("en", { timeZone: v.tz }); if (typeof v.tz === "string") tz = v.tz; } catch {}
  const among = (list, all) => Array.isArray(list) ? all.filter(k => list.includes(k)) : [];
  return { injury: v.injury === true, top10: v.top10 === true, big: v.big === true, quiet: v.quiet === true, sims: among(v.sims, ["nfl", "nba"]), leagues: among(v.leagues, Object.keys(Alerts.NAMES)), limit: [10, 20, 40].includes(v.limit) ? v.limit : old.limit, from: clock(v.from, old.from), to: clock(v.to, old.to), tz };
}

// ---- what to say

// The list is ready once it was saved after 8 am Eastern on its day and is full, or two hours before the first game whatever it holds. Only games still to come are named.
export function topTen(league, list, at) {
  const rows = list?.rows || [], day = dayOf(at, ET);
  if (list?.day !== day || rows.length < 3) return null;
  const starts = rows.map(r => Date.parse(r.kickoff)), saved = Date.parse(list.saved);
  const fresh = rows.length >= 10 && dayOf(saved, ET) === day && timeOf(saved, ET) >= "08:00";
  if (!fresh && at < Math.min(...starts) - 2 * HOUR) return null;
  if (Math.max(...starts) <= at) return null;
  const name = r => `${r.name} ${r.over ? "over" : "under"} ${r.line} ${(league === "nba" ? NBA_STAT : STAT)[r.stat] || r.stat}`;
  return { kind: "top10", key: `top10|${league}|${day}`, title: `${league.toUpperCase()} top 10 props are ready`, body: `These edges aren't proven, so don't treat them as picks. ${rows.filter(r => Date.parse(r.kickoff) > at).slice(0, 3).map(r => `${r.rank}. ${name(r)}`).join(". ")}.`, url: league === "nba" ? "#sim/nba/plays" : "#sim/plays", ttl: 6 * HOUR, at };
}
export const injury = x => ({ kind: "injury", key: `injury|${x.id}`, league: x.league, title: x.title, body: x.body, url: `#sim/${encodeURIComponent(x.game)}`, ttl: 3 * HOUR, at: Date.parse(x.at), kickoff: Date.parse(x.kickoff) });
export const bigPlay = (lg, game, p) => ({ kind: "big", key: `big|${lg}|${game.id}|${p.id}`, league: lg, title: `${p.tag} · ${game.away.abbr} ${p.as}, ${game.home.abbr} ${p.hs}`, body: `${p.tx.replace(/\s+/g, " ").trim()} (${Alerts.SHORT[lg] || Alerts.NAMES[lg]}, ${p.when})`, url: Alerts.isSoccer(lg) ? "" : `#play/${[lg, game.id, p.id].map(encodeURIComponent).join("/")}`, ttl: 10 * MINUTE, at: Date.parse(p.wc) || 0, wc: p.wc });

const hex = async s => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map(b => b.toString(16).padStart(2, "0")).join("");
const random = () => [...crypto.getRandomValues(new Uint8Array(24))].map(b => b.toString(16).padStart(2, "0")).join("");
const fail = (status, error) => Object.assign(Error(error), { status });

export class Sender {
  // sql(query, ...values) returns rows. get(url) returns JSON, or throws. push(sub, message, options) returns the push service's status.
  constructor({ sql, get, push, site, code, now = Date.now }) {
    Object.assign(this, { sql, get, push, site, code, now, boards: new Map(), games: new Map(), tried: new Map(), siteAt: 0 });
    sql("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)");
    sql("CREATE TABLE IF NOT EXISTS phones (id TEXT PRIMARY KEY, token TEXT, sub TEXT, settings TEXT, since TEXT, added INTEGER)");
    sql("CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, phone TEXT, k TEXT, kind TEXT, title TEXT, at INTEGER, day TEXT, status TEXT, opened INTEGER, UNIQUE (phone, k))");
  }
  read(k) { const r = this.sql("SELECT v FROM meta WHERE k = ?", k)[0]; return r ? JSON.parse(r.v) : null; }
  keep(k, v) { this.sql("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v = excluded.v", k, JSON.stringify(v)); }
  // The private half of this key never leaves the sender's own storage.
  async keys() {
    const old = this.read("keys");
    if (old) return old;
    const made = await newKeys(); // another request may have made one meanwhile
    if (!this.read("keys")) this.keep("keys", made);
    return this.read("keys");
  }
  phones() { return this.sql("SELECT * FROM phones").map(p => ({ ...p, sub: p.sub && JSON.parse(p.sub), settings: JSON.parse(p.settings), since: JSON.parse(p.since) })); }

  // ---- requests from the phone page

  async signedIn(token) {
    const hash = token && await hex(token), phone = hash && this.phones().find(p => p.token === hash);
    if (!phone) throw fail(401, "This phone isn't connected.");
    return phone;
  }
  async pair({ code, sub, settings }) {
    if (!this.code) throw fail(503, "The setup code hasn't been set in Cloudflare yet.");
    const now = this.now(), wrong = (this.read("wrong") || []).filter(t => now - t < HOUR);
    if (wrong.length >= WRONG_CODES) throw fail(429, "Too many wrong codes. Try again in an hour.");
    if (await hex(String(code || "").trim()) !== await hex(this.code.trim())) { this.keep("wrong", [...wrong, now]); throw fail(403, "That code isn't right."); }
    if (!validSub(sub)) throw fail(400, "This browser's push address isn't one we know.");
    // The same phone signing up again replaces its old entry.
    for (const p of this.phones()) if (p.sub?.endpoint === sub.endpoint) this.forget(p);
    if (this.phones().length >= PHONES) throw fail(409, `${PHONES} phones are connected already.`);
    const token = random();
    this.sql("INSERT INTO phones (id, token, sub, settings, since, added) VALUES (?, ?, ?, ?, ?, ?)", random(), await hex(token), JSON.stringify(sub), JSON.stringify(clean(settings)), JSON.stringify(Object.fromEntries(KINDS.map(k => [k, now]))), now);
    return { token, ...this.state(await this.signedIn(token)) };
  }
  forget(phone) { this.sql("DELETE FROM sent WHERE phone = ?", phone.id); this.sql("DELETE FROM phones WHERE id = ?", phone.id); }
  change(phone, { settings, sub }) {
    this.siteAt = 0; // look at once, rather than when the two minutes are up
    if (sub) { if (!validSub(sub)) throw fail(400, "This browser's push address isn't one we know."); this.sql("UPDATE phones SET sub = ? WHERE id = ?", JSON.stringify(sub), phone.id); }
    if (settings) {
      // Whatever is turned on starts from now, so it never brings old news.
      const next = clean(settings, phone.settings), old = phone.settings, since = { ...phone.since }, more = (a, b) => a.some(k => !b.includes(k));
      if (next.injury && (!old.injury || more(next.sims, old.sims))) since.injury = this.now();
      if (next.big && (!old.big || more(next.leagues, old.leagues))) since.big = this.now();
      this.sql("UPDATE phones SET settings = ?, since = ? WHERE id = ?", JSON.stringify(next), JSON.stringify(since), phone.id);
    }
    return this.state(this.phones().find(p => p.id === phone.id));
  }
  state(phone) {
    const counts = {};
    for (const r of this.sql("SELECT kind, status, COUNT(*) AS n, COUNT(opened) AS opened FROM sent WHERE phone = ? AND at > ? GROUP BY kind, status", phone.id, this.now() - 30 * DAY)) {
      const c = counts[r.kind] ||= { sent: 0, opened: 0, limit: 0, failed: 0 };
      if (c[r.status] != null) c[r.status] += r.n; c.opened += r.opened;
    }
    return { settings: phone.settings, connected: Boolean(phone.sub), counts, today: this.today(phone), last: this.sql("SELECT kind, title, at, status, opened FROM sent WHERE phone = ? AND status != 'limit' ORDER BY at DESC LIMIT 10", phone.id), checked: this.read("checked"), trouble: this.read("trouble") };
  }
  opened(id) { this.sql("UPDATE sent SET opened = ? WHERE id = ? AND opened IS NULL", this.now(), String(id)); return {}; }
  async handle(method, path, token, body) {
    if (method === "GET" && path === "/key") return { key: (await this.keys()).public };
    if (method === "POST" && path === "/pair") return this.pair(body);
    if (method === "POST" && path === "/opened") return this.opened(body.id);
    const phone = await this.signedIn(token);
    if (path === "/me" && method === "GET") return this.state(phone);
    if (path === "/me" && method === "PUT") return this.change(phone, body);
    if (path === "/me" && method === "DELETE") { this.forget(phone); return {}; }
    if (path === "/test" && method === "POST") {
      if (this.sql("SELECT COUNT(*) AS n FROM sent WHERE phone = ? AND kind = 'test' AND at > ?", phone.id, this.now() - HOUR)[0].n >= 20) throw fail(429, "That's 20 tests in an hour. Try again later.");
      const status = await this.deliver(phone, { kind: "test", key: "test|" + random(), title: "Test alert", body: "Phone alerts are working. Tap to open the site.", url: "", ttl: 5 * MINUTE });
      if (status !== "sent") throw fail(502, status === "gone" ? "This phone's connection has ended. Turn alerts off and on again here." : "The push service didn't accept the test. Try again in a minute.");
      return this.state(phone);
    }
    throw fail(404, "Not found");
  }

  // ---- sending

  today(phone) { return this.sql("SELECT COUNT(*) AS n FROM sent WHERE phone = ? AND day = ? AND status = 'sent' AND kind != 'test'", phone.id, dayOf(this.now(), phone.settings.tz))[0].n; }
  // Sends one alert to one phone. It is written down first, so a crash can lose an alert but never send it twice.
  async deliver(phone, a) {
    const id = random(), now = this.now(), row = s => this.sql("UPDATE sent SET status = ? WHERE id = ?", s, id);
    if (this.sql("SELECT 1 AS x FROM sent WHERE phone = ? AND k = ?", phone.id, a.key).length) return "again";
    const over = a.kind !== "test" && this.today(phone) >= phone.settings.limit - (a.kind === "big" ? RESERVE : 0);
    this.sql("INSERT INTO sent (id, phone, k, kind, title, at, day, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", id, phone.id, a.key, a.kind, a.title, now, dayOf(now, phone.settings.tz), over ? "limit" : "sending");
    if (over) return "limit";
    let status = 0;
    try { status = await this.push(phone.sub, { id, title: a.title, body: a.body, url: a.url, tag: a.key }, { keys: await this.keys(), contact: this.site, ttl: a.ttl / 1000, urgency: a.kind === "top10" ? "normal" : "high" }); } catch (e) { console.log("push failed", String(e)); }
    if (status >= 200 && status < 300) { row("sent"); return "sent"; }
    if (status === 404 || status === 410) { this.sql("UPDATE phones SET sub = NULL WHERE id = ?", phone.id); phone.sub = null; row("failed"); return "gone"; }
    // The service said no for now, so the next look may try again. Without an answer it may have gone out, so it stays written down.
    if (status === 429 || status >= 500) this.sql("DELETE FROM sent WHERE id = ?", id); else row("failed");
    return "failed";
  }

  // ---- looking for news

  async tick() {
    const phones = this.phones().filter(p => p.sub), now = this.now();
    if (!phones.length) return null;
    this.left = FETCHES;
    const trouble = [], any = f => phones.some(f), wants = [];
    if (now - this.siteAt >= SITE) {
      this.siteAt = now;
      for (const lg of ["nfl", "nba"]) {
        if (any(p => p.settings.injury && p.settings.sims.includes(lg))) try { for (const x of (await this.read1(`${this.site}data/alerts/${lg}.json`)).alerts) wants.push([injury(x), p => p.settings.injury && p.settings.sims.includes(lg) && Date.parse(x.at) >= p.since.injury]); } catch (e) { trouble.push(`${lg} injury notes: ${e.message}`); }
        if (any(p => p.settings.top10 && p.settings.sims.includes(lg))) try { const t = topTen(lg, await this.read1(`${this.site}data/picks/${lg}/days/${dayOf(now, ET)}.json`), now); if (t) wants.push([t, p => p.settings.top10 && p.settings.sims.includes(lg)]); } catch (e) { if (e.status !== 404) trouble.push(`${lg} top 10: ${e.message}`); } // no file means no games
      }
    }
    for (const [a, wanted] of wants) if (!(a.kickoff <= now)) for (const p of phones) if (p.sub && wanted(p) && !isQuiet(p.settings, now)) await this.deliver(p, a.kickoff ? { ...a, ttl: Math.min(a.ttl, a.kickoff - now) } : a);
    const on = phones.filter(p => p.sub && p.settings.big && !isQuiet(p.settings, now)), leagues = [...new Set(on.flatMap(p => p.settings.leagues))];
    for (const lg of leagues) try { await this.checkLeague(lg, on); } catch (e) { trouble.push(`${lg} games: ${e.message}`); }
    for (const k of this.boards.keys()) if (!leagues.includes(k)) this.boards.delete(k);
    for (const [k, at] of this.tried) if (now - at > DAY) { this.tried.delete(k); this.games.delete(k); }
    this.sql("DELETE FROM sent WHERE at < ?", now - 90 * DAY);
    this.keep("checked", now); this.keep("trouble", trouble.length ? trouble.join("; ").slice(0, 300) : null);
    return leagues.some(lg => this.boards.get(lg)?.live) ? LIVE : SITE;
  }
  async read1(url) {
    if (this.left <= 0) throw Error("too much to read at once, the rest comes next time");
    this.left--;
    return this.get(`${url}${url.includes("?") ? "&" : "?"}t=${Math.floor(this.now() / 10000)}`);
  }
  async checkLeague(lg, phones) {
    const now = this.now(), board = this.boards.get(lg);
    if (board && now < board.next) return;
    const data = await this.read1("https://site.api.espn.com/apis/site/v2/sports/" + Alerts.boardPath(lg));
    const events = (data.events || []).filter(e => e.competitions?.[0]?.competitors?.length === 2 && Alerts.wanted(lg, e)), state = e => e.status?.type?.state;
    const starts = events.filter(e => state(e) === "pre").map(e => Date.parse(e.date)).filter(t => t > now), live = events.filter(e => state(e) === "in").length;
    let bad = null;
    // Games not read for longest go first, in case there are more than one look can hold.
    for (const e of events.sort((a, b) => (this.tried.get(lg + a.id) || 0) - (this.tried.get(lg + b.id) || 0))) try { await this.checkGame(lg, e, phones); } catch (err) { bad = err; }
    this.boards.set(lg, { live: live || (bad ? 1 : 0), next: live || bad ? 0 : Math.min(now + IDLE, ...starts) });
    if (bad) throw bad;
  }
  async checkGame(lg, event, phones) {
    const key = lg + event.id, state = event.status?.type?.state, now = this.now();
    let seen = this.games.get(key);
    // One more look after the final whistle catches a winner at the buzzer.
    if (state !== "in" && !(state === "post" && seen && !seen.done)) { if (state === "post" && seen) this.games.set(key, { done: true, at: now }); return; }
    const first = !seen, last = event.competitions[0].situation?.lastPlay, mark = last ? last.id + last.text : "";
    if (first) seen = { ids: new Set(), page: 0, at: now };
    seen.game = Alerts.readGame(event);
    let plays = [];
    if (Alerts.isSoccer(lg)) plays = Alerts.soccerPlays(seen.game, event.competitions[0].details);
    else if (first || state === "post" || mark !== seen.mark || now - seen.at > MINUTE) {
      const [sport, league] = Alerts.PATHS[lg].split("/");
      if (this.left > 0) this.tried.set(key, now);
      plays = await Alerts.readPlays(lg, seen, `https://sports.core.api.espn.com/v2/sports/${sport}/leagues/${league}/events/${event.id}/competitions/${event.id}`, url => this.read1(url), (l, g, list) => Alerts.bigPlays(l, list).map(([i, tag]) => ({ ...list[i], tag })));
      seen.mark = mark; seen.at = now;
    }
    this.games.set(key, seen);
    if (state === "post") seen.done = true;
    for (const p of plays) {
      if (seen.ids.has(p.id)) continue;
      seen.ids.add(p.id);
      for (const phone of phones) if (phone.sub && phone.settings.leagues.includes(lg) && Alerts.fresh(p.wc, first, phone.since.big, now)) await this.deliver(phone, bigPlay(lg, seen.game, p));
    }
  }
}
