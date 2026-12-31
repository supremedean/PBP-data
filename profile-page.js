// The player and team pages' betting sections on the main site: one call first, then every line once, then the numbers behind it.
// It works nothing out about a game that the Board doesn't: rows and edges come from SimPage, prices from the price file.
// The page (template.html) passes in what it knows: escapeHtml, names, the player's saved games. Never loaded on the work page.
var ProfilePage = (() => {
  // The edge here is the model's chance, after it is pulled toward the book's line, less the chance the best price needs.
  // That is not the gap the Record page grades (the model alone against DraftKings), so nothing here is called a bet.
  // Under LEAN the model and the price say the same thing.
  const LEAN = .02;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const p1 = v => (v * 100).toFixed(1) + "%", pts = v => (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(1);
  const num = (v, stat) => v == null ? "—" : v >= 100 || /Y$/.test(stat || "") ? v.toFixed(0) : v.toFixed(1);
  const tierOf = r => r.late ? "moved" : r.edge >= LEAN ? "lean" : "none";
  const WORD = { lean: "Lean", none: "No edge", moved: "Line moved" };
  const chip = t => `<span class="ppTier ${t}">${WORD[t]}</span>`;
  const sideWord = s => s === "over" ? "Over" : "Under";
  // The worst price that would still leave a lean, or null when no price could.
  const leanFrom = chance => chance - LEAN > .02 ? Odds.fair(chance - LEAN) : null;
  // Model chance as a bar, with a tick at the chance the price needs. The scale is the middle of the range, where every prop sits.
  function meter(chance, needs) {
    const lo = .3, hi = .7, at = v => Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100));
    return `<span class="ppMeter" role="img" aria-label="Model chance ${p1(chance)}, the price needs ${p1(needs)}"><i style="width:${at(chance).toFixed(1)}%"></i><u style="left:${at(needs).toFixed(1)}%"></u></span>`;
  }
  // The last ten games against a line, newest last: one square a game on the side shown.
  function dots(values, line, side) {
    const last = values.slice(0, 10).reverse(); if (!last.length) return "";
    const hit = v => side === "over" ? v > line : v < line, n = last.filter(hit).length;
    return `<span class="ppDots" role="img" aria-label="${sideWord(side)} in ${n} of last ${last.length}">${last.map(v => `<i class="${v === line ? "push" : hit(v) ? "hit" : "miss"}"></i>`).join("")}<small>${n} of ${last.length}</small></span>`;
  }
  // The model's results for one stat as bars, split at the line. side is the side the row is about.
  function spread(x, line, side, stat) {
    if (!x?.n?.length) return "";
    const all = x.n.reduce((a, b) => a + b, 0), lo = x.from + x.n.findIndex((_, i) => x.n.slice(0, i + 1).reduce((a, b) => a + b, 0) >= all * .01);
    let top = x.from + x.n.length - 1, seen = 0; for (let i = x.n.length - 1; i >= 0; i--) { seen += x.n[i]; if (seen >= all * .01) { top = x.from + i; break; } }
    const span = Math.max(1, top - lo + 1), step = Math.ceil(span / 36), bars = [];
    for (let a = lo; a <= top; a += step) { let n = 0; for (let v = a; v < a + step; v++) n += x.n[v - x.from] || 0; bars.push({ a, b: a + step - 1, n }); }
    const max = Math.max(...bars.map(b => b.n)), w = 320, h = 92, base = 70, unit = w / bars.length, X = v => (v - lo) / step * unit;
    const body = bars.map((b, i) => { const t = b.n / max * 58, mid = (b.a + b.b) / 2, on = side === "over" ? mid > line : mid < line; return `<rect class="${on ? "on" : "off"}" x="${(i * unit + .5).toFixed(1)}" y="${(base - t).toFixed(1)}" width="${Math.max(1, unit - 1).toFixed(1)}" height="${t.toFixed(1)}" rx="1.5"/>`; }).join("");
    const lx = Math.max(2, Math.min(w - 2, X(Math.floor(line) + 1))), tx = Math.max(2, Math.min(w - 2, X(x.mean + .5)));
    const label = (px, y, s, c) => `<text class="${c}" x="${Math.max(28, Math.min(w - 28, px)).toFixed(1)}" y="${y}" text-anchor="middle">${esc(s)}</text>`;
    return `<svg class="ppSpread" viewBox="0 0 ${w} ${h}" role="img" aria-label="Model results: middle half ${num(x.q[1], stat)} to ${num(x.q[3], stat)}, line ${line}"><line class="ref" x1="${lx.toFixed(1)}" x2="${lx.toFixed(1)}" y1="14" y2="${base}"/>${body}<line class="axis" x1="0" x2="${w}" y1="${base}" y2="${base}"/><path class="mean" d="M${tx.toFixed(1)} ${base + 2}l-4 6h8z"/>${label(lx, 10, "Line " + line, "strong")}${label(tx, h - 2, "Model " + num(x.mean, stat), "")}</svg>`;
  }
  // How the model got to its number, one step a line. The game file keeps each step's change to the average.
  const signedNum = (v, stat) => (v >= 0 ? "+" : "−") + num(Math.abs(v), stat);
  function stepsHtml(file, id, stat) {
    const f = file.factors, list = f?.players?.[id]?.[stat]; if (!Array.isArray(list) || list.length < 2) return "";
    const from = f.labels.length - list.length, small = v => Math.abs(v) < .05;
    return `<div class="ppStepsBox"><h3>How the model got there</h3><ol class="ppSteps">${list.map((v, i) => `<li${i && small(v) ? ' class="flat"' : ""}><span>${esc(f.labels[from + i])}</span><b>${i ? (small(v) ? "no change" : signedNum(v, "x")) : num(v, stat)}</b></li>`).join("")}</ol></div>`;
  }
  const slip = (costs, id, stat, book, side) => {
    const key = Object.entries(costs.books || {}).find(([, name]) => name === book || name.replace(" Bet (Ontario)", " (ON)") === book)?.[0];
    const url = (id ? costs.slips?.players?.[id]?.[stat]?.[key] : costs.slips?.game?.[stat]?.[key])?.[side === "over" || side === "home" ? 0 : 1] || costs.links?.[key];
    return /^https:\/\//.test(url || "") ? url : null;
  };
  const betLink = (url, book) => url ? `<a class="ppGo" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Open at ${esc(book)} ↗</a>` : "";

  // ---------- player ----------
  // c: { file, costs, id, held, heldText, name, names (stat → market name), values(stat) → his results newest first or [],
  //      opp ("vs Miami Heat"), when, readAt, open (stat of the open row), all (show every row), simHref(stat) }
  const OUT = /^out|injured reserve|suspen/i, sitting = c => !!c.hurt && OUT.test(c.hurt.status);
  // No side, edge or slip link is shown for a player listed out, or before the injury list has been read.
  const quiet = c => sitting(c) || !!c.wait;
  function playerRows(c) {
    const d = SimPage.current(c.file, c.costs), p = d.players.find(p => p.id === c.id), bare = quiet(c);
    return SimPage.playerLines(c.file, c.costs, c.id, c.held).filter(r => c.names[r.stat]).map(r => bare ? { stat: r.stat, line: r.line, books: r.books } : r).map(r => {
      const x = p?.stats?.[r.stat], yes = SimPage.yesOnly(r.stat, r.books);
      return { ...r, x, yes, name: c.names[r.stat], tier: r.side ? tierOf(r) : null, needs: r.side ? SimPage.implied(r.price) : null, values: yes ? [] : c.values(r.stat) };
    });
  }
  const title = r => r.yes ? r.name : `${r.side ? sideWord(r.side) + " " : ""}${r.line} ${r.name}`;
  function callCard(c, rows) {
    const e = esc, ranked = rows.filter(r => r.side && !r.late), best = ranked[0], kicker = `<p class="ppKicker">The call${c.opp ? ` · ${e(c.opp)}` : ""}${c.when ? ` · ${e(c.when)}` : ""}</p>`;
    const pl = c.file.players.find(p => p.id === c.id), sits = sitting(c);
    const doubt = sits ? "" : c.hurt ? `<p class="ppWarn"><b>${e(c.hurt.status)}</b>${c.hurt.injury ? " · " + e(c.hurt.injury) : ""}${pl?.p_play != null && pl.p_play < .97 ? `. The model gives him a ${Math.round(pl.p_play * 100)}% chance to play` : ""}. Check that he's playing before you bet.</p>` : pl?.p_play != null && pl.p_play < .97 ? `<p class="ppWarn">The model gives him a <b>${Math.round(pl.p_play * 100)}%</b> chance to play. Check that he's playing before you bet.</p>` : "";
    if (sits) return `<section class="panel ppCall none">${kicker}<div class="ppHead"><strong>No call: listed ${e(c.hurt.status.toLowerCase())}</strong></div><p class="ppSay">ESPN lists ${e(c.name)} as ${e(c.hurt.status.toLowerCase())}${c.hurt.injury ? ` (${e(c.hurt.injury.toLowerCase())})` : ""} for this game. The lines below are from the model's last run and may come down.</p></section>`;
    if (c.wait) return `<section class="panel ppCall none">${kicker}<div class="ppHead"><strong>${c.wait === "loading" ? "Checking who's playing" : "No call: injuries not checked"}</strong></div><p class="ppSay">${c.wait === "loading" ? "Reading ESPN's injury list for this game before the model's call is shown." : "ESPN's injury list for this game couldn't be read, so the page can't tell whether he plays. Refresh to try again. The lines below are prices only until then."}</p></section>`;
    if (c.held) return `<section class="panel ppCall none">${kicker}<div class="ppHead"><strong>No call right now</strong></div><p class="ppSay">${e(c.heldText)} The model runs this game again before it compares a price.</p></section>`;
    if (!best) return `<section class="panel ppCall none">${kicker}<div class="ppHead"><strong>No call yet</strong></div><p class="ppSay">${rows.some(r => r.late) ? "DraftKings moved his lines after the model last ran, which often means news it hasn't seen. The call comes back when the model runs again." : "The books have prices up, but the model doesn't put a chance on these markets."}</p></section>`;
    const t = best.tier, from = leanFrom(best.chance), hits = best.values.slice(0, 10), n = hits.filter(v => best.side === "over" ? v > best.line : v < best.line).length;
    const stats = `<dl class="ppNums"><div><dt>Model chance</dt><dd>${p1(best.chance)}</dd></div><div><dt>Price needs</dt><dd>${p1(best.needs)}</dd></div><div class="edge"><dt>Edge</dt><dd>${pts(best.edge)}</dd></div>${best.x ? `<div><dt>Model projects</dt><dd>${num(best.x.mean, best.stat)}</dd></div>` : ""}</dl>`;
    const say = t === "lean" ? `The model has this hitting ${p1(best.chance)} of the time, and ${Odds.show(best.price)} at ${e(best.book)} only needs ${p1(best.needs)}. That leaves ${pts(best.edge).slice(1)} points, his biggest edge in this game.${from != null ? ` The lean holds down to <b>${Odds.show(from)}</b>.` : ""}`
      : `The model and the books agree on ${e(c.name.split(" ").at(-1))}. His closest line is ${e(title(best))}: the model says ${p1(best.chance)} and ${Odds.show(best.price)} needs ${p1(best.needs)}.${from != null ? ` It would take <b>${Odds.show(from)}</b> or better to make it a lean.` : ""}`;
    const head = t === "none" ? `<div class="ppHead"><strong>No edge on ${e(c.name)}</strong></div>` : `<div class="ppHead">${chip(t)}<strong>${e(title(best))}</strong><span class="ppPrice"><b>${Odds.show(best.price)}</b><small>${e(best.book)}</small></span></div>`;
    return `<section class="panel ppCall ${t}">${kicker}${head}${t === "none" ? "" : stats + meter(best.chance, best.needs)}${doubt}<p class="ppSay">${say}${hits.length >= 5 && t !== "none" ? ` He went ${best.side} this line in ${n} of his last ${hits.length}.` : ""}</p>${t === "none" ? "" : `<div class="ppActs">${betLink(slip(c.costs, c.id, best.stat, best.book, best.side), best.book)}<button type="button" data-prop-open="${e(best.stat)}" data-pp-jump>Every book and the reasons</button></div>`}</section>`;
  }
  function lineRow(c, r, i, shown) {
    const e = esc, open = c.open === r.stat, side = r.side || "over", over = SimPage.bestAt(r.books, r.line, "over"), under = SimPage.bestAt(r.books, r.line, "under");
    const count = n => { const l = r.values.slice(0, n); return `${l.filter(v => side === "over" ? v > r.line : v < r.line).length} of ${l.length}`; };
    const books = [...r.books].sort((a, b) => (a.line !== r.line) - (b.line !== r.line) || a.line - b.line || SimPage.pays(b[side] ?? -1e9) - SimPage.pays(a[side] ?? -1e9));
    const what = `<span class="ppWhat"><b>${e(r.yes ? r.name : r.name)}</b><small>${r.yes ? "Yes or no" : `Line ${r.line}`}${r.x && !r.yes ? ` · Model ${num(r.x.mean, r.stat)}` : ""}</small></span>`;
    const pick = r.side ? `<span class="ppPick"><b>${r.yes ? "" : sideWord(r.side) + " "}${Odds.show(r.price)}</b><small>${e(r.book)}</small></span>` : `<span class="ppPick two"><small>${over ? `O <b>${Odds.show(over.over)}</b>` : ""} ${under ? `U <b>${Odds.show(under.under)}</b>` : ""}</small></span>`;
    const mid = r.side ? `<span class="ppMid">${meter(r.chance, r.needs)}<small>Model ${p1(r.chance)} · needs ${p1(r.needs)}</small></span>` : `<span class="ppMid"></span>`;
    const edge = r.side ? `<span class="ppEdge ${r.tier}"><b>${r.late ? "—" : pts(r.edge)}</b><small>${WORD[r.tier]}</small></span>` : `<span class="ppEdge"><small>Price only</small></span>`;
    const agree = SimPage.agreeOf(c.costs.agree, c.id, r.stat, k => (c.costs.books?.[k] || k)), from = r.side && !r.late ? leanFrom(r.chance) : null;
    const more = `<div id="pp-${i}" class="ppMore"${open ? "" : " hidden"}>
      ${r.side ? `<p>${r.late ? `DraftKings moved this line from ${r.was} after the model last ran, which often means news it hasn't seen, so the model doesn't call it. ` : ""}The model has ${e(title(r).toLowerCase())} hitting <b>${p1(r.chance)}</b> of the time. ${Odds.show(r.price)} at ${e(r.book)} needs <b>${p1(r.needs)}</b>.${from != null && r.tier === "none" ? ` It becomes a lean at <b>${Odds.show(from)}</b> or better.` : ""}</p>` : `<p>${sitting(c) ? "ESPN lists him as out, so no side is shown." : c.wait ? "No side is shown until ESPN's injury list has been read." : r.x && !r.yes ? `The model projects ${num(r.x.mean, r.stat)} against a line of ${r.line}, but it doesn't put a chance on this market, so no edge is shown.` : "The model doesn't put a chance on this market, so there is nothing to compare the price with."}</p>`}
      ${agree && agree.state !== "agree" ? `<p class="flag">${SimPage.agreeNote(agree)}</p>` : ""}
      <div class="ppTwo">${r.x && !r.yes && r.side ? `<div><h3>10,000 simulated games</h3>${spread(r.x, r.line, side, r.stat)}</div>` : ""}${r.side ? stepsHtml(c.file, c.id, r.stat) : ""}</div>
      ${r.values.length ? `<p class="ppPast">${sideWord(side)} ${r.line} in his games: ${[["last 5", 5], ["last 10", 10], ["season", 999]].map(([n, k]) => `${n} <b>${count(k)}</b>`).join(", ")}. <button type="button" class="ppLink" data-line-stat="${e(r.stat)}" data-line="${r.line}">Chart it</button></p>` : ""}
      ${SimPage.booksTable(books, r.line, r.yes, r.yes && !/TD$/.test(r.stat) ? ["Yes", "No"] : undefined)}
      <div class="lbLinks">${r.side ? betLink(slip(c.costs, c.id, r.stat, r.book, r.side), r.book) : ""}${c.simHref(r.stat) ? `<a href="${e(c.simHref(r.stat))}">Try another line</a>` : ""}</div></div>`;
    return `<li${i >= shown && !open ? " hidden" : ""}><button type="button" class="ppRow${r.side ? "" : " bare"}" data-prop-open="${e(r.stat)}" aria-expanded="${open}" aria-controls="pp-${i}">${what}${mid}${r.side && r.values.length ? dots(r.values, r.line, side) : `<span class="ppDots"></span>`}${pick}${edge}<i aria-hidden="true"></i></button>${more}</li>`;
  }
  function linesCard(c, rows) {
    if (!rows.length) return "";
    const model = rows.filter(r => r.side), rest = rows.filter(r => !r.side), order = [...model, ...rest], shown = c.all || order.length <= 7 ? order.length : Math.max(5, model.length);
    return `<section class="panel lineCard bestProps ppLines"><h2>Every line</h2><p class="ppLead">${model.length ? "The side the model leans to on each line, at the best price for it. Biggest edge first." : sitting(c) ? "Prices only, because ESPN lists him as out. These may come down." : c.wait ? "Prices only until ESPN's injury list has been read." : "Prices only. The model doesn't put a chance on these markets."}</p>
      <ul>${order.map((r, i) => lineRow(c, r, i, shown)).join("")}</ul>${order.length > shown ? `<button type="button" class="moreRows" data-all-props>Show ${order.length - shown} more${rest.length ? " with prices only" : ""}</button>` : ""}
      <p class="quiet">Edge is the model's chance minus the chance the best price needs, in points. A lean is 2 points or more. Edges haven't been shown to win: see the <a href="#sim/record/edges" data-pp-record>Record page</a>. Squares are his last ten games, newest on the right. Prices read ${esc(c.readAt)}, so check the book before you bet.</p></section>`;
  }
  // Everything the model assumed about him for this game, in one place.
  function setupCard(c) {
    const e = esc, d = c.file, p = d.players.find(p => p.id === c.id), side = p?.team, facts = [];
    if (!p) return "";
    const score = d.score && `${e(d.meta.away.abbr)} ${Math.round(d.score.away.mean)}, ${e(d.meta.home.abbr)} ${Math.round(d.score.home.mean)}`;
    if (p.p_play != null && p.p_play < .97) facts.push(["Chance to play", `${Math.round(p.p_play * 100)}%`, "warn"]);
    if (p.minutes) facts.push(["Minutes", `${p.minutes.projected.toFixed(0)} projected`, "", `${p.minutes.recent.toFixed(0)} lately`]);
    if (p.snap_share?.projected != null) facts.push(["Snaps", `${Math.round(p.snap_share.projected * 100)}% projected`, "", p.snap_share.recent == null ? "" : `${Math.round(p.snap_share.recent * 100)}% lately`]);
    if (score) facts.push(["Model's score", score]);
    if (d.meta.market?.total != null) facts.push(["Line the model ran at", `${e(d.meta.home.abbr)} ${d.meta.market.home_by > 0 ? "−" + d.meta.market.home_by : d.meta.market.home_by < 0 ? "+" + -d.meta.market.home_by : "pick"} · ${d.meta.market.total}`]);
    const out = (d.meta.out || []).filter(o => o.team === side && /out|doubt/i.test(o.status || "") && (o.per_game || 0) >= 10);
    return `<section class="panel ppSetup"><h2>${e(c.opp)}</h2><p class="when">${e(c.when)}</p><h3>What the model assumed</h3><dl>${facts.map(([k, v, cls, note]) => `<div${cls ? ` class="${cls}"` : ""}><dt>${k}</dt><dd>${v}${note ? `<small>${e(note)}</small>` : ""}</dd></div>`).join("")}</dl>
      ${(p.reasons || []).length ? `<p class="ppNote">${p.reasons.map(e).join(". ")}.</p>` : ""}
      ${out.length ? `<p class="ppNote"><b>Out for ${e(d.meta[side].abbr)}:</b> ${out.map(o => `${e(o.name)} (${o.per_game} min a game)`).join(", ")}. His numbers already allow for it.</p>` : ""}
      <div class="ppActs"><button type="button" class="primary" data-next>${e(c.nextWord)}</button></div><p class="quiet">Model ran ${e(c.ranAt)}.</p></section>`;
  }
  function player(c) {
    const rows = playerRows(c);
    return { call: callCard(c, rows), lines: linesCard(c, rows), setup: setupCard(c), any: rows.length > 0 };
  }

  // ---------- team ----------
  // c: { file, costs, held, heldText, team (abbr), home (bool), opp, when, color, names, readAt, ranAt, badge(name) }
  const lineText = v => v === 0 ? "PK" : v > 0 ? "+" + v : "−" + -v;
  // The three game lines as bets on this team's game: for each, the side the model leans to at the best price for it.
  function gameLines(c) {
    const d = c.file, g = c.costs.game || {}, us = c.home ? "home" : "away", name = s => d.meta[s].abbr, book = k => (c.costs.books?.[k] || k).replace(" Bet (Ontario)", " (ON)");
    const best = (rows, pick) => rows.map(pick).filter(r => r && SimPage.isPrice(r.price)).map(r => ({ ...r, edge: r.chance - SimPage.implied(r.price) })).sort((a, b) => b.edge - a.edge)[0] || null;
    const out = [];
    if (d.margin && g.SPREAD?.length) {
      const m = d.margin.mean;
      const b = best(g.SPREAD.flatMap(([k, line, hp, ap]) => { const s = SimPage.split(d.margin, -line), live = s.over + s.under; return [{ side: "home", chance: s.over / live, price: hp, line, k }, { side: "away", chance: s.under / live, price: ap, line: -line, k }]; }), r => r);
      const main = g.SPREAD.find(r => r[0] === "draftkings") || g.SPREAD[0];
      // Both numbers are this team's line, so they read side by side.
      const mine = Math.round((c.home ? -m : m) * 2) / 2;
      out.push({ kind: "Spread", book: `${name(us)} ${lineText(c.home ? main[1] : -main[1])}`, model: `${name(us)} ${lineText(mine || 0)}`, pick: b && { ...b, what: `${name(b.side)} ${lineText(b.line)}`, at: book(b.k), stat: "SPREAD" } });
    }
    if (d.total && g.TOTAL?.length) {
      const b = best(g.TOTAL.flatMap(([k, line, op, up]) => { const s = SimPage.split(d.total, line), live = s.over + s.under; return [{ side: "over", chance: s.over / live, price: op, line, k }, { side: "under", chance: s.under / live, price: up, line, k }]; }), r => r);
      const main = g.TOTAL.find(r => r[0] === "draftkings") || g.TOTAL[0];
      out.push({ kind: "Total", book: String(main[1]), model: d.total.mean.toFixed(1), pick: b && { ...b, what: `${sideWord(b.side)} ${b.line}`, at: book(b.k), stat: "TOTAL" } });
    }
    if (d.win && g.ML?.length) {
      const live = d.win.home + d.win.away, b = best(g.ML.flatMap(([k, , hp, ap]) => [{ side: "home", chance: d.win.home / live, price: hp, k }, { side: "away", chance: d.win.away / live, price: ap, k }]), r => r);
      const main = g.ML.find(r => r[0] === "draftkings") || g.ML[0], mine = d.win[us] / live;
      out.push({ kind: "Moneyline", book: `${c.team} ${Odds.show(main[c.home ? 2 : 3])}`, model: `${c.team} ${Odds.show(Odds.fair(mine))} <small>${Math.round(mine * 100)}%</small>`, pick: b && { ...b, what: `${name(b.side)} to win`, at: book(b.k), stat: "ML" } });
    }
    return out.map(o => ({ ...o, tier: o.pick ? tierOf(o.pick) : "none" }));
  }
  function teamCall(c, props) {
    const e = esc, kicker = `<p class="ppKicker">The call · ${e(c.opp)}${c.when ? ` · ${e(c.when)}` : ""}</p>`;
    if (c.wait) return `<section class="panel ppCall none wide">${kicker}<div class="ppHead"><strong>${c.wait === "loading" ? "Checking who's playing" : "No call: injuries not checked"}</strong></div><p class="ppSay">${c.wait === "loading" ? "Reading ESPN's injury list for this game before the model's call is shown." : "ESPN's injury list for this game couldn't be read, so the page can't tell who plays. Refresh to try again."}</p></section>`;
    if (c.held) return `<section class="panel ppCall none wide">${kicker}<div class="ppHead"><strong>No call right now</strong></div><p class="ppSay">${e(c.heldText)} The model runs this game again before it compares a price.</p></section>`;
    const lines = gameLines(c), all = [...lines.filter(l => l.pick).map(l => ({ what: l.pick.what, ...l.pick, tier: l.tier })), ...props.map(r => ({ what: `${r.p.name} ${sideWord(r.side)} ${r.line} ${c.names[r.stat]}`, edge: r.edge, chance: r.chance, price: r.price, at: r.book, tier: tierOf(r) }))].sort((a, b) => b.edge - a.edge);
    const top = all[0], leans = all.filter(a => a.tier === "lean");
    const head = leans.length ? `<div class="ppHead">${chip("lean")}<strong>${e(top.what)}</strong><span class="ppPrice"><b>${Odds.show(top.price)}</b><small>${e(top.at)}</small></span></div>`
      : `<div class="ppHead"><strong>No edge in this game</strong></div>`;
    const say = leans.length ? `${leans.length === 1 ? "One line is" : leans.length + " lines are"} 2 points or more clear of the best price. The biggest is ${pts(top.edge).slice(1)} points: the model says ${p1(top.chance)} and the price needs ${p1(SimPage.implied(top.price))}.`
      : `The model and the books agree on the spread, the total, the moneyline and every ${e(c.team)} prop. No line is 2 points clear of its price.`;
    const cell = l => `<div class="ppGame ${l.tier}"><h3>${l.kind}</h3><dl><div><dt>Book</dt><dd>${l.book}</dd></div><div><dt>Model</dt><dd>${l.model}</dd></div></dl>${l.pick ? `<p><b>${e(l.pick.what)} ${Odds.show(l.pick.price)}</b> <small>${e(l.pick.at)}</small></p>${meter(l.pick.chance, SimPage.implied(l.pick.price))}<p class="ppGameEdge"><span>Model ${p1(l.pick.chance)} · needs ${p1(SimPage.implied(l.pick.price))}</span><span class="ppEdge ${l.tier}"><b>${pts(l.pick.edge)}</b><small>${WORD[l.tier]}</small></span></p>` : `<p class="quiet">No price right now.</p>`}</div>`;
    const prop = r => { const t = tierOf(r); return `<button type="button" class="ppProp" data-leader-name="${e(r.p.name)}">${c.badge(r.p.name)}<span class="ppWhat"><b>${e(r.p.name)}</b><small>${sideWord(r.side)} ${r.line} ${e(c.names[r.stat])} · model ${p1(r.chance)}, needs ${p1(SimPage.implied(r.price))}</small></span><span class="ppPick"><b>${Odds.show(r.price)}</b><small>${e(r.book)}</small></span><span class="ppEdge ${t}"><b>${pts(r.edge)}</b><small>${WORD[t]}</small></span></button>`; };
    const worth = props.filter(r => r.edge >= LEAN);
    return `<section class="panel ppCall ${leans.length ? "lean" : "none"} wide">${kicker}${head}<p class="ppSay">${say}</p>
      ${lines.length ? `<div class="ppGames">${lines.map(cell).join("")}</div>` : ""}
      ${worth.length ? `<h3 class="ppSub">${e(c.team)} props with an edge</h3><div class="ppProps">${worth.map(prop).join("")}</div>` : props.length ? `<p class="ppNote">No ${e(c.team)} prop is 2 points clear of its price. The closest is ${e(props[0].p.name)} ${sideWord(props[0].side).toLowerCase()} ${props[0].line} ${e(c.names[props[0].stat])} at ${pts(props[0].edge)}.</p>` : ""}
      <p class="quiet">Edge is the model's chance minus the chance the best price needs, in points. A lean is 2 points or more. Edges haven't been shown to win: see the <a href="#sim/record/edges" data-pp-record>Record page</a>. Prices read ${e(c.readAt)}; model ran ${e(c.ranAt)}.</p></section>`;
  }
  // The model's box score for this team, each number beside the book's line for it. A cell is marked when the best price leaves an edge.
  const BOX = { nba: ["MIN", "PTS", "REB", "AST", "3PM", "PRA"], nfl: ["PASSY", "RUSHY", "RECY", "REC", "TD"] }, HEAD = { MIN: "Min", PTS: "Pts", REB: "Reb", AST: "Ast", "3PM": "3s", PRA: "PRA", PASSY: "Pass Yds", RUSHY: "Rush Yds", RECY: "Rec Yds", REC: "Rec", TD: "TD chance" };
  function teamBox(c, every) {
    const e = esc, d = SimPage.current(c.file, c.costs), nba = d.meta.league === "nba", cols = BOX[nba ? "nba" : "nfl"], side = c.home ? "home" : "away";
    const edges = new Map(every.map(r => [r.p.id + "|" + r.stat, r]));
    const weight = p => nba ? p.stats.MIN?.mean || 0 : (p.stats.PASSY?.mean || 0) / 3 + (p.stats.RUSHY?.mean || 0) + (p.stats.RECY?.mean || 0);
    const people = d.players.filter(p => p.team === side && p.p_play >= .5 && !c.gone?.has(p.name) && weight(p) > (nba ? 8 : 12)).sort((a, b) => weight(b) - weight(a)).slice(0, nba ? 10 : 11);
    if (!people.length) return "";
    const cell = (p, s) => {
      const x = p.stats[s]; if (!x) return "<td></td>";
      if (s === "TD") { const yes = SimPage.split(x, .5).over; return `<td><b>${Math.round(yes * 100)}%</b></td>`; }
      if (!nba && x.mean < (s === "REC" ? .8 : s === "PASSY" ? 40 : 6)) return "<td></td>";
      const r = edges.get(p.id + "|" + s), t = r && !c.held ? tierOf(r) : null, on = t === "lean";
      return `<td${on ? ` class="${t}"` : ""}><b>${num(x.mean, s)}</b>${x.line && s !== "MIN" ? `<small>${on ? (r.side === "over" ? "▲ " : "▼ ") : ""}${x.line.value}</small>` : ""}</td>`;
    };
    return `<section class="panel wide ppBox"><h2>Model's box score</h2><p class="ppLead">What the model expects from each ${e(c.team)} player ${e(c.opp)}, with DraftKings' line under it. A marked cell has an edge at the best price: ▲ over, ▼ under.</p>
      <div class="scrollX"><table><thead><tr><th>Player</th>${cols.map(s => `<th>${HEAD[s]}</th>`).join("")}</tr></thead><tbody>${people.map(p => `<tr><th><button type="button" data-leader-name="${e(p.name)}">${e(p.name)}</button>${p.p_play < .97 ? `<small class="warn">${Math.round(p.p_play * 100)}% to play</small>` : p.pos ? `<small>${e(p.pos)}</small>` : ""}</th>${cols.map(s => cell(p, s)).join("")}</tr>`).join("")}</tbody></table></div>
      <p class="quiet">Averages over 10,000 simulated games. Tap a player for every line and every book.</p></section>`;
  }
  // Who the model left out, and what that took away.
  function outCard(c, hurt) {
    const e = esc, d = c.file, side = c.home ? "home" : "away", same = c.same || ((a, b) => a === b), model = (d.meta.out || []).filter(o => o.team === side);
    const list = hurt.map(h => ({ ...h, m: model.find(o => same(o.name, h.name)) })).sort((a, b) => (b.m?.per_game || 0) - (a.m?.per_game || 0));
    return `<section class="panel ppOut"><h2>Who's out</h2>${list.length ? `<ul>${list.map(h => `<li><span><b>${e(h.name)}</b>${h.pos ? ` <small>${e(h.pos)}</small>` : ""}</span><span>${e([h.status, h.injury].filter(Boolean).join(" · "))}${h.m?.per_game ? `<small>${h.m.per_game} min a game</small>` : ""}</span></li>`).join("")}</ul>${list.some(h => h.m) ? `<p class="quiet">The model's numbers above leave out the players it has as out.</p>` : ""}` : `<p class="quiet">ESPN lists no injuries for the next game.</p>`}</section>`;
  }
  function team(c, hurt) {
    const side = c.home ? "home" : "away", d = SimPage.current(c.file, c.costs), games = new Map([[d.meta.game, c.costs]]);
    // A player ESPN lists as out is never called, even if the model's last run still had him playing.
    if (c.wait) return { call: teamCall(c, []), box: "", out: "" };
    const same = c.same || ((a, b) => a.toLowerCase() === b.toLowerCase()), sat = (hurt || []).filter(h => OUT.test(h.status || "")), gone = { has: n => sat.some(h => same(h.name, n)) }, plays = r => !gone.has(r.p.name);
    const every = c.held ? [] : SimPage.against([d], null, games, Date.now(), true).filter(r => r.p.team === side && plays(r));
    const props = SimPage.teamLines(c.file, c.costs, side, c.held, Date.now(), 12).filter(plays).slice(0, 6);
    c = { ...c, gone };
    return { call: teamCall(c, props), box: teamBox(c, every), out: hurt ? outCard(c, hurt) : "" };
  }
  return { LEAN, player, team, gameLines, tierOf, meter, dots };
})();
if (typeof module !== "undefined") module.exports = ProfilePage;
