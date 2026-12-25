"""Measures what weather, venue, travel and rest do to each step of a play, and keeps only what holds up.

    python -m sim.ingest.build --weather-from 2020   # first: the fit needs two more seasons of weather than the default
    python -m sim.backtest.conditions --prepare   # once: downloads seasons from 2011, then about a minute
    python -m sim.backtest.conditions             # fit, select, check
    python -m sim.backtest.conditions --write     # the same, and save sim/params/conditions.json
    python -m sim.backtest.conditions --engine    # full simulations with and without conditions

Effects are fitted on 2014 to 2023 against the weather written down at the stadium, on top of what each week's team effects
already expected. They are then checked on 2024 to 2026 using only the forecast from the day before. A step that gains nothing
there is dropped, so those seasons take part in the choice and are not a clean test of what is kept.
"""
import argparse
import csv
import json
import re
from datetime import datetime, timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from ..engine.game import Game
from ..ingest import build, nflverse, weather
from ..ingest.gamebook import observed
from ..ingest.store import AS_OF, ROOT, Store
from ..models import conditions as cn
from ..models import league as lg
from ..models import situation as sit
from ..models.strength import CARRY, DEF_GAMES, HALF_LIFE, OFF_GAMES, TOTAL_SCALE
from ..models.teams import SETTINGS, Effects, leftovers
from ..project import Models
from ..timeutil import UTC, eastern_kickoff
from .games import STATS, real_stats, simulated_stats

FIRST = 2011
FIT, CHECK = tuple(range(2014, 2024)), (2024, 2025, 2026)
CACHE = ROOT.parent / "conditions"
BAR = 3.0  # z-score a term needs; about 200 are tried, so 2 would let several flukes in
KEYS = ["game_id", "posteam", "defteam"]


def plays(seasons):
    """Play-by-play in the store's format, including seasons the store does not hold."""
    games = nflverse.read("games").filter(pl.col("season") >= FIRST)
    kick = games.select("game_id", pl.Series("kickoff", [eastern_kickoff(a, b) for a, b in games.select("gameday", "gametime").iter_rows()], dtype=AS_OF))
    for s in seasons:
        if not nflverse.path("pbp", s).exists():
            nflverse.path("pbp", s).write_bytes(nflverse.get(nflverse.BASE + nflverse.SEASONAL["pbp"][0].format(s))[0])
    out = pl.concat([nflverse.read("pbp", s, build.PLAYS) for s in seasons], how="vertical_relaxed").join(kick, on="game_id")
    return build.stamp(out, pl.col("kickoff") + build.LAG["plays"])


def kicking(d, p):
    """The same kind of leftovers for steps that have no team effect."""
    s = lg.label(d)
    sub, out = lg.subsets(s), []

    def add(name, x, r, w):
        out.append(x.select(KEYS).with_columns(pl.lit(name).alias("model"), pl.Series("r", np.asarray(r, float)), pl.Series("w", np.broadcast_to(np.asarray(w, float), len(x)).copy())))

    def yes_no(name, x, chance, hit):
        add(name, x, hit.cast(pl.Float64).fill_null(0).to_numpy() - chance, chance * (1 - chance))

    snap = sub["snap"]
    kick = snap.filter((pl.col("play_type") == "field_goal") & (pl.col("yl") <= 52))
    yes_no("make", kick, p.make.predict(lg.kick_code(kick["yl"])), kick["field_goal_result"] == "made")
    extra = s.filter(pl.col("play_type") == "extra_point")
    yes_no("extra_point", extra, np.full(len(extra), p.extra_point[0]), extra["extra_point_result"] == "good")
    fourth = sub["fourth"].filter(pl.col("yl").is_between(15, 42))
    cell = sit.fourth(*lg.arrays(fourth, "qtr", "clock", "diff", "togo", "yl"))
    yes_no("try_kick", fourth, np.clip(p.fourth_field_goal[cell], 0.001, 0.999), fourth["play_type"] == "field_goal")
    punt = snap.filter((pl.col("play_type") == "punt") & pl.col("next_yl").is_not_null() & (pl.col("dt") >= 0) & (pl.col("yl") >= 50) & ~pl.col("kept"))
    where, start = lg.spot(punt["yl"]), p.punt_start
    pools = [np.sort(p.punt_events[start[c]:start[c + 1], 0]) for c in range(20)]
    place = np.array([(np.searchsorted(pools[c], v, "left") + np.searchsorted(pools[c], v, "right")) / (2 * max(len(pools[c]), 1)) for c, v in zip(where, punt["next_yl"].to_numpy())])
    add("punt", punt, 2 * place - 1, 1 / 3)  # positive: the other team starts farther from scoring
    kind = np.select([(sub["called"]["sack"] == 1).to_numpy(), (sub["called"]["qb_scramble"] == 1).to_numpy(), (sub["called"]["complete_pass"] == 1).to_numpy(), (sub["called"]["pass"] == 0).to_numpy()], [2, 3, 1, 0], -1)
    held = sub["called"].filter(pl.Series(kind >= 0))
    yes_no("fumble", held, p.fumble[kind[kind >= 0]], held["fumble_lost"])
    yes_no("no_target", sub["thrown"], p.no_target.predict(*lg.drop_keys(sub["thrown"])), sub["thrown"]["no_target"])
    return pl.concat(out).group_by(*KEYS, "model").agg(pl.col("r", "w").sum()).sort("game_id", "posteam", "model")


