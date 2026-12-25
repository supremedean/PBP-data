// Replays this season with props-model.js, the site's current NBA projections, the same way test-props.mjs does.
// Usage: node nba/old_model.mjs > projections.jsonl     (run by `python -m nba.grade`)
import fs from "node:fs";
import "../props-model.js";
const M = globalThis.PropModel, read = f => { const t = fs.readFileSync(f, "utf8"); return JSON.parse(t.slice(t.indexOf("push(") + 5, t.lastIndexOf(")"))); };
const schedule = read("data/schedule.js"), core = read("data/core.js"), boxes = {}, positions = {}, lines = {};
for (const f of fs.readdirSync("data/history")) Object.assign(boxes, JSON.parse(fs.readFileSync("data/history/" + f)).teamLines);
for (const f of fs.readdirSync("data/lines")) Object.assign(lines, JSON.parse(fs.readFileSync("data/lines/" + f)));
for (const r of Object.values(core.nbaRosters)) for (const p of r) positions[p.name] = p.pos;
for (const g of Object.values(core.nbaLineups || {})) for (const r of Object.values(g)) for (const [n, p] of r) positions[n] ??= p;
const games = Object.values(schedule.nbaDays).flat().filter(g => g.statusName === "STATUS_FINAL" && boxes[g.id]).sort((a, b) => a.startUtc.localeCompare(b.startUtc));
const ix = new M.Index("nba", positions), out = [];
for (const g of games) {
  for (const [t, o, home] of [[g.away, g.home, false], [g.home, g.away, true]]) {
    const box = boxes[g.id][t.abbr];
    if (!box) continue;
    const gone = [...ix.regulars(t.abbr).keys()].filter(n => !(box[n]?.MIN > 0));
    for (const [name, line] of Object.entries(box)) if (line.MIN > 0) for (const stat of M.STATS.nba) {
      const book = lines[g.id]?.[name]?.[stat];
      if (!book) continue;
      const p = ix.project({ name, team: t.abbr, opp: o.abbr, home, at: Date.parse(g.startUtc), stat, out: gone });
      out.push(JSON.stringify({ game_id: +g.id, name, stat, line: book[0], book: M.fair(book[1], book[2]), over: book[1], under: book[2], actual: M.value(line, stat), old: p && M.over("nba", stat, p.mean, book[0]), old_mean: p && p.mean }));
    }
  }
  ix.add(g, boxes[g.id]);
}
process.stdout.write(out.join("\n") + "\n");
