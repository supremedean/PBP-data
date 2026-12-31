// Player Lab: loading the saved box scores and lines, and every number worked out from them.
// Nothing here draws. Views are in lab-views.js.

const LEAGUES = ["nba", "nfl", "nhl"];
const LG_NAME = { nba: "NBA", nfl: "NFL", nhl: "NHL" };

// Market names follow odds.js (DraftKings wording).
const STAT_NAME = {
  PTS: "Points", REB: "Rebounds", AST: "Assists", "3PM": "Threes", PRA: "Pts + Reb + Ast", "P+R": "Pts + Reb", "P+A": "Pts + Ast",
  "R+A": "Reb + Ast", STL: "Steals", BLK: "Blocks", "S+B": "Steals + Blocks", TOV: "Turnovers", MIN: "Minutes", PF: "Fouls",
  PASSY: "Pass Yards", CMP: "Completions", ATT: "Pass Attempts", PASSTD: "Pass TDs", INT: "Interceptions", RUSHY: "Rush Yards",
  RUSH: "Rush Attempts", RUSHTD: "Rush TDs", RECY: "Receiving Yards", REC: "Receptions", RECTD: "Receiving TDs",
  "RUSH+REC": "Rush + Rec Yards", TD: "Rush + Rec TDs", TOUCH: "Carries + Catches",
  G: "Goals", A: "Assists", SOG: "Shots on Goal", HIT: "Hits", PIM: "Penalty Minutes", PM: "Plus/Minus"
};
const STAT_SHORT = {
  PTS: "PTS", REB: "REB", AST: "AST", "3PM": "3PM", PRA: "PRA", "P+R": "P+R", "P+A": "P+A", "R+A": "R+A", STL: "STL", BLK: "BLK", "S+B": "S+B", TOV: "TOV", MIN: "MIN",
  PASSY: "Pass Yds", CMP: "Comp", ATT: "Pass Att", PASSTD: "Pass TD", INT: "INT", RUSHY: "Rush Yds", RUSH: "Rush Att", RUSHTD: "Rush TD",
  RECY: "Rec Yds", REC: "Rec", RECTD: "Rec TD", "RUSH+REC": "Rush+Rec", TD: "TD", TOUCH: "Touches", G: "Goals", A: "Assists", SOG: "SOG", HIT: "Hits"
};
const COMBO = {
  nba: { PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"], "S+B": ["STL", "BLK"] },
  nfl: { "RUSH+REC": ["RUSHY", "RECY"], TD: ["RUSHTD", "RECTD"], TOUCH: ["RUSH", "REC"] },
  nhl: {}
};
const STAT_LIST = {
  nba: ["PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK", "S+B", "TOV", "MIN"],
  nfl: ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "RECY", "REC", "RUSH+REC", "TD"],
  nhl: ["SOG", "PTS", "G", "A", "BLK", "HIT", "MIN"]
};
const POS_LIST = { nba: ["G", "F", "C"], nfl: ["QB", "RB", "WR", "TE"], nhl: [] };
// How many games "recent" means, by league: the NFL plays once a week.
const RECENT = { nba: 5, nfl: 3, nhl: 5 };

const DB = {};   // league -> { games, players, byName, teamGames, roster, meta }
let META = null;

async function loadAll() {
  // The newest copy is on the tools-data branch (tools-data.yml). The one beside the page is older and only for when that can't be read.
  // All files come from the same place, since the player and game lists refer to each other by position.
  const read = async url => { const r = await fetch(url, url.startsWith("https:") ? { signal: AbortSignal.timeout(8000) } : {}); if (!r.ok) throw Error(r.status); return r.json(); };
  const from = async (base, tail) => {
    const meta = await read(`${base}data/meta.json${tail}`);
    const got = await Promise.all(LEAGUES.map(async lg => {
      const [games, players, model] = await Promise.all([
        read(`${base}data/${lg}-games.json${tail}`),
        read(`${base}data/${lg}-players.json${tail}`),
        read(`${base}data/${lg}-model.json${tail}`).catch(() => ({}))
      ]);
      return [lg, games, players, model];
    }));
    return [meta, got];
  };
  const [meta, got] = await from("https://raw.githubusercontent.com/supremedean/PBP-data/tools-data/lab/", `?t=${Math.floor(Date.now() / 3e5)}`).catch(() => from("", ""));
  META = meta;
  for (const [lg, games, players, model] of got) {
    DB[lg] = index(lg, games, players);
    DB[lg].model = model;
  }
}

