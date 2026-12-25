"""Grades player projections against DraftKings lines, made-up lines and another model.

    python -m sim.backtest.props --old                       the current props-model.js on this season's lines
    python -m sim.backtest.props new.parquet --against old   a projection file next to props-model.js on the same props

A projection file has one row per game, player and stat: game_id, gsis_id, stat, as_of, p_play, low, probs. probs[i] is
the chance of low + i if the player takes an offensive snap. Stat codes are those of sim.snapshot plus TD.

Players who never took the field are void. A player who took a snap and recorded nothing counts as zero. Pushes are left
out of anything about P(over).
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
import polars as pl

from ..calibrate import distribution as ds
from ..ingest import nflverse
from ..ingest.ids import IdMap
from ..ingest.store import Store
from ..timeutil import pregame
from .scoring import brier, buckets, gap, log_loss

REPO = Path(__file__).resolve().parents[2]
SCHEMA = {"game_id": pl.String, "gsis_id": pl.String, "stat": pl.String, "as_of": pl.Datetime("us", "UTC"), "p_play": pl.Float64, "low": pl.Int32, "probs": pl.List(pl.Float32)}
c = pl.col
ACTUAL = {
    "PASSY": c("passing_yards"), "CMP": c("completions"), "ATT": c("attempts"), "PASSTD": c("passing_tds"), "INT": c("passing_interceptions"),
    "RUSHY": c("rushing_yards"), "RUSH": c("carries"), "RECY": c("receiving_yards"), "REC": c("receptions"),
    "RUSHRECY": c("rushing_yards") + c("receiving_yards"), "PASSRUSHY": c("passing_yards") + c("rushing_yards"), "TD": c("rushing_tds") + c("receiving_tds"),
    "FGM": c("fg_made"), "XPM": c("pat_made"), "KPTS": 3 * c("fg_made") + c("pat_made"),
}
LONGEST = {"LONGPASS": ("passer_player_id", c("complete_pass") == 1), "LONGREC": ("receiver_player_id", c("complete_pass") == 1), "LONGRUSH": ("rusher_player_id", c("play_type").is_in(["run", "qb_kneel"]))}
KICKING = ("FGM", "XPM", "KPTS")
# Averages below which nobody would post a line; the same floors as props-model.js.
FLOOR = {"PASSY": 100.0, "CMP": 10.0, "ATT": 15.0, "PASSTD": 0.7, "RUSHY": 15.0, "RUSH": 4.0, "RECY": 12.0, "REC": 1.3}


def actuals(store, seasons):
    """What every player on the field did: game_id, gsis_id, stat, value, team, position."""
    snaps = store.table("snaps").filter(c("season").is_in(list(seasons))).select("game_id", "gsis_id", "team", "position", "kickoff", "season", "week", "offense_snaps", "st_snaps")
    stats = store.table("player_week").filter(c("season").is_in(list(seasons))).drop("team", "opp", "season", "week", "kickoff", "as_of")
    numbers = [n for n, t in stats.schema.items() if t.is_numeric()]
    d = snaps.join(stats, on=["game_id", "gsis_id"], how="left").with_columns(c(numbers).fill_null(0)).with_columns(**ACTUAL)
    plays = store.table("plays").filter(c("season").is_in(list(seasons)) & (c("two_point_attempt").fill_null(0) == 0) & (c("play_type") != "no_play"))
    for stat, (who, counted) in LONGEST.items():
        best = plays.filter(counted & c(who).is_not_null()).group_by("game_id", c(who).alias("gsis_id")).agg(c("yards_gained").max().cast(pl.Int32).alias(stat))
        d = d.join(best, on=["game_id", "gsis_id"], how="left").with_columns(c(stat).fill_null(0))
    d = d.unpivot([*ACTUAL, *LONGEST], index=["game_id", "gsis_id", "team", "position", "kickoff", "season", "week", "offense_snaps", "st_snaps"], variable_name="stat", value_name="value")
    kicking = c("stat").is_in(KICKING)
    return d.filter(pl.when(kicking).then(c("st_snaps") > 0).otherwise(c("offense_snaps") > 0)).drop("offense_snaps", "st_snaps")


def book_lines(store):
    """DraftKings' opening and last lines: game_id, gsis_id, stat, open, last."""
    games = store.table("schedule").select("game_id", c("espn"))
    lines = store.table("prop_lines").filter(c("kind").is_in(["open", "last"]) & c("gsis_id").is_not_null()).join(games, on="espn")
    return lines.group_by("game_id", "gsis_id", "stat").agg(c("line").filter(c("kind") == k).last().alias(k) for k in ("open", "last"))


