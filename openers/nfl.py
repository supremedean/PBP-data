"""Our own NFL lines, made before the books have a say.

Every Tuesday at 10 am Eastern, when Monday's game is in the data:

    market   spread, total and win chances of the games of the week after the coming one. DraftKings has the coming week up by then
    props    a line on every player stat for the coming week's games

Until a book has a game up, it is made again when the quarterback we had starting goes on injured reserve (`rework`).

A game that got no market a week earlier, such as a playoff game, gets both at once. Nothing from a book goes in: the engine is held at our
own team ratings instead of the betting line, no prop line is read, and the correction that pulls chances toward the book's line is off.

    python -m openers.nfl --at 2026-12-29T16:00Z --out folder     tries it without saving anything
"""
import argparse
import json
import math
import os
from datetime import datetime, time, timedelta
from multiprocessing import get_context
from pathlib import Path

import numpy as np

from sim.timeutil import EASTERN, UTC, iso, utc

ROOT = Path(__file__).resolve().parents[1]
TUESDAY, START = 1, time(10, 0)
LATE = timedelta(days=2)            # a start this late still counts as Tuesday's
WEEK = timedelta(days=7)
SIMS = 10_000
# What books sell, with the least average worth a line. The same names as the prices.
FLOOR = {"PASSY": 80, "CMP": 8, "ATT": 12, "PASSTD": .5, "INT": .3, "PASSRUSHY": 80, "RUSHY": 6, "RUSH": 2, "LONGRUSH": 3, "RECY": 6, "REC": .8, "LONGREC": 5,
         "RUSHRECY": 15, "TD": .04, "FGM": .5, "KPTS": 3}
ADDED = {"PASSRUSHY": ("PASSY", "RUSHY"), "RUSHRECY": ("RUSHY", "RECY")}
PASSER = {"PASSY", "CMP", "ATT", "PASSTD", "INT", "PASSRUSHY"}
RUNGS = 30
AGAIN = timedelta(hours=1)          # before trying a failed game again
GRADE_EVERY = 12 * 3600            # `results` downloads the season and rebuilds the store
MAYBE = .5                          # nobody gets a line who is less likely than this to play


def tuesday(now):
    """The last Tuesday start before `now`."""
    local = now.astimezone(EASTERN)
    day = local.date() - timedelta(days=(local.weekday() - TUESDAY) % 7)
    start = datetime.combine(day, START, EASTERN).astimezone(UTC)
    return start if start <= now else datetime.combine(day - WEEK, START, EASTERN).astimezone(UTC)


def coming(path=ROOT / "data" / "schedule.js"):
    """Every game on the site's schedule that hasn't started. Without a set time the kickoff is ESPN's placeholder."""
    raw = Path(path).read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    return {str(g["id"]): utc(g["startUtc"]) for week in weeks.values() for g in week if g["statusName"] == "STATUS_SCHEDULED"}


def due(now, games, saved=None):
    """{ESPN id: parts to make now}. saved is {ESPN id: parts we already have}."""
    start, out = tuesday(now), {}
    if now - start > LATE:
        return out
    for espn, kickoff in games.items():
        if now < kickoff < start + 2 * WEEK:
            parts = ("market", "props") if kickoff < start + WEEK else ("market",)
            if new := [p for p in parts if p not in (saved or {}).get(espn, ())]:
                out[espn] = new
    return out


def half(values):
    """The half point that splits the results most evenly, and the chance of more. A tie goes to the lower one."""
    middle = math.floor(float(np.median(values)))
    best = min((middle - .5, middle + .5), key=lambda x: abs((values > x).mean() - .5))
    return best, float((values > best).mean())


def ladder(values, most=RUNGS):
    """[[line, chance of more]] at half points from our 3rd to our 97th percentile, to read our chance at a book's line. Wide stats skip some."""
    low, high = (math.floor(x) for x in np.quantile(values, [.03, .97]))
    points = np.arange(low - 1, high + 1, max(1, math.ceil((high - low) / most))) + .5
    return [[float(x), round(float((values > x).mean()), 4)] for x in points]


