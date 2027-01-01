// Reads the NBA's official injury report, a public PDF that comes out every 15 minutes, and sets it beside ESPN's list.
// Only facts are kept: who, for which game, the status and the reason. No PDF library: the report is plain text at fixed places, in compressed streams.
import zlib from "node:zlib";

const MIN = 6e4, HOUR = 36e5, SLOT = 15 * MIN;
export const HOME = "https://ak-static.cms.nba.com/referee/injury/";
export const FRESH = 3 * HOUR;      // an older report says nothing any more
const TEAMS = {
  "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN", "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE", "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN",
  "Detroit Pistons": "DET", "Golden State Warriors": "GS", "Houston Rockets": "HOU", "Indiana Pacers": "IND", "LA Clippers": "LAC", "Los Angeles Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM",
  "Miami Heat": "MIA", "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NO", "New York Knicks": "NY", "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI",
  "Phoenix Suns": "PHX", "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SA", "Toronto Raptors": "TOR", "Utah Jazz": "UTAH", "Washington Wizards": "WSH"
};
const LEVEL = { Out: "out", Doubtful: "doubtful", Questionable: "questionable", Probable: "active", Available: "active" };
const plain = name => String(name || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\b(jr|sr|ii|iii|iv|v)\b/g, "").replace(/[^a-z]/g, "");

// ---- which report

const eastern = t => Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: true }).formatToParts(t).map(p => [p.type, p.value]));
export const today = t => { const p = eastern(t); return `${p.year}-${p.month}-${p.day}`; };
// The newest quarter hours, newest first. The file for 5:30 PM appears a few seconds after 5:30 PM.
export const slots = (now, n = 3) => Array.from({ length: n }, (_, i) => (Math.floor(now / SLOT) - i) * SLOT);
export const address = (t, base = HOME) => { const p = eastern(t); return `${base}Injury-Report_${p.year}-${p.month}-${p.day}_${p.hour}_${p.minute}${p.dayPeriod}.pdf`; };

// ---- the PDF

const literal = s => s.replace(/\\([0-7]{1,3}|[\s\S])/g, (_, c) => /^[0-7]/.test(c) ? String.fromCharCode(parseInt(c, 8)) : { n: "\n", r: "\r", t: "\t", b: "", f: "" }[c] ?? c);
const latin = new TextDecoder("windows-1252");
// Every word with its place, page by page: [[{x, y, text}, ..], ..].
export function words(pdf) {
  const pages = [];
  for (let at = 0; (at = pdf.indexOf("stream", at)) >= 0;) {
    const from = at + 6 + (pdf[at + 6] === 13 ? 2 : 1), to = pdf.indexOf("endstream", from);
    if (to < 0) break;
    at = to + 9;
    let raw;
    try { raw = zlib.inflateSync(pdf.subarray(from, to), { maxOutputLength: 5e6, finishFlush: zlib.constants.Z_SYNC_FLUSH }); } catch { continue; }
    const text = latin.decode(raw);
    if (!/\bBT\b/.test(text) || !/\bTj\b/.test(text)) continue;
    const page = [];
    let x = 0, y = 0;
    for (const m of text.matchAll(/\bBT\b|(-?[\d.]+) (-?[\d.]+) Td|\(((?:\\[\s\S]|[^\\()])*)\) ?Tj/g)) {
      if (m[1] !== undefined) { x += Number(m[1]); y += Number(m[2]); }
      else if (m[3] !== undefined) { if (literal(m[3]).trim()) page.push({ x, y, text: literal(m[3]).trim() }); }
      else x = y = 0;
    }
    pages.push(page);
  }
  const number = page => { const i = page.findIndex((w, k) => w.text === "Page" && page[k + 2]?.text === "of"); return i < 0 ? 99 : Number(page[i + 1].text); };
  return pages.sort((a, b) => number(a) - number(b));
}

