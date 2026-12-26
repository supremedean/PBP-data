"""What a regular in doubt does to the projection: his teammates' averages in the simulated games he plays in, and in those he misses.

Both simulators draw every doubtful player in or out before each game, so nothing here is assumed. It only counts.
"""

UNITS = {"PASSY": 20, "RUSHY": 8, "RECY": 8, "PTS": 3, "REB": 2, "AST": 1.5}   # a move worth showing, as in phone/news.py
DOUBT, LEAST, SHOWN = (.05, .95), 300, 6


def build(players, on, raw, regular):
    """players is the exported list, on[id] marks the sims he plays in, raw[id][stat] his numbers in every sim before any correction,
    and `regular` the ids whose absence matters. Only players with a status on an injury list are in doubt: a healthy one can miss sims too. A corrected average moves by as much as the plain one does."""
    out = []
    for p in players:
        if p["id"] not in regular or not p.get("status") or not DOUBT[0] < p["p_play"] < DOUBT[1]:
            continue
        his, rows = on[p["id"]], []
        if min(his.sum(), (~his).sum()) < LEAST:
            continue
        for q in players:
            if q["team"] != p["team"] or q["id"] not in on or q is p:
                continue
            mine, best = on[q["id"]], None
            if min((mine & his).sum(), (mine & ~his).sum()) < LEAST:
                continue
            for stat, unit in UNITS.items():
                if stat not in q["stats"] or stat not in raw[q["id"]]:
                    continue
                v, shown = raw[q["id"]][stat], q["stats"][stat]["mean"]
                plain, a, b = v[mine].mean(), v[mine & his].mean(), v[mine & ~his].mean()
                if abs(a - b) >= unit / 2 and (best is None or abs(a - b) / unit > best[0]):
                    best = (abs(a - b) / unit, [q["id"], q["name"], stat, round(float(max(0, shown + a - plain)), 1), round(float(max(0, shown + b - plain)), 1)])
            rows += [best] if best else []
        own = max((s for s in UNITS if s in p["stats"]), key=lambda s: p["stats"][s]["mean"] / UNITS[s], default=None)
        if rows:
            out.append({"id": p["id"], "name": p["name"], "team": p["team"], "p": p["p_play"], "players": ([[p["id"], p["name"], own, round(p["stats"][own]["mean"], 1), 0]] if own else []) + [r[1] for r in sorted(rows, key=lambda r: -r[0])[:SHOWN]]})
    return out
