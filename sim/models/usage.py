"""Who is on the field, and how often.

One table holds every skill player on a game-day roster, with what was known about him before that game: recent snap shares,
injury status, depth chart, and how much playing time is up for grabs in his position group. Past games train the model and
the coming game uses exactly the same columns, so the two cannot drift apart. Every history column is shifted by one game.
"""
from datetime import timedelta

import numpy as np
import polars as pl

from ..timeutil import final_injury_report
from . import midweek, split
from .tables import points, rates, table

GROUPS = {"QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE"}
SKILL = ["RB", "WR", "TE"]
PARTIAL = 0.40       # under this share of his usual snaps, a game is a partial game
SHARE_HALF_LIFE = 3  # games
RATE_HALF_LIFE = 4   # games, for the recent rate per snap
# Long memory per snap rate: half-life in games, snaps of the typical rate for the role each player starts with, and how many
# snaps of the long-run rate the recent rate starts with. Chosen on 2021 to 2023 by how well they predict the next game's count.
RATES = {"targets": (12, 100, 800), "carries": (40, 50, 100)}
REGULAR = 0.45       # usual share of snaps that makes a missing back, receiver or tight end a regular
GONE = ["INA", "RES", "PUP", "RSR", "SUS"]  # roster statuses of players who can't play that day
RUN_HALF_LIFE = 3    # games
RUN_PULL = 0.47      # how far a back's part of the team's running back carries follows his recent games while a regular is out; fitted on 2021 to 2023
BACK_AGAIN = 1.5     # lifts a usual lead back's runs per snap in his first game back after missing one; about a fifth more carries once team mates share out. See lead_back
LEAD = 10            # carries a game that make a lead back
TREE_PART = 0.5      # how much of each player's part of the throws and runs comes from split.py; a plain average, tested on 2021 to 2023
CLOSE = 10           # yards from the end zone where usage changes
CLOSE_PULL = 8       # chances near the goal line that each player starts with at his normal share
COUNTS = ["targets", "carries", "close_targets", "close_carries"]
# A team with nothing left to win sits its regulars in the last week of the regular season. Read as a normal game, that says its
# starters lost their place and their stand-ins won it, just before the playoffs. See "Rested starters" in sim/REPORTS.md.
REST_GAMES = True    # leave such games out of every player's history. On since Dean's yes of 31 December 2026
REST_REGULAR, REST_LITTLE, REST_MOST, REST_LEAST = 0.5, 0.4, 0.5, 3
STATUS = {"Out": "out", "Doubtful": "doubtful", "Questionable": "questionable"}
PRACTICE = {"Did Not Participate In Practice": "dnp", "Limited Participation in Practice": "limited", "Full Participation in Practice": "full"}


def chances(plays):
    """Passes thrown to and designed runs by each player, everywhere and near the goal line. Scrambles and kneels are left out."""
    d = plays.filter((pl.col("two_point_attempt").fill_null(0) == 0) & pl.col("play_type").is_in(["pass", "run"]) & pl.col("down").is_not_null())
    near = pl.col("yardline_100") <= CLOSE
    a = d.filter((pl.col("pass") == 1) & pl.col("receiver_player_id").is_not_null()).group_by("game_id", pl.col("receiver_player_id").alias("gsis_id")).agg(pl.len().alias("targets"), near.sum().alias("close_targets"))
    b = d.filter((pl.col("pass") == 0) & pl.col("rusher_player_id").is_not_null()).group_by("game_id", pl.col("rusher_player_id").alias("gsis_id")).agg(pl.len().alias("carries"), near.sum().alias("close_carries"))
    return a.join(b, on=["game_id", "gsis_id"], how="full", coalesce=True).with_columns(pl.col(COUNTS).fill_null(0))


