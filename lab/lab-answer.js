// Player Lab: the Answer card. One player, one line, one side, and everything the site knows about it on one screen:
// the Model's chance, what the book is charging, how often it has happened, who is out, and the case against.

const CUSHION = 0.05;   // the same margin odds.js asks for before a price counts as good enough
const fairPrice = p => p <= 0 || p >= 1 ? null : p >= 0.5 ? -Math.round(100 * p / (1 - p)) : Math.round(100 * (1 - p) / p);
const implied = a => a == null ? null : a < 0 ? -a / (-a + 100) : 100 / (a + 100);
function needPrice(p) {
  if (!(p > 0 && p < 1)) return null;
  const get = (1 + CUSHION) / p - 1;
  return get >= 1 ? Math.ceil(get * 100 - 1e-9) : -Math.floor(100 / get + 1e-9);
}
const better = (a, b) => implied(a) <= implied(b);   // is price a at least as good for the bettor as price b

function modelFor(p) { const m = DB[p.lg].model; return m && m.players ? m.players[p.n] || null : null; }
// Share of the Model's runs above, on and below a line.
function modelChance(ms, line) {
  let over = 0, push = 0, tot = 0;
  ms.n.forEach((c, i) => { const v = ms.f + i; tot += c; if (v > line) over += c; else if (v === line) push += c; });
  return tot ? { over: over / tot, push: push / tot, under: (tot - over - push) / tot, tot } : null;
}
// What DraftKings is charging for this exact line and side, if it offers it.
function bookFor(p, stat, line, side) {
  const ng = nextGame(p.lg, p.t), row = ng && ng.lines.find(l => l[0] === p.n && l[2] === stat);
  if (!row) return { row: null };
  const out = { row, posted: row[3], open: row[6], alts: row[7] || [], moves: row[8] || [] };
  if (row[3] === line && row[4] != null) {
    const o = implied(row[4]), u = implied(row[5]);
    out.price = side === "over" ? row[4] : row[5];
    out.hold = u != null ? o + u - 1 : null;
    out.fair = u != null ? (side === "over" ? o : u) / (o + u) : null;   // the book's chance with its cut taken out
  } else if (side === "over") {
    const alt = out.alts.find(a => a[0] - 0.5 === line);
    if (alt) { out.price = alt[1]; out.ladder = true; }
  }
  return out;
}

// Every saved book for this market. Best price and the middle of the books only use rows at the chosen line.
function marketFor(mp, stat, line, side) {
  const rows = mp && mp.bk && mp.bk[stat];
  if (!rows || !rows.length) return null;
  const k = side === "over" ? 2 : 3, same = rows.filter(r => r[1] === line), priced = same.filter(r => r[k] != null);
  const best = priced.length ? priced.reduce((a, b) => implied(b[k]) < implied(a[k]) ? b : a) : null;
  const fairs = same.filter(r => r[2] != null && r[3] != null).map(r => implied(r[k]) / (implied(r[2]) + implied(r[3])));
  const logit = x => Math.log(x / (1 - x)), mid = fairs.length ? 1 / (1 + Math.exp(-mean(fairs.map(logit)))) : null;   // averaged in log odds, as oddsdb does
  const count = {}; for (const r of rows) count[r[1]] = (count[r[1]] || 0) + 1;
  const usual = +Object.keys(count).sort((a, b) => count[b] - count[a])[0];
  // a kinder number at another book: lower for an over, higher for an under
  const kinder = rows.filter(r => r[k] != null && (side === "over" ? r[1] < line : r[1] > line)).sort((a, b) => (side === "over" ? a[1] - b[1] : b[1] - a[1]) || implied(a[k]) - implied(b[k]))[0] || null;
  return { rows, same, best: best && { book: best[0], price: best[k] }, mid, nfair: fairs.length, usual, kinder: kinder && { book: kinder[0], line: kinder[1], price: kinder[k] }, k };
}

