// Player Lab: the six pages. Each returns HTML for the current state S (see lab-main.js).

const NOTE = `<p class="fine">These are counts of what already happened, from the site's saved box scores and DraftKings lines. Small samples swing a lot, and the book has seen the same games. Nothing here is a pick.</p>`;

function curPlayer() { const n = S.player[S.lg]; return n ? DB[S.lg].byName[n] : null; }
function curStat(p) { const ok = statsFor(p); return ok.includes(S.stat) ? S.stat : mainStat(p); }
function curLine(p, stat) { return S.line ?? defaultLine(p, stat).line; }

function searchBox(target, placeholder) {
  return `<div class="search"><input type="search" id="q-${target}" data-search="${target}" placeholder="${placeholder}" autocomplete="off" aria-label="${placeholder}"><div class="results" id="res-${target}"></div></div>`;
}
function searchResults(q, target) {
  q = q.trim().toLowerCase();
  if (q.length < 2) return "";
  const hits = [];
  for (const lg of LEAGUES) for (const p of DB[lg].players) {
    const n = p.n.toLowerCase(), at = n.indexOf(q);
    if (at < 0) continue;
    hits.push({ p, rank: (at === 0 || n[at - 1] === " " ? 0 : 1) + (lg === S.lg ? 0 : 0.5), w: p.e.length });
  }
  hits.sort((a, b) => a.rank - b.rank || b.w - a.w);
  if (!hits.length) return `<p class="empty">No player by that name in the saved games.</p>`;
  return hits.slice(0, 8).map(h => `<button type="button" data-act="pick" data-target="${target}" data-lg="${h.p.lg}" data-v="${esc(h.p.n)}"><strong>${esc(h.p.n)}</strong><small>${LG_NAME[h.p.lg]} · ${h.p.t}${h.p.p ? " · " + h.p.p : ""} · ${h.p.e.length} games</small></button>`).join("");
}

function playerHead(p) {
  const lg = p.lg, ng = nextGame(lg, p.t), inj = DB[lg].meta.inj[p.n];
  let next = "No game in the next few days";
  if (ng) next = `Next: ${ng.isHome ? "vs" : "at"} ${ng.opp}, ${when(ng.at)}${ng.teamSpread != null ? ` · ${p.t} ${signed(ng.teamSpread)}` : ""}${ng.total != null ? ` · Total ${ng.total}` : ""}`;
  return `<header class="phead" style="--team:${teamColor(lg, p.t)}"><div><h2>${esc(p.n)}</h2><p>${LG_NAME[lg]} · ${esc(teamName(lg, p.t))}${p.p ? " · " + p.p : ""} · ${p.e.length} games saved</p><p class="next">${next}</p>${inj ? `<p class="inj">${esc(inj[0])}${inj[1] ? ": " + esc(inj[1]) : ""}</p>` : ""}</div></header>`;
}
function lineRow(p, stat, line) {
  const d = defaultLine(p, stat), post = postedLine(p.lg, p, stat), last = lastBookLine(p, stat);
  const mid = half(median(p.e.slice(-10).map(e => sv(p.lg, e, stat))) ?? 0.5);
  const quick = [];
  if (post) quick.push([post.line, `Posted ${post.line}${post.over != null ? ` (${price(post.over)})` : ""}`]);
  if (last && (!post || last.line !== post.line)) quick.push([last.line, `Book's last ${last.line}`]);
  if (!quick.some(q => q[0] === mid)) quick.push([mid, `Middle of last 10: ${mid}`]);
  return `<div class="lineRow"><label for="lineIn">Line</label><div class="stepper"><button type="button" data-act="line" data-v="-1" aria-label="Lower the line">−</button><input id="lineIn" inputmode="decimal" value="${line}" aria-label="Line"><button type="button" data-act="line" data-v="1" aria-label="Raise the line">+</button></div>
  <div class="chips">${quick.map(([v, l]) => `<button type="button" class="chip" data-act="setLine" data-v="${v}" aria-pressed="${v === line}">${l}</button>`).join("")}</div></div>`;
}
function pickPrompt(what) {
  const d = DB[S.lg], top = [...d.players].filter(p => nextGame(S.lg, p.t)).sort((a, b) => weight(b) - weight(a)).slice(0, 12);
  return `<section class="card"><h2>${what}</h2><p>Search for any ${LG_NAME[S.lg]} player above, or start with one of these.</p><div class="chips">${top.map(p => `<button type="button" class="chip" data-act="pick" data-target="main" data-lg="${S.lg}" data-v="${esc(p.n)}">${esc(p.n)}</button>`).join("")}</div></section>`;
}
function ladderLines(line) {
  const step = line < 12 ? 1 : line < 40 ? 2 : line < 120 ? 10 : 25;
  return [-3, -2, -1, 0, 1, 2, 3].map(k => line + k * step).filter(x => x > 0);
}