def prepare(season):
    """Leftovers against a league model fitted before the season started, and the weather at each game."""
    d, at = plays(range(season - 3, season + 1)), datetime(season, 9, 1, tzinfo=UTC)
    league = lg.League(lg.fit(d.filter(pl.col("as_of") <= at), at))
    leftovers(d.filter(pl.col("season") > season - 3), league).write_parquet(CACHE / f"team_{season}.parquet")
    kicking(d.filter(pl.col("season") == season), league).write_parquet(CACHE / f"kick_{season}.parquet")
    raw = nflverse.read("pbp", season, ["game_id", "weather"])
    observed(raw).write_parquet(CACHE / f"weather_{season}.parquet")



def history():
    """Every game since 2011 with its kickoff, observed weather and closing line."""
    g = nflverse.read("games").filter((pl.col("season") >= FIRST) & pl.col("home_score").is_not_null())
    g = g.with_columns(pl.Series("kickoff", [eastern_kickoff(a, b) for a, b in g.select("gameday", "gametime").iter_rows()], dtype=AS_OF))
    seen = pl.concat([observed(nflverse.read("pbp", s, ["game_id", "weather"])) for s in range(FIRST, CHECK[-1] + 1)])
    return g.join(seen, on="game_id", how="left").with_columns(pl.max_horizontal("rain", "snow").alias("wet"), pl.col("roof").is_in(["outdoors", "open"]).cast(pl.Float64).alias("outdoors")).sort("kickoff", "game_id")


def design(games, calibration=None, predicted=None):
    """One row per game and offense with every candidate term. With `predicted`, weather is what the forecast implied."""
    places = weather.stadiums()
    with open(Path(__file__).with_name("old_stadiums.csv"), encoding="utf-8") as f:
        places |= {r["stadium_id"]: r for r in csv.DictReader(f)}
    usual = games.filter((pl.col("location") == "Home") & (pl.col("game_type") == "REG")).group_by("season", "home_team").agg(pl.col("stadium_id").mode())
    base, rows = {(s, t): places[sorted(m)[0]] for s, t, m in usual.iter_rows()}, []
    known = games.filter(pl.col("outdoors") == 1)
    fill = {c: known[c].mean() for c in ("temp_f", "wind_mph", "wet")}
    for g in games.iter_rows(named=True):
        w = [fill[c] if g[c] is None else g[c] for c in fill]
        if predicted is not None and g["outdoors"]:
            if g["game_id"] not in predicted:
                continue
            temp, wind, _, wet = cn.expected(calibration[str(g["season"])], predicted[g["game_id"]])
            w = [temp, wind, wet]
        terms = {k: np.full(2, v) for k, v in cn.weather_terms(g["outdoors"], *w).items()}
        terms |= cn.side_terms(places[g["stadium_id"]], base[g["season"], g["home_team"]], base[g["season"], g["away_team"]], g["kickoff"], g["home_rest"], g["away_rest"], g["location"] == "Neutral")
        rows += [{"game_id": g["game_id"], "season": g["season"], "posteam": g[f"{s}_team"], **{k: float(v[i]) for k, v in terms.items()}} for i, s in enumerate(("home", "away"))]
    return pl.DataFrame(rows)


