"""What the news layer tells the simulators: whose availability changed, and whether that is reason to simulate a game again.

The collector (news/collect.mjs) writes every change to data/news/log. This only decides when to run. What an absence does to teammates
stays in each simulator's own model. Standard library only, because planning runs before anything is installed.
"""
import json
import re
import subprocess
import unicodedata
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from phone.news import role
from sim.timeutil import utc

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "data" / "news"
EASTERN = ZoneInfo("America/New_York")
LIVE = True                     # False stops news from starting simulations. Planned runs go on as before
RANK = {"active": 0, "questionable": 1, "doubtful": 2, "out": 3, "reserve": 3}
SPACING = timedelta(minutes=10)  # least time between two runs of one game for news, so that a burst of reports makes one run
LOOK = timedelta(minutes=10)     # how often a waiting run reads the news again when nobody told it of any
POLL = timedelta(seconds=10)     # how often it asks git whether the collector has pushed some
EARLY = timedelta(minutes=5)     # a projection made this soon after the news may still have the books' lines from before it
MINUTES, SHARE = 12, .25         # a player listed as out matters when he usually plays this much
CATCHERS = ("QB", "RB", "FB", "WR", "TE", "HB")


def plain(name):
    text = unicodedata.normalize("NFD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", text))


def read(league, after, until, home=HOME):
    """Every change first seen after one time and by another, oldest first. A backtest must pass the moment it stands in as `until`."""
    out = []
    for month in sorted({f"{after:%Y-%m}", f"{until:%Y-%m}"}):
        file = home / "log" / f"{league}-{month}.jsonl"
        for line in file.read_text(encoding="utf-8").splitlines() if file.exists() else ():
            try:
                c = json.loads(line)
                if after < utc(c["seen"]) <= until and c["from"] in RANK and c["to"] in RANK:
                    out.append(c)
            except (ValueError, KeyError, TypeError):
                continue   # a broken line must not stop the simulator
    return sorted(out, key=lambda c: c["seen"])


def noted(league, kickoff, after, until, home=HOME):
    """What ESPN's notes, or the NBA's report over them, said about one game, as changes. An NBA player's status can stay at "Out" while his note calls him questionable for tonight."""
    file, day = home / f"{league}.json", f"{utc(kickoff).astimezone(EASTERN):%Y-%m-%d}"
    if league != "nba" or not file.exists():
        return []
    out = []
    for i, p in json.loads(file.read_text(encoding="utf-8"))["players"].items():
        n = p.get("note") or {}
        if n.get("day") == day and n.get("from") in RANK and n.get("to") in RANK and n["from"] != n["to"] and after < utc(n["seen"]) <= until:
            out.append({"id": f"{i}-note-{n['to']}-{n['seen']}", "seen": n["seen"], "at": p.get("at") or n["seen"], "player": i, "name": p["name"], "team": p["team"], "pos": p.get("pos"), "from": n["from"], "to": n["to"],
                        "status": n["to"].capitalize(), "injury": p.get("injury"), "by": n.get("by") or "ESPN's note on this game", "url": n.get("url") or p.get("url"), "confirmed": bool(n.get("by"))})
    return out


def side_of(main, team):
    return next((s for s in ("home", "away") if main["meta"][s]["abbr"] == team), None)


def find(main, change):
    """(his entry in a game file, his entry among those already out, that one's usual part). Names join the NFL, whose files use other ids."""
    side, name = side_of(main, change["team"]), plain(change["name"])
    same = [p for p in main["players"] if p["team"] == side and (p["id"] == str(change["player"]) or plain(p["name"]) == name)]
    m, gone = main["meta"], None
    for o in m.get("out") or []:
        if o["team"] == side and plain(o["name"]) == name:
            gone = o.get("minutes") or 0
    absent = ((main.get("absent") or {}).get(side) or {}).get("players") or []
    for o in absent:
        if plain(o["name"]) == name and o["pos"] in CATCHERS:
            gone = max(gone or 0, o.get("usual") or 0)
    if gone is None and name in {plain(n) for n in (m.get("inactives") or {}).get(side) or []}:
        gone = 0
    return same[0] if len(same) == 1 else None, gone


