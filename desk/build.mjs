// Builds desk/data.json for the Bet desk from published files only:
// simulator game files on main (data/sim, data/sim-nba) and the multi-book price files on the `prices` branch.
// Run from the repo root after fetching the prices branch: node desk/build.mjs. tools-data.yml does this. No requests to any odds service.
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const REPO = fileURLToPath(new URL("..", import.meta.url)).replace(/\/$/, ""), OUT = new URL("./data.json", import.meta.url), SIMS = +(process.env.SIMS || 6000);
const need = createRequire(import.meta.url);
const Nfl = need(REPO + "/sim-engine.js"), Nba = need(REPO + "/nba-engine.js"), Sim = need(REPO + "/sim-page.js");
globalThis.NbaEngine = Nba;
const Core = need(REPO + "/script-core.js");
const load = f => JSON.parse(readFileSync(REPO + "/data/" + f, "utf8"));
const prices = (lg, espn) => { try { return JSON.parse(execFileSync("git", ["-C", REPO, "show", `origin/prices:${lg}/${espn}.json`], { encoding: "utf8", maxBuffer: 1 << 26, stdio: ["ignore", "pipe", "ignore"] })); } catch { return null; } };
const now = new Date().toISOString();
const KEEP = { nfl: ["PASSY", "PASSTD", "ATT", "CMP", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "TD", "FGM", "KPTS"], nba: ["PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK"] };
const YES = { nfl: { FIRST_TD: p => p.first_td }, nba: { FIRST_BASKET: p => p.first_basket?.p, DOUBLE_DOUBLE: p => p.double_double?.p } };
const trim = d => { let n = d.n.slice(), from = d.from; while (n.length > 1 && !n[n.length - 1]) n.pop(); return { from, n }; };
const b64 = a => Buffer.from(a.buffer, a.byteOffset, a.byteLength).toString("base64");

async function corr(lg, dir, f, keys) {
  if (!f.setup) return null;
  let game;
  try { game = lg === "nba" ? Nba.prepare(f.setup) : Nfl.prepare(load(dir + f.setup.engine), f.setup); } catch (e) { console.error("  no engine:", e.message); return null; }
  const s = await Core.run(Core.start(lg, f, game, keys, SIMS), SIMS, undefined, Sim.boxOf);
  const all = ["margin", "total", ...keys.filter(k => s.vals.has(k))], K = all.length, m = s.m;
  // Normal scores of each key's place among the games that count for it; 0 where the player sat.
  const inv = p => { // Acklam's inverse normal
    const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239], b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572], c = [-.007784894002430293, -.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783], d = [.007784695709041462, .3224671290700398, 2.445134137142996, 3.754408661907416];
    if (p < .02425) { const q = Math.sqrt(-2 * Math.log(p)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    if (p > 1 - .02425) return -inv(1 - p);
    const q = p - .5, r = q * q; return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  };
  const z = all.map(k => { const { place } = Core.places(s, k), v = new Float32Array(m), on = new Uint8Array(m); for (let i = 0; i < m; i++) if (place[i] >= 0) { v[i] = inv(place[i]); on[i] = 1; } return { v, on }; });
  const out = new Int8Array(K * (K - 1) / 2); let t = 0;
  for (let i = 0; i < K; i++) for (let j = i + 1; j < K; j++) {
    const A = z[i], B = z[j]; let n = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0;
    for (let g = 0; g < m; g++) if (A.on[g] && B.on[g]) { const x = A.v[g], y = B.v[g]; n++; sa += x; sb += y; saa += x * x; sbb += y * y; sab += x * y; }
    const va = saa - sa * sa / n, vb = sbb - sb * sb / n, r = n > 200 && va > 0 && vb > 0 ? (sab - sa * sb / n) / Math.sqrt(va * vb) : 0;
    out[t++] = Math.max(-99, Math.min(99, Math.round(r * 100)));
  }
  return { keys: all, m: b64(out), sims: m, state: s };
}

const games = [], books = {}, checks = [], broken = [];
for (const [lg, dir] of [["nba", "sim-nba/"], ["nfl", "sim/"]]) {
  for (const g of load(dir + "index.json").games) {
    if (g.sample || g.kickoff <= now || !existsSync(REPO + "/data/" + dir + g.file)) continue;
    const f = load(dir + g.file), px = prices(lg, g.espn);
    if (px) Object.assign(books, px.books);
    const players = [], keys = [];
    for (const p of f.players) {
      const st = {}, yes = {}, ppx = px?.players?.[p.id] || {};
      for (const k of KEEP[lg]) if (p.stats?.[k]?.n && (ppx[k] || (p.p_play ?? 1) >= .5 && p.stats[k].mean >= (k === "TD" ? .05 : .8))) { st[k] = trim(p.stats[k]); keys.push(p.id + "|" + k); }
      for (const [k, fn] of Object.entries(YES[lg])) { const v = fn(p); if (v != null && v > 0) yes[k] = +v.toFixed(4); }
      if (!Object.keys(st).length) continue;
      const mk = {}; for (const [k, rows] of Object.entries(ppx)) if (st[k] || yes[k] != null) mk[k] = rows;
      players.push({ id: p.id, name: p.name, side: p.team, pos: p.pos, pp: p.p_play ?? 1, st, yes, px: mk });
    }
    process.stderr.write(`${g.game} players ${players.length} keys ${keys.length} prices ${px ? px.at : "none"}\n`);
    const c = await corr(lg, dir, f, keys);
    if (c) checks.push({ lg, f, c }); else if (f.setup) broken.push(`${g.game}: no engine`);
    const slips = px?.slips || {};
    games.push({ id: g.game, lg, espn: g.espn, kick: g.kickoff, simAt: g.as_of, pxAt: px?.at || null, home: g.home, away: g.away, win: { home: f.win.home, away: f.win.away },
      margin: trim(f.margin), total: trim(f.total), px: px?.game || {}, links: px?.links || {}, slips, players, ck: c?.keys || [], cm: c?.m || "", csims: c?.sims || 0 });
  }
}
games.sort((a, b) => a.kick < b.kick ? -1 : 1);
// A half-empty copy must not replace a good one: the job turns red instead, and the last one stays on the branch.
if (games.length && !games.some(g => g.pxAt)) broken.push("no game has prices");
if (broken.length) { console.error("not written:", broken.join("; ")); process.exit(1); }
writeFileSync(OUT, JSON.stringify({ made: now, books, games }));
console.log("games", games.length, "bytes", readFileSync(OUT).length);
globalThis.__checks = checks;
export { checks, Core };
