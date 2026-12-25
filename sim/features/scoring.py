"""Who scores a club's touchdowns: playing time, goal-line roles, availability, and what happens when someone sits.

Shared by the first touchdown model (firsttd/) and the simulator. It reads a point-in-time View whose store has
the tables schedule, snaps, opps, rosters, depth, injuries, touchdowns, results, gameday and plays.

    use = Usage(view)
    use.team("2026_16_BUF_DEN", "BUF")                    one dict per player, and one for everyone else
    use.team_touchdowns("2026_16_BUF_DEN", "BUF", 24.5)   expected rushing and passing touchdowns

How a share is worked out:
  1. Snap share, from recent games. A game cut short counts for little here.
  2. Value per snap: carries, targets and where they came from. Six snaps count as six snaps, not as a game,
     and small samples are pulled toward the average for the position and depth-chart spot.
  3. If someone is out, his snaps go mostly to teammates at his position, and with them part of his role.
  4. A logistic choice model turns those numbers into shares that add to 1, with room for unlisted players.
  5. Steps 3 and 4 are repeated for every combination of doubtful players sitting or playing, and averaged.

Fitted numbers are in sim/params/scoring.json, from `python -m firsttd.players_backtest --fit` (2017 to 2020 only).
"""
import json
from datetime import timedelta
from itertools import product
from math import comb
from pathlib import Path

import numpy as np
import polars as pl

from ..timeutil import final_injury_report
from .player import PARTIAL

PATH = Path(__file__).resolve().parents[1] / "params" / "scoring.json"
GROUPS = {"QB": 0, "RB": 1, "HB": 1, "FB": 1, "WR": 2, "TE": 3}
NAMES = ["QB", "RB", "WR", "TE"]
# What is counted per snap. The first block feeds the rushing model, the second the receiving model.
RATES = ["x_rush", "carries", "carries_5", "x_rec", "targets", "targets_end_zone", "rush_tds", "rec_tds"]
SLOTS = 5                 # depth-chart order within the position; the last slot is everyone after that
ABSENT = [0, 1, 2, 4, 8]  # club games missed, lower edge of each group
LOOKBACK_DAYS = 550       # this season and last
MOST_DOUBTFUL = 5         # exact combinations for this many uncertain players; the rest count at their average
OTHER = "Other players"
SPECIAL = ["KR", "PR", "KOR", "H", "P", "K", "PK", "LS"]   # depth-chart lines that say nothing about the offense
RESERVE = ["RES", "PUP", "SUS", "NWT", "EXE", "RSN", "RSR"]


def load_params(path=PATH):
    return json.loads(Path(path).read_text())


def history(view):
    """One row per player and game with an offensive snap, newest last."""
    since = pl.col("kickoff") > view.at - pl.duration(days=LOOKBACK_DAYS)
    s = view.read("snaps").filter(since & (pl.col("offense_snaps") > 0)).select("game_id", "season", "week", "kickoff", "team", "opp", "gsis_id", pl.col("offense_snaps").cast(pl.Float64), "offense_pct")
    o = view.read("opps").filter(since).drop("kickoff", "as_of")
    log = s.join(o, on=["game_id", "team", "gsis_id"], how="left")
    log = log.with_columns(pl.col(c).fill_null(0.0) for c in o.columns if c not in ("game_id", "team", "gsis_id")).sort("gsis_id", "kickoff")
    usual = pl.col("offense_pct").shift(1).rolling_median(5, min_samples=3).over("gsis_id")
    return log.with_columns(((pl.col("offense_pct") < PARTIAL * usual) & (usual >= 0.35)).fill_null(False).alias("partial"), (pl.len().over("gsis_id") - 1 - pl.int_range(pl.len()).over("gsis_id")).alias("back"))


