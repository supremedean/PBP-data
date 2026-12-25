"""Time rules. Everything is stored in UTC; Eastern is only used to read kickoff times."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC, EASTERN = timezone.utc, ZoneInfo("America/New_York")


def utc(value):
    """Parse an ISO time that names its offset. Times without one are refused."""
    t = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"time has no zone: {value!r}")
    return t.astimezone(UTC)


def iso(t):
    return utc(t).strftime("%Y-%m-%dT%H:%M:%SZ")


def eastern_kickoff(gameday, gametime):
    """nflverse gives Eastern dates and times for every game, wherever it is played."""
    if not gameday or not gametime:
        return None
    return datetime.fromisoformat(f"{gameday}T{gametime}").replace(tzinfo=EASTERN).astimezone(UTC)


def pregame(kickoff):
    """The last moment a pre-game projection may look at."""
    return utc(kickoff) - timedelta(seconds=1)


def final_injury_report(kickoff):
    """When a final game status counts as public if the source gives no time.

    8 pm Eastern two days before the game, or the evening before for Wednesday to Friday games.
    By then 98 to 99% of 2020-2024 reports had been filed (the 4 pm rule in the plan caught only 88%).
    """
    day = utc(kickoff).astimezone(EASTERN)
    back = 1 if day.weekday() in (2, 3, 4) else 2
    d = (day - timedelta(days=back)).date()
    return datetime(d.year, d.month, d.day, 20, tzinfo=EASTERN).astimezone(UTC)