// ---------- Player ----------
function viewPlayer(W) {
  const p = curPlayer();
  if (!p) return pickPrompt("Pick a player");
  const lg = p.lg, d = DB[lg], stat = curStat(p), line = curLine(p, stat), ng = nextGame(lg, p.t);
  const defs = splitDefs(lg, p, ng && ng.opp), on = S.filt.filter(k => defs.some(x => x[0] === k));
  let es = p.e.filter(e => on.every(k => defs.find(x => x[0] === k)[2](e)));
  const hasMin = d.ci.MIN != null;
  if (hasMin && S.minMin) es = es.filter(e => e.v[3 + d.ci.MIN] >= S.minMin);
  const win = S.win === "all" ? es : es.slice(-S.win), sm = summary(lg, win, stat, line), t = sm.t, st = streak(sm.vals, line);
  const chipKeys = ["home", "away", "win", "loss", "fav", "dog", "b2b", "short", "start", "bench", "opp"];
  const short = { home: "Home", away: "Away", win: "Won", loss: "Lost", fav: "Favorite", dog: "Underdog", b2b: "Back to back", short: "Short week", start: "Started", bench: "Bench", opp: ng ? "vs " + ng.opp : "" };

  let h = playerHead(p);
  h += `<section class="card controls">${chips(statsFor(p).map(s => [s, STAT_NAME[s]]), stat, "stat", "scroll")}${lineRow(p, stat, line)}
    <div class="filterRow">${chips([[5, "Last 5"], [10, "Last 10"], [20, "Last 20"], ["all", "Season"]], S.win, "win")}
    ${chips(defs.filter(x => chipKeys.includes(x[0])).map(x => [x[0], short[x[0]]]), on, "filt")}
    ${hasMin && lg === "nba" ? `<label class="mini">Played at least <select id="minMin">${[0, 15, 20, 25, 30, 34].map(m => `<option value="${m}"${m === S.minMin ? " selected" : ""}>${m ? m + " min" : "any minutes"}</option>`).join("")}</select></label>` : ""}</div></section>`;

  if (!sm.n) return h + `<section class="card"><p class="empty">No games match these filters. Take one off.</p></section>`;
  h += `<section class="tiles">
    ${tile(`Over ${line}`, pct(t.rate), `${t.o} of ${t.n} game${t.n === 1 ? "" : "s"}`, "big")}
    ${tile(`Under ${line}`, pct(t.u / t.n), `${t.u} of ${t.n}${t.p ? ` · ${t.p} on the line` : ""}`)}
    ${tile("Average", fmt(sm.avg), `Middle game ${fmt(sm.med)}`)}
    ${tile("Low to high", `${fmt(sm.min)}–${fmt(sm.max)}`, `Usual range ${fmt(sm.p25)}–${fmt(sm.p75)}`)}
    ${tile("Current run", st.side === "P" ? "On the line" : `${st.n} ${st.side === "O" ? "over" : "under"}`, "in a row, latest first")}
  </section>`;
  if (ng && stat !== "MIN") {
    const df = defense(lg, stat, POS_LIST[lg].includes(p.p) ? p.p : "ALL"), x = df.rows.find(r => r.team === ng.opp), who = { G: "guards", F: "forwards", C: "centers", QB: "quarterbacks", RB: "running backs", WR: "wide receivers", TE: "tight ends" }[p.p] || "opponents";
    if (x) h += `<p class="context"><strong>Next opponent.</strong> ${esc(teamName(lg, ng.opp))} give up ${fmt(x.avg)} ${STAT_NAME[stat].toLowerCase()} a game to ${who}, ${x.rank === 1 ? "the most" : `rank ${x.rank} of ${df.rows.length} (1 gives up the most)`}, ${Math.abs(Math.round(x.rel * 100))}% ${x.rel >= 0 ? "above" : "below"} average.${x.vs.n >= 10 ? ` ${who[0].toUpperCase() + who.slice(1)} went over their own line against them in ${x.vs.o} of ${x.vs.n} (${pct(x.vs.o / x.vs.n)}).` : ""} <a href="#defense">All defenses</a></p>`;
  }
  h += `<section class="card"><div class="cardHead"><h3>${STAT_NAME[stat]}, game by game</h3><p class="legend"><span><i class="sw hit"></i>Over</span><span><i class="sw miss"></i>Under</span><span><i class="sw bookTick"></i>Book's line that day</span><span><i class="sw dash"></i>Your line</span></p></div>${barChart(lg, win, stat, line, W)}<p id="barInfo" class="barInfo">Tap a bar for that game.</p></section>`;

  // Other lines, and the spread of results
  const lad = ladderLines(line), wins = [[5, "Last 5"], [10, "Last 10"], [20, "Last 20"], ["all", "Season"]];
  h += `<div class="two"><section class="card"><h3>Other lines</h3><p class="sub">How often each line was beaten. Tap one to use it.</p><div class="scrollX"><table class="grid ladder"><thead><tr><th></th>${lad.map(l => `<th${l === line ? ' class="cur"' : ""}>${l}</th>`).join("")}</tr></thead><tbody>${wins.map(([w, lab]) => `<tr><th>${lab}</th>${lad.map(l => { const tt = tally((w === "all" ? es : es.slice(-w)).map(e => sv(lg, e, stat)), l); return `<td class="rate tapcell" data-act="setLine" data-v="${l}" ${tone(tt.rate, tt.n)}><b>${pct(tt.rate)}</b></td>`; }).join("")}</tr>`).join("")}</tbody></table></div></section>
    <section class="card"><h3>Spread of results</h3><p class="sub">${sm.n} games. One in ten was ${fmt(sm.p10)} or less, one in ten was ${fmt(sm.p90)} or more.</p>${histogram(sm.vals, line, W > 700 ? (W - 50) / 2 : W)}</section></div>`;

  // Splits (always from the whole season, ignoring the filter chips, so each row stands on its own)
  const rows = [["Season", p.e], [`Last ${RECENT[lg] * 2}`, p.e.slice(-RECENT[lg] * 2)], ...defs.map(x => [x[1], p.e.filter(x[2])])];
  const months = [...new Set(p.e.map(e => e.date.slice(0, 7)))];
  for (const m of months) rows.push([new Date(m + "-15").toLocaleString("en-US", { month: "long" }), p.e.filter(e => e.date.startsWith(m))]);
  h += `<section class="card"><h3>Splits at ${line}</h3><p class="sub">Whole season, one row per situation.</p><div class="scrollX"><table class="grid splits"><thead><tr><th>Situation</th><th>Games</th><th>Average</th><th>Middle</th><th>Over ${line}</th>${hasMin ? "<th>Min</th>" : ""}</tr></thead><tbody>${rows.filter(r => r[1].length).map(([lab, list]) => { const s2 = summary(lg, list, stat, line); return `<tr><th>${esc(lab)}</th><td>${s2.n}</td><td>${fmt(s2.avg)}</td><td>${fmt(s2.med)}</td>${rateCell(s2.t)}${hasMin ? `<td>${fmt(mean(list.map(e => e.v[3 + d.ci.MIN])))}</td>` : ""}</tr>`; }).join("")}</tbody></table></div></section>`;

  // By quarter
  const base = COMBO[lg][stat] || [stat], qes = win.filter(e => e.q);
  if (qes.length >= 3 && base.every(b => (lg === "nba" ? ["PTS", "REB", "AST", "3PM", "MIN"] : d.cols).includes(b))) {
    const qa = [0, 1, 2, 3].map(i => mean(qes.map(e => base.reduce((s, b) => s + ((e.q[b] || [])[i] || 0), 0))));
    const first = qa[0] + qa[1], all = qa.reduce((a, b) => a + b, 0);
    h += `<section class="card"><h3>By quarter</h3><p class="sub">Average ${STAT_NAME[stat].toLowerCase()} in each quarter over these ${qes.length} games${lg === "nfl" ? " (overtime counts with the fourth)" : ""}. First half ${fmt(first)}, second half ${fmt(all - first)}${all ? `: ${pct(first / all)} came before halftime` : ""}.</p>${quarterBars(qa, W)}</section>`;
  }

  // Against the book
  const bk = statsFor(p).map(s => {
    const g = p.e.filter(e => bookLine(e, s));
    if (g.length < 2) return null;
    const diffs = g.map(e => sv(lg, e, s) - bookLine(e, s)[0]), o = diffs.filter(x => x > 0).length, u = diffs.filter(x => x < 0).length;
    return { s, n: g.length, o, u, line: mean(g.map(e => bookLine(e, s)[0])), act: mean(g.map(e => sv(lg, e, s))), diff: mean(diffs), last: bookLine(g[g.length - 1], s)[0], first: bookLine(g[0], s)[0] };
  }).filter(Boolean);
  if (bk.length) h += `<section class="card"><h3>Against the book's own lines</h3><p class="sub">Each game scored against DraftKings' last line for that game, not your line. A book that has caught up shows a record near even.</p><div class="scrollX"><table class="grid"><thead><tr><th>Market</th><th>Games</th><th>Over–Under</th><th>Over rate</th><th>Avg line</th><th>Avg result</th><th>Gap</th><th>First to latest line</th></tr></thead><tbody>${bk.map(b => `<tr class="taprow${b.s === stat ? " cur" : ""}" data-act="stat" data-v="${b.s}"><th>${STAT_NAME[b.s]}</th><td>${b.n}</td><td>${b.o}–${b.u}</td>${rateCell({ o: b.o, u: b.u, p: b.n - b.o - b.u, n: b.n, rate: b.o / b.n })}<td>${fmt(b.line)}</td><td>${fmt(b.act)}</td><td>${signed(b.diff)}</td><td>${b.first} → ${b.last}</td></tr>`).join("")}</tbody></table></div></section>`;

  // Game log
  const cols = d.cols.filter(c => p.e.some(e => e.v[3 + d.ci[c]] > 0));
  h += `<section class="card"><h3>Game log</h3><div class="scrollX"><table class="grid log"><thead><tr><th>Date</th><th>Opp</th><th>Result</th>${cols.map(c => `<th${base.includes(c) ? ' class="cur"' : ""}>${STAT_SHORT[c] || c}</th>`).join("")}<th>Book ${STAT_SHORT[stat] || stat}</th></tr></thead><tbody>${[...es].reverse().slice(0, S.logAll ? 999 : 12).map(e => { const b = bookLine(e, stat), v = sv(lg, e, stat); return `<tr><th>${shortDate(e.date)}</th><td>${e.home ? "" : "@"}${e.opp}</td><td>${e.win ? "W" : "L"} ${e.tm}–${e.os}</td>${cols.map(c => `<td${base.includes(c) ? ` class="cur ${v > line ? "hitT" : v < line ? "missT" : ""}"` : ""}>${fmt(e.v[3 + d.ci[c]], 0)}</td>`).join("")}<td>${b ? `${b[0]} <span class="${v > b[0] ? "hitT" : v < b[0] ? "missT" : ""}">${v > b[0] ? "Over" : v < b[0] ? "Under" : "Push"}</span>` : "–"}</td></tr>`; }).join("")}</tbody></table></div>${es.length > 12 ? `<button type="button" class="more" data-act="logAll">${S.logAll ? "Show fewer" : `Show all ${es.length} games`}</button>` : ""}</section>`;
  return h + NOTE;
}
function barInfoText(p, k) {
  const e = p.e[k], lg = p.lg, stat = curStat(p), v = sv(lg, e, stat), b = bookLine(e, stat), d = DB[lg];
  const min = d.ci.MIN != null ? `, ${fmt(e.v[3 + d.ci.MIN], 0)} min` : "";
  return `<strong>${shortDate(e.date)} ${e.home ? "vs" : "at"} ${e.opp}</strong> · ${e.win ? "Won" : "Lost"} ${e.tm}–${e.os} · <strong>${fmt(v)} ${STAT_NAME[stat]}</strong>${min}${b ? ` · Book's line ${b[0]}${b[1] != null ? ` (over ${price(b[1])}, under ${price(b[2])})` : ""}` : ""}${e.spread != null ? ` · ${e.team} ${signed(e.spread)}` : ""}${e.rest === 0 && lg !== "nfl" ? " · back to back" : ""}`;
}

