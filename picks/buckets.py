"""Results by edge, for the Track record page: one small file of bets for each source, so the page can sort and filter them itself.

    python -m picks.buckets nfl-props                              the season's NFL prop replay (data/sim/backtest)
    python -m picks.buckets nfl-games SCORES.parquet ...           NFL spreads, totals and winners at closing prices
    python -m picks.buckets nba-props REPLAY.parquet BOOK.parquet  the NBA prop replay at the last listed prices
    python -m picks.buckets nba-games FOLDER                       NBA spreads, totals and winners, from nba/edges.py

`picks/grade.py` writes edges/live.json with each grading. The replays are made by hand. README.md, "Results by edge", has the format and what each one can and can't say.
"""
import argparse
import json
import pickle
from pathlib import Path

from sim.timeutil import iso, utc

from . import save as picks

LIVE = "2026-12-25T17:00:00Z"        # the first saved pick. Replays stop before it, so no game is in both
TUNED = {"nfl": ["2021-09-01", "2024-02-28"], "nba": ["2025-10-01", "2026-06-30"]}      # games the simulators' settings were chosen on, which flatters a replay of them
MARKETS = {"win": "winner"}          # names in the backtests that differ from ours


def pack(league, source, bets, priced=True, **more):
    """bets: dicts of game, day, stat, second (whether the pick is the under or the away side), edge, won (None for a push), returned and price (American odds of the pick, or None)."""
    bets = sorted(bets, key=lambda x: (x["day"], x["game"], x["stat"]))
    games, stats = {}, {}
    rows = [[games.setdefault((x["game"], x["day"]), len(games)), stats.setdefault(x["stat"], len(stats)), int(x["second"]), round(100 * x["edge"], 2), None if x["won"] is None else int(x["won"]),
             None if x["returned"] is None else round(x["returned"], 3), None if x["price"] is None else int(x["price"])] for x in bets]
    return {"schema": 1, "league": league, "source": source, "priced": priced, "from": bets[0]["day"] if bets else None, "to": bets[-1]["day"] if bets else None, **({} if source == "live" else {"tuned": TUNED[league]}), **more,
            "games": [[day, game] for game, day in games], "stats": list(stats), "columns": ["game", "stat", "second", "edge", "won", "returned", "price"], "bets": rows}


def write(home, league, name, page):
    path = home / league / "edges" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(page, separators=(",", ":")) + "\n", encoding="utf-8")


def live(league, rows, at):
    """The graded picks that were saved before the start, voids left out. rows: the last row for each pick from results/*.csv."""
    bets, bare = [], 0
    for x in rows:
        if x["how"] != "live" or x["kind"] not in ("prop", "spread", "total", "winner") or x["result"] == "void":
            continue
        if x["price"] == "":
            bare += 1
            continue
        bets.append({"game": x["game"], "day": picks.day_of(x["kickoff"]), "stat": x["stat"] or x["kind"], "second": x["side"] in ("under", "away"), "edge": float(x["sim"]) - picks.implied(float(x["price"])),
                     "won": None if x["result"] == "push" else x["result"] == "won", "returned": float(x["returned"]), "price": float(x["price"])})
    return pack(league, "live", bets, updated=iso(at), unpriced=bare)


# ---- replays

def american(text):
    return 100 if str(text).upper() == "EVEN" else int(text)


def side_of(sim, book):
    """Whether the pick is the second side: the one the simulator likes more than the book does, as for a saved pick."""
    return sim <= book


def nfl_props(file=picks.ROOT / "data/sim/backtest/props-2026.parquet"):
    """No past prices, so the edge is only the distance from even, and there is no return. Props whose price the book moves are left out."""
    import polars as pl

    from sim.priced import PRICED
    bets = []
    for x in pl.read_parquet(file).filter(~pl.col("stat").is_in(PRICED) & pl.col("p_raw").is_not_null() & (pl.col("kickoff") < utc(LIVE))).iter_rows(named=True):
        under, gap = side_of(x["p_raw"], .5), x["value"] - x["last"]
        bets.append({"game": x["game_id"], "day": picks.day_of(iso(x["kickoff"])), "stat": x["stat"], "second": under, "edge": abs(x["p_raw"] - .5), "won": None if gap == 0 else (gap < 0) == under, "returned": None, "price": None})
    return pack("nfl", "replay", bets, priced=False)


