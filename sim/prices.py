"""DraftKings prices for NFL player props from The Odds API (the-odds-api.com), on the free plan's 500 credits a month. Standard library only.

One credit buys one market for one game. Every credit is counted by what the service says is left, never by our own sums:

    final   once per game, in the last run before kickoff, because prices near kickoff matter most. Never skipped for an early look
    early   once per game, up to 36 hours before kickoff, and only while enough is left for a final look at every other game this month

The last RESERVE credits are never spent. A failed request is not repeated, because it may have been charged. A price is only used when it
is for the line we show. The key comes from the ODDS_API_KEY secret. Prices for this run wait in sim/cache, and each published game file
keeps the ones shown on the page. The service's terms allow showing and storing prices but not offering them as a data feed.
Set the repository variable PROP_PRICES to "false" to stop buying.
"""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from .timeutil import UTC, iso, utc

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "sim" / "cache" / "prop-prices.json"
API = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/"
# Most wanted first: when credits are short, the end of the list is left out.
MARKETS = {"player_receptions": "REC", "player_pass_tds": "PASSTD", "player_pass_interceptions": "INT", "player_reception_yds": "RECY", "player_rush_yds": "RUSHY",
           "player_pass_yds": "PASSY", "player_rush_attempts": "RUSH", "player_pass_completions": "CMP", "player_pass_attempts": "ATT"}
UNLISTED = ("INT",)                 # ESPN never has a line for these, so the line comes from here too
RESERVE = 50                        # credits that are never spent
RUN_LIMIT = 150                     # the most one start of the program may spend, whatever the service says is left
FINAL_MARKETS = 6                   # what an early look must leave for every later game
FINAL, EARLY = timedelta(minutes=45), timedelta(hours=36)


