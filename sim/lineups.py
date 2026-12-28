"""Coming games whose published projection disagrees with ESPN's injury page and notes, the NBA's own report, the official inactives, or DraftKings' passer.

The simulator runs call requests() and redo the games it names; the run watcher calls problems() and reports what that did not fix. The check reads: the published files, ESPN and data/props.json. It
deliberately does not reuse how the simulators read their inputs, so a fault there shows here. Standard library only.
"""
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from nba import feed
from nba.net import get
from news.changes import plain

from .timeutil import EASTERN, iso, utc

ROOT = Path(__file__).resolve().parents[1]
NFL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/"
NFL_GAME = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{0}/competitions/{0}"
AHEAD = timedelta(hours=30)       # only each team's next game, and only when it is this close
GRACE = timedelta(minutes=30)     # news newer than the projection gets this long to start a rerun
SHEET = {"nfl": timedelta(minutes=75), "nba": timedelta(minutes=20)}   # from here the official lists are looked at
OUT = ("out", "injured reserve", "suspension")
# The most a projection may give a player to play, by what is said of him, and what makes one a regular for the official list.
OUT_MOST, DOUBT_MOST, REGULAR = .25, .4, .5
READ = timedelta(minutes=10)         # a run reads the injury page this long before its file is stamped, or less
REGULAR_MINUTES = 20
REPORT_OLD, REPORT_DUE = timedelta(hours=3), timedelta(hours=12)   # the NBA publishes every quarter hour; it matters on a game day
SAME_TEAM = {"WSH": "WAS", "LAR": "LA"}
FOLDERS = {"NFL": "data/sim", "NBA": "data/sim-nba"}
LEDGER = "rechecks.json"
TRIES, SETTLE, AGAIN = 2, timedelta(minutes=10), timedelta(minutes=15)   # reruns for one finding, and the wait after a run and between tries
TOO_LATE, WARN = timedelta(minutes=8), timedelta(minutes=45)   # no rerun is asked for this close; unfixed by this close, say so anyway
REMEMBER = timedelta(hours=48)
BUDGET = 60     # seconds of asking ESPN for one league's look, so that a hung ESPN can't hold up a run waiting for kickoff


def quick(budget=BUDGET):
    """An ask() that waits 10 seconds a try, and gives up on anything new once `budget` seconds have gone by."""
    until = time.monotonic() + budget

    def ask(url):
        if time.monotonic() > until:
            raise TimeoutError("ESPN is too slow")
        return json.loads(get(url, tries=3, timeout=10))
    return ask


