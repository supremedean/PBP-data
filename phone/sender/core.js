// What the alert sender does, apart from Cloudflare: which phones are signed up, what is worth sending, and the limits on it.
// worker.js runs it on Cloudflare. The tests run it on Node with a made-up clock, site and push service.
import Alerts from "../../alerts.js";
import { newKeys, validSub } from "./push.js";
import { MOST, betText, cleanWatch, follows, isClose, isHalf, line, passed, readBox, scoreText } from "./watch.js";

const MINUTE = 60000, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const LIVE = 30000, IDLE = 5 * MINUTE;      // how often to read a league with games on, and one without
const SITE = 2 * MINUTE;                     // how often to look for new injury notes and lists
const FETCHES = 40;                          // Cloudflare's free plan allows 50 for each look, and sending needs some
const RESERVE = 5;                           // of the day's limit, kept for injuries and the top 10
const OWN = 40;                              // of a visitor's own alerts in a day, apart from the limit on the rest
const BOX = 2 * MINUTE;                      // how often to read a box score while a prop is open
const FEED = 30, WATCHED = 6 * HOUR;         // big plays kept for the widget, and how long after its last look we go on collecting them
const SPARE = 15;                            // reads left over before a game's earlier plays are fetched for the widget
const PHONES = 5, WRONG_CODES = 10;          // sign-ups, and wrong codes allowed in an hour
const ET = "America/New_York";
export const KINDS = ["injury", "top10", "big"];
const LEAGUES = Object.keys(Alerts.NAMES);
const DEFAULTS = { injury: true, top10: true, big: true, sims: ["nfl", "nba"], leagues: ["nfl"], limit: 20, late: true, quiet: true, from: "23:30", to: "08:00", tz: ET };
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
  return { injury: v.injury === true, top10: v.top10 === true, big: v.big === true, quiet: v.quiet === true, late: v.late === true, sims: among(v.sims, ["nfl", "nba"]), leagues: among(v.leagues, LEAGUES), limit: [10, 20, 40].includes(v.limit) ? v.limit : old.limit, from: clock(v.from, old.from), to: clock(v.to, old.to), tz };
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

const own = (key, title, body, url, ttl) => ({ kind: "own", key, title, body: body.slice(0, 900), url, ttl });
const gameUrl = (lg, id) => Alerts.isSoccer(lg) ? "" : `#${lg}-game-${encodeURIComponent(id)}`;

const hex = async s => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)))].map(b => b.toString(16).padStart(2, "0")).join("");
const random = () => [...crypto.getRandomValues(new Uint8Array(24))].map(b => b.toString(16).padStart(2, "0")).join("");
const fail = (status, error) => Object.assign(Error(error), { status });

