"""Results, set scores and weekly rankings from ESPN's public tennis feed.

Everything is kept in tennis/cache, two weeks (or one ranking) to a file. Finished windows are never fetched twice.
"""
import concurrent.futures as futures
import datetime as dt
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

CACHE = Path(__file__).parent / "cache"
SITE = "https://site.api.espn.com/apis/site/v2/sports/tennis"
CORE = "https://sports.core.api.espn.com/v2/sports/tennis/leagues"
FIRST = dt.date(2013, 1, 1)
STEP = 14
SLAMS = {"154", "172", "188", "189"}
NEXT_GEN = "865"  # its sets end at four games, so they stay out of games-per-set averages
PLAYED = ("STATUS_FINAL", "STATUS_RETIRED")


def fetch(url, tries=4, missing=False):
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404 or (missing and e.code == 500 and k):
                return None
            err = e
        except Exception as e:  # noqa: BLE001 - any network trouble is retried, then raised
            err = e
        time.sleep(2 ** k)
    raise RuntimeError(f"{url}: {err}")


def best_of(tour, event, stage):
    """ESPN's own number of sets is wrong for many events, so this follows the rules of each event instead."""
    tid = event.split("-")[0]
    if tour != "atp":
        return 3
    if tid == NEXT_GEN:
        return 5
    qualifying = "Qualif" in stage or stage == "Group Stage"
    return 5 if tid in SLAMS and (not qualifying or tid == "188" and stage == "Qualifying Final") else 3


def slim(board):
    """Singles matches in one scoreboard answer, as small dicts."""
    out = []
    for ev in board.get("events") or []:
        for group in ev.get("groupings") or []:
            name = group["grouping"]["displayName"]
            if name not in ("Men's Singles", "Women's Singles"):
                continue
            for c in group["competitions"]:
                people = []
                for p in sorted(c["competitors"], key=lambda p: p.get("order", 0)):
                    a = p.get("athlete") or {}
                    people.append({"id": str(p["id"]), "name": a.get("displayName") or "", "flag": (a.get("flag") or {}).get("alt") or "",
                                   "won": bool(p.get("winner")), "sets": [[int(s.get("value") or 0), s.get("tiebreak")] for s in p.get("linescores") or []]})
                if len(people) != 2:
                    continue
                tour, stage = "atp" if name[0] == "M" else "wta", (c.get("round") or {}).get("displayName") or ""
                out.append({"id": str(c["id"]), "event": ev["id"], "name": ev["name"].strip(), "tour": tour, "date": c["date"],
                            "status": c["status"]["type"]["name"], "round": stage, "best": best_of(tour, ev["id"], stage), "people": people})
    return out


def _window(tour, start, today):
    end = start + dt.timedelta(STEP - 1)
    path = CACHE / "results" / f"{tour}-{start}.json"
    if path.exists():
        return json.loads(path.read_text())
    got = slim(fetch(f"{SITE}/{tour}/scoreboard?dates={start:%Y%m%d}-{end:%Y%m%d}&limit=1000") or {})
    if end < today - dt.timedelta(30):  # late corrections settle within a month
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got))
    return got


def matches(today=None):
    """Every finished singles match since FIRST, oldest first, each once."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    jobs, d = [], FIRST
    while d <= today:
        jobs += [(tour, d, today) for tour in ("atp", "wta")]
        d += dt.timedelta(STEP)
    found = {}
    with futures.ThreadPoolExecutor(8) as pool:
        for part in pool.map(lambda j: _window(*j), jobs):
            for m in part:
                m["best"] = best_of(m["tour"], m["event"], m["round"])
                found[m["id"]] = m
    keep = [m for m in found.values() if usable(m)]
    return sorted(keep, key=lambda m: (m["date"], int(m["id"])))


def usable(m):
    a, b = m["people"]
    return (m["status"] in PLAYED and a["won"] != b["won"] and not a["id"].startswith("-") and not b["id"].startswith("-")
            and a["id"] != b["id"] and len(a["sets"]) == len(b["sets"]) > 0 and any(x[0] + y[0] for x, y in zip(a["sets"], b["sets"])))


def _ranking(tour, year, week, today):
    path = CACHE / "ranks" / f"{tour}-{year}-{week:02d}.json"
    if path.exists():
        return json.loads(path.read_text())
    r = fetch(f"{CORE}/{tour}/seasons/{year}/types/2/weeks/{week}/rankings/{1 if tour == 'atp' else 2}", missing=True)  # a few old weeks always answer 500
    got = None
    if r and r.get("lastUpdated"):
        got = {"date": r["lastUpdated"], "ranks": {x["athlete"]["$ref"].split("/athletes/")[1].split("?")[0]: [x["current"], x.get("points")] for x in r.get("ranks") or []}}
    if dt.date.fromisocalendar(year, min(week, 52), 1) < today - dt.timedelta(30):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got))
    return got


def rankings(today=None):
    """{tour: [[published, {player: [rank, points]}], ...]}, oldest first. ESPN keeps about the top 100 to 150."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    jobs = [(t, y, w, today) for t in ("atp", "wta") for y in range(FIRST.year, today.year + 1) for w in range(1, 54)
            if dt.date(y, 1, 1) + dt.timedelta(7 * (w - 1) - 7) <= today]
    out = {"atp": {}, "wta": {}}
    with futures.ThreadPoolExecutor(8) as pool:
        for (tour, *_), r in zip(jobs, pool.map(lambda j: _ranking(*j), jobs)):
            if r and r["ranks"]:
                out[tour][r["date"]] = r["ranks"]
    return {t: sorted(v.items()) for t, v in out.items()}