function dayNum(d) { return Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10)) / 864e5; }

function index(lg, games, players) {
  const m = META.leagues[lg], cols = m.stats, ci = {};
  cols.forEach((c, i) => ci[c] = i);
  const G = games.map((g, i) => ({ i, id: g[0], date: g[1], day: dayNum(g[1]), away: g[2], home: g[3], as: g[4], hs: g[5], spread: g[6], total: g[7], week: g[8] }));
  // team -> its games in order, to find days of rest
  const teamGames = {};
  for (const g of G) for (const t of [g.away, g.home]) (teamGames[t] ||= []).push(g.i);
  const restOf = {};
  for (const t in teamGames) { let prev = null; for (const gi of teamGames[t]) { restOf[t + gi] = prev == null ? null : G[gi].day - G[prev].day - 1; prev = gi; } }
  const totals = G.map(g => g.total).filter(x => x != null).sort((a, b) => a - b);
  const midTotal = totals.length ? totals[totals.length >> 1] : null;
  // game -> team -> names that played, for with and without
  const played = {};
  const roster = {};   // team -> name -> games played for that team
  const byName = {};
  for (const p of players) {
    byName[p.n] = p; p.lg = lg;
    p.e = p.g.map((r, k) => {
      const g = G[r[0]], team = r[1], home = g.home === team, opp = home ? g.away : g.home;
      const tm = home ? g.hs : g.as, os = home ? g.as : g.hs;
      const e = {
        k, gi: g.i, date: g.date, day: g.day, team, opp, home, start: r[2], v: r, tm, os, win: tm > os, margin: tm - os,
        spread: g.spread == null ? null : home ? g.spread : -g.spread, total: g.total, rest: restOf[team + g.i], week: g.week,
        l: p.l ? p.l[k] || null : null, q: p.q ? p.q[k] || null : null
      };
      ((played[g.i] ||= {})[team] ||= new Set()).add(p.n);
      (roster[team] ||= {})[p.n] = ((roster[team] ||= {})[p.n] || 0) + 1;
      return e;
    });
    delete p.g; delete p.l; delete p.q;
  }
  return { lg, G, players, byName, teamGames, played, roster, cols, ci, midTotal, meta: m };
}

// One number for one game. Combined markets add their parts.
function sv(lg, e, stat) {
  const d = DB[lg], c = COMBO[lg][stat];
  if (c) { let s = 0; for (const x of c) s += e.v[3 + d.ci[x]]; return s; }
  return e.v[3 + d.ci[stat]];
}
// The book's last line for that game, if one was saved. [line, over price, under price]
function bookLine(e, stat) { return e.l && e.l[stat] && e.l[stat][0] != null ? e.l[stat] : null; }

function mean(a) { return a.length ? a.reduce((s, x) => s + x, 0) / a.length : null; }
function quantile(sorted, q) {
  if (!sorted.length) return null;
  const pos = (sorted.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}
function median(a) { return quantile([...a].sort((x, y) => x - y), 0.5); }
function sd(a) { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); }

// Over, under and push counts for a list of values against one line.
function tally(vals, line) {
  let o = 0, u = 0, p = 0;
  for (const v of vals) { if (v > line) o++; else if (v < line) u++; else p++; }
  return { o, u, p, n: vals.length, rate: vals.length ? o / vals.length : null };
}
function summary(lg, es, stat, line) {
  const vals = es.map(e => sv(lg, e, stat)), s = [...vals].sort((a, b) => a - b);
  return { n: vals.length, vals, avg: mean(vals), med: quantile(s, 0.5), min: s[0], max: s[s.length - 1], p10: quantile(s, 0.1), p25: quantile(s, 0.25), p75: quantile(s, 0.75), p90: quantile(s, 0.9), sd: sd(vals), t: line == null ? null : tally(vals, line) };
}
// The run of overs or unders that the latest game ends.
function streak(vals, line) {
  if (!vals.length) return null;
  const side = v => v > line ? "O" : v < line ? "U" : "P";
  const last = side(vals[vals.length - 1]); let n = 0;
  for (let i = vals.length - 1; i >= 0 && side(vals[i]) === last; i--) n++;
  return { side: last, n };
}

function half(x) { return Math.max(0.5, Math.round(x) === x ? x - 0.5 : Math.floor(x) + 0.5); }