function answerData(p, stat, line, side) {
  const lg = p.lg, d = DB[lg], ng = nextGame(lg, p.t), over = side === "over";
  const mp = modelFor(p), ms = mp && mp.s[stat], mc = ms ? modelChance(ms, line) : null;
  const chance = mc ? (over ? mc.over : mc.under) : null;
  const book = bookFor(p, stat, line, side), mk = marketFor(mp, stat, line, side);
  if (mk && mk.best && (book.price == null || implied(mk.best.price) <= implied(book.price))) { book.price = mk.best.price; book.at = mk.best.book; book.ladder = false; }
  else if (book.price != null) book.at = "DraftKings";
  if (mk && mk.mid != null) { book.fair = mk.mid; book.mid = true; }
  const vals = p.e.map(e => sv(lg, e, stat)), rate = t => t.n ? (over ? t.o : t.u) / t.n : null, hits = t => over ? t.o : t.u;
  const t5 = tally(vals.slice(-5), line), t10 = tally(vals.slice(-10), line), ts = tally(vals, line);
  const tvo = ng ? tally(p.e.filter(e => e.opp === ng.opp).map(e => sv(lg, e, stat)), line) : null;
  // who is out on his team for this game, and what he did without each of them
  const game = mp && d.model.games[mp.g], outs = [];
  if (game) for (const o of game.out) {
    if (o[0] !== p.t || o[1] === p.n) continue;
    const row = { name: o[1], status: o[2], injury: o[3], extra: o[4] };
    if (d.byName[o[1]] && d.roster[p.t][o[1]] >= 3) {
      const w = [], wo = [];
      for (const e of p.e) if (e.team === p.t) (d.played[e.gi][e.team].has(o[1]) ? w : wo).push(sv(lg, e, stat));
      row.w = { n: w.length, avg: mean(w), t: tally(w, line) }; row.wo = { n: wo.length, avg: mean(wo), t: tally(wo, line) };
    }
    outs.push(row);
  }
  outs.sort((a, b) => (b.w ? b.w.n + b.wo.n : 0) - (a.w ? a.w.n + a.wo.n : 0));
  const df = ng && stat !== "MIN" ? defense(lg, stat, POS_LIST[lg].includes(p.p) ? p.p : "ALL") : null, dr = df && df.rows.find(r => r.team === ng.opp);
  const rec = d.model && d.model.record ? d.model.record[stat] || d.model.record.all : null;
  const hasMin = d.ci.MIN != null, mins = hasMin ? p.e.map(e => e.v[3 + d.ci.MIN]) : null;

  // ---- the case for and against. Each reason carries a weight; the heaviest one against is named first. ----
  const F = [], A = [], S = STAT_NAME[stat].toLowerCase(), sideW = over ? "over" : "under", last = p.n.split(" ").slice(-1)[0];
  if (rec && rec[1] != null) {
    const txt = rec[2] != null
      ? `On ${rec[0].toLocaleString()} graded ${stat === "all" || !d.model.record[stat] ? "prop" : S} lines the Model scored ${rec[1].toFixed(4)} and the book ${rec[2].toFixed(4)} (lower is better). It has matched the book, not beaten it, so a gap between them is not proof of value.`
      : `The Model's chances on ${rec[0].toLocaleString()} graded lines have not been shown to beat the book's. Its number is pulled toward the line for that reason.`;
    A.push([chance != null && book.fair != null && chance - book.fair > 0.03 ? 3.6 : 2.2, txt]);
  }
  if (chance != null && book.price != null) {
    const be = implied(book.price), need = needPrice(chance);
    if (chance < be) A.push([5, `At ${price(book.price)}${mk && mk.best && mk.same.length > 1 ? `, the best of ${mk.same.length} books,` : ""} this has to happen ${pct(be)} of the time to break even. The Model gives it ${pct(chance)}.`]);
    else if (better(book.price, need)) F.push([4, `The Model's ${pct(chance)} clears the ${pct(be)} needed at ${price(book.price)}, with the site's ${CUSHION * 100}% cushion to spare.`]);
    else A.push([3, `The Model's ${pct(chance)} only just clears the ${pct(be)} needed at ${price(book.price)}. The site asks for ${price(need)} or better before it calls a price good.`]);
  }
  if (chance != null && book.fair != null) {
    const gap = chance - book.fair;
    if (gap >= 0.03) F.push([3, `The Model has this ${Math.round(gap * 100)} points more likely than the book's own price does (${pct(chance)} against ${pct(book.fair)}).`]);
    else if (gap <= -0.03) A.push([4, `${book.mid ? "The books' prices make" : "The book's price makes"} this more likely than the Model does (${pct(book.fair)} against ${pct(chance)}). The Model leans to the other side of this line.`]);
  }
  if (ms && ms.l && ms.l[2] != null && ms.l[0] === line) {
    const raw = over ? ms.l[2] : 1 - ms.l[2];
    if (Math.abs(raw - chance) >= 0.04) (raw > chance ? F : A).push([1.5, `Before it was pulled toward the book, the simulation alone had this at ${pct(raw)}.`]);
  }
  if (t10.n >= 5) {
    const r = rate(t10);
    if (r >= 0.7) F.push([2 + (r - 0.5) * 4, `It happened in ${hits(t10)} of his last ${t10.n} games.`]);
    else if (r <= 0.4) A.push([2.4 + (0.5 - r) * 4, `It happened in only ${hits(t10)} of his last ${t10.n} games.`]);
  }
  if (ts.n >= 12) {
    const r = rate(ts);
    if (r >= 0.6) F.push([2.5, `Over the season it happened in ${hits(ts)} of ${ts.n} games (${pct(r)}).`]);
    else if (r <= 0.42) A.push([2.8, `Over the season it happened in only ${hits(ts)} of ${ts.n} games (${pct(r)}).`]);
  }
  if (ts.n < 8) A.push([3.2, `Only ${ts.n} games are saved for him this season, too few to lean on.`]);
  if (book.open != null && book.posted != null && book.open !== book.posted && line === book.posted) {
    const up = book.posted > book.open, withSide = up === over;
    (withSide ? F : A).push([2.6, `The line opened at ${book.open} and is now ${book.posted}. ${withSide ? `The market moved toward the ${sideW}, though that also means the easy number is gone.` : `The market has moved away from the ${sideW}.`}`]);
  }
  if (mp && ((mp.pp != null && mp.pp < 0.9) || mp.st)) A.push([4.2, `He is not certain to play${mp.st ? ` (${mp.st})` : ""}: the Model has him at ${pct(mp.pp)} to suit up. A bet is void if he sits, but a limited night still counts.`]);
  const injNow = d.meta.inj[p.n];
  if (injNow && !(mp && mp.st)) A.push([4, `He is listed ${injNow[0]}${injNow[1] ? ` (${injNow[1]})` : ""}.`]);
  if (ng && ng.teamSpread != null) {
    const sp = Math.abs(ng.teamSpread);
    if (lg === "nba" && sp >= 10 && stat !== "MIN") (over ? A : F).push([2.5, `${p.t} ${ng.teamSpread < 0 ? "are favored" : "are underdogs"} by ${sp}. Lopsided games cut starters' fourth-quarter minutes.`]);
    if (lg === "nfl" && sp >= 7 && /^RUSH/.test(stat)) ((ng.teamSpread > 0) === over ? A : F).push([2.5, `${p.t} are ${ng.teamSpread > 0 ? "underdogs" : "favorites"} by ${sp}. Teams that trail run less and teams that lead run more.`]);
  }
  if (dr) {
    const third = Math.ceil(df.rows.length / 3), soft = dr.rank <= third, tough = dr.rank > df.rows.length - third;
    if (soft || tough) ((soft === over) ? F : A).push([2, `${teamName(lg, ng.opp)} ${soft ? "give up a lot of" : "don't give up many"} ${S} to his position (rank ${dr.rank} of ${df.rows.length}, where 1 gives up the most). The book's line usually has this in it already.`]);
  }
  if (mins && mins.length >= 10) {
    const r5 = mean(mins.slice(-5)), b4 = mean(mins.slice(0, -5));
    if (Math.abs(r5 - b4) >= 4) (((r5 > b4) === over) ? F : A).push([2.4, `His minutes are ${r5 > b4 ? "up" : "down"}: ${fmt(r5)} over the last 5 games against ${fmt(b4)} before.`]);
  }
  const key = outs.find(o => o.wo && o.wo.n >= 3);
  if (key) {
    const r = rate(key.wo.t);
    if (r >= 0.65) F.push([2.5, `In the ${key.wo.n} games ${key.name} missed, it happened ${hits(key.wo.t)} times, and ${last} averaged ${fmt(key.wo.avg)} against ${fmt(key.w.avg)} with him.`]);
    else if (r <= 0.35) A.push([2.5, `In the ${key.wo.n} games ${key.name} missed, it ${hits(key.wo.t) ? `happened only ${hits(key.wo.t) === 1 ? "once" : hits(key.wo.t) + " times"}` : "never happened"}.`]);
  }
  if (mk && mk.kinder) F.push([2.3, `${mk.kinder.book} has the line at ${mk.kinder.line}${mk.kinder.price != null ? ` (${price(mk.kinder.price)})` : ""}, a kinder number for the ${sideW} than ${line}.`]);
  if (mk && !mk.same.length && mk.usual !== line) A.push([2, `No saved book has this at ${line}. Most are at ${mk.usual}.`]);
  if (!ms) A.push([2, mp ? "The Model has no number for this market." : ng ? "This game has not been simulated yet, so there is no Model number to set against the history." : "No game coming up, so there is no line or Model number."]);
  if (book.row && book.price == null && !(mk && !mk.same.length)) A.push([1.8, book.posted != null && book.posted !== line ? `DraftKings' line is ${book.posted}, not ${line}, and no price is saved for this number.` : "No price is saved for this line, so there is nothing to check the chance against."]);
  F.sort((a, b) => b[0] - a[0]); A.sort((a, b) => b[0] - a[0]);
  return { ng, mp, ms, mc, chance, book, mk, t5, t10, ts, tvo, outs, dr, df, rec, F, A, rate, hits, game };
}

