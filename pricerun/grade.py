"""Grades the price-only run next to the simulator on the same props. Results come from the saved picks, data/picks/<league>/results.

For every prop with a result this writes one row to <league>/graded.csv and the totals to <league>/record.json. The three chances are all for
over at the simulator's own line, with pushes left out:

    sim     the simulator's own
    pulled  the simulator's after its pull toward the book's line, the one the site shows
    price   the price-only run's, from prices read around that same simulator run (`after` minutes later, below zero when earlier)

Lower Brier scores are better, and 0.25 is a coin flip. Every range treats a game as one piece of evidence.

It also grades each game's log of flagged prices, by the rules in FLAGS.md, into <league>/flagged.csv and record.json's "flagged".
"""
import csv
import json
import math
from pathlib import Path

from oddsdb.probability import expected_value
from sim.timeutil import utc

from . import combine

LATER = 3600      # prices read longer than this after the simulator ran knew too much more for a fair comparison
EARLIER = 1800    # the NBA's last run is minutes before the tip, often with no newer prices. These count if they aren't older than this

FIELDS = ["season", "week", "game", "player", "name", "stat", "line", "actual", "over", "sim", "pulled", "price", "price_line", "price_over", "books", "apart", "after"]
FLAGS = ["season", "week", "game", "player", "name", "stat", "book", "side", "line", "chance", "gain", "moved", "actual", "won"]


# FLAGS.md: fixed on 2026-12-27, before any logged flag had a result. Change none of these after seeing results.
BETS = ["season", "week", "game", "player", "name", "stat", "book", "side", "line", "chance", "gain", "moved", "at", "close", "value", "actual", "won", "profit"]
US_BOOKS = ("draftkings", "fanduel", "betmgm", "caesars", "fanatics", "betrivers", "hardrock")
CLOSING = 3600     # the closing run's prices were read no more than this before kickoff
AFTER = 900        # and at least this long after the flag
ENOUGH = {"bets": 300, "games": 50}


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


def push_chance(line, over, shape):
    """The chance of exactly the line, or None when a whole-number line can't be told without a shape."""
    if line != math.floor(line):
        return 0.0
    return combine.split(combine.solve(line, over, shape), shape, line)[1] if shape else None


def odds_paid(chance, gain, push):
    """What a winning dollar paid, worked back from the flag, so that no price is ever kept."""
    return (gain + (1 - chance) * (1 - push)) / (chance * (1 - push))


def bets(page, found):
    """Rows for BETS: one finished game's logged flags. `value` is the expected profit at the closing fair chance, `profit` what happened."""
    out, last, kickoff = [], page.get("last"), utc(page["kickoff"])
    closing = {(x[0], x[2]): x for x in last["rows"]} if last and (kickoff - utc(last["at"])).total_seconds() <= CLOSING else {}
    for player, name, stat, book, side, line, chance, gain, moved, at in page.get("flagged", []):
        t = found.get((page["game"], f"prop|{player}|{stat}"))
        if not t or t["result"] not in ("won", "lost", "push") or not t["actual"]:
            continue
        shape = combine.SHAPES[page["league"]].get(stat)
        push = push_chance(line, chance if side == "over" else 1 - chance, shape)
        if push is None:
            continue
        paid = odds_paid(chance, gain, push)
        price = round(100 * paid) if paid >= 1 else -round(100 / paid)
        close = value = None
        x = closing.get((player, stat))
        if x and (utc(last["at"]) - utc(at)).total_seconds() >= AFTER:
            over = combine.chance(x, line, page["league"])
            there = over is not None and push_chance(line, over, shape)
            if over is not None and there is not None:
                close = over if side == "over" else 1 - over
                value = expected_value(price, close * (1 - there), there)
        actual = float(t["actual"])
        won = settle(actual, line, side == "over")
        profit = 0.0 if won is None else paid if won else -1.0
        out.append([page["season"], page["week"], page["game"], player, name, stat, book, side, line, chance, gain, int(moved), at,
                    None if close is None else round(close, 4), None if value is None else round(value, 4), actual, won, round(profit, 4)])
    return out


def judged(rows):
    """The totals of one group of flagged bets, and whether it has passed."""
    d = [dict(zip(BETS, r)) for r in rows]
    closed, settled = [r for r in d if r["value"] is not None], [r for r in d if r["won"] is not None]

    def mean(key, of):
        if not of:
            return None
        m, se = spread([r[key] for r in of], [r["game"] for r in of])
        return [round(m, 4), None if se is None else round(se, 4)]
    value = mean("value", closed)
    games = len({r["game"] for r in closed})
    enough = len(closed) >= ENOUGH["bets"] and games >= ENOUGH["games"]
    return {"bets": len(d), "games": len({r["game"] for r in d}), "closed": len(closed), "value": value, "profit": mean("profit", d),
            "won": round(sum(r["won"] for r in settled) / len(settled), 4) if settled else None,
            "expected": round(sum(r["chance"] for r in settled) / len(settled), 4) if settled else None,
            "verdict": "too early" if not enough else "passes" if value[1] is not None and value[0] - 2 * value[1] > 0 else "fails"}


def flagged(rows):
    """The fixed groups of FLAGS.md. `main` is the one that counts."""
    d = [(r, dict(zip(BETS, r))) for r in rows]
    groups = {"main": lambda x: not x["moved"] and x["book"] in US_BOOKS, "all": lambda x: True,
              "same_line": lambda x: not x["moved"], "moved": lambda x: bool(x["moved"])}
    return {name: judged([r for r, x in d if keep(x)]) for name, keep in groups.items()}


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
    found, rows, flags, logged = {}, [], [], []
    for key, row in results(Path(picks) / league / "results").items():
        found.setdefault(key[0], {})[key] = row
    for path in sorted((Path(out) / league).glob("*-wk*/*.json")):
        page = json.loads(path.read_text(encoding="utf-8"))
        a, b = match(page, found.get(page["game"], {}))
        rows, flags, logged = rows + a, flags + b, logged + bets(page, found.get(page["game"], {}))
    if not rows and not flags and not logged:
        return 0
    folder = Path(out) / league
    table(folder / "graded.csv", FIELDS, rows)
    table(folder / "graded_flags.csv", FLAGS, flags)
    table(folder / "flagged.csv", BETS, logged)
    (folder / "record.json").write_text(json.dumps(record(rows, flags) | {"flagged": flagged(logged)}, indent=1) + "\n", encoding="utf-8")
    return len(rows)
