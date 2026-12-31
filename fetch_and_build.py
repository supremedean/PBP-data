#!/usr/bin/env python3
"""
Standalone updater for Play-by-Play Wall-Clock Explorer (GitHub Pages).
Zero third-party dependencies — uses Python 3 standard library only.
Refreshes NBA, NFL (Weeks 1-18 and playoffs), and CBB scoreboards + DraftKings odds
(with ESPN core API fallback for live/finished games) and rebuilds index.html.
"""
import base64
import csv
import datetime
import hashlib
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

DATA_DIR = "data"
# schedule.js changes on every run. core.js holds rosters and featured games, and schools.js the college players' teams,
# which the page reads only when it needs them.
# Finished box scores live in data/history/<month>.json, written by update_history.mjs.
SCHEDULE_FILE = os.path.join(DATA_DIR, "schedule.js")
CORE_FILE = os.path.join(DATA_DIR, "core.js")
SCHEDULE_KEYS = ("nbaDays", "nhlDays", "nflWeeks", "cbbDays", "cfbWeeks")
JS_HEAD, JS_TAIL = "(window.PBP_DATA??=[]).push(", ");\n"
TEMPLATE_FILE = "template.html"
OUT_HTML = "index.html"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PBP-WallClock-Updater/1.0)"}

def read_data(path):
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    return json.loads(raw[len(JS_HEAD):-len(JS_TAIL)])

def write_data(path, data):
    # One line per day or week keeps each commit small.
    parts = []
    for key, value in data.items():
        if isinstance(value, dict) and key in SCHEDULE_KEYS:
            rows = ",\n".join(json.dumps(k) + ":" + json.dumps(v, separators=(",", ":")) for k, v in value.items())
            parts.append(json.dumps(key) + ":{\n" + rows + "\n}")
        else:
            parts.append(json.dumps(key) + ":" + json.dumps(value, separators=(",", ":")))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(JS_HEAD + "{" + ",\n".join(parts) + "}" + JS_TAIL)
    os.replace(tmp, path)

def fetch_json(url, retries=3):
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(0.8 * (attempt + 1))
    raise last_err

def parse_odds_obj(pc):
    if not pc or not isinstance(pc, dict):
        return None
    away_o = pc.get("awayTeamOdds") or {}
    home_o = pc.get("homeTeamOdds") or {}
    draw_o = pc.get("drawOdds") or {}
    def rint(v):
        try:
            return round(float(v)) if v is not None else None
        except Exception:
            return None
    def rflt(v):
        try:
            return float(v) if v is not None else None
        except Exception:
            return None
    spread = rflt(pc.get("spread"))
    ou = rflt(pc.get("overUnder"))
    away_ml = rint(away_o.get("moneyLine"))
    home_ml = rint(home_o.get("moneyLine"))
    draw_ml = rint(draw_o.get("moneyLine"))
    if spread is None and ou is None and away_ml is None and home_ml is None:
        return None
    return {
        "prov": (pc.get("provider") or {}).get("name") or "DraftKings",
        "details": pc.get("details") or "",
        "spread": spread,
        "awayFav": bool(away_o.get("favorite")),
        "homeFav": bool(home_o.get("favorite")),
        "awaySpOdds": rint(away_o.get("spreadOdds")),
        "homeSpOdds": rint(home_o.get("spreadOdds")),
        "awayML": away_ml,
        "homeML": home_ml,
        "drawML": draw_ml,
        "ou": ou,
        "overOdds": rint(pc.get("overOdds")),
        "underOdds": rint(pc.get("underOdds")),
    }

def fetch_core_odds(sport, league, gid):
    url = f"https://sports.core.api.espn.com/v2/sports/{sport}/leagues/{league}/events/{gid}/competitions/{gid}/odds"
    try:
        j = fetch_json(url, retries=2)
        items = j.get("items") or []
        if not items:
            return None
        dk = next((x for x in items if (x.get("provider") or {}).get("name") == "DraftKings"), items[0])
        return parse_odds_obj(dk)
    except urllib.error.HTTPError as err:
        return None if err.code == 404 else False   # 404: ESPN has no odds for this game
    except Exception:
        return False   # not answered, which says nothing about whether there are odds

