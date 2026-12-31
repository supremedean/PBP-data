"""The game itself: possession by possession, for many games and many simulations at once.

Every row of the arrays is one simulated game. On each step every row plays one chance: the offense spends some seconds, then turns
it over, shoots or goes to the line, and a miss is rebounded. Each event is given to a player on court, so player numbers always
add up to the team's, and overtime, foul-outs and blowouts happen on their own.

`Teams` holds what differs between teams and players; `RULES` holds what is the same for everyone.

nba-engine.js plays the same game in the visitor's browser, so a change here must be made there too. nba/tests/test_rerun.py compares the two.
"""
from dataclasses import dataclass

import numpy as np

from .shape import MARGINS, PATH, SEGMENTS

BOX = ("PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", "PF", "ORB", "FGA", "FGM", "3PA", "FTA", "FTM", "SEC")
B = {s: i for i, s in enumerate(BOX)}
MADE_FG, DEF_REBOUND, LIVE_TURNOVER, DEAD_BALL, SECOND = range(5)  # how a chance starts, matching shape.durations
# Player rates the engine reads, all per minute on court except the shares.
RATES = ("two", "three", "trip", "tov", "ast", "stl", "blk", "orb", "drb", "pf", "fg2", "fg3", "ft", "own2", "own3", "and1")
R = {s: i for i, s in enumerate(RATES)}

RULES = {
    "common_foul": .066,  # chance a possession sees a foul away from a shot
    "offensive_foul": .11,  # share of turnovers that are offensive fouls
    "steal": .60,  # share of the remaining turnovers that are steals, for average defenders
    "block": .195, "block3": .014,  # share of missed shots
    "orb": .300, "orb3": .270, "orb_ft": .145,  # share of misses the offense gets back
    "team_orb": .22, "team_drb": .07,  # share of rebounds credited to no player
    "three_shots": .05,  # share of trips to the line for three shots
    "buzzer": .55,  # chance a team gets a shot off when the period runs out on it
    "tempo": 1.02,
    "comeback": .0045,  # shooting shift per point of lead: real leads shrink by about a tenth a quarter
    "comeback_late": .012, "late_cap": 10,  # the same from the fourth quarter on, and the lead past which it stops growing
    "trouble": 1.2,  # how much a coach would rather sit a man who has one foul more than the quarter's number, or five early in the fourth
    "careful": .6,  # how often a man with four fouls gets the next one, against his usual; the square of it with five
    "grab": .8, "grab_fade": .12,  # chance a trailing team fouls on purpose at the end, and how much that falls per point behind past 3
}


@dataclass
class Teams:
    """One entry per game: [game, side (0 home, 1 away), player]."""
    rates: np.ndarray  # [G, 2, P, len(RATES)]
    minutes: np.ndarray  # [G, 2, P] expected minutes, zero where there is no player
    spread: np.ndarray  # [G, 2, P] standard deviation of those minutes
    starter: np.ndarray  # [G, 2, P] chance he starts
    play: np.ndarray  # [G, 2, P] chance a healthy player gets in at all
    shot: np.ndarray  # [G, 2] shift of the offense's shooting, on the logit scale
    pace: np.ndarray  # [G] above 1 is faster
    turnovers: np.ndarray  # [G, 2] how the opponent changes this offense's turnovers, and so on
    trips: np.ndarray
    threes: np.ndarray
    average: np.ndarray  # league average of each rate for five players on court, [len(RATES)]
    fit: np.ndarray = None  # [G, 2, P] chance he is healthy enough to dress, below 1 for a player listed as day to day; None means everyone is


@dataclass
class Noise:
    """How much a night differs from the average night, beyond the luck of each play. Set so that props miss by as much as the simulator says (REPORTS.md, 31 December 2026)."""
    shot: float = .03
    pace: float = .009
    use: float = .077  # how involved a player is
    skill: float = .218  # assists, rebounds, steals and blocks
    form: float = .02  # shooting: real players have next to no hot or cold nights beyond luck
    busy: float = .16  # shared by everything he does
    fade: float = .3  # how fast use and busy shrink with a man's usual minutes
    warm: float = .038  # whoever shoots well stays on court: shift of his shooting for each minute beyond his usual, less for those who always play


def logit(p):
    return np.log(p / (1 - p))


