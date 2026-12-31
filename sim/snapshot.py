"""Keeps a dated record of what was public before each NFL game, because the sources overwrite it.

    python -m sim.snapshot            what is on the board now
    python -m sim.snapshot --backfill also ESPN's opening and last lines for every finished game

Standard library only, so it can run in the existing update job.

data/sim/lines/<season>-wk<week>.json   {game: {ko, props: {"espnId|STAT": {o, m, l, u}}}}
    o opening line, m [[UTC minute, line], ...] seen before kickoff, l and u ESPN's last line and its
    update time once the game is final (u can be after kickoff, so l is not proven to be the closing line)
data/sim/injuries/<season>-<month>.jsonl   one row per change: [seen, source, player, week, status, practice, injury, source time]
    ESPN rows saved from 2026-12-26 on end with its expected return date. nflverse rows are also saved once for each day a club reports
    practice, changed or not: missing two practices in a row says more than missing one
"""
import csv
import io
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[1]
MORNING = timedelta(hours=15)  # what is first seen before 3 pm Eastern is about the day before
SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/"
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/"
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_{}.csv"
STATS = {
    "Passing Yards": "PASSY", "Pass Completions": "CMP", "Passing Attempts": "ATT", "Passing Touchdowns": "PASSTD", "Passing Interceptions": "INT",
    "Longest Passing Completion": "LONGPASS", "Rushing Yards": "RUSHY", "Carries": "RUSH", "Longest Rush": "LONGRUSH", "Receiving Yards": "RECY",
    "Receptions": "REC", "Longest Reception": "LONGREC", "Rushing Plus Receiving Yards": "RUSHRECY", "Passing Plus Rushing Yards": "PASSRUSHY",
    "Kicking Points": "KPTS", "Field Goals Made": "FGM", "Extra Points Made": "XPM",
}


def get(url):
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; PBP-Sim/1.0)"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read()
        except Exception:
            if i == 2:
                raise


def season_of(t):
    return t.year if t.month >= 6 else t.year - 1


def stat_of(name):
    m = re.fullmatch(r"(?:Total )?(.+?) \(incl\. overtime\)", name or "")
    return STATS.get(m[1]) if m else None


def parse_lines(items):
    """{"espnId|STAT": (opening, current, updated)}. A prop with two different lines is skipped."""
    found = {}
    for it in items:
        stat, who = stat_of((it.get("type") or {}).get("name")), re.search(r"athletes/(\d+)", (it.get("athlete") or {}).get("$ref", ""))
        now = ((it.get("current") or {}).get("target") or {}).get("value")
        if stat and who and now is not None:
            opened = ((it.get("open") or {}).get("target") or {}).get("value")
            found.setdefault(f"{who[1]}|{stat}", set()).add((opened, now, it.get("lastUpdated") or ""))
    return {k: max(v, key=lambda x: x[2]) for k, v in found.items() if len({x[1] for x in v}) == 1}


def fetch_lines(gid):
    items, page, pages = [], 1, 1
    while page <= pages:
        d = json.loads(get(f"{CORE}{gid}/competitions/{gid}/odds/100/propBets?limit=1000&page={page}"))
        pages = d.get("pageCount") or 1
        items += d.get("items") or []
        page += 1
    return parse_lines(items)