// ---------- With and without ----------
function viewMates(W) {
  const p = curPlayer();
  if (!p) return pickPrompt("Pick a player to see him with and without teammates");
  const lg = p.lg, stat = curStat(p), line = curLine(p, stat), d = DB[lg], hasMin = d.ci.MIN != null;
  let h = playerHead(p) + `<section class="card controls">${chips(statsFor(p).map(s => [s, STAT_NAME[s]]), stat, "stat", "scroll")}${lineRow(p, stat, line)}${chips([["with", `${p.n.split(" ").slice(-1)[0]} with and without teammates`], ["out", `Teammates when ${p.n.split(" ").slice(-1)[0]} sits`], ["move", `Who moves with ${p.n.split(" ").slice(-1)[0]}`]], S.wwMode, "wwMode")}</section>`;
  if (S.wwMode === "out") {
    const r = whenOut(p, stat);
    if (!r.missed) return h + `<section class="card"><p class="empty">${esc(p.n)} has not missed a ${p.t} game in the saved data, so there is nothing to compare.</p></section>` + NOTE;
    h += `<section class="card"><h3>${p.t} teammates in the ${r.missed} game${r.missed === 1 ? "" : "s"} ${esc(p.n)} missed</h3><p class="sub">${STAT_NAME[stat]} per game. Tap a teammate to open his page.</p><div class="scrollX"><table class="grid"><thead><tr><th>Teammate</th><th>With: games</th><th>Avg</th><th>Without: games</th><th>Avg</th><th>Change</th>${hasMin ? "<th>Minutes change</th>" : ""}</tr></thead><tbody>${r.rows.map(x => `<tr class="taprow" data-act="pick" data-target="main" data-lg="${lg}" data-v="${esc(x.mate.n)}"><th>${esc(x.mate.n)} <small>${x.mate.p}</small></th><td>${x.w.n}</td><td>${fmt(x.w.avg)}</td><td>${x.wo.n}</td><td>${fmt(x.wo.avg)}</td><td><b>${signed(x.wo.avg - x.w.avg)}</b></td>${hasMin ? `<td>${signed(x.woMin - x.wMin)}</td>` : ""}</tr>`).join("")}</tbody></table></div></section>`;
    return h + `<p class="fine">The site's own test found that by the time a regular is ruled out, the book's lines for his teammates have usually moved already. Read this as what changed on the floor, not as a gap in the price.</p>` + NOTE;
  }
  if (S.wwMode === "move") {
    const r = movesWith(p, stat, line);
    if (!r.length) return h + `<section class="card"><p class="empty">Not enough shared games yet to say.</p></section>` + NOTE;
    h += `<section class="card"><h3>Do ${p.t} teammates' ${STAT_NAME[stat].toLowerCase()} rise and fall with ${esc(p.n)}'s?</h3><p class="sub">Over the games they shared. The bar runs right when the two tend to have big games together and left when one's big game tends to be the other's quiet one. The last columns are the teammate's average when ${esc(p.n)} went over ${line} and when he stayed under.</p><div class="scrollX"><table class="grid"><thead><tr><th>Teammate</th><th>Games together</th><th>Move together</th><th>When ${esc(p.n.split(" ").slice(-1)[0])} is over ${line}</th><th>When under</th><th>Difference</th></tr></thead><tbody>${r.map(x => `<tr class="taprow" data-act="pick" data-target="main" data-lg="${lg}" data-v="${esc(x.mate.n)}" data-stat="${stat}"><th>${esc(x.mate.n)} <small>${x.mate.p}</small></th><td>${x.n}</td><td><span class="relbar"><i style="width:${Math.min(50, Math.abs(x.r) * 50)}%;${x.r >= 0 ? "left:50%" : "right:50%"}" class="${x.r >= 0 ? "up" : "down"}"></i></span> ${Math.abs(x.r) < 0.15 ? "No link" : x.r > 0 ? (x.r > 0.4 ? "Together" : "A little") : (x.r < -0.4 ? "Opposite" : "A little opposite")}</td><td>${fmt(x.hi)} <small>${x.nh} games</small></td><td>${fmt(x.lo)} <small>${x.nl} games</small></td><td><b>${x.nh && x.nl ? signed(x.hi - x.lo) : "–"}</b></td></tr>`).join("")}</tbody></table></div></section>`;
    return h + `<p class="fine">With this few games, a weak link is mostly noise. Only the strong ones at the ends are worth a second look.</p>` + NOTE;
  }
  const rows = withWithout(p, stat, line).slice(0, 16), sel = S.mateSel[p.n] || {};
  const names = Object.keys(sel).filter(n => rows.some(r => r.mate.n === n));
  if (names.length) {
    const es = p.e.filter(e => names.every(n => d.roster[e.team][n] && (d.played[e.gi][e.team].has(n) === (sel[n] === "with"))));
    const sm = summary(lg, es, stat, line);
    h += `<section class="card pickd"><h3>${names.map(n => `${sel[n] === "with" ? "With" : "Without"} ${esc(n)}`).join(", ")}</h3>${sm.n ? `<section class="tiles inner">${tile(`Over ${line}`, pct(sm.t.rate), `${sm.t.o} of ${sm.n} game${sm.n === 1 ? "" : "s"}`, "big")}${tile("Average", fmt(sm.avg), `Middle game ${fmt(sm.med)}`)}${hasMin ? tile("Minutes", fmt(mean(es.map(e => e.v[3 + d.ci.MIN]))), "per game") : ""}${tile("Season average", fmt(summary(lg, p.e, stat).avg), `${p.e.length} games`)}</section>${barChart(lg, es, stat, line, W)}<p id="barInfo" class="barInfo">Tap a bar for that game.</p>` : `<p class="empty">No games fit all of those at once.</p>`}<button type="button" class="more" data-act="mateClear">Clear</button></section>`;
  }
  if (!rows.length) return h + `<section class="card"><p class="empty">Every regular teammate has played in all of ${esc(p.n)}'s games, so there is nothing to split.</p></section>` + NOTE;
  h += `<section class="card"><h3>${esc(p.n)}: ${STAT_NAME[stat]} with and without each teammate</h3><p class="sub">Teammates are in order of how much they play. Use the buttons to keep only games with or without someone; pick more than one to combine them.</p><div class="scrollX"><table class="grid ww"><thead><tr><th>Teammate</th><th>With</th><th>Avg</th><th>Over ${line}</th><th>Without</th><th>Avg</th><th>Over ${line}</th><th>Change</th><th>Keep games</th></tr></thead><tbody>${rows.map(r => { const s = sel[r.mate.n]; return `<tr><th>${esc(r.mate.n)} <small>${r.mate.p}</small></th><td>${r.w.n}</td><td>${fmt(r.w.avg)}</td>${rateCell(r.w.t)}<td>${r.wo.n}</td><td>${fmt(r.wo.avg)}</td>${rateCell(r.wo.t)}<td><b>${signed(r.wo.avg - r.w.avg)}</b></td><td class="tri"><button type="button" data-act="mate" data-n="${esc(r.mate.n)}" data-v="with" aria-pressed="${s === "with"}">With</button><button type="button" data-act="mate" data-n="${esc(r.mate.n)}" data-v="without" aria-pressed="${s === "without"}">Without</button></td></tr>`; }).join("")}</tbody></table></div></section>`;
  return h + `<p class="fine">A teammate's missed games are often few and bunched together, and other things changed in them too (opponent, minutes, who else sat).</p>` + NOTE;
}