def made_up_lines(store, seasons, last=10, need=4):
    """Lines for seasons without any: the median of the player's previous games, moved to a half so nothing can push.

    They use no model, so they favor none, but they are easier to beat than a bookmaker's.
    """
    past = actuals(store, range(min(seasons) - 1, max(seasons) + 1)).filter(c("stat").is_in(list(FLOOR))).sort("kickoff", "game_id")
    before = c("value").cast(pl.Float64).shift(1)
    who = ["gsis_id", "stat"]
    past = past.with_columns(before.rolling_median(last, min_samples=need).over(who).alias("mid"), before.rolling_mean(last, min_samples=need).over(who).alias("usual"))
    past = past.filter(c("season").is_in(list(seasons)) & (c("usual") >= c("stat").replace_strict(FLOOR)))
    line = c("mid").floor() + 0.5
    return past.select("game_id", "gsis_id", "stat", line.alias("open"), line.alias("last"))


def check(projections, store):
    """Refuses a file that is malformed or used anything after kickoff."""
    missing = set(SCHEMA) - set(projections.columns)
    if missing:
        raise ValueError(f"projection file has no {', '.join(sorted(missing))}")
    if projections.select("game_id", "gsis_id", "stat").is_duplicated().any():
        raise ValueError("more than one projection for the same game, player and stat")
    d = projections.join(store.table("schedule").select("game_id", "kickoff"), on="game_id", how="left")
    late = d.filter(c("kickoff").is_null() | c("as_of").is_null() | (c("as_of") >= c("kickoff")))
    if len(late):
        raise ValueError(f"{len(late)} projections are not from before kickoff, such as {late['game_id'][0]}")
    total = projections["probs"].list.sum()
    if ((total - 1).abs() > 1e-3).any():
        raise ValueError("some distributions do not add up to 1")
    return projections


def grade(projections, truth, lines):
    """One row per projection with a result. The columns about a line are empty where there is none."""
    d = projections.join(truth, on=["game_id", "gsis_id", "stat"], how="inner").join(lines, on=["game_id", "gsis_id", "stat"], how="left")
    out = []
    for low, probs, v, opened, last in d.select("low", "probs", "value", "open", "last").iter_rows():
        p = np.asarray(probs, float)
        p /= p.sum()
        out.append((ds.mean(low, p), ds.quantile(low, p, 0.5), ds.crps(low, p, v), ds.at_most(low, p, v - 1), ds.at_most(low, p, v),
                    None if last is None else ds.over(low, p, last), None if opened is None else ds.over(low, p, opened),
                    ds.quantile(low, p, 0.25) <= v <= ds.quantile(low, p, 0.75), ds.quantile(low, p, 0.1) <= v <= ds.quantile(low, p, 0.9)))
    names = {"mean": pl.Float64, "median": pl.Float64, "crps": pl.Float64, "below": pl.Float64, "through": pl.Float64, "p_last": pl.Float64, "p_open": pl.Float64, "plain50": pl.Boolean, "plain80": pl.Boolean}
    return pl.concat([d.drop("low", "probs"), pl.DataFrame(out, schema=names, orient="row")], how="horizontal").sort("kickoff", "game_id", "gsis_id", "stat")


def settled(rows, line="last"):
    """Props that had a line and did not push."""
    return rows.filter(c(line).is_not_null() & c(f"p_{line}").is_not_null() & (c("value") != c(line))).with_columns((c("value") > c(line)).alias("hit"))


def line_value(rows):
    """Of the props where the model leaned one way at the opening line, how many lines later moved toward it."""
    d = rows.filter(c("open").is_not_null() & c("last").is_not_null() & c("p_open").is_not_null() & (c("p_open") != 0.5))
    if not len(d):
        return None
    lean, move = np.sign(d["p_open"].to_numpy() - 0.5), (d["last"] - d["open"]).to_numpy()
    size = d.select((c("value") - c("median")).abs().mean().over("stat"))["value"].to_numpy()
    return {"n": len(d), "toward": int((lean * move > 0).sum()), "away": int((lean * move < 0).sum()), "move": float(np.mean(lean * move / np.maximum(size, 1e-9)))}