def calibrate(games, stored):
    """How stadium readings follow from a forecast. Each season's settings come from earlier seasons only.

    Day-before forecasts start in 2024, so through 2024 this uses the near-observed series of the seasons before.
    """
    x = stored.join(games.filter(pl.col("outdoors") == 1).select("game_id", "season", "temp_f", "wind_mph", "wet"), on="game_id")
    if not len(x.filter((pl.col("season") == 2020) & (pl.col("kind") == "stitched"))):
        raise SystemExit("No 2020 weather in the store. Run: python -m sim.ingest.build --weather-from 2020")
    out = {}
    for season in range(2021, CHECK[-1] + 2):
        kind = "stitched" if season <= weather.FIRST_DAY_AHEAD else "day_ahead"
        d = x.filter((pl.col("season") < season) & (pl.col("kind") == kind))
        line = {}
        for name, a, b in (("temp", pl.col("temp_c") * 1.8 + 32, "temp_f"), ("wind", pl.col("wind_kmh") / 1.609, "wind_mph")):
            u, v = (c.to_numpy() for c in d.select(a.alias("u"), pl.col(b).alias("v")).drop_nulls())
            slope, start = np.polyfit(u, v, 1)
            miss = np.abs(v - start - slope * u) * np.sqrt(np.pi / 2)
            # Windy forecasts miss by more, so the spread grows with the forecast.
            spread = [miss.mean()] if name == "temp" else np.polyfit(start + slope * u, miss, 1)[::-1]
            line[name] = [round(float(i), 3) for i in (start, slope, *spread)]
        u, v = (c.to_numpy() for c in d.select(pl.col("precip_mm").log1p(), "wet").drop_nulls())
        a, beta = np.c_[np.ones(len(u)), u], np.zeros(2)
        for _ in range(30):
            p = 1 / (1 + np.exp(-a @ beta))
            beta += np.linalg.solve((a * (p * (1 - p))[:, None]).T @ a + 0.1 * np.eye(2), a.T @ (v - p) - 0.1 * beta)
        out[str(season)] = {**line, "wet": [round(float(i), 3) for i in beta]}
    return out


def climate(games, until=2020):
    """Usual temperature, wind and chance of rain or snow by stadium and month, for games without a forecast yet."""
    d = games.filter((pl.col("season") <= until) & (pl.col("outdoors") == 1)).with_columns(pl.col("kickoff").dt.month().alias("month"))
    stats = [f(c).alias(f"{c}{n}") for c in ("temp_f", "wind_mph") for n, f in (("", lambda c: pl.col(c).mean()), ("_sd", lambda c: pl.col(c).std()))] + [pl.col("wet").mean()]
    pick = lambda r: [round(r[k], 3) for k in ("temp_f", "temp_f_sd", "wind_mph", "wind_mph_sd", "wet")]
    out = {"all": {str(r["month"]): pick(r) for r in d.group_by("month").agg(stats).sort("month").iter_rows(named=True) if r["month"] != 8}}
    for r in d.group_by("stadium_id", "month").agg(pl.len(), *stats).filter(pl.col("len") >= 8).sort("stadium_id", "month").iter_rows(named=True):
        out.setdefault(r["stadium_id"], {})[str(r["month"])] = pick(r)
    return out


def surplus(season, effects=None, terms=None, center=None):
    """What is left of each step after that week's team effects. With `effects`, past games are first cleared of their weather."""
    rows = pl.read_parquet(CACHE / f"team_{season}.parquet")
    adjust = lambda name, x: np.zeros(len(x)) if not effects or name not in effects else x.select("game_id", "posteam").join(terms, on=["game_id", "posteam"], how="left", maintain_order="left").select(
        pl.sum_horizontal([b * (pl.col(t) - center[str(season)][t]) for t, b in effects[name].items()]).fill_null(0)).to_series().to_numpy()
    now, week, out = (rows["season"] == season).to_numpy(), rows["week"].to_numpy(), []
    for name, s in json.loads(SETTINGS.read_text()).items():
        r, w = rows[f"r_{name}"].to_numpy(), rows[f"w_{name}"].to_numpy()
        e, z = Effects(rows.with_columns(pl.Series(f"r_{name}", r - w * adjust(name, rows)))), np.zeros(len(rows))
        for n in np.unique(week[now]):
            m = now & (week == n)
            off, dfn, home, drift = e.fit(name, e.when[m].min() - 0.01, season, s["half_life"], s["carry"], s["off"], s["def"])
            z[m] = drift + off[e.off[m]] + dfn[e.dfn[m]] + home * e.home[m]
        out.append(rows.filter(pl.Series(now)).select(*KEYS, "season", pl.lit(name).alias("model"), pl.Series("r", (r - w * z)[now]), pl.Series("w", w[now])))
    out.append(pl.read_parquet(CACHE / f"kick_{season}.parquet").select(*KEYS, pl.lit(season, pl.Int32).alias("season"), "model", "r", "w"))
    return pl.concat(out, how="vertical_relaxed")