export class Sender {
  // sql(query, ...values) returns rows. get(url) returns JSON, or throws. push(sub, message, options) returns the push service's status.
  constructor({ sql, get, push, site, code, now = Date.now }) {
    Object.assign(this, { sql, get, push, site, code, now, boards: new Map(), games: new Map(), tried: new Map(), filled: new Set(), siteAt: 0 });
    sql("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)");
    sql("CREATE TABLE IF NOT EXISTS phones (id TEXT PRIMARY KEY, token TEXT, sub TEXT, settings TEXT, since TEXT, added INTEGER)");
    sql("CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY, phone TEXT, k TEXT, kind TEXT, title TEXT, at INTEGER, day TEXT, status TEXT, opened INTEGER, UNIQUE (phone, k))");
    sql("CREATE TABLE IF NOT EXISTS watches (id TEXT PRIMARY KEY, phone TEXT, w TEXT, added INTEGER, news TEXT)");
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
  phones() { return this.sql("SELECT * FROM phones").map(p => ({ ...p, sub: p.sub && JSON.parse(p.sub), settings: { ...DEFAULTS, ...JSON.parse(p.settings) }, since: JSON.parse(p.since) })); }

  watches(phone) { return this.sql("SELECT * FROM watches WHERE phone = ? ORDER BY added", phone.id).map(r => ({ ...JSON.parse(r.w), id: r.id, added: r.added, news: r.news })); }

  // ---- requests from the phone page

  async signedIn(token) {
    const hash = token && await hex(token), phone = hash && this.phones().find(p => p.token === hash);
    if (!phone) throw fail(401, "This phone isn't connected.");
    return phone;
  }
  async pair({ code, sub, settings }) {
    if (!this.code) throw fail(503, "The setup code hasn't been set in Cloudflare yet.");
    // Everything slow comes first. From the count of wrong codes to the new row nothing may wait, or requests sent all at once would each pass the limits.
    const token = random(), [given, wanted, hash] = await Promise.all([hex(String(code || "").trim()), hex(this.code.trim()), hex(token)]);
    const now = this.now(), wrong = (this.read("wrong") || []).filter(t => now - t < HOUR);
    if (wrong.length >= WRONG_CODES) throw fail(429, "Too many wrong codes. Try again in an hour.");
    if (given !== wanted) { this.keep("wrong", [...wrong, now]); throw fail(403, "That code isn't right."); }
    if (!validSub(sub)) throw fail(400, "This browser's push address isn't one we know.");
    // The same phone signing up again replaces its old entry.
    for (const p of this.phones()) if (p.sub?.endpoint === sub.endpoint) this.forget(p);
    if (this.phones().length >= PHONES) throw fail(409, `${PHONES} phones are connected already.`);
    this.sql("INSERT INTO phones (id, token, sub, settings, since, added) VALUES (?, ?, ?, ?, ?, ?)", random(), hash, JSON.stringify(sub), JSON.stringify(clean(settings)), JSON.stringify(Object.fromEntries(KINDS.map(k => [k, now]))), now);
    return { token, ...this.state(await this.signedIn(token)) };
  }
  forget(phone) {
    const keys = this.read("widgets") || {};
    this.keep("widgets", Object.fromEntries(Object.entries(keys).filter(([, p]) => p !== phone.id)));
    this.sql("DELETE FROM watches WHERE phone = ?", phone.id); this.sql("DELETE FROM sent WHERE phone = ?", phone.id); this.sql("DELETE FROM phones WHERE id = ?", phone.id);
  }
  // A visitor's own alerts. All of them are good or none is kept.
  watch(phone, { watches }) {
    const now = this.now(), list = (Array.isArray(watches) ? watches : []).slice(0, MOST).map(w => cleanWatch(w, LEAGUES, now));
    if (!list.length || list.includes(null)) throw fail(400, "That alert is missing something.");
    if (this.watches(phone).length + list.length > MOST) throw fail(409, `You can have ${MOST} of your own alerts. Remove some first.`);
    const same = new Set(this.watches(phone).map(({ id, added, news, ...w }) => JSON.stringify(w)));
    for (const w of list) if (!same.has(JSON.stringify(w))) this.sql("INSERT INTO watches (id, phone, w, added, news) VALUES (?, ?, ?, ?, ?)", random(), phone.id, JSON.stringify(w), now, new Date(now).toISOString());
    this.boards.clear();
    return this.state(phone);
  }
  // The home screen widget reads the feed with a key of its own, which can do nothing else.
  widget(phone) {
    const keys = this.read("widgets") || {}, old = Object.keys(keys).find(k => keys[k] === phone.id), key = old || random();
    if (!old) this.keep("widgets", { ...keys, [key]: phone.id });
    return { key };
  }
  feed(key) {
    const id = (this.read("widgets") || {})[key], phone = id && this.phones().find(p => p.id === id);
    if (!phone) throw fail(401, "This widget's key has ended. Copy the widget again from the phone page.");
    this.keep("asked", this.now());
    const leagues = phone.settings.leagues;
    return { plays: (this.read("feed") || []).filter(p => leagues.includes(p.lg)).slice(0, 12), live: leagues.reduce((n, lg) => n + (this.boards.get(lg)?.ranked || 0), 0), leagues: leagues.map(lg => Alerts.SHORT[lg] || Alerts.NAMES[lg]), checked: this.read("checked") };
  }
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
    return { settings: phone.settings, connected: Boolean(phone.sub), watches: this.watches(phone).map(({ news, ...w }) => w), ownToday: this.today(phone, true), counts, today: this.today(phone), last: this.sql("SELECT kind, title, at, status, opened FROM sent WHERE phone = ? AND status != 'limit' ORDER BY at DESC LIMIT 10", phone.id), checked: this.read("checked"), trouble: this.read("trouble") };
  }
  opened(id) { this.sql("UPDATE sent SET opened = ? WHERE id = ? AND opened IS NULL", this.now(), String(id)); return {}; }
  async handle(method, path, token, body) {
    if (method === "GET" && path === "/key") return { key: (await this.keys()).public };
    if (method === "POST" && path === "/pair") return this.pair(body);
    if (method === "POST" && path === "/opened") return this.opened(body.id);
    if (method === "GET" && path === "/widget") return this.feed(token);
    const phone = await this.signedIn(token);
    if (method === "POST" && path === "/widget") return this.widget(phone);
    if (method === "POST" && path === "/watch") return this.watch(phone, body);
    if (method === "POST" && path === "/unwatch") { this.sql("DELETE FROM watches WHERE phone = ? AND id = ?", phone.id, String(body.id)); return this.state(phone); }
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

  today(phone, own = false) { return this.sql(`SELECT COUNT(*) AS n FROM sent WHERE phone = ? AND day = ? AND status = 'sent' AND kind ${own ? "= 'own'" : "NOT IN ('test', 'own')"}`, phone.id, dayOf(this.now(), phone.settings.tz))[0].n; }
  // Sends one alert to one phone. It is written down first, so a crash can lose an alert but never send it twice.
  async deliver(phone, a) {
    const id = random(), now = this.now(), row = s => this.sql("UPDATE sent SET status = ? WHERE id = ?", s, id);
    if (this.sql("SELECT 1 AS x FROM sent WHERE phone = ? AND k = ?", phone.id, a.key).length) return "again";
    const over = a.kind === "own" ? this.today(phone, true) >= OWN : a.kind !== "test" && this.today(phone) >= phone.settings.limit - (a.kind === "big" ? RESERVE : 0);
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
    for (const p of phones) for (const w of this.watches(p)) if (w.until < now) this.sql("DELETE FROM watches WHERE id = ?", w.id);
    // Alerts set up for a day or a bet come during quiet hours too, unless that is switched off.
    const mine = phones.flatMap(p => this.watches(p).filter(w => !isQuiet(p.settings, now) || w.until && p.settings.late).map(w => [p, w]));
    const trouble = [], any = f => phones.some(f), wants = [];
    if (now - this.siteAt >= SITE) {
      this.siteAt = now;
      for (const lg of ["nfl", "nba"]) {
        if (any(p => p.settings.injury && p.settings.sims.includes(lg))) try { for (const x of (await this.read1(`${this.site}data/alerts/${lg}.json`)).alerts) wants.push([injury(x), p => p.settings.injury && p.settings.sims.includes(lg) && Date.parse(x.at) >= p.since.injury]); } catch (e) { trouble.push(`${lg} injury notes: ${e.message}`); }
        if (any(p => p.settings.top10 && p.settings.sims.includes(lg))) try { const t = topTen(lg, await this.read1(`${this.site}data/picks/${lg}/days/${dayOf(now, ET)}.json`), now); if (t) wants.push([t, p => p.settings.top10 && p.settings.sims.includes(lg)]); } catch (e) { if (e.status !== 404) trouble.push(`${lg} top 10: ${e.message}`); } // no file means no games
      }
      for (const lg of [...new Set(mine.filter(([, w]) => w.what.includes("news")).map(([, w]) => w.lg))]) try { await this.checkNews(lg, mine.filter(([, w]) => w.lg === lg && w.what.includes("news"))); } catch (e) { trouble.push(`${lg} news: ${e.message}`); }
    }
    for (const [a, wanted] of wants) if (!(a.kickoff <= now)) for (const p of phones) if (p.sub && wanted(p) && !isQuiet(p.settings, now)) await this.deliver(p, a.kickoff ? { ...a, ttl: Math.min(a.ttl, a.kickoff - now) } : a);
    const on = phones.filter(p => p.sub && p.settings.big && !isQuiet(p.settings, now)), feeds = now - (this.read("asked") || 0) < WATCHED ? new Set(phones.flatMap(p => p.settings.leagues)) : new Set();
    // Leagues with someone's own alerts are read first, in case there is more than one look can hold.
    const leagues = [...new Set([...mine.filter(([, w]) => w.what.some(k => k !== "news") || w.bet).map(([, w]) => w.lg), ...on.flatMap(p => p.settings.leagues), ...feeds])];
    for (const lg of leagues) try { await this.checkLeague(lg, on.filter(p => p.settings.leagues.includes(lg)), mine.filter(([, w]) => w.lg === lg), feeds.has(lg)); } catch (e) { trouble.push(`${lg} games: ${e.message}`); }
    if (!feeds.size) this.filled.clear();
    else try { await this.fillFeed(feeds); } catch (e) { trouble.push(`widget plays: ${e.message}`); }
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
  // Injury and lineup news. Everything new for one of a visitor's alerts since the last look goes in one message.
  async checkNews(lg, mine) {
    const items = ((await this.read1(`${this.site}data/news/${lg}.json`)).items || []).filter(x => x.kind === "injury" || x.kind === "lineup"), told = new Set();
    for (const [phone, w] of mine) {
      const all = items.filter(x => x.seen > w.news && (w.player ? x.players.some(p => String(p.id) === w.player.id) : x.teams.includes(w.team.abbr))), news = all.filter(x => !told.has(phone.id + x.id));
      if (!all.length || !phone.sub) continue;
      const last = all.map(x => x.seen).sort().at(-1), name = w.player?.name || w.team.name;
      const how = news.length && await this.deliver(phone, own(`news|${w.id}|${last}`, news.length === 1 ? `${name}: news` : `${name}: ${news.length} updates`, news.slice(0, 5).map(x => x.title).join(". ") + (news.length > 5 ? `. And ${news.length - 5} more.` : ""), `#${w.player ? "player" : "team"}-${lg}-${encodeURIComponent(w.player ? w.player.name + "-" + w.team.abbr : w.team.abbr)}`, 3 * HOUR));
      if (how === "failed") continue;
      for (const x of news) told.add(phone.id + x.id);
      this.sql("UPDATE watches SET news = ? WHERE id = ?", last, w.id);
    }
  }
  async checkLeague(lg, phones, mine, feed) {
    const now = this.now(), board = this.boards.get(lg);
    if (board && now < board.next) return;
    const data = await this.read1("https://site.api.espn.com/apis/site/v2/sports/" + Alerts.boardPath(lg));
    const events = (data.events || []).filter(e => e.competitions?.[0]?.competitors?.length === 2), state = e => e.status?.type?.state;
    const jobs = events.map(e => ({ e, mine: mine.filter(([, w]) => follows(w, e) && (w.team || Alerts.wanted(lg, e))), big: Alerts.wanted(lg, e) && (phones.length > 0 || feed) })).filter(j => j.big || j.mine.length);
    const starts = jobs.filter(j => state(j.e) === "pre").map(j => Date.parse(j.e.date)).filter(t => t > now), live = jobs.filter(j => state(j.e) === "in").length;
    let bad = null, waiting = false;
    // Someone's own games go first, then those not read for longest, in case there are more than one look can hold.
    for (const { e, mine, big } of jobs.sort((a, b) => (b.mine.length > 0) - (a.mine.length > 0) || (this.tried.get(lg + a.e.id) || 0) - (this.tried.get(lg + b.e.id) || 0))) try { waiting = await this.checkGame(lg, e, big ? phones : [], mine, big && feed) || waiting; } catch (err) { bad = err; }
    this.boards.set(lg, { events: events.filter(e => Alerts.wanted(lg, e)), live: live || (bad || waiting ? 1 : 0), ranked: jobs.filter(j => j.big && state(j.e) === "in").length, next: live || bad || waiting ? 0 : Math.min(now + IDLE, ...starts) });
    if (bad) throw bad;
  }
  // The widget shows the last day, not only what happens while the sender watches, so each game's earlier plays are read once. This
  // comes after the alerts and leaves them room, and a busy day takes a few looks.
  async fillFeed(leagues) {
    const now = this.now();
    for (const lg of leagues) for (const e of this.boards.get(lg)?.events || []) {
      const key = lg + e.id, state = e.status?.type?.state;
      if (Alerts.isSoccer(lg) || this.filled.has(key) || !(state === "in" || state === "post" && now - Date.parse(e.date) < DAY)) continue;
      if (this.left < SPARE) return;
      const game = Alerts.readGame(e);
      try { for (const p of await this.playsOf(lg, { game, page: 1 }, e.id)) if (p.big) this.addToFeed(lg, game, p, now); }
      catch (err) { if (err.status !== 404) throw err; }
      this.filled.add(key);
    }
  }
  playsOf(lg, seen, event) {
    const [sport, league] = Alerts.PATHS[lg].split("/");
    return Alerts.readPlays(lg, seen, `https://sports.core.api.espn.com/v2/sports/${sport}/leagues/${league}/events/${event}/competitions/${event}`, url => this.read1(url), (l, g, list) => {
      const big = new Map(Alerts.bigPlays(l, list)), scores = l === "nfl" || l === "cfb" || l === "nhl";
      return list.map((p, i) => big.has(i) ? { ...p, tag: big.get(i), big: true } : scores && p.sc && !/shootout/i.test(p.tx) ? { ...p, tag: /field goal/i.test(p.tx) ? "FIELD GOAL" : l === "nhl" ? "GOAL" : "SCORE" } : null).filter(Boolean);
    });
  }
  // Halftime, the end and the rest of what a scoreboard shows, for someone's own alerts. Gives true while a final still waits for its box score.
  async checkOwn(lg, event, seen, mine) {
    const now = this.now(), key = lg + event.id, game = seen.game, url = gameUrl(lg, event.id), type = event.status.type, isLive = type.state === "in", over = type.state === "post" && type.completed !== false;
    const begun = this.read("live") || {};
    if (isLive && !begun[key]) this.keep("live", { ...Object.fromEntries(Object.entries(begun).filter(([, t]) => now - t < DAY)), [key]: now });
    if (!isLive && !(over && begun[key])) return false;
    // One that ends today stays until a game already being played is over.
    if (isLive) for (const [, w] of mine) if (w.until < now + 10 * MINUTE) this.sql("UPDATE watches SET w = ? WHERE id = ?", JSON.stringify((({ id, added, news, ...rest }) => ({ ...rest, until: now + 30 * MINUTE }))(w)), w.id);
    const phones = [...new Set(mine.map(([p]) => p))], of = (p, f) => mine.filter(([q, w]) => q === p && f(w)).map(([, w]) => w), when = event.status.type.shortDetail || "", name = Alerts.SHORT[lg] || Alerts.NAMES[lg];
    const each = async (f, make) => { for (const p of phones) { const ws = of(p, f); if (p.sub && ws.length) await this.deliver(p, make(ws)); } };
    if (isLive && now - Date.parse(event.date) < 20 * MINUTE) await each(w => w.what.includes("start"), () => own(`start|${key}`, `${game.away.name} at ${game.home.name} has started`, name, url, 15 * MINUTE));
    if (isClose(lg, event)) await each(w => w.what.includes("close"), () => own(`close|${key}`, `Close late: ${scoreText(game)}`, `${name}, ${when}`, url, 10 * MINUTE));
    const half = isLive && isHalf(event), props = mine.filter(([, w]) => w.bet?.m === "prop"), told = w => w.bet || w.what.includes(half ? "half" : "final");
    if (over && !seen.overAt) seen.overAt = now;
    const box = mine.some(([, w]) => w.player && (half || over) && told(w)) || isLive && props.length > 0 && now - (seen.boxAt || 0) >= BOX;
    // The last plays can take a moment to reach the box score.
    if (over && box && now - seen.overAt < BOX) return true;
    // A box score that can't be read mustn't stop the plays. The halftime and final lines wait for it, and it is asked for again.
    let unread = false;
    if (box && (over || now - (seen.boxAt || 0) >= BOX)) try { seen.box = readBox(lg, await this.read1(`https://site.api.espn.com/apis/site/v2/sports/${Alerts.PATHS[lg]}/summary?event=${event.id}`)); seen.boxAt = now; } catch { unread = true; }
    const stats = w => w.player && seen.box?.get(w.player.id);
    if (isLive) for (const [p, w] of props) if (p.sub && passed(w, stats(w))) await this.deliver(p, own(`line|${w.id}|${event.id}`, `${w.bet.over ? "Won" : "Lost"}: ${w.player.name} ${betText(w)}`, `${stats(w)[w.bet.stat]} now. ${scoreText(game)} (${when}). A stat correction can still change it.`, url, HOUR));
    if ((half || over) && !unread) await each(told, ws => own(`${half ? "half" : "final"}|${key}`, `${half ? "Halftime" : "Final"}: ${scoreText(game)}`, ws.map(w => line(w, game, stats(w), over)).filter(Boolean).join(". ") || name, url, half ? 20 * MINUTE : 3 * HOUR));
    return unread && "retry";
  }
  async checkGame(lg, event, phones, mine, feed) {
    const key = lg + event.id, state = event.status?.type?.state, now = this.now();
    let seen = this.games.get(key);
    const first = !seen, fresh = () => ({ ids: new Set(), page: 0, at: now });
    if (state === "pre" || !state) return false;
    let retry = false;
    if (mine.length && !seen?.ownDone) {
      seen ||= { ...fresh(), unread: true }; seen.game = Alerts.readGame(event); this.games.set(key, seen);
      const own = await this.checkOwn(lg, event, seen, mine);
      if (own === true) return true;
      retry = own === "retry";
      if (state === "post" && !retry) seen.ownDone = true;
    }
    const followers = mine.filter(([, w]) => w.what.includes("big") || w.what.includes("score"));
    if (!phones.length && !followers.length && !feed) return retry;
    // One more look after the final whistle catches a winner at the buzzer.
    if (state !== "in" && !(state === "post" && seen && !seen.unread && !seen.done)) { if (state === "post" && seen) { seen.done = true; seen.at = now; } return retry; }
    const start = first || seen.unread, last = event.competitions[0].situation?.lastPlay, mark = last ? last.id + last.text : "";
    if (first) seen = fresh();
    seen.game = Alerts.readGame(event);
    let plays = [];
    if (Alerts.isSoccer(lg)) plays = Alerts.soccerPlays(seen.game, event.competitions[0].details).map(p => ({ ...p, big: true, sc: !/RED/.test(p.tag), who: [] }));
    else if (start || state === "post" || mark !== seen.mark || now - seen.at > MINUTE) {
      if (this.left > 0) this.tried.set(key, now);
      plays = await this.playsOf(lg, seen, event.id);
      seen.mark = mark; seen.at = now;
    }
    seen.unread = false; this.games.set(key, seen);
    if (state === "post") seen.done = true;
    for (const p of plays) {
      if (seen.ids.has(p.id)) continue;
      seen.ids.add(p.id);
      const note = bigPlay(lg, seen.game, p);
      if (p.big && feed) this.addToFeed(lg, seen.game, p, now);
      // The same play goes to a phone once, under one key, however many of its alerts ask for it.
      for (const [phone, w] of followers) if (phone.sub && Alerts.fresh(p.wc, start, w.added, now) && (w.player ? p.who.includes(w.player.id) : w.what.includes("big") && p.big || w.what.includes("score") && p.sc)) await this.deliver(phone, { ...note, kind: "own" });
      if (p.big) for (const phone of phones) if (phone.sub && Alerts.fresh(p.wc, start, phone.since.big, now)) await this.deliver(phone, note);
    }
    return retry;
  }
  addToFeed(lg, game, p, now) {
    const old = this.read("feed") || [], id = `${lg}|${game.id}|${p.id}`;
    if (old.some(x => x.id === id)) return;
    const n = bigPlay(lg, game, p);
    this.keep("feed", [{ id, lg, tag: p.tag, text: p.tx.replace(/\s+/g, " ").trim().slice(0, 200), score: `${game.away.abbr} ${p.as}, ${game.home.abbr} ${p.hs}`, when: `${Alerts.SHORT[lg] || Alerts.NAMES[lg]}, ${p.when}`, at: Date.parse(p.wc) || now, url: n.url }, ...old].filter(x => now - x.at < DAY).sort((a, b) => b.at - a.at).slice(0, FEED));
  }
}
