"""Team strength and style, from plays that were public at the view's time."""
import numpy as np
import polars as pl

HALF_LIFE_WEEKS = 10.0   # starting values; Phase 3 fits both in the backtest
RIDGE_PLAYS = 200.0
METRICS = ("epa", "success")


def scrimmage(plays):
    """Real passes and runs: no kneels, spikes, two-point tries or plays wiped out by a penalty."""
    return plays.filter(pl.col("play_type").is_in(["pass", "run"]) & ((pl.col("pass") == 1) | (pl.col("rush") == 1))
                        & (pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("epa").is_not_null())


def weeks_ago(at):
    return (pl.lit(at) - pl.col("kickoff")).dt.total_seconds() / (7 * 86400)


def ridge(rows, teams, metric):
    """Offense and defense effects per play, adjusted for opponent and home field, shrunk toward average."""
    k, index = len(teams), {t: i for i, t in enumerate(teams)}
    off = np.array([index[t] for t in rows["posteam"]])
    dfn = np.array([index[t] for t in rows["defteam"]])
    w, y = rows["w"].to_numpy(), rows[metric].to_numpy()
    n = len(y)
    x = np.zeros((n, 2 * k + 2))
    r = np.arange(n)
    x[r, off], x[r, k + dfn], x[:, 2 * k], x[:, 2 * k + 1] = 1, 1, rows["home"].to_numpy(), 1
    penalty = np.r_[np.full(2 * k, RIDGE_PLAYS), 1e-6, 1e-6]
    beta = np.linalg.solve((x * w[:, None]).T @ x + np.diag(penalty), (x * w[:, None]).T @ y)
    return beta[:k], beta[k:2 * k], beta[-1]


def ratings(view, half_life=HALF_LIFE_WEEKS):
    """One row per team: off_pass_epa is good when high, def_pass_epa is good when low."""
    plays = scrimmage(view.read("plays")).with_columns(pl.when(pl.col("pass") == 1).then(pl.lit("pass")).otherwise(pl.lit("run")).alias("kind"))
    games = plays.group_by("game_id", "posteam", "defteam", "kind", maintain_order=True).agg(
        pl.len().alias("n"), pl.col("epa").mean(), pl.col("success").mean(), pl.col("kickoff").first(), (pl.col("posteam").first() == pl.col("home_team").first()).cast(pl.Float64).alias("home"))
    games = games.with_columns((pl.col("n") * 0.5 ** (weeks_ago(view.at) / half_life)).alias("w")).sort("game_id", "posteam", "kind")
    teams = sorted(set(games["posteam"]) | set(games["defteam"]))
    out = {"team": teams}
    for kind in ("pass", "run"):
        rows = games.filter(pl.col("kind") == kind)
        for metric in METRICS:
            o, d, mean = ridge(rows, teams, metric)
            out[f"off_{kind}_{metric}"], out[f"def_{kind}_{metric}"], out[f"league_{kind}_{metric}"] = o, d, np.full(len(teams), mean)
    return pl.DataFrame(out)


def style(view, half_life=HALF_LIFE_WEEKS):
    """How each team plays: pass tendency, tempo, depth, and what its defense faces and does."""
    w = (0.5 ** (weeks_ago(view.at) / half_life)).alias("w")
    plays = scrimmage(view.read("plays")).with_columns(w)
    plays = plays.with_columns((pl.col("w") / pl.len().over("game_id", "posteam")).alias("game_share"))
    avg = lambda e, on=pl.lit(True): (e.cast(pl.Float64) * pl.col("w")).filter(on & e.is_not_null()).sum() / pl.col("w").filter(on & e.is_not_null()).sum()
    drop, throw = pl.col("pass") == 1, (pl.col("pass") == 1) & pl.col("air_yards").is_not_null()
    rates = lambda side, p: plays.group_by(side).agg(
        avg(pl.col("pass")).alias(f"{p}_pass_rate"), avg(pl.col("pass_oe") / 100).alias(f"{p}_proe"), avg(pl.col("sack"), drop).alias(f"{p}_sack_rate"),
        avg(pl.col("air_yards"), throw).alias(f"{p}_air_yards"), avg(pl.col("air_yards") >= 20, throw).alias(f"{p}_deep_rate"),
        avg(pl.col("shotgun")).alias(f"{p}_shotgun_rate"), avg(pl.col("no_huddle")).alias(f"{p}_no_huddle_rate"),
        (pl.col("w").sum() / pl.col("game_share").sum()).alias(f"{p}_plays_per_game")).rename({side: "team"})
    out = rates("posteam", "off").join(rates("defteam", "def"), on="team", how="full", coalesce=True)
    ftn = view.read("ftn")
    if len(ftn):
        f = plays.join(ftn.drop("kickoff", "as_of"), on=["game_id", "play_id"], how="inner")
        out = out.join(f.group_by("posteam").agg(avg(pl.col("is_play_action"), drop).alias("off_play_action_rate"), avg(pl.col("is_motion")).alias("off_motion_rate"),
                                                 avg(pl.col("is_screen_pass"), drop).alias("off_screen_rate")).rename({"posteam": "team"}), on="team", how="left")
        out = out.join(f.group_by("defteam").agg(avg(pl.col("n_blitzers") > 0, drop).alias("def_blitz_rate"), avg(pl.col("n_defense_box"), pl.col("rush") == 1).alias("def_box")).rename({"defteam": "team"}), on="team", how="left")
    return out.sort("team")
