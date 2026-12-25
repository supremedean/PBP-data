"""Which team scores the first touchdown, and how.

Two models. The line model, a multinomial logistic regression on the spread and total's team totals, decides which team
scores first and how. The drive model works out, possession by possession, the chance that each drive ends in a touchdown,
and follows the alternating drives from the opening kickoff until one does. It supplies what a line cannot: timing, opening
drives, and how a club's own first touchdown comes once the other has scored. It uses exact probabilities over field
position and clock rather than random sims, so there is no sampling error.

The drive model once had 75% of the say in who scores first. On 2021 to 2025 that only tied the line model, and it priced
strong home favorites too low, so its weight is now zero.
"""
import argparse
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from sim.features import team as strength
from sim.timeutil import pregame

from .fit import Softmax, blend, brier, log_loss, paired
from .store import END_OF_HALF, ENDS, FIELD_GOAL, GIVE, OPP_TD, PASS_TD, PUNT, RUSH_TD

# The first touchdown's outcomes, in this order everywhere.
OUTCOMES = ["home_rush", "home_pass", "away_rush", "away_pass", "home_dst", "away_dst", "none"]
GROUPS = {"home_offense": [0, 1], "away_offense": [2, 3], "dst": [4, 5], "none": [6]}
CACHE = Path(__file__).resolve().parent / "cache" / "backtest"
MAX_DRIVES = 24                                             # in one half; real halves have at most about 16
LOOKBACK_DAYS = 730
STEP = 30                                                   # seconds per clock bin
BINS = 1800 // STEP
LATE = 600 // STEP                                          # hurried drives in the last ten minutes of a half are timed apart
LONGEST = 900 // STEP                                       # a drive over 15 minutes is counted as 15
STARTS = np.array([5, 15, 25, 35, 45, 55, 63, 68, 72, 77, 85, 94])     # typical yards to go in each field-position bin
EDGES = np.array([10, 20, 30, 40, 50, 60, 66, 70, 75, 80, 90])
RECEIVE_GAMES = 12.0                                        # how many games at an even chance each coach starts with


def outcome_codes(first):
    """Index into OUTCOMES for each row of the `first` table joined to its game."""
    home = pl.col("team") == pl.col("home_team")
    return first.with_columns(pl.when(pl.col("unit") == "none").then(6).when(pl.col("unit") != "offense").then(pl.when(home).then(4).otherwise(5))
                              .otherwise(pl.when(home).then(0).otherwise(2) + (pl.col("kind") == "pass").cast(pl.Int32)).cast(pl.Int32).alias("y"))


# -- features --------------------------------------------------------------------------------------------------------

def recent(view):
    """Only the last two seasons matter to a 10-week half-life, and it keeps this fast."""
    class Recent:
        at = view.at

        @staticmethod
        def read(name):
            return view.read(name).filter(pl.col("kickoff") > view.at - pl.duration(days=LOOKBACK_DAYS))
    return Recent


def ratings(view):
    """One row per club: opponent-adjusted strength, early-game strength, red zone touchdown rates. Higher is always better for the offense."""
    v = recent(view)
    base = strength.ratings(v)
    out = base.select("team", *[pl.col(f"{s}_{k}_epa").alias(f"{s}_{k}") for s in ("off", "def") for k in ("pass", "run")])
    weeks = strength.weeks_ago(view.at)
    w = 0.5 ** (weeks / strength.HALF_LIFE_WEEKS)
    early = strength.scrimmage(v.read("plays")).sort("game_id", "order_sequence").filter(pl.int_range(pl.len()).over("game_id", "posteam") < 15).with_columns(w.alias("w"))
    league = early.select((pl.col("epa") * pl.col("w")).sum() / pl.col("w").sum()).item()
    shrink = lambda total, n, mean, prior: ((total + prior * mean) / (n + prior) - mean)
    red = v.read("drives").filter((pl.col("closest") <= 20) & ~pl.col("overtime")).with_columns(w.alias("w"), pl.col("end").is_in([RUSH_TD, PASS_TD]).cast(pl.Float64).alias("td"))
    mean_red = red.select((pl.col("td") * pl.col("w")).sum() / pl.col("w").sum()).item()
    for side, key, d_key in (("off", "posteam", "team"), ("def", "defteam", "opp")):
        e = early.group_by(pl.col(key).alias("team")).agg(shrink((pl.col("epa") * pl.col("w")).sum(), pl.col("w").sum(), league, 150.0).alias(f"{side}_early"))
        r = red.group_by(pl.col(d_key).alias("team")).agg(shrink((pl.col("td") * pl.col("w")).sum(), pl.col("w").sum(), mean_red, 40.0).alias(f"{side}_red"))
        out = out.join(e, on="team", how="left").join(r, on="team", how="left")
    return out.fill_null(0.0).sort("team")


