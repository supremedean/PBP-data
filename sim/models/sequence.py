"""Turns play-by-play rows into real snaps, each joined to the state of the next snap in the same half."""
import polars as pl

SNAPS = ["pass", "run", "punt", "field_goal", "qb_kneel", "qb_spike", "kickoff", "extra_point", "no_play"]


def sequence(plays):
    """One row per snap or kick. `dt` is game-clock seconds until the next one; next_* is null at the end of a half."""
    plays = plays.with_columns(pl.col("qtr", "down").cast(pl.Int64))
    real = plays.filter(pl.col("play_type").is_in(SNAPS) & pl.col("posteam").is_not_null() & (pl.col("down").is_not_null() | pl.col("play_type").is_in(["kickoff", "extra_point"]) | (pl.col("two_point_attempt") == 1)))
    try_ = (pl.col("play_type") == "extra_point") | (pl.col("two_point_attempt") == 1) | ((pl.col("play_type") == "no_play") & pl.col("down").is_null())
    real = real.with_columns(
        try_.alias("is_try"), (pl.col("qtr") > 2).cast(pl.Int8).alias("half") + pl.max_horizontal(pl.col("qtr") - 4, 0).cast(pl.Int8),
        pl.when(pl.col("posteam") == pl.col("home_team")).then("home_timeouts_remaining").otherwise("away_timeouts_remaining").alias("to_off"),
        pl.when(pl.col("posteam") == pl.col("home_team")).then("away_timeouts_remaining").otherwise("home_timeouts_remaining").alias("to_def"),
        pl.when(pl.col("qtr") <= 4).then("half_seconds_remaining").otherwise("game_seconds_remaining").alias("clock"),
    ).sort("game_id", "order_sequence", "play_id", maintain_order=True)
    nxt = lambda c: pl.col(c).shift(-1).over("game_id", "half")
    real = real.with_columns(nxt("posteam").alias("next_team"), nxt("clock").alias("next_clock"), nxt("yardline_100").alias("next_yl"), nxt("down").alias("next_down"), nxt("ydstogo").alias("next_togo"),
                             nxt("play_type").alias("next_type"), nxt("is_try").alias("next_try"), nxt("qtr").alias("next_qtr"),
                             nxt("home_timeouts_remaining").alias("next_home_to"), nxt("away_timeouts_remaining").alias("next_away_to"))
    same = pl.col("next_team") == pl.col("posteam")
    return real.with_columns(
        (pl.col("clock") - pl.col("next_clock")).alias("dt"), same.alias("kept"),
        (pl.when(pl.col("posteam") == pl.col("home_team")).then(pl.col("home_timeouts_remaining") - pl.col("next_home_to")).otherwise(pl.col("away_timeouts_remaining") - pl.col("next_away_to")) > 0).fill_null(False).alias("used_off"),
        (pl.when(pl.col("posteam") == pl.col("home_team")).then(pl.col("away_timeouts_remaining") - pl.col("next_away_to")).otherwise(pl.col("home_timeouts_remaining") - pl.col("next_home_to")) > 0).fill_null(False).alias("used_def"))