def totals(games):
    """Real total less what the points ratings expected, as one more thing for conditions to explain."""
    side = lambda a, b, y: games.select("game_id", "season", "week", "kickoff", "home_team", pl.col(a).alias("posteam"), pl.col(b).alias("defteam"), pl.col(y).cast(pl.Float64).alias("points"), "total_line")
    rows, out = pl.concat([side("home_team", "away_team", "home_score"), side("away_team", "home_team", "away_score")]).sort("kickoff", "game_id", "posteam"), []
    for season in FIT + CHECK:
        d = rows.filter(pl.col("season").is_between(season - 3, season))
        mean = d["points"].mean()
        e = Effects(d.with_columns((pl.col("points") - mean).alias("r_points"), pl.lit(1.0).alias("w_points")))
        now, week, guess = (d["season"] == season).to_numpy(), d["week"].to_numpy(), np.zeros(len(d))
        for n in np.unique(week[now]):
            m = now & (week == n)
            off, dfn, _, drift = e.fit("points", e.when[m].min() - 0.01, season, HALF_LIFE, CARRY, OFF_GAMES, DEF_GAMES)
            guess[m] = mean + drift + TOTAL_SCALE * (off[e.off[m]] + dfn[e.dfn[m]])
        out.append(d.with_columns(pl.Series("rated", guess)).filter(pl.Series(now)))
    g = pl.concat(out).group_by("game_id", "season", maintain_order=True).agg(pl.col("points", "rated").sum(), pl.col("posteam").first(), pl.col("defteam").first(), pl.col("total_line").first())
    return g.with_columns((pl.col("points") - pl.col("rated")).alias("r"), pl.lit(1.0).alias("w"), pl.lit("total").alias("model"))


def fit(x, terms):
    """Effect of each term and its z-score, with a free level per season and errors grouped by game."""
    game, season = (np.unique(x[c], return_inverse=True)[1] for c in ("game_id", "season"))
    a, r, w = np.c_[x.select(terms).to_numpy(), np.eye(season.max() + 1)[season]], x["r"].to_numpy(), x["w"].to_numpy()
    inverse = np.linalg.inv((a * w[:, None]).T @ a + 1e-3 * np.eye(a.shape[1]))
    beta = inverse @ (a.T @ r)
    score = np.zeros((game.max() + 1, a.shape[1]))
    np.add.at(score, game, (r - w * (a @ beta))[:, None] * a)
    k = len(terms)
    return beta[:k], beta[:k] / np.sqrt(np.diag(inverse @ (score.T @ score) @ inverse))[:k]


def select(x, bar=BAR):
    """Drops the weakest term until every one left clears the bar."""
    keep = cn.WEATHER + cn.BOTH + ([] if x["model"][0] == "total" else cn.EDGE)
    while keep:
        beta, z = fit(x, keep)
        weakest = np.abs(z).argmin()
        if abs(z[weakest]) >= bar:
            return dict(zip(keep, beta)), dict(zip(keep, z))
        keep.pop(weakest)
    return {}, {}


def gain(x, effects, center):
    """Log-likelihood gained per game over having no conditions, one number per game."""
    s = x["season"].to_numpy()
    z = sum(b * (x[t].to_numpy() - np.array([center[str(i)][t] for i in s])) for t, b in effects.items())
    return x.select("game_id", pl.Series("g", x["r"].to_numpy() * z - 0.5 * x["w"].to_numpy() * z * z)).group_by("game_id").agg(pl.col("g").sum())["g"].to_numpy()


def held_out(x, terms, center):
    """The same gain on each fitting season, using effects fitted on the others."""
    return np.concatenate([gain(x.filter(pl.col("season") == s), dict(zip(terms, fit(x.filter(pl.col("season") != s), terms)[0])), center) for s in FIT])


