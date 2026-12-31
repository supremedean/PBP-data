// Collects news and player availability for every league on the site. news/CONTRACT.md describes the files.
//   node news/collect.mjs                         one read into data/news
//   node news/collect.mjs --minutes 290 --publish stays that long, pushes, and starts the job that follows it, in Actions only
//   --out DIR writes somewhere else. ESPN_API, CLUB_URL, INJURY_URL, REPORT_URL, PBP_DATA and NOW are for tests.
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import "./model.js";
import "./providers/espn.js";
import * as Clock from "./clock.mjs";
import * as Report from "./providers/nba-report.mjs";
import * as NflReport from "./providers/nfl-report.mjs";
const M = globalThis.NewsModel, E = globalThis.NewsEspn;

export const LIVE = true;   // false stops publishing. The repository variable NEWS_LIVE "false" does the same without a code change.
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SITE = process.env.ESPN_API || "https://site.api.espn.com/apis/site/v2/sports/";
const CLUB = process.env.CLUB_URL || "https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{}.csv";
const INJURY_PAGE = process.env.INJURY_URL || NflReport.HOME;
const DATA = process.env.PBP_DATA || path.join(ROOT, "data");
const REPORT = process.env.REPORT_URL || Report.HOME;
const HOUR = 36e5, DAY = 864e5, MIN = 6e4, TOO_BIG = 290_000;
// The NBA's report is out about 4 seconds after a quarter hour. It is asked for from OUT on, every AGAIN, until TRIED. After that the look of each minute does it.
const OUT = 3000, AGAIN = 3000, TRIED = 30_000;
const SOCCER = ["eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "uefa.champions", "usa.1", "uefa.europa", "eng.2", "ned.1", "por.1", "sco.1", "tur.1"];
export const LEAGUES = {
  nfl: { paths: ["football/nfl"], injuries: true, moves: true },
  nba: { paths: ["basketball/nba"], injuries: true, moves: true },
  cfb: { paths: ["football/college-football"] },
  cbb: { paths: ["basketball/mens-college-basketball"] },
  nhl: { paths: ["hockey/nhl"], injuries: true, moves: true },
  soccer: { paths: SOCCER.map(c => "soccer/" + c) }
};
// A change can move a simulation this long before the game.
const SOON = { nfl: 7 * DAY, nba: 36 * HOUR };

const stamp = now => new Date(now).toISOString();
const clock = () => Number(process.env.NOW || Date.now());
const readJson = (file, empty) => { try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return empty; } };
const save = (file, text) => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file + ".tmp", text); fs.renameSync(file + ".tmp", file); };

async function get(url, count, as = "json") {
  for (let i = 0; ; i++) {
    const began = Date.now();
    count.requests++;
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(20000) });
      // A report that isn't out yet is no failure.
      if (as === "bytes" && [403, 404].includes(r.status)) return null;
      if (!r.ok) throw Error("HTTP " + r.status);
      const body = as === "bytes" ? Buffer.from(await r.arrayBuffer()) : await r.text();
      count.bytes += Buffer.byteLength(body);
      return as === "json" ? JSON.parse(body) : body;
    } catch (err) {
      count.failed++;
      if (i >= 1) throw Error(err.name === "TimeoutError" ? "timed out" : err instanceof SyntaxError ? "not valid JSON" : err.cause?.code || err.message);
      await new Promise(r => setTimeout(r, 800));
    } finally { count.slowest_ms = Math.max(count.slowest_ms, Date.now() - began); }
  }
}

// ---- the site's own schedule: team ids, and who plays when

function embedded(name) {
  try { const raw = fs.readFileSync(path.join(DATA, name), "utf8"); return JSON.parse(raw.slice(raw.indexOf("push(") + 5, raw.lastIndexOf(")"))); } catch { return {}; }
}
export function schedule() {
  const s = embedded("schedule.js"), core = embedded("core.js");
  const from = { nfl: "nflWeeks", nba: "nbaDays", cfb: "cfbWeeks", cbb: "cbbDays", nhl: "nhlDays" }, out = {};
  for (const lg of Object.keys(LEAGUES)) {
    const games = [...Object.values(s[from[lg]] || {}).flat(), ...(Array.isArray(core[lg]) ? core[lg] : [])], teams = {};
    for (const g of games) for (const t of [g.away, g.home]) if (t?.id && t.abbr) teams[t.id] = t.abbr;
    out[lg] = { teams, games };
  }
  return out;
}
const coming = (games, now) => games.filter(g => g.statusName === "STATUS_SCHEDULED" && Date.parse(g.startUtc) > now);

