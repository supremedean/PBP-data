// Replays this season with props-model.js: before each finished NFL game, a projection for everyone it knows on both teams.
// Usage: node sim/backtest/old_model.mjs > projections.jsonl     (run by `python -m sim.backtest.props --old`)
import fs from "node:fs";
import "../../props-model.js";
const M = globalThis.PropModel, read = f => { const t = fs.readFileSync(f, "utf8"); return JSON.parse(t.slice(t.indexOf("push(") + 5, t.lastIndexOf(")"))); };
const schedule = read("data/schedule.js"), boxes = {}, splits = {};
for (const f of fs.readdirSync("data/history")) { const m = JSON.parse(fs.readFileSync("data/history/" + f)); Object.assign(boxes, m.teamLines); Object.assign(splits, m.splits); }
// Same reading of the betting line as test-props.mjs.
const lineInfo = g => { const o = g.odds, m = String(o?.details || "").match(/^(\S+) ([+-]?\d+(?:\.\d+)?)$/); return o?.ou > 0 && m && Math.abs(m[2]) < 60 ? { total: o.ou, homeBy: m[1] === g.home.abbr ? -m[2] : +m[2] } : o?.ou > 0 && /^(EVEN|PK)/i.test(o.details || "") ? { total: o.ou, homeBy: 0 } : {}; };
const games = Object.values(schedule.nflWeeks).flat().filter(g => g.statusName === "STATUS_FINAL" && boxes[g.id]).sort((a, b) => a.startUtc.localeCompare(b.startUtc));
const ix = new M.Index("nfl"), out = [];
for (const g of games) {
  const info = lineInfo(g);
  for (const [t, o, home] of [[g.away, g.home, false], [g.home, g.away, true]]) for (const key of ix.players.keys()) {
    const [name, team] = key.split("|");
    if (team !== t.abbr) continue;
    for (const stat of M.STATS.nfl) {
      const p = ix.project({ name, team, opp: o.abbr, home, at: Date.parse(g.startUtc), stat, implied: info.total ? (info.total + (home ? 1 : -1) * info.homeBy) / 2 : null });
      if (p) out.push(JSON.stringify({ espn: String(g.id), team, name, stat, mean: p.mean, shape: M.shapeOf("nfl", stat, p.mean) }));
    }
  }
  ix.add(g, boxes[g.id], splits[g.id], info);
}
process.stdout.write(out.join("\n") + "\n");
