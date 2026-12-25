"""Grades the simulator's touchdown chances on past seasons, next to the First TD model's, on the same games.

    python -m firsttd.sim_backtest --simulate [--seasons 2021 2022] [--sims 5000] [--workers 4]     replay the games
    python -m firsttd.sim_backtest                                                                  score them

Scoring needs the model's own walk-forward run as well: python -m firsttd.players_backtest, then python -m firsttd.team --backtest.
Regular season games only, because that is what the simulator's replay covers. 2026 is left out: it belongs to the final test.
"""
import argparse
from datetime import timedelta
from multiprocessing import get_context

import numpy as np
import polars as pl

from sim.engine.cast import SLOTS, box_score
from sim.engine.game import DEFENSIVE_TOUCHDOWN, TOUCHDOWN, Game
from sim.export import stats as st
from sim.ingest.store import Store
from sim.project import Models
from sim.timeutil import pregame

from . import backtest as bt
from .fit import paired

RUSH, PASS, DST = range(3)


def count(log, on, slots, sims):
    """Shares of sims for one game: per player (first of the game, first of his team, any, playing), and the game's seven outcomes.

    log is sorted by sim and play. on[side, slot] is an array of sims with a snap. The last slot of each side stands for a scorer without a name.
    """
    m, off, sim = st.masks(log), log["off"], log["sim"]
    ours = m["td"] & (m["carry"] | m["caught"])                       # a rushing or receiving touchdown
    got = np.flatnonzero((log["scored"] == TOUCHDOWN) | (log["scored"] == DEFENSIVE_TOUCHDOWN))
    side = np.where(log["scored"] == DEFENSIVE_TOUCHDOWN, 1 - off, off)[got]
    slot = np.where(log["player"][got] >= 0, log["player"][got], slots)
    kind, sim = np.where(ours[got], np.where(m["carry"][got], RUSH, PASS), DST), sim[got]
    who = np.where(kind == DST, -1, side * (slots + 1) + slot)
    size = 2 * (slots + 1)
    share = lambda rows: np.bincount(who[rows][who[rows] >= 0], minlength=size) / sims
    _, first = np.unique(sim, return_index=True)
    _, own = np.unique(sim * 2 + side, return_index=True)
    named = np.flatnonzero(who >= 0)
    ever = np.unique(sim[named] * size + who[named]) % size
    outcome = np.bincount(np.where(kind == DST, 4 + side, side * 2 + kind)[first], minlength=7) / sims
    outcome[6] = 1 - len(first) / sims
    play = np.concatenate([np.concatenate([on[s].mean(1), [1.0]]) for s in (0, 1)])
    return share(first), share(own), np.bincount(ever, minlength=size) / sims, play, outcome


def week(job):
    season, number, sims = job
    store = Store()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number) & (pl.col("game_type") == "REG"))
    games = games.join(store.table("snaps"), on="game_id", how="semi").sort("kickoff", "game_id").to_dicts()
    # Fitted and read at the same moments as sim/backtest/players.py.
    models = Models(store.view(games[0]["kickoff"] - timedelta(seconds=1)), season)
    players, outcomes = [], []
    for kick in sorted({g["kickoff"] for g in games}):
        now = [g for g in games if g["kickoff"] == kick]
        s = models.prepare(store.view(pregame(kick)), now, sims, season * 1000 + number)
        play = Game(models.league, sims * len(now), season * 1000 + number, shifts=s.shifts, cast=s.cast)
        log = play.play()
        snaps, log = box_score(play, log)["snaps"], st.ordered(log)
        for g, info in enumerate(now):
            a, b = np.searchsorted(log["sim"], [g * sims, (g + 1) * sims])
            part = {k: v[a:b] for k, v in log.items()}
            part["sim"] = part["sim"] - g * sims
            first, own, ever, on, outcome = count(part, snaps[:, :, g * sims:(g + 1) * sims] > 0, SLOTS, sims)
            outcomes.append({"game_id": info["game_id"], "season": season, "week": number, "sims": sims, **{f"o{i}": x for i, x in enumerate(outcome)}})
            for side, team in enumerate((info["home_team"], info["away_team"])):
                names = {j: r["gsis_id"] for j, r in enumerate(s.cast.players[g][side])}
                for j in range(SLOTS + 1):
                    i = side * (SLOTS + 1) + j
                    if j in names or ever[i]:
                        players.append({"game_id": info["game_id"], "team": team, "gsis_id": names.get(j), "s_game": first[i], "s_team": own[i], "s_any": ever[i], "p_play": on[i]})
    return pl.DataFrame(players, infer_schema_length=None, schema_overrides={"gsis_id": pl.String}), pl.DataFrame(outcomes)


