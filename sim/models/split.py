"""Who gets the ball: each back's, receiver's and tight end's part of his team's targets and carries, learned directly.

The engine's own expected parts come from playing time times a rate per snap. Boosted trees on recent games reach the same
number another way, and the two miss in different places, so the average of both is closer than either. The rows and
columns are those of usage.py: past games train the trees and coming games use the same columns.
"""
import numpy as np
import polars as pl

STATS = ["targets", "carries"]
LEAST = 5        # fewer throws or runs than this say nothing about how they are split
FADE = 0.8       # how much less each season back counts in training
TREES = dict(num_threads=1, objective="regression", learning_rate=0.03, num_leaves=15, min_child_samples=80, subsample=0.8, subsample_freq=1, colsample_bytree=0.4, reg_lambda=5, verbose=-1, seed=1, deterministic=True, force_row_wise=True)
ROUNDS = 350
CODES = {"group": ["RB", "WR", "TE"], "report": ["none", "questionable", "doubtful", "out"], "practice": ["none", "full", "limited", "dnp"]}
c = pl.col


def columns(df):
    """df: usage rows with history() and crowd() applied. Returns the skill players, the inputs' names among their columns, and `part_<stat>`, what really happened."""
    team, me = ["game_id", "team"], "gsis_id"
    d = df.filter(c("group").is_in(CODES["group"]))
    for s in STATS:
        all_ = c(s).sum().over(team)
        d = d.with_columns(pl.when(c("played_game") & (c("status") == "ACT") & (all_ >= LEAST)).then(c(s) / all_).alias(f"part_{s}"))
    d = d.sort(me, "kickoff")
    names = []
    for v in ["offense_pct", *STATS, *(f"part_{s}" for s in STATS)]:
        seen = lambda e: e.forward_fill().shift(1).over(me)
        d = d.with_columns(seen(c(v)).alias(f"{v}_last"), *[seen(c(v).ewm_mean(half_life=h, ignore_nulls=True)).alias(f"{v}_e{h}") for h in (2, 6)], seen(c(v).rolling_median(8, min_samples=1)).alias(f"{v}_mid"))
        names += [f"{v}_{k}" for k in ("last", "e2", "e6", "mid")]
    # How much of the ball the players who should be there usually get between them. What is missing is up for grabs.
    for s in STATS:
        usual = c(f"part_{s}_e6").fill_null(0) * c("p_active")
        d = d.with_columns(usual.sum().over(team).alias(f"here_{s}"), usual.sum().over(*team, "group").alias(f"here_group_{s}"), (usual.rank("ordinal", descending=True).over(team)).cast(pl.Float64).alias(f"place_{s}"),
                           (usual.rank("ordinal", descending=True).over(*team, "group")).cast(pl.Float64).alias(f"place_group_{s}"))
        names += [f"here_{s}", f"here_group_{s}", f"place_{s}", f"place_group_{s}"]
    d = d.with_columns(*[c(k).replace_strict(v, range(len(v)), return_dtype=pl.Float64).alias(f"{k}_code") for k, v in CODES.items()])
    names += [f"{k}_code" for k in CODES] + ["games", "days_off", "missed_last", "last_partial", "new_team", "first_of_season", "depth", "room", "week", "share_usual"]
    return d, names


def learn(d, names, seasons=None):
    """One set of trees per stat, from the finished games in d."""
    import lightgbm
    out = {}
    for s in STATS:
        x = d.filter(c(f"part_{s}").is_not_null())
        if seasons is not None:
            x = x.filter(c("season").is_in(seasons))
        weight = FADE ** (x["season"].max() - x["season"].to_numpy())
        out[s] = lightgbm.train(TREES, lightgbm.Dataset(x.select(names).cast(pl.Float32).to_numpy(), x[f"part_{s}"].to_numpy(), weight=weight, params={"verbose": -1}), ROUNDS)
    return out


def predict(models, d, names):
    """game_id, gsis_id and `tree_<stat>`: his part of the team's targets and carries if he plays."""
    x = d.select(names).cast(pl.Float32).to_numpy()
    return d.select("game_id", "gsis_id", *[pl.Series(f"tree_{s}", np.maximum(m.predict(x), 0)) for s, m in models.items()])
