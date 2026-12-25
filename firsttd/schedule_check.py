"""Says whether a run before kickoff has anything to do. Standard library only, so it answers before anything is installed.

    python firsttd/schedule_check.py --within 2.5      prints run=true or run=false
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEDULE = Path(__file__).resolve().parents[1] / "data" / "schedule.js"


def games_within(raw, now, hours):
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    starts = [datetime.fromisoformat(g["startUtc"].replace("Z", "+00:00")) for games in weeks.values() for g in games if g.get("statusText") != "TBD" and not g.get("timeTbd")]
    return sum(now < s <= now + timedelta(hours=hours) for s in starts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--within", type=float, required=True)
    n = games_within(SCHEDULE.read_text(encoding="utf-8"), datetime.now(timezone.utc), ap.parse_args().within)
    print(f"run={'true' if n else 'false'}")
