// Record page "Season tape": every graded daily top 10 pick as a bar on one tape, wins up by what they paid and losses a full
// unit down, with the running total drawn over it. The file is data/picks/<league>/tape.json (picks/grade.py, `tape`).
// A pick saved without a price counts in the record but not in units, and is drawn as an outline.
(function (root) {
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const RECENT = [14, 7];      // days on the tape before "Season" is offered: wide screens, phones
  const ENOUGH = 1100;         // daily top 10 picks needed to tell a 5-point edge from luck, as the saved picks card says
  const PER_PICK = 160;        // past this many picks the tape draws one pair of bars a day

  const read = file => file.picks.map(p => Object.fromEntries(file.columns.map((c, i) => [c, p[i]])));

  // One entry a day, oldest first. `units` is null on a day with no priced pick; `run` is the season's units after that day.
  function days(picks) {
    const out = [];
    let run = 0;
    for (const x of picks) {
      let d = out[out.length - 1];
      if (!d || d.day !== x.day) out.push(d = { day: x.day, picks: [], w: 0, l: 0, p: 0, priced: 0, units: null, run });
      d.picks.push(x);
      d[x.result === "won" ? "w" : x.result === "lost" ? "l" : "p"]++;
      if (x.returned !== null) { d.priced++; d.units = (d.units || 0) + x.returned; run += x.returned; }
      d.run = x.run = run;   // each pick carries the total after it, for the line
    }
    // A day is won when it made money. Without prices it goes by the count.
    for (const d of out) { const v = d.priced ? d.units : d.w - d.l; d.res = v > 0 ? "W" : v < 0 ? "L" : "T"; }
    return out;
  }
  const total = list => list.reduce((t, d) => ({ w: t.w + d.w, l: t.l + d.l, p: t.p + d.p, n: t.n + d.picks.length, priced: t.priced + d.priced, units: t.units + (d.units || 0) }), { w: 0, l: 0, p: 0, n: 0, priced: 0, units: 0 });

  if (typeof module === "object") module.exports = { read, days, total };
  if (typeof document === "undefined") return;

  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const signed = (v, dp = 2) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(dp)}`, tone = v => v > 0 ? "hit" : v < 0 ? "miss" : "";
  const date = d => `${MONTHS[Number(d.slice(5, 7)) - 1]} ${Number(d.slice(8))}`, rec = d => `${d.w}–${d.l}${d.p ? `–${d.p}` : ""}`;
  const price = v => v === null ? "No price" : `${v > 0 ? "+" : "−"}${Math.abs(v)}`;
  const f1 = v => Number(v.toFixed(2));
  const files = new Map(), state = {};

  function chart(shown, start, sel, perPick) {
    const MID = 66, U = 14, TOP = 6, BOT = 40, gap = perPick ? 1.5 : .4;
    const runs = [start, ...shown.flatMap(d => perPick ? d.picks.map(x => x.run) : [d.run])], hi = Math.max(...runs, 0), lo = Math.min(...runs, 0), ry = v => hi === lo ? (TOP + BOT) / 2 : TOP + (hi - v) / (hi - lo) * (BOT - TOP);
    const most = perPick ? 1 : Math.max(1, ...shown.map(d => Math.max(...["w", "l"].map(k => d.picks.filter(x => x.returned !== null && (k === "w" ? x.returned > 0 : x.returned < 0)).reduce((n, x) => n + Math.abs(x.returned), 0))))), scale = perPick ? U : 26 / most;
    const bar = (x, w, v, hollow) => { const h = Math.min(Math.abs(v) * scale, 27); return h ? `<rect class="${v > 0 ? "rtUp" : "rtDn"}${hollow ? " rtNone" : ""}" x="${f1(x)}" y="${f1(v > 0 ? MID - h : MID)}" width="${f1(w)}" height="${f1(h)}"/>` : ""; };
    let x = 0, bars = "", line = [], lit = "";
    for (const d of shown) {
      const n = perPick ? d.picks.length : 1, x0 = x;
      if (perPick) d.picks.forEach((p, i) => { bars += p.returned === null ? bar(x0 + gap / 2 + i + .14, .72, p.result === "won" ? 1 : p.result === "lost" ? -1 : 0, true) : bar(x0 + gap / 2 + i + .14, .72, p.returned); line.push([x0 + gap / 2 + i + .5, ry(p.run)]); });
      else { const sum = up => d.picks.filter(p => p.returned !== null && (up ? p.returned > 0 : p.returned < 0)).reduce((s, p) => s + p.returned, 0); bars += bar(x0 + gap / 2 + .15, .7, sum(true)) + bar(x0 + gap / 2 + .15, .7, sum(false)); line.push([x0 + gap / 2 + .5, ry(d.run)]); }
      x += n + gap;
      const box = `<rect class="${d === sel ? "on" : "day"}" data-tp-day="${d.day}" x="${f1(x0)}" y="0" width="${f1(n + gap)}" height="100"/>`;
      lit += box;
    }
    const pts = line.map(p => p.map(f1).join(",")).join(" "), end = line[line.length - 1], t = total(shown);
    return `<svg class="rtChart" viewBox="0 0 ${f1(x)} 100" preserveAspectRatio="none" role="img" aria-label="${t.w} wins drawn up and ${t.l} losses drawn down, from ${date(shown[0].day)} to ${date(shown[shown.length - 1].day)}. The running total ends at ${signed(shown[shown.length - 1].run)} units.">${lit}
<line class="zero" x1="0" x2="${f1(x)}" y1="${f1(ry(0))}" y2="${f1(ry(0))}"/><line class="mid" x1="0" x2="${f1(x)}" y1="${MID}" y2="${MID}"/>${bars}
<polyline class="run" points="${pts}"/><line class="dot" x1="${f1(end[0])}" x2="${f1(end[0])}" y1="${f1(end[1])}" y2="${f1(end[1])}"/></svg>`;
  }

  function html(picks, s, names, narrow) {
    const all = days(picks), keep = RECENT[narrow ? 1 : 0], shown = s.range === "season" ? all : all.slice(-keep), sel = shown.find(d => d.day === s.on) || shown[shown.length - 1];
    const perPick = shown.reduce((n, d) => n + d.picks.length, 0) <= PER_PICK, start = all[all.indexOf(shown[0]) - 1]?.run || 0, t = total(all);
    const pick = p => `<b>${p.side === "over" ? "OVER" : "UNDER"} ${p.line}</b> ${esc(names[p.stat] || p.stat)}`;
    const chips = all.length > keep ? `<div class="smChips" role="group" aria-label="Days shown">${[["recent", `Last ${keep} days`], ["season", "Season"]].map(([k, l]) => `<button type="button" data-tp-range="${k}" aria-pressed="${(s.range === "season") === (k === "season")}">${l}</button>`).join("")}</div>` : "";
    const labels = perPick ? `<div class="rtDays">${shown.map(d => `<button type="button" data-tp-day="${d.day}" aria-pressed="${d === sel}" style="flex-grow:${d.picks.length + 1.5}" aria-label="${date(d.day)}: ${rec(d)}"><b>${narrow ? Number(d.day.slice(8)) : date(d.day)}</b><small>${rec(d)}</small></button>`).join("")}</div>`
      : `<div class="rtEnds"><span>${date(shown[0].day)}</span><span>One pair of bars a day: winnings up, losses down</span><span>${date(shown[shown.length - 1].day)}</span></div>`;
    const tape = `<section class="rtBox" aria-label="Season tape"><div class="rtTop"><div><p class="rtEye">Daily top 10 · every pick, in order</p><p class="rtBig"><b>${rec(t)}</b>${t.priced ? `<span class="${tone(t.units)}">${signed(t.units)} units</span>` : ""}</p>${t.priced && t.priced < t.n ? `<p class="rtKey">Units count the ${t.priced} of ${t.n} picks saved with a price.</p>` : ""}${t.n < ENOUGH ? `<p class="rtKey">${t.n} picks is too few to tell skill from luck. That takes about ${ENOUGH.toLocaleString("en-US")}.</p>` : ""}</div>
<p class="rtKey">Green bars are wins, sized by what they paid. Red bars are losses, always a full unit.${t.priced < t.n ? " Outlined bars had no price." : ""} The yellow line is the running total at $1 a pick, and the dotted line is break-even.</p></div>${chips}${chart(shown, start, sel, perPick)}${labels}</section>`;
    const best = d => d.picks.filter(p => p.returned > 0).sort((a, b) => b.returned - a.returned)[0];
    const row = d => { const b = best(d); return `<button type="button" class="rtDay" data-tp-day="${d.day}" aria-pressed="${d === sel}"><b class="rtDate">${date(d.day)}</b><i class="rtRes ${d.res}">${d.res}</i><b>${rec(d)}</b><b class="${tone(d.units || 0)}">${d.priced ? signed(d.units) : "—"}</b><span class="rtRun">Total ${signed(d.run)}</span><span class="rtBest">${b ? `Best: ${esc(b.name)}, ${pick(b)} <span class="hit">${signed(b.returned)}</span>` : ""}</span></button>`; };
    const won = shown.filter(d => d.res === "W").length, lost = shown.filter(d => d.res === "L").length, even = shown.length - won - lost;
    const list = `<section class="smCard wide"><h2>Results by day</h2><p class="smLead">${won} ${won === 1 ? "day" : "days"} made money, ${lost} lost money${even ? `, ${even} broke even` : ""}. Pick a day to see its picks.</p><div class="rtList">${[...shown].reverse().map(row).join("")}</div></section>`;
    const res = p => `<b class="${p.result === "won" ? "hit" : p.result === "lost" ? "miss" : ""}">${p.result === "won" ? "Won" : p.result === "lost" ? "Lost" : "Push"}</b>`;
    const detail = `<section class="smCard wide"><h2>${date(sel.day)}: ${rec(sel)}${sel.priced ? `, <span class="${tone(sel.units)}">${signed(sel.units)}</span>` : ""}</h2><table class="rtPicks"><thead><tr><th scope="col" class="rtWide">Rank</th><th scope="col">Player</th><th scope="col">Pick</th><th scope="col" class="rtWide">Price</th><th scope="col">Result</th><th scope="col">Units</th></tr></thead><tbody>${[...sel.picks].sort((a, b) => a.rank - b.rank).map(p => `<tr><td class="rtWide">${p.rank}</td><th scope="row">${esc(p.name)}<small>${esc(p.team)}</small></th><td>${pick(p)}<small class="rtThin">${price(p.price)}</small></td><td class="rtWide">${price(p.price)}</td><td>${res(p)}<small>had ${p.actual}</small></td><td><b class="${tone(p.returned || 0)}">${p.returned === null ? "—" : signed(p.returned)}</b></td></tr>`).join("")}</tbody></table></section>`;
    return tape + list + detail;
  }

  async function mount(el, league, get, names = {}) {
    const key = `../picks/${league}/tape.json`, s = state[league] ||= { range: "recent", on: null };
    if (!files.has(key)) files.set(key, get(key, league).then(read).catch(() => { files.delete(key); return null; }));
    const picks = await files.get(key);
    if (!el.isConnected || !picks?.length) return;   // no file yet: the page shows the saved picks alone
    const narrow = matchMedia("(max-width:700px)");
    const draw = focus => { el.innerHTML = html(picks, s, names, narrow.matches); if (focus) el.querySelector(focus)?.focus({ preventScroll: true }); };
    el.onclick = e => {
      const t = e.target.closest("[data-tp-day],[data-tp-range]");
      if (!t) return;
      if (t.dataset.tpRange) { s.range = t.dataset.tpRange; s.on = null; draw(`[data-tp-range="${s.range}"]`); }
      else { s.on = t.dataset.tpDay; draw(`${t.matches(".rtDay") ? ".rtDay" : ".rtDays button"}[data-tp-day="${s.on}"]`); }
    };
    narrow.onchange = () => el.isConnected && draw();
    draw();
  }
  root.TapePage = { mount };
})(typeof window !== "undefined" ? window : globalThis);