def matters(league, main, change):
    """Whether the change could move this projection: he has a part in the game, and the simulator reads such a change."""
    a, b = RANK[change["from"]], RANK[change["to"]]
    if a == b or side_of(main, change["team"]) is None:
        return False
    # ESPN calls NFL players questionable long before their clubs do, and the NFL simulator waits for the club.
    if league == "nfl" and max(a, b) < 2:
        return False
    player, gone = find(main, change)
    if player and role(player):
        return True
    return gone is not None and gone >= (MINUTES if league == "nba" else SHARE)


def reflected(main, change):
    """Whether the file already has the change, because the simulator read ESPN before the collector did."""
    player, gone = find(main, change)
    if RANK[change["to"]] == 3:
        return player["p_play"] <= .02 if player else gone is not None
    if change["to"] == "active":
        return player is not None and player["p_play"] >= .95
    return False


def net(changes):
    """Each player's change over the whole time, one row each: out and back in is no change."""
    newest, first = {}, {}
    for c in sorted(changes, key=lambda c: c["seen"]):
        newest[c["player"]] = c
        first.setdefault(c["player"], c["from"])
    return [{**c, "from": first[p]} for p, c in newest.items()]


def pending(league, rows, folder, at, home=HOME):
    """{ESPN game id: changes} for coming games whose published projection is older than a change that matters."""
    if not LIVE:
        return {}
    out = {}
    coming = [r for r in rows if utc(r["kickoff"]) > at and at - utc(r["as_of"]) >= SPACING]
    if not coming:
        return out
    changes = read(league, min(utc(r["as_of"]) for r in coming), at, home)
    ahead = {}      # an NFL report is about one week, so it only touches the team's next game
    for r in sorted((r for r in rows if utc(r["kickoff"]) > at), key=lambda r: r["kickoff"]):
        for t in (r["home"]["abbr"], r["away"]["abbr"]):
            ahead.setdefault(t, r["espn"])
    for r in coming:
        teams = {t for t in (r["home"]["abbr"], r["away"]["abbr"]) if league != "nfl" or ahead[t] == r["espn"]}
        mine = [c for c in changes + noted(league, r["kickoff"], utc(r["as_of"]), at, home) if c["team"] in teams and utc(c["seen"]) > utc(r["as_of"])]
        if not mine or not (folder / r["file"]).exists():
            continue
        main = json.loads((folder / r["file"]).read_text(encoding="utf-8"))
        if found := [c for c in net(mine) if matters(league, main, c) and not reflected(main, c)]:
            out[str(r["espn"])] = found
    return out


def settling(league, rows, folder, at, home=HOME):
    """{ESPN game id: changes} for coming games last simulated within minutes of a regular going out or coming back. The books can need longer
    than that to move, and both simulators lean on their lines. So SPACING later such a game runs once more: by then its run is no longer EARLY."""
    out = {}
    for r in rows if LIVE else ():
        made = utc(r["as_of"])
        if not made + SPACING <= at < utc(r["kickoff"]) or not (folder / r["file"]).exists():
            continue
        teams = {r["home"]["abbr"], r["away"]["abbr"]}
        mine = [c for c in read(league, made - EARLY, made, home) + noted(league, r["kickoff"], made - EARLY, made, home) if c["team"] in teams and max(RANK[c["from"]], RANK[c["to"]]) >= 2]
        main = json.loads((folder / r["file"]).read_text(encoding="utf-8")) if mine else None
        if found := [c for c in net(mine) if matters(league, main, c)]:
            out[str(r["espn"])] = found
    return out


def told(home=HOME):
    """{day: {team: when the NBA's report first had its word on that day's game}}, or nothing when the report is missing or not readable."""
    try:
        return json.loads((home / "nba-report.json").read_text(encoding="utf-8")).get("told") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def posted(rows, at, home=HOME):
    """{ESPN game id: [who reported]} for coming NBA games last simulated before a team's first report on that game. Such a report often changes nobody.
    Still it settles who plays, on the second night of a back to back only hours before the tip, and without a run the projection stays from before it."""
    out, days = {}, told(home) if LIVE else {}
    for r in rows if days else ():
        made = utc(r["as_of"])
        if utc(r["kickoff"]) <= at or at - made < SPACING:
            continue
        teams = days.get(f"{utc(r['kickoff']).astimezone(EASTERN):%Y-%m-%d}", {})
        if found := [{"team": t, "seen": teams[t]} for t in (r["home"]["abbr"], r["away"]["abbr"]) if t in teams and made < utc(teams[t]) <= at]:
            out[str(r["espn"])] = found
    return out


