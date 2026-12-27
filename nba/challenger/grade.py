"""Scores the quiet run: the live model, the challenger and their half-and-half mix on games that are over.

    python -m nba.challenger.grade                 # every saved game
    python -m nba.challenger.grade --since 2027-01-01

Reads data/sim-nba/shadow and, for the book's own chance, data/sim-nba/past. Results come from the release box scores, which
run about a day behind. Lower Brier is better; z counts a game as one piece of evidence. Prints only, writes nothing.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from .. import features, ingest
from .build import line
from .fit import PROPS
from .score import z

DATA = Path(__file__).resolve().parents[2] / "data" / "sim-nba"
ORDER = ("PTS", "REB", "AST", "3PM", "STL", "BLK")


def implied(price):
    return -price / (100 - price) if price < 0 else 100 / (100 + price)


def results(season):
    """{(game, player): (minutes, {prop: value})} for finished games."""
    _, b = features.load([season])
    out = {}
    for r in b.iter_rows(named=True):
        v = dict(zip(ORDER, line(r)))
        out[r["game_id"], r["player"]] = (r["minutes"], {p: sum(v[s] for s in parts) for p, parts in PROPS.items()})
    return out


def rows(folder, real, since=None, which="props"):
    """One row per graded prop: game, lineups known, result over the line, live, challenger, mix, book (or nan)."""
    out, minutes = [], []
    for f in sorted((folder / "shadow").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if since and d["tip"] < since:
            continue
        game = int(f.stem)
        past = folder / "past" / f.name
        book = json.loads(past.read_text(encoding="utf-8")).get("props", {}) if past.exists() else {}
        for key, v in d[which].items():
            v = v[1:] if which == "first" else v
            pid, stat = key.split("|")
            got = real.get((game, int(pid)))
            if not got or got[0] <= 0 or got[1][stat] == v[0]:
                continue  # not played yet, a void bet or a push
            b = book.get(key)
            fair = implied(b[1]) / (implied(b[1]) + implied(b[2])) if which == "props" and b and b[0] == v[0] and b[1] and b[2] else np.nan
            out.append((game, d["lineups"], float(got[1][stat] > v[0]), v[1], v[2], v[3], fair))
        for pid, p in d["players"].items():
            got = real.get((game, int(pid)))
            if got and got[0] > 0 and p["minutes"][0] is not None:
                minutes.append((game, d["lineups"], got[0], *p["minutes"]))
    return np.array(out, float).reshape(-1, 7), np.array(minutes, float).reshape(-1, 5)


def table(x, m):
    lines = []
    for name, a, b in (("all", x, m), ("lineups known", x[x[:, 1] == 1], m[m[:, 1] == 1]), ("before lineups", x[x[:, 1] == 0], m[m[:, 1] == 0])):
        if not len(a):
            continue
        y, br = a[:, 2], lambda p: (p - a[:, 2]) ** 2
        live, chal, mix = br(a[:, 3]), br(a[:, 4]), br(a[:, 5])
        has = ~np.isnan(a[:, 6])
        lines.append(f"{name}: {len(set(a[:, 0]))} games, {len(a)} props. Brier: live {live.mean():.4f}, challenger {chal.mean():.4f} (z {z(a[:, 0], chal - live)[1]:+.1f}), mix {mix.mean():.4f} (z {z(a[:, 0], mix - live)[1]:+.1f})"
                     + (f", book {((a[has, 6] - y[has]) ** 2).mean():.4f} on its {has.sum()}" if has.any() else ""))
        if len(b):
            e1, e2 = np.abs(b[:, 3] - b[:, 2]), np.abs(b[:, 4] - b[:, 2])
            lines.append(f"    minutes miss on {len(b)} players: live {e1.mean():.2f}, challenger {e2.mean():.2f} (z {z(b[:, 0], e2 - e1)[1]:+.1f})")
    return lines


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--data", default=str(DATA))
    a = ap.parse_args()
    ingest.download([ingest.CURRENT], names=("players", "schedule"))
    real = results(ingest.CURRENT)
    for which, title in (("props", "Last numbers before the tip"), ("first", "First numbers saved")):
        print(title)
        print("\n".join(table(*rows(Path(a.data), real, a.since, which)) or ["    no finished games yet"]))