def market(score):
    """score: home and away points by sim. SPREAD is the home team's line, as books write it, and the chance it covers."""
    margin, total = score[0] - score[1], score.sum(0)
    line, cover = half(margin)
    points, over = half(total)
    return {"SPREAD": {"line": -line, "over": round(cover, 4), "avg": round(-float(margin.mean()), 2), "ladder": sorted([-x, p] for x, p in ladder(margin, 99))},
            "TOTAL": {"line": points, "over": round(over, 4), "avg": round(float(total.mean()), 2), "ladder": ladder(total, 99)},
            "ML": {"line": None, "over": round(float((margin > 0).mean() / max((margin != 0).mean(), 1e-9)), 4)}}


def props(players, stats, snaps):
    """A line on every stat worth one. A bet on someone who doesn't play is off, so only sims where he does count."""
    out, stats = [], {**stats, **{k: stats[a] + stats[b] for k, (a, b) in ADDED.items()}}
    for i, p in enumerate(players):
        on = np.ones(snaps.shape[1], bool) if p["pos"] == "K" else snaps[i] > 0
        if on.mean() < MAYBE:
            continue
        for stat, least in FLOOR.items():
            x = stats[stat][i][on]
            if x.mean() < least or (stat in PASSER) != (p["pos"] == "QB") and stat in PASSER:
                continue
            line, over = (.5, float((x > .5).mean())) if stat == "TD" else half(x)
            if line > 0:
                out.append({"player": p["id"], "name": p["name"], "team": p["team"], "stat": stat, "line": line, "over": round(over, 4), "avg": round(float(x.mean()), 2), "ladder": ladder(x)})
    return out


# ---- simulating

SHARED = {}


def start_worker(at, season):
    from sim.ingest.store import Store
    from sim.project import Models
    store = Store()
    SHARED.update(store=store, at=at, models=Models(store.view(at), season))


def one(task):
    """(ESPN id, page) for one game, or (ESPN id, None) when it can't be simulated."""
    from sim.backtest.players import averages, finished
    from sim.calibrate import quarterback
    from sim.export import stats
    from sim.export.__main__ import book_lines, people, site_game
    from sim.live import seed_of
    from sim.project import project
    espn, game_id, parts, sims, code = task
    try:
        p = project(SHARED["store"], game_id, SHARED["at"], sims, seed_of(game_id), step_sims=0, use_market=False, models=SHARED["models"])
        if p.line is not None:
            raise RuntimeError("a betting line got in")
        g, site = p.info, site_game(espn)
        players, slots, kickers = people(p.cast)
        for w in ("home", "away"):
            if not any(x["team"] == w and x["pos"] == "QB" for x in players):
                raise ValueError(f"no quarterback for {g[f'{w}_team']}")
        ours = {"model": code, "who": {}}
        for s, w in enumerate(("home", "away")):
            starter = next(r for r in p.cast.players[0][s] if r["group"] == "QB")
            ours["who"][starter["gsis_id"]] = [round(float(starter["snap_share"]), 2), round(float(starter["p_active"]), 2)]
        if "market" in parts:
            # Our numbers are done by now. A book's is only looked at to say that it was up first.
            ours |= {"at": iso(p.at), "market": market(p.game.score), "early": bool(((site or {}).get("odds") or {}).get("details"))}
        if "props" in parts:
            log = stats.ordered(stats.attach(p.log, slots, kickers))
            snaps = np.zeros((len(players), sims), int)
            for s, j in zip(*np.nonzero(slots >= 0)):
                snaps[slots[s, j]] = p.box["snaps"][s, j]
            abbr = {w: site[w]["abbr"] if site else g[f"{w}_team"] for w in ("home", "away")}
            up, _ = book_lines(espn, players, {"home": g["home_team"], "away": g["away_team"]}, p.at)
            quarterback.mark(players, averages(finished(None, SHARED["store"].view(p.at)), g["season"]))
            made = quarterback.correct(stats.player_stats(log, sims, len(players)), players)
            rows = props([{**x, "team": abbr[x["team"]]} for x in players], made, snaps)
            ours |= {"props_at": iso(p.at), "props_early": False, "props": [{**r, **({"early": True} if (r["player"], r["stat"]) in up else {})} for r in rows]}
        side = lambda w: {k: site[w][k] for k in ("abbr", "name")} if site else {"abbr": g[f"{w}_team"], "name": g[f"{w}_team"]}
        return espn, {"league": "nfl", "game": game_id, "espn": espn, "season": g["season"], "week": g["week"], "kickoff": iso(g["kickoff"]), "home": side("home"), "away": side("away"), "ours": ours}
    except Exception as e:
        print(f"{game_id}: no line of ours ({type(e).__name__}: {e})", flush=True)
        return espn, None


