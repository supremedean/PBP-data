"""How each player differs from what his team usually gets, on the same logit scale as the team effects.

A play's surplus over the league is first credited to the two teams. What is left belongs to the passer, the runner or the
receiver, and is pulled toward zero until he has built up evidence. If a star sits, the players who remain are the ones who
were below the team's usual level, so the offense drops without any extra rule.
"""
import numpy as np
import polars as pl

from .teams import surplus

ROLE = {"qb": "passer_player_id", "rec": "receiver_player_id", "run": "rusher_player_id"}
# role -> model -> (half-life in weeks, evidence that pulls toward the starting value). Chosen on 2021 to 2023.
SETTINGS = {
    "qb": {"complete": (150, 320), "after_catch": (20, 380), "intercept": (20, 38), "sack": (150, 54), "scramble": (60, 5), "air": (20, 280)},
    "rec": {"air": (150, 5.3), "complete": (60, 47), "after_catch": (60, 7.8)},
    "run": {"run_yards": (60, 35)},
}
# How passers with little history did against their team's usual level, fading out over their first games.
NEWCOMER = {"complete": -0.20, "after_catch": -0.11, "intercept": 0.40, "sack": 0.20, "scramble": 0.10, "air": -0.07}
NEWCOMER_GAMES = 5
LINEUP_HALF_LIFE = 10  # weeks
# The league tables already contain the mix of deep and short targets. Giving each receiver their own depth on top of that adds
# about 0.7 points and 4 passing yards per game that are not real, and this takes them back out. Measured on 2021 to 2023.
MIX = {("rec", "after_catch"): -0.06}
PER_GAME = {"complete": 5.0, "after_catch": 6.0, "intercept": 0.6, "sack": 1.7, "scramble": 1.3, "air": 9.0}  # evidence in a full game


def player_rows(plays, p):
    """The surplus added up by game, role and player."""
    s, out = surplus(plays, p), []
    when = plays.group_by("game_id").agg(pl.col("season").first(), pl.col("week").first(), pl.col("kickoff").first(), pl.col("home_team").first())
    use = {"qb": ["complete", "intercept", "sack", "scramble", "air", "after_catch"], "rec": ["air", "complete", "intercept", "after_catch"], "run": ["run_yards"]}
    for role, names in use.items():
        for name in names:
            d = s[name].rename({ROLE[role]: "gsis_id"}).filter(pl.col("gsis_id").is_not_null())
            out.append(d.group_by("game_id", "posteam", "defteam", "gsis_id").agg(pl.col("r").sum(), pl.col("w").sum()).with_columns(pl.lit(role).alias("role"), pl.lit(name).alias("model")))
    return pl.concat(out).join(when, on="game_id").sort("kickoff", "game_id", "gsis_id", "role", "model")


def player_effects(plays, p, effects, at, groups):
    """Shifts by (role, model, player), and the usual lineup's average by (role, model, team), from plays public at `at`.

    groups: player id -> position group.
    """
    rows = player_rows(plays, p)
    team = {}
    for name, e in effects.items():
        o, d = (rows[c].replace_strict(e[s], default=0.0, return_dtype=pl.Float64).to_numpy() for c, s in (("posteam", "off"), ("defteam", "def")))
        team[name] = o + d + e["drift"] + np.where(rows["posteam"] == rows["home_team"], 0.5, -0.5) * e["home"]
    model = rows["model"].to_numpy()
    known = np.zeros(len(rows))
    for name in np.unique(model):
        known[model == name] = team[name][model == name]
    rows = rows.with_columns((pl.col("r") - pl.col("w") * pl.Series(known)).alias("r"), ((pl.lit(at) - pl.col("kickoff")).dt.total_seconds() / (7 * 86400)).alias("age"),
                             pl.col("gsis_id").replace_strict(groups, default="other", return_dtype=pl.String).alias("group"))
    out = {}
    # The team effects already contain whoever has been playing. This is that mix, so a lineup only moves its team when it changes.
    lineup = {}
    for (role, name), d in rows.group_by("role", "model", maintain_order=True):
        if name not in SETTINGS[role]:
            continue
        half_life, pull = SETTINGS[role][name]
        fade = 0.5 ** (pl.col("age") / half_life)
        s = d.with_columns((pl.col("r") * fade).alias("r"), (pl.col("w") * fade).alias("w")).group_by("gsis_id", maintain_order=True).agg(pl.col("group").first(), pl.col("r").sum(), pl.col("w").sum())
        if role == "qb":
            # A quarterback with little history is assumed to play like the average newcomer did.
            fresh = (1 - s["w"].to_numpy() / (NEWCOMER_GAMES * PER_GAME[name])).clip(0, 1) * NEWCOMER.get(name, 0)
            out[(role, name, None)] = NEWCOMER.get(name, 0.0)
        else:
            mean = s.group_by("group").agg((pl.col("r").sum() / pl.col("w").sum()).alias("mean"))
            out.update({(role, name, g): m for g, m in mean.iter_rows()})
            fresh = s.join(mean, on="group", how="left", maintain_order="left")["mean"].to_numpy()
        shift = (s["r"].to_numpy() + pull * fresh) / (s["w"].to_numpy() + pull)
        out.update({(role, name, i): v for i, v in zip(s["gsis_id"], shift)})
        mix = d.with_columns((pl.col("w") * 0.5 ** (pl.col("age") / LINEUP_HALF_LIFE)).alias("w"), pl.col("gsis_id").replace_strict(dict(zip(s["gsis_id"], shift)), return_dtype=pl.Float64).alias("shift"))
        lineup.update({(role, name, t): v for t, v in mix.group_by("posteam", maintain_order=True).agg((pl.col("shift") * pl.col("w")).sum() / (pl.col("w").sum() + 1e-9)).iter_rows()})
    # Sums run on several threads, so the last digit can differ from run to run. Rounding keeps results identical.
    return tuple({k: round(float(v), 9) for k, v in d.items()} for d in (out, lineup))


def lookup(effects, role, name, player, group):
    """A player's shift, or what is typical for someone of his position nobody has seen yet."""
    return effects.get((role, name, player), effects.get((role, name, None if role == "qb" else group), 0.0))
