// The live card on game pages: the field, court or rink drawn like the simulator's, with the last play and the win chance under it.
// It shows only what ESPN reports. Nothing here is simulated.
var LiveCard = (() => {
  const Draw = typeof module === "undefined" ? SimPage : require("./sim-page.js");
  // An older sim-page.js can still be in the visitor's cache just after an update. The page then goes without the card.
  if (!Draw.KINDS) return null;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const { RUN, PASS, SACK, PUNT, FIELD_GOAL, KICKOFF, PENALTY, COMPLETE, INCOMPLETE, INTERCEPTED, FUMBLE_LOST, GOOD, TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY } = Draw.KINDS;
  const color = t => /^#[0-9a-f]{6}$/i.test(t.color || "") ? t.color : "#53667e";
  const badge = t => `<i class="smBadge" style="background:${color(t)}">${esc(t.abbr)}</i>`;
  const ordinal = n => ["", "1st", "2nd", "3rd", "4th"][n] || "";
  // "MadeFreeThrow" and "Pass Reception" both become plain words.
  const label = k => { const t = String(k || "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/\s+/g, " ").trim(); if (/default shot/i.test(t)) return "Shot"; if (/^no foul$/i.test(t)) return "Foul"; return t && t[0].toUpperCase() + t.slice(1).toLowerCase(); };
  const SKIP = /time ?out|^end\b|period (start|end)|two.minute|coin toss|substitution|stoppage|challenge|game start|start of/i;

  // ---------- football ----------
  // ESPN counts yards from the home team's goal line. The field counts them to the end zone the offense is going for.
  const toGoal = (side, line) => side ? line : 100 - line;
  function footballPlay(p, i, sideOf) {
    const s = p.at?.s || {}, e = p.at?.e || {}, k = p.k || "", side = sideOf(s.team) ?? sideOf(e.team) ?? 0, y = Number.isFinite(s.line) ? toGoal(side, s.line) : 50;
    const kind = /kickoff/i.test(k) ? KICKOFF : /punt/i.test(k) ? PUNT : /field goal/i.test(k) ? FIELD_GOAL : /sack/i.test(k) ? SACK : /pass|interception/i.test(k) ? PASS : /rush|fumble/i.test(k) ? RUN : PENALTY;
    const lost = kind <= SACK && !/interception/i.test(k) && /opponent/i.test(k), own = kind <= SACK && !/interception/i.test(k);
    const result = /interception/i.test(k) ? INTERCEPTED : lost ? FUMBLE_LOST : kind === FIELD_GOAL ? /good/i.test(k) && !/no good/i.test(k) ? GOOD : 0 : kind === PASS ? /incompletion/i.test(k) ? INCOMPLETE : COMPLETE : 0;
    const scored = !p.sc ? 0 : /safety/i.test(k) ? SAFETY : kind === FIELD_GOAL && result === GOOD ? THREE : /touchdown/i.test(k) ? own && !lost ? TOUCHDOWN : DEFENSIVE_TOUCHDOWN : 0;
    const gain = own && Number.isFinite(e.line) && Number.isFinite(s.line) ? y - toGoal(side, e.line) : 0;
    return { i, side, kind, y, gain, down: s.down > 0 ? s.down : 0, togo: s.togo || 0, result, scored, who: -1, to: scored === DEFENSIVE_TOUCHDOWN && kind !== KICKOFF || scored === SAFETY ? 1 - side : side };
  }
  function football(game, teams) {
    const sideOf = id => id && id === String(teams[0].id) ? 0 : id && id === String(teams[1].id) ? 1 : null, raw = game.plays.filter(p => p.at);
    const items = raw.filter(p => !SKIP.test(p.k || "")), plays = items.map((p, i) => footballPlay(p, i, sideOf));
    if (!items.length) return null;
    items.forEach((p, i) => { const before = items[i - 1]; plays[i].points = p.sc ? Math.max(0, p.hs + p.as - (before ? before.hs + before.as : 0)) : 0; });
    // What comes next: the down after the last play, which a timeout or a break can still change.
    const tail = raw.slice(raw.indexOf(items.at(-1))).findLast(p => p.at.e?.down > 0)?.at.e, last = items.at(-1), kicked = plays.at(-1).kind === KICKOFF;
    if (tail && !last.sc) {
      const club = teams.findIndex(t => t.abbr === last.tm), side = kicked && club >= 0 ? club : sideOf(tail.team);
      if (side != null) { const y = toGoal(side, tail.line); plays.push({ i: plays.length, side, kind: RUN, y, gain: 0, down: tail.down, togo: kicked ? Math.min(10, y) : tail.togo }); }
    }
    // Turnovers that didn't score. On downs: a fourth down run or pass after which the other side has the ball.
    plays.forEach((p, i) => { const next = plays[i + 1];
      p.turn = p.scored ? "" : p.result === INTERCEPTED && p.kind === PASS ? "int" : p.result === FUMBLE_LOST ? "fumble" : p.down === 4 && (p.kind === RUN || p.kind === PASS || p.kind === SACK) && next && next.kind !== KICKOFF && next.side !== p.side ? "downs" : ""; });
    return {
      items, plays,
      draw(i, w, move) {
        const p = plays[i], n = items[i].dr, drive = { side: p.side, plays: plays.filter((q, j) => items[j]?.dr === n) };
        return Draw.field(w, plays, drive, i, teams, move) + `<div class="smCheer" aria-hidden="true">${move && p.points && p.scored ? Draw.cheer(w, plays, drive, i, teams, () => "") : move && p.turn && Draw.turnover && !(typeof WORK !== "undefined" && WORK) ? Draw.turnover(w, plays, i, teams, p.turn) : ""}</div>`;
      },
      head(i) {
        const p = plays[i], next = plays[i + 1], live = next && next.down && next.kind !== KICKOFF && !p.scored, mine = game.drives?.find(d => d.n === items[i].dr), team = live ? teams[next.side] : teams[p.side];
        const spot = live && (next.y === 50 ? "Midfield" : (next.y > 50 ? team : teams[1 - next.side]).abbr + " " + (next.y > 50 ? 100 - next.y : next.y));
        const same = live ? items[i + 1] ? items[i + 1].dr === items[i].dr : team.abbr === items[i].tm : true;
        const stats = live ? [["Down", `${ordinal(next.down)} & ${next.togo >= next.y ? "Goal" : next.togo}`], ["Ball on", spot]] : [["Next", p.scored ? "Kickoff" : "Waiting"]];
        stats.push(["This drive", same ? mine?.desc || "Just started" : "Just started"]);
        return { title: `${badge(team)}<b>${esc(live ? team.name || team.abbr : p.scored ? "Score" : team.name || team.abbr)}</b><span>${live ? "ball" : ""}</span>`, stats };
      },
      where: i => [items[i].dd, items[i].yl && "at " + items[i].yl].filter(Boolean).join(" "),
    };
  }

  // ---------- basketball ----------
  function hoopPlay(p, i, teams) {
    const side = p.tm === teams[1].abbr ? 1 : 0, c = p.at || {}, real = Number.isFinite(c.x) && Math.abs(c.x) <= 60 && Math.abs(c.y) <= 95, shot = p.shot && (real || /free ?throw/i.test(p.k || ""));
    const kind = !shot ? /turnover/i.test(p.k || "") ? "TOV" : "" : /free ?throw/i.test(p.k || "") ? "FT" : p.sc ? "MAKE" : "MISS";
    // ESPN measures a shot from the rim: feet across the floor (25 is the rim) and feet out.
    return kind && { i, side, quarter: p.q, kind, n: p.worth || 2, who: 0, points: p.sc ? Number(p.scoreValue) || p.worth || 0 : 0, score: [p.hs, p.as], spot: kind === "FT" || !real ? null : [Math.min(90, Math.max(1, c.y + 5.25)), Math.min(49, Math.max(1, c.x))] };
  }
  function basketball(game, teams, college) {
    const items = game.plays.filter(p => p.k && !SKIP.test(p.k)), plays = [], at = [];
    for (const p of items) { const q = hoopPlay(p, plays.length, teams); if (q) plays.push(q); at.push(plays.length - 1); }
    if (!plays.length || at.at(-1) < 0) return null;
    return {
      items,
      moves: i => at[i] >= 0 && at[i] !== at[i - 1],
      draw: (i, w, move) => Draw.court(w, plays, Math.max(0, at[i]), teams, move, college),
      head(i) {
        const now = plays.slice(0, Math.max(0, at[i]) + 1).filter(q => q.quarter === items[i].q), made = side => { const s = now.filter(q => q.side === side && (q.kind === "MAKE" || q.kind === "MISS")); return `${s.filter(q => q.kind === "MAKE").length} of ${s.length}`; };
        return { title: `<b>Shots this ${college ? items[i].q > 2 ? "overtime" : "half" : items[i].q > 4 ? "overtime" : "quarter"}</b>`, stats: [[teams[1].abbr, made(1)], [teams[0].abbr, made(0)]], key: `<span><i class="lcDot"></i>Made</span><span><i class="lcX">×</i>Missed</span>` };
      },
      where: () => "",
    };
  }

  // ---------- hockey ----------
  // Drawn like the court: the home club's colors on the border and at center ice, its name at both ends, and a puck
  // that travels to the net on the last shot. Spots are ESPN's feet from center ice, so the ends swap with the periods.
  const inkOn = hex => { const [r, g, b] = [1, 3, 5].map(i => (parseInt(hex.slice(i, i + 2), 16) / 255) ** 2.2); return .2126 * r + .7152 * g + .0722 * b > .22 ? "#17262b" : "#fff"; };
  // The same shots on the Skycam rink (skycam.js), main site only. ESPN's y runs up the page, the rink's runs down.
  const Sky = typeof Skycam !== "undefined" ? Skycam : null;
  function skyRink(w, dots, teams, move) {
    // On a phone the dots are drawn half again as big, so they can be read.
    const V = Sky.view("hk", w), { pts, disc } = Sky, size = Math.min(1.2, Math.max(.8, w / 900)), big = w < 560 ? 1.5 : 1;
    let over = "", top = "";
    for (const d of dots) over += `<path class="skPuck${d.goal ? " goalIn" : ""}${d.now ? " now" : ""}" fill="${d.c || color(teams[d.side])}" d="${disc(V, d.x, -d.y, (d.now ? 2.6 : d.goal ? 2.3 : 1.8) * big)}"/>`;
    const last = dots.find(d => d.now && d.shot);
    if (last) {
      const x = last.x, y = -last.y, nx = x < 0 ? -89 : 89, end = last.goal ? [nx + (nx > 0 ? 1.5 : -1.5), 0] : [x + (nx - x) * .86, y * .14], route = pts(V, [[x, y], end]), q = V.P(end[0], end[1]), s = q[2] * size;
      const puck = `<ellipse class="skShadow" cy="${(2 * s).toFixed(1)}" rx="${(7.5 * s).toFixed(1)}" ry="${(4 * s).toFixed(1)}"/><ellipse class="rubber" rx="${(7 * s).toFixed(1)}" ry="${(3.8 * s).toFixed(1)}"/>`;
      top += `<path class="skFlight" d="${route}"/>` + (move ? `<g class="skBall go" style="--t:${move}ms;offset-path:path('${route}')">${puck}</g>` : `<g transform="translate(${q[0].toFixed(1)} ${q[1].toFixed(1)})">${puck}</g>`);
      if (last.goal) { const g = V.P(nx + (nx > 0 ? -9 : 9), 0, 7); top += `<g class="gain" transform="translate(${Math.min(w - 32, Math.max(32, g[0])).toFixed(1)} ${g[1].toFixed(1)})"><rect x="-28" y="-11" width="56" height="22" rx="4"/><text text-anchor="middle" dominant-baseline="central">GOAL</text></g>`; }
    }
    return Sky.stage(V, teams, `Rink. ${teams[1].abbr} at ${teams[0].abbr}. ${dots.filter(d => d.shot).length} shots this period.`, over, top);
  }
  function rink(w, dots, teams, move = 0) {
    if (Sky && Sky.on()) return skyRink(w, dots, teams, move);
    const h = Math.round(w * 85 / 200), k = w / 200, X = x => (x + 100) * k, Y = y => (42.5 - y) * k, f = v => v.toFixed(1), r = 28 * k;
    const home = color(teams[0]), pad = Math.min(30, Math.max(12, w * .042));
    let out = `<rect class="ice" x="1" y="1" width="${w - 2}" height="${h - 2}" rx="${f(r)}"/>`;
    // Resurfacer bands, as the court has floor planks and the field has mowing stripes.
    for (let x = -72; x < 72; x += 24) out += `<rect class="iceBand" x="${f(X(x))}" y="1.5" width="${f(12 * k)}" height="${h - 3}"/>`;
    for (const x of [-89, 89]) {
      const cut = Math.sqrt(28 ** 2 - 17 ** 2), out1 = x > 0 ? 1 : -1;
      out += `<line class="red thin" x1="${f(X(x))}" x2="${f(X(x))}" y1="${f((28 - cut) * k)}" y2="${f(h - (28 - cut) * k)}"/><path class="crease" d="M${f(X(x))} ${f(Y(4))}A${f(6 * k)} ${f(6 * k)} 0 0 ${x > 0 ? 0 : 1} ${f(X(x))} ${f(Y(-4))}Z"/>`;
      out += `<rect class="net" x="${f(Math.min(X(x), X(x + out1 * 3.6)))}" y="${f(Y(3))}" width="${f(3.6 * k)}" height="${f(6 * k)}" rx="${f(k)}"/>`;
    }
    for (const x of [-25, 25]) out += `<line class="blue" x1="${f(X(x))}" x2="${f(X(x))}" y1="1" y2="${h - 1}"/>`;
    out += `<line class="red" x1="${w / 2}" x2="${w / 2}" y1="1" y2="${h - 1}"/>`;
    for (const x of [-69, 69]) for (const y of [-22, 22]) out += `<circle class="red thin" cx="${f(X(x))}" cy="${f(Y(y))}" r="${f(15 * k)}"/><circle class="spot" cx="${f(X(x))}" cy="${f(Y(y))}" r="${f(1.4 * k + 1)}"/>`;
    for (const x of [-20, 20]) for (const y of [-22, 22]) out += `<circle class="spot" cx="${f(X(x))}" cy="${f(Y(y))}" r="${f(1.2 * k + 1)}"/>`;
    out += `<circle fill="${home}" cx="${w / 2}" cy="${h / 2}" r="${f(15 * k)}"/><circle class="mark" cx="${w / 2}" cy="${h / 2}" r="${f(12.5 * k)}"/><text class="hub" text-anchor="middle" dominant-baseline="central" x="${w / 2}" y="${h / 2}" style="font-size:${f(9 * k)}px;fill:${inkOn(home)}">${esc(teams[0].abbr)}</text><rect class="dim" width="${w}" height="${h}" rx="${f(r)}"/>`;
    const dot = Math.max(3.6, w * .0085);
    for (const d of dots) out += `<circle class="puck${d.goal ? " goalIn" : ""}${d.now ? " now" : ""}" fill="${d.c || color(teams[d.side])}" cx="${f(X(d.x))}" cy="${f(Y(d.y))}" r="${f(d.now ? dot * 1.5 : d.goal ? dot * 1.35 : dot)}"/>`;
    const last = dots.find(d => d.now && d.shot);
    if (last) {
      const x = X(last.x), y = Y(last.y), nx = X(last.x < 0 ? -89 : 89), ny = Y(0), end = last.goal ? [nx, ny] : [x + (nx - x) * .86, y + (ny - y) * .86], route = `M${f(x)} ${f(y)}L${f(end[0])} ${f(end[1])}`;
      const puck = `<ellipse class="rubber" rx="${f(dot * 1.15)}" ry="${f(dot * .8)}"/>`;
      out += `<path class="flight" d="${route}"/>` + (move ? `<g class="fbBall go" style="--t:${move}ms;offset-path:path('${route}')">${puck}</g>` : `<g class="fbBall" transform="translate(${f(end[0])} ${f(end[1])})">${puck}</g>`);
      if (last.goal) out += `<g class="gain" transform="translate(${f(Math.min(w - 32, Math.max(32, nx + (last.x < 0 ? 34 : -34))))} ${f(ny - 22)})"><rect x="-28" y="-11" width="56" height="22" rx="4"/><text text-anchor="middle" dominant-baseline="central">GOAL</text></g>`;
    }
    // The border, with the home club's name behind each goal.
    const full = String(teams[0].name || teams[0].abbr), nick = full.match(/(Maple Leafs|Blue Jackets|Red Wings|Golden Knights|\S+)$/)?.[0] || full, city = full.slice(0, -nick.length).trim() || nick;
    const end = (word, x, turn) => `<text class="apron" text-anchor="middle" dominant-baseline="central" transform="translate(${f(x)} ${f(h / 2)}) rotate(${turn})" style="font-size:${f(Math.min(pad * .62, h * 1.25 / Math.max(8, word.length)))}px;fill:${inkOn(home)}">${esc(word.toUpperCase())}</text>`;
    const inner = `<g transform="translate(${f(pad)} ${f(pad * .55)}) scale(${((w - 2 * pad) / w).toFixed(4)} ${((h - 1.1 * pad) / h).toFixed(4)})">${out}<rect class="boards" x="1" y="1" width="${w - 2}" height="${h - 2}" rx="${f(r)}"/></g>`;
    const shots = dots.filter(d => d.shot).length;
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Rink. ${esc(teams[1].abbr)} at ${esc(teams[0].abbr)}. ${shots} shots this period."><rect fill="${home}" width="${w}" height="${h}" rx="8"/>${inner}${end(nick, pad / 2, -90)}${end(city, w - pad / 2, 90)}</svg>`;
  }
  // Drawn over the rink when the last play is a goal: the lamp lights, confetti in the scorer's color, and a banner with the score.
  function goalCheer(p, teams, side) {
    const team = teams[side], club = color(team);
    const bits = Array.from({ length: 30 }, (_, k) => { const a = k * 2.4, far = 60 + k * 41 % 130; return `<i class="puckBit b${k % 3}" style="--x:${(Math.cos(a) * far).toFixed(0)}px;--y:${(Math.sin(a) * far * .5).toFixed(0)}px;--r:${k * 97 % 540}deg"></i>`; }).join("");
    const score = Number.isFinite(p.hs) && Number.isFinite(p.as) ? ` · ${teams[1].abbr} ${p.as}, ${teams[0].abbr} ${p.hs}` : "";
    return `<i class="smLamp" style="--club:${club}"></i><span style="--club:${club}">${bits}</span><div class="smBanner smGoal" style="--club:${club};--ink:${inkOn(club)}"><b>Goal!</b><span>${esc(team.abbr + score)}</span></div>`;
  }
  function hockey(game, teams) {
    const items = game.plays.filter(p => p.k && !SKIP.test(p.k)), side = p => p.tm === teams[1].abbr ? 1 : 0, ok = p => p.at && Math.abs(p.at.x) <= 100 && Math.abs(p.at.y) <= 43, isShot = p => /^(shot|goal)$/i.test(p.k);
    if (!items.length) return null;
    const shots = i => items.slice(0, i + 1).filter(p => p.q === items[i].q && isShot(p));
    // Two clubs in nearly the same color (two reds, two blues) can't be told apart, so the away side's dots turn dark.
    const far = (a, b) => Math.hypot(...[1, 3, 5].map(k => parseInt(a.slice(k, k + 2), 16) - parseInt(b.slice(k, k + 2), 16))), alike = far(color(teams[0]), color(teams[1])) < 110, shade = s => s && alike ? "#101a2c" : color(teams[s]);
    const dot = (p, now) => ({ ...p.at, side: side(p), goal: p.sc, shot: isShot(p), now, c: shade(side(p)) });
    return {
      items, rink: true,
      draw: (i, w, move) => rink(w, [...shots(i).filter(p => p !== items[i] && ok(p)).map(p => dot(p)), ...(ok(items[i]) && items[i].tm ? [dot(items[i], true)] : [])], teams, move)
        + `<div class="smCheer" aria-hidden="true">${move && items[i].sc && items[i].tm && /goal/i.test(items[i].k) && !(typeof WORK !== "undefined" && WORK) ? goalCheer(items[i], teams, side(items[i])) : ""}</div>`,
      head: i => ({ title: "<b>Shots on goal this period</b>", stats: [1, 0].map(s => [teams[s].abbr, String(shots(i).filter(p => side(p) === s).length)]), key: [1, 0].map(s => `<span><i class="lcDot" style="background:${shade(s)}"></i>${esc(teams[s].abbr)}</span>`).join("") + "<span>Ringed: goal</span><span>Big dot: last play</span>" }),
      where: () => "",
    };
  }

  // ---------- card ----------
  let shown = null, timer = null, lastArgs = null;
  const STEP = 1900, MOVE = 1000;
  function winHtml(game, teams, win, id) {
    const w = win?.findLast(x => x.id === id) || win?.at(-1);
    if (!w) return "";
    const home = Math.round(w.home * 1000) / 10, tie = Math.round((w.tie || 0) * 1000) / 10, away = Math.round((100 - home - tie) * 10) / 10, lead = home >= away ? 0 : 1, say = v => v.toFixed(1) + "%", odds = typeof Odds === "undefined" ? require("./odds.js") : Odds;
    // Past 99% or under 1% a price means nothing ("-99900"), so only the chance is shown.
    const far = p => p > .99 || p < .01, big = p => far(p) ? `<span class="price"><b>${odds.pct(p).replace("<", "&lt;").replace(">", "&gt;")}</b></span>` : odds.html(p), small = p => far(p) ? odds.pct(p).replace("<", "&lt;") : odds.text(p);
    return `<div class="lcWin"><span>Fair to win, ESPN</span>${badge(teams[lead])}${big((lead ? away : home) / 100)}<span class="lcOther">${esc(teams[1 - lead].abbr)} ${small((lead ? home : away) / 100)}</span><div class="lcBar" role="img" aria-label="${esc(teams[1].abbr)} ${say(away)}, ${esc(teams[0].abbr)} ${say(home)}, from ESPN"><i style="width:${away}%;background:${color(teams[1])}"></i><i style="width:${home}%;background:${color(teams[0])}"></i></div></div>`;
  }
  function paint(host, model, i, { game, teams, win, time }, move) {
    const p = model.items[i], head = model.head(i), last = i === model.items.length - 1, where = model.where(i), w = Math.min(document.body.hasAttribute("data-work") ? Infinity : 900, Math.floor(host.clientWidth - 2 * parseFloat(getComputedStyle(host).paddingLeft)));
    if (w < 100) return;
    const mark = JSON.stringify([p.id, p.tx, head, w, win?.at(-1)?.home, last]);
    if (!move && host.dataset.mark === mark) return;
    host.dataset.mark = mark;
    host.innerHTML = `<div class="lcHead"><h2>${head.title}</h2><dl>${head.stats.map(([a, b]) => `<div><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join("")}</dl></div>
      <div class="smReplay lcDraw${model.rink ? " lcRink" : ""}"><div class="smField" data-live="field">${model.draw(i, w, move)}</div></div>${head.key ? `<p class="lcKey">${head.key}</p>` : ""}
      <div class="lcPlay"><div class="lcTop"><b>${esc(label(p.k) || "Play")}</b><i>${last ? "Last play" : "Catching up"}</i><time ${p.wc ? `datetime="${esc(p.wc)}"` : ""}>${esc(time(p))}</time></div><p>${esc(p.tx.trim())}</p>${where ? `<small>${esc(where)}</small>` : ""}${winHtml(game, teams, win, p.id)}</div>`;
    if (host.querySelector(".smCheer")?.firstChild) setTimeout(() => host.querySelector(".smCheer")?.replaceChildren(), 3200);
  }
  // Draws the card for a live game. When new plays have come in since the last look, it runs through them one by one.
  function update(host, args) {
    const { game, league, live } = args, teams = [game.home, game.away];
    const model = !live ? null : league === "nfl" || league === "cfb" ? football(game, teams) : league === "nba" || league === "cbb" ? basketball(game, teams, league === "cbb") : league === "nhl" ? hockey(game, teams) : null;
    host.hidden = !model;
    if (!model) { clearTimeout(timer); timer = shown = lastArgs = null; host.innerHTML = ""; delete host.dataset.mark; return; }
    lastArgs = { ...args, host };
    const key = league + game.id, end = model.items.length - 1, still = matchMedia("(prefers-reduced-motion:reduce)").matches, all = { ...args, teams };
    const before = shown?.key === key ? model.items.findIndex(p => p.id === shown.id) : -1, first = shown?.key !== key;
    if (!first && before === end || still || document.hidden) { clearTimeout(timer); timer = null; shown = { key, id: model.items[end].id }; paint(host, model, end, all, 0); return; }
    const running = !!timer;
    clearTimeout(timer);
    let i = first || before < 0 ? end : Math.max(before + 1, end - 5);
    const step = () => {
      timer = null;
      if (host.hidden || !host.isConnected) return;
      shown = { key, id: model.items[i].id };
      paint(host, model, i, all, !model.moves || model.moves(i) ? MOVE : 0);
      if (i++ < end) timer = setTimeout(step, STEP);
    };
    // The page can redraw while plays are still running. Keep the pace instead of rushing on.
    if (running && !first) timer = setTimeout(step, STEP); else step();
  }
  const redraw = () => { if (lastArgs && !timer) update(lastArgs.host, lastArgs); };
  if (typeof addEventListener === "function") addEventListener("resize", redraw);
  return { update, redraw, football, basketball, hockey, footballPlay, hoopPlay, winHtml };
})();

// Live player lines on NBA and NFL game pages. ESPN passes on DraftKings' live odds; the NFL lines come without prices.
var LiveProps = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const Names = typeof Odds === "undefined" ? require("./odds.js").NAMES : Odds.NAMES;
  const SHOW = {
    nba: ["PTS", "REB", "AST", "3PM", "PRA"],
    nfl: ["PASSY", "RUSHY", "RECY", "REC", "CMP", "PASSTD"],
  };
  const FEW = 6, EVERY = 60000;
  let now = null, chosen = {}, all = false;
  const price = v => v == null ? "—" : (v < 0 ? "−" : "+") + Math.abs(v);
  const soFar = (line, stat) => !line ? null : stat === "PRA" ? ["PTS", "REB", "AST"].every(k => k in line) ? line.PTS + line.REB + line.AST : null : line[stat] ?? null;
  // One stat's rows, biggest line first. `names` is {id: {name, team}} and `box` is {team: {name: stats}}.
  const rows = (lines, stat, names, box) => Object.values(lines).filter(l => l.stat === stat && l.line != null && names[l.id]).map(l => ({ ...l, ...names[l.id], has: soFar(box?.[names[l.id].team]?.[names[l.id].name], stat) })).sort((a, b) => b.line - a.line || a.name.localeCompare(b.name));
  function html(x, league, box, time) {
    const tabs = SHOW[league].filter(k => rows(x.lines, k, x.names, box).length), stat = tabs.includes(chosen[league]) ? chosen[league] : tabs[0];
    if (!stat) return "";
    const list = rows(x.lines, stat, x.names, box), priced = list.some(l => l.over != null), cut = all ? list : list.slice(0, FEW);
    return `<div class="lcHead"><h2>Live player lines</h2></div><div class="lpTabs" role="group" aria-label="Stat">${tabs.map(k => `<button type="button" data-lp="${k}" aria-pressed="${k === stat}">${esc(Names[k])}</button>`).join("")}</div>
    <table class="lpTable"><thead><tr><th scope="col">Player</th><th scope="col">So far</th><th scope="col">Line</th>${priced ? `<th scope="col">Over</th><th scope="col">Under</th>` : ""}</tr></thead><tbody>${cut.map(l => `<tr><th scope="row">${esc(l.name)}<small>${esc(l.team)}${l.open != null && l.open !== l.line ? ` · opened ${l.open}` : ""}</small></th><td>${l.has ?? "—"}</td><td><b>${l.line}</b></td>${priced ? `<td>${price(l.over)}</td><td>${price(l.under)}</td>` : ""}</tr>`).join("")}</tbody></table>
    ${list.length > FEW ? `<button type="button" class="lpMore" data-lp-all aria-expanded="${all}">${all ? "Show fewer" : `Show all ${list.length}`}</button>` : ""}
    <p class="lcKey">DraftKings through ESPN, checked ${esc(time(x.at))}. ${priced ? "" : "ESPN gives no NFL prices. "}These run a minute or two behind the sportsbook, so check there before you bet.</p>`;
  }
  // `get` loads {lines, names} for the game. It is asked at most once a minute.
  function update(host, { id, league, live, box, get, time }) {
    const key = league + id;
    if (!live || !SHOW[league]) { now = null; host.hidden = true; host.innerHTML = ""; return; }
    if (now?.key !== key) { now = { key, asked: 0 }; all = false; host.hidden = true; host.innerHTML = ""; }
    const x = now;
    x.draw = () => { const out = x.lines && html(x, league, x.box, time); host.hidden = !out; if (out && host.dataset.mark !== out) { host.dataset.mark = out; host.innerHTML = out; } if (!out) delete host.dataset.mark; };
    x.box = box || x.box;
    host.onclick = e => { const b = e.target.closest("button"); if (!b) return; if ("lpAll" in b.dataset) all = !all; else if (b.dataset.lp) { chosen[league] = b.dataset.lp; all = false; } x.draw(); host.querySelector(b.dataset.lp ? `[data-lp="${b.dataset.lp}"]` : "[data-lp-all]")?.focus({ preventScroll: true }); };
    x.draw();
    if (Date.now() - x.asked < EVERY) return;
    x.asked = Date.now();
    // Odds come down during breaks. An empty answer clears the table instead of leaving old lines up.
    get(x.names).then(({ lines, names }) => { if (now === x) { x.lines = lines; x.names = names; x.at = Date.now(); x.draw(); } }).catch(() => { if (now === x && x.at && Date.now() - x.at > 5 * EVERY) { x.lines = null; x.draw(); } });
  }
  return { update, rows, html };
})();
if (typeof module !== "undefined") module.exports = Object.assign({ LiveProps }, LiveCard);
