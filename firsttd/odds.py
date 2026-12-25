"""Touchdown scorer prices, saved with the time they were seen.

    python -m firsttd.odds            save what is on the board for upcoming games

data/firsttd/odds/<season>-wk<week>.json
    {game_id: {"ko": ISO, "books": {book: {"first"|"anytime": {selection: [[UTC minute, American price or null], ...]}}}}}

A price is added only when it changes, and null marks a selection that left the board. Nothing seen at or after kickoff is
saved. Selections are nflverse player IDs, "DST:<club>", "NO_TD", or "?<name>" when a name could not be matched.

ESPN lists DraftKings touchdown scorer markets without prices (checked 2026-12-25). `espn_prices` reads any price that
appears there, so nothing needs changing if ESPN starts sending them. The Odds API is a paid plug-in: it is contacted only
when firsttd/config.json turns it on and the ODDS_API_KEY environment variable is set.
"""
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from sim.ingest.nflverse import get
from sim.snapshot import season_of
from sim.timeutil import UTC, iso, utc

from .market import DST, NO_TD, from_decimal

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "firsttd" / "odds"
CONFIG = Path(__file__).with_name("config.json")
ESPN = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{0}/competitions/{0}/odds/100/propBets?limit=1000&page={1}"
ESPN_MARKETS = {"First Touchdown Scorer": "first", "Anytime Touchdown Scorer": "anytime"}
API = "https://api.the-odds-api.com/v4/"
SPORT = "americanfootball_nfl"
API_MARKETS = {"player_1st_td": "first", "player_anytime_td": "anytime"}
PROPS_FROM = "2023-05-03T05:30:00Z"          # first historical player props the service has


# -- the saved history -----------------------------------------------------------------------------------------------

