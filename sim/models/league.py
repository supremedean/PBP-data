"""League-average play, clock and kicking models, fitted from plays public at a given moment.

    python -m sim.models.league [--at 2026-12-24T00:00Z]

Writes sim/params/league.npz: every table the engine needs, plus when and on what it was fitted.
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import polars as pl

from ..timeutil import UTC, iso, utc
from . import situation as sit
from .sequence import sequence
from .tables import Logit, censored, censored_table, points, rank, rates, table

PATH = Path(__file__).resolve().parents[1] / "params" / "league.npz"
SEASONS = 3          # seasons of plays used, counting the current one
OVERTIME_SEASONS = 7
KICKOFF_RULES = {2024: 70, 2025: 65}  # first season of each kickoff format, and yards to go after a touchback under it
BACKED_UP = 90       # yards to go for a touchdown when a team is pinned near its own goal line
AIR = np.array([0, 4, 8, 12, 16, 21, 31, 41])
RUN, CATCH, SACK, SCRAMBLE, INCOMPLETE, KNEEL, PUNT, KICK, FLAG, TURNOVER = range(10)  # what a clock draw depends on
LAST_SNAPS = 5       # a timeout with this many seconds left or fewer sets up the last play of a half
IN_BOUNDS, OUT_OF_BOUNDS = 0, 1
LOGITS = ["passes", "sack", "scramble", "no_target", "intercept", "complete", "make"]


def air_code(air):
    return np.searchsorted(AIR, air, side="right")


def togo_code(down, togo):
    return np.searchsorted([4, 8, 11], togo, side="right") + 4 * (np.asarray(down) >= 3)


FAR = 5                              # the first field zone outside the 35
N_DEPTH = sit.N_FIELD * 8 + sit.N_FIELD - FAR


def run_code(yl, togo):
    """Short-yardage runs behave differently, near the goal line and away from it."""
    return 3 * sit.field(yl) + np.where(np.asarray(togo) <= 1, 0, np.where(np.asarray(togo) <= 3, 1, 2))


def catch_code(air, room):
    """room is yards from the catch to the end zone."""
    return 6 * np.searchsorted([0, 5, 10, 20], air, side="right") + np.searchsorted([4, 8, 13, 21, 41], room, side="right")


def kick_code(yl):
    """Three-yard steps, with everything from 60 yards out together."""
    return np.minimum(np.asarray(yl) // 3, 14)


def spot(yl):
    return np.clip(np.asarray(yl) // 5, 0, 19)


def clock_code(ctx, kind, out):
    return (ctx * 2 + out) * 2 + (np.asarray(kind) != RUN)


def arrays(df, *names):
    return [df[n].to_numpy() for n in names]


def label(plays):
    """Real snaps with their situation codes."""
    s = sequence(plays)
    diff = s["score_differential"].fill_null(0).to_numpy()
    s = s.with_columns(pl.Series("ctx", sit.context(s["qtr"].to_numpy(), s["clock"].to_numpy(), diff, s["yardline_100"].fill_null(50).to_numpy())), pl.Series("diff", diff.astype(int)))
    return s.with_columns(pl.col("yardline_100").cast(pl.Int64).alias("yl"), pl.col("ydstogo").cast(pl.Int64).alias("togo"),
                          (pl.col("receiver_player_id").is_null() & (pl.col("complete_pass") == 0) & (pl.col("interception") == 0)).alias("no_target"))


def subsets(s):
    """The groups of plays each model is about."""
    snap = s.filter(~pl.col("is_try") & (pl.col("play_type") != "kickoff"))
    called = snap.filter(pl.col("play_type").is_in(["pass", "run"]) & ((pl.col("pass") == 1) | (pl.col("rush") == 1)))
    drop = called.filter(pl.col("pass") == 1)
    thrown = drop.filter((pl.col("sack") == 0) & (pl.col("qb_scramble") == 0) & pl.col("air_yards").is_not_null())
    aimed = thrown.filter(~pl.col("no_target"))
    flow = snap.filter((pl.col("penalty") == 0) & pl.col("kept") & pl.col("dt").is_not_null() & (pl.col("dt") >= 0) & (pl.col("qtr") == pl.col("next_qtr")) & ~pl.col("next_try")
                       & ~(pl.col("qtr").is_in([2, 4]) & (pl.col("clock") > 120) & (pl.col("next_clock") <= 120)))
    # In-bounds plays after which the clock ran out: nobody stopped it, and the next snap would have come later than this.
    expired = snap.filter((pl.col("penalty") == 0) & pl.col("next_type").is_null() & (pl.col("clock") <= 40) & (pl.col("touchdown") == 0) & (pl.col("interception") == 0) & (pl.col("fumble_lost") == 0)
                          & (pl.col("out_of_bounds") == 0) & ((pl.col("play_type") == "run") | (pl.col("complete_pass") == 1) | (pl.col("sack") == 1)))
    return {"snap": snap, "expired": expired, "called": called, "drop": drop, "upright": drop.filter(pl.col("sack") == 0), "thrown": thrown, "aimed": aimed, "unpicked": aimed.filter(pl.col("interception") == 0),
            "caught": aimed.filter((pl.col("complete_pass") == 1) & (pl.col("air_yards") < pl.col("yl")) & pl.col("yards_gained").is_not_null()),
            "run": called.filter((pl.col("pass") == 0) & pl.col("yards_gained").is_not_null()), "fourth": snap.filter((pl.col("down") == 4) & (pl.col("play_type") != "no_play")),
            "normal": snap.filter(~pl.col("play_type").is_in(["qb_kneel", "qb_spike"])), "flow": flow,
            "moving": flow.filter((pl.col("play_type") == "run") | (pl.col("complete_pass") == 1) | (pl.col("sack") == 1))}


def situation_keys(d):
    ctx, down, togo, yl = arrays(d, "ctx", "down", "togo", "yl")
    dd, g = sit.down_distance(down, togo), sit.group(ctx)
    return ctx, dd, sit.field(yl), g


def play_keys(d):
    ctx, dd, fd, g = situation_keys(d)
    return [ctx, dd, fd, g * sit.N_DOWN_DISTANCE + dd]


def drop_keys(d):
    return list(situation_keys(d)[1:])


def throw_keys(d):
    ctx, down, yl, air = arrays(d, "ctx", "down", "yl", "air_yards")
    return [air_code(air), sit.field(yl) * 2 + (air >= yl), throw_code(sit.group(ctx), down, sit.last_shots(*arrays(d, "qtr", "clock", "diff")), sit.stuck(*arrays(d, "qtr", "clock", "diff", "to_off")))]


def throw_code(group, down, last, stuck):
    return np.select([stuck, last], [6, 7], group * 2 + (down >= 3))


def air_cell(d):
    down, togo, yl = arrays(d, "down", "togo", "yl")
    return depth_code(sit.field(yl), down, togo, sit.last_shots(*arrays(d, "qtr", "clock", "diff")))


def depth_code(field, down, togo, last):
    """Field position, down and distance. In the last seconds of a half only field position matters, from outside the 35."""
    return np.where(last & (field >= FAR), N_DEPTH - sit.N_FIELD + field, field * 8 + togo_code(down, togo))


def quarter_shifts(tab, code, value, qtr):
    """How far each quarter sits from the table, as a shift for tilt(). Teams throw shorter in the first quarter."""
    score = 2 * rank(tab, code, value) - 1
    q = np.minimum(qtr, 4).astype(int) - 1
    return np.bincount(q, score, minlength=4) / (np.bincount(q, minlength=4) + 500) * 3  # 500 pretend plays at zero


def flag_code(d):
    return sit.group(d["ctx"].to_numpy()) * 4 + d["down"].to_numpy() - 1


def moving_code(d):
    return clock_code(d["ctx"].to_numpy(), np.where(d["play_type"] == "run", RUN, CATCH), (d["out_of_bounds"] == 1).to_numpy().astype(int))


def fit(plays, at):
    last = plays["season"].max()
    s = label(plays.filter(pl.col("season") > last - SEASONS))
    p, sub = {}, subsets(s)
    snap, called, drop, aimed, caught = (sub[k] for k in ("snap", "called", "drop", "aimed", "caught"))
    logit = {}

    # Choosing the play.
    sizes = [sit.N_CONTEXT, sit.N_DOWN_DISTANCE, sit.N_FIELD, 3 * sit.N_DOWN_DISTANCE]
    logit["passes"] = Logit.fit(play_keys(called), called["pass"].to_numpy(), sizes)

    fourth = sub["fourth"]
    code = sit.fourth(*arrays(fourth, "qtr", "clock", "diff", "togo", "yl"))
    n = sit.N_MUST * 66
    coarse = np.arange(n) // 66 * 24 + np.arange(n) % 66 // 6 // 2 * 4 + np.array([0, 1, 1, 2, 3, 3])[np.arange(n) % 6]
    for name in ("punt", "field_goal"):
        p[f"fourth_{name}"] = rates(code, fourth["play_type"] == name, n, k=8, within=[coarse, np.arange(n) // 66])

    early = snap.filter((pl.col("down") < 4) & (pl.col("play_type") != "no_play"))
    q, c, d, dn, y, to = arrays(early, "qtr", "clock", "diff", "down", "yl", "to_def")
    spiked = (early["play_type"] == "qb_spike").to_numpy()  # a spike to set up the kick comes first, so it is not a choice against kicking
    p["quick_kick"] = rates(sit.quick_kick(q, c, d, y)[~spiked], (early["play_type"] == "field_goal").to_numpy()[~spiked], sit.N_QUICK, k=2)
    p["kneel"] = rates(sit.kneel(q, c, d, dn, y, to), early["play_type"] == "qb_kneel", sit.N_KNEEL, k=2)
    p["quick_kick"][0] = p["kneel"][0] = 0
    # Overtime is rare, so more seasons count here.
    extra = label(plays.filter((pl.col("season") > last - OVERTIME_SEASONS) & (pl.col("qtr") >= 5))).filter(~pl.col("is_try") & (pl.col("play_type") != "kickoff"))
    extra = extra.with_columns((pl.col("posteam") != pl.col("posteam").shift(1).over("game_id")).fill_null(False).cum_sum().over("game_id").alias("possessions")).filter(pl.col("play_type") != "no_play")
    code = sit.sudden(*arrays(extra, "qtr", "diff", "possessions", "down", "yl"))
    extra, code = extra.filter(pl.Series(code > 0)), code[code > 0]
    side = np.r_[0, 1 + (np.arange(6) % 2)]  # inside or outside the 20
    for name, kind in (("sudden_kick", "field_goal"), ("sudden_kneel", "qb_kneel")):
        p[name] = rates(code, extra["play_type"] == kind, sit.N_SUDDEN, k=8, within=[side])
        p[name][0] = 0
    ran = extra["play_type"].is_in(["pass", "run"]).to_numpy()
    p["sudden_pass"] = rates(code[ran], (extra["pass"] == 1).to_numpy()[ran], sit.N_SUDDEN, k=8, within=[side])
    running = s.with_columns((pl.col("play_type").is_in(["run", "qb_kneel"]) | (pl.col("complete_pass") == 1) | (pl.col("sack") == 1)).alias("moving"))
    running = running.with_columns((pl.col("moving") & (pl.col("out_of_bounds") == 0) & pl.col("kept") & ~pl.col("used_off") & ~pl.col("used_def")).shift(1).over("game_id", "half").alias("live"))
    running = running.filter(pl.col("live") & (pl.col("down") < 4) & (pl.col("play_type") != "no_play"))
    p["spike"] = rates(running["ctx"].to_numpy(), running["play_type"] == "qb_spike", sit.N_CONTEXT, k=5, within=[sit.parent(np.arange(sit.N_CONTEXT))])
    p["spike"][:sit.TWO_MIN] = 0

    # Passes.
    sizes = [sit.N_DOWN_DISTANCE, sit.N_FIELD, 3]
    for name, d, hit in (("sack", drop, "sack"), ("scramble", sub["upright"], "qb_scramble"), ("no_target", sub["thrown"], "no_target")):
        logit[name] = Logit.fit(drop_keys(d), d[hit].to_numpy(), sizes)
    p["air"] = table(air_cell(aimed), aimed["air_yards"], N_DEPTH, least=80, within=[np.r_[np.arange(sit.N_FIELD * 8) // 8, np.arange(FAR, sit.N_FIELD)]])
    p["air_quarter"] = quarter_shifts(p["air"], air_cell(aimed), aimed["air_yards"].to_numpy(), aimed["qtr"].to_numpy())
    sizes = [len(AIR) + 1, sit.N_FIELD * 2, 8]
    logit["intercept"] = Logit.fit(throw_keys(aimed), aimed["interception"].to_numpy(), sizes)
    logit["complete"] = Logit.fit(throw_keys(sub["unpicked"]), sub["unpicked"]["complete_pass"].to_numpy(), sizes)
    yl, air, gain = arrays(caught, "yl", "air_yards", "yards_gained")
    p["after_catch"] = censored_table(catch_code(air, yl - air), gain - air, gain < yl, 30)
    sacked = drop.filter(pl.col("sack") == 1)
    sacked = sacked.filter(pl.col("yards_gained").is_not_null())
    p["sack_yards"] = table(sacked["yl"].to_numpy() >= BACKED_UP, sacked["yards_gained"], 2)
    ran = drop.filter((pl.col("qb_scramble") == 1) & pl.col("yards_gained").is_not_null())
    yl, gain = arrays(ran, "yl", "yards_gained")
    p["scramble_yards"] = censored_table(sit.field(yl), gain, gain < yl, sit.N_FIELD)

    # Runs.
    run = sub["run"]
    yl, togo, gain = arrays(run, "yl", "togo", "yards_gained")
    p["run_yards"] = censored_table(run_code(yl, togo), gain, gain < yl, sit.N_FIELD * 3)

    # Lost balls. The spot is where the other team starts, from its own side.
    gone = pl.col("fumble_lost").fill_null(0) == 1
    p["fumble"] = np.array([f.select(gone.mean()).item() for f in (run, caught, sacked, ran)])
    lost = called.filter(gone & pl.col("next_yl").is_not_null() & ~pl.col("kept"))
    defense_td = pl.col("td_team") == pl.col("defteam")
    p["fumble_td"] = np.array([called.filter(gone).select(defense_td.fill_null(False).mean()).item()])
    p["fumble_spot"] = points(lost.filter(~pl.col("next_try")).select(pl.col("next_yl") - (100 - pl.col("yl") + pl.col("yards_gained"))).to_series().drop_nulls())[None].astype(np.int16)
    pick = called.filter(pl.col("interception") == 1)
    p["pick_td"] = rates(np.minimum(pick["yl"].to_numpy() // 25, 3), pick["td_team"].fill_null("") == pick["defteam"], 4, k=30)
    pick = pick.filter(pl.col("next_yl").is_not_null() & ~pl.col("kept") & ~pl.col("next_try"))
    p["pick_spot"] = table(np.minimum(pick["yl"].to_numpy() // 20, 4), pick["next_yl"], 5)

    # Penalties: flags that wipe out the snap, then yardage added to a play that counts.
    flagged = snap.filter((pl.col("play_type") == "no_play") & (pl.col("penalty") == 1) & pl.col("kept") & pl.col("next_yl").is_not_null() & ~pl.col("next_try"))
    normal = sub["normal"]
    p["flag"] = rates(flag_code(normal), (normal["play_type"] == "no_play") & (normal["penalty"] == 1), 12, k=50)
    move = (flagged["yl"] - flagged["next_yl"]).to_numpy()
    first = (flagged["next_down"] == 1).to_numpy() & ((flagged["down"] > 1).to_numpy() | (move > 0) & (flagged["next_togo"] == 10).to_numpy() & (flagged["togo"] <= 10).to_numpy() & (move != 5))
    p["flag_events"], p["flag_start"] = events(sit.dying(*arrays(flagged, "qtr", "clock")).astype(int), np.stack([move, first, flagged["dt"].to_numpy()], 1), 2)
    extra = called.filter((pl.col("penalty") == 1) & pl.col("kept") & pl.col("next_yl").is_not_null() & ~pl.col("next_try") & (pl.col("touchdown") == 0))
    p["extra"] = np.array([len(extra) / len(called)])
    gain = extra["yards_gained"].fill_null(0).to_numpy()
    move = (extra["yl"] - extra["next_yl"]).to_numpy() - gain
    again = (extra["next_down"] == extra["down"]).to_numpy() & (move < 0)
    first = (extra["next_down"] == 1).to_numpy() & (gain + move < extra["togo"].to_numpy())
    p["extra_events"] = np.stack([move, np.where(first, 1, np.where(again, -1, 0))], 1).astype(np.int16)

    # Clock. Drawn from real gaps between snaps, leaving out gaps cut short by a quarter break or the two-minute warning.
    flow = sub["flow"]
    short = flow.filter((pl.col("play_type") == "pass") & (pl.col("complete_pass") == 0) & (pl.col("sack") == 0) & (pl.col("interception") == 0))
    p["dt_incomplete"] = points(short["dt"])[None].astype(np.int16)
    moving = sub["moving"]
    ctx, code = moving["ctx"].to_numpy(), moving_code(moving)
    n = sit.N_CONTEXT * 4
    all_ctx = np.arange(sit.N_CONTEXT)
    at_code, kind = np.arange(n) // 4, np.arange(n) % 4
    wider = [sit.nearby(at_code) * 4 + kind, sit.nearby(at_code) * 2 + kind // 2, sit.span(sit.nearby(at_code)) * 2 + kind // 2, sit.parent(at_code) * 4 + kind, sit.parent(at_code) * 4 + kind // 2, sit.span(at_code) * 2 + kind // 2, sit.group(at_code) * 2 + kind // 2]
    used = (moving["used_off"] | moving["used_def"]).to_numpy()
    p["dt"] = table(code[~used], moving["dt"].to_numpy()[~used], n, least=60, within=wider)
    # In the last seconds of a half, count the times it ran out too, or the engine would always get another snap off.
    expired = sub["expired"]
    seen, never = code[~used], moving_code(expired)
    for c in np.unique(never):
        group = next((w for w in [np.arange(n), *wider] if (w[seen] == w[c]).sum() >= 60), None)
        if group is not None:
            a, b = group[seen] == group[c], group[never] == group[c]
            p["dt"][c] = censored(np.r_[moving["dt"].to_numpy()[~used][a], expired["clock"].to_numpy()[b]], np.r_[np.ones(a.sum(), bool), np.zeros(b.sum(), bool)])
    # Before a last field goal a team lets the clock run down first. Those waits are counted apart from ordinary timeouts.
    after = np.clip(moving["yl"] - moving["yards_gained"].fill_null(0), 1, 99)
    chance = sit.last_kick(*arrays(moving, "qtr", "clock", "diff"), after)
    wait = (moving["used_off"] & (moving["next_clock"] <= LAST_SNAPS)).to_numpy() & (chance > 0)
    p["wait"] = rates(chance[moving["used_off"].to_numpy()], wait[moving["used_off"].to_numpy()], sit.N_LAST_KICK, k=5, within=[np.r_[0, (np.arange(16) % 8) + 1]])
    p["wait"][0] = 0
    used &= ~wait
    p["dt_timeout"] = table(ctx[used], moving["dt"].to_numpy()[used], sit.N_CONTEXT, least=30, within=[sit.nearby(all_ctx), sit.parent(all_ctx), sit.span(all_ctx), sit.group(all_ctx)])
    # Time off the clock while the ball is live, seen on plays followed by a quick timeout.
    p["dt_live"] = points(moving["dt"].to_numpy()[used & (moving["dt"] <= 15).to_numpy()])[None].astype(np.int16)
    for who in ("off", "def"):
        # A play that ends out of bounds stops the clock like an incomplete pass does, so it counts with those.
        for name, f in (("moving", pl.concat([moving.filter(pl.col("out_of_bounds") == 0), expired.with_columns(used_off=pl.lit(False), used_def=pl.lit(False))])), ("still", pl.concat([short, moving.filter(pl.col("out_of_bounds") == 1)]))):
            f = f.filter(pl.col(f"to_{who}") > 0)
            # Teams are slower to spend their last one, so those come in the second half of the table.
            both = np.arange(2 * sit.N_CONTEXT)
            at_ctx, one_left = both % sit.N_CONTEXT, both // sit.N_CONTEXT
            code = f["ctx"].to_numpy() + sit.N_CONTEXT * (f[f"to_{who}"] == 1).to_numpy()
            p[f"timeout_{who}_{name}"] = rates(code, f[f"used_{who}"], len(both), k=10, within=[sit.parent(at_ctx) + sit.N_CONTEXT * one_left, sit.parent(at_ctx), sit.span(at_ctx)])
    is_out = called.filter((pl.col("touchdown") == 0) & ((pl.col("play_type") == "run") | (pl.col("complete_pass") == 1)))
    code = is_out["ctx"].to_numpy() * 3 + np.where(is_out["play_type"] == "pass", 1, np.where(is_out["qb_scramble"] == 1, 2, 0))
    # The last three rates are for teams out of timeouts at the end of a half, who play for the sideline.
    n = sit.N_CONTEXT * 3
    code = np.where(sit.stuck(*arrays(is_out, "qtr", "clock", "diff", "to_off")), n + code % 3, code)
    p["out"] = rates(code, is_out["out_of_bounds"] == 1, n + 3, k=40, within=[np.arange(n + 3) % 3])
    p["dt_kneel"] = points(flow.filter((pl.col("play_type") == "qb_kneel") & ~pl.col("used_def") & (pl.col("clock") > 45))["dt"])[None].astype(np.int16)
    turned = called.filter(((pl.col("interception") == 1) | gone) & pl.col("dt").is_between(0, 30))
    p["dt_turnover"] = points(turned["dt"])[None].astype(np.int16)
    scored = called.filter((pl.col("touchdown") == 1) & pl.col("dt").is_between(0, 30))
    p["dt_score"] = points(scored["dt"])[None].astype(np.int16)

    # Kicks.
    kick = snap.filter((pl.col("play_type") == "field_goal") & (pl.col("yl") <= 52))
    logit["make"] = Logit.fit([kick_code(kick["yl"])], kick["field_goal_result"] == "made", [15], ridge=1.0)
    p["kick_td"] = np.array([kick.filter(pl.col("field_goal_result") != "made").select(defense_td.fill_null(False).mean()).item()])
    p["dt_kick"] = points(kick.filter(pl.col("dt").is_between(0, 15))["dt"])[None].astype(np.int16)
    punts = snap.filter((pl.col("play_type") == "punt") & pl.col("next_yl").is_not_null() & (pl.col("dt") >= 0))
    result = np.select([(punts["td_team"] == punts["defteam"]).fill_null(False).to_numpy(), punts["kept"].to_numpy()], [1, 2], 0)
    p["punt_events"], p["punt_start"] = events(spot(punts["yl"]), np.stack([punts["next_yl"].to_numpy(), result, np.minimum(punts["dt"].to_numpy(), 20)], 1), 20)
    ko = s.filter((pl.col("play_type") == "kickoff") & pl.col("next_yl").is_not_null() & (pl.col("dt") >= 0))
    # On a kickoff the receiving team is listed as having the ball.
    result = np.select([(ko["td_team"] == ko["posteam"]).fill_null(False).to_numpy(), (~ko["kept"]).to_numpy()], [1, 2], 0)
    row = np.stack([ko["next_yl"].to_numpy(), result, np.minimum(ko["dt"].to_numpy(), 20)], 1)
    distance, tee = ko["kick_distance"].fill_null(65).to_numpy(), ko["yl"].to_numpy()
    p["kickoff_events"] = kickoffs(row, ko["season"].to_numpy(), (distance >= 20) & (tee == 35), at.year if at.month >= 8 else at.year - 1).astype(np.int16)
    p["onside_events"] = row[(distance < 20) & (tee == 35)].astype(np.int16)
    p["free_events"] = row[tee == 20].astype(np.int16)
    tees = s.filter((pl.col("play_type") == "kickoff") & (pl.col("yardline_100") == 35))
    p["onside"] = rates(sit.onside(tees["qtr"].to_numpy(), tees["clock"].to_numpy(), -tees["diff"].to_numpy()), (tees["kick_distance"] < 20).fill_null(False), sit.N_ONSIDE, k=2)
    p["onside"][0] = 0

    # Tries. The score listed on a try already includes the touchdown.
    tries = s.filter(pl.col("is_try") & (pl.col("play_type") != "no_play"))
    two = (tries["two_point_attempt"].fill_null(0) == 1).to_numpy()
    late = np.arange(82) // 41 * 3 + np.digitize(np.arange(82) % 41 - 20, [0, 1])
    p["go_for_two"] = rates(sit.two_point(tries["qtr"].to_numpy(), tries["diff"].to_numpy()), two, 82, k=4, within=[late])
    p["extra_point"] = np.array([(tries.filter(pl.col("play_type") == "extra_point")["extra_point_result"] == "good").mean()])
    p["two_good"] = np.array([(tries.filter(pl.Series(two))["two_point_conv_result"] == "success").mean()])

    for name in LOGITS:
        for i, b in enumerate(logit[name].coefs):
            p[f"{name}__{i}"] = b.astype(np.float32)
    note = {"as_of": iso(at), "last_play_public": iso(s["as_of"].max()), "seasons": [int(last - SEASONS + 1), int(last)], "snaps": len(snap), "games": s["game_id"].n_unique(),
            "counts": {k: len(p[k]) for k in ("flag_events", "extra_events", "punt_events", "kickoff_events", "onside_events", "free_events")}}
    p["note"] = np.array(json.dumps(note))
    return p


def kickoffs(row, season, normal, now):
    """Kickoffs under the format in force. In the first weeks of a new one, last year's are used with the touchback moved."""
    start = max([s for s in KICKOFF_RULES if s <= now], default=0)
    current = normal & (season >= start)
    if current.sum() >= 150:
        return row[current]
    old = row[normal & (season < start) & (season >= start - 1)].copy()
    spots, counts = np.unique(old[old[:, 2] == 0, 0], return_counts=True)
    old[(old[:, 2] == 0) & (old[:, 0] == spots[counts.argmax()]), 0] = KICKOFF_RULES[start]
    return np.concatenate([row[current], old])


