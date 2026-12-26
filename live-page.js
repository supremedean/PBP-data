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
    return {
      items, plays,
      draw(i, w, move) {
        const p = plays[i], n = items[i].dr, drive = { side: p.side, plays: plays.filter((q, j) => items[j]?.dr === n) };
        return Draw.field(w, plays, drive, i, teams, move) + `<div class="smCheer" aria-hidden="true">${move && p.points && p.scored ? Draw.cheer(w, plays, drive, i, teams, () => "") : ""}</div>`;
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
  function rink(w, dots, teams) {
    const h = Math.round(w * 85 / 200), k = w / 200, X = x => (x + 100) * k, Y = y => (42.5 - y) * k, f = v => v.toFixed(1), r = 28 * k;
    let out = `<rect class="ice" x="1" y="1" width="${w - 2}" height="${h - 2}" rx="${f(r)}"/>`;
    for (const x of [-89, 89]) { const cut = Math.sqrt(28 ** 2 - 17 ** 2); out += `<line class="red thin" x1="${f(X(x))}" x2="${f(X(x))}" y1="${f((28 - cut) * k)}" y2="${f(h - (28 - cut) * k)}"/><path class="crease" d="M${f(X(x))} ${f(Y(4))}A${f(6 * k)} ${f(6 * k)} 0 0 ${x > 0 ? 0 : 1} ${f(X(x))} ${f(Y(-4))}Z"/>`; }
    for (const x of [-25, 25]) out += `<line class="blue" x1="${f(X(x))}" x2="${f(X(x))}" y1="1" y2="${h - 1}"/>`;
    out += `<line class="red" x1="${w / 2}" x2="${w / 2}" y1="1" y2="${h - 1}"/><circle class="blue thin" cx="${w / 2}" cy="${h / 2}" r="${f(15 * k)}"/>`;
    for (const x of [-69, 69]) for (const y of [-22, 22]) out += `<circle class="red thin" cx="${f(X(x))}" cy="${f(Y(y))}" r="${f(15 * k)}"/><circle class="spot" cx="${f(X(x))}" cy="${f(Y(y))}" r="${f(1.4 * k + 1)}"/>`;
    out += `<rect class="boards" x="1" y="1" width="${w - 2}" height="${h - 2}" rx="${f(r)}"/>`;
    const dot = Math.max(3.2, w * .008);
    for (const d of dots) out += `<circle class="puck${d.goal ? " goalIn" : ""}${d.now ? " now" : ""}" fill="${color(teams[d.side])}" cx="${f(X(d.x))}" cy="${f(Y(d.y))}" r="${f(d.now ? dot * 1.7 : d.goal ? dot * 1.4 : dot)}"/>`;
    return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Rink with ${dots.length} shots this period.">${out}</svg>`;
  }
  function hockey(game, teams) {
    const items = game.plays.filter(p => p.k && !SKIP.test(p.k)), side = p => p.tm === teams[1].abbr ? 1 : 0, ok = p => p.at && Math.abs(p.at.x) <= 100 && Math.abs(p.at.y) <= 43;
    if (!items.length) return null;
    const shots = i => items.slice(0, i + 1).filter(p => p.q === items[i].q && /^(shot|goal)$/i.test(p.k));
    return {
      items, rink: true,
      draw: (i, w) => rink(w, [...shots(i).filter(p => p !== items[i] && ok(p)).map(p => ({ ...p.at, side: side(p), goal: p.sc })), ...(ok(items[i]) && items[i].tm ? [{ ...items[i].at, side: side(items[i]), goal: items[i].sc, now: true }] : [])], teams),
      head: i => ({ title: "<b>Shots on goal this period</b>", stats: [1, 0].map(s => [teams[s].abbr, String(shots(i).filter(p => side(p) === s).length)]), key: [1, 0].map(s => `<span><i class="lcDot" style="background:${color(teams[s])}"></i>${esc(teams[s].abbr)}</span>`).join("") + "<span>Big dot: last play</span>" }),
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
    return `<div class="lcWin"><span>Fair to win, ESPN</span>${badge(teams[lead])}${odds.html((lead ? away : home) / 100)}<span class="lcOther">${esc(teams[1 - lead].abbr)} ${odds.text((lead ? home : away) / 100)}</span><div class="lcBar" role="img" aria-label="${esc(teams[1].abbr)} ${say(away)}, ${esc(teams[0].abbr)} ${say(home)}, from ESPN"><i style="width:${away}%;background:${color(teams[1])}"></i><i style="width:${home}%;background:${color(teams[0])}"></i></div></div>`;
  }
  function paint(host, model, i, { game, teams, win, time }, move) {
    const p = model.items[i], head = model.head(i), last = i === model.items.length - 1, where = model.where(i), w = Math.floor(host.clientWidth - 2 * parseFloat(getComputedStyle(host).paddingLeft));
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
  return { update, redraw, football, basketball, hockey, footballPlay, hoopPlay };
})();

// Live player lines on NBA and NFL game pages. ESPN passes on DraftKings' live odds; the NFL lines come without prices.
var LiveProps = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const SHOW = {
    nba: [["PTS", "Points"], ["REB", "Rebounds"], ["AST", "Assists"], ["3PM", "Threes"], ["PRA", "Pts + reb + ast"]],
    nfl: [["PASSY", "Passing yards"], ["RUSHY", "Rushing yards"], ["RECY", "Receiving yards"], ["REC", "Receptions"], ["CMP", "Completions"], ["PASSTD", "Passing TDs"]],
  };
  const FEW = 6, EVERY = 60000;
  let now = null, chosen = {}, all = false;
  const price = v => v == null ? "—" : (v < 0 ? "−" : "+") + Math.abs(v);
  const soFar = (line, stat) => !line ? null : stat === "PRA" ? ["PTS", "REB", "AST"].every(k => k in line) ? line.PTS + line.REB + line.AST : null : line[stat] ?? null;
  // One stat's rows, biggest line first. `names` is {id: {name, team}} and `box` is {team: {name: stats}}.
  const rows = (lines, stat, names, box) => Object.values(lines).filter(l => l.stat === stat && l.line != null && names[l.id]).map(l => ({ ...l, ...names[l.id], has: soFar(box?.[names[l.id].team]?.[names[l.id].name], stat) })).sort((a, b) => b.line - a.line || a.name.localeCompare(b.name));
  function html(x, league, box, time) {
    const tabs = SHOW[league].filter(([k]) => rows(x.lines, k, x.names, box).length), stat = tabs.some(([k]) => k === chosen[league]) ? chosen[league] : tabs[0]?.[0];
    if (!stat) return "";
    const list = rows(x.lines, stat, x.names, box), priced = list.some(l => l.over != null), cut = all ? list : list.slice(0, FEW);
    return `<div class="lcHead"><h2>Live player lines</h2></div><div class="lpTabs" role="group" aria-label="Stat">${tabs.map(([k, t]) => `<button type="button" data-lp="${k}" aria-pressed="${k === stat}">${t}</button>`).join("")}</div>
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
