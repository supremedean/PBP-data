// The NFL side of the "What if" page: any two teams as they stand today, with your own say on who plays, how much, and the game line.
// Played by sim-engine.js. data/sim/whatif-players.json comes from sim/whatif_players.py, which says what its numbers mean.
// There is no weather in it, and no betting line unless one is typed in.
//   teams(get)                               { as_of, teams: { ABBR: {} } }; get(path) reads a file of data/sim
//   load(get, home, away, { neutral })       { teams: [home, away] }, each { team, players: [{ id, name, pos, chance, note, dials }] }
//   roles(match, players)                    { id: { snaps, targets, carries } } after those choices, in percent
//   play(match, { players, lines }, tell)    players: { id: { play: "in" | "out", snaps, targets, carries } }, lines: { spread, total }, spread as the home team's line
const WhatifNfl = (() => {
  const GAMES = 3000, AIM = 1200, ROUNDS = 3, BINS = 12, RESPONSE = .5, BACKUP = .15;
  const STATS = ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "TGT", "LONGREC", "TD", "FGM", "KPTS"];
  const OF = { QB: ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "TD"], RB: ["RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "TGT", "LONGREC", "TD"], WR: ["RECY", "REC", "TGT", "LONGREC", "RUSHY", "RUSH", "TD"], TE: ["RECY", "REC", "TGT", "LONGREC", "TD"], K: ["FGM", "KPTS"] };
  // Shares of the throws and runs are of the team's, in games he plays.
  const DIALS = [{ key: "snaps", label: "Snaps", unit: "%", min: 0, max: 100, pos: ["RB", "WR", "TE"] }, { key: "targets", label: "Share of throws", unit: "%", min: 0, max: 60, pos: ["RB", "WR", "TE"] }, { key: "carries", label: "Share of called runs", unit: "%", min: 0, max: 95, pos: ["RB", "WR", "QB"] }];
  const [RUN, PASS, , SCRAMBLE, KNEEL, SPIKE, , FIELD_GOAL] = Array(8).keys(), COMPLETE = 1, INTERCEPTED = 4, GOOD = 6, TOUCHDOWN = 1, DEFENSIVE_TOUCHDOWN = 2;
  const NOTE = "Players and team strength are as of today. There is no weather in it, and no betting line unless you type one.";
  const clamp = (v, a, b) => Math.min(Math.max(v, a), b), sum = v => v.reduce((a, b) => a + b, 0), logit = p => { p = clamp(p, .005, .995); return Math.log(p / (1 - p)); }, back = x => 1 / (1 + Math.exp(-x));
  const given = v => v !== null && v !== undefined && v !== "" && Number.isFinite(+v);

  async function teams(get) {
    const file = await get("whatif-players.json");
    return { as_of: file.as_of, teams: Object.fromEntries(Object.keys(file.teams).sort().map(t => [t, {}])) };
  }

  // What each side's offense needs to score as our ratings expect, in points of quality.
  const need = (file, home, away, neutral) => { const h = file.teams[home], a = file.teams[away], q = file.quality, half = neutral ? 0 : q.home / 2; return [q.base + h.quality[0] + a.quality[1] + half, q.base + a.quality[0] + h.quality[1] - half]; };
  // Team shifts of a pair, [home offense, away offense], the same sums as sim/models/teams.py and strength.py make.
  function shifts(file, home, away, neutral, quality = need(file, home, away, neutral)) {
    const h = file.teams[home], a = file.teams[away], half = neutral ? 0 : .5, out = {}, by = file.quality.shifts;
    for (const k of new Set([...Object.keys(file.drift), ...Object.keys(by)]))
      out[k] = [[h, a, half], [a, h, -half]].map(([o, d, s], i) => (file.drift[k] || 0) + (o.off[k] || 0) + (d.def[k] || 0) + s * (file.home[k] || 0) + quality[i] * (by[k] || 0));
    return out;
  }

  const withShare = (p, share) => ({ ...p, share, row: Math.min(Math.floor(share * BINS), BINS - 1) + (p.row >= BINS ? BINS : 0) });
  // How much of the ball a player gets when he plays, against everyone else as likely as they are to play.
  const weight = (p, k) => p.group === "QB" ? k === "carries" && p.lead ? p.share * p[k] : 0 : p.share * p[k];

  // A team's players after the choices: who sits, who surely plays, what that does to everyone else's work, and then what was typed in.
  function squad(team, choices = {}) {
    // Picking a quarterback means he starts: whoever is ahead of him sits, unless he was picked too.
    const line = team.players.filter(p => p.group === "QB"), picked = line.findLastIndex(p => choices[p.id]?.play === "in");
    choices = { ...choices, ...Object.fromEntries(line.slice(0, Math.max(picked, 0)).filter(p => choices[p.id]?.play !== "in").map(p => [p.id, { play: "out" }])) };
    const of = p => choices[p.id] || {}, moves = team.players.map(p => team.moves[p.id]?.[of(p).play]).filter(Boolean);
    let players = team.players.map(p => {
      const play = of(p).play, active = play === "in" ? 1 : play === "out" ? 0 : p.active, move = [0, 1, 2].map(k => sum(moves.map(m => m[p.id]?.[k] || 0)));
      if (p.group === "QB" || !move.some(Boolean)) return { ...p, active };
      return { ...withShare(p, back(logit(p.share) + move[0])), active, targets: p.targets * Math.exp(move[1]), carries: p.carries * Math.exp(move[2]) };
    });
    // Nobody left at quarterback: the last one listed plays.
    const passers = players.filter(p => p.group === "QB");
    if (passers.length && passers.every(p => p.active === 0)) passers.at(-1).active = 1;
    // The simulator puts the first one listed in when nobody is healthy, so when he was ruled out someone else must always be ready.
    else if (passers.length && of(passers[0]).play === "out") passers.findLast(p => p.active > 0).active = 1;
    const lead = passers.find(p => p.active > 0);
    if (lead) lead.lead = true;
    // Snaps typed in for one player come from, or go to, the others at his position.
    for (const g of ["RB", "WR", "TE"]) {
      const mine = players.filter(p => p.group === g && p.active > 0), set = mine.filter(p => given(of(p).snaps)), rest = mine.filter(p => !given(of(p).snaps));
      if (!set.length) continue;
      const told = new Map(set.map(p => [p.id, clamp(of(p).snaps / 100, .001, .995)])), left = sum(mine.map(p => p.share * p.active)) - sum(set.map(p => told.get(p.id) * p.active));
      let low = -8, high = 8;
      const at = x => sum(rest.map(p => back(logit(p.share) + x) * p.active));
      for (let i = 0; i < 40; i++) { const mid = (low + high) / 2; if (at(mid) < left) low = mid; else high = mid; }
      const x = clamp((low + high) / 2, -3, 3);
      players = players.map(p => told.has(p.id) ? withShare(p, told.get(p.id)) : rest.includes(p) ? withShare(p, back(logit(p.share) + x)) : p);
    }
    for (const k of ["targets", "carries"]) {
      const set = players.filter(p => p.active > 0 && given(of(p)[k]) && (p.group !== "QB" || k === "carries" && p.lead));
      if (!set.length) continue;
      const told = set.map(p => clamp(of(p)[k] / 100, 0, .95)), most = Math.min(1, .97 / Math.max(sum(told), 1e-9)), others = sum(players.filter(p => !set.includes(p)).map(p => weight(p, k) * p.active)), all = sum(told) * most;
      players = players.map(p => { const i = set.indexOf(p); return i < 0 ? p : { ...p, [k]: Math.max(told[i] * most * others / (1 - all) / p.share, 1e-7) }; });
    }
    return { players, kicker: team.kicker, kicker_id: team.kicker_id };
  }

  function rolesOf(s) {
    const pct = v => Math.round(v * 100), out = {};
    for (const p of s.players) {
      const part = k => { const own = weight(p, k), rest = sum(s.players.filter(q => q !== p).map(q => weight(q, k) * q.active)); return pct(own / Math.max(own + rest, 1e-9)); };
      out[p.id] = p.group === "QB" ? { carries: part("carries") } : { snaps: pct(p.share), targets: part("targets"), carries: part("carries") };
    }
    return out;
  }
  const roles = (match, players = {}) => Object.assign({}, ...match.teams.map(t => rolesOf(squad(match.file.teams[t.team], players))));

  async function load(get, home, away, { neutral = false } = {}) {
    const file = await get("whatif-players.json");
    if (file.schema !== 1 || !file.teams[home] || !file.teams[away] || home === away) throw new Error("Pick two different teams.");
    const engine = await get(file.engine), match = { file, engine, home, away, neutral, as_of: file.as_of, teams: [home, away].map(team => ({ team })) }, now = roles(match);
    // A backup quarterback only plays when everyone ahead of him is out.
    for (const t of match.teams) { let free = 1; t.players = file.teams[t.team].players.map(p => { const chance = p.group === "QB" ? free * p.active : p.active; if (p.group === "QB") free *= 1 - p.active; return { id: p.id, name: p.name, pos: p.pos, chance, note: p.status || "", dials: now[p.id] }; }); }
    return match;
  }

  // One game's box score by player number, counted with the rules of sim/export/stats.py. kickers: each side's number.
  function count(plays, box, kickers = []) {
    const add = (who, stat, v = 1) => { if (who != null && box[who]) box[who][stat] = (box[who][stat] || 0) + v; }, most = (who, stat, v) => { if (box[who]) box[who][stat] = Math.max(box[who][stat] ?? -99, v); };
    for (const p of plays) {
      const td = p.scored === TOUCHDOWN && p.kind <= SPIKE;
      if (p.kind === PASS || p.kind === SPIKE) add(p.passer, "ATT");
      if (p.kind === PASS) add(p.who, "TGT");
      if (p.kind === PASS && p.result === INTERCEPTED) add(p.passer, "INT");
      if (p.kind === PASS && p.result === COMPLETE) { add(p.passer, "CMP"); add(p.passer, "PASSY", p.gain); add(p.who, "REC"); add(p.who, "RECY", p.gain); most(p.who, "LONGREC", p.gain); if (td) { add(p.passer, "PASSTD"); add(p.who, "TD"); } }
      if (p.kind === RUN || p.kind === SCRAMBLE || p.kind === KNEEL) { add(p.who, "RUSH"); add(p.who, "RUSHY", p.gain); most(p.who, "LONGRUSH", p.gain); if (td) add(p.who, "TD"); }
      if (p.kind === FIELD_GOAL && p.result === GOOD) { add(p.who, "FGM"); add(p.who, "KPTS", 3); }
      if ((p.scored === TOUCHDOWN || p.scored === DEFENSIVE_TOUCHDOWN) && p.extra === 1) add(kickers[p.to], "KPTS");
    }
  }

  async function games(game, n, tell, each) {
    for (let i = 0; i < n;) {
      for (const until = Date.now() + 40; i < n && Date.now() < until; i++) each(game.play(1 + i));
      tell(i / n);
      await new Promise(r => setTimeout(r));
    }
  }

  // Numbers are for the games he plays in, as a bet on him is off when he doesn't.
  async function play(match, { players = {}, lines = {} } = {}, tell = () => {}, n = GAMES) {
    const { file, engine, home, away, neutral } = match, squads = [home, away].map(t => squad(file.teams[t], players));
    const base = { playoff: false, pull: file.pull, weather: null, win: engine.edges.map(() => null).concat(null), sides: squads }, ready = q => SimEngine.prepare(engine, { ...base, shifts: shifts(file, home, away, neutral, q) });
    // A backup who starts costs his team more than his own numbers say.
    let quality = need(file, home, away, neutral).map((q, i) => q + (file.teams[[home, away][i]].backups?.[squads[i].players.find(p => p.lead)?.id] || 0)), part = 0;
    const aimed = given(lines.spread) || given(lines.total), work = n + (aimed ? AIM * ROUNDS : 0), say = m => f => { tell((part + f * m) / work); if (f === 1) part += m; };
    // A game line typed in: both offenses are moved, with these players on the field, until the simulated score fits it. A half left empty stays ours.
    if (aimed) {
      let goal = null;
      for (let r = 0; r < ROUNDS; r++) {
        const got = [0, 0];
        await games(ready(quality), AIM, say(AIM), g => { got[0] += g.score[0] / AIM; got[1] += g.score[1] / AIM; });
        const by = given(lines.spread) ? -lines.spread : got[0] - got[1], total = given(lines.total) ? +lines.total : got[0] + got[1];
        goal ??= [Math.max((total + by) / 2, 1), Math.max((total - by) / 2, 1)];
        quality = quality.map((q, i) => clamp(q + (goal[i] - got[i]) / RESPONSE * (r ? .7 : 1), -40, 40));
      }
    }
    // Each side's kicker is numbered after its players.
    const people = squads.flatMap((s, side) => [...s.players.map((p, slot) => ({ ...p, side, slot })), { id: s.kicker_id, name: s.kicker, pos: "K", group: "K", side }]), kickers = [0, 1].map(s => people.findIndex(p => p.group === "K" && p.side === s));
    const seen = people.map(p => Object.fromEntries(OF[p.group].map(k => [k, []]))), score = [[], []];
    await games(ready(quality), n, say(n), g => {
      const box = people.map(() => ({}));
      count(g.plays, box, kickers); score[0].push(g.score[0]); score[1].push(g.score[1]);
      people.forEach((p, j) => { if (p.group === "K" ? p.id : g.played[p.side][p.slot]) for (const k in seen[j]) seen[j][k].push(Math.round((box[j][k] || 0) * (p.factors?.[k] ?? 1))); });
    });
    const dials = Object.assign({}, ...squads.map(rolesOf)), mean = v => sum(v) / v.length, margin = score[0].map((h, i) => h - score[1][i]), total = score[0].map((h, i) => h + score[1][i]);
    // A line that was typed in is shown as typed, not as the last decimal of the games.
    return { games: n, score, margin: given(lines.spread) ? -lines.spread : margin, total: given(lines.total) ? +lines.total : total, win: mean(margin.map(m => m > 0 ? 1 : m === 0 ? .5 : 0)), players: people.flatMap((p, j) => { const got = Object.values(seen[j])[0].length; return got < n * (p.group === "QB" ? BACKUP : .02) ? [] : [{ id: p.id, name: p.name, pos: p.pos, side: p.side, plays: got / n, stats: seen[j], dials: dials[p.id] || {} }]; }) };
  }

  return { league: "nfl", GAMES, STATS, DIALS, NOTE, teams, load, roles, play, shifts, squad, count };
})();
if (typeof module !== "undefined") module.exports = WhatifNfl;