const COLUMNS = ["day", "time", "matchup", "team", "name", "status", "reason"], HEADS = ["Date", "Time", "Matchup", "Team", "Player", "Current", "Reason"];
// {at, rows: [{day, team, name, status, to, reason}], waiting: [{day, team}]}. Throws when the layout is not the one we know.
export function parse(pdf) {
  const pages = words(pdf), first = pages[0] || [];
  const title = first.map(w => w.text).join(" ").match(/Report: (\d\d)\/(\d\d)\/(\d\d) (\d\d):(\d\d) ([AP]M)/);
  const total = Number(first[first.findIndex((w, k) => w.text === "Page" && first[k + 2]?.text === "of") + 3]?.text);
  if (total !== pages.length) throw Error(`${pages.length} pages where the report has ${total}`);
  const edges = HEADS.map(h => first.find(w => w.text === h)).map((w, i, all) => i === 0 || i === 1 ? w && first.filter(o => o.text === "Game" && Math.abs(o.y - w.y) < 1 && o.x < w.x).at(-1)?.x : w?.x);
  if (!title || edges.some(e => e === undefined) || edges.some((e, i) => i && e <= edges[i - 1])) throw Error("not the injury report we know");
  const head = first.find(w => w.text === "Matchup").y, column = x => edges.findLastIndex(e => x >= e - 3), rows = [], waiting = [];
  let day = null, team = null, above = [];
  for (const [n, page] of pages.entries()) {
    const foot = page.find((w, k) => w.text === "Page" && page[k + 2]?.text === "of")?.y ?? Infinity;
    const lines = new Map();
    for (const w of page) {
      if (w.y >= foot - 1 || w.y <= (n ? 72 : head + 1)) continue;
      const key = [...lines.keys()].find(y => Math.abs(y - w.y) < 1.5) ?? w.y;
      if (!lines.has(key)) lines.set(key, {});
      const line = lines.get(key), c = COLUMNS[Math.max(0, column(w.x))];
      line[c] = line[c] ? line[c] + " " + w.text : w.text;
    }
    for (const [, l] of [...lines].sort((a, b) => a[0] - b[0])) {
      if (l.day) { const d = l.day.match(/^(\d\d)\/(\d\d)\/(\d{4})$/); if (!d) throw Error("a date that isn't one: " + l.day); day = `${d[3]}-${d[1]}-${d[2]}`; team = null; }
      if (l.matchup) team = null;
      if (l.team) { team = TEAMS[l.team]; if (!team) throw Error("an unknown team: " + l.team); }
      if (l.name || l.status) {
        if (!day || !team || !LEVEL[l.status] || !/,/.test(l.name || "")) throw Error(`a row that can't be read: ${l.name} ${l.status}`);
        const [last, ...given] = l.name.replace(/- /g, "-").split(", ");
        rows.push({ day, team, name: `${given.join(" ")} ${last}`.trim(), status: l.status, to: LEVEL[l.status], reason: [...above, l.reason || ""] });
        above = [];
      } else if (/NOT YET SUBMITTED/.test(l.reason || "")) waiting.push({ day, team });
      // A long reason starts above its player's line and ends below it, or on the next page.
      else if (l.reason && (above.length || /^Injury\/Illness/.test(l.reason) || !rows.length)) above.push(l.reason);
      else if (l.reason) rows.at(-1).reason.push(l.reason);
    }
  }
  for (const r of rows) r.reason = r.reason.filter(Boolean).join(" ").replace(/^Injury\/Illness - /, "");
  const [, mo, d, yy, h, mi, half] = title;
  // The title is in Eastern time: the moment whose Eastern clock shows it.
  const wall = Date.UTC(2000 + Number(yy), mo - 1, d, Number(h) % 12 + (half === "PM" ? 12 : 0), mi);
  const at = [4, 5].map(z => wall + z * HOUR).find(t => { const p = eastern(t); return Number(p.hour) % 12 === Number(h) % 12 && p.dayPeriod === half; });
  return { at: new Date(at).toISOString(), rows, waiting };
}

// ---- what we keep

