// Player Props tab. Uses the site's helpers from index.html and PropModel from props-model.js.
// NFL projections come from the simulator's files in data/sim. A game without a usable file gets PropModel's own projection.
// researchRoot is set in index.html, which lists this tab among the parts of Research.
const M = PropModel;
const pp = { tab: "board", lg: "", game: "all", stat: "all", side: "any", sort: "gap", book: true, q: "", limit: 40, detail: null, span: "all", games: 10, pos: "", saved: { games: {} }, injuries: {}, report: null, archive: {}, index: new Map(), rows: null, ready: false, custom: new Map(), filters: false, open: new Map(), live: new Map(), liveOff: false, sims: new Map(), simIndex: null, simRecord: null, simReady: false, simAt: 0 };
const statName = (lg, s) => ({ PTS: "Points", REB: "Rebounds", AST: "Assists", "3PM": "Threes", STL: "Steals", BLK: "Blocks", PRA: "Pts + Reb + Ast", "P+R": "Pts + Reb", "P+A": "Pts + Ast", "R+A": "Reb + Ast", PASSY: "Passing yards", CMP: "Completions", ATT: "Pass attempts", PASSTD: "Passing TDs", RUSHY: "Rushing yards", RUSH: "Carries", RECY: "Receiving yards", REC: "Receptions" })[s] || s;
const chance = v => Odds.text(v), likely = v => Odds.pct(v).replace("<", "&lt;");
const shortStat = (lg, s) => ({ PASSY: "Pass yds", RUSHY: "Rush yds", RECY: "Rec yds", ATT: "Pass atts", PASSTD: "Pass TDs", PRA: "P+R+A" })[s] || statName(lg, s);
const pct = v => v == null || !Number.isFinite(v) ? "—" : Math.round(v * 100) + "%", odds = Odds.show;
const esc = escapeHtml;
const spreadOf = g => { const o = g?.odds, m = String(o?.details || "").match(/^(\S+) ([+-]?\d+(?:\.\d+)?)$/); if (!(o?.ou > 0)) return null; if (/^(EVEN|PK)/i.test(o.details || "")) return { total: o.ou, homeBy: 0 }; return m && Math.abs(m[2]) < 60 ? { total: o.ou, homeBy: m[1] === g.home.abbr ? -m[2] : +m[2] } : null; };
const clockText = iso => { const f = formatWallClock(iso, "auto"); return f.dateStr.replace(/, \d{4}$/, "") + ", " + f.short + " " + f.tz; };

