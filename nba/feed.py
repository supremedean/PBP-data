"""What ESPN and the site's own files say about coming games: tip times, lines, rosters, injuries and starting lineups.

ESPN's roster for one game lists everyone on the team, as of some days before, until shortly before it starts. Then it drops the inactives and marks the starters.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .net import CURRENT, NBA_TEAMS, get

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
ROSTER = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{0}/competitions/{0}/competitors/{1}/roster?limit=50"
SPECIAL_ODDS = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{0}/competitions/{0}/odds/100/propBets?limit=1000"  # 100 is DraftKings
SPECIALS = {"First Basket": "first", "To Record a Double Double": "double"}
EASTERN = ZoneInfo("America/New_York")
# Chance that a player with this status plays. In the NBA's own reports of 19 October to 25 December 2026, 35 to 45 doubtful men at a time played 9% of the time a day
# before, 2% six hours before and never three hours before; questionable ones 57 to 59%, probable ones 85 to 92%.
CHANCE = {"probable": .9, "questionable": .55, "day-to-day": .6, "doubtful": .05}
DUE = .2  # someone listed as out who is due back by this game (5 of 22 played)
WORDS = {"ruled out": "out", "listed as out": "out", "won't play": "out", "doubtful": "doubtful", "questionable": "questionable", "probable": "probable"}
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SAID = re.compile(rf".*\b({'|'.join(WORDS)})\b[^.]*?\b({'|'.join(DAYS)})\b", re.I | re.S)          # the last such word before a day
CLEARED = re.compile(r"\b(will play|will start|will return|is available|available to play|been cleared|(?:hasn't|has not|won't|not|isn't) (?:yet )?(?:be |been )?(?:officially )?ruled out)\b", re.I)          # a note that says the opposite, or nothing yet
REPORT = ROOT / "data" / "news" / "nba-report.json"  # the NBA's own injury report, as the news job saved it (news/CONTRACT.md)
FRESH, LATE = timedelta(hours=3), timedelta(minutes=30)  # how long a report counts, and how long ESPN's writers may still repeat the one before it
LISTED, UNLISTED = .85, .35  # the same when DraftKings does, or does not, offer his props while offering his teammates'


def ask(url):
    return json.loads(get(url, timeout=30))


def tip_of(event):
    return datetime.strptime(event["date"], "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)


def team_of(side):
    t = side["team"]
    return {"id": int(t["id"]), "abbr": t["abbreviation"], "name": t["displayName"], "color": "#" + (t.get("color") or "53667e").lower()}


def prices(o):
    """The six American prices in ESPN's odds for one game, named as in sim.backtest.edges, or None if any is missing."""
    out = {}
    for name, block, side in (("home_spread_odds", "pointSpread", "home"), ("away_spread_odds", "pointSpread", "away"), ("home_moneyline", "moneyline", "home"),
                              ("away_moneyline", "moneyline", "away"), ("over_odds", "total", "over"), ("under_odds", "total", "under")):
        text = str((((o.get(block) or {}).get(side) or {}).get("close") or {}).get("odds") or "").replace("+", "").upper()
        try:
            out[name] = 100 if text == "EVEN" else int(text)
        except ValueError:
            return None
    return out if all(abs(v) >= 100 for v in out.values()) else None


def events(first, last):
    """Every regular season and playoff game from one Eastern date to another, from ESPN's scoreboard."""
    out, day = [], first
    while day <= last:
        for e in ask(f"{SITE}scoreboard?dates={day:%Y%m%d}").get("events", []):
            c = e["competitions"][0]
            sides = {s["homeAway"]: s for s in c["competitors"]}
            if e["season"]["type"] == 1 or any(int(s["team"]["id"]) not in NBA_TEAMS for s in sides.values()):
                continue
            o = next((x for x in c.get("odds") or [] if x and "live" not in x["provider"]["name"].lower()), {})
            home, away = team_of(sides["home"]), team_of(sides["away"])
            line = o.get("spread"), o.get("overUnder")
            sane = None not in line and abs(line[0]) <= 30 and 170 <= line[1] <= 290
            out.append({"game_id": int(e["id"]), "season": CURRENT, "season_type": int(e["season"]["type"]), "tip": tip_of(e), "home_id": home["id"], "away_id": away["id"], "home": home, "away": away,
                        "prices": prices(o) if sane else None, "spread": float(line[0]) if sane else None, "total": float(line[1]) if sane else None, "book": (o.get("provider") or {}).get("name", "").replace("Draft Kings", "DraftKings"),
                        "state": e["status"]["type"]["name"], "venue": (c.get("venue") or {}).get("fullName"), "neutral": bool(c.get("neutralSite"))})
        day += timedelta(days=1)
    return out