// ---- one league

const source = (old, coverage = "full") => coverage === "none" ? { ok: true, at: null, tried: null, error: null, count: 0, coverage } : { ok: false, at: old?.at || null, tried: null, error: null, count: old?.count || 0, coverage };
const good = (s, now, count) => Object.assign(s, { ok: true, at: stamp(now), tried: stamp(now), error: null, count });
const bad = (s, now, error) => Object.assign(s, { ok: false, tried: stamp(now), error });

const plain = name => String(name || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\b(jr|sr|ii|iii|iv|v)\b/g, "").replace(/[^a-z]/g, "");
const CLUB_ABBR = { LA: "LAR", WAS: "WSH" };

function csv(text) {
  const rows = [];
  let row = [], cell = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) { if (c !== '"') cell += c; else if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false; }
    else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n") { row.push(cell.replace(/\r$/, "")); rows.push(row); row = []; cell = ""; }
    else cell += c;
  }
  if (cell || row.length) rows.push([...row, cell]);
  const head = rows.shift() || [];
  return rows.filter(r => r.length === head.length).map(r => Object.fromEntries(head.map((h, i) => [h, r[i]])));
}

// The clubs' own report for the latest week in nflverse's file: {week, players: {name|team: {status, practice}}}.
export function clubReport(text) {
  const rows = csv(text);
  if (!rows.length || !("report_status" in rows[0])) throw Error("not the injury report");
  const week = Math.max(...rows.map(r => Number(r.week)).filter(Number.isFinite)), out = {};
  const value = v => v && v !== "NA" ? v : null;
  for (const r of rows) if (Number(r.week) === week) out[plain(r.full_name) + "|" + (CLUB_ABBR[r.team] || r.team)] = { status: value(r.report_status), practice: value(r.practice_status) };
  return { week, players: out };
}

// NFL.com has the day's practice report hours before nflverse's file. The later week wins, and NFL.com when both have the same one; players only the file has stay.
export function clubPage(read, file) {
  if (file && file.week > read.week) return file.players;
  const mine = Object.fromEntries(read.rows.map(r => [plain(r.name) + "|" + r.team, { status: r.status, practice: r.practice }]));
  return file?.week === read.week ? { ...file.players, ...mine } : mine;
}

// Every version of each club's report of this week, with the time we first saw it: who is on it, also when ESPN's page doesn't have him, and what he did on the days before.
// null when nothing is new. An older page than the one we have, from a server that lags, changes nothing.
export function practiceReport(old, page, now) {
  const same = old && old.season === page.season && old.week === page.week;
  if (old && !same && (page.season < old.season || page.season === old.season && page.week < old.week)) return null;
  const teams = same ? { ...old.teams } : {}, by = {};
  for (const { team, ...r } of page.rows) (by[team] ||= []).push(r);
  let fresh = false;
  for (const [team, rows] of Object.entries(by)) {
    const had = teams[team] || [], text = JSON.stringify(rows);
    if (had.some(v => JSON.stringify(v.rows) === text)) continue;
    teams[team] = [...had, { at: stamp(now), rows }];
    fresh = true;
  }
  return fresh ? { schema: 1, season: page.season, week: page.week, teams } : null;
}

// On reserve and out both mean he does not play, so they don't disagree.
const same = (a, b) => a === b || [a, b].every(x => x === "out" || x === "reserve");

// Gives each note its time and what we took him for before it. Returns the players whose note says something new.
export function addNotes(players, old, now) {
  const fresh = [];
  for (const [id, p] of Object.entries(players)) {
    if (!p.note) continue;
    const { to, day, ...source } = p.note, was = old[id], before = was?.note;
    if (before?.seen && before.to === to && before.day === day) { p.note = before; continue; }
    // Listed as out but due back by then counts as in doubt, as in the simulator.
    const due = was && was.level === "out" && was.back && was.back <= day;
    const from = before?.day === day ? before.to : due ? "questionable" : was ? was.level : "active";
    p.note = { to, day, from, seen: stamp(now), ...source };
    if (from !== to) fresh.push(p);
  }
  return fresh;
}

