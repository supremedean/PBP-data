"""Plays the rest of past games from the middle and compares with how they ended. The test behind live-sim.js.

    python -m sim.backtest.live --seasons 2024 2025 2026 [--weeks 1 2 ..] [--sims 1000] [--out folder]

Teams and players are read an hour before kickoff, as for a published run. The game is then picked up at the first snap after each of
MOMENTS with the real score, clock, ball, timeouts, box score so far and quarterback, and nothing later. nflverse's own win chance
with the spread (vegas_home_wp) at the same snap is the yardstick for the winner. The simple guess for the rest is the
pregame projection times the share of the game left.
"""
import argparse
import copy
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from ..engine.cast import SLOTS, box_score
from ..engine.game import Game
from ..ingest import nflverse
from ..ingest.store import Store
from ..project import Models
from ..timeutil import pregame
from .players import crps

MOMENTS = {"end of Q1": 2700, "halftime": 1800, "end of Q3": 900, "4:00 left": 240}   # seconds left in the game
STATS = ["pass_att", "completions", "pass_yards", "pass_td", "interceptions", "targets", "receptions", "rec_yards", "rec_td", "carries", "rush_yards", "rush_td"]
c = pl.col
SNAPS = ["run", "pass", "punt", "field_goal", "qb_kneel", "qb_spike"]


def states(raw, left):
    """One row per game: the state before the first snap or kickoff with at most `left` seconds to play. Games in overtime by then are left out."""
    throw = c("passer_player_id").is_not_null() & (c("two_point_attempt").fill_null(0) == 0)
    last = lambda team: pl.when(throw & (c("posteam") == c(team))).then("passer_player_id").forward_fill().shift(1).over("game_id")
    d = raw.with_columns(home_qb=last("home_team"), away_qb=last("away_team"), at_home=c("posteam") == c("home_team"), kick=c("play_type") == "kickoff")
    receives = d.filter(c("kick") & (c("qtr") == 1)).group_by("game_id", maintain_order=True).agg(second_half=c("at_home").first().cast(pl.Int64))
    d = d.filter((c("kick") | (c("down").is_not_null() & c("yardline_100").is_not_null() & c("play_type").is_in([*SNAPS, "no_play"]))) & (c("qtr") <= 4) & (c("game_seconds_remaining") <= left) & c("posteam_score").is_not_null())
    d = d.group_by("game_id", maintain_order=True).first().join(receives, on="game_id")
    own, other = c("posteam_score"), c("defteam_score")
    return d.select("game_id", "n", "home_qb", "away_qb", "vegas_home_wp", "second_half", left=c("game_seconds_remaining"), clock=c("half_seconds_remaining"), qtr=pl.when(c("half_seconds_remaining") <= 900).then(c("qtr") + c("qtr") % 2).otherwise("qtr"),
                    off=(~c("at_home")).cast(pl.Int64), home=pl.when("at_home").then(own).otherwise(other), away=pl.when("at_home").then(other).otherwise(own), home_timeouts="home_timeouts_remaining", away_timeouts="away_timeouts_remaining",
                    kick=c("kick").cast(pl.Int64), down=c("down").fill_null(0), togo=pl.min_horizontal("ydstogo", pl.max_horizontal("yardline_100", 1)), yl=c("yardline_100").fill_null(0), home_score="home_score", away_score="away_score")


