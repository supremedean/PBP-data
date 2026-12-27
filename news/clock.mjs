// The news clock: when DraftKings' line for a coming NFL or NBA game moved, or left ESPN's scoreboard, to the minute. news/CONTRACT.md describes the file.
// It only records. Set beside a change's `seen` in data/news/log it says whether we heard before the book moved.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

// The page and this read the scoreboard the same way (hold.js).
const Hold = createRequire(import.meta.url)("../hold.js");

export const LIVE = true;       // false stops the looks and leaves the rest of the news alone
export const CLOSE = 3 * 36e5;  // looks begin this long before a start
const PATH = { nfl: "football/nfl", nba: "basketball/nba" };
const shown = (board, id) => { const l = Hold.fromBoard(board, id); return l && l !== "none"; };
const day = t => new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(t).replaceAll("-", "");

// The scoreboards worth reading now: [[league, day], ..].
export function boards(sched, now) {
  const out = new Set();
  for (const lg of Object.keys(PATH)) for (const g of sched[lg]?.games || []) {
    const t = Date.parse(g.startUtc);
    if (g.statusName === "STATUS_SCHEDULED" && t > now && t - now <= CLOSE) out.add(lg + " " + day(t));
  }
  return [...out].map(x => x.split(" "));
}
export const address = (lg, d) => `${PATH[lg]}/scoreboard?dates=${d}&limit=100`;

// What one look at a scoreboard adds. `last` keeps each game's newest line between looks: { espn: { line, at } }.
export function compare(lg, board, last, now) {
  const rows = [], seen = {}, at = new Date(now).toISOString();
  for (const e of Array.isArray(board?.events) ? board.events : []) {
    const start = Date.parse(e.date), old = last[e.id];
    if (e.status?.type?.state !== "pre" || !(start > now) || start - now > CLOSE) continue;
    let line = Hold.fromBoard(board, e.id);
    // No line anywhere else either: the feed is at fault, so nothing is known about this game.
    if (line === "none" && !board.events.some(x => x.id !== e.id && x.status?.type?.state === "pre" && shown(board, x.id))) continue;
    line = line === "none" ? null : [line.home_by, line.total];
    if (!old || JSON.stringify(old.line) !== JSON.stringify(line)) {
      const team = side => e.competitions[0].competitors.find(c => c.homeAway === side)?.team?.abbreviation || null;
      rows.push({ lg, game: String(e.id), away: team("away"), home: team("home"), start: new Date(start).toISOString(), book: "draftkings", via: "espn", after: old?.at || null, seen: at, from: old ? old.line : null, to: line, first: !old });
    }
    seen[e.id] = { line, at };
  }
  // Only now: a fault halfway through must not leave a move noted here and written nowhere.
  Object.assign(last, seen);
  return rows;
}

export function append(folder, rows) {
  for (const r of rows) {
    const file = path.join(folder, "clock", `${r.lg}-${r.seen.slice(0, 7)}.jsonl`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.appendFileSync(file, JSON.stringify(r) + "\n");
  }
}