def parse_scoreboard_event(ev, prev_odds_map=None):
    comp = (ev.get("competitions") or [{}])[0]
    st_type = (ev.get("status") or {}).get("type") or {}
    home = away = None
    for c in comp.get("competitors") or []:
        t = c.get("team") or {}
        rec = ""
        if c.get("records"):
            rec = c["records"][0].get("summary") or ""
        obj = {
            "id": str(t.get("id", "")),
            "abbr": t.get("abbreviation") or "",
            "name": t.get("displayName") or t.get("abbreviation") or "",
            "color": f"#{t['color']}" if t.get("color") else "#334155",
            "score": int(float(c.get("score") or 0)) if str(c.get("score", "")).strip() else 0,
            "ls": [int(float(x.get("value", 0) or 0)) for x in (c.get("linescores") or [])],
            "rec": rec,
        }
        if c.get("homeAway") == "home":
            home = obj
        else:
            away = obj
    if not home or not away:
        return None
    gid = str(ev.get("id"))
    sb_odds = comp.get("odds") or []
    odds = parse_odds_obj(sb_odds[0]) if sb_odds else None
    if not odds and prev_odds_map and gid in prev_odds_map:
        odds = prev_odds_map[gid]
    venue = ((comp.get("venue") or {}).get("fullName")) or ""
    out = {
        "id": gid,
        "startUtc": ev.get("date") or "",
        "statusName": st_type.get("name") or "",
        "statusText": st_type.get("shortDetail") or st_type.get("detail") or "",
        "venue": venue,
        "away": away,
        "home": home,
    }
    if odds:
        out["odds"] = odds
    return out

def backfill_missing_odds(targets, failed=None):
    """failed: a set that gets the ids of games ESPN could not be asked about."""
    if not targets:
        return 0
    filled = 0
    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fetch_core_odds, s, l, g["id"]): g for s, l, g in targets}
        for fut in as_completed(futs):
            g = futs[fut]
            odds = fut.result()
            if odds:
                g["odds"] = odds
                filled += 1
            elif odds is False and failed is not None:
                failed.add(str(g["id"]))
    return filled

NFL_LINES = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"

def fill_nfl_lines(data):
    """Closing spreads and totals from the open nflverse file, for games ESPN left blank."""
    try:
        req = urllib.request.Request(NFL_LINES, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=40) as resp:
            rows = {r["espn"]: r for r in csv.DictReader(io.StringIO(resp.read().decode("utf-8"))) if r.get("espn")}
    except Exception as err:
        print(f"nflverse lines skipped: {err}")
        return 0
    num = lambda v: float(v) if v not in (None, "", "NA") else None
    filled = 0
    for games in data.get("nflWeeks", {}).values():
        for g in games:
            row = rows.get(str(g["id"]))
            if g.get("odds") or not row or num(row["spread_line"]) is None or num(row["total_line"]) is None:
                continue
            home_by, whole = num(row["spread_line"]), lambda v: int(num(v)) if num(v) is not None else None
            show = lambda v: f"{v:g}"
            g["odds"] = {
                "prov": "nflverse", "spread": -home_by, "ou": num(row["total_line"]),
                "details": "EVEN" if home_by == 0 else f"{(g['home'] if home_by > 0 else g['away'])['abbr']} -{show(abs(home_by))}",
                "awayFav": home_by < 0, "homeFav": home_by > 0,
                "awaySpOdds": whole(row["away_spread_odds"]), "homeSpOdds": whole(row["home_spread_odds"]),
                "awayML": whole(row["away_moneyline"]), "homeML": whole(row["home_moneyline"]), "drawML": None,
                "overOdds": whole(row["over_odds"]), "underOdds": whole(row["under_odds"]),
            }
            filled += 1
    return filled

def finals_without_lines(data, limit=450):
    """Finished games still missing a spread and total, newest first."""
    out = []
    for key, sport, league in (("nbaDays", "basketball", "nba"), ("nhlDays", "hockey", "nhl"), ("cfbWeeks", "football", "college-football"), ("cbbDays", "basketball", "mens-college-basketball")):
        games = [g for gs in data.get(key, {}).values() for g in gs if g.get("statusName") == "STATUS_FINAL" and not g.get("odds") and g.get("oddsTries", 0) < 3]
        for g in sorted(games, key=lambda g: g["startUtc"], reverse=True):
            out.append((sport, league, g))
    return out[:limit]