def main(write):
    games, stored = history(), Store().table("weather")
    seen, calibration = design(games), calibrate(games, stored)
    center = {str(s): {t: round(seen.filter(pl.col("season").is_between(s - 3, s - 1))[t].mean(), 4) for t in cn.WEATHER + cn.BOTH + cn.EDGE} for s in range(FIT[0], CHECK[-1] + 2)}
    ahead = {r["game_id"]: r for r in stored.filter(pl.col("kind") == "day_ahead").iter_rows(named=True)}
    before = design(games.filter(pl.col("season").is_in(CHECK)), calibration, ahead)
    left = pl.concat([surplus(s) for s in FIT + CHECK])
    total = totals(games)
    left = pl.concat([left, total.select(left.columns)], how="vertical_relaxed")
    on = ["game_id", "posteam", "season"]
    old, new, clear = (left.filter(pl.col("season").is_in(p)).join(t.with_columns(pl.col("season").cast(pl.Int32)), on=on) for p, t in ((FIT, seen), (CHECK, before), (CHECK, seen)))
    z = lambda g: g.sum() / (g.std() * len(g) ** 0.5 + 1e-9)
    kept = {}
    print("step          held-out gain (z)   roof only   2024 on, day-before forecast (z)   roof only   with real weather   effects")
    for name in left["model"].unique(maintain_order=True):
        a, b, c = (t.filter(pl.col("model") == name) for t in (old, new, clear))
        effects, score = select(a)
        if not effects:
            print(f"{name:12}  nothing clears the bar")
            continue
        scale = a["r"].var() if name == "total" else 1  # points are not on the logit scale
        rival = dict(zip(["outdoors"], fit(a, ["outdoors"])[0]))
        ours, check = held_out(a, list(effects), center) / scale, gain(b, effects, center) / scale
        won = ours.sum() > 0 and check.sum() > 0
        print(f"{name:12} {ours.sum():8.1f} ({z(ours):.1f}) {held_out(a, ['outdoors'], center).sum() / scale:12.1f} {check.sum():15.1f} ({z(check):.1f}) {gain(b, rival, center).sum() / scale:22.1f} {gain(c, effects, center).sum() / scale:15.1f}      "
              + ", ".join(f"{t} {v:+.3f} (z {score[t]:+.1f})" for t, v in effects.items()) + ("" if won else "   DROPPED"))
        if won:
            kept[name] = {t: round(float(v), 4) for t, v in effects.items()}
    points = kept.pop("total", {})
    miss = total.filter(pl.col("season").is_in(CHECK)).join(before.select("game_id", "posteam", *points), on=["game_id", "posteam"])
    move = sum(b * (miss[t].to_numpy() - np.array([center[str(s)][t] for s in miss["season"]])) for t, b in points.items())
    real, rated, line = (miss[c].to_numpy() for c in ("points", "rated", "total_line"))
    print(f"game totals 2024 on, average miss: ratings {np.abs(real - rated).mean():.3f}, with conditions {np.abs(real - rated - move).mean():.3f}, closing line {np.abs(real - line).mean():.3f}, average move {move.mean():+.2f}")
    cleared = pl.concat([surplus(s, kept, seen, center) for s in CHECK]).filter(pl.col("model").is_in(list(kept)))
    raw = left.filter(pl.col("season").is_in(CHECK))
    for name in [k for k in json.loads(SETTINGS.read_text()) if k in kept]:
        g = [gain(d.filter(pl.col("model") == name).join(before.with_columns(pl.col("season").cast(pl.Int32)), on=on), kept[name], center) for d in (raw, cleared)]
        r2 = [(d.filter(pl.col("model") == name)["r"].to_numpy() ** 2 / np.maximum(d.filter(pl.col("model") == name)["w"].to_numpy(), 1e-9)).sum() for d in (raw, cleared)]
        print(f"  clearing past weather out of team effects, {name}: change in fit {(r2[0] - r2[1]) / 2 - g[0].sum() + g[1].sum():+.1f}")
    if write:
        note = {"fitted_on": [FIT[0], FIT[-1]], "checked_on": [CHECK[0], CHECK[-1]], "bar": BAR}
        text = json.dumps({"note": note, "effects": kept, "total": points, "forecast": calibration, "center": {s: c for s, c in center.items() if int(s) >= 2021}, "climate": climate(games)}, indent=1)
        cn.PATH.write_text(re.sub(r"\[\s+([^\[\]]*?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m[1]) + "]", text) + "\n")


def week(job):
    """Simulates one past week with and without conditions, from what was public before each game."""
    season, number, sims = job
    store, model = Store(), cn.Model()
    games = store.table("schedule").filter((pl.col("season") == season) & (pl.col("week") == number) & (pl.col("game_type") == "REG")).sort("kickoff", "game_id").to_dicts()
    view = store.view(games[0]["kickoff"] - timedelta(seconds=1))
    models = Models(view, season)
    pairs = [(g["home_team"], g["away_team"], g["location"] == "Neutral") for g in games]
    shifts, _ = models.shifts(pairs, seed=season * 100 + number)
    # Weather is read a minute before each kickoff, team strength at the start of the week.
    extra = [model.project(store.view(g["kickoff"] - timedelta(minutes=1)), g, sims, number) for g in games]
    base = {k: np.repeat(np.stack([s[k] for s in shifts], 1), sims, 1) for k in shifts[0]}
    more = {k: base.get(k, 0) + np.concatenate([e.shifts[k] for e in extra], 1) for k in extra[0].shifts}
    out = {}
    for name, s in (("plain", base), ("conditions", base | more)):
        g = Game(models.league, sims * len(games), season * 1000 + number, shifts=s)
        out[name] = simulated_stats(g.play(), sims, len(games)) | {"points": g.score.reshape(2, len(games), sims).mean(2).T}
    plays = store.table("plays").filter((pl.col("season") == season) & (pl.col("week") == number))
    real = {(r["game_id"], r["team"]): r for r in real_stats(plays).iter_rows(named=True)}
    final = {r["game_id"]: (r["home_score"], r["away_score"]) for r in store.table("results").iter_rows(named=True)}
    return [{"game_id": g["game_id"], "stat": s, "move": extra[j].total, "real": float(final[g["game_id"]][i] if s == "points" else real[g["game_id"], g[f"{side}_team"]][s]), **{n: float(out[n][s][j, i]) for n in out}}
            for j, g in enumerate(games) if g["game_id"] in final and (g["game_id"], g["home_team"]) in real for i, side in enumerate(("home", "away")) for s in [*STATS, "points"]]


def engine(sims):
    """Team box scores in the full engine, 2024 on: average miss with and without conditions."""
    done = Store().table("schedule").join(Store().table("results"), on="game_id", how="semi").filter(pl.col("season").is_in(CHECK) & (pl.col("game_type") == "REG"))
    with get_context("spawn").Pool(4) as pool:
        d = pl.DataFrame([r for rows in pool.imap_unordered(week, [(s, w, sims) for s, w in sorted(done.select("season", "week").unique().iter_rows())]) for r in rows]).sort("game_id", "stat")
    d.write_parquet(CACHE / "engine.parquet")
    print("                 all games: real, plain, conditions, RMSE plain, conditions (z) | games the weather lowers by 1.5 points or more")
    for stat in [*STATS, "points"]:
        text = ""
        for part in (d, d.filter(pl.col("move") <= -1.5)):
            x = part.filter(pl.col("stat") == stat)
            real, a, b = (x[c].to_numpy() for c in ("real", "plain", "conditions"))
            better = x.select("game_id", pl.Series("g", (a - real) ** 2 - (b - real) ** 2)).group_by("game_id").agg(pl.col("g").sum())["g"].to_numpy()
            text += f"  {real.mean():7.2f} {a.mean():7.2f} {b.mean():7.2f}  {((a - real) ** 2).mean() ** 0.5:7.3f} {((b - real) ** 2).mean() ** 0.5:7.3f} ({better.mean() / better.std() * len(better) ** 0.5:+.1f}, {len(better)} games) |"
        print(f"{stat:12}{text}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--engine", action="store_true", help="compare full simulations with and without conditions, 2024 on")
    ap.add_argument("--sims", type=int, default=1000)
    args = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    if args.prepare:
        with get_context("spawn").Pool(4) as pool:
            pool.map(prepare, FIT + CHECK, chunksize=1)
    elif args.engine:
        engine(args.sims)
    else:
        main(args.write)