RATED = [f"{s}_{k}" for s in ("off", "def") for k in ("pass", "run", "early", "red")]


def receive_rates(view):
    """How often each coach's club has received the opening kickoff, pulled toward half. A coach who defers more receives less.

    Nobody publishes toss winners in the free data, only who received.
    """
    k = view.read("kickoffs").filter(pl.col("n") == 0).select("game_id", "team")
    c = view.read("coaches").join(view.read("schedule").select("game_id", "home_team", "away_team"), on="game_id").join(k, on="game_id")
    rows = pl.concat([c.select(pl.col(f"{s}_coach").alias("coach"), (pl.col(f"{s}_team") == pl.col("team")).cast(pl.Float64).alias("got")) for s in ("home", "away")])
    r = rows.group_by("coach").agg(pl.len().alias("n"), pl.col("got").sum())
    return dict(zip(r["coach"], (r["got"] + RECEIVE_GAMES * 0.5) / (r["n"] + RECEIVE_GAMES)))


def receives(rates, home_coach, away_coach):
    """P(the home team receives the opening kickoff). With a fair toss it is a half plus the difference between the two
    coaches' rates, whatever share of the league defers, so no league number is needed."""
    return float(np.clip(0.5 + rates.get(home_coach, 0.5) - rates.get(away_coach, 0.5), 0.02, 0.98))


def implied(spread, total):
    """Team totals from the line. nflverse's spread is the home team's expected margin."""
    return (total + spread) / 2, (total - spread) / 2


# -- baseline --------------------------------------------------------------------------------------------------------

def baseline_x(home, away):
    h, a = np.maximum(home, 6.0), np.maximum(away, 6.0)
    return np.c_[np.log(h / a), np.log(h + a)]


# -- drive model -----------------------------------------------------------------------------------------------------

def drive_x(start, left, team_total, opp_total, r, opening, home, columns):
    """One row per possession. `left` is seconds to the end of the half. `r` holds the eight RATED numbers: this offense, then the defense it faces."""
    s, left = np.asarray(start, float), np.asarray(left, float)
    parts = {
        "field": np.c_[s / 50, np.maximum(s - 60, 0) / 20, np.maximum(s - 80, 0) / 10, np.maximum(20 - s, 0) / 10],
        "clock": np.c_[left < 45, left < 75, left < 150, left < 300, (left < 150) * s / 50],
        "totals": np.c_[np.log(np.maximum(team_total, 6) / 22), np.log(np.maximum(opp_total, 6) / 22)],
        "ratings": np.c_[r[:, 0], r[:, 1], r[:, 4], r[:, 5]],
        "red": np.c_[r[:, 3], r[:, 7]],
        "early": np.c_[r[:, 2], r[:, 6]],
        "opening": np.c_[opening],
        "home": np.c_[home]}
    return np.concatenate([np.broadcast_to(parts[c], (len(s), parts[c].shape[1])) for c in columns], axis=1).astype(float)


SHIPPED = ("field", "clock", "totals", "opening", "home")


@dataclass
class DriveTables:
    """League-wide pieces of the walk: how long drives last, where the next one starts, and what kickoffs do."""
    seconds: np.ndarray = None      # [late in the half?][ending][start bin group][clock bins]
    after: np.ndarray = None        # [ending][start bin][next start bin], for endings with no kickoff
    kickoff: np.ndarray = None      # [start bin] after a kickoff
    kick_td: float = 0.002
    overtime: float = 0.025         # P(first touchdown comes in overtime | none in regulation)
    overtime_club: float = 0.02     # P(a club scores one in overtime | it had none in regulation)
    note: dict = field(default_factory=dict)