def summarize(log, season, params):
    """Decayed totals per player. `weight` and `share` are about playing time, `snaps` and the rates about what he does with it."""
    old = pl.when(pl.col("season") < season).then(params["last_season"]).otherwise(1.0)
    here = pl.col("team") == pl.col("team").last().over("gsis_id")
    ws = 0.5 ** (pl.col("back") / params["snap_half_life"]) * old * pl.when("partial").then(params["partial_weight"]).otherwise(1.0) * pl.when(here).then(1.0).otherwise(params["old_team"])
    wr = 0.5 ** (pl.col("back") / params["rate_half_life"]) * old * pl.col("offense_snaps")
    each = 0.5 ** (pl.col("back") / params["rate_half_life"]) * old
    return log.with_columns(ws.alias("ws"), wr.alias("wr"), each.alias("each")).group_by("gsis_id", maintain_order=True).agg(
        pl.col("team").last().alias("last_team"), pl.col("partial").last().alias("last_partial"), pl.len().alias("games"), pl.col("ws").sum().alias("weight"), (pl.col("ws") * pl.col("offense_pct")).sum().alias("share"),
        pl.col("wr").sum().alias("snaps"), *[(pl.col("each") * pl.col(c)).sum().alias(c) for c in RATES])


def group_totals(log, positions, season, params):
    """How many of each position a club usually has on the field: {team: [QB, RB, WR, TE]}."""
    g = log.join(positions, on="gsis_id", how="inner").group_by("team", "game_id", "g").agg(pl.col("offense_pct").sum().alias("total"), pl.col("kickoff").first(), pl.col("season").first())
    g = g.with_columns((pl.col("kickoff").rank("dense", descending=True).over("team") - 1).alias("back"))
    w = 0.5 ** (pl.col("back") / params["total_half_life"]) * pl.when(pl.col("season") < season).then(params["last_season"]).otherwise(1.0)
    prior = params["group_total"]
    out = {}
    for t, k, n, x in g.group_by("team", "g").agg(w.sum().alias("n"), (w * pl.col("total")).sum().alias("x")).iter_rows():
        out.setdefault(t, list(prior))[k] = (x + prior[k]) / (n + 1)
    return out


def project_snaps(raw, active, params):
    """Snap shares for each combination of active players. active is [..., players] of 0 and 1. Returns (own, added)."""
    g, order = raw["group"], raw["order"]
    prior = np.asarray(params["snap_prior"])[g, order]
    n0 = params["snap_games"]
    base = (raw["share"] + n0 * prior) / (raw["weight"] + n0) * raw["fresh"]
    a = np.asarray(active, float)
    own, added = np.broadcast_to(base, a.shape) * a, np.zeros(a.shape)
    qb = g == 0
    if qb.any():
        # One quarterback plays: the first active one, by who is starting and then the depth chart.
        rank = np.where(qb, raw["qb_rank"], 99)
        first = np.where(a > 0, rank, 99).min(-1, keepdims=True)
        own = np.where(qb, np.where((rank == first) & (a > 0), 0.97, 0.03 * a * (rank == first + 1)), own)
    for k in (1, 2, 3):
        m = g == k
        if not m.any():
            continue
        short = raw["total"][k] - (own * m).sum(-1, keepdims=True)
        room = np.where(m, a * (base * np.clip(1 - base, 0.03, 1) + params["bench"] * prior), 0)
        part = room / np.maximum(room.sum(-1, keepdims=True), 1e-9)
        up = params["refill"] * np.maximum(short, 0) * part
        added = np.where(m, np.minimum(up, np.maximum(0.97 - own, 0)), added)
        down = params["refill"] * np.maximum(-short, 0) * part
        own = np.where(m, np.maximum(own - down, 0.25 * own), own)
    return own, added


