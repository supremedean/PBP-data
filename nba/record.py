"""The NBA track record on the page: how the published chances did against results, DraftKings and the site's older model.

    python -m nba.record --backtest nba/cache/test_2027.parquet   # the replayed part of the season, saved in params/backtest.json
    python -m nba.record                                          # grade finished games in data/sim-nba and rebuild record.json
    python -m nba.record --publish                                # the same, pushed by the scheduled workflow

Each game is graded from its last file before the tip, and again when ESPN corrects its box score in the days after. Only sums are kept, so old
game files can go.
"""
import argparse
import json
import subprocess
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from .live import DATA, iso, now, read_index, utc

BACKTEST = Path(__file__).resolve().parent / "params" / "backtest.json"
RECHECK = timedelta(days=3)  # after the tip, how long to look for stat corrections. live.KEEP holds the game files as long
OPENING = date(2026, 10, 20)  # the Tuesday that week 1 starts on
STATS = ("PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK")


def week_of(tip):
    from .feed import EASTERN
    return (tip.astimezone(EASTERN).date() - OPENING).days // 7 + 1


def part(y, low, probs, a, b):
    """How much of the result's own step lies between the quantiles a and b, as sim/calibrate/distribution.py explains."""
    from sim.calibrate.distribution import at_most, inside
    return float(inside(at_most(low, probs, y - 1), at_most(low, probs, y), a, b))


def sums(rows):
    """Additive totals for a list of graded props. Each is a dict: stat, sim, old, book, hit, in50, in80, crps, move (1, -1, 0 or None)."""
    out = {}
    for r in rows:
        for k in ("all", r["stat"]):
            t = out.setdefault(k, {"n": 0, "sim": 0., "old": 0., "book": 0., "crps": 0., "in50": 0., "in80": 0., "bins": [[0., 0, 0] for _ in range(10)], "moves": [0, 0, 0]})
            t["n"] += 1
            for m in ("sim", "old", "book"):
                t[m] += (r[m] - r["hit"]) ** 2
            for m in ("crps", "in50", "in80"):
                t[m] += r[m]
            b = t["bins"][min(9, int(r["sim"] * 10))]
            b[0] += r["sim"]; b[1] += int(r["hit"]); b[2] += 1
            if r["move"] is not None:
                t["moves"][{1: 0, -1: 1, 0: 2}[r["move"]]] += 1
    return out


def add(a, b):
    if isinstance(a, list):
        return [add(x, y) for x, y in zip(a, b)]
    if isinstance(a, dict):
        return {k: add(a[k], b[k]) if k in a and k in b else a.get(k, b.get(k)) for k in a | b}
    return a + b


def tidy(x):
    return round(x, 5) if isinstance(x, float) else [tidy(v) for v in x] if isinstance(x, list) else {k: tidy(v) for k, v in x.items()} if isinstance(x, dict) else x


def scores(rows):
    """Totals for whole games: dicts of margin, total (what we said), home_by, line_total, real margin and total, win."""
    return {"n": len(rows), "margin": [sum(abs(g[k] - g["m"]) for g in rows) for k in ("margin", "home_by")], "total": [sum(abs(g[k] - g["t"]) for g in rows) for k in ("total", "line_total")],
            "win": sum((g["win"] - (g["m"] > 0)) ** 2 for g in rows)}


FAVORITE = .6  # a clear favorite: the book gives the team at least this chance


def settle(bets, final):
    """What each logged bet of 1 returned, given the (home, away) score."""
    from sim.backtest.edges import payout
    out = []
    for b in bets or []:
        real = sum(final) if b["market"] == "total" else final[0] - final[1]
        end = (real - b["line"]) * (-1 if b["side"] else 1)
        out.append({k: b[k] for k in ("market", "sim", "book", "said")} | {"got": round(payout(b["price"]) if end > 0 else -1. if end < 0 else 0., 4)})
    return out


def followed(rows):
    """How the bets the simulator liked did: all of them, each market, and clear favorites to win. These groups were fixed on
    2026-12-25, before any live game was graded, so don't add groups after seeing results."""
    import polars as pl
    from sim.backtest.edges import summary
    d = pl.DataFrame(rows, schema={"market": pl.String, "sim": pl.Float64, "book": pl.Float64, "said": pl.Float64, "got": pl.Float64})
    return {"all": summary(d), **{m: summary(d.filter(pl.col("market") == m)) for m in ("spread", "total", "win")}, "favorites": summary(d.filter(pl.col("market") == "win", pl.col("book") >= FAVORITE))}