def start_bin(yl):
    return np.searchsorted(EDGES, np.asarray(yl, float), side="left")


def tables(view, kicks_kept=900):
    d = view.read("drives").filter(~pl.col("overtime") & pl.col("end").is_not_null() & (pl.col("season") >= view.at.year - 4))
    t = DriveTables()
    group = lambda b: np.minimum(b // 4, 2)
    end, sb = d["end"].to_numpy(), start_bin(d["start"].to_numpy())
    secs = np.clip(d["seconds"].to_numpy() / STEP, 0, LONGEST - 1.001)
    low = secs.astype(int)
    kept = d["next_clock"].is_not_null().to_numpy()
    t.seconds = np.full((2, len(ENDS), 3, LONGEST), 1e-4)
    late = (d["half_left"].to_numpy() <= LATE * STEP).astype(int)
    # A 100 second drive counts two thirds as 90 seconds and one third as 120, so the average length is kept.
    np.add.at(t.seconds, (late[kept], end[kept], group(sb[kept]), low[kept]), 1 - (secs - low)[kept])
    np.add.at(t.seconds, (late[kept], end[kept], group(sb[kept]), low[kept] + 1), (secs - low)[kept])
    t.seconds /= t.seconds.sum(-1, keepdims=True)
    follow = kept & (d["next_team"] == d["opp"]).fill_null(False).to_numpy() & np.isin(end, [PUNT, GIVE])
    nxt = start_bin(d["next_start"].fill_null(75).to_numpy())
    t.after = np.zeros((len(ENDS), len(STARTS), len(STARTS)))
    np.add.at(t.after, (end[follow], sb[follow], nxt[follow]), 1)
    pooled = t.after.sum(1, keepdims=True)
    t.after = t.after + 8 * pooled / np.maximum(pooled.sum(-1, keepdims=True), 1)
    t.after /= np.maximum(t.after.sum(-1, keepdims=True), 1e-9)
    # Kickoff rules changed in 2024 and again in 2025, so only the most recent kickoffs count.
    k = view.read("kickoffs").sort("as_of", "order_sequence")
    recent_k = k.filter(pl.col("start").is_not_null()).tail(kicks_kept)
    t.kickoff = np.bincount(start_bin(recent_k["start"].to_numpy()), minlength=len(STARTS)) + 0.5
    t.kickoff = t.kickoff / t.kickoff.sum()
    allk = k.tail(6000)
    t.kick_td = float((allk["returned"].sum() + 2) / (len(allk) + 1000))
    # Overtime: scoreless-by-touchdown games are rare, so this is counted with a prior of 1 in 40.
    f = view.read("first")
    none, ot = f.filter(pl.col("unit") == "none").height, f.filter(pl.col("qtr") >= 5).height
    t.overtime = (ot + 1) / (none + ot + 40)
    own = view.read("touchdowns").sort("game_id", "n").unique(["game_id", "team"], keep="first", maintain_order=True)
    late, dry = own.filter(pl.col("qtr") >= 5).height, 2 * f.height - len(own)
    t.overtime_club = (late + 1) / (late + dry + 40)
    return t


def matrices(t):
    """move[ending][start group] turns a clock bin into the bin where the drive ends. A drive that ends any way other
    than the half running out must fit in what is left, so its time distribution is cut there and rescaled."""
    out = np.zeros((len(ENDS), 3, BINS, BINS + 1))
    for b in range(1, BINS + 1):                    # row b - 1 is "b bins left"
        use = min(b + 1, t.seconds.shape[-1])       # a drive may use up every second
        q = t.seconds[int(b <= LATE), :, :, :use]
        out[:, :, b - 1, b - np.arange(use)] = q / q.sum(-1, keepdims=True)
    return out


def walk(chance, t, home_first, stop=None):
    """Follow the drives in many games at once, from the opening kickoff to the first touchdown.

    chance[game, side, own first drive? (0 yes, 1 no), clock bin, start bin, ending] is how a drive ends.
    stop=None stops at anybody's touchdown. stop=0 (home) or 1 stops only when that side scores, and plays on through
    the other side's touchdowns, which gives how that club's own first touchdown comes.

    Returns arrays by game: score[side][rush, pass, return], drive[n] (its last entry holds the whole second half), opening[side], q1, and none, the chance nobody
    who counts has scored when regulation ends. score and none add up to 1.
    """
    games = len(chance)
    move = matrices(t)
    ns = len(STARTS)
    group = np.minimum(np.arange(ns) // 4, 2)
    counts = (lambda s: True) if stop is None else (lambda s: s == stop)
    score, by_drive, opening, q1 = np.zeros((games, 2, 3)), np.zeros((games, MAX_DRIVES)), np.zeros((games, 2)), np.zeros(games)
    begin = np.stack([np.asarray(home_first, float), 1 - np.asarray(home_first, float)], 1)      # mass by who receives the opening kickoff
    none = np.zeros(games)
    for opener in (0, 1):
        alive_mass = begin[:, opener]
        for half in (0, 1):
            receiver = opener if half == 0 else 1 - opener
            kicked = np.zeros((games, 2, BINS + 1))                      # kickoff due, by receiving side and clock
            kicked[:, receiver, BINS] = alive_mass
            ball = np.zeros((games, 2, BINS + 1, ns))                    # drive about to start
            ended = np.zeros(games)
            for n in range(MAX_DRIVES):
                ended += kicked[:, :, 0].sum(1)                          # no kickoff once time is up
                kicked[:, :, 0] = 0
                for _ in range(2):                                       # a kickoff returned for a score brings another kickoff
                    back, again = kicked * t.kick_td, np.zeros_like(kicked)
                    for s in (0, 1):
                        ball[:, s] += (kicked[:, s] * (1 - t.kick_td))[:, :, None] * t.kickoff
                        if counts(s):
                            mass = back[:, s].sum(1)
                            score[:, s, 2] += mass
                            by_drive[:, min(n, MAX_DRIVES - 2) if half == 0 else -1] += mass
                            if half == 0:
                                q1 += back[:, s, BINS // 2:].sum(1)
                        else:
                            again[:, 1 - s] += back[:, s]
                    kicked = again
                # The sliver after two returned kickoffs in a row starts from a kickoff without a return.
                ball += kicked[:, :, :, None] * t.kickoff
                kicked = np.zeros_like(kicked)
                ended += ball[:, :, 0].sum((1, 2))                       # no time left
                live = ball[:, :, 1:]
                if live.sum() < 1e-7 * games:
                    ended += live.sum((1, 2, 3))
                    break
                fresh = 0 if half == 0 and n < 2 else 1
                flow = live[..., None] * chance[:, :, fresh]             # [game, side, clock, start, ending]
                ball = np.zeros_like(ball)
                ended += flow[..., END_OF_HALF].sum((1, 2, 3))
                for g in range(3):
                    part = flow[:, :, :, group == g]
                    for e in (PUNT, GIVE):
                        spot = part[..., e] @ t.after[e][group == g]     # [game, side, clock, next start]
                        ball[:, ::-1] += np.matmul(move[e, g].T, spot)
                    mass = part.sum(3)                                   # [game, side, clock, ending]
                    kicked[:, ::-1] += mass[..., FIELD_GOAL] @ move[FIELD_GOAL, g]
                    for e in (RUSH_TD, PASS_TD, OPP_TD):
                        when = mass[..., e] @ move[e, g]                 # [game, side with the ball, clock after]
                        for s in (0, 1):
                            who = 1 - s if e == OPP_TD else s
                            if not counts(who):
                                kicked[:, 1 - who] += when[:, s]
                                continue
                            total = when[:, s].sum(1)
                            score[:, who, 2 if e == OPP_TD else e] += total
                            by_drive[:, min(n, MAX_DRIVES - 2) if half == 0 else -1] += total
                            if half == 0:
                                q1 += when[:, s, BINS // 2:].sum(1)
                                if n == 0 and e != OPP_TD and s == opener:
                                    opening[:, s] += total
            else:
                ended += ball.sum((1, 2, 3)) + kicked.sum((1, 2))
            alive_mass = ended
        none += alive_mass
    return {"score": score, "drive": by_drive, "opening": opening, "q1": q1, "none": none}


def finish(game, home, away, t):
    """Add overtime, and put the three walks in the output's layout. Returns (7 outcomes, home club's four, away club's four)."""
    g, left = game["score"], game["none"]
    ot = left * t.overtime
    share = g[:, :, :2] / g[:, :, :2].sum((1, 2), keepdims=True)
    extra = ot[:, None, None] * share                                    # an overtime touchdown nearly always comes from an offense
    p = np.c_[g[:, 0, :2] + extra[:, 0], g[:, 1, :2] + extra[:, 1], g[:, 0, 2], g[:, 1, 2], left - ot]
    clubs = []
    for s, w in ((0, home), (1, away)):
        own = w["score"][:, s].copy()
        own[:, :2] += extra[:, s] + ((w["none"] - left) * t.overtime_club)[:, None] * own[:, :2] / own[:, :2].sum(1, keepdims=True)
        clubs.append(np.c_[own, 1 - own.sum(1)])
    return p, clubs[0], clubs[1]


# -- the model ---------------------------------------------------------------------------------------------------------

CUTS = np.array([45, 75, 150, 300])                # clock buckets the chances are worked out for
CLOCKS = np.array([25.0, 60.0, 110.0, 220.0, 1000.0])
CLOCK_OF_BIN = np.searchsorted(CUTS, np.arange(1, BINS + 1) * STEP, side="right")


@dataclass
class Settings:
    """The drive model's settings are Model C's. Its builder says they were chosen on 2018 to 2020; no search log exists."""
    columns: tuple = SHIPPED
    ridge: float = 30.0
    seasons: int = 5            # seasons of drives used, counting the current one
    margin: float = 1.0         # weight on drives after the first touchdown, against 1 before it
    baseline_ridge: float = 20.0
    swing: float = 0.25         # how much a game's scoring rate varies beyond what the line says (log scale)
    weight: float = 0.0         # say of the drive model in who scores first; timing always comes from it


def week_ratings(store, view):
    """Ratings as they stood before each past week, computed once and kept beside the store."""
    path = CACHE / "ratings.parquet"
    weeks = view.read("schedule").group_by("season", "week").agg(pl.col("kickoff").min()).filter(pl.col("kickoff") <= view.at).sort("season", "week")
    have = pl.read_parquet(path) if path.exists() else None
    done = set() if have is None else set(have.select("season", "week").unique().iter_rows())
    new = []
    for season, week, kickoff in weeks.iter_rows():
        if (season, week) not in done and season > 2016:
            new.append(ratings(store.view(pregame(kickoff))).with_columns(pl.lit(season, pl.Int32).alias("season"), pl.lit(week, pl.Int32).alias("week")))
    if new:
        have = pl.concat([*([] if have is None else [have]), *new])
        path.parent.mkdir(parents=True, exist_ok=True)
        have.write_parquet(path)
    return have


class TeamModel:
    def __init__(self, settings=None):
        self.s = settings or Settings()

    def fit(self, view, past_ratings=None):
        """Fit on everything public at the view's time. past_ratings is only needed when `ratings` columns are switched on."""
        s = self.s
        games = view.read("schedule").select("game_id", "season", "home_team", "away_team").join(view.read("lines").select("game_id", "spread_line", "total_line"), on="game_id")
        first = outcome_codes(view.read("first").select("game_id", "unit", "kind", "team").join(games, on="game_id"))
        h, a = implied(first["spread_line"].to_numpy(), first["total_line"].to_numpy())
        old = getattr(self, "ends", None), getattr(self, "baseline", None)   # start from last week's fit; the answer is the same
        self.baseline = Softmax(len(OUTCOMES), s.baseline_ridge, old[1]).fit(baseline_x(h, a), first["y"].to_numpy())
        latest = view.read("drives")["season"].max()
        d = view.read("drives").filter(~pl.col("overtime") & pl.col("end").is_not_null() & (pl.col("season") > latest - s.seasons)).join(games.drop("season", "home_team", "away_team"), on="game_id")
        self.rated = any(c in ("ratings", "red", "early") for c in s.columns)
        x = self._drive_inputs(d, past_ratings)
        w = np.where(d["tds_before"].to_numpy() == 0, 1.0, s.margin)
        used = w > 0
        self.ends = Softmax(len(ENDS), s.ridge, old[0]).fit(x[used], d["end"].to_numpy()[used], w[used])
        self.tables, self.rates = tables(view), receive_rates(view)
        self.fitted_at, self.n = view.at, {"games": len(first), "drives": int(used.sum())}
        return self

    def _drive_inputs(self, d, past):
        home = (d["team"] == d["home_team"]).to_numpy()
        h, a = implied(d["spread_line"].to_numpy(), d["total_line"].to_numpy())
        r = np.zeros((len(d), 8))
        if self.rated:
            j = d.select("season", "week", "team", "opp").join(past.select("season", "week", "team", *RATED[:4]), on=["season", "week", "team"], how="left", maintain_order="left")
            j = j.join(past.select("season", "week", pl.col("team").alias("opp"), *RATED[4:]), on=["season", "week", "opp"], how="left", maintain_order="left")
            r = j.select(RATED).fill_null(0).to_numpy()
        return drive_x(d["start"].to_numpy(), d["half_left"].to_numpy(), np.where(home, h, a), np.where(home, a, h), r, (d["own_n"].to_numpy() == 0).astype(float), home.astype(float), self.s.columns)

    def _chances(self, games, now):
        """[game, side, own first drive?, clock bin, start bin, ending]"""
        ng, nc, ns = len(games), len(CLOCKS), len(STARTS)
        g, side, later, c, st = (v.ravel() for v in np.meshgrid(np.arange(ng), [0, 1], [0, 1], np.arange(nc), np.arange(ns), indexing="ij"))
        totals = np.array([[x["home_total"], x["away_total"]] for x in games], float)
        r = np.zeros((len(g), 8))
        if self.rated:
            by = {t[0]: t[1:] for t in now.select("team", *RATED).iter_rows()}
            each = np.array([[by.get(x["home_team"], (0,) * 8), by.get(x["away_team"], (0,) * 8)] for x in games])
            r = np.c_[each[g, side, :4], each[g, 1 - side, 4:]]
        x = drive_x(STARTS[st], CLOCKS[c], totals[g, side], totals[g, 1 - side], r, 1.0 - later, 1.0 - side, self.s.columns)
        return self.ends.predict(x).reshape(ng, 2, 2, nc, ns, len(ENDS))[:, :, :, CLOCK_OF_BIN]

    def _days(self, chance, home_first, stop):
        """Average the walk over good and bad scoring days. Without this every drive is independent, and long
        waits for a touchdown come out rarer than they are."""
        if not self.s.swing:
            return walk(chance, self.tables, home_first, stop)
        out = {}
        for shift, weight in ((-1.732, 1 / 6), (0.0, 2 / 3), (1.732, 1 / 6)):      # three-point stand-in for a bell curve
            c = chance.copy()
            c[..., [RUSH_TD, PASS_TD]] *= np.exp(shift * self.s.swing)
            for k, v in walk(c / c.sum(-1, keepdims=True), self.tables, home_first, stop).items():
                out[k] = out.get(k, 0) + weight * v
        return out

    def arrays(self, view, games):
        """Everything predict() reports, as arrays with one row per game."""
        now = ratings(view) if self.rated else None
        coach = {r["game_id"]: r for r in view.read("coaches").filter(pl.col("game_id").is_in([g["game_id"] for g in games])).iter_rows(named=True)}
        get = lambda g, k: (coach.get(g["game_id"]) or {}).get(k)
        receives_ = np.array([receives(self.rates, get(g, "home_coach"), get(g, "away_coach")) for g in games])
        chance = self._chances(games, now)
        whole, *clubs = (self._days(chance, receives_, stop) for stop in (None, 0, 1))
        drive, home, away = finish(whole, *clubs, self.tables)
        base = self.baseline.predict(baseline_x(np.array([g["home_total"] for g in games], float), np.array([g["away_total"] for g in games], float)))
        game = blend(drive, base, self.s.weight)
        # Keep each club's own first touchdown consistent with the blended game outcome: what the drive model says about
        # scoring first after the other club already has is applied to the blended chance that it has not scored first.
        clubs = []
        for own, idx in ((home, [0, 1, 4]), (away, [2, 3, 5])):
            later = np.maximum(own[:, :3] - drive[:, idx], 0) / (1 - drive[:, idx].sum(1, keepdims=True))
            mine = game[:, idx] + (1 - game[:, idx].sum(1, keepdims=True)) * later
            clubs.append(np.c_[mine, 1 - mine.sum(1)])
        scale = (1 - game[:, 6]) / (1 - drive[:, 6])                     # timing details follow the blended chance of any touchdown
        return {"game": game, "drive": drive, "baseline": base, "home": clubs[0], "away": clubs[1], "opening": whole["opening"], "drives": whole["drive"] * scale[:, None], "q1": whole["q1"] * scale, "receives": receives_}

    def predict(self, view, games):
        a = self.arrays(view, games)
        return [{"game_id": g["game_id"], "game": a["game"][i].tolist(), "team": {"home": a["home"][i].tolist(), "away": a["away"][i].tolist()},
                 "opening": {"home": float(a["opening"][i, 0]), "away": float(a["opening"][i, 1])}, "drives": [{"n": n + 1, "p": float(a["drives"][i, n])} for n in range(6)],
                 "q1": float(a["q1"][i]), "receives": float(a["receives"][i])} for i, g in enumerate(games)]


# -- walk-forward test -------------------------------------------------------------------------------------------------

def slate(store, season, week):
    s = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == week)).select("game_id", "season", "week", "home_team", "away_team", "kickoff")
    s = s.join(store.table("lines").select("game_id", "spread_line", "total_line"), on="game_id").join(store.table("first").select("game_id", "unit", "kind", "team"), on="game_id")
    s = outcome_codes(s).sort("kickoff", "game_id")
    # The line is the closing one: it is known just before each game's own kickoff, though the models are fitted before the week's first.
    h, a = implied(s["spread_line"].to_numpy(), s["total_line"].to_numpy())
    return s.with_columns(pl.Series("home_total", h), pl.Series("away_total", a))


def forward(store, seasons, settings=None, every=1):
    """Predict every finished game with a model fitted only on what was public before its week."""
    past = None
    if any(c in ("ratings", "red", "early") for c in (settings or Settings()).columns):
        past = week_ratings(store, store.view(store.table("first")["as_of"].max()))
    model, rows = TeamModel(settings), []
    for season in seasons:
        weeks = sorted(store.table("schedule").filter(pl.col("season") == season)["week"].unique())
        for i, week in enumerate(weeks):
            s = slate(store, season, week)
            if not len(s):
                continue
            view = store.view(pregame(s["kickoff"].min()))
            if i % every == 0:
                model.fit(view, past)
            a = model.arrays(view, s.to_dicts())
            cols = {f"{n}{k}": a[key][:, k] for n, key in (("g", "game"), ("d", "drive"), ("b", "baseline")) for k in range(7)}
            cols |= {f"{n}_{c}": a[key][:, k] for n, key in (("th", "home"), ("ta", "away")) for k, c in enumerate(("rush", "pass", "ret", "none"))}
            cols |= {"open_h": a["opening"][:, 0], "open_a": a["opening"][:, 1], "q1": a["q1"], "receives": a["receives"]}
            rows.append(s.select("game_id", "season", "week", "y").with_columns(pl.Series(k, v) for k, v in cols.items()))
    return pl.concat(rows)


def collapsed(p):
    return np.stack([p[:, g].sum(1) for g in GROUPS.values()], 1)


COLLAPSE = np.array([0, 0, 1, 1, 2, 2, 3])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backtest", action="store_true", required=True)
    ap.add_argument("--seasons", default="2018-2026")
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.seasons.split("-"))
    # Fresh processes: polars can hang in a forked copy.
    with ProcessPoolExecutor(a.workers, multiprocessing.get_context("spawn")) as ex:
        out = pl.concat(ex.map(_season, range(lo, hi + 1)))
    CACHE.mkdir(parents=True, exist_ok=True)
    out.write_parquet(CACHE / "team.parquet")
    report(out)


def _season(season):
    from .store import load
    return forward(load(), [season])


def report(df):
    y = df["y"].to_numpy()
    get = lambda n, m=slice(None): df.select(f"{n}{k}" for k in range(7)).to_numpy()[m]
    for name, seasons in (("2018-2020 (tuning)", range(2018, 2021)), ("2021-2025 (test)", range(2021, 2026)), ("2026 (final test)", [2026]), ("2021-2026", range(2021, 2027))):
        m = df["season"].is_in(list(seasons)).to_numpy()
        if not m.any():
            continue
        print(f"\n{name}: {m.sum()} games")
        flat = np.bincount(y[m], minlength=7) / m.sum()
        for n, label in (("b", "baseline"), ("d", "drive model"), ("g", "shipped blend")):
            p = get(n, m)
            seven, four = log_loss(p, y[m]), log_loss(collapsed(p), COLLAPSE[y[m]])
            line = f"  {label:14} 7-way {seven.mean():.4f}  4-way {four.mean():.4f}  Brier {brier(collapsed(p), COLLAPSE[y[m]]).mean():.4f}"
            if n != "b":
                b = get("b", m)
                for got, base in ((seven, log_loss(b, y[m])), (four, log_loss(collapsed(b), COLLAPSE[y[m]]))):
                    line += "  gap {:+.4f} [{:+.4f}, {:+.4f}]".format(*paired(got - base))
            print(line)
        print("  actual  " + "  ".join(f"{o} {v:.3f}" for o, v in zip(OUTCOMES, flat)))
        for n in "bdg":
            print(f"  {n} mean  " + "  ".join(f"{v:.3f}" for v in get(n, m).mean(0)))
    calibration(df.filter(pl.col("season") >= 2021))


def calibration(df):
    """Predicted against actual for the yes-or-no events the page shows, overall and by third of the prediction."""
    from .store import load
    s = load()
    first = s.table("first").select("game_id", "qtr", first_side=pl.col("team"))
    drives = s.table("drives").filter(pl.col("n") == 0).select("game_id", opened=pl.col("team"), end="end")
    opens = s.table("kickoffs").filter(pl.col("n") == 0).select("game_id", got=pl.col("team"))
    clubs = s.table("touchdowns").select("game_id", "team").unique()
    j = df.join(s.table("schedule").select("game_id", "home_team", "away_team"), on="game_id").join(first, on="game_id").join(drives, on="game_id", how="left").join(opens, on="game_id", how="left")
    has = set(clubs.iter_rows())
    scored = np.array([[(g, h) in has, (g, a) in has] for g, h, a in j.select("game_id", "home_team", "away_team").iter_rows()], float)
    y, open_td = j["y"].to_numpy(), (j["end"].is_in([RUSH_TD, PASS_TD]) & (j["opened"] == j["got"])).fill_null(False).to_numpy()
    g = j.select(f"g{k}" for k in range(7)).to_numpy()
    events = {"home offense first": (g[:, :2].sum(1), y < 2), "away offense first": (g[:, 2:4].sum(1), (y == 2) | (y == 3)), "rushing": (g[:, 0] + g[:, 2], (y == 0) | (y == 2)), "defense or return": (g[:, 4:6].sum(1), (y == 4) | (y == 5)), "no touchdown": (g[:, 6], y == 6),
              "opening drive": ((j["open_h"] + j["open_a"]).to_numpy(), open_td), "first quarter": (j["q1"].to_numpy(), (j["qtr"] == 1).fill_null(False).to_numpy()), "home receives": (j["receives"].to_numpy(), (j["got"] == j["home_team"]).fill_null(False).to_numpy()),
              "home club scores one": (1 - j["th_none"].to_numpy(), scored[:, 0]), "away club scores one": (1 - j["ta_none"].to_numpy(), scored[:, 1])}
    print(f"\nCalibration, {len(j)} games from 2021: predicted against actual overall, then by third")
    for name, (p, hit) in events.items():
        order = np.array_split(np.argsort(p, kind="stable"), 3)
        se = np.sqrt(p.mean() * (1 - p.mean()) / len(p))
        print(f"  {name:22} {p.mean():.3f} {hit.mean():.3f} (se {se:.3f})   " + "   ".join(f"{p[i].mean():.3f} {hit[i].mean():.3f}" for i in order))


if __name__ == "__main__":
    main()
