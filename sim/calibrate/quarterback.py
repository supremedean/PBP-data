"""Takes back the rushing yards the engine gives quarterbacks who rarely run.

A pocket passer's few called runs are mostly sneaks, but the engine lets them gain what a run usually gains, so he comes out 2 to 5 yards high.
Changing that inside the engine did not predict better on 2024 to 2026 (half of the weeks). Scaling his simulated yards by what he usually runs for did.
FACTOR was fitted on 2021 to 2023. On 2024 to 2026 it lowers the CRPS of quarterbacks' rushing yards by 1.7%, 3.7 standard errors.

Only the player's own rushing yards change. His carries, his longest run, the team's yards and the score stay as simulated.
"""
import numpy as np
import polars as pl

USUAL, FACTOR = (5, 14, 25), (.60, .90, 1.05)   # usual rushing yards a game, and what the simulated yards are multiplied by; straight lines in between
GAMES = 5                                       # with fewer games this season and last, there is no usual to go by


def factors(averages):
    """{player: factor} from sim.backtest.players.averages, which holds only games finished before the projection."""
    d = averages.filter((pl.col("history") >= GAMES) & pl.col("usual_rush_yards").is_not_null())
    return dict(zip(d["gsis_id"], np.interp(d["usual_rush_yards"].to_numpy(), USUAL, FACTOR).round(4).tolist()))


def scale(yards, factor):
    return np.rint(np.asarray(yards) * factor).astype(np.int64)


def mark(players, averages):
    """Gives each side's starting quarterback, the first one listed, his `run_factor`. players: dicts with id, team and pos."""
    known, seen = factors(averages), set()
    for p in players:
        if p["pos"] == "QB" and p["team"] not in seen:
            seen.add(p["team"])
            p["run_factor"] = known.get(p["id"], 1.0)


def correct(stats, players):
    """Scales the marked quarterbacks' RUSHY, an array of players by sims, or one average a player. Returns new stats."""
    yards = np.array(stats["RUSHY"])
    for i, p in enumerate(players):
        if (k := p.get("run_factor", 1.0)) != 1:
            yards[i] = scale(yards[i], k) if yards.ndim > 1 else yards[i] * k
    return {**stats, "RUSHY": yards}
