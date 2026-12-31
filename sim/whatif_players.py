"""What the page needs to play a game between any two teams with players in or out: whatif-players.json, played by sim-engine.js.

Each team's part of a game is stored once. A pair's shifts are sums: `drift`, plus `off` of one team and `def` of the other, plus or minus
half of `home`, plus `quality` times the points of quality it takes to reach the score our ratings expect, which is split into
one number per offense and defense too.

When someone sits, his team mates' snaps and their part of the throws and runs are worked out again by sim/models/usage.py, one
regular at a time. The file keeps only what changes, as `moves`: {player: {"out"|"in": {team mate: [snap share, targets, carries]}}},
the share as a difference in log odds, the other two as log ratios per snap. A player who is brought in has a line for
himself too, because his part of the runs and throws is a guess while he is ruled out. Several changes at once are added up.

When a backup quarterback starts, his own numbers cost his team less than the bookmakers have learned to take off. `backups` holds the extra
quality his offense gets, so that the margin falls as far as models/handicap.py says: {player: quality}.
"""
import json
from pathlib import Path

import numpy as np

from .backtest.players import averages, finished
from .calibrate import misses
from .engine.cast import Cast
from .engine.game import PULL, PULL_CAP, QUALITY
from .export.rerun import side
from .models.usage import Usage

REGULAR = .2         # expected snap share that makes sitting out change others' work
MOST = 10            # regulars worked out per team
SURE = .85           # from here on "plays" is what we expect already
LEAST = .03          # smaller changes are left out
CAP = 2.5


def logit(p):
    p = np.clip(p, .005, .995)
    return float(np.log(p / (1 - p)))


def rows_of(usage, games):
    """{team: {gsis_id: (snap share, targets per snap, carries per snap)}} of everyone who may play the team's next game."""
    out = {}
    for t, g in games.items():
        d = usage.players.filter((usage.players["game_id"] == g["game_id"]) & (usage.players["team"] == t))
        out[t] = {i: v for i, *v in d.select("gsis_id", "snap_share", "targets_per_snap", "carries_per_snap").iter_rows()}
    return out


def changed(before, after, who):
    """What a team mate's role gains or loses, for those where it matters."""
    out = {}
    for i in who:
        if i not in before or i not in after:
            continue
        (a, *p), (b, *q) = before[i], after[i]
        move = [logit(b) - logit(a), *(float(np.log(max(y, 1e-5) / max(x, 1e-5))) for x, y in zip(p, q))]
        if max(map(abs, move)) >= LEAST:
            out[i] = [round(float(np.clip(m, -CAP, CAP)), 3) for m in move]
    return out


def asks(teams):
    """The runs to make: [("out"|"in", {team: gsis_id})], one player per team in each."""
    out = []
    for what, fits in (("out", lambda p: p["active"] > .03), ("in", lambda p: p["active"] < SURE)):
        lists = {t: [p["id"] for p in sorted(x["players"], key=lambda p: -p["share"]) if p["group"] != "QB" and p["share"] >= REGULAR and fits(p)][:MOST] for t, x in teams.items()}
        out += [(what, {t: ids[k] for t, ids in lists.items() if len(ids) > k}) for k in range(max(map(len, lists.values())))]
    return out


def run(task, shared):
    """Every team's roles with one of its players in or out."""
    what, who = task
    usage = Usage(shared["view"], shared["season"], plays={i: float(what == "in") for i in who.values()})
    return what, who, rows_of(usage, {t: shared["games"][t] for t in who})


def usual(shared):
    """Averages for the corrections in sim/calibrate/misses.py, from finished games only."""
    return averages(finished(None, shared["view"]), shared["season"])


