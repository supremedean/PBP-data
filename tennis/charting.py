"""Aces and serve stats by set, from the Match Charting Project by Jeff Sackmann and volunteers.

The data is licensed CC BY-NC-SA 4.0: credit is required, commercial use is not allowed, and what is made from it carries
the same licence. Only matches someone charted are in it, which leans toward big matches and top players.
"""
import collections
import csv
import datetime as dt
import re
import subprocess
import unicodedata
from pathlib import Path

from .feed import CACHE

REPO = "https://github.com/JeffSackmann/tennis_MatchChartingProject"
# The order of the numbers in the published files.
FIELDS = ("serve_pts", "aces", "dfs", "first_in", "first_won", "second_won", "bk_pts", "bp_saved", "return_pts", "return_pts_won", "winners", "unforced")
FOLDER = CACHE / "charting"


def download():
    if FOLDER.exists():
        subprocess.run(["git", "-C", str(FOLDER), "pull", "-q", "--ff-only", "--depth", "1"], check=False, timeout=600)
    else:
        FOLDER.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--depth", "1", REPO, str(FOLDER)], check=True, timeout=600)
    return FOLDER


# The charts and ESPN spell a few players differently.
ALIAS = {"Alexander Shevchenko": "Aleksandr Shevchenko", "Caty Mcnally": "Caty McNally", "Albert Ramos": "Albert Ramos-Vinolas"}


def key(name):
    """One spelling for "Qinwen Zheng", "Zheng Qinwen" and "Xin Yu Wang": letters only, in order, so word order never matters."""
    return "".join(sorted(re.sub("[^a-z]", "", unicodedata.normalize("NFKD", ALIAS.get(name, name).replace("_", " ")).encode("ascii", "ignore").decode().lower())))


def rows(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        yield from csv.DictReader(f)


def load(folder, since):
    """[{tour, date, event, round, surface, best, names, stats: [{set: [numbers]}, {...}]}], where set 0 is the whole match."""
    out = []
    for letter, tour in (("m", "atp"), ("w", "wta")):
        stats = collections.defaultdict(dict)
        for r in rows(Path(folder) / f"charting-{letter}-stats-Overview.csv"):
            if r["match_id"][:4] < str(since):
                continue
            try:
                stats[r["match_id"]][r["player"], 0 if r["set"] == "Total" else int(r["set"])] = [int(r[f]) for f in FIELDS]
            except (TypeError, ValueError):
                continue
        for m in rows(Path(folder) / f"charting-{letter}-matches.csv"):
            day, names = m["match_id"][:8], (m["Player 1"], m["Player 2"])
            got = [{s: v for (who, s), v in stats.get(m["match_id"], {}).items() if who == n} for n in names]
            if day < str(since) or not re.fullmatch(r"\d{8}", day) or m["Surface"] not in ("Hard", "Clay", "Grass") or not all(0 in g and 1 in g for g in got):
                continue
            out.append({"tour": tour, "date": f"{day[:4]}-{day[4:6]}-{day[6:]}", "event": m["Tournament"].replace("_", " ").strip(), "round": m["Round"],
                        "surface": m["Surface"], "names": [n.replace("_", " ") for n in names], "stats": got})
    return out


def link(charted, matches):
    """Attach ESPN's match and player ids. A chart may carry the day of the match or the first day of the event."""
    pairs, people = collections.defaultdict(list), {}
    for m in matches:
        pairs[m["tour"], frozenset(key(p["name"]) for p in m["people"])].append(m)
        for p in m["people"]:
            people[m["tour"], key(p["name"])] = p["id"]
    used = set()
    for c in charted:
        names, day = [key(n) for n in c["names"]], dt.date.fromisoformat(c["date"])
        near = [(abs(gap), m) for m in pairs.get((c["tour"], frozenset(names)), []) for gap in [(dt.date.fromisoformat(m["date"][:10]) - day).days] if -3 <= gap <= 15 and m["id"] not in used]
        c["match"] = min(near, key=lambda x: x[0])[1]["id"] if near else None
        used.add(c["match"])
        c["ids"] = [people.get((c["tour"], n)) for n in names]
    return charted
