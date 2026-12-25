"""Learns the shape of an NBA game from play-by-play: possession lengths, when players are on court and when starters sit in blowouts.

    python -m nba.shape        # rewrites nba/params/shape.npz from the 2023-24 to 2025-26 seasons
"""
from pathlib import Path

import numpy as np
import polars as pl

from . import ingest

PATH = Path(__file__).resolve().parent / "params" / "shape.npz"
SEASONS = (2024, 2025, 2026)
STARTS = ["after_made_fg", "after_def_rebound", "after_live_ball_turnover", "after_dead_ball_turnover"]
SEGMENTS = 24  # two minutes each
MARGINS = (6, 11, 16, 21, 26)  # edges of the lead sizes used for blowouts


def durations(pbp):
    """Chance of each possession length in seconds, by how the possession began, then for second chances."""
    d = pbp.filter(pl.col("possession_number").is_not_null(), pl.col("period_number") <= 4).group_by(
        "game_id", "period_number", "possession_number", "chance_number", maintain_order=True
    ).agg(pl.col("start_quarter_seconds_remaining").min().alias("end"), pl.col("possession_start_type").first().alias("kind"))
    d = d.with_columns(prev=pl.col("end").shift(1).over("game_id", "period_number"))
    # The last minute of a quarter is played to the clock, so it is left out.
    d = d.with_columns(sec=pl.col("prev") - pl.col("end")).filter(pl.col("sec").is_between(1, 40), pl.col("end") > 60)
    out = []
    for keep in [(pl.col("kind") == k) & (pl.col("chance_number") == 1) for k in STARTS] + [pl.col("chance_number") > 1]:
        n = np.bincount(d.filter(keep)["sec"].cast(pl.Int32).to_numpy(), minlength=41).astype(float)
        out.append(n / n.sum())
    return np.array(out)


def on_court(pbp):
    """{(game, player): share of each two-minute segment on court}. Lineups are not published, so they are rebuilt from substitutions."""
    p = pbp.filter(pl.col("period_number") <= 4).select(
        "game_id", "period_number", pl.col("start_quarter_seconds_remaining").alias("left"), "sub_in_player_id", "sub_out_player_id", "is_substitution",
        "athlete_id_1", "is_technical", "is_foul")
    grid = {}
    for (game, period), g in p.group_by("game_id", "period_number", maintain_order=True):
        on, seen, spans = {}, set(), []
        for left, came, went, sub, who, tech, foul in g.sort("left", descending=True, maintain_order=True).select(
                "left", "sub_in_player_id", "sub_out_player_id", "is_substitution", "athlete_id_1", "is_technical", "is_foul").iter_rows():
            t = 720 - min(720, max(0, left or 0))
            if sub:
                if went is not None:
                    spans.append((went, on.pop(went, 0 if went not in seen else t), t)); seen.add(went)
                if came is not None:
                    on[came] = t; seen.add(came)
            elif who is not None and who not in seen and not tech:
                on[who] = 0; seen.add(who)  # did something before any substitution, so he started the quarter
        spans += [(who, a, 720) for who, a in on.items()]
        for who, a, b in spans:
            row = grid.setdefault((game, who), np.zeros(SEGMENTS))
            for s in range(6):
                row[(period - 1) * 6 + s] += max(0, min(b, (s + 1) * 120) - max(a, s * 120)) / 120
    return grid


def fit():
    length, starters, bench, blow = [], np.zeros((10, SEGMENTS)), np.zeros((10, SEGMENTS)), np.zeros((SEGMENTS, len(MARGINS) + 1, 2))
    ns, nb = np.zeros(10), np.zeros(10)
    for season in SEASONS:
        pbp = pl.read_parquet(ingest.path("pbp", season)).filter(pl.col("season_type").is_in(ingest.GAME_TYPES)).sort("game_id", "game_play_number")
        length.append(durations(pbp))
        grid = on_court(pbp)
        box = pl.read_parquet(ingest.path("players", season)).filter(pl.col("minutes") > 0)
        margin = pbp.filter(pl.col("period_number") <= 4).with_columns(
            seg=((pl.col("period_number") - 1) * 6 + ((720 - pl.col("start_quarter_seconds_remaining")).clip(0, 719) // 120)).cast(pl.Int32)
        ).group_by("game_id", "seg").agg((pl.col("home_score") - pl.col("away_score")).first().abs().alias("lead"))
        lead = {(g, s): v for g, s, v in margin.iter_rows()}
        starts = {(g, p): st for g, p, st in box.select("game_id", "athlete_id", "starter").iter_rows()}
        for (game, who), row in grid.items():
            if (game, who) not in starts:
                continue
            m = min(9, int(row.sum() * 2 // 5))
            (starters if starts[game, who] else bench)[m] += row
            (ns if starts[game, who] else nb)[m] += 1
            if starts[game, who]:
                for s in range(18, SEGMENTS):
                    if (game, s) in lead:
                        blow[s, np.searchsorted(MARGINS, lead[game, s], "right")] += row[s], 1
    # Too few games in a cell: borrow the neighbor with minutes closest to it.
    def fill(total, n):
        ok = np.flatnonzero(n >= 60)
        return np.array([total[j] / n[j] for j in (ok[np.argmin(abs(ok - i))] for i in range(10))])
    share = blow[18:, :, 0] / np.maximum(blow[18:, :, 1], 1)
    np.savez(PATH, durations=np.mean(length, 0), starters=fill(starters, ns), bench=fill(bench, nb), blowout=np.clip(1 - share / share[:, :1], 0, 1), margins=MARGINS)


if __name__ == "__main__":
    fit()
    z = np.load(PATH)
    np.set_printoptions(precision=2, suppress=True, linewidth=200)
    print((z["durations"] * np.arange(41)).sum(1)); print(z["starters"]); print(z["bench"]); print(z["blowout"])