// ---------- Defense ----------
function viewDefense(W) {
  const lg = S.lg, d = DB[lg], stats = STAT_LIST[lg].filter(s => s !== "MIN");
  const stat = stats.includes(S.defStat) ? S.defStat : stats[0], poss = ["ALL", ...POS_LIST[lg]], pos = poss.includes(S.defPos) ? S.defPos : poss[lg === "nhl" ? 0 : 1] || "ALL";
  const r = defense(lg, stat, pos), nextOf = {};
  for (const u of d.meta.upcoming.slice().reverse()) { nextOf[u.home] = "vs " + u.away; nextOf[u.away] = "at " + u.home; }
  const posName = { ALL: "All players", G: "Guards", F: "Forwards", C: "Centers", QB: "Quarterbacks", RB: "Running backs", WR: "Wide receivers", TE: "Tight ends" };
  const hasLines = r.rows.some(x => x.vs.n);
  let h = `<section class="card controls"><h2>What each defense gives up</h2><p class="sub">Totals by the position that put them up, per game, and how often those players beat the book's line against that team.</p>${poss.length > 1 ? chips(poss.map(x => [x, posName[x]]), pos, "defPos") : ""}${chips(stats.map(s => [s, STAT_NAME[s]]), stat, "defStat", "scroll")}${chips([["all", "All teams"], ["next", "Teams playing next"]], S.defNext ? "next" : "all", "defNext")}</section>`;
  const sel = S.defTeam[lg], rows = r.rows.filter(x => !S.defNext || nextOf[x.team]);
  if (sel && r.rows.some(x => x.team === sel)) {
    const x = r.rows.find(y => y.team === sel), lastG = new Set(d.teamGames[sel].slice(-r.rec));
    const tops = x.tops.filter(t => lastG.has(t.e.gi)).sort((a, b) => b.v - a.v).slice(0, 10);
    h += `<section class="card pickd"><h3>Biggest ${STAT_NAME[stat].toLowerCase()} games against ${esc(teamName(lg, sel))}, last ${r.rec} games${pos === "ALL" ? "" : " · " + posName[pos]}</h3><div class="scrollX"><table class="grid"><thead><tr><th>Player</th><th>Date</th><th>${STAT_SHORT[stat] || stat}</th><th>Book's line</th><th>His season avg</th></tr></thead><tbody>${tops.map(t => `<tr class="taprow" data-act="pick" data-target="main" data-lg="${lg}" data-v="${esc(t.p.n)}"><th>${esc(t.p.n)} <small>${t.p.t}</small></th><td>${shortDate(t.e.date)}</td><td><b>${fmt(t.v)}</b></td><td>${t.b ? `${t.b[0]} <span class="${t.v > t.b[0] ? "hitT" : "missT"}">${t.v > t.b[0] ? "Over" : t.v < t.b[0] ? "Under" : "Push"}</span>` : "–"}</td><td>${fmt(mean(t.p.e.map(e => sv(lg, e, stat))))}</td></tr>`).join("")}</tbody></table></div><button type="button" class="more" data-act="defTeam" data-v="">Close</button></section>`;
  }
  h += `<section class="card"><div class="scrollX"><table class="grid def"><thead><tr><th>Rank</th><th>Defense</th><th>Per game</th><th>Against average</th><th>Last ${r.rec}</th>${hasLines ? "<th>Opponents over their line</th>" : ""}<th>Next</th></tr></thead><tbody>${rows.map(x => `<tr class="taprow${x.team === sel ? " cur" : ""}" data-act="defTeam" data-v="${x.team}"><td>${x.rank}</td><th><i class="dot" style="background:${teamColor(lg, x.team)}"></i>${esc(teamName(lg, x.team))}</th><td><b>${fmt(x.avg)}</b></td><td><span class="relbar"><i style="width:${Math.min(50, Math.abs(x.rel) * 200)}%;${x.rel >= 0 ? "left:50%" : `right:50%`}" class="${x.rel >= 0 ? "up" : "down"}"></i></span> ${signed(x.rel * 100, 0)}%</td><td>${fmt(x.recent)}</td>${hasLines ? rateCell(x.vs.n ? { o: x.vs.o, u: x.vs.u, p: x.vs.n - x.vs.o - x.vs.u, n: x.vs.n, rate: x.vs.o / x.vs.n } : null) : ""}<td>${nextOf[x.team] || ""}</td></tr>`).join("")}</tbody></table></div></section>`;
  return h + `<p class="fine">Rank 1 gives up the most. The site's tests found that what a defense allows is real but is already in the book's line by game time, and that splitting it by position added nothing on top. Use it to understand a line, not to beat one.</p>` + NOTE;
}