// The Model's spread of results, with the line marked.
function modelDist(ms, line, W) {
  const tot = ms.n.reduce((a, b) => a + b, 0);
  let lo = 0, hi = ms.n.length - 1, acc = 0;
  for (let i = 0; i < ms.n.length; i++) { acc += ms.n[i]; if (acc / tot >= 0.005) { lo = i; break; } }
  acc = 0; for (let i = ms.n.length - 1; i >= 0; i--) { acc += ms.n[i]; if (acc / tot >= 0.005) { hi = i; break; } }
  const span = hi - lo + 1, group = Math.max(1, Math.ceil(span / 60)), bins = [];
  for (let i = lo; i <= hi; i += group) { let c = 0; for (let j = i; j < i + group && j <= hi; j++) c += ms.n[j]; bins.push([ms.f + i, c]); }
  const H = 130, padB = 20, padT = 8, bw = W / bins.length, top = Math.max(...bins.map(b => b[1]));
  let s = `<svg class="hist" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="The Model's spread of results">`;
  const ticks = niceTicks(bins[0][0], bins[bins.length - 1][0], Math.min(8, Math.floor(W / 50)));
  bins.forEach(([v, c], i) => {
    const h = (H - padB - padT) * c / top, cls = v > line ? "hit" : v + group - 1 < line ? "miss" : group === 1 && v === line ? "push" : v > line ? "hit" : "miss";
    s += `<rect class="${cls}" x="${i * bw + 0.5}" y="${H - padB - h}" width="${Math.max(1, bw - 1)}" height="${h}"/>`;
  });
  for (const t of ticks) s += `<text class="axis" x="${((t - bins[0][0]) / group + 0.5) * bw}" y="${H - 5}" text-anchor="middle">${t}</text>`;
  const lx = ((line - bins[0][0]) / group + 0.5) * bw;
  if (lx > 0 && lx < W) s += `<line class="line" x1="${lx}" x2="${lx}" y1="0" y2="${H - padB}"/>`;
  return s + `</svg>`;
}

