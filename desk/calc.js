// Calculators: five small sums a bettor does by hand. Each card is filled with an example, redraws on change (or Enter),
// and keeps its last good result when an entry can't be read.
(() => {
  const { $, state } = BDApp;
  let root, pick, st;
  const DEF = {
    fair: { a: "-110", b: "-110", c: "", mid: null, row: null, linked: null },
    worth: { price: "-110", mode: "pct", pct: "55", fair: "-122" },
    hedge: { stake: "100", price: "+300", other: "-200", custom: null },
    parlay: { legs: ["-110", "-110", "-110"], stake: "100", cut: "4.5" },
    conv: { v: "-110" }
  };
  const CAPS = [.01, .02, .03, .05, .1], FRACS = [[.25, "Quarter"], [.5, "Half"], [1, "Full"]];
  const twoSided = r => BD.isPrice(r[2]) && BD.isPrice(r[3]);
  const priced = m => m.rows.some(twoSided);
  const n2 = v => +(+v).toFixed(2);
  const field = (label, id, k, type, value, extra = "") => `<label class="field"><span id="${id}Lab">${label}</span><input id="${id}" data-k="${k}" data-t="${type}" inputmode="${type === "num" ? "decimal" : "text"}" autocomplete="off" value="${BD.esc(value ?? "")}" ${extra}><span class="hint calc-err" id="${id}Err" role="alert"></span></label>`;
  const kv = (label, value, cls = "") => `<tr><td>${label}</td><td class="num ${cls}">${value}</td></tr>`;

  function mount(el) {
    root = el;
    const saved = state.tool.calc || {}; st = state.tool.calc = {};
    for (const k of Object.keys(DEF)) st[k] = { ...DEF[k], ...(saved[k] && typeof saved[k] === "object" ? saved[k] : {}) };
    if (!Array.isArray(st.parlay.legs) || st.parlay.legs.length < 2) st.parlay.legs = [...DEF.parlay.legs]; else st.parlay.legs = st.parlay.legs.slice(0, 12).map(String);
    const anyPriced = BD.allMarkets().some(priced);
    el.innerHTML = `
      <p class="lede"><b>The sums behind a bet, done for you.</b> Type a price any way you like: -110, +150, 2.5 or 3/2. Each card starts with an example. Nothing here says a bet is good. It only shows what a price means.</p>
      <div class="cols calc-grid">
        <div class="card calc-wide" data-card="fair"><header><h2>Fair price</h2><span class="note">Remove the book's cut</span></header>
          <div class="calc-split">
            ${anyPriced ? `<div class="calc-fill"><h3>Fill from a market</h3><div id="calcPick"></div><label class="field"><span>Book and line</span><select id="calcBook"></select></label></div>` : ""}
            <div class="calc-stack">
              <div class="fields">
                ${field("Side one", "calcFA", "fair.a", "price", st.fair.a)}
                ${field("Side two", "calcFB", "fair.b", "price", st.fair.b)}
                ${field("Third outcome (optional)", "calcFC", "fair.c", "priceopt", st.fair.c, 'placeholder="such as a draw"')}
              </div>
              <div class="row"><button type="button" class="btn ghost sm" id="calcUnlink" data-unlink hidden>Clear the market and type your own</button></div>
            </div>
          </div>
          <div class="calc-stack" id="calcFairOut"></div>
        </div>
        <div class="card" data-card="worth"><header><h2>Is this price worth it</h2></header>
          <div class="row"><span class="small muted">Your chance as</span><div class="seg" role="group" aria-label="How you give your chance to win"><button type="button" id="calcModePct" data-mode="pct">A percentage</button><button type="button" id="calcModeFair" data-mode="fair">A fair price</button></div></div>
          <div class="fields">
            ${field("Price offered", "calcWPrice", "worth.price", "price", st.worth.price)}
            <div id="calcWPctBox">${field("Your chance to win (%)", "calcWPct", "worth.pct", "num", st.worth.pct, 'data-min="0.1" data-max="99.9"')}</div>
            <div id="calcWFairBox">${field("The price you think is fair", "calcWFair", "worth.fair", "price", st.worth.fair)}</div>
          </div>
          <div id="calcWorthTop" class="calc-stack"></div>
          <div class="fields">
            <label class="field"><span>Bankroll</span><input id="calcBank" type="number" inputmode="decimal" min="1" step="any"><span class="hint calc-err" id="calcBankErr" role="alert"></span></label>
            <label class="field"><span>Most on one bet</span><select id="calcCap">${CAPS.map(v => `<option value="${v}">${v * 100}% of bankroll</option>`).join("")}</select></label>
          </div>
          <div class="row"><span class="small muted">Kelly</span><div class="seg" role="group" aria-label="Share of the Kelly stake">${FRACS.map(([v, t]) => `<button type="button" id="calcFrac${v * 100}" data-frac="${v}">${t}</button>`).join("")}</div></div>
          <div id="calcWorthOut" class="calc-stack"></div>
        </div>
        <div class="card" data-card="hedge"><header><h2>Hedge or lock in</h2></header>
          <div class="fields">
            ${field("Original stake ($)", "calcHStake", "hedge.stake", "num", st.hedge.stake, 'data-min="0.01"')}
            ${field("Original price", "calcHPrice", "hedge.price", "price", st.hedge.price)}
            ${field("Other side's price now", "calcHOther", "hedge.other", "price", st.hedge.other)}
          </div>
          <div id="calcHedgeTop" class="calc-stack"></div>
          <div class="fields calc-custom">
            <label class="field"><span>Try your own hedge stake ($)</span><input id="calcHCustom" type="number" inputmode="decimal" min="0" step="any"><span class="hint calc-err" id="calcHCustomErr" role="alert"></span></label>
            <label class="field"><span>Slide it</span><input id="calcHSlide" type="range" min="0" step="1" aria-label="Hedge stake in dollars"></label>
          </div>
          <div id="calcHedgeOut" class="calc-stack"></div>
        </div>
        <div class="card" data-card="parlay"><header><h2>Parlay price</h2></header>
          <div id="calcLegs" class="calc-legs"></div>
          <div class="row"><button type="button" class="btn ghost sm" id="calcAddLeg" data-addleg>Add a leg</button><span class="note" id="calcLegCount"></span></div>
          <div class="fields">
            ${field("Stake ($)", "calcPStake", "parlay.stake", "num", st.parlay.stake, 'data-min="0.01"')}
            ${field("Book's cut per leg (%)", "calcPCut", "parlay.cut", "num", st.parlay.cut, 'data-min="0" data-max="30"')}
          </div>
          <div id="calcParlayOut" class="calc-stack"></div>
        </div>
        <div class="card" data-card="conv"><header><h2>Odds converter</h2></header>
          <div class="fields">${field("Any price", "calcConv", "conv.v", "price", st.conv.v)}</div>
          <div id="calcConvOut" class="calc-stack"></div>
        </div>
      </div>`;
    if (anyPriced) {
      pick = BDApp.picker($("#calcPick", el), { id: "calcPick", value: st.fair.mid, only: priced, onChange: m => { st.fair.row = null; fillBooks(); fillFromMarket(); } });
      fillBooks();
      if (st.fair.linked == null) fillFromMarket(); else if (st.fair.linked) labelSides();
    }
    el.addEventListener("change", e => handle(e.target));
    el.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches("input")) { e.preventDefault(); handle(e.target); } });
    el.addEventListener("input", e => { if (e.target.id === "calcHSlide") { st.hedge.custom = +e.target.value; $("#calcHCustom", root).value = e.target.value; BDApp.save(); drawHedge(true); } });
    el.addEventListener("click", click);
    BDApp.on("bank", () => { syncBank(); drawWorth(); });
    drawLegs(); syncBank(); drawAll();
  }
  const drawAll = () => { drawFair(); drawWorth(); drawHedge(); drawParlay(); drawConv(); };

  // ---- entries ---------------------------------------------------------------------------------------------------------------
  function setErr(t, msg) { t.classList.toggle("bad", !!msg); const e = $("#" + t.id + "Err", root); if (e) e.textContent = msg || ""; }
  function handle(t) {
    if (t.id === "calcBook") { st.fair.row = +t.value; fillFromMarket(); return; }
    if (t.id === "calcBank") { const v = parseFloat(t.value); if (!(v > 0)) return setErr(t, "Type a bankroll above zero."); setErr(t); if (v !== state.bank) { state.bank = v; BDApp.emit("bank"); } return; }
    if (t.id === "calcCap") { state.cap = +t.value; BDApp.emit("bank"); return; }
    if (t.id === "calcHCustom") { const v = parseFloat(t.value); if (!(v >= 0)) return setErr(t, "Type a stake of zero or more."); setErr(t); st.hedge.custom = v; BDApp.save(); drawHedge(); return; }
    const k = t.dataset?.k; if (!k) return;
    const [card, key] = k.split("."), raw = t.value.trim(), type = t.dataset.t;
    if (type === "price" || type === "priceopt") {
      if (!(type === "priceopt" && !raw) && BD.readPrice(raw) == null) return setErr(t, "Not a price. Try -110, +150, 2.5 or 3/2.");
    } else {
      const v = Number(raw), lo = t.dataset.min == null ? -Infinity : +t.dataset.min, hi = t.dataset.max == null ? Infinity : +t.dataset.max;
      if (!raw || !Number.isFinite(v) || v < lo || v > hi) return setErr(t, hi < Infinity ? `Type a number from ${lo} to ${hi}.` : lo > 0 ? "Type a number above zero." : "Type a number.");
    }
    setErr(t);
    if (card === "parlay" && key.startsWith("leg")) st.parlay.legs[+key.slice(3)] = raw; else st[card][key] = raw;
    if (card === "hedge") st.hedge.custom = null;
    BDApp.save();
    ({ fair: drawFair, worth: drawWorth, hedge: drawHedge, parlay: drawParlay, conv: drawConv })[card]();
  }
  function click(e) {
    const t = e.target.closest("button"); if (!t || !root.contains(t)) return; const d = t.dataset;
    if (d.mode) { st.worth.mode = d.mode; BDApp.save(); drawWorth(); }
    else if (d.frac) { state.frac = +d.frac; BDApp.emit("bank"); }
    else if ("unlink" in d) { st.fair.linked = false; BDApp.save(); labelSides(); drawFair(); }
    else if ("addleg" in d && st.parlay.legs.length < 12) { st.parlay.legs.push("-110"); BDApp.save(); drawLegs(); drawParlay(); $("#calcLeg" + (st.parlay.legs.length - 1), root)?.focus(); }
    else if (d.dropleg != null && st.parlay.legs.length > 2) { st.parlay.legs.splice(+d.dropleg, 1); BDApp.save(); drawLegs(); drawParlay(); }
    else if ("even" in d) { st.hedge.custom = null; BDApp.save(); drawHedge(); }
  }

  // ---- 1. fair price ---------------------------------------------------------------------------------------------------------
  const linkedMarket = () => st.fair.linked && pick ? pick.get() : null;
  const linkedRow = m => m && m.rows[st.fair.row] && twoSided(m.rows[st.fair.row]) ? m.rows[st.fair.row] : null;
  const sideName = (m, r, s) => (m.kind === "player" ? m.who + " " : "") + BD.lineText(m, r[1], s) + (m.kind === "player" && !m.noLine && m.code !== "TD" ? " " + m.short : m.code === "ML" ? " to win" : "");
  function fillBooks() {
    const m = pick.get(), sel = $("#calcBook", root); if (!m) { sel.innerHTML = ""; return; }
    const main = BD.mainLine(m.rows), idx = m.rows.map((r, i) => i).filter(i => twoSided(m.rows[i]));
    if (st.fair.mid !== m.id || !idx.includes(st.fair.row)) st.fair.row = idx.find(i => m.rows[i][1] === main) ?? idx[0];
    sel.innerHTML = idx.map(i => { const r = m.rows[i]; return `<option value="${i}" ${i === st.fair.row ? "selected" : ""}>${BD.esc(BD.bookName(r[0]))}${m.noLine ? "" : " · " + BD.esc(m.code === "SPREAD" ? BD.lineText(m, r[1], 0) : BD.fmtLine(r[1]))}</option>`; }).join("");
  }
  function fillFromMarket() {
    const m = pick.get(); if (!m) return; st.fair.mid = m.id; st.fair.linked = true;
    const r = linkedRow(m); if (!r) return;
    st.fair.a = BD.show(r[2]); st.fair.b = BD.show(r[3]); st.fair.c = "";
    for (const [id, v] of [["calcFA", st.fair.a], ["calcFB", st.fair.b], ["calcFC", ""]]) { const t = $("#" + id, root); t.value = v; setErr(t); }
    BDApp.save(); labelSides(); drawFair();
  }
  function labelSides() {
    const m = linkedMarket(), r = linkedRow(m);
    $("#calcFALab", root).textContent = r ? sideName(m, r, 0) : "Side one";
    $("#calcFBLab", root).textContent = r ? sideName(m, r, 1) : "Side two";
    const u = $("#calcUnlink", root); if (u) u.hidden = !r;
  }
  function drawFair() {
    const a = BD.readPrice(st.fair.a), b = BD.readPrice(st.fair.b), c = st.fair.c ? BD.readPrice(st.fair.c) : null, out = $("#calcFairOut", root);
    if (a == null || b == null) return;
    const ps = [a, b, c].filter(x => x != null), raw = ps.map(BD.implied), sum = raw.reduce((x, y) => x + y, 0), fair = raw.map(x => x / sum), hold = 1 - 1 / sum;
    const m = linkedMarket(), r = linkedRow(m), mid = r && c == null ? BD.fair(m.rows, r[1]) : null, g = m ? BD.game(m.gid) : null;
    const names = [r ? sideName(m, r, 0) : "Side one", r ? sideName(m, r, 1) : "Side two", "Third outcome"];
    const typedOver = r && (a !== r[2] || b !== r[3]);
    const gap = mid ? fair[0] - mid.p : null;
    out.innerHTML = `
      <div class="tiles">
        <div class="tile key"><span>The book's cut</span><b>${BD.pct(hold, 2)}</b><small>The chances it charges for add up to ${BD.pct(sum, 2)}</small></div>
        ${mid ? `<div class="tile"><span>Against the middle</span><b>${Math.abs(gap) < .0005 ? "Level" : (Math.abs(gap) * 100).toFixed(1) + " pts"}</b><small>${Math.abs(gap) < .0005 ? "Same fair chance as the middle of the books" : `This price has ${BD.esc(names[0])} ${gap > 0 ? "more" : "less"} likely than the middle of ${mid.n} book${mid.n > 1 ? "s" : ""} does`}</small></div>` : ""}
      </div>
      <div class="scroll"><table class="t"><thead><tr><th>Side</th><th>Price</th><th>Fair chance</th><th>Fair price</th>${mid ? `<th>Middle of ${mid.n} book${mid.n > 1 ? "s" : ""}<small>fair chance</small></th><th>Middle<small>fair price</small></th>` : ""}</tr></thead><tbody>
        ${ps.map((x, i) => `<tr><td>${BD.esc(names[i])}</td><td>${BD.show(x)}</td><td>${BD.pct(fair[i], 2)}</td><td>${BD.show(BD.fairPrice(fair[i]))}</td>${mid ? `<td>${BD.pct(i ? 1 - mid.p : mid.p, 2)}</td><td>${BD.show(BD.fairPrice(i ? 1 - mid.p : mid.p))}</td>` : ""}</tr>`).join("")}
      </tbody></table></div>
      <p class="note">The fair chance shares the cut across the sides in proportion to their prices. A price better than the fair price pays more than this book thinks the bet is worth.${r ? ` ${typedOver ? "The prices were changed by hand; the middle is still from" : "Filled from"} ${BD.esc(BD.title(g))}, ${BD.esc(m.kind === "player" ? m.who + " " + m.name : m.name)}${typedOver ? "" : " at " + BD.esc(BD.bookName(r[0]))}.` : ""}</p>
      ${mid ? `<p class="note">Prices are a saved copy read ${BD.ago(g.pxAt)}. A book far from the middle may simply be out of date, so check it before reading anything into the gap.</p>` : r && c == null ? `<p class="note">No other book prices both sides at this line, so there is no middle to compare with.</p>` : ""}`;
  }

  // ---- 2. is this price worth it ------------------------------------------------------------------------------------------------
  function syncBank() {
    const b = $("#calcBank", root); if (document.activeElement !== b || +b.value !== state.bank) b.value = state.bank; setErr(b);
    $("#calcCap", root).innerHTML = [...new Set([...CAPS, state.cap])].sort((x, y) => x - y).map(v => `<option value="${v}" ${v === state.cap ? "selected" : ""}>${n2(v * 100)}% of bankroll</option>`).join("");
    for (const [v] of FRACS) $("#calcFrac" + v * 100, root).setAttribute("aria-pressed", state.frac === v);
  }
  function drawWorth() {
    const pctMode = st.worth.mode !== "fair";
    $("#calcModePct", root).setAttribute("aria-pressed", pctMode); $("#calcModeFair", root).setAttribute("aria-pressed", !pctMode);
    $("#calcWPctBox", root).hidden = !pctMode; $("#calcWFairBox", root).hidden = pctMode;
    const a = BD.readPrice(st.worth.price), p = pctMode ? +st.worth.pct / 100 : BD.implied(BD.readPrice(st.worth.fair));
    if (a == null || !(p > 0 && p < 1)) return;
    const ev = BD.ev(p, a), k = BD.kelly(p, a), share = Math.min(k * state.frac, state.cap), stake = share * state.bank, capped = k * state.frac > state.cap, need = BD.fairPrice(p);
    const fracName = FRACS.find(f => f[0] === state.frac)?.[1] || n2(state.frac * 100) + "%", good = ev > 1e-9;
    $("#calcWorthTop", root).innerHTML = `<div class="tiles">
      <div class="tile"><span>Break-even chance</span><b>${BD.pct(BD.implied(a))}</b><small>${BD.show(a)} must win this often</small></div>
      <div class="tile ${good ? "good" : ""}"><span>Average per $100</span><b>${BD.money(ev * 100)}</b><small>${pctMode ? "if your " + BD.pct(p) + " is right" : "if " + BD.show(BD.readPrice(st.worth.fair)) + " is fair (" + BD.pct(p) + ")"}</small></div>
    </div>`;
    $("#calcWorthOut", root).innerHTML = `
      <div class="tiles"><div class="tile ${good ? "good" : "key"}"><span>Stake</span><b>${good ? BD.money(stake) : "No bet"}</b><small>${good ? `${BD.pct(share, 2)} of ${BD.money(state.bank, 0)}${capped ? ", held at your limit" : ""}` : `The average is ${ev < -1e-9 ? "negative" : "zero"}. It needs a price better than ${BD.show(need)}.`}</small></div></div>
      ${good ? `<table class="t plain"><tbody>
        ${kv("Full Kelly share of bankroll", BD.pct(k, 2))}
        ${kv(`${fracName} Kelly, the share you chose`, BD.pct(k * state.frac, 2))}
        ${kv(`After your limit of ${n2(state.cap * 100)}%`, BD.pct(share, 2))}
        ${kv("Stake", BD.money(stake))}
      </tbody></table>` : ""}
      <p class="note">Kelly sizing is only right if your chance is exactly right, which nobody's is. If the chance came from the model, remember the model has not been shown to beat the books. The Bankroll tab shows what happens when the edge is smaller than you think.</p>`;
  }

  // ---- 3. hedge -------------------------------------------------------------------------------------------------------------------
  function drawHedge(sliding) {
    const S = +st.hedge.stake, a = BD.readPrice(st.hedge.price), o = BD.readPrice(st.hedge.other); if (!(S > 0) || a == null || o == null) return;
    const d1 = BD.dec(a), d2 = BD.dec(o), h = S * d1 / d2, lock = S * (d1 - 1) - h;
    const lo = S / (d2 - 1), hi = S * (d1 - 1);
    const c = st.hedge.custom == null ? h : st.hedge.custom, own = st.hedge.custom != null && Math.abs(c - h) > .005;
    const num = $("#calcHCustom", root), sl = $("#calcHSlide", root);
    sl.max = Math.max(10, Math.ceil(Math.max(2 * h, c) / 10) * 10);
    if (!sliding) { num.value = n2(c); sl.value = c; setErr(num); }
    const ifOrig = S * (d1 - 1) - c, ifHedge = c * (d2 - 1) - S;
    $("#calcHedgeTop", root).innerHTML = `<div class="tiles">
      <div class="tile key"><span>Even hedge</span><b>${BD.money(h)}</b><small>on the other side at ${BD.show(o)}</small></div>
      <div class="tile ${lock > .005 ? "good" : ""}"><span>${lock > .005 ? "Profit locked" : lock < -.005 ? "Loss locked" : "Locked"}</span><b>${BD.money(Math.abs(lock) < .005 ? 0 : Math.abs(lock))}</b><small>${lock > .005 ? "whichever side wins" : lock < -.005 ? "You lose this whichever side wins" : "You break even either way"}</small></div>
    </div>
    <p class="note">${lock > .005 ? `Any hedge from ${BD.money(lo)} to ${BD.money(hi)} cannot lose.` : `No hedge at ${BD.show(o)} locks a profit. The even hedge only makes the loss the same on both sides.`} Without a hedge you win ${BD.money(S * (d1 - 1))} or lose ${BD.money(S)}.</p>`;
    $("#calcHedgeOut", root).innerHTML = `
      <table class="t plain"><tbody>
        ${kv(`Hedging ${BD.money(c)}: if the original bet wins`, BD.money(ifOrig), ifOrig > .005 ? "up" : "")}
        ${kv(`Hedging ${BD.money(c)}: if the hedge wins`, BD.money(ifHedge), ifHedge > .005 ? "up" : "")}
        ${kv("Total staked on both sides", BD.money(S + c))}
      </tbody></table>
      ${own ? `<div class="row"><button type="button" class="btn ghost sm" data-even>Back to the even hedge</button></div>` : ""}
      <p class="note">A hedge pays the book's cut a second time. It makes the result steadier, not better on average.</p>`;
  }

  // ---- 4. parlay ------------------------------------------------------------------------------------------------------------------
  function drawLegs() {
    const n = st.parlay.legs.length;
    $("#calcLegs", root).innerHTML = st.parlay.legs.map((v, i) => `<div class="calc-leg"><label class="field"><span>Leg ${i + 1}</span><input id="calcLeg${i}" data-k="parlay.leg${i}" data-t="price" inputmode="text" autocomplete="off" value="${BD.esc(v)}"><span class="hint calc-err" id="calcLeg${i}Err" role="alert"></span></label>${n > 2 ? `<button type="button" class="x" data-dropleg="${i}" aria-label="Remove leg ${i + 1}">×</button>` : ""}</div>`).join("");
    $("#calcAddLeg", root).disabled = n >= 12; $("#calcLegCount", root).textContent = n >= 12 ? "12 legs is the most." : `${n} legs, up to 12.`;
  }
  function drawParlay() {
    const legs = st.parlay.legs.map(BD.readPrice), stake = +st.parlay.stake, cut = +st.parlay.cut / 100; if (legs.some(a => a == null) || !(stake > 0) || !(cut >= 0)) return;
    const n = legs.length, dec = legs.reduce((t, a) => t * BD.dec(a), 1), keep = Math.pow(1 - cut, n), total = 1 - keep, fairDec = dec / keep;
    $("#calcParlayOut", root).innerHTML = `
      <div class="tiles">
        <div class="tile key"><span>Combined price</span><b>${BD.show(BD.toAmerican(dec))}</b><small>${n} legs multiplied</small></div>
        <div class="tile"><span>Pays on ${BD.money(stake, stake % 1 ? 2 : 0)}</span><b>${BD.money(stake * dec)}</b><small>${BD.money(stake * (dec - 1))} profit plus your stake</small></div>
        <div class="tile"><span>Break-even chance</span><b>${BD.pct(1 / dec, 1 / dec < .01 ? 2 : 1)}</b><small>every leg has to win</small></div>
      </div>
      <table class="t plain"><tbody>
        ${kv(`Fair price, if each leg carries a ${n2(cut * 100)}% cut`, BD.show(BD.toAmerican(fairDec)))}
        ${kv("Cut on one leg", BD.pct(cut, 1))}
        ${kv(`Cut on all ${n} legs together`, BD.pct(total, 1))}
        ${kv(`Average result per ${BD.money(stake, stake % 1 ? 2 : 0)}, if the legs are fairly priced apart from the cut`, BD.money(-total * stake))}
      </tbody></table>
      <p class="note">The cut compounds. One leg gives up ${BD.pct(cut, 1)}; ${n} legs give up about ${BD.pct(total, 1)}, because you pay it again on every leg. This is an estimate from the cut you typed, not from the legs themselves.</p>
      <div class="row"><p class="note grow">Legs of the same game move together, so use the Slip tab for those.</p><button type="button" class="btn ghost sm" data-go="slip">Open Slip</button></div>`;
  }

  // ---- 5. converter ---------------------------------------------------------------------------------------------------------------
  const gcd = (a, b) => b ? gcd(b, a % b) : a;
  // Decimal odds exactly as typed, so 1.91 is not rounded to the nearest American price first.
  function readExact(text) {
    const t = String(text).trim().replace(/[−–]/g, "-").replace(/,/g, ""), a = BD.readPrice(t); if (a == null) return null;
    if (/^\d+\s*\/\s*\d+$/.test(t)) { const [n, d] = t.split("/").map(Number), g = gcd(n, d); return { dec: 1 + n / d, how: "fractional odds", frac: `${n / g}/${d / g}` }; }
    if (/^\d+\.\d+$/.test(t)) return { dec: +t, how: "decimal odds" };
    return { dec: BD.dec(a), how: "American odds", am: a };
  }
  // The simplest fraction within a quarter of a percent of the profit per $1; hundredths if none is close.
  function fraction(x) {
    for (let d = 1; d <= 40; d++) { const n = Math.round(x * d); if (n > 0 && Math.abs(n / d - x) / x < .0025) return `${n}/${d}`; }
    const n = Math.round(x * 100), g = gcd(n, 100); return n > 0 ? `${n / g}/${100 / g}` : "1/100";
  }
  function drawConv() {
    const r = readExact(st.conv.v); if (!r) return;
    const am = r.am ?? BD.toAmerican(r.dec);
    $("#calcConvOut", root).innerHTML = `
      <div class="tiles">
        <div class="tile ${r.am != null ? "key" : ""}"><span>American</span><b>${BD.show(am)}</b><small>${am > 0 ? `$100 wins $${am}` : `$${-am} wins $100`}</small></div>
        <div class="tile ${r.how === "decimal odds" ? "key" : ""}"><span>Decimal</span><b>${r.dec.toFixed(r.dec >= 10 ? 2 : 3).replace(/0$/, "")}</b><small>$1 returns this, stake included</small></div>
        <div class="tile ${r.frac ? "key" : ""}"><span>Fractional</span><b>${r.frac || fraction(r.dec - 1)}</b><small>profit to stake</small></div>
        <div class="tile"><span>Break-even chance</span><b>${BD.pct(1 / r.dec, 2)}</b><small>wins needed to come out level</small></div>
      </div>
      <p class="note">Read as ${r.how}. A whole number of 100 or more is American; a number with a decimal point is decimal odds.${r.am == null && Math.abs(BD.dec(am) - r.dec) > 1e-9 ? " The American price is rounded to the nearest whole number." : ""}</p>`;
  }

  BDApp.tab({ id: "calc", name: "Calculators", mount, show: () => { if (root) { syncBank(); drawWorth(); } } });
})();