def expit(x):
    return 1 / (1 + np.exp(-x))


def draw_minutes(rng, teams, g, noise=1.):
    """Target minutes per simulation. They always add up to 240 a side and nobody passes 44."""
    m, sd, play = teams.minutes[g], teams.spread[g], teams.play[g]
    order, able = play + m / 1000, True
    if teams.fit is not None and (teams.fit < 1).any():
        # Injuries come first: whoever sits out hurt goes behind everyone who can play.
        able = (m > 0) & (rng.random(m.shape, np.float32) < teams.fit[g])
        order = order + 10 * able
    # The eight most likely of those who can play always do, so a side never runs out of men.
    here = (m > 0) & (able & (rng.random(m.shape, np.float32) < play) | (np.argsort(np.argsort(-order, -1), -1) < 8))
    # Left tail: early injuries, foul trouble and short leashes cost more minutes than good nights add.
    z = rng.standard_normal(m.shape, np.float32)
    z = np.where(z < 0, 1.15 * z, .85 * z) + .12
    t = np.where(here, np.clip(m + noise * sd * z, .5, 44), 0)
    for _ in range(4):
        room = np.where(here, np.maximum(t, 1) * (46 - t), 0)
        t = np.clip(t + room / np.maximum(room.sum(-1, keepdims=True), 1e-6) * (240 - t.sum(-1, keepdims=True)), 0, 44)
    return t