// The board's sort and filters travel in the address, so a view can be shared: #props?lg=nba&stat=PTS&sort=l10
const FILTERS = { lg: "", stat: "all", game: "all", side: "any", sort: "gap", q: "" };
const propsFilters = () => { const q = new URLSearchParams(Object.entries(FILTERS).filter(([k, d]) => String(pp[k]) !== d).map(([k]) => [k, pp[k]])); if (!pp.book) q.set("book", "0"); return q.toString(); };
function propsState() { return { tab: pp.tab, lg: pp.lg, detail: pp.detail, filters: propsFilters() }; }
function propsHash() { const d = pp.detail, q = propsFilters(); return d ? "#props/" + [d.lg, d.game, d.team, d.name, d.stat].map(encodeURIComponent).join("/") : pp.tab === "board" ? "#props" + (q ? "?" + q : "") : "#props/" + pp.tab; }
function readPropsHash(hash) {
  const cut = hash.indexOf("?");
  if (cut >= 0) return { ...readPropsHash(hash.slice(0, cut)), filters: hash.slice(cut + 1) };
  const p = hash.split("/").slice(1).map(v => { try { return decodeURIComponent(v); } catch { return ""; } });
  if (p.length >= 5 && M.STATS[p[0]]?.includes(p[4])) return { tab: "board", lg: p[0], detail: { lg: p[0], game: p[1], team: p[2], name: p[3], stat: p[4] } };
  return { tab: ["matchups", "injuries", "record"].includes(p[0]) ? p[0] : "board" };
}
function propGames(lg) {
  const now = Date.now(), days = lg === "nfl" ? 8 : 3;
  return pfSchedule(lg).filter(g => g.statusName === "STATUS_SCHEDULED" && Date.parse(g.startUtc) > now && Date.parse(g.startUtc) < now + days * 864e5).sort((a, b) => Date.parse(a.startUtc) - Date.parse(b.startUtc));
}
function modelIndex(lg) {
  if (!pp.index.has(lg)) {
    const positions = {};
    if (lg === "nba") {
      for (const r of Object.values(EMBEDDED_DATA.nbaRosters || {})) for (const p of r) positions[p.name] = p.pos;
      for (const g of Object.values(EMBEDDED_DATA.nbaLineups || {})) for (const r of Object.values(g)) for (const [n, p] of r) positions[n] ??= p;
    }
    const ix = new M.Index(lg, positions);
    ix.games = new Map();
    for (const g of pfSchedule(lg).filter(g => g.statusName === "STATUS_FINAL" && EMBEDDED_DATA.teamLines?.[g.id]).sort((a, b) => a.startUtc.localeCompare(b.startUtc))) { ix.add(g, EMBEDDED_DATA.teamLines[g.id], EMBEDDED_DATA.splits[g.id], spreadOf(g) || {}); ix.games.set(String(g.id), g); }
    pp.index.set(lg, ix);
  }
  return pp.index.get(lg);
}
const hurtList = (lg, team) => (pp.injuries[lg] || []).filter(i => i.team === team && i.status !== "Active");
const isOut = i => /^(out|doubtful|injured reserve|suspension|suspended|physically unable)/i.test(i.status);
function bookFor(lg, game, team, name, stat) {
  const key = pfNormalize(name), list = pp.live.get(game) || pp.saved.games?.[game]?.lines || [];
  const found = list.find(l => l.team === team && l.stat === stat && pfNormalize(l.name) === key) || null, file = found && simFor(lg, game);
  // A simulation reads DraftKings itself, so its line can be newer than the saved one.
  const line = file && M.simPlayer(file, file.meta.home.abbr === team, name)?.player?.stats[stat]?.line;
  return line && Date.parse(line.at) > (pp.live.get(game)?.at || Date.parse(pp.saved.updated)) ? { ...found, line: line.value, over: line.price?.[0] ?? null, under: line.price?.[1] ?? null } : found;
}
const simFor = (lg, id) => { const f = lg === "nfl" ? pp.sims.get(String(id)) : null; return f && M.simUsable(f) ? f : null; };
// The simulator's projection when it has this player, else the older model's. Null when neither has one.
function projection(lg, g, home, name, stat, listed, old) {
  const file = simFor(lg, g.id), found = file && M.simPlayer(file, home, name);
  if (!found) return !file || listed ? old() : null;
  const p = found.player ? M.simProject(file, found.player, stat) : null;
  return p && (listed || p.mean >= M.FLOOR[stat]) ? p : null;
}
// On its own the simulator was nearly certain about a line DraftKings set. In the 2026 replay those 83 props went its way only
// about half the time, so they usually mean news it doesn't have.
const farFromBook = r => { const l = r.p?.dist?.line; return l?.raw != null && l.value === r.own && Math.abs(l.raw - .5) >= .35; };
// DraftKings changed the line after the simulation ran. The simulation was pulled toward the old one, so our chance is less sure.
const lineMoved = r => r.p?.dist?.line != null && r.own !== null && r.own !== r.p.dist.line.value;
const chanceOver = (lg, stat, p, line) => p.dist ? M.simOver(p.dist, line) : M.over(lg, stat, p.mean, line);
const median = v => { const s = [...v].sort((a, b) => a - b); return Math.floor(s[s.length >> 1]) + .5; };
// Everything the tab knows about one player, stat and upcoming game.
function propRow(lg, g, home, name, stat, typed = false) {
  const ix = modelIndex(lg), t = home ? g.home : g.away, o = home ? g.away : g.home, log = ix.log(name, t.abbr);
  if (log.length < 5) return null;
  const hurt = hurtList(lg, t.abbr), info = spreadOf(g), book = bookFor(lg, String(g.id), t.abbr, name, stat), values = log.map(e => M.value(e.line, stat)).reverse();
  const id = [g.id, t.abbr, name, stat].join("|"), own = book && book.line !== null ? book.line : null, line = (typed ? pp.custom.get(id) : null) ?? own ?? median(values);
  const p = projection(lg, g, home, name, stat, own !== null, () => ix.project({ name, team: t.abbr, opp: o.abbr, home, at: Date.parse(g.startUtc), stat, out: hurt.filter(isOut).map(i => i.name), implied: info ? (info.total + (home ? 1 : -1) * info.homeBy) / 2 : null }));
  const model = p ? chanceOver(lg, stat, p, line) : null, market = own !== null && line === own ? M.fair(book.over, book.under) : null, rate = n => { const v = values.slice(0, n); return v.filter(x => x > line).length / v.length; };
  return { id, lg, g, home, team: t.abbr, opp: o.abbr, name, stat, log, values, line, own, book, p, model, market, gap: model === null || market === null ? null : model - market, lean: model === null ? null : model - (market ?? .5), l5: rate(5), l10: rate(10), l20: rate(20), all: rate(999), avg: values.reduce((a, b) => a + b, 0) / values.length, status: hurt.find(i => pfNormalize(i.name) === pfNormalize(name)) };
}
function boardRows() {
  if (pp.rows) return pp.rows;
  const { lg } = pp, ix = modelIndex(lg), dir = pfDirectory(lg), rows = [], seen = new Set(), stats = pp.stat === "all" ? M.STATS[lg] : [pp.stat];
  for (const g of propGames(lg)) for (const home of [false, true]) {
    const t = home ? g.home : g.away;
    if (pp.game !== "all" ? pp.game !== String(g.id) : seen.has(t.abbr)) continue;
    seen.add(t.abbr);
    const names = new Set((ix.teams.get(t.abbr) || []).slice(-3).flatMap(r => [...r.names])), out = new Set(hurtList(lg, t.abbr).filter(isOut).map(i => pfNormalize(i.name)));
    for (const name of names) {
      if (dir[name] && !dir[name].includes(t.abbr) || out.has(pfNormalize(name))) continue;
      for (const stat of stats) { const r = propRow(lg, g, home, name, stat); if (r && (r.own !== null || r.p)) rows.push(r); }
    }
  }
  return pp.rows = rows;
}
function shownRows() {
  const all = boardRows(), lined = all.some(r => r.own !== null), q = pfNormalize(pp.q);
  let rows = all.filter(r => (!pp.book || !lined || r.own !== null) && (!q || pfNormalize(r.name).includes(q) || pfNormalize(r.team) === q) && (pp.side === "any" || r.lean !== null && (pp.side === "over") === r.lean > 0));
  const strength = r => r.lean === null ? -1 : Math.abs(r.lean) + (r.gap === null ? 0 : 1), dir = pp.side === "under" ? -1 : 1;
  const by = { gap: r => -strength(r), l10: r => -dir * r.l10, l5: r => -dir * r.l5, all: r => -dir * r.all, avg: r => -r.avg }[pp.sort];
  return { rows: rows.sort((a, b) => by(a) - by(b) || b.avg - a.avg), lined, total: all.length };
}
const heat = v => v == null ? "" : v >= .7 ? "hot" : v <= .3 ? "cold" : "";
const options = (list, value) => list.map(([v, l]) => `<option value="${esc(String(v))}" ${String(v) === String(value) ? "selected" : ""}>${esc(l)}</option>`).join("");
const when = g => pfDate.format(new Date(g.startUtc));
const changedFilters = () => [pp.game !== "all", pp.side !== "any", pp.sort !== "gap", !pp.book].filter(Boolean).length;
const isOpen = key => pp.open.get(key) ?? !matchMedia("(max-width:760px)").matches;
const fold = (key, title, body) => `<details data-fold="${key}" ${isOpen(key) ? "open" : ""}><summary>${title}</summary>${body}</details>`;
// What the biggest differences have actually done, from the saved scorecard.
function bigGapNote() {
  const b = pp.report?.leagues?.[pp.lg]?.book?.byGap?.at(-1);
  return b && b[1] >= 200 ? `When we've differed from DraftKings by 12% or more, our side has won ${pct(b[2] / b[1])} of the time, and you need about 52% to break even.` : "Big differences often mean news, so check injuries.";
}
function freshness() {
  const live = Math.max(0, ...[...pp.live.values()].map(l => l.at || 0)), at = live ? new Date(live).toISOString() : pp.saved.updated;
  return at ? `DraftKings via ESPN, ${live ? "checked" : "saved"} ${clockText(at).replace(/ [A-Z]{2,4}$/, "")}.` : "No DraftKings lines are saved yet.";
}
const simWaiting = () => (pp.detail?.lg || pp.lg) === "nfl" && !pp.simReady, SIM_WAIT = `<p class="ppNote" role="status">Loading simulated games…</p>`;
// Where the NFL projections on the board came from.
function simNote(rows) {
  if (pp.lg !== "nfl") return "";
  const games = [...new Map(rows.map(r => [r.g.id, simFor("nfl", r.g.id)])).values()], done = games.filter(Boolean), old = rows.some(r => r.p && !r.p.dist);
  if (!done.length) return rows.length ? " No simulated games are ready, so projections come from season averages." : "";
  const first = done.map(f => f.meta.as_of).sort()[0], sims = [Math.min(...done.map(f => f.meta.sims)), Math.max(...done.map(f => f.meta.sims))].map(n => n.toLocaleString());
  return ` Projections come from ${sims[0] === sims[1] ? sims[0] : sims.join(" to ")} simulations of each game, ${done.length > 1 ? "the oldest " : ""}run ${esc(clockText(first))}.${old ? " Players marked “season average” weren't simulated." : ""}`;
}
function boardHtml() {
  const { lg } = pp, games = propGames(lg), { rows, lined, total } = shownRows(), shown = rows.slice(0, pp.limit);
  const priced = rows.some(r => r.market !== null), n = changedFilters(), pick = (key, label, list, value) => `<label${["game", "side", "sort"].includes(key) ? ' class="extra"' : ""}>${label}<select data-pp="${key}">${options(list, value)}</select></label>`;
  const filters = `<div class="ppFind"><label class="find">Find<input data-pp="q" type="search" placeholder="Player or team" value="${esc(pp.q)}"></label><button type="button" class="ppMoreFilters plain" data-filters aria-expanded="${pp.filters}">Filters${n ? ` (${n})` : ""}</button></div><div class="ppFilters board ${pp.filters ? "open" : ""}"><h2 class="sheetOnly">Filters</h2>${pick("lg", "League", [["nba", "NBA"], ["nfl", "NFL"]], lg)}${pick("stat", "Stat", [["all", "All stats"], ...M.STATS[lg].map(s => [s, statName(lg, s)])], pp.stat)}${pick("game", "Game", [["all", "Next games"], ...games.map(g => [g.id, g.away.abbr + " @ " + g.home.abbr + ", " + when(g)])], pp.game)}${pick("side", "Side", [["any", "Over or under"], ["over", "Over"], ["under", "Under"]], pp.side)}${pick("sort", "Sort by", [["gap", priced ? "Edge" : "Our price"], ["l10", "Last 10"], ["l5", "Last 5"], ["all", "Season"], ["avg", "Average"]], pp.sort)}
  <label class="ppCheck extra"><input type="checkbox" data-pp="book" ${pp.book ? "checked" : ""} ${lined ? "" : "disabled"}> Only players with a DraftKings line</label><button type="button" class="primary sheetOnly" data-filters>Show ${rows.length} ${rows.length === 1 ? "line" : "lines"}</button></div>`;
  if (simWaiting()) return filters + SIM_WAIT;
  if (!games.length) return filters + `<p class="ppNote">No upcoming ${lg.toUpperCase()} games in the schedule right now.</p>`;
  return filters + `<p class="ppNote tight">${freshness()} ${!lined ? "Until lines are posted, each player is compared with his own middle result." : pp.sort !== "gap" ? "" : !priced ? "No DraftKings prices here, so these are ranked by our chance." : bigGapNote()}${simNote(rows)}</p>` + (rows.length ? `<div class="ppList"><div class="ppRow ppHead" aria-hidden="true"><span>Player and line</span><span>Book</span><span>Fair</span><span class="ppHits"><span>Edge</span><span>Proj.</span><span>Last 5</span><span>Last 10</span><span>Season</span></span></div>${shown.map(r => {
    const over = r.lean === null ? r.l10 >= .5 : r.lean > 0, side = v => v == null ? null : over ? v : 1 - v, word = over ? "Over" : "Under", flag = newsFlag(r), ours = side(r.model), price = r.own !== null && r.line === r.own ? over ? r.book.over : r.book.under : null;
    const label = `${r.name}, ${word.toLowerCase()} ${r.line} ${statName(lg, r.stat)}, projection ${r.p ? r.p.mean.toFixed(1) : "none"}, our fair price ${chance(ours)}, ${price == null ? "no DraftKings price" : "DraftKings " + odds(price)}, hit in ${pct(side(r.l10))} of last 10${r.status ? ", " + r.status.status : ""}${flag ? ", " + flag : ""}`;
    const rate = (n, v) => `<span class="${heat(side(v))}"><small>${n}</small>${pct(side(v))}</span>`;
    return `<button type="button" class="ppRow" data-open="${esc(r.id)}" aria-label="${esc(label)}"><span><strong>${esc(r.name)}</strong><b class="ppLineName">${word} ${r.line} ${esc(shortStat(lg, r.stat))}</b><small>${esc(r.team)} ${r.home ? "vs" : "@"} ${esc(r.opp)}${r.own === null ? ", no line" : ""}${pp.sims.size && lg === "nfl" && r.p && !r.p.dist ? ", season average" : ""}${lineMoved(r) ? `, was ${r.p.dist.line.value}` : ""}${ours == null ? "" : `. Needs ${odds(Odds.need(ours))} or better`}</small>${r.status || flag ? `<em class="flag">${esc(r.status ? r.status.status : flag)}</em>` : ""}</span><span class="ppNum"><b>${odds(price)}</b></span><span class="ppNum">${Odds.html(ours)}</span><span class="ppHits"><span><small>Edge</small>${r.gap === null ? "—" : "+" + Math.round(Math.abs(r.gap) * 100) + "%"}</span><span><small>Proj.</small>${r.p ? r.p.mean.toFixed(1) : "—"}</span>${rate("Last 5", r.l5)}${rate("Last 10", r.l10)}${rate("Season", r.all)}</span></button>`;
  }).join("")}${rows.length > shown.length ? `<button type="button" class="ppMore" data-more>Show more (${rows.length - shown.length})</button>` : ""}</div>` : `<p class="ppNote">${total ? "No players match those filters." : "Not enough saved games yet."}</p>`)
  + `<p class="ppNote"><b>Fair</b> is the price at which our chance breaks even. <b>Needs</b> adds a ${Math.round(Odds.CUSHION * 100)}% cushion, because our chance can be wrong. <b>Edge</b> is our chance less the one in DraftKings' prices after taking out its cut.${rows.some(r => r.own !== null && r.market === null) ? " Some lines come without prices, so there's nothing to compare." : ""}</p>`;
}
// The model's own warning about a line. A version of the model with roleChange gets its wording.
function newsFlag(r) {
  if (r.shift ?? (M.roleChange && r.own !== null && r.line === r.own && M.roleChange(r.model, r.gap))) return "Role may have changed";
  return r.gap !== null && Math.abs(r.gap) >= .12 || farFromBook(r) ? "Check news" : "";
}
// Our price for one player's current lines, for the player page. Null when a line has moved or there is nothing to go on.
async function fairLines(lg, g, team, name, lines) {
  if (!pp.ready || !historyLoaded) await (pp.loading ??= loadPropsData());
  if (lg === "nfl" && !pp.sims.has(String(g.id))) { const file = await simGame(g.id).catch(() => null); if (file && M.simUsable(file)) pp.sims.set(String(g.id), file); }
  const out = {};
  for (const l of lines) {
    const r = propRow(lg, g, g.home.abbr === team, name, l.stat);
    if (!r || r.model === null || r.own !== l.line) continue;
    const over = r.lean > 0;
    out[l.stat] = { side: over ? "Over" : "Under", chance: over ? r.model : 1 - r.model, book: over ? r.book.over : r.book.under, check: newsFlag(r) };
  }
  return Object.keys(out).length ? out : null;
}
function splitRow(name, list, r, extra = "") {
  if (!list.length) return "";
  const v = list.map(x => x.v), hits = v.filter(x => x > r.line).length;
  return `<tr><th>${name}</th><td>${hits} of ${v.length}</td><td class="${v.length >= 5 ? heat(hits / v.length) : ""}">${pct(hits / v.length)}</td><td>${(v.reduce((a, b) => a + b, 0) / v.length).toFixed(1)}</td></tr>${extra}`;
}
function withWithout(r) {
  const ix = modelIndex(r.lg), team = (ix.teams.get(r.team) || []).slice(), log = new Map(r.log.filter(e => e.team === r.team).map(e => [e.id, M.value(e.line, r.stat)])), games = team.filter(t => log.has(t.id));
  const count = new Map(); for (const t of team) for (const n of t.names) count.set(n, (count.get(n) || 0) + 1);
  const minutes = new Map(); if (r.lg === "nba") for (const t of team) for (const [n, m] of t.minutes) minutes.set(n, (minutes.get(n) || 0) + m);
  const out = new Set(hurtList(r.lg, r.team).filter(isOut).map(i => pfNormalize(i.name))), avg = l => l.reduce((a, t) => a + log.get(t.id), 0) / l.length, need = r.lg === "nba" ? 3 : 2, rows = [];
  for (const [n, c] of count) {
    if (n === r.name || c < 5 || r.lg === "nba" && minutes.get(n) / c < 18) continue;
    const joined = team.findIndex(t => t.names.has(n)), off = games.filter(t => !t.names.has(n) && team.indexOf(t) > joined), on = games.filter(t => t.names.has(n));
    if (off.length >= need && on.length >= need) rows.push({ n, off: off.length, without: avg(off), on: avg(on), out: out.has(pfNormalize(n)) });
  }
  return rows.sort((a, b) => b.out - a.out || Math.abs(b.without - b.on) - Math.abs(a.without - a.on)).slice(0, 6);
}
const simListed = id => pp.simIndex?.games.find(x => String(x.espn) === String(id));
// What went into one player's simulated numbers.
function simDetail(r, home) {
  const { player, dist, sim } = r.p, share = player.snap_share, whole = v => Math.round(v * 100) + "%", line = dist.line?.value, notes = [];
  if (share) notes.push(`Expected to play ${whole(share.projected)} of his team's snaps${share.recent == null ? "" : `, against ${whole(share.recent)} lately`}.`);
  if (player.reasons?.length) notes.push(player.reasons.map(esc).join(". ") + ".");
  if (player.p_play < .95) notes.push(`He plays in ${likely(player.p_play)} of the simulations, and these numbers count only those.`);
  if (lineMoved(r)) notes.push(`DraftKings had ${line} when we ran this and has ${r.own} now, so trust our chance less until the next run.`);
  const out = (sim.out || []).filter(p => p.team === (home ? "home" : "away"));
  if (out.length) notes.push(`Out or doubtful: ${out.map(p => esc(p.name)).join(", ")}.`.replace("..", "."));
  return `<p class="ppNote">Middle half of results: ${dist.q[1]} to ${dist.q[3]}.</p>` + notes.map(n => `<p class="ppNote">${n}</p>`).join("");
}
function detailHtml() {
  const d = pp.detail, g = pfSchedule(d.lg).find(g => String(g.id) === d.game);
  const back = `<button type="button" class="ppBack" data-back>← All props</button>`;
  if (!g) return back + `<p class="ppNote">That game isn't in the schedule anymore.</p>`;
  if (simWaiting()) return back + SIM_WAIT;
  const home = g.home.abbr === d.team, r = propRow(d.lg, g, home, d.name, d.stat, true), { lg } = d;
  if (!r) return back + `<p class="ppNote">There aren't enough saved games for ${esc(d.name)} yet.</p>`;
  const sim = r.p?.dist ? r.p : null, even = sim && r.lean !== null && Math.abs(r.lean) < .03 && r.market === null;
  const ix = modelIndex(lg), started = startedGame(g), club = home ? g.home : g.away, periods = [["all", "Full game"], ["h1", "1st half"], ["h2", "2nd half"], [1, "Q1"], [2, "Q2"], [3, "Q3"], [4, "Q4"]];
  const full = pp.span === "all", span = full ? "all" : /^\d$/.test(pp.span) ? Number(pp.span) : pp.span;
  const list = [...r.log].reverse().map(e => ({ e, v: full ? M.value(e.line, r.stat) : spanValue({ line: e.line, split: e.split }, r.stat, span) })).filter(x => Number.isFinite(x.v));
  const spanKey = r.id + "|" + pp.span, x = full ? r : { ...r, line: pp.custom.get(spanKey) ?? (list.length ? median(list.map(i => i.v)) : 0) };
  const info = e => { const s = spreadOf(ix.games.get(e.id)); return s ? (e.home ? 1 : -1) * s.homeBy : null; }, at = e => ix.teams.get(e.team)?.findIndex(t => t.id === e.id), rest = e => { const i = at(e), all = ix.teams.get(e.team); return i > 0 ? (e.at - all[i - 1].at) / 864e5 : 9; };
  const vs = list.filter(i => i.e.opp === r.opp), booked = list.map(i => ({ i, l: pp.archive[i.e.id]?.[r.name]?.[r.stat]?.[0] })).filter(b => b.l != null);
  const bars = list.slice(0, pp.games).reverse(), max = Math.max(x.line, ...bars.map(b => b.v), 1), def = ix.defense(r.opp, r.stat), pos = lg === "nba" ? ix.position(r.name) : "", posDef = pos && ix.defense(r.opp, r.stat, pos);
  const rank = p => { const l = [...ix.allowed.keys()].map(t => [t, ix.defense(t, r.stat, p)?.average]).filter(v => v[1] != null).sort((a, b) => b[1] - a[1]); return [l.findIndex(v => v[0] === r.opp) + 1, l.length]; };
  const stats = M.STATS[lg].filter(s => s === r.stat || bookFor(lg, d.game, d.team, d.name, s)?.line != null || r.log.reduce((a, e) => a + M.value(e.line, s), 0) / r.log.length >= M.FLOOR[s]);
  const alts = (r.book?.alts || []).filter(a => r.p && a[0] > 0), ww = withWithout(r), moves = r.book?.moves || [], outs = hurtList(lg, r.team).filter(isOut);
  const over = r.lean === null || r.lean > 0, side = v => v == null ? null : over ? v : 1 - v, word = over ? "over" : "under", close = r.gap !== null && Math.abs(r.gap) < .03;
  const verdict = !full || r.model === null ? "" : `<p class="ppVerdict">${close ? `<b>We're close to DraftKings.</b> We give the ${word} ${chance(side(r.model))}; without its cut, DraftKings is at ${chance(side(r.market))}.` : r.market !== null ? `<b>We like the ${word} ${r.line} more than DraftKings does.</b> We give it ${chance(side(r.model))}; without its cut, DraftKings is at ${chance(side(r.market))}.` : `<b>${even ? `It's close to even at ${r.line}.` : `We lean ${word} ${r.line}.`}</b> We give ${even ? "the " + word : "it"} ${chance(side(r.model))}. ${r.own !== null && r.line !== r.own ? "This isn't DraftKings' line, so there's no price to compare." : "There's no DraftKings price to compare."}`}${r.gap !== null && Math.abs(r.gap) >= .12 ? " <em>Check news:</em> a difference this big often means something we can't see." : farFromBook(r) ? " <em>Check news:</em> on its own our simulation was far from DraftKings' line, which often means something it can't see." : ""}</p>`;
  const place = p => { const [i, n] = rank(p); return i > n / 2 ? (n - i ? ordinal(n - i + 1) + " fewest" : "Fewest") : i > 1 ? ordinal(i) + " most" : "Most"; };
  return `${back}<section class="ppCard ppTop"><div class="nameLine">${nameBadge(r.name, club.color)}<div><h1>${esc(r.name)}</h1><p>${esc(r.team)} ${home ? "vs" : "@"} ${esc(r.opp)} · ${esc(started ? "Started" : whenText(g))}${spreadOf(g) ? ` · <span class="keep">${esc(g.odds.details)}</span>, total ${g.odds.ou}` : ""}</p></div></div>
  ${r.status ? `<p class="ppAlert"><b>${esc(r.status.status)}</b> ${esc(r.status.injury)}</p>` : ""}
  <div class="ppChips" role="group" aria-label="Stat">${stats.map(s => `<button type="button" data-stat="${esc(s)}" aria-pressed="${s === r.stat}">${esc(statName(lg, s))}</button>`).join("")}</div>
  ${verdict}
  <div class="ppBig"><div><small>Line</small><input id="ppLine" type="number" inputmode="decimal" step="0.5" min="0" value="${x.line}" aria-label="Line, type any number"><small>${!full ? "for this period" : r.own === null ? "no DraftKings line" : r.line === r.own ? "DraftKings" : `<button type="button" class="ppReset" data-reset>Reset to ${r.own}</button>`}</small></div><div><small>Projection</small><strong>${full && r.p ? r.p.mean.toFixed(1) : "—"}</strong><small>average ${(full ? r.avg : list.length ? list.reduce((a, i) => a + i.v, 0) / list.length : 0).toFixed(1)}</small></div><div><small>Fair price: ${word}</small><strong>${full ? Odds.html(side(r.model)) : "—"}</strong><small>${full && r.model !== null ? `needs ${odds(Odds.need(side(r.model)))} or better` : "full game only"}</small></div><div><small>DraftKings: ${word}</small><strong>${full && r.line === r.own ? odds(over ? r.book?.over : r.book?.under) : full && r.market !== null ? pct(side(r.market)) : "—"}</strong><small>${!full ? "full game only" : !r.book?.over ? "no prices" : `${r.line === r.own ? "" : "at " + r.own + ": "}O ${odds(r.book.over)} · U ${odds(r.book.under)}`}</small></div></div></section>
  <div class="ppCols"><section class="ppCard ppResults"><div class="ppBar"><h2>Results</h2><div><select data-pd="span" aria-label="Period">${options(periods, pp.span)}</select><select data-pd="games" aria-label="Games shown">${options([[10, "Last 10"], [20, "Last 20"]], pp.games)}</select></div></div><div class="rsBars ${bars.length > 10 ? "tight" : ""}" role="img" aria-label="${esc(`Last ${bars.length}, oldest first: ` + bars.map(b => `${b.v} ${b.e.home ? "vs" : "at"} ${b.e.opp}, ${b.v > x.line ? "over" : "under"}`).join("; "))}">${bars.map(b => `<div class="${b.v > x.line ? "over" : ""}" style="height:${Math.max(1, b.v / max * 82)}%" title="${esc(pfDate.format(new Date(b.e.at)) + " " + (b.e.home ? "vs " : "@ ") + b.e.opp + ": " + b.v)}"><b>${b.v}</b><small>${b.e.home ? "vs" : "@"}<br>${esc(b.e.opp)}</small></div>`).join("")}<hr style="bottom:${x.line / max * 82}%"><i style="bottom:${x.line / max * 82}%">${x.line}</i></div>
  <table class="ppSplits"><thead><tr><th>Over ${x.line}</th><th>Hits</th><th>Rate</th><th>Average</th></tr></thead><tbody>${splitRow("Last 5", list.slice(0, 5), x)}${splitRow("Last 10", list.slice(0, 10), x)}${splitRow("Season", list, x)}${splitRow("vs " + esc(r.opp), vs, x)}</tbody></table>
  ${fold("splits", "More splits", `<table class="ppSplits"><tbody>${splitRow("Last 20", list.length > 10 ? list.slice(0, 20) : [], x)}${splitRow("Home", list.filter(i => i.e.home), x)}${splitRow("Away", list.filter(i => !i.e.home), x)}${splitRow("Favored", list.filter(i => info(i.e) > 0), x)}${splitRow("Underdog", list.filter(i => info(i.e) !== null && info(i.e) < 0), x)}${lg === "nba" ? splitRow("No rest day", list.filter(i => rest(i.e) < 1.6), x) : ""}${full && booked.length >= 3 ? `<tr><th>Against that game's line</th><td>${booked.filter(b => b.i.v > b.l).length} of ${booked.length}</td><td>${pct(booked.filter(b => b.i.v > b.l).length / booked.length)}</td><td></td></tr>` : ""}</tbody></table>`)}<p class="ppNote">Under five games, treat a rate as a hint.</p></section>
  <div class="ppStack">${r.p ? `<section class="ppCard ppHow"><h2>How we got ${r.p.mean.toFixed(1)}</h2><table><tbody>${r.p.steps.map(([n, v], i) => `<tr><th>${esc(n)}</th><td>${i ? (v - r.p.steps[i - 1][1] >= 0 ? "+" : "−") + Math.abs(v - r.p.steps[i - 1][1]).toFixed(1) : v.toFixed(1)}</td></tr>`).join("")}</tbody></table>${r.p.minutes ? `<p class="ppNote">Expected minutes: ${r.p.minutes.toFixed(0)}. Last five: ${r.log.slice(-5).reverse().map(e => Math.round(e.line.MIN)).join(", ")}.</p>` : ""}${sim ? simDetail(r, home) : outs.length ? `<p class="ppNote">Counted as out: ${outs.map(i => esc(i.name)).join(", ").replace(/\.$/, "")}.</p>` : ""}</section>` : ""}
  ${def ? `<section class="ppCard"><h2>${esc(r.opp)} defense</h2><table><tbody><tr><th>${esc(statName(lg, r.stat))} allowed</th><td>${def.average.toFixed(1)} a game</td><td>${place("")} of ${rank("")[1]}</td></tr>${posDef ? `<tr><th>To ${({ G: "guards", F: "forwards", C: "centers" })[pos] || pos}</th><td>${posDef.average.toFixed(1)} a game</td><td>${place(pos)}</td></tr>` : ""}</tbody></table></section>` : ""}
  ${alts.length ? `<section class="ppCard">${fold("alts", "Alternate lines", `<table><thead><tr><th>${esc(statName(lg, r.stat))}</th><th>Book</th><th>Fair</th><th>Break-even</th><th>Season</th></tr></thead><tbody>${alts.map(([n, price]) => { const need = M.implied(price), m = sim ? M.simAtLeast(sim.dist, n) : M.atLeast(lg, r.stat, r.p.mean, n); return `<tr><th>${n}+</th><td>${odds(price)}</td><td>${Odds.html(m)}</td><td>${pct(need)}</td><td>${pct(r.values.filter(v => v >= n).length / r.values.length)}</td></tr>`; }).join("")}</tbody></table><p class="ppNote">Break-even is how often it has to hit for that price to pay off.</p>`)}</section>` : ""}
  ${ww.length ? `<section class="ppCard">${fold("mates", "Without a teammate", `<table><thead><tr><th>Teammate</th><th>Games out</th><th>Without</th><th>With</th></tr></thead><tbody>${ww.map(w => `<tr><th>${esc(w.n)}${w.out ? " <em>out</em>" : ""}</th><td>${w.off}</td><td>${w.without.toFixed(1)}</td><td>${w.on.toFixed(1)}</td></tr>`).join("")}</tbody></table>`)}</section>` : ""}
  ${moves.length ? `<section class="ppCard">${fold("moves", "Line movement", `<table><tbody>${r.book.open != null ? `<tr><th>Opened</th><td>${r.book.open}</td><td></td></tr>` : ""}${[...moves].reverse().slice(0, 6).map(m => `<tr><th>${esc(clockText(m[0]))}</th><td>${m[1]}</td><td>${m[2] ? `O ${odds(m[2])} · U ${odds(m[3])}` : ""}</td></tr>`).join("")}</tbody></table>`)}</section>` : ""}
  <div class="ppLinks">${sim && simListed(d.game) ? `<button type="button" data-sim="${esc("#sim/" + [sim.sim.game, "player", sim.player.id, r.stat].map(encodeURIComponent).join("/"))}">See every result</button>` : ""}<button type="button" data-player>Player page</button><button type="button" data-preview-game>Game preview</button></div></div></div>
  <p class="ppNote">${freshness()} ${sim ? `The projection comes from ${sim.sim.sims.toLocaleString()} simulated games, run ${esc(clockText(sim.sim.as_of))}. It's an estimate` : "Projections use this season's saved games and ESPN's injury list. They're estimates"}, not advice.</p>`;
}
function matchupsHtml() {
  const { lg } = pp, ix = modelIndex(lg), stat = pp.stat === "all" ? M.STATS[lg][0] : pp.stat, pos = lg === "nba" ? pp.pos : "", games = propGames(lg);
  const rows = [...ix.allowed.keys()].map(t => ({ t, d: ix.defense(t, stat, pos) })).filter(r => r.d).sort((a, b) => b.d.average - a.d.average);
  return `<div class="ppFilters"><label>League<select data-pp="lg">${options([["nba", "NBA"], ["nfl", "NFL"]], lg)}</select></label><label>Stat<select data-pp="stat">${options(M.STATS[lg].map(s => [s, statName(lg, s)]), stat)}</select></label>${lg === "nba" ? `<label>Position<select data-pp="pos">${options([["", "Everyone"], ["G", "Guards"], ["F", "Forwards"], ["C", "Centers"]], pp.pos)}</select></label>` : ""}</div>
  <p class="ppNote">What each defense gives up per game, easiest matchup first. Green is easier than average, red is tougher.</p><section class="ppCard"><table><thead><tr><th>Defense</th><th>Allowed</th><th>vs average</th><th>Next opponent</th></tr></thead><tbody>${rows.map((r, i) => { const g = games.find(g => [g.away.abbr, g.home.abbr].includes(r.t)), diff = Math.round((r.d.ratio - 1) * 100); return `<tr><th>${i + 1}. ${esc(r.t)}</th><td>${r.d.average.toFixed(1)}</td><td class="${diff >= 6 ? "hot" : diff <= -6 ? "cold" : ""}">${diff > 0 ? "+" : ""}${diff}%</td><td>${g ? `<button type="button" class="ppText" data-game="${esc(String(g.id))}">${esc(g.away.abbr === r.t ? g.home.abbr : g.away.abbr)} · ${when(g)}</button>` : "—"}</td></tr>`; }).join("")}</tbody></table></section>`;
}
function injuriesHtml() {
  const { lg } = pp, ix = modelIndex(lg), stat = lg === "nba" ? "PRA" : null, games = propGames(lg), seen = new Set(), head = `<div class="ppFilters"><label>League<select data-pp="lg">${options([["nba", "NBA"], ["nfl", "NFL"]], lg)}</select></label></div><p class="ppNote">Players on ESPN's injury list for each team's next game${pp.injuries.updated ? `, saved ${esc(clockText(pp.injuries.updated))}` : ""}.${stat ? " For regulars, you'll also see whose points, rebounds and assists rose most when he sat." : ""}</p>`;
  const cards = games.flatMap(g => [g.away, g.home].filter(t => !seen.has(t.abbr) && seen.add(t.abbr)).map(t => {
    const list = hurtList(lg, t.abbr); if (!list.length) return "";
    const team = ix.teams.get(t.abbr) || [];
    return `<section class="ppCard"><h2>${esc(t.name || t.abbr)}</h2>${list.map(i => {
      let gain = "";
      if (stat && isOut(i)) {
        const log = ix.log(i.name, t.abbr), minutes = log.length ? log.reduce((a, e) => a + e.line.MIN, 0) / log.length : 0;
        if (minutes >= 18) {
          const joined = team.find(r => r.names.has(i.name))?.at ?? 0, recent = new Set(team.slice(-3).flatMap(r => [...r.names])), ups = [...recent].map(n => { const l = ix.log(n, t.abbr).filter(e => e.team === t.abbr && e.at >= joined), off = l.filter(e => !team.find(r => r.id === e.id)?.names.has(i.name)), on = l.filter(e => team.find(r => r.id === e.id)?.names.has(i.name)), avg = v => v.reduce((a, e) => a + M.value(e.line, stat), 0) / v.length; return off.length >= 3 && on.length >= 3 ? { n, d: avg(off) - avg(on), c: off.length } : null; }).filter(u => u && u.d >= 1.5).sort((a, b) => b.d - a.d).slice(0, 3);
          if (ups.length) gain = `<small>Without him: ${ups.map(u => `${esc(u.n)} +${u.d.toFixed(1)} (${u.c} games)`).join(", ")}</small>`;
        }
      }
      return `<div class="ppHurt"><span><strong>${esc(i.name)}</strong>${i.pos ? " · " + esc(i.pos) : ""}${gain}</span><span class="${isOut(i) ? "cold" : ""}">${esc(i.status)}<small>${esc(i.injury)}</small></span></div>`;
    }).join("")}</section>`;
  })).filter(Boolean);
  return head + (cards.length ? `<div class="ppGrid">${cards.join("")}</div>` : `<p class="ppNote">${pp.injuries[lg] ? "Nobody listed." : "The injury list hasn't been saved yet."}</p>`);
}
// The simulator's own scorecard, from data/sim/record.json. Empty when there is none.
function simRecordHtml() {
  const rec = pp.simRecord, all = rec?.stats?.find(s => s.stat === "all"), b = all?.brier;
  if (!all || b?.sim == null) return "";
  const date = d => esc(pfDate.format(new Date(d + "T17:00Z"))), f = v => v == null ? "—" : v.toFixed(3), live = (rec.weeks || []).filter(w => w.live).length, coin = b.sim > .24;
  return `<section class="ppCard"><h2>Does the simulator work?</h2><p>NFL projections come from the simulator. We checked it on ${all.n.toLocaleString()} DraftKings lines from ${date(rec.from)} to ${date(rec.to)}. ${live ? `${live} of ${rec.weeks.length} weeks were published before kickoff, and the rest are replays using only what was known before each game.` : "These are replays using only what was known before each game, not projections we published at the time."}</p>
  <p>Its error score is ${f(b.sim)}${b.old == null ? "" : `, against ${f(b.old)} for the older model on the same lines`}. Lower is better, and always saying 50% scores 0.250.${coin ? " So it's close to a coin flip against DraftKings' lines, and you shouldn't bet on it alone." : ""}</p><div class="ppLinks"><button type="button" data-sim="#sim/record">Full track record</button></div></section>
  <div class="ppGrid"><section class="ppCard"><h2>When it says…</h2><table><thead><tr><th>Chance of the over</th><th>Lines</th><th>It happened</th></tr></thead><tbody>${(all.calibration || []).map(([p, hit, n]) => `<tr><th>${pct(p)}</th><td>${n.toLocaleString()}</td><td>${pct(hit)}</td></tr>`).join("")}</tbody></table><p class="ppNote">The first and last columns should be close. Small counts can be far off by luck. This table also counts lines the older model doesn't cover, such as longest reception.</p></section>
  <section class="ppCard"><h2>Error by stat</h2><table><thead><tr><th>Stat</th><th>Lines</th><th>Simulator</th><th>Older model</th></tr></thead><tbody>${M.STATS.nfl.map(s => rec.stats.find(x => x.stat === s)).filter(Boolean).map(x => `<tr><th>${esc(statName("nfl", x.stat))}</th><td>${x.n.toLocaleString()}</td><td>${f(x.brier?.sim)}</td><td>${f(x.brier?.old)}</td></tr>`).join("")}</tbody></table><p class="ppNote">Lower is better. Games without a simulation use the older model.</p></section></div>`;
}
function recordHtml() {
  const rep = pp.report?.leagues?.[pp.lg], sims = pp.lg === "nfl" && pp.simReady && pp.sims.size ? simRecordHtml() : "", head = `<div class="ppFilters"><label>League<select data-pp="lg">${options([["nba", "NBA"], ["nfl", "NFL"]], pp.lg)}</select></label></div>`;
  if (pp.lg === "nfl" && !pp.simReady) return head + SIM_WAIT;
  if (sims) return head + sims;
  if (!rep) return head + `<p class="ppNote">The scorecard hasn't been saved yet.</p>`;
  const b = rep.book, better = Object.values(rep.stats).filter(s => s.miss < s.missAverage).length, n = Object.keys(rep.stats).length;
  return head + `<section class="ppCard"><h2>Does the model work?</h2><p>We replayed ${rep.games} games since ${esc(pfDate.format(new Date(rep.from + "T17:00Z")))} in order. Each projection used only earlier games, plus who actually sat out that night. It came closer than a season average on ${better} of ${n} stats, though usually by a little.</p>
  ${b && b.n >= 200 ? `<h3>Against DraftKings</h3><p>On ${b.n.toLocaleString()} saved lines, the side the model preferred won ${pct(b.won / b.n)} of the time. At typical prices you need about 52% to break even.${b.won / b.n < .524 ? " So it hasn't beaten DraftKings, and you shouldn't bet on it alone." : " That's a short record, so don't count on it lasting."}</p><table><thead><tr><th>Difference</th><th>Lines</th><th>Won</th></tr></thead><tbody>${b.byGap.filter(x => x[1]).map(x => `<tr><th>${esc(x[0])}</th><td>${x[1]}</td><td>${pct(x[2] / x[1])}</td></tr>`).join("")}</tbody></table>` : `<p>We don't have enough past DraftKings lines saved yet to say whether it beats the book. Assume it doesn't until this page shows otherwise.</p>`}</section>
  <div class="ppGrid"><section class="ppCard"><h2>When it says…</h2><table><thead><tr><th>Model's chance</th><th>Checks</th><th>It happened</th></tr></thead><tbody>${rep.ladder.map(x => `<tr><th>${pct(x[1])}</th><td>${x[0].toLocaleString()}</td><td>${pct(x[2])}</td></tr>`).join("")}</tbody></table><p class="ppNote">The first and last columns should be close.</p></section>
  <section class="ppCard"><h2>Average miss</h2><table><thead><tr><th>Stat</th><th>Model</th><th>Season avg</th><th>Last 5</th></tr></thead><tbody>${Object.entries(rep.stats).map(([s, v]) => `<tr><th>${esc(statName(pp.lg, s))}</th><td>${v.miss.toFixed(1)}</td><td>${v.missAverage.toFixed(1)}</td><td>${v.missLast5.toFixed(1)}</td></tr>`).join("")}</tbody></table><p class="ppNote">How far off each method was, on average. Lower is better.</p></section></div>`;
}
function drawResearch() {
  if (state.view !== "research" || ["ppLine"].includes(document.activeElement?.id)) return;
  const active = researchRoot.contains(document.activeElement) ? document.activeElement : null, caret = active?.dataset.pp === "q" ? active.selectionStart : null;
  const key = active && ["pp", "pd", "tab", "stat", "filters"].find(k => k in active.dataset), focus = key && (key === "filters" ? "[data-filters]" : `[data-${key}="${CSS.escape(active.dataset[key])}"]`);
  let html;
  if (!pp.ready) html = `<h1>Player props</h1><p class="ppNote" role="status">Loading this season's games…</p>`;
  else if (!historyLoaded) html = `<h1>Player props</h1><p class="ppNote" role="status">Couldn't load past games. Check your connection and reload the page.</p>`;
  else if (pp.detail) html = detailHtml();
  else html = `<h1>Player props</h1><nav class="ppTabs" aria-label="Player props">${[["board", "Board"], ["matchups", "Matchups"], ["injuries", "Injuries"], ["record", "Track record"]].map(([k, n]) => `<button type="button" data-tab="${k}" ${pp.tab === k ? 'aria-current="page"' : ""}>${n}</button>`).join("")}</nav>` + ({ board: boardHtml, matchups: matchupsHtml, injuries: injuriesHtml, record: recordHtml })[pp.tab]();
  researchRoot.innerHTML = html;
  if (pp.ready && historyLoaded) loadSims();
  for (const bar of researchRoot.querySelectorAll(".ppChips,.ppTabs")) { const on = bar.querySelector("[aria-pressed=true],[aria-current]"); if (on) bar.scrollLeft = on.offsetLeft - bar.offsetLeft - 40; }
  if (focus) { const el = researchRoot.querySelector(focus); el?.focus({ preventScroll: true }); if (caret !== null) el?.setSelectionRange(caret, caret); }
}
async function loadPropsData() {
  const get = f => fetch("data/" + f, { cache: "no-cache" }).then(r => r.ok ? r.json() : null).catch(() => null);
  const [, saved, injuries, report] = await Promise.all([loadHistory(), savedLines(), get("injuries.json"), get("model-report.json")]);
  pp.saved = saved || { games: {} }; pp.injuries = injuries || {}; pp.report = report; pp.ready = true;
  if (!historyLoaded) { pp.ready = true; pp.loading = null; }
  drawResearch();
  Promise.all((pp.saved.months || []).map(m => get("lines/" + m + ".json"))).then(list => { Object.assign(pp.archive, ...list.filter(Boolean)); if (pp.detail) drawResearch(); });
}
// Loads the simulator's list and the files for coming NFL games, and looks again every five minutes. Any failure leaves
// that game on the older model.
async function loadSims() {
  const lg = pp.detail?.lg || pp.lg, extra = pp.detail?.lg === "nfl" ? pp.detail.game : null;
  if (lg !== "nfl" || pp.simBusy) return;
  const get = f => fetch("data/sim/" + f, { cache: "no-cache", signal: AbortSignal.timeout(12000) }).then(r => r.ok ? r.json() : null).catch(() => null);
  const wanted = () => { const ids = new Set(propGames("nfl").map(g => String(g.id))); if (extra) ids.add(extra); return (pp.simIndex?.games || []).filter(x => ids.has(String(x.espn)) && pp.sims.get(String(x.espn))?.meta.as_of !== x.as_of); };
  const stale = Date.now() - pp.simAt > 3e5;
  if (!stale && !(extra && !pp.sims.has(extra) && wanted().length)) return;
  pp.simBusy = true;
  let changed = !pp.simReady;
  if (stale) {
    pp.simAt = Date.now();
    const ix = await get("index.json");
    if (ix?.schema === 1 && !ix.sample && Array.isArray(ix.games)) { pp.simIndex = ix; if (!pp.simRecord && ix.games.length) { const rec = await get("record.json"); pp.simRecord = rec?.schema === 1 && !rec.sample ? rec : null; } }
  }
  await Promise.all(wanted().map(async x => { const file = await get(x.file); if (file && M.simUsable(file)) { pp.sims.set(String(x.espn), file); changed = true; } }));
  pp.simBusy = false; pp.simReady = true;
  if (changed) { pp.rows = null; drawResearch(); }
}
// While the tab is open, ask ESPN for newer lines on games that haven't started.
async function refreshLines() {
  if (state.view !== "research" || document.hidden || pp.liveOff || pp.busy || !pp.ready) return;
  const lg = pp.detail?.lg || pp.lg, due = propGames(lg).filter(g => pp.saved.games?.[g.id] && (pp.detail ? pp.detail.game === String(g.id) : pp.game === "all" || pp.game === String(g.id)) && Date.now() - (pp.live.get(String(g.id))?.at || 0) > 290000).slice(0, 5);
  if (!due.length) return;
  pp.busy = true;
  let changed = false;
  for (const g of due) {
    try {
      const items = [];
      for (let page = 1, pages = 1; page <= pages && page <= 5; page++) { const res = await fetch(coreFeed(lg, g.id) + "/odds/100/propBets?limit=1000&page=" + page, { signal: AbortSignal.timeout(15000) }); if (!res.ok) throw Error("Unavailable"); const d = await res.json(); pages = d.pageCount || 1; items.push(...(d.items || [])); }
      const found = M.parseProps(lg, items), old = pp.saved.games[g.id].lines;
      if (!Object.keys(found).length) continue;
      const people = new Map(old.map(l => [l.id, l]));
      const list = Object.values(found).filter(p => people.has(p.id)).map(p => { const was = old.find(l => l.id === p.id && l.stat === p.stat), who = people.get(p.id); return { ...p, name: who.name, team: who.team, moves: was?.moves || [] }; });
      list.at = Date.now(); pp.live.set(String(g.id), list); changed = true;
    } catch { pp.liveFails = (pp.liveFails || 0) + 1; if (pp.liveFails >= 2 && !pp.live.size) pp.liveOff = true; break; }
  }
  pp.busy = false;
  if (changed) { pp.rows = null; drawResearch(); }
}
setInterval(refreshLines, 60000);
setInterval(() => { if (state.view === "research" && !document.hidden) loadSims(); }, 60000);
function readFilters(text) {
  const q = new URLSearchParams(text), lg = q.get("lg");
  if (["nba", "nfl"].includes(lg)) pp.lg = lg;
  pp.stat = M.STATS[pp.lg]?.includes(q.get("stat")) ? q.get("stat") : "all"; pp.game = /^\d+$/.test(q.get("game") || "") ? q.get("game") : "all";
  pp.side = ["over", "under"].includes(q.get("side")) ? q.get("side") : "any"; pp.sort = ["l10", "l5", "all", "avg"].includes(q.get("sort")) ? q.get("sort") : "gap"; pp.q = (q.get("q") || "").slice(0, 40); pp.book = q.get("book") !== "0"; pp.rows = null;
}
function openResearch(restore = false, to = null) {
  if (!PLAYER_PROPS) { state.view = "home"; if (restore) replaceAppHistory(); else pushAppHistory(); render(); return; } // the tab is off, so old links go home
  if (to) { pp.tab = to.tab || "board"; if (to.lg && to.lg !== pp.lg) { pp.lg = to.lg; pp.game = "all"; pp.stat = "all"; pp.rows = null; } pp.detail = to.detail || null; if (to.filters != null && !to.detail) readFilters(to.filters); }
  else if (!restore) { pp.tab = "board"; pp.detail = null; }
  if (!pp.lg) pp.lg = ["nba", "nfl"].map(l => [l, propGames(l)[0]]).filter(v => v[1]).sort((a, b) => Date.parse(a[1].startUtc) - Date.parse(b[1].startUtc))[0]?.[0] || "nba";
  state.view = "research";
  if (!restore) pushAppHistory();
  render(); window.scrollTo(0, 0);
  if (!pp.ready || !historyLoaded) (pp.loading ??= loadPropsData()).then(refreshLines); else refreshLines();
}
const openProp = detail => { pp.detail = detail; pp.span = "all"; pushAppHistory(); drawResearch(); window.scrollTo(0, 0); refreshLines(); };
researchRoot.addEventListener("input", ev => { if (ev.target.dataset.pp === "q") { pp.q = ev.target.value; pp.limit = 40; drawResearch(); replaceAppHistory(); } });
researchRoot.addEventListener("change", ev => {
  const el = ev.target;
  if (el.id === "ppLine") {
    const v = el.valueAsNumber, d = pp.detail; el.blur(); if (!Number.isFinite(v)) return;
    const id = [d.game, d.team, d.name, d.stat].join("|"); pp.custom.set(pp.span === "all" ? id : id + "|" + pp.span, v); pp.rows = null; drawResearch(); return;
  }
  if (el.dataset.pd) { pp[el.dataset.pd] = el.dataset.pd === "games" ? Number(el.value) : el.value; drawResearch(); return; }
  const key = el.dataset.pp; if (!key || key === "q") return;
  pp[key] = key === "book" ? el.checked : el.value; pp.limit = 40;
  if (key === "lg") { pp.game = "all"; pp.stat = "all"; pp.pos = ""; pp.q = ""; }
  if (["lg", "game", "stat"].includes(key)) pp.rows = null;
  drawResearch(); replaceAppHistory(); refreshLines();
});
researchRoot.addEventListener("toggle", ev => { if (ev.target.dataset?.fold) pp.open.set(ev.target.dataset.fold, ev.target.open); }, true);
researchRoot.addEventListener("click", ev => {
  const b = ev.target.closest("button"); if (!b) return;
  const d = pp.detail;
  if (b.dataset.tab) { pp.tab = b.dataset.tab; pushAppHistory(); drawResearch(); }
  else if (b.dataset.open) { const [game, team, name, stat] = b.dataset.open.split("|"); pp.from = window.scrollY; openProp({ lg: pp.lg, game, team, name, stat }); }
  else if ("filters" in b.dataset) { pp.filters = !pp.filters; drawResearch(); }
  else if ("reset" in b.dataset) { pp.custom.delete([d.game, d.team, d.name, d.stat].join("|")); drawResearch(); }
  else if ("more" in b.dataset) { pp.limit += 40; drawResearch(); }
  else if ("back" in b.dataset) { pp.detail = null; pp.tab = "board"; pp.lg = d.lg; pushAppHistory(); drawResearch(); window.scrollTo(0, pp.from || 0); }
  else if (b.dataset.stat) { pp.detail = { ...d, stat: b.dataset.stat }; replaceAppHistory(); drawResearch(); }
  else if (b.dataset.game) { pp.game = b.dataset.game; pp.tab = "board"; pp.rows = null; pushAppHistory(); drawResearch(); window.scrollTo(0, 0); }
  else if (b.dataset.sim) openSim(false, b.dataset.sim);
  else if ("player" in b.dataset) pfStart({ lg: d.lg, team: d.team, name: d.name });
  else if ("previewGame" in b.dataset) { const g = pfSchedule(d.lg).find(g => String(g.id) === d.game); if (g) teamOpenGame(d.lg, g); }
});