def safe(league, rows, folder, at, home=HOME):
    """`pending`, but a fault here only means no extra runs. NFL games get no second run: each one buys player prices."""
    try:
        found = pending(league, rows, folder, at, home)
        if league != "nba":
            return found
        try:
            first = posted(rows, at, home)
        except Exception as err:   # half a report must not cost the runs for real changes
            first = {}
            print(f"::warning::first reports not read: {type(err).__name__}: {err}", flush=True)
        return {**first, **settling(league, rows, folder, at, home), **found}
    except Exception as err:
        print(f"::warning::news not read for {league}: {type(err).__name__}: {err}", flush=True)
        return {}


class Arrivals:
    """Tells a waiting run within seconds that the collector pushed news for its league. `mark` notes what the run has read. Calling it asks git
    whether main has something else. A fault says no, and the run reads the news at its next LOOK as before."""

    def __init__(self, league, root=ROOT):
        self.league, self.root, self.known = league, root, None

    def git(self, *command):
        return subprocess.run(["git", *command], cwd=self.root, capture_output=True, text=True, timeout=30, check=True).stdout

    def said(self, commit):
        """The league's log and, for the NBA, the notes about one game and which teams have reported. Neither is in the log."""
        logs = [row for row in self.git("ls-tree", commit, "data/news/log/").splitlines() if f"/{self.league}-" in row]
        if self.league != "nba":
            return logs
        players = json.loads(self.git("show", f"{commit}:data/news/nba.json"))["players"]
        teams = json.loads(self.git("show", f"{commit}:data/news/nba-report.json")).get("told") if "nba-report.json" in self.git("ls-tree", commit, "data/news/") else None
        return logs, sorted((i, n["day"], n["to"], n["seen"]) for i, p in players.items() if (n := p.get("note"))), teams

    def mark(self):
        try:
            self.known = self.said("HEAD")
        except Exception as err:
            self.known = None
            print(f"new {self.league} news is only looked for every {LOOK.seconds // 60} minutes: {type(err).__name__}", flush=True)

    def __call__(self):
        try:
            if self.known is None:
                return False
            self.git("fetch", "-q", "origin", "main")
            return self.said("origin/main") != self.known
        except Exception:
            return False


def settled(times, at):
    """When games made just now may run again: SPACING after each of the times that is still to come."""
    return [t + SPACING for t in times if t and t + SPACING > at]


def read_time(espn, path=ROOT / "data" / "props.json"):
    """When one game's player lines were last read, or None."""
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    when = (saved.get("read") or {}).get(str(espn))
    return utc(when) if when else None


def outdated(league, espn, folder, at, priced=None, home=HOME):
    """The sides ("home", "away") whose saved player lines are from before a regular was ruled out or came back.

    Both simulators pull a player's average most of the way to his line, so a line from before the news would undo what the news did.
    `folder` holds the published files, which say who has a part in the game. A fault here leaves every line in use, as before."""
    try:
        priced = priced or read_time(espn)
        row = next((g for g in json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"] if str(g["espn"]) == str(espn)), None)
        if not LIVE or not priced or not row or not (folder / row["file"]).exists():
            return set()
        main = json.loads((folder / row["file"]).read_text(encoding="utf-8"))
        found = [c for c in net(read(league, priced, at, home) + noted(league, row["kickoff"], priced, at, home)) if max(RANK[c["from"]], RANK[c["to"]]) >= 2 and matters(league, main, c)]
        return {side_of(main, c["team"]) for c in found}
    except Exception as err:
        print(f"::warning::age of the player lines not checked for {espn}: {type(err).__name__}: {err}", flush=True)
        return set()
