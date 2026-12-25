"""The one final test on the 2026 season.

    python -m firsttd.holdout --freeze                                    lock the code, settings and win condition
    python -m firsttd.holdout --run --odds DIR --rivals CSV               once, after the season's last game

Freezing saves a fingerprint of everything that can change a prediction. The run refuses to start if anything has changed since, if
the season is not over, or if a result already exists, because a second look at a holdout is not a holdout.

2026 is not a fully clean season. Its games through December 24 had been scored for Models A, B and C before this model was built, and that is
why the model leans on prices at all. So every number is given twice: for the whole season, and for games that kicked off after the
freeze. Only the second group was never seen. It is small, and the 2027 season is the real confirmation.

--odds    price files in the format of firsttd/odds.py, such as firsttd/oddspapi.py writes
--rivals  forecasts of Models A, B and C for the same games: game_id, season, model, p_first_td, is_first_td (1 on the row that happened)
"""
import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from sim.timeutil import UTC, iso, utc

from . import backtest as bt
from . import blend, market, odds, players_backtest, store, team
from .fit import paired

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FROZEN, RESULT = HERE / "params" / "frozen.json", REPO / "data" / "firsttd" / "holdout-2026.json"
CACHE = HERE / "cache" / "final"
SEASON, GAMES, DRAWS, EDGE = 2026, 285, 10_000, 0.02
WIN = ["Log loss beats A, B and C, each with a 95% range that excludes zero",
       "Log loss is no worse than the no-vig closing market on the same games",
       "Within 1.5 points in every calibration bucket with 300 or more player-games",
       "Every game sums to 1 and every ordering check passes",
       "Every label and leakage test passes"]


def parts(repo=REPO):
    """Every file that can change a prediction or the way it is scored."""
    found = [*sorted((repo / "firsttd").glob("*.py")), *sorted((repo / "firsttd" / "params").glob("*.json")), repo / "firsttd" / "settled.csv",
             repo / "sim" / "features" / "scoring.py", repo / "sim" / "params" / "scoring.json"]
    return [f for f in found if f.name != FROZEN.name and f.exists()]


def fingerprint(repo=REPO):
    return {f.relative_to(repo).as_posix(): hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for f in parts(repo)}


def freeze(now, path=FROZEN, result=RESULT, repo=REPO):
    if result.exists():
        raise SystemExit("The final test has already been run, so nothing can be frozen again.")
    path.write_text(json.dumps({"at": iso(now), "season": SEASON, "win_condition": WIN, "files": fingerprint(repo)}, indent=1), encoding="utf-8")


def ready(finished, path=FROZEN, result=RESULT, repo=REPO):
    """The freeze time, or a refusal. finished: how many of the season's games have a final score."""
    if result.exists():
        raise SystemExit("The final test has already been run. A second run does not count.")
    if not path.exists():
        raise SystemExit("Nothing is frozen. Run --freeze first.")
    saved, now = json.loads(path.read_text(encoding="utf-8")), fingerprint(repo)
    changed = sorted(k for k in {*saved["files"], *now} if saved["files"].get(k) != now.get(k))
    if changed:
        raise SystemExit("Changed since the freeze: " + ", ".join(changed))
    if finished < GAMES:
        raise SystemExit(f"The season is not over: {finished} of {GAMES} games are final.")
    return utc(saved["at"])


