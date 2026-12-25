"""Would the edges between the simulator and the odds have paid? Replays past games against one book's closing prices.

    python -m nba.edges prices                 # closing prices from ESPN, kept in nba/cache/raw/prices_<season>.json
    python -m nba.edges replay --every 2       # simulates the games, aimed at that same book's line; stops and resumes
    python -m nba.edges grade [--out data/sim-nba/edges.json]

The rules and the saved file are the NFL's (sim.backtest.edges): the file covers every bet the simulator gave an average gain.
The engine was tuned on 2023-24 to 2025-26, but only on the shape of games, never on what bets returned.
"""
import argparse
import json
import pickle
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context

import numpy as np
import polars as pl

from sim.backtest.edges import BETS, sides, summary

from . import features, ingest, players
from .project import simulate
from .record import FAVORITE

SEASONS = range(2024, 2028)
BOOKS = ("DraftKings", "ESPN BET", "Caesars Sportsbook (New Jersey)", "MGM")  # the first one with every closing price is used
SIMS, TRIALS, BATCH = 3000, (250, 250, 2000), 12
FOLDER = ingest.RAW.parent / "edges"


def closing(items):
    """{line and six American prices} of the first book on the list that has them all, or None."""
    by = {x["provider"]["name"]: x for x in items}
    for book in BOOKS:
        x = by.get(book) or {}
        home, away, both = ((x.get(k) or {}).get("close") or {} if k else x.get("close") or {} for k in ("homeTeamOdds", "awayTeamOdds", None))
        price = lambda d, k: (lambda t: 100. if str(t).upper() == "EVEN" else ingest.number({"american": t}))((d.get(k) or {}).get("american"))
        out = {"spread": ingest.number(home.get("pointSpread")), "total_line": ingest.number(both.get("total")),
               "home_spread_odds": price(home, "spread"), "away_spread_odds": price(away, "spread"), "home_moneyline": price(home, "moneyLine"), "away_moneyline": price(away, "moneyLine"),
               "over_odds": price(both, "over"), "under_odds": price(both, "under")}
        costs = [v for k, v in out.items() if k not in ("spread", "total_line")]
        # A pair of prices always adds up to a little over 100%. Anything else is a price in the wrong field.
        fair = lambda a, b: 1 <= sum(-v / (100 - v) if v < 0 else 100 / (100 + v) for v in (a, b)) <= 1.12
        if None not in out.values() and abs(out["spread"]) <= 30 and 170 <= out["total_line"] <= 290 and min(abs(v) for v in costs) >= 100 and all(fair(*costs[i:i + 2]) for i in (0, 2, 4)):
            return out | {"book": book}
    return None


def prices(season, workers=8):
    file = ingest.RAW / f"prices_{season}.json"
    have = json.loads(file.read_text()) if file.exists() else {}
    todo = [str(g) for g in ingest.games(season).filter("done")["game_id"] if str(g) not in have]

    def one(game):
        try:
            return game, closing(json.loads(ingest.get(ingest.ODDS.format(game), timeout=20)).get("items", []))
        except OSError:
            return game, "failed"

    with ThreadPoolExecutor(workers) as ex:
        have |= {g: v for g, v in ex.map(one, todo) if v != "failed"}
    file.write_text(json.dumps(have))
    return have


def one(job):
    file, games, p, seed = job
    sim, _ = simulate(games, p, seed, SIMS, trials=TRIALS)
    file.write_bytes(pickle.dumps([(g["game_id"], g["season"], sim.score[i * SIMS:(i + 1) * SIMS].astype(np.int16)) for i, (g, _, _) in enumerate(games)]))


def replay(every, minutes):
    FOLDER.mkdir(parents=True, exist_ok=True)
    p, jobs, stop = players.params(), [], time.time() + 60 * minutes
    for season in SEASONS:
        known = {k: v for k, v in prices(season).items() if v}
        games = [x for x in features.walk(range(max(2023, season - 2), season + 1), season) if str(x[0]["game_id"]) in known][::every]
        # Aimed at the same book's line as the prices, as on the site.
        games = [(g | {"spread": known[str(g["game_id"])]["spread"], "total": known[str(g["game_id"])]["total_line"], "season": season}, s, c) for g, s, c in games]
        jobs += [(FOLDER / f"{season}_{every}_{i}.pkl", games[i:i + BATCH], p, season * 1000 + i) for i in range(0, len(games), BATCH)]
    todo = [j for j in jobs if not j[0].exists()]
    with ProcessPoolExecutor(4, mp_context=get_context("spawn")) as ex:
        for i in range(0, len(todo), 8):
            if time.time() > stop:
                break
            list(ex.map(one, todo[i:i + 8]))
    print(sum(j[0].exists() for j in jobs), "of", len(jobs), "batches done")


def grade(out):
    known = {k: v | {"season": s} for s in SEASONS for k, v in prices(s).items() if v}
    real = {g: (h, a) for s in SEASONS for g, h, a in ingest.games(s).filter("done").select("game_id", "home_score", "away_score").iter_rows()}
    rows, games = [], 0
    for file in sorted(FOLDER.glob("*.pkl")):
        for game, season, score in pickle.loads(file.read_bytes()):
            games += 1
            line = known[str(game)] | {"spread_line": -known[str(game)]["spread"]}
            rows += [{"game_id": game, "season": season, "book_name": line["book"], **s} for s in sides(score[:, 0], score[:, 1], *real[game], line)]
    d = pl.DataFrame(rows)
    print(games, "games;", d.unique("game_id")["book_name"].value_counts().rows())
    for label, rule in {"named on site": pl.col("said") > pl.col("luck"), "any gain": pl.col("said") > 0, "gain over 5%": pl.col("said") > .05, "every bet": pl.lit(True)}.items():
        for name, part in [("all", pl.lit(True)), ("2026-27", pl.col("season") == 2027)]:
            for market in BETS:
                print(f"{label:14} {name:8} {market:7}", summary(d.filter(rule & part & (pl.col("market") == market))))
    for lo, hi in ((0, .5), (.5, 1)):
        w = d.filter(pl.col("market") == "win", pl.col("book").is_between(lo, hi))
        print("to win, book %.1f to %.1f: sim %.4f book %.4f real %.4f" % (lo, hi, w["sim"].mean(), w["book"].mean(), (w["got"] > 0).mean()))
    if out:
        chosen = d.filter(pl.col("said") > 0)
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "league": "nba", "from": SEASONS[0] - 1, "to": SEASONS[-1] - 1, "games": games, "sims": SIMS, "markets": {m: summary(chosen.filter(pl.col("market") == m)) for m in BETS},
                       "groups": {"all": summary(chosen), "favorites": summary(chosen.filter(pl.col("market") == "win", pl.col("book") >= FAVORITE))}}, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("prices", "replay", "grade"))
    ap.add_argument("--every", type=int, default=2)
    ap.add_argument("--minutes", type=float, default=1e6)
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.step == "prices":
        for s in SEASONS:
            found = prices(s)
            print(s, len(found), "games,", sum(v is not None for v in found.values()), "with every closing price", flush=True)
    elif a.step == "replay":
        replay(a.every, a.minutes)
    else:
        grade(a.out)
