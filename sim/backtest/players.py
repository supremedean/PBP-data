"""Replays past weeks player by player and compares with what they really did and with their plain per-game averages.

    python -m sim.backtest.players --seasons 2021 2022 [--sims 1000] [--out folder]

Team strength is fitted at the week's first kickoff. Players are read an hour before their own kickoff, when the inactive list
and starting quarterbacks are public. Real results are read only to grade it.
"""
import argparse
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from ..engine.cast import SLOTS, box_score, distributions
from ..engine.game import Game
from ..ingest.store import Store
from ..models.usage import PARTIAL
from ..project import Models
from ..timeutil import pregame

STATS = {"pass_att": "attempts", "completions": "completions", "pass_yards": "passing_yards", "pass_td": "passing_tds", "interceptions": "passing_interceptions", "receptions": "receptions", "targets": "targets",
         "rec_yards": "receiving_yards", "rec_td": "receiving_tds", "carries": "carries", "rush_yards": "rushing_yards", "rush_td": "rushing_tds", "snaps": "offense_snaps"}
NEEDS = {"pass_att": 10, "completions": 5, "pass_yards": 80, "pass_td": 0.5, "interceptions": 0.2, "receptions": 1, "targets": 1.5, "rec_yards": 10, "rec_td": 0.1, "carries": 3, "rush_yards": 12, "rush_td": 0.1, "snaps": 10}  # players worth grading

PASSING = ["pass_att", "completions", "pass_yards", "pass_td", "interceptions"]


def crps(x, y):
    """Distance between a simulated distribution (last axis) and what happened. Lower is better; for a single guess it is the plain miss."""
    x = np.sort(x, -1)
    n = x.shape[-1]
    return np.abs(x - y[..., None]).mean(-1) - (x * (2 * np.arange(1, n + 1) - n - 1)).sum(-1) / n ** 2


def averages(real, season):
    """The simple baseline: per-game average this season, filled in with three games at last season's rate."""
    at = lambda s: real.filter(pl.col("season") == s).group_by("gsis_id").agg(pl.len().alias("n"), pl.col(list(STATS)).sum())
    j = at(season).join(at(season - 1), on="gsis_id", how="full", coalesce=True, suffix="_old").fill_null(0)
    k = pl.min_horizontal("n_old", 3)
    return j.select("gsis_id", (pl.col("n") + pl.col("n_old")).alias("history"), *[((pl.col(s) + k * pl.col(f"{s}_old") / pl.max_horizontal("n_old", 1)) / (pl.col("n") + k)).alias(f"usual_{s}") for s in STATS])


def finished(table, view=None):
    """Official box scores of every player who was on the field on offense."""
    read = view.read if view else table.table
    snaps = read("snaps").filter(pl.col("offense_snaps") > 0).select("game_id", "season", "gsis_id", "offense_snaps", "offense_pct")
    stats = read("player_week").select("game_id", "gsis_id", *[c for c in STATS.values() if c != "offense_snaps"])
    return snaps.join(stats, on=["game_id", "gsis_id"], how="left").fill_null(0).rename({v: k for k, v in STATS.items()})


def week(job):
    season, number, sims, steady = job
    store = Store()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number) & (pl.col("game_type") == "REG")).sort("kickoff", "game_id").to_dicts()
    models = Models(store.view(games[0]["kickoff"] - timedelta(seconds=1)), season)
    pairs = [(g["home_team"], g["away_team"], g["location"] == "Neutral") for g in games]
    shifts, targets = models.shifts(pairs, seed=season * 100 + number)
    real, out, teams, chances = finished(store).filter(pl.col("game_id").is_in([g["game_id"] for g in games])), [], [], []
    for kick in sorted({g["kickoff"] for g in games}):
        now = [j for j, g in enumerate(games) if g["kickoff"] == kick]
        view, n = store.view(pregame(kick)), len(now)
        names = [(games[j]["game_id"], *pairs[j][:2]) for j in now]
        cast = models.cast(view, names, sims, season * 1000 + number, steady)
        play = Game(models.league, sims * n, season * 1000 + number, shifts={k: np.repeat(np.stack([shifts[j][k] for j in now], 1), sims, 1) for k in shifts[0]}, cast=cast)
        box = box_score(play, play.play())
        chances.append(distributions(cast, box, names, view.at))
        usual = averages(finished(store, view), season)
        rows, where = [], []
        for g, j in enumerate(now):
            s = play.score[:, g * sims:(g + 1) * sims]
            teams.append({"game_id": games[j]["game_id"], "season": season, "week": number, "margin": (s[0] - s[1]).mean(), "total": s.sum(0).mean(), "target_margin": targets[j][0] - targets[j][1], "target_total": sum(targets[j])})
            for side in (0, 1):
                for slot, r in enumerate(cast.players[g][side]):
                    rows.append({"game_id": games[j]["game_id"], "season": season, "week": number, **{k: r[k] for k in ("gsis_id", "full_name", "team", "group", "snap_share", "share_last", "share_usual", "last_partial", "report", "depth", "room", "starts_at_qb")}})
                    where.append((side, slot, g))
        d = pl.DataFrame(rows, infer_schema_length=None).with_row_index("row")
        d = d.join(real.drop("season"), on=["game_id", "gsis_id"], how="left", maintain_order="left").join(usual, on="gsis_id", how="left", maintain_order="left").with_columns(pl.col(list(STATS)).fill_null(0))
        side, slot, g = np.array(where).T
        rng = np.random.default_rng(season * 100 + number)
        for stat in STATS:
            x = box[stat].reshape(2, SLOTS, n, sims)[side, slot, g].astype(float)
            y, base = d[stat].cast(pl.Float64).to_numpy(), d[f"usual_{stat}"].fill_null(0).to_numpy()
            line = np.floor(base) + 0.5
            # Where the real number falls inside the simulated ones, with ties split at random. Even spread means honest ranges.
            place = (x < y[:, None]).mean(1) + rng.random(len(y)) * (x == y[:, None]).mean(1)
            d = d.with_columns(pl.Series(f"sim_{stat}", x.mean(1)), pl.Series(f"mid_{stat}", np.median(x, 1)), pl.Series(f"crps_{stat}", crps(x, y)), pl.Series(f"over_{stat}", (x > line[:, None]).mean(1)), pl.Series(f"place_{stat}", place))
        out.append(d.drop("row"))
    return pl.concat(out, how="vertical_relaxed"), pl.DataFrame(teams), pl.concat(chances)


