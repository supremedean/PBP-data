"""What each prop and game line stood at just before the start, for the site's bet log.

publish.py calls `add` with the page it just wrote, so this costs no request. One file per game, close/<league>/<ESPN id>.json on the `prices` branch:

    {"v": 1, "rules": 1, "kickoff": ..., "game": {"SPREAD": {"early": 4, "lines": [[-3.5, 49.8, 6], [-3, 53.1, 2]]}, "ML": {"early": 4, "lines": [[null, 58.2, 8]]}},
     "players": {id: {"PTS": [24.5, 51.3, 25.104, 9, 4]}}, "yes": {id: {"TD": [41.2, 7, 4]}}, "shapes": {"PTS": [3.2214, 0.0003]}}

A prop is [line, chance of the over in percent without the books' cut and leaving pushes out, the mean that implies, books, minutes before the start]. The mean and
`shapes` price any other line, as pricerun/combine.py's `split` does. A game line has every line two or more books offered, with the chance of the home team or the over.
`yes` markets are mostly sold on one side, so theirs is the average chance with the cut still in: compare it with the bet's own price, never as value.

It is only ever the average of several books. No book's name or price goes in.
"""
import json
from pathlib import Path

from sim.timeutil import utc

WINDOW = 45 * 60          # seconds before the start. closing.py doesn't call anything earlier a close
BOOKS = 3
SAME = 2                  # books at a game line, or it would be one book's
KEEP = 60 * 86400         # seconds a game's file stays after its start


def _game(rows, minute):
    from .day import usable               # both sides priced
    lines = {}
    for line, chance in usable(rows).values():
        lines.setdefault(line, []).append(chance)
    if sum(map(len, lines.values())) < BOOKS:
        return None
    found = [[line, round(100 * sum(p) / len(p), 1), len(p)] for line, p in lines.items() if len(p) >= SAME]
    return {"early": minute, "lines": sorted(found, key=lambda x: (-x[2], x[0] or 0))} if found else None


def add(out, league, espn, page):
    """Writes one read of a game that is about to start. What this read lacks stays as the last one that had it left it."""
    from pricerun.combine import SHAPES, YES, prop, scorer          # needs numpy and scipy, which must not stop the prices when it is missing
    from .closing import RULES
    early = utc(page["kickoff"]).timestamp() - utc(page["at"]).timestamp()
    if not 0 < early <= WINDOW:
        return
    path, minute = Path(out) / "close" / league / f"{espn}.json", int(early // 60)
    close = {"v": 1, "rules": RULES, "kickoff": page["kickoff"], "game": {}, "players": {}, "yes": {}, "shapes": {}}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if old["kickoff"] == page["kickoff"] and old["rules"] == RULES:        # a game put back starts again
                close |= old
        except (ValueError, KeyError, TypeError):
            pass
    for stat, rows in page["game"].items():
        if found := _game(rows, minute):
            close["game"][stat] = found
    for who, stats in page["players"].items():
        for stat, rows in stats.items():
            if stat in YES or stat == "FIRST_TD":
                if (s := scorer(rows)) and s[1] >= BOOKS:
                    close["yes"].setdefault(who, {})[stat] = [round(100 * s[0], 1), s[1], minute]
            elif (p := prop(rows, SHAPES[league].get(stat))) and p["books"] >= BOOKS:
                close["players"].setdefault(who, {})[stat] = [p["line"], round(100 * p["over"], 1), p["mean"], p["books"], minute]
                if stat in SHAPES[league]:
                    close["shapes"][stat] = SHAPES[league][stat]
    if close["game"] or close["players"] or close["yes"]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(close, separators=(",", ":")), encoding="utf-8")


def tidy(out, now):
    """Takes away the games that started KEEP ago, and any file that can't be read."""
    for path in Path(out).glob("close/*/*.json"):
        try:
            old = utc(json.loads(path.read_text(encoding="utf-8"))["kickoff"]).timestamp() + KEEP <= now
        except Exception:                  # as in day.py
            old = True
        if old:
            path.unlink(missing_ok=True)