def summary(rows, line="last"):
    """Every score for one set of graded rows. Range coverage is on the props that have a line, so it covers players people bet on."""
    d = settled(rows, line)
    if not len(d):
        return None
    listed = rows.filter(c(line).is_not_null())
    p, hit, a, b = d[f"p_{line}"].to_numpy(), d["hit"].to_numpy(), listed["below"].to_numpy(), listed["through"].to_numpy()
    lean = np.abs(p - 0.5) >= 0.05
    return {"n": len(d), "brier": brier(p, hit), "log_loss": log_loss(p, hit), "over": float(hit.mean()), "forecast_over": float(p.mean()), "crps": listed["crps"].mean(),
            "miss": (listed["median"] - listed["value"]).abs().mean(), "line_miss": (listed[line] - listed["value"]).abs().mean(),
            "inside50": float(ds.inside(a, b, 0.25, 0.75).mean()), "inside80": float(ds.inside(a, b, 0.1, 0.9).mean()), "plain50": listed["plain50"].mean(), "plain80": listed["plain80"].mean(),
            "leans": int(lean.sum()), "leans_won": float(((p > 0.5) == hit)[lean].mean()) if lean.any() else None, "calibration": buckets(p, hit), "clv": line_value(rows)}


def compare(new, old, line="last"):
    """Both models on the props they share. Negative differences mean the new one is better."""
    key = ["game_id", "gsis_id", "stat"]
    j = settled(new, line).join(settled(old, line).select(*key, c(f"p_{line}").alias("p_other"), c("crps").alias("crps_other")), on=key)
    if not len(j):
        return None
    hit, games = j["hit"].to_numpy(), j["game_id"].to_numpy()
    mine, other = j[f"p_{line}"].to_numpy(), j["p_other"].to_numpy()
    d, z = gap((mine - hit) ** 2 - (other - hit) ** 2, games)
    dc, zc = gap((j["crps"] - j["crps_other"]).to_numpy(), games)
    return {"n": len(j), "brier": brier(mine, hit), "brier_other": brier(other, hit), "difference": d, "z": z, "crps": j["crps"].mean(), "crps_other": j["crps_other"].mean(), "crps_z": zc}


def walk(rows, projections, change):
    """Changes each week's distributions using only results public before the week began. change(past) returns a function of one row."""
    weeks = rows.group_by("season", "week").agg(c("kickoff").min()).sort("kickoff")
    keyed = projections.join(rows.select("game_id", "gsis_id", "stat", "season", "week", "open", "last"), on=["game_id", "gsis_id", "stat"], how="inner")
    out = []
    for season, week, start in weeks.iter_rows():
        # Results count as public 12 hours after kickoff, as in the store.
        bend = change(rows.filter(c("kickoff") + pl.duration(hours=12) <= start))
        now = keyed.filter((c("season") == season) & (c("week") == week))
        new = [bend(r)[1] for r in now.iter_rows(named=True)]
        out.append(now.with_columns(pl.Series("probs", [np.asarray(p, float).tolist() for p in new], dtype=pl.List(pl.Float32))))
    return pl.concat(out).select(list(SCHEMA))


def recalibrate(rows, projections, minimum=300):
    """Corrects each stat's level and width, using earlier results. It does not look at the book's lines."""
    def change(past):
        # Only players with a line: errors on the end of the bench say little about the players people bet on.
        listed = past.filter(c("last").is_not_null())
        fits = {s: ds.Recalibration.fit(x["below"], x["through"]) for (s,), x in listed.group_by("stat") if len(x) >= minimum}
        return lambda r: fits[r["stat"]].apply(r["low"], np.asarray(r["probs"], float)) if r["stat"] in fits else (r["low"], r["probs"])
    return walk(rows, projections, change)


def trust_lines(rows, projections, line="last"):
    """Pulls each projection toward the book's line by as much as earlier props say it should."""
    def change(past):
        d = settled(past, line)
        lift, trust = ds.fit_trust(d[f"p_{line}"], d["hit"]) if len(d) else (0.0, 0.0)
        return lambda r: (r["low"], r["probs"]) if r[line] is None else ds.toward_line(r["low"], np.asarray(r["probs"], float), r[line], lift, trust)
    return walk(rows, projections, change)


def negative_binomial(mean, shape):
    """The spread props-model.js uses, cut where less than one in a million is left."""
    q, p, out, total = shape / (shape + mean), 0.0, [], 0.0
    p = q ** shape
    while total < 1 - 1e-6 and len(out) < 1500:
        out.append(p)
        total += p
        p *= (len(out) - 1 + shape) / len(out) * (1 - q)
    return np.array(out) / total


