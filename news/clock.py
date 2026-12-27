"""The news clock: did the books move before or after we read who was out, and what price was left when we had new numbers?

    python -m news.clock FOLDER [FOLDER ..] [--save FILE.parquet]

FOLDER holds one day's ticks.parquet and polls.parquet from the odds database (oddsdb/extract.py). They are private: prices, and `--save`
files, never go in this repo. Our side comes from data/news/log (`seen`) and each game's updates.json (`at`, the rerun).

Every book time is the first look that showed it, `after` is the look before: the move happened between the two. A book's price can also
leave the feed by itself, so a game counts as pulled only while another book still showed it, or when every book left at different looks."""
import argparse
import bisect
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from news.changes import HOME, RANK, find, matters, plain, side_of
from sim.timeutil import utc

ROOT = Path(__file__).resolve().parents[1]
BEFORE, AFTER = 60 * 60, 60 * 60    # how far around the news a book's move is looked for, in seconds. Lines drift too, so a move here need not be about the news
FRESH = 30 * 60                     # a price from an older look than this is unknown
GAME = {"SPREAD": 1.0, "TOTAL": 2.0}    # a move of the line that counts
MATES = {"nba": ("PTS", "REB", "AST", "PRA", "P+R", "P+A", "R+A"), "nfl": ("RUSHY", "RUSH", "RECY", "REC", "PASSY", "ATT", "CMP")}
SHARE, LEAST = .25, 4               # teammates' lines count as moved when this part of them (of at least this many) changed or left


def seconds(text):
    return utc(text).timestamp()


class Prices:
    """One day's extract: what every selection showed as of any look."""

    def __init__(self, ticks, polls):
        self.looks, self.games, self.by = defaultdict(list), {}, defaultdict(lambda: defaultdict(list))
        for p in polls:
            if p["ok"] and p["game"]:
                self.looks[str(p["game"])].append(p["at"])
        for v in self.looks.values():
            v.sort()
        for t in sorted(ticks, key=lambda t: t["seen_at"]):
            g = str(t["game"])
            self.games[g] = {k: t[k] for k in ("league", "away", "home", "start_at")}
            if t["seen_at"] < t["start_at"]:
                self.by[g, t["book"]][t["market"], str(t["player_espn_id"] or ""), t["player"], t["team"], t["side"]].append(t)
        self.books = sorted({b for _, b in self.by})

    @staticmethod
    def at(rows, when):
        """The tick in force at a time, or None when nothing was open."""
        i = bisect.bisect_right([r["seen_at"] for r in rows], when)
        return rows[i - 1] if i and rows[i - 1]["status"] == "open" else None

    def look_before(self, game, when, same=False):
        v = self.looks[game]
        i = (bisect.bisect_right if same else bisect.bisect_left)(v, when)
        return v[i - 1] if i else None

    def next_game(self, team, league, when):
        """The team's first game that starts after a time."""
        found = [(g["start_at"], k) for k, g in self.games.items() if g["league"] == league and team in (g["away"], g["home"]) and g["start_at"] > when]
        return min(found)[1] if found else None


def published(root=ROOT):
    """{ESPN game id: its simulator file}, which says who plays for whom and how much."""
    out = {}
    for folder in (root / "data/sim-nba", root / "data/sim"):
        for g in json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"]:
            if (folder / g["file"]).exists():
                out[str(g["espn"])] = folder / g["file"]
    return out


def mates_of(main, change):
    """Names of the other players on his team."""
    side = side_of(main, change["team"])
    return {plain(x["name"]) for x in main["players"] if x["team"] == side} - {plain(change["name"])}


def first(looks, test):
    """(first look where the test holds, the look before it)."""
    for before, now in zip(looks, looks[1:]):
        if test(now):
            return now, before
    return None, None


def book_moves(p, game, book, change, team, start, end):
    """{what: (look, look before)} for one book between two times: `down` (its game lines left), `line` (spread or total moved), `own` (his
    own props left), `mates` (his teammates' props moved or left)."""
    rows, league = p.by[game, book], p.games[game]["league"]
    looks = [t for t in p.looks[game] if start <= t <= end]
    if len(looks) < 2:
        return {}
    was = {k: p.at(v, looks[0]) for k, v in rows.items()}
    main = [k for k in rows if k[0] in ("SPREAD", "TOTAL", "ML") and was[k]]
    lines = [k for k in main if k[0] in GAME and k[4] in ("home", "over") and was[k]["line"] is not None]
    his = [k for k in rows if k[1] == str(change["player"]) and was[k]]
    mates = [k for k in rows if k[0] in MATES[league] and k[4] == "over" and plain(k[2]) in team and was[k]]
    out = {}
    if main:
        out["down"] = first(looks, lambda t: not any(p.at(rows[k], t) for k in main))
    if lines:
        def moved(t):
            return any((now := p.at(rows[k], t)) and now["line"] is not None and abs(now["line"] - was[k]["line"]) >= GAME[k[0]] for k in lines)
        out["line"] = first(looks, moved)
    if his:
        out["own"] = first(looks, lambda t: not any(p.at(rows[k], t) for k in his))
    if len(mates) >= LEAST:
        def shifted(t):
            now = [p.at(rows[k], t) for k in mates]
            return sum(n is None or n["line"] != was[k]["line"] for n, k in zip(now, mates)) >= SHARE * len(mates)
        out["mates"] = first(looks, shifted)
    return {k: v for k, v in out.items() if v[0]}


