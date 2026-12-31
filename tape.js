/* The Tape: a game laid out on the real clock. Every tick is a play at the second it happened, stops are shaded, and the
   yellow playhead can be dragged or stepped. It is drawn only when the Tape look is on (see TAPE in template.html), into #tapeBox.
   A live game grows to the right as plays arrive and the playhead stays on the latest play until the reader moves it. */
(() => {
  const STOP = 90, keep = new Map();
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dur = s => s == null ? "" : s < 60 ? s + "s" : Math.floor(s / 60) + ":" + String(Math.round(s % 60)).padStart(2, "0");
  // A team's color, lifted when it is too dark to read on the night background.
  const lite = c => {
    const m = /^#([0-9a-f]{6})$/i.exec(c || ""); if (!m) return "#8fa3d6";
    const [r, g, b] = [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16) / 255), mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
    if (l >= .5) return c;
    if (d < .04) return "#c9d2ea";
    const h = (mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60, sat = Math.max(.62, d / (1 - Math.abs(2 * l - 1)));
    return `hsl(${Math.round(h)} ${Math.round(Math.min(1, sat) * 100)}% 62%)`;
  };
  const clockHm = ms => new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }).format(ms).replace(/ (AM|PM)/, "");
  const periodName = (lg, q) => lg === "nhl" ? (q > 3 ? "OT" : "P" + q) : lg === "soccer" ? (q > 2 ? "ET" : q === 1 ? "1st" : "2nd") : lg === "cbb" ? (q > 2 ? "OT" : q === 1 ? "1st" : "2nd") : q > 4 ? "OT" : "Q" + q;
  const fieldPos = (p, g) => { const m = /^(?:([A-Z]{2,4}) )?(\d{1,2})$/.exec(p.yl || ""); if (!m) return null; const n = +m[2]; return !m[1] ? 50 : m[1] === g.home.abbr ? 100 - n : n; };

  function draw(o) {
    const { box, game, plays, win, league, live, focus } = o, a = game.away, h = game.home, ca = lite(a.color), ch = lite(h.color);
    const wp = new Map((win || []).map(w => [w.id, w.home]));
    const P = plays.filter(p => p.fc && Number.isFinite(p.fc.ms) && !p.reversedClock).slice().sort((x, y) => x.fc.ms - y.fc.ms || x.idx - y.idx);
    if (P.length < 8) { box.hidden = true; box.innerHTML = ""; return; }
    const key = league + game.id; let st = keep.get(key); if (!st) keep.set(key, st = { zoom: "all", sel: null, follow: true });
    if (st.drag) return;
    P.forEach((p, k) => { p._k = k; p._gap = k ? Math.round((p.fc.ms - P[k - 1].fc.ms) / 1000) : null; });
    const qs = [...new Set(P.map(p => p.q))].filter(q => q != null).sort((x, y) => x - y);
    if (st.zoom !== "all" && !qs.includes(+st.zoom)) st.zoom = "all";
    const inQ = st.zoom === "all" ? P : P.filter(p => p.q === +st.zoom), r0 = inQ[0].fc.ms, r1 = inQ.at(-1).fc.ms || r0 + 1;
    const pad = Math.max(20000, (r1 - r0) * .012), T0 = r0 - pad, T1 = r1 + pad, X = ms => (ms - T0) / (T1 - T0) * 100;
    const vis = P.filter(p => p.fc.ms >= T0 && p.fc.ms <= T1);
    let selI = st.follow && live ? P.length - 1 : Math.max(0, P.findIndex(p => p.id === st.sel));
    if (!st.sel && !live) selI = 0;
    if (!vis.includes(P[selI])) selI = (live ? vis.at(-1) : vis[0])._k;
    const gaps = P.filter(p => p._gap != null).map(p => p._gap).sort((x, y) => x - y), stops = P.filter(p => p._gap >= STOP);
    const med = gaps[Math.floor(gaps.length / 2)] ?? 0, stopSec = stops.reduce((s, p) => s + p._gap, 0), longest = stops.reduce((m, p) => !m || p._gap > m._gap ? p : m, null);
    const realMin = Math.round((P.at(-1).fc.ms - P[0].fc.ms) / 60000);
    const wpts = vis.filter(p => wp.has(p.id)).map(p => [X(p.fc.ms) * 10, (1 - wp.get(p.id)) * 90]), hasWin = wpts.length > 7;
    const wline = wpts.map((p, k) => (k ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(""), warea = hasWin ? wline + `L${wpts.at(-1)[0].toFixed(1)} 45L${wpts[0][0].toFixed(1)} 45Z` : "";
    const span = T1 - T0, narrow = (box.clientWidth || innerWidth) < 560, step = (span > 90 * 60000 ? 15 : span > 40 * 60000 ? 10 : span > 12 * 60000 ? 5 : 1) * (narrow ? 2 : 1), lab = [];
    for (let t = Math.ceil(T0 / (step * 60000)) * step * 60000; t < T1; t += step * 60000) lab.push(t);
    const football = league === "nfl" || league === "cfb";
    const turf = () => {
      const drives = (game.drives || []).map((d, i) => ({ d, i, ps: P.filter(p => p.dr === i + 1 || p.dr === d.n) })).filter(x => x.ps.length);
      if (!football || drives.length < 2) return "";
      const W = 1000, rowH = 18, H = drives.length * rowH + 26, FX = y => 50 + y / 100 * (W - 100);
      let s = `<details class="tpDrives"${st.drives ? " open" : ""}><summary>Drives on the field</summary><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Drive chart"><rect width="${W}" height="${H}" rx="10" fill="#0c3b2b"/><rect width="50" height="${H}" fill="${ca}" opacity=".85"/><rect x="${W - 50}" width="50" height="${H}" fill="${ch}" opacity=".85"/>`;
      for (let y = 10; y < 100; y += 10) s += `<path d="M${FX(y)} 0V${H}" stroke="#fff" stroke-opacity="${y === 50 ? .5 : .16}"/><text x="${FX(y)}" y="${H - 6}" text-anchor="middle" fill="#fff" fill-opacity=".6" font-size="11">${y <= 50 ? y : 100 - y}</text>`;
      drives.forEach(({ d, ps }, row) => {
        const pos = ps.map(p => fieldPos(p, game)).filter(v => v != null); if (!pos.length) return;
        const home = d.tm === h.abbr, td = /^TD|TOUCHDOWN/i.test(d.res || ""), x0 = FX(pos[0]), x1 = FX(td ? (home ? 0 : 100) : pos.at(-1)), y = 4 + row * rowH, sc = td || /^FG$|FIELD GOAL$/i.test(d.res || "");
        s += `<g class="tpDrive" data-k="${ps[0]._k}" tabindex="0" role="button" aria-label="${esc(d.tm)} drive, ${esc(d.res || "")}"><title>${esc(d.tm)}: ${esc(d.desc || "")}, ${esc(d.res || "")}</title><rect x="${Math.min(x0, x1)}" y="${y}" width="${Math.max(6, Math.abs(x1 - x0))}" height="${rowH - 6}" rx="3" fill="${home ? ch : ca}"/>${sc ? `<circle cx="${x1}" cy="${y + (rowH - 6) / 2}" r="5.5" fill="#ffd23f" stroke="#070c1a" stroke-width="2"/>` : ""}</g>`;
      });
      return s + `</svg><p>${esc(a.abbr)} drives run left to right, ${esc(h.abbr)} right to left. A yellow dot is a score. Tap a drive to move the tape to it.</p></details>`;
    };
    box.hidden = false;
    box.innerHTML = `<div class="tpHead"><div><h2>The Tape</h2><p>${live ? "Live. The tape grows as plays arrive." : "The whole game on the real clock."} Every tick is a play at the second it happened. Drag across it, or use the arrow keys.</p></div>
      <div class="tpZoom" role="group" aria-label="Zoom"><button type="button" data-z="all" aria-pressed="${st.zoom === "all"}">Full game</button>${qs.map(q => `<button type="button" data-z="${q}" aria-pressed="${st.zoom === String(q)}">${periodName(league, q)}</button>`).join("")}</div></div>
      <div class="tpTrack${hasWin ? "" : " noWin"}" tabindex="0" role="slider" aria-label="Game on the real clock" aria-valuemin="0" aria-valuemax="${P.length - 1}" aria-valuenow="${selI}">
        ${hasWin ? `<svg class="tpWin" viewBox="0 0 1000 90" preserveAspectRatio="none" aria-hidden="true"><defs><clipPath id="tpUp"><rect width="1000" height="45"/></clipPath><clipPath id="tpDn"><rect y="45" width="1000" height="45"/></clipPath></defs><path d="${warea}" fill="${ch}" opacity=".6" clip-path="url(#tpUp)"/><path d="${warea}" fill="${ca}" opacity=".6" clip-path="url(#tpDn)"/><path d="M0 45H1000" stroke="#fff" stroke-opacity=".25" stroke-dasharray="3 5" vector-effect="non-scaling-stroke"/><path d="${wline}" fill="none" stroke="#fff" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>
        <span class="tpWl t" style="color:${ch}">${esc(h.abbr)} win chance</span><span class="tpWl b" style="color:${ca}">${esc(a.abbr)} win chance</span>` : ""}
        <div class="tpLane">${stops.filter(p => p.fc.ms >= T0 && P[p._k - 1].fc.ms <= T1).map(p => { const l = X(P[p._k - 1].fc.ms), w = X(p.fc.ms) - l; return `<i class="tpStop" style="left:${l.toFixed(3)}%;width:${w.toFixed(3)}%">${w > 2.4 ? `<u>${dur(p._gap)}</u>` : ""}</i>`; }).join("")}
          ${qs.slice(1).map(q => { const t = P.find(p => p.q === q).fc.ms; return t > T0 && t < T1 ? `<i class="tpQ" style="left:${X(t).toFixed(3)}%"><u>${periodName(league, q)}</u></i>` : ""; }).join("")}
          ${vis.map(p => `<i class="tpTick${p.sc ? " sc" : ""}" style="left:${X(p.fc.ms).toFixed(3)}%;background:${p.tm === h.abbr ? ch : p.tm === a.abbr ? ca : "#8fa3d6"}"></i>`).join("")}</div>
        <div class="tpAxis">${lab.map(t => `<span style="left:${X(t).toFixed(3)}%">${clockHm(t)}</span>`).join("")}</div>
        <div class="tpPlayhead"></div>
      </div>
      <div class="tpRead"></div>
      <div class="tpPace"><div><b>${realMin} min</b><small>${live ? "Start to now, real time" : "Start to finish, real time"}</small></div><div><b>${med}s</b><small>Typical gap between plays</small></div><div><b>${stops.length}</b><small>Stops of ${STOP} seconds or more</small></div><div><b>${dur(stopSec) || "0s"}</b><small>Total time inside those stops</small></div>${longest ? `<div><b>${dur(longest._gap)}</b><small>Longest stop, ending ${esc(longest.fc.display)}</small></div>` : ""}</div>${turf()}`;
    const track = box.querySelector(".tpTrack"), head = box.querySelector(".tpPlayhead"), out = box.querySelector(".tpRead");
    function pick(k, byUser) {
      selI = Math.max(vis[0]._k, Math.min(vis.at(-1)._k, k)); const p = P[selI], home = p.tm === h.abbr, c = home ? ch : p.tm === a.abbr ? ca : "#8fa3d6", pos = football ? fieldPos(p, game) : null;
      if (byUser) { st.sel = p.id; st.follow = selI === P.length - 1; }
      head.style.left = X(p.fc.ms) + "%"; track.setAttribute("aria-valuenow", selI); track.setAttribute("aria-valuetext", p.fc.display + " " + p.fc.tz);
      const [hms, ap] = p.fc.display.split(" "), w = wp.get(p.id);
      out.style.setProperty("--c", c);
      out.innerHTML = `<div class="tpTime"><time>${esc(hms)}</time><small>${esc(ap || "")} ${esc(p.fc.tz || "")}</small></div>
        <dl class="tpMeta"><div><dt>Game clock</dt><dd>${esc(periodName(league, p.q))} ${esc(p.clk || "")}</dd></div><div><dt>Since last play</dt><dd class="${p._gap >= STOP ? "st" : ""}">${p._gap == null ? "–" : dur(p._gap)}</dd></div><div><dt>Score</dt><dd>${esc(a.abbr)} ${p.as ?? ""}, ${esc(h.abbr)} ${p.hs ?? ""}</dd></div>${w == null ? "" : `<div><dt>${esc(h.abbr)} win chance</dt><dd>${Math.round(w * 100)}%</dd></div>`}</dl>
        <div class="tpPlay">${p.tm ? `<b style="background:${c}">${esc(p.tm)}</b>` : ""}<p>${p.dd ? `<span>${esc(p.dd)}${p.yl ? " at " + esc(p.yl) : ""}</span> ` : ""}${esc(p.tx || "")}</p></div>
        ${pos == null ? "" : `<div class="tpField" aria-hidden="true"><i style="left:${pos}%;background:${c}"></i><span>${esc(a.abbr)}</span><span>${esc(h.abbr)}</span></div>`}
        <div class="tpBtns"><button type="button" data-s="-1" aria-label="Previous play">◀</button><button type="button" data-s="1" aria-label="Next play">▶</button><button type="button" data-copy>Copy time</button><button type="button" data-show>Show in plays</button></div>`;
      out.querySelectorAll("[data-s]").forEach(b => b.onclick = () => pick(selI + +b.dataset.s, true));
      out.querySelector("[data-copy]").onclick = e => { const b = e.currentTarget, t = p.fc.display + " " + (p.fc.tz || ""); (navigator.clipboard ? navigator.clipboard.writeText(t.trim()) : Promise.reject()).then(() => { b.textContent = "Copied"; }).catch(() => { b.textContent = t; }); };
      out.querySelector("[data-show]").onclick = () => focus(p.id);
      document.querySelectorAll(".logPlay.tapeOn").forEach(e => e.classList.remove("tapeOn"));
      document.getElementById("play-row-" + p.id)?.classList.add("tapeOn");
    }
    const at = e => { const r = track.getBoundingClientRect(), ms = T0 + (e.clientX - r.left) / r.width * (T1 - T0); let best = vis[0]; for (const p of vis) if (Math.abs(p.fc.ms - ms) < Math.abs(best.fc.ms - ms)) best = p; return best._k; };
    track.onpointerdown = e => { st.drag = true; track.setPointerCapture(e.pointerId); pick(at(e), true); };
    track.onpointermove = e => { if (st.drag) pick(at(e), true); };
    track.onpointerup = track.onpointercancel = () => { st.drag = false; };
    track.onkeydown = e => { const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0; if (d) { pick(selI + d, true); e.preventDefault(); } };
    box.querySelectorAll("[data-z]").forEach(b => b.onclick = () => { st.zoom = b.dataset.z; draw(o); });
    box.querySelectorAll(".tpDrive").forEach(g => { g.onclick = () => { st.zoom = "all"; st.sel = P[+g.dataset.k].id; st.follow = false; st.drives = true; draw(o); box.scrollIntoView({ block: "start", behavior: "smooth" }); }; g.onkeydown = e => { if (e.key === "Enter") g.onclick(); }; });
    const dt = box.querySelector(".tpDrives"); if (dt) dt.ontoggle = () => { st.drives = dt.open; };
    box._pick = id => { const p = P.find(x => x.id === id); if (!p) return; if (!vis.includes(p)) { st.zoom = "all"; st.sel = id; st.follow = false; draw(o); } else pick(p._k, true); };
    pick(selI, false);
  }
  window.Tape = { draw };
})();
