"""PropLine (https://prop-line.com/llms-full.txt, /llms/nfl.md, /llms/nba.md, read 2026-12-26). Standard library only.

One request, `odds`, brings every game of a league with every market asked for, and costs one of the day's requests. It is the only one made.
The key goes in a header, never in the address, and is not passed on if the server redirects.

PropLine tells rows of one key apart by `line_type`, `period` and `team`, so those are folded into the raw market name we store, in the same
style as The Odds API's: `alternate_totals`, `player_points_alternate`, `player_points_milestone`, `team_totals_q1`.

Checked on one real answer per league (2026-12-26). The books write the same thing in different ways, so `_plain` puts them into one shape first:
a scorer is Yes with a player, or just the player's name, or Over 0.5; a team can be "ATL Hawks", where `side` says which one it is; Bovada adds
the team to a name, "Aaron Nesmith (IND)". Hockey and college basketball were checked the same way on 2026-12-29. Rungs carry no `point`. What can't be read becomes an issue.
"""
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace

from .. import aside as pickem, registry
from . import common
from .common import Error, Meta, when

API = "https://api.prop-line.com/v1/sports/"
SPORTS = {"nfl": "football_nfl", "nba": "basketball_nba", "nhl": "hockey_nhl", "ncaab": "basketball_ncaab"}
NAME = "propline"
_PERIOD = re.compile(r"_(q[1-4]|h[12]|p[1-3])$")
_RUNG = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)\+(?!\S)")
_TEAM = re.compile(r"\s*\([A-Z]{2,4}\)$")
_LAST_FIRST = re.compile(r"([^,]+), (?!(?:Jr|Sr|II|III|IV|V)\b)([^,]+)")
_BOOSTED = ("goblin", "demon", "alternate")
SITES = {"draftkings": "draftkings.com", "fanduel": "fanduel.com", "betmgm": "betmgm.com", "betrivers": "betrivers.com", "bovada": "bovada.lv"}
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


def _plain(league, key, known, m, o, home, away):
    """The outcome in the one shape common.quote reads."""
    name, who = str(o.get("name")), str(o.get("description") or "")
    if key in ("h2h", "spreads"):
        return {**o, "name": {"home": home, "away": away}.get(o.get("side"), name)}
    if not key.startswith(("player_", "team_first_", "goalie_")):
        return o
    if backwards := _LAST_FIRST.fullmatch(who):              # Fanatics writes college players "Hubbard, Josh"
        who = f"{backwards[2]} {backwards[1]}"
    if who in ("Yes", "No"):                                 # Hard Rock's first basket names the player only in the row's title
        who = str(m.get("description") or "").partition(" - ")[0] if " - " in str(m.get("description")) else ""
    yes = key in registry.RUNGS or known and known[0] in registry.YES_ONLY
    if yes and o.get("point") is None and name not in ("Yes", "No", "Over", "Under") and who in ("", name):
        name, who = "Yes", name
    elif known and known[0] in registry.YES_ONLY and o.get("point") == 0.5 and name in ("Over", "Under"):
        return {**o, "name": "Yes" if name == "Over" else "No", "description": _TEAM.sub("", who), "point": None}
    elif league == "nhl" and known and known[0] == "AST" and not known[2] and name in ("Yes", "No") and o.get("point") is None:
        return {**o, "name": "Over" if name == "Yes" else "Under", "description": _TEAM.sub("", who), "point": 0.5}    # BetRivers' hockey assists: at least one
    return {**o, "name": name, "description": _TEAM.sub("", who)}


def _rung(key, known, line_type, o):
    """The outcome as an over, for "N+" rungs. None when the count can't be read exactly."""
    name, point = str(o.get("name")), o.get("point")
    if key in registry.RUNGS:
        line = registry.RUNGS[key]
        side = {"Yes": "Over", "Over": "Over", "No": "Under", "Under": "Under"}.get(name)
        return {**o, "name": side, "point": line} if side and point in (None, line) else None
    if line_type != "milestone" or name in ("Over", "Under"):
        return o
    found = _RUNG.findall(name)                              # "20+ Points", or "To Score 20+ Points"
    n = int(found[0].replace(",", "")) if len(found) == 1 else 0
    if n < 1 or not known or known[0] in _HALVES or point not in (None, n, n - 0.5):
        return None
    return {**o, "name": "Over", "point": n - 0.5}


