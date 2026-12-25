"""Write the tennis files the site reads. Run: python -m tennis.build [--check]

data/tennis/index.json            the formula, its grades, the files there are and when they were made
data/tennis/<tour>-players.json   every player of the last two years: name, country, ranking and ratings today
data/tennis/<tour>-<year>.json    finished matches: set scores, both rankings and the win chance before the match
data/tennis/<tour>-<year>-serve.json  aces and serve stats by set for the matches somebody charted (CC BY-NC-SA 4.0)
"""
import argparse
import collections
import datetime as dt
import json
from pathlib import Path

from . import charting, feed, ratings
from .surfaces import surface

OUT = Path(__file__).parent.parent / "data" / "tennis"
YEARS = 4  # seasons on the site, this one included
KNOWN = 10  # no win chance is shown until both players have this many earlier matches
COURTS = ("Hard", "Clay", "Grass")


def sets_of(m):
    """[[games A, games B, tiebreak points the set's loser won or nothing], ...]"""
    out = []
    for a, b in zip(*(p["sets"] for p in m["people"])):
        loser = min(a, b, key=lambda s: s[0])
        out.append([a[0], b[0]] + ([loser[1]] if loser[1] is not None and a[0] != b[0] and {a[0], b[0]} == {6, 7} else []))
    return out


def write(name, value):
    """Leave the file alone when nothing changed, so a quiet day makes no commit."""
    path, text = OUT / name, json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    if path.exists() and path.read_text() == text:
        return False
    path.write_text(text)
    return True


def tour_files(tour, rows, book, table, charted, params, today):
    first, since = today.year - YEARS + 1, (today - dt.timedelta(730)).isoformat()
    changed, active, names = False, collections.Counter(), {}
    for r in rows:
        for p in r["m"]["people"]:
            names[p["id"]] = (p["name"], p["flag"])
            active[p["id"]] += r["m"]["date"] >= since
    listed = {pid for pid, n in active.items() if n}
    for year in range(first, today.year + 1):
        mine, events, out = [r for r in rows if r["m"]["date"][:4] == str(year)], {}, []
        for r in mine:
            m = r["m"]
            a, b = m["people"]
            listed |= {a["id"], b["id"]}
            if m["event"] not in events:
                events[m["event"]] = [len(events), m["name"], r["court"], m["event"].split("-")[0] == feed.NEXT_GEN]
            p = ratings.chance(params, r["x"], m["best"])
            out.append([int(m["id"]), m["date"][:16], events[m["event"]][0], m["round"], m["best"], int(a["id"]), int(b["id"]), 0 if a["won"] else 1,
                        int(m["status"] == "STATUS_RETIRED"), r["ranks"][0], r["ranks"][1], round(100 * p) if r["seen"] >= KNOWN else None, sets_of(m)])
        changed |= write(f"{tour}-{year}.json", {"events": [[k, name, court, short] for k, (_, name, court, short) in events.items()], "matches": out})
        serve = [[int(c["match"]) if c["match"] else None, c["date"], c["event"], c["round"], c["surface"],
                  *[int(i) if i else n for i, n in zip(c["ids"], c["names"])], *[[g[s] for s in sorted(g)] for g in c["stats"]]]
                 for c in sorted(charted, key=lambda c: (c["date"], c["names"])) if c["tour"] == tour and c["date"][:4] == str(year)]
        changed |= write(f"{tour}-{year}-serve.json", {"credit": "Match Charting Project, Jeff Sackmann / TennisAbstract.com, CC BY-NC-SA 4.0", "fields": charting.FIELDS, "matches": serve})
    players = {}
    for pid in sorted(listed, key=int):
        rank = table.get(pid, [None, None])
        players[pid] = [*names[pid], rank[0], int(rank[1]) if rank[1] is not None else None, round(book.get(pid, "All")),
                        *[round(book.on_surface(pid, c)) for c in COURTS], book.played.get((pid, "All"), 0)]
    return changed | write(f"{tour}-players.json", players)


def check(rows, charted):
    """Compare our court table with the surfaces the charters wrote down."""
    ours, wrong = {r["m"]["id"]: r for r in rows}, collections.Counter()
    seen = [(ours[c["match"]], c) for c in charted if c["match"]]
    for r, c in seen:
        if r["court"] and r["court"] != c["surface"]:
            wrong[r["m"]["event"], r["m"]["name"], r["court"], c["surface"]] += 1
    print(f"courts: {len(seen)} charted matches compared, {sum(wrong.values())} differ")
    for k, n in wrong.most_common():
        print("  ", *k, n)
    return wrong


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--check", action="store_true", help="only compare the court table with the charts")
    args = args.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    today, params = now.date(), ratings.load()
    matches = feed.matches(today)
    ranks = ratings.Ranks(feed.rankings(today))
    rows, book = ratings.walk(matches, ranks)
    charted = charting.link(charting.load(charting.download(), feed.FIRST.year if args.check else today.year - YEARS + 1), matches)
    if args.check:
        check(rows, charted)
        return
    OUT.mkdir(parents=True, exist_ok=True)
    changed = False
    for tour in ("atp", "wta"):
        changed |= tour_files(tour, [r for r in rows if r["m"]["tour"] == tour], book, ranks.at(tour, now.isoformat()), charted, params["tours"][tour], today)
    for path in OUT.glob("*-20??*.json"):  # a season that dropped off the site
        if int(path.name[4:8]) <= today.year - YEARS:
            path.unlink()
    index = {"last_match": matches[-1]["date"], "ranked": {t: ranks.lists[t][0][-1] for t in ("atp", "wta")}, "years": list(range(today.year - YEARS + 1, today.year + 1)),
             "charted_to": max(c["date"] for c in charted), "model": params, "unranked": ratings.UNRANKED, "known": KNOWN,
             "surfaces": {m["event"].split("-")[0]: surface(m["event"]) for m in matches if m["date"][:4] >= str(today.year - 1)}}
    path = OUT / "index.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    if changed or {k: v for k, v in old.items() if k != "made"} != index:
        write("index.json", {"made": now.strftime("%Y-%m-%dT%H:%MZ"), **index})
    print(f"{len(matches)} matches, {len(charted)} charted, {'new files' if changed else 'nothing new'}")


if __name__ == "__main__":
    main()