def player_games(view, first_season):
    """One row per skill player on a roster for each game, coming games included."""
    kick = view.latest("schedule", ["game_id"]).select("game_id", "season", "week", "kickoff", "home_team", "away_team", "game_type").filter(pl.col("season") >= first_season)
    roster = view.latest("rosters", ["game_id", "gsis_id"]).filter(pl.col("position").is_in(list(GROUPS)) & pl.col("status").is_in(["ACT", "INA"])).select("game_id", "team", "gsis_id", "position", "full_name", "status")
    snaps = view.read("snaps").select("game_id", "gsis_id", "offense_snaps", "offense_pct")
    stats = chances(view.read("plays").filter(pl.col("season") >= first_season))
    hurt = view.latest("injuries", ["game_id", "gsis_id"]).select("game_id", "gsis_id", pl.col("report_status").replace_strict(STATUS, default="none").fill_null("none").alias("report"), pl.col("practice_status").replace_strict(PRACTICE, default="none").fill_null("none").alias("practice"))
    qb = view.latest("gameday", ["game_id"])
    df = roster.join(kick, on="game_id").with_columns(pl.col("position").replace_strict(GROUPS).alias("group"))
    df = df.join(snaps, on=["game_id", "gsis_id"], how="left").join(stats, on=["game_id", "gsis_id"], how="left").join(hurt, on=["game_id", "gsis_id"], how="left")
    done = df.filter(pl.col("offense_snaps").is_not_null()).select("game_id").unique().with_columns(pl.lit(True).alias("played_game"))
    df = df.join(done, on="game_id", how="left").with_columns(pl.col("played_game").fill_null(False), pl.col("report", "practice").fill_null("none"))
    df = df.join(qb.select("game_id", "home_qb_id", "away_qb_id"), on="game_id", how="left").with_columns(
        (pl.when(pl.col("team") == pl.col("home_team")).then("home_qb_id").otherwise("away_qb_id") == pl.col("gsis_id")).alias("starts_at_qb"))
    # An active player with no snap row did not play on offense. An inactive one gives no evidence either way.
    zero = pl.col("played_game") & (pl.col("status") == "ACT")
    df = df.with_columns([pl.when(zero).then(pl.col(c).fill_null(0)).otherwise(None).cast(pl.Float64).alias(c) for c in ("offense_snaps", "offense_pct", *COUNTS)])
    df = df.join(ranks(view, df), on=["game_id", "gsis_id"], how="left")
    if REST_GAMES:
        df = df.join(rest_games(df, kick.filter(pl.col("game_type") == "REG").group_by("season").agg(pl.col("week").max().alias("last"))), on=["game_id", "team"], how="anti")
    return df.sort("gsis_id", "kickoff")


def rest_games(df, last):
    """(game_id, team) of last regular-season games in which at least half of the team's regular backs, receivers and tight ends,
    three or more of them, played under 40% of their usual share of the snaps. Inactive regulars count as not playing.

    last: the last week of each regular season, from the schedule, as season and last. The newest week played so far is not it:
    in the middle of a season that would catch teams hit by injuries.

    This is seen once the game is over, so nothing about a later game is used. A team struck by injuries can be caught as well;
    losing one game of its history costs little. Only the season of the newest games counts: the playoffs follow at once, and
    by the next September the game is history like any other (leaving it out then made week 1 slightly worse).
    """
    reg = df.filter((pl.col("game_type") == "REG") & pl.col("played_game") & pl.col("group").is_in(SKILL) & (pl.col("season") == df["season"].max()))
    reg = reg.join(last, on="season")
    usual = reg.filter((pl.col("week") < pl.col("last")) & pl.col("offense_pct").is_not_null()).group_by("season", "team", "gsis_id").agg(pl.col("offense_pct").median().alias("usual"), pl.len().alias("n"))
    usual = usual.filter((pl.col("n") >= 3) & (pl.col("usual") >= REST_REGULAR))
    final = reg.filter(pl.col("week") == pl.col("last")).join(usual, on=["season", "team", "gsis_id"]).with_columns((pl.col("offense_pct").fill_null(0) < REST_LITTLE * pl.col("usual")).alias("sat"))
    x = final.group_by("game_id", "team").agg(pl.len().alias("regulars"), pl.col("sat").mean())
    return x.filter((pl.col("regulars") >= REST_LEAST) & (pl.col("sat") >= REST_MOST)).select("game_id", "team")


def ranks(view, df):
    """Position on the newest depth chart published before each game, counted within the position group."""
    chart = view.read("depth").filter(pl.col("slot").is_in(["QB", "RB", "HB", "FB", "WR", "TE", "LWR", "RWR", "SWR", "WR1", "WR2", "WR3"])).group_by("team", "gsis_id", "as_of").agg(pl.col("rank").min()).sort("as_of")
    charts = chart.select("team", "as_of").unique().with_columns(pl.col("as_of").alias("chart")).sort("as_of")
    games = df.select("game_id", "team", "kickoff").unique().with_columns((pl.col("kickoff") - pl.duration(hours=1)).alias("as_of")).sort("as_of")
    newest = games.join_asof(charts, on="as_of", by="team", tolerance="30d").select("game_id", "team", "chart")
    found = newest.join(chart.rename({"as_of": "chart"}), on=["team", "chart"]).select("game_id", "gsis_id", pl.col("rank").alias("depth"))
    return found.unique(["game_id", "gsis_id"], maintain_order=True)


