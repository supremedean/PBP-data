// The "Build a Line" page (#sim/whatif): pick an upcoming game or any two teams, say who plays, for how long and at what game line, and simulate it to get
// lines of your own. The sums belong to each league's own script (whatif-nba.js). This file only asks for them and draws the answer.
// Layout (Dean's pick of 2026-12-31, "Workbench"): the game, its lines and both rosters with In / Out switches on the left; on the
// right your lines, drawn against the book's and the model's on a number line, and each player's line from the model's to yours.
//
// A league's script gives: league, GAMES (games in a run), STATS (keys of the player lines), NOTE (its limits, if any),
//   DIALS: [{ key, label, unit, min, max, step, pos }], the numbers a reader can set for each player (or for these positions), and
//   teams(get) -> { as_of, teams: { ABBR: { name, color } } }
//   load(get, home, away, { neutral, rest: [home days, away days], start }) -> a match with teams: [home, away], each { players: [{ id, name, pos, chance, note, dials (expected, if known) }] }
//   play(match, { players: { id: { play: "in" | "out", minutes: 36 } }, lines: { spread (home), total } }, progress) -> { margin (home), total, win (home, if it has its own),
//     score: [home points of each game, away points], players: [{ id, name, side (0 home), plays (share of games), dials: { minutes: average },
//     stats: { KEY: [one number for each game played] or { n, mean, spread (variance), line } }] }
//   What a reader leaves alone is missing from the second argument. progress throws when the reader has moved on, and that must get through.
const WhatifPage = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const mean = v => v.reduce((a, b) => a + b, 0) / v.length;
  const spreadOf = v => { const m = mean(v); return v.reduce((a, b) => a + (b - m) ** 2, 0) / Math.max(1, v.length - 1); };
  const SHOWN = 12;

  // ---------- numbers ----------
  // The half point that splits the games most evenly, which is how a book sets a line.
  function lineOf(values) {
    const count = []; let under = 0, best = .5, gap = Infinity;
    for (const v of values) count[v] = (count[v] || 0) + 1;
    for (let k = 0; k < count.length; k++) { under += count[k] || 0; const d = Math.abs(under / values.length - .5); if (d < gap - 1e-12) { gap = d; best = k + .5; } }
    return best;
  }
  const summary = values => !values ? null : !Array.isArray(values) ? { line: Math.floor(values.mean) + .5, ...values } : values.length ? { n: values.length, mean: mean(values), spread: spreadOf(values), line: lineOf(values) } : null;
  // Two runs differ a little by luck alone, so a gap under two standard errors isn't called a change.
  const real = (a, b) => Math.abs(b.mean - a.mean) >= 2 * Math.sqrt(a.spread / a.n + b.spread / b.n);
  // The home team's chance to win: the margin, spread out as the simulated margins were.
  function winOf(run) {
    if (run.win != null) return run.win;
    const z = run.margin / Math.sqrt(spreadOf(run.score[0].map((v, i) => v - run.score[1][i]))) / Math.SQRT2, t = 1 / (1 + .3275911 * Math.abs(z));
    const erf = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - .284496736) * t + .254829592) * t * Math.exp(-z * z);
    return (1 + (z < 0 ? -erf : erf)) / 2;
  }
  // Each player's line for one stat before and after. The biggest real changes come first, then the highest lines.
  // A player in under 3% of the games is out: a few stray games give no line. out: the ids the reader ruled out, who get no line whatever the run says.
  function rows(before, after, stat, out = new Set()) {
    const seen = new Map();
    for (const [k, run] of [["before", before], ["after", after]]) for (const p of run?.players || []) {
      const r = seen.get(p.id) || { id: p.id, name: p.name, side: p.side, before: null, after: null };
      r[k] = p.plays >= .03 && !(k === "after" && out.has(p.id)) ? summary(p.stats[stat]) : null; seen.set(p.id, r);
    }
    for (const r of seen.values()) { r.change = r.before && r.after && real(r.before, r.after) ? r.after.mean - r.before.mean : 0; r.swap = !!after && !r.before !== !r.after; }
    const top = r => Math.max(r.before?.mean || 0, r.after?.mean || 0);
    return [...seen.values()].filter(r => r.before || r.after).sort((a, b) => b.swap - a.swap || Math.abs(b.change) - Math.abs(a.change) || top(b) - top(a));
  }

  // A league may give the margin and total as one number or as one for each game.
  const settle = run => { const one = v => Array.isArray(v) ? mean(v) : v; return { ...run, margin: one(run.margin), total: one(run.total) }; };

  // ---------- drawing ----------
  const kept = {};   // each league's choices, so leaving the page and coming back keeps them
  const DAY = 864e5;
  // options: engine, get(path), pair [away, home], neutral, games() (upcoming: { id, start, away, home, neutral, rest, book: { spread, total } }),
  // club(code) (the abbreviation, color and name the site uses), changed(away, home, neutral, first), and the site's own fairPrice, pct, badge, small, when
  async function mount(el, { engine, get, pair, neutral, games, club: known, changed, fairPrice, pct, badge, small, when }) {
    const nba = engine.league === "nba", dials = engine.DIALS || [], store = `whatif-${engine.league}`;
    const s = kept[engine.league] ||= { want: read(), open: new Set(), stat: engine.STATS[0], runs: {} };
    let index, match = null, turn = 0, busy = null, problem = "", before = null, after = null, drawn = {}, whose = "";
    s.neutral = !!neutral; s.all = false;
    const alive = () => el.isConnected;
    // Versions of real games stay on this device until the game is over.
    function read() { try { return Object.fromEntries(Object.entries(JSON.parse(localStorage.getItem(store)) || {}).filter(([, w]) => w.until > Date.now())); } catch { return {}; } }
    function keep() { try { localStorage.setItem(store, JSON.stringify(Object.fromEntries(Object.entries(s.want).filter(([, w]) => w.until && (Object.keys(w.players).length || w.lines))))); } catch { /* private browsing */ } }
    el.innerHTML = `<p class="smNote" role="status">Loading the teams…</p>`;
    try { index = await engine.teams(get); } catch { if (alive()) el.innerHTML = `<section class="smCard"><p class="smNote" role="status">The numbers aren't up yet. They come with a simulator run, so check back later.</p></section>`; return; }
    if (!alive()) return;
    const T = Object.fromEntries(Object.entries(index.teams).map(([c, t]) => { const k = known(c); return [c, { abbr: k.abbr || c, color: k.color || t.color, name: t.name || k.name || c }]; })), codes = Object.keys(T).sort((a, b) => T[a].name.localeCompare(T[b].name)), list = games().filter(g => T[g.away] && T[g.home] && g.start > Date.now() && g.start < Date.now() + 9 * DAY).sort((a, b) => a.start - b.start).slice(0, 80);
    const game = () => list.find(g => g.id === s.game), ok = p => p && T[p[0]] && T[p[1]] && p[0] !== p[1], choose = g => Object.assign(s, { game: g.id, away: g.away, home: g.home, neutral: !!g.neutral });
    // An address with two teams opens their next game, if they have one coming up.
    if (ok(pair)) { [s.away, s.home] = pair; const g = list.find(g => g.away === s.away && g.home === s.home && !!g.neutral === s.neutral); s.game = s.any ? null : g?.id ?? null; }
    else if (game()) choose(game()); else if (list.length) choose(list[0]); else { s.game = null; [s.away, s.home] = codes; }
    if (s.as_of !== index.as_of) Object.assign(s, { as_of: index.as_of, runs: {} });

    // ---- what the reader asks for
    const players = j => match?.teams[j].players || [];
    const mine = () => s.want[game()?.id ?? `${s.away}@${s.home}${s.neutral ? "n" : ""}`] ||= { players: {}, lines: null, until: game() ? game().start + DAY / 2 : 0 };
    // Only what differs from what we expect anyway.
    function choices() {
      const w = mine(), out = { players: {} };
      for (const p of [0, 1].flatMap(players)) {
        const x = w.players[p.id] || {}, one = {};
        if (x.play && p.chance !== (x.play === "in" ? 1 : 0)) one.play = x.play;
        if (x.play !== "out") for (const d of dials) if (x[d.key] != null) one[d.key] = x[d.key];
        if (Object.keys(one).length) out.players[p.id] = one;
      }
      const line = w.lines && (w.lines.from === "book" ? game()?.book : w.lines), own = {};
      for (const k of ["spread", "total"]) if (Number.isFinite(line?.[k])) own[k] = line[k];
      if (Object.keys(own).length) out.lines = own;
      return out;
    }
    const some = c => !!c.lines || !!Object.keys(c.players).length;
    const key = c => JSON.stringify([s.game, s.away, s.home, s.neutral, Object.keys(c.players).sort().map(k => [k, c.players[k]]), c.lines]);
    const nick = c => T[c].name.split(" ").pop(), club = c => T[c], option = (v, text, on) => `<option value="${esc(v)}" ${on ? "selected" : ""}>${esc(text)}</option>`;
    const half = v => Math.sign(v) * Math.round(Math.abs(v) * 2) / 2, spread = v => !half(v) ? "PK" : (half(v) > 0 ? "+" : "−") + Math.abs(half(v));

    // ---- the parts
    function setup() {
      const pick = (side, label, now) => `<label>${label}<select data-wi="${side}">${codes.map(c => option(c, T[c].name, c === now)).join("")}</select></label>`, g = game(), place = nba ? "court" : "field";
      const day = v => new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" }).format(v);
      const teams = g ? `<label class="wiGame">Game<select data-wi="game">${list.map(x => option(x.id, `${T[x.away].abbr} at ${T[x.home].abbr} · ${day(x.start)} ET`, x.id === g.id)).join("")}</select></label>`
        : `<div class="wiPick">${pick("away", s.neutral ? "Team 1" : "Away", s.away)}<button type="button" class="wiSwap" data-wi="swap" aria-label="Swap the two teams">⇄</button>${pick("home", s.neutral ? "Team 2" : "Home", s.home)}</div><div class="smSeg wiField" role="group" aria-label="${nba ? "Court" : "Field"}">${[["", `Home ${place}`], ["1", `Neutral ${place}`]].map(([k, t]) => `<button type="button" data-wi="field" data-v="${k}" aria-pressed="${!!k === s.neutral}">${t}</button>`).join("")}</div>`;
      return `${list.length ? `<div class="smSeg wiField" role="group" aria-label="Which game">${[["", "Upcoming game"], ["1", "Any two teams"]].map(([k, t]) => `<button type="button" data-wi="any" data-v="${k}" aria-pressed="${!k === !!g}">${t}</button>`).join("")}</div>` : ""}${teams}`;
    }
    function odds() {
      if (!match) return "";
      const w = mine(), from = w.lines?.from || "", b = game()?.book, has = b && (Number.isFinite(b.spread) || Number.isFinite(b.total)), own = from === "own" ? w.lines : null, hint = f => before ? Math.abs(half(f(before))) : "Model";
      const says = has ? [Number.isFinite(b.spread) && `${T[b.spread > 0 ? s.away : s.home].abbr} ${spread(-Math.abs(b.spread))}`, Number.isFinite(b.total) && `total ${b.total}`].filter(Boolean).join(", ") : "";
      return `<div class="wiOdds"><label>Game lines<select data-wi="lines">${option("", "Model's own", !from)}${has ? option("book", `The book's (${says})`, from === "book") : ""}${option("own", "Your own", !!own)}</select></label>${own ? `<label>Favorite<select data-wi="fav">${option("home", T[s.home].name, !own.away)}${option("away", T[s.away].name, !!own.away)}</select></label><label>By<input data-wi="by" type="number" inputmode="decimal" min="0" max="40" step="0.5" placeholder="${hint(v => v.margin)}" value="${own.spread == null ? "" : Math.abs(own.spread)}"></label><label>Total<input data-wi="total" type="number" inputmode="decimal" min="${nba ? 150 : 20}" max="${nba ? 300 : 90}" step="0.5" placeholder="${hint(v => v.total)}" value="${own.total ?? ""}"></label>` : ""}</div>`;
    }
    const usual = () => new Map((before?.players || []).map(p => [p.id, p]));
    const count = (j, c) => { const n = players(j).filter(p => c.players[p.id]).length, out = players(j).filter(p => !(p.chance > 0)).length; return n ? `${n} changed` : out ? `${out} expected out` : "Everyone expected to play"; };
    const expects = (p, d, u) => { const v = (u.get(p.id)?.dials || p.dials)?.[d.key]; return v == null ? "–" : String(Math.round(v)); }, fields = p => dials.filter(d => !d.pos || d.pos.includes(p.pos));
    // The switch shows what will be simulated: the reader's choice, or else what we expect. A player who may or may not play shows
    // the likelier side, with his chance under his name, until the reader settles it (then the switch turns yellow). Tapping a choice again goes back to what we expect.
    const stands = (p, x) => x.play || (p.chance >= .5 ? "in" : "out");
    const plays = (p, x, own) => `<span class="wiIo${own ? " you" : ""}" role="group" aria-label="${esc(p.name)}">${[["in", "In"], ["out", "Out"]].map(([v, t]) => `<button type="button" data-wi="play" data-id="${esc(p.id)}" data-v="${v}" aria-pressed="${stands(p, x) === v}">${t}</button>`).join("")}</span>`;
    function who() {
      if (!match) return "";
      const c = choices(), w = mine(), u = usual();
      const row = p => { const says = p.chance >= 1 ? "plays" : p.chance <= 0 ? "out" : pct(p.chance), x = w.players[p.id] || {};
        return `<li class="${c.players[p.id] ? "on" : ""}" data-man="${esc(p.id)}"><span class="wiMan"><b>${esc(p.name)}</b><small>${esc([p.pos, p.note, p.chance > 0 && p.chance < 1 && `${says} to play`].filter(Boolean).join(" · "))}</small></span>${plays(p, x, !!c.players[p.id]?.play)}<span class="wiDials">${fields(p).map(d => `<label>${esc(d.label)}${d.unit ? ` (${esc(d.unit)})` : ""}<input type="number" inputmode="decimal" data-wi="dial" data-id="${esc(p.id)}" data-key="${esc(d.key)}" min="${d.min}" max="${d.max}" step="${d.step || 1}" placeholder="${expects(p, d, u)}" value="${x[d.key] ?? ""}" ${x.play === "out" ? "disabled" : ""}></label>`).join("")}</span></li>`; };
      const team = (j, k) => `<details data-wi-fold="${k}" ${s.open.has(k) ? "open" : ""}><summary>${badge(club(k))}<span><b>${esc(T[k].name)}</b><small data-count="${j}">${count(j, c)}</small></span></summary><ul class="wiWho${dials.length > 1 ? " many" : ""}">${players(j).map(row).join("")}</ul></details>`;
      return `<div class="wiHead"><h2>Who plays</h2><small>In or out${dials.length === 1 ? ` · ${esc(dials[0].label.toLowerCase())}` : ""}</small></div>${team(1, s.away)}${team(0, s.home)}`;
    }
    function press() {
      if (problem && !match) return `<p class="smNote" role="status">${esc(problem)} <button type="button" class="smBack" data-wi="retry">Try again</button></p>`;
      const c = choices(), any = some(c), fresh = after ? after.key === key(c) : !any;
      return `<div class="smRun"><button type="button" class="smGo" data-wi="go" ${busy != null || !match || fresh ? "disabled" : ""}>${busy != null ? `Simulating… ${Math.round(busy * 100)}%` : "Sim this game"}</button>${any || mine().lines ? `<button type="button" class="smBack" data-wi="reset">Start over</button>` : ""}<span role="status">${problem ? esc(problem) : busy != null ? "" : !any && !after ? "Change a player or the game lines, then sim." : fresh ? "" : "Your changes aren't in the numbers yet."}</span></div>`;
    }
    function lines() {
      const run = after?.run || before;
      if (!run) return "";
      const was = (text, old) => after && text !== old ? `<small>was ${old}</small>` : "";
      const row = (c, j) => {
        const facts = r => { const sign = j ? 1 : -1, w = winOf(r), win = j ? 1 - w : w; return { spread: spread(sign * r.margin), total: `${j ? "O" : "U"} ${Math.abs(half(r.total))}`, win, price: fairPrice(win), points: Math.max(0, (r.total - sign * r.margin) / 2) }; };
        const x = facts(run), y = facts(before);
        return `<tr><th scope="row"><span class="wiTeam">${badge(club(c))}<span>${esc(nick(c))}<small>${s.neutral ? "Neutral" : j ? "Away" : "Home"} · ${x.points.toFixed(1)} points</small></span></span></th><td><b>${x.spread}</b>${was(x.spread, y.spread)}</td><td><b>${x.total}</b>${was(x.total, y.total)}</td><td><b>${x.price}</b><small>${pct(x.win)}</small>${was(x.price, y.price)}</td></tr>`;
      };
      // The home team's spread and the total, each on a line with the book's, the model's and the reader's.
      const b = game()?.book, yours = after?.run;
      const axis = (name, marks, show) => {
        const m = marks.filter(x => Number.isFinite(x[1])); if (m.length < 2) return "";
        const lo0 = Math.min(...m.map(x => x[1])), hi0 = Math.max(...m.map(x => x[1])), pad = Math.max(1.5, (hi0 - lo0) * .18), lo = Math.floor(lo0 - pad), hi = Math.ceil(hi0 + pad), at = v => ((v - lo) / (hi - lo) * 100).toFixed(1), step = Math.max(1, Math.ceil((hi - lo) / 5)), ticks = [];
        for (let v = lo; v <= hi; v += step) ticks.push(v);
        // Labels that would sit on top of each other go on two rows.
        const ends = [-99, -99, -99], rows = m.map(x => { const p = +at(x[1]); let k = ends.findIndex(e => p - e >= 30); if (k < 0) k = 2; ends[k] = p; return k; });
        return `<div class="wiAxis"><small>${esc(name)}</small><div style="margin-top:${-18 * (2 - Math.max(...rows))}px" role="img" aria-label="${esc(m.map(x => `${x[0]} ${show(x[1])}`).join(", "))}">${ticks.map(v => `<i style="left:${at(v)}%"><span>${show(v)}</span></i>`).join("")}${m.map((x, i) => `<b class="${x[2] || ""}${rows[i] ? " low" + rows[i] : ""}" style="left:${at(x[1])}%"><span>${esc(x[0])} ${show(x[1])}</span></b>`).join("")}</div></div>`;
      };
      const lined = axis(`${nick(s.home)}' spread: ${b && Number.isFinite(b.spread) ? "the book, " : ""}the model${yours ? " and yours" : ""}`, [["Book", b?.spread], ["Model", -half(before.margin)], ...(yours ? [["Yours", -half(yours.margin), "y"]] : [])].sort((x, y) => x[1] - y[1]), v => spread(v))
        + axis("Total", [["Book", b?.total], ["Model", half(before.total)], ...(yours ? [["Yours", half(yours.total), "y"]] : [])].sort((x, y) => x[1] - y[1]), v => String(v));
      return `<section class="smCard wi"><table class="wiLines"><thead><tr><th scope="col">${after ? "Your version" : "Model lines"}</th><th scope="col">Spread</th><th scope="col">Total</th><th scope="col">Moneyline</th></tr></thead><tbody>${row(s.away, 1)}${row(s.home, 0)}</tbody></table>${after ? `<p class="wiSaid">${esc(said(after.want))}</p>` : ""}${lined}</section>`;
    }
    function said(c) {
      const join = v => new Intl.ListFormat("en").format(v), men = [0, 1].flatMap(players).filter(p => c.players[p.id]), of = f => men.filter(p => f(c.players[p.id])).map(p => p.name), a = of(x => x.play === "in" && !dials.some(d => x[d.key] != null)), b = of(x => x.play === "out");
      const set = men.flatMap(p => dials.filter(d => c.players[p.id][d.key] != null).map(d => `${p.name} at ${c.players[p.id][d.key]}${d.unit ? `${d.unit} of ${d.label.replace(/^Share of /, "").toLowerCase()}` : " " + d.label.toLowerCase()}`));
      return `Changed: ${[a.length && `${join(a)} ${a.length > 1 ? "play" : "plays"}`, b.length && `${join(b)} ${b.length > 1 ? "are" : "is"} out`, ...set, c.lines && `game lines set (${[c.lines.spread != null && `${T[s.home].abbr} ${spread(c.lines.spread)}`, c.lines.total != null && `total ${c.lines.total}`].filter(Boolean).join(", ")})`].filter(Boolean).join("; ")}.`;
    }
    function props() {
      if (!before) return "";
      const all = rows(before, after?.run, s.stat, new Set(Object.keys(after?.want.players || {}).filter(id => after.want.players[id].play === "out"))), shown = s.all ? all : all.slice(0, SHOWN);
      const cell = v => v ? `<b>${v.line}</b><small>avg ${v.mean.toFixed(1)}</small>` : "Out";
      const top = Math.max(1, ...shown.map(r => Math.max(r.before?.line || 0, r.after?.line || 0))) * 1.08, at = v => (v / top * 100).toFixed(1);
      const track = r => !r.before || !r.after ? "" : `<i class="wiTrk${r.change ? "" : " same"}" aria-hidden="true"><i style="left:${at(Math.min(r.before.line, r.after.line))}%;width:${at(Math.abs(r.after.line - r.before.line))}%"></i><u style="left:${at(r.before.line)}%"></u><b style="left:${at(r.after.line)}%"></b></i>`;
      const change = r => !r.before ? "Now in" : !r.after ? "Now out" : !r.change ? `<small>About the same</small>` : `<b>${r.change > 0 ? "+" : "−"}${Math.abs(r.change).toFixed(1)}</b>`;
      return `<section class="smCard wi"><h2>Player lines</h2><div class="smChips" role="group" aria-label="Stat">${engine.STATS.map(k => `<button type="button" data-wi="stat" data-v="${k}" aria-pressed="${k === s.stat}">${esc(small(k))}</button>`).join("")}</div>
<table class="wiLines wiProps"><thead><tr><th scope="col">Player</th><th scope="col">${after ? "Model" : "Model line"}</th>${after ? `<th scope="col" class="t"><span class="smSr">From the model's line to yours</span></th><th scope="col">Yours</th><th scope="col">Change</th>` : ""}</tr></thead><tbody>${shown.map(r => `<tr class="${r.swap ? "swap" : ""}"><th scope="row">${esc(r.name)}<small>${esc(T[r.side ? s.away : s.home].abbr)}</small></th><td>${cell(r.before)}</td>${after ? `<td class="t">${track(r)}</td><td>${cell(r.after)}</td><td>${change(r)}</td>` : ""}</tr>`).join("")}</tbody></table>
${all.length > shown.length ? `<button type="button" class="smBack" data-wi="all">Show all ${all.length} players</button>` : ""}<p class="smNote">A line is for the games a player is in.${after ? " Change is the move in the average. “About the same” means the gap could be luck." : ""}</p></section>`;
    }
    const end = () => `Your version is only for you: it isn't saved with the model's openers or graded, and it isn't a pick. ${engine.NOTE ? esc(engine.NOTE) + " " : ""}Each version is ${engine.GAMES.toLocaleString("en-US")} simulated games. The moneyline is a fair price with no bookmaker's cut. As of ${esc(when(index.as_of))}.`;
    const PARTS = { setup, odds, who, press, lines, props, end };
    // A part is only rebuilt when it changes, and the list of players only for another game, so a field being used isn't pulled away.
    function draw(top) {
      if (!alive()) return;
      if (!el.querySelector("[data-part]")) { el.innerHTML = `<section class="smCard wi"><div data-part="setup"></div><div data-part="odds"></div><div data-part="who"></div><div data-part="press"></div></section><div data-part="lines"></div><div data-part="props"></div><p class="smNote wi" data-part="end"></p>`; drawn = {}; }
      const focus = el.contains(document.activeElement) ? { ...document.activeElement.dataset } : null, chips = el.querySelector(".smChips")?.scrollLeft || 0, now = match && [s.game, s.away, s.home].join("|");
      if (now && now === whose) refreshWho();
      for (const [k, make] of Object.entries(PARTS)) { const html = make(); if (drawn[k] !== html) el.querySelector(`[data-part="${k}"]`).innerHTML = drawn[k] = html; }
      whose = now;
      const row = el.querySelector(".smChips"); if (row) row.scrollLeft = chips;
      if (focus?.wi && !el.contains(document.activeElement)) el.querySelector(`[data-wi="${focus.wi}"]${focus.v != null ? `[data-v="${CSS.escape(focus.v)}"]` : ""}`)?.focus({ preventScroll: true });
      if (top) el.querySelector(".wiLines")?.closest("section").scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
    function refreshWho() {
      const c = choices(), w = mine(), u = usual(), men = new Map([0, 1].flatMap(players).map(p => [p.id, p]));
      for (const li of el.querySelectorAll("[data-man]")) {
        const p = men.get(li.dataset.man), x = w.players[p.id] || {};
        li.classList.toggle("on", !!c.players[p.id]); li.querySelector(".wiIo").classList.toggle("you", !!c.players[p.id]?.play);
        for (const b of li.querySelectorAll("[data-wi=play]")) b.setAttribute("aria-pressed", stands(p, x) === b.dataset.v);
        li.querySelectorAll("input").forEach(i => { i.placeholder = expects(p, dials.find(d => d.key === i.dataset.key), u); i.disabled = x.play === "out"; if (i !== document.activeElement) i.value = x[i.dataset.key] ?? ""; });
      }
      for (const j of [0, 1]) el.querySelector(`[data-count="${j}"]`).textContent = count(j, c);
      drawn.who = who();
    }

    // ---- the work
    // While a run goes on, only its button changes.
    const progress = mine => v => { if (mine !== turn || !alive()) throw STOPPED; busy = v; const b = el.querySelector('[data-wi="go"]'); if (b) b.textContent = `Simulating… ${Math.round(v * 100)}%`; };
    async function run(c, mine) { const k = key(c); return s.runs[k] ||= settle(await engine.play(match, c, progress(mine))); }
    async function work(job, top) {
      const mine = ++turn;
      busy = 0; problem = ""; draw();
      try { await job(mine); } catch (e) { if (e === STOPPED || mine !== turn) return; problem = e.message || "That didn't work."; }
      if (mine === turn) { busy = null; draw(top && !problem); }
    }
    function open() {
      match = before = after = null;
      return work(async mine => {
        const g = game(), m = await engine.load(get, s.home, s.away, { neutral: s.neutral, rest: g?.rest, start: g?.start });
        if (mine !== turn) return;
        match = m;
        if (!s.folded && typeof matchMedia === "function" && matchMedia("(min-width:1000px)").matches) { s.open.add(s.away); s.open.add(s.home); }
        draw();
        const first = await run({ players: {} }, mine);
        if (mine !== turn) return;
        before = first;
        // Choices saved for this game are played straight away.
        const c = choices();
        if (some(c)) { draw(); const r = await run(c, mine); if (mine === turn) after = { run: r, want: c, key: key(c) }; }
      });
    }
    function sim() {
      const c = choices();
      return work(async mine => { const r = some(c) ? { run: await run(c, mine), want: c, key: key(c) } : null; if (mine === turn) after = r; }, true);
    }
    function move(away, home, neutral) { Object.assign(s, { away, home, neutral }); changed(away, home, neutral); return open(); }
    // A number typed by the reader, kept within its limits. Null when the field is empty.
    const number = t => { const v = parseFloat(t.value); if (!Number.isFinite(v)) { t.value = ""; return null; } const x = Math.min(+t.max, Math.max(+t.min, v)); t.value = x; return x; };

    el.addEventListener("click", e => {
      const b = e.target.closest("button[data-wi]"); if (!b) return;
      e.stopPropagation();
      const { wi, v } = b.dataset;
      if (wi === "swap") move(s.home, s.away, s.neutral);
      else if (wi === "field") { if (!!v !== s.neutral) move(s.away, s.home, !!v); }
      else if (wi === "any") { if (!!v === !game()) return; s.any = !!v; if (v) s.game = null; else choose(list.find(g => g.away === s.away && g.home === s.home) || list[0]); move(s.away, s.home, s.neutral); }
      else if (wi === "go") sim();
      else if (wi === "retry") open();
      else if (wi === "reset") { Object.assign(mine(), { players: {}, lines: null }); keep(); after = null; problem = ""; busy != null && before ? sim() : draw(); }
      else if (wi === "play") {
        const w = mine(), id = b.dataset.id, p = [0, 1].flatMap(players).find(p => p.id === id), x = w.players[id] ||= {};
        // The same choice again, or the one we expect anyway, is no choice.
        if (x.play === v || p.chance === (v === "in" ? 1 : 0)) delete x.play; else x.play = v;
        if (!Object.keys(x).length) delete w.players[id];
        keep(); draw();
      }
      else if (wi === "stat") { s.stat = v; s.all = false; draw(); }
      else if (wi === "all") { s.all = true; draw(); }
    });
    for (const kind of ["input", "change"]) el.addEventListener(kind, e => {
      const t = e.target, { wi, id, key: dial } = t.dataset; if (!wi) return;
      e.stopPropagation();
      if (kind === "input") return;
      if (wi === "game") { choose(list.find(g => g.id === t.value)); return move(s.away, s.home, s.neutral); }
      if (wi === "away") return move(t.value, t.value === s.home ? s.away : s.home, s.neutral);
      if (wi === "home") return move(t.value === s.away ? s.home : s.away, t.value, s.neutral);
      const w = mine(), man = () => w.players[id] ||= {}, put = (o, k, v) => { if (v == null || v === "") delete o[k]; else o[k] = v; };
      if (wi === "player") put(man(), "play", t.value);
      else if (wi === "dial") put(man(), dial, number(t));
      else if (wi === "lines") w.lines = !t.value ? null : t.value === "book" ? { from: "book" } : { from: "own", away: !!before && before.margin < 0, spread: null, total: null };
      else if (wi === "fav") { w.lines.away = t.value === "away"; if (w.lines.spread != null) w.lines.spread = Math.abs(w.lines.spread) * (w.lines.away ? 1 : -1); }
      else if (wi === "by") { const v = number(t); w.lines.spread = v == null ? null : v * (w.lines.away ? 1 : -1); }
      else if (wi === "total") w.lines.total = number(t);
      if (id && !Object.keys(w.players[id]).length) delete w.players[id];
      keep();
      if (wi === "by" || wi === "total") drawn.odds = odds();   // the field already shows it
      draw();
    });
    el.addEventListener("toggle", e => { const k = e.target.dataset?.wiFold; if (k) { s.open[e.target.open ? "add" : "delete"](k); if (!e.target.open) s.folded = true; drawn.who = who(); } }, true);
    changed(s.away, s.home, s.neutral, true);
    await open();
  }
  const STOPPED = new Error("stopped");
  return { mount, lineOf, summary, real, winOf, rows };
})();
if (typeof module !== "undefined") module.exports = WhatifPage;
