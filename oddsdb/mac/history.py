"""Saves the past odds PropLine's plan lets us have, on the Mac that collects, so they are still here after the plan ends.

    python history.py                 fetch what is missing, then stop. Safe to stop and run again
    python history.py --only props    or moves

Standard library only, and only backup.py beside it, so the two files run without the repo. Everything goes in ~/PlayByPlay/odds/history, private:
PropLine lets us keep it for our own use, also after cancelling, and forbids passing it on. Nothing from it belongs in the repo or on the site.

- props/<sport>/<from>_<to>.csv.gz: every graded player prop, one row a book, player, line and side: first and last line and price before the start, the
  result. As PropLine sends it. It puts a few made-up rows marked "(Watermark)" in every file and a `customer_token` made from our key in every row.
  A row on the edge of two files can be in both. <from> and <to> are when a prop was graded, not when it was played.
- moves/<sport>/<month>/<PropLine id>.json.gz: every price change of one game before its start, all books and markets.
- games/<sport>.json: PropLine's games with their ESPN ids, to join either to ours. books/<sport>.json: when each book's history starts.
- done.json: what is here, with its size and hash.

The props come first, then the moves of the leagues we model. Oldest first, because the plan reaches 180 days back and the oldest day falls off every day.
PropLine allows 1,000 games of moves a day, so this runs once a day until nothing is missing. Files also go to Google Drive, once each, up to DRIVE bytes.
"""
import argparse
import contextlib
import fcntl
import gzip
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup  # noqa: E402  (its folder in Drive, and how a file is sent there)

API = "https://api.prop-line.com/v1/"
SPORTS = ("football_nfl", "basketball_nba", "baseball_mlb", "hockey_nhl", "football_ncaaf", "basketball_wnba", "basketball_ncaab")
DEPTH = timedelta(days=179)      # the plan says 180
AFTER = timedelta(hours=8)       # a game is over this long after its start
SETTLED = timedelta(days=3)      # grades of a week can still change this long after it
WEEK = timedelta(days=7)
FIRST = datetime(2026, 4, 6, tzinfo=timezone.utc)      # a Monday, about when PropLine's history starts; the weeks are counted from it
GAMES = 950                      # games of moves in one UTC day, of the 1,000 allowed
KEEP_BACK = 50_000               # requests a day left for the collector and the site. A smaller plan has fewer than this, so it also ends the job there
A_DAY = 20_000_000_000           # bytes fetched in one run
ROOM = 40_000_000_000            # bytes this may take on the Mac
SPARE = 20_000_000_000           # disk to leave free; the collector stops under 5 GB
DRIVE = 4_000_000_000            # bytes of it in Google Drive, whose 15 GB mail and photos share
PARTS = ((None, "-24h"), ("-24h", "-3h"), ("-3h", "0"))      # how a game too big for one answer is asked for


class Stop(Exception):
    """Nothing more can be fetched now."""


class Slow(Exception):
    """No whole answer after three tries. A smaller question may get one."""


class Denied(Exception):
    """The plan doesn't include it: PropLine refused, or sent it with the prices blanked out."""


class Missing(Exception):
    """PropLine doesn't have it, or not in a shape we know."""


def key(service="playbyplay-propline", run=subprocess.run):
    """PropLine's key from this Mac's Keychain, as the collector reads it."""
    got = run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True, timeout=60)
    if got.returncode or not got.stdout.strip():
        raise Stop("the PropLine key can't be read from the Keychain")
    return got.stdout.strip()


