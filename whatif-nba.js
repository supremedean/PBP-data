// The NBA side of the "What if" page: any two teams with any players in or out. whatif-page.js draws the page and says what it asks for.
// Minutes, rates and the lines come out as nba/players.py and nba/strength.py would have them, so a change there must be made here too.
// nba/tests/test_whatif.py compares the two. The files are made by nba/whatif.py, see "What if with players, NBA" in sim/export/FORMAT.md.
const WhatifNba = (() => {
  const Engine = typeof module === "undefined" ? typeof NbaEngine === "undefined" ? null : NbaEngine : require("./nba-engine.js");
  const FORMAT = 1, TWO = 0, THREE = 1, TRIP = 2, AST = 4, STL = 5, FG2 = 10, FG3 = 11, FT = 12, OWN2 = 13, OWN3 = 14, AND1 = 15;
  const clamp = (v, a, b) => v < a ? a : v > b ? b : v, sum = list => list.reduce((a, b) => a + b, 0), dot = (a, b) => a.reduce((n, v, i) => n + v * b[i], 0);
  const expit = x => 1 / (1 + Math.exp(-x));
  // Places in order of falling value, the first of equals first.
  const ranked = list => list.map((v, i) => i).sort((a, b) => list[b] - list[a] || a - b);

  // ---------- decision trees ----------
  function run([feature, cut, left, right, value], x) {
    let out = 0;
    for (let t = 0; t < feature.length; t++) {
      const f = feature[t], c = cut[t], l = left[t], r = right[t];
      let at = 0;
      while (l[at] !== at) at = x[f[at]] <= c[at] ? l[at] : r[at];
      out += value[t][at];
    }
    return out;
  }
  const factor = (set, x) => Math.exp(run(set.trees, x)) * set.level;

  // ---------- what is known of a team when these men are there: features.State.before ----------
  function before(home, club, team, here, odds) {
    const men = team.players.filter(p => here.has(p.id)), out = team.players.filter(p => !here.has(p.id)), group = p => "GFC".indexOf(p.pos);
    const gone = [...team.left.gone], volume = [...team.left.volume];
    for (const p of out) if (p.regular >= 10) { gone[group(p)] += p.regular; if (p.evidence) p.sums.forEach((v, i) => { volume[i] += v / p.evidence * p.slow; }); }
    const extra = gone.map((v, i) => v - team.missing[i]), known = team.players.filter(p => p.ours), inside = known.filter(p => here.has(p.id) && p.slow >= 20 && p.away);
    const lost = [...team.left.men, ...known.filter(p => !here.has(p.id) && p.slow >= 12).map(p => [group(p), p.slow, p.away])];
    const mine = men.map(p => p.slow * (p.moved ? .7 : 1)), rank = ranked(mine);
    return men.map((p, i) => {
      const g = group(p), tally = (list, f) => sum(list.map(f));
      return { ...p, group: g, base: home.base[g], moved: +p.moved, gone_same: extra[g], gone_other: sum(extra) - extra[g], back_to_back: 0, absent: volume, newly_absent: volume.map((v, k) => v - team.absent[k]), ...odds,
        new_same: tally(lost, ([h, m, n]) => h === g && !n ? m : 0), new_other: tally(lost, ([h, m, n]) => h !== g && !n ? m : 0), old_same: tally(lost, ([h, m, n]) => h === g && n ? m : 0), old_other: tally(lost, ([h, m, n]) => h !== g && n ? m : 0),
        back_same: tally(inside, q => q !== p && group(q) === g ? q.slow : 0), back_other: tally(inside, q => q !== p && group(q) !== g ? q.slow : 0),
        rank: rank.indexOf(i), own_away: p.away ?? 10, regulars: mine.filter(m => m >= 24).length, ahead: tally(men, (q, k) => group(q) === g && mine[k] > mine[i] ? mine[k] : 0), same_group: men.filter((q, k) => group(q) === g && mine[k] >= 12).length };
    });
  }
  // features.State.expected: for his teammates a man who will more likely sit out than play is out.
  function expected(home, club, team, chance, odds) {
    const all = team.players.filter(p => chance[p.id] > 0), likely = new Set(all.filter(p => chance[p.id] >= .5).map(p => p.id)), out = new Map(before(home, club, team, new Set(all.map(p => p.id)), odds).map(f => [f.id, f]));
    if (likely.size < all.length) for (const f of before(home, club, team, likely, odds)) out.set(f.id, f);
    return all.map(p => ({ ...out.get(p.id), chance: chance[p.id] }));
  }

  // ---------- minutes and rates: nba/players.py and nba/rates.py ----------
  function rates(m, f) {
    const S = m.S, { prior, shots } = m.player, out = Array(16).fill(0), rate = (stat, k) => (f.sums[S[stat]] + k * f.base[S[stat]]) / (f.evidence + k);
    [["two", "two_a"], ["three", "three_a"], ["trip", "fta"], ["tov", "tov"], ["ast", "ast"], ["stl", "stl"], ["blk", "blk"], ["orb", "orb"], ["drb", "drb"], ["pf", "pf"]].forEach(([name, stat], i) => { out[i] = rate(stat, prior[name]); });
    const drawn = out[TRIP] / Math.max(1e-6, out[TWO] + .3 * out[THREE]);
    out[TRIP] *= m.form.trip;
    [["fg2", "two_m", "two_a", FG2], ["fg3", "three_m", "three_a", FG3], ["ft", "ftm", "fta", FT]].forEach(([name, made, tried, at]) => {
      const league = f.base[S[tried]] ? f.base[S[made]] / Math.max(1e-9, f.base[S[tried]]) : .5;
      out[at] = clamp((f.shooting[S[made]] + shots[name] * league) / (f.shooting[S[tried]] + shots[name]), .05, .97);
    });
    const handle = out[AST] * 36;
    out[OWN2] = clamp(.24 + .055 * handle, .1, .85); out[OWN3] = clamp(.02 + .033 * handle, .02, .6); out[AND1] = clamp(.082 * drawn / .33, .02, .2);
    return out;
  }
  const scored = (r, trip) => [2 * r[TWO] * r[FG2] + 3 * r[THREE] * r[FG3], r[TRIP] / trip * r[FT]];
  function multipliers(m, feats, own, allowed, all) {
    const { S, form, stats, windows } = m, names = Object.keys(form.columns), at = names.map(n => m.R[n]), box = names.map(n => S[form.columns[n]]), minutes = sum(feats.map(f => f.slow)), team = at.map(k => sum(feats.map((f, i) => f.slow * own[i][k])) / Math.max(1, minutes));
    return feats.map((f, i) => {
      const mine = at.map(k => own[i][k]);
      const x = [...m.facts.minutes.map(k => f[k]), all ?? form.total, ...mine, ...mine.map((v, k) => v / Math.max(f.base[box[k]], 1e-6)), ...team, ...f.absent, ...f.newly_absent, ...allowed.slice(0, stats.length),
        ...windows.flatMap((_, w) => mine.map((v, k) => (f.windows[w][1 + box[k]] + form.steady * v) / (f.windows[w][0] + form.steady) / Math.max(v, 1e-6)))];
      const out = Array(16).fill(1);
      names.forEach((n, k) => { out[at[k]] = clamp(factor(m.volume[n], x), form.low, form.high); });
      const now = own[i].map((v, k) => v * out[k]), [field, line] = scored(now, form.trip), points = field + line;
      const lately = windows.map((_, w) => { const v = f.windows[w]; return (2 * v[1 + S.two_m] + 3 * v[1 + S.three_m] + v[1 + S.ftm] + form.steady * points) / (v[0] + form.steady) / Math.max(points, 1e-3); });
      const wanted = factor(m.points, [...m.seen.map(k => x[k]), now[FG2], now[FG3], now[FT], points, ...lately]) * points;
      out[FG2] = out[FG3] = clamp((wanted - line) / Math.max(field, 1e-3), form.cold, form.hot);
      return out;
    });
  }
  function interp(x, xs, ys) { if (x <= xs[0]) return ys[0]; for (let i = 1; i < xs.length; i++) if (x <= xs[i]) return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1]); return ys.at(-1); }
  // players.surprise: what makes a man's minutes harder to foresee than those of others who play as many.
  function wider(more, f, minutes) {
    if (!more) return 1;  // files from before 31 December 2026
    const { weight, usual } = more;
    const x = [Math.min(Math.abs(minutes - f.slow), 12) / 5, Math.min(Math.abs(f.last_game - f.slow), 20) / 10, Math.min(f.new_same + f.new_other, 80) / 40, Math.min(Math.abs(f.fast - f.slow), 15) / 3];
    return Math.exp(dot(weight, x.map((v, i) => v - usual[i])));
  }
  // One team as nba-engine.js wants it.
  // fixed: minutes set by the reader, by player id. His teammates share what is left.
  function side(m, home, feats, allowed, all, fixed = {}) {
    const P = m.player;
    let min = feats.map(f => clamp(run(m.minutes.trees, (m.facts.usual || m.facts.minutes).map(k => f[k])) / m.minutes.models, 2, 40));
    let play = feats.map(f => {
      const a = f.slow * (48 - f.slow) / 576;
      return expit(dot([1, f.fast, f.slow, f.mean, f.started, f.gone_same * a, f.gone_other * a, f.gone_same, f.gone_other, f.moved, Math.min(f.away_days, 30) * f.slow / 30, f.back_to_back * f.slow / 30, Math.max(f.slow - 30, 0), Math.max(f.fast - 34, 0), f.played, f.last_game], P.play)) * f.chance;
    });
    const set = feats.map(f => fixed[f.id] != null);
    feats.forEach((f, i) => { if (set[i]) { min[i] = fixed[f.id]; play[i] = f.chance; } });
    const keep = ranked(min.map((v, i) => set[i] ? 1000 + v : v * play[i])).slice(0, P.last), own = feats.map(f => rates(m, f)), times = multipliers(m, feats, own, allowed, all);
    min = keep.map(i => min[i]); play = keep.map(i => play[i]);
    for (let k = 0; k < 4; k++) {
      const room = min.map((v, i) => set[keep[i]] ? 0 : Math.max(v, 1) * (41 - v)), all = dot(room, play), short = 240 - dot(min, play);
      min = min.map((v, i) => set[keep[i]] ? v : clamp(v + room[i] / Math.max(all, 1e-9) * short, 1, 39));
    }
    return { shot: 0, turnovers: 1, trips: 1, threes: 1, players: keep.map((i, k) => {
      const f = feats[i], rate = own[i].map((v, n) => v * times[i][n]);
      rate[STL] *= home.steals ?? 1;
      for (const n of [OWN2, OWN3]) rate[n] = clamp(1 - (1 - rate[n]) * (home.assisted || P.assisted) / P.assisted, 0, 1);
      return { key: f.id, name: f.name, minutes: min[k], spread: interp(min[k], P.spread_at, P.spread) * P.closer * wider(P.spread_more, f, min[k]), starter: clamp(f.started, .02, .98), play: play[k] / Math.max(f.chance, 1e-6), fit: f.chance, rates: rate };
    }) };
  }
  // own: [home spread, total] of our own once we have them. rest: days since each team's last game. fixed: see side().
  function setup(m, home, clubs, teams, chance, own, { rest, fixed } = {}) {
    const odds = own ? [{ favored: -own[0], gap: Math.abs(own[0]) }, { favored: own[0], gap: Math.abs(own[0]) }] : Array(2).fill({ favored: 0, gap: 6 });
    return { ...m.engine, pace: 1 + m.player.pace * (teams[0].made.at(-1) + teams[1].made.at(-1) - 2), sides: [0, 1].map(j => side(m, home, expected(home, clubs[j], teams[j], chance[j], { ...odds[j], back_to_back: +((rest || [home.rest, home.rest])[j] < 1.6) }), teams[1 - j].allowed, own?.[1], fixed)) };
  }
  // nba/strength.py: today's lineup less the one the team has been playing, in points of margin and of total.
  function change(m, team, players) {
    if (!team.usual) return [0, 0];
    const worth = new Map(team.players.map(p => [p.id, p.worth])), time = players.map(p => p.minutes * p.play * p.fit), all = sum(time);
    return [0, 1].map(k => sum(players.map((p, i) => time[i] * worth.get(p.key)[k])) * 240 / all - team.usual[k]);
  }
  // What the ratings, a rough simulation and the lineups say together, as [home spread, total]. set is the setup of the rough simulation.
  function lines(m, home, clubs, teams, set, sims, neutral, rest = [home.rest, home.rest]) {
    const { average, home: court } = home.rating, edge = neutral ? 0 : court / 2, h = average + clubs[0].scores + clubs[1].allows + edge, a = average + clubs[1].scores + clubs[0].allows - edge, late = rest.map(r => +(r < 1.6)), [x, y] = [0, 1].map(j => change(m, teams[j], set.sides[j].players));
    return [-dot(m.rating.margin, [+!neutral, h - a, sims[0] - sims[1], ...late, Math.min(rest[0], 4) - Math.min(rest[1], 4)]) - x[0] + y[0], dot(m.rating.total, [1, h + a, sims[0] + sims[1], late[0] + late[1], 0]) + x[1] + y[1] + (m.rating.luck || 0) * ((clubs[0].luck || 0) + (clubs[1].luck || 0))];
  }

  // ---------- playing ----------
  const PROPS = { PTS: ["PTS"], REB: ["REB"], AST: ["AST"], "3PM": ["3PM"], PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"], STL: ["STL"], BLK: ["BLK"], "S+B": ["STL", "BLK"], TOV: ["TOV"] };
  const DIALS = [{ key: "minutes", label: "Minutes", min: 1, max: 44 }];
  const ROUGH = 1000, TRIALS = [250, 250, 1000], GAMES = 2000, SLOPE = 47;
  const SHOWN = [[TWO, "FGA", "3PA"], [THREE, "3PA"], [TRIP, "FTA"], [3, "TOV"], [AST, "AST"], [5, "STL"], [6, "BLK"], [7, "ORB"], [8, "REB", "ORB"], [9, "PF"]];
  // project.anchor and share_out: shifts both teams' shooting until the average score is [home, away], and keeps each man at his own share of his team.
  function correct(set, want, first, trial, aim, share) {
    const { B, W, scores, total, games, n } = trial, miss = [0, 1].map(j => want[j] - scores[j] / n), both = (miss[0] + miss[1]) / 2;
    if (first && share) { set.pace *= 1 + share * both / 114; miss[0] -= share * both; miss[1] -= share * both; }
    let id = 0;
    set.sides.forEach((s, j) => {
      s.shot += miss[j] / SLOPE;
      const from = id, got = (i, stat, less) => total[(from + i) * W + B[stat]] - (less ? total[(from + i) * W + B[less]] : 0), minutes = s.players.map((p, i) => got(i, "SEC") / 60);
      s.players.forEach((p, i) => { p.minutes = clamp(p.minutes + (games[from + i] > 30 ? aim[j][i].minutes - minutes[i] / games[from + i] : 0), 1, 44); });
      for (const [k, stat, less] of SHOWN) {
        const did = s.players.map((p, i) => got(i, stat, less)), should = s.players.map((p, i) => aim[j][i].rates[k] * minutes[i]), size = sum(did) / Math.max(sum(should), 1e-9);
        s.players.forEach((p, i) => { p.rates[k] *= clamp((should[i] * size + 20) / (did[i] + 20), .5, 2); });
      }
      id += s.players.length;
    });
  }
  // Calls each(result) for n games, in short bursts so that the page keeps answering.
  async function games(set, n, seeds, each, step) {
    const g = Engine.prepare(set), now = () => performance.now();
    for (let i = 0; i < n;) {
      for (const until = now() + 40; i < n && now() < until; i++) each(g.box(seeds()), i);
      step(Math.min(40, n));
      await new Promise(r => setTimeout(r));
    }
  }
  async function trial(set, n, seeds, step) {
    const W = Engine.BOX.length, B = Object.fromEntries(Engine.BOX.map((k, i) => [k, i])), men = set.sides[0].players.length + set.sides[1].players.length, total = new Float64Array(men * W), played = new Int32Array(men), scores = [0, 0];
    await games(set, n, seeds, r => { scores[0] += r.score[0]; scores[1] += r.score[1]; for (let i = 0; i < total.length; i++) total[i] += r.box[i]; for (let i = 0; i < men; i++) if (r.box[i * W + B.SEC] > 0) played[i]++; }, step);
    return { B, W, total, games: played, scores, n };
  }
  // match: what load() gave. want.players: { id: { play: "in" or "out", minutes } }; everyone else comes as he is listed.
  // want.lines: { spread (home), total }, and what is missing is the model's own. progress(share done).
  async function play(match, want = {}, progress = () => {}, { rough = ROUGH, trials = TRIALS, count = GAMES, seed = 1 } = {}) {
    const { model: m, home, clubs, teams, neutral, rest } = match, said = p => want.players?.[p.id] || {}, given = want.lines || {}, fixed = {};
    const chance = teams.map(t => Object.fromEntries(t.players.map(p => { const { play: how, minutes } = said(p); if (how !== "out" && minutes) fixed[p.id] = clamp(minutes, DIALS[0].min, DIALS[0].max); return [p.id, how === "out" ? 0 : how === "in" || minutes ? 1 : p.chance]; })));
    for (const j of [0, 1]) if (teams[j].players.filter(p => chance[j][p.id] >= .5).length < 8) throw new Error(`${clubs[j].name} need at least eight players.`);
    for (const j of [0, 1]) if (sum(teams[j].players.map(p => fixed[p.id] || 0)) > 235) throw new Error(`${clubs[j].name} have only 240 minutes to share. Lower a player's minutes.`);
    let done = 0, next = seed;
    const all = rough + sum(trials) + count, seeds = () => Math.imul(next++, 2654435761) >>> 0;
    const stage = async (set, n) => { let k = 0; const t = await trial(set, n, () => { k++; return seeds(); }, () => progress((done + k) / all)); done += n; return t; };
    const plan = { rest, fixed }, start = setup(m, home, clubs, teams, chance, undefined, plan), first = await stage(start, rough);
    const model = lines(m, home, clubs, teams, start, first.scores.map(v => v / rough), neutral, rest), own = [given.spread ?? model[0], given.total ?? model[1]], set = setup(m, home, clubs, teams, chance, own, plan);
    const aim = set.sides.map(s => s.players.map(p => ({ minutes: p.minutes, rates: [...p.rates] }))), goal = [(own[1] - own[0]) / 2, (own[1] + own[0]) / 2];
    for (let k = 0; k < trials.length; k++) correct(set, goal, k === 0, await stage(set, trials[k]), aim, m.player.pace_share);
    const W = Engine.BOX.length, at = k => Engine.BOX.indexOf(k), sec = at("SEC"), men = set.sides.flatMap((s, j) => s.players.map(p => ({ id: p.key, name: p.name, side: j, seconds: 0, stats: Object.fromEntries(Object.keys(PROPS).map(k => [k, []])) }))), score = [[], []], parts = Object.entries(PROPS).map(([k, list]) => [k, list.map(at)]);
    let k = 0;
    await games(set, count, () => { k++; return seeds(); }, r => {
      score[0].push(r.score[0]); score[1].push(r.score[1]);
      men.forEach((p, i) => { const row = i * W; if (r.box[row + sec] > 0) { p.seconds += r.box[row + sec]; for (const [name, list] of parts) { let v = 0; for (const x of list) v += r.box[row + x]; p.stats[name].push(v); } } });
    }, () => progress((done + k) / all));
    return { games: count, home: goal[0], away: goal[1], margin: -own[0], total: own[1], score, players: men.map(({ seconds, ...p }) => ({ ...p, dials: { minutes: seconds / 60 / Math.max(1, p.stats.PTS.length) }, plays: p.stats.PTS.length / count })) };
  }

  // ---------- files ----------
  function ready(m) {
    if (m.format !== FORMAT) throw new Error("This page is out of date. Reload it and try again.");
    const place = list => Object.fromEntries(list.map((k, i) => [k, i]));
    return { ...m, S: place(m.stats), R: place(m.rates), seen: m.facts.points.map(k => m.facts.rates.indexOf(k)).filter(k => k >= 0) };
  }
  let model = null;
  // get(path) reads a file of data/sim-nba.
  const teams = get => get("whatif/index.json");
  async function load(get, home, away, { neutral = false, rest } = {}) {
    const index = await teams(get), at = [home, away];
    if (index.format !== FORMAT) throw new Error("This page is out of date. Reload it and try again.");
    const [h, a, m] = await Promise.all([...at.map(k => get(`whatif/${k}.json`).then(t => ({ ...t, players: [...t.players].sort((x, y) => y.slow - x.slow) }))), model?.id === index.model ? model : get("whatif/model.json").then(ready)]);
    model = m;
    return { as_of: index.as_of, home: index, clubs: at.map(k => index.teams[k]), teams: [h, a], model: m, neutral, rest: rest || [index.rest, index.rest] };
  }
  return { league: "nba", FORMAT, GAMES, STATS: Object.keys(PROPS), DIALS, teams, load, play, ready, setup, lines, correct, trial };
})();
if (typeof module !== "undefined") module.exports = WhatifNba;