function addClub(players, old, report, now) {
  for (const [id, p] of Object.entries(players)) {
    const was = old[id]?.club || null, row = report?.[plain(p.name) + "|" + p.team];
    const club = !report ? was : !row ? null : { ...row, at: was && was.status === row.status && was.practice === row.practice ? was.at : stamp(now) };
    const named = club?.status ? M.level(club.status) : null;
    players[id] = { ...p, club, conflict: !!named && !same(named, p.level) };
  }
}

// The newest official report, or the one we have when nothing newer is out. One not out yet answers 403.
export async function official(old, espn, teams, now, count) {
  for (const t of Report.slots(now)) {
    if (old && t <= Date.parse(old.at)) break;
    const url = Report.address(t, REPORT);
    const pdf = await get(url, count, "bytes");
    if (!pdf) continue;
    const read = Report.parse(pdf), byName = {}, fetched = new Set();
    const add = (team, id, name, pos) => { byName[team + "|" + plain(name)] ||= { id: String(id), name, pos: pos || "" }; };
    for (const [id, p] of Object.entries(espn)) add(p.team, id, p.name, p.pos);
    for (const day of Object.values(old?.days || {})) for (const [team, list] of Object.entries(day)) for (const [id, p] of Object.entries(list)) add(team, id, p.name, p.pos);
    // Healthy until now, so he is on no list yet: his team's roster has his id.
    for (const r of read.rows) {
      if (byName[r.team + "|" + plain(r.name)] || fetched.has(r.team)) continue;
      fetched.add(r.team);
      const team = Object.entries(teams).find(([, abbr]) => abbr === r.team)?.[0];
      try { for (const a of (await get(`${SITE}basketball/nba/teams/${team}/roster`, count)).athletes) add(r.team, a.id, a.displayName, a.position?.abbreviation); } catch (err) { console.log(`nba: no roster for ${r.team}: ${err.message}`); }
    }
    const { report, unknown } = Report.keep(old, read, (team, name) => byName[team + "|" + name] || null, url);
    console.log(`nba: official report of ${report.at}, ${read.rows.length} rows${unknown.length ? `, not found at ESPN: ${unknown.join(", ")}` : ""}`);
    return report;
  }
  return old;
}

// A player pushed off ESPN's NFL page has no newer word, so he would stay listed after a trade or a release. Once a day his team's roster on ESPN says
// whether he is still there: it has injured reserve and the practice squad too. One who left is dropped without a change, because he isn't healthy, just gone.
// `rosterOf(team)` gives ESPN's answer. A roster that can't be read, or is far too short, drops nobody.
const SQUAD = 40;
export async function stillThere(players, read, rosterOf, now) {
  const due = Object.keys(players).filter(id => !read[id] && !players[id].gone && !(now - Date.parse(players[id].rostered) < 20 * HOUR)), out = { ...players };
  for (const team of [...new Set(due.map(id => players[id].team))]) {
    let ids;
    try { ids = new Set((await rosterOf(team)).athletes.flatMap(g => g.items).map(a => String(a.id))); if (ids.size < SQUAD) throw Error(`only ${ids.size} players`); }
    catch (err) { console.log(`${team} roster not read: ${err.message}`); continue; }
    for (const id of due.filter(id => players[id].team === team)) {
      if (ids.has(id)) out[id] = { ...players[id], rostered: stamp(now) };
      else { delete out[id]; console.log(`${players[id].name} is no longer on ${team}'s roster, off the list`); }
    }
  }
  return out;
}