def with_prices(games, rows, f, saved, weight, hours=0.0):
    """The forecast after the market blend, game by game. Returns (forecast, market forecast, mask of games with a usable board, boards).

    hours 0 uses each book's last full board, anything else the board that long before kickoff.
    """
    mine = {k: np.array(v, float) for k, v in f.items() if k != "outcome"}
    theirs, has, boards = {k: v.copy() for k, v in mine.items()}, np.zeros(len(games), bool), {}
    g, side, names = rows["g"].to_numpy(), rows["side"].to_numpy(), rows["gsis_id"].to_list()
    active = np.where(rows["gsis_id"].is_null().to_numpy(), 1.0, rows["p_active"].to_numpy())
    for i, r in enumerate(games.select("game_id", "home_team", "away_team").iter_rows()):
        if r[0] not in saved:
            continue
        found = odds.latest(saved, r[0], utc(saved[r[0]]["ko"]) - timedelta(hours=hours)) if hours else odds.closing(saved, r[0])
        boards[r[0]] = {b: x["prices"] for b, x in found.items()}
        at = np.flatnonzero(g == i)
        for out, w in ((mine, weight), (theirs, 0.0)):
            b = blend.blend([names[k] for k in at], side[at], f["game"][at], f["team"][at], f["any"][at], f["dst"][i], f["none"][i], r[1:], active[at], boards[r[0]], w)
            if b["game"] is None:
                continue
            has[i] = True
            out["game"][at], out["team"][at], out["any"][at], out["dst"][i], out["none"][i] = b["game"], b["team"], b["any"], b["dst"], b["none"]
    for out in (mine, theirs):
        club = [np.bincount(g[side == s], out["game"][side == s], len(games)) for s in (0, 1)]
        out["outcome"] = np.c_[club[0], np.zeros(len(games)), club[1], np.zeros(len(games)), out["dst"], out["none"]]
    return mine, theirs, has, boards


def in_order(games, rows, f, tol=1e-6):
    total = np.bincount(rows["g"].to_numpy(), f["game"], len(games)) + f["dst"].sum(1) + f["none"]
    return bool((np.abs(total - 1) < tol).all() and (f["game"] <= f["team"] + tol).all() and (f["team"] <= f["any"] + tol).all() and (f["any"] <= 1 + tol).all() and (f["game"] >= -tol).all())


def rivals(path):
    """{model: {game_id: chance given to what happened}}."""
    d = pl.read_csv(path, infer_schema_length=None).filter((pl.col("season") == SEASON) & (pl.col("is_first_td") == 1))
    return {m: dict(d.filter(pl.col("model") == m).select("game_id", "p_first_td").iter_rows()) for m in sorted(set(d["model"]))}


def bets(games, rows, early, early_boards, close, keep):
    """One unit on every player whose chance beats a book's own no-vig price by 2 points an hour before kickoff, at that price."""
    index = {gid: i for i, gid in enumerate(games["game_id"])}
    at = {(g, n): k for k, (g, n) in enumerate(zip(rows["g"].to_list(), rows["gsis_id"].to_list())) if n}
    p, end = bt.conditional(early["game"], rows), bt.conditional(close["game"], rows)
    hit, played, profit, clv, block = rows["hit_game"].to_numpy(), rows["played"].to_numpy(), [], [], []
    for gid, books in early_boards.items():
        i, best = index[gid], {}
        if not keep[i]:
            continue
        for prices in books.values():
            fair = market.devig_first(prices)["p"] if len(prices) > 1 else {}
            for who, price in prices.items():
                k = at.get((i, who))
                if k is not None and played[k] and p[k] - fair.get(who, 1) >= EDGE:
                    best[k] = max(best.get(k, 0), market.decimal(price))
        for k, pays in best.items():
            profit.append(pays - 1 if hit[k] else -1.0), clv.append(pays * end[k] - 1), block.append(i)
    if not profit:
        return {"bets": 0}
    return {"bets": len(profit), "roi": span(profit, block), "closing_line_value": span(clv, block)}


def span(diff, block=None):
    return [round(x, 4) for x in paired(diff, draws=DRAWS, block=block)]


