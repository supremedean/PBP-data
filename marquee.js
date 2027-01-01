/* The Marquee: the top of the Scores home page while games are on. The hottest live game gets a stage (score, momentum,
   the lead through the game, the latest plays) and the other live games sit under it as cards, hottest first.
   Part of the Tape look only (see TAPE in template.html); it draws into #nightLive, inside #night, which is dark in both modes.

   Momentum is recent scoring that fades over a few minutes of real time. Hockey adds shots; football adds turnovers and
   swings in ESPN's win chance. Heat blends how close the game is, how late it is and how strong the momentum is.
   Both are reading aids for picking which game to look at, not model numbers. */
(() => {
  const SP = {
    nba: { per: 720, n: 4, pl: "Q", tau: 200, scale: 9, close: 15, runMin: 7 },
    cbb: { per: 1200, n: 2, pl: "H", tau: 200, scale: 9, close: 14, runMin: 7 },
    nhl: { per: 1200, n: 3, pl: "P", tau: 420, scale: 6, close: 3, up: true, runMin: 2 },
    cfb: { per: 900, n: 4, pl: "Q", tau: 540, scale: 9, close: 17, runMin: 10 },
    nfl: { per: 900, n: 4, pl: "Q", tau: 540, scale: 9, close: 17, runMin: 10 }
  };
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const football = lg => lg === "nfl" || lg === "cfb", hoops = lg => lg === "nba" || lg === "cbb";

  // ---- team colors that read on the night background and can be told apart ----
  const hex = c => /^#?[0-9a-f]{6}$/i.test(c || "") ? "#" + c.replace("#", "") : null;
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const lum = h => { const c = rgb(h).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]; };
  const mix = (h, to, k) => "#" + rgb(h).map((v, i) => Math.round(v + (rgb(to)[i] - v) * k).toString(16).padStart(2, "0")).join("");
  const dist = (a, b) => { const x = rgb(a), y = rgb(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]); };
  const lift = c => { let k = 0; while (k++ < 12 && lum(c) < .13) c = mix(c, "#ffffff", .12); return c; };
  function pair(a, h) {
    let best = null;
    a.forEach((ac, ai) => h.forEach((hc, hi) => {
      const x = lift(ac), y = lift(hc), sc = Math.min(dist(x, y), 170) + (ai ? 0 : 30) + (hi ? 0 : 30);
      if (!best || sc > best[0]) best = [sc, x, y];
    }));
    return [best[1], best[2]];
  }

  // ---- ESPN's game summary, boiled down to the plays the Marquee reads ----
  // One play: [seconds, period, clock in seconds, away score, home score, kind, side, text, home win chance or null, ball]
  // kind: s score, x shot on goal, m missed or blocked shot, t turnover, e end of a period, p anything else.
  function digest(lg, data) {
    if (!SP[lg]) return null;
    const comp = data.header?.competitions?.[0], side = {};
    for (const c of comp?.competitors || []) side[c.homeAway] = { id: String(c.team?.id), ab: c.team?.abbreviation || "", cols: [hex(c.team?.color), hex(c.team?.alternateColor)].filter(Boolean) };
    const a = side.away, h = side.home; if (!a || !h) return null;
    const wp = new Map((data.winprobability || []).map(w => [String(w.playId), w.homeWinPercentage]));
    const ev = [], secs = s => { const p = String(s || "").split(":"); return p.length === 2 ? parseInt(p[0]) * 60 + parseInt(p[1]) : parseInt(p[0]) || 0; };
    const who = id => String(id) === h.id ? 1 : String(id) === a.id ? 0 : -1;
    const add = (p, kind, team, ball) => {
      const t = Date.parse(p.wallclock) / 1000; if (!Number.isFinite(t)) return;
      const w = wp.get(String(p.id));
      const text = String(p.text || "").replace(/^\(\d+:\d+\)\s*/, "").replace(/^(No Huddle-)?(Shotgun )?/, "").replace(/,? clock \d+:\d+.*$/, "").replace(/#\d+ /g, "").trim();
      ev.push([t, p.period?.number || 0, secs(p.clock?.displayValue), Number(p.awayScore || 0), Number(p.homeScore || 0), kind, team, text, w == null ? null : Math.round(w * 100), ball || null]);
    };
    if (football(lg)) {
      const seen = new Set();
      for (const d of [...(data.drives?.previous || []), data.drives?.current]) for (const p of d?.plays || []) {
        if (seen.has(p.id)) continue; seen.add(p.id);
        const pos = who(p.start?.team?.id), kind = p.scoringPlay ? "s" : p.isTurnover ? "t" : /^End/.test(p.type?.text || "") ? "e" : "p";
        add(p, kind, pos, [pos, p.start?.yardsToEndzone ?? null, p.end?.yardsToEndzone ?? null]);
      }
    } else for (const p of data.plays || []) {
      const tt = p.type?.text || "", team = who(p.team?.id);
      if (lg === "nhl") {
        if (tt === "Goal") add(p, "s", team); else if (tt === "Shot") add(p, "x", team); else if (tt === "Missed" || tt === "Blocked") add(p, "m", team);
        else if (tt === "Period End" || tt === "Period Start") add(p, "e", -1); else if (!/^(Face Off|Hit|Stoppage|Giveaway|Takeaway)$/.test(tt)) add(p, "p", team);
      } else if (p.scoringPlay) add(p, "s", team); else if (/^End/.test(tt)) add(p, "e", -1);
    }
    ev.sort((x, y) => x[0] - y[0]);
    let pa = 0, ph = 0;
    const d = ev.map(e => { const v = [e[3] - pa, e[4] - ph]; pa = e[3]; ph = e[4]; return v; });
    return { ev, d, a, h, cols: pair(a.cols.length ? a.cols : ["#8fa3d6"], h.cols.length ? h.cols : ["#c9d2ea"]) };
  }

  // ---- one game right now ----
  function elapsed(lg, p, c) {
    const sp = SP[lg], reg = sp.n * sp.per;
    if (p > sp.n) { const ot = football(lg) ? 600 : 300; return reg + (p - sp.n - 1) * ot + (sp.up ? c : Math.max(0, ot - c)); }
    return (p - 1) * sp.per + (sp.up ? c : sp.per - c);
  }
  function read(lg, m, now) {
    const sp = SP[lg], ev = m.ev, i = ev.length, s = { m: 0, heat: 0, why: [], frac: 0 };
    if (!i) return s;
    const L = ev[i - 1];
    s.frac = clamp(elapsed(lg, L[1], L[2]) / (sp.n * sp.per), 0, 1);
    let mo = 0, ra = 0, rh = 0; const W = lg === "nhl" ? 600 : 300;
    for (let k = i - 1; k >= 0; k--) {
      const e = ev[k], dt = now - e[0]; if (dt > sp.tau * 5) break;
      const dec = Math.exp(-Math.max(0, dt) / sp.tau), d = m.d[k];
      if (lg === "nhl") {
        const w = e[5] === "s" ? 5 : e[5] === "x" ? 1 : e[5] === "m" ? .4 : 0;
        if (e[6] >= 0 && w) mo += (e[6] ? 1 : -1) * w * dec;
        if (dt <= W && (e[5] === "s" || e[5] === "x")) e[6] ? rh++ : e[6] === 0 && ra++;
      } else {
        mo += (d[1] - d[0]) * dec;
        if (dt <= W) { ra += d[0]; rh += d[1]; }
        if (e[5] === "t" && e[6] >= 0) mo += (e[6] ? -1 : 1) * 4 * dec;
        if (football(lg) && e[8] != null && k > 0 && ev[k - 1][8] != null) mo += (e[8] - ev[k - 1][8]) * .3 * dec;
      }
    }
    s.m = Math.tanh(mo / sp.scale); s.ra = ra; s.rh = rh;
    let side = -1, pts = 0;
    for (let k = i - 1; k >= 0; k--) { const d = m.d[k]; if (!d[0] && !d[1]) continue; const sd = d[1] > 0 ? 1 : 0; if (side < 0) side = sd; if (sd !== side) break; pts += d[sd]; }
    if (side >= 0 && pts >= sp.runMin) s.run = (side ? m.h.ab : m.a.ab) + " " + pts + (lg === "nhl" ? " straight goals" : hoops(lg) ? "\u20130 run" : " unanswered");
    for (let k = i - 1; k >= 0; k--) if (ev[k][8] != null) { s.wp = ev[k][8]; break; }
    if (lg === "nhl") { s.sa = 0; s.sh = 0; for (const e of ev) if (e[5] === "s" || e[5] === "x") e[6] ? s.sh++ : e[6] === 0 && s.sa++; }
    if (L[9] && L[5] !== "s" && L[5] !== "e" && L[9][0] >= 0) {
      const turned = L[5] === "t", y = L[9][2] ?? L[9][1];
      if (y != null) s.ball = { pos: turned ? 1 - L[9][0] : L[9][0], yte: turned ? 100 - y : y };
    }
    const diff = Math.abs(L[3] - L[4]), byScore = clamp(1 - diff / sp.close, 0, 1);
    const close = s.wp != null && lg !== "nhl" ? clamp(1 - Math.abs(s.wp - 50) / 50 * 1.15, 0, 1) * .6 + byScore * .4 : clamp(1 - diff / (sp.close + 1), 0, 1);
    s.heat = Math.round(100 * clamp(.42 * close + .38 * close * s.frac + .2 * Math.abs(s.m) + (s.frac > .85 && close > .55 ? .08 : 0), 0, 1));
    if (L[5] === "e") s.heat = Math.round(s.heat * .7); // a game in a break is not the game of the moment
    if (!diff) s.why.push("Tied");
    else if (football(lg) && diff <= 8) s.why.push("One-score game");
    else if (lg === "nhl" && diff === 1) s.why.push("One-goal game");
    else if (hoops(lg) && diff <= 5) s.why.push(diff + "-point game");
    if (L[1] > sp.n) s.why.push("Overtime");
    else if (s.frac >= .75) s.why.push(lg === "nhl" ? "Third period" : lg === "cbb" ? "Late second half" : "Fourth quarter");
    if (s.run) s.why.push(s.run);
    return s;
  }

  // ---- drawing ----
  // The lead through the game. The visitors' lead goes up and the home team's goes down, the way the teams are listed.
  function lead(lg, m, W, H) {
    const sp = SP[lg], ev = m.ev, n = ev.length, mid = H / 2, total = Math.max(sp.n * sp.per, n ? elapsed(lg, ev[n - 1][1], ev[n - 1][2]) : 0);
    let mx = sp.close * .6; for (const e of ev) mx = Math.max(mx, Math.abs(e[3] - e[4]));
    const Y = d => mid - d / mx * (mid - 2);
    let up = "M0," + mid, dn = up, ln = up, px = 0, pd = 0;
    for (const e of ev) {
      const d = e[3] - e[4]; if (d === pd) continue;
      const x = Math.max(px, elapsed(lg, e[1], e[2]) / total * W).toFixed(1);
      up += "H" + x + "V" + Y(Math.max(d, 0)).toFixed(1); dn += "H" + x + "V" + Y(Math.min(d, 0)).toFixed(1); ln += "H" + x + "V" + Y(d).toFixed(1);
      px = +x; pd = d;
    }
    const xe = Math.max(px, n ? elapsed(lg, ev[n - 1][1], ev[n - 1][2]) / total * W : 0);
    up += "H" + xe.toFixed(1) + "V" + mid + "Z"; dn += "H" + xe.toFixed(1) + "V" + mid + "Z"; ln += "H" + xe.toFixed(1);
    let grid = ""; for (let p = 1; p < sp.n; p++) { const x = (p * sp.per / total * W).toFixed(1); grid += `<line class="mqLg" x1="${x}" x2="${x}" y1="0" y2="${H}"/>`; }
    return `<span class="mqLead" style="height:${H}px"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${grid}<line class="mqLz" x1="0" x2="${W}" y1="${mid}" y2="${mid}"/><path class="mqLa" d="${up}"/><path class="mqLh" d="${dn}"/><path class="mqLl" d="${ln}"/></svg><i class="mqDot" style="left:${(xe / W * 100).toFixed(2)}%;top:${(Y(pd) / H * 100).toFixed(2)}%"></i></span>`;
  }
  function meter(r, s) {
    const mag = Math.abs(s.m), home = s.m >= 0, even = mag < .12, name = home ? r.g.home.abbr : r.g.away.abbr;
    return `<span class="mqMo" role="img" aria-label="Momentum: ${even ? "even" : esc(name)}"><span class="mqMoL">Momentum</span><span class="mqMoT"><i class="${home ? "h" : "a"}" style="width:${(mag * 50).toFixed(1)}%"></i><b></b></span><span class="mqMoW${even ? " even" : ""}" style="color:var(--c${home ? "h" : "a"})">${even ? "Even" : (home ? "" : "\u25C0 ") + esc(name) + (home ? " \u25B6" : "")}</span></span>`;
  }
  function strip(r, s) {
    const { lg, g } = r;
    if (football(lg)) {
      if (!s.ball) return `<span class="mqStrip">Between drives</span>`;
      const x = s.ball.pos ? s.ball.yte : 100 - s.ball.yte, t = s.ball.pos ? g.home : g.away;
      return `<span class="mqStrip mqFld" role="img" aria-label="${esc(t.abbr)} ball, ${s.ball.yte} yards from the end zone"><span class="mqBar"><i class="ez a"></i><i class="ez h"></i><i class="ball ${s.ball.pos ? "h" : "a"}" style="left:${clamp(x, 2, 98)}%"></i></span><small>${esc(t.abbr)} ball, ${s.ball.yte} yd from goal${s.ball.yte <= 20 ? " \u00B7 <b>red zone</b>" : ""}</small></span>`;
    }
    if (lg === "nhl") {
      const pip = (n, c) => `<span class="mqPips ${c}">${"<i></i>".repeat(Math.min(n, 12))}</span>`;
      return `<span class="mqStrip mqSh"><small>Shots last 10 min</small><span class="mqShRow">${pip(s.ra, "a")}<b>${s.ra}\u2013${s.rh}</b>${pip(s.rh, "h")}</span><small>Game ${s.sa}\u2013${s.sh}</small></span>`;
    }
    return `<span class="mqStrip mqL5"><small>Last 5 min</small><span class="mqL5Bar" role="img" aria-label="${esc(g.away.abbr)} ${s.ra}, ${esc(g.home.abbr)} ${s.rh}"><i class="a" style="flex:${s.ra + .3}">${s.ra}</i><i class="h" style="flex:${s.rh + .3}">${s.rh}</i></span></span>`;
  }
  const heat = h => `<span class="mqHeat" role="img" aria-label="Heat ${h} of 100"><em>Heat</em><b>${h}</b><span>${[20, 40, 60, 80, 95].map(v => `<i class="${h >= v ? "on" : ""}"></i>`).join("")}</span></span>`;
  const teamRow = (t, k) => `<span class="mqRow"><i style="color:var(--c${k})"></i><span>${esc(t.name || t.abbr)}</span><strong>${esc(String(t.score ?? ""))}</strong></span>`;
  const vars = r => r.mq ? `--ca:${r.mq.cols[0]};--ch:${r.mq.cols[1]}` : `--ca:${hex(r.g.away.color) ? lift(hex(r.g.away.color)) : "#8fa3d6"};--ch:${hex(r.g.home.color) ? lift(hex(r.g.home.color)) : "#c9d2ea"}`;
  const label = r => `${r.g.away.name || r.g.away.abbr} ${r.g.away.score ?? ""}, ${r.g.home.name || r.g.home.abbr} ${r.g.home.score ?? ""}, ${r.status}`;

  function hero(r, i, time) {
    const { g, lg, mq, s } = r;
    const side = k => { const t = g[k]; return `<span class="mqT ${k === "home" ? "h" : "a"}"><span class="mqN"><b>${esc(t.abbr)}</b><span>${esc(t.name || "")}${t.record ? ` <small>${esc(t.record)}</small>` : ""}</span></span><strong>${esc(String(t.score ?? ""))}</strong></span>`; };
    const wp = s.wp != null && lg !== "nhl" ? (s.wp >= 50 ? g.home.abbr + " " + s.wp : g.away.abbr + " " + (100 - s.wp)) + "%" : "";
    const plays = mq.ev.filter(e => e[7] && e[5] !== "x" && e[5] !== "m").slice(-3).reverse().map(e => `<span class="mqPlay${e[5] === "s" ? " sc" : ""}"><time>${esc(time(e[0] * 1000))}</time><span>${esc(e[7])}</span></span>`).join("");
    return `<button type="button" class="mqHero" data-mq="${i}" style="${vars(r)};--tilt:${(s.m * 50 + 50).toFixed(0)}%" aria-label="Game of the moment: ${esc(label(r))}. Open game">
<span class="mqWhy"><span class="mqLive">Live</span><b>Game of the moment</b>${s.why.map(w => `<span class="mqChip">${esc(w)}</span>`).join("")}</span>
<span class="mqScore">${side("away")}<span class="mqMid"><small>${esc(r.league)}</small><b>${esc(r.status)}</b></span>${side("home")}</span>
${meter(r, s)}
<span class="mqChart"><small>${esc(g.away.abbr)} ahead</small>${lead(lg, mq, 600, 110)}<small>${esc(g.home.abbr)} ahead</small></span>
<span class="mqFoot">${strip(r, s)}${wp ? `<span class="mqWp"><small>Win chance</small><b>${esc(wp)}</b></span>` : ""}${heat(s.heat)}</span>
${plays ? `<span class="mqPlays">${plays}</span>` : ""}</button>`;
  }
  function card(r, i) {
    const { g, lg, mq, s } = r;
    return `<button type="button" class="mqCard" data-mq="${i}" style="${vars(r)}" aria-label="${esc(label(r))}"><span class="mqTop"><small>${esc(r.league)}</small><b>${esc(r.status)}</b>${s?.run ? `<span class="mqChip run">${esc(s.run)}</span>` : ""}</span>${teamRow(g.away, "a")}${teamRow(g.home, "h")}${mq && s ? lead(lg, mq, 300, 40) + meter(r, s) : ""}</button>`;
  }

  let heroKey = "", heroAt = 0, known = 0, showAll = false;
  const CAP = 8;
  /* rows: the live games, each {lg, g, league, status, mq}. mq is digest()'s answer for that game, or nothing yet.
     open(row) opens a game. time(ms) writes a time of day the way the rest of the page does. */
  function draw(box, rows, open, time) {
    if (!box) return;
    if (!rows.length) { box.innerHTML = ""; box.hidden = true; return; }
    const now = Date.now() / 1000;
    for (const r of rows) r.s = r.mq?.ev.length ? read(r.lg, r.mq, now) : null;
    // NFL and College Football Playoff games (r.first) always lead. Heat only orders games within that group and within the rest.
    const list = rows.slice().sort((x, y) => !!y.first - !!x.first || (y.s?.heat ?? -1) - (x.s?.heat ?? -1));
    // The stage changes hands only when another game is clearly hotter and this one has had a few minutes.
    const key = r => r.lg + r.g.id, top = list.find(r => r.s), cur = list.find(r => key(r) === heroKey && r.s);
    // While games are still arriving there is nothing to hold on to, so the hottest one so far takes it.
    const have = list.filter(r => r.s).length, more = have > known; known = have;
    let star = cur;
    if (top && (!cur || key(top) !== heroKey && (more || !!top.first > !!cur.first || !!top.first === !!cur.first && top.s.heat >= cur.s.heat + 8 && now - heroAt > 240))) { star = top; heroKey = key(top); heroAt = now; }
    const rest = list.filter(r => r !== star), cards = showAll ? rest : rest.slice(0, CAP);
    box.hidden = false;
    box.innerHTML = (star ? hero(star, list.indexOf(star), time) : "") + (rest.length ? `<h2>${star ? "Also live" : "Live now"} <small>${rest.length < 2 ? "" : rest.some(r => r.first) ? "NFL and playoff games first" : rest.some(r => r.s) ? "hottest first" : ""}</small></h2><div class="mqGrid">${cards.map(r => card(r, list.indexOf(r))).join("")}</div>${rest.length > CAP ? `<button type="button" class="nightMore" data-mq-all>${showAll ? "Show fewer live games" : `Show all ${rows.length} live games`}</button>` : ""}` : "");
    box.onclick = e => { if (e.target.closest("[data-mq-all]")) { showAll = !showAll; draw(box, rows, open, time); return; } const r = list[e.target.closest("[data-mq]")?.dataset.mq]; if (r) open(r); };
  }
  window.Marquee = { digest, draw };
})();
