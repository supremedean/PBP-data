// Plays one simulated NBA game in the visitor's browser. The same engine as nba/engine.py, one game at a time,
// so a change there must be made here too. nba/tests/test_rerun.py compares the two.
// prepare(setup) takes the `setup` part of an NBA game file, described under "Playing an NBA game again" in sim/export/FORMAT.md.
const NbaEngine = (() => {
  const FORMAT = 1;
  const [MADE_FG, DEF_REBOUND, LIVE_TURNOVER, DEAD_BALL, SECOND] = Array(5).keys();
  const [TWO, THREE, TRIP, TOV, AST, STL, BLK, ORB, DRB, PF, FG2, FG3, FT, OWN2, OWN3, AND1] = Array(16).keys();
  const BOX = ["PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", "FGA", "3PA", "FTA", "ORB", "PF", "SEC"], B = Object.fromEntries(BOX.map((k, i) => [k, i]));
  const SEGMENTS = 24;  // two minutes each
  const clamp = (v, a, b) => v < a ? a : v > b ? b : v;
  const logit = p => Math.log(p / (1 - p)), expit = x => 1 / (1 + Math.exp(-x));
  // sfc32: small, fast and good enough for games. Returns numbers from 0 up to, but not including, 1.
  function source(seed) {
    let a = 0x9e3779b9, b = 0x243f6a88, c = seed >>> 0, d = 1;
    const next = () => { const t = (a + b | 0) + d | 0; d = d + 1 | 0; a = b ^ b >>> 9; b = c + (c << 3) | 0; c = (c << 21 | c >>> 11) + t | 0; return (t >>> 0) / 4294967296; };
    for (let i = 0; i < 15; i++) next();
    return next;
  }
  const normal = r => Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(2 * Math.PI * r());
  const total = (list, f) => { let n = 0; for (const x of list) n += f(x); return n; };
  const top = (n, score) => score.map((v, i) => [v, i]).sort((a, b) => b[0] - a[0]).slice(0, n).map(x => x[1]);

  // Target minutes for one side. They always add up to 240 and nobody passes 44.
  function drawMinutes(r, men) {
    const able = men.map(p => r() < p.fit), order = men.map((p, i) => p.play + p.minutes / 1000 + 10 * able[i]), sure = new Set(top(8, order));
    const here = men.map((p, i) => able[i] && r() < p.play || sure.has(i));
    let t = men.map((p, i) => { let z = normal(r); z = (z < 0 ? 1.15 : .85) * z + .12; return here[i] ? clamp(p.minutes + p.spread * z, .5, 44) : 0; });
    for (let k = 0; k < 4; k++) {
      const room = t.map((v, i) => here[i] ? Math.max(v, 1) * (46 - v) : 0), all = Math.max(total(room, v => v), 1e-6), short = 240 - total(t, v => v);
      t = t.map((v, i) => clamp(v + room[i] / all * short, 0, 44));
    }
    return t;
  }

  class Game {
    // keep: "events" for every play, "box" for each man's totals, nothing for the score alone.
    constructor(setup, table, r, keep) {
      Object.assign(this, { setup, r, rules: setup.rules, avg: setup.average, length: table.length, events: keep === "events" ? [] : null, box: keep === "box" ? new Float64Array(BOX.length * setup.sides.reduce((n, s) => n + s.players.length, 0)) : null });
      const noise = setup.noise, old = noise.busy == null, warm = noise.warm || 0;
      this.sides = setup.sides.map(team => {
        const men = team.players, minutes = drawMinutes(r, men), shift = team.shot + noise.shot * normal(r), due = 240 / Math.max(total(men, p => p.minutes * p.play * p.fit), 1);
        const first = new Set(top(5, men.map((p, i) => minutes[i] > 0 ? Math.pow(r(), 1 / clamp(p.starter ** 2 / (1.0001 - p.starter), 1e-3, 1e3)) : -1)));
        return { team, players: men.map((p, i) => {
          const rate = [...p.rates], steady = (24 / clamp(p.minutes, 8, 40)) ** (noise.fade || 0), bump = (sd, ...which) => { const f = Math.exp(sd * normal(r) - sd * sd / 2); for (const k of which) rate[k] *= f; };
          if (!old) bump(noise.busy * steady, TWO, THREE, TRIP, TOV, AST, ORB, DRB);
          bump(noise.use * steady, TWO, THREE, TRIP, TOV);
          if (old) { bump(noise.use * .6, THREE); bump(noise.use * .8, TRIP); }  // files from before 31 December 2026
          for (const k of [AST, STL, BLK, ORB]) bump(noise.skill, k);
          bump(noise.skill * .8, DRB);
          const usual = Math.max(p.minutes * due, 1), form = noise.form * normal(r) + shift + warm * Math.max(1 - (usual / 38) ** 2, 0) * (minutes[i] - usual - p.spread ** 2 / usual / 2);  // whoever shoots well stays on court
          for (const k of [FG2, FG3]) rate[k] = expit(logit(clamp(rate[k], .02, .98)) + form);
          // Chance of being on court in each two-minute stretch, given target minutes and whether he starts.
          const curves = first.has(i) ? setup.shape.starters : setup.shape.bench, level = clamp((minutes[i] - 2.5) / 5, 0, 8.999), low = Math.floor(level), part = level - low;
          const curve = curves[low].map((v, s) => v * (1 - part) + curves[low + 1][s] * part), size = Math.min(1.6, minutes[i] / Math.max(2 * total(curve, v => v), .5));
          return { id: p.id, rate, minutes: minutes[i], want: curve.map(v => v * size), sec: 0, pf: 0 };
        }) };
      });
      this.pace = setup.pace * Math.exp(noise.pace * normal(r));
      this.score = [0, 0]; this.fouls = [0, 0]; this.on = [[], []];
      this.period = 1; this.clock = 720; this.tip = r() < .5 ? 0 : 1; this.off = this.tip; this.start = DEAD_BALL;
      this.segment = -1; this.garbage = false; this.over = false;
    }
    note(side, p, kind, n = 0) {
      if (this.box) this.count(p.id * BOX.length, kind, n);
      if (!this.events) return;
      this.events.push({ side, who: p.id, kind, n, quarter: this.period, end: Math.ceil(this.clock), win: this.chance() });
    }
    count(at, kind, n) {
      const b = this.box;
      if (kind === "MAKE" || kind === "MISS") { b[at + B.FGA]++; if (n === 3) b[at + B["3PA"]]++; if (kind === "MAKE") { b[at + B.PTS] += n; if (n === 3) b[at + B["3PM"]]++; } }
      else if (kind === "FT") { b[at + B.PTS] += n % 10; b[at + B.FTA] += Math.floor(n / 10); }
      else if (kind === "ORB" || kind === "DRB") { b[at + B.REB]++; if (kind === "ORB") b[at + B.ORB]++; }
      else b[at + B[kind]]++;
    }
    // The chance of a home win. Overtime counts as the end of regulation with the same time left.
    chance() {
      const { left, a, b } = this.setup.win, now = this.period <= 4 ? (4 - this.period) * 720 + this.clock : this.clock;
      let i = 1; while (i < left.length - 1 && left[i] > now) i++;
      const f = (left[i - 1] - now) / (left[i - 1] - left[i]), at = v => v[i - 1] + (v[i] - v[i - 1]) * f;
      return expit(clamp(at(a) + at(b) * (this.score[0] - this.score[1]), -30, 30));
    }
    // Five a side: planned minutes for this stretch, plus whatever he is behind or ahead of plan.
    lineups() {
      const { r, rules, segment: seg, setup: { shape } } = this, extra = seg >= SEGMENTS;
      // Fouls at which a coach sits a man down for now. Files from before 31 December 2026 have no such rule.
      const most = seg < SEGMENTS - 3 ? Math.floor(seg / 6) + 1 : 9, trouble = rules.trouble || 0;
      // Blowouts: both coaches empty the bench, and it stays empty unless the game gets close again.
      if (seg >= SEGMENTS - 6 && !extra) {
        const now = seg - 18, lead = Math.abs(this.score[0] - this.score[1]);
        let size = 0; while (size < shape.margins.length && shape.margins[size] <= lead) size++;
        const p = shape.blowout[now][size], q = now > 0 ? shape.blowout[now - 1][size] : 0;
        this.garbage = this.garbage && p > .1 || r() < clamp((p - q) / Math.max(1 - q, .05), 0, 1);
      } else this.garbage = false;
      this.sides.forEach((s, j) => {
        this.on[j] = top(5, s.players.map(p => {
          if (p.minutes <= 0) return -50 - (p.pf >= 6 ? 20 : 0);
          let v;
          if (this.garbage) v = -p.minutes / 30 + .25 * normal(r);
          else if (extra) v = p.minutes / 30 + .25 * normal(r);
          else { let due = 0; for (let k = 0; k < seg; k++) due += p.want[k]; v = p.want[seg] + .55 * (due - p.sec / 120) + .18 * normal(r); }
          if (p.pf > most) v -= trouble;
          return p.pf >= 6 ? v - 20 : v;
        })).map(i => s.players[i]);
      });
    }
    pick(men, weight) {
      const w = men.map(weight), all = total(w, v => v); let u = this.r() * all;
      for (let i = 0; i < 4; i++) { u -= w[i]; if (u <= 0) return men[i]; }
      return men[4];
    }
    foul(p) { p.pf++; if (p.pf >= 6) this.segment = -1; }  // fouled out: new lineup before the next chance
    // A man with four or five fouls is careful with the next one.
    personal(side, men) { const c = this.rules.careful ?? 1; this.foul(this.pick(men, p => p.pf < 6 ? p.rate[PF] * (p.pf < 4 ? 1 : c ** (p.pf - 3)) : 0)); this.fouls[side]++; }
    // Takes the shots and says whether the last one was missed.
    freeThrows(side, p, shots) {
      let made = 0, hit = false;
      for (let i = 0; i < shots; i++) { hit = this.r() < p.rate[FT]; made += hit; }
      this.score[side] += made;
      this.note(side, p, "FT", made + 10 * shots);
      return !hit;
    }
    flip(start) { this.off = 1 - this.off; this.start = start; }
    afterLine(missed) { if (!missed) this.flip(MADE_FG); else if (this.clock > 0) this.rebound(this.rules.orb_ft); }
    // A miss: the offense keeps the ball for a second chance or the defense takes it.
    rebound(base) {
      const { off, avg, rules, r } = this, mine = this.on[off], theirs = this.on[1 - off];
      const won = r() < expit(logit(base) + .8 * Math.log(total(mine, p => p.rate[ORB]) / avg[ORB]) - .5 * Math.log(total(theirs, p => p.rate[DRB]) / avg[DRB]));
      if (r() >= (won ? rules.team_orb : rules.team_drb)) this.note(won ? off : 1 - off, this.pick(won ? mine : theirs, p => p.rate[won ? ORB : DRB]), won ? "ORB" : "DRB");
      if (won) this.start = SECOND; else this.flip(DEF_REBOUND);
    }
    nextPeriod() {
      if (this.period >= 4 && this.score[0] !== this.score[1]) { this.over = true; return; }
      const p = ++this.period;
      this.clock = p > 4 ? 300 : 720; this.fouls = [0, 0]; this.start = DEAD_BALL;
      // The team that lost the tip starts the second and third quarters.
      this.off = p > 4 ? (this.r() < .5 ? 0 : 1) : p === 4 ? this.tip : 1 - this.tip;
    }
    step() {
      const { r, rules, avg, clock, off } = this, dfn = 1 - off, last = this.period >= 4, lead = this.score[off] - this.score[dfn];
      const at = this.period <= 4 ? (this.period - 1) * 6 + Math.min(5, Math.floor((720 - clock) / 120)) : SEGMENTS + (this.period - 5) * 3 + Math.floor((300 - clock) / 120);
      if (at !== this.segment) { this.segment = at; this.lineups(); }
      // --- time ---
      const u = r(), lengths = this.length[this.start];
      let t = 0; while (t < lengths.length && u > lengths[t]) t++;
      t = Math.max(.3, (t - r() * .99) / this.pace / rules.tempo);
      // Behind late: hurry. Ahead late: use the clock, unless the other side fouls on purpose.
      if (last && lead < 0 && lead > -14 && clock < 120) t *= clock < 40 ? .5 : .75;
      if (last && lead > 0 && clock < 100) t = Math.max(t, Math.min(23, 12 + t * .5));
      if (clock < 34 && clock > 24 && !(last && lead < 0) && r() < .3) t = clock - 24 + r() * 6;  // last shot of a quarter
      const grab = last && lead > 0 && lead <= 8 && clock < 14 + 5 * lead && clock < 40 && r() < rules.grab - rules.grab_fade * Math.max(lead - 3, 0);
      if (grab) t = Math.min(1 + 4 * r(), clock * .9);
      const out = t >= clock;
      if (out) t = clock;
      // Nobody shoots when the period ends on a team that is already winning.
      const play = !out || r() < rules.buzzer && !(last && lead > 0);
      this.clock = clock - t;
      const men = this.on[off], foes = this.on[dfn], sec = Math.floor(t + r());
      for (const p of men) p.sec += sec;
      for (const p of foes) p.sec += sec;
      if (play) this.chanceAt(men, foes, off, dfn, lead, last, grab);
      if (this.clock <= 0) this.nextPeriod();
    }
    chanceAt(men, foes, off, dfn, lead, last, grab) {
      const { r, rules, avg } = this, team = this.sides[off].team;
      // --- fouls away from the shot ---
      if (grab || r() < rules.common_foul * total(foes, p => p.rate[PF]) / avg[PF]) {
        this.personal(dfn, foes);
        const f = this.fouls[dfn];
        if (f > (this.period > 4 ? 3 : 4) || this.clock < 120 && f >= 2) {
          const who = this.pick(men, p => p.rate[TRIP] * (grab ? p.rate[FT] ** 2 : 1));
          return this.afterLine(this.freeThrows(off, who, 2));
        }
      }
      // --- the main event ---
      const need = last && lead <= -3 && this.clock < 45, w = [];  // must have threes
      for (const p of men) w.push(p.rate[TWO] * (need ? .45 : 1), p.rate[THREE] * team.threes * (need ? 1.9 : 1), p.rate[TRIP] * team.trips, p.rate[TOV] * team.turnovers);
      let v = r() * total(w, x => x), e = 0; while (e < 19 && (v -= w[e]) > 0) e++;
      const who = men[e >> 2], kind = e % 4;
      if (kind === 3) {
        this.note(off, who, "TOV");
        if (r() < rules.offensive_foul) { this.foul(who); return this.flip(DEAD_BALL); }
        if (r() < rules.steal / (1 - rules.offensive_foul) * (total(foes, p => p.rate[STL]) / avg[STL]) ** .8) { this.note(dfn, this.pick(foes, p => p.rate[STL]), "STL"); return this.flip(LIVE_TURNOVER); }
        return this.flip(DEAD_BALL);
      }
      if (kind === 2) { this.personal(dfn, foes); return this.afterLine(this.freeThrows(off, who, r() < rules.three_shots ? 3 : 2)); }  // fouled in the act, no basket
      const three = kind === 1, cap = rules.late_cap;
      let p = who.rate[three ? FG3 : FG2];
      p -= (last ? rules.comeback_late * clamp(lead, -cap, cap) : rules.comeback * clamp(lead, -30, 30)) * p * (1 - p);
      if (r() < p) {
        this.score[off] += three ? 3 : 2;
        this.note(off, who, "MAKE", three ? 3 : 2);
        const level = clamp(total(men, x => x.rate[AST]) / avg[AST], .5, 2) ** .6;
        if (r() < (1 - who.rate[three ? OWN3 : OWN2]) * level) this.note(off, this.pick(men, x => x === who ? 0 : x.rate[AST]), "AST");
        if (r() < (three ? .12 : 1) * who.rate[AND1]) { this.personal(dfn, foes); return this.afterLine(this.freeThrows(off, who, 1)); }
        return this.flip(MADE_FG);
      }
      this.note(off, who, "MISS", three ? 3 : 2);
      if (r() < (three ? rules.block3 : rules.block) * clamp(total(foes, x => x.rate[BLK]) / avg[BLK], .3, 2.5) ** .85) this.note(dfn, this.pick(foes, x => x.rate[BLK]), "BLK");
      if (this.clock > 0) this.rebound(three ? rules.orb3 : rules.orb);
    }
    run() {
      while (!this.over) this.step();
      if (this.box) for (const s of this.sides) for (const p of s.players) { this.box[p.id * BOX.length + B.PF] = p.pf; this.box[p.id * BOX.length + B.SEC] = p.sec; }
      return this;
    }
  }

  function prepare(setup) {
    if (setup.format !== FORMAT) throw new Error("This page is out of date. Reload it and try again.");
    const names = setup.sides.flatMap((s, j) => s.players.map(p => [p.name, j ? "away" : "home"]));
    let id = 0;
    const own = { ...setup, sides: setup.sides.map(s => ({ ...s, players: s.players.map(p => ({ ...p, id: id++ })) })) };
    const table = { length: setup.shape.durations.map(row => { let n = 0; const c = row.map(v => n += v); return c.map(v => v / n); }) };
    // play(seed) returns the final score and every event, in the form SimPage.hoopJoin takes. The same seed gives the same game.
    // score(seed) is the same game without the events, for playing many.
    return { names, play: seed => { const g = new Game(own, table, source(seed), "events").run(); return { score: g.score, events: g.events, seconds: g.sides.flatMap(s => s.players.map(p => p.sec)), fouls: g.sides.flatMap(s => s.players.map(p => p.pf)) }; },
      score: seed => new Game(own, table, source(seed)).run().score,
      // box(seed) is the same game again as {score, box}: one row of BOX for each of `names`.
      box: seed => { const g = new Game(own, table, source(seed), "box").run(); return { score: g.score, box: g.box }; } };
  }
  return { FORMAT, BOX, prepare };
})();
if (typeof module !== "undefined") module.exports = NbaEngine;