def nba_props(replay, book):
    """replay: `probs`, the chance of each count. book: the last listed line, the book's fair chance of the over and the prices of the over (`p1`) and the under (`p2`), as text."""
    import polars as pl
    c, bets = pl.col, []
    lines = pl.read_parquet(book).filter(c("bad") == 0).select("game_id", "player", "stat", "line", "book", c("p1").alias("over"), c("p2").alias("under"))
    for x in pl.read_parquet(replay).filter(c("tip") < utc(LIVE)).join(lines, on=["game_id", "player", "stat"]).iter_rows(named=True):
        over, under = sum(p for k, p in enumerate(x["probs"]) if k > x["line"]), sum(p for k, p in enumerate(x["probs"]) if k < x["line"])
        sim = over / (over + under)
        second, gap = side_of(sim, x["book"]), x["actual"] - x["line"]
        if second:
            sim, x["book"], gap = 1 - sim, 1 - x["book"], -gap
        price = american(x["under" if second else "over"])
        bets.append({"game": f"nba-{x['game_id']}", "day": picks.day_of(iso(x["tip"])), "stat": x["stat"], "second": second, "edge": sim - picks.implied(price), "won": None if gap == 0 else gap > 0, "returned": 0. if gap == 0 else picks.payout(price) if gap > 0 else -1., "price": price})
    return pack("nba", "replay", bets)


def markets(league, rows, days):
    """One bet a game and market from `sides` in sim/backtest/edges.py, which gives both sides."""
    bets = []
    for x in rows:
        if x["sim"] <= x["book"]:          # the other side is the pick
            continue
        bets.append({"game": x["game"], "day": days[x["game"]], "stat": MARKETS.get(x["market"], x["market"]), "second": x["side"] == 1, "edge": x["sim"] - picks.implied(x["price"]), "won": None if x["got"] == 0 else x["got"] > 0, "returned": x["got"], "price": x["price"]})
    return pack(league, "replay", bets)


def nfl_games(files):
    import polars as pl

    from sim.backtest.edges import replay
    from sim.ingest.store import Store
    store, c = Store(), pl.col
    scores = pl.concat([pl.read_parquet(f).select("game_id", "season", "as_of", "home", "away") for f in files]).unique("game_id").sort("game_id")
    starts = dict(store.table("schedule").select("game_id", "kickoff").drop_nulls().iter_rows())
    d, _ = replay(scores.filter(c("game_id").is_in([g for g, k in starts.items() if k < utc(LIVE)])), pl.read_parquet("sim/cache/raw/games.parquet"), store)
    return markets("nfl", d.rename({"game_id": "game"}).to_dicts(), {g: picks.day_of(iso(k)) for g, k in starts.items()})


def nba_games(folder):
    from nba import ingest
    from nba.edges import SEASONS, prices, sides
    rows, days = [], {}
    known = {k: v for s in SEASONS for k, v in prices(s).items() if v}
    real = {g: (h, a, t) for s in SEASONS for g, h, a, t in ingest.games(s).filter("done").select("game_id", "home_score", "away_score", "tip").iter_rows()}
    for file in sorted(Path(folder).glob("*.pkl")):
        for game, _, score in pickle.loads(file.read_bytes()):
            home, away, tip = real[game]
            if tip < utc(LIVE):
                days[f"nba-{game}"] = picks.day_of(iso(tip))
                rows += [{"game": f"nba-{game}", **s} for s in sides(score[:, 0], score[:, 1], home, away, known[str(game)] | {"spread_line": -known[str(game)]["spread"]})]
    return markets("nba", rows, days)


def main():
    ap = argparse.ArgumentParser(prog="python -m picks.buckets", description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=("nfl-props", "nfl-games", "nba-props", "nba-games"))
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    page = {"nfl-props": nfl_props, "nba-props": nba_props, "nba-games": nba_games, "nfl-games": lambda *f: nfl_games(f)}[a.what](*a.files)
    league, kind = a.what.split("-")
    write(picks.HOME, league, f"replay-{kind}", page)
    print(len(page["bets"]), "bets,", len(page["games"]), "games,", page["from"], "to", page["to"])


if __name__ == "__main__":
    main()
