"""Counts team and player stats out of a play log. Nothing is estimated here, so players always add up to their team."""
import numpy as np

from ..engine.game import (COMPLETE, DEFENSIVE_TOUCHDOWN, FIELD_GOAL, FUMBLE_LOST, GOOD, INTERCEPTED, KNEEL, PASS, PENALTY, RUN, SACK, SAFETY, SCRAMBLE, SPIKE,
                           THREE, TOUCHDOWN)

PLAYER_STATS = ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RUSHTD", "RECY", "REC", "TGT", "LONGREC", "RECTD", "TD", "FGM", "KPTS", "SNAPS"]
TEAM_STATS = ["PLAYS", "ATT", "CMP", "PASSY", "RUSH", "RUSHY", "SACK", "TO", "FD"]


def attach(log, slots, kickers):
    """Adds who did what, as places in the players list.

    The engine names players by slot within the offense. slots[side, slot] and kickers[side] say which player that is, or -1.
    """
    slots, kickers, off = np.asarray(slots), np.asarray(kickers), log["off"].astype(int)
    look = lambda c: np.where(log[c] >= 0, slots[off, log[c].astype(int)], -1)
    k, player = log["kind"], look("player")
    tried = (log["scored"] == TOUCHDOWN) | (log["scored"] == DEFENSIVE_TOUCHDOWN)
    side = np.where(log["scored"] == DEFENSIVE_TOUCHDOWN, 1 - off, off)
    return {**log, "passer": look("passer"), "target": np.where(k == PASS, player, -1), "rusher": np.where((k == RUN) | (k == SCRAMBLE) | (k == KNEEL), player, -1),
            "kicker": np.where(tried | (k == FIELD_GOAL), kickers[side], -1)}


def ordered(log):
    """The log sorted by sim, then by play, in a type that is safe to add up."""
    at = np.lexsort((log["step"], log["sim"]))
    out = {k: v[at] for k, v in log.items()}
    return {k: v if v.dtype == bool else v.astype(np.int64) for k, v in out.items()}


def masks(log):
    k, r = log["kind"], log["result"]
    snap = k <= SPIKE
    caught = (k == PASS) & ((r == COMPLETE) | (r == FUMBLE_LOST))  # a fumble after the catch is still a catch
    return {"snap": snap, "throw": (k == PASS) | (k == SPIKE), "caught": caught, "picked": (k == PASS) & (r == INTERCEPTED), "sack": k == SACK,
            "carry": (k == RUN) | (k == SCRAMBLE) | (k == KNEEL), "td": (k != PENALTY) & snap & (log["scored"] == TOUCHDOWN), "made": (k == FIELD_GOAL) & (r == GOOD)}


def points(log):
    """Points on each play and the side that got them (0 home, 1 away)."""
    s = log["scored"]
    got = np.select([s == THREE, s == SAFETY, s > 0], [3, 2, 6 + log["try_points"]], 0)
    side = np.where((s == SAFETY) | (s == DEFENSIVE_TOUCHDOWN), 1 - log["off"], log["off"])
    return got, side


def player_stats(log, sims, count, snaps=None):
    """Stat name -> array of players by sims."""
    m, y = masks(log), log["yards"]

    def add(who, mask, value=None):
        mask = mask & (log[who] >= 0)
        at = log[who][mask] * sims + log["sim"][mask]
        return np.bincount(at, None if value is None else value[mask], count * sims).reshape(count, sims).astype(np.int64)

    def most(who, mask):
        mask, out = mask & (log[who] >= 0), np.zeros(count * sims, np.int64)
        np.maximum.at(out, log[who][mask] * sims + log["sim"][mask], y[mask])
        return out.reshape(count, sims)

    out = {"PASSY": add("passer", m["caught"], y), "CMP": add("passer", m["caught"]), "ATT": add("passer", m["throw"]), "PASSTD": add("passer", m["caught"] & m["td"]), "INT": add("passer", m["picked"]),
           "RUSHY": add("rusher", m["carry"], y), "RUSH": add("rusher", m["carry"]), "LONGRUSH": most("rusher", m["carry"]), "RUSHTD": add("rusher", m["carry"] & m["td"]),
           "RECY": add("target", m["caught"], y), "REC": add("target", m["caught"]), "TGT": add("target", log["kind"] == PASS), "LONGREC": most("target", m["caught"]), "RECTD": add("target", m["caught"] & m["td"]),
           "FGM": add("kicker", m["made"])}  # a miss returned for a touchdown is not made, so the other side's kicker is never credited
    out["TD"] = out["RUSHTD"] + out["RECTD"]
    out["KPTS"] = 3 * out["FGM"] + add("kicker", (log["scored"] == TOUCHDOWN) | (log["scored"] == DEFENSIVE_TOUCHDOWN), (log["try_points"] == 1).astype(int))
    if snaps is not None:
        out["SNAPS"] = np.asarray(snaps, np.int64)
    return out


def team_stats(log, sims):
    """Stat name -> array of 2 sides by sims."""
    m, y = masks(log), log["yards"]
    add = lambda mask, value=None: np.bincount((log["off"] * sims + log["sim"])[mask], None if value is None else value[mask], 2 * sims).reshape(2, sims).astype(np.int64)
    lost = np.isin(log["result"], [INTERCEPTED, FUMBLE_LOST]) & m["snap"]
    return {"PLAYS": add(m["snap"]), "ATT": add(m["throw"]), "CMP": add(m["caught"]), "PASSY": add(m["caught"], y), "RUSH": add(m["carry"]), "RUSHY": add(m["carry"], y),
            "SACK": add(m["sack"]), "TO": add(lost), "FD": add(log["first_down"].astype(bool))}


def period_points(log, sims):
    """Points by quarter: 2 sides x 5 (overtime last) x sims."""
    got, side = points(log)
    q = np.minimum(log["qtr"], 5) - 1
    return np.bincount((side * 5 + q) * sims + log["sim"], got, 10 * sims).reshape(2, 5, sims).astype(np.int64)


def first_touchdown(log, sims, count):
    """Chance that each player scores the game's first touchdown, then of a defensive or return score, then of none at all."""
    m, got = masks(log), (log["scored"] == TOUCHDOWN) | (log["scored"] == DEFENSIVE_TOUCHDOWN)
    rows = np.flatnonzero(got)
    sim, first = np.unique(log["sim"][rows], return_index=True)  # rows are in order, so the first hit is the earliest
    rows = rows[first]
    who = np.where(m["td"], np.where(m["carry"], log["rusher"], np.where(m["caught"], log["target"], -1)), -1)[rows]
    n = np.bincount(np.where(who < 0, count, who), minlength=count + 1) / sims
    return n[:count], n[count], 1 - len(sim) / sims