// ---------- Compare ----------
function viewCompare(W) {
  const lg = S.lg, d = DB[lg], ps = (S.cmp[lg] || []).map(n => d.byName[n]).filter(Boolean);
  let h = `<section class="card controls"><h2>Compare players</h2>${searchBox("cmp", `Add a ${LG_NAME[lg]} player (up to 4)`)}<div class="chips">${ps.map((p, i) => `<button type="button" class="chip who" style="--c:var(--c${i + 1})" data-act="cmpDrop" data-v="${esc(p.n)}" aria-label="Remove ${esc(p.n)}"><i class="sw"></i>${esc(p.n)} ✕</button>`).join("")}</div>`;
  if (!ps.length) {
    const cur = curPlayer();
    return h + `<p class="empty">Add two or more players to put them side by side.</p>${cur ? `<div class="chips"><button type="button" class="chip" data-act="pick" data-target="cmp" data-lg="${lg}" data-v="${esc(cur.n)}">Start with ${esc(cur.n)}</button></div>` : ""}</section>`;
  }
  const stats = STAT_LIST[lg].filter(s => ps.some(p => statsFor(p).includes(s))), stat = stats.includes(S.stat) ? S.stat : mainStat(ps[0]);
  const line = S.line ?? defaultLine(ps[0], stat).line, n = S.win === "all" ? 999 : +S.win;
  h += `${chips(stats.map(s => [s, STAT_NAME[s]]), stat, "stat", "scroll")}${lineRow(ps[0], stat, line)}${chips([[5, "Last 5"], [10, "Last 10"], [20, "Last 20"], ["all", "Season"]], S.win, "win")}</section>`;
  const rows = ps.map(p => ({ p, es: p.e.slice(-n), s: summary(lg, p.e.slice(-n), stat, line), season: summary(lg, p.e, stat, line), r: summary(lg, p.e.slice(-RECENT[lg]), stat, line) }));
  const hasMin = d.ci.MIN != null;
  const metric = (lab, f) => `<tr><th>${lab}</th>${rows.map(f).join("")}</tr>`;
  h += `<section class="card"><div class="scrollX"><table class="grid cmp"><thead><tr><th>${STAT_NAME[stat]}</th>${rows.map((r, i) => `<th style="--c:var(--c${i + 1})"><i class="sw"></i>${esc(r.p.n)}<small class="blk">${r.p.t}${r.p.p ? " · " + r.p.p : ""}</small></th>`).join("")}</tr></thead><tbody>
    ${metric("Games", r => `<td>${r.s.n}</td>`)}${metric("Average", r => `<td><b>${fmt(r.s.avg)}</b></td>`)}${metric("Middle game", r => `<td>${fmt(r.s.med)}</td>`)}
    ${metric(`Over ${line}`, r => rateCell(r.s.t))}${metric(`Last ${RECENT[lg]} average`, r => `<td>${fmt(r.r.avg)}</td>`)}${metric("Season average", r => `<td>${fmt(r.season.avg)}</td>`)}
    ${metric("Bad night (1 in 10)", r => `<td>${fmt(r.s.p10)}</td>`)}${metric("Big night (1 in 10)", r => `<td>${fmt(r.s.p90)}</td>`)}${metric("Game to game swing", r => `<td>±${fmt(r.s.sd)}</td>`)}
    ${hasMin ? metric("Minutes", r => `<td>${fmt(mean(r.es.map(e => e.v[3 + d.ci.MIN])))}</td>`) : ""}
    ${metric("Book's last line", r => { const b = lastBookLine(r.p, stat); return `<td>${b ? b.line : "–"}</td>`; })}
  </tbody></table></div></section>`;
  h += `<section class="card"><h3>Range of results</h3><p class="sub">Box is the middle half of games, the tick is the middle game, the thin line runs from a bad night to a big one. Dots are single games.</p>${rangeStrips(rows, line, W)}</section>`;
  h += `<section class="card"><h3>Recent games</h3>${linesChart(rows.map(r => ({ name: r.p.n, vals: r.s.vals.slice(-20) })), line, W)}</section>`;
  if (ps.length >= 2) {
    const [a, b] = ps, bm = new Map(b.e.map(e => [e.gi, e])), both = a.e.filter(e => bm.has(e.gi));
    if (both.length) {
      const av = both.map(e => sv(lg, e, stat)), bv = both.map(e => sv(lg, bm.get(e.gi), stat)), more = av.filter((x, i) => x > bv[i]).length, same = both[0].team === bm.get(both[0].gi).team;
      h += `<section class="card"><h3>${esc(a.n)} and ${esc(b.n)} in the same game</h3><p class="sub">${both.length} games ${same ? "as teammates" : "on the same floor or field"}. ${esc(a.n)} averaged ${fmt(mean(av))}, ${esc(b.n)} ${fmt(mean(bv))}; ${esc(a.n)} had more in ${more} of ${both.length}.</p></section>`;
    }
  }
  return h + NOTE;
}

