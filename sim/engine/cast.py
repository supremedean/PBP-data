"""Puts players on the field: who is active, how much each one plays, and who gets each throw and run.

Before kickoff every sim draws its own version of the day: who is active, each player's share of the snaps, and how the
ball is spread around. During the game each throw and run goes to one player in proportion to those draws, so player totals
always add up to the team's.
"""
import numpy as np
import polars as pl

from ..models.players import MIX, SETTINGS, lookup
from ..models.usage import CLOSE, ESTABLISHED, SLOTS, share_row

# How much the split of throws and runs moves from game to game beyond chance. Lower is wilder. The split is drawn so that
# everyone keeps their expected share. Chosen on 2021 to 2023.
STEADY = {"targets": 120.0, "carries": 30.0}
ON_FIELD = 5.08    # backs, receivers and tight ends per snap, 2021 to 2023
PENALTIES = 1.0175 # official snap counts include plays wiped out by penalties, which the engine does not log as snaps
LEARN = {"targets": 70.0, "carries": 25.0}  # throws and runs' worth of trust in the expected split once a game is under way, fitted on 2022 and 2023
WHOLE_GAME = 0.9   # a starting quarterback under this share of the snaps left early


def fill(shares):
    """If someone leaves early, the rest play more: scales each sim's shares until the usual number of players is on the field."""
    for _ in range(3):
        shares *= ON_FIELD / np.maximum(shares.sum(0), 1)
        np.minimum(shares, 1, out=shares)