export async function league(lg, old, sched, now, count, report = null, last = {}, practice = null) {
  const spec = LEAGUES[lg], teams = sched[lg].teams;
  const sources = { news: source(old?.sources?.news), injuries: source(old?.sources?.injuries, spec.injuries ? "full" : "none"), moves: source(old?.sources?.moves, spec.moves ? "full" : "none") };
  let fresh = [], players = old?.players || {}, changes = [], notes = [];

  // News. Soccer asks several competitions, and counts as read when most of them answer.
  const errors = [];
  let rows = 0, answered = 0;
  await Promise.all(spec.paths.map(async p => {
    try {
      const d = await get(`${SITE}${p}/news?limit=50`, count);
      fresh.push(...E.items(lg, d, teams, now));
      rows += d.articles.length; answered++;
    } catch (err) { errors.push(spec.paths.length > 1 ? `${p.split("/")[1]}: ${err.message}` : err.message); }
  }));
  if (answered * 2 > spec.paths.length) good(sources.news, now, rows);
  if (errors.length) bad(sources.news, now, errors.sort().join("; "));

  let read = null;
  if (spec.injuries) {
    try {
      read = E.players(lg, await get(`${SITE}${spec.paths[0]}/injuries`, count));
      last["list " + lg] = listed(read);
      if (lg === "nba") {
        // The report is an extra: without one everything goes on with ESPN's list alone.
        try { report = await official(report, read, teams, now, count); }
        catch (err) { console.log(`::warning::the NBA's injury report was not read: ${err.message}`); }
        // Also with the last good one: a bad report must not make anyone healthy.
        read = Report.over(read, report, sched[lg].games, now, old?.players);
      }
      const was = { players: old?.players || {}, at: old?.sources?.injuries?.at || null }, r = M.refresh(was, read, now);
      const size = Object.values(read).filter(p => p.level !== "active").length;
      if (r.suspect) bad(sources.injuries, now, `suspect: only ${size} players, ${Object.keys(was.players).length} before`);
      else {
        ({ players, changes } = r);
        // What a note said about today's game is what he was taken for, not his general status.
        for (const c of changes) { const n = was.players[c.player]?.note; if (n?.day === Report.today(now)) c.from = n.to; }
        changes = changes.filter(c => c.from !== c.to);
        notes = addNotes(players, was.players, now);
        if (lg === "nfl") players = await stillThere(players, read, team => get(`${SITE}${spec.paths[0]}/teams/${team}/roster`, count), now);
        good(sources.injuries, now, size);
        for (const c of changes) fresh.push(E.injuryItem(lg, c, c.player, now, c));
        // Nothing is known about before the first read, so only recent entries are shown as items.
        if (!was.at) for (const [id, p] of Object.entries(players)) if (p.at && now - Date.parse(p.at) <= 3 * DAY) fresh.push(E.injuryItem(lg, p, id, now));
      }
    } catch (err) { read = null; bad(sources.injuries, now, err.message); }
  }

  let club = null;
  if (lg === "nfl" && Object.keys(players).length) {
    const d = new Date(now), season = d.getUTCMonth() >= 5 ? d.getUTCFullYear() : d.getUTCFullYear() - 1;
    let file = null;
    try { file = clubReport(await get(CLUB.replace("{}", season), count, "text")); club = file.players; } catch (err) { console.log(`nfl club report skipped: ${err.message}`); }
    try {
      const page = NflReport.parse(await get(INJURY_PAGE, count, "text"));
      if (page.season === season && page.rows.length) { club = clubPage(page, file); last.page = now; practice = practiceReport(practice, page, now); }
      else practice = null;
    } catch (err) {
      console.log(`NFL.com's report skipped: ${err.message}`);
      // A page that fails now and then must not bring yesterday's practice back, so what we had stays for a while.
      if (now - last.page < 6 * HOUR) club = null;
      practice = null;
    }
    players = { ...players };
    addClub(players, old?.players || {}, club, now);
  }

  if (spec.moves) {
    try {
      const d = await get(`${SITE}${spec.paths[0]}/transactions?limit=100`, count);
      const moves = E.moves(lg, d, now), known = Object.entries(read || old?.players || {}).map(([id, p]) => ({ id, name: p.name, team: p.team }));
      // Transactions carry no player ids, so names are matched against the same team's injury list.
      for (const m of moves) m.players = known.filter(p => m.teams.includes(p.team) && (" " + m.title + " ").includes(" " + p.name + " ")).map(p => ({ id: p.id, name: p.name }));
      fresh.push(...moves);
      good(sources.moves, now, d.transactions.length);
    } catch (err) { bad(sources.moves, now, err.message); }
  }

  const items = M.mergeItems(old?.items, fresh, now);
  for (const i of items) i.breaking = M.breaking(i, now);
  const all = [...changes.slice().sort((a, b) => a.name.localeCompare(b.name)), ...(old?.changes || [])].filter(c => now - Date.parse(c.seen) <= 14 * DAY);
  return { doc: { schema: 1, lg, updated: stamp(now), sources, items, players, changes: all }, changes, notes, report, practice };
}

