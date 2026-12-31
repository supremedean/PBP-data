"""Tests the fitted correlations on a season they never saw, against real sportsbook lines.

    python -m parlay.test --raw <folder> [--season 2026]

Legs are the DraftKings lines saved in data/lines with the results in data/history. Each leg's own chance is
taken as the season's hit rate for that stat and side, so the test measures the correlations alone.
"""
import argparse
import glob
import itertools
import json
import math
from pathlib import Path

import numpy as np
import polars as pl

from .copula import both, hits
from .fit import ESPN, NODES, STATS, key, prepare

IX = {n: i for i, n in enumerate(NODES)}


def legs(df, season):
    """Every graded line of the season: (game, team, player, node, went over)."""
    d = df.filter(pl.col("season") == season)
    who = {}   # (team, name) -> [(passing/rushing/receiving yards, game_id, role)]
    for t, n, g, role, *v in d.select("team", "player_display_name", "game_id", "role", "passing_yards", "rushing_yards", "receiving_yards").iter_rows():
        who.setdefault((ESPN.get(t, t), key(n)), []).append((tuple(int(x) for x in v), g, role))
    lines, box = {}, {}
    for f in sorted(glob.glob("data/lines/*.json")):
        lines.update(json.loads(Path(f).read_text()))
    for f in sorted(glob.glob("data/history/*.json")):
        box.update(json.loads(Path(f).read_text()).get("teamLines", {}))
    out = []
    for gid, players in lines.items():
        for team, rows in box.get(gid, {}).items():
            for name, got in rows.items():
                mine = (got.get("PASSY", 0), got.get("RUSHY", 0), got.get("RECY", 0))
                games = [(g, role) for v, g, role in who.get((team, key(name)), []) if v == mine]
                if len(games) != 1 or name not in players:
                    continue
                for stat, (line, *_) in players[name].items():
                    node = f"{games[0][1]}|{stat}"
                    if node in IX and line is not None and stat in got and got[stat] != line:
                        out.append((games[0][0], team, name, node, got[stat] > line))
    return out


def history(season):
    """Every saved line of the season with its result, by team and player, for the page's "these two this season"."""
    out = {}
    for f in sorted(glob.glob(f"data/lines/{season}-*.json")) + sorted(glob.glob(f"data/lines/{season + 1}-0[12].json")):
        lines = json.loads(Path(f).read_text())
        box = json.loads(Path(f.replace("/lines/", "/history/")).read_text()).get("teamLines", {}) if Path(f.replace("/lines/", "/history/")).exists() else {}
        for gid, players in lines.items():
            for team, rows in box.get(gid, {}).items():
                for name, got in rows.items():
                    for stat, (line, *_) in players.get(name, {}).items():
                        if stat in STATS and line is not None and stat in got:
                            out.setdefault(team, {}).setdefault(key(name), {}).setdefault(stat, []).append([gid, line, got[stat]])
    return out