def allowed(kind, left, others):
    """How many markets may be bought for a game. `others` counts the later games this month, which still need their final look."""
    spare = left - RESERVE
    if kind == "final":
        return max(0, min(len(MARKETS), spare // (others + 1)))
    # This game needs its final look too.
    return len(MARKETS) if spare - len(MARKETS) >= FINAL_MARKETS * (others + 1) else 0


def look(kickoff, last, now):
    """Which look at the prices is due: "final", "early" or None. `last` is when this game's prices were last read."""
    left = kickoff - now
    if left <= timedelta(0) or left > EARLY:
        return None
    if left <= FINAL:
        return "final" if last is None or last < kickoff - FINAL else None
    return "early" if last is None else None


def parse(event):
    """[[player, stat, line, over, under]] from one game's answer. A player with two lines on one market is skipped, and so is a one-sided price."""
    found = {}
    for book in event.get("bookmakers") or []:
        if book.get("key") != "draftkings":
            continue
        for m in book.get("markets") or []:
            for o in m.get("outcomes") or []:
                who, line, price, side = o.get("description"), o.get("point"), o.get("price"), o.get("name")
                if m.get("key") in MARKETS and who and line is not None and isinstance(price, (int, float)) and abs(price) >= 100 and side in ("Over", "Under"):
                    found.setdefault((who, MARKETS[m["key"]]), {}).setdefault(line, {})[side] = int(price)
    return [[who, stat, line, s["Over"], s["Under"]] for (who, stat), lines in found.items() if len(lines) == 1 for line, s in lines.items() if len(s) == 2]


class Service:
    """Requests to the service, and the credits it says are left. Nothing here may print an address, because the key is in it."""
    def __init__(self, key, open=urllib.request.urlopen):
        self.key, self.open, self.left, self.spent = key, open, None, 0

    def get(self, path, **query):
        address = f"{API}{path}?" + "&".join(f"{k}={v}" for k, v in {"apiKey": self.key, **query}.items())
        try:
            with self.open(address, timeout=30) as r:
                self.count(r.headers)
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            self.count(e.headers or {})
            raise RuntimeError(f"refused with {e.code}") from None
        except Exception as e:
            raise RuntimeError(type(e).__name__) from None

    def count(self, headers):
        left = headers.get("x-requests-remaining")
        if left is not None:
            self.left = int(float(left))

    def events(self):
        """The coming games. Free, and says how many credits are left."""
        return self.get("events")

    def odds(self, event, markets):
        """One game's prices, or None when that could cost more than allowed."""
        if self.left is None or self.left - len(markets) < RESERVE or self.spent + len(markets) > RUN_LIMIT:
            return None
        self.left, self.spent = self.left - len(markets), self.spent + len(markets)  # counted first, in case no answer comes
        return parse(self.get(f"events/{event}/odds", bookmakers="draftkings", oddsFormat="american", markets=",".join(markets)))


def schedule(path=ROOT / "data" / "schedule.js"):
    """{ESPN id: (kickoff, home, away)} for the games still to be played."""
    raw = Path(path).read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    return {str(g["id"]): (utc(g["startUtc"]), g["home"]["name"], g["away"]["name"]) for week in weeks.values() for g in week if g["statusName"] == "STATUS_SCHEDULED"}


def published(folder):
    """{ESPN id: {"at", "lines"}} with the prices already on the site, so a run that buys none keeps showing them with their time."""
    index, out = folder / "index.json", {}
    for row in json.loads(index.read_text(encoding="utf-8"))["games"] if index.exists() else []:
        main = json.loads((folder / row["file"]).read_text(encoding="utf-8"))
        if at := main["meta"].get("prices_at"):
            out[str(row["espn"])] = {"at": at, "lines": [[p["name"], s, x["line"]["value"], *x["line"]["price"]] for p in main["players"] for s, x in p["stats"].items() if (x.get("line") or {}).get("price")]}
    return out


def month_end(now):
    """When the credits come back: the first of the next month."""
    return datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC)


def collect(espn, now, games, have, service):
    """`have` with new prices for the games in `espn` that are due a look. `games` comes from schedule()."""
    due = {e: k for e in espn if e in games and (k := look(games[e][0], have[e]["at"] and utc(have[e]["at"]) if e in have else None, now))}
    if not due:
        return have
    listed = {(x["home_team"], x["away_team"]): x for x in service.events()}
    print(f"prices: {service.left} credits left, {len(due)} games due a look", flush=True)
    # Final looks first, then the soonest kickoff.
    for e in sorted(due, key=lambda e: (due[e] != "final", games[e][0])):
        kickoff, home, away = games[e]
        event = listed.get((home, away))
        if not event or abs(utc(event["commence_time"]) - kickoff) > timedelta(hours=12):
            print(f"prices: {away} at {home} isn't listed", flush=True)
            continue
        # Games due a final look now that come later in this loop still need theirs, so they count too.
        others = sum(now < k <= month_end(now) and x != e and not (x in have and look(k, utc(have[x]["at"]), now) is None and k - now <= FINAL) for x, (k, *_) in games.items())
        markets = list(MARKETS)[:allowed(due[e], service.left or 0, others)]
        if not markets:
            print(f"prices: no credits to spare for the {due[e]} look at {away} at {home}", flush=True)
            continue
        try:
            lines = service.odds(event["id"], markets)
        except RuntimeError as err:
            print(f"prices: {away} at {home} skipped, {err}", flush=True)
            continue
        if lines:
            have = {**have, e: {"at": iso(now), "lines": lines}}
        print(f"prices: {due[e]} look at {away} at {home}, {len(lines or [])} props, {service.left} credits left", flush=True)
    return have


def prepare(espn, now, folder, key=None, cache=CACHE):
    """Leaves the prices for this run in the cache. Without a key, or after a fault, that is only what is already on the site."""
    key = os.environ.get("ODDS_API_KEY", "").strip() if key is None else key
    have = {}
    try:
        have = published(folder)
        if key and os.environ.get("PROP_PRICES") != "false":
            have = collect([str(e) for e in espn], now, schedule(), have, Service(key))
    except Exception as err:   # the simulator must go on without prices
        print(f"prices skipped: {type(err).__name__}: {err}", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(have), encoding="utf-8")


def read(espn, at, cache=CACHE):
    """(when they were read, {(player, stat): (line, over, under)}) for one game, from no later than `at`."""
    game = json.loads(cache.read_text(encoding="utf-8")).get(str(espn)) if cache.exists() else None
    if not game or utc(game["at"]) > at:
        return None, {}
    return game["at"], {(who, stat): (line, over, under) for who, stat, line, over, under in game["lines"]}
