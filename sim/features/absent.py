"""Regular starters who are not available, by position group, for many games at once.

Three ways to count, all from what was public at each game's own moment:

listed  starters ruled out or doubtful on the injury report, the same count as context.absences
fresh   everyone unavailable, injured reserve and inactives included, each worth the share of the team's recent snaps he
        played. Someone gone for a while counts for less, because the team's rating already reflects playing without him.
net     how many starters are missing now, less the team's own recent average. Negative when starters come back.
"""
from datetime import timedelta

import polars as pl

from ..ingest.store import AS_OF
from .context import LINE

GROUPS = ("OL", "DL", "LB", "DB")
KINDS = ("listed", "fresh", "net")
WINDOW = timedelta(days=365)
LISTED_WINDOW = timedelta(days=60)
HALF_LIFE = 10       # weeks, the same as for the usual lineup in models/players.py
DAY = timedelta(hours=24)
REGULAR = 0.5        # share of his side's snaps
# On the club's books but not playing. Players who were cut, traded or retired are roster changes, not absences.
AWAY = ["INA", "RES", "PUP", "SUS", "EXE", "NWT", "RSR", "RSN"]
GAME = ["game_id", "team"]


def newest(table, games, columns):
    """The last version of each player's row that was public at each game's moment."""
    d = table.join(games.select(*GAME, "at"), on=GAME).filter(pl.col("as_of") <= pl.col("at"))
    return d.sort("as_of", maintain_order=True).unique([*GAME, "gsis_id"], keep="last", maintain_order=True).select(*GAME, "gsis_id", *columns)


def statuses(rosters, games):
    """Roster status for each game. Until a week's roster is out, long absences such as injured reserve carry over from the club's last one."""
    out = newest(rosters, games, ["status"])
    waiting = games.join(out.select(GAME).unique(), on=GAME, how="anti")
    last = rosters.join(waiting.select("team", "at", pl.col("game_id").alias("for")), on="team").filter((pl.col("as_of") <= pl.col("at")) & (pl.col("as_of") > pl.col("at") - LISTED_WINDOW))
    last = last.filter(pl.col("game_id") == pl.col("game_id").sort_by("as_of").last().over("for", "team")).sort("as_of", maintain_order=True).unique(["for", "team", "gsis_id"], keep="last", maintain_order=True)
    # Sitting out one game says nothing about the next.
    last = last.select(pl.col("for").alias("game_id"), "team", "gsis_id", pl.col("status").replace("INA", "ACT"))
    return pl.concat([out, last])


def past_snaps(snaps, games):
    """Each game paired with everything its team's linemen and defenders played in the year before."""
    side = pl.max_horizontal("offense_pct", "defense_pct").cast(pl.Float64)
    # Some players carry two positions, such as G/T. The first one counts.
    group = pl.col("position").str.split("/").list.first().replace_strict(LINE, default=None, return_dtype=pl.String)
    s = snaps.select("team", "gsis_id", group.alias("group"), side.alias("share"), pl.col("kickoff").alias("then"), pl.col("as_of")).filter(pl.col("group").is_in(GROUPS))
    d = games.select(*GAME, "at").join(s, on="team").filter((pl.col("as_of") <= pl.col("at")) & (pl.col("then") > pl.col("at") - WINDOW))
    return d.with_columns((0.5 ** ((pl.col("at") - pl.col("then")).dt.total_seconds() / (7 * 86400 * HALF_LIFE))).alias("fade"))