def judge(games, rows, mine, theirs, has, others, keep, tests):
    """One group of games against the five conditions. True, False, or None when a condition could not be tested."""
    if not keep.any():
        return {"games": 0}
    loss = lambda f: -np.log(np.maximum(bt.actual(games, rows, f)[0], 1e-6))
    ours, close, out = loss(mine), loss(theirs), {"games": int(keep.sum()), "games_with_prices": int((keep & has).sum())}
    s = bt.scores(games, rows, mine, keep)
    out["scores"] = {name: round(float(s[key].astype(float).mean()), 5) for key, name in bt.METRICS}
    ids, against = games["game_id"].to_list(), {}
    for name, got in others.items():
        both = np.array([k and g in got for k, g in zip(keep, ids)])
        if both.any():
            against[name] = {"games": int(both.sum()), "difference": span(ours[both] - np.array([-np.log(max(got[g], 1e-6)) for g, b in zip(ids, both) if b]))}
    out["against"] = against
    there = keep & has
    out["market"] = {"log_loss_model": round(float(ours[there].mean()), 4), "log_loss_market": round(float(close[there].mean()), 4), "difference": span(ours[there] - close[there])} if there.any() else None
    out["calibration"] = bt.calibrations(rows, mine, keep)
    gaps = [b for c in out["calibration"].values() for b in c if b["n"] >= 300]
    out["conditions"] = [None if {"A", "B", "C"} - set(against) else all(against[m]["difference"][2] < 0 for m in "ABC"),
                         None if out["market"] is None else out["market"]["difference"][0] <= 1e-9,
                         None if not gaps else all(abs(b["predicted"] - b["actual"]) <= .015 for b in gaps), in_order(games, rows, mine), tests]
    out["passed"] = all(c is True for c in out["conditions"])
    return out


def run(prices, rival):
    st = store.load()
    games = st.table("results").filter(pl.col("season") == SEASON) if "season" in st.table("results").columns else st.table("results").filter(pl.col("game_id").str.starts_with(f"{SEASON}_"))
    since = ready(len(games))
    files = sorted(Path(prices).glob(f"{SEASON}-wk*.json"))
    if not files or not Path(rival).exists():
        raise SystemExit("The price files or the rivals' forecasts are missing. Nothing has been scored.")
    saved = {g: v for file in files for g, v in odds.read(file).items()}
    others = rivals(rival)
    if {"A", "B", "C"} - set(others):
        raise SystemExit("The rivals' file needs forecasts for A, B and C. Nothing has been scored.")
    tests = subprocess.run([sys.executable, "-m", "pytest", "-q", "firsttd/tests/test_labels.py", "firsttd/tests/test_leakage.py", "firsttd/tests/test_time.py"], cwd=REPO, check=False).returncode == 0
    players_backtest.one_season(SEASON, CACHE)
    team.forward(st, [SEASON]).write_parquet(CACHE / "team.parquet")
    games, rows = bt.load((SEASON, SEASON), CACHE)
    cal, mix = json.loads(bt.CALIBRATION.read_text()), blend.settings()
    f = bt.forecast(games, rows, cal["power"], tuple(cal["tilt"]))
    mine, theirs, has, _ = with_prices(games, rows, f, saved, mix["model_weight"])
    early, _, _, boards = with_prices(games, rows, f, saved, mix["model_weight"], hours=1.0)
    clean = np.array([utc(k) > since for k in games["kickoff"]])
    out = {"season": SEASON, "frozen": iso(since), "run": iso(datetime.now(UTC)), "model_weight": mix["model_weight"], "win_condition": WIN}
    for name, keep in (("whole_season", np.ones(len(games), bool)), ("after_the_freeze", clean)):
        out[name] = judge(games, rows, mine, theirs, has, others, keep, tests)
        out[name]["model_alone"] = {k: v for k, v in judge(games, rows, f, theirs, has, others, keep, tests).items() if k in ("scores", "against", "market")}
        out[name]["bets"] = bets(games, rows, early, boards, theirs, keep)
    if mix["model_weight"] == 0:
        out["note"] = "The model's weight in the blend is 0, so where prices exist its first touchdown numbers are the market's own. It ties the market by design, which is not evidence that it can beat it."
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


def main():
    ap = argparse.ArgumentParser()
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--freeze", action="store_true")
    what.add_argument("--run", action="store_true")
    ap.add_argument("--odds")
    ap.add_argument("--rivals")
    a = ap.parse_args()
    if a.freeze:
        freeze(datetime.now(UTC).replace(microsecond=0))
        print(f"Frozen: {len(parts())} files")
    elif not a.odds or not a.rivals:
        raise SystemExit("--run needs --odds and --rivals")
    else:
        run(a.odds, a.rivals)


if __name__ == "__main__":
    main()