def refresh_college_calendar(data, today, prev_odds):
    from zoneinfo import ZoneInfo
    eastern = ZoneInfo("America/New_York")
    days = data.setdefault("cbbDays", {})
    by_id = {str(g["id"]): g for games in days.values() for g in games}
    teams = {t["id"]: t for g in by_id.values() for t in (g["home"], g["away"])}
    for offset in range(-2, 11):
        date = today + datetime.timedelta(days=offset)
        try:
            feed = fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates={date:%Y%m%d}&groups=50&limit=500")
            for ev in feed.get("events") or []:
                game = parse_scoreboard_event(ev, prev_odds)
                if not game or not game["startUtc"]:
                    continue
                comp = ev["competitions"][0]
                old = by_id.get(game["id"], {})
                if old.get("statusName") == "STATUS_FINAL" and game["statusName"] != "STATUS_FINAL":
                    continue
                for c in comp["competitors"]:
                    team = game[c["homeAway"]]
                    backup = teams.get(team["id"], {})
                    team["abbr"] = team["abbr"] or backup.get("abbr") or team["id"]
                    team["rec"] = team["rec"] or backup.get("rec", "")
                    rank = (c.get("curatedRank") or {}).get("current")
                    team["rank"] = int(rank) if str(rank).isdigit() and 1 <= int(rank) <= 25 else None
                    team["conf"] = backup.get("conf") or "Other"
                game["timeTbd"] = comp.get("timeValid") is False or game["statusText"] == "TBD"
                game["confs"] = sorted({game[k]["conf"] for k in ("home","away")})
                game["top25"] = bool(game["home"]["rank"] or game["away"]["rank"])
                by_id[game["id"]] = game
        except Exception as err:
            print(f"CBB {date} skipped: {err}")
    updated = {}
    for game in sorted(by_id.values(), key=lambda g: g["startUtc"]):
        day = datetime.datetime.fromisoformat(game["startUtc"].replace("Z", "+00:00")).astimezone(eastern).date()
        updated.setdefault(day.isoformat(), []).append(game)
    data["cbbDays"] = updated


BOWLS = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/scoreboard?seasontype=3&groups=80&limit=300"

def refresh_bowls(data, prev_odds):
    """Scores, lines and playoff teams for the bowl games already saved. Weeks 1-15 are over and are not asked for again."""
    weeks = data.get("cfbWeeks") or {}
    games = weeks.get("Bowls") or []
    if all(g["statusName"] == "STATUS_FINAL" for g in games):
        return
    teams = {t["id"]: t for gs in weeks.values() for g in gs for t in (g["home"], g["away"])}
    by_id = {str(g["id"]): g for g in games}
    try:
        for ev in fetch_json(BOWLS).get("events") or []:
            game, old = parse_scoreboard_event(ev, prev_odds), by_id.get(str(ev.get("id")))
            if not game or not old or not game["startUtc"] or old["statusName"] == "STATUS_FINAL" and game["statusName"] != "STATUS_FINAL":
                continue
            comp = ev["competitions"][0]
            for c in comp["competitors"]:
                team = game[c["homeAway"]]
                before = teams.get(team["id"], {})
                team["abbr"] = team["abbr"] or before.get("abbr") or team["id"]
                team["rec"] = team["rec"] or before.get("rec", "")
                rank = (c.get("curatedRank") or {}).get("current")
                team["rank"] = int(rank) if str(rank).isdigit() and 1 <= int(rank) <= 25 else None
                team["conf"] = before.get("conf", "")
            game["confs"] = sorted({game[k]["conf"] for k in ("home", "away")} - {""})
            game["top25"] = bool(game["home"]["rank"] or game["away"]["rank"])
            by_id[game["id"]] = {**old, **game}
    except Exception as err:
        print(f"Bowl games skipped: {err}")
    weeks["Bowls"] = sorted(by_id.values(), key=lambda g: g["startUtc"])

