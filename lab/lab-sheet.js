// Player Lab: the Sheet, the first page. Every line for the coming games as one list, with what changed marked on each row
// (minutes, a teammate out, a soft or tough defense, a run against the book, a moved line), and a short answer for the
// row you tap. The wide sortable table it replaced is still one tap away ("Every column").

const SHEET_CAP = 80;
const SHEET_ONLY = [["min", "Minutes up"], ["out", "Teammate out"], ["soft", "Soft defense"], ["run", "3+ in a row"], ["moved", "Line moved"]];
const SHEET_SORT = [["game", "Game time"], ["l10", "Last 10 over"], ["all", "Season over"], ["gap", "Model minus needs"], ["st", "Longest run"]];
const sheetCache = {}, sheetDefs = {};

// The slate's rows for one market, with the Model's chance, what the price needs, and the facts the tags come from.
function sheetRows(lg, stat) {
  const key = lg + "|" + stat;
  if (sheetCache[key]) return sheetCache[key];
  const d = DB[lg], base = slateCache[lg] ||= slateRows(lg), R = RECENT[lg], per = {};
  const useStat = d.ci.MIN != null ? "MIN" : lg === "nfl" ? "TOUCH" : null;
  const lead = {};   // team -> its six most used players: only their absence earns a tag
  const leads = t => lead[t] ||= new Set(Object.keys(d.roster[t] || {}).map(n => d.byName[n]).filter(q => q && q.t === t && q.e.length).sort((a, b) => weight(b) - weight(a)).slice(0, 6).map(q => q.n));
  const info = (p, u) => per[p.n] ||= (() => {
    let dmin = null;
    if (useStat) { const m = p.e.map(e => sv(lg, e, useStat)); if (m.length >= R + (lg === "nfl" ? 4 : 5)) dmin = mean(m.slice(-R)) - mean(m.slice(0, -R)); }
    const mp = modelFor(p), game = d.model && d.model.games ? d.model.games[u.id] : null;
    let out = null;
    if (game) for (const o of game.out) {
      const mate = d.byName[o[1]];
      if (o[0] !== p.t || o[1] === p.n || !mate || !leads(p.t).has(o[1]) || !((d.roster[p.t] || {})[o[1]] >= 3)) continue;
      let wo = 0;
      for (const e of p.e) if (e.team === p.t && !d.played[e.gi][e.team].has(o[1])) wo++;
      if (wo >= 3 && (!out || weight(mate) > out.w)) out = { name: o[1], w: weight(mate) };
    }
    const inj = mp && mp.st ? mp.st.replace(/\s*\(.*$/, "") : d.meta.inj[p.n] ? d.meta.inj[p.n][0] : null;
    return { dmin, out, inj, mp };
  })();
  return sheetCache[key] = base.filter(r => r.stat === stat).map(r => {
    const p = r.p, i = info(p, r.u), ms = i.mp && i.mp.s ? i.mp.s[stat] : null, mc = ms ? modelChance(ms, r.line) : null;
    let dr = null;
    if (stat !== "MIN") {
      const pos = POS_LIST[lg].includes(p.p) ? p.p : "ALL", df = sheetDefs[key + pos] ||= defense(lg, stat, pos), x = df.rows.find(q => q.team === r.opp);
      if (x) dr = { rank: x.rank, of: df.rows.length };
    }
    const l = r.from === "posted" ? r.u.lines.find(q => q[0] === p.n && q[2] === stat) : null, open = l && l[8] && l[8][0] ? l[8][0][1] : null;
    const third = dr ? Math.max(3, Math.round(dr.of / 6)) : 0;
    return {
      ...r, model: mc ? mc.over : null, need: r.price != null ? implied(r.price) : null, dmin: i.dmin, out: i.out, inj: i.inj, dr, open,
      last10: p.e.slice(-10).map(e => sv(lg, e, stat)),
      is: {
        min: i.dmin != null && i.dmin >= (lg === "nfl" ? 3 : 4), down: i.dmin != null && i.dmin <= (lg === "nfl" ? -3 : -4), out: !!i.out,
        soft: !!dr && dr.rank <= third, tough: !!dr && dr.rank > dr.of - third, run: r.from !== "middle" && !!r.st && r.st.side !== "P" && r.st.n >= 3, moved: open != null && open !== r.line
      }
    };
  });
}
function sheetStat(lg) {
  const base = slateCache[lg] ||= slateRows(lg), stats = STAT_LIST[lg].filter(s => base.some(r => r.stat === s));
  return stats.includes(S.shStat[lg]) ? S.shStat[lg] : stats[0];
}
function sheetTags(r, lg) {
  const t = [], unit = lg === "nfl" ? "Touches" : "Minutes";
  if (r.inj) t.push([esc(r.inj), "warn"]);
  if (r.is.out) t.push([`${esc(r.out.name.split(" ").slice(1).join(" ") || r.out.name)} out`]);
  if (r.is.min || r.is.down) t.push([`${unit} ${signed(r.dmin)}`]);
  if (r.is.soft) t.push([`Soft defense, ${r.dr.rank} of ${r.dr.of}`]);
  if (r.is.tough) t.push([`Tough defense, ${r.dr.rank} of ${r.dr.of}`]);
  if (r.is.run) t.push([`${r.st.n} ${r.st.side === "O" ? "overs" : "unders"} in a row`]);
  if (r.is.moved) t.push([`Opened ${r.open}`]);
  if (r.from === "last") t.push(["Book's last line"]);
  if (r.from === "middle") t.push(["No book line"]);
  return t.slice(0, 3).map(([s, c]) => `<span class="shTag${c ? " " + c : ""}">${s}</span>`).join("");
}
function sheetDots(vals, line) {
  const o = vals.filter(v => v > line).length;
  return `<span class="dots" role="img" aria-label="Over in ${o} of the last ${vals.length} games, oldest first">${vals.map(v => `<i class="${v > line ? "o" : v < line ? "u" : "p"}"></i>`).join("")}</span>`;
}

// The short answer for one row. The full Answer page is one tap further.
function sheetPane(r, W) {
  const p = r.p, lg = p.lg, side = S.side === "under" ? "under" : "over", over = side === "over";
  const a = answerData(p, r.stat, r.line, side), b = a.book, last = p.n.split(" ").slice(1).join(" ") || p.n;
  const need = b.price != null ? implied(b.price) : null, inCmp = (S.cmp[lg] || []).includes(p.n);
  const outs = a.outs.filter(o => o.wo && o.wo.n).slice(0, 3);
  return `<section class="card shPane" id="shPane" aria-live="polite">
    <p class="shWhere"><span class="tm" style="--team:${teamColor(lg, p.t)}">${p.t}</span> ${r.home ? "vs" : "at"} ${r.opp} · ${when(r.u.at)}</p>
    <h2>${esc(p.n)}</h2>
    <div class="shAsk"><div class="seg2" role="group" aria-label="Side"><button type="button" data-act="side" data-v="over" aria-pressed="${over}">Over</button><button type="button" data-act="side" data-v="under" aria-pressed="${!over}">Under</button></div><strong>${r.line} ${STAT_NAME[r.stat]}</strong>${b.price != null ? `<span>${esc(b.at || "DraftKings")} ${price(b.price)}</span>` : ""}</div>
    <div class="tiles three">${tile("Model", a.chance != null ? pct(a.chance) : "–", a.chance == null ? (a.mp ? "No number for this market" : "Not simulated yet") : "")}${tile("Needs", need != null ? pct(need) : "–", need == null ? "No price saved" : `at ${price(b.price)}`, "need")}${tile(`Last ${a.t10.n}`, a.t10.n ? `${a.hits(a.t10)} of ${a.t10.n}` : "–", `season ${a.hits(a.ts)} of ${a.ts.n}`)}</div>
    ${barChart(lg, p.e.slice(-10), r.stat, r.line, W)}<p id="barInfo" class="barInfo">Tap a bar for that game.</p>
    ${a.A.length ? `<div class="shWhy main"><span>Main reason against</span>${a.A[0][1]}</div>` : ""}
    ${a.F.length ? `<div class="shWhy"><span>Best reason for</span>${a.F[0][1]}</div>` : `<div class="shWhy"><span>Reasons for</span>Nothing in the saved data argues for the ${side}.</div>`}
    ${outs.length ? `<div class="shOuts"><span>Out for ${esc(teamName(lg, p.t))}</span>${outs.map(o => `<p><b>${esc(o.name)}</b><em>${fmt(o.wo.avg)} without (${o.wo.n}) · ${fmt(o.w.avg)} with</em></p>`).join("")}</div>` : ""}
    <div class="chips"><button type="button" class="chip" data-act="shOpen" aria-pressed="true">Full answer</button><button type="button" class="chip" data-act="shCmp" data-v="${esc(p.n)}" ${inCmp ? "disabled" : ""}>${inCmp ? "In compare" : "Add to compare"}</button><a class="chip link" target="_top" href="../#player-${lg}-${encodeURIComponent(p.n)}-${p.t}">${esc(last)}'s page</a></div>
  </section>`;
}

function viewSheet(W) {
  const lg = S.lg, d = DB[lg], ups = d.meta.upcoming;
  if (!ups.length) return `<section class="card"><p class="empty">No ${LG_NAME[lg]} games in the next few days.</p></section>`;
  if (S.shTable) return `<div class="chips"><button type="button" class="chip" data-act="shTable">Back to the sheet</button></div>` + viewSlate(W);
  const base = slateCache[lg] ||= slateRows(lg);
  if (!base.length) return `<section class="card"><p class="empty">No lines to show for the coming ${LG_NAME[lg]} games yet.</p></section>`;
  const stats = STAT_LIST[lg].filter(s => base.some(r => r.stat === s)), stat = sheetStat(lg);
  // games that have started drop off the sheet: their lines are no longer on offer
  const now = Date.now(), notYet = u => Date.parse(u.at.length === 17 ? u.at.replace("Z", ":00Z") : u.at) > now, withRows = ups.filter(u => base.some(r => r.u === u));
  const games = withRows.some(notYet) ? withRows.filter(notYet) : withRows, g = games.some(u => u.id === S.shGame[lg]) ? S.shGame[lg] : "all";
  const mine = sheetRows(lg, stat), inPlay = mine.filter(r => g === "all" ? games.includes(r.u) : r.u.id === g);
  const filters = SHEET_ONLY.filter(([k]) => inPlay.some(r => r.is[k])), only = S.shOnly.filter(k => filters.some(o => o[0] === k));
  let rows = inPlay.filter(r => only.every(k => r.is[k]));
  const sortKey = SHEET_SORT.some(s => s[0] === S.shSort) ? S.shSort : "game";
  const val = { l10: r => r.l10.rate ?? -1, all: r => r.all.rate ?? -1, gap: r => r.model != null && r.need != null ? r.model - r.need : -9, st: r => r.st ? r.st.n : 0 }[sortKey];
  rows = [...rows].sort(val ? (a, b) => val(b) - val(a) || b.w - a.w : (a, b) => (a.u.at < b.u.at ? -1 : a.u.at > b.u.at ? 1 : 0) || (a.u.id < b.u.id ? -1 : a.u.id > b.u.id ? 1 : 0) || b.w - a.w);
  const shown = rows.slice(0, S.shAll ? 5000 : SHEET_CAP), wide = W > 700;
  // the row whose answer is open: the one tapped, or on a wide screen the first one
  const sel = S.shSel[lg];
  let cur = sel && sel.stat === stat ? shown.find(r => r.p.n === sel.n) : null;
  if (!cur && wide && !sel && shown.length) cur = shown[0];
  if (cur && (S.player[lg] !== cur.p.n || S.stat !== stat || S.line !== cur.line)) { S.player[lg] = cur.p.n; S.stat = stat; S.line = cur.line; }
  const mineNow = base.filter(r => games.includes(r.u)), posted = mineNow.filter(r => r.from === "posted").length;
  const src = mineNow.some(r => r.from === "last") ? " Games with no lines up yet use the book's last line for each player." : mineNow.some(r => r.from === "middle") ? " No book lines are saved for this league, so each row uses a line just under the middle of the player's last 20 games." : "";
  let h = `<section class="card controls"><h2>${LG_NAME[lg]} sheet: every line, and what changed</h2><p class="sub">${posted ? `${posted} posted DraftKings lines.` : ""}${src} The squares are his last 10 games against the line, oldest first. Tap a row for the short answer.</p>
    ${chips([["all", `All ${games.length} games`], ...games.map(u => [u.id, `${u.away} @ ${u.home}`, ` title="${when(u.at)}"`])], g, "shGame", "scroll")}
    ${chips(stats.map(s => [s, STAT_NAME[s]]), stat, "shStat", "scroll")}
    ${filters.length ? `<div class="shOnly"><span>Show only</span>${chips(filters.map(([k, n]) => [k, k === "min" && lg === "nfl" ? "Touches up" : n]), only, "shOnly", "scroll")}</div>` : ""}
    <div class="filterRow"><label for="shSort">Sort by</label><select id="shSort">${SHEET_SORT.map(([k, n]) => `<option value="${k}"${k === sortKey ? " selected" : ""}>${n}</option>`).join("")}</select><button type="button" class="chip" data-act="shTable">Every column</button></div></section>`;
  if (!rows.length) return h + `<section class="card"><p class="empty">No ${STAT_NAME[stat].toLowerCase()} line fits these filters.</p></section>` + NOTE;
  const paneW = wide ? Math.max(280, Math.round((W + 34) * 0.4) - 50) : W;
  let prev = null, list = `<div class="shRow shHead" aria-hidden="true"><span>Player</span><span>Line</span><span class="wideOnly">Last 10</span><span class="wideOnly">Over</span><span>Model<i class="narrowOnly">DK needs</i></span><span class="wideOnly">DK needs</span></div>`;
  for (const r of shown) {
    if (!val && r.u !== prev) { prev = r.u; list += `<div class="shGame"><span class="tm" style="--team:${teamColor(lg, r.u.away)}">${r.u.away}</span> at <span class="tm" style="--team:${teamColor(lg, r.u.home)}">${r.u.home}</span><small>${when(r.u.at)}${r.u.total != null ? ` · total ${r.u.total}` : ""}</small></div>`; }
    const on = r === cur, tags = sheetTags(r, lg), dots = sheetDots(r.last10, r.line);
    list += `<div class="shRow taprow${on ? " on" : ""}" data-act="shSel" data-v="${esc(r.p.n)}" tabindex="0" role="button" aria-expanded="${on}">
      <div class="who"><b>${esc(r.p.n)}</b> <small>${val ? r.p.t + " " : ""}${r.p.p || ""}</small><div class="narrowOnly dotLine">${dots}<small>${r.l10.o} of ${r.l10.n}</small></div>${tags ? `<div class="tags">${tags}</div>` : ""}</div>
      <div class="num"><b>${r.line}</b><small>${r.price != null ? price(r.price) : r.from === "posted" ? "" : "–"}</small></div>
      <div class="wideOnly">${dots}</div><div class="num wideOnly">${r.l10.o}/${r.l10.n}</div>
      <div class="num"><b>${r.model != null ? pct(r.model) : "–"}</b><small class="narrowOnly">${r.need != null ? pct(r.need) : ""}</small></div><div class="num wideOnly dim">${r.need != null ? pct(r.need) : "–"}</div>
    </div>`;
    if (on && !wide) list += sheetPane(r, W);
  }
  if (rows.length > shown.length) list += `<div class="shMore"><button type="button" class="chip" data-act="shAll">Show all ${rows.length}</button></div>`;
  h += `<div class="shGrid${wide && cur ? " split" : ""}"><section class="card shList">${list}</section>${wide && cur ? sheetPane(cur, paneW) : ""}</div>`;
  return h + `<p class="fine">Model is the Model's chance of the over. DK needs is how often the over must happen to break even at DraftKings' price on the row. The short answer uses the best saved price of any book, so its Needs can be lower. The Model has matched the book's accuracy on graded lines and has not beaten it, so a gap between the two is not a pick.</p>` + NOTE;
}
// After each draw on a wide screen: bring the answer level with its row, since the site's own page does the scrolling.
function sheetAfter() {
  const pane = document.getElementById("shPane"), row = document.querySelector(".shRow.on"), list = document.querySelector(".shList");
  if (!pane || !row || !list || pane.parentNode === list) return;
  pane.style.marginTop = Math.max(0, Math.min(row.offsetTop - list.offsetTop - 90, list.offsetHeight - pane.offsetHeight)) + "px";
}