// ---- files

const row = x => JSON.stringify(x);
const block = list => list.length ? `[\n${list.map(row).join(",\n")}\n]` : "[]";
export function write(doc) {
  const items = [...doc.items], changes = [...doc.changes];
  for (;;) {
    const players = Object.keys(doc.players).sort();
    const text = `{"schema":1,"lg":${row(doc.lg)},"updated":${row(doc.updated)},\n"sources":${row(doc.sources)},\n"items":${block(items)},\n"players":${players.length ? `{\n${players.map(id => row(id) + ":" + row(doc.players[id])).join(",\n")}\n}` : "{}"},\n"changes":${block(changes)}}\n`;
    // The page loads this file, so the oldest rows go first. The log keeps every change.
    if (Buffer.byteLength(text) <= TOO_BIG || !changes.length && !items.length) return text;
    if (changes.length > items.length) changes.splice(Math.floor(changes.length * .9)); else items.splice(Math.floor(items.length * .9));
  }
}
const writeReport = r => `{"schema":1,"at":${row(r.at)},"url":${row(r.url)},"waiting":${row(r.waiting)},"told":${row(r.told || {})},"days":{${Object.entries(r.days).map(([d, teams]) => `\n${row(d)}:{${Object.entries(teams).map(([t, list]) => `\n${row(t)}:${row(list)}`).join(",")}}`).join(",")}\n}}\n`;
const writePractice = r => `{"schema":1,"season":${r.season},"week":${r.week},"teams":{${Object.entries(r.teams).sort(([a], [b]) => a < b ? -1 : 1).map(([t, list]) => `\n${row(t)}:[${list.map(v => `\n{"at":${row(v.at)},"rows":[${v.rows.map(x => "\n" + row(x)).join(",")}]}`).join(",")}]`).join(",")}\n}}\n`;
// What a file says, apart from when it was read.
const substance = doc => doc && row({ ...doc, updated: 0, sources: Object.fromEntries(Object.entries(doc.sources).map(([k, s]) => [k, { ...s, at: !!s.at, tried: 0 }])), items: doc.items, players: doc.players });

export async function read(out, now = clock(), last = {}) {
  const began = Date.now(), count = { requests: 0, failed: 0, bytes: 0, slowest_ms: 0 }, sched = schedule(), changed = [], urgent = [], crashed = [], reported = [];
  await Promise.all(Object.keys(LEAGUES).map(async lg => {
    const file = path.join(out, lg + ".json"), old = readJson(file, null), saved = path.join(out, "nba-report.json"), week = path.join(out, "nfl-report.json");
    try {
      const { doc, changes, notes, report, practice } = await league(lg, old, sched, now, count, lg === "nba" ? readJson(saved, null) : null, last, lg === "nfl" ? readJson(week, null) : null), text = write(doc);
      if (report) {
        const teams = Report.fresh(readJson(saved, null), report);
        if (teams.length) console.log(`nba: first report of ${teams.map(t => t.team).join(", ")}`);
        reported.push(...pressing(lg, teams, sched[lg].games, now));
        save(saved, writeReport(report));
      }
      if (lg === "nfl" && practice) save(week, writePractice(practice));
      if (!old || substance(old) !== substance(JSON.parse(text)) || now - Date.parse(old.updated) >= 30 * MIN) save(file, text);
      if (changes.length) {
        const log = path.join(out, "log", `${lg}-${stamp(now).slice(0, 7)}.jsonl`);
        fs.mkdirSync(path.dirname(log), { recursive: true });
        fs.appendFileSync(log, changes.map(c => row(c) + "\n").join(""));
        changed.push(...changes.map(c => ({ lg, ...c })));
      }
      // A first miss is noted on the player. It has to be saved, or the second read can't confirm it.
      const missed = Object.entries(doc.players).filter(([id, p]) => p.gone && !old?.players?.[id]?.gone).map(([, p]) => p);
      urgent.push(...pressing(lg, [...changes, ...notes, ...missed], sched[lg].games, now));
      console.log(`${lg}: ${doc.items.length} items, ${Object.keys(doc.players).length} listed players, ${changes.length} changes${Object.entries(doc.sources).filter(([, s]) => !s.ok).map(([k, s]) => `, ${k} failed (${s.error})`).join("")}`);
    } catch (err) {
      // One league never stops another.
      crashed.push(lg);
      console.log(`${lg} skipped: ${err.stack || err.message}`);
    }
  }));
  const ms = Date.now() - began;
  usage(out, now, { reads: 1, requests: count.requests, failed: count.failed, bytes: count.bytes, ms, slowest_ms: count.slowest_ms });
  console.log(`read: ${count.requests} requests, ${count.failed} failed, ${Math.round(count.bytes / 1024)} KB, ${ms} ms`);
  return { changes: changed, urgent: [...urgent, ...reported], reported, crashed, count: { ...count, ms }, sched };
}

