"""Grades the price-only run next to the simulator on the same props. Results come from the saved picks, data/picks/<league>/results.

For every prop with a result this writes one row to <league>/graded.csv and the totals to <league>/record.json. The three chances are all for
over at the simulator's own line, with pushes left out:

    sim     the simulator's own
    pulled  the simulator's after its pull toward the book's line, the one the site shows
    price   the price-only run's, from prices read around that same simulator run (`after` minutes later, below zero when earlier)

Lower Brier scores are better, and 0.25 is a coin flip. Every range treats a game as one piece of evidence.
"""
import csv
import json
import math
from pathlib import Path

from sim.timeutil import utc

from . import combine

LATER = 3600      # prices read longer than this after the simulator ran knew too much more for a fair comparison
EARLIER = 1800    # the NBA's last run is minutes before the tip, often with no newer prices. These count if they aren't older than this

FIELDS = ["season", "week", "game", "player", "name", "stat", "line", "actual", "over", "sim", "pulled", "price", "price_line", "price_over", "books", "apart", "after"]
FLAGS = ["season", "week", "game", "player", "name", "stat", "book", "side", "line", "chance", "gain", "moved", "actual", "won"]


def results(folder):
    """{(game, id): row}. The last row counts, because corrections are added below."""
    out = {}
    for path in sorted(Path(folder).glob("*.csv")):
        with path.open(encoding="utf-8", newline="") as f:
            out.update({(r["game"], r["id"]): r for r in csv.DictReader(f)})
    return out


def settle(actual, line, over):
    """1 when the bet won, 0 when it lost, None for a push."""
    return None if actual == line else int((actual > line) == over)


def gap(run, as_of):
    """Seconds from the simulator's run to these prices."""
    return (utc(run["at"]) - utc(as_of)).total_seconds()


def nearest(page, as_of):
    """The run to compare with the simulator's last one: the first on newer prices, or else the latest before kickoff. None if neither is close."""
    first, last = page.get("paired"), page.get("last")
    run = first if first and first["sim_at"] == as_of else last
    return run if run and -EARLIER <= gap(run, as_of) <= LATER else None


def match(page, found):
    """(rows for FIELDS, rows for FLAGS) of one finished game."""
    rows, flags = [], []
    as_of = max((t["as_of"] for (g, _), t in found.items() if g == page["game"]), default=None)      # the simulator's last run
    run = as_of and nearest(page, as_of)
    if not run:
        return rows, flags
    head, after = [page["season"], page["week"], page["game"]], round(gap(run, as_of) / 60, 1)
    for x in run["rows"]:
        r = dict(zip(page["columns"], x))
        t = found.get((page["game"], f"prop|{r['player']}|{r['stat']}"))
        if not t or t["as_of"] != as_of or t["result"] not in ("won", "lost", "push") or not t["actual"]:
            continue
        actual, line = float(t["actual"]), float(t["line"])
        hit = settle(actual, line, True)
        price = combine.chance(x, line, page["league"])
        if hit is not None and price is not None:
            sim, pulled = float(t["sim"]), float(t["win"]) / (float(t["win"]) + float(t["lose"]))
            if t["side"] == "under":
                sim, pulled = 1 - sim, 1 - pulled
            rows.append([*head, r["player"], r["name"], r["stat"], line, actual, hit, round(sim, 4), round(pulled, 4), round(price, 4), r["line"], r["over"], r["books"], r["apart"], after])
        for book, side, at, chance, gain, moved in r["flags"]:
            won = settle(actual, at, side == "over")
            if won is not None:
                flags.append([*head, r["player"], r["name"], r["stat"], book, side, at, chance, gain, int(moved), actual, won])
    return rows, flags


def spread(values, games):
    """Average, and its standard error with a game as one piece of evidence."""
    n, mean, total = len(values), sum(values) / len(values), {}
    for v, g in zip(values, games):
        total[g] = total.get(g, 0) + v - mean
    k = len(total)
    return mean, math.sqrt(sum(v * v for v in total.values()) * k / (k - 1)) / n if k > 1 else None


def tally(rows):
    d = [dict(zip(FIELDS, r)) for r in rows]
    games = [r["game"] for r in d]
    miss = {k: [(r[k] - r["over"]) ** 2 for r in d] for k in ("sim", "pulled", "price")}
    out = {"props": len(d), "games": len(set(games)), "brier": {k: round(sum(v) / len(v), 5) for k, v in miss.items()}, "better_by": {}}
    for k in ("sim", "pulled"):
        gap, se = spread([a - b for a, b in zip(miss[k], miss["price"])], games)      # above 0 when the prices were better
        out["better_by"][k] = [round(gap, 5), None if se is None else round(se, 5)]
    return out


def record(rows, flags):
    out = {"all": tally(rows) if rows else None, "stats": {s: tally([r for r in rows if r[5] == s]) for s in sorted({r[5] for r in rows})}, "flags": {}}
    for name, moved in (("same_line", 0), ("moved", 1)):
        f = [dict(zip(FLAGS, r)) for r in flags if r[11] == moved]
        if f:
            hit, se = spread([x["won"] for x in f], [x["game"] for x in f])
            out["flags"][name] = {"n": len(f), "won": round(hit, 4), "error": None if se is None else round(se, 4), "expected": round(sum(x["chance"] for x in f) / len(f), 4)}
    return out


def table(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(fields)
        w.writerows(rows)


def update(league, picks, out):
    """Grades every saved game with results and rewrites the tables. Returns how many props have a grade."""
    found, rows, flags = {}, [], []
    for key, row in results(Path(picks) / league / "results").items():
        found.setdefault(key[0], {})[key] = row
    for path in sorted((Path(out) / league).glob("*-wk*/*.json")):
        page = json.loads(path.read_text(encoding="utf-8"))
        a, b = match(page, found.get(page["game"], {}))
        rows, flags = rows + a, flags + b
    if not rows and not flags:
        return 0
    folder = Path(out) / league
    table(folder / "graded.csv", FIELDS, rows)
    table(folder / "graded_flags.csv", FLAGS, flags)
    (folder / "record.json").write_text(json.dumps(record(rows, flags), indent=1) + "\n", encoding="utf-8")
    return len(rows)