def reruns(root=ROOT):
    """{change id: when the game was simulated again for it}."""
    out = {}
    for f in [*(root / "data/sim-nba/games").glob("*.updates.json"), *(root / "data/sim").glob("*/*.updates.json")]:
        for u in json.loads(f.read_text(encoding="utf-8"))["updates"]:
            for c in u["why"]:
                out.setdefault(c["id"], u["at"])
    return out


def changes(home=HOME):
    """Every logged change that says a player will miss a game, or that he won't after all."""
    out = []
    for league in MATES:
        for f in sorted((home / "log").glob(f"{league}-*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                try:
                    c = json.loads(line)
                    if (RANK[c["from"]] == 3) != (RANK[c["to"]] == 3):
                        out.append({**c, "league": league})
                except (ValueError, KeyError, TypeError):
                    continue
    return out


def clock(p, found, again, files, everyone=False):
    """One row for each change of a priced game, with every book's first moves. Without `everyone`, only players with a part in the game."""
    out, open_ = [], {}
    for c in found:
        seen, told = seconds(c["seen"]), seconds(c["at"] or c["seen"])
        told = min(told, seen)
        game = p.next_game(c["team"], c["league"], told)
        if not game or not p.looks[game] or not (p.looks[game][0] <= seen):
            continue
        if game not in open_:
            open_[game] = json.loads(files[game].read_text(encoding="utf-8")) if game in files else None
        main = open_[game]
        if not main or not (everyone or matters(c["league"], main, c)):
            continue
        player, gone = find(main, c)
        part = max(gone or 0, ((player or {}).get("minutes" if c["league"] == "nba" else "snap_share") or {}).get("projected") or 0)
        start, team = p.games[game]["start_at"], mates_of(main, c)
        books = {b: book_moves(p, game, b, c, team, told - BEFORE, min(seen + AFTER, start - 1)) for b in p.books if (game, b) in p.by}
        # One feed carries every book. When all of them leave at one look, the feed lost the game.
        downs = [m["down"][0] for m in books.values() if "down" in m]
        if len(downs) == len(books) > 1 and len(set(downs)) == 1:
            for m in books.values():
                m.pop("down", None)
        rerun = again.get(c["id"])
        out.append({"id": c["id"], "league": c["league"], "game": game, "name": c["name"], "player": str(c["player"]), "team": c["team"], "from": c["from"], "to": c["to"], "part": part, "mates": team,
                    "told": told, "seen": seen, "rerun": seconds(rerun) if rerun else None, "start": start, "books": books})
    return out


def left(p, row):
    """What each book offered on his teammates when we read the news, when our new numbers were out, and at the last look before the start."""
    moments = {"seen": row["seen"], "rerun": row["rerun"], "last": row["start"] - 1}
    out = []
    for book in p.books:
        for (market, player, name, _, side), ticks in p.by[row["game"], book].items():
            if market not in MATES[row["league"]] or plain(name) not in row["mates"]:
                continue
            for moment, when in moments.items():
                if when is None or not (look := p.look_before(row["game"], when, same=True)) or when - look > FRESH or not (t := p.at(ticks, look)):
                    continue
                out.append({"id": row["id"], "game": row["game"], "book": book, "market": market, "player": player, "name": name, "side": side,
                            "moment": moment, "look": look, "line": t["line"], "price": t["price"], "updated": t["updated_at"]})
    return out


def hhmmss(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%S") if t else "-"


def report(rows):
    """Plain text, without a price."""
    out = []
    for r in rows:
        moves = sorted((v[0], v[1], b, what) for b, m in r["books"].items() for what, v in m.items())
        out.append(f"{r['league']} {r['name']} ({r['team']}) {r['from']} to {r['to']}: source {hhmmss(r['told'])}, we read {hhmmss(r['seen'])}, rerun {hhmmss(r['rerun'])}, usual part {r['part']:g}, start {hhmmss(r['start'])} UTC")
        if not moves:
            out.append("    no book moved")
        for look, before, book, what in moves:
            gap = look - r["seen"]
            out.append(f"    {hhmmss(look)} (after {hhmmss(before)}) {book} {what}, {abs(gap) / 60:.1f} min {'after' if gap > 0 else 'before'} our read")
    return "\n".join(out)


def main():
    import polars as pl
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("folders", nargs="+", type=Path)
    a.add_argument("--save", type=Path, help="teammates' prices at our read, at the rerun and at the last look")
    a.add_argument("--everyone", action="store_true", help="also players with no part in the game")
    a = a.parse_args()
    if a.save and ROOT in a.save.resolve().parents:
        raise SystemExit("prices never go in this repo")
    found, again, files, prices = changes(), reruns(), published(), []
    for f in a.folders:
        p = Prices(pl.read_parquet(f / "ticks.parquet").to_dicts(), pl.read_parquet(f / "polls.parquet").to_dicts())
        rows = clock(p, found, again, files, a.everyone)
        print(f"{f.name}: {len(rows)} changes\n{report(rows)}")
        prices += [x for r in rows for x in left(p, r)]
    if a.save and prices:
        pl.DataFrame(prices).write_parquet(a.save)
        print(f"{len(prices)} prices saved")


if __name__ == "__main__":
    main()