def build(at, gone=()):
    """Fresh data, as the live runs get it, but without the quarterbacks DraftKings lists. Returns the code version and {ESPN id: player id}.

    gone: ESPN ids of players on injured reserve. The rosters are a day behind, and an ESPN report is only read for a team's next game."""
    import subprocess
    import polars as pl
    from sim.ingest import build as store_of, live, nflverse
    from sim.ingest.ids import IdMap
    from sim.live import DATA, plan_season
    season = plan_season(at)
    seasons = range(season - 6, season + 1)
    nflverse.download(seasons, season)
    store = store_of.build(seasons, at, True, None)
    live.keep_forecasts(store, DATA, at)
    live.carry_rosters(store, at)
    ids = IdMap(nflverse.read("players"), nflverse.read("rosters", season)).espn
    news = {**live.read_news(DATA / "injuries"), **(live.fresh_news() or {})}
    live.keep_news(store, news, ids)
    live.add_news(store, news, ids, at)
    if away := [ids[e] for e in gone if e in ids]:
        later = store.table("schedule").filter(pl.col("kickoff") > at)["game_id"].to_list()
        store.put("rosters", store.table("rosters").with_columns(
            pl.when(pl.col("gsis_id").is_in(away) & pl.col("game_id").is_in(later)).then(pl.lit("RES")).otherwise("status").alias("status")))
    store.save()
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(), ids


TRIED = {}      # {ESPN id: when it last failed}, so a game that can't be made doesn't cost a new build at every look


def make(now, have=None, sims=SIMS):
    """The pages due now. have is {game: saved page}. A page's `ours` holds only the parts made now: market with `at`, props with `props_at`."""
    saved = {str(p["espn"]): {k for k in ("market", "props") if p.get(k)} for p in (have or {}).values()}
    jobs = {e: parts for e, parts in due(now, coming(), saved).items() if e not in TRIED or now - TRIED[e] >= AGAIN}
    return simulate(jobs, now, sims) if jobs else []


