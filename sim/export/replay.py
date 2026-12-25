"""Picks 200 sims that cover the range of results and packs every play into short strings. See FORMAT.md."""
import numpy as np

from ..engine.game import FREE_KICK, KICKOFF, KNEEL, ONSIDE, PASS, RUN, SACK, SCRAMBLE, SPIKE
from . import stats as st

STORED = 200
# One character per number. Common small numbers come first, where a character is one byte.
ALPHABET = "".join(chr(c) for c in range(32, 127) if chr(c) not in '"\\') + "".join(chr(c) for c in range(0xC0, 0x180))
EDGES = np.array([0, 15, 30, 60, 90, 120, 180, 240, 300, 420, 600, 900, 1200, 1500, 1800, 2100, 2400, 2700, 3000, 3300])


def pack(values):
    return "".join(ALPHABET[v] for v in np.asarray(values).tolist())


def win_inputs(log):
    """Which slice of time each play falls in, and what the win probability depends on."""
    lead_before = np.r_[0, (log["home"] - log["away"])[:-1]]
    lead_before[np.r_[True, log["sim"][1:] != log["sim"][:-1]]] = 0
    left = np.where(log["qtr"] <= 2, log["clock"] + 1800, log["clock"])
    slice_ = np.where(log["qtr"] >= 5, len(EDGES), np.searchsorted(EDGES, left, "right") - 1)
    ball = np.where(log["off"] == 0, 1.0, -1.0)
    field = np.where(log["down"] == 0, 0.0, (65 - log["yl"]) / 35.0)
    sign, size = np.sign(lead_before), np.abs(lead_before)
    # Each input flips sign when the teams swap, so only the constant can favor the home side.
    return slice_, np.stack([np.ones(len(ball)), lead_before / 7, sign * np.minimum(size, 3) / 3, sign * (size > 3), sign * (size > 8), sign * (size > 16), ball, ball * field,
                             ball * (size <= 3), ball * field * (size <= 3), ball * (np.abs(lead_before + ball * 5) <= 3)], 1)


def fit_win_probability(log, home_result):
    """Home win probability before every play, learned from how this game's own sims ended, and the weights behind it.

    One small logistic model per slice of time left, on the lead, who has the ball and where. home_result is 1, 0.5 or 0 per sim.
    A slice no play falls in has None for weights.
    """
    slice_, x = win_inputs(log)
    y, out, betas = home_result[log["sim"]], np.empty(len(x)), []
    for s in range(len(EDGES) + 1):
        m = slice_ == s
        if not m.any():
            betas.append(None)
            continue
        a, b, beta = x[m], y[m], np.zeros(x.shape[1])
        for _ in range(12):
            p = 1 / (1 + np.exp(-np.clip(a @ beta, -30, 30)))
            step = np.linalg.solve((a * (p * (1 - p))[:, None]).T @ a + 0.5 * np.eye(len(beta)), a.T @ (b - p) - 0.5 * beta)
            beta += np.clip(step, -3, 3)
        out[m] = 1 / (1 + np.exp(-np.clip(a @ beta, -30, 30)))
        betas.append(beta)
    return out, betas


def win_probability(log, home_result):
    return fit_win_probability(log, home_result)[0]


def home_result(score):
    return np.where(score[0] == score[1], 0.5, score[0] > score[1])