def rho(m, a, b):
    if a[0] != b[0]:
        return 0.0
    if a[1] != b[1]:
        return m["opp"][IX[a[3]]][IX[b[3]]]
    return m["same"][IX[a[3]]][IX[b[3]]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="parlay/cache")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--model", default="data/parlay/model.json")
    ap.add_argument("--entries", type=int, default=20000)
    a = ap.parse_args()
    m = json.loads(Path(a.model).read_text())
    assert m["seasons"][1] < a.season, "the model has seen this season"
    all_legs = legs(prepare(a.raw, range(m["seasons"][0], a.season + 1)), a.season)
    rate = {}
    for *_, node, hit in all_legs:
        rate.setdefault(node.split("|")[1], []).append(hit)
    rate = {s: float(np.mean(v)) for s, v in rate.items()}
    by_game = {}
    for leg in all_legs:
        by_game.setdefault(leg[0], []).append(leg)

    # Pairs in the same game, both taken as overs.
    bands = [(-1, -0.15), (-0.15, -0.05), (-0.05, 0.05), (0.05, 0.15), (0.15, 0.3), (0.3, 0.6), (0.6, 1)]
    rows = [[0, 0, 0.0, 0.0] for _ in bands]
    ll_model = ll_plain = 0.0
    pairs = 0
    for game in by_game.values():
        for x, y in itertools.combinations(game, 2):
            if x[2] == y[2] and x[3] == y[3]:
                continue
            r, pa, pb = rho(m, x, y), rate[x[3].split("|")[1]], rate[y[3].split("|")[1]]
            p_model, p_plain = both(pa, pb, r), pa * pb
            hit = x[4] and y[4]
            i = next(i for i, (lo, hi) in enumerate(bands) if lo <= r < hi)
            rows[i][0] += 1; rows[i][1] += hit; rows[i][2] += p_model; rows[i][3] += p_plain
            # all four outcomes, so wrong correlations cost in both directions
            cell = lambda p11: {(1, 1): p11, (1, 0): pa - p11, (0, 1): pb - p11, (0, 0): 1 - pa - pb + p11}[int(x[4]), int(y[4])]
            ll_model -= math.log(cell(p_model)); ll_plain -= math.log(cell(p_plain)); pairs += 1
    pair_rows = [{"from": lo, "to": hi, "pairs": n, "both": round(h / n, 4), "model": round(pm / n, 4), "independent": round(pp / n, 4)} for (lo, hi), (n, h, pm, pp) in zip(bands, rows) if n]

    # Six-leg entries from one game, sides picked at random; half of them stacked on one team's overs.
    rng = np.random.default_rng(7)
    games = [g for g in by_game.values() if len({(l[2], l[3]) for l in g}) >= 12]
    kinds = {"mixed": [0, 0, 0.0, 0.0], "stacked": [0, 0, 0.0, 0.0]}
    cache = {}
    for e in range(a.entries):
        game = games[rng.integers(len(games))]
        stacked = e % 2 == 1
        pool = game
        if stacked:
            team = game[rng.integers(len(game))][1]
            pool = [l for l in game if l[1] == team and l[3].split("|")[1] in ("PASSY", "CMP", "RECY", "REC", "PASSTD")]
        people = {}
        for l in pool:
            people.setdefault(l[2], []).append(l)
        if len(people) < 6:
            continue
        names = rng.choice(sorted(people), 6, replace=False)
        pick = [people[n][rng.integers(len(people[n]))] for n in names]
        over = [True] * 6 if stacked else list(rng.random(6) < 0.5)
        ps = [rate[l[3].split("|")[1]] if o else 1 - rate[l[3].split("|")[1]] for l, o in zip(pick, over)]
        c = np.eye(6)
        for i, j in itertools.combinations(range(6), 2):
            c[i, j] = c[j, i] = rho(m, pick[i], pick[j]) * (1 if over[i] == over[j] else -1)
        sig = (tuple(np.round(ps, 4)), tuple(np.round(c[np.triu_indices(6, 1)], 3)))
        if sig not in cache:
            cache[sig] = hits(ps, c, sims=40000, seed=1)[6]
        k = kinds["stacked" if stacked else "mixed"]
        k[0] += 1; k[1] += all(l[4] == o for l, o in zip(pick, over)); k[2] += cache[sig]; k[3] += float(np.prod(ps))
    six = {name: {"entries": n, "hit": round(h / n, 4), "model": round(pm / n, 4), "independent": round(pp / n, 4)} for name, (n, h, pm, pp) in kinds.items()}

    m["test"] = {"season": a.season, "book": "DraftKings", "legs": len(all_legs), "games": len(by_game), "pairs": pairs,
                 "pair_loss": {"model": round(ll_model / pairs, 5), "independent": round(ll_plain / pairs, 5)},
                 "pair_bands": pair_rows, "six": six, "six_games": len(games)}
    Path(a.model).write_text(json.dumps(m, separators=(",", ":")))
    Path(a.model).with_name("history.json").write_text(json.dumps({"schema": 1, "season": a.season, "players": history(a.season)}, separators=(",", ":")))
    print(json.dumps(m["test"], indent=1))


if __name__ == "__main__":
    main()