def specials(game):
    """DraftKings' prices on the first basket and on double-doubles: {"first": {player id: price}, "double": {...}}. Empty when it has none yet."""
    out = {name: {} for name in SPECIALS.values()}
    try:
        items = ask(SPECIAL_ODDS.format(game)).get("items", [])
    except OSError:  # also ESPN's 404 before the book has opened them
        return out
    for x in items:
        name, who = SPECIALS.get((x.get("type") or {}).get("name")), re.search(r"/athletes/(\d+)", (x.get("athlete") or {}).get("$ref", ""))
        text = str(((x.get("odds") or {}).get("american") or {}).get("value") or "").replace("+", "").upper()
        if name and who and (text == "EVEN" or re.fullmatch(r"-?\d{3,6}", text)):
            out[name][int(who[1])] = 100 if text == "EVEN" else int(text)
    return out


def dates(at, back, ahead):
    today = at.astimezone(EASTERN).date()
    return today - timedelta(days=back), today + timedelta(days=ahead)


def upcoming(at, ahead=1):
    """Scheduled games from now to the end of `ahead` Eastern days later."""
    return [g for g in events(*dates(at, 0, ahead)) if g["state"] == "STATUS_SCHEDULED" and g["tip"] > at]


def close(at):
    """Every game from yesterday to tomorrow that has a time, whatever its state, to tell which teams play two days running."""
    return [g for g in events(*dates(at, 1, 1)) if g["state"] not in ("STATUS_POSTPONED", "STATUS_CANCELED")]


# ---- finished games that the release files do not have yet

def box_rows(summary):
    """{team id: rows like features.load makes} from ESPN's box score."""
    out = {}
    for side in summary.get("boxscore", {}).get("players", []):
        s = side["statistics"][0]
        rows = []
        for a in s["athletes"]:
            v = dict(zip(s["names"], a.get("stats") or []))
            # ESPN sometimes writes dashes where it has no number yet. That is nothing, not a fault: both finished() here and in record.py check the minutes add up.
            known = lambda k: (v.get(k) or "").strip("-")
            n = lambda k: int(v[k]) if known(k) else 0
            made = {k: [int(x) for x in v[k].split("-")] if known(k) else [0, 0] for k in ("FG", "3PT", "FT")}
            rows.append({"player": int(a["athlete"]["id"]), "name": a["athlete"]["displayName"], "pos": (a["athlete"].get("position") or {}).get("abbreviation"), "minutes": float(n("MIN")),
                         "starter": bool(a.get("starter")), "reason": a.get("reason"), "two_a": made["FG"][1] - made["3PT"][1], "two_m": made["FG"][0] - made["3PT"][0], "three_a": made["3PT"][1], "three_m": made["3PT"][0],
                         "fta": made["FT"][1], "ftm": made["FT"][0], "orb": n("OREB"), "drb": n("DREB"), "ast": n("AST"), "stl": n("STL"), "blk": n("BLK"), "tov": n("TO"), "pf": n("PF")})
        out[int(side["team"]["id"])] = rows
    return out


