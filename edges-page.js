// Track record "Results by edge": every saved or replayed bet cut by edge size, with a calendar and a Kelly bankroll.
// The files are data/picks/<league>/edges/*.json (picks/README.md, "Results by edge"). Live and replay are never added together.
(function (root) {
  const BANDS = [[-Infinity, 0, "Below 0"], [0, 2, "0 to 2"], [2, 4, "2 to 4"], [4, 5, "4 to 5"], [5, 6, "5 to 6"], [6, 7, "6 to 7"], [7, 8, "7 to 8"], [8, 10, "8 to 10"], [10, Infinity, "10 or more"]];
  const FLOORS = [0, 2, 4, 5, 6, 7, 8, 10];
  const DAY_CAP = .25;   // never more than this share of the bankroll on one day

  function read(file) {
    const at = Object.fromEntries(file.columns.map((c, i) => [c, i]));
    return file.bets.map(b => ({ game: b[at.game], day: file.games[b[at.game]][0], stat: file.stats[b[at.stat]], second: !!b[at.second], edge: b[at.edge], won: b[at.won], back: b[at.returned], price: at.price === undefined ? null : b[at.price] }));
  }
  const pick = (bets, f) => bets.filter(x => (f.stat === "all" || x.stat === f.stat) && (f.side === "all" || x.second === (f.side === "second"))
    && (!f.from || x.day >= f.from) && (!f.to || x.day <= f.to) && (f.min === null || x.edge >= f.min));

  // A range that counts a game, not a bet, as one piece of evidence: bets on one game win and lose together.
  function spread(bets, value) {
    const games = new Map();
    let n = 0, sum = 0;
    for (const x of bets) {
      const v = value(x);
      if (v === null) continue;
      const g = games.get(x.game) || [0, 0];
      g[0] += v; g[1]++; games.set(x.game, g); sum += v; n++;
    }
    if (!n) return { n: 0, mean: null, range: null };
    const mean = sum / n, G = games.size;
    if (G < 5) return { n, mean, range: null };
    let squares = 0;
    for (const [total, count] of games.values()) squares += (total - mean * count) ** 2;
    const half = 1.96 * Math.sqrt(G / (G - 1) * squares) / n;
    return { n, mean, range: [mean - half, mean + half] };
  }
  function tally(bets) {
    let won = 0, lost = 0, push = 0, units = 0, priced = 0;
    const games = new Set();
    for (const x of bets) {
      games.add(x.game);
      if (x.won === 1) won++; else if (x.won === 0) lost++; else push++;
      if (x.back !== null) { units += x.back; priced++; }
    }
    const rate = spread(bets, x => x.won), per = spread(bets, x => x.back);
    if (rate.range) rate.range = [Math.max(0, rate.range[0]), Math.min(1, rate.range[1])];
    return { n: bets.length, games: games.size, won, lost, push, units: priced ? units : null, rate, per };
  }
  const days = bets => [...bets.reduce((m, x) => m.set(x.day, [...(m.get(x.day) || []), x]), new Map())].sort(([a], [b]) => a < b ? -1 : 1);

  // The share of the bankroll Kelly would put on a bet: the edge over the price's break-even chance, divided by the chance of losing at that price.
  // `keep` is the share of the edge to believe. The simulator's edges come out too big, so sizing from the raw figure stakes far too much.
  function fraction(x, keep = 1) {
    if (x.price === null || x.price === undefined) return null;
    const even = x.price < 0 ? -x.price / (100 - x.price) : 100 / (x.price + 100);
    return Math.max(0, keep * x.edge / 100 / (1 - even));
  }
  // Stakes are set from the bankroll at the start of each day. Bets on one game are linked, so a game has its own cap.
  function kelly(bets, { bank, part, cap, gameCap, keep = 1 }) {
    let now = bank, peak = bank, drop = 0, placed = 0;
    const path = [], byDay = new Map();
    for (const [day, list] of days(bets)) {
      const games = new Map();
      for (const x of list) {
        const f = fraction(x, keep);
        if (!f) continue;
        const l = games.get(x.game) || [];
        l.push([x, Math.min(cap, part * f)]); games.set(x.game, l);
      }
      const stakes = [];
      for (const l of games.values()) {
        const sum = l.reduce((s, [, f]) => s + f, 0), k = gameCap && sum > gameCap ? gameCap / sum : 1;
        for (const [x, f] of l) stakes.push([x, f * k]);
      }
      const total = stakes.reduce((s, [, f]) => s + f, 0), k = total > DAY_CAP ? DAY_CAP / total : 1;
      let made = 0;
      for (const [x, f] of stakes) made += now * f * k * x.back;
      placed += stakes.length; now += made; byDay.set(day, made); path.push([day, now]);
      peak = Math.max(peak, now); drop = Math.max(drop, 1 - now / peak);
    }
    return { end: now, profit: now - bank, drop, placed, path, byDay };
  }

  if (typeof module === "object") module.exports = { read, pick, spread, tally, days, fraction, kelly, BANDS, FLOORS };
  if (typeof document === "undefined") return;

  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const pct = v => v === null ? "—" : `${Math.round(v * 100)}%`;
  const signed = (v, d = 1) => v === null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
  const cents = v => v === null ? "—" : `${signed(v * 100)}¢`;
  const gameCount = n => `${n.toLocaleString()} game${n === 1 ? "" : "s"}`;
  const money = v => `${v < 0 ? "−" : ""}$${Math.round(Math.abs(v)).toLocaleString("en-US")}`;
  const tone = v => v > 0 ? " up" : v < 0 ? " down" : "";
  const day = (k, o = { month: "short", day: "numeric", year: "numeric" }) => new Date(k + "T12:00").toLocaleDateString("en-US", o);
  const NAMES = { spread: "Spread", total: "Total", winner: "Winner", ATT: "Pass attempts", CMP: "Completions", INT: "Interceptions", PASSTD: "Passing TDs", PASSY: "Passing yards", REC: "Receptions", RECY: "Receiving yards", RUSH: "Rush attempts", RUSHY: "Rushing yards", LONGPASS: "Longest completion", LONGREC: "Longest reception", LONGRUSH: "Longest rush", PASSRUSHY: "Pass + rush yards", RUSHRECY: "Rush + rec yards",
    PTS: "Points", REB: "Rebounds", AST: "Assists", "3PM": "Threes made", STL: "Steals", BLK: "Blocks", "P+A": "Pts + ast", "P+R": "Pts + reb", "R+A": "Reb + ast", PRA: "Pts + reb + ast" };
  const SOURCES = { live: "live", props: "replay-props", games: "replay-games" };

  const files = new Map(), state = {};
  const fresh = () => ({ view: "live", source: "props", stat: "all", side: "all", min: 6, from: "", to: "", cut: "bands", month: null, on: null, bank: 1000, part: .25, keep: 1 / 3, cap: .03, gameCap: .05, show: "units" });
  const load = (get, league, name) => {
    const key = `../picks/${league}/edges/${name}.json`;
    if (!files.has(key)) files.set(key, get(key, league).then(f => ({ ...f, rows: read(f) })).catch(e => { files.delete(key); if (name === SOURCES.games && e?.missing) return null; throw e; }));
    return files.get(key);
  };

  const chips = (name, label, options, on) => `<div class="smChips" role="group" aria-label="${label}">${options.map(([k, t]) => `<button type="button" data-eg="${name}" data-v="${k}" aria-pressed="${String(k) === String(on)}">${t}</button>`).join("")}</div>`;
  const select = (name, label, options, on) => `<label class="egField"><span>${label}</span><select data-eg="${name}">${options.map(([k, t]) => `<option value="${esc(k)}"${String(k) === String(on) ? " selected" : ""}>${esc(t)}</option>`).join("")}</select></label>`;
  const rangeText = (r, show) => r && r[0] === r[1] ? "" : r ? `<small>${show(r[0])} to ${show(r[1])}</small>` : `<small>too few games</small>`;

  function note(file, s) {
    const nba = file.league === "nba", first = s.from || file.from, last = s.to || file.to;
    if (s.view === "live") return `<p class="smNote">Picks saved before each game, graded at the price saved with them.${file.unpriced ? ` ${file.unpriced.toLocaleString()} picks had no price and are left out.` : ""} First touchdowns, first baskets and double-doubles aren’t counted here. ${day(file.from)} to ${day(file.to)}.</p>`;
    const against = !file.priced ? "the last line before each start. There are no past prices, so this shows wins and losses only"
      : s.source === "games" ? "closing prices" : nba ? "DraftKings’ last listed line and price" : "the last line before each start";
    const tuned = file.tuned && first <= file.tuned[1] && last >= file.tuned[0];
    return `<p class="smAlert"><b>Backtest, not picks we made.</b> Today’s simulator replayed past games, graded against ${against}.${tuned ? ` Its settings were chosen partly on games from ${day(file.tuned[0])} to ${day(file.tuned[1])}, which flatters those dates.` : ""}${nba && s.source === "props" ? " It knew who sat out, which also flatters it." : ""}</p>`;
  }

  function bucketCard(all, file, s) {
    const base = pick(all, { ...s, min: null }), word = file.priced ? "Edge" : "Gap";
    const groups = s.cut === "bands" ? BANDS.map(([a, b, label]) => [a, label, base.filter(x => x.edge >= a && x.edge < b)]) : FLOORS.map(a => [a, `${a} or more`, base.filter(x => x.edge >= a)]);
    const rows = groups.map(([floor, label, list]) => {
      const t = tally(list);
      return `<tr><th scope="row">${Number.isFinite(floor) ? `<button type="button" class="smLink" data-eg="min" data-v="${floor}">${label}</button>` : label}</th><td>${t.n.toLocaleString()}<small>${gameCount(t.games)}</small></td><td>${pct(t.rate.mean)}${t.n ? rangeText(t.rate.range, pct) : ""}</td>${file.priced ? `<td class="${tone(t.units)}">${signed(t.units)}<small>${cents(t.per.mean)} per $1</small>${t.n && t.per.range && t.per.range[0] !== t.per.range[1] ? `<small>${cents(t.per.range[0])} to ${cents(t.per.range[1])}</small>` : ""}</td>` : ""}</tr>`;
    }).join("");
    return `<section class="smCard wide"><h2>By ${word.toLowerCase()} size</h2>${chips("cut", "How to group", [["bands", "Bands"], ["floors", "At least"]], s.cut)}
      <table class="egTable"><thead><tr><th scope="col">${word}, points</th><th scope="col">Bets</th><th scope="col">Won</th>${file.priced ? `<th scope="col">Units</th>` : ""}</tr></thead><tbody>${rows}</tbody></table>
      <p class="smNote">${file.priced ? "Edge is the simulator’s chance minus the chance the price needs to break even. Units is profit on 1 unit a bet." : "Gap is how far the simulator’s chance is from even."} The small range is where the true figure could be, counting a game as one piece of evidence. With this many groups, one will look good by luck, so use them to look, not as proof.</p></section>`;
  }

  function calendarCard(list, file, s, run) {
    const byDay = new Map(days(list));
    if (!byDay.size) return "";
    const months = [...new Set([...byDay.keys()].map(k => k.slice(0, 7)))];
    const month = months.includes(s.month) ? s.month : months.at(-1), at = months.indexOf(month);
    const dollars = run && s.show === "kelly";
    const value = k => dollars ? run.byDay.get(k) || 0 : file.priced ? byDay.get(k).reduce((n, x) => n + x.back, 0) : null;
    const [y, m] = month.split("-").map(Number), start = new Date(y, m - 1, 1).getDay(), length = new Date(y, m, 0).getDate();
    let cells = "<span></span>".repeat(start);
    for (let d = 1; d <= length; d++) {
      const k = `${month}-${String(d).padStart(2, "0")}`;
      if (!byDay.has(k)) { cells += `<span><i>${d}</i></span>`; continue; }
      const t = tally(byDay.get(k)), v = value(k), shade = v === null ? t.won - t.lost : v;
      const text = v === null ? `${t.won}–${t.lost}` : dollars ? `${v > 0 ? "+" : ""}${money(v)}` : signed(v);
      cells += `<button type="button" class="${tone(shade)}" data-eg="on" data-v="${k}" aria-pressed="${s.on === k}" aria-label="${day(k)}: ${t.n} bets, ${text}"><i>${d}</i><b>${text}</b><small>${t.n}</small></button>`;
    }
    const picked = s.on && byDay.has(s.on) && s.on.startsWith(month) ? byDay.get(s.on) : null;
    const total = [...byDay.keys()].filter(k => k.startsWith(month)).reduce((n, k) => n + (value(k) || 0), 0);
    let detail = `<p class="smNote">The small number is how many bets. Tap a day for its details.</p>`;
    if (picked) {
      const t = tally(picked), stats = [...new Set(picked.map(x => x.stat))].map(k => [k, tally(picked.filter(x => x.stat === k))]).sort((a, b) => b[1].n - a[1].n);
      detail = `<h3>${day(s.on, { weekday: "long", month: "long", day: "numeric" })}</h3><p class="smLead">${t.n} bets in ${gameCount(t.games)}, ${t.won}–${t.lost}${t.push ? `–${t.push}` : ""}${t.units === null ? "" : `, ${signed(t.units)} units`}${run ? `, ${money(run.byDay.get(s.on) || 0)} with Kelly` : ""}.</p>
        <table class="egTable"><thead><tr><th scope="col">Bet type</th><th scope="col">Bets</th><th scope="col">Won–lost</th>${file.priced ? `<th scope="col">Units</th>` : ""}</tr></thead><tbody>${stats.map(([k, v]) => `<tr><th scope="row">${esc(NAMES[k] || k)}</th><td>${v.n}</td><td>${v.won}–${v.lost}</td>${file.priced ? `<td class="${tone(v.units)}">${signed(v.units)}</td>` : ""}</tr>`).join("")}</tbody></table>`;
    }
    const head = `<div class="egMonth"><button type="button" class="step" data-eg="month" data-v="${months[at - 1] || ""}" aria-label="Earlier month"${at ? "" : " disabled"}>‹</button><span><select data-eg="month" aria-label="Month">${months.map(k => `<option value="${k}"${k === month ? " selected" : ""}>${day(k + "-01", { month: "long", year: "numeric" })}</option>`).join("")}</select>${file.priced ? `<small>${dollars ? money(total) : `${signed(total)} units`}</small>` : ""}</span><button type="button" class="step" data-eg="month" data-v="${months[at + 1] || ""}" aria-label="Later month"${at < months.length - 1 ? "" : " disabled"}>›</button></div>`;
    return `<section class="smCard wide"><h2>Day by day</h2>${run ? chips("show", "Calendar shows", [["units", "Units"], ["kelly", "Kelly dollars"]], s.show) : ""}${head}
      <div class="egCal"><div class="egWeek" aria-hidden="true">${["S", "M", "T", "W", "T", "F", "S"].map(d => `<em>${d}</em>`).join("")}</div><div class="egDays">${cells}</div></div>${detail}</section>`;
  }

  function line(path, bank) {
    if (path.length < 2) return "";
    const values = [bank, ...path.map(p => p[1])], lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
    const x = i => (i / (values.length - 1) * 600).toFixed(1), y = v => (114 - (v - lo) / span * 108).toFixed(1);
    return `<svg class="egLine" viewBox="0 0 600 120" preserveAspectRatio="none" role="img" aria-label="Bankroll from ${money(bank)} to ${money(values.at(-1))}"><path class="start" d="M0 ${y(bank)}H600"/><path d="M${values.map((v, i) => `${x(i)} ${y(v)}`).join("L")}"/></svg><p class="egEnds"><span>${day(path[0][0])}</span><span>Low ${money(lo)} · High ${money(hi)}</span><span>${day(path.at(-1)[0])}</span></p>`;
  }

  function kellyCard(file, s, run) {
    if (!file.priced) return "";
    if (!run) return `<section class="smCard wide"><h2>With Kelly sizing</h2><p class="smNote">This needs each bet’s price, which this file doesn’t carry yet.</p></section>`;
    const share = v => [v, `${Math.round(v * 100)}%`];
    return `<section class="smCard wide"><h2>With Kelly sizing</h2>${chips("part", "Kelly size", [[1, "Full"], [.5, "Half"], [.25, "Quarter"]], s.part)}
      <p class="smAlert"><b>Don’t take these as bet sizes.</b> In the NBA prop backtest no band of edges made money, and bets rated 6 points or more lost 2.3¢ per $1 over 12,826 of them. Line moves suggest NBA edges are about three times too big, which is why a third is the starting choice, but even a third has not been shown to hold up against results.</p>
      <p class="smLead">How much of each edge to believe</p>${chips("keep", "How much of the edge to believe", [[1 / 3, "A third"], [.5, "Half"], [1, "All of it"]], s.keep)}
      <div class="egFields"><label class="egField"><span>Starting bankroll, $</span><input type="number" data-eg="bank" min="1" step="100" inputmode="numeric" value="${s.bank}"></label>${select("cap", "Most on one bet", [.01, .02, .03, .05, .1].map(share), s.cap)}${select("gameCap", "Most on one game", [.02, .05, .1, .2].map(share), s.gameCap)}</div>
      <div class="smTiles"><div><small>Ends at</small><strong>${money(run.end)}</strong></div><div><small>Profit</small><strong class="${tone(run.profit)}">${run.profit > 0 ? "+" : ""}${money(run.profit)}</strong></div><div><small>Biggest drop</small><strong>${pct(run.drop)}</strong></div><div><small>Bets staked</small><strong>${run.placed.toLocaleString()}</strong></div></div>
      ${line(run.path, s.bank)}
      <p class="smNote">Stakes are set from the bankroll at the start of each day, never more than ${Math.round(DAY_CAP * 100)}% of it on one day. Bets on the same game move together, hence the cap per game. Bets with no edge get nothing. Kelly trusts the simulator’s chances, and if they are too high it bets too much. Past results say little about the next ones.</p></section>`;
  }

  async function mount(el, league, get) {
    const s = state[league] ||= fresh();
    el.onclick = e => {
      const b = e.target.closest("button[data-eg]");
      if (!b || b.disabled) return;
      e.stopPropagation();
      const { eg, v } = b.dataset;
      if (eg === "on") s.on = s.on === v ? null : v;
      else if (eg === "min" || eg === "part" || eg === "keep") s[eg] = Number(v);
      else s[eg] = v;
      if (eg === "view" || eg === "source") Object.assign(s, { stat: "all", side: "all", from: "", to: "", month: null, on: null });
      draw(`button[data-eg="${eg}"][data-v="${v}"]`);
    };
    el.onchange = e => {
      const t = e.target, k = t.dataset.eg;
      if (!k) return;
      e.stopPropagation();
      if (k === "bank") s.bank = Math.max(1, Number(t.value) || 1000);
      else if (k === "min") s.min = t.value === "" ? null : Number(t.value);
      else if (k === "cap" || k === "gameCap") s[k] = Number(t.value);
      else s[k] = t.value;
      draw(`[data-eg="${k}"]`);
    };
    el.oninput = e => { if (e.target.dataset.eg) e.stopPropagation(); };

    async function draw(focus) {
      const view = s.view, source = s.source;
      let file, games;
      try {
        games = view === "live" ? null : await load(get, league, SOURCES.games);
        if (view === "replay" && source === "games" && !games) s.source = "props";
        file = await load(get, league, view === "live" ? SOURCES.live : SOURCES[s.source]);
      } catch (err) {
        el.innerHTML = `<section class="smCard wide"><h2>Results by edge</h2><p class="smNote">These results didn’t load. <button type="button" class="smLink" data-eg="view" data-v="${view}">Try again</button></p></section>`;
        return;
      }
      if (view !== s.view || source !== s.source && s.source !== "props" || !el.isConnected) return;   // another choice was made while this one loaded
      const top = `<h2>Results by edge</h2>${chips("view", "Live or backtest", [["live", "Live picks"], ["replay", "Backtest"]], s.view)}${s.view === "replay" && games ? chips("source", "Backtest of", [["props", "Player props"], ["games", "Spread, total, winner"]], s.source) : ""}`;
      if (!file || !file.rows.length) { el.innerHTML = `<section class="smCard wide">${top}<p class="smNote">None yet.</p></section>`; return; }
      const stats = file.stats.slice().sort((a, b) => (NAMES[a] || a).localeCompare(NAMES[b] || b));
      const sides = s.source === "games" && s.view === "replay" || s.stat === "spread" || s.stat === "winner" ? [["all", "Both"], ["first", "First side (home or over)"], ["second", "Second side (away or under)"]] : s.view === "live" && s.stat === "all" ? [["all", "Both"], ["first", "Over or home"], ["second", "Under or away"]] : [["all", "Both"], ["first", "Over"], ["second", "Under"]];
      const list = pick(file.rows, s), t = tally(list), word = file.priced ? "Edge" : "Gap";
      const run = file.priced && list.length && list.every(x => x.price !== null) ? kelly(list, s) : null;
      const controls = `<div class="egFields">${select("stat", "Bet type", [["all", "All"], ...stats.map(k => [k, NAMES[k] || k])], s.stat)}${select("side", "Side", sides, s.side)}${select("min", `${word} at least`, [["", "Any"], ...FLOORS.map(v => [v, `${v} points`])], s.min ?? "")}
        <label class="egField"><span>From</span><input type="date" data-eg="from" min="${file.from}" max="${file.to}" value="${s.from || file.from}"></label><label class="egField"><span>To</span><input type="date" data-eg="to" min="${file.from}" max="${file.to}" value="${s.to || file.to}"></label></div>`;
      const tiles = `<div class="smTiles"><div><small>Bets</small><strong>${t.n.toLocaleString()}</strong><small>in ${gameCount(t.games)}</small></div><div><small>Won</small><strong>${pct(t.rate.mean)}</strong><small>${t.won}–${t.lost}${t.push ? `–${t.push}` : ""}</small></div>${file.priced ? `<div><small>Units</small><strong class="${tone(t.units)}">${signed(t.units)}</strong><small>1 unit a bet</small></div><div><small>Per $1</small><strong class="${tone(t.per.mean)}">${cents(t.per.mean)}</strong>${t.n ? rangeText(t.per.range, cents) : ""}</div>` : `<div><small>Likely range</small><strong>${t.rate.range ? `${pct(t.rate.range[0])}–${pct(t.rate.range[1])}` : "—"}</strong></div>`}</div>`;
      el.innerHTML = `<section class="smCard wide">${top}${note(file, s)}${controls}${tiles}${t.n ? "" : `<p class="smNote">No bets match these choices.</p>`}</section>${bucketCard(file.rows, file, s)}${calendarCard(list, file, s, run)}${list.length ? kellyCard(file, s, run) : ""}`;
      if (focus) el.querySelector(focus)?.focus({ preventScroll: true });
    }
    el.innerHTML = `<p class="smNote" role="status">Loading results by edge…</p>`;
    await draw();
  }
  root.EdgesPage = { mount };
})(typeof window !== "undefined" ? window : globalThis);
