// "Simulate the rest" on a live NFL game's page: reads the score, clock, ball and box score from ESPN's game summary and plays the
// rest of the game many times in the visitor's browser with sim-engine.js. Nothing here is saved or sent anywhere.
// The past-game test of this is sim/backtest/live.py.
var LiveSim = (() => {
  const Engine = typeof module === "undefined" ? typeof SimEngine === "undefined" ? null : SimEngine : require("./sim-engine.js"), Draw = typeof module === "undefined" ? SimPage : require("./sim-page.js"), Prices = typeof module === "undefined" ? Odds : require("./odds.js");
  // An older script can still be in the visitor's cache just after an update. The page then goes without the card.
  if (!Engine?.LIVE || !Draw.boxOf) return null;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const GAMES = 2000, SHOW = ["PASSY", "RUSHY", "RECY", "REC", "CMP", "ATT", "PASSTD", "INT", "RUSH"], FEW = 8, LEAST = .3;
  const sum = l => l.reduce((a, b) => a + b, 0), say = v => v > 0 && v < .01 ? "<1%" : v < 1 && v > .99 ? ">99%" : Math.round(v * 100) + "%";
  const plain = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z ]/g, "").replace(/ (jr|sr|ii|iii|iv|v)$/, "").trim();
  const seconds = t => { const m = /^(\d+):(\d\d)/.exec(t || ""); return m ? m[1] * 60 + +m[2] : /^\d+(\.\d+)?$/.test(t || "") ? Math.floor(t) : null; };
  const minutes = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

  // ---------- reading the game ----------
  const BREAK = /timeout|two-minute|^end |end of|coin toss/i, OUT = /\b(?:pushed|ran) ob\b/i;
  const NAME = String.raw`[A-Z][A-Za-z'’-]*\.\s?[A-Z][A-Za-z'’.-]*(?: (?:St\.? |Van )?[A-Z][A-Za-z'’-]+)?(?: (?:Jr|Sr|II|III|IV)\.?)?`, THREW = new RegExp(`(${NAME}) (?:pass|sacked|spiked|scrambles|kneels)\\b`);
  // The league's play text has its own codes for some clubs.
  const CODES = { ARI: "ARZ", CLE: "CLV", BAL: "BLT", HOU: "HST", LAR: "LA", WSH: "WAS" }, codes = t => `(?:${[t, CODES[t]].filter(Boolean).join("|")})`;
  // Finds a player from "T.Lawrence" among full names, or null if it could be two of them.
  function byShort(short, names) {
    const [first, last] = short.split(/\.\s?/), key = plain(last), hit = names.filter(n => { const w = plain(n).split(" "); return w.slice(1).join(" ") === key && w[0].startsWith(plain(first)); });
    return hit.length === 1 ? hit[0] : null;
  }
  const PARTS = { passing: { PASSY: "YDS", PASSTD: "TD", INT: "INT" }, rushing: { RUSH: "CAR", RUSHY: "YDS", RUSHTD: "TD" }, receiving: { REC: "REC", RECY: "YDS", RECTD: "TD", TGT: "TGTS" } };
  // Every player's numbers so far, by side: [{name: {stat: value}}, ..], home first.
  function boxNow(summary, ids) {
    const out = [{}, {}];
    for (const team of summary.boxscore?.players || []) {
      const side = ids.indexOf(String(team.team?.id));
      if (side >= 0) for (const part of team.statistics || []) if (PARTS[part.name]) for (const a of part.athletes || []) {
        const at = k => a.stats?.[part.labels.indexOf(k)], row = out[side][a.athlete.displayName] ??= {};
        for (const [stat, k] of Object.entries(PARTS[part.name])) row[stat] = parseInt(at(k), 10) || 0;
        if (part.name === "passing") [row.CMP, row.ATT] = String(at("C/ATT") || "0/0").split("/").map(Number);
      }
    }
    return out;
  }
  // The state of the game as sim-engine.js wants it, or {why} when it can't be simulated. Sides are 0 home and 1 away.
  function read(summary, situation) {
    const comp = summary.header?.competitions?.[0], teams = ["home", "away"].map(w => comp?.competitors?.find(c => c.homeAway === w)), ids = teams.map(t => String(t?.id ?? t?.team?.id)), side = id => { const i = ids.indexOf(String(id)); return i < 0 ? null : i; };
    const drives = [...summary.drives?.previous || []], live = summary.drives?.current;
    if (live && !drives.some(d => d.id === live.id)) drives.push(live); else if (live) drives[drives.findIndex(d => d.id === live.id)] = live;
    const plays = drives.flatMap(d => d.plays || []), real = plays.filter(p => !BREAK.test(p.type?.text || "") && !/^END |timeout #?\d* ?by/i.test(p.text || "")), last = real.at(-1), tail = plays.at(-1);
    if (comp?.status?.type?.state === "post" || /end of game/i.test(tail?.type?.text || "")) return { why: "This game is over." };
    if (!last) return { why: "This opens after the first play." };
    let quarter = comp.status?.period || tail.period.number, shown = seconds(comp.status?.displayClock) ?? seconds(tail.clock?.displayValue) ?? 0;
    // ESPN's clock can lag behind its plays.
    if (tail.period.number > quarter || tail.period.number === quarter && seconds(tail.clock?.displayValue) < shown) { quarter = tail.period.number; shown = seconds(tail.clock?.displayValue); }
    const opener = drives.find(d => side(d.team?.id) != null), secondHalf = 1 - (side(opener?.team?.id) ?? 0);
    const score = [last.homeScore, last.awayScore], before = real.at(-2), half = p => p.period.number > 4 ? 2 : p.period.number > 2 ? 1 : 0;
    const state = { score, quarter, clock: quarter === 1 || quarter === 3 ? 900 + shown : shown, secondHalf, down: 0, togo: 0, yl: 0, kick: 0, moving: false, drives: 0 };
    if (shown === 0 && (quarter === 1 || quarter === 3)) state.quarter++;
    // Timeouts from ESPN when it gives them, else counted from the plays of this half.
    const now = half({ period: { number: quarter } }), used = [0, 1].map(s => { const who = codes(teams[s]?.team?.abbreviation), call = new RegExp(`(?:^timeout #(\\d) by ${who}\\b|(?:${[teams[s]?.team?.displayName, teams[s]?.team?.location].filter(Boolean).join("|")}) challenged.*\\(timeout #(\\d))`, "i"); return Math.max(0, ...plays.filter(p => half(p) === now).map(p => { const m = call.exec(p.text || ""); return m ? +(m[1] || m[2]) : 0; })); }), most = quarter > 4 && summary.header?.season?.type !== 3 ? 2 : 3;
    state.timeouts = [situation?.homeTimeouts, situation?.awayTimeouts].map((v, s) => Number.isInteger(v) && v >= 0 && v <= 3 ? v : Math.max(0, most - used[s]));
    if (quarter > 4) {
      const extra = real.filter(p => p.period.number > 4 && p.start?.down > 0).map(p => side(p.start.team?.id)), next = side(last.end?.team?.id);
      state.drives = extra.filter((s, i) => s !== (i + 1 < extra.length ? extra[i + 1] : last.scoringPlay ? -1 : next)).length;
    }
    const text = last.text || "", end = [...plays].reverse().find(p => p.end?.down > 0)?.end, gained = [0, 1].map(s => score[s] - (before ? [before.homeScore, before.awayScore][s] : 0));
    // Six points and no word on the try yet: it is still to come, even with no time left.
    const scorer = last.scoringPlay && gained.some(v => v > 0) ? gained[0] > 0 ? 0 : 1 : null, pending = scorer != null && gained[scorer] === 6 && !/extra point|two-point|conversion/i.test(text), over = shown === 0 && !pending;
    // ESPN can name the next period before its first play is in.
    const waiting = p => quarter === p && last.period.number < p;
    if (over && quarter === 2 || waiting(3)) Object.assign(state, { quarter: 3, clock: 1800, kick: 1, off: secondHalf, timeouts: [3, 3] });
    else if (over && quarter >= 4 || waiting(5)) return { why: score[0] === score[1] ? "Overtime hasn't started yet." : "This game is over." };
    else if (scorer != null) {
      const safety = gained[scorer] === 2 && /safety/i.test(text);
      if (pending) state.touchdown = scorer;
      Object.assign(state, { off: safety ? scorer : 1 - scorer, kick: safety ? 2 : 1 });
    } else if (/^kickoff/i.test(last.type?.text || "") && !(end && last.end?.down > 0)) return { why: "Waiting for the kickoff to be spotted." };
    else {
      const p = plays.indexOf(last) <= plays.findLastIndex(q => q.end?.down > 0) ? end : null, off = side(p?.team?.id);
      if (!p || off == null) return { why: "ESPN hasn't posted the next down yet." };
      const yl = Math.min(99, Math.max(1, p.yardsToEndzone || (off ? p.yardLine : 100 - p.yardLine)));
      Object.assign(state, { off, yl, down: p.down, togo: Math.max(1, Math.min(p.distance || 10, yl)) });
      state.running = tail === last && /^(rush|pass reception|sack)/i.test(last.type?.text || "") && !OUT.test(text) && side(last.start?.team?.id) === off;
    }
    const box = boxNow(summary, ids), sides = [0, 1].map(s => {
      const throwers = Object.keys(box[s]).filter(n => box[s][n].ATT > 0), named = [...real].reverse().filter(p => side(p.start?.team?.id) === s).map(p => THREW.exec(p.text || "")?.[1]).find(n => n && byShort(n, throwers));
      const hurt = new Map();
      for (const p of real) for (const m of (p.text || "").matchAll(new RegExp(`\\b${codes(teams[s]?.team?.abbreviation)}-(${NAME}) (was injured|has returned)`, "g"))) hurt.set(m[1], m[2] === "was injured");
      return { qb: named ? byShort(named, throwers) : throwers.sort((a, b) => box[s][b].ATT - box[s][a].ATT)[0] ?? null, box: box[s], hurt: [...hurt].filter(h => h[1]).map(h => h[0]) };
    });
    return { state, sides, quarter: state.quarter, at: `${state.quarter > 4 ? "OT" : "Q" + state.quarter} ${minutes(state.quarter === 1 || state.quarter === 3 ? state.clock - 900 : state.clock)}`, mark: String(last.id) };
  }

  // ---------- playing it ----------
  // Matches ESPN's names to the simulator's. A player it never listed keeps his numbers but gets no more.
  function match(setup, now) {
    return now.sides.map((s, i) => {
      const names = setup.sides[i].players.map(p => p.name), to = new Map();
      for (const n of Object.keys(s.box)) { const hit = names.find(x => plain(x) === plain(n)); if (hit) to.set(n, hit); }
      const seen = {}; for (const [n, b] of Object.entries(s.box)) if (to.has(n)) seen[to.get(n)] = { targets: b.TGT || 0, carries: b.ATT ? 0 : b.RUSH || 0 };
      return { seen, box: Object.fromEntries(Object.entries(s.box).map(([n, b]) => [to.get(n) || n, b])), qb: s.qb && (to.get(s.qb) || s.qb), hurt: s.hurt.map(n => byShort(n, names)).filter(Boolean) };
    });
  }
  // change: {qb: [name or null, ..], out: [[names], [names]]} from the visitor. Calls `step` with how many games are done.
  async function play(engine, setup, now, change = {}, games = GAMES, step = () => {}, seeds = crypto.getRandomValues(new Uint32Array(games))) {
    const sides = match(setup, now).map((s, i) => ({ ...s, qb: change.qb?.[i] || s.qb, out: change.out?.[i] || [] })), g = Engine.prepare(engine, setup, { start: now.state, sides }), scores = [], rest = new Map();
    while (scores.length < games) {
      for (const until = Date.now() + 40; scores.length < games && Date.now() < until;) {
        const r = g.play(seeds[scores.length]);
        for (const [who, b] of Draw.boxOf(r.plays)) if (who >= 0) for (const k of [...SHOW, "TD"]) if (b[k]) { const id = who + "|" + k; if (!rest.has(id)) rest.set(id, new Int16Array(games)); rest.get(id)[scores.length] = b[k]; }
        scores.push(r.score);
      }
      step(scores.length);
      await new Promise(r => setTimeout(r));
    }
    const players = [];
    for (const s of [0, 1]) {
      const all = new Map(Object.keys(sides[s].box).map(n => [n, null])); g.names.forEach(([n, w], i) => { if ((w === "home") === (s === 0)) all.set(n, i); });
      for (const [name, i] of all) {
        const had = sides[s].box[name] || {}, stats = {};
        for (const k of [...SHOW, "TD"]) {
          const so = k === "TD" ? (had.RUSHTD || 0) + (had.RECTD || 0) : had[k] || 0, more = i == null ? null : rest.get(i + "|" + k), values = more ? Array.from(more, v => v + so) : null;
          if (so || values && sum(values) / games >= LEAST) stats[k] = { now: so, ...values ? Draw.distOf(values) : { mean: so, q: [so, so, so, so, so] } };
        }
        if (Object.keys(stats).length) players.push({ name, side: s, stats });
      }
    }
    const share = f => scores.filter(f).length / games;
    return { games, scores, win: [share(([h, a]) => h > a), share(([h, a]) => a > h)], tie: share(([h, a]) => h === a), score: [0, 1].map(s => Draw.distOf(scores.map(x => x[s]))), total: Draw.distOf(scores.map(([h, a]) => h + a)), players, sides, from: now };
  }

  // ---------- card ----------
  let x = null;
  const box = () => x.now && match(x.file.setup, x.now), clean = () => ({ qb: [null, null], out: [[], []] });
  function whoHtml() {
    const now = box();
    return `<details class="lsWho" ${x.open ? "open" : ""}><summary>Change who's in</summary><div>${[1, 0].map(s => {
      const list = x.file.setup.sides[s].players, qbs = list.filter(p => p.group === "QB").map(p => p.name), cur = x.change.qb[s] || now[s].qb || qbs[0];
      if (!qbs.includes(cur)) qbs.push(cur);
      const rest = list.filter(p => p.group !== "QB" && p.active > .05 && (p.share >= .15 || now[s].seen[p.name])).sort((a, b) => b.share - a.share).slice(0, 10);
      return `<fieldset><legend>${esc(x.teams[s].name || x.teams[s].abbr)}</legend><label class="lsQb">Quarterback <select data-ls-qb="${s}">${qbs.map(n => `<option ${n === cur ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label><p>Take out</p><div class="lsOut">${rest.map(p => `<label><input type="checkbox" data-ls-out="${s}" value="${esc(p.name)}" ${x.change.out[s].includes(p.name) ? "checked" : ""}> ${esc(p.name)}${now[s].hurt.includes(p.name) ? " <em>hurt today</em>" : ""}</label>`).join("")}</div></fieldset>`;
    }).join("")}</div></details>`;
  }
  function resultHtml() {
    const r = x.result, [h, a] = x.teams, order = [1, 0], pre = [x.file.win.home, x.file.win.away], range = d => `${d.q[0]} to ${d.q[4]}`;
    const tabs = SHOW.filter(k => r.players.some(p => p.stats[k])), stat = tabs.includes(x.stat) ? x.stat : tabs[0], rows = r.players.filter(p => p.stats[stat]).sort((p, q) => q.stats[stat].mean - p.stats[stat].mean), cut = x.all ? rows : rows.slice(0, FEW);
    const other = r.sides.map((s, i) => [x.ran.qb[i] && x.ran.qb[i] !== s.start ? `${x.ran.qb[i]} at quarterback for ${x.teams[i].abbr}` : "", x.ran.out[i].length ? `without ${x.ran.out[i].join(", ")}` : ""]).flat().filter(Boolean);
    return `${x.moved ? `<p class="smAlert">The game has moved on since this run. Run it again for the latest.</p>` : ""}
    <table class="lsTeams"><thead><tr><th scope="col">Team</th><th scope="col">To win</th><th scope="col">Before kickoff</th><th scope="col">Final score</th></tr></thead><tbody>${order.map(s => `<tr><th scope="row">${esc(x.teams[s].name || x.teams[s].abbr)}<small>${r.from.state.score[s]} now</small></th><td><b>${say(r.win[s])}</b><small>${Draw.odds(Draw.betAt(r.win[s], r.win[1 - s]))}</small></td><td>${say(pre[s])}</td><td><b>${r.score[s].mean.toFixed(1)}</b><small>${range(r.score[s])}</small></td></tr>`).join("")}</tbody></table>
    <details class="lsMore" ${x.shut ? "" : "open"}><summary>Players' final numbers</summary><div class="lpTabs" role="group" aria-label="Stat">${tabs.map(k => `<button type="button" data-ls-stat="${k}" aria-pressed="${k === stat}">${esc(Prices.NAMES[k] || Draw.STAT[k])}</button>`).join("")}</div>
    <table class="lpTable"><thead><tr><th scope="col">Player</th><th scope="col">Now</th><th scope="col">Final</th><th scope="col">8 in 10 games</th></tr></thead><tbody>${cut.map(p => { const v = p.stats[stat]; return `<tr><th scope="row">${esc(p.name)}<small>${esc(x.teams[p.side].abbr)}</small></th><td>${v.now}</td><td><b>${v.mean.toFixed(1)}</b></td><td>${range(v)}</td></tr>`; }).join("")}</tbody></table>
    ${rows.length > FEW ? `<button type="button" class="lpMore" data-ls-all aria-expanded="${!!x.all}">${x.all ? "Show fewer" : `Show all ${rows.length}`}</button>` : ""}</details>
    <p class="lcKey">${r.games.toLocaleString("en-US")} games from ${esc(r.from.at)}${other.length ? `, ${esc(other.join(", "))}` : ""}. A projection from the simulator, not a tested live betting number.</p>`;
  }
  function draw() {
    if (!x) return;
    const { host, game } = x, busy = x.busy ? "disabled" : "", focus = document.activeElement, keep = host.contains(focus) && [...focus.attributes].find(a => a.name.startsWith("data-ls-"));
    host.hidden = !x.file;
    if (!x.file) { host.innerHTML = ""; return; }
    host.innerHTML = `<div class="lsTop"><h2>Simulate the rest</h2><span>From ${esc(x.label)}, ${esc(x.teams[1].abbr)} ${esc(game.away.score)}, ${esc(x.teams[0].abbr)} ${esc(game.home.score)}</span><button type="button" class="smGo" data-ls-run ${busy}>${x.busy ? esc(x.busy) : x.result ? "Run it again" : `Run ${GAMES.toLocaleString("en-US")} games`}</button></div>
    ${x.error ? `<p class="smAlert" role="alert">${esc(x.error)}</p>` : ""}${x.result ? resultHtml() : ""}${x.now ? whoHtml() : ""}`;
    if (keep) host.querySelector(`[${keep.name}="${CSS.escape(keep.value)}"]${focus.type === "checkbox" ? `[value="${CSS.escape(focus.value)}"]` : ""}`)?.focus({ preventScroll: true });
  }
  async function run() {
    const my = x;
    if (my.busy) return;
    my.busy = "Reading the game…"; my.error = ""; draw();
    try {
      const { summary, situation } = await my.get(), now = read(summary, situation);
      if (now.why) throw new Error(now.why);
      const engine = await my.file2(my.file.setup.engine), change = structuredClone(my.change);
      my.now = now;
      const result = await play(engine, my.file.setup, now, change, GAMES, n => { const b = x === my && my.host.querySelector("[data-ls-run]"); if (b) b.textContent = `${n.toLocaleString("en-US")} of ${GAMES.toLocaleString("en-US")}`; });
      result.sides.forEach((s, i) => { s.start = match(my.file.setup, now)[i].qb; });
      Object.assign(my, { result, ran: change, moved: false, mark: my.last });
    } catch (e) { my.error = e.message || "That didn't work. Check your connection."; }
    my.busy = "";
    if (x === my) draw();
  }
  // args: game, league, live, label ("Q4 4:00"), last (id of the newest play), load() for the game's simulator file, file(path), get() for {summary, situation}.
  function update(host, args) {
    const { game, league, live } = args, key = league + game.id;
    if (!live || league !== "nfl") { x = null; host.hidden = true; host.innerHTML = ""; return; }
    if (x?.key !== key) {
      const my = x = { key, host, change: clean(), stat: SHOW[0] };
      host.hidden = true; host.innerHTML = "";
      args.load().then(f => { if (f?.setup) { my.file = f; if (x === my) draw(); } }).catch(() => {});
      host.onclick = e => { const b = e.target.closest("button"); if (!b) return; if ("lsRun" in b.dataset) run(); else if (b.dataset.lsStat) { x.stat = b.dataset.lsStat; x.all = false; draw(); } else if ("lsAll" in b.dataset) { x.all = !x.all; draw(); } };
      host.onchange = e => { const t = e.target; if (t.dataset.lsQb) x.change.qb[t.dataset.lsQb] = t.value; if (t.dataset.lsOut) x.change.out[t.dataset.lsOut] = t.checked ? [...x.change.out[t.dataset.lsOut], t.value] : x.change.out[t.dataset.lsOut].filter(n => n !== t.value); };
      host.addEventListener("toggle", e => { if (!x) return; if (e.target.matches(".lsWho")) x.open = e.target.open; if (e.target.matches(".lsMore")) x.shut = !e.target.open; }, true);
    }
    const now = JSON.stringify([args.label, game.home.score, game.away.score, args.last]);
    Object.assign(x, { game, teams: [game.home, game.away], label: args.label, get: args.get, file2: args.file, last: args.last });
    if (x.result && x.mark !== x.last) x.moved = true;
    if (x.drawn !== now && !x.busy) { x.drawn = now; draw(); }
  }
  return { update, read, play, match, byShort };
})();
if (typeof module !== "undefined") module.exports = LiveSim;