def history(df, share_half_life=SHARE_HALF_LIFE, rate_half_life=RATE_HALF_LIFE):
    """Adds what each player's earlier games say. Nothing here looks at the row's own game."""
    ew = lambda c, hl: pl.col(c).ewm_mean(half_life=hl, ignore_nulls=True).forward_fill().shift(1).over("gsis_id")
    df = df.with_columns(
        pl.col("offense_pct").is_not_null().cast(pl.Int32).cum_sum().shift(1).over("gsis_id").fill_null(0).alias("games"),
        ew("offense_pct", share_half_life).alias("share_recent"), ew("offense_pct", 12).alias("share_long"),
        pl.col("offense_pct").forward_fill().shift(1).over("gsis_id").alias("share_last"),
        (pl.col("kickoff") - pl.col("kickoff").shift(1).over("gsis_id")).dt.total_days().fill_null(99).alias("days_off"),
        pl.col("offense_pct").is_null().shift(1).over("gsis_id").fill_null(False).alias("missed_last"),
        pl.col("team").shift(1).over("gsis_id").alias("last_team"), pl.col("season").shift(1).over("gsis_id").alias("last_season"),
        *[ew(c, rate_half_life).alias(f"m_{c}") for c in ("offense_snaps", *COUNTS)],
        *[ew(x, RATES[c][0]).alias(f"{name}_{c}") for c in RATES for name, x in (("long", c), ("longsnaps", "offense_snaps"), ("longclose", f"close_{c}"))])
    # An average over games becomes a total again when multiplied by the games it stands for.
    stands = lambda hl: (1 - 0.5 ** (pl.col("games") / hl)) / (1 - 0.5 ** (1 / hl))
    df = df.with_columns(stands(rate_half_life).alias("weight"), *[stands(RATES[c][0]).alias(f"weight_{c}") for c in RATES])
    # A median of recent games says what is usual without being told which game was cut short.
    usual = df.filter(pl.col("offense_pct").is_not_null()).select("gsis_id", "game_id", pl.col("offense_pct").rolling_median(5, min_samples=1).over("gsis_id").alias("med"), pl.col("offense_pct").shift(1).rolling_median(5, min_samples=3).over("gsis_id").alias("med_before"))
    df = df.join(usual, on=["gsis_id", "game_id"], how="left", maintain_order="left").with_columns(
        pl.col("med").forward_fill().shift(1).over("gsis_id").alias("share_usual"),
        ((pl.col("offense_pct") < PARTIAL * pl.col("med_before")) & (pl.col("med_before") >= 0.35)).alias("partial"))
    df = df.with_columns(pl.col("partial").forward_fill().shift(1).over("gsis_id").fill_null(False).alias("last_partial"), (pl.col("last_team") != pl.col("team")).fill_null(False).alias("new_team"), (pl.col("last_season") != pl.col("season")).fill_null(True).alias("first_of_season"))
    return df.drop("med", "med_before", "last_team", "last_season")


def crowd(df):
    """How the available players' usual shares add up against what the position group normally plays."""
    df = df.with_columns(pl.when(pl.col("status") == "ACT").then(pl.col("share_usual").fill_null(0.05) * pl.col("p_active")).otherwise(0.0).alias("claim"))
    team = df.group_by("team", "group", "game_id").agg(pl.col("kickoff").first(), pl.col("offense_pct").sum().alias("used"), pl.col("played_game").first()).sort("kickoff")
    team = team.with_columns(pl.when(pl.col("played_game")).then("used").otherwise(None).alias("used"))
    team = team.with_columns(pl.col("used").ewm_mean(half_life=6, ignore_nulls=True).forward_fill().shift(1).over("team", "group").alias("normal")).with_columns(pl.col("normal").fill_null(pl.col("used").mean().over("group")))
    df = df.join(team.select("team", "group", "game_id", "normal"), on=["team", "group", "game_id"], how="left")
    return df.with_columns(pl.col("claim").sum().over("team", "group", "game_id").alias("claimed")).with_columns((pl.col("normal") / pl.max_horizontal("claimed", 0.2)).log().clip(-1, 1.5).alias("room"))


def regulars_out(view, df):
    """Teams that play a game without a regular back, receiver or tight end: one row per game_id and team."""
    gone = view.latest("rosters", ["game_id", "gsis_id"]).filter(pl.col("position").is_in([p for p, g in GROUPS.items() if g in SKILL]) & pl.col("status").is_in(GONE)).select("game_id", "team", "gsis_id")
    unlikely = df.filter(pl.col("group").is_in(SKILL) & (pl.col("status") == "ACT") & (pl.col("p_active") < 0.5)).select("game_id", "team", "gsis_id")
    games = df.select("game_id", "team", "season", "kickoff").unique()
    away = pl.concat([gone, unlikely]).join(games, on=["game_id", "team"]).sort("kickoff")
    who = ["gsis_id", "team", "season"]
    played = df.filter(pl.col("offense_pct").is_not_null()).sort("gsis_id", "kickoff").select(*who, "kickoff", pl.col("offense_pct").rolling_median(5, min_samples=2).over(who).alias("usual")).drop_nulls("usual").sort("kickoff")
    away = away.join_asof(played, on="kickoff", by=who, allow_exact_matches=False)
    return away.filter(pl.col("usual") >= REGULAR).select("game_id", "team").unique(maintain_order=True)


