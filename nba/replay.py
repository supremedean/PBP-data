"""Packs a few of a run's simulated games, event by event, for the page's replay. The layout is in sim/export/FORMAT.md."""
import numpy as np

from sim.export.replay import ALPHABET, choose, pack

STORED = 24
KINDS = ("TOV", "STL", "MAKE", "AST", "MISS", "BLK", "ORB", "DRB", "FT")
K = {k: i for i, k in enumerate(KINDS)}
# Seconds left at which the chance of winning is measured: every minute, then every ten seconds.
LEFT = np.r_[np.arange(2880, 120, -60), np.arange(120, -1, -10)].astype(float)


def events(sim):
    """Every event of every simulated game, in order: sim, period, clock, side, who, kind, n."""
    parts = [np.concatenate([np.asarray(e[i]) for e in sim.log]) for i in range(5)]
    parts.append(np.concatenate([np.full(len(e[0]), K[e[5]], np.int8) for e in sim.log]))
    parts.append(np.concatenate([e[6] for e in sim.log]).astype(np.int8))
    order = np.argsort(parts[0], kind="stable")
    return dict(zip(("sim", "period", "clock", "side", "who", "kind", "n"), (p[order] for p in parts)))


def points(e):
    """Free throws are noted as made + 10 x shots."""
    return np.where(e["kind"] == K["MAKE"], e["n"], np.where(e["kind"] == K["FT"], e["n"] % 10, 0)).astype(int)


def win_curve(e, won, sims):
    """Weights (a, b) at each time in LEFT, so that the chance of a home win is sigmoid(a + b * home lead), from how this run's own games ended."""
    early = e["period"] <= 4
    left = (4 - e["period"][early]) * 720. + e["clock"][early]
    gain = (points(e) * np.where(e["side"] == 0, 1, -1))[early]
    slot = np.searchsorted(-LEFT, -left)  # the first measured moment at or after the event
    lead = np.bincount(e["sim"][early] * len(LEFT) + slot, gain, sims * len(LEFT)).reshape(sims, -1).cumsum(1)
    out = np.zeros((len(LEFT), 2))
    beta = np.zeros(2)
    for i in range(len(LEFT)):
        x = np.stack([np.ones(sims), lead[:, i] / 5], 1)
        for _ in range(15):
            p = 1 / (1 + np.exp(-np.clip(x @ beta, -30, 30)))
            step = np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x + .5 * np.eye(2), x.T @ (won - p) - .5 * beta)
            beta = beta + np.clip(step, -2, 2)
        out[i] = beta[0], beta[1] / 5
    return out


def chances(curve, left, lead):
    """The chance of a home win. Overtime counts as the end of regulation with the same time left."""
    a, b = (np.interp(-left, -LEFT, curve[:, i]) for i in (0, 1))
    return 1 / (1 + np.exp(-np.clip(a + b * lead, -30, 30)))


def everyone(sim, who):
    """`who` and a "Reserve" for each team that carries one: the man nba/early.py puts in for players nobody expects. He plays and scores but has no page, so `who` leaves him out."""
    known = {(j, k) for _, j, k, _ in who}
    return [*who, *((0, j, k, {"name": "Reserve", "player": None}) for j, k in np.argwhere(sim.teams.minutes[0] > 0).tolist() if (j, k) not in known)]


def build(sim, who, meta, stored=STORED):
    """(replay file, win chance curve)."""
    who = everyone(sim, who)
    e, sims, score = events(sim), len(sim.score), sim.score.astype(int)
    curve = win_curve(e, (score[:, 0] > score[:, 1]).astype(float), sims)
    picked, named = choose(score[:, 0], score[:, 1], stored)
    index = np.full((2, sim.players), -1)
    for n, (_, j, k, _) in enumerate(who):
        index[j, k] = n
    pts, start, end = points(e), np.searchsorted(e["sim"], picked), np.searchsorted(e["sim"], picked, "right")
    every = np.concatenate([np.arange(a, b) for a, b in zip(start, end)])
    code = np.stack([e["side"], e["kind"], e["n"]], 1)
    codes, count = np.unique(code[every], axis=0, return_counts=True)
    codes = codes[np.argsort(-count, kind="stable")]
    at = {tuple(c): i for i, c in enumerate(codes.tolist())}
    out = []
    for s, a, b in zip(picked, start, end):
        row = slice(a, b)
        period, clock = e["period"][row], np.ceil(e["clock"][row]).astype(int)
        lead = np.cumsum(pts[row] * np.where(e["side"][row] == 0, 1, -1))
        left = np.where(period <= 4, (4 - period) * 720. + e["clock"][row], e["clock"][row])
        # Seconds since the event before, or since the period began.
        new = np.r_[True, period[1:] != period[:-1]]
        used = np.where(new, np.where(period <= 4, 720, 300), np.r_[0, clock[:-1]]) - clock
        out.append({"home": int(score[s, 0]), "away": int(score[s, 1]), "periods": np.unique(period, return_counts=True)[1].tolist(),
                    "k": pack([at[tuple(c)] for c in code[row].tolist()]), "c": pack(np.minimum(used, len(ALPHABET) - 1)), "a": pack(index[e["side"][row], e["who"][row]]), "w": pack(np.rint(chances(curve, left, lead) * 90).astype(int))})
    return {"schema": 1, "sample": False, "league": "nba", "game": meta["game"], "as_of": meta["as_of"], "of": sims, "names": [[r["name"], ("home", "away")[j]] for _, j, _, r in who], "kinds": list(KINDS), "codes": codes.tolist(), "featured": named, "sims": out}, curve