def split_stats(raw, at):
    """Every player's numbers before and after each game's moment: {(game, after, player): {stat: value}}."""
    d = raw.join(at.select("game_id", cut="n"), on="game_id").filter((c("two_point_attempt").fill_null(0) == 0) & (c("play_type") != "no_play")).with_columns(after=c("n") >= c("cut"))
    yards, caught, scored = c("yards_gained").fill_null(0), c("complete_pass").fill_null(0), (c("touchdown").fill_null(0) == 1) & (c("td_team") == c("posteam"))
    group = lambda who, throws, **k: d.filter(c(who).is_not_null() & (~pl.lit(throws) | (c("sack").fill_null(0) == 0))).group_by("game_id", "after", id=c(who)).agg(**k)
    parts = [group("passer_player_id", True, pass_att=pl.len(), completions=caught.sum(), pass_yards=(yards * caught).sum(), pass_td=((caught == 1) & scored).sum(), interceptions=c("interception").fill_null(0).sum()),
             group("receiver_player_id", True, targets=pl.len(), receptions=caught.sum(), rec_yards=(yards * caught).sum(), rec_td=((caught == 1) & scored).sum()),
             group("rusher_player_id", False, carries=pl.len(), rush_yards=yards.sum(), rush_td=scored.sum())]
    out = {}
    for part in parts:
        for r in part.iter_rows(named=True):
            out.setdefault((r["game_id"], r["after"], r["id"]), {}).update({k: v for k, v in r.items() if k in STATS})
    return out


def week(job):
    season, number, sims = job
    store = Store()
    raw = nflverse.read("pbp", season).filter((c("week") == number) & (c("season_type") == "REG")).with_row_index("n")
    games = store.table("schedule").filter((c("season") == season) & (c("week") == number) & (c("game_type") == "REG")).join(raw.select("game_id").unique(), on="game_id", how="semi").sort("kickoff", "game_id").to_dicts()
    models, seed, results, players = Models(store.view(games[0]["kickoff"] - timedelta(seconds=1)), season), season * 1000 + number, [], []
    guess = lambda x, now, f: now + x.mean() * f + (x - x.mean()) * f ** .5
    miss = lambda x, y: float(crps(x[None].astype(float), np.array([float(y)]))[0])
    for kick in sorted({g["kickoff"] for g in games}):
        here = [g for g in games if g["kickoff"] == kick]
        s, n = models.prepare(store.view(pregame(kick)), here, sims, seed), len(here)
        full = Game(models.league, sims * n, seed, shifts=s.shifts, cast=s.cast)
        before, score = box_score(full, full.play()), full.score.reshape(2, n, sims).astype(float)
        for name, left in MOMENTS.items():
            at = states(raw, left)
            row, seen = {r["game_id"]: r for r in at.iter_rows(named=True)}, split_stats(raw, at)
            rows = [row.get(g["game_id"]) for g in here]
            if None in rows:
                continue
            cast = copy.deepcopy(s.cast)
            stats = np.zeros((2, len(STATS), 2, SLOTS, n))          # before and after
            for g, r in enumerate(rows):
                slot = [{p["gsis_id"]: j for j, p in enumerate(cast.players[g][side])} for side in (0, 1)]
                for (game, after, who), v in seen.items():
                    side = next((x for x in (0, 1) if who in slot[x]), None) if game == r["game_id"] else None
                    if side is not None:
                        stats[int(after), :, side, slot[side][who], g] = [v.get(k, 0) for k in STATS]
                cast.resume(g, 3600 - r["left"], [slot[0].get(r["home_qb"]), slot[1].get(r["away_qb"])], {k: stats[0, STATS.index(k), :, :, g] for k in ("targets", "carries")})
            col = lambda k: np.repeat([int(r[k]) for r in rows], sims)
            start = {k: col(k) for k in ("qtr", "clock", "off", "second_half", "down", "togo", "yl", "kick")} | {"score": np.stack([col("home"), col("away")]), "timeouts": np.stack([col("home_timeouts"), col("away_timeouts")])}
            game = Game(models.league, sims * n, seed, shifts=s.shifts, cast=cast, start=start)
            box, final = box_score(game, game.play()), game.score.reshape(2, n, sims).astype(float)
            for g, r in enumerate(rows):
                f, x, pre = r["left"] / 3600, final[:, g], score[:, g]
                m, t, rm, rt = x[0] - x[1], x.sum(0), r["home_score"] - r["away_score"], r["home_score"] + r["away_score"]
                results.append({"game_id": r["game_id"], "season": season, "moment": name, "win": (m > 0).mean() + (m == 0).mean() / 2, "nflverse": r["vegas_home_wp"], "won": (np.sign(rm) + 1) / 2,
                                "margin": miss(m, rm), "margin_simple": miss(guess(pre[0] - pre[1], r["home"] - r["away"], f), rm), "total": miss(t, rt), "total_simple": miss(guess(pre.sum(0), r["home"] + r["away"], f), rt),
                                "margin_inside": bool(np.quantile(m, .1) <= rm <= np.quantile(m, .9)), "total_inside": bool(np.quantile(t, .1) <= rt <= np.quantile(t, .9))})
                part = slice(g * sims, (g + 1) * sims)
                for side in (0, 1):
                    for j, p in enumerate(cast.players[g][side]):
                        for k, stat in enumerate(STATS):
                            usual, more, (now, rest) = before[stat][side, j, part].astype(float), box[stat][side, j, part], stats[:, k, side, j, g]
                            if now or usual.mean() >= (.1 if stat.endswith("td") or stat == "interceptions" else .5):
                                simple = guess(usual, 0, f)
                                players.append({"game_id": r["game_id"], "season": season, "moment": name, "id": p["gsis_id"], "stat": stat, "now": now, "rest": rest, "sim": more.mean(), "crps": miss(more, rest), "crps_simple": miss(simple if "yards" in stat else np.maximum(simple, 0), rest)})
    return pl.DataFrame(results), pl.DataFrame(players)