# Playoff rounds follow week 18, numbered the way nflverse numbers them:
# 19 wild card, 20 divisional, 21 conference championships, 22 Super Bowl.
NFL_LAST_WEEK, NFL_PLAYOFF_ROUNDS = 18, 4

def nfl_week_query(week):
    if week <= NFL_LAST_WEEK:
        return f"seasontype=2&week={week}"
    return f"seasontype=3&week={week - NFL_LAST_WEEK}"

def nfl_week_queries(week):
    """Every place ESPN may keep a week's games. In some seasons it gives the Pro Bowl a playoff week of its own, before the
    Super Bowl: in 2025 the Super Bowl was its week 5, in 2026 it is week 4. So the last round is looked for in both."""
    last = NFL_LAST_WEEK + NFL_PLAYOFF_ROUNDS
    return [nfl_week_query(week)] + ([nfl_week_query(week + 1)] if week == last else [])

def parse_nfl_week(events, week, prev_odds):
    """Games for one week. Playoff games are left out until ESPN names both teams."""
    games = []
    for ev in events:
        parsed = parse_scoreboard_event(ev, prev_odds)
        if not parsed:
            continue
        if week > NFL_LAST_WEEK:
            ids = [parsed[side]["id"] for side in ("home", "away")]
            if not all(i.isdigit() for i in ids) or {parsed["home"]["abbr"], parsed["away"]["abbr"]} & {"TBD", "AFC", "NFC"}:
                continue
            if ev["competitions"][0].get("timeValid") is False:
                parsed["timeTbd"] = True
        games.append(parsed)
    return sorted(games, key=lambda x: x["startUtc"])