def recent_runs(df):
    """Each back's expected part of his team's running back carries, and how far his recent parts this season were from it."""
    team = ["game_id", "team"]
    d = df.filter((pl.col("group") == "RB") & (pl.col("p_active") > 0)).with_columns((pl.col("snap_share") * pl.col("carries_per_snap") * pl.col("p_active")).alias("run_part"))
    d = d.with_columns(pl.col("run_part") / pl.col("run_part").sum().over(team), pl.col("carries").sum().over(team).alias("runs"))
    # A handful of runs says nothing about how they are split.
    d = d.with_columns(pl.when(pl.col("played_game") & (pl.col("runs") >= 5)).then(pl.col("carries") / pl.col("runs") - pl.col("run_part")).alias("miss")).sort("gsis_id", "kickoff")
    return d.select("game_id", "gsis_id", "run_part", pl.col("miss").ewm_mean(half_life=RUN_HALF_LIFE, ignore_nulls=True).forward_fill().shift(1).over("gsis_id", "season").fill_null(0.0).alias("run_miss"))


def lead_back(df):
    """The coming game of each usual lead back whose team played without him since his last one: his first game back.

    His last game is often the one he was hurt in, and his backups' newest games are the ones without him, so both pull his part down.
    """
    who = ["gsis_id", "season"]
    played = df.filter((pl.col("group") == "RB") & (pl.col("offense_snaps") > 0)).sort("kickoff")
    now = played.group_by(who, maintain_order=True).agg(pl.len().alias("n"), pl.col("carries").mean().alias("rate"), pl.col("kickoff").last().alias("last"), pl.col("team").last().alias("last_team"))
    # Early in a season up to three games of the one before count too.
    before = now.select("gsis_id", pl.col("season") + 1, pl.min_horizontal("n", 3).alias("n_old"), pl.col("rate").alias("rate_old"))
    now = now.join(before, on=who, how="left").with_columns(pl.col("n_old", "rate_old").fill_null(0))
    now = now.filter((pl.col("n") * pl.col("rate") + pl.col("n_old") * pl.col("rate_old")) >= LEAD * (pl.col("n") + pl.col("n_old")))
    newest = df.filter("played_game").group_by("team", "season").agg(pl.col("kickoff").max().alias("team_last"))
    coming = df.filter(~pl.col("played_game") & (pl.col("group") == "RB")).sort("kickoff").group_by("gsis_id", maintain_order=True).first()
    return coming.join(now, on=who).join(newest, on=["team", "season"]).filter((pl.col("team_last") > pl.col("last")) & (pl.col("team") == pl.col("last_team"))).select("game_id", "gsis_id", pl.lit(BACK_AGAIN).alias("again"))


def shared_out(df, trees):
    """Moves each player's targets and carries per snap so that his expected part of the team's is partly the trees'. Playing time stays."""
    df = df.join(trees, on=["game_id", "gsis_id"], how="left", maintain_order="left")
    skill, team = pl.col("group").is_in(SKILL), ["game_id", "team"]
    for s in split.STATS:
        mine, theirs = (pl.when(skill).then(x * pl.col("p_active")).otherwise(0.0) for x in (pl.col("snap_share") * pl.col(f"{s}_per_snap"), pl.col(f"tree_{s}").fill_null(0)))
        part = lambda x: x / x.sum().over(team)
        moved = (1 - TREE_PART + TREE_PART * part(theirs) / part(mine)).clip(0.2, 5)
        df = df.with_columns(pl.when(skill & (mine > 0) & (theirs.sum().over(team) > 0)).then(pl.col(f"{s}_per_snap") * moved).otherwise(f"{s}_per_snap").alias(f"{s}_per_snap"))
    return df.drop([f"tree_{s}" for s in split.STATS])


class Curve:
    """Logistic regression on numbers, for yes-or-no outcomes and for shares between 0 and 1."""

    def __init__(self, beta):
        self.beta = beta

    @staticmethod
    def fit(x, y, ridge=1.0, rounds=12):
        x = np.c_[np.ones(len(x)), x]
        beta, penalty = np.zeros(x.shape[1]), np.r_[1e-6, np.full(x.shape[1] - 1, ridge)]
        for _ in range(rounds):
            p = 1 / (1 + np.exp(-np.clip(x @ beta, -30, 30)))
            w = p * (1 - p) + 1e-9
            beta += np.linalg.solve((x * w[:, None]).T @ x + np.diag(penalty), x.T @ (y - p) - penalty * beta)
        return Curve(beta)

    def predict(self, x):
        return 1 / (1 + np.exp(-np.clip(np.c_[np.ones(len(x)), x] @ self.beta, -30, 30)))