def simulate(seasons, sims, workers, weeks=range(1, 19)):
    store = Store()
    done = set(store.table("schedule").join(store.table("snaps"), on="game_id", how="semi").filter(pl.col("game_type") == "REG").select("season", "week").unique().iter_rows())
    bt.CACHE.mkdir(parents=True, exist_ok=True)
    for season in seasons:
        with get_context("spawn").Pool(workers) as pool:
            out = list(pool.imap_unordered(week, [(season, w, sims) for w in weeks if (season, w) in done]))
        for i, name in enumerate(("players", "games")):
            pl.concat([x[i] for x in out]).sort("game_id").write_parquet(bt.CACHE / f"sim_{name}_{season}.parquet")
        print(season, "done", flush=True)


def lined_up(seasons):
    """(games, rows, model, simulator): the model's own rows, with both sets of chances in the shape backtest.forecast gives."""
    games, rows = bt.load(seasons)
    read = lambda n: pl.concat([pl.read_parquet(bt.CACHE / f"sim_{n}_{s}.parquet") for s in range(seasons[0], seasons[1] + 1)])
    players, outcomes = read("players"), read("games")
    games = games.filter(pl.col("game_id").is_in(outcomes["game_id"].implode())).drop("g").with_row_index("g")
    rows = rows.drop("g").join(games.select("game_id", "g"), on="game_id").sort("g", "side", "gsis_id")
    f = bt.forecast(games, rows)
    # A scorer the model's list leaves out counts as "other" for both.
    keys = rows.select("game_id", "team", "gsis_id").filter(pl.col("gsis_id").is_not_null()).with_columns(pl.lit(True).alias("listed"))
    s = players.join(keys, on=["game_id", "team", "gsis_id"], how="left").with_columns(pl.when("listed").then("gsis_id").alias("gsis_id"))
    s = s.group_by("game_id", "team", "gsis_id").agg(pl.col("s_game", "s_team").sum(), (1 - (1 - pl.col("s_any")).product()).alias("s_any"), pl.col("p_play").max())
    s = rows.select("game_id", "team", "gsis_id").join(s, on=["game_id", "team", "gsis_id"], how="left", nulls_equal=True, maintain_order="left").fill_null(0)
    o = games.select("game_id").join(outcomes, on="game_id", how="left", maintain_order="left").select(f"o{i}" for i in range(7)).to_numpy()
    # A player who never scored first in the replay still gets half a sim, so one long shot can't decide the score.
    least = 0.5 / outcomes["sims"].min()
    sim = {"game": np.maximum(s["s_game"].to_numpy(), least), "team": np.maximum(s["s_team"].to_numpy(), least), "any": np.maximum(s["s_any"].to_numpy(), least), "dst": np.maximum(o[:, 4:6], least), "none": np.maximum(o[:, 6], least), "outcome": np.maximum(o, least)}
    total = np.bincount(rows["g"].to_numpy(), sim["game"], len(games)) + sim["dst"].sum(1) + sim["none"]
    if np.abs(total - 1).max() > .02:
        raise ValueError(f"the simulator's chances add up to {total.min():.3f} to {total.max():.3f}")
    return games, rows, f, sim, s["p_play"].to_numpy()


