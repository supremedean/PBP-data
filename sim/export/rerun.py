"""What the page needs to play a game again in the visitor's browser (sim-engine.js). See "Playing a game again" in FORMAT.md.

    engine_file(league, usage)   the league's tables, the same for every game of a week
    setup(...)                   what sets one game apart: team shifts, today's players and how to read win probability
"""
import json
import os

import numpy as np

from ..engine import cast as people
from ..engine.game import PULL, PULL_CAP, QUALITY, WOBBLE
from ..models.league import LOGITS
from ..models.players import SETTINGS
from ..models.tables import Q
from ..models.usage import ESTABLISHED, share_row
from .replay import EDGES

FORMAT = 1       # raise when sim-engine.js needs something new, so that a week's file is written again
DRAWS = 100      # versions of the weather kept per game
CURVES = ["air", "after_catch", "sack_yards", "scramble_yards", "run_yards", "fumble_spot", "pick_spot", "dt_incomplete", "dt", "dt_timeout", "dt_live", "dt_kneel", "dt_turnover", "dt_score", "dt_kick"]
RATES = ["fourth_punt", "fourth_field_goal", "quick_kick", "kneel", "sudden_kick", "sudden_kneel", "sudden_pass", "spike", "air_quarter", "fumble", "fumble_td", "pick_td", "flag", "extra", "wait", "timeout_off_moving", "timeout_off_still",
         "timeout_def_moving", "timeout_def_still", "out", "kick_td", "onside", "go_for_two", "extra_point", "two_good", "punt_plain"]


def short(values, digits=5):
    """Rounded to a number of significant digits, which keeps rare chances exact enough."""
    return [float(f"{v:.{digits}g}") for v in np.asarray(values, float).tolist()]


def curve(row):
    """A sorted row of a quantile table as [value, how many, value, how many, ...]."""
    value, count = np.unique(row, return_counts=True)
    return np.stack([value, count], 1).ravel().tolist()


def curves(tab):
    """Many situations share a row, so each row is stored once: which one every situation uses, then the rows."""
    rows, at = np.unique(np.asarray(tab), axis=0, return_inverse=True)
    return {"at": at.ravel().tolist(), "rows": [curve(r) for r in rows]}


def counted(rows):
    """Real events with equal ones side by side, as [[*event, how many], ...]. Keeps the order of what differs."""
    out = []
    for r in np.asarray(rows).tolist():
        if out and out[-1][:-1] == r:
            out[-1][-1] += 1
        else:
            out.append([*r, 1])
    return out


def by_group(rows, start, key=lambda r: tuple(r)):
    return [counted(sorted(rows[a:b].tolist(), key=key)) for a, b in zip(start[:-1], start[1:])]


def engine_file(league, usage, as_of, sample=False):
    """usage: position group -> snap share table, in thousandths."""
    p, every = league, lambda rows: by_group(rows, [0, len(rows)])[0]
    return {
        "schema": 1, "sample": sample, "format": FORMAT, "as_of": as_of, "points": Q,
        "settings": {"wobble": WOBBLE, "steady": people.STEADY, "on_field": people.ON_FIELD, "whole_game": people.WHOLE_GAME},
        "curves": {k: curves(getattr(p, k)) for k in CURVES}, "rates": {k: short(getattr(p, k)) for k in RATES},
        "logits": {k: [short(c) for c in getattr(p, k).coefs] for k in LOGITS},
        "events": {"kickoff": every(p.kickoff_events), "free": every(p.free_events), "onside": every(p.onside_events), "extra": every(p.extra_events), "flag": by_group(p.flag_events, p.flag_start),
                   # Ordinary punts first in each spot, from the shortest field for the receiving team to the longest, as the engine expects.
                   "punt": by_group(p.punt_events, p.punt_start, lambda r: (r[1] != 0, r[0], r[1], r[2]))},
        "usage": {g: curves(t) for g, t in usage.items()}, "edges": EDGES.tolist()}


def spread(shifts):
    """Team shifts as an average per side, plus a sample of how the weather moves them from sim to sim."""
    mean = {k: v if v.ndim == 1 else v.mean(1) for k, v in ((k, np.asarray(v, float)) for k, v in shifts.items())}
    loose = sorted(k for k, v in shifts.items() if np.ndim(v) == 2 and np.ptp(v, axis=1).max() > 1e-6)
    out = {"shifts": {k: v.round(4).tolist() for k, v in mean.items() if np.abs(v).max() >= 5e-5}, "weather": None}
    if loose:
        draws = np.stack([shifts[k][:, :DRAWS] for k in loose])       # models by sides by draws
        draws = draws - draws.mean(2, keepdims=True)                  # a small sample must not move the average
        out["weather"] = {"names": loose, "draws": draws.transpose(2, 0, 1).reshape(draws.shape[2], -1).round(3).tolist()}
    return out


def side(cast, s, g=0):
    """One team's players in the engine's order: quarterbacks first, then everyone else. g: which of the cast's games."""
    out = []
    for j, r in enumerate(cast.players[g][s]):
        qb = r["group"] == "QB"
        own = {name: round(float(cast.shifts[role, name][s, j, g]), 4) for role in (("qb", "run") if qb else ("rec", "run")) for name in SETTINGS[role]}
        out.append({"name": r["full_name"], "group": r["group"], "active": round(float(r["p_active"]), 4), "share": round(float(r["snap_share"]), 4),
                    "row": int((r["share_usual"] or 0) >= ESTABLISHED) if qb else int(share_row(r["snap_share"], r["last_partial"])),
                    "targets": round(float(r["targets_per_snap"]), 5), "carries": round(float(r["carries_per_snap"]), 5),
                    "close": [round(float(r["close_targets_factor"]), 3), round(float(r["close_carries_factor"]), 3)], "shifts": own})
    kicker = cast.kickers[g][s]
    return {"players": out, "kicker": kicker["full_name"] if kicker else "Kicker"}


def setup(engine, playoff, shifts, sides, betas):
    """engine: where the week's tables are, inside data/sim. betas: from replay.fit_win_probability."""
    return {"engine": engine, "playoff": playoff, "pull": {"cap": PULL_CAP, "shifts": {k: round(PULL * v, 6) for k, v in QUALITY.items()}}, **spread(shifts), "sides": sides, "win": [None if b is None else b.round(4).tolist() for b in betas]}


def same_format(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("format") == FORMAT
    except (OSError, ValueError):
        return False


def write_once(path, make):
    """Several games may be written at once, so the file only appears when it is complete."""
    from .game import write
    if not same_format(path):
        part = path.with_name(f"{path.name}.{os.getpid()}")
        write(part, make())
        os.replace(part, path)