def absent(games, snaps, rosters, injuries):
    """games: game_id, team, kickoff, at. Returns one row per game and team with `<kind>_<group>` columns, and `known`:
    whether the team has said who is out, which counts as true from the day before the game.

    `net` compares with the earlier rows of `games` for the same team, so pass the team's last year of games as well.
    """
    d = past_snaps(snaps, games)
    status = statuses(rosters, games)
    report = newest(injuries, games, ["report_status"])
    team = d.select(*GAME, "then", "fade").unique().group_by(GAME).agg(pl.col("fade").sum().alias("all"))
    regular = pl.col("share") >= REGULAR
    who = d.sort("then").group_by(*GAME, "gsis_id").agg(
        pl.col("group").last(), pl.col("share").filter(pl.col("share") > 0).tail(5).median().alias("usual"), (pl.col("share") * pl.col("fade")).sum().alias("seen"),
        regular.sum().alias("starts"), (regular & (pl.col("then") > pl.col("at") - LISTED_WINDOW)).sum().alias("starts_lately"))
    who = who.join(team, on=GAME).join(status, on=[*GAME, "gsis_id"], how="left").join(report, on=[*GAME, "gsis_id"], how="left")
    ruled_out = pl.col("report_status").is_in(["Out", "Doubtful"]).fill_null(False)
    away = (pl.col("status").is_in(AWAY).fill_null(False) | ruled_out) & (pl.col("usual") >= REGULAR) & (pl.col("starts") >= 2)
    who = who.with_columns((ruled_out & (pl.col("starts_lately") >= 2)).cast(pl.Float64).alias("listed"),
                           (away * pl.col("seen") / pl.col("all")).alias("fresh"), (away * pl.col("usual")).alias("now"))
    out = games.select(*GAME, "kickoff", "at").sort("kickoff", "game_id", "team")
    for g in GROUPS:
        some = who.filter(pl.col("group") == g).group_by(GAME).agg(*[pl.col(k).sum().alias(f"{k}_{g}") for k in ("listed", "fresh", "now")])
        out = out.join(some, on=GAME, how="left", maintain_order="left")
    out = out.with_columns(pl.col("^(listed|fresh|now)_.*$").fill_null(0.0))
    pairs = out.select(*GAME, "at").join(out.select("team", pl.col("kickoff").alias("then"), "^now_.*$"), on="team").filter((pl.col("then") < pl.col("at") - timedelta(hours=12)) & (pl.col("then") > pl.col("at") - WINDOW))
    fade = 0.5 ** ((pl.col("at") - pl.col("then")).dt.total_seconds() / (7 * 86400 * HALF_LIFE))
    usual = pairs.group_by(GAME).agg(*[((pl.col(f"now_{g}") * fade).sum() / fade.sum()).alias(f"was_{g}") for g in GROUPS])
    out = out.join(usual, on=GAME, how="left", maintain_order="left")
    out = out.with_columns(*[(pl.col(f"now_{g}") - pl.col(f"was_{g}")).fill_null(0.0).alias(f"net_{g}") for g in GROUPS]).drop("^(now|was)_.*$")
    # Sums run on several threads, so the last digit can differ from run to run. Rounding keeps results identical.
    out = out.with_columns(pl.col("^(listed|fresh|net)_.*$").round(9))
    named = report.filter(pl.col("report_status").is_not_null()).select(GAME).unique().with_columns(pl.lit(True).alias("named"))
    out = out.join(named, on=GAME, how="left", maintain_order="left")
    return out.with_columns((pl.col("named").fill_null(False) | (pl.col("kickoff") - pl.col("at") <= DAY)).alias("known")).drop("named")


def both_teams(schedule):
    return pl.concat([schedule.select("game_id", pl.col(c).alias("team"), "kickoff") for c in ("home_team", "away_team")])


def history(store, before=timedelta(hours=1)):
    """Every game in the store, each seen from `before` its own kickoff."""
    games = both_teams(store.table("schedule").unique("game_id", keep="last")).with_columns((pl.col("kickoff") - before).cast(AS_OF).alias("at"))
    return absent(games, store.table("snaps"), store.table("rosters"), store.table("injuries"))


def missing(view, game):
    """The same counts for one coming game, seen from the view's moment. One row per team."""
    teams = [game["home_team"], game["away_team"]]
    games = both_teams(view.latest("schedule", ["game_id"])).filter(pl.col("team").is_in(teams) & (pl.col("kickoff") <= game["kickoff"]) & (pl.col("kickoff") > view.at - WINDOW - timedelta(days=30)))
    games = games.with_columns(pl.when(pl.col("game_id") == game["game_id"]).then(pl.lit(view.at)).otherwise(pl.col("kickoff") - timedelta(hours=1)).cast(AS_OF).alias("at"))
    ours = lambda name: view.read(name).filter(pl.col("team").is_in(teams))
    return absent(games, ours("snaps"), ours("rosters"), ours("injuries")).filter(pl.col("game_id") == game["game_id"])
