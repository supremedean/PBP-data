"""Projections so far from the books that a fault is likelier than an edge. Standard library only.

    python -m sim.doubts            every coming game on the site

A wrong starter or a stale roster shows up first as a number no book is near. far() takes a published game file and says what looks wrong. It
stops nothing: a run prints it, and sim/watch.py can raise it. The limits were set on the files of weeks 16 and 17 of 2026 (31 games, 1,263
lines), where nothing is outside them. In a replay of 239 games with the wrong starters of nflverse's games file they flag every game in which the
wrong man was projected to throw most, and without that fault 4 games, each for one receiver's catches.
"""
import json
from datetime import datetime
from pathlib import Path

from .timeutil import UTC, utc

FOLDER = Path(__file__).resolve().parents[1] / "data" / "sim"
PASSING = ("ATT", "CMP", "PASSY")      # a starter's line here says how much he will play. All were within 0.86 to 1.17 of ours
FEW, MANY = .7, 1.4                    # our average as a share of his passing line
UNLIKELY = .08                         # our own chance of a side, before the pull toward the line. The least seen was .12
SURE = .9                              # chance to play from which we count on someone


def far(main):
    """What looks wrong in one game file, one sentence each. Empty when nothing does."""
    out, passers, meta = [], {"home": [], "away": []}, main["meta"]
    for p in main["players"]:
        lines = {s: x["line"] for s, x in p["stats"].items() if x.get("line")}
        if p["pos"] == "QB":
            passers[p["team"]].append((p["p_play"] * p["stats"].get("ATT", {}).get("mean", 0), p, any(s in lines for s in PASSING)))
        for s, line in lines.items():
            own, raw = (line.get("own") or p["stats"][s])["mean"], line.get("raw")
            if p["pos"] == "QB" and s in PASSING and not FEW <= own / line["value"] <= MANY:
                out.append(f"{p['name']} ({meta[p['team']]['abbr']}) {s}: we have {own:g}, the book's line is {line['value']:g}")
            elif raw is not None and not UNLIKELY <= raw <= 1 - UNLIKELY:
                out.append(f"{p['name']} ({meta[p['team']]['abbr']}) {s}: we give the over of {line['value']:g} a chance of {raw:.0%}")
    listed = {w: [p["name"] for _, p, has in found if has] for w, found in passers.items()}
    for w, found in passers.items():
        if not found:
            continue
        _, first, has = max(found, key=lambda x: x[0])
        if listed[w] and not has:
            out.append(f"{meta[w]['abbr']}: we expect {first['name']} to throw most, the book has passing lines for {' and '.join(listed[w])}")
        elif not listed[w] and listed["away" if w == "home" else "home"] and first["p_play"] >= SURE:
            out.append(f"{meta[w]['abbr']}: the book has no passing line for {first['name']}, but it has one for the other team's quarterback")
    return out


def coming(folder=FOLDER, at=None):
    """{game: what looks wrong} for the games on the site that haven't started."""
    at, out = at or datetime.now(UTC), {}
    for row in json.loads((folder / "index.json").read_text(encoding="utf-8"))["games"]:
        if utc(row["kickoff"]) > at and (found := far(json.loads((folder / row["file"]).read_text(encoding="utf-8")))):
            out[row["game"]] = found
    return out


if __name__ == "__main__":
    for game, found in coming().items():
        print(game, *found, sep="\n  ")
