// A soccer match with its play-by-play, read from ESPN when the page is open. Each line keeps the wall-clock time it happened.
(function (root) {
  "use strict";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  // Goals, cards, changes, VAR and the breaks. Shots are not among them.
  const BIG = /goal|penalty|card|substitution|var\b|kickoff|half|regular time|extra time|full time|match ends/i, NOT_BIG = /goal kick|goal ?attempt/i;
  const STATS = [["possessionPct", "Possession %"], ["totalShots", "Shots"], ["shotsOnTarget", "Shots on target"], ["wonCorners", "Corners"], ["saves", "Saves"], ["foulsCommitted", "Fouls"], ["offsides", "Offsides"], ["yellowCards", "Yellow cards"], ["redCards", "Red cards"]];

  // What the page draws, from ESPN's summary.
  function read(summary) {
    const comp = summary?.header?.competitions?.[0];
    const side = k => { const c = comp?.competitors?.find(x => x.homeAway === k), t = c?.team || {}; return c ? { name: t.displayName || t.name || "", abbr: t.abbreviation || "", color: /^[0-9a-f]{6}$/i.test(t.color || "") ? `#${t.color}` : "", score: c.score ?? "" } : null; };
    const home = side("home"), away = side("away");
    if (!home || !away) return null;
    const lines = (summary.commentary || []).map(c => { const p = c.play || {}, type = p.type?.text || "";
      return { id: String(c.sequence), minute: c.time?.displayValue || p.clock?.displayValue || "", at: p.wallclock || "", type, team: p.team?.displayName || "", text: c.text || p.text || "",
        goal: /goal|penalty - scored/i.test(type) && !NOT_BIG.test(type) && !/disallow|no goal/i.test(type), big: BIG.test(type) && !NOT_BIG.test(type) }; }).filter(l => l.text).reverse();
    const teams = summary.boxscore?.teams || [];
    const value = (k, name) => (teams.find(t => t.team?.displayName === name)?.statistics || []).find(s => s.name === k)?.displayValue;
    const stats = STATS.map(([k, label]) => [label, value(k, away.name), value(k, home.name)]).filter(r => r[1] != null && r[2] != null);
    const state = comp.status?.type || {};
    return { league: summary.header.league?.name || "", start: comp.date || "", state: state.state || "", status: state.shortDetail || state.detail || "", home, away, lines, stats };
  }

  let el = null, at = null, data = null, clock = null, show = "all", newest = null, find = "", turn = 0, timer = null, opts = {};
  const open = () => el && !el.classList.contains("hidden");

  function rows() {
    const q = find.trim().toLowerCase(), list = data.lines.filter(l => (show !== "big" || l.big) && (!q || `${l.text} ${l.team} ${l.type}`.toLowerCase().includes(q)));
    if (!newest) list.reverse();
    if (!list.length) return `<p class="quiet">${data.lines.length ? "Nothing matches." : data.state === "pre" ? "The match hasn't started." : "ESPN has no play-by-play for this match."}</p>`;
    return `<ol class="scFeed">${list.map(l => { const t = l.at ? opts.time(l.at) : null;
      return `<li class="scLine${l.goal ? " goal" : ""}" data-line="${esc(l.id)}"><span class="scAt">${t ? `<b>${esc(t.display)}</b>` : "<b>—</b>"}<small>${esc(l.minute)}</small></span><span><b class="scType">${esc(l.type)}${l.team ? `<em>${esc(l.team)}</em>` : ""}</b>${esc(l.text)}</span></li>`; }).join("")}</ol>`;
  }
  // The frame is built once, so a refresh never replaces the search box or a button someone is on.
  const chip = (name, value, on, text) => `<button type="button" data-${name}="${value}" aria-pressed="${on}">${text}</button>`;
  function frame() {
    el.innerHTML = `<section class="panel match scHead"></section><details class="panel scStats"><summary>Team stats</summary><div></div></details>
      <section class="panel scPlays"><h2>Play by play</h2><div class="scTools">${chip("show", "all", true, "Everything")}${chip("show", "big", false, "Key moments")}${chip("order", "flip", false, "")}<input type="search" aria-label="Search plays" placeholder="Search player or play"></div><p class="quiet scLate" role="status" hidden>Couldn't reach ESPN just now, so the newest plays may be missing. <button type="button" data-again>Try again</button></p><div data-rows></div><p class="quiet scFrom"></p></section>`;
  }
  function draw() {
    if (!el.querySelector(".scHead")) frame();
    const t = data.start ? opts.time(data.start) : null, team = s => `<div class="tileTeam"><i style="background:${esc(opts.color(s.color))}"></i><span class="tileName">${esc(s.name)}</span><strong>${data.state === "pre" ? "" : esc(s.score)}</strong></div>`;
    el.querySelector(".scHead").innerHTML = `<div class="tileTop"><span><b>${esc(data.league)}</b> ${data.state === "in" ? `<b class="live">${esc(data.status)}</b>` : esc(data.state === "post" ? "FT" : data.status)}</span><span>${t ? `Kickoff ${esc(t.short)} ${esc(t.tz)}` : ""}</span></div>${team(data.away)}${team(data.home)}`;
    const stats = el.querySelector(".scStats");
    stats.hidden = !data.stats.length;
    stats.lastElementChild.innerHTML = `<table class="goals"><thead><tr><th>Stat</th><th>${esc(data.away.abbr)}</th><th>${esc(data.home.abbr)}</th></tr></thead><tbody>${data.stats.map(([n, a, h]) => `<tr><td>${n}</td><td>${esc(a)}</td><td>${esc(h)}</td></tr>`).join("")}</tbody></table>`;
    for (const b of el.querySelectorAll("[data-show]")) b.setAttribute("aria-pressed", String(b.dataset.show === show));
    el.querySelector("[data-order]").textContent = newest ? "Newest first" : "Oldest first";
    el.querySelector("[data-rows]").innerHTML = rows();
    el.querySelector(".scFrom").textContent = `Times are when each play happened, in ${t?.tz || "Eastern time"}. From ESPN.`;
  }
  // Redraws without moving the line being read.
  function redraw() {
    const lines = [...el.querySelectorAll("[data-line]")], seen = lines.find(l => l.getBoundingClientRect().bottom > 120), moved = seen && lines[0].getBoundingClientRect().top < 0;
    const was = seen?.getBoundingClientRect().top;
    draw();
    const same = moved && el.querySelector(`[data-line="${seen.dataset.line}"]`);
    if (same) window.scrollBy(0, same.getBoundingClientRect().top - was);
  }
  async function refresh() {
    clearTimeout(timer);
    if (!open() || !at) return;
    const mine = ++turn, key = at;
    let next = null;
    try {
      const res = await fetch(`https://site.api.espn.com/apis/site/v2/sports/soccer/${key}`, { cache: "no-store", signal: AbortSignal.timeout(9000) });
      if (res.ok) next = read(await res.json());
    } catch {}
    if (mine !== turn || !open()) return;
    if (next) { data = next; newest ??= data.state === "in"; redraw(); el.querySelector(".scLate").hidden = true; }
    else if (!data) el.innerHTML = `<p class="empty" role="status">Couldn't load this match from ESPN. <button type="button" data-again>Try again</button></p>`;
    else el.querySelector(".scLate").hidden = false;
    // A live match is read every 15 seconds, one about to start every minute. A finished one is left alone.
    const wait = !data ? 0 : data.state === "in" ? 15000 : data.state === "pre" && Date.parse(data.start) - Date.now() < 6e5 ? 60000 : 0;
    if (wait) timer = setTimeout(() => document.hidden ? (timer = setTimeout(refresh, wait)) : refresh(), wait);
  }
  function mount(element, code, id, options) {
    opts = options;
    if (el !== element) {
      el = element;
      el.addEventListener("click", e => {
        const b = e.target.closest("button");
        if (!b) return;
        if (b.dataset.show) { show = b.dataset.show; redraw(); }
        else if (b.dataset.order) { newest = !newest; redraw(); }
        else if ("again" in b.dataset) refresh();
      });
      el.addEventListener("input", e => { if (e.target.type === "search") { find = e.target.value; el.querySelector("[data-rows]").innerHTML = rows(); } });
    }
    const key = `${code}/summary?event=${id}`;
    if (key !== at) { at = key; data = null; newest = null; find = ""; show = "all"; el.innerHTML = `<p class="empty" role="status">Loading the match from ESPN…</p>`; }
    else if (data) draw();
    return refresh();
  }
  root.SoccerPage = { mount, refresh, read };
  if (typeof module !== "undefined") module.exports = root.SoccerPage;
})(globalThis);