class Cast:
    def __init__(self, usage, effects, lineup, games, sims, seed=0, steady=None):
        """games: (game_id, home, away) for each game played side by side, `sims` copies of each."""
        rng, n = np.random.Generator(np.random.PCG64([seed, 1])), sims * len(games)
        self.sims, self.rng = sims, np.random.Generator(np.random.PCG64([seed, 2]))
        self.players, self.kickers = [[None, None] for _ in games], [[None, None] for _ in games]
        self.share = np.zeros((2, SLOTS, n), np.float32)
        self.weight = {(k, near): np.zeros((2, SLOTS, n), np.float32) for k in STEADY for near in (False, True)}
        self.first, self.second, self.until = np.zeros((2, n), int), np.zeros((2, n), int), np.full((2, n), 9999.0)
        self.shifts = {(role, name): np.zeros((2, SLOTS, len(games))) for role, names in SETTINGS.items() for name in names}
        for g, (game_id, *teams) in enumerate(games):
            here = slice(g * sims, (g + 1) * sims)
            for side, team in enumerate(teams):
                d, qbs = usage.team(game_id, team)
                if not qbs or len(d) < 6:
                    raise ValueError(f"{game_id}: no usable roster for {team} yet")
                rows = d.to_dicts()
                self.players[g][side] = rows
                self.kickers[g][side] = usage.kicker(game_id, team)
                u = rng.random((3, SLOTS, sims))
                on = u[0] < np.array([r["p_active"] for r in rows] + [0] * (SLOTS - len(rows)))[:, None]
                luck = {}
                for k, s in (steady or STEADY).items():
                    part = np.array([r["snap_share"] * r[f"{k}_per_snap"] * (r["group"] != "QB" or j == 0) for j, r in enumerate(rows)] + [0] * (SLOTS - len(rows)))
                    shape = np.maximum(s * part / part.sum(), 0.2)[:, None]
                    luck[k] = rng.gamma(shape, 1 / shape, (SLOTS, sims))
                self.quarterbacks(side, here, on[:max(qbs, 1)], usage.table["QB"][int(qbs > 0 and (rows[0]["share_usual"] or 0) >= ESTABLISHED)], u[2, 0])
                shares = np.ones((SLOTS, sims))
                for j, r in enumerate(rows):
                    if r["group"] != "QB":
                        # The table is for everyone in a band of expected shares, so slide it to this player's own number.
                        t = usage.table[r["group"]][int(share_row(r["snap_share"], r["last_partial"]))] / 1000
                        share = t[(u[1, j] * 1000).astype(int)]
                        shares[j] = np.clip(share + (r["snap_share"] - t.mean()) * (share > 0), 0, 1) * on[j]
                fill(shares[qbs:len(rows)])
                for j, r in enumerate(rows):
                    share = shares[j] * on[j]
                    if r["group"] != "QB":
                        self.share[side, j, here] = share
                    for k in STEADY:
                        w = share * r[f"{k}_per_snap"] * luck[k][j]
                        self.weight[k, False][side, j, here], self.weight[k, True][side, j, here] = w, w * r[f"close_{k}_factor"]
                    for (role, name), s in self.shifts.items():
                        s[side, j, g] = lookup(effects, role, name, r["gsis_id"], r["group"]) - lineup.get((role, name, team), 0.0) + MIX.get((role, name), 0.0)
        # Only one quarterback plays at a time, so he is handled apart from the rest.
        self.passers = np.array([[sum(r["group"] == "QB" for r in p) for p in pair] for pair in self.players]).T
        for w in self.weight.values():
            w += 1e-9

    def quarterbacks(self, side, here, on, table, u):
        """The first healthy one starts. If he leaves early the next healthy one takes over for good."""
        order = np.argsort(~on, axis=0, kind="stable")
        self.first[side, here] = order[0]
        spare = order[1] if len(order) > 1 else order[0]
        ready = on.sum(0) > 1
        self.second[side, here] = np.where(ready, spare, order[0])
        part = table[(u * 1000).astype(int)] / 1000
        self.until[side, here] = np.where(part < WHOLE_GAME, part * 3600, 9999)
        part = np.where(part < WHOLE_GAME, part, 1)
        for j in range(len(on)):
            self.share[side, j, here] = np.where(self.first[side, here] == j, part, 0) + np.where(self.second[side, here] == j, 1 - part, 0)

    def resume(self, g, played, passers, seen):
        """Puts game `g` in the state it was in after `played` seconds. passers: each side's quarterback by slot, or None if unknown.
        seen: {"targets": [side, slot], "carries": ...} so far. Shares move from what we expected toward what each player has had."""
        here = slice(g * self.sims, (g + 1) * self.sims)
        for side, now in enumerate(passers):
            # Whoever has had the ball did play today, so versions of the day without him make way for others.
            on = [j for j, r in enumerate(self.players[g][side]) if r["group"] != "QB" and (seen["targets"][side][j] or seen["carries"][side][j])]
            fits = np.flatnonzero((self.share[side][on, here] > 0).all(0))
            if 0 < len(fits) < self.sims:
                take = np.arange(self.sims)
                wrong = np.setdiff1d(take, fits)
                take[wrong] = np.resize(fits, len(wrong))
                qbs = self.passers[side, g]
                for x in (self.share, *self.weight.values()):
                    x[side][qbs:, here] = x[side][qbs:, here][:, take]
            if now is not None:
                until, first = self.until[side, here], self.first[side, here]
                self.until[side, here] = np.where((first == now) & (until > played) & (self.second[side, here] != now), until, 9999)
                self.first[side, here] = now
            rows = self.players[g][side]
            others = np.array([r["group"] != "QB" for r in rows])
            for k, trust in LEARN.items():
                part = np.array([r["snap_share"] * r[f"{k}_per_snap"] for r in rows]) * others
                usual, had = np.maximum(part / part.sum(), 1e-4), np.asarray(seen[k][side])[:len(rows)] * others
                more = np.where(others, (trust * usual + had) / (trust + had.sum()) / usual, 1)
                for near in (False, True):
                    self.weight[k, near][side][:len(rows), here] *= more[:, None]

    def passer(self, i, o, qtr, clock):
        played = np.where(qtr <= 2, 1800 - clock, np.where(qtr <= 4, 3600 - clock, 3600))
        return np.where(played < self.until[o, i], self.first[o, i], self.second[o, i])

    def pick(self, what, i, o, yl, passer=None):
        near = yl <= CLOSE
        w = np.where(near[:, None], self.weight[what, True][o, :, i], self.weight[what, False][o, :, i])
        slot = np.arange(SLOTS)[None, :]
        qbs = self.passers[o, i // self.sims][:, None]
        # Quarterbacks run only while they are in, and are not thrown to.
        w = np.where(slot < qbs, w * (slot == passer[:, None]) if passer is not None else 0, w)
        total = np.cumsum(w, 1)
        return np.minimum((self.rng.random(len(i))[:, None] * total[:, -1:] > total).sum(1), SLOTS - 1)

    def shift(self, role, name, i, o, slot):
        s = self.shifts.get((role, name))
        return 0 if s is None else np.where(slot >= 0, s[o, slot, i // self.sims], 0)


BOX = ["pass_att", "completions", "pass_yards", "pass_td", "interceptions", "targets", "receptions", "rec_yards", "rec_td", "carries", "rush_yards", "rush_td", "long_pass", "long_rec", "long_rush", "snaps"]


def box_score(game, log):
    """Every player's line in every sim: stat -> array of [side, slot, sim]."""
    from . import game as gm
    n, k, r, y = game.n, log["kind"], log["result"], log["yards"].astype(np.int64)
    shape, off, sim = (2, SLOTS, n), log["off"].astype(np.int64), log["sim"].astype(np.int64)

    def add(who, m, w=None):
        m = m & (who >= 0)
        at = (off[m] * SLOTS + who[m]) * n + sim[m]
        return np.bincount(at, None if w is None else w[m], minlength=2 * SLOTS * n).reshape(shape).astype(np.int32)

    def longest(who, m):
        m, out = m & (who >= 0), np.zeros(2 * SLOTS * n, np.int32)
        np.maximum.at(out, (off[m] * SLOTS + who[m]) * n + sim[m], y[m])
        return out.reshape(shape)

    passer, player = log["passer"].astype(np.int64), log["player"].astype(np.int64)
    throw, caught, run = k == gm.PASS, (k == gm.PASS) & np.isin(r, [gm.COMPLETE, gm.FUMBLE_LOST]), np.isin(k, [gm.RUN, gm.SCRAMBLE, gm.KNEEL])
    td = log["scored"] == gm.TOUCHDOWN
    out = {"pass_att": add(passer, throw | (k == gm.SPIKE)), "completions": add(passer, caught), "pass_yards": add(passer, caught, y), "pass_td": add(passer, caught & td), "interceptions": add(passer, r == gm.INTERCEPTED),
           "targets": add(player, throw), "receptions": add(player, caught), "rec_yards": add(player, caught, y), "rec_td": add(player, caught & td), "carries": add(player, run), "rush_yards": add(player, run, y), "rush_td": add(player, run & td),
           "long_pass": longest(passer, caught), "long_rec": longest(player, caught), "long_rush": longest(player, run)}
    snap = np.isin(k, [gm.RUN, gm.PASS, gm.SACK, gm.SCRAMBLE, gm.SPIKE, gm.KNEEL])
    team = np.bincount(off[snap] * n + sim[snap], minlength=2 * n).reshape(2, n)
    out["snaps"] = np.rint(game.cast.share * team[:, None, :] * PENALTIES).astype(np.int32)
    return out


# Stat codes used by the site and by sim/snapshot.py.
CODES = {"PASSY": ("pass_yards",), "CMP": ("completions",), "ATT": ("pass_att",), "PASSTD": ("pass_td",), "INT": ("interceptions",), "LONGPASS": ("long_pass",), "RUSHY": ("rush_yards",), "RUSH": ("carries",), "LONGRUSH": ("long_rush",),
         "RECY": ("rec_yards",), "REC": ("receptions",), "LONGREC": ("long_rec",), "RUSHRECY": ("rush_yards", "rec_yards"), "PASSRUSHY": ("pass_yards", "rush_yards"), "TD": ("rush_td", "rec_td")}


def distributions(cast, box, games, as_of):
    """One row per game, player and stat: the chance of every whole number, given that the player takes a snap on offense.

    probs[i] is the chance of low + i. p_play is the chance of taking a snap at all; a bet on someone who does not is void.
    """
    rows = []
    for g, (game_id, *_) in enumerate(games):
        here = slice(g * cast.sims, (g + 1) * cast.sims)
        for side in (0, 1):
            for slot, r in enumerate(cast.players[g][side]):
                on = box["snaps"][side, slot, here] > 0
                if not on.any():
                    continue
                for code, parts in CODES.items():
                    x = sum(box[p][side, slot, here][on] for p in parts)
                    if x.any():
                        low = int(x.min())
                        rows.append({"game_id": game_id, "gsis_id": r["gsis_id"], "stat": code, "as_of": as_of, "p_play": float(on.mean()), "low": low, "probs": (np.bincount(x - low) / len(x)).tolist()})
    return pl.DataFrame(rows, schema={"game_id": pl.String, "gsis_id": pl.String, "stat": pl.String, "as_of": pl.Datetime("us", "UTC"), "p_play": pl.Float64, "low": pl.Int32, "probs": pl.List(pl.Float32)})
