"""Who is out, for how long, and how the team has done with and without him. Only the game page reads this, never the model:
tests on past games found that a team's own games without a player say nothing the simulator doesn't already know.

A game counts as "without" a player when he took no snap on his side of the ball while the club had him on its books, and as
"with" when he played at least 40% of his usual share. Games he left early, or came into for a few plays, count as neither.
"""
from datetime import timedelta

import polars as pl

from ..features import context
from ..models.usage import PARTIAL

REGULAR = 0.45       # usual share of his side's snaps that earns a player his own row
YEAR, DAY = timedelta(days=365), timedelta(days=1)
AWAY = {"RES": "Injured reserve or another list", "PUP": "Physically unable to perform list", "SUS": "Suspended", "EXE": "Exempt list", "NWT": "Not with the team", "RSN": "Reserve list", "RSR": "Reserve list"}
ORDER = ("QB", "RB", "WR", "TE", "OL", "DL", "LB", "DB")
WORK = {"RB": "carries", "WR": "targets", "TE": "targets"}
LEAST_WORK = 2.0     # change per game in targets or carries worth naming a teammate for
LEAST_WITH = 2       # games played before the club's record with him is worth showing
MOST_NAMED = 3
OWNED = ["ACT", "INA", *AWAY]   # weeks on the practice squad or before a trade say nothing about being without him
c = pl.col


def side_of(group):
    return "defense" if group in ("DL", "LB", "DB") else "offense"


def team_games(view, season, team):
    """The club's finished games this season, oldest first: score, starting quarterback, and yards and plays on both sides."""
    snaps = view.read("snaps").select("game_id").unique()
    done = view.latest("results", ["game_id"]).filter((c("season") == season) & ((c("home_team") == team) | (c("away_team") == team))).join(snaps, on="game_id", how="semi")
    home = c("home_team") == team
    qb = view.latest("gameday", ["game_id"]).select("game_id", "home_qb_id", "away_qb_id")
    g = done.join(qb, on="game_id", how="left").select("game_id", "week", "kickoff", pl.when(home).then("home_score").otherwise("away_score").alias("points"), pl.when(home).then("away_score").otherwise("home_score").alias("allowed"),
                                                      pl.when(home).then("home_qb_id").otherwise("away_qb_id").alias("qb"))
    plays = view.read("plays").join(g.select("game_id"), on="game_id", how="semi").filter(c("play_type").is_in(["pass", "run"]) & (c("two_point_attempt").fill_null(0) == 0) & c("yards_gained").is_not_null())
    count = lambda side, name: plays.filter(c(side) == team).group_by("game_id").agg(pl.len().alias(f"{name}_plays"), c("yards_gained").sum().alias(f"{name}_yards"), c("pass").sum().alias(f"{name}_passes"))
    return g.join(count("posteam", "offense"), on="game_id", how="left").join(count("defteam", "defense"), on="game_id", how="left").sort("kickoff")


def summary(games, side):
    """How the club did in these games. None for no games."""
    if not len(games):
        return None
    plays, points, allowed = games[f"{side}_plays"].sum(), games["points"], games["allowed"]
    return {"games": len(games), "record": [int((points > allowed).sum()), int((points < allowed).sum()), int((points == allowed).sum())], "points": round(points.mean(), 1), "allowed": round(allowed.mean(), 1),
            "yards_per_play": round(games[f"{side}_yards"].sum() / plays, 1) if plays else None, "pass_share": round(games[f"{side}_passes"].sum() / plays, 3) if plays and side == "offense" else None}


def work(view, games, team):
    """Targets and carries of everyone who took an offensive snap in the club's games."""
    snaps = view.read("snaps").filter((c("team") == team) & (c("offense_snaps") > 0)).join(games.select("game_id"), on="game_id", how="semi").select("game_id", "gsis_id", "name")
    stats = view.read("player_week").select("game_id", "gsis_id", "targets", "carries")
    return snaps.join(stats, on=["game_id", "gsis_id"], how="left").with_columns(c("targets", "carries").cast(pl.Float64).fill_null(0))


def moved(log, stat, player, played, missed, here):
    """Teammates available now whose targets or carries per game differ most between the two kinds of games they played in."""
    d = log.filter((c("gsis_id") != player) & c("gsis_id").is_in(here))
    mean = lambda games, name: d.filter(c("game_id").is_in(games)).group_by("gsis_id").agg(c(stat).mean().alias(name), pl.len().alias(f"{name}_games"))
    names = d.group_by("gsis_id").agg(c("name").last())
    x = mean(missed, "without").join(mean(played, "with"), on="gsis_id").join(names, on="gsis_id").with_columns((c("without") - c("with")).alias("change"))
    x = x.filter(c("change").abs() >= LEAST_WORK).sort(c("change").abs(), "gsis_id", descending=[True, False]).head(MOST_NAMED).sort("change", descending=True)
    return [{"id": r["gsis_id"], "name": r["name"], "with": round(r["with"], 1), "with_games": r["with_games"], "without": round(r["without"], 1), "without_games": r["without_games"]} for r in x.iter_rows(named=True)]


def injury_names(view, players, season):
    """The newest named injury for each player this season: the club's reports first, then ESPN's feed for players on reserve."""
    named = view.read("injuries").filter((c("season") == season) & c("gsis_id").is_in(players) & c("report_primary_injury").is_not_null()).sort("as_of", maintain_order=True)
    out = {p: (i, at) for p, i, at in named.select("gsis_id", "report_primary_injury", "as_of").iter_rows()}
    try:
        news = view.read("news").filter(c("gsis_id").is_in(players) & c("injury").is_not_null())
    except FileNotFoundError:   # stores built without the live inputs have no such table
        return {p: i for p, (i, _) in out.items()}
    for p, i, at in news.sort("as_of", maintain_order=True).select("gsis_id", "injury", "as_of").iter_rows():
        if p not in out or at > out[p][1]:
            out[p] = (i, at)
    return {p: i for p, (i, _) in out.items()}


