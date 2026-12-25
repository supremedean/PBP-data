"""Venue, rest, travel, weather, market and injury counts for one game."""
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt
from zoneinfo import ZoneInfo

import polars as pl

from ..ingest.weather import stadiums
from .player import injury_report

LINE = {"T": "OL", "G": "OL", "C": "OL", "OL": "OL", "OT": "OL", "OG": "OL", "DE": "DL", "DT": "DL", "NT": "DL", "DL": "DL", "LB": "LB", "OLB": "LB", "ILB": "LB", "MLB": "LB",
        "CB": "DB", "S": "DB", "SS": "DB", "FS": "DB", "DB": "DB", "SAF": "DB", "QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE", "K": "K", "P": "P"}


def km(a, b):
    la, lo, lb, lp = (radians(float(x)) for x in (a["lat"], a["lon"], b["lat"], b["lon"]))
    return 12742 * asin(sqrt(sin((lb - la) / 2) ** 2 + cos(la) * cos(lb) * sin((lp - lo) / 2) ** 2))


def home_stadium(view, team, season):
    """Where the club played most of its listed home games, from schedules public at the time."""
    s = view.read("schedule").filter((pl.col("home_team") == team) & (pl.col("season") == season) & (pl.col("location") == "Home") & (pl.col("game_type") == "REG"))
    return s["stadium_id"].mode().sort()[0] if len(s) else None


def venue(view, game):
    places = stadiums()
    here = places.get(game["stadium_id"])
    out = {"stadium_id": game["stadium_id"], "neutral": game["location"] == "Neutral", "home_rest": game["home_rest"], "away_rest": game["away_rest"], "known_venue": here is not None}
    if not here:
        return out
    out |= {"stadium": here["name"], "altitude_m": float(here["altitude_m"]), "surface": here["surface"], "roof": here["roof"]}
    for side in ("home", "away"):
        base = places.get(home_stadium(view, game[f"{side}_team"], game["season"]))
        if base:
            shift = lambda p: game["kickoff"].astimezone(ZoneInfo(p["tz"])).utcoffset().total_seconds() / 3600
            out[f"{side}_travel_km"], out[f"{side}_hours_shift"] = round(km(base, here)), shift(here) - shift(base)
    if here["roof"] == "retractable":
        day = view.read("gameday").filter(pl.col("game_id") == game["game_id"])
        if len(day) and day["roof"][0] in ("open", "closed"):
            out["p_roof_open"] = float(day["roof"][0] == "open")
        else:  # Not announced: how often this roof has been open, pulled toward all retractable roofs.
            past = view.read("results").filter(pl.col("roof").is_in(["open", "closed"])).join(view.read("schedule").select("game_id", "stadium_id"), on="game_id")
            is_open, own = past["roof"] == "open", past.filter(pl.col("stadium_id") == game["stadium_id"])["roof"] == "open"
            base = float(is_open.mean()) if len(past) else 0.25
            out["p_roof_open"] = (float(own.sum()) + 8 * base) / (len(own) + 8)
    else:
        out["p_roof_open"] = 0.0 if here["roof"] == "dome" else 1.0
    return out


def forecast(view, game, place):
    if place.get("roof") == "dome":
        return {"source": "indoors"}
    w = view.read("weather").filter((pl.col("game_id") == game["game_id"]) & (pl.col("kind") != "stitched")).sort("as_of")
    if not len(w):
        return {"source": "none"}
    r = w.row(-1, named=True)
    return {"source": r["kind"], "as_of": r["as_of"], **{k: r[k] for k in ("temp_c", "wind_kmh", "gust_kmh", "precip_mm", "snow_cm")}}


def market(view, game_id):
    m = view.latest("lines", ["game_id"]).filter(pl.col("game_id") == game_id)
    if not len(m):
        return {"source": "none"}
    r = m.row(0, named=True)  # nflverse: a positive spread_line means the home team is favored.
    return {"source": "nflverse", "as_of": r["as_of"], "home_by": r["spread_line"], "total": r["total_line"], "home_points": (r["total_line"] + r["spread_line"]) / 2,
            "away_points": (r["total_line"] - r["spread_line"]) / 2, "home_moneyline": r["home_moneyline"], "away_moneyline": r["away_moneyline"]}


def absences(view, game_id, team):
    """Regular starters listed out or doubtful, by position group. A starter took half his side's snaps in the last month."""
    out = injury_report(view, game_id).filter((pl.col("team") == team) & pl.col("report_status").is_in(["Out", "Doubtful"]))["gsis_id"]
    recent = view.read("snaps").filter((pl.col("team") == team) & (pl.col("kickoff") > view.at - timedelta(days=60)) & (pl.max_horizontal("offense_pct", "defense_pct") >= 0.5))
    starters = recent.group_by("gsis_id").agg(pl.len().alias("n"), pl.col("position").last()).filter(pl.col("n") >= 2)
    counts = {g: 0 for g in ("QB", "RB", "WR", "TE", "OL", "DL", "LB", "DB")}
    for pos in starters.filter(pl.col("gsis_id").is_in(out.implode()))["position"]:
        if LINE.get(pos) in counts:
            counts[LINE[pos]] += 1
    return counts