def record(blocks, at, tested=None):
    """The page's record.json from [{week, live, from, to, props, games, bets}]. `tested` is edges.json, the same bets on past games."""
    blocks = sorted(blocks, key=lambda b: (b["from"], b["live"]))
    props, games = {}, None
    for b in blocks:
        props, games = add(props, b["props"]), add(games, b["games"]) if games else b["games"]
    weeks = {}
    for b in blocks:
        w = weeks.setdefault(b["week"], {"live": True, "sum": {}})
        w["live"] &= b["live"]
        w["sum"] = add(w["sum"], b["props"].get("all", {}))
    share = lambda t, k: round(t[k] / t["n"], 4)
    stat = lambda k, t: {"stat": k, "n": t["n"], "brier": {m: share(t, m) for m in ("sim", "old", "book")}, "crps": None, "inside": {"50": share(t, "in50"), "80": share(t, "in80")},
                         "calibration": [[round(p / n, 4), round(h / n, 4), n] for p, h, n in t["bins"] if n],
                         "clv": {"n": sum(t["moves"]), "toward": t["moves"][0], "away": t["moves"][1]} if sum(t["moves"]) else None}
    n, logged = games["n"], [b for b in blocks if b.get("bets") is not None]
    bets = {"from": min((b["from"] for b in logged), default=None), "games": len(logged), "live": followed([x for b in logged for x in b["bets"]]),
            "past": tested and {"from": tested["from"], "to": tested["to"], "games": tested["games"], **tested["markets"], **tested["groups"]}}
    return {"schema": 1, "sample": False, "league": "nba", "updated": at, "from": blocks[0]["from"], "to": max(b["to"] for b in blocks), "stats": [stat(k, props[k]) for k in ("all", *STATS) if k in props],
            "games": {"n": n, "margin": {"sim": round(games["margin"][0] / n, 2), "line": round(games["margin"][1] / n, 2)}, "total": {"sim": round(games["total"][0] / n, 2), "line": round(games["total"][1] / n, 2)},
                      "win_brier": {"sim": round(games["win"] / n, 4), "line": None}}, "bets": bets,
            "weeks": [{"season": 2027, "week": k, "n": w["sum"]["n"], "brier": {m: share(w["sum"], m) for m in ("sim", "old")}, "live": w["live"]} for k, w in sorted(weeks.items()) if w["sum"].get("n")]}


def backtest(file):
    """Grades a replayed season the way the page shows chances today: pulled toward the price, by an amount learned only from earlier days."""
    import polars as pl
    from . import grade
    from .export import slide
    rows, games = pl.read_parquet(file), pl.read_parquet(file.replace(".parquet", "_scores.parquet")).drop_nulls(["spread", "total"])
    d, _ = grade.trusted(grade.join(rows)[0], "new")
    d = d.filter(pl.col("old").is_not_null()).join(rows.select("game_id", "name", "stat", "probs", "actual").rename({"actual": "real"}), on=["game_id", "name", "stat"])
    by = {}
    for r in d.iter_rows(named=True):
        probs = np.array(r["probs"], float)
        # The same slide, aimed straight at the trusted chance.
        probs, _ = slide(0, probs / probs.sum(), r["line"], r["new_trusted"], 0.)
        by.setdefault(week_of(r["tip"]), []).append(graded(r["stat"], r["line"], r["actual"], 0, probs, r["new_trusted"], r["old"], r["book"], None) | {"day": r["tip"]})
    out = []
    for w, rs in sorted(by.items()):
        g = [{"margin": x["home"] - x["away"], "total": x["home"] + x["away"], "home_by": -x["spread"], "line_total": x["total"], "m": x["actual_home"] - x["actual_away"], "t": x["actual_home"] + x["actual_away"], "win": x["win"]}
             for x in games.iter_rows(named=True) if week_of(x["tip"]) == w]
        days = [r["day"].date().isoformat() for r in rs]
        out.append(tidy({"week": w, "live": False, "from": min(days), "to": max(days), "props": sums(rs), "games": scores(g)}))
    return out


def graded(stat, line, y, low, probs, sim, old, book, move):
    from sim.calibrate.distribution import crps
    return {"stat": stat, "sim": sim, "old": old, "book": book, "hit": float(y > line), "crps": crps(low, probs, y), "in50": part(y, low, probs, .25, .75), "in80": part(y, low, probs, .1, .9), "move": move}


def older_model():
    """{(game, name, stat, line): chance of the over} from the site's older model."""
    out = subprocess.run(["node", "nba/old_model.mjs"], capture_output=True, text=True, check=True).stdout
    rows = map(json.loads, out.splitlines())
    return {(r["game_id"], r["name"], r["stat"], r["line"]): r["old"] for r in rows if r["old"] is not None}


