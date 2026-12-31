// The page around the tools: loads data.json, draws the tabs, keeps the slip and settings, and offers the pieces every tool shares.
// A tool registers itself with BDApp.tab({ id, name, blurb, mount(el), show() }). mount runs once, show each time its tab opens.
var BDApp = (() => {
  const tabs = [], listeners = {}, KEY = "betdesk-v1";
  const state = { tab: "slip", slip: [], bank: 1000, frac: .25, cap: .03, books: null, tool: {} };
  const $ = (sel, el = document) => el.querySelector(sel);
  const on = (name, fn) => { (listeners[name] ||= []).push(fn); };
  const emit = name => { save(); for (const fn of listeners[name] || []) fn(); };
  function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch {} }
  function restore(from) { try { const s = from && Object.keys(from).length ? from : JSON.parse(localStorage.getItem(KEY) || "{}"); for (const k of Object.keys(state)) if (s[k] !== undefined && typeof s[k] === typeof state[k] || k === "books" && s[k]) state[k] = s[k]; } catch {} }
  const tab = def => { tabs.push(def); };

  // ---- the slip, shared by every tool --------------------------------------------------------------------------------------
  // A leg is { mid: market id, side: 0 or 1, line: number or null, book: chosen book or null, typed: a price typed in or null }.
  function addLeg(mid, side, line, book = null) {
    const m = BD.market(mid); if (!m) return;
    const had = state.slip.findIndex(l => l.mid === mid);
    const leg = { mid, side, line: m.noLine ? null : line, book, typed: null };
    if (had >= 0) state.slip[had] = leg; else state.slip.push(leg);
    emit("slip"); toast(`${had >= 0 ? "Changed on" : "Added to"} your slip: ${m.kind === "player" ? m.who + " " : ""}${BD.lineText(m, leg.line, side)}${m.kind === "player" && !m.noLine && m.code !== "TD" ? " " + m.short : ""}`, "slip");
  }
  const dropLeg = i => { state.slip.splice(i, 1); emit("slip"); };
  // Books the visitor bets at. null means all of them.
  const myBooks = () => state.books ? new Set(state.books) : null;
  const bookKeys = () => Object.keys(BD.data().books);

  // ---- shared pieces --------------------------------------------------------------------------------------------------------
  let toastTimer;
  function toast(text, go) {
    const t = $("#toast"); t.innerHTML = `<span>${BD.esc(text)}</span>${go && state.tab !== go ? `<button type="button" data-go="${go}">Open slip</button>` : ""}`; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 3800);
  }
  // Three drop-downs that choose one market: game, then who, then which market. opts.only(m) can leave markets out.
  function picker(el, opts = {}) {
    const games = BD.data().games, only = opts.only || (() => true), id = opts.id || "pick";
    let cur = BD.market(opts.value || "") || null;
    const day = g => new Date(g.kick).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
    function draw() {
      const g = cur ? BD.game(cur.gid) : games[0], ms = BD.markets(g).filter(only);
      const whoKey = m => m.kind === "game" ? "game" : m.pid, who = cur && ms.some(m => whoKey(m) === whoKey(cur)) ? whoKey(cur) : ms[0] && whoKey(ms[0]);
      const mine = ms.filter(m => whoKey(m) === who); if (!cur || !mine.includes(cur)) cur = mine[0] || null;
      const groups = new Map(); for (const x of games) { const k = x.lg.toUpperCase() + " · " + day(x); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(x); }
      const people = new Map(); for (const m of ms) if (m.kind === "player" && !people.has(m.pid)) people.set(m.pid, m);
      const sideOf = t => [...people.values()].filter(m => m.team === t).sort((a, b) => b.rows.length - a.rows.length || a.who.localeCompare(b.who));
      el.innerHTML = `<div class="pick">
        <label class="field"><span>Game</span><select id="${id}-game">${[...groups].map(([k, xs]) => `<optgroup label="${BD.esc(k)}">${xs.map(x => `<option value="${x.id}" ${x === g ? "selected" : ""}>${BD.esc(BD.title(x))} · ${new Date(x.kick).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}</option>`).join("")}</optgroup>`).join("")}</select></label>
        <label class="field"><span>Who</span><select id="${id}-who">${ms.some(m => m.kind === "game") ? `<option value="game" ${who === "game" ? "selected" : ""}>Game lines</option>` : ""}${[g.away.abbr, g.home.abbr].map(t => `<optgroup label="${t}">${sideOf(t).map(m => `<option value="${m.pid}" ${who === m.pid ? "selected" : ""}>${BD.esc(m.who)} (${BD.esc(m.pos || "")})</option>`).join("")}</optgroup>`).join("")}</select></label>
        <label class="field"><span>Market</span><select id="${id}-mkt">${mine.map(m => `<option value="${BD.esc(m.id)}" ${m === cur ? "selected" : ""}>${BD.esc(m.name)}${m.rows.length ? "" : " (no book price)"}</option>`).join("")}</select></label></div>`;
      $(`#${id}-game`, el).onchange = e => { cur = BD.markets(BD.game(e.target.value)).filter(only)[0] || null; draw(); opts.onChange?.(cur); };
      $(`#${id}-who`, el).onchange = e => { cur = ms.find(m => whoKey(m) === e.target.value) || null; draw(); opts.onChange?.(cur); };
      $(`#${id}-mkt`, el).onchange = e => { cur = BD.market(e.target.value); opts.onChange?.(cur); };
    }
    draw();
    return { get: () => cur, set: mid => { cur = BD.market(mid) || cur; draw(); } };
  }
  // Buttons for the books you bet at. Calls back after a change.
  function booksBar(el, after) {
    const draw = () => { const mine = myBooks(); el.innerHTML = `<div class="chips" role="group" aria-label="Books you bet at"><button type="button" class="chip" data-book="" aria-pressed="${!mine}">All books</button>${bookKeys().map(k => `<button type="button" class="chip" data-book="${k}" aria-pressed="${!!mine?.has(k)}">${BD.esc(BD.bookName(k))}</button>`).join("")}</div>`; };
    el.onclick = e => { const b = e.target.closest("[data-book]"); if (!b) return; const k = b.dataset.book; if (!k) state.books = null; else { const s = new Set(state.books || []); s.has(k) ? s.delete(k) : s.add(k); state.books = s.size ? [...s] : null; } draw(); emit("books"); after?.(); };
    on("books", draw); draw();
  }
  // A price with the colour of its value against a chance: good when it pays more than the chance needs.
  const priceHtml = (a, p) => `<span class="num ${p == null || a == null ? "" : BD.ev(p, a) > 0.0005 ? "up" : ""}">${BD.show(a)}</span>`;
  const signed = (v, d = 1) => v == null || !Number.isFinite(v) ? "–" : (v > 0 ? "+" : "") + (v * 100).toFixed(d) + "%";

  // ---- picks from Game script --------------------------------------------------------------------------------------------------
  const SCRIPT = "pbp-desk-slip";
  // Takes the picks waiting in storage, puts them on the slip and says what happened. Null when there are none.
  function takeScript() {
    let sent; try { sent = JSON.parse(localStorage.getItem(SCRIPT)); localStorage.removeItem(SCRIPT); } catch { return null; }
    if (!sent?.legs?.length) return null;
    const legs = sent.legs.map(l => ({ mid: sent.game + "~" + (l.pid ? l.pid + "~" : "") + l.code, side: l.side, line: l.line, book: null, typed: null }))
      .filter(l => BD.market(l.mid)).map(l => BD.market(l.mid).noLine ? { ...l, line: null } : l);
    if (!legs.length) return "Those picks aren't in the desk's games yet. Add them by hand, or try again after the next update.";
    state.slip.length = 0; state.slip.push(...legs); emit("sent"); emit("slip");
    const missed = sent.legs.length - legs.length + (sent.left?.length || 0);
    return `Your game script is on the slip.${sent.left?.length ? ` Left out, because the desk can't price it: ${sent.left.join(", ")}.` : ""}${missed > (sent.left?.length || 0) ? " Some lines aren't in the desk yet." : ""}`;
  }

  // Sent picks land below the paste box, so the page is moved down to them.
  function showSlip(said) { toast(said); setTimeout(() => $("#slipBody")?.scrollIntoView({ block: "start" }), 400); }   // after the frame has grown to fit (tool-look.js)

  // ---- start ----------------------------------------------------------------------------------------------------------------
  function go(id, push = true) {
    const t = tabs.find(t => t.id === id) || tabs[0]; state.tab = t.id; save();
    for (const x of tabs) { const sec = $("#tab-" + x.id); sec.hidden = x !== t; $(`[data-tab="${x.id}"]`).setAttribute("aria-current", x === t ? "page" : "false"); }
    if (!t.mounted) { t.mounted = true; t.mount($("#tab-" + t.id)); }
    t.show?.();
    if (push && location.hash !== "#" + t.id) { try { history.replaceState(null, "", "#" + t.id); } catch { location.hash = t.id; } }
  }
  function badge() { const b = $("#slipCount"); if (b) { b.textContent = state.slip.length || ""; b.hidden = !state.slip.length; } }
  // Each game's prices as the price job last read them (oddsdb/publish.py), over the saved copy. A game whose file can't be had keeps its saved prices.
  const PRICES = "https://raw.githubusercontent.com/supremedean/PBP-data/prices/";
  async function latest(data) {
    let saved = 0;
    await Promise.all(data.games.map(async g => {
      try {
        const res = await fetch(`${PRICES}${g.lg}/${g.espn}.json?t=${Math.floor(Date.now() / 6e4)}`, { signal: AbortSignal.timeout(5000) });
        const file = res.ok ? await res.json() : null;
        if (file?.v !== 1) throw 0;
        Object.assign(data.books, file.books);
        g.pxAt = file.at; g.px = file.game; g.links = file.links || {}; g.slips = file.slips || {};
        for (const p of g.players) p.px = Object.fromEntries(Object.entries(file.players[p.id] || {}).filter(([k]) => p.st[k] || p.yes[k] != null));
      } catch { saved++; }
    }));
    return saved;
  }
  async function start(kept) {
    restore(kept);
    // The newest copy is on the tools-data branch (tools-data.yml). The one beside the page is older and only for when that can't be read.
    const read = async url => { const r = await fetch(url, { signal: AbortSignal.timeout(8000) }); if (!r.ok) throw Error(r.status); return r.json(); };
    let data; try { data = await read(`https://raw.githubusercontent.com/supremedean/PBP-data/tools-data/desk/data.json?t=${Math.floor(Date.now() / 3e5)}`).catch(() => read("data.json")); } catch (e) { $("#main").innerHTML = `<p class="warn" role="alert">The games and prices could not be loaded. Reload the page to try again.</p>`; return; }
    // The saved copy can be older than its games, so games past their start are left out.
    data.games = data.games.filter(g => !(Date.parse(g.kick) <= Date.now()));
    if (!data.games.length) { $("#fresh").textContent = "No games ahead in the saved prices."; $("#main").innerHTML = `<p class="warn" role="status">Every game in the saved prices has already started. New games show here after the next update.</p>`; return; }
    const saved = await latest(data);
    BD.use(data);
    state.slip = state.slip.filter(l => BD.market(l.mid));
    const sent = takeScript();
    const pxAt = data.games.map(g => g.pxAt).filter(Boolean).sort().pop(), n = { nba: data.games.filter(g => g.lg === "nba").length, nfl: data.games.filter(g => g.lg === "nfl").length };
    $("#fresh").innerHTML = `${n.nba} NBA and ${n.nfl} NFL games. Book prices read <b>${pxAt ? new Date(pxAt).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" }) : "never"}</b> (${pxAt ? BD.ago(pxAt) : ""}).${saved ? ` ${saved === data.games.length ? "These are saved prices, because the latest couldn't be loaded." : `${saved} game${saved > 1 ? "s show" : " shows"} saved prices.`}` : ""}${data.made ? ` Model numbers were worked out ${new Date(data.made).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit" })}.` : ""} Reload for newer prices, and check the book before you bet.`;
    $("#nav").innerHTML = tabs.map(t => `<button type="button" data-tab="${t.id}">${t.name}${t.id === "slip" ? `<b id="slipCount" class="count" hidden></b>` : ""}</button>`).join("");
    $("#main").innerHTML = tabs.map(t => `<section id="tab-${t.id}" class="tool" hidden aria-label="${t.name}"></section>`).join("");
    $("#nav").onclick = e => { const b = e.target.closest("[data-tab]"); if (b) go(b.dataset.tab); };
    document.addEventListener("click", e => { const b = e.target.closest("[data-go]"); if (b) { go(b.dataset.go); $("#toast").hidden = true; } });
    on("slip", badge); badge();
    addEventListener("hashchange", () => go(location.hash.slice(1), false));
    go(sent ? "slip" : tabs.some(t => "#" + t.id === location.hash) ? location.hash.slice(1) : state.tab);
    if (sent) showSlip(sent);
    // Already open when the picks are sent: the site writes them to storage and this page hears of it.
    addEventListener("storage", e => { if (e.key !== SCRIPT || !e.newValue) return; const said = takeScript(); if (said) { go("slip"); showSlip(said); } });
    window.claude?.hot?.snapshot?.(() => state);
  }
  return { tab, start, state, on, emit, save, addLeg, dropLeg, myBooks, bookKeys, picker, booksBar, toast, priceHtml, signed, go, $ };
})();
