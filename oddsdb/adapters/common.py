"""What the adapters share: the answer's envelope, errors, and reading an outcome in the shape both sources use. No requests."""
from dataclasses import dataclass, field

from sim.timeutil import utc

from .. import registry
from ..quote import Look, Quote


@dataclass
class Meta:
    ms: int = 0
    bytes: int = 0
    cost: int | None = None
    left: int | None = None
    problems: list = field(default_factory=list)   # what couldn't be understood, never dropped quietly
    raw: bytes = b""
    aside: list = field(default_factory=list)      # aside.Board of the pick'em apps asked for along with the books


class Error(Exception):
    """A failed request. `code` is the HTTP status or None; `retry` says whether asking again can help; `after` is the wait the server asked for."""
    def __init__(self, text, code=None, retry=True, meta=None, after=None):
        super().__init__(text)
        self.code, self.retry, self.meta, self.after = code, retry, meta or Meta(), after


def when(value):
    try:
        return int(utc(value).timestamp())
    except (ValueError, TypeError):
        return None


def price(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def quote(source, league, book, market, o, home, away, updated):
    """(Quote, None), or (None, why) for an outcome we don't understand."""
    name, who, line = o.get("name"), o.get("description"), o.get("point")
    if line is not None and type(line) not in (int, float):
        return None, f"line {line!r}"
    known = registry.lookup(source, league, market)
    make = lambda side, **kw: (Quote(book, market, side, price(o.get("price")), line, updated_at=updated, **kw), None)
    if not known:                  # db.record reports the market itself
        return make(str(name).lower(), player=who)
    key = known[0]
    if known[2] and line is None and key != "ML":          # an alternate is told apart by its line
        return None, f"an alternate without a line, name={name!r} description={who!r}"
    if key in ("ML", "ML3", "SPREAD"):
        side = "home" if name == home else "away" if name == away else "draw" if name == "Draw" and key != "SPREAD" else None
        if side and (key != "SPREAD" or line is not None):
            return make(side)
    else:
        side = name.lower() if name in (("Over", "Under") if key in (*registry.TOTALS, "TEAM_TOTAL") else ("Over", "Under", "Yes", "No")) else None
        if side and key in registry.TOTALS and line is not None:
            return make(side)
        if side and key == "TEAM_TOTAL":
            team = "home" if who == home else "away" if who == away else None
            if team and line is not None:
                return make(side, team=team)
        elif side and key not in registry.TOTALS:
            return make(side, player=who)
    return None, f"outcome name={name!r} description={who!r} point={line!r}"


def look(source, event, league, asked, books, seen_at, problems):
    """An event object's game as an empty Look, or None when it doesn't say which game it is."""
    try:
        ref, home, away = str(event["id"]), event["home_team"], event["away_team"]
    except (KeyError, TypeError):
        problems.append(f"{league}: an event without id or teams")
        return None
    start = when(event.get("commence_time"))
    if start is None:
        problems.append(f"{league} game {ref}: start time {event.get('commence_time')!r}")
        return None
    return Look(source, league, ref, home, away, start, seen_at, list(asked), list(books), live=seen_at >= start)
