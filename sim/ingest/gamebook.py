"""Weather as the stadium wrote it down, from the line at the top of each official play-by-play.

These are observations, published with the game. They are used to measure what weather does, never as an input to a projection.
"""
import polars as pl

NOT_FALLING = r"\b(?:no|zero|0%|[1-4]0%)[^,]*(?:rain|showers|snow|precip)|^[^,]*chance of|, *chance of|threat of|rain chance"
RAIN, SNOW = r"rain|shower|drizzl|thunderstorm", r"snow|flurr"


def observed(plays):
    """One row per game: temperature (F), wind (mph) and whether rain or snow was falling. Needs game_id and weather."""
    g = plays.group_by("game_id").agg(pl.col("weather").first())
    text = pl.col("weather").str.extract(r"^(.*?)\s*Temp:", 1).str.to_lowercase()
    wind = pl.col("weather").str.extract(r"(?i)Wind:(.*)$", 1)
    # "10-15 mph" counts as the middle, and gusts are left out.
    steady = wind.str.replace(r"(?i)gust.*$", "")
    low, high = steady.str.extract(r"(\d+)", 1).cast(pl.Float64), steady.str.extract(r"\d+\s*(?:-|to)\s*(\d+)", 1).cast(pl.Float64)
    calm = steady.str.contains(r"(?i)calm|none|light")
    g = g.with_columns(pl.col("weather").str.extract(r"Temp:\s*(-?\d+)", 1).cast(pl.Float64).alias("temp_f"),
                       pl.when(low.is_not_null()).then((low + high.fill_null(low)) / 2).when(calm).then(2.0).alias("wind_mph"), text.alias("text"))
    falling = pl.col("text").is_not_null() & (pl.col("text") != "") & ~pl.col("text").str.contains(NOT_FALLING)
    snow = falling & pl.col("text").str.contains(SNOW)
    known = pl.col("text").is_not_null() & (pl.col("text") != "")
    return g.select("game_id", "temp_f", pl.when(pl.col("wind_mph") <= 60).then("wind_mph").alias("wind_mph"),
                    pl.when(known).then((falling & pl.col("text").str.contains(RAIN) & ~snow).cast(pl.Float64)).alias("rain"), pl.when(known).then(snow.cast(pl.Float64)).alias("snow"))