def minute(t):
    return int(utc(t).timestamp() // 60)


def add(games, game_id, kickoff, book, market, prices, seen):
    """Record one book's whole market as seen at one moment. Returns True if anything was added."""
    seen, kickoff = utc(seen), utc(kickoff)
    if not prices or seen >= kickoff:
        return False
    game = games.setdefault(game_id, {"ko": iso(kickoff), "books": {}})
    game["ko"] = iso(kickoff)
    board = game["books"].setdefault(book, {}).setdefault(market, {})
    at, changed = minute(seen), False
    for key in {*board, *prices}:
        price, past = prices.get(key), board.setdefault(key, [])
        if past and past[-1][0] > at:
            raise ValueError(f"{game_id} {book} {key}: {iso(seen)} is older than the last price saved")
        if (past[-1][1] if past else None) != price:
            if past and past[-1][0] == at:
                past.pop()
            past.append([at, price])
            changed = True
        elif not past:
            del board[key]
    return changed


def latest(games, game_id, at, market="first"):
    """{book: {"at": ISO, "prices": {selection: price}}} as it stood at one moment, and never from kickoff on."""
    game = games.get(game_id)
    if not game:
        return {}
    limit, ko, out = minute(at), utc(game["ko"]), {}
    for book, markets in game["books"].items():
        prices, newest = {}, None
        for key, past in markets.get(market, {}).items():
            seen = [x for x in past if x[0] <= limit and datetime.fromtimestamp(x[0] * 60, UTC) < ko]
            if seen:
                newest = max(newest or 0, seen[-1][0])
                if seen[-1][1] is not None:
                    prices[key] = seen[-1][1]
        if prices:
            out[book] = {"at": iso(datetime.fromtimestamp(newest * 60, UTC)), "prices": prices}
    return out


def closing(games, game_id, back=60, market="first"):
    """The last full board before kickoff, by book, in the same form as `latest`.

    Books take the whole board down minutes before kickoff, so the very last moment is often empty. This is the latest minute in the
    last `back` that still had at least 80% of the most selections seen in that time.
    """
    if game_id not in games:
        return {}
    ko, seen = utc(games[game_id]["ko"]), {}
    for m in range(back + 1):
        for book, b in latest(games, game_id, ko - timedelta(minutes=m), market).items():
            seen.setdefault(book, []).append(b)
    return {book: next(b for b in boards if len(b["prices"]) >= .8 * max(len(x["prices"]) for x in boards)) for book, boards in seen.items()}


def path(season, week, root=OUT):
    return Path(root) / f"{season}-wk{int(week):02d}.json"


def read(file):
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def save(file, games):
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text("{\n" + ",\n".join(f"{json.dumps(g)}:{json.dumps(games[g], separators=(',', ':'), sort_keys=True)}" for g in sorted(games)) + "\n}\n", encoding="utf-8")
    tmp.replace(file)


# -- ESPN ------------------------------------------------------------------------------------------------------------

def american(v):
    try:
        n = float(str(v).replace("EVEN", "100").replace("+", "").replace("−", "-"))
    except ValueError:
        return None
    return int(n) if abs(n) >= 100 else None


def espn_price(item):
    """The price in one ESPN entry, wherever it is put, or None. NBA entries use odds.american.value."""
    for spot in (item.get("odds"), item.get("current"), (item.get("current") or {}).get("over"), item):
        spot = spot if isinstance(spot, dict) else {}
        for key in ("american", "moneyLine", "price"):
            v = spot.get(key)
            v = v.get("value") if isinstance(v, dict) else v
            if v is not None and american(v) is not None:
                return american(v)
    return None


def espn_prices(items, ids):
    """({market: {selection: price}}, entries listed). An athlete shown with two different prices is left out."""
    seen, listed = {}, 0
    for it in items:
        market = ESPN_MARKETS.get((it.get("type") or {}).get("name"))
        who = re.search(r"athletes/(\d+)", (it.get("athlete") or {}).get("$ref", ""))
        if not market or not who:
            continue
        listed += 1
        p = espn_price(it)
        if p is not None:
            seen.setdefault((market, ids.espn.get(who[1]) or f"?espn {who[1]}"), set()).add(p)
    out = {}
    for (market, key), prices in seen.items():
        if len(prices) == 1:
            out.setdefault(market, {})[key] = prices.pop()
    return out, listed


def espn_items(event):
    items, page, pages = [], 1, 1
    while page <= pages:
        d = json.loads(get(ESPN.format(event, page), timeout=30)[0])
        items, pages, page = items + (d.get("items") or []), d.get("pageCount") or 1, page + 1
    return items


# -- The Odds API (optional, paid) -----------------------------------------------------------------------------------

class Off(RuntimeError):
    pass


def odds_api(config=CONFIG, env=os.environ):
    """The plug-in's settings, or None unless it is switched on and has a key."""
    c = json.loads(Path(config).read_text(encoding="utf-8")).get("odds_api") or {}
    key = env.get("ODDS_API_KEY")
    return {**c, "key": key} if c.get("enabled") is True and key else None


def call(settings, route, **params):
    if not settings:
        raise Off("The Odds API is off: it needs enabled in firsttd/config.json and ODDS_API_KEY")
    try:
        return json.loads(get(f"{API}{route}?{urlencode({'apiKey': settings['key'], **params})}", tries=2, timeout=30)[0])
    except Exception as err:                 # the address holds the key, so it must not reach the logs
        raise RuntimeError(f"The Odds API, {route}: {type(err).__name__} {getattr(err, 'code', '')}") from None


def api_events(settings, date=None):
    """Upcoming games, or the games listed at a past moment (1 credit)."""
    return call(settings, f"sports/{SPORT}/events", dateFormat="iso") if date is None else call(settings, f"historical/sports/{SPORT}/events", dateFormat="iso", date=iso(date))["data"]


def board(settings):
    s = settings or {"regions": "", "markets": []}
    return {"regions": s["regions"], "markets": ",".join(s["markets"]), "oddsFormat": "american", "dateFormat": "iso"}


def api_event_odds(settings, event):
    return call(settings, f"sports/{SPORT}/events/{event}/odds", **board(settings))


def api_historical_odds(settings, event, date):
    """(event odds, time of the snapshot) at or before `date`. Costs 10 credits per market and region."""
    if utc(date) < utc(PROPS_FROM):
        raise ValueError(f"no player props before {PROPS_FROM}")
    d = call(settings, f"historical/sports/{SPORT}/events/{event}/odds", **board(settings), date=iso(date))
    return d["data"], utc(d["timestamp"])


def selection(name, clubs, ids):
    """A book's label to a selection key. clubs: {full club name: abbreviation} for the two teams."""
    low = name.lower().strip()
    if re.search(r"\bno (touchdown|td|scorer|first)|\bno one\b|^none$", low):
        return NO_TD
    if re.search(r"\bd/?st\b|\bdefen[sc]e\b|special teams", low):
        hit = [a for full, a in clubs.items() if any(w and re.search(rf"\b{re.escape(w)}\b", low) for w in (full.lower(), full.lower().split()[-1], a.lower()))]
        return DST + hit[0] if len(hit) == 1 else f"?{name}"
    found = {ids.by_name(name, a) for a in clubs.values()} - {None}
    return found.pop() if len(found) == 1 else f"?{name}"


def api_prices(event, clubs, ids):
    """{book: {market: {selection: American price}}} from one event's reply. The player is in `description`, or in `name` at some books."""
    out = {}
    for b in event.get("bookmakers") or []:
        for m in b.get("markets") or []:
            market = API_MARKETS.get(m.get("key"))
            for o in m.get("outcomes") or []:
                side = str(o.get("name") or "")
                if not market or side.lower() in ("no", "under"):
                    continue
                label = o.get("description") if side.lower() in ("yes", "over") else o.get("description") or side
                price = o.get("price")
                price = from_decimal(price) if isinstance(price, float) and 1 < price < 100 and price % 1 else american(price)
                if label and price is not None:
                    out.setdefault(b["key"], {}).setdefault(market, {})[selection(label, clubs, ids)] = price
    return out


# -- one run ---------------------------------------------------------------------------------------------------------


def club_names(schedule):
    """{full name: nflverse abbreviation} from the site's schedule."""
    from sim.ingest.ids import team
    return {t["name"]: team(t["abbr"]) for g in schedule for t in (g["home"], g["away"])}


def snapshot(root=OUT, now=None, days=8):
    """Save today's board for every game that has not kicked off. Returns a short report."""
    from sim.ingest import nflverse
    from sim.ingest.ids import IdMap, team
    now = (now or datetime.now(UTC)).replace(second=0, microsecond=0)
    raw = (REPO / "data" / "schedule.js").read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    names = club_names([g for w in weeks.values() for g in w])
    ids = IdMap(nflverse.read("players"), nflverse.read("rosters", season_of(now)))
    settings, report, files = odds_api(), {"games": 0, "listed": 0, "priced": 0, "odds_api": False, "failed": 0}, {}
    todo = [(int(w), g, utc(g["startUtc"])) for w, gs in weeks.items() for g in gs if g["statusName"] == "STATUS_SCHEDULED" and not g.get("timeTbd") and g.get("statusText") != "TBD"]
    todo = [(w, g, ko) for w, g, ko in todo if now < ko < now + timedelta(days=days)]
    events = []
    if settings and todo:
        try:
            events, report["odds_api"] = api_events(settings), True
        except RuntimeError as err:
            print(err)
    for week, g, ko in todo:
        season, home, away = season_of(ko), team(g["home"]["abbr"]), team(g["away"]["abbr"])
        game_id, f = f"{season}_{week:02d}_{away}_{home}", path(season, week, root)
        report["games"] += 1
        books = {}
        try:
            prices, listed = espn_prices(espn_items(g["id"]), ids)
            report["listed"] += listed
            if prices:
                books["draftkings"] = prices
        except Exception as err:
            report["failed"] += 1
            print(f"{game_id}: ESPN prices skipped: {err}")
        match = next((e for e in events if names.get(e["home_team"]) == home and names.get(e["away_team"]) == away and abs(utc(e["commence_time"]) - ko) < timedelta(hours=12)), None)
        if match:
            try:
                books.update(api_prices(api_event_odds(settings, match["id"]), {n: a for n, a in names.items() if a in (home, away)}, ids))
            except RuntimeError as err:
                report["failed"] += 1
                print(err)
        seen = max(now, datetime.now(UTC).replace(second=0, microsecond=0)) if root == OUT else now
        for book, markets in books.items():
            for market, prices in markets.items():
                report["priced"] += len(prices)
                games, _ = files.setdefault(f, (read(f), []))
                if add(games, game_id, ko, book, market, prices, seen):
                    files[f][1].append(game_id)
    for f, (games, changed) in files.items():
        if changed:
            save(f, games)
    return report


if __name__ == "__main__":
    r = snapshot()
    print(f"{r['games']} upcoming games, {r['listed']} DraftKings scorer entries at ESPN, {r['priced']} prices read, The Odds API {'on' if r['odds_api'] else 'off'}, {r['failed']} requests failed")