export function pressing(lg, players, games, now) {
  if (!SOON[lg]) return [];
  const teams = new Set(coming(games, now).filter(g => Date.parse(g.startUtc) - now <= SOON[lg]).flatMap(g => [g.away.abbr, g.home.abbr]));
  return players.filter(p => teams.has(p.team)).map(p => ({ lg, ...p }));
}

export function usage(out, now, add, extra = {}) {
  const file = path.join(out, "usage.json"), u = readJson(file, { days: {} }), day = stamp(now).slice(0, 10);
  const d = u.days[day] ||= { reads: 0, requests: 0, failed: 0, bytes: 0, ms: 0, slowest_ms: 0, commits: 0, runs_started: 0, ai: { calls: 0, tokens: 0, usd: 0 } };
  for (const [k, v] of Object.entries(add)) d[k] = k === "slowest_ms" ? Math.max(d[k] || 0, v) : (d[k] || 0) + v;
  u.days = Object.fromEntries(Object.entries(u.days).sort().slice(-30));
  Object.assign(u, extra);
  save(file, `{${u.committed ? `"committed":${row(u.committed)},` : ""}"days":{\n${Object.entries(u.days).map(([k, v]) => row(k) + ":" + row(v)).join(",\n")}\n}}\n`);
}

// ---- publishing, in Actions only

// Round the clock at Dean's ask: coaches say after a game, or in the morning, who sits out the next one.
export function nap(sched, now) {
  const starts = ["nfl", "nba"].flatMap(lg => coming(sched[lg].games, now).map(g => Date.parse(g.startUtc) - now));
  return Math.min(Infinity, ...starts) <= 90 * MIN ? 5 * MIN : 10 * MIN;
}
// Whether the same thing went wrong three times in a row. Once can be the network; then the job would stay green for hours while nothing is published.
export const stuck = (held, name, failed) => (held[name] = failed ? (held[name] || 0) + 1 : 0) >= 3;
export const due = (urgent, last, now) => urgent.length > 0 || !last || now - Date.parse(last) >= 28 * MIN;

const run = (cmd, args, opts = {}) => execFileSync(cmd, args, { cwd: ROOT, encoding: "utf8", stdio: ["ignore", "pipe", "inherit"], timeout: 120000, ...opts });
const git = (...args) => run("git", args);

// A simulator starts only if it says it has work. Its own rules decide what runs.
function simulators(changes) {
  return [["nfl", "sim.live", "sim-run.yml"], ["nba", "nba.live", "nba-run.yml"]].filter(([lg, module]) => {
    if (!changes.some(c => c.lg === lg)) return false;
    try { return run("python3", ["-m", module, "--anything-due"]).includes("work=true"); }
    catch (err) { console.log(`could not ask ${module}: ${err.message.split("\n")[0]}`); return false; }
  }).map(x => x[2]);
}

