"""Adds the result of every saved pick once its game is over, and totals the record the page shows.

    python -m picks.grade nfl [--publish]     needs the store: python -m sim.ingest.build --no-weather
    python -m picks.grade nba [--publish]

Results are only ever added. When a league corrects a stat, a new row with the same id follows the old one, and the last one counts.
"""
import argparse
import csv
import hashlib
import io
import json
import math
from datetime import timedelta

from matchups import track as matchups
from sim.priced import numbers
from sim.timeutil import iso, utc

from . import buckets
from . import save as picks

HOME = picks.HOME
WAIT = timedelta(hours=3)                                     # how long after the start a game can first be over
RECHECK = {"nfl": timedelta(days=8), "nba": timedelta(days=3)}   # how long to look for stat corrections
FIELDS = ["league", "season", "week", "game", "kickoff", "how", "as_of", "model", "trust", "id", "kind", "name", "team", "stat", "side", "line", "price", "sim", "win", "lose", "book", "projection", "p_play", "game_rank", "day_rank",
          "first_line", "first_side", "close", "moved", "actual", "result", "returned", "graded", "note"]
STATIC = ("result", "returned", "actual")                     # what a correction can change
FEWEST = 5                                                    # games needed before a range means anything


# ---- what happened

class Truth:
    """One finished game: score as (home, away), {(player, stat): value} for everyone who played, who played, and the first scorer's id.
    For the NBA `first` made the first basket, and `starters` are the ten who started.

    `first` is None when nobody scored a touchdown, and "unknown" until the source has it.
    """
    def __init__(self, home, away, stats, played, first="unknown", close=None, starters=()):
        self.home, self.away, self.stats, self.played, self.first, self.close, self.starters = home, away, stats, played, first, close or {}, starters


def nfl_truth(games):
    """{game: Truth} for the games whose score, stats and snap counts are all out."""
    import polars as pl
    from firsttd.labels import COLUMNS, first_touchdowns
    from sim.backtest.props import actuals
    from sim.ingest import nflverse
    from sim.ingest.store import Store
    store, c = Store(), pl.col
    seasons = sorted({g["season"] for g in games})
    want = [g["game"] for g in games]
    ready = set(want)
    for t in ("results", "snaps", "player_week"):
        ready &= set(store.table(t).filter(c("game_id").is_in(want))["game_id"])
    if not ready:
        return {}
    score = {g: (h, a) for g, h, a in store.table("results").filter(c("game_id").is_in(list(ready))).select("game_id", "home_score", "away_score").iter_rows()}
    stats, played = {g: {} for g in ready}, {g: set() for g in ready}
    for g, who, stat, value in actuals(store, seasons).filter(c("game_id").is_in(list(ready))).select("game_id", "gsis_id", "stat", "value").iter_rows():
        stats[g][who, stat] = value
        played[g].add(who)
    # No book has a line on targets, so the backtests leave them out, but the matchup lists rank them. Someone who played without one has 0.
    targets = {(g, who): n for g, who, n in store.table("player_week").filter(c("game_id").is_in(list(ready))).select("game_id", "gsis_id", "targets").iter_rows()}
    for g in ready:
        stats[g] |= {(who, "TGT"): targets.get((g, who)) or 0 for who in played[g]}
    plays = pl.concat([nflverse.read("pbp", s, COLUMNS) for s in seasons]).filter(c("game_id").is_in(list(ready)))
    first = {r["game_id"]: r["td_player_id"] for r in first_touchdowns(plays).iter_rows(named=True)}
    espn = {g["espn"]: g["game"] for g in games}
    close = {}
    seen = store.table("prop_lines").filter((c("kind") == "seen") & c("espn").is_in(list(espn)) & c("gsis_id").is_not_null()).sort("as_of")
    for e, who, stat, line in seen.select("espn", "gsis_id", "stat", "line").iter_rows():
        close.setdefault(espn[e], {})[f"prop|{who}|{stat}"] = line
    return {g: Truth(*score[g], stats[g], played[g], first.get(g, "unknown"), close.get(g)) for g in ready}


def nba_truth(games):
    from nba import record
    out = {}
    for g in games:
        try:
            done = record.finished(g["espn"])
            first, starters = record.opening(g["espn"]) if done else (None, ())
        except Exception as err:
            print(f"{g['game']}: result not read, will try again: {err}")
            continue
        if done:
            (home, away), real = done
            out[g["game"]] = Truth(home, away, {(str(p), s): v for p, x in real.items() for s, v in x.items()}, {str(p) for p in real}, str(first) if first else "unknown", starters={str(p) for p in starters})
    return out


# ---- grading