// ---------- Movers ----------
function viewMovers(W) {
  const lg = S.lg, d = DB[lg], R = RECENT[lg], nfl = lg === "nfl";
  const kinds = [["minUp", nfl ? "More touches" : "Minutes up"], ["minDown", nfl ? "Fewer touches" : "Minutes down"], ["hot", "Running hot"], ["cold", "Running cold"]];
  if (lg !== "nhl") kinds.push(["over", "Over the book in a row"], ["under", "Under the book in a row"]);
  kinds.push(["steady", "Steadiest"]);
  const kind = kinds.some(k => k[0] === S.mov) ? S.mov : "minUp", needStat = !/^min/.test(kind);
  const stats = STAT_LIST[lg].filter(s => s !== "MIN"), stat = stats.includes(S.movStat) ? S.movStat : stats[0];
  const rows = movers(lg, kind, stat, S.movNext), s = needStat ? stat : nfl ? "TOUCH" : "MIN";
  const explain = {
    minUp: `Biggest rise in ${nfl ? "carries plus catches" : "minutes"} over the last ${R} games against the player's games before that.`, minDown: `Biggest drop in ${nfl ? "carries plus catches" : "minutes"} over the last ${R} games against the games before that.`,
    hot: `Last ${R} games furthest above the player's own earlier average, measured in his usual game-to-game swing.`, cold: `Last ${R} games furthest below the player's own earlier average.`,
    over: "Most straight games over DraftKings' last line. A long run says the book was slow; it does not say the next one goes over.", under: "Most straight games under DraftKings' last line.",
    steady: "Smallest game-to-game swing for the size of the average."
  }[kind];
  let h = `<section class="card controls"><h2>Movers</h2><p class="sub">${explain}</p>${chips(kinds, kind, "mov", "scroll")}${needStat ? chips(stats.map(x => [x, STAT_NAME[x]]), stat, "movStat", "scroll") : ""}${chips([["all", "Everyone"], ["next", "Playing next"]], S.movNext ? "next" : "all", "movNext")}</section>`;
  if (!rows.length) return h + `<section class="card"><p class="empty">Nobody fits right now.</p></section>`;
  const streaky = kind === "over" || kind === "under";
  const heads = streaky ? ["In a row", "Avg gap to the line"] : kind === "steady" ? ["Average", "Swing"] : [`Last ${R}`, "Before"];
  h += `<section class="card"><div class="scrollX"><table class="grid mov"><thead><tr><th>Player</th><th>${heads[0]}</th><th>${heads[1]}</th>${streaky || kind === "steady" ? "" : "<th>Change</th>"}<th>Last 10 ${STAT_SHORT[s] || s}</th></tr></thead><tbody>${rows.map(r => `<tr class="taprow" data-act="pick" data-target="main" data-lg="${lg}" data-v="${esc(r.p.n)}" data-stat="${s}"><th>${esc(r.p.n)} <small>${r.p.t}${r.p.p ? " · " + r.p.p : ""}</small></th><td><b>${streaky ? r.a : fmt(r.a)}</b></td><td>${streaky ? signed(r.b) : kind === "steady" ? "±" + pct(r.b) : fmt(r.b)}</td>${streaky || kind === "steady" ? "" : `<td><b>${signed(r.a - r.b)}</b></td>`}<td>${spark(r.vals, null)}</td></tr>`).join("")}</tbody></table></div></section>`;
  return h + NOTE;
}

