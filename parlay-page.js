// The Parlay tab: how two player lines move together, and the fair price of an entry of up to six legs.
// The correlations come from data/parlay/model.json (parlay/fit.py) and the sums from parlay-model.js. parlayRoot is set in index.html.
const { openParlay, drawParlay, parlayState, parlayHash, readParlayHash } = (() => {
  const root = parlayRoot, M = ParlayModel, esc = v => escapeHtml(String(v ?? ""));
  const TABS = [["build", "Entry builder"], ["pair", "Pair check"], ["test", "How it tests"]], MAX = 6, KEY = "pbp-parlay-v1";
  const pr = { tab: "build", state: "idle", model: null, games: [], hist: {}, sims: new Map(), simIndex: new Map(), build: [], pair: [], pick: { game: "", player: "", stat: "" }, pays: {}, book: "" };
  try { const s = JSON.parse(localStorage.getItem(KEY)); if (s) { pr.build = s.build || []; pr.pair = s.pair || []; pr.pays = s.pays || {}; pr.book = s.book || ""; } } catch { }
  const keep = () => { try { localStorage.setItem(KEY, JSON.stringify({ build: pr.build, pair: pr.pair, pays: pr.pays, book: pr.book })); } catch { } };
  const finite = v => typeof v === "number" && Number.isFinite(v);
  const pct = (v, d = 1) => !finite(v) ? "—" : (v * 100).toFixed(v < .1 ? Math.max(d, 2) : d) + "%";
  const times = v => !finite(v) || v <= 0 ? "—" : (1 / v >= 100 ? Math.round(1 / v) : (1 / v).toFixed(1 / v >= 10 ? 1 : 2)) + "x";
  const signed = v => (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(2);
  const legs = () => pr.tab === "pair" ? pr.pair : pr.build, cap = () => pr.tab === "pair" ? 2 : MAX;
  const statName = s => Odds.SHORT[s] || s;
  const json = async url => { const r = await fetch(url, { cache: "no-cache" }); if (!r.ok) throw Error(url + " " + r.status); return r.json(); };

  // -- Loading -------------------------------------------------------------------------------------------------------
  async function load() {
    pr.state = "loading"; drawParlay();
    try {
      const [model, props, hist, index] = await Promise.all([json("data/parlay/model.json"), json("data/props.json"), json("data/parlay/history.json").catch(() => ({})), json("data/sim/index.json").catch(() => ({ games: [] }))]);
      if (model.schema !== 1) throw Error("unknown model format");
      pr.model = model; pr.hist = hist.players || {};
      pr.simIndex = new Map((index.games || []).filter(g => !g.sample).map(g => [String(g.espn), g]));
      const now = Date.now();
      pr.games = Object.entries(props.games || {}).filter(([, g]) => g.lg === "nfl" && Date.parse(g.at) > now - 4 * 36e5).map(([id, g]) => {
        const teams = [...new Set(g.lines.map(l => l.team))].sort(), row = pr.simIndex.get(id);
        return { id, at: g.at, label: row ? `${row.away.abbr} @ ${row.home.abbr}` : teams.join(" vs "), lines: g.lines.filter(l => l.line != null) };
      }).sort((a, b) => a.at.localeCompare(b.at) || a.label.localeCompare(b.label));
      pr.state = "ready";
      // Drop saved legs whose game has gone, then bring in the simulator's numbers for the rest.
      for (const list of [pr.build, pr.pair]) for (let i = list.length - 1; i >= 0; i--) if (!pr.games.some(g => g.id === list[i].game)) list.splice(i, 1);
      keep();
      await Promise.all([...new Set([...pr.build, ...pr.pair].map(l => l.game))].map(sim));
    } catch (err) { pr.state = "failed"; }
    drawParlay();
  }
  // The simulator's file for a game, when there is one. It gives each leg's own chance at any line.
  function sim(game) {
    const row = pr.simIndex.get(game);
    if (!row?.file) return Promise.resolve(null);
    if (!pr.sims.has(game)) pr.sims.set(game, json("data/sim/" + row.file).then(f => { pr.sims.set(game, f); return f; }).catch(() => { pr.sims.set(game, null); return null; }));
    return Promise.resolve(pr.sims.get(game));
  }
  function dist(leg) {
    const f = pr.sims.get(leg.game);
    if (!f || typeof f.then === "function") return null;
    const side = f.meta.home.abbr === leg.team ? "home" : f.meta.away.abbr === leg.team ? "away" : null;
    return f.players.find(p => p.team === side && M.key(p.name) === M.key(leg.name))?.stats?.[leg.stat] || null;
  }
  // A leg's own chance: what the reader typed, else the simulator's at this line, else an even 50%.
  function own(leg) {
    if (finite(leg.typed)) return { p: leg.typed, from: "typed" };
    const d = dist(leg), p = d && M.chance(d, leg.line, leg.side);
    if (finite(p) && p > 0 && p < 1) return { p, from: "sim" };
    return { p: .5, from: "even" };
  }

  // -- Picking legs --------------------------------------------------------------------------------------------------
  function pickerHtml() {
    const list = legs(), full = list.length >= cap(), g = pr.games.find(x => x.id === pr.pick.game), players = g ? [...new Map(g.lines.map(l => [l.team + "|" + l.name, l])).values()].sort((a, b) => a.team.localeCompare(b.team) || a.name.localeCompare(b.name)) : [];
    const stats = g ? g.lines.filter(l => l.team + "|" + l.name === pr.pick.player && !list.some(x => x.game === g.id && x.team === l.team && x.name === l.name && x.stat === l.stat)) : [];
    if (!stats.some(l => l.stat === pr.pick.stat)) pr.pick.stat = stats[0]?.stat || "";
    const opt = (v, label, cur) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(label)}</option>`;
    const when = new Intl.DateTimeFormat("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" });
    return `<div class="ppFilters plPick"><label>Game<select data-pick="game">${opt("", "Choose a game", pr.pick.game)}${pr.games.map(x => opt(x.id, `${x.label} · ${when.format(new Date(x.at))}`, pr.pick.game)).join("")}</select></label>
      <label>Player<select data-pick="player" ${g ? "" : "disabled"}>${opt("", "Choose a player", pr.pick.player)}${players.map(l => opt(l.team + "|" + l.name, `${l.name} (${l.team})`, pr.pick.player)).join("")}</select></label>
      <label>Line<select data-pick="stat" ${stats.length ? "" : "disabled"}>${stats.map(l => opt(l.stat, `${l.line} ${statName(l.stat)}`, pr.pick.stat)).join("") || opt("", pr.pick.player ? "No lines left" : "—", "")}</select></label>
      <div class="plAdd"><button type="button" data-add="over" ${pr.pick.stat && !full ? "" : "disabled"}>Add over</button><button type="button" data-add="under" ${pr.pick.stat && !full ? "" : "disabled"}>Add under</button></div></div>
      ${full ? `<p class="ppNote">That's the most legs this view takes. Remove one to add another.</p>` : ""}`;
  }
  function add(side) {
    const g = pr.games.find(x => x.id === pr.pick.game), l = g?.lines.find(x => x.team + "|" + x.name === pr.pick.player && x.stat === pr.pick.stat);
    if (!l || legs().length >= cap()) return;
    legs().push({ game: g.id, label: g.label, team: l.team, name: l.name, stat: l.stat, side, line: l.line, listed: l.line, typed: null, role: "" });
    keep(); sim(g.id).then(drawParlay); drawParlay();
  }
  function legsHtml() {
    const list = legs();
    if (!list.length) return `<p class="ppNote">${pr.games.length ? "No legs yet. Pick a game, a player and a line above." : "No NFL player lines are listed right now. They appear a few days before each game."}</p>`;
    return `<div class="plLegs">${list.map((l, i) => {
      const o = own(l), r = M.role(pr.model, l), d = dist(l);
      return `<div class="plLeg"><div class="who"><b>${esc(l.name)}</b><small>${esc(l.team)} · ${esc(l.label)}</small></div>
        <button type="button" class="side" data-flip="${i}" aria-label="Switch between over and under">${l.side === "over" ? "Over" : "Under"}</button>
        <label>Line<input data-line="${i}" inputmode="decimal" value="${esc(l.line)}" ${d ? "" : "disabled"} aria-label="Line for ${esc(l.name)}"><small>${esc(statName(l.stat))}</small></label>
        <label>Chance<input data-chance="${i}" inputmode="decimal" value="${(o.p * 100).toFixed(1)}" aria-label="Chance this leg hits, percent"><small>${o.from === "typed" ? "yours" : o.from === "sim" ? "simulator" : "even, no estimate"}</small></label>
        <label>Role<select data-role="${i}">${M.ROLES.filter(x => pr.model.nodes.includes(x + "|" + l.stat)).map(x => `<option ${x === r.role ? "selected" : ""}>${x}</option>`).join("")}</select><small>${r.guessed ? "a guess, check it" : l.role ? "yours" : "latest game"}</small></label>
        <button type="button" class="drop" data-drop="${i}" aria-label="Remove ${esc(l.name)}">×</button></div>`;
    }).join("")}</div>`;
  }
  const legText = l => `${esc(l.name)} ${l.side} ${esc(l.line)} ${esc(statName(l.stat))}`;
  const strength = r => Math.abs(r) < .05 ? "almost none" : Math.abs(r) < .15 ? "weak" : Math.abs(r) < .3 ? "moderate" : Math.abs(r) < .6 ? "strong" : "very strong";

  // -- Pair check ----------------------------------------------------------------------------------------------------
  function shared(a, b) {
    // Games this season where both had a line, and how the two legs did together.
    const rows = l => new Map((pr.hist[l.team]?.[M.key(l.name)]?.[l.stat] || []).map(([g, line, got]) => [g, l.side === "over" ? got > line : got < line]));
    const x = rows(a), y = rows(b);
    let n = 0, hitA = 0, hitB = 0, hit = 0;
    for (const [g, v] of x) if (y.has(g)) { n++; hitA += v; hitB += y.get(g); hit += v && y.get(g); }
    return { n, hitA, hitB, hit };
  }
  function pairHtml() {
    const [a, b] = pr.pair;
    if (!a || !b) return "";
    const k = M.link(pr.model, a, b), pa = own(a).p, pb = own(b).p, p = M.both(pa, pb, k.rho), flat = pa * pb, s = shared(a, b);
    const bookOdds = Number(String(pr.book).replace(/[−–]/, "-")), bookP = Math.abs(bookOdds) >= 100 ? bookOdds > 0 ? 100 / (bookOdds + 100) : -bookOdds / (100 - bookOdds) : null;
    const pays = bookP ? 1 / bookP : null;
    const verdict = k.games ? `These two legs have <b>${Math.abs(k.rho) < .05 ? "almost no link" : `a ${strength(k.rho)} ${k.rho > 0 ? "positive" : "negative"} link`}</b> (${signed(k.rho)}). ${k.rho > .05 ? "They tend to hit together, so the pair hits more often than two unrelated legs would." : k.rho < -.05 ? "When one hits the other tends to miss, so the pair hits less often than two unrelated legs would." : "One tells you little about the other."}` : `No link is used for these two (${esc(k.why)}), so they are priced as unrelated.`;
    return `<section class="ppCard"><h2>${legText(a)} with ${legText(b)}</h2><p class="ppVerdict">${verdict}</p>
      <div class="ppBig"><div><small>Correlation</small><strong>${signed(k.rho)}</strong></div><div><small>Both hit</small><strong>${pct(p)}</strong></div><div><small>If unrelated</small><strong>${pct(flat)}</strong></div><div><small>Fair price for both</small><strong>${Odds.show(Odds.fair(p))}</strong><small>pays ${times(p)}</small></div></div>
      <p class="ppNote">${k.games ? `Rests on ${k.games.toLocaleString()} team games from ${pr.model.seasons[0]} to ${pr.model.seasons[1]} between a ${esc(M.role(pr.model, a).role)}'s ${esc(statName(a.stat))} and ${k.why === "same player" ? "his own" : k.why === "opponents" ? `an opposing ${esc(M.role(pr.model, b).role)}'s` : `a ${esc(M.role(pr.model, b).role)} teammate's`} ${esc(statName(b.stat))}. It is the usual link for players in these roles, not these two players' own.` : ""}
      ${s.n ? ` This season both had a line in ${s.n} ${s.n === 1 ? "game" : "games"}: the first leg hit ${s.hitA}, the second ${s.hitB}, both ${s.hit}. That is too few games to judge on its own.` : " These two have no game this season with a saved line for both."}</p>
      <div class="ppFilters plBook"><label>A book's price for both (optional)<input data-book inputmode="text" placeholder="+264" value="${esc(pr.book)}"></label>
      <p class="ppNote">${pays ? `At ${Odds.show(bookOdds)} the book pays ${pays.toFixed(2)}x and needs ${pct(bookP)} to break even. By these numbers a $1 bet is worth <b class="${p * pays - 1 >= 0 ? "hot" : ""}">${signed(p * pays - 1)}</b>.` : "Type a same game parlay price in American odds to compare it with the fair price."}</p></div></section>`;
  }

  // -- Entry builder -------------------------------------------------------------------------------------------------
  function buildHtml() {
    const list = pr.build, n = list.length;
    if (n < 2) return n ? `<p class="ppNote">Add at least one more leg to price the entry.</p>` : "";
    const ps = list.map(l => own(l).p), corr = M.matrix(pr.model, list), h = M.hits(ps, corr), all = h[n], flat = ps.reduce((a, b) => a * b, 1);
    const links = [];
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) if (Math.abs(corr[i][j]) >= .05) links.push([corr[i][j], list[i], list[j]]);
    links.sort((a, b) => Math.abs(b[0]) - Math.abs(a[0]));
    const pay = k => { const v = Number(pr.pays[n + ":" + k]); return v > 0 ? v : 0; }, anyPay = [0, 1, 2].some(pay);
    const value = [0, 1, 2].reduce((s, k) => s + (n - k >= 0 ? h[n - k] * pay(k) : 0), 0) - 1;
    const warn = [list.some(l => M.role(pr.model, l).guessed) && "A role marked as a guess could not be read from the player's latest game. Set it by hand, because the link depends on it.", list.some(l => own(l).from === "even") && "A leg at an even 50% has no estimate behind it. Type your own chance for it, because the price depends on every leg's chance as much as on the links."].filter(Boolean);
    return `<section class="ppCard"><h2>${n}-leg entry</h2>
      <div class="ppBig"><div><small>All ${n} hit</small><strong>${pct(all)}</strong></div><div><small>Fair payout</small><strong>${times(all)}</strong></div><div><small>If unrelated</small><strong>${pct(flat)}</strong><small>fair ${times(flat)}</small></div><div><small>Links change the price by</small><strong>${finite(all / flat) ? (all / flat >= 1 ? "+" : "−") + Math.abs((all / flat - 1) * 100).toFixed(0) + "%" : "—"}</strong></div></div>
      ${warn.length ? `<ul class="ftWarn">${warn.map(w => `<li>${w}</li>`).join("")}</ul>` : ""}
      <h3>How many legs hit</h3><div class="plBars">${h.map((v, k) => `<div><b>${pct(v, 1)}</b><i style="height:${Math.max(1, Math.round(v / Math.max(...h) * 80))}px"></i><small>${k} of ${n}</small></div>`).join("")}</div>
      <h3>Against a payout</h3><div class="ppFilters plPays">${[0, 1, 2].filter(k => n - k >= 1).map(k => `<label>${k === 0 ? `All ${n} hit pays` : `${n - k} of ${n} pays`}<input data-pay="${n}:${k}" inputmode="decimal" placeholder="${k === 0 ? "x, like 25" : "x, if any"}" value="${esc(pr.pays[n + ":" + k] ?? "")}"></label>`).join("")}</div>
      <p class="ppNote">${anyPay ? `By these numbers a $1 entry is worth <b class="${value >= 0 ? "hot" : ""}">${signed(value)}</b> on average. ${value >= 0 ? "That is above break-even, if every leg's chance is right." : "That is below break-even."}` : "Type what the entry pays as a multiple of the stake, such as 25 for 25x, to see what a $1 entry is worth. Fill in the smaller payouts for an entry that still pays with a miss or two."}</p>
      <h3>Links in this entry</h3>${links.length ? `<table><thead><tr><th>Legs</th><th>Correlation</th></tr></thead><tbody>${links.slice(0, 8).map(([r, a, b]) => `<tr><td>${legText(a)} <small>with ${legText(b)}</small></td><td class="${r > 0 ? "hot" : "cold"}">${signed(r)}</td></tr>`).join("")}</tbody></table>` : `<p class="ppNote">None of these legs are linked, so the entry is priced as ${n} unrelated legs. Legs in different games never are.</p>`}
      </section>`;
  }

  // -- How it tests --------------------------------------------------------------------------------------------------
  function testHtml() {
    const t = pr.model.test, m = pr.model;
    if (!t) return `<p class="ppNote">The test has not been run yet.</p>`;
    const six = Object.entries(t.six), name = { mixed: "Random overs and unders", stacked: "Six overs on one team's passing game" };
    return `<section class="ppCard"><h2>Tested on ${t.season}, which the fit never saw</h2>
      <p>The links were fitted on ${m.team_games.toLocaleString()} team games from ${m.seasons[0]} to ${m.seasons[1]}, by role. They were then checked on ${t.legs.toLocaleString()} real ${esc(t.book)} lines from ${t.games} games of ${t.season}. Each leg's own chance was set to that stat's hit rate for the season, so the test measures the links alone.</p>
      <h3>Pairs of overs in the same game</h3><div class="ftScroll"><table><thead><tr><th>Predicted correlation</th><th>Pairs</th><th>Both hit</th><th>This model said</th><th>Unrelated legs would say</th></tr></thead><tbody>
      ${t.pair_bands.map(b => `<tr><td>${b.from <= -1 ? "under" : signed(b.from)} to ${b.to >= 1 ? "over" : signed(b.to)}</td><td>${b.pairs.toLocaleString()}</td><td>${pct(b.both)}</td><td>${pct(b.model)}</td><td>${pct(b.independent)}</td></tr>`).join("")}</tbody></table></div>
      <p class="ppNote">Closer to "Both hit" is better. Scored over all ${t.pairs.toLocaleString()} pairs (log loss, lower is better): this model ${t.pair_loss.model.toFixed(4)}, unrelated legs ${t.pair_loss.independent.toFixed(4)}.</p>
      <h3>Six-leg entries from one game</h3><div class="ftScroll"><table><thead><tr><th>Kind of entry</th><th>Entries</th><th>All six hit</th><th>This model said</th><th>Unrelated legs would say</th></tr></thead><tbody>
      ${six.map(([k, r]) => `<tr><td>${name[k] || esc(k)}</td><td>${r.entries.toLocaleString()}</td><td>${pct(r.hit)}</td><td>${pct(r.model)}</td><td>${pct(r.independent)}</td></tr>`).join("")}</tbody></table></div>
      <p class="ppNote">These entries are drawn again and again from the same ${t.six_games} games, so the hit rates are rough. On stacked entries the model lands nearer the truth than unrelated legs do but has run high so far, so treat a stacked entry's fair payout as a little generous.</p>
      <h3>What it does not do</h3><ul class="plList"><li>The link is the usual one for two roles, such as a quarterback and his first receiver. It is not fitted to the two players themselves.</li><li>Each leg's own chance comes from the simulator when it has the game, and it matters as much as the links. Six small errors multiply.</li><li>Lines here are DraftKings' last listed ones. An app's line can differ, so set the line and chance to match the entry you are pricing.</li><li>NFL passing, rushing and receiving lines only, for now.</li></ul>
      <p class="ppNote ftCredits">Data: nflverse (past box scores) and ESPN (lines from DraftKings, results). Estimates, not advice.</p></section>`;
  }

  // -- Drawing and events --------------------------------------------------------------------------------------------
  function drawParlay() {
    if (state.view !== "parlay") return;
    const head = `<h1>Parlay pricing</h1>`, nav = `<nav class="ppTabs" aria-label="Parlay pricing">${TABS.map(([k, n]) => `<button type="button" data-tab="${k}" ${pr.tab === k ? 'aria-current="page"' : ""}>${n}</button>`).join("")}</nav>`;
    let html;
    if (pr.state === "idle" || pr.state === "loading") html = head + `<p class="ppNote" role="status">Loading lines…</p>`;
    else if (pr.state === "failed") html = head + `<p class="ppNote" role="status">Couldn't load the numbers. Check your connection.</p><button type="button" class="ppBack" data-retry>Try again</button>`;
    else if (pr.tab === "test") html = head + nav + testHtml();
    else html = head + nav + `<p class="plLead">${pr.tab === "pair" ? "Pick two player lines to see how they move together and what the pair is worth." : `Build an entry of up to ${MAX} legs. Legs that move together change how often the whole entry hits, and so its fair payout.`}</p>` + pickerHtml() + legsHtml() + (pr.tab === "pair" ? pairHtml() : buildHtml());
    root.innerHTML = html;
  }
  root.addEventListener("click", e => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.tab) { pr.tab = t.dataset.tab; pushAppHistory(); drawParlay(); }
    else if (t.dataset.add) add(t.dataset.add);
    else if (t.dataset.flip) { const l = legs()[+t.dataset.flip]; l.side = l.side === "over" ? "under" : "over"; if (finite(l.typed)) l.typed = 1 - l.typed; keep(); drawParlay(); }
    else if (t.dataset.drop) { legs().splice(+t.dataset.drop, 1); keep(); drawParlay(); }
    else if ("retry" in t.dataset) load();
  });
  root.addEventListener("change", e => {
    const t = e.target, d = t.dataset;
    if (d.pick) { pr.pick[d.pick] = t.value; if (d.pick === "game") pr.pick.player = ""; if (d.pick !== "stat") pr.pick.stat = ""; }
    else if (d.line) { const l = legs()[+d.line], v = Number(t.value); if (Number.isFinite(v) && v >= 0) { l.line = v; l.typed = null; } }
    else if (d.chance) { const l = legs()[+d.chance], v = Number(String(t.value).replace("%", "")); l.typed = t.value.trim() && v > 0 && v < 100 ? v / 100 : null; }
    else if (d.role) legs()[+d.role].role = t.value;
    else if (d.pay) pr.pays[d.pay] = t.value.trim();
    else if ("book" in d) pr.book = t.value.trim();
    else return;
    keep(); drawParlay();
  });
  const parlayState = () => ({ tab: pr.tab }), parlayHash = () => "#parlay" + (pr.tab === "build" ? "" : "/" + pr.tab);
  const readParlayHash = hash => ({ tab: TABS.some(([k]) => k === hash.split("/")[1]) ? hash.split("/")[1] : "build" });
  function openParlay(restore = false, to = null) {
    pr.tab = to?.tab || "build";
    state.view = "parlay";
    if (restore) replaceAppHistory(); else pushAppHistory();
    render(); window.scrollTo(0, 0);
    if (pr.state === "idle" || pr.state === "failed" || (pr.state === "ready" && Date.now() - (pr.loaded || 0) > 10 * 6e4)) { pr.loaded = Date.now(); load(); }
  }
  return { openParlay, drawParlay, parlayState, parlayHash, readParlayHash };
})();
