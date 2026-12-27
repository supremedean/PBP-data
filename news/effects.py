"""Keeps the projection from before a player's availability changed, next to the new one. Layout: news/CONTRACT.md.

The scheduled runs call `record` just before new game files replace the published ones. Nothing here changes a projection, and the files
used for grading are left alone. Standard library only.
"""
import json
import traceback
from datetime import datetime

from phone.news import LEAST, UNITS, GONE, OUT, is_doubtful, mean, role, ruled_out
from sim.timeutil import UTC, utc

from . import changes as news

KEEP, MOVES = 12, 12     # updates of one game, and players in one update
STATS = {"nfl": ("PASSY", "ATT", "PASSTD", "RUSHY", "RUSH", "RECY", "REC", "TD"), "nba": ("MIN", "PTS", "REB", "AST", "3PM")}


def summary(main, league):
    m, market = main["meta"], main["meta"].get("market") or {}
    return {"at": m["as_of"], "home_by": market.get("home_by"), "total": market.get("total"), "score": [main["score"][s]["mean"] for s in ("home", "away")], "win": main["win"]["home"],
            "players": {p["id"]: {"name": p["name"], "team": m[p["team"]]["abbr"], "p": p["p_play"], "stats": {s: p["stats"][s]["mean"] for s in STATS[league] if s in p["stats"]}} for p in main["players"]}}


def level(player, name, names):
    """What a file took one player for. Its own word comes first: a doubtful player's chance is about the same as an absent one's."""
    word = str((player or {}).get("status") or "").lower()
    if word.startswith("out") and player["p_play"] > GONE:      # due back by this game
        return "doubtful" if is_doubtful(player) else "questionable"
    for start, found in (("out", "out"), ("doubtful", "doubtful"), ("questionable", "questionable"), ("day-to-day", "questionable"), ("probable", "active")):
        if word.startswith(start):
            return found
    return "out" if (player["p_play"] <= OUT if player else name in names) else "active"


def seen_in_files(old, new):
    """Players who went out or doubtful, or came back, between two files, for runs that read ESPN before the collector did."""
    out = []
    for side in ("away", "home"):
        a, b = ({p["id"]: p for p in f["players"] if p["team"] == side} for f in (old, new))
        gone_now, gone_before = ({news.plain(n) for n in ruled_out(f, side)} for f in (new, old))
        for i in a.keys() | b.keys():
            p = a.get(i) or b[i]
            to, was = level(b.get(i), news.plain(p["name"]), gone_now), level(a.get(i), news.plain(p["name"]), gone_before)
            if to != was and max(news.RANK[to], news.RANK[was]) >= 2 and role(p):
                # A healthy quarterback who loses or gets the job is neither out nor back.
                if p["pos"] == "QB" and {was, to} == {"active", "out"} and not {news.plain(p["name"])} & (gone_now | gone_before):
                    was, to = ("starting" if x == "active" else "backup" for x in (was, to))
                out.append({"id": f"{i}-{to}-{new['meta']['as_of']}", "seen": new["meta"]["as_of"], "at": new["meta"]["as_of"], "player": i, "name": p["name"], "team": new["meta"][side]["abbr"], "pos": p["pos"],
                            "from": was, "to": to, "status": to.capitalize(), "injury": "", "by": "the simulator's own read of ESPN", "url": None, "confirmed": False})
    return out


def why(league, old, new, home=news.HOME):
    """The changes that matter and that the new projection knew about but the old one did not."""
    span = utc(old["meta"]["as_of"]), utc(new["meta"]["as_of"])
    known = news.net(news.read(league, *span, home) + (news.noted(league, new["meta"]["kickoff"], *span, home) if new["meta"].get("kickoff") else []))
    out = [c for c in known if news.matters(league, old, c) and not (news.RANK[c["to"]] == 3 and news.reflected(old, c))]
    # A change the new file contradicts did not move it, for example an absence the club's list overruled.
    out = [c for c in out if news.RANK[c["to"]] < 3 or news.reflected(new, c)]
    names = {(c["team"], news.plain(c["name"])) for c in out}
    return out + [c for c in seen_in_files(old, new) if (c["team"], news.plain(c["name"])) not in names]


def moved(old, new, league):
    """The biggest moves, one stat each: [id, name, team, stat, before, after]."""
    before, after, found = {p["id"]: p for p in old["players"]}, {p["id"]: p for p in new["players"]}, []
    for i in before.keys() | after.keys():
        a, b = before.get(i), after.get(i)
        best = None
        for stat, least in UNITS.items():
            # Averages are for games he plays in, so a player who is out goes to 0.
            x = mean(a, stat) if a and a["p_play"] > .02 else 0.
            y = mean(b, stat) if b and b["p_play"] > .02 else 0.
            if max(x, y) >= LEAST[stat] and abs(y - x) >= least / 2 and (best is None or abs(y - x) / least > best[0]):
                best = (abs(y - x) / least, [i, (b or a)["name"], new["meta"][(b or a)["team"]]["abbr"], stat, round(x, 1), round(y, 1)])
        found += [best] if best else []
    return [x[1] for x in sorted(found, key=lambda x: -x[0])[:MOVES]]


def unlined(old, new):
    """Teams whose players had betting lines before and have none now, because the saved ones are older than the news."""
    has = lambda f, side: any("line" in s for p in f["players"] if p["team"] == side for s in p["stats"].values())
    return [new["meta"][side]["abbr"] for side in ("away", "home") if has(old, side) and not has(new, side)]


def path_of(row):
    return row["file"].removesuffix(".json") + ".updates.json"


def one(league, row, source, target, home):
    file = target / path_of(row)
    doc = json.loads(file.read_text(encoding="utf-8")) if file.exists() else None
    if (target / row["file"]).exists():
        old, new = (json.loads((f / row["file"]).read_text(encoding="utf-8")) for f in (target, source))
        reasons = why(league, old, new, home) if utc(new["meta"]["as_of"]) > utc(old["meta"]["as_of"]) else []
        if reasons:
            a, b = summary(old, league), summary(new, league)
            doc = doc or {"schema": 1, "game": row["game"], "updates": [], "baseline": a}
            pair = lambda k: [a[k], b[k]]
            doc["updates"] = (doc["updates"] + [{"at": b["at"], "before_at": a["at"], "why": reasons, "line": [[x["home_by"], x["total"]] for x in (a, b)], "score": pair("score"), "win": pair("win"), "players": moved(old, new, league), "unlined": unlined(old, new)}])[-KEEP:]
            file.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    if doc:
        row["updates"] = path_of(row)
    return bool(doc)


def record(league, rows, source, target, home=news.HOME):
    """What the runs call before `rows` go from `source` to `target`. It adds `updates` to a row that has some. A failure never stops publishing."""
    at = datetime.now(UTC)
    for row in rows:
        try:
            if utc(row["kickoff"]) > at:
                one(league, row, source, target, home)
        except Exception as err:
            traceback.print_exc()
            print(f"::warning title=Projection update not kept::{row.get('game')}: {err}", flush=True)