def run(seasons, sims, workers=4, weeks=range(1, 19), steady=None):
    store = Store()
    done = set(store.table("schedule").join(store.table("results"), on="game_id").filter(pl.col("game_type") == "REG").select("season", "week").unique().iter_rows())
    jobs = [(s, w, sims, steady) for s in seasons for w in weeks if (s, w) in done]
    with get_context("spawn").Pool(workers) as pool:
        out = list(pool.imap_unordered(week, jobs))
    order = ["season", "week", "game_id"]
    return pl.concat([a for a, _, _ in out], how="vertical_relaxed").sort(*order, "team", "gsis_id"), pl.concat([b for _, b, _ in out]).sort(order), pl.concat([c for *_, c in out]).sort("game_id", "gsis_id", "stat")


def report(d):
    """Per stat: players graded, real and simulated mean, average miss of simulator and plain average, CRPS, and share of results inside the 80% range."""
    out = []
    for stat, least in NEEDS.items():
        # Chosen on what was known before the game: either method expects a real role.
        x = d.filter((pl.max_horizontal(f"sim_{stat}", pl.col(f"usual_{stat}").fill_null(0)) >= least) & (pl.col("history") > 0))
        if stat in PASSING:  # a backup's average is no guess at all for a game someone else starts
            x = x.filter(pl.col("starts_at_qb"))
        y = x[stat].cast(pl.Float64)
        out.append({"stat": stat, "n": len(x), "real": y.mean(), "sim": x[f"sim_{stat}"].mean(), "rmse": ((x[f"sim_{stat}"] - y) ** 2).mean() ** 0.5, "rmse_usual": ((x[f"usual_{stat}"] - y) ** 2).mean() ** 0.5,
                    "mae": (x[f"mid_{stat}"] - y).abs().mean(), "mae_usual": (x[f"usual_{stat}"] - y).abs().mean(), "crps": x[f"crps_{stat}"].mean(), "inside80": x[f"place_{stat}"].is_between(0.1, 0.9).mean(), "low": (x[f"place_{stat}"] < 0.1).mean(), "high": (x[f"place_{stat}"] > 0.9).mean()})
    return pl.DataFrame(out)


def over_report(d, least=100):
    """How often the over really came in, by the simulator's own chance of it, at a line near each player's average."""
    rows = []
    for stat, floor in NEEDS.items():
        if stat == "snaps":
            continue
        x = d.filter((pl.col(f"usual_{stat}") >= floor) & (pl.col("history") > 3))
        if stat in PASSING:
            x = x.filter(pl.col("starts_at_qb"))
        rows.append(x.select(pl.lit(stat).alias("stat"), pl.col(f"over_{stat}").alias("p"), (pl.col(stat) > pl.col(f"usual_{stat}").floor() + 0.5).cast(pl.Float64).alias("hit")))
    x = pl.concat(rows).with_columns((pl.col("p") * 10).floor().clip(0, 9).alias("bucket"))
    return x.group_by("bucket").agg(pl.len().alias("n"), pl.col("p").mean(), pl.col("hit").mean()).sort("bucket"), x.group_by("stat", "bucket").agg(pl.len().alias("n"), pl.col("p").mean(), pl.col("hit").mean()).filter(pl.col("n") >= least).with_columns((pl.col("hit") - pl.col("p")).alias("gap")).sort("stat", "bucket")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs="+", required=True)
    ap.add_argument("--weeks", type=int, nargs="+", default=list(range(1, 19)))
    ap.add_argument("--sims", type=int, default=1000)
    ap.add_argument("--steady", type=float, nargs=2, help="targets and carries: how steady a player's share is")
    ap.add_argument("--out", default="sim/cache/backtest")
    a = ap.parse_args()
    d, t, chances = run(a.seasons, a.sims, weeks=a.weeks, steady=dict(zip(("targets", "carries"), a.steady)) if a.steady else None)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    name = "_".join(map(str, a.seasons))
    d.write_parquet(Path(a.out) / f"players_{name}.parquet")
    t.write_parquet(Path(a.out) / f"player_games_{name}.parquet")
    chances.write_parquet(Path(a.out) / f"projections_{name}.parquet")
    pl.Config.set_tbl_rows(40), pl.Config.set_tbl_cols(20), pl.Config.set_float_precision(3), pl.Config.set_tbl_width_chars(200)
    print(report(d))
    overall, by_stat = over_report(d)
    print("chance of the over, said and real", overall)
    print(by_stat.group_by("stat").agg(pl.len().alias("buckets"), (pl.col("gap").abs() <= 0.03).sum().alias("within 3 points"), pl.col("gap").mean().alias("mean gap"), pl.col("gap").abs().max().alias("worst")).sort("stat"))
    print("last game partial", report(d.filter(pl.col("last_partial"))).select("stat", "n", "real", "sim", "rmse", "rmse_usual", "mae", "mae_usual"))
