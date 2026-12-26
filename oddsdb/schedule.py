"""When to look, what it costs, and what to give up when credits are short. Pure functions, no clock and no files.

A group of markets (registry.GROUPS) has `bands`: [[within, gap], ...] meaning "within this many seconds of the start, look every gap seconds",
nearest first, the last one with within=None for anything further out. `open` is how long before the start the group is first looked at
(None: as soon as the game is listed). `last` asks for one look inside the final ten minutes even when the gap is longer than that.
`lines` is one request for all games of a league; the other groups cost their markets for each game.

    python -m oddsdb.schedule      prints the expected credits per month of each preset
"""
import copy
import math
from bisect import bisect_right
from datetime import datetime, timezone

from . import registry

HOUR, DAY = 3600, 86400
WEEK, MONTH, LAST = 7 * DAY, 30 * DAY, 600
GAMES = {"nfl": 62, "nba": 213}
ORDER = ("lines", "props", "periods", "alternates")   # most wanted first
TARGET = [[HOUR, 60], [6 * HOUR, 300], [DAY, 900], [None, HOUR]]
MAX_STRETCH = 12


def _group(bands, opens=None, on=True, last=True):
    return {"on": on, "bands": bands, "open": opens, "last": last}


_OFF = _group(TARGET, on=False)
PRESETS = {
    "free": {"size": 500, "reserve": 50, "leagues": ["nfl"], "groups": {"lines": _group([[None, 12 * HOUR]]), "props": _OFF, "periods": _OFF, "alternates": _OFF}},
    "lean": {"size": 20_000, "reserve": 200, "leagues": ["nfl", "nba"], "groups": {
        "lines": _group([[HOUR, 600], [6 * HOUR, HOUR], [DAY, 4 * HOUR], [None, 12 * HOUR]]),
        "props": _group([[HOUR, HOUR], [None, 12 * HOUR]], 12 * HOUR), "periods": _OFF, "alternates": _OFF}},
    "standard": {"size": 100_000, "reserve": 1000, "leagues": ["nfl", "nba"], "groups": {
        "lines": _group([[HOUR, 120], [6 * HOUR, 600], [DAY, 1800], [None, 2 * HOUR]]),
        "props": _group([[HOUR, 600], [6 * HOUR, 2 * HOUR], [None, 6 * HOUR]], 2 * DAY), "periods": _OFF, "alternates": _OFF}},
    "full": {"size": 5_000_000, "reserve": 10_000, "leagues": ["nfl", "nba"], "groups": {
        "lines": _group(TARGET), "props": _group(TARGET, WEEK), "periods": _group(TARGET, WEEK), "alternates": _group(TARGET, WEEK)}},
}


def preset(name):
    if name not in PRESETS:
        raise ValueError(f"no preset called {name!r}: {', '.join(PRESETS)}")
    return {"enabled": False, "preset": name, "books": list(registry.SOURCE_BOOKS["the-odds-api"].values()), "live": None, **copy.deepcopy(PRESETS[name])}


def load(config):
    """A config file's settings over its preset. A group given in the file changes only the keys it names."""
    out = preset(config.get("preset", "free"))
    for k, v in config.items():
        if k == "groups":
            for name, group in v.items():
                out["groups"].setdefault(name, _group(TARGET, on=False)).update(group)
        else:
            out[k] = v
    return out


def markets(group, league):
    return registry.GROUPS[group][league]


def regions(books):
    return max(1, math.ceil(len(books) / 10))


def band(seconds_to_start, group):
    """The (within, gap) that applies, or None."""
    if seconds_to_start <= 0 or not group.get("on", True) or (group.get("open") and seconds_to_start > group["open"]):
        return None
    return next(((w, g) for w, g in group["bands"] if w is None or seconds_to_start <= w), None)


def gap(seconds_to_start, config):
    """Seconds between looks for one group's config, or None for no looking. From the start on it is `live`, which is off unless set."""
    if seconds_to_start <= 0:
        return config.get("live")
    found = band(seconds_to_start, config)
    return found and found[1]


def next_due(last, start, group, now, factor=None):
    """When the group is next due for a game starting at `start` and last read at `last`; None if never. `factor(within)` widens a band."""
    if now >= start or not group.get("on", True):
        return None
    opens = start - group["open"] if group.get("open") else None
    if last is None or last > now + 300:        # never read, or the clock went back
        return max(now, opens) if opens else now
    times = [max(last + g * (factor(w) if factor else 1), start - w if w else 0, opens or 0) for w, g in group["bands"]]
    if group.get("last") and last < start - LAST:
        times.append(max(start - LAST, opens or 0))
    due = min(times)
    return due if due < start else None


def _looks(group, league_has_games=True):
    """{within: looks} for one game."""
    out, low, end = {}, 0, group.get("open") or WEEK
    for within, g in group["bands"]:
        high = min(within or end, end)
        if high > low:
            out[within] = (high - low) / g
        low = max(low, high)
    return out


def _extra_last(group):
    """1 when the final ten minutes need a look that the gap alone wouldn't give."""
    found = band(LAST, group)
    return 1 if group.get("last") and found and found[1] > LAST else 0