def chances(f, rows, on):
    """Each player's chances given that he plays, by that model's own chance of it."""
    return {k: np.minimum(1, f[k] / np.maximum(on, .02)) for k in ("game", "team", "any")}


def compare(games, rows, model, sim, on, keep):
    """(name, model, simulator, simulator minus model with its 95% range) for each measure, on the games in `keep`."""
    g = rows["g"].to_numpy()
    real = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy() & keep[g]
    a, b = bt.scores(games, rows, model, keep), bt.scores(games, rows, sim, keep)
    pa, pb = chances(model, rows, rows["p_active"].to_numpy()), chances(sim, rows, on)
    out = []
    for key, name in bt.METRICS:
        x, y, block = a[key].astype(float), b[key].astype(float), None
        if key in ("game_brier", "team_brier", "any_brier"):
            k = key.split("_")[0]
            hit = rows[f"hit_{k}"].to_numpy()[real]
            x, y, block = (pa[k][real] - hit) ** 2, (pb[k][real] - hit) ** 2, g[real]
        out.append((name, float(x.mean()), float(y.mean()), *paired(y - x, block=block)))
    return out


def report(seasons):
    games, rows, model, sim, on = lined_up(seasons)
    season, g = games["season"].to_numpy(), rows["g"].to_numpy()
    played = (rows["gsis_id"].is_not_null() & rows["played"]).to_numpy()
    both = {k: (model[k] + sim[k]) / 2 for k in model}
    mixed_on = (rows["p_active"].to_numpy() + on) / 2
    # The simulator's settings were chosen on 2021 to 2023, so the later seasons are its fairer test.
    for label, keep in ((f"{seasons[0]} to {seasons[1]}", season > 0), ("2021 to 2023, the simulator's tuning seasons", season <= 2023), ("2024 to 2025", season >= 2024)):
        if not keep.any():
            continue
        print(f"\n{label}: {keep.sum()} games, {(played & keep[g]).sum()} player-games. Below zero favors the simulator, except in the last row.\n")
        print(bt.markdown(["Measure", "Model", "Simulator", "Simulator minus model", "95% range"], [[n, f"{a:.4f}", f"{b:.4f}", f"{d:+.4f}", f"{lo:+.4f} to {hi:+.4f}"] for n, a, b, d, lo, hi in compare(games, rows, model, sim, on, keep)]))
        print("\nAverage of the two against the model alone\n")
        print(bt.markdown(["Measure", "Model", "Average", "Average minus model", "95% range"], [[n, f"{a:.4f}", f"{b:.4f}", f"{d:+.4f}", f"{lo:+.4f} to {hi:+.4f}"] for n, a, b, d, lo, hi in compare(games, rows, model, both, mixed_on, keep) if n.startswith(("Player-level first TD log", "Anytime"))]))
    for name, f, p in (("model", model, rows["p_active"].to_numpy()), ("simulator", sim, on)):
        c = chances(f, rows, p)
        for kind, k, edges in (("first TD", "game", bt.FIRST_BUCKETS), ("anytime TD", "any", bt.ANY_BUCKETS)):
            print(f"\nCalibration, {name}, {kind}\n")
            print(bt.markdown(["Bucket", "Player-games", "Predicted", "Happened", "95% range"], [[x["bucket"], x["n"], f"{x['predicted']:.1%}", f"{x['actual']:.1%}", f"{x['low']:.1%} to {x['high']:.1%}"] for x in bt.buckets(c[k][played], rows[f"hit_{k}"].to_numpy()[played], edges)]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--seasons", type=int, nargs="+", default=list(range(bt.SEASONS[0], bt.SEASONS[1] + 1)))
    ap.add_argument("--weeks", type=int, nargs="+", default=list(range(1, 19)))
    ap.add_argument("--sims", type=int, default=5000)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if max(a.seasons) > bt.SEASONS[1]:
        ap.error("2026 belongs to the final test")
    simulate(a.seasons, a.sims, a.workers, a.weeks) if a.simulate else report((min(a.seasons), max(a.seasons)))


if __name__ == "__main__":
    main()
