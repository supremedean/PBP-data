// Scanner: what the nine books' prices say side by side. Where the cut is smallest, where two books' lines leave a gap,
// which single price is out of step with the others, and how the books compare. Only the gap's landing chance needs the model.
(() => {
  const { $, state } = BDApp, PAGE = 40;
  const VIEWS = [["cut", "Lowest cut"], ["gap", "Gaps between lines"], ["out", "Out of step"], ["books", "Books compared"]];
  let root, shown = PAGE, open = null, all = null, found = [];
  const S = () => state.tool.scan;
  const median = a => { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s.length % 2 ? s[s.length >> 1] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2; };
  const same = (a, b) => a == null && b == null || a === b;
  const twoSided = m => m.rows.some(r => BD.noVig(r[2], r[3]));
  const profit = a => 100 * (BD.dec(a) - 1);                               // what $100 wins at price a

  // ---- facts about one market that don't depend on the books you bet at -------------------------------------------------------
  const facts = new WeakMap();
  function fact(m) {
    let f = facts.get(m); if (f) return f;
    const L = BD.mainLine(m.rows), fair = BD.fair(m.rows, L), q = BD.quote(m, L, 0);
    f = { L, fair, model: q.model }; facts.set(m, f); return f;
  }
  const pSide = (p, side) => p == null ? null : side ? 1 - p : p;
  function everything() {
    if (all) return all;
    const priced = BD.allMarkets().filter(m => m.rows.length), two = priced.filter(twoSided);
    all = { two, left: priced.length - two.length };
    return all;
  }
  function chosen() {
    const s = S();
    return everything().two.filter(m => { const g = BD.game(m.gid); return (s.lg === "all" || g.lg === s.lg) && (!s.game || m.gid === s.game) && (s.kind === "all" || (s.kind === "game" || s.kind === "player" ? m.kind === s.kind : m.code === s.kind)); });
  }

  // ---- the four scans ---------------------------------------------------------------------------------------------------------
  // Lowest cut: the best price on each side at the main line, and what the two together cost.
  function cutRow(m, mine) {
    const f = fact(m), a = BD.best(m.rows, f.L, 0, mine), b = BD.best(m.rows, f.L, 1, mine); if (!a || !b) return null;
    return { key: m.id, m, L: f.L, a, b, hold: BD.noVig(a.price, b.price).hold, fair: f.fair?.p ?? null, model: f.model, lines: [f.L, f.L] };
  }
  // Gaps: side 0 at the line kindest to it and side 1 at the line kindest to it, when those differ.
  // lo and hi are in the result's own units (points, yards, the home margin): side 0 wins above lo, side 1 wins below hi.
  function gapRow(m, mine) {
    if (m.noLine || !m.dist) return null;
    const rows = m.rows.filter(r => !mine || mine.has(r[0])), spread = m.code === "SPREAD";
    const l0s = rows.filter(r => BD.isPrice(r[2])).map(r => r[1]), l1s = rows.filter(r => BD.isPrice(r[3])).map(r => r[1]); if (!l0s.length || !l1s.length) return null;
    // Over wants the lowest line and Under the highest. The home team wants the biggest home line (-2.5 beats -3), the away team the smallest.
    const l0 = spread ? Math.max(...l0s) : Math.min(...l0s), l1 = spread ? Math.min(...l1s) : Math.max(...l1s);
    const lo = spread ? -l0 : l0, hi = spread ? -l1 : l1; if (!(lo < hi)) return null;
    const a = BD.best(m.rows, l0, 0, mine), b = BD.best(m.rows, l1, 1, mine), w0 = profit(a.price), w1 = profit(b.price);
    const sl = BD.split(m.dist, lo), sh = BD.split(m.dist, hi);
    const land = Math.max(0, sl.over - sh.over - sh.push), below = sl.under, above = sh.over, pushLo = sl.push, pushHi = sh.push;
    const avg = land * (w0 + w1) + pushLo * w1 + pushHi * w0 + below * (w1 - 100) + above * (w0 - 100);
    // Break-even landing chance, with a miss counted as equally likely on either side: p * both = (1 - p) * average miss.
    const both = w0 + w1, miss = 100 - both / 2, need = Math.max(0, miss / (miss + both));
    return { key: m.id, m, a, b, l0, l1, lo, hi, width: hi - lo, w0, w1, both, lossLo: 100 - w1, lossHi: 100 - w0, land, below, above, pushLo, pushHi, avg, need, lines: [l0, l1] };
  }
  // Out of step: each book's price at the main line against the fair chance worked out from the other books only.
  function outRows(m, mine) {
    const f = fact(m), at = m.rows.filter(r => same(r[1], f.L)), out = [];
    for (const r of at) {
      if (mine && !mine.has(r[0])) continue;
      const ps = at.filter(o => o !== r).map(o => BD.noVig(o[2], o[3])).filter(Boolean).map(x => x.p); if (ps.length < 3) continue;
      const p0 = median(ps);
      for (const side of [0, 1]) {
        const price = r[2 + side]; if (!BD.isPrice(price)) continue;
        const p = pSide(p0, side), v = BD.ev(p, price); if (!(v > .01)) continue;
        const mp = pSide(f.model, side);
        out.push({ key: m.id + "|" + r[0] + "|" + side, m, L: f.L, book: r[0], side, price, p, n: ps.length, v, mp, agrees: mp != null && BD.ev(mp, price) > 0, lines: [f.L, f.L] });
      }
    }
    return out;
  }
  // Books compared: one row per book over the chosen markets.
  function bookRows(ms) {
    const keys = BDApp.bookKeys(), by = new Map(keys.map(k => [k, { book: k, holds: [], posts: 0, credit: 0, off: 0, lined: 0, read: null }]));
    for (const m of ms) {
      const f = fact(m), g = BD.game(m.gid);
      for (const r of m.rows) { const b = by.get(r[0]); if (!b) continue; const nv = BD.noVig(r[2], r[3]); if (nv) b.holds.push(nv.hold); if (g.pxAt && (!b.read || g.pxAt > b.read)) b.read = g.pxAt; }
      for (const side of [0, 1]) {
        const at = m.rows.filter(r => same(r[1], f.L) && BD.isPrice(r[2 + side])); if (at.length < 2) continue;
        const top = Math.max(...at.map(r => BD.dec(r[2 + side]))), tied = at.filter(r => BD.dec(r[2 + side]) === top);
        for (const r of at) { const b = by.get(r[0]); if (b) b.posts++; }
        for (const r of tied) { const b = by.get(r[0]); if (b) b.credit += 1 / tied.length; }
      }
      if (!m.noLine && m.rows.length >= 3) {
        const offs = m.rows.filter(r => r[1] !== f.L);
        for (const r of m.rows) { const b = by.get(r[0]); if (b) b.lined++; }
        if (offs.length === 1) { const b = by.get(offs[0][0]); if (b) b.off++; }
      }
    }
    return [...by.values()].map(b => ({ ...b, n: b.holds.length, cut: median(b.holds), best: b.posts ? b.credit / b.posts : null, offShare: b.lined ? b.off / b.lined : null }));
  }

  // ---- words ------------------------------------------------------------------------------------------------------------------
  const gameOf = m => BD.game(m.gid);
  const sub = (m, L) => m.code === "SPREAD" ? `Spread, ${BD.lineText(m, L, 0)}` : m.code === "ML" ? "Moneyline" : m.code === "TOTAL" ? `Total ${BD.fmtLine(L)}` : m.noLine || m.code === "TD" ? m.short : `${m.short} ${BD.fmtLine(L)}`;
  const sideText = (m, L, side) => m.kind === "game" ? BD.lineText(m, L, side) + (m.code === "ML" ? " to win" : "") : m.noLine ? `${m.short}: ${m.sides[side]}` : m.code === "TD" ? BD.lineText(m, L, side) : `${BD.lineText(m, L, side)} ${m.short}`;
  const shortSide = (m, L, side) => m.kind === "game" && m.code !== "TOTAL" ? BD.lineText(m, L, side) : m.sides[side];
  const whoCell = (m, line2, key) => `<button type="button" class="scan-open" data-key="${BD.esc(key)}" aria-expanded="${open === key}"><b>${BD.esc(m.who)}</b><small>${BD.esc(line2)}${m.kind === "player" ? ` · ${BD.esc(BD.title(gameOf(m)))}` : ""}</small></button>`;
  const priceCell = (x, label) => `<span class="num">${BD.show(x.price)}</span><small>${BD.esc(label)} · ${BD.esc(BD.bookName(x.book))}</small>`;
  const pctCell = p => `<td class="num">${BD.pct(p)}</td>`;
  const dollars = (v, d = 2) => (v > 0 ? "+" : "") + BD.money(v, d);
  const pctOrNone = (p, d = 1) => p != null && p < .0005 && p > 0 ? "under 0.1%" : BD.pct(p, d);

  // ---- the page ---------------------------------------------------------------------------------------------------------------
  function mount(el) {
    root = el;
    const s = state.tool.scan = Object.assign({ lg: "all", game: "", kind: "all", view: "cut", sort: "cut", dir: 1 }, state.tool.scan || {});
    if (!["all", "nba", "nfl"].includes(s.lg)) s.lg = "all";
    if (!VIEWS.some(v => v[0] === s.view)) s.view = "cut";
    if (s.game && !BD.game(s.game)) s.game = "";
    el.innerHTML = `
      <p class="lede"><b>Nine books, side by side.</b> See where the books' cut is smallest, where two books hang different lines and leave a gap between them, and which single price is out of step with the rest. Only the gap's landing chance comes from the model.</p>
      <div class="card"><header><h2>Today's board in five numbers</h2><span class="note">All games, all nine books</span></header><div class="tiles" id="scanTiles"></div><p class="note" id="scanTilesNote"></p></div>
      <div class="card">
        <div class="scan-controls">
          <div class="field"><span id="scanLgLabel">League</span><div class="seg" role="group" aria-labelledby="scanLgLabel" id="scanLg"></div></div>
          <label class="field"><span>Game</span><select id="scanGame"></select></label>
          <label class="field"><span>Kind of market</span><select id="scanKind"></select></label>
        </div>
        <div class="field"><span>Books you bet at</span><div id="scanBooks"></div><span class="hint">Best prices and gaps use only these books. The market's fair chance always uses all nine.</span></div>
        <div class="field"><span id="scanViewLabel">Show</span><div class="seg scan-views" role="group" aria-labelledby="scanViewLabel" id="scanView"></div></div>
      </div>
      <div class="card" id="scanOut"></div>`;
    BDApp.booksBar($("#scanBooks", el));
    BDApp.on("books", () => { shown = PAGE; open = null; if (root && !root.hidden) draw(); });
    el.addEventListener("click", click); el.addEventListener("change", change);
    addEventListener("resize", fit);
    tiles(); controls(); draw();
  }

  function tiles() {
    const { two, left } = everything(), one = [], bb = []; let multi = 0;
    for (const m of two) {
      for (const r of m.rows) { const nv = BD.noVig(r[2], r[3]); if (nv) one.push(nv.hold); }
      const c = cutRow(m, null); if (c) bb.push(c.hold);
      if (BD.lines(m.rows).length > 1) multi++;
    }
    const m1 = median(one), m2 = median(bb), low = bb.filter(h => h < .01).length, neg = bb.filter(h => h < 0).length;
    $("#scanTiles", root).innerHTML = `
      <div class="tile key"><span>Markets scanned</span><b>${two.length}</b><small>with a price on both sides</small></div>
      <div class="tile"><span>Typical cut, one book</span><b>${BD.pct(m1)}</b><small>middle of ${one.length} two-sided prices</small></div>
      <div class="tile"><span>Typical cut, best of nine</span><b>${BD.pct(m2)}</b><small>best price each side, main line</small></div>
      <div class="tile"><span>Cut under 1%</span><b>${low}</b><small>markets${neg ? `, ${neg} below zero` : ""}</small></div>
      <div class="tile"><span>Different lines</span><b>${multi}</b><small>markets where books disagree on the line</small></div>`;
    $("#scanTilesNote", root).innerHTML = `The cut is the share of every dollar bet that a book keeps when both sides are bet evenly. Shopping all nine books takes the typical cut from ${BD.pct(m1)} to ${BD.pct(m2)}${m1 != null && m2 != null ? `, about ${BD.money((m1 - m2) * 100)} back on every $100 bet` : ""}. ${left} more markets are left out because no book prices both sides (mostly First TD, First Basket, Double-Double and Anytime TD, where books post only Yes). With one side missing there is no cut to measure and no fair chance to work out.`;
  }

  function controls() {
    const s = S(), games = BD.data().games.filter(g => s.lg === "all" || g.lg === s.lg);
    if (s.game && !games.some(g => g.id === s.game)) s.game = "";
    $("#scanLg", root).innerHTML = [["all", "All"], ["nba", "NBA"], ["nfl", "NFL"]].map(([k, t]) => `<button type="button" id="scanLg-${k}" data-lg="${k}" aria-pressed="${s.lg === k}">${t}</button>`).join("");
    $("#scanGame", root).innerHTML = `<option value="">All games</option>` + games.map(g => `<option value="${BD.esc(g.id)}" ${g.id === s.game ? "selected" : ""}>${g.lg.toUpperCase()} · ${BD.esc(BD.title(g))} · ${BD.esc(BD.when(g.kick))}</option>`).join("");
    const have = new Set(everything().two.filter(m => { const g = gameOf(m); return (s.lg === "all" || g.lg === s.lg) && (!s.game || m.gid === s.game); }).map(m => m.code));
    if (!["all", "game", "player"].includes(s.kind) && !have.has(s.kind)) s.kind = "all";
    $("#scanKind", root).innerHTML = `<option value="all" ${s.kind === "all" ? "selected" : ""}>Everything</option><option value="game" ${s.kind === "game" ? "selected" : ""}>Game lines</option><option value="player" ${s.kind === "player" ? "selected" : ""}>Player props</option><optgroup label="One market">${BD.ORDER.filter(c => have.has(c)).map(c => `<option value="${BD.esc(c)}" ${s.kind === c ? "selected" : ""}>${BD.esc(BD.NAMES[c] || c)}</option>`).join("")}</optgroup>`;
    $("#scanView", root).innerHTML = VIEWS.map(([k, t]) => `<button type="button" id="scanView-${k}" data-view="${k}" aria-pressed="${s.view === k}">${t}</button>`).join("");
  }

  const more = n => n > shown ? `<div class="row scan-more"><button type="button" class="btn ghost" id="scanMore" data-more>Show more</button><span class="note">Showing ${shown} of ${n}</span></div>` : "";
  const head = (title, count, unit) => `<header><h2>${title}</h2><span class="note" id="scanCount">${count} ${unit}${count === 1 ? "" : "s"} found</span></header>`;
  const stale = () => { const ms = chosen(), at = [...new Set(ms.map(m => gameOf(m).pxAt).filter(Boolean))].sort().pop(); return at ? `Prices were read ${BD.when(at)} (${BD.ago(at)}).` : ""; };

  function draw() {
    const s = S(), ms = chosen(), mine = BDApp.myBooks(), out = $("#scanOut", root);
    if (s.view === "cut") drawCut(out, ms, mine); else if (s.view === "gap") drawGap(out, ms, mine); else if (s.view === "out") drawOut(out, ms, mine); else drawBooks(out, ms);
    fit();
  }
  // Keeps the opened panel as wide as the card, not as wide as the scrolling table.
  function fit() { const sc = root && $("#scanOut .scroll", root); if (sc) root.style.setProperty("--scan-w", sc.clientWidth + "px"); }

  function table(cols, rows, rowHtml, view) {
    const page = rows.slice(0, shown);
    return `<div class="scroll"><table class="t scan-t"><thead><tr>${cols.map(c => `<th scope="col">${c}</th>`).join("")}</tr></thead><tbody>${page.map(r => `<tr class="scan-row${open === r.key ? " scan-on" : ""}" data-key="${BD.esc(r.key)}">${rowHtml(r)}</tr>${open === r.key ? `<tr class="scan-detail"><td colspan="${cols.length}">${detail(r, view)}</td></tr>` : ""}`).join("")}</tbody></table></div>${more(rows.length)}`;
  }

  function drawCut(out, ms, mine) {
    const rows = ms.map(m => cutRow(m, mine)).filter(Boolean).sort((a, b) => a.hold - b.hold); found = rows;
    const neg = rows.filter(r => r.hold < 0).length;
    out.innerHTML = head("Lowest cut", rows.length, "market") + (rows.length ? `
      <p class="note">One row per market at its main line: the best price on each side, and what the two cost together. A cut near zero means the price you take is close to fair, whichever side you like. Tap a row for every book.${rows.some(r => r.m.noLine && r.m.code !== "ML") ? " On a long shot such as First TD the cut looks small because nearly all of it sits on the No side, so the Yes price can still be well short of fair." : ""}</p>
      ${neg ? `<p class="warn">${neg} market${neg > 1 ? "s are" : " is"} tagged <b>both sides pay</b>: the two best prices together pay more than they cost. That usually means one of the two prices is stale. ${stale()} Check both books before you count on it.</p>` : ""}
      ${table(["Market", "Cut", "Over, Yes or home", "Under, No or away", "Market's chance<small>first side</small>", "Model's chance<small>first side</small>"], rows, r => `
        <td>${whoCell(r.m, sub(r.m, r.L), r.key)}</td>
        <td class="num">${BD.pct(r.hold, 2)}${r.hold < 0 ? `<small><span class="tag warnt">both sides pay</span></small>` : ""}</td>
        <td>${priceCell(r.a, shortSide(r.m, r.L, 0))}</td><td>${priceCell(r.b, shortSide(r.m, r.L, 1))}</td>
        ${pctCell(r.fair)}${pctCell(r.model)}`, "cut")}
      <p class="note">The market's chance is the middle of all the books that price both sides, cut removed. The model's chance sits in its own column as a second opinion. It has not been shown to beat the books.</p>` : `<p class="empty">${ms.length ? "None of the books you bet at price both sides of these markets at the main line." : "No market here has a price on both sides."}</p>`);
  }

  function drawGap(out, ms, mine) {
    const rows = ms.map(m => gapRow(m, mine)).filter(Boolean).sort((a, b) => b.avg - a.avg); found = rows;
    const lined = ms.filter(m => !m.noLine).length;
    out.innerHTML = head("Gaps between lines", rows.length, "gap") + (rows.length ? `
      <p class="note">When two books hang different lines you can take each side at the line kindest to it. If the result lands between the two lines, both bets win. If it misses, one wins and one loses, and you are out the difference. All figures are for $100 on each side.</p>
      <p class="warn">The landing chance is the model's and it is unproven. Different lines at different books are often just one book being slow, and that price can be gone when you open the app. ${stale()} A positive average is worth a closer look, nothing more.</p>
      ${table(["Market", "Average<small>model, per $200</small>", "First bet", "Second bet", "Gap", "Lands<small>model</small>", "Needs<small>to break even</small>", "Wins<small>if it lands</small>", "Loses<small>if it misses</small>"], rows, r => `
        <td>${whoCell(r.m, r.m.kind === "game" ? r.m.name : r.m.short, r.key)}</td>
        <td class="num ${r.avg > 0 ? "up" : ""}">${dollars(r.avg)}</td>
        <td>${priceCell(r.a, BD.lineText(r.m, r.l0, 0))}</td><td>${priceCell(r.b, BD.lineText(r.m, r.l1, 1))}</td>
        <td class="num">${BD.fmtLine(r.width)}</td>${pctCell(r.land)}${pctCell(r.need)}
        <td class="num">${dollars(r.both)}</td>
        <td class="num">${lossText(r)}</td>`, "gap")}
      <p class="note">Lands: the share of the simulator's games that finish strictly between the two lines. A result exactly on a whole-number line refunds that side while the other wins; the average counts those too. Needs: the landing chance that breaks even, counting a miss as equally likely on either side.</p>` : `<p class="empty">${!ms.length ? "No market here has a price on both sides." : !lined ? "These markets have no line to disagree on." : "The books you bet at all hang the same line in these markets."}</p>`);
  }
  const lossText = r => { const lo = Math.max(r.lossLo, r.lossHi), hi = Math.min(r.lossLo, r.lossHi); return lo <= 0 ? `<span class="tag warnt">pays either way</span>` : Math.abs(lo - hi) < .005 ? BD.money(-lo) : `${BD.money(-lo)}<small>or ${hi <= 0 ? dollars(-hi) : BD.money(-hi)}</small>`; };

  function drawOut(out, ms, mine) {
    const rows = ms.flatMap(m => outRows(m, mine)).sort((a, b) => b.v - a.v); found = rows;
    out.innerHTML = head("Out of step", rows.length, "price") + (rows.length ? `
      <p class="note">Each book's price at the main line, set against a fair price worked out from the <b>other</b> books only (at least three of them, cut removed). Listed when the price is worth more than $1 per $100 against it.</p>
      <p class="warn">A price that looks out of step is most often a stale read or a book about to move. ${stale()} The project's own study found no book profitable to bet blindly. Treat these as worth a closer look, and check the book before you bet.</p>
      ${table(["Bet", "Value<small>per $100</small>", "Price", "Others' fair price", "Model's fair price"], rows, r => `
        <td>${whoCell(r.m, sideText(r.m, r.L, r.side), r.key)}</td>
        <td class="num up">${dollars(r.v * 100)}</td>
        <td class="num">${BD.show(r.price)}<small>${BD.esc(BD.bookName(r.book))}</small></td>
        <td class="num">${BD.show(BD.fairPrice(r.p))}<small>${r.n} other books</small></td>
        <td class="num">${BD.show(BD.fairPrice(r.mp))}${r.agrees ? `<small><span class="tag good">model agrees</span></small>` : ""}</td>`, "out")}
      <p class="note">Value is the average profit per $100 if the other books' fair price were exactly right. "Model agrees" means the model's own chance also makes the price positive. That is a second opinion, not proof.</p>` : `<p class="empty">${ms.length ? "No price at the books you bet at beats the other books' fair price by more than $1 per $100 in these markets." : "No market here has a price on both sides."}</p>`);
  }

  const SORTS = { name: r => BD.bookName(r.book).toLowerCase(), n: r => r.n, cut: r => r.cut, best: r => r.best, off: r => r.offShare, read: r => r.read };
  function drawBooks(out, ms) {
    const s = S(), key = SORTS[s.sort] ? s.sort : "cut", get = SORTS[key], mine = BDApp.myBooks();
    const rows = bookRows(ms).filter(r => r.n || r.posts).sort((a, b) => { const x = get(a), y = get(b); return x == null ? 1 : y == null ? -1 : (x < y ? -1 : x > y ? 1 : 0) * s.dir; }); found = rows;
    const top = Math.max(.0001, ...rows.map(r => r.cut || 0));
    const th = (k, t) => `<th scope="col" ${key === k ? `aria-sort="${s.dir > 0 ? "ascending" : "descending"}"` : ""}><button type="button" id="scanSort-${k}" data-sort="${k}">${t}</button></th>`;
    out.innerHTML = head("Books compared", rows.length, "book") + (rows.length ? `
      <p class="note">How each book prices the markets chosen above. Tap a column heading to sort.</p>
      <div class="scroll"><table class="t scan-t scan-books"><thead><tr>${th("name", "Book")}${th("n", "Markets priced<small>both sides</small>")}${th("cut", "Typical cut")}${th("best", "Has the best price")}${th("off", "Alone off the usual line")}${th("read", "Prices read")}</tr></thead><tbody>${rows.map(r => `<tr>
        <td><b>${BD.esc(BD.bookName(r.book))}</b>${mine && !mine.has(r.book) ? `<small>not one you bet at</small>` : ""}</td>
        <td class="num">${r.n}</td>
        <td class="num"><span class="scan-bar" aria-hidden="true"><i style="width:${r.cut == null ? 0 : Math.max(2, r.cut / top * 100).toFixed(0)}%"></i></span>${BD.pct(r.cut, 2)}</td>
        <td class="num">${BD.pct(r.best, 0)}<small>of ${r.posts} prices</small></td>
        <td class="num">${BD.pct(r.offShare, 1)}<small>${r.off} of ${r.lined} markets</small></td>
        <td class="num">${r.read ? `${BD.esc(BD.when(r.read))}<small>${BD.esc(BD.ago(r.read))}</small>` : "–"}</td></tr>`).join("")}</tbody></table></div>
      <p class="note">Typical cut is the middle one of the book's two-sided prices. "Has the best price" counts its prices at the usual line where at least two books post one, and a tie for best is shared between the books in it. "Alone off the usual line" counts markets with three or more books where every other book hangs the same line. The saved prices carry one read time per game, so the newest is shown for each book.</p>
      <p class="warn">A low cut or a frequent best price says where to shop first. It does not make a book's prices good bets. The project's own study found no book profitable to bet blindly.</p>` : `<p class="empty">No book prices both sides of a market here.</p>`);
  }

  // ---- the panel under an opened row ----------------------------------------------------------------------------------------
  function detail(r, view) {
    const m = r.m, g = gameOf(m), mine = BDApp.myBooks(), f = fact(m), order = BDApp.bookKeys();
    const tops = [0, 1].map(side => BD.best(m.rows, r.lines[side], side, mine));
    const rows = [...m.rows].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
    const isBest = (row, side) => tops[side] && same(row[1], r.lines[side]) && BD.isPrice(row[2 + side]) && (!mine || mine.has(row[0])) && BD.dec(row[2 + side]) === BD.dec(tops[side].price);
    const lineCell = v => v == null ? "–" : m.code === "SPREAD" ? BD.fmtLine(v, true) : BD.fmtLine(v);
    const fairLine = f.fair ? `The market makes ${BD.esc(sideText(m, f.L, 0))} a ${BD.pct(f.fair.p)} chance, from ${f.fair.n} book${f.fair.n > 1 ? "s" : ""} pricing both sides (fair prices ${BD.show(BD.fairPrice(f.fair.p))} and ${BD.show(BD.fairPrice(1 - f.fair.p))}).` : "No book prices both sides at the main line, so the market has no fair chance here.";
    const modelLine = f.model != null ? ` The model makes it ${BD.pct(f.model)} (fair prices ${BD.show(BD.fairPrice(f.model))} and ${BD.show(BD.fairPrice(1 - f.model))}).` : "";
    let lead = "";
    if (view === "gap") lead = `<p class="note"><b>${BD.esc(BD.lineText(m, r.l0, 0))} at ${BD.show(r.a.price)} and ${BD.esc(BD.lineText(m, r.l1, 1))} at ${BD.show(r.b.price)}, $100 each.</b> ${m.code === "SPREAD" ? `Both win when ${BD.esc(m.sides[0])} wins by more than ${BD.fmtLine(r.lo)} and less than ${BD.fmtLine(r.hi)}` : `Both win on more than ${BD.fmtLine(r.lo)} and fewer than ${BD.fmtLine(r.hi)}`}: ${dollars(r.both)}. The model lands there in ${pctOrNone(r.land)} of its games. It finishes ${m.code === "SPREAD" ? "below the gap" : "under both lines"} in ${BD.pct(r.below)} (${dollars(r.w1 - 100)}) and ${m.code === "SPREAD" ? "above the gap" : "over both lines"} in ${BD.pct(r.above)} (${dollars(r.w0 - 100)})${r.pushLo + r.pushHi > .0005 ? `, and lands exactly on a line in ${BD.pct(r.pushLo + r.pushHi)}, where one side wins and the other is refunded` : ""}.</p>`;
    else if (view === "out") lead = `<p class="note"><b>${BD.esc(BD.bookName(r.book))} has ${BD.esc(sideText(m, r.L, r.side))} at ${BD.show(r.price)}.</b> The other ${r.n} books, cut removed, make it a ${BD.pct(r.p)} chance, a fair price of ${BD.show(BD.fairPrice(r.p))}. At ${BD.show(r.price)} the bet needs ${BD.pct(BD.implied(r.price))} to break even.${r.mp != null ? ` The model makes it ${BD.pct(r.mp)}.` : ""}</p>`;
    else lead = `<p class="note">${fairLine}${modelLine}</p>`;
    const adds = [0, 1].map(side => tops[side] ? `<button type="button" class="btn sm scan-add" data-add="${side}" data-mid="${BD.esc(m.id)}" data-line="${r.lines[side] ?? ""}" data-book="${tops[side].book}">Add ${BD.esc(BD.lineText(m, r.lines[side], side))} ${BD.show(tops[side].price)} · ${BD.esc(BD.bookName(tops[side].book))}</button>` : "").join("");
    return `<div class="scan-dbox">
      ${lead}
      <div class="scroll"><table class="t scan-inner"><thead><tr><th scope="col">Book</th>${m.noLine ? "" : `<th scope="col">${m.code === "SPREAD" ? BD.esc(m.sides[0]) + " line" : "Line"}</th>`}<th scope="col">${BD.esc(m.sides[0])}</th><th scope="col">${BD.esc(m.sides[1])}</th><th scope="col">Cut</th></tr></thead><tbody>${rows.map(row => { const nv = BD.noVig(row[2], row[3]), away = mine && !mine.has(row[0]); return `<tr${away ? ` class="scan-away"` : ""}><td>${BD.esc(BD.bookName(row[0]))}${view === "out" && row[0] === r.book ? ` <span class="tag">this price</span>` : ""}</td>${m.noLine ? "" : `<td class="num">${lineCell(row[1])}</td>`}<td class="num${isBest(row, 0) ? " best" : ""}">${BD.show(row[2])}</td><td class="num${isBest(row, 1) ? " best" : ""}">${BD.show(row[3])}</td><td class="num">${nv ? BD.pct(nv.hold) : "–"}</td></tr>`; }).join("")}</tbody></table></div>
      <div class="row">${adds}</div>
      <p class="note">${view === "gap" ? "Shaded: the best price at each side's own line. The slip holds one side of a market at a time, so adding the second replaces the first. " : "Shaded: the best price on each side at the main line" + (mine ? " among the books you bet at. " : ". ")}${BD.esc(BD.title(g))}, ${BD.esc(BD.when(g.kick))}. Prices read ${BD.esc(BD.when(g.pxAt))} (${BD.esc(BD.ago(g.pxAt))}).${m.kind === "player" && m.pp < .9 ? ` The model gives him a ${BD.pct(m.pp, 0)} chance to play.` : ""}</p>
    </div>`;
  }

  // ---- events -----------------------------------------------------------------------------------------------------------------
  function click(e) {
    const t = e.target.closest("button"), d = t?.dataset, s = S();
    if (t && d.add != null) { BDApp.addLeg(d.mid, +d.add, d.line === "" ? null : +d.line, d.book); return; }
    if (t && d.lg) { s.lg = d.lg; reset(true); return; }
    if (t && d.view) { s.view = d.view; reset(true); $("#scanView-" + s.view, root)?.focus(); return; }
    if (t && "more" in d) { const from = shown; shown += PAGE; draw(); root.querySelectorAll(".scan-row")[from]?.querySelector(".scan-open")?.focus(); return; }
    if (t && d.sort) { if (s.sort === d.sort) s.dir = -s.dir; else { s.sort = d.sort; s.dir = d.sort === "best" || d.sort === "n" || d.sort === "read" ? -1 : 1; } BDApp.save(); draw(); $("#scanSort-" + s.sort, root)?.focus(); return; }
    if (e.target.closest(".scan-detail")) return;
    const tr = e.target.closest("tr.scan-row"); if (!tr) return;
    const key = tr.dataset.key; open = open === key ? null : key; draw();
    [...root.querySelectorAll(".scan-open")].find(b => b.dataset.key === key)?.focus({ preventScroll: true });
  }
  function change(e) {
    const t = e.target, s = S();
    if (t.id === "scanGame") { s.game = t.value; reset(true); $("#scanGame", root).focus(); }
    else if (t.id === "scanKind") { s.kind = t.value; reset(false); }
  }
  function reset(redoControls) { shown = PAGE; open = null; if (redoControls) controls(); BDApp.save(); draw(); }

  BDApp.tab({ id: "scan", name: "Scanner", mount, show: () => root && draw() });
})();