def share_inputs(df):
    lo = lambda c: (pl.col(c).fill_null(0.05).clip(0.01, 0.99) / (1 - pl.col(c).fill_null(0.05).clip(0.01, 0.99))).log()
    known = pl.col("games") > 0
    # What happens after a short game depends on whether he is still on the injury report and on who else is there.
    short, listed = pl.col("last_partial"), (pl.col("report") != "none") | (pl.col("practice") != "none")
    x = df.select(lo("share_usual").alias("usual"), lo("share_recent").alias("recent"), lo("share_last").alias("last"), lo("share_long").alias("long"), (~known).alias("new"), "room", (lo("share_usual") * pl.col("room")).alias("room_usual"),
                  (pl.col("room") * (pl.col("depth").fill_null(4) <= 2)).alias("room_depth"), "last_partial", (pl.col("last_partial") * (lo("share_usual") - lo("share_last"))).alias("rebound"), "missed_last", "new_team", "first_of_season",
                  (pl.col("report") == "questionable").alias("q"), (pl.col("practice") == "dnp").alias("dnp"), (pl.col("practice") == "limited").alias("lim"),
                  (pl.col("depth") == 1).fill_null(False).alias("d1"), (pl.col("depth") == 2).fill_null(False).alias("d2"), pl.col("depth").is_null().alias("d0"), ((pl.col("depth") == 1).fill_null(False) & ~known).alias("new_d1"),
                  (short & listed).alias("short_listed"), (short & (pl.col("practice") == "full")).alias("short_full"), ((short & ~listed) * (lo("share_usual") - lo("share_last"))).alias("short_rebound"),
                  (short & (pl.col("depth") == 1).fill_null(False)).alias("short_d1"), (short * pl.col("room")).alias("short_room"), (short & (pl.col("days_off") > 10)).alias("short_rest"))
    return x.cast(pl.Float64).fill_null(0.0).to_numpy()


ESTABLISHED = 0.9                 # usual snap share of a quarterback who holds the job
ROLE_EDGES = [0.15, 0.45, 0.70]  # usual snap share: fringe, part-time, regular, every-down
UNKNOWN = 16                      # the team's final injury report is not public yet


def report_code(df):
    """Injury status, practice status and size of role as one number."""
    order = {"none": 0, "questionable": 1, "doubtful": 2, "out": 3}
    practice = {"none": 0, "full": 1, "limited": 2, "dnp": 3}
    listed = (df["report"] != "none") | (df["practice"] != "none")
    # Every club's report has practice notes. A lone ESPN note says nothing about the player's teammates.
    public = listed.to_numpy() | (df["practice"] != "none").to_frame("x").with_columns(df["game_id"], df["team"]).select(pl.col("x").any().over("game_id", "team"))["x"].to_numpy()
    status = np.where(public, df["report"].replace_strict(order).to_numpy() * 4 + df["practice"].replace_strict(practice).to_numpy(), UNKNOWN)
    return status * 4 + np.digitize(df["share_usual"].fill_null(0.0).to_numpy(), ROLE_EDGES)


LAST = ["played", "short", "scratch", "listed", "out"]  # a player's last game: played, left early, inactive without an injury, inactive as questionable or with a practice note, ruled out or doubtful
GAME_OVER = timedelta(hours=4)
AHEAD = 2                         # the next game, or a later one


def last_game(df, now):
    """What each player did in his team's last finished game this season, as one number with the size of his role and how many games ahead this one is.

    One row per game_id, team and gsis_id with `last_code`, null without such a game, and `later`: whether the row is a finished game that tells how often players like him play.
    A game counts as finished GAME_OVER after kickoff. Its snap counts come up to a day later, so until then who missed it comes from the inactives and the injury report.
    """
    side = ["team", "season"]
    df = df.with_columns((pl.col("played_game") | (pl.col("kickoff") <= now - GAME_OVER)).alias("over"))
    games = df.group_by(*side, "game_id").agg(pl.col("kickoff").first(), pl.col("played_game", "over").first()).sort("kickoff").with_columns(pl.int_range(pl.len()).over(side).alias("number"))
    listed = (pl.col("report") != "none") | (pl.col("practice") != "none")
    away = (pl.col("status") == "INA") | ~pl.col("played_game") & pl.col("report").is_in(["out", "doubtful"])
    did = pl.when(away & pl.col("report").is_in(["out", "doubtful"])).then(4).when(away & listed).then(3).when(away).then(2).when(pl.col("partial").fill_null(False)).then(1).otherwise(0)
    role = pl.col("share_usual").fill_null(0.0).cut(ROLE_EDGES, left_closed=True).to_physical().cast(pl.Int64)
    base = df.filter("over").join(games.select("game_id", "team", "number"), on=["game_id", "team"]).select("gsis_id", *side, pl.col("number").alias("base"), (did * 4 + role).alias("what"))
    newest = games.filter("over").group_by(side).agg(pl.col("number").max().alias("newest"))
    games = games.join(newest, on=side)
    out = []
    for k in range(AHEAD):
        # A finished game is compared with the one `k + 1` before it. For a coming game that is the newest finished one.
        gap = pl.col("number") - pl.col("newest")
        at = games.filter("played_game").with_columns((pl.col("number") - k - 1).alias("base"), pl.lit(True).alias("later"))
        to = games.filter(~pl.col("over") & (gap.clip(1, AHEAD) == k + 1)).with_columns(pl.col("newest").alias("base"), pl.lit(False).alias("later"))
        out.append(pl.concat([at, to]).join(base, on=[*side, "base"]).select("game_id", "team", "gsis_id", (pl.col("what") + 4 * len(LAST) * k).alias("last_code"), "later", pl.lit(k).alias("ahead")))
    return pl.concat(out)