def update_game(game, lines, now, kickoff, final):
    """Adds what is visible now. Lines seen at or after kickoff never enter the pre-game history."""
    props = game.setdefault("props", {})
    for key, (opened, line, updated) in lines.items():
        p = props.setdefault(key, {"o": opened})
        if final:
            p["l"], p["u"] = line, updated
        elif now < kickoff:
            m = p.setdefault("m", [])
            if not m or m[-1][1] != line:
                m.append([int(now.timestamp() // 60), line])
    return game


def injury_changes(last, rows, seen):
    """Rows that differ from the last one kept for the same source, player and week."""
    out = []
    for source, player, week, *state in rows:
        key = (source, player, week)
        if last.get(key) != state:
            last[key] = state
            out.append([seen, source, player, week, *state])
    return out


def report_day(t):
    """The day of practice that a copy seen at this time is about."""
    return (t.astimezone(EASTERN) - MORNING).date()


def practice_reports(rows, clubs, new, saved, now):
    """nflverse rows with a practice status that did not change but belong to a new day's report. Call after injury_changes().

    clubs: {player: club}, saved: {(source, player, week): when his last row was seen}. A club has reported again once any of its rows changed.
    By the morning the file holds every club's report of the day before, so then one changed row anywhere is enough.
    """
    day, seen = report_day(now), now.strftime("%Y-%m-%dT%H:%MZ")
    weeks = {r[2] for r in rows if r[0] == "nflverse"}
    today = {r[2] for r in new if r[1] == "nflverse"} | {p for (source, p, week), t in saved.items() if source == "nflverse" and week in weeks and report_day(t) == day}
    said = {clubs[p] for p in today if p in clubs}
    if said and now.astimezone(EASTERN).hour < MORNING.seconds // 3600:
        said = set(clubs.values())
    return [[seen, *r] for r in rows if r[0] == "nflverse" and r[4] and r[1] not in today and clubs.get(r[1]) in said]


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def save_lines(path, games):
    write(path, "{\n" + ",\n".join(f"{json.dumps(g)}:{json.dumps(games[g], separators=(',', ':'), sort_keys=True)}" for g in sorted(games)) + "\n}\n")


def snapshot_lines(root, schedule, now, backfill):
    files, jobs = {}, []
    for week, games in schedule.items():
        for g in games:
            ko = datetime.fromisoformat(g["startUtc"].replace("Z", "+00:00"))
            path = root / f"data/sim/lines/{season_of(ko)}-wk{int(week):02d}.json"
            if path not in files:
                files[path] = json.loads(path.read_text()) if path.exists() else {}
            final = g["statusName"] == "STATUS_FINAL"
            upcoming = g["statusName"] == "STATUS_SCHEDULED" and now < ko < now + timedelta(days=8) and g.get("statusText") != "TBD"
            stored = any("l" in p for p in files[path].get(str(g["id"]), {}).get("props", {}).values())
            if upcoming or final and not stored and (backfill or now - ko < timedelta(days=8)):
                jobs.append((path, str(g["id"]), ko, final))

    def one(job):
        try:
            return job, fetch_lines(job[1])
        except Exception as err:
            print(f"lines {job[1]} skipped: {err}")
            return job, None

    changed = set()
    with ThreadPoolExecutor(8) as ex:
        for (path, gid, ko, final), lines in ex.map(one, jobs):
            if lines:
                game = files[path].setdefault(gid, {"ko": ko.strftime("%Y-%m-%dT%H:%MZ")})
                game["ko"] = ko.strftime("%Y-%m-%dT%H:%MZ")
                update_game(game, lines, now, ko, final)
                changed.add(path)
    for path in changed:
        save_lines(path, files[path])
    print(f"lines: {len(jobs)} games checked, {len(changed)} files written")


def espn_injuries():
    for team in json.loads(get(SITE + "injuries")).get("injuries") or []:
        for i in team.get("injuries") or []:
            who = re.search(r"/id/(\d+)", json.dumps((i.get("athlete") or {}).get("links") or [])) or re.search(r"(\d+)", str((i.get("athlete") or {}).get("id") or ""))
            if who and i.get("status"):
                yield ["espn", who[1], None, i["status"], None, (i.get("details") or {}).get("type"), i.get("date"), (i.get("details") or {}).get("returnDate")]


def nflverse_injuries(season):
    """This week's rows and {player: club}."""
    rows = list(csv.DictReader(io.StringIO(get(NFLVERSE.format(season)).decode("utf-8"))))
    week = max(int(float(r["week"])) for r in rows)
    out, clubs = [], {}
    clean = lambda v: None if v in ("", "NA", None) else v
    for r in rows:
        if int(float(r["week"])) == week and r.get("gsis_id"):
            clubs[r["gsis_id"]] = r["team"]
            out.append(["nflverse", r["gsis_id"], week, clean(r["report_status"]), clean(r["practice_status"]), clean(r["report_primary_injury"]) or clean(r["practice_primary_injury"]), None])
    return out, clubs


def snapshot_injuries(root, now):
    season, folder = season_of(now), root / "data/sim/injuries"
    last, saved, clubs = {}, {}, {}
    for f in sorted(folder.glob(f"{season}-*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            seen, source, player, week, *state = json.loads(line)
            last[(source, player, week)] = state
            saved[(source, player, week)] = datetime.fromisoformat(seen.replace("Z", "+00:00"))
    rows = []
    for name in ("espn", "nflverse"):
        try:
            if name == "espn":
                rows += list(espn_injuries())
            else:
                found, clubs = nflverse_injuries(season)
                rows += found
        except Exception as err:
            print(f"{name} injuries skipped: {err}")
    # Players ESPN lists as active matter only once they have been listed as something else.
    rows = [r for r in rows if not (r[0] == "espn" and r[3] == "Active" and ("espn", r[1], None) not in last)]
    new = injury_changes(last, rows, now.strftime("%Y-%m-%dT%H:%MZ"))
    again = practice_reports(rows, clubs, new, saved, now)
    if new or again:
        path = folder / f"{season}-{now:%m}.jsonl"
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        write(path, old + "".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n" for r in new + again))
    print(f"injuries: {len(rows)} rows read, {len(new)} changes and {len(again)} repeated practice reports saved")


def main(argv=()):
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    raw = (ROOT / "data/schedule.js").read_text(encoding="utf-8")
    schedule = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    snapshot_injuries(ROOT, now)
    snapshot_lines(ROOT, schedule, now, "--backfill" in argv)


if __name__ == "__main__":
    main(sys.argv[1:])
