"""The Odds API v4 (https://the-odds-api.com/liveapi/guides/v4/, read 2026-12-26). Standard library only. The optional fallback: it runs
only when a config names it.

`events` is free. `lines` is one request for every game of a league (markets x regions credits), `props` one game (returned markets x regions).
Up to ten books count as one region. The key is part of every address, so no address, and no error that could quote one, ever leaves this file.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import registry
from . import common
from .common import Error, Meta, when

API = "https://api.the-odds-api.com/v4/sports/"
SPORTS = {"nfl": "americanfootball_nfl", "nba": "basketball_nba"}
NAME = "the-odds-api"


def _count(meta, headers):
    for attr, name in (("cost", "x-requests-last"), ("left", "x-requests-remaining")):
        try:
            setattr(meta, attr, int(float((headers or {}).get(name))))
        except (TypeError, ValueError):
            pass


def parse(event, league, asked, books, seen_at, problems):
    """One event object as a Look, or None when it doesn't say which game it is."""
    names = registry.SOURCE_BOOKS[NAME]
    look = common.look(NAME, event, league, asked, books, seen_at, problems)
    if not look:
        return None
    for b in event.get("bookmakers") or []:
        book = names.get(b.get("key"), str(b.get("key")))
        for m in b.get("markets") or []:
            market, updated = str(m.get("key")), when(m.get("last_update"))
            for o in m.get("outcomes") or []:
                q, why = common.quote(NAME, league, book, market, o, look.home, look.away, updated)
                if q:
                    look.quotes.append(q)
                else:
                    problems.append(f"{league} {market} {book}: {why}")
    return look


def parse_history(payload, league, markets, books):
    """(Look or None, problems) from a historical event answer {timestamp, previous_timestamp, next_timestamp, data}; seen when the snapshot was taken."""
    problems, at = [], when(payload.get("timestamp"))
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
            start = when(e.get("commence_time")) if isinstance(e, dict) else None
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
