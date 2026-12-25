"""Turns a finished simulation into the game file the site reads. The layout is described in FORMAT.md."""
import json

import numpy as np

from ..calibrate import distribution, trust as belief
from . import stats as st

SCHEMA = 1
LEVELS = [0.1, 0.25, 0.5, 0.75, 0.9]
STEP, BANDS = 4, 13
LEAST = 0.02            # a stat this rare for a player is left out
LADDER = {"PASSY": 10, "RUSHY": 5, "RECY": 5, "CMP": 1, "ATT": 1, "RUSH": 1, "REC": 1, "TGT": 1, "LONGREC": 5, "LONGRUSH": 2}
PAIR_STATS = {"QB": ["PASSY", "PASSTD", "RUSHY"], "RB": ["RUSHY", "REC", "TD"], "WR": ["RECY", "TD"], "TE": ["RECY", "TD"], "K": ["KPTS"]}
PAIRS = 24
LIMIT = 300_000
LAST = ("The player's line", "Pulls the average toward the book's line for this player, because the simulator has not beaten the book")
SURE = 0.5              # below this chance of playing, a player gets no step by step explanation


def r(x, places=3):
    x = round(float(x), places)
    return int(x) if x == int(x) else x


def believe(values, line, settings):
    """The sims' values after the correction toward the book's line. Every sim keeps its rank, so links between players survive."""
    low, probs = belief.apply(*distribution.from_sims(values), line, settings)
    # Rounding the running total keeps every P(over) within half a sim of exact.
    n = np.diff(np.rint(np.cumsum(probs) * len(values)).astype(int), prepend=0)
    out = np.empty_like(values)
    out[np.argsort(values, kind="stable")] = np.repeat(low + np.arange(len(n)), n)
    return out


def dist(values, line=None, alts=(), raw=None):
    """Every simulated value, as counts, with the summary the page shows first."""
    v = np.asarray(values, np.int64)
    low = int(v.min())
    out = {"mean": r(v.mean(), 2), "q": np.quantile(v, LEVELS, method="inverted_cdf").astype(int).tolist(), "from": low, "n": np.bincount(v - low).tolist()}
    if line is not None:
        x = line["value"]
        out["line"] = {"value": x, "open": line.get("open"), "at": line.get("at"), "book": line.get("book"), "over": r((v > x).mean(), 4), "push": r((v == x).mean(), 4), "price": line.get("price")}
        if raw is not None:
            out["line"]["raw"] = r(raw, 4)
        if len(alts):
            out["alts"] = [[a, r((v > a).mean(), 4), r((v == a).mean(), 4)] for a in alts]
    return out


def ladder(stat, value):
    step = LADDER.get(stat)
    return [value + k * step for k in range(-3, 4) if k and value + k * step > 0] if step else []


def correlations(players, stats, lines, margin, total, played, main=PAIR_STATS):
    """How the main stats move together, across sims. `main` names the stats to compare for each position."""
    rows = [(i, s) for i, p in enumerate(players) for s in main.get(p["pos"], []) if stats[s][i].mean() >= (8 if s.endswith("Y") else 0.15) and stats[s][i].std() > 0]
    if not rows:
        return {"pairs": [], "game": []}
    x = np.array([stats[s][i] for i, s in rows], float)
    in_ = np.array([played[i] for i, _ in rows])
    c = np.corrcoef(np.vstack([x, total, margin]))
    line = [lines[(players[i]["id"], s)]["value"] if (players[i]["id"], s) in lines else 0.5 if s in ("TD", "PASSTD") else np.quantile(v[played[i]], 0.5, method="inverted_cdf") + 0.5 for (i, s), v in zip(rows, x)]
    over, k = x > np.array(line)[:, None], len(rows)
    a, b = np.triu_indices(k, 1)
    keep = np.array([rows[i][0] != rows[j][0] for i, j in zip(a, b)], bool)
    a, b = a[keep], b[keep]
    pairs, seen = [], set()
    for j in np.argsort(-np.abs(c[a, b]), kind="stable"):
        (p, s), (q, t) = rows[a[j]], rows[b[j]]
        if (p, q) in seen:  # the strongest pair of stats stands for two players
            continue
        seen.add((p, q))
        both = in_[a[j]] & in_[b[j]]
        if not both.any():
            continue
        one, two = over[a[j], both], over[b[j], both]
        pairs.append([players[p]["id"], s, players[q]["id"], t, r(c[a[j], b[j]], 2), r(one.mean()), r(two.mean()), r((one & two).mean())])
        if len(pairs) == PAIRS:
            break
    return {"pairs": pairs, "game": [[players[i]["id"], s, r(c[j, k], 2), r(c[j, k + 1], 2)] for j, (i, s) in enumerate(rows)]}


