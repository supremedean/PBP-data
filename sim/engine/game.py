"""Plays many copies of one game at once, one snap at a time.

Every sim is one slot in a set of arrays. Each step plays the next kickoff or snap in every game that is still going.
Team 0 is home and team 1 is away. `yl` is yards to the end zone the offense is attacking.
Before a kickoff, `off` is the team about to receive.

`shifts` holds what sets these two teams apart from the league (see models/teams.py): name -> [home offense, away offense],
or one such pair per sim (2 x sims) to play different games side by side. Without it both teams are average.
`cast` (see cast.py) adds the players: who passes, who is thrown to and who runs.
`start` begins from a game under way instead of the opening kickoff: any of the names in STATE, as one number or one per sim
(score and timeouts as [home, away]). `clock` counts down the half, not the quarter, and `second_half` is who receives after it.
"""
import numpy as np

from ..models import league as lg
from ..models import situation as sit
from ..models.tables import draw, scale, tilt

RUN, PASS, SACK, SCRAMBLE, KNEEL, SPIKE, PUNT, FIELD_GOAL, KICKOFF, FREE_KICK, ONSIDE, PENALTY = range(12)
KINDS = ["run", "pass", "sack", "scramble", "kneel", "spike", "punt", "field_goal", "kickoff", "free_kick", "onside_kick", "penalty"]
# How a play ended, for the log.
PLAIN, COMPLETE, INCOMPLETE, THROWAWAY, INTERCEPTED, FUMBLE_LOST, GOOD, NO_GOOD = range(8)
SCORES = ["", "touchdown", "defensive_touchdown", "field_goal", "safety"]
TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY = 1, 2, 3, 4
FIELDS = {"sim": np.int32, "step": np.int16, "qtr": np.int8, "clock": np.int16, "off": np.int8, "down": np.int8, "togo": np.int8, "yl": np.int8, "to_off": np.int8, "to_def": np.int8,
          "kind": np.int8, "result": np.int8, "yards": np.int8, "air": np.int8, "first_down": np.bool_, "scored": np.int8, "try_points": np.int8, "home": np.int16, "away": np.int16, "end_clock": np.int16, "passer": np.int8, "player": np.int8}
NOBODY = -1  # in the passer and player columns of the log
# How far an offense strays from its expected level in a single game, beyond luck on each play (standard deviation of the
# shift). Game plans, matchups and form are not known in advance. Measured on 2021 to 2023 by sim.backtest.tune.
WOBBLE = {"passes": 0.32, "sack": 0.33, "scramble": 0.50, "air": 0.18, "intercept": 0.31, "complete": 0.19, "after_catch": 0.14, "run_yards": 0.13, "go": 0.69, "pace": 0.38, "flag": 0.14}
# In the fourth quarter a team that is ahead plays below its level and a team that is behind plays above it, beyond what the
# play-calling and clock tables already carry. Each point of lead takes this much quality off the offense, in the mix that
# separates good offenses from bad ones, up to a two-score lead: real games show no more than that beyond it. Fitted on 2021 to
# 2023 by sim.backtest.leads.
PULL, PULL_CAP = 0.44, 16
QUALITY = {"sack": -0.030, "intercept": -0.036, "complete": 0.020, "after_catch": 0.016, "run_yards": 0.0165, "air": 0.007}  # shift per point of quality, from sim.backtest.tune
MAX_STEPS = 400
STATE = ["score", "timeouts", "qtr", "clock", "off", "second_half", "down", "togo", "yl", "kick", "moving", "drives"]
LAST_SNAP = 3  # seconds usually left when a timeout sets up the last play of a half