def calendar(league):
    """A typical month's distinct start times, in seconds from its first midnight UTC, with a week after it."""
    out = []
    for day in range(MONTH // DAY + 7):
        if league == "nba":
            hours = (24, 24.5, 25, 26, 27)
        else:                                     # Sunday, Monday and Thursday nights
            hours = {0: (18, 21.4, 25.3), 1: (25.25,), 4: (25.25,)}.get(day % 7, ())
        out += [int(day * DAY + h * HOUR) for h in hours]
    return out


def _lines_looks(group, league):
    """{within: requests} over a month, walking the calendar at the shortest gap any coming game needs."""
    starts, out, t, last = calendar(league), {}, 0, None
    while t < MONTH:
        start = starts[bisect_right(starts, t)]
        due = next_due(last, start, group, t)
        if due is None:                           # nothing more for this game
            t = start
            continue
        if due > t:
            t = due
            continue
        found = band(start - t, group)
        if found:
            out[found[0]] = out.get(found[0], 0) + 1
        last, t = t, t + 1
    return out


def bands_cost(config, games=None):
    """{(league, group): {within: credits a month}}."""
    games, out, r = games or GAMES, {}, regions(config["books"])
    for league in config["leagues"]:
        for name, group in config["groups"].items():
            if not group.get("on", True) or not games.get(league):
                continue
            each = len(markets(name, league)) * r
            if name == "lines":
                out[league, name] = {w: n * each for w, n in _lines_looks(group, league).items()}
            else:
                looks = _looks(group)
                if _extra_last(group):
                    w = band(LAST, group)[0]
                    looks[w] = looks.get(w, 0) + 1
                out[league, name] = {w: n * each * games[league] for w, n in looks.items()}
    return out


def month(config, games=None):
    """Expected credits a month: {league: {group: credits, "total"}, "total"}. Assumes every market asked for comes back."""
    out = {league: {} for league in config["leagues"]}
    for (league, name), by in bands_cost(config, games).items():
        out[league][name] = round(sum(by.values()))
    for row in out.values():
        row["total"] = sum(row.values())
    out["total"] = sum(row["total"] for row in out.values())
    return out


def cost_per_game(league, config, games=None):
    """Expected credits for one game, with its share of the league's lines requests."""
    games = games or GAMES
    return month(config, games).get(league, {}).get("total", 0) / games[league] if games.get(league) else 0


def month_end(now):
    """When the credits come back: the first of the next month, UTC."""
    t = datetime.fromtimestamp(now, timezone.utc)
    return int(datetime(t.year + t.month // 12, t.month % 12 + 1, 1, tzinfo=timezone.utc).timestamp())


class Budget:
    """Decides what may be bought, from the credits the service says are left.

    Enough for one last look at every game still to come this month is never spent on an earlier look. When the plan until the reset
    costs more than what is spare, gaps are widened starting with the furthest band.
    """
    def __init__(self, config, left, now, known=None, games=None):
        """`known` is {league: games already listed before the reset}; the month's usual number stands in when more are still to come."""
        self.config, self.left, self.reserve = config, left, config["reserve"]
        games, fraction = games or config.get("games") or GAMES, min(1, (month_end(now) - now) / MONTH)
        r, self.keep = regions(config["books"]), 0
        on = {n for n, g in config["groups"].items() if g.get("on", True) and g.get("last")}
        for league in config["leagues"]:
            count = max((known or {}).get(league, 0), math.ceil(games.get(league, 0) * fraction))
            if "lines" in on:                     # one request serves every game starting together
                slots = len([s for s in calendar(league) if s < MONTH])
                self.keep += math.ceil(count * min(1, slots / max(1, games.get(league, 1)))) * len(markets("lines", league)) * r
            self.keep += count * sum(len(markets(n, league)) for n in on - {"lines"}) * r
        planned = {}
        for by in bands_cost(config, games).values():
            for w, credits in by.items():
                planned[w] = planned.get(w, 0) + credits * fraction
        self.factors = {}
        short = sum(planned.values()) - max(0, (left or 0) - self.reserve)
        for w in sorted(planned, key=lambda w: -(w or math.inf)):
            take = min(max(0, short), planned[w] * (1 - 1 / MAX_STRETCH))
            self.factors[w] = planned[w] / (planned[w] - take) if planned[w] else 1
            short -= take

    def factor(self, within):
        return self.factors.get(within, 1) if self.left is not None else 1

    def allow(self, cost, last_look=False):
        """May this be bought? `last_look` is a game's one look inside the final ten minutes, which the kept credits are for."""
        if self.left is None:
            return False
        return self.left - cost >= self.reserve + (0 if last_look else self.keep)


def table():
    rows = [f"{'preset':<10}{'size':>10}{'league':>8}" + "".join(f"{g:>12}" for g in ORDER) + f"{'total':>12}{'per game':>10}"]
    for name, p in PRESETS.items():
        config = preset(name)
        got = month(config)
        for league in config["leagues"]:
            rows.append(f"{name:<10}{p['size']:>10,}{league:>8}" + "".join(f"{got[league].get(g, 0):>12,}" for g in ORDER)
                        + f"{got[league]['total']:>12,}{cost_per_game(league, config):>10,.0f}")
        rows.append(f"{name:<10}{'':>10}{'all':>8}{'':>48}{got['total']:>12,}   ({got['total'] / p['size']:.0%} of size)")
    return "\n".join(rows)


if __name__ == "__main__":
    print(table())
