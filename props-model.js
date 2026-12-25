// Player prop projections for the Props tab. The same file runs on the site and in
// test-props.mjs, so the accuracy numbers shown on the page describe this exact code.
(function (root) {
  const COMBOS = { PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"], "S+B": ["STL", "BLK"] };
  const STATS = {
    nba: ["PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK"],
    nfl: ["PASSY", "CMP", "ATT", "PASSTD", "RUSHY", "RUSH", "RECY", "REC"]
  };
  // How spread out results are around the projection. The negative binomial shape is
  // a * projection ** b, fitted on the first 60% of this season's projections.
  const SHAPE = {"nba":{"PTS":[0.18,1.25],"REB":[2,1],"AST":[4,1],"3PM":[4,1.25],"PRA":[0.18,1.25],"P+R":[0.18,1.25],"P+A":[0.25,1.25],"R+A":[1,1.25],"STL":[8,0],"BLK":[6,1]},"nfl":{"PASSY":[0.05,1],"CMP":[0.7,1.25],"ATT":[0.35,1.25],"PASSTD":[40,1.25],"RUSHY":[0.03,1],"RUSH":[0.35,1.25],"RECY":[0.03,1],"REC":[6,0.5]}};
  // Points a player must average before a projection is worth showing.
  const FLOOR = { PTS: 5, REB: 2, AST: 1.5, "3PM": .6, PRA: 9, "P+R": 7, "P+A": 7, "R+A": 4, STL: .5, BLK: .4, PASSY: 100, CMP: 10, ATT: 15, PASSTD: .7, RUSHY: 15, RUSH: 4, RECY: 12, REC: 1.3 };
  const NBA = { minuteHalfLife: 2, recentMinutes: .5, absence: .5, rateHalfLife: 50, ratePrior: 300, opponent: .75, opponentPrior: 10, backToBack: .01 };
  const NFL = { halfLife: 10, prior: 4, opponent: .5, opponentPrior: 8, impliedTotal: .3, partial: .5, roleGames: 8, keep: 3 };
  // NBA: how much games without an injured teammate count, games / (games + withoutPrior).
  NBA.withoutPrior = 6; NBA.withoutMinutes = 20;
  // NFL usage: a quarterback's share of his team's pass attempts in a game. Carry and catch
  // shares aren't used yet: they are the result itself, so leaving out low games would only
  // pick the good ones. Rushing and receiving need snap or target counts first.
  const ROLE = { PASSY: "ATT", CMP: "ATT", ATT: "ATT", PASSTD: "ATT" };
  const ROLE_NAMES = { ATT: "team pass attempts", RUSH: "team carries", REC: "team catches" };
  // Usual share over recent games, and which games fall below half of it.
  function usage(log, stat) {
    const role = ROLE[stat];
    if (!role) return null;
    const recent = log.slice(-NFL.roleGames).map(e => e.share?.[role] ?? 0).sort((a, b) => a - b), typical = recent[recent.length >> 1] || 0;
    const partial = new Set(log.filter(e => (e.share?.[role] ?? 0) < NFL.partial * typical).map(e => e.id));
    return { role, name: ROLE_NAMES[role], typical, partial };
  }
  // When our chance is far from the book's price (or, with no price, far from the even
  // odds a main line is set at), the book usually knows something we don't: a role change,
  // a late scratch, a teammate back. The track record shows these rows lose more than win.
  function roleChange(chance, gap) {
    return Number.isFinite(gap) ? Math.abs(gap) >= .12 : Number.isFinite(chance) && Math.abs(chance - .5) >= .25;
  }
  const DAY = 864e5;
  const value = (line, stat) => (COMBOS[stat] || [stat]).reduce((n, k) => n + (Number(line?.[k]) || 0), 0);
  const mean = (list, f) => list.length ? list.reduce((n, x) => n + f(x), 0) / list.length : NaN;

  class Index {
    constructor(lg, positions = {}) {
      this.lg = lg; this.positions = positions;
      this.players = new Map(); this.teams = new Map(); this.allowed = new Map(); this.league = {};
    }
    key(name, team) { return this.lg === "nfl" ? name + "|" + team : name; }
    log(name, team) { return this.players.get(this.key(name, team)) || []; }
    position(name) { return (this.positions[name] || "?").at(-1); }
    // Average minutes of each regular over the team's last five games.
    regulars(team) {
      const last = (this.teams.get(team) || []).slice(-5), out = new Map();
      for (const r of last) for (const [n, m] of r.minutes) out.set(n, (out.get(n) || 0) + m / last.length);
      return new Map([...out].filter(([, m]) => m >= 12));
    }
    // Call with finished games in date order.
    add(g, box, splits, info = {}) {
      const at = Date.parse(g.startUtc), sides = [[g.away, g.home, false], [g.home, g.away, true]], stats = STATS[this.lg];
      for (const [t, o, home] of sides) {
        const lines = box[t.abbr];
        if (!lines) continue;
        let gone = 0;
        if (this.lg === "nba") for (const [n, m] of this.regulars(t.abbr)) if (!(lines[n]?.MIN > 0)) gone += m;
        const team = {};
        if (this.lg === "nfl") for (const l of Object.values(lines)) for (const k of ["ATT", "RUSH", "REC"]) team[k] = (team[k] || 0) + (Number(l[k]) || 0);
        const sums = {}, implied = info.total > 0 ? (info.total + (home ? 1 : -1) * info.homeBy) / 2 : null;
        for (const [name, line] of Object.entries(lines)) {
          const pos = this.position(name);
          for (const s of stats) { const v = value(line, s); sums[s] = (sums[s] || 0) + v; sums[pos + s] = (sums[pos + s] || 0) + v; }
          if (this.lg === "nba" && !(line.MIN > 0)) continue;
          const k = this.key(name, t.abbr);
          if (!this.players.has(k)) this.players.set(k, []);
          this.players.get(k).push({ id: String(g.id), at, team: t.abbr, opp: o.abbr, home, line, split: splits?.[t.abbr]?.[name], gone, implied, missing: null, share: this.lg === "nfl" ? Object.fromEntries(["ATT", "RUSH", "REC"].map(k => [k, team[k] ? (Number(line[k]) || 0) / team[k] : 0])) : null });
        }
        if (!this.teams.has(t.abbr)) this.teams.set(t.abbr, []);
        this.teams.get(t.abbr).push({ id: String(g.id), at, opp: o.abbr, home, minutes: Object.entries(lines).filter(([, l]) => l.MIN > 0).map(([n, l]) => [n, l.MIN]), names: new Set(Object.keys(lines).filter(n => this.lg !== "nba" || lines[n].MIN > 0)) });
        for (const k in sums) { const l = this.league[k] ||= [0, 0]; l[0] += sums[k]; l[1]++; }
        if (!this.allowed.has(o.abbr)) this.allowed.set(o.abbr, []);
        this.allowed.get(o.abbr).push(sums);
      }
    }
    // How much a defense gives up against the league average: 1.10 is 10% more.
    defense(team, stat, pos = "") {
      const list = (this.allowed.get(team) || []).map(x => x[pos + stat]).filter(Number.isFinite), l = this.league[pos + stat];
      return list.length && l?.[0] ? { games: list.length, average: mean(list, x => x), ratio: mean(list, x => x) / (l[0] / l[1]) } : null;
    }
    project({ name, team, opp, home, at, stat, out = [], implied = null }) {
      const all = this.log(name, team);
      if (all.length < (this.lg === "nba" ? 8 : 4)) return null;
      // NFL: leave out games where he barely played his usual role (relief, injury exit).
      let log = all, use = null;
      if (this.lg === "nfl") {
        use = usage(all, stat);
        const kept = use ? all.filter(e => !use.partial.has(e.id)) : all;
        if (kept.length >= NFL.keep && kept.length < all.length) log = kept; else if (use) use.partial = new Set();
      }
      const n = log.length;
      const base = mean(log, e => value(e.line, stat)), d = this.defense(opp, stat), steps = [];
      if (!(base >= FLOOR[stat])) return null;
      let estimate, minutes = null;
      if (this.lg === "nba") {
        const c = NBA, k = .5 ** (1 / c.minuteHalfLife);
        let a = 0, b = 0, w = 1;
        for (let i = n - 1; i >= 0; i--) { a += w * log[i].line.MIN; b += w; w *= k; }
        const season = mean(log, e => e.line.MIN), usual = c.recentMinutes * a / b + (1 - c.recentMinutes) * season;
        const regulars = this.regulars(team);
        let gone = 0;
        for (const p of out) if (p !== name) gone += regulars.get(p) || 0;
        const extra = gone - mean(log.slice(-5), e => e.gone);
        minutes = Math.min(42, usual * (1 + c.absence * extra / 240));
        const total = log.reduce((s, e) => s + value(e.line, stat), 0), played = log.reduce((s, e) => s + e.line.MIN, 0), kr = .5 ** (1 / c.rateHalfLife);
        let x = 0, y = 0; w = 1;
        for (let i = n - 1; i >= 0; i--) { x += w * value(log[i].line, stat); y += w * log[i].line.MIN; w *= kr; }
        const rate = (x + c.ratePrior * total / played) / (y + c.ratePrior);
        estimate = usual * rate;
        steps.push(["Expected minutes × his rate", estimate]);
        if (Math.abs(minutes / usual - 1) > .004) { estimate *= minutes / usual; steps.push([extra > 0 ? "Teammates out" : "Teammates back", estimate]); }
        // Games he played without every regular who's out now, after they joined the team.
        const big = out.filter(p => p !== name && (regulars.get(p) || 0) >= c.withoutMinutes);
        if (big.length) {
          const games = this.teams.get(team) || [], names = new Map(games.map(g => [g.id, g.names]));
          const joined = Math.min(...big.map(p => games.find(g => g.names.has(p))?.at ?? Infinity));
          const off = Number.isFinite(joined) ? log.filter(e => e.at > joined && e.team === team && big.every(p => !names.get(e.id)?.has(p))) : [];
          if (off.length >= 3) {
            const w = off.length / (off.length + c.withoutPrior), offMinutes = mean(off, e => e.line.MIN), offPlayed = off.reduce((s, e) => s + e.line.MIN, 0);
            const offRate = offPlayed > 0 ? off.reduce((s, e) => s + value(e.line, stat), 0) / offPlayed : rate;
            const wr = (COMBOS[stat] || [stat]).includes("PTS") ? w : 0, m2 = Math.min(42, (1 - w) * minutes + w * offMinutes), r2 = (1 - wr) * rate + wr * offRate;
            estimate *= (m2 * r2) / (minutes * rate); minutes = m2;
            steps.push([`Without ${big.join(", ")} (${off.length} games)`, estimate]);
          }
        }
        if (d) { estimate *= 1 + c.opponent * (d.ratio - 1) * d.games / (d.games + c.opponentPrior); steps.push([opp + " defense", estimate]); }
        const last = (this.teams.get(team) || []).at(-1);
        if (last && at && at - last.at < 1.6 * DAY) { estimate *= 1 - c.backToBack; steps.push(["Second night in a row", estimate]); }
      } else {
        const c = NFL, k = .5 ** (1 / c.halfLife);
        let a = 0, b = 0, w = 1;
        for (let i = n - 1; i >= 0; i--) { a += w * value(log[i].line, stat); b += w; w *= k; }
        estimate = (a + c.prior * base) / (b + c.prior);
        steps.push(["Season average, recent games count more", estimate]);
        if (d) { estimate *= 1 + c.opponent * (d.ratio - 1) * d.games / (d.games + c.opponentPrior); steps.push([opp + " defense", estimate]); }
        const usual = mean(log, e => e.implied || 22);
        if (implied > 0) { estimate *= (implied / usual) ** c.impliedTotal; steps.push(["Team total from the spread", estimate]); }
      }
      return { mean: Math.max(.05, estimate), base, minutes, games: n, steps, usage: use };
    }
  }
  function atMost(most, m, shape) {
    if (most < 0) return 0;
    const q = shape / (shape + m);
    let log = shape * Math.log(q), sum = Math.exp(log);
    for (let k = 1; k <= most; k++) { log += Math.log((k - 1 + shape) / k) + Math.log(1 - q); sum += Math.exp(log); }
    return Math.min(1, sum);
  }
  const shapeOf = (lg, stat, m) => { const s = SHAPE[lg]?.[stat]; return s ? s[0] * m ** s[1] : null; };
  // Chance of finishing over a line, leaving pushes out.
  function over(lg, stat, m, line) {
    const shape = shapeOf(lg, stat, m);
    if (!shape || !(m > 0) || !Number.isFinite(line)) return null;
    const under = atMost(Math.ceil(line) - 1, m, shape), above = 1 - atMost(Math.floor(line), m, shape);
    return above + under > 0 ? above / (above + under) : null;
  }
  const atLeast = (lg, stat, m, n) => shapeOf(lg, stat, m) ? 1 - atMost(n - 1, m, shapeOf(lg, stat, m)) : null;
  const implied = price => !Number.isFinite(price) || !price ? NaN : price < 0 ? -price / (100 - price) : 100 / (price + 100);
  // Two-way price with the book's margin removed evenly.
  function fair(a, b) { const x = implied(a), y = implied(b); return Number.isFinite(x + y) ? x / (x + y) : null; }
  const PROP_NAMES = {
    nba: { points: "PTS", rebounds: "REB", assists: "AST", steals: "STL", blocks: "BLK", "3-point field goals": "3PM", "assists+points": "P+A", "points+rebounds": "P+R", "assists+rebounds": "R+A", "assists+points+rebounds": "PRA" },
    nfl: { "passing yards": "PASSY", "pass completions": "CMP", "passing completions": "CMP", completions: "CMP", "pass attempts": "ATT", "passing attempts": "ATT", "passing touchdowns": "PASSTD", carries: "RUSH", "rushing attempts": "RUSH", "rushing yards": "RUSHY", "receiving yards": "RECY", receptions: "REC" }
  };
  function propType(lg, name) {
    let t = String(name || "").toLowerCase().replace(/\s*\(incl\. overtime\)/, "");
    if (/half|quarter|period|moneyline|spread|first|last|team/.test(t)) return null;
    const alt = /milestones?$/.test(t);
    t = t.replace(/\s*milestones?$/, "").replace(/^total /, "").replace(/^made /, "").replace(/\bthree-point|\b3-pt|\bthrees\b/, "3-point").replace(/3-point (?:shots|field goals made|made)$/, "3-point field goals").replace(/^3-point$/, "3-point field goals");
    const key = t.split(/\s*(?:\+|,| and )\s*/).filter(Boolean).map(w => w.replace(/^and /, "")).sort().join("+"), stat = PROP_NAMES[lg]?.[key];
    return stat ? { stat, alt } : null;
  }
  // Turns ESPN's DraftKings list into { "id|stat": { id, stat, line, open, over, under, alts } }.
  // The feed lists a line twice, over first, without saying which is which. The "N+" prices
  // check that order, and prices are dropped when they disagree.
  function parseProps(lg, items) {
    const raw = new Map(), num = v => { const n = Number(String(v ?? "").replace(/^EVEN$/i, "100").replace("+", "")); return Number.isFinite(n) && String(v ?? "") !== "" ? n : null; };
    for (const it of items || []) {
      const type = propType(lg, it.type?.name), id = String(it.athlete?.$ref || "").match(/athletes\/(\d+)/)?.[1];
      if (!type || !id) continue;
      const line = num(it.current?.target?.value ?? it.odds?.total?.value), price = num(it.odds?.american?.value), key = id + "|" + type.stat;
      if (line === null) continue;
      if (!raw.has(key)) raw.set(key, { id, stat: type.stat, sides: [], alts: new Map() });
      const r = raw.get(key);
      if (type.alt) { if (price) r.alts.set(Math.ceil(line), price); }
      else r.sides.push({ line, price, open: num(it.open?.target?.value ?? it.odds?.total?.open) });
    }
    let first = 0, second = 0;
    const out = {};
    for (const [key, r] of raw) {
      const lines = new Set(r.sides.map(x => x.line)), alts = [...r.alts].sort((a, b) => a[0] - b[0]);
      // More than one main line means we can't tell which is current.
      if (lines.size !== 1) { if (alts.length) out[key] = { id: r.id, stat: r.stat, line: null, alts }; continue; }
      const [a, b] = r.sides, line = a.line, step = r.alts.get(Math.floor(line) + 1);
      if (r.sides.length === 2 && a.price && b.price && step) {
        const x = Math.abs(implied(a.price) - implied(step)), y = Math.abs(implied(b.price) - implied(step));
        if (Math.abs(implied(a.price) - implied(b.price)) > .03) x < y ? first++ : second++;
      }
      out[key] = { id: r.id, stat: r.stat, line, open: a.open, over: r.sides.length === 2 ? a.price : null, under: r.sides.length === 2 ? b.price : null, alts };
    }
    const votes = first + second;
    if (votes >= 5 && first / votes < .7) for (const k in out) { const p = out[k]; if (second / votes >= .7) [p.over, p.under] = [p.under, p.over]; else p.over = p.under = null; }
    return out;
  }
  const american = p => { const v = Math.min(.99, Math.max(.01, p)); return v >= .5 ? -Math.round(v / (1 - v) * 100) : Math.round((1 - v) / v * 100); };
  root.PropModel = { Index, STATS, COMBOS, FLOOR, SHAPE, ROLE, usage, roleChange, shapeOf, value, over, atLeast, atMost, implied, fair, american, parseProps, propType };
})(typeof globalThis === "undefined" ? window : globalThis);