def simulate(jobs, now, sims=SIMS, gone=()):
    """Pages for {ESPN id: parts}, from fresh data. The starters in `ours.who` go by their ESPN ids, as the news does."""
    import polars as pl
    from sim.ingest.store import Store
    from sim.live import plan_season
    at = datetime.now(UTC).replace(microsecond=0)
    code, ids = build(at, gone)
    known = dict(Store().table("schedule").filter(pl.col("espn").is_in(list(jobs))).select("espn", "game_id").iter_rows())
    for espn in jobs.keys() - known.keys():
        print(f"{espn}: not on the nflverse schedule yet", flush=True)
    tasks = [(e, known[e], parts, sims, code) for e, parts in jobs.items() if e in known]
    os.environ.update(POLARS_MAX_THREADS="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    with get_context("spawn").Pool(min(os.cpu_count(), max(len(tasks), 1)), start_worker, (at, plan_season(at))) as pool:
        pages = [page for _, page in pool.imap_unordered(one, tasks) if page]
    TRIED.update({e: now for e in jobs.keys() - {p["espn"] for p in pages}})
    espn_of = {}
    for e, player in ids.items():
        espn_of.setdefault(player, e)
    for p in pages:
        p["ours"]["who"] = {espn_of[k]: v for k, v in p["ours"]["who"].items() if k in espn_of}
    return pages


DONE = set()    # {(ESPN game id, player, when it was seen)} already acted on, because a page may still be turned down when a book was up


def rework(now, pages, sims=SIMS):
    """Games made again because the quarterback we had starting is now on injured reserve. Each page has `why`, the news behind it.

    Only injured reserve is sure to reach a game two weeks out. "Out" is about a team's next game, and says little about the one after."""
    from news import changes
    from sim.export.__main__ import site_game
    made = lambda p: max(utc(p["ours"][k]) for k in ("at", "props_at") if p["ours"].get(k))
    pages = [p for p in pages if p["ours"].get("who")]
    if not pages:
        return []
    known, why, jobs = changes.read("nfl", min(map(made, pages)), now), {}, {}
    for p in pages:
        espn = str(p["espn"])
        found = [c for c in changes.net([c for c in known if utc(c["seen"]) > made(p)]) if c["to"] == "reserve" and c["player"] in p["ours"]["who"]]
        new = [c for c in found if (espn, c["player"], c["seen"]) not in DONE]
        # DraftKings' line on ESPN is a book that is up too.
        if not new or utc(p["kickoff"]) <= now or espn in TRIED and now - TRIED[espn] < AGAIN or ((site_game(espn) or {}).get("odds") or {}).get("details"):
            continue
        why[espn] = [{k: c.get(k) for k in ("player", "name", "team", "from", "to", "seen", "by", "url")} for c in found]
        jobs[espn] = [k for k in ("market", "props") if p.get(k)]
    if not jobs:
        return []
    out = simulate(jobs, now, sims, {c["player"] for found in why.values() for c in found})
    DONE.update((p["espn"], c["player"], c["seen"]) for p in out for c in why[p["espn"]])
    return [{**p, "why": why[p["espn"]]} for p in out]


def kickoffs(pages, path=ROOT / "data" / "schedule.js"):
    """{game: kickoff on the site's schedule now}, because late-season games get their times late."""
    now = coming(path)
    return {p["game"]: iso(now[str(p["espn"])]) for p in pages if str(p["espn"]) in now}


def results(pages, fresh=True):
    """{(game, player id, stat): what happened}. The home margin is under ("", SPREAD) and ("", ML), the total under ("", TOTAL).

    A player who never took the field is left out. So a game is only given once its snap counts are in: before that everyone would look absent.
    """
    import polars as pl
    from sim.backtest.props import actuals
    from sim.ingest import build as store_of, nflverse
    from sim.ingest.store import Store
    from sim.live import plan_season
    if not pages:
        return {}
    c, at = pl.col, datetime.now(UTC).replace(microsecond=0)
    if fresh:
        season = plan_season(at)
        nflverse.download([season], season)
        store_of.build([season], at, False, None).save()
    store, games = Store(), [p["game"] for p in pages]
    done = store.table("results").filter(c("game_id").is_in(games)).join(store.table("snaps"), on="game_id", how="semi").join(store.table("player_week"), on="game_id", how="semi")
    out = {}
    for g, h, a in done.select("game_id", "home_score", "away_score").iter_rows():
        out |= {(g, "", "SPREAD"): h - a, (g, "", "ML"): h - a, (g, "", "TOTAL"): h + a}
    for g, who, stat, value in actuals(store, sorted({p["season"] for p in pages})).filter(c("game_id").is_in(done["game_id"].to_list())).select("game_id", "gsis_id", "stat", "value").iter_rows():
        out[g, who, stat] = value
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--at", help="pick the games due at this time, still using what is known now")
    ap.add_argument("--sims", type=int, default=SIMS)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    now = utc(a.at) if a.at else datetime.now(UTC).replace(microsecond=0)
    a.out.mkdir(parents=True, exist_ok=True)
    for page in make(now, sims=a.sims):
        (a.out / f"{page['game']}.json").write_text(json.dumps(page, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