def utcnow():
    return datetime.now(timezone.utc)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text):
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class Source:
    """PropLine, one request at a time. The key goes in a header, never in an address, and isn't passed on by a redirect."""

    def __init__(self, secret, opener=urllib.request.urlopen, sleep=time.sleep, timeout=300):
        self._key, self.open, self.sleep, self.timeout = secret, opener, sleep, timeout
        self.left, self.fetched, self.requests = None, 0, 0

    def get(self, path, query, target):
        """Writes the answer to `target`, unpacked, and returns it."""
        if self.left is not None and self.left < KEEP_BACK:
            raise Stop("too few requests left today")
        if self.fetched >= A_DAY:
            raise Stop("enough for one day")
        address = API + path + "?" + urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        for wait in (10, 60, None):
            request = urllib.request.Request(address, headers={"Accept-Encoding": "gzip"})
            request.add_unredirected_header("X-API-Key", self._key)
            self.requests += 1
            try:
                with self.open(request, timeout=self.timeout) as r:
                    self._count(r.headers)
                    self._save(r, target)
                self.sleep(0.5)
                return target
            except urllib.error.HTTPError as e:
                self._count(e.headers)
                said = self._said(e)
                if e.code == 401:
                    raise Stop("PropLine refused the key") from None
                if e.code == 403:
                    raise Denied("the plan doesn't include this") from None
                if e.code == 429:
                    pause = str((e.headers or {}).get("Retry-After") or "60")
                    pause = int(pause) if pause.isdigit() else 60
                    if "burst" not in said and ("daily" in said or pause > 900):       # requests, bandwidth or games of moves
                        raise Stop("today's allowance is used") from None
                    self.sleep(min(pause, 900))
                    continue
                if e.code < 500:
                    raise Missing(f"refused with {e.code}") from None
            except (OSError, EOFError, http.client.HTTPException):   # also a cut off answer, which gzip or the length gives away
                pass
            if wait:
                self.sleep(wait)
        raise Slow("no whole answer")

    @staticmethod
    def _said(e):
        try:
            said = e.read(100_000)
            return (gzip.decompress(said) if said[:2] == b"\x1f\x8b" else said).decode(errors="replace").lower()
        except (OSError, EOFError, http.client.HTTPException):
            return ""

    def _count(self, headers):
        with contextlib.suppress(TypeError, ValueError):
            self.left = int((headers or {}).get("X-Daily-Remaining"))

    def _save(self, r, target):
        wire = Path(f"{target}.wire")
        try:
            with open(wire, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            told = (r.headers or {}).get("Content-Length")
            if told and str(told).isdigit() and int(told) != wire.stat().st_size:
                raise EOFError
            self.fetched += wire.stat().st_size
            with open(wire, "rb") as f:
                packed = f.read(2) == b"\x1f\x8b"
            with (gzip.open if packed else open)(wire, "rb") as f, open(target, "wb") as out:
                shutil.copyfileobj(f, out, 1 << 20)
        finally:
            wire.unlink(missing_ok=True)


class History:
    def __init__(self, home, source, now=utcnow, status=None, drive=None):
        self.home, self.source, self.now, self.status_file, self.drive = Path(home), source, now, status, drive
        self.home.mkdir(parents=True, exist_ok=True)
        self.done_file, self.work = self.home / "done.json", self.home / ".part"
        self.done = json.loads(self.done_file.read_text()) if self.done_file.exists() else {}
        self.problems, self.wrote, self.waiting, self.stopped, self.saved_at = [], 0, {}, None, 0.0

    # ---- keeping

    def remember(self):
        part = self.done_file.with_suffix(".tmp")
        part.write_text(json.dumps(self.done, separators=(",", ":")))
        os.replace(part, self.done_file)
        self.report()

    def keep(self, name, plain, **facts):
        """Packs `plain` into its place under `name`, reads it back, and notes it."""
        target = self.home / name
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f".{target.name}.part")
        with open(plain, "rb") as f, open(part, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as z:
            shutil.copyfileobj(f, z, 1 << 20)
        with gzip.open(part, "rb") as z:
            while z.read(1 << 20):
                pass
        os.replace(part, target)
        self.done[name] = {**facts, "bytes": target.stat().st_size, "sha256": backup.sha(target), "at": iso(self.now())}
        self.wrote += 1
        self.remember()

    def room(self):
        if shutil.disk_usage(self.home).free < SPARE:
            raise Stop("this Mac's disk is getting full")
        if sum(d.get("bytes", 0) for d in self.done.values()) > ROOM:
            raise Stop("this has reached the space it may use")

    def note(self, text):
        if len(self.problems) < 20:
            self.problems.append(text)

    def report(self, final=False):
        """How it is going: counts and sizes only, because this file is in the Public folder."""
        if not self.status_file or not final and time.monotonic() - self.saved_at < 30:
            return
        self.saved_at = time.monotonic()
        found = {}
        for name, d in self.done.items():
            if "bytes" in d:
                kind, sport = (name.split("/") + [""])[:2]
                s = found.setdefault(kind, {}).setdefault(sport.split(".")[0], {"files": 0, "bytes": 0, "rows": 0, "in_drive": 0})
                s["files"] += 1
                s["bytes"] += d["bytes"]
                s["rows"] += d.get("rows", 0)
                s["in_drive"] += d.get("sent") == d["sha256"]
        report = {"at": iso(self.now()), "running": not final, "stopped": self.stopped, "problems": self.problems, "waiting": self.waiting, "found": found,
                  "this_run": {"files": self.wrote, "requests": self.source.requests, "bytes": self.source.fetched}, "requests_left": self.source.left}
        part = Path(f"{self.status_file}.part")
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps(report, indent=1) + "\n")
        os.replace(part, self.status_file)

    # ---- fetching

    def ask(self, path, query):
        try:
            return json.loads(self.source.get(path, query, self.work).read_text(encoding="utf-8"))
        except ValueError:
            raise Missing("the answer can't be read") from None

    def lists(self, sport):
        """[PropLine's game] from the plan's reach until now, with ESPN's ids. A game that has left the list stays in ours."""
        path = self.home / "games" / f"{sport}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        mine = {str(g["id"]): g for g in json.loads(path.read_text())} if path.exists() else {}
        now = self.now()
        got = self.ask(f"sports/{sport}/ids", {"from": f"{now - DEPTH:%Y-%m-%d}", "to": f"{now:%Y-%m-%d}"})
        got = got.get("events", got) if isinstance(got, dict) else got
        try:
            fine = all(re.fullmatch(r"[\w-]{1,40}", str(g["id"])) and when(g["commence_time"]) for g in got)       # the id becomes a file's name
        except (TypeError, KeyError, ValueError, AttributeError):
            fine = False
        if not fine:
            raise Missing("the list of games has another shape")
        mine |= {str(g["id"]): g for g in got}
        part = path.with_suffix(".tmp")           # a cut off write leaves the last good list
        part.write_text(json.dumps(list(mine.values()), separators=(",", ":")))
        os.replace(part, path)
        starts = self.home / "books" / f"{sport}.json"
        if not starts.exists():
            starts.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(Missing, Slow, Denied):
                starts.write_text(json.dumps(self.ask("coverage/history", {"sport": sport})))
        return list(mine.values())

    def props(self, sport):
        now, start = self.now(), FIRST
        while start < now:
            if start + WEEK > now - DEPTH:
                try:
                    self.week(sport, start, start + WEEK)
                except (Missing, Slow) as e:
                    self.note(f"{sport} props, week of {start:%B %-d}: {e}")
            start += WEEK

    def week(self, sport, start, end):
        now, name = self.now(), f"props/{sport}/{start:%Y-%m-%d}_{end:%Y-%m-%d}.csv.gz"
        have = self.done.get(name)
        if have and "bytes" in have and (when(have["at"]) > end + SETTLED or now - when(have["at"]) < timedelta(hours=20)):
            return
        self.room()
        if not (have and have.get("split")):
            try:
                plain = self.source.get("exports/resolved-props", {"sport": sport, "since": iso(max(start, now - DEPTH)), "until": iso(min(end, now))}, self.work)
                with open(plain, encoding="utf-8", errors="replace") as f:
                    head, rows = f.readline(), sum(1 for _ in f)
                if "resolution" not in head or "price" not in head:
                    raise Missing("the props file has another shape")
                if have and rows < have.get("rows", 0):       # the plan's reach moved on, or PropLine lost some: ours is the fuller one
                    self.done[name]["at"] = iso(now)
                    return self.remember()
                return self.keep(name, plain, rows=rows)
            except Slow:
                if end - start <= timedelta(days=1):
                    raise
                self.done[name] = {"split": True}
        middle = start + timedelta(days=(end - start).days // 2)
        self.week(sport, start, middle)
        self.week(sport, middle, end)

    def moves(self, sport, games):
        now = self.now()
        due = sorted((when(g["commence_time"]), str(g["id"])) for g in games)
        due = [(t, i) for t, i in due if now - DEPTH < t < now - AFTER and f"moves/{sport}/{t:%Y-%m}/{i}.json.gz" not in self.done]
        refused = 0
        for n, (t, i) in enumerate(due):
            self.waiting[sport] = len(due) - n
            self.room()
            if self.asked_today() >= GAMES:
                raise Stop("today's games of moves are used")
            name = f"moves/{sport}/{t:%Y-%m}/{i}.json.gz"
            try:
                facts = self.game(sport, i)
            except Slow:
                self.note(f"{sport} game {i}: no whole answer, tried again tomorrow")
                continue
            except Denied:
                refused += 1
                if refused == 3:         # not just one game too old for the plan
                    raise
                continue
            except Missing as e:
                self.done[name] = {"missing": str(e), "at": iso(now)}
                self.remember()
                continue
            refused = 0
            self.keep(name, self.work, start=iso(t), **facts)
        self.waiting[sport] = 0

    def asked_today(self):
        today = f"{self.now():%Y-%m-%d}"
        return sum(name.startswith("moves/") and d.get("at", "").startswith(today) for name, d in self.done.items())

    def game(self, sport, i):
        """Leaves one game's price changes in self.work. Returns {"rows": price changes}."""
        path = f"sports/{sport}/events/{i}/odds/history"
        try:
            found = self.ask(path, {"changes_only": "true", "relative_to": "0"})
            rows = self.changes(found, i)
        except Slow:
            parts = [self.ask(path, {"changes_only": "true", "relative_from": a, "relative_to": b}) for a, b in PARTS]
            rows = sum(self.changes(p, i) for p in parts)
            self.work.write_text(json.dumps({"id": i, "parts": parts}, separators=(",", ":")))
        if not rows:
            raise Missing("no prices")
        return {"rows": rows}

    @staticmethod
    def changes(found, i):
        """How many price changes an answer holds. One with the prices blanked out is refused, or it would be saved as if it were whole."""
        if not isinstance(found, dict) or str(found.get("id", i)) != i:
            raise Missing("the history has another shape")
        rows = 0
        blocks = found.get("bookmakers") or [{"markets": found.get("markets") or []}]
        outcomes = [o for b in blocks for m in b.get("markets") or [] for o in m.get("outcomes") or []]
        if found.get("redacted") or any(o.get("redacted") for o in outcomes):
            raise Denied("the plan doesn't include this")
        for o in outcomes:
            rows += len(o.get("snapshots") or [])
        return rows

    def send(self):
        """Copies to Google Drive what isn't there yet, props and the leagues we model first."""
        target, used = self.drive() / "history", sum(d["bytes"] for d in self.done.values() if d.get("sent"))
        if not target.parent.is_dir():
            raise backup.BackupError("there is no backup folder in Google Drive yet")
        order = lambda name: (("props", "moves").index(name.split("/")[0]), SPORTS.index(name.split("/")[1]) if name.split("/")[1] in SPORTS else 99, name)
        for name in sorted((n for n, d in self.done.items() if "bytes" in d and d.get("sent") != d["sha256"]), key=order):
            d = self.done[name]
            if used + d["bytes"] > DRIVE:
                self.note("Google Drive holds as much of this as it may; the rest is only on this Mac")
                break
            backup.send(self.home / name, target / name)
            used += d["bytes"]
            d["sent"] = d["sha256"]
            self.report()
        for path in (*self.home.glob("games/*.json"), *self.home.glob("books/*.json"), self.done_file):
            backup.send(path, target / path.relative_to(self.home))
        self.remember()

    def run(self, only=None):
        games = {}
        try:
            for sport in SPORTS:
                try:
                    games[sport] = self.lists(sport)
                except (Missing, Slow, Denied) as e:
                    self.note(f"{sport} games: {e}")
            if only != "moves":
                for sport in SPORTS:
                    try:
                        self.props(sport)
                    except Denied as e:
                        self.note(f"{sport} props: {e}")
            if only != "props":
                for sport in games:
                    try:
                        self.moves(sport, games[sport])
                    except Denied as e:
                        self.note(f"{sport} moves: {e}")
        except Stop as e:
            self.stopped = str(e)
        finally:
            self.work.unlink(missing_ok=True)
        if self.drive:
            try:
                self.send()
            except (OSError, backup.BackupError) as e:       # Drive's folder has the account's address in its name
                self.note("Google Drive: " + (str(e) if isinstance(e, backup.BackupError) and "GoogleDrive-" not in str(e) else type(e).__name__))
        self.report(final=True)
        return self


def main(argv=None):
    p = argparse.ArgumentParser(prog="history.py")
    p.add_argument("--home", type=Path, default=Path(os.environ.get("PBP_ODDS_HOME", "~/PlayByPlay/odds")).expanduser() / "history")
    p.add_argument("--status", type=Path, help="where to write how it is going")
    p.add_argument("--only", choices=("props", "moves"))
    p.add_argument("--no-drive", action="store_true")
    a = p.parse_args(argv)
    a.home.mkdir(parents=True, exist_ok=True)
    with open(a.home / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("it is already running")
            return 0
        history = None
        try:
            history = History(a.home, Source(key()), status=a.status, drive=None if a.no_drive else backup.drive)
            history.run(a.only)
            print(f"{history.wrote} files saved. {history.stopped or 'Nothing is missing.'}")
            return 0
        except Exception as e:       # any failure must reach the status file
            if a.status:
                a.status.parent.mkdir(parents=True, exist_ok=True)
                a.status.write_text(json.dumps({"at": iso(utcnow()), "running": False, "stopped": str(e) if isinstance(e, Stop) else f"it failed: {type(e).__name__}"}, indent=1) + "\n")
            print(f"stopped: {e if isinstance(e, Stop) else type(e).__name__}")
            return 1


if __name__ == "__main__":
    sys.exit(main())