def averages(log, sims, count):
    log = st.ordered(log)
    p = st.period_points(log, sims).sum(1)
    return p[0].mean() - p[1].mean(), p.sum(0).mean(), {k: v.mean(1) for k, v in st.player_stats(log, sims, count).items()}


def factors(stages, players, kept, share, steps=(), final=None):
    """Start value and change at each stage, for the margin, the total and every exported player stat.

    steps is the short form, averages alone: (label, note, home, away, players), where players is {stat: [one per player]} or None.
    Steps come from fewer sims, so players who rarely play are left out: their changes would be mostly noise.
    Early steps have no players, so a player's list starts at step `from`. The last value is always the full projection in `final`.
    """
    if steps:
        m, t = [h - a for _, _, h, a, _ in steps[:-1]] + [final[0]], [h + a for _, _, h, a, _ in steps[:-1]] + [final[1]]
        start = next((i for i, s in enumerate(steps) if s[4] is not None), len(steps))
        moves = lambda v: [r(v[0], 2)] + [r(b - a, 2) for a, b in zip(v, v[1:])]
        return {"labels": [s[0] for s in steps], "notes": [s[1] for s in steps], "margin": moves(m), "total": moves(t), "from": start, "players": {
            p["id"]: {k: moves([s[4][k][i] / share[i] for s in steps[start:-1]] + [final[2][k][i] / share[i]]) for k in kept[i] if k in steps[start][4]} for i, p in enumerate(players) if kept[i] and share[i] >= SURE}}
    if not stages:
        return None
    means = [averages(log, sims, len(players)) for _, _, log, sims in stages]
    steps = lambda v: [r(v[0], 2)] + [r(b - a, 2) for a, b in zip(v, v[1:])]
    return {"labels": [s[0] for s in stages], "notes": [s[1] for s in stages], "margin": steps([m[0] for m in means]), "total": steps([m[1] for m in means]),
            "players": {p["id"]: {s: steps([m[2][s][i] / share[i] for m in means]) for s in kept[i] if s != "SNAPS"} for i, p in enumerate(players)}}