// The next game for a team, and the lines posted for it.
function nextGame(lg, team) {
  const up = DB[lg].meta.upcoming.filter(u => u.away === team || u.home === team && true).sort((a, b) => a.at < b.at ? -1 : 1)[0];
  if (!up) return null;
  const home = up.home === team;
  return { ...up, isHome: home, opp: home ? up.away : up.home, teamSpread: up.spread == null ? null : home ? up.spread : -up.spread };
}
function postedLine(lg, p, stat) {
  const ng = nextGame(lg, p.t);
  if (!ng) return null;
  const r = ng.lines.find(l => l[0] === p.n && l[2] === stat);
  return r ? { line: r[3], over: r[4], under: r[5], open: r[6] } : null;
}
function lastBookLine(p, stat, maxAgeDays) {
  const newest = DB[p.lg].G[DB[p.lg].G.length - 1].day;
  for (let i = p.e.length - 1; i >= 0; i--) {
    const b = bookLine(p.e[i], stat);
    if (b) return maxAgeDays == null || newest - p.e[i].day <= maxAgeDays ? { line: b[0], date: p.e[i].date } : null;
  }
  return null;
}
// The line a page starts on: the posted one, else the book's last, else just under the recent middle.
function defaultLine(p, stat) {
  const post = postedLine(p.lg, p, stat);
  if (post) return { line: post.line, from: "posted" };
  const last = lastBookLine(p, stat);
  if (last) return { line: last.line, from: "last", date: last.date };
  const vals = p.e.slice(-10).map(e => sv(p.lg, e, stat));
  return { line: half(median(vals) ?? 0.5), from: "middle" };
}

// Which markets make sense for this player: ones where they have ever put up a number.
function statsFor(p) {
  return STAT_LIST[p.lg].filter(s => p.e.some(e => sv(p.lg, e, s) > 0));
}
function mainStat(p) {
  if (p.lg === "nba") return "PTS";
  if (p.lg === "nhl") return "SOG";
  return p.p === "QB" ? "PASSY" : p.p === "RB" ? "RUSHY" : "RECY";
}
function avgMin(p) { const d = DB[p.lg]; return d.ci.MIN == null ? null : mean(p.e.slice(-10).map(e => e.v[3 + d.ci.MIN])); }
// How much a player matters to a team, for ordering teammates.
function weight(p) {
  const d = DB[p.lg], last = p.e.slice(-10);
  if (p.lg === "nfl") return mean(last.map(e => sv("nfl", e, "PASSY") / 8 + sv("nfl", e, "RUSH+REC") / 3 + sv("nfl", e, "TOUCH")));
  return mean(last.map(e => e.v[3 + d.ci.MIN]));
}

// Filters the Player page offers. Each is [key, label, test].
function splitDefs(lg, p, nextOpp) {
  const d = DB[lg], big = lg === "nfl" ? 7 : lg === "nba" ? 8 : 1.5;
  const defs = [
    ["home", "Home", e => e.home], ["away", "Away", e => !e.home],
    ["win", "Team won", e => e.win], ["loss", "Team lost", e => !e.win],
    ["fav", "Favorite", e => e.spread != null && e.spread < 0], ["dog", "Underdog", e => e.spread != null && e.spread > 0]
  ];
  if (lg !== "nhl") defs.push(["close", `Spread within ${lg === "nfl" ? 3 : 4.5}`, e => e.spread != null && Math.abs(e.spread) <= (lg === "nfl" ? 3 : 4.5)], ["wide", `Spread ${big} or more`, e => e.spread != null && Math.abs(e.spread) >= big]);
  if (d.midTotal != null) defs.push(["hi", `Total ${d.midTotal} or higher`, e => e.total != null && e.total >= d.midTotal], ["lo", `Total under ${d.midTotal}`, e => e.total != null && e.total < d.midTotal]);
  if (lg !== "nfl") defs.push(["b2b", "No rest (back to back)", e => e.rest === 0], ["rest1", "1 day of rest", e => e.rest === 1], ["rest2", "2 or more days of rest", e => e.rest != null && e.rest >= 2]);
  else defs.push(["short", "Short week (under 6 days)", e => e.rest != null && e.rest < 5], ["long", "Extra rest (8 days or more)", e => e.rest != null && e.rest >= 7]);
  if (lg === "nba") defs.push(["start", "Started", e => e.start === 1], ["bench", "Off the bench", e => e.start === 0]);
  if (nextOpp) defs.push(["opp", `Against ${nextOpp}`, e => e.opp === nextOpp]);
  return defs;
}