// ---------- Slate ----------
let slateCache = {};
function viewSlate(W) {
  const lg = S.lg, d = DB[lg], ups = d.meta.upcoming;
  if (!ups.length) return `<section class="card"><p class="empty">No ${LG_NAME[lg]} games in the next few days.</p></section>`;
  const all = slateCache[lg] ||= slateRows(lg);
  const games = ups.filter(u => all.some(r => r.u === u));
  const stats = STAT_LIST[lg].filter(s => all.some(r => r.stat === s));
  const g = games.some(u => u.id === S.slGame[lg]) ? S.slGame[lg] : "all", stat = stats.includes(S.slStat[lg]) ? S.slStat[lg] : "all";
  const q = (S.slQ || "").toLowerCase();
  let rows = all.filter(r => (g === "all" || r.u.id === g) && (stat === "all" || r.stat === stat) && (!q || r.p.n.toLowerCase().includes(q) || r.p.t.toLowerCase() === q));
  if (S.slMin) rows = rows.filter(r => r.all.n >= 10);
  const key = S.slSort, dir = S.slDir, val = { l5: r => r.l5.rate ?? -1, l10: r => r.l10.rate ?? -1, all: r => r.all.rate ?? -1, vo: r => r.vo.n ? r.vo.rate : -1, ha: r => r.ha.n ? r.ha.rate : -1, gap: r => r.avg10 - r.line, st: r => r.st ? (r.st.side === "O" ? r.st.n : r.st.side === "U" ? -r.st.n : 0) : 0 }[key];
  if (val) rows = [...rows].sort((a, b) => (val(b) - val(a)) * dir || b.all.n - a.all.n);
  else rows = [...rows].sort((a, b) => (a.u.at < b.u.at ? -1 : a.u.at > b.u.at ? 1 : 0) || (a.p.t < b.p.t ? -1 : a.p.t > b.p.t ? 1 : 0) || b.w - a.w || STAT_LIST[lg].indexOf(a.stat) - STAT_LIST[lg].indexOf(b.stat));
  const shown = rows.slice(0, S.slAll ? 2000 : 120);
  let prev = null;
  const th = (k, lab, tip) => `<th class="sort${key === k ? " cur" : ""}" data-act="slSort" data-v="${k}" title="${tip}" tabindex="0">${lab}${key === k ? (dir > 0 ? " ▾" : " ▴") : ""}</th>`;
  const posted = all.filter(r => r.from === "posted").length, src = all.some(r => r.from === "last") ? " Where a game has no lines up yet, the row uses the book's last line for that player and is marked “last”." : all.some(r => r.from === "middle") ? " No lines are saved for this league, so each row uses a line just under the middle of the player's last 20 games." : "";
  let h = `<section class="card controls"><h2>${LG_NAME[lg]} slate: every line against the player's own games</h2><p class="sub">${posted} posted DraftKings lines.${src} Tap a column to sort, tap a row to open the player at that line.</p>
    ${chips([["all", "All games"], ...games.map(u => [u.id, `${u.away} @ ${u.home}`, ` title="${when(u.at)}"`])], g, "slGame", "scroll")}
    ${chips([["all", "All markets"], ...stats.map(s => [s, STAT_NAME[s]])], stat, "slStat", "scroll")}
    <div class="filterRow"><input type="search" id="slQ" placeholder="Filter by player or team" value="${esc(S.slQ || "")}" aria-label="Filter by player or team">${chips([["1", "10 or more games only"]], S.slMin ? "1" : "", "slMin")}</div></section>`;
  h += `<section class="card"><div class="scrollX"><table class="grid slate"><thead><tr><th class="sort${!val ? " cur" : ""}" data-act="slSort" data-v="game" tabindex="0">Player</th><th>Market</th><th>Line</th>${th("l5", "L5", "Over rate, last 5 games")}${th("l10", "L10", "Over rate, last 10 games")}${th("all", "Season", "Over rate, all saved games")}${th("vo", "vs Opp", "Over rate against this opponent this season")}${th("ha", "Here", "Over rate at home if the next game is at home, on the road if not")}${th("gap", "L10 avg", "Average of the last 10 games, and how far it sits from the line")}${th("st", "Run", "Straight overs or unders, latest first")}<th>Last 10</th></tr></thead><tbody>${shown.map(r => { const inj = d.meta.inj[r.p.n], again = !val && prev === r.p; prev = r.p; return `<tr class="taprow${again ? " again" : ""}" data-act="pick" data-target="main" data-lg="${lg}" data-v="${esc(r.p.n)}" data-stat="${r.stat}" data-line="${r.line}"><th>${esc(r.p.n)}${inj ? ` <em class="injTag" title="${esc(inj[1])}">${esc(inj[0])}</em>` : ""}<small>${r.p.t} ${r.home ? "vs" : "@"} ${r.opp}</small></th><td>${STAT_SHORT[r.stat] || r.stat}</td><td><b>${r.line}</b>${r.from !== "posted" ? `<small>${r.from === "last" ? "last" : "middle"}</small>` : r.price != null ? `<small>${price(r.price)}</small>` : ""}</td>${rateCell(r.l5)}${rateCell(r.l10)}${rateCell(r.all)}${rateCell(r.vo)}${rateCell(r.ha)}<td>${fmt(r.avg10)}<small>${signed(r.avg10 - r.line)}</small></td><td class="${r.st && r.st.n >= 3 ? (r.st.side === "O" ? "hitT" : r.st.side === "U" ? "missT" : "") : ""}">${r.st ? (r.st.side === "P" ? "–" : `${r.st.n} ${r.st.side === "O" ? "over" : "under"}`) : "–"}</td><td>${spark(r.p.e.map(e => sv(lg, e, r.stat)), r.line)}</td></tr>`; }).join("")}</tbody></table></div>${rows.length > shown.length ? `<button type="button" class="more" data-act="slAll">Show all ${rows.length} lines</button>` : ""}${!rows.length ? `<p class="empty">Nothing matches.</p>` : ""}</section>`;
  return h + NOTE;
}