SHARE_BINS = 12


def share_bin(p):
    return np.minimum((np.asarray(p) * SHARE_BINS).astype(int), SHARE_BINS - 1)


def share_row(p, partial):
    """Row of the snap share tables. Players coming off a short game are harder to predict, so they have rows of their own."""
    return share_bin(p) + SHARE_BINS * np.asarray(partial, int)


class Usage:
    """Fitted on finished games; describes the players of games still to come."""

    def __init__(self, view, season, first_season=2020, plays=None):
        """plays: {gsis_id: chance to play} to put in place of ours for the games still to come, for "what if he sits"."""
        df = history(player_games(view, first_season))
        done = df["played_game"].to_numpy()
        # Before the inactive list is out, a status only makes playing more or less likely.
        code, active = report_code(df), (df["status"] == "ACT").to_numpy()
        n = 4 * (UNKNOWN + 1)
        self.active = rates(code[done], active[done], n, k=20, within=[np.arange(n) // 4, np.arange(n) // 16])
        # Nobody's report is out: every past player of that role, whatever his report said later.
        role = code % 4
        self.active[4 * UNKNOWN:] = [active[done & (role == r)].mean() for r in range(4)]
        chance = self.before_report(df, view.at, self.active[code])
        chance = midweek.chances(view, df, last_game(df, view.at), chance)
        chance = self.starting(df, code, chance)
        # The clock alone doesn't make the list known. ESPN can be minutes late with it, and until a team has its inactives its report counts.
        # On 2026-12-27 a run 90 minutes before kickoff had LeQuint Allen at 77% two days after he was ruled out.
        # Any position counts: some teams leave out only linemen and defenders.
        lists = view.latest("rosters", ["game_id", "gsis_id"]).filter(pl.col("status") == "INA").select("game_id", "team", pl.lit(True).alias("named")).unique()
        named = df.select("game_id", "team").join(lists, on=["game_id", "team"], how="left", maintain_order="left")["named"].fill_null(False).to_numpy()
        known = (df["kickoff"].dt.epoch("s").to_numpy() - 90 * 60 <= view.at.timestamp()) & (done | named)
        df = df.with_columns(pl.Series("p_active", np.where(known, active.astype(float), chance)))
        if plays:
            asked = pl.col("gsis_id").replace_strict(plays, default=None, return_dtype=pl.Float64)
            df = df.with_columns(pl.when(~pl.col("played_game")).then(asked).fill_null(pl.col("p_active")).alias("p_active"))
        df = crowd(df)
        self.everyone = df.select("gsis_id", "group").unique("gsis_id", keep="last", maintain_order=True)
        fit = df.filter(pl.col("played_game") & (pl.col("status") == "ACT"))
        shares, self.table = np.zeros(len(df)), {}
        group = df["group"].to_numpy()
        for g in SKILL:
            x = fit.filter(pl.col("group") == g)
            model = Curve.fit(share_inputs(x), x["offense_pct"].to_numpy())
            m = group == g
            shares[m] = model.predict(share_inputs(df.filter(pl.col("group") == g)))
            guess = model.predict(share_inputs(x))
            self.table[g] = table(share_row(guess, x["last_partial"].to_numpy()), (1000 * x["offense_pct"]).round().cast(pl.Int64), 2 * SHARE_BINS, least=60, within=[np.arange(2 * SHARE_BINS) // 3, np.arange(2 * SHARE_BINS) % SHARE_BINS])
        starters = fit.filter((pl.col("group") == "QB") & pl.col("starts_at_qb"))
        # New or backup starters leave games early more often than established ones: rows are new, then established.
        settled = pl.col("share_usual").fill_null(0) >= ESTABLISHED
        self.table["QB"] = np.stack([points((1000 * starters.filter(m)["offense_pct"]).round().cast(pl.Int64)) for m in (~settled, settled)])
        shares[group == "QB"] = 0.97
        df = everyone = df.with_columns(pl.Series("snap_share", shares))
        past = df.filter(pl.col("played_game") & (pl.col("status") == "ACT")).with_columns(pl.Series("bin", share_bin(df.filter(pl.col("played_game") & (pl.col("status") == "ACT"))["snap_share"]) // 3))
        usual = past.group_by("group", "bin").agg(*[(pl.col(c).sum() / pl.col("offense_snaps").sum()).alias(f"role_{c}") for c in RATES])
        df = df.with_columns(pl.Series("bin", share_bin(df["snap_share"]) // 3)).join(usual, on=["group", "bin"], how="left", maintain_order="left")
        total = lambda name, weight: pl.col(name).fill_null(0) * pl.col(weight)
        long = {c: (total(f"long_{c}", f"weight_{c}") + k * pl.col(f"role_{c}")) / (total(f"longsnaps_{c}", f"weight_{c}") + k) for c, (_, k, _) in RATES.items()}
        df = df.with_columns([((total(f"m_{c}", "weight") + k * long[c]) / (total("m_offense_snaps", "weight") + k)).alias(f"{c}_per_snap") for c, (_, _, k) in RATES.items()])
        # With a regular out, the split of the runs in recent games says more than the player's own longer history.
        df = df.join(recent_runs(df), on=["game_id", "gsis_id"], how="left", maintain_order="left").filter(~pl.col("played_game"))
        df = df.join(regulars_out(view, everyone).with_columns(pl.lit(True).alias("regular_out")), on=["game_id", "team"], how="left", maintain_order="left").with_columns(pl.col("regular_out").fill_null(False))
        moved = (1 + RUN_PULL * pl.col("run_miss") / pl.col("run_part")).clip(0.25, 4)
        df = df.with_columns(pl.when("regular_out", pl.col("run_part") > 0).then(pl.col("carries_per_snap") * moved).otherwise("carries_per_snap").alias("carries_per_snap"))
        df = shared_out(df, self.trees(everyone))
        df = df.join(lead_back(everyone), on=["game_id", "gsis_id"], how="left", maintain_order="left").with_columns(pl.col("carries_per_snap") * pl.col("again").fill_null(1.0)).drop("again")
        # Share of the chances near the goal line, relative to his share everywhere.
        for c in RATES:
            typical = past.filter(pl.col("group").is_in(SKILL))[f"close_{c}"].sum() / past.filter(pl.col("group").is_in(SKILL))[c].sum()
            seen, normal = total(f"longclose_{c}", f"weight_{c}"), total(f"long_{c}", f"weight_{c}") * typical
            df = df.with_columns(((seen + CLOSE_PULL) / (normal + CLOSE_PULL)).alias(f"close_{c}_factor"))
        self.players = df
        kickers = view.latest("rosters", ["game_id", "gsis_id"]).filter((pl.col("position") == "K") & (pl.col("status") == "ACT") & (pl.col("season") == season))
        self.kickers = {(r["game_id"], r["team"]): {"gsis_id": r["gsis_id"], "full_name": r["full_name"]} for r in kickers.sort("gsis_id", descending=True).iter_rows(named=True)}

    @staticmethod
    def trees(everyone):
        """What split.py expects for every coming game's players, learned from the finished games in the same table."""
        d, names = split.columns(everyone)
        return split.predict(split.learn(d, names), d.filter(~pl.col("played_game")), names)

    def kicker(self, game_id, team):
        return self.kickers.get((game_id, team))

    def starting(self, df, code, chance):
        """`chance` with the quarterback who is to start put at a starter's, whatever he did last week, unless his club's report has something on him.

        That is the passer the books list or, once the report is out, the first on the club's chart of those not ruled out.
        Jameis Winston was the third man in week 10 of 2025 and started week 11."""
        able = pl.when((pl.col("group") == "QB") & ~pl.col("report").is_in(["out", "doubtful"])).then("depth")
        up = (able == able.min().over("game_id", "team")).fill_null(False) & pl.lit(pl.Series(code // 4 != UNKNOWN))
        named = pl.col("starts_at_qb").fill_null(False) & (pl.col("group") == "QB")
        well = (named | up) & (pl.col("report") == "none") & pl.col("practice").is_in(["none", "full"])
        return np.where(df.select(well).to_series().to_numpy(), np.maximum(chance, self.active[3]), chance)  # 3: a regular who is not on the report

    def before_report(self, df, at, chance):
        """Chances to play, with those of coming games whose injury report is not out taken from each player's last game."""
        rows = last_game(df, at)
        active = df.filter(pl.col("status") == "ACT").select("game_id", "team", "gsis_id", pl.lit(True).alias("on"))
        past = rows.filter("later").join(active, on=["game_id", "team", "gsis_id"], how="left")
        n = 4 * len(LAST) * AHEAD
        if not len(past):
            return chance
        # Players who left the roster or went on injured reserve in between count as not playing.
        self.back = rates(past["last_code"], past["on"].fill_null(False), n, k=20, within=[np.arange(n) // 4, np.arange(n) // (4 * len(LAST))])
        coming = df.select("game_id", "team", "gsis_id", "kickoff", "report", "practice", "played_game").with_columns(pl.Series("code", report_code(df) // 4))
        coming = coming.join(rows.filter(~pl.col("later")).select("game_id", "team", "gsis_id", "last_code"), on=["game_id", "team", "gsis_id"], how="left", maintain_order="left")
        early = np.array([at < final_injury_report(k) if not p else False for k, p in coming.select("kickoff", "played_game").iter_rows()])
        # Midweek a limited or missed practice without a game status is not the club's last word. Full practice, or no place on the report, says he is back.
        open_ = (coming["code"] == UNKNOWN).to_numpy() | (early & ((coming["report"] == "none") & coming["practice"].is_in(["limited", "dnp"])).to_numpy())
        known = coming["last_code"].is_not_null().to_numpy()
        last = coming["last_code"].fill_null(0).to_numpy()
        chance = np.where(open_ & known, self.back[last], chance)
        # The report is out and he is not on it. Whether he played last week still counts: a healthy scratch is often one again.
        off = df.with_columns(pl.Series("code", report_code(df) // 4)).filter(pl.col("code") == 0).select("game_id", "team", "gsis_id", (pl.col("status") == "ACT").alias("on"))
        past = rows.filter("later").join(off, on=["game_id", "team", "gsis_id"])
        if not len(past):
            return chance
        self.quiet = rates(past["last_code"], past["on"], n, k=20, within=[np.arange(n) // 4, np.arange(n) // (4 * len(LAST))])
        return np.where((coming["code"] == 0).to_numpy() & known, self.quiet[last], chance)

    def team(self, game_id, team):
        """Players for one side: quarterbacks first, in the order they would play."""
        d = self.players.filter((pl.col("game_id") == game_id) & (pl.col("team") == team) & (pl.col("p_active") > 0))
        qbs = d.filter(pl.col("group") == "QB").sort(pl.col("starts_at_qb").fill_null(False), -pl.col("depth").fill_null(9), pl.col("share_recent").fill_null(0), descending=True)
        rest = d.filter(pl.col("group") != "QB").sort("snap_share", "gsis_id", descending=True)
        picked = pl.concat([qbs.head(3), rest.head(SLOTS - 3)])
        everyone = self.players.filter((pl.col("game_id") == game_id) & (pl.col("team") == team))
        return picked.with_columns(pl.Series("reasons", [reasons(r, everyone) for r in picked.iter_rows(named=True)], dtype=pl.List(pl.String))), min(len(qbs), 3)


def reasons(r, team):
    """Plain sentences on what moves this player's projected role away from the usual one."""
    out, share = [], lambda x: f"{100 * x:.0f}%"
    if r["report"] != "none" or r["practice"] in ("limited", "dnp"):
        practice = {"dnp": "did not practice", "limited": "limited in practice", "full": "practiced in full", "none": "no practice status"}[r["practice"]]
        out.append(f"Listed {r['report']}, {practice}" if r["report"] != "none" else f"No injury status, {practice}")
        if r["p_active"] < 0.95:
            out.append(f"{share(r['p_active'])} chance to be active")
    missing = team.filter((pl.col("group") == r["group"]) & (pl.col("gsis_id") != r["gsis_id"]) & (pl.col("p_active") < 0.5) & (pl.col("share_usual").fill_null(0) >= 0.25))
    for m in missing.sort("share_usual", descending=True).head(3).iter_rows(named=True):
        out.append(f"{m['full_name']} {'is out' if m['p_active'] == 0 else 'is unlikely to play'}, usually {share(m['share_usual'])} of snaps")
    if r["group"] == "QB":
        return out + (["Expected to start"] if r["starts_at_qb"] else [])
    usual, last = r["share_usual"], r["share_last"]
    if r["last_partial"]:
        out.append(f"Played only {share(last)} of snaps last game against a usual {share(usual)}, treated as a partial game")
    elif usual is not None and abs(r["share_recent"] - r["share_long"]) >= 0.12:
        out.append(f"Role {'growing' if r['share_recent'] > r['share_long'] else 'shrinking'}: {share(r['share_recent'])} of snaps lately, {share(r['share_long'])} over the longer run")
    if r["missed_last"] and usual is not None:
        out.append("Missed the last game")
    if r["new_team"]:
        out.append("New team")
    if usual is None:
        out.append("No snaps on record, so the projection leans on the depth chart")
    return out


SLOTS = 18  # players tracked per team
