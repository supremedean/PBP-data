"""ESPN game summaries, trimmed to what the label check needs and cached outside git."""
import gzip
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sim.ingest.nflverse import get

CACHE = Path(__file__).resolve().parent / "cache" / "espn"
URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={}"
TEAM = {"LAR": "LA", "WSH": "WAS", "OAK": "LV", "SD": "LAC", "STL": "LA"}  # nflverse play-by-play uses today's club codes for every season


def trim(d):
    def play(p):
        return {"id": p["id"], "type": (p.get("type") or {}).get("text") or "", "text": p.get("text") or "", "q": p["period"]["number"], "clock": (p.get("clock") or {}).get("displayValue") or "",
                "wall": p.get("wallclock"), "team": (p.get("team") or {}).get("abbreviation"), "scoring": (p.get("scoringType") or {}).get("name"), "is_score": bool(p.get("scoringPlay"))}
    head = d["header"]["competitions"][0]
    return {"date": head["date"], "final": bool(head["status"]["type"].get("completed")), "scoring": [play(p) for p in d.get("scoringPlays") or []],
            "plays": [play(p) for x in (d.get("drives") or {}).get("previous") or [] for p in x.get("plays") or []]}


def summary(event):
    """A finished game's summary. Unfinished games are fetched but never cached."""
    f = CACHE / f"{event}.json.gz"
    if f.exists():
        return json.loads(gzip.decompress(f.read_bytes()))
    out = trim(json.loads(get(URL.format(event), timeout=40)[0]))
    if out["final"]:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(json.dumps(out).encode()))
        tmp.replace(f)
    return out


def summaries(events, workers=8):
    def one(e):
        try:
            return e, summary(e)
        except Exception as err:
            print(f"ESPN {e} skipped: {err}")
            return e, None
    with ThreadPoolExecutor(workers) as ex:
        return dict(ex.map(one, events))


def first_touchdown(s):
    """The first touchdown in ESPN's scoring list: (team, quarter, clock, text), or None."""
    for p in s["scoring"]:
        if p["scoring"] == "touchdown" or "touchdown" in p["type"].lower():
            return {"team": TEAM.get(p["team"], p["team"]), "q": p["q"], "clock": p["clock"], "text": p["text"], "id": p["id"]}
    return None
