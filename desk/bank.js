// Bankroll: what a staking plan does to a bankroll over many bets, and how long it takes to tell an edge from luck.
// BankSim holds the sums and has no page code, so it also runs in node for checks.
var BankSim = (() => {
  const rng = seed => () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  // Every path's wins and losses, drawn once so every staking plan plays the same games. p is the real chance to win.
  function games(P, N, p, seed, make = rng) { const r = make(seed), w = new Uint8Array(P * N); for (let i = 0; i < w.length; i++) w[i] = r() < p ? 1 : 0; return w; }
  const at = (sorted, f) => { const x = f * (sorted.length - 1), i = Math.floor(x), j = Math.min(sorted.length - 1, i + 1); return sorted[i] + (sorted[j] - sorted[i]) * (x - i); };
  // Plays one plan over the games. rule = { flat: true|false, f }: the stake is f of the starting bankroll (flat) or of the current one.
  // b is what $1 wins. A bankroll can't go below zero; a path that can't cover its stake bets what it has.
  // track = { step } asks for every path's bankroll each `step` bets (for the fan) and the first four paths bet by bet.
  function play(wins, P, N, start, b, rule, track) {
    const finals = new Float64Array(P), dds = new Float64Array(P); let half = 0;
    const K = track ? Math.floor(N / track.step) : 0, cp = track ? new Float32Array((K + 1) * P) : null, S = track ? Math.min(4, P) : 0, samples = track ? new Float32Array(S * (N + 1)) : null;
    const flatStake = rule.f * start, f = rule.f, isFlat = !!rule.flat, step = track ? track.step : 0;
    for (let k = 0; k < P; k++) {
      let bank = start, peak = start, dd = 0, low = start; const o = k * N;
      if (track) { cp[k] = start; if (k < S) samples[k * (N + 1)] = start; }
      for (let i = 0; i < N; i++) {
        if (bank > 0) {
          let s = isFlat ? flatStake : f * bank; if (s > bank) s = bank;
          bank += wins[o + i] ? s * b : -s;
          if (bank < .005) bank = 0;
          if (bank > peak) peak = bank; else { const d = 1 - bank / peak; if (d > dd) dd = d; }
          if (bank < low) low = bank;
        }
        if (track) { if (k < S) samples[k * (N + 1) + i + 1] = bank; if ((i + 1) % step === 0) cp[((i + 1) / step) * P + k] = bank; }
      }
      finals[k] = bank; dds[k] = dd; if (low <= start / 2) half++;
    }
    let down = 0, ahead = 0; for (let k = 0; k < P; k++) { if (finals[k] < start - .005) down++; else if (finals[k] > start + .005) ahead++; }
    const sorted = Float64Array.from(finals).sort(); dds.sort();
    const out = { median: at(sorted, .5), p5: at(sorted, .05), p95: at(sorted, .95), down: down / P, ahead: ahead / P, half: half / P, drop: at(dds, .5) };
    if (track) {
      const q = [.05, .25, .5, .75, .95].map(() => new Float64Array(K + 1));
      for (let c = 0; c <= K; c++) { const col = cp.slice(c * P, (c + 1) * P).sort(); [.05, .25, .5, .75, .95].forEach((fq, j) => q[j][c] = at(col, fq)); }
      out.fan = { K, step, q, samples, S };
    }
    return out;
  }
  // The spread of one $1 bet's result at decimal odds d when it wins with chance p.
  const sd = (d, p) => d * Math.sqrt(p * (1 - p));
  // Bets before an average edge e (per $1) stands 2.5 standard errors clear of zero.
  const need = (d, e) => e > 0 ? Math.pow(2.5 * sd(d, Math.min(1, (1 + e) / d)) / e, 2) : Infinity;
  return { rng, games, play, sd, need, at };
})();
if (typeof module !== "undefined") module.exports = BankSim;