def expected(raw, active, params):
    """Expected amount of each RATE in the game, [..., players, rates], after absences."""
    own, added = project_snaps(raw, active, params)
    prior = np.asarray(params["rate_prior"])[raw["group"], raw["order"]]           # [players, rates] per snap
    k = np.asarray(params["prior_snaps"])[raw["group"]][:, None]
    rate = (raw["rates"] + k * prior) / (raw["snaps"][:, None] + k)
    base = (raw["share"] + 0.5 * np.asarray(params["snap_prior"])[raw["group"], raw["order"]]) / (raw["weight"] + 0.5)
    gone = (1 - np.asarray(active, float)) * np.where(raw["recent"], base, 0)
    out = own[..., None] * rate
    for g in (1, 2, 3):
        m = raw["group"] == g
        if not m.any():
            continue
        lost = (gone * m)[..., None]
        size = lost.sum(-2, keepdims=True)
        role = np.where(size > 0.02, (lost * rate).sum(-2, keepdims=True) / np.maximum(size, 1e-9), rate)
        out = out + np.where(m[:, None], added[..., None] * (params["inherit"] * role + (1 - params["inherit"]) * rate), 0)
    return 65 * out, own + added


FEATURES = {"rush": ["x_rush", "carries", "carries_5"], "pass": ["x_rec", "targets", "targets_end_zone"]}
HISTORY = {"rush": ("rush_tds", "x_rush"), "pass": ("rec_tds", "x_rec")}
FLOOR = {"x_rush": 0.004, "carries": 0.1, "carries_5": 0.008, "x_rec": 0.004, "targets": 0.1, "targets_end_zone": 0.01}


def design(exp, group, kind):
    """Inputs of the choice model, [..., players, inputs]: logs of each player's expected share, a mild touchdown record, position."""
    col = {c: exp[..., i] for i, c in enumerate(RATES)}
    logs = []
    for c in FEATURES[kind]:
        v = col[c] + FLOOR[c]
        logs.append(np.log(v / np.maximum(v.sum(-1, keepdims=True), 1e-9)))
    made, due = (col[c] for c in HISTORY[kind])
    logs.append(np.log((made + 0.15) / (due + 0.15)))
    spots = [np.broadcast_to((group == g).astype(float), exp.shape[:-1]) for g in (0, 1, 3)]
    return np.stack(logs + spots, -1)


def choose(x, active, beta, other):
    """Shares over [players..., other]. Someone inactive gets nothing."""
    u = np.where(np.asarray(active) > 0, x @ np.asarray(beta), -np.inf)
    u = np.concatenate([u, np.full((*u.shape[:-1], 1), other)], -1)
    u = u - u.max(-1, keepdims=True)
    e = np.exp(u)
    return e / e.sum(-1, keepdims=True)


def worlds(p, weight):
    """Every combination of the doubtful players who matter most: (combinations, probability of each).

    Players beyond the limit are entered at their chance of playing, which scales their snaps.
    """
    unsure = [i for i in np.argsort(-(p * (1 - p) * weight), kind="stable") if 0.01 < p[i] < 0.99 and weight[i] > 0.03][:MOST_DOUBTFUL]
    # Everyone else counts at his chance of playing; a mask needs him above zero to be listed.
    base = np.where(p >= 0.99, 1.0, np.where(p <= 0.01, 0.0, p))
    combos, chance = [], []
    for bits in product((1, 0), repeat=len(unsure)):
        a, q = base.copy(), 1.0
        for i, b in zip(unsure, bits):
            a[i] = b
            q *= p[i] if b else 1 - p[i]
        combos.append(a)
        chance.append(q)
    return np.array(combos), np.array(chance)


SHARES = {"rush": ("rush", "early"), "pass": ("pass", "early"), "rush_full": ("rush", "full"), "pass_full": ("pass", "full")}


def shares(raw, params):
    """Average over who plays: {"rush", "pass", "rush_full", "pass_full"}, each [players + 1], and the mean snap share."""
    base = raw["share"] / np.maximum(raw["weight"], 1e-9)
    combos, chance = worlds(raw["p_active"], np.maximum(base, np.asarray(params["snap_prior"])[raw["group"], raw["order"]]))
    exp, snaps = expected(raw, combos, params)
    out, x = {}, {k: design(exp, raw["group"], k) for k in FEATURES}
    for name, (kind, when) in SHARES.items():
        c = params["choice"][kind][when]
        out[name] = chance @ choose(x[kind], combos, c["beta"], c["other"])
    out["snaps"] = chance @ snaps
    # Snap share if he plays, which is what the page shows as his range.
    plays = chance @ (combos > 0)
    out["snaps_if_active"] = np.where(plays > 0, out["snaps"] / np.maximum(plays, 1e-9), 0)
    return out


