// Reads the bets out of a bet slip's text. The text comes from the phone itself (phone/own.js), and whoever placed the bets checks the
// result before anything is saved. Sportsbooks lay slips out differently, so this works from what stands near what, not from one layout.
const plain = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/['’.`]/g, "").replace(/[^a-z0-9+@&/-]+/g, " ").trim();
const nameOf = s => plain(s).replace(/-/g, " ").replace(/ (jr|sr|ii|iii|iv|v)$/, "");

// The words books use for each stat, longest first where one holds another. `f` is football, `b` basketball.
const COMBO = "(?:\\+|&|and|,|/)";
const f = [["RR", `rush(?:ing)?(?: yards| yds)? ?${COMBO} ?rec(?:eiving)?(?: yards| yds)?`], ["PR", `pass(?:ing)?(?: yards| yds)? ?${COMBO} ?rush(?:ing)?(?: yards| yds)?`], ["LONGREC", "longest rec(?:eption)?"], ["LONGRUSH", "longest rush"], ["PASSTD", "pass(?:ing)? (?:touchdowns?|tds?)"], ["TD", "any ?time (?:touchdown|td)|touchdown scorer|to score a (?:touchdown|td)|(?:touchdowns?|tds?)\\b"], ["CMP", "pass(?:ing)? completions|completions"], ["ATT", "pass(?:ing)? attempts"], ["INT", "interceptions?(?: thrown)?"], ["PASSY", "pass(?:ing)? (?:yards|yds)"], ["RUSH", "rush(?:ing)? attempts|carries"], ["RUSHY", "rush(?:ing)? (?:yards|yds)"], ["RECY", "rec(?:eiving|eption)? (?:yards|yds)"], ["REC", "receptions|total receptions"], ["KPTS", "kicking points"], ["FGM", "field goals?(?: made)?"]];
const b = [["PRA", `p(?:oin)?ts ?${COMBO} ?reb(?:ound)?s? ?${COMBO} ?as(?:sis)?ts?|pts reb ast|points rebounds assists|\\bpra\\b`], ["P+R", `p(?:oin)?ts ?${COMBO} ?reb(?:ound)?s?`], ["P+A", `p(?:oin)?ts ?${COMBO} ?as(?:sis)?ts?`], ["R+A", `reb(?:ound)?s? ?${COMBO} ?as(?:sis)?ts?`], ["S+B", `(?:steals ?${COMBO} ?blocks|blocks ?${COMBO} ?steals)`], ["3PM", "threes(?: made)?|made threes|3 ?-? ?p(?:oin)?t(?:er)?s?(?: field goals)?(?: made)?|three pointers?(?: made)?"], ["PTS", "points?\\b|\\bpts\\b"], ["REB", "rebounds?|\\brebs?\\b"], ["AST", "assists?|\\basts?\\b"], ["STL", "steals?"], ["BLK", "blocks?"], ["TOV", "turnovers?"]];
const WORDS = Object.fromEntries([["f", f], ["b", b]].map(([k, list]) => [k, list.map(([s, r]) => [s, new RegExp(r)])]));
const kind = lg => lg === "nfl" || lg === "cfb" ? "f" : "b";
const statIn = (line, lg) => WORDS[kind(lg)].find(([, r]) => r.test(line))?.[0] || null;
// "Over 24.5", "o24.5" or "25+". Odds such as +450 are not a line.
function numberIn(line) {
  let m = line.match(/\b(over|under|o|u) ?(\d{1,3}(?:\.\d)?)\b(?! ?\+)/);
  if (m) return { over: m[1][0] === "o", line: Number(m[2]) };
  m = line.match(/(?:^|[^\d+.-])(\d{1,3}) ?\+(?!\d)/);
  return m ? { over: true, line: Number(m[1]) - .5 } : null;
}
// plain() drops the point in 24.5, so numbers are read from this form instead.
const numeric = s => String(s ?? "").toLowerCase().replace(/[−–—]/g, "-").replace(/(\d)[,·](\d)(?!\d)/g, "$1.$2").replace(/\s+/g, " ").trim();

function apart(a, c, most) { // edits between two words, or more than `most`
  if (Math.abs(a.length - c.length) > most) return most + 1;
  let row = Array.from({ length: c.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) { const next = [i]; for (let j = 1; j <= c.length; j++) next[j] = Math.min(next[j - 1] + 1, row[j] + 1, row[j - 1] + (a[i - 1] !== c[j - 1])); row = next; }
  return row[c.length];
}
const alike = s => s.replace(/rn/g, "m").replace(/l/g, "i"); // letters a screenshot reader mixes up
// The player a line names, allowing for a letter or two misread in a long name.
function playerIn(line, players) {
  const words = nameOf(line).replace(/[^a-z ]+/g, " ").split(/\s+/).filter(Boolean), text = ` ${words.join(" ")} `;
  let best = players.filter(p => text.includes(` ${p.plain} `)).sort((x, y) => y.plain.length - x.plain.length)[0];
  if (best) return best;
  const short = text.match(/ ([a-z]) ([a-z-]{3,}) /), few = short ? players.filter(p => p.plain[0] === short[1] && p.plain.endsWith(" " + short[2])) : [];
  if (few.length === 1) return few[0];
  let near = 3;
  for (const p of players) { const n = p.plain.split(" ").length, allow = p.plain.length >= 14 ? 2 : p.plain.length >= 8 ? 1 : 0; for (let i = 0; allow && i + n <= words.length; i++) { const d = apart(alike(words.slice(i, i + n).join(" ")), alike(p.plain), allow); if (d <= allow && d < near) { near = d; best = p; } } }
  return best || null;
}
const isMatchup = line => /(?:^|\s)(?:@|vs?|at)(?:\s|$)/.test(line);
const said = (line, team, names) => names.some(n => n && ` ${line} `.includes(` ${n} `));

// games: [{ id, lg, start, away: { id, abbr, name, full }, home }]
export function gamesNamed(text, games) {
  const lines = String(text).split(/\n+/).map(l => ({ p: plain(l), raw: l })), score = new Map();
  for (const g of games) for (const { p, raw } of lines) {
    const hit = [g.away, g.home].filter(t => said(p, t, [plain(t.full), plain(t.name)]) || isMatchup(p) && new RegExp(`(?:^|[^A-Za-z])${t.abbr}(?:[^A-Za-z]|$)`).test(raw)).length;
    if (hit) score.set(g, Math.max(score.get(g) || 0, hit));
  }
  const both = [...score].filter(([, n]) => n === 2).map(([g]) => g);
  // A nickname such as Kings or Panthers can mean two leagues, so games named in full win when there are any.
  return [...both, ...[...score.keys()].filter(g => !both.includes(g) && !both.some(o => [o.away, o.home].some(t => [g.away, g.home].some(u => u.name === t.name))))];
}

// players: [{ id, name, lg, team, game }]. Gives { legs, unread }, where `unread` lines looked like bets but found no player or team.
export function readSlip(text, games, players) {
  const lines = String(text).split(/\n+/).filter(l => l.trim()).map(l => ({ raw: l.trim(), p: plain(l), n: numeric(l) })), roster = players.map(p => ({ ...p, plain: nameOf(p.name) })), legs = [];
  const at = [], used = new Set();
  lines.forEach((l, i) => { const p = playerIn(l.raw, roster); if (p && !(isMatchup(l.p) && !numberIn(l.n))) at.push({ i, p }); });
  // Numbers and stats stand either above or below their player, the same way through a whole slip. The way that fits most of it is taken.
  const look = (k, way, find) => { const { i } = at[k], own = find(i); if (own != null) return { i, v: own }; const end = way < 0 ? (at[k - 1]?.i ?? -1) : (at[k + 1]?.i ?? lines.length); for (let j = i + way; way < 0 ? j > end : j < end; j += way) { if (Math.abs(j - i) > 4) break; const v = find(j); if (v != null) return { i: j, v }; } return null; };
  let best = null;
  for (const wn of [1, -1]) for (const ws of [1, -1]) {
    const found = at.map((a, k) => ({ a, n: look(k, wn, i => numberIn(lines[i].n)), s: look(k, ws, i => statIn(lines[i].p.replace(/ \+ /g, "+"), a.p.lg) || statIn(lines[i].p, a.p.lg)) }));
    const cost = found.reduce((c, x) => c + (x.s ? Math.abs(x.s.i - x.a.i) : 20) + (x.n ? Math.abs(x.n.i - x.a.i) : x.s?.v === "TD" ? 1 : 20), 0);
    if (!best || cost < best.cost) best = { cost, found };
  }
  for (const { a, n, s } of best?.found || []) {
    used.add(a.i); if (n) used.add(n.i); if (s) used.add(s.i);
    if (!s || !n && s.v !== "TD") { legs.push({ ...pick(a.p), bet: null }); continue; }
    legs.push({ ...pick(a.p), bet: { m: "prop", stat: s.v, line: n ? n.v.line : .5, over: n ? n.v.over : true } });
  }
  const near = (i, find) => { for (const j of [i, i + 1, i - 1, i + 2, i - 2]) if (lines[j] && !used.has(j) && find(lines[j])) return j; return -1; }, named = gamesNamed(text, games);
  lines.forEach((l, i) => {
    if (used.has(i)) return;
    const total = numberIn(l.n);
    if (total && total.line >= 5 && near(i, x => /\btotal\b/.test(x.p)) >= 0 || total && total.line >= 100) {
      const g = named.map(g => [g, Math.min(...lines.map((x, j) => gamesNamed(x.raw, [g]).length ? Math.abs(j - i) : 99))]).sort((x, y) => x[1] - y[1])[0]?.[0];
      if (g) { legs.push({ lg: g.lg, game: g, team: g.home, bet: { m: "total", ...total } }); used.add(i); }
      return;
    }
    if (isMatchup(l.p)) return;
    for (const g of named) for (const t of [g.away, g.home]) {
      if (used.has(i) || !said(l.p, t, [plain(t.full), plain(t.name), plain(`${t.abbr} ${t.name}`)])) continue;
      const spread = l.n.match(/(?:^|\s)([+-]\d{1,2}(?:\.\d)?)(?!\d|\.\d)/), ml = near(i, x => /money ?line|\bml\b|to win\b/.test(x.p)), apartFrom = near(i, x => /spread|handicap|puck line/.test(x.p)), beside = !spread && apartFrom >= 0 && [i + 1, i - 1].map(j => lines[j]?.n.match(/^([+-]\d{1,2}(?:\.\d)?)(?!\d)/)).find(Boolean);
      const bet = spread || beside ? { m: "spread", line: Number((spread || beside)[1]) } : ml >= 0 ? { m: "ml" } : null;
      if (bet) { legs.push({ lg: g.lg, game: g, team: t, bet }); used.add(i); }
    }
  });
  const key = x => JSON.stringify([x.player?.id, x.team.id, x.bet]), seen = new Set();
  const unread = lines.filter((l, i) => !used.has(i) && numberIn(l.n)).map(l => l.raw);
  return { legs: legs.filter(x => !seen.has(key(x)) && seen.add(key(x))), unread };
}
const pick = p => ({ lg: p.lg, game: p.game, team: p.team, player: { id: p.id, name: p.name } });