// With and without: for each teammate, the games this player played with them and without them.
function withWithout(p, stat, line) {
  const d = DB[p.lg], out = [];
  const teams = [...new Set(p.e.map(e => e.team))];
  const seen = new Set();
  for (const team of teams) for (const name in d.roster[team]) {
    if (name === p.n || seen.has(name) || d.roster[team][name] < 4) continue;
    seen.add(name);
    const mate = d.byName[name], w = [], wo = [];
    for (const e of p.e) {
      if (!d.roster[e.team][name]) continue;           // never on that team
      (d.played[e.gi][e.team].has(name) ? w : wo).push(e);
    }
    if (!wo.length || !w.length) continue;
    out.push({ mate, w: summary(p.lg, w, stat, line), wo: summary(p.lg, wo, stat, line), wEs: w, woEs: wo, weight: weight(mate) });
  }
  return out.sort((a, b) => b.weight - a.weight);
}
// The other way round: what each teammate did in games this player missed.
function whenOut(p, stat) {
  const d = DB[p.lg], team = p.t, out = [];
  const missed = new Set(d.teamGames[team].filter(gi => d.played[gi] && d.played[gi][team] && !d.played[gi][team].has(p.n)));
  if (!missed.size) return { missed: 0, rows: [] };
  for (const name in d.roster[team]) {
    if (name === p.n) continue;
    const m = d.byName[name], es = m.e.filter(e => e.team === team);
    const wo = es.filter(e => missed.has(e.gi)), w = es.filter(e => !missed.has(e.gi));
    if (wo.length < 1 || w.length < 3) continue;
    const row = { mate: m, w: summary(p.lg, w, stat), wo: summary(p.lg, wo, stat), weight: weight(m) };
    if (d.ci.MIN != null) { row.wMin = mean(w.map(e => e.v[3 + d.ci.MIN])); row.woMin = mean(wo.map(e => e.v[3 + d.ci.MIN])); }
    out.push(row);
  }
  return { missed: missed.size, rows: out.sort((a, b) => b.weight - a.weight).slice(0, 14) };
}

// Who moves with him: over the games two teammates shared, do their numbers rise and fall together?
function movesWith(p, stat, line) {
  const d = DB[p.lg], team = p.t, out = [];
  const mine = new Map(p.e.filter(e => e.team === team).map(e => [e.gi, sv(p.lg, e, stat)]));
  for (const name in d.roster[team]) {
    if (name === p.n) continue;
    const m = d.byName[name], a = [], b = [];
    for (const e of m.e) if (e.team === team && mine.has(e.gi)) { a.push(mine.get(e.gi)); b.push(sv(p.lg, e, stat)); }
    if (a.length < 8 || mean(b) < 0.5) continue;
    const ma = mean(a), mb = mean(b), sa = sd(a), sb = sd(b);
    if (!sa || !sb) continue;
    const r = a.reduce((t, x, i) => t + (x - ma) * (b[i] - mb), 0) / ((a.length - 1) * sa * sb);
    const hi = b.filter((x, i) => a[i] > line), lo = b.filter((x, i) => a[i] < line);
    out.push({ mate: m, n: a.length, r, hi: mean(hi), lo: mean(lo), nh: hi.length, nl: lo.length, weight: weight(m) });
  }
  return out.sort((x, y) => y.weight - x.weight).slice(0, 14);
}

// What each team has given up, by position, with how often opponents beat the book's line.
const defCache = {};
function defense(lg, stat, pos) {
  const key = lg + stat + pos;
  if (defCache[key]) return defCache[key];
  const d = DB[lg], by = {};   // team -> gi -> total
  const vs = {};               // team -> {o,u,n}
  const tops = {};             // team -> [{p,e,v}]
  for (const p of d.players) {
    if (pos !== "ALL" && p.p !== pos) continue;
    for (const e of p.e) {
      const v = sv(lg, e, stat);
      ((by[e.opp] ||= {})[e.gi] ||= 0); by[e.opp][e.gi] += v;
      const b = bookLine(e, stat);
      if (b) { const t = (vs[e.opp] ||= { o: 0, u: 0, n: 0 }); t.n++; if (v > b[0]) t.o++; else if (v < b[0]) t.u++; }
      (tops[e.opp] ||= []).push({ p, e, v, b });
    }
  }
  const rec = RECENT[lg] * 2, rows = [];
  for (const team in d.teamGames) {
    const gis = d.teamGames[team], per = gis.map(gi => (by[team] || {})[gi] || 0);
    rows.push({ team, n: per.length, avg: mean(per), recent: mean(per.slice(-rec)), vs: vs[team] || { o: 0, u: 0, n: 0 }, tops: tops[team] || [] });
  }
  const lgAvg = mean(rows.map(r => r.avg));
  rows.sort((a, b) => b.avg - a.avg).forEach((r, i) => { r.rank = i + 1; r.rel = lgAvg ? r.avg / lgAvg - 1 : 0; });
  return defCache[key] = { rows, lgAvg, rec };
}