def listed_chance(report, practice, params, rest=False, pending=False):
    """Chance of playing from the final game status and the last practice report.

    `rest` means the only reason given for missed practice was a day off. `pending` means the club has not given its
    game statuses yet, so having none is not the same as being cleared.
    """
    t = params["p_active"]
    status = report or "none"
    if status == "none" and rest:
        return params["p_rest"]
    mark = {"D": "dnp", "L": "limited", "F": "full"}.get((practice or "").strip()[:1], "none")
    if status == "none" and pending and mark in params["p_pending"]:
        return params["p_pending"][mark]
    return t.get(f"{status}|{mark}", t.get(status, 0.9 if status == "none" else 0.5))


class Usage:
    """Everything about usage that was public at the view's time.

    `usage_view` lets several games share one heavy summary: pass the earliest moment of the day here and each game's
    own later view to team(). Only rosters, injuries, depth charts and starters are read from the later one.
    """

    def __init__(self, view, params=None):
        self.view, self.params = view, params or load_params()
        self.season = view.at.year if view.at.month >= 6 else view.at.year - 1
        self.log = history(view)
        s = summarize(self.log, self.season, self.params)
        self.index = {g: i for i, g in enumerate(s["gsis_id"])}
        self.teams, self.partial = s["last_team"].to_list(), s["last_partial"].to_list()
        self.num = s.select("weight", "share", "snaps", "games").to_numpy()
        self.rates = s.select(RATES).to_numpy()
        self._lean = None
        self.last_seen = dict(self.log.group_by("gsis_id").agg(pl.col("game_id").last()).iter_rows())
        self.last_kick = dict(self.log.group_by("gsis_id").agg(pl.col("kickoff").last()).iter_rows())
        order = self.log.select("team", "game_id", "kickoff").unique().sort("kickoff")
        self.club_games = {t: g["game_id"].to_list() for (t,), g in order.group_by("team", maintain_order=True)}
        self.club_kicks = {t: g["kickoff"].to_list() for (t,), g in order.filter(pl.col("game_id").str.starts_with(str(self.season))).group_by("team", maintain_order=True)}
        pos = view.read("rosters").filter(pl.col("position").is_in(list(GROUPS))).unique("gsis_id", keep="last", maintain_order=True)
        self.positions = pos.select("gsis_id", pl.col("position").replace_strict(GROUPS, return_dtype=pl.Int64).alias("g"))
        self.totals = group_totals(self.log, self.positions, self.season, self.params)
        self._recent = {}

    # -- who could play ----------------------------------------------------------------------------------------------

    def roster(self, game_id, team, view=None):
        v = view or self.view
        r = v.read("rosters").filter(pl.col("team") == team)
        now = r.filter(pl.col("game_id") == game_id)
        if not len(now) and len(r):          # before the week's roster is out, use the club's latest one
            last = r.sort("as_of", maintain_order=True)["game_id"][-1]
            now = r.filter(pl.col("game_id") == last).with_columns(pl.col("status").replace("INA", "ACT"))
        kick = v.read("schedule").filter(pl.col("game_id") == game_id)["kickoff"]
        # Inactives are named 90 minutes before kickoff and carry that time. A roster fetched after that but before the source
        # has the list shows everyone as active, so at least one player must be marked inactive.
        named = len(kick) > 0 and len(now.filter((pl.col("status") == "INA") & (pl.col("as_of") >= kick[0] - timedelta(minutes=90)))) > 0
        now = now.sort("as_of", maintain_order=True).unique("gsis_id", keep="last", maintain_order=True)
        # Players on reserve cannot play, but a role they held until recently has to go to someone.
        now = now.filter(pl.col("status").is_in(["ACT", "INA", *RESERVE]) & pl.col("position").is_in(list(GROUPS))).select("gsis_id", "full_name", "position", "status")
        d = v.read("depth").filter((pl.col("team") == team) & ~pl.col("slot").is_in(SPECIAL))
        d = d.filter(pl.col("as_of") == pl.col("as_of").max()).group_by("gsis_id").agg(pl.col("rank").min())
        h = v.read("injuries").filter(pl.col("team") == team).sort("as_of", maintain_order=True)
        this = h.filter(pl.col("game_id") == game_id)
        # Until the club's first report of the week, last week's final status is the best guide there is.
        old = not len(this) and len(h) > 0 and len(kick) > 0 and h["season"][-1] == int(game_id[:4])
        h = (h.filter(pl.col("game_id") == h["game_id"][-1]) if old else this).unique("gsis_id", keep="last", maintain_order=True)
        pending = len(kick) > 0 and (v.at < final_injury_report(kick[0]) or h["report_status"].null_count() == len(h))
        h = h.select("gsis_id", "report_status", "practice_status", "report_primary_injury", "rest", pl.lit(old).alias("old"), pl.lit(bool(pending)).alias("pending"))
        start = v.read("gameday").filter(pl.col("game_id") == game_id)
        home = v.read("schedule").filter(pl.col("game_id") == game_id)
        qb = start["home_qb_id" if home["home_team"][0] == team else "away_qb_id"][0] if len(start) and len(home) else None
        return now.join(d, on="gsis_id", how="left").join(h, on="gsis_id", how="left").sort("gsis_id"), named, qb

    def raw(self, game_id, team, view=None, sitting=()):
        """Arrays for one club. `sitting` marks players as out, for what-if questions."""
        r, named, qb = self.roster(game_id, team, view)
        p, n = self.params, len(r)
        ids, status = r["gsis_id"].to_list(), r["status"].to_list()
        at = np.array([self.index.get(i, -1) for i in ids], dtype=int)
        known = at >= 0
        num, rates = np.zeros((n, 4)), np.zeros((n, len(RATES)))
        num[known], rates[known] = self.num[at[known]], self.rates[at[known]]
        moved = np.array([k and self.teams[a] != team for a, k in zip(at, known)], dtype=bool)
        num[moved, :2] *= p["new_team"]
        group = np.array([GROUPS[x] for x in r["position"]], dtype=int)
        rank = r["rank"].fill_null(9).to_numpy().astype(float)
        share = num[:, 1] / np.maximum(num[:, 0], 1e-9)
        order, qb_rank = np.zeros(n, int), np.full(n, 99)
        able = np.array([x in ("ACT", "INA") for x in status], dtype=bool)
        for g in range(4):
            m = np.flatnonzero(group == g)
            line = m[np.lexsort((-share[m], rank[m], ~able[m]))]
            order[line] = np.minimum(np.arange(len(m)), SLOTS - 1)
            if g == 0:
                line = sorted(line, key=lambda i: ids[i] != qb)
                qb_rank[line] = np.arange(len(m))
        chance = []
        for i, (gid, st, rep, prac, rest, old, pending) in enumerate(r.select("gsis_id", "status", "report_status", "practice_status", "rest", "old", "pending").iter_rows()):
            if st != "ACT" or gid in sitting:
                chance.append(0.0)
            elif named:
                chance.append(1.0)
            elif (rep is None and not prac) or (old and rep not in p["p_next"]):
                table = "p_unlisted" if share[i] <= 0.15 else "p_regular"
                sure = share[i] > 0.5 and order[i] < (3 if group[i] else 1)
                chance.append(1.0 if sure else p[table][NAMES[group[i]]][order[i]])
            else:
                chance.append(p["p_next"][rep] if old else listed_chance(rep, prac, p, bool(rest), bool(pending)))
        club = set(self.club_games.get(team, [])[-p["recent_games"]:])
        # Club games this season since he last had an offensive snap. A long absence means a smaller role on return.
        kicks, never = self.club_kicks.get(team, []), self.view.at - timedelta(days=9999)
        missed = np.array([sum(k > self.last_kick.get(i, never) for k in kicks) for i in ids], dtype=int)
        fresh = np.where(group > 0, np.asarray(p["absent"])[np.searchsorted(ABSENT, missed, side="right") - 1], 1.0)
        recent = np.array([self.last_seen.get(i) in club for i in ids], dtype=bool)
        return {"ids": ids, "names": r["full_name"].to_list(), "position": r["position"].to_list(), "status": status, "report": r["report_status"].to_list(), "old": r["old"].fill_null(False).to_list(), "injury": r["report_primary_injury"].to_list(), "named": named, "moved": moved, "partial": np.array([k and self.partial[a] for a, k in zip(at, known)], dtype=bool),
                "group": group, "order": order, "qb_rank": qb_rank, "weight": num[:, 0], "share": num[:, 1], "snaps": num[:, 2], "games": num[:, 3], "rates": rates, "p_active": np.array(chance), "recent": recent, "missed": missed, "fresh": fresh, "total": np.array(self.totals.get(team, p["group_total"]))}

    # -- answers -----------------------------------------------------------------------------------------------------

    def team(self, game_id, team, view=None, sitting=()):
        """One dict per player with any projected share, then one for everyone else. Every share column adds to 1."""
        raw = self.raw(game_id, team, view, sitting)
        p, s = self.params, shares(raw, self.params)
        full = shares({**raw, "p_active": np.ones(len(raw["ids"]))}, p)["snaps"] if len(raw["ids"]) else []
        spread, logs = p["snap_spread"], self.recent(team, game_id)
        rows, keep = [], np.maximum.reduce([s[k][:-1] for k in SHARES]) >= 0.0005 if len(raw["ids"]) else np.zeros(0, bool)
        keep |= raw["p_active"] * raw["recent"] > 0
        for i in np.flatnonzero(keep | ((raw["status"] == np.array("INA")) & raw["recent"])):
            m = float(s["snaps_if_active"][i])
            sd = spread * max(m * (1 - m), 0.0025) ** 0.5
            usage = {"snap_share": round(m, 3), "p_limited": p["p_limited"], "recent": logs.get(raw["ids"][i], [])}
            rows.append({"gsis_id": raw["ids"][i], "name": raw["names"][i], "pos": raw["position"][i], "p_active": float(raw["p_active"][i]), "snaps": [m, max(0.0, m - 1.4 * sd), min(1.0, m + 1.1 * sd)],
                         **{k: float(s[k][i]) for k in SHARES}, "return": 0.0, "usage": usage, "reasons": self.reasons(raw, i, m, full[i], team)})
        rest = {k: float(1 - sum(r[k] for r in rows)) for k in SHARES}
        rows.append({"gsis_id": None, "name": OTHER, "pos": None, "p_active": 1.0, "snaps": [0.0, 0.0, 0.0], **rest, "return": 1.0, "usage": {}, "reasons": []})
        return rows

    def reasons(self, raw, i, snaps, healthy, team):
        out = []
        if raw["p_active"][i] == 0:
            out.append("inactive")
        if raw["report"][i]:
            out.append(f"listed {raw['report'][i].lower()}" + (f" ({raw['injury'][i].lower()})" if raw["injury"][i] else "") + (" last week" if raw["old"][i] else ""))
        if raw["games"][i] == 0:
            out.append("no recent NFL snaps")
        elif raw["moved"][i]:
            out.append("new team")
        if raw["partial"][i]:
            out.append("short last game, so his earlier role counts more")
        if raw["p_active"][i] > 0 and snaps - healthy > 0.04:
            gone = [(raw["share"][j] / max(raw["weight"][j], 1e-9), raw["names"][j]) for j in range(len(raw["ids"])) if j != i and raw["group"][j] == raw["group"][i] and raw["p_active"][j] < 0.6 and raw["recent"][j]]
            if gone:
                out.append(f"more snaps with {max(gone)[1]} " + ("out" if raw["p_active"][raw["names"].index(max(gone)[1])] == 0 else "doubtful"))
        return out

    def recent(self, team, game_id=None, games=8):
        """Each player's last games for the page, newest last. Red zone means inside the 20."""
        if not self._recent:
            p = self.view.read("plays").filter((pl.col("yardline_100") <= 20) & (pl.col("two_point_attempt").fill_null(0) == 0) & (pl.col("season") >= self.season - 1))
            c = p.filter((pl.col("play_type") == "run") & (pl.col("qb_kneel").fill_null(0) == 0)).group_by("game_id", pl.col("rusher_player_id").alias("gsis_id")).agg(pl.len().alias("rz_carries"))
            t = p.filter(pl.col("play_type") == "pass").group_by("game_id", pl.col("receiver_player_id").alias("gsis_id")).agg(pl.len().alias("rz_targets"))
            self._recent["log"] = self.log.filter(pl.col("back") < games).join(c, on=["game_id", "gsis_id"], how="left").join(t, on=["game_id", "gsis_id"], how="left").with_columns(pl.col("rz_carries", "rz_targets").fill_null(0))
        here = pl.col("team").last().over("gsis_id") == team
        roster = self.view.read("rosters").filter((pl.col("team") == team) & (pl.col("season") == pl.col("season").max()))["gsis_id"].unique()
        out = {}
        for r in self._recent["log"].filter(here | pl.col("gsis_id").is_in(roster.implode())).iter_rows(named=True):
            whole = lambda k: int(r[k])
            out.setdefault(r["gsis_id"], []).append({"game": r["game_id"], "week": r["week"], "opp": r["opp"], "snaps": round(r["offense_pct"], 2), "snap_n": whole("offense_snaps"), "carries": whole("carries"), "targets": whole("targets"), "rz_carries": whole("rz_carries"),
                                                    "rz_targets": whole("rz_targets"), "goal_touches": whole("carries_goal") + whole("targets_goal"), "tds": whole("rush_tds") + whole("rec_tds"), "partial": r["partial"]})
        return out

    def lean(self, team):
        """How run-heavy a club's touchdowns should be: its recent expected rushing share, shrunk to the league's."""
        if self._lean is None:
            w = 0.5 ** (((pl.col("kickoff").rank("dense", descending=True).over("team")) - 1) / self.params["lean_half_life"])
            g = self.log.group_by("team", "game_id").agg(pl.col("x_rush", "x_rec").sum(), pl.col("kickoff").first()).with_columns(w.alias("w"))
            k, mean = self.params["lean_prior"], self.params["lean_mean"]
            self._lean = {t: float(np.log(((r + k * mean) / (c + k * (1 - mean))) * (1 - mean) / mean)) for t, r, c in g.group_by("team").agg((pl.col("x_rush") * pl.col("w")).sum(), (pl.col("x_rec") * pl.col("w")).sum()).iter_rows()}
        return self._lean.get(team, 0.0)

    def team_touchdowns(self, game_id, team, team_total):
        """Expected offensive touchdowns from the market's team total, split by the club's lean toward the run."""
        c, lean, x = self.params["counts"], self.lean(team), float(np.log(max(team_total, 6.0) / 22.0))
        return {k: float(np.exp(c[k][0] + c[k][1] * x + c[k][2] * lean)) for k in ("rush", "pass")}


def touchdown_counts(mu, params):
    """Chances of 0, 1, 2, ... offensive touchdowns for a club. Real counts are less spread out than a Poisson, since there
    are only so many drives, so this is a binomial over a fitted number of chances."""
    n, total = params["count_chances"], sum(mu.values())
    p = min(total / n, 0.95)
    return np.array([comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(n + 1)])


def anytime(rush_share, pass_share, mu, params):
    """P(at least one touchdown) from the club's expected touchdowns of each type and the player's full-game shares."""
    n = params["count_chances"]
    each = (mu["rush"] * np.asarray(rush_share) + mu["pass"] * np.asarray(pass_share)) / n
    return 1 - (1 - np.minimum(each, 0.95)) ** n