def finished(at, known, back=4):
    """(game, sides) for recent finished games that are not in `known`."""
    games = [g for g in events(*dates(at, back, 0)) if g["state"] == "STATUS_FINAL" and g["game_id"] not in known]
    def box(g):
        try:
            return box_rows(ask(f"{SITE}summary?event={g['game_id']}"))
        except Exception as e:   # one game's box score must not stop the projections for all the others
            print(f"no box score for {g['game_id']}, left out of this run: {e!r}")
            return {}
    with ThreadPoolExecutor(6) as ex:
        boxes = list(ex.map(box, games))
    if len(games) > 1 and not any(boxes):   # every one failing is the source or our reading of it, so the run has to fail and be seen
        raise RuntimeError(f"none of {len(games)} box scores could be read")
    return [(g, [(t, b[t]) for t in (g["home_id"], g["away_id"])]) for g, b in zip(games, boxes)
            if all(230 <= sum(r["minutes"] for r in b.get(t, [])) <= 330 for t in (g["home_id"], g["away_id"]))]


# ---- who is available

def said(text, dated):
    """("questionable", "2026-12-27") from "is listed as questionable for Sunday's game", or None. The day is the first one from the eve of the note's own date on,
    because notes on last night's game come after midnight too.

    ESPN's status often says only "Out" or "Day-To-Day", with a guessed return date, while its note has the team's report for one game."""
    text = (text or "").replace("\u2019", "'")
    found = SAID.match(text)
    if not found or not dated or CLEARED.search(text):
        return None
    day = datetime.fromisoformat(dated.replace("Z", "+00:00")).astimezone(EASTERN).date()
    return WORDS[found[1].lower()], (day + timedelta(days=(DAYS.index(found[2].lower()) - day.weekday() + 1) % 7 - 1)).isoformat()


def moment(text):
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def official(at=None, path=None):
    """{player id: {day: (status, reason, since when, whether ESPN listed him since, the report's time)}} from the NBA's report. Empty when it is missing, old or not readable:
    then ESPN alone decides. Players assigned to the G League are left to the rules for rosters."""
    try:
        d = json.loads((path or REPORT).read_text(encoding="utf-8"))
        if not timedelta(minutes=-5) <= (at or datetime.now(timezone.utc)) - moment(d["at"]) <= FRESH:
            return {}
        out = {}
        for day, teams in d["days"].items():
            for p, r in ((p, r) for team in teams.values() for p, r in team.items()):
                if not r["reason"].lower().startswith("g league") and moment(r["since"]):
                    out.setdefault(int(p), {})[day] = (r["status"], r["reason"], moment(r["since"]), bool(r.get("listed")), moment(d["at"]))
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def reported(team, tip, at=None, path=None):
    """Whether a team's word on the game at `tip` is in the NBA's report. False when the report is missing, old or not readable."""
    try:
        d, day = json.loads((path or REPORT).read_text(encoding="utf-8")), tip.astimezone(EASTERN).date().isoformat()
        fresh = timedelta(minutes=-5) <= (at or datetime.now(timezone.utc)) - moment(d["at"]) <= FRESH
        return fresh and (team in d["days"].get(day, {}) or day in d["waiting"] and team not in d["waiting"][day])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def word(entry, day):
    """(status, what, expected return, whether it is the NBA's report that says so) for one player and the game on `day`.

    The newer of the report and ESPN wins, by the time the report first said it and ESPN's own date. An Out also wins when the league
    has repeated it more than half an hour after ESPN's word."""
    status, what, back, note, dated, days = (*entry, *(None, None, None)[len(entry) - 3:])
    if days and day in days:
        said_so, reason, since, listed, at = days[day]
        is_out = said_so == "Out"
        # Someone ESPN has dropped since then was cleared after the report.
        newer = (dated - since > LATE and at - dated <= LATE if is_out else dated > since) if dated else not status and listed and not is_out
        if not newer:
            return said_so, what or reason, None, True
    if status and note and note[1] == day:
        return note[0].capitalize(), what, None, False
    return status, what, back, False


def injuries(at=None):
    """{player id: (status, what, expected return date or None, what the note says about one game or None, when, what the NBA's report says by day)}"""
    out, report = {}, official(at)
    for t in ask(SITE + "injuries").get("injuries", []):
        for i in t.get("injuries", []):
            links = " ".join(x.get("href", "") for x in i["athlete"].get("links", []))
            found = re.search(r"/id/(\d+)", links)
            d = i.get("details") or {}
            if found and i.get("status") not in (None, "", "Active"):
                what = " ".join(x for x in (d.get("side"), d.get("type")) if x and x != "Not Specified")
                out[int(found[1])] = (i["status"], what, d.get("returnDate"), said(i.get("shortComment"), i.get("date")), moment(i.get("date")), report.get(int(found[1])))
    # Only in the report: ruled out before ESPN has it.
    return {p: (None, "", None, None, None, days) for p, days in report.items()} | out