def settle(x, t):
    """(actual number, result) of one pick, or None while the result is unknown."""
    kind = x["kind"]
    if kind == "first_td":
        if x["player"] not in t.played:
            return None, "void"
        return None if t.first == "unknown" else (None, "won" if t.first == x["player"] else "lost")
    if kind == "first_basket":  # DraftKings refunds a player who doesn't start
        if x["player"] not in t.starters:
            return None, "void"
        return None if t.first == "unknown" else (None, "won" if t.first == x["player"] else "lost")
    if kind == "double_double":
        got = [t.stats.get((x["player"], s)) for s in ("PTS", "REB", "AST", "STL", "BLK")]
        if None in got:
            return None, "void"
        n = sum(v >= 10 for v in got)
        return n, "won" if n >= 2 else "lost"
    if kind == "prop":
        value = t.stats.get((x["player"], x["stat"]))
        if value is None:  # he didn't play, so the bet is off
            return None, "void"
        gap = value - x["line"]
    elif kind == "total":
        value = t.home + t.away
        gap = value - x["line"]
    else:  # a spread's line belongs to the picked team, and the winner is a spread of nothing
        value = t.home - t.away
        gap = (value if x["side"] == "home" else -value) + (x["line"] or 0)
    if x["side"] == "under":
        gap = -gap
    return value, "won" if gap > 0 else "lost" if gap < 0 else "push"


def returned(result, price):
    """What a bet of 1 returned on top of the stake. Blank without a price."""
    if not picks.is_price(price):
        return None
    return {"won": round(picks.payout(price), 4), "lost": -1.0}.get(result, 0.0)


def moved(x, close, as_of):
    """1 if the line went the way we leaned when we first published the bet, -1 if it went against us, 0 if it stayed.

    A higher line means the book came round to the over, and a home line further below zero that it came round to the home team. When the
    line stayed but the price moved by at least a point of chance, the price decides. Blank when there was only one look,
    or when the first one didn't record which side we leaned to.
    """
    when, line, _, a, b, side = x["first"]
    if when == as_of or side in (None, "yes"):
        return None
    up, change = side in ("over", "home"), 0
    if x["kind"] == "spread":
        change = line - (close if x["side"] == "home" else -close)
    elif line is not None:
        change = close - line
    if not change:
        was = picks.fair(a, b)
        now = x["book"] if x["side"] in ("over", "home") or x["book"] is None else 1 - x["book"]
        change = now - was if was is not None and now is not None and abs(now - was) >= .01 else 0
    return 0 if not change else 1 if (change > 0) == up else -1


def grade_game(g, t, day_ranks, at):
    out, m = [], g["model"]
    for x in picks.rows_of(g):
        done = settle(x, t)
        if done is None:
            continue
        actual, result = done
        close = t.close.get(x["id"], x["line"])
        out.append({"league": g["league"], "season": g["season"], "week": g["week"], "game": g["game"], "kickoff": g["kickoff"], "how": g["how"], "as_of": g["as_of"], "model": f"{m['code'] or ''}/{m['params'] or ''}", "trust": numbers(m["trust"] or {}, x["stat"])[1],
                    **{k: x[k] for k in ("id", "kind", "name", "team", "stat", "side", "line", "price", "sim", "win", "lose", "book", "p_play")}, "projection": x["model"] if x["kind"] == "first_td" else x["mean"], "game_rank": x["rank"], "day_rank": day_ranks.get((g["game"], x["id"])),
                    "first_line": x["first"][1], "first_side": x["first"][5], "close": close, "moved": None if result == "void" else moved(x, close, g["as_of"]), "actual": actual, "result": result, "returned": returned(result, x["price"]), "graded": iso(at), "note": None})
    return out


# ---- files

def text(v):
    return "" if v is None else repr(v) if isinstance(v, float) and v != int(v) else str(int(v)) if isinstance(v, float) else str(v)


def read_results(home, league):
    """{(game, id): the last row for each pick}, with every value as text."""
    out = {}
    for f in sorted((home / league / "results").glob("*.csv")):
        with f.open(encoding="utf-8", newline="") as s:
            for row in csv.DictReader(s):
                out[row["game"], row["id"]] = row
    return out


