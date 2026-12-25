// Walk-forward test of props-model.js: every projection uses only earlier games.
// Usage: node test-props.mjs [--fit]
import fs from "node:fs";
import "./props-model.js";
const M = globalThis.PropModel, fit = process.argv.includes("--fit");
const read = f => { const t = fs.readFileSync(f, "utf8"); return JSON.parse(t.slice(t.indexOf("push(") + 5, t.lastIndexOf(")"))); };
const schedule = read("data/schedule.js"), core = read("data/core.js"), boxes = {}, splits = {};
for (const f of fs.readdirSync("data/history")) { const m = JSON.parse(fs.readFileSync("data/history/" + f)); Object.assign(boxes, m.teamLines); Object.assign(splits, m.splits); }
const archive = {};
if (fs.existsSync("data/lines")) for (const f of fs.readdirSync("data/lines")) Object.assign(archive, JSON.parse(fs.readFileSync("data/lines/" + f)));
const positions = {};
for (const r of Object.values(core.nbaRosters)) for (const p of r) positions[p.name] = p.pos;
for (const g of Object.values(core.nbaLineups || {})) for (const r of Object.values(g)) for (const [n, p] of r) positions[n] ??= p;
const lineInfo = g => { const o = g.odds, m = String(o?.details || "").match(/^(\S+) ([+-]?\d+(?:\.\d+)?)$/); return o?.ou > 0 && m && Math.abs(m[2]) < 60 ? { total: o.ou, homeBy: m[1] === g.home.abbr ? -m[2] : +m[2] } : o?.ou > 0 && /^(EVEN|PK)/i.test(o.details || "") ? { total: o.ou, homeBy: 0 } : {}; };
const report = { updated: new Date().toISOString().slice(0, 10), leagues: {} };
for (const lg of ["nba", "nfl"]) {
  const games = Object.values(schedule[lg === "nba" ? "nbaDays" : "nflWeeks"]).flat().filter(g => g.statusName === "STATUS_FINAL" && boxes[g.id]).sort((a, b) => a.startUtc.localeCompare(b.startUtc));
  const ix = new M.Index(lg, positions), rows = [];
  for (const g of games) {
    const info = lineInfo(g);
    for (const [t, o, home] of [[g.away, g.home, false], [g.home, g.away, true]]) {
      const box = boxes[g.id][t.abbr]; if (!box) continue;
      const out = [...ix.regulars(t.abbr).keys()].filter(n => !(box[n]?.MIN > 0));
      for (const [name, line] of Object.entries(box)) {
        if (lg === "nba" && !(line.MIN > 0)) continue;
        for (const stat of M.STATS[lg]) {
          if (/^(PASS|CMP|ATT)/.test(stat) && !(line.ATT >= 5)) continue;
          const p = ix.project({ name, team: t.abbr, opp: o.abbr, home, at: Date.parse(g.startUtc), stat, out: lg === "nba" ? out : [], implied: info.total ? (info.total + (home ? 1 : -1) * info.homeBy) / 2 : null });
          if (!p) continue;
          const log = ix.log(name, t.abbr).map(e => M.value(e.line, stat)), sorted = [...log].sort((a, b) => a - b), at = Math.floor(sorted[sorted.length >> 1]) + .5, l10 = log.slice(-10);
          rows.push({ d: g.startUtc, stat, m: p.mean, base: p.base, v: M.value(line, stat), book: archive[g.id]?.[name]?.[stat], line: at, hit: l10.filter(v => v > at).length / l10.length, l5: l10.slice(-5).reduce((a, v) => a + v, 0) / Math.min(5, l10.length) });
        }
      }
    }
    ix.add(g, boxes[g.id], splits[g.id], info);
  }
  const cut = rows[Math.floor(rows.length * .6)].d, buckets = Array.from({ length: 10 }, () => [0, 0, 0]), ladder = Array.from({ length: 10 }, () => [0, 0, 0]);
  const L = report.leagues[lg] = { from: cut.slice(0, 10), games: games.filter(g => g.startUtc >= cut).length, stats: {} };
  for (const stat of M.STATS[lg]) {
    const train = rows.filter(r => r.stat === stat && r.d < cut), test = rows.filter(r => r.stat === stat && r.d >= cut);
    if (fit) {
      const lg2 = x => { let s = 0; while (x < 7) { s -= Math.log(x); x++; } return s + (x - .5) * Math.log(x) - x + .5 * Math.log(2 * Math.PI) + 1 / (12 * x) - 1 / (360 * x ** 3); };
      let best = [1e9];
      for (const b of [0, .5, 1, 1.25]) for (const a of [.03, .05, .08, .12, .18, .25, .35, .5, .7, 1, 1.4, 2, 3, 4, 6, 8, 12, 18, 27, 40]) {
        let s = 0;
        for (const x of train) { const v = Math.max(0, x.v), r = a * x.m ** b; s -= lg2(v + r) - lg2(r) - lg2(v + 1) + r * Math.log(r / (r + x.m)) + v * Math.log(x.m / (r + x.m)); }
        if (Number.isFinite(s) && s < best[0]) best = [s, [a, b]];
      }
      M.SHAPE[lg][stat] = best[1];
    }
    let brier = 0, hits = 0, flat = 0, mae = 0, maeBase = 0, mae5 = 0;
    for (const r of test) { const p = M.over(lg, stat, r.m, r.line), y = r.v > r.line; brier += (p - y) ** 2; hits += (r.hit - y) ** 2; flat += (.5 - y) ** 2; mae += Math.abs(r.m - r.v); maeBase += Math.abs(r.base - r.v); mae5 += Math.abs(r.l5 - r.v); const b = buckets[Math.min(9, Math.floor(p * 10))]; b[0]++; b[1] += p; b[2] += y; }
    for (const r of test) for (const k of [.6, .8, 1.2, 1.4, 1.7]) { const at = Math.max(1, Math.round(r.m * k)), p = M.atLeast(lg, stat, r.m, at), b = ladder[Math.min(9, Math.floor(p * 10))]; b[0]++; b[1] += p; b[2] += r.v >= at; }
    const n = test.length, f = x => +(x / n).toFixed(3);
    L.stats[stat] = { n, miss: f(mae), missAverage: f(maeBase), missLast5: f(mae5), brier: f(brier), brierLast10: f(hits), brierCoin: f(flat) };
  }
  const gaps = [["Under 3 points", 0, .03], ["3 to 7", .03, .07], ["7 to 12", .07, .12], ["12 or more", .12, 9]], byGap = gaps.map(([n]) => [n, 0, 0]);
  for (const r of rows) {
    if (r.d < cut || !r.book || r.v === r.book[0]) continue;
    const p = M.over(lg, r.stat, r.m, r.book[0]), gap = p - (M.fair(r.book[1], r.book[2]) ?? .5), b = byGap[gaps.findIndex(([, a, z]) => Math.abs(gap) >= a && Math.abs(gap) < z)];
    if (b) { b[1]++; b[2] += gap > 0 === r.v > r.book[0]; }
  }
  L.book = { n: byGap.reduce((a, b) => a + b[1], 0), won: byGap.reduce((a, b) => a + b[2], 0), byGap };
  L.ladder = ladder.filter(b => b[0] >= 25).map(b => [b[0], +(b[1] / b[0]).toFixed(3), +(b[2] / b[0]).toFixed(3)]);
  L.calibration = buckets.filter(b => b[0] >= 25).map(b => [b[0], +(b[1] / b[0]).toFixed(3), +(b[2] / b[0]).toFixed(3)]);
  console.log(lg, L.from, L.games); console.table(L.stats); console.log("lines", JSON.stringify(L.calibration)); console.log("ladder", JSON.stringify(L.ladder));
}
if (fit) console.log("SHAPE", JSON.stringify(M.SHAPE)); else fs.writeFileSync("data/model-report.json", JSON.stringify(report));
