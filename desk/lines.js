// Alt lines: the chance and the fair price at every line of one market, not only the line the books hang.
// Two views of each rung: the model's (counts of the simulator's games) and the market's (the same shape moved to agree with the books
// at the main line). The visitor types the price their book shows for a rung and sees what it is worth each way.
(() => {
  const { $, state } = BDApp;
  let root, pick, side = 0, every = 1, view = null, drawnW = 0, shownKey = "";
  const typed = new Map();                                                   // market|side|line -> { text, price }

  const isGame = m => m.code === "SPREAD" || m.code === "TOTAL";
  const toLine = (m, x) => m.code === "SPREAD" ? -x : x;                     // a result in the games <-> the line it sits on (its own inverse)
  const shown = (m, line, s) => m.code === "SPREAD" && s ? -line : line;     // the number written for the chosen side
  const fmtV = (m, v) => BD.fmtLine(v, m.code === "SPREAD");
  const key = (m, s, line) => m.id + "|" + s + "|" + line;
  const inputId = line => "linesPx_" + String(line).replace("-", "m").replace(".", "_");
  const rising = (m, s) => m.code === "SPREAD" || s === 1;                   // does the chance go up as the shown number goes up?
  // BD.lineText, except a touchdown ladder needs the count in its name (lineText calls every rung "Anytime TD").
  function label(m, line, s) {
    if (m.code !== "TD" || line === .5) return BD.lineText(m, line, s);
    const n = Math.floor(line) + 1; return s ? `Fewer than ${n} TDs` : `${n} or more TDs`;
  }
  const sideName = (m, s) => m.code === "TD" ? (s ? "No" : "Yes") : m.sides[s];
  const yTitle = (m, s) => m.code === "SPREAD" ? `Chance ${m.sides[s]} covers` : m.code === "TD" ? (s ? "Chance he stays under the line" : "Chance he goes over the line") : `Chance the ${m.sides[s]} wins`;
  const xTitle = (m, s) => m.code === "SPREAD" ? `${m.sides[s]} spread, points` : m.code === "TOTAL" ? "Total line, points" : m.code === "TD" ? "Line, touchdowns" : `Line, ${m.name.toLowerCase()}`;
  // The whole number half the games fall at or below.
  function middle(d) { let all = 0; for (const n of d.n) all += n; let c = 0; for (let i = 0; i < d.n.length; i++) { c += d.n[i]; if (c >= all / 2) return d.from + i; } return d.from; }
  // The model's shape moved to agree with the market at the main line (the same sum BD.quote uses away from book lines),
  // kept apart here so the chart can draw one unbroken market curve and show the books' own lines as dots on top.
  function shapeOf(m) {
    const main = BD.mainLine(m.rows), fm = main == null ? null : BD.fair(m.rows, main); if (!fm) return null;
    const flip = m.code === "SPREAD" ? -1 : 1, rs = BD.reshape(m.dist, flip * main, fm.p, !!m.slide); if (!rs) return null;
    return (line, s) => { const x = rs.split(flip * line), w = s ? x.under : x.over, l = s ? x.over : x.under; return w + l > 0 ? w / (w + l) : null; };
  }
  // What a typed price is worth per $1, each way. A push hands the stake back, so the chance to win is taken among all games.
  const worth = (r, a) => ({ market: r.q.market == null ? null : BD.ev(r.q.market * (1 - r.q.push), a, r.q.push), model: r.q.model == null ? null : BD.ev(r.q.model * (1 - r.q.push), a, r.q.push) });
  // Cents between two American prices, the way a book counts them: -110 to -125 is 15, +105 to -105 is 10.
  const centLine = a => a < 0 ? a : a - 200, cents = (from, to) => from == null || to == null ? null : centLine(from) - centLine(to);

  // ---- the rungs ------------------------------------------------------------------------------------------------------------
  function build(m, s) {
    const d = m.dist, game = isGame(m), hung = BD.lines(m.rows).filter(v => v != null), main = BD.mainLine(m.rows), top = d.from + d.n.length - 1;
    let lo = Math.floor(BD.quantile(d, .03)), hi = Math.ceil(BD.quantile(d, .97));
    for (const L of hung) { const x = toLine(m, L); lo = Math.min(lo, Math.floor(x - 3)); hi = Math.max(hi, Math.ceil(x + 3)); }
    lo = Math.max(lo, game ? d.from : Math.max(0, d.from)); hi = Math.min(hi, top); if (hi <= lo) hi = lo + 1;
    const xs = new Set();
    if (game) for (let x = lo; x <= hi; x += .5) xs.add(x); else for (let k = lo; k < hi; k++) xs.add(k + .5);
    for (const L of hung) xs.add(toLine(m, L));
    const shape = shapeOf(m);
    const rows = [...xs].map(x => { const line = toLine(m, x); return { x, line, v: shown(m, line, s), q: BD.quote(m, line, s), shape: shape ? shape(line, s) : null, hung: hung.includes(line), main: line === main }; }).sort((a, b) => a.v - b.v);
    const centre = main != null ? toLine(m, main) : middle(d) + .5;
    return { m, side: s, game, lo, hi, rows, hung, main, centre, shape: !!shape, fm: main == null ? null : BD.fair(m.rows, main) };
  }
  const thinned = v => v.game || every === 1 ? v.rows : v.rows.filter(r => r.hung || Math.round(r.x - v.centre) % every === 0);

  // ---- page -----------------------------------------------------------------------------------------------------------------
  function mount(el) {
    root = el;
    const kept = state.tool.lines, mid = typeof kept === "string" ? kept : kept?.mid;
    if (kept && typeof kept === "object") { side = kept.side === 1 ? 1 : 0; every = [1, 5, 10].includes(kept.every) ? kept.every : 1; }
    const ok = m => !!m.dist && !m.noLine;
    // With nothing remembered, open on the NFL spread nearest 3, where an extra half point matters most.
    const first = () => BD.allMarkets().filter(m => m.code === "SPREAD" && m.rows.length && BD.game(m.gid).lg === "nfl").sort((a, b) => Math.abs(Math.abs(BD.mainLine(a.rows)) - 3) - Math.abs(Math.abs(BD.mainLine(b.rows)) - 3))[0];
    const start = (mid && BD.market(mid) && ok(BD.market(mid)) ? BD.market(mid) : first())?.id;
    el.innerHTML = `
      <p class="lede"><b>Every line, not just the one on the board.</b> Pick a market and see the chance and the fair price at each line, by the model and by the market. Type the price your book shows for any rung to see what it is worth.</p>
      <div class="card"><header><h2>Choose a market</h2><div id="linesBooks"></div></header><div id="linesPick"></div><div class="row" id="linesSide"></div></div>
      <div id="linesBody"></div>`;
    BDApp.booksBar($("#linesBooks", el));
    pick = BDApp.picker($("#linesPick", el), { id: "lp", value: start, only: ok, onChange: () => { side = 0; every = 1; remember(); draw(true); } });
    BDApp.on("books", () => draw(false));
    el.addEventListener("click", click); el.addEventListener("change", change);
    el.addEventListener("pointermove", hover); el.addEventListener("pointerdown", hover);
    el.addEventListener("pointerleave", () => hover(null), true);
    if (typeof ResizeObserver === "function") new ResizeObserver(() => { const w = chartWidth(); if (w && Math.abs(w - drawnW) > 1) drawChart(); }).observe(el);
    remember(); draw(true);
  }
  function remember() { const m = pick.get(); state.tool.lines = { mid: m?.id || null, side, every }; shownKey = m?.id || ""; BDApp.save(); }
  // Another tool may point this one at a market by setting state.tool.lines before opening the tab.
  function show() {
    if (!root) return;
    const kept = state.tool.lines, mid = typeof kept === "string" ? kept : kept?.mid, m = mid && BD.market(mid);
    if (m && m.dist && !m.noLine && mid !== shownKey) { pick.set(mid); side = kept?.side === 1 ? 1 : 0; every = 1; remember(); draw(true); return; }
    const w = chartWidth(); if (w && Math.abs(w - drawnW) > 1) drawChart();
    centreMain();
  }

  function draw(recentre) {
    const m = pick.get(), body = $("#linesBody", root), sideBox = $("#linesSide", root);
    if (!m) { view = null; sideBox.innerHTML = ""; body.innerHTML = `<div class="card"><p class="empty">No market with a line to show for this game.</p></div>`; return; }
    const keepTop = recentre ? null : $("#linesLadder", root)?.scrollTop;
    const g = BD.game(m.gid), v = view = build(m, side), rows = thinned(v), mine = BDApp.myBooks();
    sideBox.innerHTML = `<span class="small muted">Side</span><div class="seg" role="group" aria-label="Side">${[0, 1].map(i => `<button type="button" id="linesSide${i}" data-side="${i}" aria-pressed="${side === i}">${BD.esc(sideName(m, i))}</button>`).join("")}</div>
      <span class="note">${BD.esc(BD.title(g))}, ${BD.when(g.kick)}${m.kind === "player" ? " · " + BD.esc(m.who) + " " + BD.esc(m.name) : ""}</span>`;

    // Summary
    const mainRow = v.rows.find(r => r.main), nMain = v.main == null ? 0 : m.rows.filter(r => r[1] === v.main).length, mean = BD.mean(m.dist), mid = middle(m.dist);
    const by = x => m.code === "SPREAD" ? (Math.abs(x) < .05 ? "Level" : `${m.sides[x > 0 ? 0 : 1]} by ${Math.abs(x).toFixed(1)}`) : x.toFixed(1);
    const byWhole = x => m.code === "SPREAD" ? (x === 0 ? "Tie" : `${m.sides[x > 0 ? 0 : 1]} by ${Math.abs(x)}`) : String(x);
    const tiles = `<div class="tiles">
      <div class="tile key"><span>Books' main line</span><b>${v.main == null ? "–" : BD.esc(fmtV(m, shown(m, v.main, side)))}</b><small>${v.main == null ? "No book on the board prices this" : `${BD.esc(label(m, v.main, side))}. ${nMain} of ${m.rows.length} book${m.rows.length > 1 ? "s" : ""} hang${nMain === 1 ? "s" : ""} it.`}</small></div>
      <div class="tile"><span>Market fair there</span><b>${BD.show(BD.fairPrice(mainRow?.q.market))}</b><small>${mainRow?.q.market == null ? (v.main == null ? "No book price" : "No book prices both sides, so there is no market chance") : `Wins ${BD.pct(mainRow.q.market)}. Middle of ${mainRow.q.books} book${mainRow.q.books > 1 ? "s" : ""}, cut removed.`}</small></div>
      <div class="tile"><span>Model fair there</span><b>${BD.show(BD.fairPrice(mainRow?.q.model))}</b><small>${mainRow?.q.model == null ? "Needs a main line" : `Wins ${BD.pct(mainRow.q.model)} of simulated games${mainRow.q.push > .0005 ? " that don't push" : ""}`}</small></div>
      <div class="tile"><span>Model average</span><b>${BD.esc(by(mean))}</b><small>${m.code === "SPREAD" ? "Average final margin" : m.code === "TOTAL" ? "Average total points" : "Average " + BD.esc(m.name.toLowerCase())}</small></div>
      <div class="tile"><span>Model middle</span><b>${BD.esc(byWhole(mid))}</b><small>Half the games land at or below this</small></div>
    </div>${m.kind === "player" && m.pp < .9 ? `<p class="warn">The model gives ${BD.esc(m.who)} a ${BD.pct(m.pp, 0)} chance to play. Every number here counts only the games he plays.</p>` : ""}`;

    // Ladder
    const anyPush = rows.some(r => r.q.push > .0005), wide = !v.game && v.rows.length > 80;
    const tr = r => {
      const t = typed.get(key(m, side, r.line)), b = r.hung ? BD.best(m.rows, r.line, side, mine) : null, w = t?.price != null ? worth(r, t.price) : null, bad = t && t.price == null;
      return `<tr class="${r.main ? "mainline" : ""}" data-line="${r.line}">
        <td>${BD.esc(label(m, r.line, side))}${r.main ? ` <span class="tag">main</span>` : ""}</td>
        <td>${BD.pct(r.q.model)}</td><td>${BD.show(BD.fairPrice(r.q.model))}</td>
        <td>${BD.pct(r.q.market)}${r.q.how === "books" ? `<small>${r.q.books} book${r.q.books > 1 ? "s" : ""}</small>` : ""}</td><td>${BD.show(BD.fairPrice(r.q.market))}</td>
        ${anyPush ? `<td>${r.q.push > .0005 ? BD.pct(r.q.push) : ""}</td>` : ""}
        <td>${b ? `${BD.show(b.price)}<small>${BD.esc(BD.bookName(b.book))}</small>` : r.hung ? `<small>${mine && BD.best(m.rows, r.line, side) ? "not at your books" : "other side only"}</small>` : ""}</td>
        <td class="lines-in"><input class="lines-px${bad ? " bad" : ""}" id="${inputId(r.line)}" data-px="${r.line}" inputmode="text" autocomplete="off" placeholder="-110" value="${BD.esc(t ? t.text : "")}" aria-label="Your book's price for ${BD.esc(label(m, r.line, side))}"><small class="lines-msg" ${bad ? "" : "hidden"}>Like -110 or +150</small></td>
        <td class="lines-wm ${w?.market > 0 ? "up" : ""}">${w ? BD.money(w.market * 100) : ""}</td><td class="lines-ws ${w?.model > 0 ? "up" : ""}">${w ? BD.money(w.model * 100) : ""}</td>
        <td><button type="button" class="btn ghost sm" data-add="${r.line}" aria-label="Add ${BD.esc(label(m, r.line, side))} to the slip">Add</button></td></tr>`;
    };
    const ladder = `<div class="card"><header><h2>The ladder</h2>${wide ? `<div class="row"><span class="small muted">Show</span><div class="seg" role="group" aria-label="How many rungs to list">${[[1, "Every line"], [5, "Every 5"], [10, "Every 10"]].map(([n, t]) => `<button type="button" id="linesEvery${n}" data-every="${n}" aria-pressed="${every === n}">${t}</button>`).join("")}</div></div>` : ""}</header>
      <div class="scroll lines-ladder" id="linesLadder" tabindex="0" aria-label="Ladder of lines"><table class="t"><thead><tr><th>Line</th><th>Model chance</th><th>Model fair price</th><th>Market chance</th><th>Market fair price</th>${anyPush ? "<th>Push</th>" : ""}<th>Books here</th><th>Your price</th><th>Per $100<small>if the market is right</small></th><th>Per $100<small>if the model is right</small></th><th><span class="lines-sr">Add to slip</span></th></tr></thead><tbody>${rows.map(tr).join("")}</tbody></table></div>
      <p class="note">${v.shape ? `Market chance is worked out from the ${BD.esc(fmtV(m, shown(m, v.main, side)))} main line, except on rows marked with a book count, where it is those books' own two-sided prices. A line only one or two books hang can sit out of step with its neighbours.` : v.main == null ? "No book on the board prices this market, so only the model's side of the ladder is filled." : "No book prices both sides of the main line, so there is no market chance to work from."}${anyPush ? " Chances are among games that don't push; a push hands the stake back." : ""} Book prices were read ${BD.ago(g.pxAt)} and may have moved. A positive per $100 number is worth a closer look, not a pick: check the price is still there.</p></div>`;

    body.innerHTML = `${tiles}
      <div class="card"><header><h2>${BD.esc(yTitle(m, side))} at every line</h2></header>
        <div class="legend"><span><i class="lines-k-model"></i>Model: counts of simulated games</span>${v.shape ? `<span><i class="lines-k-market"></i>Market: same shape, moved to the books' main line</span>` : ""}${v.rows.some(r => r.q.how === "books") ? `<span><i class="lines-k-dot"></i>Books' own chance at a line they hang</span>` : ""}${v.hung.length ? `<span><i class="lines-k-tick"></i>A book hangs this line</span>` : ""}</div>
        <div class="lines-chart" id="linesChart"></div>
        <p class="note">${v.game ? "Each step in the model line is one final " + (m.code === "SPREAD" ? "margin" : "total") + ". A tall step means many simulated games landed exactly there, so the half point either side of it is worth more." : "Move along the chart to read any line."}${v.shape ? "" : " There is no market line here because no book prices both sides of a main line."}</p></div>
      ${ladder}${v.game ? halfCard(v) : ""}
      <p class="note"><b>Two views, neither proven.</b> The model's chance is a count: the share of the simulator's 10,000 games in which this side won at this line. The market's chance takes the same shape and moves it until it agrees with the books at their main line, so it answers one question: if the market is right about the main line, what should this other line cost? The model has not been shown to beat the books, and the moved shape is still the model's shape, so treat a gap between your book's price and either fair price as a reason to look closer and nothing more.</p>`;
    drawChart();
    const box = $("#linesLadder", root); if (keepTop != null && box) box.scrollTop = keepTop; else centreMain();
  }
  // Bring the main line's row to the middle of the ladder's own scroll box. The page itself does not move.
  function centreMain() {
    const box = $("#linesLadder", root); if (!box || !box.clientHeight || !view || box.dataset.centred === "1") return;
    const row = $("tr.mainline", box) || [...box.querySelectorAll("tbody tr")].find(tr => +tr.dataset.line === toLine(view.m, view.centre));
    box.dataset.centred = "1"; if (row) box.scrollTop = Math.max(0, row.offsetTop - box.clientHeight / 2 + row.offsetHeight / 2);
  }

  // ---- what half a point is worth ------------------------------------------------------------------------------------------
  function halfSteps(v) {
    const { m, side: s } = v, up = rising(m, s) ? .5 : -.5, c = shown(m, toLine(m, v.centre), s), lineOf = val => m.code === "SPREAD" && s ? -val : val, out = [];
    for (let a = c - 4 * Math.sign(up); out.length < 16; a += up) {
      const b = a + up, qa = BD.quote(m, lineOf(a), s), qb = BD.quote(m, lineOf(b), s); if (qa.model == null || qb.model == null) continue;
      const fa = BD.fairPrice(qa.model), fb = BD.fairPrice(qb.model);
      out.push({ a, b, from: qa.model, to: qb.model, gain: qb.model - qa.model, fa, fb, cents: cents(fa, fb), main: lineOf(a) === v.main || lineOf(b) === v.main, text: `${label(m, lineOf(a), s)} to ${fmtV(m, b)}` });
      if (Math.abs(a - c) > 40) break;
    }
    return out;
  }
  function halfCard(v) {
    const steps = halfSteps(v); if (!steps.length) return "";
    const { m } = v, gains = steps.map(x => x.gain).sort((a, b) => a - b), med = gains[gains.length >> 1], max = gains[gains.length - 1];
    const ranked = [...steps].sort((a, b) => b.gain - a.gain), flat = !(max > 1.6 * med && max - med > .008), topN = flat ? [] : ranked.slice(0, 3), nba = BD.game(m.gid).lg === "nba";
    const say = x => `${BD.esc(x.text)} (${(x.gain * 100).toFixed(1)} points of chance${x.cents != null ? ", " + x.cents + " cents" : ""})`;
    const medStep = ranked[ranked.length >> 1];
    return `<div class="card"><header><h2>What half a point is worth</h2></header>
      <p class="note">${flat ? `<b>Flat.</b> Every half point near this line is worth about the same: around ${(med * 100).toFixed(1)} points of win chance${medStep.cents != null ? `, or about ${medStep.cents} cents of price` : ""}. ${nba ? `That is normal for NBA ${m.code === "SPREAD" ? "spreads" : "totals"}, where no final ${m.code === "SPREAD" ? "margin" : "total"} is much more common than its neighbours.` : `No final ${m.code === "SPREAD" ? "margin" : "total"} near this line stands out in the model's games.`}` : `<b>Not all half points are equal here.</b> The most valuable: ${topN.slice(0, 2).map(say).join(" and ")}. A typical half point in this range is worth about ${(med * 100).toFixed(1)}.`}</p>
      <div class="scroll lines-half"><table class="t"><thead><tr><th>Move the line</th><th>Gain<small>points of chance</small></th><th>Worth<small>cents of price</small></th><th>Fair price before</th><th>Fair price after</th><th>Chance before</th><th>Chance after</th></tr></thead><tbody>${steps.map(x => { const rank = topN.indexOf(x); return `<tr class="${x.main ? "mainline" : ""}">
        <td>${BD.esc(x.text)}${rank >= 0 ? ` <span class="tag good">${["most", "2nd most", "3rd most"][rank]}</span>` : ""}</td>
        <td><span class="lines-bar" aria-hidden="true"><i style="width:${Math.max(0, Math.min(100, x.gain / max * 100)).toFixed(0)}%"></i></span>${x.gain >= 0 ? "+" : ""}${(x.gain * 100).toFixed(1)}</td><td>${x.cents == null ? "–" : x.cents}</td>
        <td>${BD.show(x.fa)}</td><td>${BD.show(x.fb)}</td><td>${BD.pct(x.from)}</td><td>${BD.pct(x.to)}</td></tr>`; }).join("")}</tbody></table></div>
      <p class="note"><b>How to use it.</b> When a book charges 10 or 15 cents to buy a half point, compare that with the Worth column: a half point worth more cents than the book charges is worth a closer look, and one worth less is a bad trade. These come from the model's 10,000 games, with pushes left out, so a difference of a few tenths of a point between rows is noise. The shaded rows touch the books' main line.</p></div>`;
  }

  // ---- the chart -------------------------------------------------------------------------------------------------------------
  const chartWidth = () => { const b = root && $("#linesChart", root); return b ? Math.round(b.clientWidth) : 0; };
  function niceStep(span, most) { for (const s of [.5, 1, 2, 5, 10, 20, 25, 50, 100, 200]) if (span / s <= most) return s; return 500; }
  function drawChart() {
    const box = $("#linesChart", root); if (!box || !view) return;
    const W = Math.max(300, chartWidth() || 640), H = W < 520 ? 300 : 380, ml = 40, mr = 14, mt = 30, mb = 48; drawnW = chartWidth();
    const { m, side: s, lo, hi, rows } = view, disp = x => shown(m, toLine(m, x), s);
    const v0 = Math.min(disp(lo), disp(hi)), v1 = Math.max(disp(lo), disp(hi)), X = v => ml + (v - v0) / (v1 - v0) * (W - ml - mr), Y = p => mt + (1 - p) * (H - mt - mb), f = n => n.toFixed(1);
    // Model: one flat step per whole result, the chance at the half line inside it. The rise between two steps is real and is not smoothed.
    const segs = []; for (let k = lo; k < hi; k++) { const p = BD.quote(m, toLine(m, k + .5), s).model; if (p != null) segs.push({ a: Math.min(disp(k), disp(k + 1)), b: Math.max(disp(k), disp(k + 1)), p }); }
    segs.sort((a, b) => a.a - b.a);
    const model = segs.map((g, i) => `${i ? "V" + f(Y(g.p)) : "M" + f(X(g.a)) + " " + f(Y(g.p))}H${f(X(g.b))}`).join("");
    const inside = rows.filter(r => r.v >= v0 && r.v <= v1), mk = inside.filter(r => r.shape != null), market = mk.map((r, i) => `${i ? "L" : "M"}${f(X(r.v))} ${f(Y(r.shape))}`).join("");
    const span = v1 - v0, st = !view.game && span <= 12 ? (span <= 7 ? 1 : 2) : niceStep(span, Math.max(3, Math.floor((W - ml - mr) / 46))), off = !view.game && span <= 12 ? .5 : 0;
    const ticks = []; for (let t = Math.ceil((v0 - off) / st) * st + off; t <= v1 + 1e-9; t += st) ticks.push(+t.toFixed(2));
    const hungV = view.hung.map(L => ({ v: shown(m, L, s), main: L === view.main })).filter(h => h.v >= v0 && h.v <= v1), mainV = view.main == null ? null : shown(m, view.main, s);
    const dots = inside.filter(r => r.q.how === "books" && r.q.market != null);
    // Direct labels sit where the two curves stand furthest apart, each on its own outer side so they cannot cross.
    const asc = rising(m, s), room = inside.filter(r => !Number.isInteger(r.x) && r.q.model != null && X(r.v) > ml + 70 && X(r.v) < W - mr - 70 && r.q.model > .12 && r.q.model < .88);
    const clear = room.filter(r => !dots.some(d => Math.abs(X(d.v) - X(r.v)) < 46) && (mainV == null || Math.abs(X(mainV) - X(r.v)) > 46)), cands = clear.length ? clear : room;
    let at = null; for (const r of cands) if (!at || Math.abs((r.shape ?? r.q.model) - r.q.model) > Math.abs((at.shape ?? at.q.model) - at.q.model) + 1e-9 || (view.shape ? false : Math.abs(r.q.model - .5) < Math.abs(at.q.model - .5))) at = r;
    let labels = "";
    if (at) {
      const modelHigh = at.shape == null || at.q.model >= at.shape;
      const put = (p, text, high, cls) => { const left = high ? asc : !asc, x = X(at.v), y = Y(p); return `<circle class="${cls}" cx="${f(x)}" cy="${f(y)}" r="4"/><text class="lines-direct" x="${f(x + (left ? -9 : 9))}" y="${f(y + (high ? -9 : 17))}" text-anchor="${left ? "end" : "start"}">${text}</text>`; };
      labels = put(at.q.model, "Model", modelHigh, "lines-pt-model") + (at.shape != null ? put(at.shape, "Market", !modelHigh, "lines-pt-market") : "");
    }
    const mainX = mainV == null ? null : X(mainV), mainAnchor = mainX == null ? "" : mainX < ml + 70 ? "start" : mainX > W - mr - 70 ? "end" : "middle";
    box.innerHTML = `<svg class="chart" id="linesSvg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${BD.esc(yTitle(m, s))} at each line, by the model${view.shape ? " and by the market" : ""}. The ladder below has the same numbers.">
      ${[0, .25, .5, .75, 1].map(p => `<line class="grid${p === .5 ? " lines-even" : ""}" x1="${ml}" x2="${W - mr}" y1="${f(Y(p))}" y2="${f(Y(p))}"/><text x="${ml - 6}" y="${f(Y(p) + 4)}" text-anchor="end">${p * 100}%</text>`).join("")}
      ${ticks.map(t => `<line class="grid" x1="${f(X(t))}" x2="${f(X(t))}" y1="${H - mb}" y2="${H - mb + 5}"/><text x="${f(X(t))}" y="${H - mb + 18}" text-anchor="middle">${BD.esc(fmtV(m, t))}</text>`).join("")}
      <text x="${f((ml + W - mr) / 2)}" y="${H - 6}" text-anchor="middle">${BD.esc(xTitle(m, s))}</text>
      ${mainX == null ? "" : `<line class="lines-main" x1="${f(mainX)}" x2="${f(mainX)}" y1="${mt - 4}" y2="${H - mb}"/><text class="lines-direct" x="${f(mainX)}" y="${mt - 10}" text-anchor="${mainAnchor}">Main line ${BD.esc(fmtV(m, mainV))}</text>`}
      ${market ? `<path class="lines-market" d="${market}"/>` : ""}<path class="lines-model" d="${model}"/>
      ${hungV.map(h => `<line class="lines-hung" x1="${f(X(h.v))}" x2="${f(X(h.v))}" y1="${H - mb - 6}" y2="${H - mb + 6}"/>`).join("")}
      ${dots.map(r => `<circle class="lines-dot" cx="${f(X(r.v))}" cy="${f(Y(r.q.market))}" r="${W < 520 ? 3 : 4}"/>`).join("")}
      ${labels}
      <g id="linesHover" hidden><line class="lines-cross" id="linesCross" y1="${mt}" y2="${H - mb}"/><circle class="lines-pt-market" id="linesHm" r="4.5"/><circle class="lines-pt-model" id="linesHs" r="4.5"/></g>
    </svg><div class="lines-tip" id="linesTip" role="status" hidden></div>`;
    view.geo = { W, X, Y, v0, v1, inside };
  }
  // Crosshair and read-out: the nearest rung to the pointer.
  function hover(e) {
    const svg = e && e.target.closest?.("#linesSvg"), g = root && $("#linesHover", root), tip = root && $("#linesTip", root); if (!g || !tip) return;
    if (!svg || !view?.geo) { g.setAttribute("hidden", ""); tip.hidden = true; return; }
    const { W, X, Y, inside } = view.geo, box = svg.getBoundingClientRect(), px = (e.clientX - box.left) / box.width * W;
    let r = null; for (const x of inside) if (!r || Math.abs(X(x.v) - px) < Math.abs(X(r.v) - px)) r = x; if (!r) return;
    const { m, side: s } = view, x = X(r.v), mkt = r.q.market, fromBooks = r.q.how === "books";
    g.removeAttribute("hidden"); const cross = $("#linesCross", g); cross.setAttribute("x1", x); cross.setAttribute("x2", x);
    const hs = $("#linesHs", g), hm = $("#linesHm", g);
    if (r.q.model != null) { hs.setAttribute("cx", x); hs.setAttribute("cy", Y(r.q.model)); hs.removeAttribute("hidden"); } else hs.setAttribute("hidden", "");
    if (mkt != null) { hm.setAttribute("cx", x); hm.setAttribute("cy", Y(mkt)); hm.removeAttribute("hidden"); } else hm.setAttribute("hidden", "");
    tip.innerHTML = `<b>${BD.esc(label(m, r.line, s))}</b>
      <span><i class="lines-k-model"></i>Model ${BD.pct(r.q.model)}, fair ${BD.show(BD.fairPrice(r.q.model))}</span>
      ${mkt == null ? "" : `<span><i class="${fromBooks ? "lines-k-dot" : "lines-k-market"}"></i>Market ${BD.pct(mkt)}, fair ${BD.show(BD.fairPrice(mkt))}${fromBooks ? ` (${r.q.books} book${r.q.books > 1 ? "s" : ""})` : ""}</span>`}
      ${r.q.push > .0005 ? `<span>Push ${BD.pct(r.q.push)}</span>` : ""}`;
    tip.hidden = false; const scale = box.width / W, tw = tip.offsetWidth, left = x * scale > box.width / 2 ? x * scale - tw - 10 : x * scale + 10;
    tip.style.left = Math.max(0, Math.min(box.width - tw, left)) + "px";
  }

  // ---- events ---------------------------------------------------------------------------------------------------------------
  function click(e) {
    const t = e.target.closest("button"); if (!t || !view) return; const d = t.dataset;
    if (d.side != null && t.closest("#linesSide")) { side = +d.side; remember(); draw(true); }
    else if (d.every) { every = +d.every; remember(); draw(true); }
    else if (d.add != null) BDApp.addLeg(view.m.id, view.side, +d.add);
  }
  function change(e) {
    const t = e.target; if (!t.matches?.("input.lines-px") || !view) return;
    const line = +t.dataset.px, r = view.rows.find(x => x.line === line), k = key(view.m, view.side, line), text = t.value.trim(), tr = t.closest("tr"), msg = $(".lines-msg", tr);
    const a = text ? BD.readPrice(text) : null, wm = $(".lines-wm", tr), ws = $(".lines-ws", tr);
    const fill = (cell, val) => { cell.textContent = val == null ? "" : BD.money(val * 100); cell.classList.toggle("up", val > 0); };
    if (!text) typed.delete(k); else typed.set(k, { text: a == null ? t.value : BD.show(a), price: a });
    const bad = !!text && a == null; t.classList.toggle("bad", bad); msg.hidden = !bad; if (bad) t.setAttribute("aria-invalid", "true"); else t.removeAttribute("aria-invalid");
    if (a != null) t.value = BD.show(a);
    const w = a != null && r ? worth(r, a) : null; fill(wm, w ? w.market : null); fill(ws, w ? w.model : null);
    if (w && w.market == null) wm.textContent = "–";
  }
  BDApp.tab({ id: "lines", name: "Alt lines", mount, show });
})();