def events(code, rows, n):
    """Real events sorted by code, with where each code starts, so one can be picked at random."""
    order = np.argsort(code, kind="stable")
    return rows[order].astype(np.int16), np.searchsorted(np.asarray(code)[order], np.arange(n + 1))


class League:
    """Loaded parameters. Tables are attributes; the logistic models have predict()."""

    def __init__(self, source=PATH):
        raw = dict(np.load(source)) if not isinstance(source, dict) else source
        self.note = json.loads(str(raw.pop("note")))
        for name in LOGITS:
            coefs = [raw.pop(k) for k in sorted(k for k in list(raw) if k.startswith(name + "__"))]
            setattr(self, name, Logit([coefs[0], *coefs[1:]]))
        self.__dict__.update(raw)
        # Punts sorted within each spot: ordinary ones by where the receiving team starts, then returns for a score and muffs.
        spots = np.repeat(np.arange(len(self.punt_start) - 1), np.diff(self.punt_start))
        self.punt_events = self.punt_events[np.lexsort((self.punt_events[:, 0], self.punt_events[:, 1] != 0, spots))]
        self.punt_plain = np.array([(self.punt_events[a:b, 1] == 0).mean() if b > a else 1.0 for a, b in zip(self.punt_start[:-1], self.punt_start[1:])] + [1.0])


if __name__ == "__main__":
    from ..ingest.store import Store
    ap = argparse.ArgumentParser()
    ap.add_argument("--at")
    ap.add_argument("--out", default=str(PATH))
    a = ap.parse_args()
    at = utc(a.at) if a.at else datetime.now(UTC)
    params = fit(Store().view(at).read("plays"), at)
    Path(a.out).parent.mkdir(exist_ok=True)
    np.savez_compressed(a.out, **params)
    print(json.loads(str(params["note"])), f"{Path(a.out).stat().st_size / 1024:.0f} KB")
