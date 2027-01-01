/* Jumbotron feed: decides which plays are big and what their headline says. The play list (buildRowHtml in template.html)
   asks Jumbo.of() for each row when the Tape look is on. Routine plays get nothing and stay one tight row; key plays get a
   headline (tier 2); scores that change a game take over the feed (tier 3). Everything is read from fields the page already
   has, so nothing here guesses a stat. Also runs in Node for sim/tests/jumbo.test.mjs. */
(root => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const secs = clk => { const m = /^(?:(\d+):)?(\d+)(?:\.\d+)?$/.exec(String(clk || "").trim()); return m ? (+m[1] || 0) * 60 + +m[2] : NaN; };
  const ord = n => ["", "1st", "2nd", "3rd", "4th"][n] || "";
  // Yards ESPN's sentence gives the play: the last "for N yards" before any penalty note.
  const yards = tx => {
    const s = String(tx || "").split(/PENALTY/i)[0], all = [...s.matchAll(/for (-?\d+) yards?|for (no gain)/gi)], m = all[all.length - 1];
    return m ? (m[2] ? 0 : +m[1]) : /incomplete/i.test(s) ? 0 : null;
  };
  // Who scored: the side whose score went up since the play before.
  const scorer = (p, prev, game) => {
    const a = p.as - (prev ? prev.as : 0), h = p.hs - (prev ? prev.hs : 0);
    return a > 0 && a >= h ? { team: game.away, pts: a } : h > 0 ? { team: game.home, pts: h } : null;
  };

  function football(p, prev, game) {
    const tx = String(p.tx || ""), k = String(p.k || "").toLowerCase(), s = p.at && p.at.s, yd = yards(tx), noPlay = /no play/i.test(tx);
    const got = scorer(p, prev, game), other = t => t && game.away.abbr === t ? game.home : game.away;
    if (p.sc && got && got.pts >= 6 && /touchdown/i.test(tx + k)) {
      let sub = "";
      const pass = /([A-Z][\w.'-]+(?: [A-Z][\w'-]+)?) pass .*? to ([A-Z][\w.'-]+(?: [A-Z][\w'-]+)?) for (\d+) yards?, TOUCHDOWN/.exec(tx);
      const run = /([A-Z][\w.'-]+(?: [A-Z][\w'-]+)?) (?:[\w ]+? )?for (\d+) yards?, TOUCHDOWN/.exec(tx.split(/RECOVERED|INTERCEPTED/).pop());
      const kind = /fumble/.test(k) ? "fumble return" : /interception/.test(k) ? "interception return" : /kickoff/.test(k) ? "kickoff return" : /punt/.test(k) ? "punt return" : /block/.test(k) ? "blocked kick return" : "";
      if (kind && run) sub = `${run[1]} · ${run[2]}-yard ${kind}`;
      else if (pass && !kind) sub = `${pass[2]} · ${pass[3]}-yard catch from ${pass[1]}`;
      else if (run && !kind) sub = `${run[1]} · ${run[2]}-yard run`;
      else sub = [p.player, String(p.k || "").replace(/\s*touchdown\s*/i, "").trim()].filter(Boolean).join(" · ");
      return { tier: 3, head: "Touchdown", sub, team: got.team, pts: got.pts, field: 1 };
    }
    if (p.sc && got && /safety/i.test(tx + k)) return { tier: 3, head: "Safety", sub: "", team: got.team, pts: got.pts };
    if (noPlay) {
      const pi = /PENALTY on [^,]*, (Defensive Pass Interference), (\d+) yards/i.exec(tx);
      return pi && +pi[2] >= 15 ? { tier: 2, head: "Pass interference", sub: `${pi[2]} yards`, tone: "good", num: "+" + pi[2] } : null;
    }
    if (/interception/.test(k) || /INTERCEPTED/.test(tx)) { const m = /INTERCEPTED by ([A-Z][\w.'-]+(?: [A-Z][\w'-]+)?)/.exec(tx); return { tier: 2, head: "Intercepted", sub: m ? "by " + m[1] : "", tone: "bad", team: other(p.tm) }; }
    if (/fumble recovery \(opponent\)/.test(k)) { const m = /RECOVERED by [A-Z]{2,4}-([A-Z][\w.'-]+(?: [A-Z][\w'-]+)?)/.exec(tx); return { tier: 2, head: "Fumble lost", sub: m ? "recovered by " + m[1] : "", tone: "bad", team: other(p.tm) }; }
    if (/field goal/.test(k)) {
      const m = /(\d+) yard field goal/i.exec(tx), n = m ? m[1] + " yards" : "";
      if (/good/.test(k) && got) return { tier: 2, head: "Field goal", sub: n, tone: "good", team: got.team, num: "+3" };
      if (/miss|block/.test(k)) return { tier: 2, head: /block/.test(k) ? "Field goal blocked" : "Field goal missed", sub: n, tone: "bad" };
    }
    const down = s && s.down, togo = s && s.togo, dd = down && togo ? `${ord(down)} & ${togo}` : "";
    const num = yd == null ? "" : (yd > 0 ? "+" : yd < 0 ? "−" : "") + Math.abs(yd);
    if (/sack/.test(k)) return { tier: 2, head: down >= 3 && dd ? `Sack on ${dd}` : "Sack", sub: "", tone: "bad", num };
    const scrimmage = p.cat === "pass" || p.cat === "rush";
    if (scrimmage && down === 4 && yd != null && togo) return yd >= togo ? { tier: 2, head: `${dd} converted`, sub: "", tone: "good", num } : { tier: 2, head: `Stopped on ${dd}`, sub: "", tone: "bad", num };
    if (scrimmage && down === 3 && togo >= 10 && yd >= togo) return { tier: 2, head: `${dd} converted`, sub: "", tone: "good", num };
    if (scrimmage && yd >= 25) return { tier: 2, head: `${yd}-yard ${p.cat === "pass" ? "pass" : "run"}`, sub: "", tone: "good", num };
    if ((p.cat === "kickoff" || p.cat === "punt") && yd >= 40) return { tier: 2, head: `${yd}-yard return`, sub: "", tone: "good", num };
    return null;
  }

  function hockey(p, prev, game) {
    const got = scorer(p, prev, game);
    if (!(p.sc && got)) return null;
    const lead = p.as === p.hs ? "Ties it" : (prev && prev.as === prev.hs) ? "Go-ahead goal" : "";
    return { tier: 3, head: "Goal", sub: [p.player, lead].filter(Boolean).join(" · "), team: got.team, pts: got.pts };
  }

  function basketball(p, prev, game, league) {
    const got = scorer(p, prev, game);
    if (!(p.sc && got)) return null;
    const last = league === "cbb" || league === "wcbb" ? 2 : 4, late = p.q >= last, t = secs(p.clk), clutch = late && t <= 120;
    const was = prev ? Math.sign(prev.hs - prev.as) : 0, now = Math.sign(p.hs - p.as);
    const shot = got.pts >= 3 ? "three" : got.pts === 1 ? "free throw" : /dunk/i.test(p.tx) ? "dunk" : "basket";
    if (clutch && now !== 0 && now !== was) return { tier: 3, head: `Go-ahead ${shot}`, sub: p.player || "", team: got.team, pts: got.pts };
    if (clutch && now === 0) return { tier: 2, head: "Ties the game", sub: "", tone: "good", team: got.team, num: "+" + got.pts };
    if (late && now !== 0 && now !== was) return { tier: 2, head: "Takes the lead", sub: "", tone: "good", team: got.team, num: "+" + got.pts };
    if (/dunk/i.test(p.tx)) return { tier: 2, head: "Dunk", sub: "", tone: "good", team: got.team, num: "+" + got.pts };
    return null;
  }

  // A team color the slab can sit on: dark or dull colors are lifted so the slab still stands off the night page.
  function paint(color) {
    const m = /^#([0-9a-f]{6})$/i.exec(color || ""); if (!m) return { bg: "#3a4a72", ink: "#fff" };
    let [r, g, b] = [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16) / 255);
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn; let l = (mx + mn) / 2;
    if (l < .3) {
      const s = d < .04 ? 0 : Math.max(.6, d / (1 - Math.abs(2 * l - 1))), h = !d ? 0 : (mx === r ? ((g - b) / d + 6) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4) / 6;
      l = s ? .34 : .3;
      const q = l < .5 ? l * (1 + s) : l + s - l * s, p = 2 * l - q, f = t => { t = (t + 1) % 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < .5 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; };
      [r, g, b] = s ? [f(h + 1 / 3), f(h), f(h - 1 / 3)] : [l * .85, l * .92, l * 1.15];
    }
    const lin = v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4, L = .2126 * lin(r) + .7152 * lin(g) + .0722 * lin(b);
    return { bg: `rgb(${[r, g, b].map(v => Math.round(v * 255)).join(" ")})`, ink: L > .18 ? "#0a0500" : "#fff" };
  }

  /* The Skycam strip for a football score: a tilted field, home end zone on the left, with the play's path.
     ESPN's line counts from the home team's goal line. */
  function field(p, big, game) {
    const s = p.at && p.at.s; if (!s || !Number.isFinite(s.line)) return "";
    const end = big.team === game.home ? 105 : -5, hx = /^#[0-9a-f]{6}$/i;
    const X = (y, v) => { const t = (10 + y) / 120; return 60 - 60 * v + (280 + 120 * v) * t; }, Y = v => 64 + 150 * v, v = .58;
    let o = `<svg viewBox="0 0 400 224" role="img" aria-label="Field view of the scoring play, from the ${Math.round(Math.min(s.line, 100 - s.line))}-yard line to the end zone"><polygon points="60,64 340,64 400,214 0,214" fill="#17603a"/>`;
    for (let a = 0; a < 100; a += 20) o += `<polygon points="${X(a, 0)},64 ${X(a + 10, 0)},64 ${X(a + 10, 1)},214 ${X(a, 1)},214" fill="#14532d"/>`;
    o += `<polygon points="${X(-10, 0)},64 ${X(0, 0)},64 ${X(0, 1)},214 ${X(-10, 1)},214" fill="${hx.test(game.home.color) ? game.home.color : "#3a4a72"}"/><polygon points="${X(100, 0)},64 ${X(110, 0)},64 ${X(110, 1)},214 ${X(100, 1)},214" fill="${hx.test(game.away.color) ? game.away.color : "#3a4a72"}"/>`;
    for (let y = 0; y <= 100; y += 10) o += `<line x1="${X(y, 0)}" y1="64" x2="${X(y, 1)}" y2="214" stroke="#fff" stroke-opacity="${y % 50 === 0 ? .75 : .35}" stroke-width="${y % 100 === 0 ? 2.5 : 1.2}"/>`;
    for (const y of [-10, 110]) { const x = X(y, .5), yy = Y(.5); o += `<path d="M${x} ${yy} v-26 M${x - 9} ${yy - 26} h18 M${x - 9} ${yy - 26} v-22 M${x + 9} ${yy - 26} v-22" stroke="#ffd23f" stroke-width="2.5" fill="none" stroke-linecap="round"/>`; }
    const x0 = X(s.line, v), x1 = X(end, v), h = Math.min(70, 14 + Math.abs(x1 - x0) * .32);
    o += `<path d="M${x0} ${Y(v)} Q${(x0 + x1) / 2} ${Y(v) - h} ${x1} ${Y(v)}" fill="none" stroke="#ffd23f" stroke-width="4.5" stroke-linecap="round"/><circle cx="${x0}" cy="${Y(v)}" r="5" fill="#fff"/><ellipse cx="${x1}" cy="${Y(v)}" rx="9" ry="6" fill="#ffd23f" stroke="#0a0500" stroke-width="2"/>`;
    return o + "</svg>";
  }

  function of(p, prev, game, league) {
    if (!p || !game || !game.away || !game.home) return null;
    const lg = String(league || "");
    const big = lg === "nfl" || lg === "cfb" ? football(p, prev, game) : lg === "nhl" ? hockey(p, prev, game) : /^(nba|wnba|cbb|wcbb)$/.test(lg) ? basketball(p, prev, game, lg) : null;
    if (!big) return null;
    if (big.tier === 3) { big.paint = paint(big.team.color); big.cam = big.field ? field(p, big, game) : ""; }
    return big;
  }

  root.Jumbo = { of, yards, paint, esc };
})(typeof window !== "undefined" ? window : globalThis);
