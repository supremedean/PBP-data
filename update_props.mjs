// Saves DraftKings player lines and injury reports from ESPN for the Props tab.
//   data/props.json         upcoming games: current line, prices, alternate lines, movement, and when each game's were last read
//   data/injuries.json      league injury lists; `read` gives a league's older time when its list could not be read this time
//   data/lines/<month>.json last listed line for finished games, used to grade the model
import fs from "node:fs";
import path from "node:path";
import "./props-model.js";
const M = globalThis.PropModel;
const SITE = process.env.ESPN_API || "https://site.api.espn.com/apis/site/v2/sports/", CORE = process.env.ESPN_CORE || "https://sports.core.api.espn.com/v2/sports/";
const LEAGUES = { nba: ["basketball", "nba", "nbaDays", 3], nfl: ["football", "nfl", "nflWeeks", 8] };
const MAX_OLD = Number(process.env.MAX_OLD || 70), NOW = Number(process.env.NOW || Date.now());
async function get(url) {
  for (let i = 0; ; i++) {
    try { const r = await fetch(url, { signal: AbortSignal.timeout(20000) }); if (!r.ok) throw Error("HTTP " + r.status); return await r.json(); }
    catch (err) { if (i >= 1) throw err; await new Promise(r => setTimeout(r, 800)); }
  }
}
async function pool(list, n, work) { const todo = [...list]; await Promise.all(Array.from({ length: n }, async () => { while (todo.length) await work(todo.shift()); })); }
const load = (file, empty) => { try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch { return empty; } };
const save = (file, text) => { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file + ".tmp", text); fs.renameSync(file + ".tmp", file); };
async function lines(lg, id) {
  const [sport, league] = LEAGUES[lg], base = `${CORE}${sport}/leagues/${league}/events/${id}/competitions/${id}/odds/100/propBets?limit=1000&page=`, items = [];
  for (let page = 1, pages = 1; page <= pages && page <= 5; page++) { const d = await get(base + page); pages = d.pageCount || 1; items.push(...(d.items || [])); }
  return M.parseProps(lg, items);
}
const raw = fs.readFileSync("data/schedule.js", "utf8"), schedule = JSON.parse(raw.slice(raw.indexOf("push(") + 5, raw.lastIndexOf(")")));
const before = load("data/props.json", { games: {} }), next = { updated: new Date(NOW).toISOString(), games: {}, read: {} }, injuries = { updated: next.updated };
let failed = 0;
for (const lg of Object.keys(LEAGUES)) {
  const [sport, league, bucket, days] = LEAGUES[lg], all = Object.values(schedule[bucket] || {}).flat(), names = new Map();
  try {
    const d = await get(`${SITE}${sport}/${league}/injuries`);
    injuries[lg] = (d.injuries || []).flatMap(t => (t.injuries || []).map(i => ({ team: i.athlete?.team?.abbreviation || "", name: i.athlete?.displayName || "", pos: i.athlete?.position?.abbreviation || "", status: i.status || "", injury: [i.details?.side, i.details?.type].filter(x => x && x !== "Not Specified").join(" "), back: i.details?.returnDate || "", date: i.date || "" }))).filter(i => i.team && i.name && i.status && i.status !== "Active");
  } catch (err) { failed++; console.log(`${lg} injuries skipped: ${err.message}`); const old = load("data/injuries.json", {}); if (old[lg]) { injuries[lg] = old[lg]; (injuries.read ||= {})[lg] = old.read?.[lg] || old.updated; } }
  const teams = [...new Map(all.flatMap(g => [g.away, g.home]).filter(t => t.id).map(t => [t.id, t.abbr]))];
  const noRoster = new Set();   // teams whose players can't be named this time
  await pool(teams.slice(0, 34), 6, async ([id, abbr]) => { try { for (const p of ((await get(`${SITE}${sport}/${league}/teams/${id}/roster`)).athletes || []).flatMap(a => a.items || [a])) if (p.id && p.displayName) names.set(String(p.id), [p.displayName, abbr]); } catch { failed++; noRoster.add(abbr); } });
  const upcoming = all.filter(g => { const t = Date.parse(g.startUtc); return g.statusName === "STATUS_SCHEDULED" && t > NOW && t < NOW + days * 864e5; });
  await pool(upcoming, 4, async g => {
    // The old lines stay, with the time they were really read. A game saved before read times has none.
    const keep = () => { if (before.games[g.id]) { next.games[g.id] = before.games[g.id]; if (before.read?.[g.id]) next.read[g.id] = before.read[g.id]; } };
    let found;
    try { found = await lines(lg, g.id); } catch (err) { failed++; return keep(); }
    // Without a roster its players' lines would be dropped, which would erase good lines.
    if (before.games[g.id] && [g.away.abbr, g.home.abbr].some(t => noRoster.has(t))) return keep();
    const was = new Map((before.games[g.id]?.lines || []).map(l => [l.id + "|" + l.stat, l])), list = [];
    for (const [key, p] of Object.entries(found)) {
      const who = names.get(p.id);
      if (!who || ![g.away.abbr, g.home.abbr].includes(who[1])) continue;
      const moves = [...(was.get(key)?.moves || [])], last = moves.at(-1);
      if (p.line !== null && (!last || last[1] !== p.line || last[2] !== p.over || last[3] !== p.under)) moves.push([next.updated, p.line, p.over, p.under]);
      list.push({ id: p.id, name: who[0], team: who[1], stat: p.stat, line: p.line, open: p.open ?? null, over: p.over ?? null, under: p.under ?? null, alts: p.alts, moves: moves.slice(-12) });
    }
    if (!list.length) return;
    next.games[g.id] = { lg, at: g.startUtc, lines: list.sort((a, b) => a.name.localeCompare(b.name) || a.stat.localeCompare(b.stat)) };
    next.read[g.id] = next.updated;
  });
  // Last listed lines for finished games, newest first, a batch each run.
  const files = new Map(), month = g => g.startUtc.slice(0, 7), file = m => { if (!files.has(m)) files.set(m, { data: load(`data/lines/${m}.json`, {}), changed: false }); return files.get(m); };
  const old = all.filter(g => g.statusName === "STATUS_FINAL" && !file(month(g)).data[g.id]).sort((a, b) => b.startUtc.localeCompare(a.startUtc)).slice(0, MAX_OLD);
  await pool(old, 4, async g => {
    try {
      const out = {};
      for (const p of Object.values(await lines(lg, g.id))) { const who = names.get(p.id); if (who && p.line !== null) (out[who[0]] ||= {})[p.stat] = [p.line, p.over ?? null, p.under ?? null]; }
      const f = file(month(g)); f.data[g.id] = out; f.changed = true;
    } catch { failed++; }
  });
  for (const [m, f] of files) if (f.changed) save(`data/lines/${m}.json`, "{\n" + Object.keys(f.data).sort().map(id => JSON.stringify(id) + ":" + JSON.stringify(f.data[id])).join(",\n") + "\n}\n");
  console.log(`${lg}: ${Object.values(next.games).filter(g => g.lg === lg).length} of ${upcoming.length} upcoming games with lines, ${old.length} older games checked, ${injuries[lg]?.length || 0} injuries`);
}
save("data/props.json", `{"updated":${JSON.stringify(next.updated)},"months":${JSON.stringify(fs.existsSync("data/lines") ? fs.readdirSync("data/lines").filter(n => n.endsWith(".json")).map(n => n.slice(0, -5)).sort() : [])},"read":${JSON.stringify(Object.fromEntries(Object.entries(next.read).sort()))},
"games":{\n${Object.keys(next.games).sort().map(id => JSON.stringify(id) + ":" + JSON.stringify(next.games[id])).join(",\n")}\n}}\n`);
save("data/injuries.json", JSON.stringify(injuries));
console.log(`Props saved${failed ? `, ${failed} requests failed` : ""}`);