def unavailable(view, game_id, team):
    """Everyone the club won't have, and in what way: ruled out, doubtful, on a reserve list, or inactive with an injury report."""
    roster = view.latest("rosters", ["game_id", "gsis_id"]).filter((c("game_id") == game_id) & (c("team") == team)).select("gsis_id", "full_name", "position", "status")
    report = context.injury_report(view, game_id).filter(c("team") == team).select("gsis_id", "report_status", "practice_status")
    d = roster.join(report, on="gsis_id", how="left")
    listed = c("report_status").is_in(["Out", "Doubtful"])
    # Healthy players are inactive every week too, so an inactive one counts only with an injury report behind him.
    hurt = c("report_status").is_not_null() | c("practice_status").is_in(["Did Not Participate In Practice", "Limited Participation in Practice"])
    label = pl.when(c("status").is_in(list(AWAY))).then(c("status").replace_strict(AWAY, default=None)).when((c("status") == "INA") & hurt).then(pl.lit("Inactive")).when((c("status") == "ACT") & listed).then("report_status")
    return d.with_columns(label.alias("label")).drop_nulls("label"), roster.filter(c("status") == "ACT")["gsis_id"]


def usual_role(view, players):
    """For each player with snaps in the last year: position, usual share of his side's snaps, and games as a regular."""
    share = pl.max_horizontal("offense_pct", "defense_pct").cast(pl.Float64)
    s = view.read("snaps").filter(c("gsis_id").is_in(players) & (c("kickoff") > view.at - YEAR)).with_columns(share.alias("share")).filter(c("share") > 0).sort("kickoff")
    return {r["gsis_id"]: r for r in s.group_by("gsis_id").agg(c("position").last(), c("share").tail(5).median().alias("usual"), (c("share") >= REGULAR).sum().alias("starts")).iter_rows(named=True)}


def team_out(view, game, team):
    """{"games": finished this season, "named": whether the club has said who is out, "players": regulars who are out, "long": regulars who
    hardly played for the club this season, "others": names of the rest who are newly ruled out}."""
    gone, here = unavailable(view, game["game_id"], team)
    games, roles = team_games(view, game["season"], team), usual_role(view, gone["gsis_id"].to_list())
    injuries, log = injury_names(view, gone["gsis_id"].to_list(), game["season"]), work(view, games, team)
    here = [p for p in here if p not in set(gone["gsis_id"])]
    booked = view.latest("rosters", ["game_id", "gsis_id"]).filter((c("team") == team) & c("status").is_in(OWNED)).join(games.select("game_id"), on="game_id", how="semi").select("game_id", "gsis_id")
    snaps = view.read("snaps").filter(c("team") == team).join(games.select("game_id"), on="game_id", how="semi")
    main = games["qb"].drop_nulls().mode().sort()
    players, long, others = [], [], []
    for r in gone.sort("full_name").iter_rows(named=True):
        p, role = r["gsis_id"], roles.get(r["gsis_id"])
        group = context.LINE.get((role["position"] if role else r["position"]).split("/")[0])
        if not role or role["usual"] < REGULAR or role["starts"] < 2 or group not in ORDER:
            if r["label"] in ("Out", "Doubtful", "Inactive"):
                others.append(r["full_name"])
            continue
        side = side_of(group)
        mine = games.join(booked.filter(c("gsis_id") == p), on="game_id", how="semi").join(snaps.filter(c("gsis_id") == p).select("game_id", c(f"{side}_pct").cast(pl.Float64).alias("share")), on="game_id", how="left").with_columns(c("share").fill_null(0.0)).sort("kickoff")
        took, missed, played = mine.filter(c("share") > 0), mine.filter(c("share") == 0), mine.filter(c("share") >= PARTIAL * role["usual"])
        last = took.row(-1, named=True) if len(took) else None
        x = {"id": p, "name": r["full_name"], "pos": role["position"], "group": group, "status": r["label"], "injury": injuries.get(p), "usual": round(role["usual"], 3),
             # Games in a row he has missed up to now, not counting this one.
             "missed": len(mine.filter(c("kickoff") > last["kickoff"])) if last else len(mine), "last_week": last["week"] if last else None,
             "with": summary(played, side), "without": summary(missed, side), "neither": len(mine) - len(played) - len(missed)}
        if len(played) < LEAST_WITH:
            long.append({k: x[k] for k in ("id", "name", "pos", "status", "injury", "missed", "last_week")})
            continue
        if group != "QB" and len(main) and len(missed):
            x["other_qb"] = len(missed.filter(c("qb") != main[0]))
        if stat := WORK.get(group):
            own = log.filter((c("gsis_id") == p) & c("game_id").is_in(played["game_id"].to_list()))
            x["work"] = {"stat": stat, "own": round(own[stat].mean(), 1) if len(own) else None,
                         "moved": moved(log, stat, p, played["game_id"].to_list(), missed["game_id"].to_list(), here) if len(missed) else []}
        players.append(x)
    players.sort(key=lambda x: (ORDER.index(x["group"]), -x["usual"], x["name"]))
    named = game["kickoff"] - view.at <= DAY or bool(context.injury_report(view, game["game_id"]).filter(c("team") == team)["report_status"].is_not_null().any())
    return {"games": len(games), "named": named, "players": players, "long": long, "others": others}


def build(view, game):
    """The `absent` part of a game file."""
    return {w: team_out(view, game, game[f"{w}_team"]) for w in ("home", "away")}