def build(log, sims, players, meta, lines=None, snaps=None, stages=(), steps=(), sample=False, trust=None):
    """players, snaps and stages are described in FORMAT.md. lines maps (player id, stat) to a market line.

    A stage is (label, note, log, sims). The market spread and total come from meta["market"].
    trust holds the settings of sim/calibrate/trust.py. With it, every player stat that has a line is corrected toward that line.
    """
    lines, log = lines or {}, st.ordered(log)
    for w in ("home", "away"):
        if not any(p["team"] == w and p["pos"] == "QB" for p in players):
            raise ValueError(f"{meta['game']}: the {w} team has no quarterback, so its roster is probably not out yet")
    stats, team, quarters = st.player_stats(log, sims, len(players), snaps), st.team_stats(log, sims), st.period_points(log, sims)
    score = quarters.sum(1)
    margin, total = score[0] - score[1], score.sum(0)
    market = meta.get("market") or {}
    line = lambda k: None if market.get(k) is None else {**{x: market.get(x) for x in ("at", "book")}, "value": market[k], "open": market.get(f"{k}_open")}
    band = np.minimum(score // STEP, BANDS - 1)
    # A bet on someone who never takes the field is void, so each player's numbers only count the sims where they play.
    played = np.ones((len(players), sims), bool) if snaps is None else (np.asarray(snaps) > 0) | np.array([p["pos"] == "K" for p in players])[:, None]
    first, other, none = st.first_touchdown(log, sims, len(players))
    plain, stats, raw = {k: v.mean(1) for k, v in stats.items()}, {k: v.copy() for k, v in stats.items()}, {}
    for i, p in enumerate(players):
        on = played[i]
        for s in stats:
            if (p["id"], s) in lines and on.any():
                x, value = stats[s][i][on], lines[(p["id"], s)]["value"]
                raw[(p["id"], s)] = distribution.over(*distribution.from_sims(x), value)
                if trust:
                    stats[s][i, on] = believe(x, value, trust)
    out, kept = [], []
    for i, p in enumerate(players):
        on = played[i]
        names = [s for s in st.PLAYER_STATS if on.any() and s in stats and (stats[s][i].mean() >= LEAST or (p["id"], s) in lines)]
        kept.append(names)
        if not names:
            continue
        out.append({**{k: p.get(k) for k in ("id", "name", "team", "pos", "snap_share", "reasons", "status")}, "p_play": r(on.mean()), "first_td": r(first[i] / on.mean(), 4), "stats": {
            s: dist(stats[s][i][on], lines.get((p["id"], s)), ladder(s, lines[(p["id"], s)]["value"]) if (p["id"], s) in lines else (), raw.get((p["id"], s))) for s in names}})
    halves = {"Q1": [0], "Q2": [1], "Q3": [2], "Q4": [3], "H1": [0, 1], "H2": [2, 3]}
    side = lambda x, **k: {"home": dist(x[0], **k), "away": dist(x[1], **k)}
    why = factors(stages, players, kept, played.mean(1), steps, (margin.mean(), total.mean(), plain))
    if why and trust:
        why["labels"].append(LAST[0])
        why["notes"].append(LAST[1])
        for i, p in enumerate(players):
            for s, moves in why["players"].get(p["id"], {}).items():
                if (p["id"], s) in lines:
                    moves.append(r((stats[s][i].mean() - plain[s][i]) / played[i].mean(), 2))
        why["players"] = {k: {s: m for s, m in v.items() if len(m) > 1} for k, v in why["players"].items()}
    return {
        "schema": SCHEMA, "sample": sample, "meta": {**meta, "sims": sims, "trust": trust and {k: trust[k] for k in ("lift", "trust")}},
        "win": {"home": r((margin > 0).mean(), 4), "away": r((margin < 0).mean(), 4), "tie": r((margin == 0).mean(), 4), "overtime": r(len(np.unique(log["sim"][log["qtr"] >= 5])) / sims, 4)},
        "margin": dist(margin, line("home_by")), "total": dist(total, line("total")), "score": side(score),
        "joint": {"step": STEP, "n": np.bincount(band[0] * BANDS + band[1], minlength=BANDS * BANDS).reshape(BANDS, BANDS).tolist()},
        "periods": {k: side(quarters[:, q].sum(1)) for k, q in halves.items()},
        "team": {w: {s: dist(team[s][i]) for s in st.TEAM_STATS} for i, w in enumerate(("home", "away"))},
        "first_td": {"other": r(other, 4), "none": r(none, 4)}, "players": out, "factors": why,
        "correlations": correlations(players, stats, lines, margin, total, played)}


def write(path, data):
    """Compact JSON. Refuses a file over the size budget rather than quietly shipping it."""
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    if len(text) > LIMIT:
        raise ValueError(f"{path}: {len(text):,} bytes is over the {LIMIT:,} limit")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text)
    return len(text)