// Puts this run's files on the newest main. Nothing else writes data/news, so writing ours again is safe.
export async function publish(changes, now, reported = []) {
  const folder = path.join(ROOT, "data/news");
  const files = fs.readdirSync(folder, { recursive: true }).map(f => path.join(folder, f)).filter(f => /\.(json|jsonl)$/.test(f)).map(f => [f, fs.readFileSync(f, "utf8")]);
  const restore = () => { for (const [f, text] of files) save(f, text); };
  for (let i = 0; i < 4; i++) {
    try {
      git("fetch", "-q", "origin", "main");
      git("reset", "-q", "--hard", "origin/main");
      restore();
      // Asked before the commit, so that the count of runs started is saved with it.
      const start = simulators([...changes, ...reported]);
      usage(folder, now, { commits: 1, runs_started: start.length }, { committed: stamp(now) });
      git("add", "data/news");
      if (!git("diff", "--staged", "--name-only").trim()) return;
      git("commit", "-q", "-m", `Update news: ${changes.length} changes`);
      git("push", "-q", "origin", "HEAD:main");
      for (const workflow of start) {
        try { run("gh", ["workflow", "run", workflow, "--ref", "main", "-f", "publish=true"], { timeout: 60000 }); console.log(`started ${workflow}`); }
        catch (err) { console.log(`could not start ${workflow}: ${err.message.split("\n")[0]}`); }
      }
      return;
    } catch (err) {
      console.log(`push try ${i + 1} failed: ${err.message.split("\n")[0]}`);
      await new Promise(r => setTimeout(r, 3000 * (i + 1)));
    }
  }
  // Keep our files for the next try.
  restore();
  throw Error("could not push after several tries");
}

// Who is listed, and as what. Two answers that differ here differ in something a simulation could use.
export const listed = players => JSON.stringify(Object.entries(players).filter(([, p]) => p.level !== "active" || p.note).map(([id, p]) => [id, p.status, p.note?.to, p.note?.day]).sort());

// The leagues with a game in the next day, whose injury lists are looked at every minute.
export const watched = (sched, now) => Object.keys(SOON).filter(lg => coming(sched[lg]?.games || [], now).some(g => Date.parse(g.startUtc) - now <= DAY));

// Whether the NBA has an official report that we don't have yet. True once for each.
async function newReport(last, out, count) {
  const [slot] = Report.slots(clock(), 1), have = Date.parse(readJson(path.join(out, "nba-report.json"), null)?.at || 0);
  if (slot <= have || last.report === slot) return false;
  try { if (!await get(Report.address(slot, REPORT), count, "bytes")) return false; }
  catch (err) { console.log(`nba: official report not looked at: ${err.message}`); return false; }
  last.report = slot;
  console.log("nba: a new official report");
  return true;
}
// How long until the next quick look for it, in milliseconds. `last.report` is the newest one found.
export function untilReport(now, last) {
  const [slot] = Report.slots(now, 1), since = now - slot;
  if (last.report !== slot && since < TRIED) return since < OUT ? OUT - since : AGAIN;
  return slot + 15 * MIN + OUT - now;
}

// Looks at the scoreboards and the injury lists once a minute until the next read. It ends early when a list changed, so that the read comes at once.
// `last` lives as long as the job and holds the lists as last read, not as last looked at: ESPN's servers can answer the read with an older copy
// than the look before it, and then the change is still open and brings another read. A fault here never stops the news.
export async function pause(ms, sched, last, out, end = Date.now() + ms) {
  let found = 0, early = false;
  for (;;) {
    const began = Date.now(), count = { requests: 0, failed: 0, bytes: 0, slowest_ms: 0 };
    if (Clock.LIVE) {
      await Promise.all(Clock.boards(sched, clock()).map(async ([lg, day]) => {
        try {
          const rows = Clock.compare(lg, await get(SITE + Clock.address(lg, day), count), last, clock());
          Clock.append(out, rows);
          found += rows.length;
        } catch (err) { console.log(`${lg} lines not read: ${err.message}`); }
      }));
      let changed = false, report = false;
      await Promise.all(watched(sched, clock()).map(async lg => {
        try {
          const now = listed(E.players(lg, await get(`${SITE}${LEAGUES[lg].paths[0]}/injuries`, count))), was = last["list " + lg];
          if (!was) last["list " + lg] = now;
          else if (was !== now) { changed = true; console.log(`${lg}: the injury list changed`); }
        } catch (err) { console.log(`${lg} injury list not looked at: ${err.message}`); }
      }));
      // A new official report is read at once too. It comes out seconds after the quarter hour.
      if (watched(sched, clock()).includes("nba") && await newReport(last, out, count)) report = true;
      if (count.requests) usage(out, clock(), { clock_requests: count.requests, clock_failed: count.failed });
      // At once, but not twice within a minute: ESPN's servers can give the old and the new list in turns. A report comes once.
      if (report || changed && !(Date.now() - last.early < MIN)) { if (changed) last.early = Date.now(); return found; }
      if (changed) early = true;
    }
    const left = end - Date.now();
    if (left <= 0) return found;
    const next = Date.now() + Math.min(left, Math.max(0, MIN - (Date.now() - began)));
    // Until the next look only the report is asked for.
    while (Clock.LIVE && watched(sched, clock()).includes("nba")) {
      const wait = untilReport(clock(), last), count = { requests: 0, failed: 0, bytes: 0, slowest_ms: 0 };
      if (Date.now() + wait >= next) break;
      await new Promise(res => setTimeout(res, wait));
      const fresh = await newReport(last, out, count);
      if (count.requests) usage(out, clock(), { clock_requests: count.requests, clock_failed: count.failed });
      if (fresh) return found;
    }
    await new Promise(res => setTimeout(res, Math.max(0, next - Date.now())));
    if (early || end - Date.now() < 1000) return found;
  }
}

