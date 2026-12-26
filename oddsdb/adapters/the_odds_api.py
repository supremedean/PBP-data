"""The Odds API v4 (https://the-odds-api.com/liveapi/guides/v4/, read 2026-12-26). Standard library only.

`events` is free. `lines` is one request for every game of a league (markets x regions credits), `props` one game (returned markets x regions).
Up to ten books count as one region. The key is part of every address, so no address, and no error that could quote one, ever leaves this file.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from sim.timeutil import utc

from .. import registry
from ..quote import Look, Quote

API = "https://api.the-odds-api.com/v4/sports/"
SPORTS = {"nfl": "americanfootball_nfl", "nba": "basketball_nba"}
NAME = "the-odds-api"


@dataclass
class Meta:
    ms: int = 0
    bytes: int = 0
    cost: int | None = None
    left: int | None = None
    problems: list = field(default_factory=list)   # what couldn't be understood, never dropped quietly
    raw: bytes = b""


class Error(Exception):
    """A failed request. `code` is the HTTP status or None; `retry` says whether asking again can help."""
    def __init__(self, text, code=None, retry=True, meta=None):
        super().__init__(text)
        self.code, self.retry, self.meta = code, retry, meta or Meta()


def _count(meta, headers):
    for attr, name in (("cost", "x-requests-last"), ("left", "x-requests-remaining")):
        try:
            setattr(meta, attr, int(float((headers or {}).get(name))))
        except (TypeError, ValueError):
            pass


def _when(value):
    try:
        return int(utc(value).timestamp())
    except (ValueError, TypeError):
        return None


def _price(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def _quote(league, book, market, o, home, away, updated):
    """(Quote, None), or (None, why) for an outcome we don't understand."""
    name, who, line = o.get("name"), o.get("description"), o.get("point")
    if line is not None and type(line) not in (int, float):
        return None, f"line {line!r}"
    known = registry.lookup(NAME, league, market)
    make = lambda side, **kw: (Quote(book, market, side, _price(o.get("price")), line, updated_at=updated, **kw), None)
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
        side = name.lower() if name in (("Over", "Under") if key in ("TOTAL", "TEAM_TOTAL") else ("Over", "Under", "Yes", "No")) else None
        if side and key == "TOTAL" and line is not None:
            return make(side)
        if side and key == "TEAM_TOTAL":
            team = "home" if who == home else "away" if who == away else None
            if team and line is not None:
                return make(side, team=team)
        elif side and key != "TOTAL":
            return make(side, player=who)
    return None, f"outcome name={name!r} description={who!r} point={line!r}"


def parse(event, league, asked, books, seen_at, problems):
    """One event object as a Look, or None when it doesn't say which game it is."""
    names = registry.SOURCE_BOOKS[NAME]
    try:
        ref, home, away = str(event["id"]), event["home_team"], event["away_team"]
    except (KeyError, TypeError):
        problems.append(f"{league}: an event without id or teams")
        return None
    start = _when(event.get("commence_time"))
    if start is None:
        problems.append(f"{league} game {ref}: start time {event.get('commence_time')!r}")
        return None
    look = Look(NAME, league, ref, home, away, start, seen_at, list(asked), list(books), live=seen_at >= start)
    for b in event.get("bookmakers") or []:
        book = names.get(b.get("key"), str(b.get("key")))
        for m in b.get("markets") or []:
            market, updated = str(m.get("key")), _when(m.get("last_update"))
            for o in m.get("outcomes") or []:
                q, why = _quote(league, book, market, o, home, away, updated)
                if q:
                    look.quotes.append(q)
                else:
                    problems.append(f"{league} {market} {book}: {why}")
    return look


def parse_history(payload, league, markets, books):
    """(Look or None, problems) from a historical event answer {timestamp, previous_timestamp, next_timestamp, data}; seen when the snapshot was taken."""
    problems, at = [], _when(payload.get("timestamp"))
    if at is None:
        return None, [f"{league}: a snapshot without a time"]
    return parse(payload.get("data") or {}, league, markets, books, at, problems), problems


class TheOddsAPI:
    name = NAME

    def __init__(self, key, opener=urllib.request.urlopen, timeout=30, clock=time.time):
        self._key, self.open, self.timeout, self.clock = key, opener, timeout, clock

    def _get(self, league, path, query):
        address = API + SPORTS[league] + "/" + path + "?" + urllib.parse.urlencode({"apiKey": self._key, **query}, safe=",")
        meta, began, failed, data = Meta(), time.monotonic(), None, None
        try:
            with self.open(address, timeout=self.timeout) as r:
                _count(meta, r.headers)
                meta.raw = r.read()
            data = json.loads(meta.raw) if meta.raw.strip() else None
        except urllib.error.HTTPError as e:
            _count(meta, e.headers)
            failed = (f"refused with {e.code}", e.code, e.code == 429 or e.code >= 500)
        except Exception as e:
            failed = (type(e).__name__, None, True)
        meta.ms, meta.bytes = int((time.monotonic() - began) * 1000), len(meta.raw)
        if self._key:
            meta.raw = meta.raw.replace(self._key.encode(), b"***")
        if failed:                 # raised outside the except block, so the original with its address isn't chained
            raise Error(failed[0], failed[1], failed[2], meta)
        return data, meta

    def _books(self, books):
        theirs = {ours: raw for raw, ours in registry.SOURCE_BOOKS[NAME].items()}
        return ",".join(theirs.get(b, b) for b in books)

    def events(self, league):
        """([{ref, home, away, start_at}], Meta). Free."""
        data, meta = self._get(league, "events", {})
        if not isinstance(data, list):
            raise Error("unexpected answer", meta=meta)
        out = []
        for e in data:
            start = _when(e.get("commence_time")) if isinstance(e, dict) else None
            if start is None or not all(e.get(k) for k in ("id", "home_team", "away_team")):
                meta.problems.append(f"{league}: an event we can't read")
                continue
            out.append({"ref": str(e["id"]), "home": e["home_team"], "away": e["away_team"], "start_at": start})
        return out, meta

    def lines(self, league, books):
        """([Look], Meta) with the main markets of every game listed."""
        markets = registry.GROUPS["lines"][league]
        data, meta = self._get(league, "odds", {"bookmakers": self._books(books), "markets": ",".join(markets), "oddsFormat": "american"})
        if data is not None and not isinstance(data, list):
            raise Error("unexpected answer", meta=meta)
        at = int(self.clock())
        return [x for e in data or [] if (x := parse(e, league, markets, books, at, meta.problems))], meta

    def props(self, league, event, markets, books):
        """(Look, Meta) for one game, or (None, Meta) when the answer is empty."""
        data, meta = self._get(league, f"events/{urllib.parse.quote(str(event), safe='')}/odds",
                               {"bookmakers": self._books(books), "markets": ",".join(markets), "oddsFormat": "american"})
        if not data:
            return None, meta
        if not isinstance(data, dict):
            raise Error("unexpected answer", meta=meta)
        return parse(data, league, markets, books, int(self.clock()), meta.problems), meta
