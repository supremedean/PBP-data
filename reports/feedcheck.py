"""After NFL games: does ESPN's quick play feed (what the site shows live) agree with the summary feed?

Dean asked for this on 2026-12-27, when the live play-by-play started taking the quick feed first.
Run `python3 -m reports.feedcheck`. Each finished game is compared once. Results: reports/feed-check.json (every
difference) and reports/feed-check.md (one line per game). Only ESPN's public feeds are read.
"""
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl"
DAYS = 6  # how far back to look for games not yet compared
FIELDS = ("time", "clock", "quarter", "score", "text")


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        return json.load(r)


def parts(play):
    return {"time": play.get("wallclock"), "clock": (play.get("clock") or {}).get("displayValue"),
            "quarter": (play.get("period") or {}).get("number"),
            "score": f"{play.get('awayScore')}-{play.get('homeScore')}",
            # Spacing and line breaks differ between the feeds and change nothing a reader sees.
            "text": " ".join((play.get("text") or "").split())}


def compare(summary, quick):
    """Differences between two lists of plays, matched by id."""
    a = {str(p["id"]): parts(p) for p in summary}
    b = {str(p["id"]): parts(p) for p in quick}
    return {"plays": len(a),
            "only_summary": [a[i] for i in a if i not in b],
            "only_quick": [b[i] for i in b if i not in a],
            "differ": [{"field": f, "summary": a[i][f], "quick": b[i][f], "play": a[i]["text"][:120]}
                       for i in a if i in b for f in FIELDS if a[i][f] != b[i][f]]}


def summary_plays(data):
    drives = data.get("drives") or {}
    # The current drive can be listed among the previous ones too; matching by id takes care of it.
    return [p for d in [*drives.get("previous", []), drives.get("current") or {}] for p in d.get("plays", [])]


def eastern(stamp):
    """The day the game was played, on the Eastern calendar."""
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")).date().isoformat()


def markdown(games):
    rows = ["# Quick play feed against the summary feed", "",
            "Each finished game, compared once after the fact. Every difference is in feed-check.json.", "",
            "| Date | Game | Plays | Missing from quick | Extra in quick | " + " | ".join(f.title() for f in FIELDS) + " |",
            "|---" * (5 + len(FIELDS)) + "|"]
    for g in sorted(games.values(), key=lambda g: (g["date"], g["game"]), reverse=True):
        counts = [str(sum(d["field"] == f for d in g["differ"])) for f in FIELDS]
        rows.append(f"| {eastern(g['date'])} | {g['game']} | {g['plays']} | {len(g['only_summary'])} | "
                    f"{len(g['only_quick'])} | " + " | ".join(counts) + " |")
    return "\n".join(rows) + "\n"


def main(read=get, folder=HERE, now=None):
    now = now or datetime.now(timezone.utc)
    store = folder / "feed-check.json"
    games = json.loads(store.read_text()) if store.exists() else {}
    added = 0
    events = [e for n in range(DAYS) for e in read(f"{SITE}/scoreboard?dates={now - timedelta(days=n):%Y%m%d}").get("events", [])]
    for event in events:
        key = event["id"]
        if key in games or event["status"]["type"]["state"] != "post":
            continue
        try:
            summary = summary_plays(read(f"{SITE}/summary?event={key}"))
            quick = read(f"{CORE}/events/{key}/competitions/{key}/plays?limit=1000").get("items", [])
        except (OSError, ValueError) as error:
            print(f"{event.get('shortName')}: not read ({error}), tried again next time")
            continue
        # The quick feed starts with an untimed "GAME" marker that isn't a play.
        quick = [p for p in quick if p.get("wallclock") or p.get("text") != "GAME"]
        if not summary or not quick:
            continue
        games[key] = {"game": event.get("shortName", key), "date": event["date"], **compare(summary, quick)}
        added += 1
    if added:
        store.write_text(json.dumps(games, indent=1) + "\n")
        (folder / "feed-check.md").write_text(markdown(games))
    print(f"{added} games compared")
    return added


if __name__ == "__main__":
    main()
