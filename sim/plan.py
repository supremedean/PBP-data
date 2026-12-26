"""Decides which games need a new simulation, and when the next one is due. Standard library only.

A game is due when a planned time has passed since it was last simulated. Nothing depends on a run starting on time: a late
run looks at what was missed and catches up once.

    daily      8:00 am Eastern, games in the next 7 days
    injuries   8:30 pm Eastern on Wednesday, Thursday and Friday, after the injury reports
    pregame    90 and 30 minutes before kickoff. If the inactive list is not out at 90, every 10 minutes until it is
    news       when a player who matters is newly ruled out, doubtful or back since the last run, see news/changes.py
"""
import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from .timeutil import EASTERN, UTC, utc

ROOT = Path(__file__).resolve().parents[1]
LIVE = True    # True lets the scheduled workflow simulate, grade and publish. The repository variable SIM_LIVE=false stops it at once
AHEAD = timedelta(days=7)
DAILY, INJURIES, REPORT_DAYS = time(8, 0), time(20, 30), (2, 3, 4)
PREGAME, RETRY = (90, 30), (80, 70, 60, 50, 40)   # minutes before kickoff
QUICK = timedelta(minutes=10)      # closer to kickoff than this, use fewer sims
FULL_SIMS, QUICK_SIMS = 10_000, 1_000
REPLAY = timedelta(hours=36)       # replay files are large, so only the last daily and evening runs write them


@dataclass(frozen=True)
class Game:
    espn: str
    kickoff: datetime
    done: datetime | None = None   # as_of of the last simulation
    inactives: bool = False        # that simulation knew the inactive list
    replay: bool = False           # it already has a replay file


@dataclass(frozen=True)
class Job:
    espn: str
    kickoff: datetime
    slot: datetime
    kind: str
    sims: int
    replay: bool


def games(now, index=None, path=ROOT / "data" / "schedule.js"):
    """Coming games from the site's schedule, joined to what was last published. Games without a set time are left out."""
    raw = Path(path).read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    seen = {str(r["espn"]): r for r in (index or {}).get("games", [])}
    out = []
    for g in (g for week in weeks.values() for g in week):
        if g["statusName"] != "STATUS_SCHEDULED" or g.get("timeTbd") or g.get("statusText") == "TBD":
            continue
        kickoff, last = utc(g["startUtc"]), seen.get(str(g["id"]))
        if now < kickoff <= now + AHEAD:
            out.append(Game(str(g["id"]), kickoff, utc(last["as_of"]) if last else None, bool(last and last.get("inactives")), bool(last and last.get("replay"))))
    return sorted(out, key=lambda g: (g.kickoff, g.espn))


def slots(game):
    """Every planned time for one game, in order."""
    out, day = [], (game.kickoff - AHEAD).astimezone(EASTERN).date()
    while day <= game.kickoff.astimezone(EASTERN).date():
        out.append((datetime.combine(day, DAILY, EASTERN).astimezone(UTC), "daily"))
        if day.weekday() in REPORT_DAYS:
            out.append((datetime.combine(day, INJURIES, EASTERN).astimezone(UTC), "injuries"))
        day += timedelta(days=1)
    minutes = PREGAME if game.inactives else PREGAME + RETRY
    out += [(game.kickoff - timedelta(minutes=m), "pregame") for m in minutes]
    return sorted(s for s in out if game.kickoff - AHEAD <= s[0] < game.kickoff)


def due(games, now, news=None):
    """One job for each game whose newest planned time has passed since its last simulation, or that has news since then.

    news is {ESPN id: changes}, from news.changes.pending."""
    out = []
    for g in games:
        past = [s for s in slots(g) if s[0] <= now]
        if now >= g.kickoff:
            continue
        if past and not (g.done and g.done >= past[-1][0]):
            slot, kind = past[-1]
        elif g.done and (news or {}).get(g.espn):
            slot, kind = max(utc(c["seen"]) for c in news[g.espn]), "news"
        else:
            continue
        near = g.kickoff - now
        out.append(Job(g.espn, g.kickoff, slot, kind, QUICK_SIMS if near < QUICK else FULL_SIMS, near <= REPLAY and (kind != "pregame" or not g.replay)))
    return out


def next_planned(games, now, kinds=("daily", "injuries", "pregame")):
    """The next planned time of these kinds, or None."""
    return min((t for g in games for t, kind in slots(g) if kind in kinds and t > now), default=None)


def next_pregame(games, now):
    """The next time a pregame run is planned, or None."""
    return next_planned(games, now, ("pregame",))
