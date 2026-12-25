"""Says whether a run before kickoff has anything to do. Standard library only, so it answers before anything is installed.

    python firsttd/schedule_check.py --within 2.5      prints run=true if a game starts in the next 2.5 hours
    python firsttd/schedule_check.py --season          prints run=true if there is a game to project or grade, so the daily run rests in the offseason
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEDULE = Path(__file__).resolve().parents[1] / "data" / "schedule.js"
AHEAD, BEHIND = timedelta(days=9), timedelta(days=7)


def current_season(now=None):
    """The season to load: a new one starts in August, so January to July still belong to last year's."""
    now = now or datetime.now(timezone.utc)
    return now.year if now.month >= 8 else now.year - 1


def starts(raw, settled=True):
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")]).get("nflWeeks") or {}
    return [datetime.fromisoformat(g["startUtc"].replace("Z", "+00:00")) for games in weeks.values() for g in games if not settled or (g.get("statusText") != "TBD" and not g.get("timeTbd"))]


def games_within(raw, now, hours):
    return sum(now < s <= now + timedelta(hours=hours) for s in starts(raw))


def in_season(raw, now):
    return any(now - BEHIND <= s <= now + AHEAD for s in starts(raw, settled=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--within", type=float)
    how.add_argument("--season", action="store_true")
    a, text, now = ap.parse_args(), SCHEDULE.read_text(encoding="utf-8"), datetime.now(timezone.utc)
    print(f"run={'true' if (in_season(text, now) if a.season else games_within(text, now, a.within)) else 'false'}")