function viewAnswer(W) {
  const p = curPlayer();
  if (!p) return pickPrompt("Pick a player and a line");
  const lg = p.lg, stat = curStat(p), line = curLine(p, stat), side = S.side === "under" ? "under" : "over", over = side === "over";
  const a = answerData(p, stat, line, side), sideName = over ? "Over" : "Under", b = a.book;
  let h = playerHead(p);
  h += `<section class="card controls">${chips(statsFor(p).map(s => [s, STAT_NAME[s]]), stat, "stat", "scroll")}<div class="lineRow"><div class="seg2" role="group" aria-label="Side"><button type="button" data-act="side" data-v="over" aria-pressed="${over}">Over</button><button type="button" data-act="side" data-v="under" aria-pressed="${!over}">Under</button></div>${lineRow(p, stat, line).replace('<div class="lineRow">', "").replace(/<\/div>$/, "")}</div></section>`;

  // the answer strip
  const need = a.chance != null ? needPrice(a.chance) : null, fp = a.chance != null ? fairPrice(a.chance) : null;
  const r10 = a.rate(a.t10), myOuts = a.outs;
  const nb = a.mk ? a.mk.same.length : 0;
  const priceTile = b.price != null
    ? tile(nb > 1 ? `Best price of ${nb} books` : esc(b.at || "DraftKings"), price(b.price), `${nb > 1 ? `at ${esc(b.at)} · ` : ""}${b.fair != null ? (b.mid ? `the books' prices put it at ${pct(b.fair)} with their cut taken out` : `implies ${pct(b.fair)} with the book's cut taken out`) : `needs ${pct(implied(b.price))} to break even${b.ladder ? ` (the ${line + 0.5}+ price)` : ""}`}`)
    : a.mk ? tile("Books", `Line ${a.mk.usual}`, `No saved book is at ${line}`)
    : tile("DraftKings", b.posted != null ? `Line ${b.posted}` : "No line", b.row ? (b.posted !== line ? "No price saved for your number" : "Line saved without a price") : "Nothing posted for this market yet");
  h += `<section class="answer"><div class="ansHead"><span>${esc(p.n)}</span><h2>${sideName} ${line} ${STAT_NAME[stat]}</h2></div>
    <div class="reads">
      ${a.chance != null ? tile("Model's chance", pct(a.chance), `Fair price ${price(fp)} · Model average ${fmt(a.ms.m)}${a.mc.push > 0.005 ? ` · lands on the line ${pct(a.mc.push)}` : ""}`, "big") : tile("Model's chance", "–", a.mp ? "No Model number for this market" : "Game not simulated yet", "big")}
      ${priceTile}
      ${tile("Has happened", a.t10.n ? `${a.hits(a.t10)} of ${a.t10.n}` : "–", `last ${a.t10.n} games · season ${a.hits(a.ts)} of ${a.ts.n}${a.tvo && a.tvo.n ? ` · vs ${a.ng.opp} ${a.hits(a.tvo)} of ${a.tvo.n}` : ""}`)}
      ${tile("Teammates out", a.game ? String(myOuts.length) : "–", a.game ? (myOuts.length ? esc(myOuts.slice(0, 3).map(o => o.name).join(", ")) + (myOuts.length > 3 ? ` and ${myOuts.length - 3} more` : "") : "Nobody listed") : "No injury list for this game yet")}
      ${tile("Price to look for", need != null ? `${price(need)} or better` : "–", need != null ? (b.price != null ? (better(b.price, need) ? `${esc(b.at)}'s ${price(b.price)} is better than that` : `The best saved price, ${price(b.price)}, is short of that`) : `What the Model's chance needs, with a ${CUSHION * 100}% cushion`) : "Needs a Model number")}
    </div>
    <div class="verdict"><strong>${a.F.length} thing${a.F.length === 1 ? "" : "s"} for, ${a.A.length} against.</strong> ${a.A.length ? `Main reason against: ${a.A[0][1]}` : ""}</div>
    <div class="two cases"><div><h3>For the ${side}</h3>${a.F.length ? `<ul>${a.F.map(x => `<li>${x[1]}</li>`).join("")}</ul>` : `<p class="empty">Nothing in the saved data argues for it.</p>`}</div><div><h3>Against the ${side}</h3>${a.A.length ? `<ul>${a.A.map((x, i) => `<li${i === 0 ? ' class="main"' : ""}>${x[1]}</li>`).join("")}</ul>` : `<p class="empty">Nothing in the saved data argues against it.</p>`}</div></div>
  </section>`;

  // Model against the history
  if (a.ms) {
    const steps = a.ms.s, labels = a.game.labels;
    let run = 0;
    h += `<div class="two"><section class="card"><h3>The Model's spread of results</h3><p class="sub">${a.mc.tot.toLocaleString()} simulated games in which he plays, run ${new Date(a.game.as_of.replace("Z", ":00Z")).toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "2-digit" })} ET. ${a.mp.why.length ? esc(a.mp.why.join(". ")) + "." : ""}</p>${modelDist(a.ms, line, W > 700 ? (W - 50) / 2 : W)}${steps && labels.length ? `<table class="grid steps"><tbody>${steps.map((v, i) => { run += v; return `<tr><th>${esc(labels[i] || "")}</th><td>${i ? signed(v) : ""}</td><td><b>${fmt(run)}</b></td></tr>`; }).join("")}</tbody></table>` : ""}</section>
      <section class="card"><h3>His real games at this line</h3><p class="sub">Last ${Math.min(10, p.e.length)} games. ${a.dr ? `${esc(teamName(lg, a.ng.opp))} rank ${a.dr.rank} of ${a.df.rows.length} in ${STAT_NAME[stat].toLowerCase()} given up to his position.` : ""}</p>${barChart(lg, p.e.slice(-10), stat, line, W > 700 ? (W - 50) / 2 : W)}<p id="barInfo" class="barInfo">Tap a bar for that game.</p></section></div>`;
  } else h += `<section class="card"><h3>His real games at this line</h3>${barChart(lg, p.e.slice(-10), stat, line, W)}<p id="barInfo" class="barInfo">Tap a bar for that game.</p></section>`;

  if (myOuts.length) h += `<section class="card"><h3>Who's out for ${p.t}, and what ${esc(p.n.split(" ").slice(-1)[0])} did without them</h3><div class="scrollX"><table class="grid"><thead><tr><th>Out</th><th>Status</th><th>Games with</th><th>Avg</th><th>${sideName} ${line}</th><th>Games without</th><th>Avg</th><th>${sideName} ${line}</th></tr></thead><tbody>${myOuts.slice(0, 10).map(o => { const sw = t => over ? t : { ...t, o: t.u, rate: t.n ? t.u / t.n : null }; return `<tr><th>${esc(o.name)}${o.injury ? ` <small>${esc(o.injury)}</small>` : ""}</th><td>${esc(o.status)}</td>${o.w ? `<td>${o.w.n}</td><td>${fmt(o.w.avg)}</td>${rateCell(sw(o.w.t))}<td>${o.wo.n}</td><td>${fmt(o.wo.avg)}</td>${rateCell(sw(o.wo.t))}` : `<td colspan="6" class="rate none">No shared games saved</td>`}</tr>`; }).join("")}</tbody></table></div></section>`;

  if (a.mk) {
    const k = a.mk.k, rows = [...a.mk.rows].sort((x, y) => (y[1] === line) - (x[1] === line) || x[1] - y[1] || (implied(x[k]) ?? 2) - (implied(y[k]) ?? 2));
    const at = a.game.prices_at;
    h += `<section class="card"><h3>Every book's line and price</h3><p class="sub">${rows.length} book${rows.length === 1 ? "" : "s"}${at ? `, read ${new Date(at).toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "2-digit" })} ET` : ""}. Best price only compares books at ${line}. Tap a row at another number to load it.</p><div class="scrollX"><table class="grid"><thead><tr><th>Book</th><th>Line</th><th>Over</th><th>Under</th><th>${sideName} needs</th></tr></thead><tbody>${rows.map(r => { const isBest = a.mk.best && r[0] === a.mk.best.book && r[1] === line; return `<tr class="${r[1] === line ? "" : "taprow off"}${isBest ? " cur" : ""}"${r[1] === line ? "" : ` data-act="setLine" data-v="${r[1]}"`}><th>${esc(r[0])}${isBest ? " <small>best price</small>" : ""}</th><td><b>${r[1]}</b></td><td>${price(r[2]) || "–"}</td><td>${price(r[3]) || "–"}</td><td>${r[k] != null ? pct(implied(r[k])) : "–"}</td></tr>`; }).join("")}</tbody></table></div></section>`;
  }
  if (b.row && (b.moves.length > 1 || b.alts.length)) {
    h += `<section class="card"><h3>DraftKings through the day</h3>`;
    if (b.moves.length) h += `<p class="sub">Opened ${b.open ?? b.moves[0][1]}, now ${b.posted}. ${b.moves.length} saved change${b.moves.length === 1 ? "" : "s"}.</p><div class="scrollX"><table class="grid"><thead><tr><th>Seen (ET)</th><th>Line</th><th>Over</th><th>Under</th></tr></thead><tbody>${b.moves.map(m => `<tr><th>${new Date(m[0] + ":00Z").toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "2-digit" })}</th><td><b>${m[1]}</b></td><td>${price(m[2]) || "–"}</td><td>${price(m[3]) || "–"}</td></tr>`).join("")}</tbody></table></div>`;
    if (b.alts.length && a.ms) h += `<p class="sub">Other numbers DraftKings offers, with the Model's chance and the price it would need. Tap one to load it.</p><div class="scrollX"><table class="grid"><thead><tr><th>To get</th><th>DraftKings</th><th>Needs</th><th>Model's chance</th><th>Model's fair price</th></tr></thead><tbody>${b.alts.map(x => { const c = modelChance(a.ms, x[0] - 0.5).over; return `<tr class="taprow" data-act="altLine" data-v="${x[0] - 0.5}"><th>${x[0]}+ ${STAT_SHORT[stat] || stat}</th><td><b>${price(x[1])}</b></td><td>${pct(implied(x[1]))}</td><td>${pct(c)}</td><td>${price(fairPrice(c)) || "–"}</td></tr>`; }).join("")}</tbody></table></div>`;
    h += `</section>`;
  }
  h += `<div class="chips"><a class="chip link" href="#player">Every game and split for this line</a><a class="chip link" href="#teammates">With and without teammates</a><a class="chip link" href="#defense">All defenses</a></div>`;
  return h + `<p class="fine">This card lays out what the site knows on both sides. It does not tell you to bet. The Model has matched the book's accuracy on graded lines and has not beaten it.</p>`;
}