def _safe(book, url):
    """The address only if it's https on that book's own site, so the page never links anywhere else."""
    host = SITES.get(book)
    if not host or not isinstance(url, str) or any(c <= " " or c in "\"'<>\\" for c in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme == "https" and (parts.netloc == host or parts.netloc.endswith("." + host)) else None


def _slip(book, b, o):
    """A link that loads one pick onto FanDuel's or DraftKings' bet slip, from the ids PropLine passes on, or None."""
    ids = str(o.get("book_outcome_id") or "")
    if book == "fanduel":                                    # the national market id, and the selection half of the state board's id
        market, selection = str(o.get("book_market_id") or ""), ids.rpartition(":")[2]
        if re.fullmatch(r"\d+\.\d+", market) and selection.isdigit():
            return f"https://sportsbook.fanduel.com/addToBetslip?marketId={market}&selectionId={selection}"
    if book == "draftkings" and ids and (page := _safe(book, b.get("link"))):
        return page + ("&" if "?" in page else "?") + "outcomes=" + urllib.parse.quote(ids, safe="")
    return None


def parse(event, league, asked, books, seen_at, problems):
    """One event object as a Look, or None when it doesn't say which game it is."""
    names, wanted = registry.SOURCE_BOOKS[NAME], set(asked)
    look = common.look(NAME, event, league, asked, books, seen_at, problems)
    if not look:
        return None
    for b in event.get("bookmakers") or []:
        book = names.get(b.get("key"), str(b.get("key")))
        if page := _safe(book, b.get("link")):
            look.links[book] = page
        for m in b.get("markets") or []:
            key, team, updated = str(m.get("key")), m.get("team"), when(m.get("last_update"))
            for o in m.get("outcomes") or []:
                if unavailable(o, m):                        # left out, so db.record marks it gone
                    continue
                if o.get("dfs_odds_type") in _BOOSTED:       # a pick app's easier or harder line, not its main one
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
                o = _plain(league, key, known, m, o, look.home, look.away)
                read = _rung(key, known, line_type, o)
                if read is None:
                    problems.append(f"{league} {raw} {book}: can't read the count from name={o.get('name')!r} point={o.get('point')!r}")
                    continue
                q, why = common.quote(NAME, league, book, raw, read, look.home, look.away, updated)
                if q:
                    if slip := _slip(book, b, o):
                        q = replace(q, slip=slip)
                    look.quotes.append(q)
                else:
                    problems.append(f"{league} {raw} {book}: {why}")
    look.quotes = _best_rungs(look.quotes)
    return look


def boards(event, league, apps):
    """Takes the pick'em apps out of an event object. Returns their main player lines, [aside.Board].

    PrizePicks' easier and harder lines (goblin, demon) come as alternates and are left out; the main line is marked standard."""
    theirs = [b for b in event.get("bookmakers") or [] if b.get("key") in apps]
    if not theirs:
        return []
    event["bookmakers"] = [b for b in event["bookmakers"] if b.get("key") not in apps]
    start, out = when(event.get("commence_time")), []
    if start is None or not all(event.get(k) for k in ("id", "home_team", "away_team")):
        return []
    for b in theirs:
        board = pickem.Board(b["key"], league, str(event["id"]), event["home_team"], event["away_team"], start)
        for m in b.get("markets") or []:
            known = registry.lookup(NAME, league, str(m.get("key")))
            if not known or known[1] != "game" or known[2] or registry.subject_kind(known[0]) != "player" or m.get("period") or m.get("team"):
                continue
            for o in m.get("outcomes") or []:
                who, line = _TEAM.sub("", str(o.get("description") or "")), o.get("point")
                if (o.get("line_type") or m.get("line_type") or "main") != "main" or o.get("dfs_odds_type") not in (None, "standard") or unavailable(o, m) or not who or type(line) not in (int, float):
                    continue
                board.lines[known[0], who] = line
        out.append(board)
    return out


def _best_rungs(quotes):
    """FanDuel lists some rungs in two places at two prices. Both can be bet, so the better one is kept."""
    best, out = {}, []
    for q in quotes:
        if not q.raw_market.partition("_milestone")[1] or type(q.price) is not int:
            out.append(q)
            continue
        key = (q.book, q.raw_market, q.player, q.side, q.line)
        if key not in best or q.price > best[key].price:     # American prices rank the same way as payouts
            best[key] = q
    return out + list(best.values())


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

    def odds(self, league, markets, books, aside=(), links=False, main=False):
        """([Look], Meta): every game the source lists, live ones included. Pick'em apps in `aside` come back in Meta.aside, never in a Look."""
        theirs = {ours: raw for raw, ours in registry.SOURCE_BOOKS[NAME].items()}
        query = {"markets": ",".join(dict.fromkeys(map(source_key, markets))), "bookmakers": ",".join([*(theirs.get(b, b) for b in books), *aside])}
        if any(_PERIOD.search(m) for m in markets):
            query["period"] = "all"                          # every period including the full game; left out, the full game only
        if links:                                            # in the same request, on the free plan too
            query["includeLinks"] = query["includeBookIds"] = "true"
        if main:                                             # no alternate lines or N+ rungs, so a far smaller answer. Never for the collector, which keeps them
            query["line_type"] = "main"
        data, meta = self._get(league, query)
        if not isinstance(data, list):
            raise Error("unexpected answer", meta=meta)
        at = int(self.clock())
        for e in data if aside else ():
            try:
                meta.aside += boards(e, league, aside)
            except Exception as why:                         # the sportsbooks in the same answer still count
                meta.problems.append(f"{league} {'/'.join(aside)}: {type(why).__name__}")
        return [x for e in data if (x := parse(e, league, markets, books, at, meta.problems))], meta
