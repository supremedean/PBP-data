"""PropLine (https://prop-line.com/llms-full.txt, /llms/nfl.md, /llms/nba.md, read 2026-12-26). Standard library only.

One request, `odds`, brings every game of a league with every market asked for, and costs one of the day's requests. It is the only one made.
The key goes in a header, never in the address, and is not passed on if the server redirects.

PropLine tells rows of one key apart by `line_type`, `period` and `team`, so those are folded into the raw market name we store, in the same
style as The Odds API's: `alternate_totals`, `player_points_alternate`, `player_points_milestone`, `team_totals_q1`.

Unconfirmed, because no real answer has been read: the outcomes of the yes-only scorer markets and of the 2+ and 3+ touchdown keys (assumed
name Yes or Over with the player in `description`), and whether a milestone rung carries a `point`. Anything else becomes an issue.
"""
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import registry
from . import common
from .common import Error, Meta, when

API = "https://api.prop-line.com/v1/sports/"
SPORTS = {"nfl": "football_nfl", "nba": "basketball_nba"}
NAME = "propline"
_PERIOD = re.compile(r"_(q[1-4]|h[12])$")
_RUNG = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)\+(?!\S)")
_HALVES = ("SACK",)          # counted in halves, so "N+" isn't the same as over N-0.5


def source_key(raw):
    """The key to ask PropLine for, from a raw name of ours."""
    name = _PERIOD.sub("", raw).removeprefix("alternate_").removesuffix("_alternate").removesuffix("_milestone")
    return "totals" if name == "team_totals" else name


def raw_name(key, line_type, period, team):
    """Our raw name for a market row, or None when its line type or period isn't one we know."""
    suffix = "" if period in (None, "") else f"_{period}"
    if line_type not in ("main", "alternate", "milestone") or suffix and not _PERIOD.fullmatch(suffix):
        return None
    if key == "totals" and team:
        key = "team_totals"
    if key in registry.RUNGS:                                # the key itself says which rung
        return key + suffix
    if line_type == "alternate" and key in ("spreads", "totals", "team_totals"):
        return "alternate_" + key + suffix
    return key + ("" if line_type == "main" else "_" + line_type) + suffix


def unavailable(outcome, market):
    """Suspended, or not in the market's latest delivery."""
    if outcome.get("suspended_at") or market.get("suspended_at"):
        return True
    seen, last = when(outcome.get("last_seen_at")), when(market.get("last_update"))
    return seen is not None and last is not None and seen < last


def _rung(key, known, line_type, o):
    """The outcome as an over, for "N+" rungs. None when the count can't be read exactly."""
    name, point = str(o.get("name")), o.get("point")
    if key in registry.RUNGS:
        line = registry.RUNGS[key]
        return {**o, "name": "Over", "point": line} if name in ("Yes", "Over") and point in (None, line) else None
    if line_type != "milestone" or name in ("Over", "Under"):
        return o
    found = _RUNG.match(name)
    n = int(found[1].replace(",", "")) if found else 0
    if n < 1 or not known or known[0] in _HALVES or point not in (None, n, n - 0.5):
        return None
    return {**o, "name": "Over", "point": n - 0.5}


def parse(event, league, asked, books, seen_at, problems):
    """One event object as a Look, or None when it doesn't say which game it is."""
    names, wanted = registry.SOURCE_BOOKS[NAME], set(asked)
    look = common.look(NAME, event, league, asked, books, seen_at, problems)
    if not look:
        return None
    for b in event.get("bookmakers") or []:
        book = names.get(b.get("key"), str(b.get("key")))
        for m in b.get("markets") or []:
            key, team, updated = str(m.get("key")), m.get("team"), when(m.get("last_update"))
            for o in m.get("outcomes") or []:
                if unavailable(o, m):                        # left out, so db.record marks it gone
                    continue
                line_type = o.get("line_type") or m.get("line_type") or "main"
                raw = raw_name(key, line_type, m.get("period"), team)
                if raw is None:
                    problems.append(f"{league} {key} {book}: line_type {line_type!r} period {m.get('period')!r}")
                    continue
                known = registry.lookup(NAME, league, raw)
                if known and raw not in wanted:              # came along with a key we asked for, in a group that is off
                    continue
                if known and known[0] == "TEAM_TOTAL":
                    o = {**o, "description": team}
                read = _rung(key, known, line_type, o)
                if read is None:
                    problems.append(f"{league} {raw} {book}: can't read the count from name={o.get('name')!r} point={o.get('point')!r}")
                    continue
                q, why = common.quote(NAME, league, book, raw, read, look.home, look.away, updated)
                if q:
                    look.quotes.append(q)
                else:
                    problems.append(f"{league} {raw} {book}: {why}")
    return look


def _number(headers, name):
    try:
        return int(float((headers or {}).get(name)))
    except (TypeError, ValueError):
        return None


def _body(response):
    """(bytes on the wire, bytes unpacked)."""
    wire = response.read()
    return len(wire), gzip.decompress(wire) if wire[:2] == b"\x1f\x8b" else wire


class PropLine:
    name, daily = NAME, True     # daily: the quota is requests a UTC day, and one request serves a league

    def __init__(self, key, opener=urllib.request.urlopen, timeout=30, clock=time.time):
        self._key, self.open, self.timeout, self.clock = key, opener, timeout, clock

    def _get(self, league, query):
        address = API + SPORTS[league] + "/odds?" + urllib.parse.urlencode(query, safe=",")
        meta, began, failed, data = Meta(cost=1), time.monotonic(), None, None
        try:
            request = urllib.request.Request(address, headers={"Accept-Encoding": "gzip"})
            request.add_unredirected_header("X-API-Key", self._key)
            with self.open(request, timeout=self.timeout) as r:
                meta.left = _number(r.headers, "X-Daily-Remaining")
                meta.bytes, meta.raw = _body(r)
            data = json.loads(meta.raw)
        except urllib.error.HTTPError as e:
            meta.left = _number(e.headers, "X-Daily-Remaining")
            try:
                meta.bytes, meta.raw = _body(e)
            except Exception:
                pass
            # Only these words are taken from the body, so nothing it quotes reaches an error.
            which = next((f" {w}" for w in ("daily_bandwidth_exceeded", "burst_limit_exceeded") if w.encode() in meta.raw), "")
            failed = (f"refused with {e.code}{which}", e.code, e.code == 429 or e.code >= 500, _number(e.headers, "Retry-After"))
        except Exception as e:
            failed = (type(e).__name__, None, True, None)
        meta.ms = int((time.monotonic() - began) * 1000)
        if self._key:
            meta.raw = meta.raw.replace(self._key.encode(), b"***")
        if failed:                 # raised outside the except block, so the original isn't chained
            raise Error(failed[0], failed[1], failed[2], meta, failed[3])
        return data, meta

    def odds(self, league, markets, books):
        """([Look], Meta): every game the source lists, live ones included."""
        theirs = {ours: raw for raw, ours in registry.SOURCE_BOOKS[NAME].items()}
        query = {"markets": ",".join(dict.fromkeys(map(source_key, markets))), "bookmakers": ",".join(theirs.get(b, b) for b in books)}
        if any(_PERIOD.search(m) for m in markets):
            query["period"] = "all"                          # every period including the full game; left out, the full game only
        data, meta = self._get(league, query)
        if not isinstance(data, list):
            raise Error("unexpected answer", meta=meta)
        at = int(self.clock())
        return [x for e in data if (x := parse(e, league, markets, books, at, meta.problems))], meta