def clubs():
    """Every NBA team: {id, abbr, name, color}."""
    found = [team_of(x) for x in ask(f"{SITE}teams?limit=40")["sports"][0]["leagues"][0]["teams"]]
    return sorted((t for t in found if t["id"] in NBA_TEAMS), key=lambda t: t["id"])


def squad(team):
    """{player id: (name, position)} on the team today."""
    return {int(a["id"]): (a["displayName"], (a.get("position") or {}).get("abbreviation")) for a in ask(f"{SITE}teams/{team}/roster").get("athletes", [])}


def sheet(game, team):
    """(ids on the game's roster, ids of the five starters or an empty set). Both are empty without a game."""
    if game is None:
        return set(), set()
    try:
        entries = ask(ROSTER.format(game, team)).get("entries", [])
    except OSError:
        return set(), set()
    first = {int(e["playerId"]) for e in entries if e.get("starter")}
    return {int(e["playerId"]) for e in entries}, first if len(first) == 5 else set()


def lineups_out(game):
    return all(sheet(game["game_id"], t)[1] for t in (game["home_id"], game["away_id"]))


def board(path=ROOT / "data" / "props.json"):
    """DraftKings' player props, as the site's update job saved them: (when, {game: {(player id, stat): line}}). Read as shared
    records, see feeds/CONTRACT.md."""
    if not path.exists():
        return None, {}
    from feeds import saved
    d = json.loads(path.read_text(encoding="utf-8"))
    return d.get("updated"), saved.nba_board(saved.current({**d, "games": {k: g for k, g in d["games"].items() if g["lg"] == "nba"}}, {}))


def read_times(path=ROOT / "data" / "props.json"):
    """{game: when its lines were last really read}. The file's own time is newer than that when one game's request failed and its
    old lines were kept, and the whole file is old when the update itself failed. A file from before read times were saved gives none."""
    try:
        return {int(k): v for k, v in (json.loads(path.read_text(encoding="utf-8")).get("read") or {}).items()}
    except (OSError, ValueError):
        return {}


def available(game, team, hurt, lines):
    """(rows for features.State.before, extra facts by player id, the ones who are out)."""
    names, (ids, first) = squad(team), sheet(game["game_id"], team)
    listed, tip = {p for p, _ in lines}, game["tip"].astimezone(EASTERN).date().isoformat()
    rows, facts, out = [], {}, []
    # Until the starters are marked, the game's roster can be older than the team's: a man signed since isn't on it, and nobody has been dropped.
    final = bool(first) and len(names.keys() & ids) >= 8
    for p in sorted(names.keys() & ids if final else names):
        status, what, back, _ = word(hurt.get(p, (None, "", None)), tip)
        chance = 1.
        if status == "Available":
            status = None
        if status and p not in first:
            kind = status.lower()
            if kind in CHANCE:
                chance = CHANCE[kind]
                if kind in ("day-to-day", "questionable") and len(listed & names.keys()) >= 5:
                    chance = LISTED if p in listed else UNLISTED
            elif back and back <= tip:  # listed as out, but due back by this game
                chance = LISTED if p in listed else DUE
            else:
                out.append({"player": p, "name": names[p][0], "status": status, "injury": what})
                continue
        rows.append({"player": p, "name": names[p][0], "pos": names[p][1]})
        facts[p] = {"chance": chance, "status": f"{status} ({what.lower()})" if status and what and p not in first else status if p not in first else None}
        if first:
            facts[p]["first"] = float(p in first)
    # Dropped from the game's roster without being on the injury list: resting, on assignment or a late scratch.
    if final:
        for p in sorted(names.keys() - ids):
            status, what = word(hurt.get(p, (None, "", None)), tip)[:2]
            out.append({"player": p, "name": names[p][0], "status": status or "Not on today's roster", "injury": what})
    return rows, facts, out
