// Plays one simulated game in the visitor's browser. The same engine as sim/engine/game.py and cast.py, one game at a time,
// so a change there must be made here too. sim/tests/test_rerun.py compares the two.
// prepare(engine, setup) takes the files described under "Playing a game again" in sim/export/FORMAT.md.
// prepare(engine, setup, live) plays the rest of a game under way. See "The rest of a live game" there.
const SimEngine = (() => {
  const FORMAT = 1;
  const [RUN, PASS, SACK, SCRAMBLE, KNEEL, SPIKE, PUNT, FIELD_GOAL, KICKOFF, FREE_KICK, ONSIDE, PENALTY] = Array(12).keys();
  const [PLAIN, COMPLETE, INCOMPLETE, THROWAWAY, INTERCEPTED, FUMBLE_LOST, GOOD, NO_GOOD] = Array(8).keys();
  const [NONE, TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY] = Array(5).keys();
  const MAX_STEPS = 400, LAST_SNAP = 3, NOBODY = -1;
  const clamp = (v, a, b) => v < a ? a : v > b ? b : v;
  const atOrBelow = (edges, v) => { let n = 0; while (n < edges.length && edges[n] <= v) n++; return n; };  // searchsorted, side right
  const below = (edges, v) => { let n = 0; while (n < edges.length && edges[n] < v) n++; return n; };       // searchsorted, side left

  // ---------- chance ----------
  // sfc32: small, fast and good enough for games. Returns numbers from 0 up to, but not including, 1.
  function source(seed) {
    let a = 0x9e3779b9, b = 0x243f6a88, c = seed >>> 0, d = 1;
    const next = () => { const t = (a + b | 0) + d | 0; d = d + 1 | 0; a = b ^ b >>> 9; b = c + (c << 3) | 0; c = (c << 21 | c >>> 11) + t | 0; return (t >>> 0) / 4294967296; };
    for (let i = 0; i < 15; i++) next();
    return next;
  }
  const normal = r => Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(2 * Math.PI * r());
  // Marsaglia and Tsang's method, average equal to the shape.
  function gamma(r, shape) {
    if (shape < 1) return gamma(r, shape + 1) * Math.pow(1 - r(), 1 / shape);
    const d = shape - 1 / 3, c = 1 / Math.sqrt(9 * d);
    for (;;) { const x = normal(r), v = (1 + c * x) ** 3; if (v > 0 && Math.log(1 - r()) < .5 * x * x + d - d * v + d * Math.log(v)) return d * v; }
  }
  const tilt = (p, s) => { if (!s) return p; const e = Math.exp(s); return p * e / (1 - p + p * e); };
  const scale = (p, s) => clamp(p * (1 + (1 - p) * s), p / 5, .9);

  // ---------- situations, as in sim/models/situation.py ----------
  const LATE = [40, 75, 120, 200, 300, 420, 600], HALF_END = [20, 40, 55, 75], TWO_MIN = 3, FIRST_LATE = TWO_MIN + 3 * 5, CONTEXTS = FIRST_LATE + 8 * 8;
  const FIELD = [3, 6, 11, 21, 36, 51, 91], DOWN_DISTANCE = 22, N_FIELD = 8, FAR = 5, N_DEPTH = N_FIELD * 8 + N_FIELD - FAR;
  const field = yl => atOrBelow(FIELD, yl);
  function context(q, clock, diff, yl) {
    if (q >= 4) { if (q >= 5 && clock <= 300 && diff === 0) diff = -1; return FIRST_LATE + 8 * (7 - below(LATE, clock)) + atOrBelow([-16, -8, -3, 0, 1, 9, 17], diff); }
    return q === 1 ? 0 : q === 3 ? 2 : clock > 120 ? 1 : TWO_MIN + 3 * (4 - below(HALF_END, clock)) + atOrBelow([51, 71], yl);
  }
  const group = ctx => { if (ctx >= TWO_MIN && ctx < FIRST_LATE) return 1; if (ctx < FIRST_LATE + 8) return 0; const c = (ctx - FIRST_LATE) % 8; return c <= 3 ? 1 : c >= 5 ? 2 : 0; };
  const downDistance = (down, togo) => down === 1 ? atOrBelow([5, 10, 11], togo) : 4 + 6 * (down - 2) + atOrBelow([2, 3, 5, 8, 12], togo);
  function mustScore(q, clock, diff) {
    const late = q >= 5 || q === 4 && clock <= 300, now = q >= 5 || q === 4 && clock <= 120;
    if (now && diff < -3 && diff >= -8) return 2;
    if (late && diff < -3 || q === 4 && clock <= 600 && diff <= -9) return 5;
    if (q >= 4 && clock <= 120 && diff < 0) return 6;
    if (late) return diff === 0 ? 8 : diff < 0 ? 1 : 3;
    return q !== 2 ? 0 : clock <= 8 ? 7 : clock <= 40 ? 4 : 0;
  }
  const fourth = (q, clock, diff, togo, yl) => mustScore(q, clock, diff) * 66 + atOrBelow([3, 6, 11, 21, 31, 38, 43, 51, 61, 76], yl) * 6 + atOrBelow([2, 3, 5, 8, 13], togo);
  const useful = (q, diff) => q === 2 ? 0 : q >= 4 && diff <= 0 && diff >= -3 ? 1 : -1;  // would a field goal help
  function quickKick(q, clock, diff, yl) { const u = useful(q, diff), last = below([4, 6, 10, 20, 40], clock), spot = atOrBelow([21, 36, 46], yl); return u >= 0 && last < 5 && spot < 3 ? 1 + u * 15 + last * 3 + spot : 0; }
  const sudden = (q, diff, drives, down, yl) => q >= 5 && diff === 0 && drives >= 1 && yl <= 36 && down >= 1 && down < 4 ? 1 + 2 * (down - 1) + (yl > 20 ? 1 : 0) : 0;
  function kneel(q, clock, diff, down, yl, toDef) {
    if (q >= 4 && diff > 0 && clock <= 180) { const left = Math.max(4 - down, 0); return 1 + atOrBelow([-60, -20, 0, 40], left * 42 - 36 * Math.min(toDef, left) - clock); }
    return clock <= 120 && (q === 2 || q === 4 && diff === 0) ? 6 + 5 * below([9, 21, 41], clock) + atOrBelow([51, 61, 71, 81], yl) : 0;
  }
  function lastKick(q, clock, diff, yl) { const u = useful(q, diff), now = below([10, 20, 30, 43], clock); return u >= 0 && now < 4 ? 1 + u * 8 + now * 2 + (yl <= 36 ? 1 : 0) : 0; }
  const onside = (q, clock, diff) => q === 4 && diff < 0 && clock <= 600 ? 1 + 3 * below([121, 181, 301], clock) + atOrBelow([-16, -8], diff) : 0;
  const twoPoint = (q, diff) => 41 * (q >= 4 ? 1 : 0) + clamp(diff, -20, 20) + 20;
  // Codes from sim/models/league.py.
  const airCode = air => atOrBelow([0, 4, 8, 12, 16, 21, 31, 41], air);
  const depthCode = (f, down, togo, last) => last && f >= FAR ? N_DEPTH - N_FIELD + f : f * 8 + atOrBelow([4, 8, 11], togo) + 4 * (down >= 3 ? 1 : 0);
  const runCode = (yl, togo) => 3 * field(yl) + (togo <= 1 ? 0 : togo <= 3 ? 1 : 2);
  const catchCode = (air, room) => 6 * atOrBelow([0, 5, 10, 20], air) + atOrBelow([4, 8, 13, 21, 41], room);

  // ---------- files ----------
  function prepare(engine, setup, live) {
    if (engine.schema !== 1 || engine.format !== FORMAT) throw new Error("This page needs a refresh to play games.");
    const flat = (rows, width) => { const all = []; for (const r of rows) for (let k = r[width]; k > 0; k--) all.push(r); return all; };
    const curve = pairs => { const out = new Int16Array(engine.points); let i = 0; for (let j = 0; j < pairs.length; j += 2) { out.fill(pairs[j], i, i + pairs[j + 1]); i += pairs[j + 1]; } return out; };
    const table = t => { const rows = t.rows.map(curve); return t.at.map(i => rows[i]); }, all = (o, f) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, f(v)]));
    const usage = all(engine.usage, t => table(t).map(row => ({ row, mean: row.reduce((a, b) => a + b, 0) / row.length / 1000 }))), e = engine.events;
    const names = [], teams = (live ? setup.sides.map((s, side) => today(s, live.sides[side])) : setup.sides).map((s, side) => {
      const add = name => names.push([name, side ? "away" : "home"]) - 1;
      const players = s.players.map(p => ({ ...p, who: add(p.name), usage: usage[p.group][p.row] })), qbs = players.filter(p => p.group === "QB").length;
      return { players, qbs, now: s.now, kicker: add(s.kicker), split: Object.fromEntries(["targets", "carries"].map(k => {
        const part = players.map((p, j) => p.share * p[k] * (p.group !== "QB" || j === 0 ? 1 : 0)), sum = part.reduce((a, b) => a + b, 0);
        return [k, part.map(v => Math.max(engine.settings.steady[k] * v / sum, .2))];
      })) };
    });
    // A spot nobody has punted from borrows the first punt of the next one, as the engine does.
    const punt = e.punt.map(r => flat(r, 3)); for (let i = punt.length - 1, next = punt.findLast(r => r.length).slice(-1); i >= 0; i--) { if (!punt[i].length) punt[i] = next; next = [punt[i][0]]; }
    const tables = { curves: all(engine.curves, table), rates: engine.rates, logits: engine.logits, settings: engine.settings, edges: engine.edges,
      events: { kickoff: flat(e.kickoff, 3), free: flat(e.free, 3), onside: flat(e.onside, 3), extra: flat(e.extra, 2), flag: e.flag.map(r => flat(r, 3)), punt } };
    // play(seed) returns the final score, every play in the form SimPage.decode gives, and who took the field. The same seed gives the same game.
    return { names, play: seed => new Game(tables, setup, teams, source(seed), live?.start).play() };
  }

  // What a game under way changes about a team: who has played, who is out, who is at quarterback, and who has been getting the ball.
  // `seen` is {name: {targets, carries}}. A player's share of the throws moves from what we expected toward what he has had, as if we had
  // already watched LEARN throws. Fitted on 2022 and 2023.
  const LEARN = { targets: 70, carries: 25 };
  function today({ players, ...rest }, { qb = null, out = [], seen = {} }) {
    players = players.map(p => ({ ...p, active: out.includes(p.name) ? 0 : seen[p.name] || p.name === qb ? 1 : p.active, seen: !!(seen[p.name]?.targets || seen[p.name]?.carries) }));
    let now = players.findIndex(p => p.group === "QB" && p.name === qb);
    // Someone we never listed: an average quarterback.
    if (qb && now < 0) { now = players.filter(p => p.group === "QB").length; players.splice(now, 0, { ...players[Math.max(now - 1, 0)], name: qb, active: 1, shifts: {} }); }
    for (const k of ["targets", "carries"]) {
      const part = players.map(p => p.group === "QB" ? 0 : p.share * p[k]), all = part.reduce((a, b) => a + b, 0), had = players.map(p => p.group === "QB" ? 0 : seen[p.name]?.[k] || 0), n = had.reduce((a, b) => a + b, 0);
      players = players.map((p, j) => { const x = Math.max(part[j] / all, 1e-4); return p.group === "QB" ? p : { ...p, [k]: Math.max(p[k], 1e-4) * (LEARN[k] * x + had[j]) / (LEARN[k] + n) / x }; });
    }
    return { ...rest, players, now: now < 0 ? null : now };
  }

  // ---------- one game ----------
  class Game {
    constructor(t, setup, teams, rand, start) {
      Object.assign(this, { t, teams, rand, playoff: setup.playoff, win: setup.win, pull: setup.pull });
      // Today's form: how far each offense strays from its expected level, and which version of the weather it gets.
      this.shifts = [{}, {}];
      for (const s of [0, 1]) {
        for (const [k, v] of Object.entries(setup.shifts)) this.shifts[s][k] = v[s];
        for (const [k, sd] of Object.entries(t.settings.wobble)) this.shifts[s][k] = (this.shifts[s][k] || 0) + sd * normal(rand);
      }
      if (setup.weather) { const { names, draws } = setup.weather, d = draws[Math.floor(rand() * draws.length)]; names.forEach((k, i) => { for (const s of [0, 1]) this.shifts[s][k] = (this.shifts[s][k] || 0) + d[2 * i + s]; }); }
      this.casts = teams.map(x => this.dress(x));
      this.score = [0, 0]; this.timeouts = [3, 3]; this.quarter = 1; this.clock = 1800;
      this.off = rand() < .5 ? 1 : 0; this.secondHalf = 1 - this.off;
      this.down = this.togo = this.yl = 0; this.kick = 1; this.moving = false; this.drives = 0; this.over = false; this.plays = [];
      if (start) this.resume(start);
    }

    // Picks up a game under way. `running` means the clock is moving before the next snap, `touchdown` is a side whose try is still to come.
    resume({ touchdown, running, ...start }) {
      Object.assign(this, start, { score: [...start.score], timeouts: [...start.timeouts] });
      const played = this.quarter <= 2 ? 1800 - this.clock : this.quarter <= 4 ? 3600 - this.clock : 3600;
      for (const c of this.casts) if (c.now != null) {
        const gone = c.first !== c.now || c.until <= played;
        c.first = c.now; if (gone) c.until = 9999; if (c.second === c.now) c.until = 9999;
      }
      if (touchdown != null) { this.score[touchdown] -= 6; this.touchdown(touchdown); this.finish(false, false); }
      else if (running && this.down) {
        // Somewhere between the last whistle and the next snap.
        this.moving = true;
        const ctx = context(this.quarter, this.clock, this.score[this.off] - this.score[1 - this.off], this.yl);
        this.spend(Math.round(Math.max(this.draw("dt", ctx * 4) - this.draw("dt_live", 0), 0) * this.rand()), 0);
        if (!this.clock) this.finish(false, false);
      }
    }

    // Who is active, each player's share of the snaps, and how the ball is spread around today.
    dress({ players, qbs, split, now }) {
      const { rand, t: { settings } } = this, on = players.map(p => rand() < p.active), share = players.map((p, j) => {
        if (j < qbs) return on[j] ? 1 : 0;
        let x = 0;
        // Whoever has had the ball did play today.
        for (let k = 0; k < (p.seen ? 20 : 1) && !x; k++) x = p.usage.row[Math.floor(rand() * p.usage.row.length)] / 1000;
        return on[j] ? clamp(x + (x > 0 ? p.share - p.usage.mean : 0), 0, 1) : 0;
      });
      // If someone leaves early, the rest play more.
      for (let k = 0; k < 3; k++) { let sum = 0; for (let j = qbs; j < share.length; j++) sum += share[j]; for (let j = qbs; j < share.length; j++) share[j] = Math.min(share[j] * settings.on_field / Math.max(sum, 1), 1); }
      const weight = {};
      ["targets", "carries"].forEach((k, i) => {
        const w = players.map((p, j) => share[j] * p[k] * gamma(rand, split[k][j]) / split[k][j]);
        weight[k] = [w.map(v => v + 1e-9), w.map((v, j) => v * players[j].close[i] + 1e-9)];
      });
      // The first healthy quarterback starts. If he leaves early the next one takes over for good.
      const ready = [...Array(qbs).keys()].filter(j => on[j]), first = ready[0] ?? 0, part = players[0].usage.row[Math.floor(rand() * 1000)] / 1000;
      const second = ready[1] ?? first, until = part < settings.whole_game ? part * 3600 : 9999;
      return { players, qbs, now, weight, first, second, until, played: share.map((v, j) => j < qbs ? j === first || j === second && until < 9999 : v > 0) };
    }

    // -- helpers --
    draw(name, code, u = this.rand()) { const row = this.t.curves[name][code]; return row[Math.floor(u * row.length)]; }
    logit(name, codes, shift = 0) { const c = this.t.logits[name]; let v = c[0][0] + shift; for (let i = 0; i < codes.length; i++) v += c[i + 1][codes[i]]; return 1 / (1 + Math.exp(-v)); }
    rate(name, code = 0) { return this.t.rates[name][code]; }
    chance(p) { return this.rand() < p; }
    any(list) { return list[Math.floor(this.rand() * list.length)]; }
    // Late in the game a leading offense plays below its level and a trailing one above it. Games saved before this was added have no pull.
    shift(name, side) {
      const pull = this.quarter >= 4 && this.pull?.shifts[name] || 0;
      return (this.shifts[side][name] || 0) - (pull && pull * clamp(this.score[side] - this.score[1 - side], -this.pull.cap, this.pull.cap));
    }
    passer(side) { const c = this.casts[side], q = this.quarter, played = q <= 2 ? 1800 - this.clock : q <= 4 ? 3600 - this.clock : 3600; return played < c.until ? c.first : c.second; }
    // Quarterbacks run only while they are in, and are not thrown to.
    pick(what, side, yl, passer = NOBODY) {
      const c = this.casts[side], w = c.weight[what][yl <= 10 ? 1 : 0], can = j => j >= c.qbs || j === passer;
      let sum = 0; for (let j = 0; j < w.length; j++) if (can(j)) sum += w[j];
      let left = this.rand() * sum, last = 0;
      for (let j = 0; j < w.length; j++) if (can(j)) { last = j; if ((left -= w[j]) < 0) return j; }
      return last;
    }
    own(side, slot, name) { return this.casts[side].players[slot].shifts[name] || 0; }

    // Quarters end at zero, and the two-minute warning stops the clock unless the ball is still live.
    spend(seconds, live) {
      const q = this.quarter, c = this.clock, early = q === 1 || q === 3; let now = c - Math.max(seconds, 0);
      if (early) now = Math.max(now, 900);
      if ((q === 2 || q === 4) && c > 120 && now < 120) { now = Math.max(now, Math.min(120, c - live)); this.moving = false; }
      if (early && now === 900) { this.moving = false; this.quarter = q + 1; }
      this.clock = Math.max(now, 0);
    }
    give(side, yl) { this.off = side; this.yl = yl; this.down = 1; this.togo = Math.min(10, yl); }
    kickTo(side, kind = 1) { this.off = side; this.kick = kind; this.down = 0; }

    // Six points and the try, then the other team receives. No try if it could not change the result.
    touchdown(side, defense = false) {
      this.score[side] += 6;
      const lead = this.score[side] - this.score[1 - side], q = this.quarter;
      const settled = q === 4 && this.clock === 0 && (lead > 0 || lead < -2) || q >= 5 && lead > 0 && (this.drives >= 1 || defense || this.clock === 0 && !this.playoff);
      const two = this.chance(this.rate("go_for_two", twoPoint(q, lead))), good = this.rand();
      const got = settled ? 0 : two ? 2 * (good < this.rate("two_good")) : +(good < tilt(this.rate("extra_point"), this.shift("extra_point", side)));
      this.score[side] += got; this.kickTo(1 - side);
      return got;
    }

    // Overtime and end-of-period rules, after the points and the clock are settled.
    finish(ended, defenseScored) {
      const q = this.quarter, extra = q >= 5, apart = this.score[0] !== this.score[1];
      if (extra && ended) this.drives++;
      if (extra && apart && (this.drives >= 2 || defenseScored)) this.over = true;
      if (this.clock > 0 || this.over) return;
      if (q === 2) { this.quarter = 3; this.clock = 1800; this.timeouts = [3, 3]; this.kickTo(this.secondHalf); this.moving = false; return; }
      if (q < 4) return;
      const owed = extra && this.drives < 2 && this.playoff;  // in the playoffs a team still owed a possession gets it in the next period
      if (apart && !owed) this.over = true;
      else if (q === 4) { this.quarter = 5; this.clock = this.playoff ? 900 : 600; this.timeouts = this.playoff ? [3, 3] : [2, 2]; this.kickTo(this.rand() < .5 ? 1 : 0); this.moving = false; }
      else if (!this.playoff) this.over = true;
      else { this.quarter++; this.clock = 900; this.moving = false; }  // carries on from the same spot
    }

    // Home win probability before a snap, as in sim/export/replay.py.
    odds() {
      const q = this.quarter, left = q <= 2 ? this.clock + 1800 : this.clock, w = this.win[q >= 5 ? this.t.edges.length : atOrBelow(this.t.edges, left) - 1];
      if (!w) return .5;
      const lead = this.score[0] - this.score[1], sign = Math.sign(lead), size = Math.abs(lead), ball = this.off ? -1 : 1, spot = ball * (this.down ? (65 - this.yl) / 35 : 0), near = size <= 3 ? 1 : 0;
      const x = [1, lead / 7, sign * Math.min(size, 3) / 3, sign * (size > 3), sign * (size > 8), sign * (size > 16), ball, spot, ball * near, spot * near, ball * (Math.abs(lead + ball * 5) <= 3)];
      return 1 / (1 + Math.exp(-clamp(x.reduce((a, v, i) => a + v * w[i], 0), -30, 30)));
    }

    // The state before a play. finish it with log().
    before() { return { i: this.plays.length, side: this.off, quarter: this.quarter, clock: this.clock, y: this.yl, down: this.down, togo: this.togo, win: this.odds() }; }
    log(p, end, more) {
      Object.assign(p, more, { end, used: p.clock - end });
      p.points = p.scored === THREE ? 3 : p.scored === SAFETY ? 2 : p.scored ? 6 + p.extra : 0;
      p.to = p.scored === SAFETY || p.scored === DEFENSIVE_TOUCHDOWN ? 1 - p.side : p.side; p.score = [...this.score];
      this.plays.push(p);
    }

    play() {
      for (let step = 0; !this.over; step++) { if (step === MAX_STEPS) throw new Error("A simulated game did not finish."); if (this.kick) this.kickoff(); else this.snap(); }
      return { score: [...this.score], plays: this.plays, played: this.casts.map(c => c.played) };
    }

    // -- plays --
    kickoff() {
      const p = this.before(), r = this.off, k = 1 - r, e = this.t.events;
      const kind = this.kick === 2 ? FREE_KICK : this.chance(this.rate("onside", onside(this.quarter, this.clock, this.score[k] - this.score[r]))) ? ONSIDE : KICKOFF;
      const [yl, result, seconds] = this.any(kind === FREE_KICK ? e.free : kind === ONSIDE ? e.onside : e.kickoff), took = result === 2, back = result === 1;
      this.kick = 0; this.moving = false; this.spend(seconds, seconds); this.give(took ? k : r, yl);
      const extra = back ? this.touchdown(r) : 0, end = this.clock;
      this.finish(took || back, false);
      this.log(p, end, { kind, result: PLAIN, scored: back ? TOUCHDOWN : NONE, extra, y: 0, gain: back ? 0 : 100 - yl, down: 0, togo: 0, who: NOBODY, passer: null });
    }

    choose(ctx, g, dd) {
      const o = this.off, q = this.quarter, c = this.clock, d = this.down, y = this.yl, diff = this.score[o] - this.score[1 - o], r = this.rand;
      const win = sudden(q, diff, this.drives, d, y);  // a field goal wins it, so play it safe and kick early
      let kind = r() < (win ? this.rate("sudden_pass", win) : this.logit("passes", [ctx, dd, field(y), g * DOWN_DISTANCE + dd], this.shift("passes", o))) ? PASS : RUN;
      if (d < 4) {
        if (r() < Math.max(this.rate("quick_kick", quickKick(q, c, diff, y)), this.rate("sudden_kick", win))) kind = FIELD_GOAL;
        if (this.moving && r() < this.rate("spike", ctx)) kind = SPIKE;
        if (kind !== FIELD_GOAL && r() < Math.max(this.rate("kneel", kneel(q, c, diff, d, y, this.timeouts[1 - o])), this.rate("sudden_kneel", win))) kind = KNEEL;
        return kind;
      }
      const code = fourth(q, c, diff, this.togo, y), boot = this.rate("fourth_punt", code), three = this.rate("fourth_field_goal", code), go = clamp(1 - boot - three, 1e-3, 1 - 1e-3);
      const less = (1 - tilt(go, this.shift("go", o))) / (1 - go), kicks = Math.max((boot + three) * less, 1e-9), goal = kicks * tilt(clamp(three * less / kicks, 0, 1), this.shift("try_kick", o)), u = r();
      if (u < goal) return y <= 52 ? FIELD_GOAL : kind;
      return u < kicks && y > 30 && !(q >= 5 && diff < 0) ? PUNT : kind;  // behind in overtime a punt ends the game
    }

    // A dropback: sack, scramble, throwaway, depth, interception, catch, yards after catch.
    dropback(p, g, dd, last, stuck) {
      const o = p.side, yl = p.y, f = field(yl), keys = [dd, f, g], qb = name => this.shift(name, o) + this.own(o, p.passer, name);
      if (this.chance(scale(this.logit("sack", keys), qb("sack")))) { p.kind = SACK; p.gain = this.draw("sack_yards", yl >= 90 ? 1 : 0); return; }
      if (this.chance(scale(this.logit("scramble", keys), qb("scramble")))) { p.kind = SCRAMBLE; p.gain = this.draw("scramble_yards", f); p.who = p.passer; return; }
      if (this.chance(this.logit("no_target", keys))) { p.result = THROWAWAY; return; }
      p.who = this.pick("targets", o, yl);
      const his = name => this.own(o, p.who, name), depth = this.draw("air", depthCode(f, p.down, p.togo, last), tilt(this.rand(), this.rate("air_quarter", Math.min(p.quarter, 4) - 1) + qb("air") + his("air")));
      const codes = [airCode(depth), f * 2 + (depth >= yl ? 1 : 0), stuck ? 6 : last ? 7 : g * 2 + (p.down >= 3 ? 1 : 0)];
      if (this.chance(scale(this.logit("intercept", codes), qb("intercept")))) { p.result = INTERCEPTED; return; }
      if (!this.chance(this.logit("complete", codes, qb("complete") + his("complete")))) { p.result = INCOMPLETE; return; }
      const room = yl - depth;
      p.result = COMPLETE; p.gain = depth + (room > 0 ? this.draw("after_catch", catchCode(depth, room), tilt(this.rand(), qb("after_catch") + his("after_catch"))) : 0);
    }

    // Whether a timeout follows the play, and whether the offense called it. The defense decides first.
    callTimeout(o, ctx, how) {
      let asked = 0;
      for (const [who, side] of [["def", 1 - o], ["off", o]]) {
        if (!how || !this.timeouts[side]) continue;
        const chance = this.rate(`timeout_${who}_${how}`, ctx + CONTEXTS * (this.timeouts[side] === 1 ? 1 : 0));
        // The offense only decides when the defense did not call one, so that its own rate still holds.
        if (this.chance(chance / (1 - asked))) { this.timeouts[side]--; return who; }
        asked = chance;
      }
      return null;
    }

    snap() {
      const o = this.off, d = 1 - o, p = Object.assign(this.before(), { result: PLAIN, scored: NONE, extra: 0, gain: 0, who: NOBODY, passer: this.passer(o) }), { quarter: q, clock: c, down, togo, y: yl } = p, diff = this.score[o] - this.score[d];
      const ctx = context(q, c, diff, yl), g = group(ctx), dd = downDistance(down, togo), chasing = close => c <= 40 && (q === 2 || q >= 4 && close);
      const stuck = this.timeouts[o] === 0 && chasing(diff <= 0), last = chasing(diff <= 0 && diff >= -8);
      p.kind = this.choose(ctx, g, dd);
      if (this.chance(tilt(this.rate("flag", g * 4 + down - 1), this.shift("flag", o)))) p.kind = PENALTY;
      if (p.kind === PASS) this.dropback(p, g, dd, last, stuck);
      else if (p.kind === RUN) { p.who = this.pick("carries", o, yl, p.passer); p.gain = this.draw("run_yards", runCode(yl, togo), tilt(this.rand(), this.shift("run_yards", o) + this.own(o, p.who, "run_yards"))); }
      else if (p.kind === KNEEL) { p.gain = -1; p.who = p.passer; }
      else if (p.kind === SPIKE) p.result = INCOMPLETE;
      const kind = p.kind, flag = kind === PENALTY, play = kind <= SPIKE, kick = kind === FIELD_GOAL, punted = kind === PUNT;
      const gain = p.gain = play ? clamp(p.gain, yl - 100, yl) : 0, after = yl - gain, td = play && after <= 0, safety = play && after >= 100;
      const carried = kind === RUN ? 0 : kind === PASS && p.result === COMPLETE ? 1 : kind === SACK ? 2 : kind === SCRAMBLE ? 3 : -1;
      if (carried >= 0 && !td && !safety && this.chance(this.rate("fumble", carried))) p.result = FUMBLE_LOST;

      // Penalties. Never more than half the distance to either goal line.
      const e = this.t.events, tacked = kind <= SCRAMBLE && !td && !safety && p.result < INTERCEPTED && this.chance(this.rate("extra")), event = tacked ? this.any(e.extra) : flag ? this.any(e.flag[(q === 2 || q >= 4) && c <= 120 ? 1 : 0]) : null;
      let spot = clamp(after, 1, 99), move = event ? event[0] : 0;
      move = move > 0 ? Math.min(move, Math.floor(spot / 2)) : Math.max(move, -Math.floor((100 - spot) / 2));
      spot -= move;

      // Down and distance.
      const need = togo - (gain + move), again = flag || tacked && event[1] === -1, nextDown = again ? down : down + 1;
      let fresh = play && need <= 0 || tacked && event[1] === 1 || flag && (need <= 0 || event[1] === 1);
      const downs = (play || flag) && !fresh && nextDown > 4 && !td && !safety, picked = p.result === INTERCEPTED, lost = p.result === FUMBLE_LOST, turned = picked || lost;
      const good = kick && this.chance(this.logit("make", [Math.min(Math.floor(Math.min(yl, 52) / 3), 14)], this.shift("make", o)));
      if (kick) p.result = good ? GOOD : NO_GOOD;
      let punt = null;
      if (punted) {
        const where = Math.min(Math.floor(yl / 5), 19), list = e.punt[where], plain = this.rate("punt_plain", where), u = this.rand();
        // Ordinary punts come first, from the shortest field for the receiving team to the longest, so a shift moves only them.
        punt = list[Math.min(Math.floor((u < plain ? plain * tilt(u / plain, this.shift("punt", o)) : u) * list.length), list.length - 1)];
      }
      const back = turned ? this.chance(picked ? this.rate("pick_td", Math.min(Math.floor(yl / 25), 3)) : this.rate("fumble_td")) : kick && !good ? this.chance(this.rate("kick_td")) : punted && punt[1] === 1, muffed = punted && punt[1] === 2;

      // Clock.
      const incomplete = p.result === INCOMPLETE || p.result === THROWAWAY, runs = play && !incomplete && !td && !safety && !turned && !downs, type = kind === PASS ? 1 : kind === SCRAMBLE ? 2 : 0;
      const out = runs && (kind === RUN || kind === SCRAMBLE || kind === PASS) && this.chance(this.rate("out", (stuck ? CONTEXTS : ctx) * 3 + type)), called = this.callTimeout(o, ctx, runs && !out ? "moving" : incomplete && !downs || out ? "still" : null);
      const live = this.draw("dt_live", 0), kept = runs && (out || !called);
      let seconds = live;
      if (flag) seconds = event[2];
      else if (punted) seconds = punt[2];
      else if (kick) seconds = this.draw("dt_kick", 0);
      else if (td) seconds = this.draw("dt_score", 0);
      else if (turned) seconds = this.draw("dt_turnover", 0);
      else if (kind === SPIKE) seconds = 1;
      else if (incomplete) seconds = this.draw("dt_incomplete", 0);
      else if (kept) seconds = kind === KNEEL ? this.draw("dt_kneel", 0) : this.draw("dt", (ctx * 2 + (out ? 1 : 0)) * 2 + (kind === RUN || kind === SCRAMBLE ? 0 : 1), tilt(this.rand(), this.shift("pace", o)));
      else if (runs) {
        // Nobody lets the half run out and then calls timeout: a few seconds are left for one more snap.
        const end = Math.max(c - LAST_SNAP, live), wait = called === "off" && this.chance(this.rate("wait", lastKick(q, c, diff, clamp(after, 1, 99))));
        seconds = wait ? end : Math.min(this.draw("dt_timeout", ctx), end);
      }
      this.moving = kept && !out && !tacked;
      this.spend(seconds, Math.min(live, seconds));

      // Where the ball goes next.
      const side = turned || downs || kick && !good || punted && !muffed ? d : o;
      if (picked) spot = this.draw("pick_spot", Math.min(Math.floor(yl / 20), 4));
      else if (lost) spot = clamp(100 - after + this.draw("fumble_spot", 0), 1, 99);
      else if (downs) spot = 100 - spot;
      else if (kick) spot = clamp(93 - yl, 1, 80);
      else if (punted) spot = punt[0];
      fresh = fresh || turned || downs || kick || punted;
      this.off = side; this.yl = spot; this.down = fresh ? 1 : nextDown; this.togo = Math.min(fresh ? 10 : Math.max(need, 1), spot);

      // Points.
      if (td) { p.scored = TOUCHDOWN; p.extra = this.touchdown(o); }
      else if (back) { p.scored = DEFENSIVE_TOUCHDOWN; p.extra = this.touchdown(d, true); }
      else if (good) { p.scored = THREE; this.score[o] += 3; this.kickTo(d); }
      else if (safety) { p.scored = SAFETY; this.score[d] += 2; this.kickTo(d, 2); }
      const end = this.clock, team = this.teams[o], name = slot => slot === NOBODY ? NOBODY : team.players[slot].who;
      this.finish(td || good || safety || back || side !== o, back || safety);
      const threw = kind === PASS || kind === SACK || kind === SPIKE;
      this.log(p, end, { gain: flag ? move : gain, who: kick ? team.kicker : kind === SACK ? name(p.passer) : name(p.who), passer: threw ? name(p.passer) : null });
    }
  }
  return { FORMAT, LIVE: 1, prepare, source };
})();
if (typeof module !== "undefined") module.exports = SimEngine;