if (typeof BDApp !== "undefined") (() => {
  const { $, state } = BDApp, SEED = 20261231;
  const DEF = { n: 500, price: "-110", believe: "3", real: "0", rule: "flat", flat: "1", pct: "1" };
  const NS = [100, 250, 500, 1000, 2000], CAPS = [.01, .02, .03, .05, .1], FRACS = [[.25, "Quarter"], [.5, "Half"], [1, "Full"]];
  let root, st, res = null, dirty = true, lastW = 0, cache = { key: "", wins: null };
  const n2 = v => +(+v).toFixed(2), whole = v => Math.round(v).toLocaleString("en-US");
  const dollars = v => BD.money(v, v !== 0 && Math.abs(v) < 10 ? 2 : 0);
  const axis$ = v => v >= 1e6 ? "$" + n2(v / 1e6) + "M" : v >= 1e4 ? "$" + +(v / 1e3).toFixed(1) + "k" : dollars(v);
  const roundBets = n => n >= 1e4 ? Math.round(n / 100) * 100 : n >= 1000 ? Math.round(n / 10) * 10 : Math.round(n);
  const field = (label, id, k, value, hint = "", extra = "") => `<label class="field"><span>${label}</span><input id="${id}" data-k="${k}" inputmode="decimal" autocomplete="off" value="${BD.esc(value)}" ${extra}><span class="hint bank-err" id="${id}Err" role="alert"></span>${hint ? `<span class="hint">${hint}</span>` : ""}</label>`;

  function mount(el) {
    root = el;
    const saved = state.tool.bank && typeof state.tool.bank === "object" ? state.tool.bank : {};
    st = state.tool.bank = { ...DEF, ...saved }; if (!NS.includes(st.n)) st.n = 500; if (!["flat", "pct", "kelly"].includes(st.rule)) st.rule = "flat";
    el.innerHTML = `
      <p class="lede"><b>See what a staking plan does to a bankroll before you live it.</b> Thousands of imaginary bettors place the same number of bets at the same price. Each is staked by the edge you believe you have, and wins as often as the edge you really have. The gap between those two is where bankrolls go.</p>
      <div class="card"><header><h2>Your plan</h2></header>
        <div class="fields">
          <label class="field"><span>Starting bankroll</span><input id="bankStart" type="number" inputmode="decimal" min="1" step="any"><span class="hint bank-err" id="bankStartErr" role="alert"></span></label>
          <label class="field"><span>Number of bets</span><select id="bankN">${NS.map(v => `<option value="${v}" ${v === st.n ? "selected" : ""}>${v.toLocaleString("en-US")} bets</option>`).join("")}</select></label>
          ${field("Typical price", "bankPrice", "price", st.price)}
          ${field("Edge you believe you have (%)", "bankBelieve", "believe", st.believe, "Average result per $1 bet. Kelly sizes by this.")}
          ${field("Edge you really have (%)", "bankReal", "real", st.real, "Try 0. The model's edge is unproven.")}
        </div>
        <div class="row"><span class="small muted">Stake rule</span><div class="seg bank-seg" role="group" aria-label="Stake rule">${[["flat", "Flat"], ["pct", "Percent of current bankroll"], ["kelly", "Kelly on the edge you believe"]].map(([k, t]) => `<button type="button" id="bankRule-${k}" data-rule="${k}">${t}</button>`).join("")}</div></div>
        <div class="fields bank-rulebox" id="bankRuleBox">
          <div id="bankFlatBox">${field("Stake, % of the starting bankroll", "bankFlat", "flat", st.flat, "The same dollar stake every bet.")}</div>
          <div id="bankPctBox">${field("Stake, % of the current bankroll", "bankPct", "pct", st.pct, "Stakes grow and shrink with the bankroll.")}</div>
          <div id="bankKellyBox" class="bank-kelly">
            <div class="row"><span class="small muted">Kelly</span><div class="seg" role="group" aria-label="Share of the Kelly stake">${FRACS.map(([v, t]) => `<button type="button" id="bankFrac${v * 100}" data-frac="${v}">${t}</button>`).join("")}</div></div>
            <label class="field"><span>Most on one bet</span><select id="bankCap"></select></label>
          </div>
        </div>
        <p class="note" id="bankRuleSay"></p>
      </div>
      <div id="bankOut"></div>`;
    el.addEventListener("change", e => handle(e.target));
    el.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.matches("input")) { e.preventDefault(); handle(e.target); } });
    el.addEventListener("click", click);
    el.addEventListener("pointermove", hover); el.addEventListener("pointerdown", hover);
    el.addEventListener("pointerleave", () => readout(null), true);
    BDApp.on("bank", () => { dirty = true; if (!root.hidden) refresh(); });
    let timer; addEventListener("resize", () => { clearTimeout(timer); timer = setTimeout(() => { if (res && !root.hidden && $("#bankChart", root)?.clientWidth !== lastW) drawChart(); }, 150); });
    refresh();
  }
  function setErr(t, msg) { t.classList.toggle("bad", !!msg); const e = $("#" + t.id + "Err", root); if (e) e.textContent = msg || ""; }
  function handle(t) {
    if (t.id === "bankStart") { const v = parseFloat(t.value); if (!(v > 0)) return setErr(t, "Type a bankroll above zero."); setErr(t); if (v !== state.bank) { state.bank = v; BDApp.emit("bank"); } return; }
    if (t.id === "bankN") { st.n = +t.value; return changed(); }
    if (t.id === "bankCap") { state.cap = +t.value; BDApp.emit("bank"); return; }
    const k = t.dataset?.k; if (!k) return; const raw = t.value.trim();
    if (k === "price") { if (BD.readPrice(raw) == null) return setErr(t, "Not a price. Try -110, +150 or 2.5."); }
    else { const v = Number(raw), stake = k === "flat" || k === "pct";
      if (!raw || !Number.isFinite(v) || (stake ? !(v > 0 && v <= 100) : v < -100 || v > 1000)) return setErr(t, stake ? "Type a percent above 0, up to 100." : "Type a percent, such as 3 or -2."); }
    setErr(t); if (st[k] === raw) return; st[k] = raw; changed();
  }
  function click(e) {
    const t = e.target.closest("button"); if (!t || !root.contains(t)) return; const d = t.dataset;
    if (d.rule && d.rule !== st.rule) { st.rule = d.rule; changed(); }
    else if (d.frac && +d.frac !== state.frac) { state.frac = +d.frac; BDApp.emit("bank"); }
  }
  const changed = () => { BDApp.save(); dirty = true; refresh(); };

  // ---- the run --------------------------------------------------------------------------------------------------------------
  function inputs() {
    const price = BD.readPrice(st.price), d = BD.dec(price), b = d - 1, start = state.bank;
    const eb0 = +st.believe / 100, er0 = +st.real / 100, top = b - 1e-9;
    const eb = Math.min(eb0, top), er = Math.max(-1, Math.min(er0, b));
    const kb = eb > 0 ? Math.min(1, eb / b) : 0;                           // full Kelly share: edge over what $1 wins
    const rule = st.rule === "flat" ? { flat: true, f: +st.flat / 100 } : st.rule === "pct" ? { f: +st.pct / 100 } : { f: Math.min(kb * state.frac, state.cap) };
    return { price, d, b, start, eb, er, held: eb0 > top || er0 > b, kb, rule, N: st.n, P: st.n > 1000 ? 3000 : 4000, pReal: (1 + er) / d };
  }
  function run() {
    const x = inputs(), key = [x.P, x.N, x.pReal].join();
    if (cache.key !== key) cache = { key, wins: BankSim.games(x.P, x.N, x.pReal, SEED, BD.rng) };
    const w = cache.wins, go = (rule, track) => BankSim.play(w, x.P, x.N, x.start, x.b, rule, track);
    const mine = go(x.rule, { step: x.N <= 250 ? 1 : x.N / 100 });
    const plans = [
      { name: "Flat 1%", say: "of the starting bankroll", rule: { flat: true, f: .01 }, on: st.rule === "flat" && +st.flat === 1 },
      { name: "Flat 3%", say: "of the starting bankroll", rule: { flat: true, f: .03 }, on: st.rule === "flat" && +st.flat === 3 },
      { name: "Quarter Kelly", say: BD.pct(x.kb * .25, 2) + " of the current bankroll", rule: { f: x.kb * .25 }, on: st.rule === "kelly" && state.frac === .25 },
      { name: "Half Kelly", say: BD.pct(x.kb * .5, 2) + " of the current bankroll", rule: { f: x.kb * .5 }, on: st.rule === "kelly" && state.frac === .5 },
      { name: "Full Kelly", say: BD.pct(x.kb, 2) + " of the current bankroll", rule: { f: x.kb }, on: st.rule === "kelly" && state.frac === 1 }
    ].map(p => ({ ...p, r: go(p.rule) }));
    res = { x, mine, plans }; dirty = false;
  }
  function refresh() {
    const b = $("#bankStart", root); if (document.activeElement !== b || +b.value !== state.bank) b.value = state.bank; setErr(b);
    for (const k of ["flat", "pct", "kelly"]) { $("#bankRule-" + k, root).setAttribute("aria-pressed", st.rule === k); $(`#bank${k[0].toUpperCase() + k.slice(1)}Box`, root).hidden = st.rule !== k; }
    for (const [v] of FRACS) $("#bankFrac" + v * 100, root).setAttribute("aria-pressed", state.frac === v);
    $("#bankCap", root).innerHTML = [...new Set([...CAPS, state.cap])].sort((p, q) => p - q).map(v => `<option value="${v}" ${v === state.cap ? "selected" : ""}>${n2(v * 100)}% of bankroll</option>`).join("");
    if (dirty || !res) run();
    draw();
  }

  // ---- drawing --------------------------------------------------------------------------------------------------------------
  function draw() {
    const { x, mine, plans } = res, N = x.N, fan = mine.fan, ruleName = st.rule === "flat" ? `flat ${n2(+st.flat)}% stakes` : st.rule === "pct" ? `${n2(+st.pct)}% of the current bankroll` : `${FRACS.find(f => f[0] === state.frac)?.[1].toLowerCase() || ""} Kelly`;
    const capped = st.rule === "kelly" && x.kb * state.frac > state.cap;
    $("#bankRuleSay", root).textContent = st.rule === "flat" ? `Every bet is ${dollars(x.rule.f * x.start)}.` : st.rule === "pct" ? `The first bet is ${dollars(x.rule.f * x.start)}, then ${n2(x.rule.f * 100)}% of whatever the bankroll is.`
      : x.kb <= 0 ? "With no edge believed, Kelly bets nothing, so the bankroll never moves." : `Full Kelly on a ${n2(x.eb * 100)}% edge at ${BD.show(x.price)} is ${BD.pct(x.kb, 2)} of the bankroll. You chose ${BD.pct(x.kb * state.frac, 2)}${capped ? `, held to your limit of ${n2(state.cap * 100)}%` : ""}, so the first bet is ${dollars(x.rule.f * x.start)}.`;
    const gap = x.eb - x.er, marked = plans.find(p => p.on);
    const rows = [.25, .5, .75, 1].map(f => Math.max(1, Math.round(f * fan.K)));
    const needs = [.01, .02, .03, .05].map(e => ({ e, tag: "" }));
    for (const [e, tag] of [[x.er, "you really have"], [x.eb, "you believe"]]) { if (!(e > 0)) continue; const had = needs.find(r => Math.abs(r.e - e) < 1e-9); if (had) had.tag = had.tag ? "you believe and really have" : tag; else needs.push({ e, tag }); }
    needs.sort((p, q) => p.e - q.e);
    const nReal = BankSim.need(x.d, x.er), weeks = n => n / 70, span = n => weeks(n) >= 104 ? `${(weeks(n) / 52).toFixed(1)} years` : `${whole(Math.max(1, weeks(n)))} weeks`;
    $("#bankOut", root).innerHTML = `<div class="tool">
      ${x.held ? `<p class="warn">At ${BD.show(x.price)} a $1 bet can win at most ${dollars(x.b)}, so an edge above ${n2(x.b * 100)}% is not possible. The edge was held to that.</p>` : ""}
      <div class="tiles">
        <div class="tile key"><span>Middle finish</span><b>${dollars(mine.median)}</b><small>Half of the paths end above this, half below. Start ${dollars(x.start)}.</small></div>
        <div class="tile"><span>Finish below the start</span><b>${BD.pct(mine.down, 0)}</b><small>of paths, after ${whole(N)} bets</small></div>
        <div class="tile"><span>Fall to half at some point</span><b>${BD.pct(mine.half, mine.half > 0 && mine.half < .1 ? 1 : 0)}</b><small>down to ${dollars(x.start / 2)} or lower along the way</small></div>
        <div class="tile"><span>Typical worst drop</span><b>${BD.pct(mine.drop, 0)}</b><small>from a peak, for the middle path</small></div>
        <div class="tile"><span>1 in 20 finish below</span><b>${dollars(mine.p5)}</b><small>5th percentile</small></div>
        <div class="tile"><span>1 in 20 finish above</span><b>${dollars(mine.p95)}</b><small>95th percentile</small></div>
      </div>
      <div class="card"><header><h2>Bankroll over ${whole(N)} bets</h2><span class="note">${whole(x.P)} simulated paths, ${BD.esc(ruleName)}${capped ? `, held to ${n2(state.cap * 100)}% a bet` : ""}, real edge ${n2(x.er * 100)}%</span></header>
        <p class="note bank-read" id="bankRead"></p>
        <div id="bankChart" class="bank-chart"></div>
        <div class="legend"><span><i class="bank-k-band"></i>9 in 10 paths</span><span><i class="bank-k-mid"></i>Half of paths</span><span><i class="bank-k-med"></i>Middle path</span><span><i class="bank-k-one"></i>Four single paths</span><span><i class="bank-k-start"></i>Start</span></div>
        <p class="note">The smooth bands hide how rough one bankroll is. The thin lines are four single bettors from the same run. Yours will look like one of those, not like the middle line.</p>
        <div class="scroll"><table class="t bank-t bank-tight"><thead><tr><th>After bet</th><th>5th</th><th>25th</th><th>Middle</th><th>75th</th><th>95th</th></tr></thead><tbody>
          ${rows.map(c => `<tr><td>${whole(c * fan.step)}</td>${fan.q.map(q => `<td>${dollars(q[c])}</td>`).join("")}</tr>`).join("")}
        </tbody></table></div>
      </div>
      <div class="cols wide-left">
        <div class="card"><header><h2>Five plans, the same games</h2></header>
          <div class="scroll"><table class="t bank-t"><thead><tr><th>Plan</th><th>Middle finish</th><th>Finish down</th><th>Fall to half</th><th>Worst drop<small>typical</small></th></tr></thead><tbody>
            ${plans.map(p => `<tr class="${p.on ? "mainline" : ""}"><td>${p.name}${p.on ? ` <span class="tag">your rule</span>` : ""}<small>${p.say}</small></td><td>${dollars(p.r.median)}</td><td>${BD.pct(p.r.down, 0)}</td><td>${BD.pct(p.r.half, p.r.half > 0 && p.r.half < .1 ? 1 : 0)}</td><td>${BD.pct(p.r.drop, 0)}</td></tr>`).join("")}
          </tbody></table></div>
          <p class="note">Every plan plays the same ${whole(x.P)} runs of wins and losses, so the only difference is the stake. Kelly here sizes by the ${n2(x.eb * 100)}% edge you believe and has no limit per bet, so the danger shows.${marked && capped ? ` Your own rule is held to ${n2(state.cap * 100)}% a bet, so it is gentler than its row.` : ""}${x.kb <= 0 ? " With no edge believed, Kelly bets nothing." : ""}</p>
          <p class="warn">${gap > 1e-9 ? `Kelly is only the right size when your edge is exactly what you believe. Here you believe ${n2(x.eb * 100)}% and really have ${n2(x.er * 100)}%. When the believed edge is the higher one, Kelly bets too much and loses money faster than any flat plan.` : gap < -1e-9 ? "Here the real edge is higher than the one you believe, the kind mistake. Kelly is only the right size when the edge is exactly what you believe. Believe too much and it loses money fastest of all." : "Here the believed and real edge are the same, which is the only case where Kelly is the right size. Nobody knows their edge that well. Believe more than you really have and Kelly loses money fastest of all."}</p>
        </div>
        <div class="card"><header><h2>How many bets before you know</h2></header>
          ${x.er > 0 ? `<p>With a real edge of ${n2(x.er * 100)}% at ${BD.show(x.price)}, it takes about <b>${whole(roundBets(nReal))} bets</b> before the profit stands clear of luck. At 10 bets a day that is about ${span(nReal)}.</p><p class="note">After the ${whole(N)} bets simulated here, ${BD.pct(mine.down, 0)} of paths were still behind.</p>`
            : `<p>With a real edge of ${n2(x.er * 100)}%, no number of bets will show a profit, because there is none to find. Even so, <b>${BD.pct(mine.ahead, 0)}</b> of the simulated paths were ahead after ${whole(N)} bets.</p><p class="note">Being ahead by luck is common. A winning run of a few hundred bets says very little about whether an edge is real.</p>`}
          <div class="scroll"><table class="t bank-t"><thead><tr><th>Real edge</th><th>Bets needed</th><th>At 10 a day</th></tr></thead><tbody>
            ${needs.map(r => { const n = BankSim.need(x.d, r.e), ok = r.e <= x.b; return `<tr class="${r.tag ? "mainline" : ""}"><td>${n2(r.e * 100)}%${r.tag ? ` <span class="tag">${r.tag}</span>` : ""}</td><td>${ok ? whole(roundBets(n)) : "–"}</td><td>${ok ? span(n) : "–"}</td></tr>`; }).join("")}
          </tbody></table></div>
          <p class="note">Bets needed for the average result to sit 2.5 standard errors above zero at ${BD.show(x.price)}, where one $1 bet swings by about ${dollars(BankSim.sd(x.d, x.pReal))}. Longer prices swing more and need more bets.</p>
        </div>
      </div></div>`;
    drawChart();
  }

  let geo = null;
  function drawChart() {
    const box = $("#bankChart", root); if (!box || !res) return;
    const { x, mine } = res, fan = mine.fan, N = x.N, K = fan.K, q = fan.q, W = Math.max(280, box.clientWidth || 600), H = W < 520 ? 330 : 380; lastW = box.clientWidth;
    const mL = W < 520 ? 46 : 54, mR = W < 520 ? 86 : 104, mT = 14, mB = 42, pw = W - mL - mR, ph = H - mT - mB;
    let lo = x.start, hi = x.start;
    for (let c = 0; c <= K; c++) { if (q[0][c] < lo) lo = q[0][c]; if (q[4][c] > hi) hi = q[4][c]; }
    const bandLo = lo; for (const v of fan.samples) { if (v < lo) lo = v; if (v > hi) hi = v; }
    const log = hi / Math.max(bandLo, x.start / 1000) > 25;
    if (log) lo = Math.max(lo, x.start / 1000, hi / 1e5); else { const pad = (hi - lo || x.start * .1) * .05; lo = Math.max(0, lo - pad); hi += pad; }
    if (log) { lo /= 1.15; hi *= 1.15; }
    const fy = v => log ? Math.log(Math.max(v, lo)) : v, y0 = fy(lo), y1 = fy(hi);
    const Y = v => mT + ph - (fy(v) - y0) / (y1 - y0) * ph, X = bet => mL + bet / N * pw;
    let ticks = [];
    if (log) { for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) for (const m of [1, 2, 5]) { const v = m * Math.pow(10, e); if (v >= lo && v <= hi) ticks.push(v); } if (ticks.length > 7) ticks = ticks.filter(v => /^1(0*)$|^0\.0*1$/.test(String(+v.toPrecision(1)))); }
    else { const rawStep = (hi - lo) / 5, mag = Math.pow(10, Math.floor(Math.log10(rawStep))), stp = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= rawStep); for (let v = Math.ceil(lo / stp) * stp; v <= hi + 1e-9; v += stp) ticks.push(+v.toFixed(6)); }
    const xd = W < 520 && N !== 250 ? 4 : 5, xs = N / xd, line = arr => { let s = ""; for (let c = 0; c <= K; c++) s += (c ? "L" : "M") + X(c * fan.step).toFixed(1) + " " + Y(arr[c]).toFixed(1); return s; };
    const band = (a, b) => { let s = line(a); for (let c = K; c >= 0; c--) s += "L" + X(c * fan.step).toFixed(1) + " " + Y(b[c]).toFixed(1); return s + "Z"; };
    const one = k => { let s = ""; const o = k * (N + 1); for (let i = 0; i <= N; i++) s += (i ? "L" : "M") + X(i).toFixed(1) + " " + Y(fan.samples[o + i]).toFixed(1); return s; };
    // Labels at the right edge, nudged apart so they never sit on each other.
    const labs = [["95th", 4], ["75th", 3], ["Middle", 2], ["25th", 1], ["5th", 0]].map(([t, j]) => ({ t, v: q[j][K], y: Y(q[j][K]) }));
    for (let i = 1; i < labs.length; i++) if (labs[i].y < labs[i - 1].y + 13) labs[i].y = labs[i - 1].y + 13;
    const over = labs[labs.length - 1].y - (mT + ph); if (over > 0) { labs[labs.length - 1].y -= over; for (let i = labs.length - 2; i >= 0; i--) if (labs[i].y > labs[i + 1].y - 13) labs[i].y = labs[i + 1].y - 13; }
    const startY = Y(x.start);
    box.innerHTML = `<svg class="chart" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Fan of simulated bankrolls over ${N} bets. The middle path ends at ${dollars(mine.median)}; nine in ten end between ${dollars(mine.p5)} and ${dollars(mine.p95)}. The table below has the figures.">
      <defs><clipPath id="bankClip"><rect x="${mL}" y="${mT}" width="${pw}" height="${ph}"/></clipPath></defs>
      ${ticks.map(v => `<line class="grid" x1="${mL}" x2="${mL + pw}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/><text x="${mL - 6}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${axis$(v)}</text>`).join("")}
      ${Array.from({ length: xd + 1 }, (_, i) => i).map(i => `<line class="grid" x1="${X(i * xs)}" x2="${X(i * xs)}" y1="${mT + ph}" y2="${mT + ph + 4}"/><text x="${X(i * xs)}" y="${mT + ph + 17}" text-anchor="middle">${whole(i * xs)}</text>`).join("")}
      <text x="${mL + pw / 2}" y="${H - 5}" text-anchor="middle">Bets placed</text>
      <text x="4" y="10" class="bank-axis">Bankroll, dollars${log ? ` (log scale, ${axis$(lo * 1.15)} or less on the bottom edge)` : ""}</text>
      <g clip-path="url(#bankClip)">
        <path class="bank-band" d="${band(q[4], q[0])}"/><path class="bank-mid" d="${band(q[3], q[1])}"/>
        <line class="bank-start" x1="${mL}" x2="${mL + pw}" y1="${startY.toFixed(1)}" y2="${startY.toFixed(1)}"/>
        ${Array.from({ length: fan.S }, (_, k) => `<path class="bank-one" d="${one(k)}"/>`).join("")}
        <path class="bank-med" d="${line(q[2])}"/>
        <line class="bank-cross" id="bankCross" x1="0" x2="0" y1="${mT}" y2="${mT + ph}" hidden/>
      </g>
      <text class="bank-startlab" x="${mL + 5}" y="${(startY - 5 < mT + 10 ? startY + 13 : startY - 5).toFixed(1)}">Start ${axis$(x.start)}</text>
      ${labs.map(l => `<text class="${l.t === "Middle" ? "bank-lab-med" : ""}" x="${mL + pw + 6}" y="${(l.y + 4).toFixed(1)}">${l.t} ${axis$(l.v)}</text>`).join("")}
      <rect id="bankHit" x="${mL}" y="${mT}" width="${pw}" height="${ph}" fill="transparent"/>
    </svg>`;
    geo = { mL, pw, W };
    readout(null);
  }
  function readout(c) {
    const el = $("#bankRead", root), cross = $("#bankCross", root); if (!el || !res) return;
    const fan = res.mine.fan, q = fan.q, at = c == null ? fan.K : c;
    el.innerHTML = `<b>After bet ${whole(at * fan.step)}</b>: middle ${dollars(q[2][at])}. Half of paths between ${dollars(q[1][at])} and ${dollars(q[3][at])}. 9 in 10 between ${dollars(q[0][at])} and ${dollars(q[4][at])}.${c == null ? ` <span class="bank-tip">Move across the chart to read any point.</span>` : ""}`;
    if (cross) { if (c == null) cross.setAttribute("hidden", ""); else { const px = geo.mL + at / fan.K * geo.pw; cross.removeAttribute("hidden"); cross.setAttribute("x1", px); cross.setAttribute("x2", px); } }
  }
  function hover(e) {
    const svg = e.target.closest?.("#bankChart svg"); if (!svg || !geo) return;
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) * geo.W / r.width, K = res.mine.fan.K;
    readout(Math.max(0, Math.min(K, Math.round((px - geo.mL) / geo.pw * K))));
  }

  BDApp.tab({ id: "bank", name: "Bankroll", mount, show: () => { if (root) refresh(); } });
})();
