"""Takes back three misses of the engine that repeat in every season, by scaling what it simulated for a player.

RUSHY of quarterbacks who rarely run. A pocket passer's few called runs are mostly sneaks, but the engine lets them gain what a run usually gains,
so he comes out 2 to 5 yards high. Changing that inside the engine did not predict better on 2024 to 2026 (half of the weeks). Scaling by what he usually
runs for did: 1.9% lower CRPS, 4.2 standard errors. Quarterbacks who run a lot stay as simulated.

LONGRUSH of the same quarterbacks, about 1 yard high for the same reason. Scaling it lowers the CRPS by 1.3% on 2024 to 2026, 2.8 standard errors.

LONGREC of tight ends, about 1.5 yards high. Scaling it lowers the CRPS by 0.7% on 2024 and 2025, 3.1 standard errors.

All were fitted on 2021 to 2023. Only those stats of the player change. His other stats, the team's and the score stay as simulated.
"""
import numpy as np
import polars as pl

USUAL = (5, 14, 25)                             # a quarterback's usual rushing yards a game
FACTOR = {"RUSHY": (.60, .90, 1.0), "LONGRUSH": (.65, 1.0, 1.0)}   # what the simulated ones are multiplied by there; straight lines in between
GAMES = 5                                       # with fewer games this season and last, there is no usual to go by
TIGHT_END = .92


def quarterbacks(averages):
    """{player: {stat: factor}} from sim.backtest.players.averages, which holds only games finished before the projection."""
    d = averages.filter((pl.col("history") >= GAMES) & pl.col("usual_rush_yards").is_not_null())
    k = {stat: np.interp(d["usual_rush_yards"].to_numpy(), USUAL, f).round(4).tolist() for stat, f in FACTOR.items()}
    return {p: dict(zip(k, x)) for p, x in zip(d["gsis_id"], zip(*k.values()))}


def scale(values, factor):
    return np.rint(np.asarray(values) * factor).astype(np.int64)


def mark(players, averages):
    """Gives players their `factors`, {stat: factor}. players: dicts with id, team and pos, each side's starting quarterback first among its quarterbacks."""
    known, seen = quarterbacks(averages), set()
    for p in players:
        if p["pos"] == "TE":
            p["factors"] = {"LONGREC": TIGHT_END}
        elif p["pos"] == "QB" and p["team"] not in seen:
            seen.add(p["team"])
            p["factors"] = known.get(p["id"], {})


def spare(players, lines):
    """Drops the LONGRUSH factor of players with a book line on it: {(player, stat): line}. The pull toward the line already does that work."""
    for p in players:
        if (p["id"], "LONGRUSH") in lines and "LONGRUSH" in p.get("factors", {}):
            p["factors"] = {k: v for k, v in p["factors"].items() if k != "LONGRUSH"}


def correct(stats, players):
    """Scales the marked players' stats: {stat: array of players by sims, or one average a player}. Returns new stats."""
    out = dict(stats)
    for i, p in enumerate(players):
        for stat, k in p.get("factors", {}).items():
            if k == 1 or stat not in out:
                continue
            if out[stat] is stats[stat]:
                out[stat] = np.array(stats[stat])
            out[stat][i] = scale(out[stat][i], k) if out[stat].ndim > 1 else out[stat][i] * k
    return out