def gap(d, a, b):
    """Average of a minus b, with its standard error when a game counts as one piece of evidence."""
    e = d.group_by("game_id").agg(s=(c(a) - c(b)).sum(), n=pl.len())
    mean = e["s"].sum() / e["n"].sum()
    return mean, ((e["s"] - mean * e["n"]) ** 2).sum() ** .5 / e["n"].sum()


def report(games, players):
    g = games.with_columns(ours=(c("win") - c("won")) ** 2, theirs=(c("nflverse") - c("won")) ** 2)
    for name in [*MOMENTS, "all"]:
        x = g if name == "all" else g.filter(c("moment") == name)
        print(f"{name}, {len(x)} moments. Winner, Brier: {x['ours'].mean():.4f}, nflverse {x['theirs'].mean():.4f}, gap {'%+.4f (%.4f)' % gap(x, 'ours', 'theirs')}. Margin CRPS {x['margin'].mean():.2f}, simple {x['margin_simple'].mean():.2f}. "
              f"Total {x['total'].mean():.2f}, simple {x['total_simple'].mean():.2f}. Inside the 80% range: margin {x['margin_inside'].mean():.1%}, total {x['total_inside'].mean():.1%}")
    print(g.group_by(tenth=(c("win") * 10).floor().clip(0, 9)).agg(pl.len(), c("win").mean(), c("won").mean(), c("nflverse").mean()).sort("tenth"))
    for stat in STATS:
        x = players.filter(c("stat") == stat)
        print(f"{stat}: {len(x)} players, rest of the game {x['rest'].mean():.2f} real, {x['sim'].mean():.2f} simulated. CRPS {x['crps'].mean():.3f}, simple {x['crps_simple'].mean():.3f}, gap {'%+.3f (%.3f)' % gap(x, 'crps', 'crps_simple')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", type=int, nargs="+", required=True)
    ap.add_argument("--weeks", type=int, nargs="+", default=list(range(1, 19)))
    ap.add_argument("--sims", type=int, default=1000)
    ap.add_argument("--out", default="sim/cache/backtest")
    a = ap.parse_args()
    done = set(Store().table("plays").select("season", "week").unique().iter_rows())
    with get_context("spawn").Pool(4) as pool:
        out = list(pool.imap_unordered(week, [(s, w, a.sims) for s in a.seasons for w in a.weeks if (s, w) in done]))
    games, players = (pl.concat(x, how="vertical_relaxed") for x in zip(*out))
    Path(a.out).mkdir(parents=True, exist_ok=True)
    games.write_parquet(Path(a.out) / "live_games.parquet"), players.write_parquet(Path(a.out) / "live_players.parquet")
    pl.Config.set_tbl_rows(12)
    report(games, players)
