"""Player usage, weighted by snaps: six snaps of evidence count as six snaps, not as a game."""
import polars as pl

HALF_LIFE_GAMES = 5.0    # starting value; Phase 4 fits it
PRIOR_SNAPS = 150.0      # how many snaps of the position's average each player starts with
PARTIAL = 0.40           # a game under this share of his usual snaps is a partial game
LOOKBACK_DAYS = 550      # this season and last
GROUPS = {"QB": "QB", "RB": "RB", "FB": "RB", "HB": "RB", "WR": "WR", "TE": "TE"}
OPPS = {"pass_att": "attempts", "carries": "carries", "targets": "targets"}
YIELDS = {"completions": ("completions", "attempts"), "pass_yards": ("passing_yards", "attempts"), "rush_yards": ("rushing_yards", "carries"),
          "catches": ("receptions", "targets"), "rec_yards": ("receiving_yards", "targets"), "air_yards": ("receiving_air_yards", "targets")}


def game_log(view):
    """Every game a skill player took an offensive snap in, with zeros when he recorded nothing."""
    snaps = view.read("snaps").filter((pl.col("offense_snaps") > 0) & pl.col("position").is_in(list(GROUPS)) & (pl.col("kickoff") > view.at - pl.duration(days=LOOKBACK_DAYS)))
    stats = view.read("player_week").drop("kickoff", "as_of", "season", "week", "team", "opp")
    log = snaps.join(stats, on=["game_id", "gsis_id"], how="left").with_columns(pl.col("position").replace_strict(GROUPS).alias("group"))
    used = sorted({c for c in OPPS.values()} | {c for pair in YIELDS.values() for c in pair})
    return log.with_columns(pl.col(c).fill_null(0) for c in used).sort("gsis_id", "kickoff")


def usage(view, half_life=HALF_LIFE_GAMES, prior=PRIOR_SNAPS):
    """One row per player: recent snap share, per-snap opportunity rates and per-opportunity yields."""
    log = game_log(view).with_columns(
        pl.col("team").last().over("gsis_id").alias("last_team"),
        (pl.len().over("gsis_id") - 1 - pl.int_range(pl.len()).over("gsis_id")).alias("back"))
    # A median ignores one short game, so it says what "usual" is without knowing which game was short.
    log = log.with_columns(pl.col("offense_pct").shift(1).rolling_median(5, min_samples=3).over("gsis_id").alias("usual_before"))
    log = log.with_columns(((pl.col("offense_pct") < PARTIAL * pl.col("usual_before")) & (pl.col("usual_before") >= 0.35)).fill_null(False).alias("partial"),
                           (0.5 ** (pl.col("back") / half_life)).alias("w"))
    s = (pl.col("w") * pl.col("offense_snaps"))
    position = log.group_by("group").agg(
        *[((pl.col("w") * pl.col(c)).sum() / s.sum()).alias(f"{n}_prior") for n, c in OPPS.items()],
        *[((pl.col("w") * pl.col(a)).sum() / (pl.col("w") * pl.col(b)).sum()).alias(f"{n}_prior") for n, (a, b) in YIELDS.items()],
        *[((pl.col("w") * pl.col(c)).sum() / s.sum()).alias(f"{c}_per_snap") for c in set(OPPS.values())])
    here = pl.col("team") == pl.col("last_team")
    per = log.group_by("gsis_id").agg(
        pl.col("name").last(), pl.col("group").last(), pl.col("last_team").last(), pl.len().alias("games"), here.sum().alias("games_with_team"), pl.col("kickoff").last().alias("last_game"),
        pl.col("offense_snaps").sum().alias("snaps"), pl.col("offense_pct").last().alias("snap_share_last"), pl.col("partial").last().alias("last_partial"),
        pl.col("offense_pct").filter(here).tail(4).mean().alias("snap_share_last4"), pl.col("offense_pct").filter(here).tail(5).median().alias("snap_share_usual"),
        ((pl.col("w") * pl.col("offense_pct")).filter(here).sum() / pl.col("w").filter(here).sum()).alias("snap_share"),
        s.sum().alias("snap_weight"), *[(pl.col("w") * pl.col(c)).sum().alias(f"{c}_sum") for c in {*OPPS.values(), *(x for p in YIELDS.values() for x in p)}])
    per = per.join(position, on="group", how="left")
    rate = [((pl.col(f"{c}_sum") + prior * pl.col(f"{n}_prior")) / (pl.col("snap_weight") + prior)).alias(f"{n}_per_snap") for n, c in OPPS.items()]
    # The position's own opportunities in that many snaps are the prior for what each one is worth.
    worth = [((pl.col(f"{a}_sum") + prior * pl.col(f"{b}_per_snap") * pl.col(f"{n}_prior")) / (pl.col(f"{b}_sum") + prior * pl.col(f"{b}_per_snap"))).fill_nan(None).alias(f"{n}_per_{b}") for n, (a, b) in YIELDS.items()]
    keep = ["gsis_id", "name", "group", "last_team", "games", "games_with_team", "last_game", "snaps", "snap_share", "snap_share_last", "snap_share_last4", "snap_share_usual", "last_partial"]
    return per.select(*keep, *rate, *worth).sort("gsis_id")


