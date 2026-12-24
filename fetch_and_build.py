#!/usr/bin/env python3
"""
Standalone updater for Play-by-Play Wall-Clock Explorer (GitHub Pages).
Zero third-party dependencies — uses Python 3 standard library only.
Refreshes the 2026-27 NBA season scoreboard and 2026 NFL Weeks 1-18 scoreboard
from ESPN's public API and rebuilds index.html from template.html.
"""
import datetime
import json
import os
import time
import urllib.request

DATA_FILE = "pbp_data_v2.json"
TEMPLATE_FILE = "template.html"
OUT_HTML = "index.html"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PBP-WallClock-Updater/1.0)"}

def fetch_json(url, retries=3):
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(1.0 * (attempt + 1))
    raise last_err

def parse_scoreboard_event(ev):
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
    venue = ((comp.get("venue") or {}).get("fullName")) or ""
    return {
        "id": str(ev.get("id")),
        "startUtc": ev.get("date") or "",
        "statusName": st_type.get("name") or "",
        "statusText": st_type.get("shortDetail") or st_type.get("detail") or "",
        "venue": venue,
        "away": away,
        "home": home,
    }

def main():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Refresh recent NBA days (last 4 days + today + tomorrow in ET)
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    et_offset = datetime.timedelta(hours=-5)
    today_et = (now_utc + et_offset).date()
    nba_days = data.setdefault("nbaDays", {})
    for delta in range(-3, 2):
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
                parsed = parse_scoreboard_event(ev)
                if parsed:
                    games.append(parsed)
            if games:
                games.sort(key=lambda x: x["startUtc"])
                nba_days[iso] = games
                print(f"NBA {iso}: {len(games)} games")
        except Exception as e:
            print(f"NBA {iso} skipped: {e}")

    # Refresh NFL Weeks 1-18
    nfl_weeks = data.setdefault("nflWeeks", {})
    for wk in range(1, 19):
        url = f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?seasontype=2&week={wk}"
        try:
            sb = fetch_json(url)
            games = []
            for ev in sb.get("events") or []:
                parsed = parse_scoreboard_event(ev)
                if parsed:
                    games.append(parsed)
            if games:
                games.sort(key=lambda x: x["startUtc"])
                nfl_weeks[str(wk)] = games
                print(f"NFL Week {wk}: {len(games)} games")
        except Exception as e:
            print(f"NFL Week {wk} skipped: {e}")

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))

    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        tpl = f.read()
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        raw = f.read()
    out = tpl.replace("__PBP_DATA_PLACEHOLDER__", raw)
    with open(OUT_HTML, "w", encoding="utf-8") as f:
        f.write(out)
    print(f"Rebuilt {OUT_HTML} ({os.path.getsize(OUT_HTML)/1024:.1f} KB)")

if __name__ == "__main__":
    main()