def main():
    data = read_data(SCHEDULE_FILE)

    # Preserve existing odds by game ID before refreshing
    prev_odds = {}
    for bucket_key in ("nbaDays", "nhlDays", "nflWeeks", "cbbDays", "cfbWeeks"):
        for _, gs in (data.get(bucket_key) or {}).items():
            for g in gs:
                if g.get("odds"):
                    prev_odds[str(g["id"])] = g["odds"]

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    et_offset = datetime.timedelta(hours=-5)
    today_et = (now_utc + et_offset).date()

    refresh_college_calendar(data, today_et, prev_odds)
    refresh_bowls(data, prev_odds)
    odds_targets = []

    # 1. Refresh NBA (-3 to +7 days)
    nba_days = data.setdefault("nbaDays", {})
    for delta in range(-3, 8):
        d = today_et + datetime.timedelta(days=delta)
        if d < datetime.date(2026, 10, 20):
            continue
        ymd = d.strftime("%Y%m%d")
        iso = d.strftime("%Y-%m-%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={ymd}"
        try:
            sb = fetch_json(url)
            games = []
            for ev in sb.get("events") or []:
                parsed = parse_scoreboard_event(ev, prev_odds)
                if parsed:
                    games.append(parsed)
                    if not parsed.get("odds"):
                        odds_targets.append(("basketball", "nba", parsed))
            if games:
                games.sort(key=lambda x: x["startUtc"])
                nba_days[iso] = games
                print(f"NBA {iso}: {len(games)} games")
        except Exception as e:
            print(f"NBA {iso} skipped: {e}")

    # 1b. Refresh NHL (-3 to +7 days)
    nhl_days = data.setdefault("nhlDays", {})
    for delta in range(-3, 8):
        d = today_et + datetime.timedelta(days=delta)
        if d < datetime.date(2026, 10, 7):
            continue
        ymd = d.strftime("%Y%m%d")
        iso = d.strftime("%Y-%m-%d")
        url = f"https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard?dates={ymd}"
        try:
            sb = fetch_json(url)
            games = []
            for ev in sb.get("events") or []:
                parsed = parse_scoreboard_event(ev, prev_odds)
                if parsed:
                    games.append(parsed)
                    if not parsed.get("odds"):
                        odds_targets.append(("hockey", "nhl", parsed))
            if games:
                games.sort(key=lambda x: x["startUtc"])
                nhl_days[iso] = games
                print(f"NHL {iso}: {len(games)} games")
        except Exception as e:
            print(f"NHL {iso} skipped: {e}")

    # 2. Refresh NFL Weeks 1-18, then the playoff rounds
    nfl_weeks = data.setdefault("nflWeeks", {})
    for wk in range(1, NFL_LAST_WEEK + NFL_PLAYOFF_ROUNDS + 1):
        try:
            events = [ev for q in nfl_week_queries(wk) for ev in fetch_json(f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?{q}").get("events") or []]
            games = parse_nfl_week(events, wk, prev_odds)
            if wk >= 15:
                odds_targets += [("football", "nfl", g) for g in games if not g.get("odds")]
            if games:
                nfl_weeks[str(wk)] = games
                print(f"NFL Week {wk}: {len(games)} games")
        except Exception as e:
            print(f"NFL Week {wk} skipped: {e}")

    # 3. Backfill missing odds from ESPN core API (handles live/final games where /scoreboard strips odds)
    print(f"Filled {fill_nfl_lines(data)} NFL lines from nflverse")
    seen = {str(g["id"]) for _, _, g in odds_targets}
    older = [t for t in finals_without_lines(data) if str(t[2]["id"]) not in seen]
    odds_targets += older
    failed = set()
    filled = backfill_missing_odds(odds_targets, failed)
    for _, _, g in older:
        if not g.get("odds") and str(g["id"]) not in failed:
            g["oddsTries"] = g.get("oddsTries", 0) + 1
    print(f"Backfilled {filled}/{len(odds_targets)} missing odds from ESPN core API")

    write_data(SCHEDULE_FILE, data)
    build_page()


def content_tag(name):
    with open(os.path.join(os.path.dirname(TEMPLATE_FILE), name), "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:8]

def lock_scripts(page):
    """Tells the browser to run only the site's own script files and the page's own script blocks, so that markup slipped in
    through a feed (an onerror= on a picture, say) can't run. GitHub Pages can't send headers, so it goes in the page."""
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'"
                      for code in re.findall(r"<script>(.*?)</script>", page, re.S))
    mark = '<meta charset="UTF-8" />'
    if mark not in page:
        raise SystemExit("template.html: the charset tag changed, so the script policy can't be added")
    policy = f"script-src 'self' {hashes}; object-src 'none'; base-uri 'none'"
    return page.replace(mark, f'{mark}\n  <meta http-equiv="Content-Security-Policy" content="{policy}">', 1)

def build_page():
    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        tpl = f.read()
    months = sorted(n[:-5] for n in os.listdir(os.path.join(DATA_DIR, "history")) if n.endswith(".json"))
    page = lock_scripts(tpl.replace("__PBP_HISTORY_MONTHS__", json.dumps(months)))
    # A browser keeps a stylesheet for a while, so a new page could be drawn with old styles. Naming the file by its contents stops that.
    page = re.sub(r'(<link rel="stylesheet" href=")([\w-]+\.css)"', lambda m: f'{m[1]}{m[2]}?v={content_tag(m[2])}"', page)
    # The main site's browser tab and home screen icons. The work page is written from `page` below, so it gets none.
    title = "<title>Play by Play</title>"
    if title not in page:
        raise SystemExit("template.html: the title tag changed, so the icons can't be added")
    icons = '\n  <link rel="icon" href="phone/icon.svg" type="image/svg+xml">\n  <link rel="icon" href="phone/icon-192.png" sizes="192x192">\n  <link rel="apple-touch-icon" href="phone/icon-180.png">'
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(page.replace(title, title + icons, 1))
    # The work page: same code and data, with a flag that leaves out the simulator and everything about betting.
    mark = '<body data-game-tab="plays"'
    # Without the flag work.html would quietly be the full site, so stop the build instead.
    if mark not in page:
        raise SystemExit("template.html: the body tag changed, so work.html can't be flagged")
    with open(os.path.join(os.path.dirname(OUT_HTML), "work.html"), "w", encoding="utf-8") as f:
        f.write(page.replace(mark, '<body data-work data-game-tab="plays"', 1).replace("<title>Play by Play</title>", "<title>Scores</title>", 1))
    print(f"Rebuilt {OUT_HTML} ({os.path.getsize(OUT_HTML)/1024:.1f} KB)")

if __name__ == "__main__":
    main()