class Game:
    def __init__(self, league, sims=10_000, seed=0, playoff=False, shifts=None, cast=None, wobble=True, start=None):
        self.p, self.n, self.playoff = league, sims, playoff
        self.shifts = {k: np.asarray(v) for k, v in (shifts or {}).items()}
        if self.shifts and wobble:
            form = np.random.Generator(np.random.PCG64([seed, 3]))
            for k, sd in WOBBLE.items():
                level = self.shifts.get(k, np.zeros(2))
                self.shifts[k] = (level[:, None] if level.ndim == 1 else level) + sd * form.standard_normal((2, sims))
        self.cast = cast
        self.rng = np.random.Generator(np.random.PCG64(seed))
        zero = lambda: np.zeros(sims, np.int64)
        self.score, self.timeouts = np.zeros((2, sims), np.int64), np.full((2, sims), 3)
        self.qtr, self.clock = zero() + 1, zero() + 1800
        self.off = (self.rng.random(sims) < 0.5).astype(np.int64)  # who receives the opening kickoff
        self.second_half = 1 - self.off
        self.down, self.togo, self.yl = zero(), zero(), zero()
        self.kick = zero() + 1        # 1 kickoff due, 2 free kick after a safety, 0 scrimmage
        self.moving = np.zeros(sims, bool)  # clock running before the next snap
        self.drives = zero()          # possessions finished in overtime
        self.over = np.zeros(sims, bool)
        for k, v in (start or {}).items():
            here, v = getattr(self, k), np.asarray(v)
            here[...] = v[:, None] if v.ndim < here.ndim and here.ndim == 2 else v
        self.log, self.two_tries, self.timeouts_used = [], 0, 0

    def play(self):
        for step in range(MAX_STEPS):
            live = np.flatnonzero(~self.over)
            if not len(live):
                break
            due = self.kick[live] > 0
            self.step = step
            if due.any():
                self.kickoff(live[due])
            if not due.all():
                self.snap(live[~due])
        else:
            raise RuntimeError("a simulated game did not finish")
        return {k: np.concatenate([r[k] for r in self.log]) for k in FIELDS}

    def shift(self, name, offense, sims):
        s, pull = self.shifts.get(name), PULL * QUALITY.get(name, 0)
        level = 0 if s is None else s[offense] if s.ndim == 1 else s[offense, sims]
        return level - pull * self.lead(offense, sims) if pull else level

    def lead(self, offense, sims):
        return np.where(self.qtr[sims] >= 4, np.clip(self.score[offense, sims] - self.score[1 - offense, sims], -PULL_CAP, PULL_CAP), 0)

    # -- helpers -------------------------------------------------------------------------------------------------

    def before(self, i):
        """State at the start of the play, for the log."""
        o = self.off[i]
        return {"sim": i, "step": np.full(len(i), self.step), "qtr": self.qtr[i], "clock": self.clock[i], "off": o, "down": self.down[i], "togo": self.togo[i], "yl": self.yl[i],
                "to_off": self.timeouts[o, i], "to_def": self.timeouts[1 - o, i]}

    def write(self, i, row, **more):
        row = {"passer": NOBODY, "player": NOBODY, **row, **more, "home": self.score[0, i], "away": self.score[1, i]}
        self.log.append({k: np.broadcast_to(np.asarray(row.get(k, 0)), (len(i),)).astype(t) for k, t in FIELDS.items()})

    def spend(self, i, seconds, live):
        """Run the clock. Quarters end at zero, and the two-minute warning stops it unless the ball is still live."""
        q, c = self.qtr[i], self.clock[i]
        new = c - np.maximum(seconds, 0)
        first_of_half = (q == 1) | (q == 3)
        new = np.where(first_of_half, np.maximum(new, 900), new)
        warning = ((q == 2) | (q == 4)) & (c > 120) & (new < 120)
        stopped = np.minimum(120, c - live)
        new = np.where(warning, np.maximum(new, stopped), new)
        self.moving[i] &= ~warning & ~(first_of_half & (new == 900))
        self.clock[i] = np.maximum(new, 0)
        self.qtr[i] = np.where(first_of_half & (new == 900), q + 1, q)

    def give(self, i, team, yl):
        """First down for a team at a spot."""
        self.off[i], self.yl[i], self.down[i], self.togo[i] = team, yl, 1, np.minimum(10, yl)

    def touchdown(self, i, team, u, defense=False):
        """Six points and the try, then the other team receives. No try if it could not change the result."""
        self.score[team, i] += 6
        lead = self.score[team, i] - self.score[1 - team, i]
        q = self.qtr[i]
        settled = ((q == 4) & (self.clock[i] == 0) & ((lead > 0) | (lead < -2))) | ((q >= 5) & (lead > 0) & ((self.drives[i] >= 1) | defense | ((self.clock[i] == 0) & (not self.playoff))))
        two = u[0] < self.p.go_for_two[sit.two_point(q, lead)]
        got = np.where(two, 2 * (u[1] < self.p.two_good[0]), 1 * (u[1] < tilt(self.p.extra_point[0], self.shift("extra_point", team, i))))
        got = np.where(settled, 0, got)
        self.two_tries += (two & ~settled).sum()
        self.score[team, i] += got
        self.off[i], self.kick[i], self.down[i] = 1 - team, 1, 0
        return got

    def finish(self, i, ended, defense_scored):
        """Overtime and end-of-period rules, after the points and the clock are settled."""
        q = self.qtr[i]
        extra = q >= 5
        self.drives[i] += extra & ended
        apart = self.score[0, i] != self.score[1, i]
        # Both teams get a possession unless the defense scores on the first one. After that the next score wins.
        self.over[i] |= extra & apart & ((self.drives[i] >= 2) | defense_scored)
        done = (self.clock[i] == 0) & ~self.over[i]
        half = i[done & (q == 2)]
        self.qtr[half], self.clock[half], self.timeouts[:, half] = 3, 1800, 3
        self.off[half], self.kick[half], self.down[half], self.moving[half] = self.second_half[half], 1, 0, False
        # In the playoffs a team still owed a possession gets it in the next period.
        owed = (q >= 5) & (self.drives[i] < 2) & self.playoff
        self.over[i[done & (q >= 4) & apart & ~owed]] = True
        level = done & (q >= 4) & (~apart | owed)
        if not self.playoff:
            self.over[i[level & (q >= 5)]] = True
        start = i[level & (q == 4)]
        if len(start):
            self.qtr[start], self.clock[start], self.timeouts[:, start] = 5, 900 if self.playoff else 600, 3 if self.playoff else 2
            self.off[start], self.kick[start], self.down[start], self.moving[start] = self.rng.random(len(start)) < 0.5, 1, 0, False
        if self.playoff:
            # Another period, carrying on from the same spot.
            more = i[level & (q >= 5)]
            self.qtr[more] += 1
            self.clock[more], self.moving[more] = 900, False

    # -- plays ---------------------------------------------------------------------------------------------------

    def kickoff(self, i):
        p, u, row = self.p, self.rng.random((6, len(i))), self.before(i)
        r = self.off[i]
        k = 1 - r
        short = (self.kick[i] == 1) & (u[0] < p.onside[sit.onside(self.qtr[i], self.clock[i], self.score[k, i] - self.score[r, i])])
        kind = np.where(self.kick[i] == 2, FREE_KICK, np.where(short, ONSIDE, KICKOFF))
        pick = np.zeros((len(i), 3), np.int64)
        for code, pool in ((KICKOFF, p.kickoff_events), (FREE_KICK, p.free_events), (ONSIDE, p.onside_events)):
            m = kind == code
            pick[m] = pool[(u[1, m] * len(pool)).astype(int)]
        yl, result, seconds = pick.T
        self.kick[i], self.moving[i] = 0, False
        self.spend(i, seconds, seconds)
        took = result == 2  # the kicking team came up with it
        self.give(i, np.where(took, k, r), yl)
        back, got = result == 1, np.zeros(len(i), np.int64)
        got[back] = self.touchdown(i[back], r[back], u[2:4, back])
        end = self.clock[i]
        self.finish(i, took | back, np.zeros(len(i), bool))
        self.write(i, row, kind=kind, end_clock=end, scored=np.where(back, TOUCHDOWN, 0), try_points=got, down=0, yards=np.where(back, 0, 100 - yl))

    def choose(self, i, ctx, u):
        """Play type for each game."""
        p, o = self.p, self.off[i]
        q, c, d, t, y = self.qtr[i], self.clock[i], self.down[i], self.togo[i], self.yl[i]
        diff = self.score[o, i] - self.score[1 - o, i]
        g = sit.group(ctx)
        dd = sit.down_distance(d, t)
        kind = np.where(u[0] < p.passes.predict(ctx, dd, sit.field(y), g * sit.N_DOWN_DISTANCE + dd, shift=self.shift("passes", o, i)), PASS, RUN)
        win = sit.sudden(q, diff, self.drives[i], d, y)  # a field goal wins it, so play it safe and kick early
        kind = np.where(win > 0, np.where(u[0] < p.sudden_pass[win], PASS, RUN), kind)
        early = d < 4
        kind[early & (u[2] < np.maximum(p.quick_kick[sit.quick_kick(q, c, diff, y)], p.sudden_kick[win]))] = FIELD_GOAL
        kind[early & self.moving[i] & (u[1] < p.spike[ctx])] = SPIKE
        kind[early & (kind != FIELD_GOAL) & (u[3] < np.maximum(p.kneel[sit.kneel(q, c, diff, d, y, self.timeouts[1 - o, i])], p.sudden_kneel[win]))] = KNEEL
        code = sit.fourth(q, c, diff, t, y)
        boot, three = p.fourth_punt[code], p.fourth_field_goal[code]
        go = np.clip(1 - boot - three, 1e-3, 1 - 1e-3)
        less = (1 - tilt(go, self.shift("go", o, i))) / (1 - go)
        kicks = np.maximum((boot + three) * less, 1e-9)
        three = kicks * tilt(np.clip(three * less / kicks, 0, 1), self.shift("try_kick", o, i))
        boot = kicks - three
        fourth = ~early
        last_chance = (q >= 5) & (diff < 0)  # behind in overtime, so a punt ends the game
        kind[fourth & (u[1] < three) & (y <= 52)] = FIELD_GOAL
        kind[fourth & (u[1] >= three) & (u[1] < three + boot) & (y > 30) & ~last_chance] = PUNT
        return kind, g, dd

    def snap(self, i):
        p, n = self.p, len(i)
        u, row = self.rng.random((25, n)), self.before(i)
        o = self.off[i]
        d = 1 - o
        down, togo, yl = self.down[i], self.togo[i], self.yl[i]
        ctx = sit.context(self.qtr[i], self.clock[i], self.score[o, i] - self.score[d, i], yl)
        kind, g, dd = self.choose(i, ctx, u[0:4])
        passer, player = (np.full(n, NOBODY) for _ in range(2))
        if self.cast:
            passer = self.cast.passer(i, o, self.qtr[i], self.clock[i])
        flag = u[4] < tilt(p.flag[g * 4 + down - 1], self.shift("flag", o, i))
        kind[flag] = PENALTY

        gain, air = np.zeros(n, np.int64), np.zeros(n, np.int64)
        result = np.zeros(n, np.int64)
        stuck = sit.stuck(self.qtr[i], self.clock[i], self.score[o, i] - self.score[d, i], self.timeouts[o, i])
        self.passes(i, kind, result, gain, air, o, g, dd, down, togo, yl, u[5:12], passer, player, sit.last_shots(self.qtr[i], self.clock[i], self.score[o, i] - self.score[d, i]), stuck)
        m = kind == RUN
        lift = self.shift("run_yards", o[m], i[m])
        if self.cast:
            player[m] = self.cast.pick("carries", i[m], o[m], yl[m], passer[m])
            lift = lift + self.cast.shift("run", "run_yards", i[m], o[m], player[m])
        gain[m] = draw(p.run_yards, lg.run_code(yl[m], togo[m]), tilt(u[8, m], lift))
        gain[kind == KNEEL] = -1
        result[kind == SPIKE] = INCOMPLETE
        play = kind <= SPIKE
        gain = np.where(play, np.clip(gain, yl - 100, yl), 0)
        after = yl - gain
        td = play & (after <= 0)
        safety = play & (after >= 100)
        carried = np.select([kind == RUN, (kind == PASS) & (result == COMPLETE), kind == SACK, kind == SCRAMBLE], [0, 1, 2, 3], -1)
        loose = (carried >= 0) & ~td & ~safety & (u[12] < p.fumble[carried])
        result[loose] = FUMBLE_LOST

        # Yardage tacked on by a penalty.
        tacked = play & (kind <= SCRAMBLE) & ~td & ~safety & (result < INTERCEPTED) & (u[13] < p.extra[0])
        event = p.extra_events[(u[14] * len(p.extra_events)).astype(int)]
        move = np.where(tacked, event[:, 0], 0)
        late = sit.dying(self.qtr[i], self.clock[i]).astype(int)
        event_flag = p.flag_events[p.flag_start[late] + (u[14] * (p.flag_start[late + 1] - p.flag_start[late])).astype(int)]
        move = np.where(flag, event_flag[:, 0], move)
        spot = np.clip(after, 1, 99)
        # Never more than half the distance to either goal line.
        move = np.where(move > 0, np.minimum(move, spot // 2), np.maximum(move, -((100 - spot) // 2)))
        spot = spot - move

        # Down and distance.
        need = togo - (gain + move)
        fresh = (play & (need <= 0)) | (tacked & (event[:, 1] == 1)) | (flag & ((need <= 0) | (event_flag[:, 1] == 1)))
        again = flag | (tacked & (event[:, 1] == -1))
        next_down = np.where(again, down, down + 1)
        ball = play | flag   # the offense still has it, for now
        downs = ball & ~fresh & (next_down > 4) & ~td & ~safety
        picked, lost = result == INTERCEPTED, result == FUMBLE_LOST
        turned = picked | lost
        back = np.where(picked, u[15] < p.pick_td[np.minimum(yl // 25, 3)], u[15] < p.fumble_td[0]) & turned
        kick = kind == FIELD_GOAL
        good = kick & (u[6] < p.make.predict(lg.kick_code(np.minimum(yl, 52)), shift=self.shift("make", o, i)))
        result[kick] = np.where(good, GOOD, NO_GOOD)[kick]
        back |= kick & ~good & (u[15] < p.kick_td[0])
        m = kind == PUNT
        where = lg.spot(yl)
        start, size = p.punt_start[where], np.maximum(p.punt_start[where + 1] - p.punt_start[where], 1)
        # Ordinary punts come first within each spot, from the shortest field for the receiving team to the longest, so a shift moves only them.
        plain = p.punt_plain[where]
        roll = np.where(u[8] < plain, plain * tilt(u[8] / np.maximum(plain, 1e-9), self.shift("punt", o, i)), u[8])
        punt = p.punt_events[np.minimum(start + np.minimum((roll * size).astype(int), size - 1), len(p.punt_events) - 1)].astype(np.int64)
        back |= m & (punt[:, 1] == 1)
        muffed = m & (punt[:, 1] == 2)

        # Clock.
        incomplete = np.isin(result, [INCOMPLETE, THROWAWAY])
        runs = play & ~incomplete & ~td & ~safety & ~turned & ~downs
        type_ = np.select([kind == PASS, kind == SCRAMBLE], [1, 2], 0)
        out = runs & np.isin(kind, [RUN, SCRAMBLE, PASS]) & (u[16] < p.out[np.where(stuck, len(p.out) - 3, ctx * 3) + type_])
        used, mine = self.call_timeout(i, o, ctx, runs & ~out, (incomplete & ~downs) | out, u[17:19])
        live = draw(p.dt_live, 0, u[19])
        seconds = np.where(incomplete, draw(p.dt_incomplete, 0, u[20]), live)
        kept = runs & (out | ~used)
        seconds[kept] = draw(p.dt, lg.clock_code(ctx, np.where(np.isin(kind, [RUN, SCRAMBLE]), lg.RUN, lg.CATCH), out), tilt(u[20], self.shift("pace", o, i)))[kept]
        stop = runs & used & ~out
        # Nobody lets the half run out and then calls timeout: a few seconds are left for one more snap.
        seconds[stop] = np.minimum(draw(p.dt_timeout, ctx, u[20]), np.maximum(self.clock[i] - LAST_SNAP, live))[stop]
        wait = stop & mine & (u[24] < p.wait[sit.last_kick(self.qtr[i], self.clock[i], self.score[o, i] - self.score[d, i], np.clip(after, 1, 99))])
        seconds[wait] = np.maximum(self.clock[i] - LAST_SNAP, live)[wait]
        kneel = (kind == KNEEL) & kept
        seconds[kneel] = draw(p.dt_kneel, 0, u[20])[kneel]
        seconds[kind == SPIKE] = 1
        for m2, tab in ((turned, p.dt_turnover), (td, p.dt_score), (kick, p.dt_kick)):
            seconds[m2] = draw(tab, 0, u[20])[m2]
        seconds = np.where(m, punt[:, 2], np.where(flag, event_flag[:, 2], seconds))
        self.moving[i] = kept & ~out & ~tacked
        self.spend(i, seconds, np.minimum(live, seconds))

        # Where the ball goes next.
        side = np.where(turned | downs | (kick & ~good) | (m & ~muffed), d, o)
        spot = np.select([picked, lost, downs, kick, m], [
            draw(p.pick_spot, np.minimum(yl // 20, 4), u[21]), np.clip(100 - after + draw(p.fumble_spot, 0, u[21]), 1, 99), 100 - spot,
            np.minimum(np.maximum(100 - (yl + 7), 1), 80), punt[:, 0]], spot)
        fresh |= turned | downs | kick | m
        self.off[i], self.yl[i] = side, spot
        self.down[i] = np.where(fresh, 1, next_down)
        self.togo[i] = np.where(fresh, np.minimum(10, spot), np.maximum(need, 1))
        self.togo[i] = np.minimum(self.togo[i], spot)

        # Points.
        got = np.zeros(n, np.int64)
        got[td] = self.touchdown(i[td], o[td], u[22:24, td])
        got[back] = self.touchdown(i[back], d[back], u[22:24, back], defense=True)
        self.score[o[good], i[good]] += 3
        self.off[i[good]], self.kick[i[good]], self.down[i[good]] = d[good], 1, 0
        self.score[d[safety], i[safety]] += 2
        self.off[i[safety]], self.kick[i[safety]], self.down[i[safety]] = d[safety], 2, 0
        scored = np.select([td, back, good, safety], [TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY], 0)
        end = self.clock[i]
        self.finish(i, td | good | safety | back | (side != o), back | safety)
        self.write(i, row, kind=kind, result=result, end_clock=end, yards=np.where(flag, move, gain), air=air,
                   first_down=fresh & ball & ~turned & ~downs, scored=scored, try_points=got, passer=np.where((kind == PASS) | (kind == SACK) | (kind == SPIKE), passer, NOBODY), player=np.where(kind == KNEEL, passer, player))

    def passes(self, i, kind, result, gain, air, o, g, dd, down, togo, yl, u, passer, player, last, stuck):
        """Works through a dropback: sack, scramble, throwaway, depth, interception, catch, yards after catch."""
        p, f = self.p, sit.field(yl)
        drop = kind == PASS
        qb = lambda name, m=slice(None): self.shift(name, o[m], i[m]) + (self.cast.shift("qb", name, i[m], o[m], passer[m]) if self.cast else 0)
        extra = lambda name: self.cast.shift("rec", name, i[t], o[t], player[t]) if self.cast else 0
        sack = drop & (u[0] < scale(p.sack.predict(dd, f, g), qb("sack")))
        run = drop & ~sack & (u[1] < scale(p.scramble.predict(dd, f, g), qb("scramble")))
        kind[sack], kind[run] = SACK, SCRAMBLE
        gain[sack] = draw(p.sack_yards, (yl >= lg.BACKED_UP).astype(int), u[2])[sack]
        gain[run] = draw(p.scramble_yards, f, u[2])[run]
        away = drop & ~sack & ~run & (u[2] < p.no_target.predict(dd, f, g))
        result[away] = THROWAWAY
        t = np.flatnonzero(drop & ~sack & ~run & ~away)
        if self.cast:
            player[t] = self.cast.pick("targets", i[t], o[t], yl[t])
            player[run] = passer[run]
        depth = draw(p.air, lg.depth_code(f[t], down[t], togo[t], last[t]), tilt(u[3, t], p.air_quarter[np.minimum(self.qtr[i[t]], 4) - 1] + qb("air", t) + extra("air"))).astype(np.int64)
        keys = [lg.air_code(depth), f[t] * 2 + (depth >= yl[t]), lg.throw_code(g[t], down[t], last[t], stuck[t])]
        air[t] = depth
        picked = u[4, t] < scale(p.intercept.predict(*keys), qb("intercept", t))
        caught = ~picked & (u[5, t] < p.complete.predict(*keys, shift=qb("complete", t) + extra("complete")))
        result[t] = np.select([picked, caught], [INTERCEPTED, COMPLETE], INCOMPLETE)
        room = yl[t] - depth
        after = np.where(room > 0, draw(p.after_catch, lg.catch_code(depth, np.maximum(room, 1)), tilt(u[6, t], qb("after_catch", t) + extra("after_catch"))), 0)
        gain[t] = np.where(caught, depth + after, 0)

    def call_timeout(self, i, o, ctx, moving, still, u):
        """Marks plays followed by a timeout, and those where the offense called it. Charges the timeout."""
        p, used = self.p, np.zeros(len(i), bool)
        asked = np.zeros(len(i))  # the defense's chance, so that the offense's own rate still holds after it
        for who, team, r in (("def", 1 - o, u[0]), ("off", o, u[1])):
            code = ctx + sit.N_CONTEXT * (self.timeouts[team, i] == 1)
            chance = np.where(moving, getattr(p, f"timeout_{who}_moving")[code], np.where(still, getattr(p, f"timeout_{who}_still")[code], 0))
            chance = np.where(self.timeouts[team, i] > 0, np.minimum(chance / (1 - asked), 1), 0)
            asked = chance if who == "def" else asked
            call = ~used & (r < chance)
            self.timeouts[team[call], i[call]] -= 1
            self.timeouts_used += call.sum()
            used |= call
            mine = call  # the offense comes second
        return used, mine