def append(path, rows):
    buffer = io.StringIO()
    w = csv.DictWriter(buffer, FIELDS, lineterminator="\n")
    if not path.exists():
        w.writeheader()
    w.writerows({k: text(v) for k, v in x.items()} for x in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write(buffer.getvalue())


def games(home, league):
    """{game: (its file, its picks)}. A pick file saved after kickoff that doesn't say so is refused."""
    out = {}
    for f in sorted((home / league).glob("*-wk*/*.json")):
        g = picks.load(f)
        if utc(g["as_of"]) >= utc(g["kickoff"]) or g["how"] == "live" and utc(g["saved"]) >= utc(g["kickoff"]):
            raise ValueError(f"{f.name}: saved after kickoff")
        out[g["game"]] = f, g
    return out


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def check_locks(home, league, files):
    """{game: fingerprint} of every graded game. Stops if a pick file changed since it was graded."""
    f = home / league / "locks.jsonl"
    locks = {x["game"]: x["sha"] for x in map(json.loads, f.read_text().splitlines())} if f.exists() else {}
    if changed := [g for g, sha in locks.items() if g not in files or fingerprint(files[g][0]) != sha]:
        raise ValueError(f"picks changed after they were graded: {', '.join(changed)}")
    return locks


def due(files, done, league, at):
    """Games that may have something new: not graded yet, or recent enough for stat corrections."""
    graded = {g for g, _ in done}
    return [g for _, g in files.values() if utc(g["kickoff"]) + WAIT < at and (g["game"] not in graded or utc(g["kickoff"]) + RECHECK[league] > at)]


def update(league, truth, at, home=HOME):
    """Adds results for the games in `truth` and rewrites record.json. Returns the games graded for the first time."""
    files, done = games(home, league), read_results(home, league)
    locks, new = check_locks(home, league, files), []
    ranks = {(x["game"], x["id"]): x["rank"] for f in (home / league / "days").glob("*.json") for x in picks.load(f)["rows"]}
    for name, t in sorted(truth.items()):
        path, g = files[name]
        rows = []
        for x in grade_game(g, t, ranks, at):
            old = done.get((name, x["id"]))
            if old is None:
                rows.append(x)
            elif any(old[k] != text(x[k]) for k in STATIC):
                rows.append({**x, "note": "correction"})
        if rows:
            append(home / league / "results" / f"{path.parent.name}.csv", rows)
        if name not in locks:
            new.append(name)
            with (home / league / "locks.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"game": name, "sha": fingerprint(path), "graded": iso(at)}) + "\n")
    done = read_results(home, league)
    if done:
        (home / league / "record.json").write_text(json.dumps(record(league, done.values(), at), separators=(",", ":")), encoding="utf-8")
        try:          # only the page reads it, so trouble there must not hold back results
            buckets.write(home, league, "live", buckets.live(league, done.values(), at))
        except Exception as err:
            print(f"::warning::{league} results by edge not written: {type(err).__name__} {err}")
        try:
            (home / league / "tape.json").write_text(json.dumps(tape(league, done.values(), at), separators=(",", ":")), encoding="utf-8")
        except Exception as err:
            print(f"::warning::{league} season tape not written: {type(err).__name__} {err}")
    print(f"picks: {len(new)} {league} games graded for the first time, {len(done)} picks in all")
    return new


# ---- the record

def spread_of(values, clusters):
    """(mean, 95% range) of a list. Bets on one game win and lose together, so each game counts as one piece of evidence. No range under five games."""
    n, m = len(values), sum(values) / len(values)
    by = {}
    for v, k in zip(values, clusters):
        by[k] = by.get(k, 0) + v - m
    if len(by) < FEWEST:
        return m, None
    error = 1.96 * math.sqrt(len(by) / (len(by) - 1) * sum(v * v for v in by.values())) / n
    return m, [round(m - error, 4), round(m + error, 4)]


def tally(rows):
    """How a set of graded picks did."""
    num = lambda x, k: float(x[k]) if x[k] != "" else None
    count = lambda v: sum(x["result"] == v for x in rows)
    decided = [x for x in rows if x["result"] in ("won", "lost")]
    out = {"n": len(rows) - count("void"), "games": len({x["game"] for x in rows}), "record": [count("won"), count("lost"), count("push")], "void": count("void")}
    if decided:
        rate, luck = spread_of([float(x["result"] == "won") for x in decided], [x["game"] for x in decided])
        chance = lambda x: num(x, "win") / (num(x, "win") + num(x, "lose"))
        out |= {"rate": round(rate, 4), "range": luck, "expected": round(sum(map(chance, decided)) / len(decided), 4), "brier": round(sum((chance(x) - (x["result"] == "won")) ** 2 for x in decided) / len(decided), 4)}
        both = [x for x in decided if x["book"] != ""]
        if both:
            ours, theirs = ([(p(x) - (x["result"] == "won")) ** 2 for x in both] for p in (chance, lambda x: num(x, "book")))
            gap, luck = spread_of([a - b for a, b in zip(ours, theirs)], [x["game"] for x in both])
            out["book"] = {"n": len(both), "ours": round(sum(ours) / len(both), 4), "theirs": round(sum(theirs) / len(both), 4), "gap": round(gap, 4), "range": luck}
    priced = [x for x in rows if x["returned"] != "" and x["result"] != "void"]
    if priced:
        got, luck = spread_of([num(x, "returned") for x in priced], [x["game"] for x in priced])
        out["money"] = {"n": len(priced), "got": round(got, 4), "range": luck}
    looks = [x["moved"] for x in rows if x["moved"] != ""]
    if looks:
        out["moves"] = {"n": len(looks), "toward": looks.count("1"), "away": looks.count("-1")}
    return out


def first_td(rows):
    """The first touchdown chances against who scored, next to the first touchdown model where both have one."""
    d = [x for x in rows if x["result"] in ("won", "lost")]
    if not d:
        return None
    both = [x for x in d if x["projection"] != ""]
    score = lambda l, k: round(sum((float(x[k]) - (x["result"] == "won")) ** 2 for x in l) / len(l), 5) if l else None
    return {"n": len(d), "games": len({x["game"] for x in d}), "won": sum(x["result"] == "won" for x in d), "expected": round(sum(float(x["sim"]) for x in d), 2), "both": len(both), "sim": score(both, "sim"), "model": score(both, "projection")}


def yes_bets(rows):
    """How often a yes bet such as a double-double came in, against what we expected, and what betting every priced one returned."""
    d = [x for x in rows if x["result"] in ("won", "lost")]
    if not d:
        return None
    priced = [float(x["returned"]) for x in d if x["returned"] != ""]
    return {"n": len(d), "games": len({x["game"] for x in d}), "won": sum(x["result"] == "won" for x in d), "expected": round(sum(float(x["win"]) for x in d), 2), "priced": len(priced), "got": round(sum(priced) / len(priced), 4) if priced else None}


def record(league, rows, at):
    """What the Track record page shows. Only picks saved live count; rebuilt and replayed ones stay in the table alone."""
    rows = [x for x in rows if x["how"] == "live"]
    props, bets = [x for x in rows if x["kind"] == "prop"], [x for x in rows if x["kind"] in ("spread", "total", "winner")]
    groups = {"day": [x for x in props if x["day_rank"] != ""], "game": [x for x in props if x["game_rank"] != ""], "props": props, "games": bets}
    parts = lambda l, k: {v: tally([x for x in l if x[k] == v]) for v in sorted({x[k] for x in l})}
    days = sorted(x["kickoff"] for x in rows)
    return {"schema": 1, "league": league, "updated": iso(at), "from": days[0] if days else None, "to": days[-1] if days else None, "games": len({x["game"] for x in rows}),
            "groups": {k: {"all": tally(l), "stats": parts(l, "kind" if k == "games" else "stat"), "sides": parts([x for x in l if x["side"] in ("over", "under")], "side")} for k, l in groups.items() if l},
            "first_td": first_td([x for x in rows if x["kind"] == "first_td"]),
            **({k: yes_bets([x for x in rows if x["kind"] == k]) for k in ("first_basket", "double_double")} if league == "nba" else {})}


TAPE = ("day", "rank", "name", "team", "stat", "side", "line", "price", "actual", "result", "returned")


def tape(league, rows, at):
    """Every graded daily top 10 pick in the order it was played, for the Record page's season tape (tape-page.js).
    Live picks only, voids left out. `returned` and `price` are null for a pick saved without a price."""
    number = lambda v: None if v == "" else float(v)
    live = [{**x, "day": picks.day_of(x["kickoff"])} for x in rows if x["how"] == "live" and x["kind"] == "prop" and x["day_rank"] != "" and x["result"] != "void"]
    live.sort(key=lambda x: (x["day"], x["kickoff"], int(x["day_rank"])))
    return {"schema": 1, "league": league, "updated": iso(at), "columns": list(TAPE),
            "picks": [[x["day"], int(x["day_rank"]), x["name"], x["team"], x["stat"], x["side"], number(x["line"]), number(x["price"]), number(x["actual"]), x["result"], number(x["returned"])] for x in live]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league", choices=list(picks.SITES))
    ap.add_argument("--publish", action="store_true", help="commit the results to main and push")
    a = ap.parse_args()
    at = picks.now()
    if a.publish:
        from sim.live import only_in_actions, publish, sync
        only_in_actions()
        sync()
    wanted = due(games(HOME, a.league), read_results(HOME, a.league), a.league, at)
    truth = (nfl_truth if a.league == "nfl" else nba_truth)(wanted) if wanted else {}
    print(f"picks: {len(wanted)} {a.league} games to look at, {len(truth)} with results")
    if truth:
        def change():
            update(a.league, truth, at)
            matchups.publish(a.league, truth, at)
        publish(f"Grade saved picks for {len(truth)} {a.league.upper()} game{'s' if len(truth) != 1 else ''}", change, (f"data/picks/{a.league}", "data/matchups")) if a.publish else change()


if __name__ == "__main__":
    main()