def coming(folder, at):
    """(index row, game file) for each team's next game, if it starts soon."""
    seen, out = set(), []
    for row in sorted(json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"], key=lambda r: r["kickoff"]):
        tip = utc(row["kickoff"])
        if tip <= at or tip - at > AHEAD:
            continue
        sides = {row["home"]["abbr"], row["away"]["abbr"]}
        if sides & seen:
            continue
        seen |= sides
        out.append((row, json.loads((folder / row["file"]).read_text(encoding="utf-8"))))
    return out


def injury_page(answer):
    """{ESPN id: {"name", "team", "status", "at", "note"}} from ESPN's injury page."""
    out = {}
    for t in answer.get("injuries", []):
        for i in t.get("injuries", []):
            found = re.search(r"/id/(\d+)", " ".join(x.get("href", "") for x in i["athlete"].get("links", [])))
            if found:
                out[int(found[1])] = {"name": i["athlete"].get("displayName"), "team": t.get("displayName"), "status": (i.get("status") or "").lower(),
                                      "at": i.get("date"), "note": i.get("shortComment"), "back": (i.get("details") or {}).get("returnDate")}
    return out


def fresh(entry, as_of, at):
    """Whether this news is too new to hold against a projection made before it."""
    return bool(entry.get("at")) and utc(entry["at"]) > as_of - READ and at - utc(entry["at"]) < GRACE


def level(entry, day, notes=True):
    """What is said of a player for the game on `day`: the note's word when it is about that day, else the status. None when he may well play.

    A note on a healthy player is often about a teammate ("Tucker starts after Irving was ruled out for Sunday"), so it counts only when
    ESPN lists the player himself. NFL statuses are kept current and its notes are not read at all."""
    if entry["status"] in ("", "active"):
        return None
    note = feed.said(entry.get("note"), entry.get("at")) if notes else None
    if note and note[1] == day:
        return "out" if note[0] == "out" else "doubtful" if note[0] == "doubtful" else None
    if entry.get("back") and entry["back"] <= day:
        return None
    return "out" if entry["status"] in OUT else "doubtful" if entry["status"] == "doubtful" else None


def injured(game, found, day, at, notes=True):
    """Players the projection gives a chance they no longer have. `found` is [(player, his injury page entry)]."""
    out, as_of = [], utc(game["meta"]["as_of"])
    for player, entry in found:
        word = level(entry, day, notes)
        most = {"out": OUT_MOST, "doubtful": DOUBT_MOST}.get(word)
        if most is not None and player["p_play"] > most and not fresh(entry, as_of, at):
            out.append(f"{player['name']} is {word} but projected ({player['p_play']:.0%} to play)")
    return out


def nfl_passers(game, row, listed, hurt):
    """DraftKings' one listed passer for a team should be its projected quarterback. `listed` is this game's lines in data/props.json."""
    passers, out = {}, []
    for x in listed:
        if x.get("stat") == "PASSY":
            passers.setdefault(x["team"], {})[plain(x["name"])] = x["name"]
    ruled = {plain(e["name"]) for e in hurt.values() if e["status"] in OUT}
    for team, who in passers.items():
        abbr = SAME_TEAM.get(team, team)
        side = next((s for s in ("home", "away") if SAME_TEAM.get(row[s]["abbr"], row[s]["abbr"]) == abbr), None)
        if not side or len(who) != 1:
            continue
        key, name = next(iter(who.items()))
        mine = [p for p in game["players"] if p["team"] == side and p["pos"] == "QB"]
        top = max(mine, key=lambda p: p["p_play"], default=None)
        if key not in ruled and (not top or plain(top["name"]) != key):
            out.append(f"DraftKings lists {name} as the {team} passer, but we project {top['name'] if top else 'no quarterback'}")
    return out


def nfl_inactives(game, row, ask):
    """Regulars on today's official inactive list who are still projected.

    Before kickoff ESPN's game roster is last week's list with today's names added, so only names that weren't out last game count.
    """
    def lists(event):
        found = {}
        for c in ask(NFL_GAME.format(event))["competitors"]:
            entries = ask(NFL_GAME.format(event) + f"/competitors/{c['id']}/roster")["entries"]
            found[c["homeAway"]] = str(c["id"]), {str(e["playerId"]) for e in entries if e.get("didNotPlay")}
        return found

    out = []
    for side, (team, gone) in lists(row["espn"]).items():
        before = [e for e in ask(f"{NFL}teams/{team}/schedule")["events"] if utc(e["date"]) < utc(row["kickoff"])]
        if not before:
            continue
        last = next((ids for t, ids in lists(before[-1]["id"]).values() if t == team), set())
        new = gone - last
        if not new:
            continue
        names = {str(a["id"]): a["displayName"] for group in ask(f"{NFL}teams/{team}/roster")["athletes"] for a in group["items"]}
        mine = {plain(p["name"]): p for p in game["players"] if p["team"] == side}
        for i in new:
            p = mine.get(plain(names.get(i)))
            if p and p["p_play"] > REGULAR:
                out.append(f"{p['name']} is on the official inactive list but projected ({p['p_play']:.0%} to play)")
    return out


def cleared(game, entries, day, at):
    """NBA regulars the projection holds out although nothing says so any more. `entries` is the injury page."""
    out, as_of = [], utc(game["meta"]["as_of"])
    by_name = {plain(e["name"]): e for e in entries.values()}
    for o in game["meta"].get("out", []):
        if o.get("status") not in ("Out", "Doubtful") or (o.get("per_game") or 0) < REGULAR_MINUTES:
            continue
        entry = by_name.get(plain(o["name"]))
        if entry and not level(entry, day) and not fresh(entry, as_of, at):
            out.append(f"{o['name']} may play but is projected as {o['status'].lower()}")
    return out


def nba_report(game, notes, hurt, report, day, at):
    """The findings from ESPN's page that the NBA's own report doesn't contradict, and players it rules out who are still projected.
    `report` is feed.official(): {player id: {day: (status, reason, since, ..)}}. Where the two disagree, the simulator follows the newer
    one, so ESPN alone is no reason for an alarm."""
    today = {p: days[day] for p, days in report.items() if day in days}
    word = lambda p: today[p][0].lower() if p in today else None
    names = {int(p["id"]): p["name"] for p in game["players"]} | {i: e["name"] for i, e in hurt.items()}
    # What ESPN's page led to starts with the player's name.
    maybe = tuple(f"{names[p]} is " for p in today if p in names and word(p) not in ("out", "doubtful"))
    sits = tuple(f"{names[p]} may play" for p in today if p in names and word(p) in ("out", "doubtful"))
    out = [n for n in notes if not n.startswith(maybe + sits)]
    for p in game["players"]:
        i = int(p["id"])
        most = {"out": OUT_MOST, "doubtful": DOUBT_MOST}.get(word(i))
        since = today[i][2] if i in today else None
        newer = i in hurt and hurt[i].get("at") and utc(hurt[i]["at"]) > since if since else False
        if most is not None and p["p_play"] > most and at - since >= GRACE and not newer:
            out.append(f"{p['name']} is {word(i)} in the NBA's report but projected ({p['p_play']:.0%} to play)")
    return out


def report_stopped(path, at):
    """A sentence when the NBA's injury report we keep is missing or old, so that only ESPN's list is being used."""
    try:
        when = datetime.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["at"].replace("Z", "+00:00"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "The NBA's injury report is not being read: there is no usable copy. Only ESPN's list is used."
    if at - when > REPORT_OLD:
        return f"The NBA's injury report has stopped updating: the newest copy is from {when.astimezone(EASTERN):%a %H:%M} Eastern. Only ESPN's list is used."
    return None


def nba_official(game, row, ask):
    """Once the starters are marked, ESPN's game roster has dropped the inactives."""
    out = []
    for side in ("home", "away"):
        team = next((c for c in ask(f"{feed.SITE}summary?event={row['espn']}")["header"]["competitions"][0]["competitors"] if c["homeAway"] == side), None)
        entries = ask(feed.ROSTER.format(row["espn"], team["id"])).get("entries", []) if team else []
        ids, first = {int(e["playerId"]) for e in entries}, {int(e["playerId"]) for e in entries if e.get("starter")}
        if len(first) != 5:   # not marked yet
            continue
        mine = {int(p["id"]): p for p in game["players"] if p["team"] == side}
        out += [f"{p['name']} is not on the official list but projected ({p['p_play']:.0%} to play)" for i, p in mine.items() if i not in ids and p["p_play"] > REGULAR]
        names = {int(a["id"]): a["displayName"] for a in ask(f"{feed.SITE}teams/{team['id']}/roster").get("athletes", [])}
        out += [f"{names[i]} is starting but not projected" for i in first if i in names and (i not in mine or not mine[i]["p_play"])]
    return out


def sentence(league, row, found):
    game = f"{row['away']['abbr']} at {row['home']['abbr']}"
    return f"{league} {game}: {'; '.join(sorted(found))}."


def look(league, at, root=ROOT, ask=None):
    """([(index row, findings)] for the coming games that disagree, {key: sentence} for what went wrong with the checking itself)."""
    ask = ask or quick()
    found_games, out = [], {}
    url = NFL if league == "NFL" else feed.SITE
    try:
        games = coming(Path(root) / FOLDERS[league], at)
        if not games:
            return found_games, out
        hurt = injury_page(ask(url + "injuries"))
        report = feed.official(at, Path(root) / "data/news/nba-report.json") if league == "NBA" else {}
        props = json.loads((Path(root) / "data/props.json").read_text(encoding="utf-8")).get("games", {}) if league == "NFL" else {}
    except Exception as e:
        out[f"lineups {league}"] = f"{league} lineups could not be checked: {type(e).__name__}."
        return found_games, out
    if league == "NBA" and any(utc(r["kickoff"]) - at <= REPORT_DUE for r, _ in games):
        if stopped := report_stopped(Path(root) / "data/news/nba-report.json", at):
            out["lineups nba report"] = stopped
    for row, game in games:
        try:
            day = utc(row["kickoff"]).astimezone(EASTERN).date().isoformat()
            near = utc(row["kickoff"]) - at <= SHEET[league.lower()]
            if league == "NFL":
                by = {(e["team"], plain(e["name"])): e for e in hurt.values()}
                found = [(p, by[k]) for p in game["players"] if (k := (row[p["team"]]["name"], plain(p["name"]))) in by]
                notes = injured(game, found, day, at, notes=False) + nfl_passers(game, row, props.get(str(row["espn"]), {}).get("lines", []), hurt)
                official = nfl_inactives
            else:
                found = [(p, hurt[int(p["id"])]) for p in game["players"] if int(p["id"]) in hurt]
                notes = nba_report(game, injured(game, found, day, at) + cleared(game, hurt, day, at), hurt, report, day, at)
                official = nba_official
            try:
                notes += official(game, row, ask) if near else []
            except Exception as e:   # ESPN drops a request now and then, and the next look tries again
                print(f"official list for {row['away']['abbr']} at {row['home']['abbr']} not read: {type(e).__name__}")
            if notes:
                found_games.append((row, sorted(set(notes))))
        except Exception as e:   # one game's trouble must not hide the others
            out[f"lineups {row['espn']}"] = f"{league} lineup check failed for {row['away']['abbr']} at {row['home']['abbr']}: {type(e).__name__}."
    return found_games, out


def who(notes):
    """The findings without the chances, which move between runs."""
    return ",".join(re.sub(r" \(.*?\)", "", n) for n in notes)


# ---- reruns. The simulator runs ask which games to redo, and note each try beside their files, so a finding can't loop.

def ledger(league, root):
    """{ESPN id: [{"who", "at"}]}: the reruns made for findings, newest last."""
    try:
        return json.loads((Path(root) / FOLDERS[league] / LEDGER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def tries(kept, row, notes):
    return [t for t in kept.get(str(row["espn"]), []) if t["who"] == who(notes)]


ASKED = {}   # what requests() last asked for, so that tried() can note it once the rerun is published


def requests(league, at, root=ROOT, ask=None):
    """{ESPN id: [{"seen": time}]} for the games to simulate again, in the form of news.changes.pending. A fault only means no extra runs."""
    league, out = league.upper(), {}
    for key in [k for k in ASKED if k[0] == league]:
        del ASKED[key]
    try:
        kept = ledger(league, root)
        for row, notes in look(league, at, root, ask)[0]:
            done, made = utc(row["as_of"]), tries(kept, row, notes)
            if at - done < SETTLE or utc(row["kickoff"]) - at <= TOO_LATE or len(made) >= TRIES or made and at - utc(made[-1]["at"]) < AGAIN:
                continue
            ASKED[league, str(row["espn"])] = who(notes)
            # Stamped with the projection it replaces, so a rerun that fails isn't counted as fresh news each time.
            out[str(row["espn"])] = [{"seen": row["as_of"]}]
            print(f"lineup check asks for a rerun: {sentence(league, row, notes)}", flush=True)
    except Exception as err:
        print(f"::warning::the lineup check could not ask for reruns: {type(err).__name__}: {err}", flush=True)
    return out


def with_reruns(league, news, at, root=ROOT):
    """The news' games to run again, with the lineup check's added."""
    out = dict(news)
    for game, asked in requests(league, at, root).items():
        out[game] = [*out.get(game, []), *asked]
    return out


def tried(league, rows, at, root=ROOT):
    """Notes the reruns that requests() asked for among `rows`, about to be published."""
    league = league.upper()
    mine = {str(r["espn"]): ASKED[league, str(r["espn"])] for r in rows if (league, str(r["espn"])) in ASKED}
    if not mine:
        return
    old = at - REMEMBER
    kept = {g: fresh for g, made in ledger(league, root).items() if (fresh := [t for t in made if utc(t["at"]) > old])}
    for game, names in mine.items():
        kept.setdefault(game, []).append({"who": names, "at": iso(at)})
    (Path(root) / FOLDERS[league] / LEDGER).write_text(json.dumps(kept, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def problems(at, root=ROOT, ask=None):
    """{key: sentence} for what a rerun hasn't fixed or can no longer fix. A key holds the findings, so a new one is told again."""
    out = {}
    for league in FOLDERS:
        games, faults = look(league, at, root, ask)
        out |= faults
        kept = ledger(league, root)
        for row, notes in games:
            rerun = len(tries(kept, row, notes))
            if rerun < TRIES and utc(row["kickoff"]) - at > WARN:
                print(f"waiting for a rerun: {sentence(league, row, notes)}")
                continue
            after = f" Still so after {rerun} rerun{'s' if rerun != 1 else ''}." if rerun else " No rerun has fixed it and the start is close."
            out[f"lineup {row['espn']} {who(notes)}"] = "Lineup check, " + sentence(league, row, notes) + after
    return out


if __name__ == "__main__":
    from datetime import datetime
    from .timeutil import UTC
    print("\n".join(problems(datetime.now(UTC)).values()) or "every coming game agrees")
