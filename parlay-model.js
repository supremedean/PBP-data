// How legs move together, for the Parlay tab. The same sums as parlay/copula.py, which the test on past games uses.
// The correlations come from data/parlay/model.json, written by parlay/fit.py.
var ParlayModel = (() => {
  // 20-point Gauss-Legendre on [0, 1]
  const GX = [], GW = [];
  { const x = [.0765265211334973, .2277858511416451, .3737060887154195, .5108670019508271, .636053680726515, .7463319064601508, .8391169718222188, .9122344282513259, .9639719272779138, .9931285991850949],
      w = [.1527533871307258, .1491729864726037, .1420961093183820, .1316886384491766, .1181945319615184, .1019301198172404, .0832767415767048, .0626720483341091, .0406014298003869, .0176140071391521];
    x.forEach((v, i) => { GX.push((1 - v) / 2, (1 + v) / 2); GW.push(w[i] / 2, w[i] / 2); }); }
  // Inverse of the normal curve (Acklam), good to about 1e-9.
  function z(p) {
    const a = [-39.69683028665376, 220.9460984245205, -275.9285104469687, 138.357751867269, -30.66479806614716, 2.506628277459239],
      b = [-54.47609879822406, 161.5858368580409, -155.6989798598866, 66.80131188771972, -13.28068155288572],
      c = [-.007784894002430293, -.3223964580411365, -2.400758277161838, -2.549732539343734, 4.374664141464968, 2.938163982698783],
      d = [.007784695709041462, .3224671290700398, 2.445134137142996, 3.754408661907416];
    p = Math.min(1 - 1e-12, Math.max(1e-12, p));
    if (p < .02425) { const q = Math.sqrt(-2 * Math.log(p)); return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1); }
    if (p > 1 - .02425) return -z(1 - p);
    const q = p - .5, r = q * q;
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
  }
  // Chance that two legs both hit, given each one's chance and their correlation.
  function both(pa, pb, rho) {
    if (Math.abs(rho) < 1e-12) return pa * pb;
    const h = z(pa), k = z(pb);
    let sum = 0;
    for (let i = 0; i < GX.length; i++) { const r = rho * GX[i], s = 1 - r * r; sum += GW[i] * Math.exp(-(h * h - 2 * r * h * k + k * k) / (2 * s)) / (2 * Math.PI * Math.sqrt(s)); }
    return Math.min(Math.min(pa, pb), Math.max(0, pa * pb + rho * sum));
  }
  // A set of pair correlations can disagree with itself. Pull them all toward zero a little at a time until they fit together.
  function factor(corr) {
    const n = corr.length;
    for (let k = 1; k > .01; k *= .97) {
      const L = Array.from({ length: n }, () => new Float64Array(n));
      let ok = true;
      for (let i = 0; i < n && ok; i++) for (let j = 0; j <= i; j++) {
        let s = i === j ? 1 : corr[i][j] * k;
        for (let m = 0; m < j; m++) s -= L[i][m] * L[j][m];
        if (i === j) { if (s < 1e-6) { ok = false; break; } L[i][i] = Math.sqrt(s); } else L[i][j] = s / L[j][j];
      }
      if (ok) return L;
    }
    return corr.map((_, i) => { const r = new Float64Array(n); r[i] = 1; return r; });
  }
  // Chance of exactly 0..n hits. The same seed every time, so the same entry always shows the same price.
  function hits(ps, corr, sims = 200000) {
    const n = ps.length, L = factor(corr), cut = ps.map(z), out = new Array(n + 1).fill(0), g = new Float64Array(n);
    let seed = 0x9e3779b9;
    const rand = () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
    for (let s = 0; s < sims; s++) {
      for (let i = 0; i < n; i += 2) { const u = Math.sqrt(-2 * Math.log(rand() || 1e-12)), v = 2 * Math.PI * rand(); g[i] = u * Math.cos(v); if (i + 1 < n) g[i + 1] = u * Math.sin(v); }
      let count = 0;
      for (let i = 0; i < n; i++) { let x = 0; for (let j = 0; j <= i; j++) x += L[i][j] * g[j]; if (x < cut[i]) count++; }
      out[count]++;
    }
    return out.map(v => v / sims);
  }
  // A name without case, dots or a trailing Jr., the same as key() in parlay/fit.py.
  const key = name => { const w = String(name).toLowerCase().replace(/-/g, " ").replace(/[^a-z0-9 ]/g, "").split(/\s+/).filter(Boolean); while (w.length && ["jr", "sr", "ii", "iii", "iv", "v"].includes(w.at(-1))) w.pop(); return w.join(" "); };
  const GUESS = { PASSY: "QB", CMP: "QB", ATT: "QB", PASSTD: "QB", RUSHY: "RB2", RUSH: "RB2", RECY: "WR3", REC: "WR3" };
  const SIBLING = { WR1: "WR2", WR2: "WR3", WR3: "WR2", RB1: "RB2", RB2: "RB1", TE1: "TE2", TE2: "TE1" };
  const ROLES = ["QB", "RB1", "RB2", "WR1", "WR2", "WR3", "TE1", "TE2"];
  // A leg is {game, team, name, stat, side: "over"|"under", role?}. Returns the role used and whether it was a guess.
  function role(model, leg) {
    const known = leg.role || model.roles?.[leg.team]?.[key(leg.name)];
    const index = new Map(model.nodes.map((n, i) => [n, i]));
    if (known && index.has(known + "|" + leg.stat)) return { role: known, guessed: false };
    // A back with a receiving line or a quarterback with a rushing line keeps his role; anyone else gets the usual role for that stat.
    return { role: GUESS[leg.stat] || "WR3", guessed: true };
  }
  // Correlation between two legs, and how many past team games it rests on. Legs in different games don't move together.
  function link(model, a, b) {
    if (a.game !== b.game) return { rho: 0, games: 0, why: "different games" };
    const index = new Map(model.nodes.map((n, i) => [n, i])), same = a.team === b.team, samePlayer = same && key(a.name) === key(b.name);
    let ra = role(model, a).role, rb = role(model, b).role;
    if (same && !samePlayer && ra === rb) { if (!SIBLING[rb]) return { rho: 0, games: 0, why: "two players in one role" }; rb = SIBLING[rb]; }
    const i = index.get(ra + "|" + a.stat), j = index.get(rb + "|" + b.stat);
    if (i == null || j == null || (samePlayer && i === j)) return { rho: 0, games: 0, why: "no history for this pair" };
    const rho = (same ? model.same : model.opp)[i][j] * (a.side === b.side ? 1 : -1);
    return { rho, games: (same ? model.n_same : model.n_opp)[i][j], why: same ? samePlayer ? "same player" : "teammates" : "opponents" };
  }
  function matrix(model, legs) { return legs.map((a, i) => legs.map((b, j) => i === j ? 1 : link(model, a, b).rho)); }
  // Chance a result lands over or under a line, from a simulator distribution {from, n}.
  function chance(dist, line, side) {
    let hit = 0, all = 0;
    dist.n.forEach((c, i) => { const v = dist.from + i; all += c; if (side === "over" ? v > line : v < line) hit += c; });
    return all ? hit / all : null;
  }
  return { z, both, factor, hits, key, role, link, matrix, chance, ROLES };
})();
if (typeof module !== "undefined") module.exports = ParlayModel;
