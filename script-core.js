// The numbers behind the Game script page (script-page.js). It plays one upcoming game many times in the visitor's browser with
// sim-engine.js or nba-engine.js and keeps every player's box score from every game, so the page can ask "in the games where this
// happened, what else happened?". Nothing is saved or sent anywhere.
//
// Two rules keep its answers in step with the rest of the site:
// 1. How often one thing happens alone comes from the published game file (which is corrected toward the book's line), never from
//    these games. These games only decide WHICH of them count as "over": for a chance of 43%, the 43% of games with his highest
//    numbers. Ties are broken by a fixed coin so the share is exact.
// 2. A player's line only counts games he plays in, as the published file does.
// The past-game check of the links is in sim/tests/SCRIPT.md, and the unit test is sim/tests/script-core.mjs.
var ScriptCore = (() => {
  const NFL = ["ATT", "CMP", "PASSY", "PASSTD", "INT", "RUSH", "RUSHY", "LONGRUSH", "RUSHTD", "TD", "TGT", "REC", "RECY", "LONGREC", "RECTD", "FGM"];
  const NBA_SUMS = { PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"] }, NBA = ["PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", ...Object.keys(NBA_SUMS)];
  const MOST = 16000, hoops = () => typeof NbaEngine !== "undefined" ? NbaEngine : require("./nba-engine.js");
  const plain = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z ]/g, "").trim();
  // A fixed coin per game and key, the same on every visit.
  const hashOf = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };
  const coin = (i, salt) => { let h = Math.imul(i + 1 ^ salt, 2654435761) >>> 0; h ^= h >>> 15; h = Math.imul(h, 2246822519) >>> 0; h ^= h >>> 13; return h / 4294967296; };

  // `game` is what the engine's prepare() gave, `file` the published game file. `want` lists "player id|STAT" keys to keep.
  function start(league, file, game, want, most = MOST) {
    const sideOf = { home: 0, away: 1 }, at = new Map(game.names.map(([n, side], i) => [side + "|" + plain(n), i])), players = new Map();
    for (const p of file.players) { const i = at.get(p.team + "|" + plain(p.name)); if (i != null) players.set(p.id, { at: i, side: sideOf[p.team], played: new Uint8Array(most) }); }
    const known = new Set(league === "nba" ? NBA : NFL), vals = new Map();
    for (const key of want) { const [id, stat] = key.split("|"); if (players.has(id) && known.has(stat)) vals.set(key, new Int16Array(most)); }
    // Where each side's players sit in the engine's own lists.
    const slots = [0, 1].map(s => game.names.map(([, side], i) => side === (s ? "away" : "home") ? i : -1).filter(i => i >= 0));
    return { league, game, most, m: 0, margin: new Int16Array(most), total: new Int16Array(most), players, vals, slots, sorted: new Map(), seed: (file.meta?.seed ?? 1) >>> 0 };
  }
  // Plays games until `to` are done, a slice at a time so the page stays live. `step(done)` is called between slices; return false to stop.
  async function run(s, to, step = () => true, boxOf = null) {
    to = Math.min(to, s.most);
    const nba = s.league === "nba", width = nba ? hoops().BOX.length : 0, B = nba ? Object.fromEntries(hoops().BOX.map((k, i) => [k, i])) : null;
    const keys = [...s.vals].map(([key, arr]) => { const [id, stat] = key.split("|"); return { p: s.players.get(id), stat, arr, sum: NBA_SUMS[stat] }; });
    while (s.m < to) {
      for (const until = Date.now() + 40; s.m < to && Date.now() < until;) {
        const i = s.m, seed = (s.seed + Math.imul(i + 1, 40503)) >>> 0;
        if (nba) {
          const r = s.game.box(seed), b = r.box;
          s.margin[i] = r.score[0] - r.score[1]; s.total[i] = r.score[0] + r.score[1];
          for (const p of s.players.values()) p.played[i] = b[p.at * width + B.SEC] > 0 ? 1 : 0;
          for (const k of keys) k.arr[i] = k.sum ? k.sum.reduce((a, x) => a + b[k.p.at * width + B[x]], 0) : b[k.p.at * width + B[k.stat]];
        } else {
          const r = s.game.play(seed), box = boxOf(r.plays);
          s.margin[i] = r.score[0] - r.score[1]; s.total[i] = r.score[0] + r.score[1];
          // `played` has one list per side, in the order of that side's players. The kicker comes after them and always plays.
          for (const p of s.players.values()) { const j = s.slots[p.side].indexOf(p.at), on = r.played[p.side][j]; p.played[i] = on === undefined || on ? 1 : 0; }
          for (const k of keys) k.arr[i] = box.get(k.p.at)?.[k.stat] || 0;
        }
        s.m++;
      }
      s.sorted.clear();
      if (step(s.m) === false) break;
      await new Promise(r => setTimeout(r));
    }
    return s;
  }

  // The place of every game among the games that count for `key`, from 0 (lowest) up to 1, or -1 where the player sat.
  // key: "margin", "total" or "player id|STAT".
  function places(s, key) {
    const had = s.sorted.get(key); if (had) return had;
    const game = key === "margin" || key === "total", arr = game ? s[key] : s.vals.get(key), on = game ? null : s.players.get(key.split("|")[0]).played, salt = hashOf(key);
    const idx = []; for (let i = 0; i < s.m; i++) if (!on || on[i]) idx.push(i);
    const tie = new Float64Array(s.m); for (const i of idx) tie[i] = arr[i] + coin(i, salt) * .999;
    idx.sort((a, b) => tie[a] - tie[b]);
    const place = new Float32Array(s.m).fill(-1); idx.forEach((i, r) => { place[i] = (r + .5) / idx.length; });
    const out = { place, count: idx.length };
    s.sorted.set(key, out);
    return out;
  }
  // One thing that can happen, as a list with 1 where it did, 0 where it didn't and 2 where it can't be judged (the player sat).
  // {key, lo, hi}: the game's place for `key` is from lo up to hi. {plays: id, on}: the player plays (on) or sits.
  function mask(s, leg) {
    const out = new Uint8Array(s.m);
    if (leg.plays != null) { const on = s.players.get(leg.plays).played; for (let i = 0; i < s.m; i++) out[i] = !!on[i] === !!leg.on ? 1 : 0; return out; }
    const { place } = places(s, leg.key);
    for (let i = 0; i < s.m; i++) { const f = place[i]; out[i] = f < 0 ? 2 : f >= leg.lo && f < leg.hi ? 1 : 0; }
    return out;
  }
  // All legs together: the games that can be judged, and those where every leg happened.
  function together(s, legs) {
    const all = new Uint8Array(s.m).fill(1), masks = legs.map(l => mask(s, l));
    let judged = 0, hits = 0;
    for (let i = 0; i < s.m; i++) { let v = 1; for (const k of masks) { if (k[i] === 2) { v = 2; break; } if (!k[i]) v = 0; } all[i] = v; if (v !== 2) { judged++; if (v) hits++; } }
    return { mask: all, judged, hits, p: judged ? hits / judged : null };
  }
  // How often `leg` happens in the games where `cond` (a list from together) is 1, and in all games it can be judged in.
  function given(s, cond, leg) {
    const k = mask(s, leg); let n = 0, hit = 0, all = 0, base = 0;
    for (let i = 0; i < s.m; i++) { if (k[i] === 2) continue; all++; base += k[i]; if (cond[i] === 1) { n++; hit += k[i]; } }
    const p = n ? hit / n : null;
    return { n, p, base: all ? base / all : null, se: n ? Math.sqrt(Math.max(p * (1 - p), .25 / n) / n) : null };
  }
  // The value at each place of a published distribution {from, n}, for averages in the site's own numbers.
  function ladder(dist) {
    const all = dist.n.reduce((a, b) => a + b, 0), cum = []; let t = 0; for (const v of dist.n) cum.push((t += v) / all);
    return f => { let a = 0, b = cum.length - 1; while (a < b) { const mid = a + b >> 1; if (cum[mid] >= f) b = mid; else a = mid + 1; } return dist.from + a; };
  }
  // The average of `key` in the games where `cond` is 1, read off the published distribution.
  function average(s, cond, key, dist) {
    const { place } = places(s, key), at = ladder(dist); let n = 0, sum = 0;
    for (let i = 0; i < s.m; i++) if (cond[i] === 1 && place[i] >= 0) { n++; sum += at(place[i]); }
    return n ? sum / n : null;
  }
  // The share of a published distribution below v, and at v.
  function shares(dist, v) { let all = 0, below = 0, at = 0; dist.n.forEach((n, i) => { const x = dist.from + i; all += n; if (x < v) below += n; else if (x === v) at += n; }); return { below: below / all, at: at / all }; }
  return { NFL, NBA, MOST, start, run, places, mask, together, given, ladder, average, shares, plain };
})();
if (typeof module !== "undefined") module.exports = ScriptCore;
