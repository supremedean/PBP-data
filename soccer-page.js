// A soccer match with its play-by-play, read from ESPN when the page is open. Each line keeps the wall-clock time it happened.
(function (root) {
  "use strict";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  // Goals, cards, changes, VAR and the breaks. Shots are not among them.
  const BIG = /goal|penalty|card|substitution|var\b|kickoff|half|regular time|extra time|full time|match ends/i, NOT_BIG = /goal kick|goal ?attempt/i;
  const isShot = l => l.x != null && l.side && /shot|goal|penalty - (scored|saved|missed)/i.test(l.type) && !NOT_BIG.test(l.type) && !/disallow|no goal|own goal/i.test(l.type);
  const STATS = [["possessionPct", "Possession %"], ["totalShots", "Shots"], ["shotsOnTarget", "Shots on target"], ["wonCorners", "Corners"], ["saves", "Saves"], ["foulsCommitted", "Fouls"], ["offsides", "Offsides"], ["yellowCards", "Yellow cards"], ["redCards", "Red cards"]];

  // What the page draws, from ESPN's summary.
  function read(summary) {
    const comp = summary?.header?.competitions?.[0];
    const side = k => { const c = comp?.competitors?.find(x => x.homeAway === k), t = c?.team || {}; return c ? { name: t.displayName || t.name || "", abbr: t.abbreviation || "", color: /^[0-9a-f]{6}$/i.test(t.color || "") ? `#${t.color}` : "", second: /^[0-9a-f]{6}$/i.test(t.alternateColor || "") ? `#${t.alternateColor}` : "", score: c.score ?? "", halves: (c.linescores || []).map(l => l.displayValue ?? "") } : null; };
    const home = side("home"), away = side("away");
    if (!home || !away) return null;
    const lines = (summary.commentary || []).map(c => { const p = c.play || {}, type = p.type?.text || "";
      return { id: String(c.sequence), minute: c.time?.displayValue || p.clock?.displayValue || "", at: p.wallclock || "", type, team: p.team?.displayName || "", text: c.text || p.text || "",
        side: p.team?.displayName === home.name ? "home" : p.team?.displayName === away.name ? "away" : "", who: p.participants?.[0]?.athlete?.displayName || "", x: p.fieldPositionX ?? null, y: p.fieldPositionY ?? null,
        goal: /goal|penalty - scored/i.test(type) && !NOT_BIG.test(type) && !/disallow|no goal/i.test(type), big: BIG.test(type) && !NOT_BIG.test(type) }; }).filter(l => l.text).reverse();
    const teams = summary.boxscore?.teams || [];
    const value = (k, name) => (teams.find(t => t.team?.displayName === name)?.statistics || []).find(s => s.name === k)?.displayValue;
    const stats = STATS.map(([k, label]) => [label, value(k, away.name), value(k, home.name)]).filter(r => r[1] != null && r[2] != null);
    const state = comp.status?.type || {};
    const ground = summary.gameInfo?.venue;
    return { league: summary.header.league?.name || "", start: comp.date || "", state: state.state || "", status: state.shortDetail || state.detail || "", home, away, lines, stats,
      venue: [ground?.fullName, ground?.address?.city].filter(Boolean).join(", "), crowd: summary.gameInfo?.attendance || 0 };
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
    if (sky()) return skyDraw();
    el.classList.remove("scSky");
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
  // ---------- The Skycam page (The Tape look): the pitch leads, with every shot where it was taken ----------
  const sky = () => opts.tape && root.Skyview?.on();
  const lastName = n => n.split(" ").slice(-1)[0], shotOf = isShot;
  const KEY = /goal|penalty|card|var\b|half|regular time|extra time|full time|match ends/i;
  let which = "all", watch = null;
  function skyFrame() {
    el.classList.add("scSky");
    el.innerHTML = `<section class="scBand"></section><div class="scGrid"><section class="panel scPitch"><div class="scHeadRow"><h2>Every shot, where it was taken</h2><div class="scTools scWhich">${chip("which", "all", true, "All shots")}${chip("which", "on", false, "On target")}${chip("which", "goal", false, "Goals")}</div></div><div data-pitch></div><p class="scLegend"></p></section>
      <section class="panel scKey"><h2>Key moments</h2><div data-key></div></section><section class="panel scMirror"><h2>Team stats</h2><div data-stats></div></section>
      <section class="panel scPlays"><h2>Play by play</h2><div class="scTools">${chip("show", "all", true, "Everything")}${chip("show", "big", false, "Key moments")}${chip("order", "flip", false, "")}<input type="search" aria-label="Search plays" placeholder="Search player or play"></div><p class="quiet scLate" role="status" hidden>Couldn't reach ESPN just now, so the newest plays may be missing. <button type="button" data-again>Try again</button></p><div data-rows></div><p class="quiet scFrom"></p></section></div>`;
  }
  function skyDraw() {
    if (!el.querySelector(".scBand")) skyFrame();
    const V = root.Skyview, night = V.night(), t = data.start ? opts.time(data.start) : null, pre = data.state === "pre";
    // Colors for the page. An away color too close to the home one gives way to its second color, then to yellow.
    const hc = V.paint(data.home.color, night); let ac = V.paint(data.away.color, night);
    if (!V.apart(hc, ac)) { const alt = V.paint(data.away.second, night); ac = data.away.second && V.apart(hc, alt) ? alt : "#ffd23f"; }
    const T = { home: { ...data.home, c: hc }, away: { ...data.away, c: ac } }, old = [...data.lines].reverse();
    let hs = 0, as = 0; const score = new Map();
    for (const l of old) { if (l.goal && l.side) l.side === "home" ? hs++ : as++; score.set(l.id, `${hs}–${as}`); }
    const scorers = s => { const m = new Map(); for (const l of old) if (l.goal && l.side === s && l.who) m.set(lastName(l.who), [...m.get(lastName(l.who)) || [], l.minute]); return [...m].map(([n, mins]) => `${esc(n)} ${esc(mins.join(", "))}`).join(" · "); };
    const half = data.home.halves.length > 1 && data.state !== "pre" ? `Half time ${esc(data.home.halves[0])}–${esc(data.away.halves[0])}` : "";
    const team = (s, k) => `<div class="scT ${k}"><div><div class="scName">${esc(s.name)}</div><div class="scWho">${scorers(k)}</div></div><strong>${pre ? "" : esc(s.score)}</strong></div>`;
    el.querySelector(".scBand").innerHTML = `<i class="scBeam" style="background:linear-gradient(90deg,${esc(V.paint(data.home.color, true))},transparent)"></i><i class="scBeam r" style="background:linear-gradient(270deg,${esc(V.paint(data.away.color, true))},transparent)"></i>
      <div class="scScore">${team(data.home, "home")}<div class="scMid">${data.state === "in" ? `<b class="live">${esc(data.status)}</b>` : `<b class="scState">${data.state === "post" ? "Full time" : esc(data.status)}</b>`}<small>${half}</small></div>${team(data.away, "away")}</div>
      <p class="scMeta"><span><b>${esc(data.league)}</b></span>${data.venue ? `<span>${esc(data.venue)}</span>` : ""}${data.crowd ? `<span>${data.crowd.toLocaleString("en-US")} there</span>` : ""}${t ? `<span>Kickoff ${esc(t.short)} ${esc(t.tz)}</span>` : ""}</p>`;
    const all = old.filter(shotOf).map(l => ({ side: l.side, x: l.x, y: l.y, on: l.goal || /on target|penalty - saved/i.test(l.type), goal: l.goal, label: l.goal ? `${lastName(l.who || "Goal")} ${l.minute}` : `${l.minute} ${l.who}, ${l.type.toLowerCase()}` }));
    const shown = all.filter(s => which === "all" || s.goal || which === "on" && s.on), card = el.querySelector(".scPitch");
    card.hidden = pre || !all.length;
    for (const b of card.querySelectorAll("[data-which]")) b.setAttribute("aria-pressed", String(b.dataset.which === which));
    card.querySelector("[data-which=all]").textContent = `All ${all.length} shots`;
    card.querySelector("[data-pitch]").innerHTML = V.pitch(...(card.clientWidth && card.clientWidth < 560 ? [430, 300] : [740, 440]), night, T, "scp", shown, `Shot map: ${data.home.name} attack right, ${data.away.name} attack left`);
    card.querySelector(".scLegend").innerHTML = `<span><i style="background:${esc(hc)}"></i>${esc(data.home.name)}, attacking right</span><span><i style="background:${esc(ac)}"></i>${esc(data.away.name)}, attacking left</span><span><i class="on"></i>On target</span><span><i class="off"></i>Off target or blocked</span><span><i class="ball"></i>Goal</span>`;
    const clock = l => { const c = l.at ? opts.time(l.at) : null, [, hm, ap] = c ? c.display.match(/^(\S+)\s*([AP]M)?/) || [] : []; return `<div class="scClock">${hm ? esc(hm) : "—"}<small>${esc([ap, c?.tz].filter(Boolean).join(" "))}${l.minute ? ` · ${esc(l.minute)}` : ""}</small></div>`; };
    const mark = t => /red/i.test(t) ? `<i class="scCard red"></i>` : /yellow/i.test(t) ? `<i class="scCard"></i>` : "";
    const key = old.filter(l => KEY.test(l.type) && !NOT_BIG.test(l.type) && !/kickoff/i.test(l.type));
    el.querySelector(".scKey").hidden = !key.length;
    el.querySelector("[data-key]").innerHTML = key.map(l => { const tm = T[l.side];
      if (l.goal && tm) { const body = l.text.replace(/^Goal!\s+[^.]*\.\s*/, ""); return `<div class="scGoal" style="background:${esc(tm.c)};color:${V.ink(tm.c)}">${clock(l)}<div><h3>Goal · ${esc(tm.abbr)} <span>${score.get(l.id)}</span></h3><p>${esc(body)}</p></div></div>`; }
      const head = /halftime|first half ends/i.test(l.type) ? `Half time · ${score.get(l.id)}` : /start 2nd|second half begins/i.test(l.type) ? "Second half" : /end regular|full time|match ends/i.test(l.type) ? `Full time · ${score.get(l.id)}` : `${l.type}${tm ? ` · ${tm.abbr}` : ""}`;
      return `<div class="scMoment">${clock(l)}<div><b>${mark(l.type)}${esc(head)}</b>${/card|var/i.test(l.type) ? `<p>${esc(l.text)}</p>` : ""}</div></div>`; }).join("");
    const stats = el.querySelector(".scMirror");
    stats.hidden = !data.stats.length;
    stats.querySelector("[data-stats]").innerHTML = `<div class="scRow head"><span></span><b>${esc(data.home.name)}</b><span></span><b>${esc(data.away.name)}</b><span></span></div>` + data.stats.map(([n, a, h]) => { const x = parseFloat(h) || 0, y = parseFloat(a) || 0, m = Math.max(x + y, 1); return `<div class="scRow"><b>${esc(h)}</b><span class="scBar l"><i style="width:${x / m * 100}%;background:${esc(hc)}"></i></span><span class="scLabel">${n}</span><span class="scBar"><i style="width:${y / m * 100}%;background:${esc(ac)}"></i></span><b>${esc(a)}</b></div>`; }).join("");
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
        else if (b.dataset.which) { which = b.dataset.which; redraw(); }
        else if ("again" in b.dataset) refresh();
      });
      el.addEventListener("input", e => { if (e.target.type === "search") { find = e.target.value; el.querySelector("[data-rows]").innerHTML = rows(); } });
    }
    // The drawing has a night and a day version, so it follows the dark mode switch.
    if (!watch && typeof MutationObserver !== "undefined") { let dark = root.Skyview?.night(); watch = new MutationObserver(() => { const now = root.Skyview?.night(); if (now !== dark) { dark = now; if (open() && data) draw(); } }); watch.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] }); }
    const key = `${code}/summary?event=${id}`;
    if (key !== at) { at = key; data = null; newest = null; find = ""; show = "all"; which = "all"; el.innerHTML = `<p class="empty" role="status">Loading the match from ESPN…</p>`; }
    else if (data) draw();
    return refresh();
  }
  root.SoccerPage = { mount, refresh, read, isShot };
  if (typeof module !== "undefined") module.exports = root.SoccerPage;
})(globalThis);