def choose(home, away, stored=STORED):
    """Sims spread evenly over margin, then total, plus the named games the page offers first."""
    margin, total, sims = home - away, home + away, len(home)
    favored = 1 if np.mean(margin > 0) >= np.mean(margin < 0) else -1
    near = lambda ok, *goals: int(np.flatnonzero(ok)[np.argmin(sum(np.abs(v[ok] - g) for v, g in goals))]) if ok.any() else None
    mid, high = np.median(margin), np.quantile(total, 0.95)
    upset, wide = margin * favored < 0, np.quantile(np.abs(margin), 0.95)
    named = {"typical": near(np.ones(sims, bool), (margin, mid), (total, np.median(total))),
             "upset": near(upset, (margin, np.median(margin[upset])), (total, np.median(total))) if upset.any() else None,
             "shootout": near(np.ones(sims, bool), (total, high), (margin, np.sign(mid) * min(abs(mid), 7))),
             "blowout": near(margin * favored > 0, (margin * favored, wide), (total, np.median(total)))}
    named = {k: v for k, v in named.items() if v is not None}
    picked = list(dict.fromkeys(named.values()))
    want = min(stored, sims) - len(picked)
    rows = max(1, round(np.sqrt(want * 2)))
    grid = [part[np.lexsort((part, total[part]))] for part in np.array_split(np.lexsort((np.arange(sims), total, margin)), rows)]
    each = [[int(part[int((j + 0.5) / k * len(part))]) for j in range(k)] for part, k in zip(grid, [len(x) for x in np.array_split(np.arange(want), rows)]) if k]
    picked += [s for part in each for s in part if s not in picked]
    spare = (int(s) for s in np.linspace(0, sims - 1, min(sims, 4 * stored)).astype(int))
    while len(picked) < min(stored, sims):
        s = next(spare)
        if s not in picked:
            picked.append(s)
    return picked, {k: picked.index(v) for k, v in named.items()}


def build(log, sims, players, meta, sample=False, stored=STORED, home=None):
    """home is the win probability before every play of the ordered log, if it has been worked out already."""
    log = st.ordered(log)
    score = st.period_points(log, sims).sum(1)
    home = win_probability(log, home_result(score)) if home is None else home
    picked, named = choose(score[0], score[1], stored)
    start = np.searchsorted(log["sim"], picked)
    end = np.searchsorted(log["sim"], picked, "right")
    kick = np.isin(log["kind"], [KICKOFF, FREE_KICK, ONSIDE])
    code = np.stack([log[k] for k in ("off", "kind", "result", "scored", "try_points")], 1)
    every = np.concatenate([np.arange(a, b) for a, b in zip(start, end)])
    codes, count = np.unique(code[every], axis=0, return_counts=True)
    codes = codes[np.argsort(-count, kind="stable")]
    index = {tuple(c): i for i, c in enumerate(codes.tolist())}
    carry = np.isin(log["kind"], [RUN, SCRAMBLE, KNEEL])
    actor = np.where(log["kind"] == PASS, log["target"], np.where(carry, log["rusher"], np.where(log["kind"] == SACK, log["passer"], log["kicker"])))
    passing = np.isin(log["kind"], [PASS, SPIKE, SACK])
    out = []
    for s, a, b in zip(picked, start, end):
        row = slice(a, b)
        changes, now = [], {}
        for j in np.flatnonzero(passing[row]):
            side, who = int(log["off"][a + j]), int(log["passer"][a + j])
            if who >= 0 and now.get(side) != who:
                now[side] = who
                changes.append([int(j), who])
        out.append({"home": int(score[0, s]), "away": int(score[1, s]), "periods": np.unique(log["qtr"][row], return_counts=True)[1].tolist(), "pass": changes,
                    "k": pack([index[tuple(c)] for c in code[row].tolist()]), "c": pack(log["clock"][row] - log["end_clock"][row]), "y": pack(np.where(kick[row], 0, log["yl"][row])),
                    "g": pack(log["yards"][row] + 50), "d": pack(np.where(log["down"][row] == 0, 0, 4 * (log["togo"][row] - 1) + log["down"][row])),
                    "a": pack(actor[row] + 1), "w": pack(np.round(home[row] * 90).astype(int))})
    return {"schema": 1, "sample": sample, "game": meta["game"], "as_of": meta["as_of"], "seed": meta["seed"], "of": sims, "players": [p["id"] for p in players], "names": [[p["name"], p["team"]] for p in players], "codes": codes.tolist(), "featured": named, "sims": out}
