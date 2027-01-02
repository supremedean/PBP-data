"""The service that collects prices: `python -m oddsdb.collect [--once] [--config FILE] [--home DIR]`.

It does nothing unless the config says `enabled` and a key is found for a source the config names (`source`, and `fallback` if set):
PROPLINE_API_KEY or the macOS Keychain item playbyplay-propline, ODDS_API_KEY or playbyplay-odds-api. No other key is looked for.
A fallback runs only while the source has been failing for 15 minutes, has spent its day's requests, or has no key.
There is no queue to keep: what is due comes from the games the source lists and the last good poll of each in the database, so a restart
or a sleeping computer loses nothing. Closest start first. A failing request backs off, and a failing source is rested without stopping others.
"""
import argparse
import fcntl
import gzip
import json
import logging
import logging.handlers
import os
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db as odds
from . import aside, match, schedule
from .adapters.common import Error, Meta
from .adapters.propline import PropLine
from .adapters.the_odds_api import TheOddsAPI
from .quote import Look

SITE_FILES = ("data/schedule.js", "data/core.js", "data/props.json")
# source: (environment variable, Keychain item, adapter)
KEYS = {"propline": ("PROPLINE_API_KEY", "playbyplay-propline", PropLine), "the-odds-api": ("ODDS_API_KEY", "playbyplay-odds-api", TheOddsAPI)}
FALLBACK_AFTER = 900        # how long the source must be failing before a named fallback is used
IDLE = 3600                 # PropLine: how often to look for games when none are listed
LIGHT_IDLE = 6 * 3600       # the same for a light league (schedule.LIGHT)
LIVE_FOR = 4 * 3600         # how long after the start a game is still looked at, when `live` is set
# Settings the collector reads beyond the preset's (schedule.load). A new config.json holds these, switched off.
DEFAULTS = {"enabled": False, "notify": True, "min_free_gb": 5, "raw_days": 3, "volume": None, "site": None, "site_url": None,
            "backup": None, "keep_days": 30, "rate": 2, "events_every": 300}
# A new config.json. One written before there was a `source` keeps meaning The Odds API, so these are never merged into it.
NEW = {"source": "propline", "fallback": None, "preset": "propline", **DEFAULTS, "raw_days": 1}      # PropLine's answers come to 1.5 GB a day


class Stop(Exception):
    """A reason to end the program, not to wait."""


def find_key(env=os.environ, run=subprocess.run, platform=sys.platform, source="the-odds-api"):
    variable, service, _ = KEYS[source]
    key = env.get(variable, "").strip()
    if key or platform != "darwin":
        return key or None
    try:
        got = run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return got.stdout.strip() or None if got.returncode == 0 else None


def unavailable(home, volume=None, ismount=os.path.ismount):
    """Why nothing may be written under `home` yet, or None. Asked before any folder is made, so an unplugged drive stays unplugged."""
    parts = Path(home).absolute().parts
    if not volume and len(parts) > 2 and parts[1] == "Volumes":
        volume = str(Path(*parts[:3]))
    if volume and not ismount(os.path.realpath(volume)):
        return f"the drive {volume} isn't mounted"
    return None


def read_config(path):
    """The file's settings over the defaults and its preset. A missing file is written, switched off."""
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(NEW, indent=1) + "\n", encoding="utf-8")
    return settings(path)


def settings(path):
    """The same, writing nothing: a missing file reads as a new one."""
    path = Path(path)
    return schedule.load({**DEFAULTS, **json.loads(path.read_text(encoding="utf-8"))} if path.exists() else NEW)


def last_good(conn, ref_id, markets, books):
    """When a good poll last asked for all these markets from all these books for one game."""
    rows = conn.execute("SELECT a.markets, a.books, max(p.at) AS at FROM poll p JOIN ask a ON a.id = p.ask_id WHERE p.event_ref_id=? AND p.ok=1 GROUP BY a.id", (ref_id,))
    return max((r["at"] for r in rows if set(markets) <= set(r["markets"].split(",")) and set(books) <= set(r["books"].split(","))), default=None)