def old_model(store):
    """props-model.js in the projection format, replayed in date order by old_model.mjs."""
    text = subprocess.run(["node", "sim/backtest/old_model.mjs"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    ids = IdMap(nflverse.read("players"), nflverse.read("rosters", store.table("schedule")["season"].max()))
    games = {e: (g, k) for e, g, k in store.table("schedule").select("espn", "game_id", "kickoff").iter_rows()}
    rows = []
    for r in map(json.loads, text.splitlines()):
        who = ids.by_name(r["name"], r["team"])
        if who and r["espn"] in games:
            g, kickoff = games[r["espn"]]
            rows.append((g, who, r["stat"], pregame(kickoff), None, 0, negative_binomial(r["mean"], r["shape"]).tolist()))
    # Two spellings of one player in the box scores would give two projections; keep the first.
    return pl.DataFrame(rows, schema=SCHEMA, orient="row").unique(["game_id", "gsis_id", "stat"], keep="first", maintain_order=True)


def show(rows, line, moves=True):
    print(f"\nagainst the {line} line\n{'stat':10}{'props':>6}{'Brier':>8}{'miss':>8}{'line':>8}{'CRPS':>8}{'in 50%':>8}{'in 80%':>8}{'over':>7}{'forecast':>9}{'toward':>8}{'away':>6}")
    for stat in ["all", *sorted(set(rows["stat"]))]:
        s = summary(rows if stat == "all" else rows.filter(c("stat") == stat), line)
        if s:
            v = moves and s["clv"] or {"toward": "-", "away": "-"}
            print(f"{stat:10}{s['n']:6}{s['brier']:8.4f}{s['miss']:8.2f}{s['line_miss']:8.2f}{s['crps']:8.2f}{s['inside50']:8.3f}{s['inside80']:8.3f}{s['over']:7.3f}{s['forecast_over']:9.3f}{v['toward']:>8}{v['away']:>6}")
    print("calibration: forecast, happened, props")
    for lo, hi, n, f, h in summary(rows, line)["calibration"]:
        print(f"  {lo:.1f}-{hi:.1f}  {f:.3f}  {h:.3f}  {n}{'  off by more than 3 points' if n >= 100 and abs(f - h) > 0.03 else ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?")
    ap.add_argument("--old", action="store_true", help="grade props-model.js on its own")
    ap.add_argument("--against", choices=["old"], help="also compare with props-model.js on the same props")
    ap.add_argument("--made-up", action="store_true", help="use made-up lines, for seasons without real ones")
    ap.add_argument("--recalibrate", action="store_true", help="also show scores after correcting each stat's level and width")
    ap.add_argument("--trust-lines", action="store_true", help="also show scores after pulling projections toward the book's lines")
    a = ap.parse_args()
    if not a.old and not a.file:
        ap.error("give a projection file or --old")
    store = Store()
    projections = check(old_model(store) if a.old else pl.read_parquet(a.file), store)
    seasons = sorted(set(projections.join(store.table("schedule").select("game_id", "season"), on="game_id")["season"]))
    truth, lines = actuals(store, seasons), made_up_lines(store, seasons) if a.made_up else book_lines(store)
    rows = grade(projections, truth, lines)
    kinds = ("last",) if a.made_up else ("last", "open")
    for line in kinds:
        show(rows, line)
    if a.recalibrate:
        after = grade(recalibrate(rows, projections), truth, lines)
        print("\nafter calibration")
        for line in kinds:
            show(after, line)
    if a.trust_lines:
        for line in kinds:
            d = settled(rows, line)
            print("\nafter pulling toward the %s line; over the whole period the best lift is %.2f and trust %.2f" % (line, *ds.fit_trust(d[f"p_{line}"], d["hit"])))
            # These have seen the line, so its movement says nothing about them.
            show(grade(trust_lines(rows, projections, line), truth, lines), line, moves=False)
    if a.against:
        other = grade(check(old_model(store), store), truth, lines)
        for line in kinds:
            print(f"\nsame props as props-model.js, {line} line: props, Brier new and old, difference (z)")
            for stat in ["all", *sorted(set(other["stat"]))]:
                pick = (lambda x: x) if stat == "all" else (lambda x: x.filter(c("stat") == stat))
                r = compare(pick(rows), pick(other), line)
                if r:
                    print(f"  {stat:8}{r['n']:6}  {r['brier']:.4f}  {r['brier_other']:.4f}  {r['difference']:+.4f} ({r['z']:+.1f})   CRPS {r['crps']:.2f}  {r['crps_other']:.2f} ({r['crps_z']:+.1f})")


if __name__ == "__main__":
    main()
