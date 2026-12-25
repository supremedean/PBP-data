// Saves box scores and per-quarter splits for finished NBA, NFL and NHL games.
// It runs the site's own stat functions, taken from template.html, so the saved
// numbers always match what the page would work out.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const MAX_GAMES = Number(process.env.MAX_GAMES || 120);
const DIR = "data/history";
const API = process.env.ESPN_API || "https://site.api.espn.com/apis/site/v2/sports/";
const PATHS = { nba: "basketball/nba", nfl: "football/nfl", nhl: "hockey/nhl" };
const BUCKETS = { nba: "nbaDays", nfl: "nflWeeks", nhl: "nhlDays" };

export function statFunctions(template) {
  const lines = template.split("\n"), found = new Map();
  for (let i = 0; i < lines.length; i++) {
    const name = lines[i].match(/^(?:function|const) ([A-Za-z_$][\w$]*)/)?.[1];
    if (!name || found.has(name)) continue;
    let end = i;
    const oneLine = lines[i].startsWith("function") ? /\}\s*$/.test(lines[i]) : /;\s*$/.test(lines[i]);
    if (!oneLine) while (end < lines.length - 1 && !/^[}\]]\)?;?\s*$/.test(lines[end])) end++;
    found.set(name, lines.slice(i, end + 1).join("\n"));
  }
  const wanted = new Set(), queue = ["teamLines", "rosterSplits", "rosterMinutes"];
  while (queue.length) {
    const name = queue.pop();
    if (wanted.has(name)) continue;
    if (!found.has(name)) throw Error("Missing function " + name);
    wanted.add(name);
    for (const word of found.get(name).match(/[A-Za-z_$][\w$]*/g)) if (found.has(word) && !wanted.has(word)) queue.push(word);
  }
  const code = [...found].filter(([n]) => wanted.has(n)).map(([, v]) => v).join("\n");
  return vm.runInNewContext(code + "\n;({teamLines,rosterSplits,rosterMinutes})", {});
}
export function summarize(fn, lg, data) {
  const basket = lg === "nba", box = fn.teamLines(data, basket, lg);
  if (Object.keys(box).length < 2) return null;
  const splits = fn.rosterSplits(data, lg, box);
  if (basket) fn.rosterMinutes(data, lg, box, splits);
  return { box, splits };
}
function save(file, month) {
  const rows = key => "{\n" + Object.keys(month[key]).sort().map(id => JSON.stringify(id) + ":" + JSON.stringify(month[key][id])).join(",\n") + "\n}";
  fs.writeFileSync(file + ".tmp", `{"teamLines":${rows("teamLines")},"splits":${rows("splits")}}\n`);
  fs.renameSync(file + ".tmp", file);
}
async function main() {
  const raw = fs.readFileSync("data/schedule.js", "utf8");
  const schedule = JSON.parse(raw.slice(raw.indexOf("(", 1 + raw.indexOf("push")) + 1, raw.lastIndexOf(")")));
  const fn = statFunctions(fs.readFileSync("template.html", "utf8"));
  fs.mkdirSync(DIR, { recursive: true });
  const months = new Map(), have = new Set();
  for (const name of fs.readdirSync(DIR).filter(n => n.endsWith(".json"))) {
    const month = JSON.parse(fs.readFileSync(path.join(DIR, name), "utf8"));
    months.set(name.slice(0, 7), month);
    Object.keys(month.teamLines).forEach(id => have.add(id));
  }
  const todo = Object.entries(BUCKETS).flatMap(([lg, key]) => Object.values(schedule[key] || {}).flat()
    .filter(g => g.statusName === "STATUS_FINAL" && !have.has(String(g.id))).map(g => ({ lg, id: String(g.id), at: g.startUtc })))
    .sort((a, b) => b.at.localeCompare(a.at)).slice(0, MAX_GAMES);
  const changed = new Set();
  let failed = 0;
  const work = async () => {
    for (let g; (g = todo.shift());) {
      try {
        const res = await fetch(API + PATHS[g.lg] + "/summary?event=" + g.id, { signal: AbortSignal.timeout(20000) });
        if (!res.ok) throw Error("HTTP " + res.status);
        const data = await res.json();
        if (!data.header?.competitions?.[0]?.status?.type?.completed) continue;
        const out = summarize(fn, g.lg, data);
        if (!out) continue;
        const key = g.at.slice(0, 7), month = months.get(key) || { teamLines: {}, splits: {} };
        months.set(key, month);
        month.teamLines[g.id] = out.box;
        if (out.splits) month.splits[g.id] = out.splits;
        changed.add(key);
      } catch (err) { failed++; if (failed <= 5) console.log(`${g.lg} ${g.id} skipped: ${err.message}`); }
    }
  };
  await Promise.all([work(), work(), work(), work()]);
  for (const key of changed) save(path.join(DIR, key + ".json"), months.get(key));
  console.log(`History updated: ${[...changed].join(", ") || "nothing new"}${failed ? `, ${failed} games failed` : ""}`);
}
if (process.argv[1]?.endsWith("update_history.mjs")) await main();