// League-wide lists for the Movers page.
function movers(lg, kind, stat, onlyNext) {
  const d = DB[lg], R = RECENT[lg], newest = d.G[d.G.length - 1].day, fresh = lg === "nfl" ? 16 : 8, out = [];
  const nextTeams = new Set(d.meta.upcoming.flatMap(u => [u.away, u.home]));
  const s = kind === "minUp" || kind === "minDown" ? (lg === "nfl" ? "TOUCH" : "MIN") : stat;
  for (const p of d.players) {
    if (onlyNext && !nextTeams.has(p.t)) continue;
    const es = p.e;
    if (!es.length || newest - es[es.length - 1].day > fresh) continue;
    const vals = es.map(e => sv(lg, e, s));
    if (kind === "over" || kind === "under") {
      // straight games over or under the book's own line
      let n = 0, lines = [];
      for (let i = es.length - 1; i >= 0; i--) {
        const b = bookLine(es[i], s); if (!b) break;
        const v = vals[i], hit = kind === "over" ? v > b[0] : v < b[0];
        if (!hit) break; n++; lines.push(v - b[0]);
      }
      if (n >= 3) out.push({ p, score: n, a: n, b: mean(lines), vals });
      continue;
    }
    if (es.length < R + (lg === "nfl" ? 4 : 8)) continue;
    const rec = vals.slice(-R), before = vals.slice(0, -R), mb = mean(before), mr = mean(rec), dev = sd(before) || 1;
    if (kind === "steady") {
      if (mb < (lg === "nfl" ? (COMBO.nfl[s] || /Y$/.test(s) ? 30 : 2) : s === "MIN" ? 15 : 3)) continue;
      const all = sd(vals) / mean(vals);
      out.push({ p, score: -all, a: mean(vals), b: all, vals });
      continue;
    }
    if (mb < 1 && mr < 1) continue;
    const z = /^min/.test(kind) ? mr - mb : (mr - mb) / Math.max(dev, 0.5);   // playing time ranks by the plain change
    out.push({ p, score: kind === "hot" || kind === "minUp" ? z : -z, a: mr, b: mb, vals });
  }
  return out.sort((x, y) => y.score - x.score).slice(0, 40);
}

// Rows for the Slate page: every posted line, or the book's last line where none is posted yet.
function slateRows(lg) {
  const d = DB[lg], rows = [];
  const newest = d.G[d.G.length - 1].day;
  for (const u of d.meta.upcoming) {
    const add = (p, stat, line, from, price) => {
      if (!p || !p.e.length) return;
      const team = p.t, home = u.home === team, opp = home ? u.away : u.home;
      if (u.home !== team && u.away !== team) return;
      const vals = p.e.map(e => sv(lg, e, stat));
      const t = n => tally(vals.slice(-n), line);
      const vo = p.e.filter(e => e.opp === opp).map(e => sv(lg, e, stat));
      const ha = p.e.filter(e => e.home === home).map(e => sv(lg, e, stat));
      rows.push({ u, p, stat, line, from, price, opp, home, l5: t(5), l10: t(10), all: tally(vals, line), vo: tally(vo, line), ha: tally(ha, line), avg10: mean(vals.slice(-10)), st: streak(vals, line), last: vals[vals.length - 1], w: weight(p) });
    };
    if (u.lines.length) {
      for (const l of u.lines) add(d.byName[l[0]], l[2], l[3], "posted", l[4]);
    } else {
      for (const team of [u.away, u.home]) for (const name in d.roster[team] || {}) {
        const p = d.byName[name];
        if (p.t !== team || newest - p.e[p.e.length - 1].day > (lg === "nfl" ? 16 : 7)) continue;
        if (lg === "nhl") {
          if (avgMin(p) < 14) continue;
          for (const stat of ["SOG", "PTS"]) add(p, stat, half(median(p.e.slice(-20).map(e => sv(lg, e, stat))) || 0.5), "middle");
        } else for (const stat of STAT_LIST[lg]) {
          const b = lastBookLine(p, stat, lg === "nfl" ? 16 : 10);
          if (b) add(p, stat, b.line, "last");
        }
      }
    }
  }
  return rows;
}
