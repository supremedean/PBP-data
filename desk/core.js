// Shared sums for the betting tools preview. No page code here, so it also runs in node for checks.
// Data comes from data.json (see tools/build.mjs): simulator game files and the multi-book price files, nothing else.
var BD = (() => {
  // Market names the way DraftKings writes them (the site's own list, odds.js).
  const NAMES = { PASSY: "Pass Yards", CMP: "Completions", ATT: "Pass Attempts", PASSTD: "Pass TDs", INT: "Interceptions", RUSHY: "Rush Yards", RUSH: "Rush Attempts", LONGRUSH: "Longest Rush", RECY: "Receiving Yards", REC: "Receptions", LONGREC: "Longest Reception", TD: "Anytime TD", FGM: "FG Made", KPTS: "Kicking Points", FIRST_TD: "First TD",
    PTS: "Points", REB: "Rebounds", AST: "Assists", "3PM": "Threes", PRA: "Pts + Reb + Ast", "P+R": "Pts + Reb", "P+A": "Pts + Ast", "R+A": "Reb + Ast", STL: "Steals", BLK: "Blocks", FIRST_BASKET: "First Basket", DOUBLE_DOUBLE: "Double-Double",
    SPREAD: "Spread", TOTAL: "Total", ML: "Moneyline" };
  const SHORT = { ...NAMES, PASSY: "Pass Yds", ATT: "Pass Att", RUSHY: "Rush Yds", RUSH: "Rush Att", RECY: "Rec Yds", LONGRUSH: "Long Rush", LONGREC: "Long Rec", PRA: "PRA" };
  const ORDER = ["SPREAD", "TOTAL", "ML", "PASSY", "PASSTD", "ATT", "CMP", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "TD", "FIRST_TD", "FGM", "KPTS", "PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK", "DOUBLE_DOUBLE", "FIRST_BASKET"];
  const YES_ONLY = new Set(["FIRST_TD", "FIRST_BASKET", "DOUBLE_DOUBLE"]);

  // ---- prices -------------------------------------------------------------------------------------------------------------
  const isPrice = a => Number.isFinite(a) && (a >= 100 || a <= -100);
  const dec = a => a > 0 ? 1 + a / 100 : 1 + 100 / -a;                     // decimal odds: what $1 returns, stake included
  const implied = a => 1 / dec(a);                                        // the chance a price needs to break even
  // American odds for decimal odds d, rounded to the nearest whole price. No commas, a real minus sign is not used so it can be typed back.
  const toAmerican = d => { if (!(d > 1)) return null; const a = d >= 2 ? Math.round((d - 1) * 100) : -Math.round(100 / (d - 1)); return a === -100 ? 100 : a; };
  const fairPrice = p => p > 0 && p < 1 ? toAmerican(1 / p) : null;       // the price with no cut at chance p
  const show = a => a == null || !Number.isFinite(a) ? "–" : a > 0 ? "+" + a : String(a);
  const pct = (p, d = 1) => p == null || !Number.isFinite(p) ? "–" : (p * 100).toFixed(d) + "%";
  // Reads "+150", "-110", "150", "2.5" (decimal) or "3/2". Gives American odds or null.
  function readPrice(text) {
    const t = String(text ?? "").trim().replace(/[−–]/g, "-").replace(/,/g, "");
    if (!t) return null;
    if (/^\d+\s*\/\s*\d+$/.test(t)) { const [n, d] = t.split("/").map(Number); return d > 0 && n > 0 ? toAmerican(1 + n / d) : null; }
    if (/^\d+\.\d+$/.test(t)) { const d = +t; return d > 1 && d < 1000 ? toAmerican(d) : null; }
    if (!/^[+-]?\d+$/.test(t)) return null;
    const a = +t; return isPrice(a) ? a : null;
  }
  // The book's chances with its cut taken out, for two prices on the two sides of one line. Multiplicative, as feeds/contract.py fair().
  function noVig(a, b) { if (!isPrice(a) || !isPrice(b)) return null; const x = implied(a), y = implied(b); return { p: x / (x + y), q: y / (x + y), hold: 1 - 1 / (x + y), over: x + y - 1 }; }
  // What $1 wins on average at price a when the chance to win is p and to push is push.
  const ev = (p, a, push = 0) => p * (dec(a) - 1) - (1 - p - push);
  // Kelly: the share of bankroll that grows it fastest, if p were exactly right. Zero when the bet loses money.
  const kelly = (p, a, push = 0) => { const b = dec(a) - 1, lose = 1 - p - push; return Math.max(0, (p * b - lose) / (b * (1 - push || 1))); };

  // ---- distributions ------------------------------------------------------------------------------------------------------
  const sums = new WeakMap();
  function cum(d) { let c = sums.get(d); if (!c) { c = new Float64Array(d.n.length + 1); for (let i = 0; i < d.n.length; i++) c[i + 1] = c[i] + d.n[i]; sums.set(d, c); } return c; }
  const count = d => cum(d)[d.n.length];
  // Chance of more than, exactly and fewer than `line` in the simulator's games.
  function split(d, line) {
    const c = cum(d), all = c[d.n.length], k = Math.floor(line) - d.from, whole = Number.isInteger(line);
    const le = c[Math.max(0, Math.min(d.n.length, k + 1))], lt = whole ? c[Math.max(0, Math.min(d.n.length, k))] : le;
    return { over: (all - le) / all, push: (le - lt) / all, under: lt / all };
  }
  const mean = d => { let s = 0; d.n.forEach((n, i) => s += n * (d.from + i)); return s / count(d); };
  // The value below which a share f of games fall, read between whole numbers so it moves smoothly.
  function quantile(d, f) { const c = cum(d), all = c[d.n.length], t = f * all; let i = 0; while (i < d.n.length - 1 && c[i + 1] < t) i++; const inBin = d.n[i] ? (t - c[i]) / d.n[i] : .5; return d.from + i - .5 + Math.max(0, Math.min(1, inBin)); }
  // Smooth chance of going over x (x any real number): whole numbers are spread evenly half a unit either side.
  function above(d, x) { const c = cum(d), all = c[d.n.length], u = x + .5 - d.from, i = Math.floor(u); if (i < 0) return 1; if (i >= d.n.length) return 0; return (all - c[i] - d.n[i] * (u - i)) / all; }
  // The same games, stretched (or for a margin or total, slid) so that the chance of going over `line` becomes `p`.
  // It answers: "if the market is right about the main line, what does our shape say about every other line?"
  function reshape(d, line, p, slide = false) {
    if (!(p > 0 && p < 1)) return null;
    const at = quantile(d, 1 - p);                                         // the value our games go over p of the time
    if (slide) { const by = line - at; return { by, slide: true, split: L => cut(x => above(d, x - by), L) }; }
    if (!(at > 0) || !(line > 0)) return null;
    const by = line / at; return { by, slide: false, split: L => cut(x => above(d, x / by), L) };
  }
  // The chance of going over each rung L of a count, given a smooth "chance above x" curve.
  const cut = (S, L) => Number.isInteger(L) ? { over: S(L + .5), push: Math.max(0, S(L - .5) - S(L + .5)), under: 1 - S(L - .5) } : { over: S(L), push: 0, under: 1 - S(L) };

  // ---- markets ------------------------------------------------------------------------------------------------------------
  let DATA = null; const byId = new Map(), marketsOf = new Map();
  function use(data) { DATA = data; byId.clear(); marketsOf.clear(); for (const g of data.games) byId.set(g.id, g); return data; }
  const game = id => byId.get(id);
  const title = g => `${g.away.abbr} at ${g.home.abbr}`;
  // Every market of a game as one kind of thing. sides[0] is over, yes or the home team.
  // key is the name the correlation table knows it by, or null when it is treated as unrelated to everything else.
  function markets(g) {
    let out = marketsOf.get(g.id); if (out) return out; out = [];
    const known = new Set(g.ck);
    const add = m => { m.gid = g.id; m.id = g.id + "~" + (m.pid ? m.pid + "~" : "") + m.code; m.name = NAMES[m.code] || m.code; m.short = SHORT[m.code] || m.code; m.rows = (m.rows || []).filter(r => isPrice(r[2]) || isPrice(r[3])); out.push(m); };
    add({ code: "SPREAD", kind: "game", who: title(g), sides: [g.home.abbr, g.away.abbr], dist: g.margin, key: "margin", rows: g.px.SPREAD, slide: true });
    add({ code: "TOTAL", kind: "game", who: title(g), sides: ["Over", "Under"], dist: g.total, key: "total", rows: g.px.TOTAL, slide: true });
    add({ code: "ML", kind: "game", who: title(g), sides: [g.home.abbr, g.away.abbr], dist: g.margin, key: "margin", rows: g.px.ML, noLine: true });
    for (const p of g.players) {
      const team = g[p.side].abbr, base = { kind: "player", pid: p.id, who: p.name, team, pos: p.pos, pp: p.pp };
      for (const code of ORDER) {
        if (p.st[code]) add({ ...base, code, sides: code === "TD" ? ["Yes", "No"] : ["Over", "Under"], dist: p.st[code], key: known.has(p.id + "|" + code) ? p.id + "|" + code : null, rows: p.px[code] });
        else if (p.yes[code] != null && p.px[code]) add({ ...base, code, sides: ["Yes", "No"], yes: p.yes[code], key: null, rows: p.px[code], noLine: true });
      }
    }
    marketsOf.set(g.id, out); return out;
  }
  const market = id => { const g = game(id.split("~")[0]); return g ? markets(g).find(m => m.id === id) || null : null; };
  const allMarkets = () => DATA.games.flatMap(markets);
  // The simulator's chance that side 0 or 1 wins, pushes or loses at `line` (the home team's line for a spread).
  function model(m, line, side = 0) {
    let s;
    if (m.yes != null) s = { over: m.yes, push: 0, under: 1 - m.yes };
    else if (m.code === "ML") s = split(m.dist, 0);
    else if (m.code === "SPREAD") s = split(m.dist, -line);               // home covers when the margin beats what it gives
    else s = split(m.dist, line);
    return side ? { win: s.under, push: s.push, lose: s.over } : { win: s.over, push: s.push, lose: s.under };
  }
  // Both views of one bet: the simulator's chance and the market's, each as the chance to win among games that don't push.
  // The market's is the books' own at a line they hang; at any other line it is our shape moved to agree with the market at the main line.
  function quote(m, line, side = 0) {
    const mo = model(m, line, side), q = { model: mo.win + mo.lose > 0 ? mo.win / (mo.win + mo.lose) : null, push: mo.push, market: null, how: "", books: 0 };
    const f = fair(m.rows, m.noLine ? null : line);
    if (f) { q.market = side ? 1 - f.p : f.p; q.how = "books"; q.books = f.n; return q; }
    if (!m.dist || m.noLine) return q;
    const main = mainLine(m.rows), fm = main == null ? null : fair(m.rows, main); if (!fm) return q;
    const flip = m.code === "SPREAD" ? -1 : 1, rs = reshape(m.dist, flip * main, fm.p, !!m.slide); if (!rs) return q;
    const s = rs.split(flip * line), w = side ? s.under : s.over, l = side ? s.over : s.under;
    if (w + l > 0) { q.market = w / (w + l); q.how = "shape"; q.books = fm.n; q.main = main; }
    return q;
  }
  const lineText = (m, line, side) => m.noLine ? m.sides[side] : m.code === "SPREAD" ? `${m.sides[side]} ${fmtLine(side ? -line : line, true)}` : m.code === "TD" ? (side ? "No TD" : "Anytime TD") : `${m.sides[side]} ${fmtLine(line)}`;
  const fmtLine = (v, sign = false) => v == null ? "" : (sign && v > 0 ? "+" : "") + (Number.isInteger(v) ? v : v.toFixed(1));
  const same = (a, b) => a == null && b == null || a === b;
  // The line most books hang (ties go to the one nearer the middle of the lines).
  function mainLine(rows) {
    if (!rows?.length) return null; if (rows[0][1] == null) return null;
    const n = new Map(); for (const r of rows) n.set(r[1], (n.get(r[1]) || 0) + 1);
    const mid = [...rows.map(r => r[1])].sort((a, b) => a - b)[rows.length >> 1];
    return [...n].sort((a, b) => b[1] - a[1] || Math.abs(a[0] - mid) - Math.abs(b[0] - mid))[0][0];
  }
  const lines = rows => [...new Set((rows || []).map(r => r[1]))].sort((a, b) => a - b);
  // The market's own chance at one line: the middle of the books that price both sides there, cut removed. Null without a two-sided price.
  function fair(rows, line) {
    const ps = []; for (const r of rows || []) if (same(r[1], line)) { const f = noVig(r[2], r[3]); if (f) ps.push(f.p); }
    if (!ps.length) return null; ps.sort((a, b) => a - b);
    const p = ps.length % 2 ? ps[ps.length >> 1] : (ps[ps.length / 2 - 1] + ps[ps.length / 2]) / 2;
    return { p, n: ps.length, lo: ps[0], hi: ps[ps.length - 1] };
  }
  // The best price on one side at one line, and who has it.
  function best(rows, line, side, only = null) {
    let top = null; for (const r of rows || []) { const a = r[2 + side]; if (same(r[1], line) && isPrice(a) && (!only || only.has(r[0])) && (!top || dec(a) > dec(top.price))) top = { book: r[0], price: a }; }
    return top;
  }
  const priceAt = (rows, book, line, side) => { const r = (rows || []).find(r => r[0] === book && same(r[1], line)); return r && isPrice(r[2 + side]) ? r[2 + side] : null; };
  const bookName = k => DATA.books[k] ? DATA.books[k].replace(" (Ontario)", "") : k;

  // ---- legs that move together --------------------------------------------------------------------------------------------
  const tables = new Map();
  function table(g) {
    let t = tables.get(g.id); if (t) return t;
    const at = new Map(g.ck.map((k, i) => [k, i])), K = g.ck.length;
    let raw = null;
    if (g.cm) { const bin = typeof atob === "function" ? atob(g.cm) : Buffer.from(g.cm, "base64").toString("binary"); raw = new Int8Array(bin.length); for (let i = 0; i < bin.length; i++) raw[i] = bin.charCodeAt(i) << 24 >> 24; }
    const r = (a, b) => { const i = at.get(a), j = at.get(b); if (i == null || j == null || !raw) return 0; if (i === j) return 1; const lo = Math.min(i, j), hi = Math.max(i, j); return raw[lo * K - lo * (lo + 1) / 2 + hi - lo - 1] / 100; };
    t = { r, has: k => at.has(k) }; tables.set(g.id, t); return t;
  }
  // How two markets of one game move together in the simulator's games, from -1 to 1 (0 when it isn't known).
  const link = (a, b) => a.gid === b.gid && a.key && b.key ? table(game(a.gid)).r(a.key, b.key) : 0;
  const invNorm = p => { // Acklam
    const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239], b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572], c = [-.007784894002430293, -.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783], d = [.007784695709041462, .3224671290700398, 2.445134137142996, 3.754408661907416];
    if (p <= 0) return -8; if (p >= 1) return 8;
    if (p < .02425) { const q = Math.sqrt(-2 * Math.log(p)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    if (p > 1 - .02425) return -invNorm(1 - p);
    const q = p - .5, r = q * q; return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  };
  const rng = seed => () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  // The chance that every leg wins. A leg is {m: market, side, p: its own chance to win}.
  // Legs of different games multiply. Legs of one game are drawn together: each leg wins when its hidden score lands in the top p
  // (bottom p for an under or the away side), and the hidden scores move together as the simulator's games did.
  // The legs' own chances are whatever the caller passes (the simulator's, or the market's), so this only supplies the togetherness.
  function together(legs, draws = 60000) {
    let p = 1, linked = false; const groups = new Map();
    for (const l of legs) { if (!l.m.key) { p *= l.p; continue; } if (!groups.has(l.m.gid)) groups.set(l.m.gid, []); groups.get(l.m.gid).push(l); }
    for (const [gid, ls] of groups) {
      if (ls.length === 1) { p *= ls[0].p; continue; }
      linked = true;
      const k = ls.length, t = table(game(gid)), R = ls.map((a, i) => ls.map((b, j) => i === j ? 1 : a.m.key === b.m.key ? .999 : t.r(a.m.key, b.m.key)));
      // Cholesky, with a little added to the diagonal until it works.
      let L = null; for (let bump = 0; bump < .6 && !L; bump += .02) { L = chol(R.map((row, i) => row.map((v, j) => i === j ? 1 : v / (1 + bump)))); }
      if (!L) { for (const l of ls) p *= l.p; continue; }
      // Side 0 (over, yes, home) wins on high scores, side 1 on low ones.
      const cutAt = ls.map(l => l.side ? invNorm(l.p) : invNorm(1 - l.p)), r = rng(hash(ls.map(l => l.m.id + l.side).join()));
      let hits = 0; const z = new Float64Array(k);
      for (let n = 0; n < draws; n += 2) {
        for (let i = 0; i < k; i += 2) { const u = Math.sqrt(-2 * Math.log(r() || 1e-12)), v = 2 * Math.PI * r(); z[i] = u * Math.cos(v); if (i + 1 < k) z[i + 1] = u * Math.sin(v); }
        for (const sign of [1, -1]) { let ok = true; for (let i = 0; i < k && ok; i++) { let x = 0; for (let j = 0; j <= i; j++) x += L[i][j] * z[j]; x *= sign; ok = ls[i].side ? x < cutAt[i] : x > cutAt[i]; } if (ok) hits++; }
      }
      p *= hits / draws;
    }
    return { p, linked, alone: legs.reduce((a, l) => a * l.p, 1) };
  }
  const hash = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; };
  function chol(A) { const n = A.length, L = A.map(() => new Array(n).fill(0)); for (let i = 0; i < n; i++) for (let j = 0; j <= i; j++) { let s = A[i][j]; for (let k = 0; k < j; k++) s -= L[i][k] * L[j][k]; if (i === j) { if (s <= 1e-9) return null; L[i][i] = Math.sqrt(s); } else L[i][j] = s / L[j][j]; } return L; }

  // ---- small helpers for pages -------------------------------------------------------------------------------------------
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const money = (v, d = 2) => v == null || !Number.isFinite(v) ? "–" : (v < 0 ? "-$" : "$") + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const when = iso => { const d = new Date(iso); return d.toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" }); };
  const ago = iso => { const m = Math.round((Date.now() - new Date(iso)) / 60000); return m < 1 ? "just now" : m < 90 ? m + " min ago" : m < 2880 ? Math.round(m / 60) + " hours ago" : Math.round(m / 1440) + " days ago"; };
  return { NAMES, SHORT, ORDER, YES_ONLY, isPrice, dec, implied, toAmerican, fairPrice, show, pct, readPrice, noVig, ev, kelly, split, mean, quantile, above, reshape, count,
    use, data: () => DATA, game, title, markets, market, allMarkets, model, quote, lineText, fmtLine, mainLine, lines, fair, best, priceAt, bookName, link, together, invNorm, rng, esc, money, when, ago };
})();
if (typeof module !== "undefined") module.exports = BD;
