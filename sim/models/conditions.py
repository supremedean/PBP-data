"""What weather, venue and rest do to each step of a play, as shifts the engine can add to its team shifts.

    shifts(view, game, sims, seed)     name -> (2, sims), rows are [home offense, away offense]
    project(view, game, sims, seed)    the same, plus their average, the points they are worth and the weather used

Everything comes from sim/params/conditions.json, fitted by sim.backtest.conditions. Shifts are measured from an average
recent game, so over a normal slate they come to about zero. Each sim draws its own roof state and its own weather around the
forecast, because a forecast is not the weather.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from ..features.context import forecast, home_stadium, venue
from ..ingest.weather import stadiums

PATH = Path(__file__).resolve().parents[1] / "params" / "conditions.json"
WEATHER = ["outdoors", "wind", "cold", "heat", "wet"]
BOTH = ["altitude", "turf", "short_week", "neutral"]        # the same for both teams
EDGE = ["altitude_edge", "rest_edge", "bye_edge", "zones_edge", "early_edge"]  # what the offense has less what the defense has
HIGH = 1000  # metres; only Denver and Mexico City are above this


def weather_terms(outdoors, temp_f, wind_mph, wet):
    """All zero indoors. Wind is per 10 mph; cold and heat are per 10 degrees F below 45 and above 75."""
    return {"outdoors": outdoors, "wind": outdoors * wind_mph / 10, "cold": outdoors * np.maximum(45 - temp_f, 0) / 10, "heat": outdoors * np.maximum(temp_f - 75, 0) / 10, "wet": outdoors * wet}


def side_terms(here, home_base, away_base, kickoff, home_rest, away_rest, neutral):
    """Terms that do not depend on the weather, each as [home offense, away offense]."""
    offset = lambda p: kickoff.astimezone(ZoneInfo(p["tz"])).utcoffset().total_seconds() / 3600
    rest, bases, high = (home_rest, away_rest), (home_base, away_base), float(here["altitude_m"]) > HIGH
    both, edge = lambda x: np.full(2, float(x)), lambda f: np.array([f(0) - f(1), f(1) - f(0)], float)
    return {"altitude": both(high * float(here["altitude_m"]) / 1000), "turf": both(here["surface"] == "turf"), "short_week": both(max(rest) <= 5), "neutral": both(neutral),
            "altitude_edge": edge(lambda i: -float(high and float(bases[i]["altitude_m"]) <= HIGH)), "rest_edge": edge(lambda i: np.clip(rest[i], 4, 14) / 7), "bye_edge": edge(lambda i: float(rest[i] >= 13)),
            "zones_edge": edge(lambda i: abs((offset(here) - offset(bases[i]) + 12) % 24 - 12)), "early_edge": edge(lambda i: float(kickoff.astimezone(ZoneInfo(bases[i]["tz"])).hour < 11))}


def expected(cal, w):
    """Stadium readings to expect from a forecast: temperature (F), wind (mph), its spread, and the chance of rain or snow."""
    wind = cal["wind"][0] + cal["wind"][1] * w["wind_kmh"] / 1.609
    return cal["temp"][0] + cal["temp"][1] * (w["temp_c"] * 1.8 + 32), wind, cal["wind"][2] + cal["wind"][3] * wind, 1 / (1 + np.exp(-cal["wet"][0] - cal["wet"][1] * np.log1p(w["precip_mm"])))


@dataclass
class Conditions:
    shifts: dict            # name -> (2, sims)
    mean: dict              # name -> (2,), the average over sims
    total: float            # points the weather moves the game total by, from past scores
    used: dict = field(default_factory=dict)  # what went in, for the page


class Model:
    def __init__(self, params=None):
        self.p = params or json.loads(PATH.read_text())

    def season(self, table, season):
        """Settings that were fitted on earlier seasons only."""
        known = self.p[table]
        return known[str(min(max(season, min(map(int, known))), max(map(int, known))))]

    def weather(self, stadium_id, kickoff, season, w):
        """(temperature, its spread, wind, its spread, chance of rain or snow) at the stadium. Without a forecast, the usual for the place and month."""
        if w.get("temp_c") is not None and w.get("wind_kmh") is not None and w.get("precip_mm") is not None:
            cal = self.season("forecast", season)
            temp, wind, spread, wet = expected(cal, w)
            return temp, cal["temp"][2], wind, spread, wet
        c = self.p["climate"]
        month = str(kickoff.month)
        return c.get(stadium_id, {}).get(month) or c["all"].get(month) or c["all"]["10"]

    def project(self, view, game, sims=10_000, seed=0, weather=None):
        """weather replaces the stored forecast, for tests and what-if runs: temp_c, wind_kmh, precip_mm."""
        place, places = venue(view, game), stadiums()
        w = weather or (forecast(view, game, place) if place["known_venue"] else {"source": "none"})
        rng = np.random.Generator(np.random.PCG64([seed, 10]))
        here = places.get(game["stadium_id"])
        retractable = place.get("roof") == "retractable"
        # An unknown venue is treated as an ordinary outdoor game. Retractable roofs are not opened in the rain.
        chance = place.get("p_roof_open", 1.0)
        outdoors = (rng.random(sims) < chance).astype(float)
        temp, temp_sd, wind, wind_sd, wet = self.weather(game["stadium_id"], game["kickoff"], game["season"], w)
        z = rng.standard_normal((2, sims))
        terms = weather_terms(outdoors, temp + temp_sd * z[0], np.maximum(wind + wind_sd * z[1], 0), (rng.random(sims) < (0 if retractable else wet)).astype(float))
        terms = {k: np.broadcast_to(v, (2, sims)) for k, v in terms.items()}
        if here:
            base = [places.get(home_stadium(view, game[f"{s}_team"], game["season"]), here) for s in ("home", "away")]
            terms |= {k: np.repeat(v[:, None], sims, 1) for k, v in side_terms(here, *base, game["kickoff"], game["home_rest"], game["away_rest"], game["location"] == "Neutral").items()}
        center = self.season("center", game["season"])
        add = lambda effects: sum((b * (terms[t] - center[t]) for t, b in effects.items() if t in terms), np.zeros((2, sims)))
        out = {name: add(effects) for name, effects in self.p["effects"].items()}
        used = {"source": w["source"] if "source" in w else "given", "as_of": w.get("as_of"), "p_outdoors": float(chance), "temp_f": float(temp), "wind_mph": float(wind), "p_wet": 0.0 if retractable else float(wet)}
        if not chance:
            used = {"source": "indoors", "as_of": None, "p_outdoors": 0.0}
        return Conditions(out, {k: v.mean(1) for k, v in out.items()}, float(add(self.p["total"]).mean()), used)


def project(view, game, sims=10_000, seed=0, weather=None):
    return Model().project(view, game, sims, seed, weather)


def shifts(view, game, sims=10_000, seed=0):
    return project(view, game, sims, seed).shifts