def squads(shared, seed=0):
    """{team: {"players", "kicker"}} as sim-engine.js reads them, with each player's id and position."""
    teams, out = shared["teams"], {}
    pairs = [(f"{h}-{a}", h, a) for h, a in zip(teams[::2], teams[1::2])]
    cast = Cast(shared["usage"], *shared["effects"], pairs, 1, seed)
    for g, (_, *two) in enumerate(pairs):
        for s, t in enumerate(two):
            mine = side(cast, s, g)
            for p, r in zip(mine["players"], cast.players[g][s]):
                p.update(id=r["gsis_id"], pos=r["position"], status=None if r["report"] == "none" else r["report"])
            if mine["kicker"] != "Kicker":
                mine["kicker_id"] = cast.kickers[g][s]["gsis_id"]
            out[t] = mine
    return out


def quality(rows, teams):
    """The quality each pair needed, as a base, one number per offense and per defense, and what home is worth."""
    at, n, x, y = {t: i for i, t in enumerate(teams)}, len(teams), [], []
    for h, a, *_, qh, qa in rows:
        for o, d, q, sign in ((h, a, qh, .5), (a, h, qa, -.5)):
            line = np.zeros(2 * n + 2)
            line[at[o]] = line[n + at[d]] = line[2 * n] = 1
            line[2 * n + 1] = sign
            x.append(line)
            y.append(q)
    x, y = np.array(x), np.array(y)
    hold = np.eye(2 * n + 2) * .01
    b = np.linalg.solve(x.T @ x + hold, x.T @ y)
    return b[2 * n], b[2 * n + 1], b[:n], b[n:2 * n], float(np.std(y - x @ b))


def file(shared, rows, runs, engine, as_of, spare=()):
    """rows: from sim/whatif.py's `play`, its first list. runs: from `run`. spare: its second list."""
    teams, effects, gone = shared["teams"], shared["models"].effects, shared["gone"]
    base, home, qo, qd, miss = quality(rows, teams)
    r4 = lambda v: round(float(v), 4)
    names = sorted({*effects, *(k for t in teams for part in gone[t] for k in part)})
    zero = {"drift": 0, "home": 0, "off": {}, "def": {}}
    mine = lambda t, key, part: {k: v for k in names if (v := r4(effects.get(k, zero)[key].get(t, 0) + gone[t][part].get(k, 0)))}
    out = squads(shared)
    known = usual(shared)
    for t in teams:
        marked = [p | {"team": t} for p in out[t]["players"]]
        misses.mark(marked, known)
        for p, m in zip(out[t]["players"], marked):
            if fix := {k: v for k, v in m.get("factors", {}).items() if v != 1}:
                p["factors"] = fix
    start = rows_of(shared["usage"].usage, shared["games"])
    for i, t in enumerate(teams):
        out[t].update(off=mine(t, "off", 0), quality=[r4(qo[i]), r4(qd[i])], moves={})
        out[t]["def"] = mine(t, "def", 1)
    for what, who, after in runs:
        for t, i in who.items():
            there = [p["id"] for p in out[t]["players"] if p["group"] != "QB" and (p["id"] != i or what == "in")]
            move = changed(start[t], after[t], there)
            if move:
                out[t]["moves"].setdefault(i, {})[what] = move
    for t in teams:
        behind = [p["id"] for p in out[t]["players"] if p["group"] == "QB"]
        if found := {i: r4(np.mean(q)) for k, i in enumerate(behind) if k and (q := [v for team, place, v in spare or () if (team, place) == (t, k)])}:
            out[t]["backups"] = found
    return {"schema": 1, "as_of": as_of, "engine": engine, "pull": {"cap": PULL_CAP, "shifts": {k: round(PULL * v, 6) for k, v in QUALITY.items()}},
            "drift": {k: r4(effects.get(k, zero)["drift"]) for k in names}, "home": {k: r4(effects.get(k, zero)["home"]) for k in names},
            "quality": {"shifts": QUALITY, "base": r4(base), "home": r4(home), "miss": round(miss, 2)}, "teams": out}


def newest_engine(data):
    """The league's tables of the newest week, as a path inside data/sim."""
    found = sorted(Path(data).glob("*-wk*/engine.json"))
    return found[-1].relative_to(data).as_posix() if found else None


def save(path, x):
    path.write_text(json.dumps(x, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