async function main(argv) {
  const value = name => argv.includes(name) ? argv[argv.indexOf(name) + 1] : null;
  const publishing = argv.includes("--publish"), minutes = Number(value("--minutes") || 0), out = value("--out") ? path.resolve(value("--out")) : path.join(ROOT, "data/news");
  if (publishing) {
    if (process.env.GITHUB_ACTIONS !== "true") throw Error("--publish runs only in GitHub Actions: it resets the checkout");
    if (value("--out")) throw Error("--publish writes data/news only");
    if (!LIVE) return console.log("LIVE is false, nothing to do");
  }
  const end = Date.now() + minutes * MIN;
  const last = {};
  let pending = [], urgent = [], reported = [], lines = 0, wrong = null;
  const held = {};
  const code = () => { try { return git("rev-parse", "HEAD:news"); } catch { return ""; } }, began = publishing ? code() : "";
  // The fresh job waits in the queue until this one has ended.
  const handOver = why => {
    try { run("gh", ["workflow", "run", "news.yml", "--ref", "main", "-f", "publish=true"], { timeout: 60000 }); console.log(`${why}, so a fresh job takes over`); return true; }
    catch (err) { console.log(`could not start a fresh job: ${err.message.split("\n")[0]}`); return false; }
  };
  for (;;) {
    const now = clock(), r = await read(out, now, last);
    pending.push(...r.changes);
    urgent.push(...r.urgent);
    reported.push(...r.reported);
    for (const lg of Object.keys(LEAGUES)) if (stuck(held, lg, r.crashed.includes(lg))) wrong = `${lg} could not be read three times in a row`;
    if (publishing && due(urgent, readJson(path.join(out, "usage.json"), {}).committed, now)) {
      try {
        await publish(pending, now, reported);
        pending = []; urgent = []; reported = []; lines = 0;
        stuck(held, "publish", false);
      } catch (err) {
        console.log(err.message);
        if (!minutes) throw err;
        if (stuck(held, "publish", true)) wrong = "nothing could be published three times in a row";
      }
    }
    // A red run is what sim/watch.py reports. A fresh job tries again meanwhile.
    if (publishing && minutes && wrong) {
      if (lines || pending.length) try { await publish(pending, now); } catch (err) { console.log(err.message); }
      console.log(`::error::${wrong}`);
      handOver(wrong);
      process.exitCode = 1;
      return;
    }
    // Publishing brings in the newest main. When this code changed there, a fresh job takes over with everything saved.
    if (publishing && minutes && !pending.length && !lines && code() !== began && handOver("the code changed")) return;
    const wait = minutes ? nap(r.sched, clock()) : 0;
    if (!wait || Date.now() + wait > end) {
      // Line moves can't be read again later, and a change would get a later time, so both are saved before the job ends.
      if (publishing && (lines || pending.length)) try { await publish(pending, now); } catch (err) { console.log(err.message); }
      // GitHub drops most scheduled starts, so none is waited for.
      if (publishing && minutes) handOver("time is up");
      return;
    }
    lines += await pause(wait, r.sched, last, out);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await main(process.argv.slice(2));