def grade_live(folder, done, boxes, old):
    """Blocks for finished games that are not in `done` yet, or that come out differently now. `boxes` is {game id: ((home score, away score), {player id: stats})}."""
    out, known = {}, {k[0] for k in old}
    for row in read_index(folder)["games"]:
        espn = int(row["espn"])
        # Without the older model's side of this game a second look would lose its props.
        if espn not in boxes or row["espn"] in done and espn not in known:
            continue
        main, (final, real) = json.loads((folder / row["file"]).read_text(encoding="utf-8")), boxes[espn]
        past = json.loads((folder / "past" / f"{espn}.json").read_text(encoding="utf-8"))
        rows = []
        for p in main["players"]:
            if int(p["id"]) not in real:  # he did not play, so the bet was void
                continue
            for s, x in p["stats"].items():
                line, was = x.get("line"), (espn, p["name"], s, (x.get("line") or {}).get("value"))
                if s not in STATS or not line or line["price"][1] is None or was not in old:
                    continue
                y = real[int(p["id"])][s]
                if y == line["value"]:
                    continue
                first = past["first"].get(f"{p['id']}|{s}")
                # A higher line is a move toward us if we liked the over, and the other way round.
                move = None if not first else 0 if first[1] == line["value"] or first[2] == .5 else 1 if (line["value"] > first[1]) == (first[2] > .5) else -1
                rows.append(graded(s, line["value"], y, x["from"], np.array(x["n"]) / sum(x["n"]), line["over"] / (1 - line["push"]), old[was], line["book_over"], move))
        m = main["meta"]["market"]
        game = {"margin": main["margin"]["mean"], "total": main["total"]["mean"], "home_by": m["home_by"], "line_total": m["total"], "m": final[0] - final[1], "t": sum(final), "win": main["win"]["home"]}
        day = utc(row["kickoff"])
        block = tidy({"week": week_of(day), "live": True, "from": day.date().isoformat(), "to": day.date().isoformat(), "props": sums(rows), "games": scores([game]), "bets": None if past.get("bets") is None else settle(past["bets"], final)})
        if block != done.get(row["espn"]):
            out[row["espn"]] = block
    return out


def finished(espn):
    """((home score, away score), {player id: stats} for everyone who played), or None while the game is not over
    or its box score is not complete."""
    from . import feed
    from .backtest import actual
    s = feed.ask(f"{feed.SITE}summary?event={espn}")
    head = s["header"]["competitions"][0]
    if not head["status"]["type"]["completed"]:
        return None
    final, box = {c["homeAway"]: int(c["score"]) for c in head["competitors"]}, feed.box_rows(s)
    if len(box) != 2 or any(sum(r["minutes"] for r in rs) < 230 for rs in box.values()):  # a game has 240 a team, before rounding
        return None
    return (final["home"], final["away"]), {r["player"]: {s: actual(r, s) for s in STATS} | {"MIN": r["minutes"]} for rs in box.values() for r in rs if r["minutes"] > 0}


def opening(espn):
    """(who made the first field goal, who started) in a finished game, as player ids. None for the first if the plays aren't out."""
    from . import feed
    s = feed.ask(f"{feed.SITE}summary?event={espn}")
    made = next((x for x in s.get("plays") or [] if x.get("scoringPlay") and not x["type"]["text"].startswith("Free Throw") and x.get("participants")), None)
    return made and int(made["participants"][0]["athlete"]["id"]), {x["player"] for rows in feed.box_rows(s).values() for x in rows if x["starter"]}


def results(folder, done):
    """Final box scores of the listed games that have not been graded, and of the graded ones that may still be corrected."""
    out, at = {}, now()
    for row in read_index(folder)["games"]:
        again, tip = row["espn"] in done, utc(row["kickoff"])
        if tip > at - timedelta(hours=3) or again and tip < at - RECHECK:
            continue
        try:
            box = finished(row["espn"])
        except Exception as e:
            if not again:
                raise
            print(f"::warning::{row['game']} not looked at again: {type(e).__name__} {e}", flush=True)
            continue
        if box:
            out[int(row["espn"])] = box
    return out


def update(folder=DATA):
    """Grades what has finished, then rewrites record.json."""
    file = folder / "graded.json"
    done = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    boxes, new = results(folder, done), {}
    if boxes and (new := grade_live(folder, done, boxes, older_model())):
        fixed = sorted(new.keys() & done.keys())
        if fixed:
            print(f"graded again after a correction: {', '.join(fixed)}")
        done |= new
        file.write_text("{\n" + ",\n".join(f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}" for k, v in sorted(done.items())) + "\n}\n", encoding="utf-8")
    blocks = json.loads(BACKTEST.read_text()) + list(done.values())
    edges = folder / "edges.json"
    tested = json.loads(edges.read_text(encoding="utf-8")) if edges.exists() else None
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "record.json").write_text(json.dumps(record(blocks, iso(now()), tested), separators=(",", ":")), encoding="utf-8")
    print(f"{len(new)} games graded now, {len(done)} live games in all")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backtest")
    ap.add_argument("--publish", action="store_true")
    a = ap.parse_args()
    if a.backtest:
        BACKTEST.write_text("[\n" + ",\n".join(json.dumps(b, separators=(",", ":")) for b in backtest(a.backtest)) + "\n]\n")
    elif a.publish:
        import os
        from .live import LIVE
        from sim.live import publish
        if os.environ.get("GITHUB_ACTIONS") != "true" or not LIVE:
            raise SystemExit("--publish only runs inside GitHub Actions while LIVE is True in nba/live.py")
        publish("Update the NBA track record", update, ("data/sim-nba",))
    else:
        update()


if __name__ == "__main__":
    main()