def write_json(path, value):
    part = Path(f"{path}.part")
    part.write_text(json.dumps(value), encoding="utf-8")
    os.replace(part, path)


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Backoff:
    """Per request: waits double from 5 s to 15 minutes, with jitter. Kept in memory only."""
    def __init__(self, rng=random.random):
        self.rng, self.held = rng, {}

    def fail(self, key, now, at_least=0):
        fails = self.held.get(key, (0, 0))[0] + 1
        wait = max(at_least, min(900, 5 * 2 ** min(fails - 1, 10)) * (0.5 + self.rng() / 2))
        self.held[key] = (fails, now + wait)
        return wait

    def ok(self, key):
        self.held.pop(key, None)

    def until(self, key, now):
        until = self.held.get(key, (0, 0))[1]
        return until if until - now <= 3600 else now      # the clock went back


class Collector:
    def __init__(self, home, config, adapters, key="", clock=time.time, monotonic=time.monotonic, sleep=None, rng=random.random,
                 opener=urllib.request.urlopen, disk_usage=shutil.disk_usage, ismount=os.path.ismount, run=subprocess.run):
        self.home, self.config, self.adapters = Path(home), config, list(adapters)
        self.keys = [k for k in ([key] if isinstance(key, str) else key) if k]
        self.fallback = schedule.fallback(config)
        self.stop = threading.Event()
        self.clock, self.monotonic, self.sleep = clock, monotonic, sleep or self.stop.wait
        self.opener, self.disk_usage, self.ismount, self.run_command = opener, disk_usage, ismount, run
        self.backoff = Backoff(rng)
        self.db = self.inode = self.lock = self.matcher = self.matched = self.log_handler = self.said = None
        self.had_db, self.last_request, self.site_checked, self.health_checked, self.sequence = False, None, None, 0, 0
        self.listed, self.listed_at, self.left, self.breaker, self.factors = {}, {}, {}, {}, {}
        self.left_day, self.paused, self.failing, self.spent = {}, {}, {}, set()
        self.logger = logging.Logger("odds")

    # ---- storage
    def log(self, what, **more):
        line = json.dumps({"at": datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "what": what, **more}, default=str)
        for key in self.keys:
            line = line.replace(key, "***")
        if self.log_handler:
            self.logger.info(line)
        else:
            print(line, file=sys.stderr, flush=True)

    def ready(self):
        """None when it is safe to collect, else the reason to wait. Opens the lock, the log and the database."""
        if why := unavailable(self.home, self.config.get("volume"), self.ismount):
            return why
        path = self.home / "odds.db"
        if self.db and (not path.exists() or path.stat().st_ino != self.inode):
            self.close()
        if self.had_db and not path.exists():
            return "the database is gone; not starting an empty one"
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            if not os.access(self.home, os.W_OK):
                return f"{self.home} can't be written to"
            if not self.lock:
                lock = open(self.home / "collect.lock", "a")
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    lock.close()
                    raise Stop("another collector is already running")
                self.lock = lock
            if not self.log_handler:
                (self.home / "logs").mkdir(exist_ok=True)
                self.log_handler = logging.handlers.RotatingFileHandler(self.home / "logs" / "collect.jsonl", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
                self.logger.addHandler(self.log_handler)
            if self.disk_usage(self.home).free < self.config["min_free_gb"] * 1e9:
                return f"less than {self.config['min_free_gb']} GB free: collecting has stopped"
            if not self.db:
                self.db = odds.connect(path)
                self.inode, self.had_db, self.matcher, self.matched = path.stat().st_ino, True, None, None
        except (OSError, sqlite3.Error, RuntimeError) as e:
            self.close()
            return f"{self.home}: {type(e).__name__}: {e}"
        return None

    def close(self):
        if self.db:
            try:
                self.db.close()
            except sqlite3.Error:
                pass
        if self.log_handler:
            self.logger.removeHandler(self.log_handler)
            self.log_handler.close()
        if self.lock:
            self.lock.close()
        self.db = self.lock = self.log_handler = None

    def state(self, status, now):
        """state.json: what health.py can't read from the database. Only written where writing is safe."""
        path, size = self.home / "state.json", 0
        state = read_json(path, {})
        for f in (self.home / "odds.db", self.home / "odds.db-wal"):
            size += f.stat().st_size if f.exists() else 0
        sizes = state.get("sizes", {})
        sizes.setdefault(datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d"), size)
        state.update(at=int(now), status=status, sizes=dict(sorted(sizes.items())[-60:]), left={**state.get("left", {}), **self.left},
                     left_day={**state.get("left_day", {}), **self.left_day}, factors=self.factors)
        listed = state.get("listed", {})
        for name in {a for a, _ in self.listed}:
            listed[name] = [e["ref"] for (a, _), events in self.listed.items() if a == name for e in events]
        state["listed"] = listed
        write_json(path, state)

    # ---- the site's files
    def _site_files(self, now):
        """The files to fetch. The simulator's game files come last, by when its list has just been fetched."""
        yield from (*SITE_FILES, f"{match.SIM}/index.json")
        try:
            yield from match.simulated(self.home / "site", now)
        except (KeyError, ValueError) as e:
            self.log("site files unreadable", root=match.SIM, error=type(e).__name__)

    def refresh_site(self, now):
        url = self.config.get("site_url")
        if not url or self.site_checked is not None and now - self.site_checked < 3600:
            return
        self.site_checked = now
        if not url.startswith("https://"):
            return self.log("site_url must be https", url=url)
        seen = read_json(self.home / "site" / "etags.json", {})
        for name in self._site_files(now):
            target = self.home / "site" / name
            headers = {h: v for h, v in (("If-None-Match", seen.get(name, {}).get("etag")), ("If-Modified-Since", seen.get(name, {}).get("modified"))) if v and target.exists()}
            try:
                with self.opener(urllib.request.Request(url.rstrip("/") + "/" + name, headers=headers), timeout=30) as r:
                    body, got = r.read(), {"etag": r.headers.get("ETag"), "modified": r.headers.get("Last-Modified")}
                target.parent.mkdir(parents=True, exist_ok=True)
                Path(f"{target}.part").write_bytes(body)
                os.replace(f"{target}.part", target)
                seen[name] = got
            except urllib.error.HTTPError as e:
                if e.code != 304:
                    self.log("site file refused", file=name, code=e.code)
            except OSError as e:
                self.log("site file failed", file=name, error=type(e).__name__)
        if (self.home / "site").exists():
            write_json(self.home / "site" / "etags.json", seen)

    def match(self):
        """The matcher, rebuilt when the site's files change. A file caught half written keeps the old one."""
        root = Path(self.config.get("site") or match.ROOT)
        if self.config.get("site_url") and all((self.home / "site" / f).exists() for f in SITE_FILES):
            root = self.home / "site"
        try:
            stamp = (str(root), *((root / f).stat().st_mtime_ns for f in SITE_FILES), max((f.stat().st_mtime_ns for f in (root / match.SIM).glob("**/*.json")), default=0))
            if stamp != self.matched:
                games, players = match.site(root)
                with odds.transaction(self.db):
                    self.matcher = match.Matcher(self.db, games, players)
                    settled = self.matcher.again()
                if settled:
                    self.log("players matched", count=settled)
                self.matched = stamp
        except sqlite3.Error:
            raise
        except Exception as e:
            self.log("site files unreadable", root=str(root), error=type(e).__name__)
        if not self.matcher:
            self.matcher = match.Matcher(self.db, [], {})
        return self.matcher

    # ---- requests
    def request(self, adapter, what, call, ref_id=None, cost=0):
        """One rate-limited request. Returns (result, Meta), or None after noting the failure."""
        name, now = adapter.name, self.clock()
        if self.stop.is_set() or now < self.backoff.until((name,), now) or now < self.paused.get(name, 0):
            return None
        if self.last_request is not None and (wait := self.last_request + 1 / self.config["rate"] - self.monotonic()) > 0:
            self.sleep(wait)
        self.last_request = self.monotonic()
        if cost and self.left.get(name) is not None:
            self.left[name] -= cost                      # counted first, in case no answer comes
        key, error = (name, *what), None
        try:
            result, meta = call()
        except Error as e:
            meta, error, code, retry = e.meta, str(e), e.code, e.retry
            if e.after:                                  # the server said how long, so nothing is asked of it before then
                self.paused[name] = self.clock() + min(e.after, schedule.DAY)
        except (sqlite3.Error, OSError):
            raise
        except Exception as e:                           # a fault in one adapter must not stop the others
            meta, error, code, retry = Meta(), type(e).__name__, None, True
        now = self.clock()
        if meta.left is not None:
            self.left[name], self.left_day[name] = meta.left, schedule.day_start(now)
        for why in meta.problems:
            odds.issue(self.db, "outcome", f"{name}: {why}"[:300], int(now))
        self.save_raw(meta, what, now)
        if error is None:
            self.backoff.ok(key)
            self.backoff.ok((name,))
            self.breaker.pop(name, None)
            self.failing.pop(name, None)
            return result, meta
        odds.log_poll(self.db, name, int(now), False, ref_id, ms=meta.ms, bytes=meta.bytes, cost=meta.cost, error=f"{code or ''} {error}".strip())
        self.failing.setdefault(name, now)
        wait = self.backoff.fail(key, now, 0 if retry else 3600)
        self.log("request failed", source=name, request="/".join(map(str, what)), code=code, error=error, wait=round(wait))
        if code == 429:                                  # too fast: the whole source pauses
            self.backoff.fail((name,), now)
        elif code in (401, 403):
            self.backoff.fail((name,), now, 900)
        elif code not in (404, 422):                     # those are about one game, not the source
            self.breaker[name] = self.breaker.get(name, 0) + 1
            if self.breaker[name] >= 5:                  # rest it, then let one request try
                rest = min(900, 60 * 2 ** min(self.breaker[name] - 5, 6))
                self.backoff.held[(name,)] = (0, now + rest)
                self.log("source rested", source=name, seconds=rest)
        return None

    def save_raw(self, meta, what, now):
        if not self.config["raw_days"] or not meta.raw:
            return
        day = self.home / "raw" / datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
        day.mkdir(parents=True, exist_ok=True)
        self.sequence += 1
        raw = meta.raw
        for key in self.keys:
            raw = raw.replace(key.encode(), b"***")
        (day / f"{int(now)}-{'-'.join(str(w) for w in what)}-{self.sequence}.json.gz".replace("/", "_")).write_bytes(gzip.compress(raw))

    def fetch_events(self, adapter, league):
        got = self.request(adapter, (league, "events"), lambda: adapter.events(league))
        if not got:
            return
        events, meta = got
        now = int(self.clock())
        self.listed[adapter.name, league], self.listed_at[adapter.name, league] = events, now
        matcher = self.match()
        with odds.transaction(self.db):
            for e in events:
                odds.event_ref(self.db, Look(adapter.name, league, e["ref"], e["home"], e["away"], e["start_at"], now, [], []), matcher)
        odds.log_poll(self.db, adapter.name, now, True, ms=meta.ms, bytes=meta.bytes, cost=meta.cost)

    def record(self, looks, meta):
        """Saves what one request brought. Its time, size and cost are counted on one poll only."""
        extra, matcher, totals = {"ms": meta.ms, "bytes": meta.bytes, "cost": meta.cost}, self.match(), {"rows": 0, "changed": 0, "gone": 0}
        for look in looks:
            # The answer's start time wins over the older list, or a game it says has started would be bought again and again.
            for e in self.listed.get((look.source, look.league), []):
                if e["ref"] == look.ref:
                    e["start_at"] = look.start_at
            if look.live and self.config.get("live") is None:
                continue
            try:
                saved = odds.record(self.db, look, matcher, **extra)
            except sqlite3.OperationalError:
                raise
            except Exception as e:                       # one game that can't be saved must not stop the rest
                self.backoff.fail((look.source, "game", look.ref), self.clock(), 900)
                odds.issue(self.db, "not saved", f"{look.source} {look.league} game {look.ref}: {type(e).__name__}", int(self.clock()))
                self.log("not saved", source=look.source, game=look.ref, error=type(e).__name__)
                continue
            for k, v in saved.items():
                totals[k] += v
            extra = {}
        return extra, totals

    def config_for(self, adapter):
        return self.fallback if self.fallback and adapter.name == self.config["fallback"] else self.config

    def needed(self, adapter, now):
        """False for a named fallback while the source is doing its work."""
        if not self.fallback or adapter.name != self.config["fallback"]:
            return True
        first = self.config["source"]
        if all(a.name != first for a in self.adapters) or first in self.spent:
            return True
        return first in self.failing and now - self.failing[first] >= FALLBACK_AFTER

    def spare(self, adapter, now):
        """Requests left above the reserve today: our own count, or the server's when it is lower."""
        config, today = self.config_for(adapter), schedule.day_start(now)
        used = self.db.execute("SELECT coalesce(sum(p.cost), 0) FROM poll p JOIN source s ON s.id = p.source_id WHERE s.key=? AND p.at>=?", (adapter.name, today)).fetchone()[0]
        left = config["size"] - used
        if self.left_day.get(adapter.name) == today:
            left = min(left, self.left[adapter.name])
        return left - config["reserve"]

    def buy_slate(self, adapter, league):
        """One request for everything about a league's games."""
        config = self.config_for(adapter)
        markets, books = self.slate_markets(config, league), config["books"]
        apps = config.get("aside", {}).get(league)
        got = self.request(adapter, (league, "odds"), lambda: adapter.odds(league, markets, books, **({"aside": apps} if apps else {})), cost=1)
        if not got:
            return
        looks, meta = got
        seen, there = int(self.clock()), {x.ref for x in looks}
        missing = [Look(adapter.name, league, e["ref"], e["home"], e["away"], e["start_at"], seen, list(markets), list(books))
                   for e in self.listed.get((adapter.name, league), []) if e["ref"] not in there and e["start_at"] > seen]
        self.listed[adapter.name, league] = [{"ref": x.ref, "home": x.home, "away": x.away, "start_at": x.start_at} for x in looks]
        self.listed_at[adapter.name, league] = seen
        extra, totals = self.record(looks + missing, meta)
        if extra:
            odds.log_poll(self.db, adapter.name, seen, True, **extra)
        self.log("slate", source=adapter.name, league=league, games=len(looks), left=meta.left, **totals)
        if meta.aside:
            self.save_aside(meta.aside, seen)

    def save_aside(self, boards, at):
        """The pick'em apps' lines, in files of their own. Never worth stopping the sportsbooks for."""
        try:
            self.log("aside", games=len(boards), changed=sum(aside.save(self.home, b, at) for b in boards))
        except Exception as e:
            self.log("aside not saved", error=type(e).__name__)

    @staticmethod
    def slate_markets(config, league):
        return [m for g in schedule.ORDER if config["groups"].get(g, {}).get("on") for m in schedule.markets(g, league, config["source"])]

    def slate_jobs(self, adapter, now):
        """jobs() for a source with a daily quota: at most one request a league, due when any of its games is."""
        config, name, out, soonest = self.config_for(adapter), adapter.name, [], now + 30
        spare = self.spare(adapter, now)
        if spare <= 0:
            if name not in self.spent:
                self.log("day's requests spent", source=name, resumes="00:00 UTC")
            self.spent.add(name)
            return out, soonest
        self.spent.discard(name)
        coming = {lg: [e for e in self.listed.get((name, lg), []) if e["start_at"] > now and now >= self.backoff.until((name, "game", e["ref"]), now)]
                  for lg in config["leagues"]}
        known = {}
        for r in self.db.execute("SELECT DISTINCT league, start_at FROM event WHERE start_at > ? AND start_at < ?", (now, now + 2 * schedule.DAY)):
            known.setdefault(r["league"], []).append(r["start_at"])
        budget = schedule.DayBudget(config, spare, now, {lg: [e["start_at"] for e in events] for lg, events in coming.items()}, known)
        self.factors = {str(w or 0): round(f, 2) for w, f in budget.factors.items()}
        if any(schedule.light(config, lg) for lg in config["leagues"]):
            self.factors["light"] = budget.light_factor and round(budget.light_factor, 2)
        refs = dict(self.db.execute("SELECT r.ref, r.id FROM event_ref r JOIN source s ON s.id = r.source_id WHERE s.key=?", (name,)).fetchall())
        for league, events in coming.items():
            if now < self.backoff.until((name, league, "odds"), now):
                continue
            markets, at_listed = self.slate_markets(config, league), self.listed_at.get((name, league))
            due, final, start = False, False, float("inf")
            light, on = schedule.light(config, league), schedule.groups_on(config, league).values()
            factor = (lambda _: budget.light_factor or 1) if light else budget.factor
            if at_listed is None or not events and not 0 <= now - at_listed < (LIGHT_IDLE if light else IDLE):
                due = True
            for e in events:
                last = last_good(self.db, refs.get(e["ref"]), markets, config["books"])
                for group in on:
                    at = schedule.next_due(last, e["start_at"], group, now, factor)
                    if at is None:
                        continue
                    if at > now:
                        soonest = min(soonest, at)
                        continue
                    due, start = True, min(start, e["start_at"])
                    final = final or bool(group.get("last")) and e["start_at"] - now <= schedule.LAST and (last is None or last < e["start_at"] - schedule.LAST)
            if due and budget.allow(final, light):
                budget.spend(light)
                out.append((float("inf") if light else start, (name, league, "odds"), lambda lg=league: self.buy_slate(adapter, lg)))
        return out, soonest

    def buy_lines(self, adapter, league, events):
        markets, books = schedule.markets("lines", league), self.config_for(adapter)["books"]
        cost = len(markets) * schedule.regions(books)
        got = self.request(adapter, (league, "lines"), lambda: adapter.lines(league, books), cost=cost)
        if not got:
            return
        looks, meta = got
        seen, there = int(self.clock()), {x.ref for x in looks}
        # A listed game the answer leaves out has no prices now, so what it showed before is gone.
        missing = [Look(adapter.name, league, e["ref"], e["home"], e["away"], e["start_at"], seen, list(markets), list(books))
                   for e in events if e["ref"] not in there and e["start_at"] > seen]
        extra, totals = self.record(looks + missing, meta)
        if extra:
            odds.log_poll(self.db, adapter.name, seen, True, **extra)
        self.log("lines", source=adapter.name, league=league, games=len(looks), cost=meta.cost, left=meta.left, **totals)

    def buy_event(self, adapter, league, e, ref_id, markets):
        books = self.config_for(adapter)["books"]
        cost = len(markets) * schedule.regions(books)
        got = self.request(adapter, (league, e["ref"]), lambda: adapter.props(league, e["ref"], markets, books), ref_id=ref_id, cost=cost)
        if not got:
            return
        look, meta = got
        look = look or Look(adapter.name, league, e["ref"], e["home"], e["away"], e["start_at"], int(self.clock()), list(markets), list(books))
        extra, totals = self.record([look], meta)
        if extra:                                        # it has started, so nothing is saved but the request is
            odds.log_poll(self.db, adapter.name, look.seen_at, True, ref_id, **extra)
        self.log("game", source=adapter.name, league=league, game=e["ref"], cost=meta.cost, left=meta.left, **totals)

    # ---- what is due
    def jobs(self, adapter, now):
        """([(start, run)] due now, the next time something will be)."""
        if getattr(adapter, "daily", False):
            return self.slate_jobs(adapter, now)
        config, name, out, soonest = self.config_for(adapter), adapter.name, [], now + 30
        books, live = config["books"], config.get("live")
        after = now - LIVE_FOR if live else now
        coming = {lg: [e for e in self.listed.get((name, lg), []) if e["start_at"] > after and now >= self.backoff.until((name, "game", e["ref"]), now)]
                  for lg in config["leagues"]}
        known = {lg: sum(now < e["start_at"] < schedule.month_end(now) for e in events) for lg, events in coming.items()}
        budget = schedule.Budget(config, self.left.get(name), now, known)
        self.factors = {str(w or 0): round(f, 2) for w, f in budget.factors.items()}
        refs = dict(self.db.execute("SELECT r.ref, r.id FROM event_ref r JOIN source s ON s.id = r.source_id WHERE s.key=?", (name,)).fetchall())

        def due(group, league, e):
            """(is it due, is it the last look)."""
            cfg = config["groups"][group]
            last = last_good(self.db, refs.get(e["ref"]), schedule.markets(group, league), books)
            if e["start_at"] <= now:                     # only listed here when `live` is set
                return (now if last is None or now - last >= live else last + live), False
            at = schedule.next_due(last, e["start_at"], cfg, now, budget.factor)
            final = bool(cfg.get("last")) and e["start_at"] - now <= schedule.LAST and (last is None or last < e["start_at"] - schedule.LAST)
            return at, final and schedule.gap(e["start_at"] - now, cfg) is not None

        r, wanted = schedule.regions(books), []      # (start, backoff key, [(markets, cost, is it the last look)], what to run)
        on = [g for g in schedule.ORDER if config["groups"].get(g, {}).get("on")]
        for league, events in coming.items():
            if "lines" in on:
                found = [(e, *due("lines", league, e)) for e in events]
                ready = [(e["start_at"], final) for e, at, final in found if at is not None and at <= now]
                soonest = min([soonest, *(at for _, at, _ in found if at is not None and at > now)])
                markets = schedule.markets("lines", league)
                if ready:
                    wanted.append((min(s for s, _ in ready), (name, league, "lines"), [(markets, len(markets) * r, any(f for _, f in ready))],
                                   lambda _, lg=league, ev=events: self.buy_lines(adapter, lg, ev)))
            for e in events:
                parts = []
                for group in on:
                    if group == "lines":
                        continue
                    at, final = due(group, league, e)
                    if at is not None and at <= now:
                        parts.append((schedule.markets(group, league), len(schedule.markets(group, league)) * r, final))
                    elif at is not None:
                        soonest = min(soonest, at)
                if parts:
                    wanted.append((e["start_at"], (name, league, e["ref"]), parts,
                                   lambda m, lg=league, e=e: self.buy_event(adapter, lg, e, refs.get(e["ref"]), m)))
        for start, key, parts, buy in sorted(wanted, key=lambda w: w[0]):      # the closest game gets the credits first
            if now < self.backoff.until(key, now):
                continue
            chosen = []
            for markets, cost, final in parts:
                if budget.allow(cost, final):
                    budget.left -= cost
                    chosen += markets
            if chosen:
                out.append((start, key, lambda buy=buy, m=chosen: buy(m)))
        return out, soonest

    def step(self, batch=20):
        """Does what is due now. Returns how many seconds until it is worth looking again."""
        now = self.clock()
        if why := self.ready():
            if why != self.said:
                self.log("waiting", why=why)
                self.said = why
                if self.log_handler:                     # the drive is there, so say it where health.py looks
                    try:
                        self.state(why, now)
                    except OSError:
                        pass
                    self.check_health(now)
            return 60
        self.said = None
        try:
            self.refresh_site(now)
            self.match()
            active = []
            for adapter in self.adapters:
                if self.needed(adapter, now):
                    active.append(adapter)
                else:                                    # forget its games, so health doesn't call them late
                    for league in self.config["leagues"]:
                        self.listed[adapter.name, league] = []
                        self.listed_at.pop((adapter.name, league), None)
            for adapter in active:
                if getattr(adapter, "daily", False):
                    continue                             # its one request lists the games too
                for league in self.config_for(adapter)["leagues"]:
                    at = self.listed_at.get((adapter.name, league))
                    if (at is None or not 0 <= now - at < self.config["events_every"]) and now >= self.backoff.until((adapter.name, league, "events"), now):
                        self.fetch_events(adapter, league)
            due, soonest = [], self.clock() + 30
            for adapter in active:
                found, at = self.jobs(adapter, self.clock())
                due, soonest = due + found, min(soonest, at)
            due.sort(key=lambda j: j[0])                 # closest start first
            for start, key, run in due[:batch]:
                if self.stop.is_set():
                    break
                if start > self.clock() or self.config.get("live"):
                    try:
                        run()
                    except (sqlite3.OperationalError, OSError):
                        raise
                    except Exception as e:               # held back, so a fault isn't paid for again at once
                        self.backoff.fail(key, self.clock(), 900)
                        self.log("fault", request="/".join(key), error=type(e).__name__)
            self.daily(self.clock())
            self.state("ok", self.clock())
            self.check_health(self.clock())
        except (sqlite3.Error, OSError) as e:
            self.log("storage failed", error=f"{type(e).__name__}: {e}")
            self.close()
            return 60
        return 0 if len(due) > batch else max(1, min(30, soonest - self.clock()))

    def daily(self, now):
        today = datetime.fromtimestamp(now, timezone.utc).date()
        state = read_json(self.home / "state.json", {})
        if state.get("daily") == str(today):
            return
        for folder in (self.home / "raw").glob("????-??-??"):
            if folder.name <= str(today - timedelta(days=self.config["raw_days"])):
                shutil.rmtree(folder, ignore_errors=True)
        errors = []
        try:
            from . import archive
            errors = (archive.daily(self.db, self.home, self.config, now=int(now)) or {}).get("errors", [])
        except ImportError:
            pass
        except Exception as e:
            errors = [f"{type(e).__name__}: {e}"]
        for why in errors:
            self.log("daily archive failed", error=why)
        write_json(self.home / "state.json", {**state, "daily": str(today), "archive_errors": errors[:20]})

    def check_health(self, now):
        if not self.config["notify"] or now - self.health_checked < 900 or not self.db:
            return
        self.health_checked = now
        try:
            from . import health
            health.notify(health.problems(health.report(self.db, self.home, self.config, now)), self.home, now, self.run_command)
        except Exception as e:
            self.log("health check failed", error=type(e).__name__)

    def serve(self, once=False):
        while not self.stop.is_set():
            wait = self.step(batch=10_000 if once else 20)
            if once:
                break
            self.stop.wait(wait)
        self.log("stopped")
        self.close()


def main(argv=None, env=os.environ, opener=urllib.request.urlopen):
    parser = argparse.ArgumentParser(prog="python -m oddsdb.collect", description=__doc__.split("\n")[0])
    parser.add_argument("--once", action="store_true", help="do what is due and end")
    parser.add_argument("--config", help="settings file (default HOME/config.json)")
    parser.add_argument("--home", default=str(odds.DEFAULT), help="where the database lives")
    args = parser.parse_args(argv)
    home, stop = Path(args.home).expanduser(), threading.Event()
    say = lambda text: print(f"odds collector: {text}", flush=True)
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    if args.config and not Path(args.config).exists():
        say(f"no config file at {args.config}")
        return 1
    path = Path(args.config) if args.config else home / "config.json"
    while not args.config and (why := unavailable(home)):
        say(f"waiting: {why}")
        if args.once or stop.wait(60):
            return 1 if args.once else 0
    try:
        while True:
            try:
                config = read_config(path)
                break
            except OSError as e:
                say(f"waiting: can't use {path}: {type(e).__name__}")
                if args.once or stop.wait(60):
                    return 1 if args.once else 0
    except ValueError as e:
        say(f"{path} is not right: {e}")
        return 1
    if not config["enabled"]:
        say(f"off: `enabled` is false in {path}")
        return 0
    names = list(dict.fromkeys(n for n in (config["source"], config.get("fallback")) if n))
    keys = {n: k for n in names if (k := find_key(env, source=n))}
    for n in names:
        if n not in keys:
            say(f"no key for {n} (set {KEYS[n][0]} or add the Keychain item {KEYS[n][1]})")
    if not keys:
        say("off: no key")
        return 0
    collector = Collector(home, config, [KEYS[n][2](k, opener) for n, k in keys.items()], key=list(keys.values()), opener=opener)
    collector.stop = stop
    collector.sleep = stop.wait
    try:
        collector.serve(args.once)
    except Stop as e:
        say(str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
