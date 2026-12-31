// Slip builder: pick legs, see the slip's price against its fair price two ways (the market's and the model's),
// with legs of one game counted together, then size the stake.
(() => {
  const { $, state } = BDApp, S = () => state.slip;
  let root, pick, draft = { side: 0, line: null }, basis = "market", parlayTyped = null, fromBook = null; // fromBook: the slip FanDuel's fetched price belongs to
  const stepOf = m => m.code === "SPREAD" || m.code === "TOTAL" ? .5 : 1;
  const legName = (m, l) => `${m.kind === "player" ? BD.esc(m.who) + " " : ""}${BD.esc(BD.lineText(m, l.line, l.side))}${m.kind === "player" && !m.noLine && m.code !== "TD" ? " " + BD.esc(m.short) : m.kind === "game" && m.code === "ML" ? " to win" : ""}`;
  const price = (m, l) => { // the price this leg is taken at, and where it came from
    if (l.typed != null) return { price: l.typed, book: null, typed: true };
    const line = m.noLine ? null : l.line;
    if (l.book) { const a = BD.priceAt(m.rows, l.book, line, l.side); if (a != null) return { price: a, book: l.book }; }
    return BD.best(m.rows, line, l.side, BDApp.myBooks()) || BD.best(m.rows, line, l.side) || { price: null, book: null };
  };
  const offers = (m, l) => m.rows.filter(r => (m.noLine || r[1] === l.line) && BD.isPrice(r[2 + l.side])).map(r => ({ book: r[0], price: r[2 + l.side] })).sort((a, b) => BD.dec(b.price) - BD.dec(a.price));
  const slipLink = (m, l, book) => { const g = BD.game(m.gid), u = m.kind === "player" ? g.slips?.players?.[m.pid]?.[m.code]?.[book] : g.slips?.game?.[m.code]?.[book]; const row = m.rows.find(r => r[0] === book); return u && row && (m.noLine || row[1] === l.line) && /^https:\/\//.test(u[l.side] || "") ? u[l.side] : null; };

  function mount(el) {
    root = el;
    el.innerHTML = `
      <p class="lede"><b>Paste your slip, get a straight answer.</b> What it should pay, how much the book keeps, the best book for each leg, the leg that hurts it most and a swap worth a look. Legs from one game are counted together the way the simulator's games moved, not just multiplied.</p>
      <div class="card"><header><h2>Paste a slip</h2><button type="button" class="btn ghost sm" data-example>Try an example</button></header>
        <label class="field"><span>One leg per line, the way your book writes it. Add the parlay price on its own line if you have it.</span><textarea id="slipPaste" rows="5" placeholder="Joe Burrow Over 279.5 Passing Yards&#10;Ja'Marr Chase 90+ Receiving Yards&#10;Bengals -10.5&#10;Parlay +750"></textarea></label>
        <div class="row"><button type="button" class="btn" data-paste>Check this slip</button><span class="note">NFL and NBA games that haven't started only. Nothing you paste leaves this page.</span></div><div id="slipMiss"></div></div>
      <div class="card"><header><h2>Or add a leg</h2><div id="slipBooks"></div></header><div id="slipPick"></div><div id="slipDraft"></div></div>
      <div id="slipBody"></div>`;
    BDApp.booksBar($("#slipBooks", el));
    pick = BDApp.picker($("#slipPick", el), { id: "sp", value: state.tool.slipPick, onChange: m => { draft = { side: 0, line: null }; state.tool.slipPick = m?.id; BDApp.save(); drawDraft(); } });
    BDApp.on("sent", () => { parlayTyped = null; fromBook = null; });   // a slip sent from elsewhere starts without the last one's parlay price
    BDApp.on("slip", drawBody); BDApp.on("books", () => { drawDraft(); drawBody(); });
    el.addEventListener("click", click); el.addEventListener("change", change);
    drawDraft(); drawBody();
  }

  // ---- the leg being chosen -------------------------------------------------------------------------------------------------
  function drawDraft() {
    const m = pick.get(), box = $("#slipDraft", root); if (!m) { box.innerHTML = ""; return; }
    const main = BD.mainLine(m.rows), hung = BD.lines(m.rows);
    if (!m.noLine && draft.line == null) draft.line = main ?? (m.dist ? Math.round(BD.mean(m.dist)) + .5 : null);
    const l = { mid: m.id, side: draft.side, line: m.noLine ? null : draft.line }, q = BD.quote(m, l.line, l.side), b = price(m, l);
    box.innerHTML = `<div class="draft">
      <div class="row">
        <div class="seg" role="group" aria-label="Side">${m.sides.map((s, i) => m.yes != null && i ? "" : `<button type="button" data-side="${i}" aria-pressed="${draft.side === i}">${BD.esc(m.code === "TD" ? (i ? "No TD" : "Scores a TD") : s)}</button>`).join("")}</div>
        ${m.noLine ? "" : `<div class="stepper" role="group" aria-label="Line"><button type="button" class="btn ghost sm" data-step="-1" aria-label="Lower the line">−</button><input class="in" id="draftLine" type="number" inputmode="decimal" step="${stepOf(m)}" value="${l.line}" aria-label="Line"><button type="button" class="btn ghost sm" data-step="1" aria-label="Raise the line">+</button></div>`}
        ${hung.length > 1 && !m.noLine ? `<div class="chips">${hung.map(v => `<button type="button" class="chip" data-line="${v}" aria-pressed="${v === l.line}">${m.code === "SPREAD" ? BD.fmtLine(draft.side ? -v : v, true) : BD.fmtLine(v)}</button>`).join("")}</div>` : ""}
      </div>
      <div class="tiles">
        <div class="tile"><span>Best price</span><b>${BD.show(b.price)}</b><small>${b.book ? BD.esc(BD.bookName(b.book)) : m.rows.length ? "No book hangs this line. Type its price after adding." : "No book price"}</small></div>
        <div class="tile"><span>Market fair</span><b>${BD.show(BD.fairPrice(q.market))}</b><small>${q.market == null ? "No two-sided price to work from" : q.how === "shape" ? `Worked out from the ${BD.fmtLine(q.main)} main line` : `Middle of ${q.books} book${q.books > 1 ? "s" : ""}, cut removed`}</small></div>
        <div class="tile"><span>Model fair</span><b>${BD.show(BD.fairPrice(q.model))}</b><small>${q.model == null ? "" : "Wins in " + BD.pct(q.model, 0) + " of simulated games"}</small></div>
      </div>
      <div class="row"><button type="button" class="btn" data-add>Add to slip</button><span class="note">${BD.esc(BD.title(BD.game(m.gid)))}, ${BD.when(BD.game(m.gid).kick)}${m.kind === "player" && m.pp < .9 ? `. The model gives him a ${BD.pct(m.pp, 0)} chance to play; numbers count only games he plays.` : ""}</span></div>
    </div>`;
  }

  // ---- the slip -------------------------------------------------------------------------------------------------------------
  function figures() {
    const legs = S().map(l => { const m = BD.market(l.mid), q = BD.quote(m, l.line, l.side), b = price(m, l); return { l, m, q, ...b }; });
    const priced = legs.length > 0 && legs.every(x => x.price != null), mult = priced ? legs.reduce((a, x) => a * BD.dec(x.price), 1) : null;
    const hasMarket = legs.length > 0 && legs.every(x => x.q.market != null), hasModel = legs.length > 0 && legs.every(x => x.q.model != null);
    const tog = key => BD.together(legs.map(x => ({ m: x.m, side: x.l.side, p: x.q[key] })));
    const market = hasMarket ? tog("market") : null, model = hasModel ? tog("model") : null;
    const slipDec = legs.length > 1 && parlayTyped != null ? BD.dec(parlayTyped) : mult;
    return { legs, priced, mult, slipDec, market, model };
  }

  // ---- the slip check -------------------------------------------------------------------------------------------------------
  const CUT = .045;                                                         // a usual book's cut per leg, for "what a typical book would pay"
  const P = (legs, key) => legs.length ? BD.together(legs.map(x => ({ m: x.m, side: x.l.side, p: x.q[key] }))).p : 1;
  const mk = (m, side, line, book = null) => { const l = { mid: m.id, side, line: m.noLine ? null : line, book, typed: null }, b = price(m, l); return { l, m, q: BD.quote(m, l.line, side), ...b }; };
  function check(f, dec, sameGame) {
    const n = f.legs.length, key = f.market ? "market" : f.model ? "model" : null; if (!key) return null;
    const all = f[key].p, mine = BDApp.myBooks();
    const rows = f.legs.map((x, i) => { const rest = f.legs.filter((_, j) => j !== i), restP = P(rest, key), cond = Math.min(1, all / restP), best = BD.best(x.m.rows, x.m.noLine ? null : x.l.line, x.l.side, mine);
      return { x, i, rest, restP, cond, val: x.price != null ? cond * BD.dec(x.price) - 1 : null, best: best && x.price != null && BD.dec(best.price) > BD.dec(x.price) + 1e-9 ? best : null }; });
    const judged = rows.filter(r => r.val != null), worst = n > 1 && judged.length ? judged.reduce((a, b) => b.val < a.val ? b : a) : null;
    // Swaps for the leg that hurts most: the same player (or game) in tonight's markets, same direction, at lines the books hang.
    let swaps = [];
    if (worst) {
      const w = worst.x, taken = new Set(f.legs.map(x => x.m.id)), seen = [];
      for (const m of BD.markets(BD.game(w.m.gid))) {
        if (m.kind !== w.m.kind || m.pid !== w.m.pid || (taken.has(m.id) && m !== w.m) || !m.rows.length) continue;
        for (const line of m.noLine ? [null] : BD.lines(m.rows)) for (const side of m === w.m || m.kind === "game" && m.code !== "TOTAL" && w.m.code !== "TOTAL" ? [w.l.side] : m.kind === "game" ? [0, 1] : [m.yes != null ? 0 : w.l.side]) {
          if (m === w.m && line === w.l.line) continue;
          const c = mk(m, side, line); if (c.price == null || c.q[key] == null || BD.dec(c.price) > 8) continue;
          const cond = Math.min(1, P([...worst.rest, c], key) / worst.restP), val = cond * BD.dec(c.price) - 1;
          if (val > worst.val + .015) seen.push({ c, cond, val });
        }
      }
      swaps = seen.sort((a, b) => b.val - a.val).slice(0, 3);
    }
    const typical = (1 / all) * Math.pow(1 - CUT, n), keep = dec ? 1 - all * dec : null, perLeg = dec ? 1 - Math.pow(Math.max(all * dec, 1e-9), 1 / n) : null;
    const word = keep == null ? null : keep < -.005 ? ["Pays more than fair", "good", "This pays more than the market's fair price. That is rare, and most often means one of these prices has gone stale. Check each leg at the book."] : perLeg <= .025 ? ["Low cut", "good", "The book keeps little here. That is as good as a slip usually gets."] : perLeg <= .055 ? ["Usual cut", "", "About what books usually keep."] : perLeg <= .09 ? ["Pricey", "warnt", "The book keeps more than usual on this slip."] : ["Very pricey", "warnt", "The book keeps far more than usual. Parlays of one game are where books keep the most."];
    return { key, all, rows, worst, swaps, typical, keep, perLeg, word, dropP: worst ? worst.restP : null };
  }
  function checkHtml(f, dec, sameGame) {
    const c = check(f, dec, sameGame); if (!c) return `<div class="card verdict"><header><h2>Slip check</h2></header><p class="note">A leg here has no two-sided book price and no model number, so there is nothing to check it against.</p></div>`;
    const n = f.legs.length, by = c.key === "market" ? "the market" : "the model", fairA = BD.fairPrice(c.all), a = dec ? BD.toAmerican(dec) : null, other = c.key === "market" ? f.model?.p : null;
    const head = dec ? `<p class="say">Your slip pays <b class="num">${BD.show(a)}</b>. By ${by} it should pay <b class="num">${BD.show(fairA)}</b>. The book keeps <b class="num">${BD.pct(Math.max(c.keep, 0))}</b> of every dollar${c.keep < 0 ? ", which is to say nothing" : ""}. <span class="tag ${c.word[1]}">${c.word[0]}</span></p><p class="note">${c.word[2]}${n > 1 ? ` That is about ${BD.pct(Math.max(c.perLeg, 0))} a leg; single bets usually cost 4 to 5%.` : ""}</p>`
      : `<p class="say">By ${by} this slip should pay <b class="num">${BD.show(fairA)}</b>. A book taking its usual cut would pay about <b class="num">${BD.show(BD.toAmerican(c.typical))}</b>.</p><p class="note">Type the parlay price your book shows, below or in the pasted slip, to see how much it keeps. Below about ${BD.show(BD.toAmerican((1 / c.all) * Math.pow(.91, n)))} it is very pricey.</p>`;
    const legRow = r => { const { x } = r, hurt = c.worst === r; return `<tr class="${hurt ? "mainline" : ""}"><td>${legName(x.m, x.l)}${hurt ? ` <span class="tag warnt">hurts most</span>` : ""}</td><td>${BD.show(x.price)}</td><td class="${r.best ? "best" : ""}">${r.best ? `${BD.show(r.best.price)} <small>${BD.esc(BD.bookName(r.best.book))}</small>` : x.price == null ? "–" : `<small>${x.book ? "already the best" : "none better"}</small>`}</td><td>${BD.show(BD.fairPrice(r.cond))}</td><td class="${r.val > 0 ? "up" : ""}">${r.val == null ? "–" : BD.money(r.val * 100)}</td></tr>`; };
    const w = c.worst, swapHtml = !w ? "" : `<div class="together"><h3>The leg that hurts most: ${legName(w.x.m, w.x.l)}</h3>
      <p class="note">When your other legs win, this one still has to come in at ${BD.show(BD.fairPrice(w.cond))} by ${by}, and it is priced ${BD.show(w.x.price)}. That costs ${BD.money(-w.val * 100)} per $100, the most of any leg.${w.cond < w.x.q[c.key] - .02 ? " It works against your other legs: when they win, it wins less often." : ""}</p>
      <ul class="swaps">${c.swaps.map(s => `<li><div class="grow"><b>${legName(s.c.m, s.c.l)}</b> <span class="num">${BD.show(s.c.price)}</span> <small class="muted">${BD.esc(BD.bookName(s.c.book))}</small><br><small class="muted">${s.val > 0 ? "Ahead by" : "Costs"} ${BD.money(Math.abs(s.val) * 100)} per $100 with your other legs, against ${BD.money(-w.val * 100)} now.</small></div><button type="button" class="btn ghost sm" data-swap="${w.i}" data-mid="${BD.esc(s.c.m.id)}" data-sside="${s.c.l.side}" data-sline="${s.c.l.line ?? ""}" data-sbook="${s.c.book || ""}">Swap</button></li>`).join("")}
        <li><div class="grow"><b>Drop it</b><br><small class="muted">The other ${n - 1 === 1 ? "leg" : n - 1 + " legs"} alone should pay ${BD.show(BD.fairPrice(c.dropP))}.</small></div><button type="button" class="btn ghost sm" data-drop="${w.i}">Drop</button></li></ul>
      <p class="note">${c.swaps.length ? "A swap is a cheaper way to back the same player or game. It is a different bet, not a better pick: it only costs less against " + by + "'s numbers." : "No other line for this player or game on the board is clearly cheaper."}${sameGame ? " After a swap, check the new parlay price at your book." : ""}</p></div>`;
    return `<div class="card verdict"><header><h2>Slip check</h2>${other != null ? `<span class="note">The model's own fair price: <b class="num">${BD.show(BD.fairPrice(other))}</b></span>` : ""}</header>${head}
      <div class="scroll"><table class="t"><thead><tr><th>Leg</th><th>Your price</th><th>Better price</th><th>Fair with your other legs</th><th>Per $100</th></tr></thead><tbody>${c.rows.map(legRow).join("")}</tbody></table></div>
      <p class="note">"Fair with your other legs" is what the leg is worth in the games where the rest of your slip wins, by ${by}. Legs that lean on each other get shorter there, legs that fight each other get longer.</p>${swapHtml}</div>`;
  }
  const half = (a, b) => a == null || b == null ? null : (a + b) / 2;
  function drawBody() {
    const body = $("#slipBody", root); if (!body) return;
    if (!S().length) { parlayTyped = null; body.innerHTML = `<div class="card"><p class="empty">Nothing to check yet. Paste a slip above, tap <b>Try an example</b>, add legs one at a time, or tap <b>Add</b> on any row in Alt lines or the Scanner.</p></div>`; return; }
    if (fromBook && fromBook !== BDSgp.key(S())) { parlayTyped = null; fromBook = null; }   // another slip: its price no longer applies
    const f = figures(), n = f.legs.length, multi = n > 1;
    const say = r => r == null ? ["counted as unrelated", ""] : Math.abs(r) < .08 ? ["barely linked", ""] : r > 0 ? [r > .45 ? "win together often" : r > .2 ? "tend to win together" : "lean the same way", "good"] : [r < -.45 ? "rarely both win" : r < -.2 ? "tend to work against each other" : "lean against each other", "warnt"];
    const legHtml = (x, i) => { const { l, m, q } = x, g = BD.game(m.gid), of = offers(m, l), val = x.price != null && q.market != null ? BD.ev(q.market, x.price) : null, valM = x.price != null && q.model != null ? BD.ev(q.model, x.price) : null;
      const links = ["fanduel", "draftkings"].map(b => [b, slipLink(m, l, b)]).filter(x => x[1]);
      const up = i > 0 && f.legs[i - 1].m.gid === m.gid && m.key && f.legs[i - 1].m.key ? BD.link(f.legs[i - 1].m, m) * (f.legs[i - 1].l.side === l.side ? 1 : -1) : 0, tie = Math.abs(up) > .2 ? say(up) : null;
      return `<li class="leg ${tie ? "tied" : ""}">${tie ? `<span class="tag ${tie[1]} tieTag">${tie[0]} with the leg above</span>` : ""}
        <div class="legTop"><div class="grow"><h3>${legName(m, l)}</h3><p class="note">${BD.esc(BD.title(g))}, ${BD.when(g.kick)}${m.kind === "player" && m.pp < .9 ? ` · ${BD.pct(m.pp, 0)} to play` : ""}</p></div><button type="button" class="x" data-drop="${i}" aria-label="Remove ${legName(m, l)}">×</button></div>
        <div class="legNums">
          <label class="field"><span>Price</span>${of.length ? `<select id="legBook${i}" data-book="${i}">${of.map(o => `<option value="${o.book}" ${!x.typed && o.book === x.book ? "selected" : ""}>${BD.show(o.price)} ${BD.esc(BD.bookName(o.book))}</option>`).join("")}<option value="~" ${x.typed ? "selected" : ""}>${x.typed ? BD.show(x.price) + " typed" : "Type a price…"}</option></select>` : `<input id="legTyped${i}" data-typed="${i}" inputmode="text" placeholder="-110" value="${x.typed ? BD.show(x.price) : ""}" aria-label="Book's price for this leg">`}</label>
          <div class="kv"><span>Market fair</span><b class="num">${BD.show(BD.fairPrice(q.market))}</b><small>${q.market == null ? "no two-sided price" : q.how === "shape" ? "from the main line" : q.books + (q.books > 1 ? " books" : " book")}</small></div>
          <div class="kv"><span>Model fair</span><b class="num">${BD.show(BD.fairPrice(q.model))}</b><small>${q.push > .001 ? BD.pct(q.push, 0) + " push" : "simulator"}</small></div>
          <div class="kv"><span>Per $100</span><b class="num ${val > 0 ? "up" : ""}">${val == null ? "–" : BD.money(val * 100, 2)}</b><small>if the market is right</small></div>
          <div class="kv"><span>Per $100</span><b class="num ${valM > 0 ? "up" : ""}">${valM == null ? "–" : BD.money(valM * 100, 2)}</b><small>if the model is right</small></div>
        </div>
        ${x.typed && of.length ? `<div class="row"><label class="field" style="max-width:180px"><span>Book's price for this leg</span><input id="legTyped${i}" data-typed="${i}" inputmode="text" value="${BD.show(x.price)}"></label></div>` : ""}
        ${!of.length && x.price == null ? `<p class="note">No book on the board hangs ${m.noLine ? "this" : BD.fmtLine(l.line)}. Type the price your book shows to include this leg.</p>` : ""}
        ${links.length ? `<div class="row">${links.map(([b, u]) => `<a class="btn ghost sm" href="${BD.esc(u)}" target="_blank" rel="noopener">Open on ${BD.esc(BD.bookName(b))}</a>`).join("")}</div>` : ""}
      </li>`; };

    // How same-game legs lean on each other.
    const pairs = []; for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) { const a = f.legs[i], b = f.legs[j]; if (a.m.gid !== b.m.gid) continue; const known = a.m.key && b.m.key, r = known ? BD.link(a.m, b.m) * (a.l.side === b.l.side ? 1 : -1) : null; pairs.push({ a, b, r }); }
    const sameGame = pairs.length > 0, dec = sameGame && parlayTyped == null ? null : f.slipDec, chanceM = f.market?.p, chanceS = f.model?.p, use = basis === "market" ? chanceM : basis === "model" ? chanceS : half(chanceM, chanceS);
    const a = dec ? BD.toAmerican(dec) : null, evOf = p => p == null || !dec ? null : p * (dec - 1) - (1 - p);
    const k = use != null && dec ? Math.max(0, (use * (dec - 1) - (1 - use)) / (dec - 1)) : null, stake = k == null ? null : Math.min(k * state.frac, state.cap) * state.bank;
    const need = use != null ? BD.fairPrice(use) : null;
    const books = BDApp.bookKeys().map(b => { const ps = f.legs.map(x => BD.priceAt(x.m.rows, b, x.m.noLine ? null : x.l.line, x.l.side)); const miss = ps.filter(p => p == null).length; return { b, miss, dec: miss ? null : ps.reduce((t, p) => t * BD.dec(p), 1) }; }).sort((x, y) => x.miss - y.miss || y.dec - x.dec);

    const gids = [...new Set(f.legs.map(x => x.m.gid))], fd = BDSgp.answer(S()), bet = state.tool.slipStake > 0 ? state.tool.slipStake : 25;
    const keeps = dec && chanceM != null ? 1 - chanceM * dec : null;
    // What the stub's big price is, and where it came from.
    const ticket = fd && fromBook === BDSgp.key(S()) && parlayTyped === fd.price ? ["FanDuel's own price", "Asked" + (fd.at ? " at " + new Date(fd.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : " just now")]
      : multi && parlayTyped != null ? ["Your book's price", "The parlay price you typed"]
      : sameGame ? ["Parlay price", "No price yet for these legs together"]
      : multi ? ["Legs multiplied", "The best price on each leg"] : ["Price", f.legs[0].price == null ? "This leg needs a price" : f.legs[0].book ? BD.esc(BD.bookName(f.legs[0].book)) : "The price you typed"];
    body.innerHTML = `${checkHtml(f, dec, sameGame)}
      <article class="stub" aria-label="Your slip">
        <div class="stubMain">
          <div class="stubHead"><b>${sameGame && gids.length === 1 ? "Same game parlay" : multi ? "Parlay" : "Single bet"}${multi ? ` · ${n} legs` : ""}</b><span>${gids.length === 1 ? `${BD.esc(BD.title(BD.game(gids[0])))} · ${BD.when(BD.game(gids[0]).kick)}` : `${gids.length} games`}</span><button type="button" class="btn ghost sm" data-clear>Clear slip</button></div>
          <ul class="legs">${f.legs.map(legHtml).join("")}</ul>
          ${BDPast.html(f.legs, BDSgp.answer(S()), drawBody)}
          ${sameGame && f.market ? `<div class="together"><h3>Same-game legs, counted together</h3><p class="note">Multiplying the legs gives ${BD.show(BD.fairPrice(f.market.alone))} as the market's fair price. Counting how they move together gives <b>${BD.show(BD.fairPrice(f.market.p))}</b>${f.market.p > f.market.alone * 1.02 ? ", shorter, because these legs help each other" : f.market.p < f.market.alone * .98 ? ", longer, because these legs work against each other" : ", about the same"}.</p><ul class="links">${pairs.map(p => { const [t, c] = say(p.r); return `<li><span class="tag ${c}">${t}</span> ${legName(p.a.m, p.a.l)} and ${legName(p.b.m, p.b.l)}</li>`; }).join("")}</ul></div>` : ""}
        </div>
        <div class="stubTear">
          <span class="stubLab">${ticket[0]}</span>
          <span class="stubBig num">${a == null ? "–" : BD.show(a)}</span>
          <span class="note">${ticket[1]}</span>
          ${multi ? `<label class="field"><span>Parlay price your book shows</span><input id="parlayTyped" inputmode="text" placeholder="${f.mult ? BD.show(BD.toAmerican(f.mult)) : "+600"}" value="${parlayTyped != null ? BD.show(parlayTyped) : ""}"><span class="hint">${sameGame ? "Books price same-game parlays themselves, usually below the legs multiplied." : "Leave empty to use the legs multiplied."}</span></label>` : ""}
          ${BDSgp.html(f.legs, S(), fromBook)}
          <dl class="stubNums">
            ${multi ? `<dt>Legs multiplied</dt><dd class="num">${f.mult ? BD.show(BD.toAmerican(f.mult)) : "–"}</dd>` : ""}
            <dt>Should pay, by the market</dt><dd class="num">${BD.show(BD.fairPrice(chanceM))}</dd>
            <dt>Should pay, by the model</dt><dd class="num">${BD.show(BD.fairPrice(chanceS))}</dd>
            ${keeps == null ? "" : `<dt>The book keeps</dt><dd class="num">${keeps <= 0 ? "nothing" : Math.round(keeps * 100) + "¢ of each $1"}</dd>`}
            <dt>Per $100, if the market is right</dt><dd class="num ${evOf(chanceM) > 0 ? "up" : ""}">${evOf(chanceM) == null ? "–" : BD.money(evOf(chanceM) * 100)}</dd>
            <dt>Per $100, if the model is right</dt><dd class="num ${evOf(chanceS) > 0 ? "up" : ""}">${evOf(chanceS) == null ? "–" : BD.money(evOf(chanceS) * 100)}</dd>
            <dt>Needs to win</dt><dd class="num">${dec ? BD.pct(1 / dec) : "–"}</dd>
          </dl>
          <div class="row"><label class="field stubStake"><span>Stake</span><input id="slipStake" type="number" inputmode="decimal" min="1" step="1" value="${bet}"></label>
            <div class="chips" role="group" aria-label="Quick stakes">${[10, 25, 50, 100].map(v => `<button type="button" class="chip" data-stake="${v}" aria-pressed="${v === bet}">$${v}</button>`).join("")}</div></div>
          <div class="stubPays"><span class="stubLab">Pays</span><b class="num">${dec ? BD.money(bet * dec) : "–"}</b></div>
          ${dec ? "" : `<p class="note">${sameGame ? "Ask FanDuel or type the parlay price your book shows to see what this pays." : "A leg needs a price first."}</p>`}
        </div>
      </article>
      <div class="cols">
        <div class="card"><header><h2>Stake size by bankroll</h2></header>
          <div class="fields">
            <label class="field"><span>Bankroll</span><input id="bank" type="number" inputmode="decimal" min="1" step="any" value="${state.bank}"></label>
            <label class="field"><span>Most on one bet</span><select id="cap">${[.01, .02, .03, .05, .1].map(v => `<option value="${v}" ${state.cap === v ? "selected" : ""}>${v * 100}% of bankroll</option>`).join("")}</select></label>
          </div>
          <div class="row"><span class="small muted">Trust</span><div class="seg" role="group" aria-label="Which chance sizes the bet">${[["market", "Market"], ["half", "Halfway"], ["model", "Model"]].map(([k2, t]) => `<button type="button" data-basis="${k2}" aria-pressed="${basis === k2}">${t}</button>`).join("")}</div>
            <span class="small muted">Kelly</span><div class="seg" role="group" aria-label="Share of the Kelly stake">${[[.25, "Quarter"], [.5, "Half"], [1, "Full"]].map(([v, t]) => `<button type="button" data-frac="${v}" aria-pressed="${state.frac === v}">${t}</button>`).join("")}</div></div>
          <div class="tiles">
            <div class="tile ${stake > 0 ? "good" : ""}"><span>Kelly stake</span><b>${stake == null ? "–" : stake > 0 ? BD.money(stake, 0) : "$0"}</b><small>${stake == null ? sameGame && parlayTyped == null ? "type the book's parlay price first" : "needs a price and a chance" : stake > 0 ? `${BD.pct(stake / state.bank)} of bankroll${k * state.frac > state.cap ? ", held at your limit" : ""}` : `No bet. Needs ${BD.show(need)} or better.`}</small></div>
            <div class="tile"><span>To win</span><b>${stake > 0 ? BD.money(stake * (dec - 1), 0) : "–"}</b><small>${stake > 0 ? "at " + BD.show(a) : ""}</small></div>
            <div class="tile"><span>Average result</span><b>${stake > 0 ? BD.money(stake * evOf(use)) : "–"}</b><small>${stake > 0 ? "if that chance is right" : ""}</small></div>
          </div>
          <p class="note">Kelly sizing assumes the chance is exactly right, which nobody's is. ${basis === "market" ? "Sizing by the market only finds a bet when one book's price beats the middle of the others." : "The model has not been shown to beat the books, so treat a model-sized stake as an upper limit, not advice."}</p>
        </div>
        ${multi ? `<div class="card"><header><h2>One book for every leg</h2></header><div class="scroll"><table class="t"><thead><tr><th>Book</th><th>Legs multiplied</th><th>Has</th></tr></thead><tbody>${books.map((b, i) => `<tr><td>${BD.esc(BD.bookName(b.b))}</td><td class="${!b.miss && i === 0 ? "best" : ""}">${b.dec ? BD.show(BD.toAmerican(b.dec)) : "–"}</td><td>${n - b.miss} of ${n}</td></tr>`).join("")}</tbody></table></div><p class="note">A parlay has to sit at one book. ${sameGame ? "For legs of one game the book sets its own price, so use this to choose where to look, then type the price it shows." : "These are the legs at each book's own prices, multiplied."}</p></div>` : `<div class="card"><header><h2>Every book at this line</h2></header><div class="scroll"><table class="t"><thead><tr><th>Book</th><th>Price</th><th>Per $100, market</th></tr></thead><tbody>${offers(f.legs[0].m, f.legs[0].l).map((o, i) => `<tr><td>${BD.esc(BD.bookName(o.book))}</td><td class="${i === 0 ? "best" : ""}">${BD.show(o.price)}</td><td class="${f.legs[0].q.market != null && BD.ev(f.legs[0].q.market, o.price) > 0 ? "up" : ""}">${f.legs[0].q.market == null ? "–" : BD.money(BD.ev(f.legs[0].q.market, o.price) * 100)}</td></tr>`).join("") || `<tr><td colspan="3">No book on the board hangs this line.</td></tr>`}</tbody></table></div></div>`}
      </div>`;
  }

  // ---- events ---------------------------------------------------------------------------------------------------------------
  function click(e) {
    const t = e.target.closest("button"); if (!t) return; const d = t.dataset, m = pick.get();
    if (d.side != null) { draft.side = +d.side; drawDraft(); }
    else if (d.step) { draft.line = +(draft.line + d.step * stepOf(m)).toFixed(1); drawDraft(); }
    else if (d.line != null) { draft.line = +d.line; drawDraft(); }
    else if ("add" in d && m) BDApp.addLeg(m.id, draft.side, draft.line);
    else if (d.swap != null) { state.slip[+d.swap] = { mid: d.mid, side: +d.sside, line: d.sline === "" ? null : +d.sline, book: d.sbook || null, typed: null }; parlayTyped = null; BDApp.emit("slip"); BDApp.toast("Swapped. Check the new parlay price at your book."); }
    else if ("fanduel" in d) BDSgp.press(figures().legs, S, root, drawBody, (p, k) => { parlayTyped = p; fromBook = k; drawBody(); });
    else if ("fanduelChange" in d) BDSgp.change(drawBody);
    else if ("example" in d) { $("#slipPaste", root).value = example(); paste(); }
    else if ("paste" in d) paste();
    else if (d.drop != null) { parlayTyped = null; BDApp.dropLeg(+d.drop); }
    else if ("clear" in d) { state.slip.length = 0; parlayTyped = null; BDApp.emit("slip"); }
    else if (d.stake) { state.tool.slipStake = +d.stake; BDApp.save(); drawBody(); }
    else if (d.basis) { basis = d.basis; drawBody(); }
    else if (d.frac) { state.frac = +d.frac; BDApp.save(); drawBody(); }
  }
  function paste() {
    const r = BDParse.read($("#slipPaste", root).value, BD), box = $("#slipMiss", root), seen = new Map();
    for (const l of r.legs) seen.set(l.mid, { ...l, book: null });
    if (seen.size) { state.slip.length = 0; state.slip.push(...seen.values()); parlayTyped = r.parlay; BDApp.emit("slip"); }
    box.innerHTML = (r.misses.length ? `<p class="warn" role="alert">Could not read ${r.misses.length === 1 ? "one line" : r.misses.length + " lines"}:${r.misses.map(m => `<br><b>${BD.esc(m.text)}</b> ${BD.esc(m.why)}`).join("")}</p>` : "") + (!seen.size && !r.misses.length ? `<p class="warn" role="alert">Paste or type at least one leg first.</p>` : "");
    if (seen.size) $("#slipBody", root).scrollIntoView({ behavior: "smooth", block: "start" });
  }
  // A real same-game slip from the first game on the board with enough prices: a passer or scorer over, a teammate over, and the favourite.
  function example() {
    const g = BD.data().games.find(g => g.lg === "nfl" && g.players.some(p => p.px.PASSY)) || BD.data().games.find(g => g.players.some(p => p.px.PTS)), ms = BD.markets(g), nfl = g.lg === "nfl";
    const a = ms.find(m => m.code === (nfl ? "PASSY" : "PTS") && m.rows.length), b = ms.find(m => m.code === (nfl ? "RECY" : "AST") && m.rows.length && m.team === a.team && m.pid !== a.pid), c = ms.find(m => m.code === (nfl ? "RUSHY" : "REB") && m.rows.length && m.team !== a.team && (!nfl || m.pos === "RB")), sp = ms.find(m => m.code === "SPREAD"), L = BD.mainLine(sp.rows), fav = L < 0 ? 0 : 1;
    const legs = [[a, 0], [b, 0], [c, 0]].filter(x => x[0]).map(([m, side]) => ({ m, side, line: BD.mainLine(m.rows) })); let d = 1;
    const out = legs.map(({ m, side, line }) => { d *= BD.dec(BD.best(m.rows, line, side).price); return `${m.who} ${m.sides[side]} ${BD.fmtLine(line)} ${m.name}`; });
    d *= BD.dec(BD.best(sp.rows, L, fav).price); out.push(`${g[fav ? "away" : "home"].name} ${BD.fmtLine(fav ? -L : L, true)}`);
    out.push(`Parlay ${BD.show(BD.toAmerican(d * .7))}`); return out.join("\n");
  }
  function change(e) {
    const t = e.target, d = t.dataset;
    if (t.id === "draftLine") { const v = parseFloat(t.value); if (Number.isFinite(v)) { draft.line = v; drawDraft(); } }
    else if (d.book != null) { const l = S()[+d.book]; if (t.value === "~") { const m = BD.market(l.mid); l.typed = price(m, l).price; } else { l.book = t.value; l.typed = null; } BDApp.emit("slip"); }
    else if (d.typed != null) { const l = S()[+d.typed], a = BD.readPrice(t.value); if (t.value.trim() && a == null) { t.classList.add("bad"); BDApp.toast("Type a price like -110 or +250."); return; } l.typed = a; BDApp.emit("slip"); }
    else if (t.id === "parlayTyped") { const a = BD.readPrice(t.value); if (t.value.trim() && a == null) { t.classList.add("bad"); BDApp.toast("Type a price like +650."); return; } parlayTyped = a; fromBook = null; drawBody(); }
    else if (t.id === "slipStake") { const v = parseFloat(t.value); if (v > 0 && v <= 1e6) { state.tool.slipStake = Math.round(v * 100) / 100; BDApp.save(); drawBody(); } }
    else if (t.id === "bank") { const v = parseFloat(t.value); if (v > 0) { state.bank = v; BDApp.emit("bank"); drawBody(); } }
    else if (t.id === "cap") { state.cap = +t.value; BDApp.save(); drawBody(); }
  }
  BDApp.tab({ id: "slip", name: "Slip check", mount, show: () => root && drawBody() });
})();