def team_players(view, game_id, team, use=None):
    """Skill players who could play for one team, with usage, depth rank and injury status."""
    use = usage(view) if use is None else use
    roster = view.latest("rosters", ["game_id", "gsis_id"]).filter((pl.col("game_id") == game_id) & (pl.col("team") == team))
    if not len(roster):  # Before the week's roster is out, use the club's most recent one.
        past = view.latest("rosters", ["game_id", "gsis_id"]).filter(pl.col("team") == team)
        roster = past.filter(pl.col("game_id") == past.sort("as_of")["game_id"][-1]) if len(past) else past
    roster = roster.filter(pl.col("status").is_in(["ACT", "INA", "RES"]) & pl.col("position").is_in(list(GROUPS))).select("gsis_id", pl.col("full_name").alias("roster_name"), "position", pl.col("status").alias("roster_status"))
    # Two seasons share this table in different layouts, so only the newest chart counts.
    depth = view.read("depth").filter(pl.col("team") == team)
    depth = depth.filter(pl.col("as_of") == pl.col("as_of").max()).group_by("gsis_id").agg(pl.col("rank").min().alias("depth_rank"))
    hurt = injury_report(view, game_id).filter(pl.col("team") == team).select("gsis_id", "report_status", "practice_status", "report_primary_injury")
    df = roster.join(use, on="gsis_id", how="left").join(depth, on="gsis_id", how="left").join(hurt, on="gsis_id", how="left")
    reasons = pl.concat_list(
        pl.when(pl.col("games").is_null()).then(pl.lit("no NFL snaps in the last two seasons")),
        pl.when(pl.col("last_team").is_not_null() & (pl.col("last_team") != team)).then(pl.lit("new team")),
        pl.when(pl.col("last_partial").fill_null(False)).then(pl.lit("short last game")),
        pl.when(pl.col("roster_status") == "INA").then(pl.lit("inactive")), pl.when(pl.col("roster_status") == "RES").then(pl.lit("on reserve")),
        pl.when(pl.col("report_status").is_not_null()).then(pl.lit("listed ") + pl.col("report_status").str.to_lowercase())).list.drop_nulls()
    return df.with_columns(pl.lit(team).alias("team"), pl.coalesce("name", "roster_name").alias("name"), pl.coalesce("group", pl.col("position").replace_strict(GROUPS)).alias("group"), reasons.alias("reasons")).drop("roster_name").sort("gsis_id")


def injury_report(view, game_id):
    return view.latest("injuries", ["game_id", "gsis_id"]).filter(pl.col("game_id") == game_id)