class Sim:
    def __init__(self, teams, sims, seed, noise=Noise(), rules=RULES, log=False):
        z = np.load(PATH)
        self.rules, self.teams, self.noise, self.rng = RULES | rules, teams, noise, np.random.default_rng(seed)
        self.length = np.cumsum(z["durations"], 1).astype(np.float32)
        self.length /= self.length[:, -1:]
        self.curves, self.blowout = (z["bench"].astype(np.float32), z["starters"].astype(np.float32)), z["blowout"]
        rng, G = self.rng, len(teams.pace)
        self.g = g = np.repeat(np.arange(G), sims)
        self.n = n = len(g)
        self.sims, self.players = sims, teams.minutes.shape[2]
        self.minutes = draw_minutes(rng, teams, g)
        started = rng.random((n, 2, self.players), np.float32)
        # Exactly five starters: the five highest draws, weighted by how likely each man is to start.
        key = np.where(self.minutes > 0, started ** (1 / np.clip(teams.starter[g] ** 2 / (1.0001 - teams.starter[g]), 1e-3, 1e3)), -1)
        self.starts = np.zeros((n, 2, self.players), bool)
        np.put_along_axis(self.starts, np.argpartition(-key, 5, -1)[..., :5], True, -1)
        self.plan()
        r = teams.rates[g].astype(np.float32)
        level = ((24 / np.clip(teams.minutes, 8, 40)) ** noise.fade)[g].astype(np.float32)

        def bump(sd, *names):
            f = np.exp(sd * rng.standard_normal((n, 2, self.players), np.float32) - sd * sd / 2)
            for name in names:
                r[..., R[name]] *= f

        bump(noise.busy * level, "two", "three", "trip", "tov", "ast", "orb", "drb")
        bump(noise.use * level, "two", "three", "trip", "tov")
        for name in ("ast", "stl", "blk", "orb"):
            bump(noise.skill, name)
        bump(noise.skill * .8, "drb")
        shift = teams.shot[g] + noise.shot * rng.standard_normal((n, 2), np.float32)
        form = noise.form * rng.standard_normal((n, 2, self.players), np.float32) + shift[..., None]
        # Against his share of the 240, because `minutes` is aimed again and again by project.share_out and need not add up.
        due = (teams.minutes * teams.play * (1 if teams.fit is None else teams.fit)).sum(-1, keepdims=True)
        usual = np.maximum(teams.minutes * 240 / np.maximum(due, 1), 1)
        # His shooting is known per shot and most shots fall on his long nights, hence the last term.
        form += ((noise.warm * np.maximum(1 - (usual / 38) ** 2, 0))[g] * (self.minutes - (usual + teams.spread ** 2 / usual / 2)[g])).astype(np.float32)
        for name in ("fg2", "fg3"):
            r[..., R[name]] = expit(logit(np.clip(r[..., R[name]], .02, .98)) + form)
        self.r = r
        self.pace = (teams.pace[g] * np.exp(noise.pace * rng.standard_normal(n))).astype(np.float32)
        self.box = np.zeros((n, 2, self.players, len(BOX)), np.int16)
        self.score, self.team_reb = np.zeros((n, 2), np.int32), np.zeros((n, 2), np.int32)
        self.quarters = np.zeros((n, 5, 2), np.int16)
        self.period, self.clock = np.ones(n, np.int8), np.full(n, 720, np.float32)
        self.fouls = np.zeros((n, 2), np.int16)
        self.tip = rng.integers(0, 2, n)
        self.off, self.start = self.tip.copy(), np.full(n, DEAD_BALL)
        self.on, self.segment = np.zeros((n, 2, 5), np.int64), np.full(n, -1)
        self.garbage = np.zeros(n, bool)
        self.log = [] if log else None
        self.chances = 0
        self.wary = np.array([1, 1, 1, 1, self.rules["careful"], self.rules["careful"] ** 2, 0, 0])

    def plan(self):
        """Chance of being on court in each two-minute segment, given target minutes and whether he starts."""
        level = np.clip((self.minutes - 2.5) / 5, 0, 8.999)
        low = level.astype(int)
        part = (level - low)[..., None].astype(np.float32)
        curves = np.stack(self.curves)[self.starts.astype(int), low] * (1 - part) + np.stack(self.curves)[self.starts.astype(int), low + 1] * part
        # The curve gives the pattern, the target gives the amount.
        self.want = curves * np.minimum(1.6, self.minutes[..., None] / np.maximum(2 * curves.sum(-1, keepdims=True), .5))

    def lineups(self, rows):
        """Picks five a side: planned minutes for this stretch, plus whatever he is behind or ahead of plan."""
        rng, seg = self.rng, self.segment[rows]
        reg = np.minimum(seg, SEGMENTS - 1)
        want = np.take_along_axis(self.want[rows], reg[:, None, None, None], -1)[..., 0]
        due = np.where((np.arange(SEGMENTS)[None] < seg[:, None])[:, None, None], self.want[rows], 0).sum(-1)
        played = self.box[rows, :, :, B["SEC"]] / 120
        score = want + .55 * (due - played) + .18 * rng.standard_normal(want.shape, np.float32)
        extra = seg >= SEGMENTS
        score[extra] = self.minutes[rows][extra] / 30 + .25 * rng.standard_normal(score[extra].shape, np.float32)
        # Blowouts: both coaches empty the bench, and it stays empty unless the game gets close again.
        lead = np.abs(self.score[rows, 0] - self.score[rows, 1])
        late = (seg >= SEGMENTS - 6) & ~extra
        if late.any():
            now, before = np.clip(seg - 18, 0, 5), np.clip(seg - 19, 0, 5)
            size = np.searchsorted(MARGINS, lead, "right")
            p, q = self.blowout[now, size], np.where(now > 0, self.blowout[before, size], 0)
            self.garbage[rows] = late & ((self.garbage[rows] & (p > .1)) | (rng.random(len(rows)) < np.clip((p - q) / np.maximum(1 - q, .05), 0, 1)))
            sit = self.garbage[rows]
            score[sit] = -self.minutes[rows][sit] / 30 + .25 * rng.standard_normal(score[sit].shape, np.float32)
        score[(self.minutes[rows] <= 0)] = -50
        fouls = self.box[rows, :, :, B["PF"]]
        score -= self.rules["trouble"] * ((fouls > np.minimum(seg // 6, 3)[:, None, None] + 1) & (seg < SEGMENTS - 3)[:, None, None])
        score[fouls >= 6] -= 20
        self.on[rows] = np.argpartition(-score, 5, -1)[..., :5]

    def pick(self, weights):
        c = np.cumsum(weights, 1)
        return np.minimum((self.rng.random(len(c), np.float32)[:, None] * c[:, -1:] > c).sum(1), 4)

    def add(self, rows, side, who, **stats):
        for k, v in stats.items():
            self.box[rows, side, who, B[k]] += np.asarray(v).astype(np.int16)

    def points(self, rows, side, who, n):
        self.box[rows, side, who, B["PTS"]] += n.astype(np.int16)
        self.score[rows, side] += n
        self.quarters[rows, np.minimum(self.period[rows], 5) - 1, side] += n.astype(np.int16)

    def note(self, rows, side, who, what, n=0):
        if self.log is not None:
            self.log.append((rows.copy(), self.period[rows].copy(), self.clock[rows].copy(), np.asarray(side).copy(), np.asarray(who).copy(), what, np.broadcast_to(n, len(rows)).copy()))

    def free_throws(self, rows, side, who, shots):
        """Takes the shots and says where the last one was missed."""
        p = self.r[rows, side, who, R["ft"]]
        hit = self.rng.random((len(rows), 3), np.float32) < p[:, None]
        taken = np.arange(3)[None] < shots[:, None]
        made = (hit & taken).sum(1)
        self.add(rows, side, who, FTA=shots, FTM=made)
        self.points(rows, side, who, made)
        self.note(rows, side, who, "FT", made + 10 * shots)
        return ~hit[np.arange(len(rows)), shots - 1]

    def rebound(self, rows, base):
        """A miss: the offense keeps the ball for a second chance or the defense takes it."""
        if not len(rows):
            return
        off, rng, avg = self.off[rows], self.rng, self.teams.average
        i = np.arange(len(rows))[:, None]
        mine, theirs = self.on[rows, off], self.on[rows, 1 - off]
        wo, wd = self.r[rows[:, None], off[:, None], mine, R["orb"]], self.r[rows[:, None], 1 - off[:, None], theirs, R["drb"]]
        p = expit(logit(base) + .8 * np.log(wo.sum(1) / avg[R["orb"]]) - .5 * np.log(wd.sum(1) / avg[R["drb"]]))
        won = rng.random(len(rows)) < p
        for keep, side, men, w, share, extra in ((won, off, mine, wo, "team_orb", 1), (~won, 1 - off, theirs, wd, "team_drb", 0)):
            k = keep & (rng.random(len(rows)) >= self.rules[share])
            who = men[k][np.arange(k.sum()), self.pick(w[k])]
            self.add(rows[k], side[k], who, REB=1, ORB=extra)
            self.note(rows[k], side[k], who, "ORB" if extra else "DRB")
            self.team_reb[rows[keep & ~k], side[keep & ~k]] += 1
        self.start[rows[won]] = SECOND
        lost = rows[~won]
        self.off[lost], self.start[lost] = 1 - self.off[lost], DEF_REBOUND

    def flip(self, rows, start):
        self.off[rows], self.start[rows] = 1 - self.off[rows], start

    def next_period(self, rows):
        """Starts the next quarter or overtime, or ends the game."""
        over = (self.period[rows] >= 4) & (self.score[rows, 0] != self.score[rows, 1])
        self.period[rows[over]] = 99
        rows = rows[~over]
        self.period[rows] += 1
        p = self.period[rows]
        self.clock[rows] = np.where(p > 4, 300, 720)
        self.fouls[rows] = 0
        # The team that lost the tip starts the second and third quarters.
        self.off[rows] = np.where(p > 4, self.rng.integers(0, 2, len(rows)), np.where(p == 4, self.tip[rows], 1 - self.tip[rows]))
        self.start[rows] = DEAD_BALL

    def step(self, rows):
        rng, rules, avg = self.rng, self.rules, self.teams.average
        n = len(rows)
        self.chances += n
        at = np.where(self.period[rows] <= 4, (self.period[rows] - 1) * 6 + np.minimum(5, (720 - self.clock[rows]) // 120),
                      SEGMENTS + (self.period[rows] - 5) * 3 + (300 - self.clock[rows]) // 120).astype(int)
        new = at != self.segment[rows]
        if new.any():
            self.segment[rows[new]] = at[new]
            self.lineups(rows[new])
        off, dfn, clock = self.off[rows], 1 - self.off[rows], self.clock[rows]
        lead = self.score[rows, off] - self.score[rows, dfn]
        last = self.period[rows] >= 4
        # --- time ---
        u = rng.random(n, np.float32)
        t = (u[:, None] > self.length[self.start[rows]]).sum(1) - rng.random(n, np.float32) * .99
        t = np.maximum(.3, t / self.pace[rows] / rules["tempo"])
        # Behind late: hurry. Ahead late: use the clock, unless the other side fouls on purpose.
        hurry = last & (lead < 0) & (lead > -14) & (clock < 120)
        t = np.where(hurry, t * np.where(clock < 40, .5, .75), t)
        milk = last & (lead > 0) & (clock < 100)
        t = np.where(milk, np.maximum(t, np.minimum(23, 12 + t * .5)), t)
        hold = (clock < 34) & ~(last & (lead < 0)) & (clock > 24)  # last shot of a quarter
        t = np.where(hold & (rng.random(n) < .3), clock - 24 + rng.random(n) * 6, t)
        grab = last & (lead > 0) & (lead <= 8) & (clock < 14 + 5 * lead) & (clock < 40) & (rng.random(n) < rules["grab"] - rules["grab_fade"] * np.maximum(lead - 3, 0))
        t = np.where(grab, np.minimum(1 + 4 * rng.random(n), clock * .9), t)
        out = t >= clock
        shot = ~out | (rng.random(n) < rules["buzzer"])
        t = np.where(out, clock, t)
        # Nobody shoots when the period ends on a team that is already winning.
        shot &= ~(out & last & (lead > 0))
        self.clock[rows] = clock - t
        i = np.arange(n)[:, None]
        men, foes = self.on[rows, off], self.on[rows, dfn]
        for side, five in ((off, men), (dfn, foes)):
            self.box[rows[:, None], side[:, None], five, B["SEC"]] += self.whole(t)[:, None]
        # --- fouls away from the shot ---
        foul = (grab | (rng.random(n) < rules["common_foul"] * self.r[rows[:, None], dfn[:, None], foes, R["pf"]].sum(1) / avg[R["pf"]])) & shot
        k = np.flatnonzero(foul)
        self.personal(rows[k], dfn[k], foes[k])
        f, before = self.fouls[rows, dfn], 0
        bonus = foul & ((f > np.where(self.period[rows] > 4, 3, 4)) | ((self.clock[rows] < 120) & (f >= 2)))
        k = np.flatnonzero(bonus)
        if len(k):
            w = self.r[rows[k][:, None], off[k][:, None], men[k], R["trip"]] * np.where(grab[k][:, None], self.r[rows[k][:, None], off[k][:, None], men[k], R["ft"]] ** 2, 1)
            who = men[k][np.arange(len(k)), self.pick(w)]
            missed = self.free_throws(rows[k], off[k], who, np.full(len(k), 2))
            self.after_line(rows[k], missed)
        # --- the main event ---
        k = np.flatnonzero(shot & ~bonus)
        row, o, d, five, them = rows[k], off[k], dfn[k], men[k], foes[k]
        rate = self.r[row[:, None], o[:, None], five]  # [n, 5, rates]
        g = self.g[row]
        need = (last[k] & (lead[k] <= -3) & (self.clock[row] < 45))[:, None]  # must have threes
        w = np.stack([rate[..., R["two"]] * np.where(need, .45, 1), rate[..., R["three"]] * self.teams.threes[g, o][:, None] * np.where(need, 1.9, 1),
                      rate[..., R["trip"]] * self.teams.trips[g, o][:, None], rate[..., R["tov"]] * self.teams.turnovers[g, o][:, None]], -1)
        c = np.cumsum(w.reshape(len(k), 20), 1)
        e = np.minimum((rng.random(len(k), np.float32)[:, None] * c[:, -1:] > c).sum(1), 19)
        slot, kind = e // 4, e % 4
        who = five[np.arange(len(k)), slot]
        mine = rate[np.arange(len(k)), slot]
        # turnovers
        j = np.flatnonzero(kind == 3)
        self.add(row[j], o[j], who[j], TOV=1)
        self.note(row[j], o[j], who[j], "TOV")
        charge = rng.random(len(j)) < rules["offensive_foul"]
        c = j[charge]
        self.add(row[c], o[c], who[c], PF=1)
        self.segment[row[c[self.box[row[c], o[c], who[c], B["PF"]] >= 6]]] = -1
        ws = self.r[row[j][:, None], d[j][:, None], them[j], R["stl"]]
        stolen = ~charge & (rng.random(len(j)) < rules["steal"] / (1 - rules["offensive_foul"]) * (ws.sum(1) / avg[R["stl"]]) ** .8)
        s = j[stolen]
        thief = them[s][np.arange(len(s)), self.pick(ws[stolen])]
        self.add(row[s], d[s], thief, STL=1)
        self.note(row[s], d[s], thief, "STL")
        self.flip(row[s], LIVE_TURNOVER)
        self.flip(row[j[~stolen]], DEAD_BALL)
        # fouled in the act, no basket
        j = np.flatnonzero(kind == 2)
        self.personal(row[j], d[j], them[j])
        shots = np.where(rng.random(len(j)) < rules["three_shots"], 3, 2)
        self.after_line(row[j], self.free_throws(row[j], o[j], who[j], shots))
        # shots
        j = np.flatnonzero(kind < 2)
        three = kind[j] == 1
        p = np.where(three, mine[j, R["fg3"]], mine[j, R["fg2"]])
        ahead, cap = lead[k][j], rules["late_cap"]
        p = p - np.where(last[k][j], rules["comeback_late"] * np.clip(ahead, -cap, cap), rules["comeback"] * np.clip(ahead, -30, 30)) * p * (1 - p)
        good = rng.random(len(j)) < p
        row, o, d, five, them, who, mine, slot = row[j], o[j], d[j], five[j], them[j], who[j], mine[j], slot[j]
        self.add(row, o, who, FGA=1, **{"3PA": three})
        m = np.flatnonzero(good)
        self.add(row[m], o[m], who[m], FGM=1, **{"3PM": three[m]})
        self.points(row[m], o[m], who[m], 2 + three[m].astype(int))
        self.note(row[m], o[m], who[m], "MAKE", 2 + three[m])
        wa = self.r[row[m][:, None], o[m][:, None], five[m], R["ast"]]
        level = np.clip(wa.sum(1) / avg[R["ast"]], .5, 2) ** .6
        wa[np.arange(len(m)), slot[m]] = 0
        helped = rng.random(len(m)) < (1 - np.where(three[m], mine[m, R["own3"]], mine[m, R["own2"]])) * level
        h = m[helped]
        passer = five[h][np.arange(len(h)), self.pick(wa[helped])]
        self.add(row[h], o[h], passer, AST=1)
        self.note(row[h], o[h], passer, "AST")
        extra = rng.random(len(m)) < np.where(three[m], .12, 1) * mine[m, R["and1"]]
        a = m[extra]
        self.flip(row[m[~extra]], MADE_FG)
        self.personal(row[a], d[a], them[a])
        self.after_line(row[a], self.free_throws(row[a], o[a], who[a], np.ones(len(a), int)))
        m = np.flatnonzero(~good)
        self.note(row[m], o[m], who[m], "MISS", 2 + three[m])
        wb = self.r[row[m][:, None], d[m][:, None], them[m], R["blk"]]
        blocked = rng.random(len(m)) < np.where(three[m], rules["block3"], rules["block"]) * np.clip(wb.sum(1) / avg[R["blk"]], .3, 2.5) ** .85
        s = m[blocked]
        big = them[s][np.arange(len(s)), self.pick(wb[blocked])]
        self.add(row[s], d[s], big, BLK=1)
        self.note(row[s], d[s], big, "BLK")
        alive = self.clock[row[m]] > 0
        self.rebound(row[m][alive], np.where(three[m][alive], rules["orb3"], rules["orb"]))
        # --- end of the period ---
        done = self.clock[rows] <= 0
        self.next_period(rows[done])

    def whole(self, t):
        """Whole seconds on average, so minutes stay exact without storing fractions."""
        return (t + self.rng.random(len(t))).astype(np.int16)

    def personal(self, rows, side, men):
        if len(rows):
            w = self.r[rows[:, None], side[:, None], men, R["pf"]] * self.wary[np.minimum(self.box[rows[:, None], side[:, None], men, B["PF"]], 7)]
            who = men[np.arange(len(rows)), self.pick(w)]
            self.add(rows, side, who, PF=1)
            self.segment[rows[self.box[rows, side, who, B["PF"]] >= 6]] = -1  # fouled out: new lineup before the next chance
            self.fouls[rows, side] += 1

    def after_line(self, rows, missed):
        self.flip(rows[~missed], MADE_FG)
        live = missed & (self.clock[rows] > 0)
        self.rebound(rows[live], self.rules["orb_ft"])

    def run(self):
        while True:
            rows = np.flatnonzero(self.period < 99)
            if not len(rows):
                return self
            self.step(rows)