// data/news/nba-report.json. `ids` finds a player: (team, plain name) => {id, pos} or null. `since` is when the report first gave this status: only then was it news.
export function keep(old, read, ids, url) {
  const days = {}, waiting = {}, gap = old ? Date.parse(read.at) - Date.parse(old.at) : Infinity, unknown = [];
  // After a gap nobody knows when a status came, so it counts from the last report that didn't have it.
  const news = gap <= 20 * MIN ? read.at : new Date(Math.max(Date.parse(read.at) - FRESH, old ? Date.parse(old.at) : 0)).toISOString();
  for (const r of read.rows) {
    const who = ids(r.team, plain(r.name));
    if (!who) { unknown.push(`${r.name} (${r.team})`); continue; }
    const was = old?.days?.[r.day]?.[r.team]?.[who.id], same = was?.status === r.status;
    ((days[r.day] ||= {})[r.team] ||= {})[who.id] = { name: who.name || r.name, pos: who.pos || was?.pos || "", status: r.status, to: r.to, reason: r.reason, since: same ? was.since : news, ...(same && was.listed ? { listed: true } : {}) };
  }
  for (const w of read.waiting) (waiting[w.day] ||= []).push(w.team);
  // When each team first had its word on a day's game in: the first report that lists a man of theirs, or no longer waits for them.
  const told = {};
  for (const day of new Set([...Object.keys(days), ...Object.keys(waiting), ...Object.keys({ ...old?.told, ...old?.waiting }).filter(d => d >= today(Date.parse(read.at)))])) {
    const known = old?.told?.[day] || {}, due = waiting[day] || [];
    for (const team of new Set([...Object.keys(known), ...Object.keys(days[day] || {}), ...(old?.waiting?.[day] || [])])) {
      if (due.includes(team)) continue;
      // Reports saved before this was kept say since when its men are listed.
      const listed = known[team] || !old?.days?.[day]?.[team] ? [] : Object.values(old.days[day][team]).map(p => p.since);
      (told[day] ||= {})[team] = known[team] || listed.sort()[0] || read.at;
    }
  }
  return { report: { schema: 1, at: read.at, url, days, waiting, told }, unknown };
}
// The teams whose word on a game came in between two reports we kept.
export const fresh = (old, now) => !old?.told ? [] : Object.entries(now?.told || {}).flatMap(([day, teams]) => Object.keys(teams).filter(t => !old.told[day]?.[t]).map(team => ({ team, day })));

const league = r => /^G League/i.test(r.reason);
const LATE = 30 * MIN;              // writers still repeat the report before for a while after a player is ruled out
// ESPN's list with the official report over it. The newer word wins: ESPN's by its own date, the report's by `since`. nba/feed.py does the same.
// Marks in `report` whom ESPN has listed since, because someone ESPN then drops was cleared after the report's word.
// `before` is whom we had listed. ESPN drops a cleared player, and the report's word then makes him active without a second look at ESPN.
export function over(players, report, games, now, before = {}) {
  if (!report || !(now - Date.parse(report.at) <= FRESH)) return players;
  const out = { ...players }, days = Object.keys(report.days).sort();
  for (const team of new Set(days.flatMap(d => Object.keys(report.days[d])))) {
    // His next game. Once it has begun its rows stay until the report has some for a later one.
    const mine = days.filter(d => report.days[d][team] && d >= today(now - 6 * HOUR));
    const next = mine.find(d => games.some(g => [g.away.abbr, g.home.abbr].includes(team) && today(Date.parse(g.startUtc)) === d && Date.parse(g.startUtc) > now)) || mine.at(-1);
    for (const [id, r] of Object.entries(report.days[next]?.[team] || {})) {
      if (league(r)) continue;                                   // assigned to the G League: the report has it, but it isn't news
      const p = players[id], cleared = !p && r.to === "active" && !r.listed && before[id]?.team === team;
      if (p && p.level !== "active") r.listed = true;
      else if (!p && r.listed && r.to !== "out") continue;
      const word = Date.parse(p?.at || r.since), since = Date.parse(r.since);
      // An Out also wins when the league has repeated it well after ESPN's word.
      const newer = r.to === "out" ? word - since > LATE && Date.parse(report.at) - word <= LATE : word > since;
      // ESPN's status can stay at Day-To-Day while its newer note repeats the report's word for this game.
      if (newer && (p.note?.day === next ? p.note.to : p.level) !== r.to) continue;
      if (!cleared && (p ? p.level : "active") === r.to) {
        // ESPN's general Out can come with a return date that lets him play tonight. The report's Out is about tonight, so it is kept like ESPN's own note on a game.
        if (r.to === "out") out[id] = { ...p, note: { to: "out", day: next, by: "the NBA's injury report", url: report.url } };
        continue;
      }
      out[id] = { name: p?.name || r.name, team, pos: p?.pos || r.pos, status: r.to === "active" ? "Active" : r.status, level: r.to, injury: r.reason, back: p?.back || "", at: r.since, by: "the NBA's injury report", url: report.url, club: null, conflict: false, confirmed: true };
    }
  }
  return out;
}
