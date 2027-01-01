"""Simulates coming NBA games when they are due, and publishes the results to data/sim-nba. The scheduled workflow runs this.

    python -m nba.live                          simulate what is due into nba/cache/out and stop
    python -m nba.live --all                    every game with a line in the next day and a half, due or not
    python -m nba.live --minutes 320 --publish  stay for the games in the next 320 minutes, and push each result

A game is simulated once its betting line is out, again on the day, and a last time when both starting lineups are announced. In between,
only the games with a player whose availability changed are simulated again (news/changes.py). Only
--publish touches git, and only inside GitHub Actions. The NFL runs in sim/live.py use other files and another queue.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from collections import Counter, namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path

from news import changes, effects
from sim import lineups, lists

ROOT = Path(__file__).resolve().parents[1]
DATA, OUT = ROOT / "data" / "sim-nba", ROOT / "nba" / "cache" / "out"
LIVE = True  # set to False to stop publishing; the repository variable SIM_LIVE "false" stops it at once
SIMS = 10_000
SLOTS = tuple(timedelta(hours=h) for h in (36, 10, 3))  # before the tip
LINEUPS, LATEST = timedelta(minutes=34), timedelta(minutes=4)  # when to look for lineups, and when it is too late to publish
GIVE_UP = timedelta(minutes=12)  # without lineups by now, run once more on the latest news
LOOK = timedelta(minutes=4)
CHECK = timedelta(minutes=30)  # how often a waiting run starts the watch for missed runs
REACH = timedelta(hours=6)  # stay for games this far ahead
LINES_OLD = timedelta(minutes=90)  # lines read longer ago say nothing about who the book still lists
# Games last simulated before this run once more. After a fix that changes forecasts, set it to the time the fix went live.
REDO = datetime(2026, 12, 27, 17, 26, 3, tzinfo=timezone.utc)  # how a player's status is read (PR 152)
KEEP = timedelta(days=3)  # long enough to be graded the next day
EMPTY = {"schema": 1, "sample": False, "games": []}
Job = namedtuple("Job", "game kind")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_index(folder):
    f = folder / "index.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {**EMPTY, "games": []}


# ---- what is due

def due(games, index, at, lineups_out, news=None):
    """The games to simulate now. `lineups_out(game)` is only asked close to the tip. news is {ESPN id: changes} from news.changes.pending."""
    done, jobs = {int(g["espn"]): g for g in index["games"]}, []
    for g in games:
        left, old = g["tip"] - at, done.get(g["game_id"])
        if g["spread"] is None or left <= LATEST:
            continue
        last = utc(old["as_of"]) if old else None
        if left <= LINEUPS and not (old and old["lineups"]):
            if lineups_out(g):
                jobs.append(Job(g, "lineups"))
                continue
            if left <= GIVE_UP and (last is None or last < g["tip"] - LINEUPS):
                jobs.append(Job(g, "late"))
                continue
        slots = [g["tip"] - s for s in SLOTS if g["tip"] - s <= at]
        if slots and (last is None or last < max(slots)):
            jobs.append(Job(g, "planned"))
        elif last and (news or {}).get(str(g["game_id"])):
            # The newest change is part of the kind, so a failed try doesn't stop later news.
            jobs.append(Job(g, "news " + max(c["seen"] for c in news[str(g["game_id"])])))
        elif last and last < REDO <= at:
            jobs.append(Job(g, "redo"))
    return jobs


def next_look(games, index, at):
    """When something may next be due, or None if no game is close."""
    done, times = {int(g["espn"]): g for g in index["games"]}, []
    for g in games:
        old = done.get(g["game_id"])
        if g["tip"] - at <= LATEST or old and old["lineups"]:
            continue
        times.append(max(g["tip"] - LINEUPS, at + LOOK))
        times += [t for t in (g["tip"] - s for s in SLOTS) if t > at]
    return min(times, default=None)


# ---- simulating

def problems(main):
    """Why a result must not be published, or an empty list."""
    out, m = [], main["meta"]
    for w in ("home", "away"):
        if (n := sum(p["team"] == w for p in main["players"])) < 7:
            out.append(f"only {n} players for {m[w]['abbr']}")
    if abs(main["margin"]["mean"] - m["market"]["home_by"]) > 2.5 or abs(main["total"]["mean"] - m["market"]["total"]) > 4:
        out.append(f"margin {main['margin']['mean']} and total {main['total']['mean']} are far from the line")
    if utc(m["as_of"]) >= utc(m["kickoff"]):
        out.append("not from before the tip")
    return out


def one(task):
    from . import export
    x, kw = task
    try:
        began = time.time()
        main, row, replay, record = export.build(x, **kw)
        bad = problems(main)
        return x[0]["game_id"], None if bad else (main, row, replay, record), "; ".join(bad) or f"{main['meta']['sims']:,} sims in {time.time() - began:.0f}s"
    except Exception:
        return x[0]["game_id"], None, traceback.format_exc(limit=4)


def lines_fresh(read, at):
    """Whether lines read at `read` are new enough to show whom the book still lists."""
    from .feed import moment
    seen = moment(read) if read else None
    return bool(seen) and at - seen <= LINES_OLD


def saw(rows, facts):
    """One team's rows of `inputs.who`: everyone this run took as available, in the order feed.available gave them."""
    return [[r["player"], r["name"], r["pos"], facts[r["player"]]["chance"], facts[r["player"]].get("first")] for r in rows]


def expected(state, team, facts, told, second, games, season_type):
    """The facts to simulate with. Before a team has reported, some of its men on no list will sit out too (nba/early.py). Not in the play-in or the playoffs, where hardly anyone is rested, and not once the starters are marked.
    `facts` itself, with the chances by status, is what the site shows and the record keeps."""
    from . import early, features
    if told or (season_type or 2) != 2 or any(f.get("first") is not None for f in facts.values()):
        return facts
    return early.chances(state, team, facts, second, games)


def prepare(games, at):
    """Everything known about each game right now: [(game, sides, context), extra facts, who is out, prop lines, what `export.build` takes as extras]."""
    from . import early, feed, features, first, health, ingest
    seasons = range(ingest.CURRENT - 2, ingest.CURRENT + 1)
    ingest.download(seasons, names=("players", "schedule"))
    known = features.load([ingest.CURRENT])[0]
    extra = feed.finished(at, set(known["game_id"].to_list()))
    state, _ = features.latest(seasons, extra, features.postseason(games))
    hurt, (props_at, board) = feed.injuries(), feed.board()
    reads = feed.read_times()
    try:
        near = feed.close(at)
    except Exception as e:  # without it only a finished game counts as the night before, as in the state
        print(f"::warning::the games in between were not read: {type(e).__name__}", flush=True)
        near = []
    played = Counter(t for x in [*known.iter_rows(named=True), *(x for x, _ in extra)] if x["season"] == ingest.CURRENT for t in (x["home_id"], x["away_id"]))
    try:
        ingest.download([ingest.CURRENT], names=("pbp",))
        starts = first.current(ingest.CURRENT)
    except Exception:  # first basket chances are an extra: without them the games still go out
        print(f"::warning::no first basket chances: {traceback.format_exc(limit=2)}", flush=True)
        starts = None
    out = []
    for g in games:
        lines, sides, facts, missing, reports, who, told = board.get(g["game_id"], {}), [], {}, {}, {}, {}, {}
        read = reads.get(g["game_id"], props_at)
        # A book drops a player's props when he is ruled out, so only a fresh board can tell who it still expects to play.
        offered = lines if lines_fresh(read, at) else {}
        if lines and not offered:
            print(f"::warning::{g['away']['abbr']} at {g['home']['abbr']}: the book's lines were last read {read}, so they don't count as a sign of who plays", flush=True)
        for w in ("home", "away"):
            team = g[w + "_id"]
            rows, more, gone = feed.available(g, team, hurt, offered)
            told[w] = feed.reported(g[w]["abbr"], g["tip"], at)
            # A game that is still to come, or still on, can be the night before this one.
            between = any(team in (x["home_id"], x["away_id"]) and timedelta(0) < g["tip"] - x["tip"] < early.SECOND for x in near)
            second = between or team in state.last and g["tip"] - state.last[team] < early.SECOND
            feats = state.expected(g, team, rows, expected(state, team, more, told[w], second, played[team], g.get("season_type")))
            if between:
                feats = [f | {"back_to_back": True} for f in feats]
            usual = state.regulars(team)
            missing[w] = sorted(({**o, "usual": usual.get(o["player"], 0.), "per_game": state.per_game(o["player"], ingest.CURRENT)} for o in gone), key=lambda o: -o["usual"])
            sides.append((team, rows, feats)); facts |= more
            who[w] = saw(rows, more)
            reports |= health.seen({r["player"] for r in rows} | {o["player"] for o in gone}, hurt, more, lines, iso(at), g["tip"].astimezone(feed.EASTERN).date().isoformat())
        context = [(t, state.team(state.made, t), state.team(state.allowed, t)) for t, _, _ in sides]
        # Lines from before a regular was ruled out would hold his teammates where they were.
        old = {f["player"] for w, (_, _, feats) in zip(("home", "away"), sides) if w in changes.outdated("nba", g["game_id"], DATA, at) for f in feats}
        lines = {k: v for k, v in lines.items() if k[0] not in old}
        out.append(((g, sides, context), facts, missing, lines, {"starts": starts, "prices": feed.specials(g["game_id"]), "health": reports, "props_at": read, "who": who, "told": told}))
    print(f"{len(known)} games in the release files, {len(extra)} newer ones from ESPN", flush=True)
    return out, props_at


def simulate(jobs, folder, sims=SIMS, workers=None):
    """Simulates the jobs into `folder` and returns the index entries that worked."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    from . import export, players
    at = now()
    ready, props_at = prepare([j.game for j in jobs], at)
    p, trust = players.params(), export.load_trust()
    tasks = [(x, dict(p=p, facts=facts, outs=outs, lines=lines, at=iso(at), sims=sims, seed=x[0]["game_id"] % 2 ** 31, trust=trust, versions={"code": os.environ.get("GITHUB_SHA", "")[:7]}, **extras)) for x, facts, outs, lines, extras in ready]
    done = []
    with ProcessPoolExecutor(min(workers or os.cpu_count(), len(tasks)), mp_context=get_context("spawn")) as pool:
        for (game, result, note), job in zip(pool.map(one, tasks), jobs):
            print(f"{job.game['away']['abbr']} at {job.game['home']['abbr']} ({job.kind}): {note}", flush=True)
            if result and now() < job.game["tip"]:
                save(folder, *result)
                row = result[1]
                done.append(row)
    return done


def save(folder, main, row, replay, record):
    from sim.export.game import write
    write(folder / row["file"], main)
    write(folder / row["replay"], replay)
    write(folder / "past" / f"{row['espn']}.json", {**record, "game": row["game"], "tip": row["kickoff"], "home": row["home"]["abbr"], "away": row["away"]["abbr"]})


# ---- the published folder

def kept(old, new):
    """What earlier runs knew and what this one did, cut to the first run that had props and the newest.
    Only nba.challenger.shadow reads it, so a fault here leaves it as it was and the run goes on."""
    try:
        every = (old or []) + (new or [])
        first = next((e for e in every if e.get("props")), None)
        return [e for e in (first,) if e is not None and e is not every[-1]] + every[-1:]
    except Exception:
        print(f"::warning::inputs not merged: {traceback.format_exc(limit=2)}", flush=True)
        return new or old


def take(rows, source, target, at):
    """Brings simulated games into the site's folder. Nothing is published after the tip, and finished games move to the list of their day."""
    from . import health
    index = read_index(target)
    for row in rows:
        if utc(row["kickoff"]) <= at:
            continue
        for name in (row["file"], row["replay"], f"past/{row['espn']}.json"):
            new, old = json.loads((source / name).read_text(encoding="utf-8")), target / name
            if name.startswith("past"):
                # The first line and chance we published stay, to see later whether lines moved our way.
                before = json.loads(old.read_text(encoding="utf-8")) if old.exists() else {}
                new["first"] = {k: [new["as_of"], v[0], v[4]] for k, v in new["props"].items()} | before.get("first", {})
                new["health"] = health.merge(before.get("health", {}), new.get("health", {}), new["as_of"])
                if inputs := kept(before.get("inputs"), new.get("inputs")):
                    new["inputs"] = inputs
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_text(json.dumps(new, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        index["games"] = [g for g in index["games"] if g["game"] != row["game"]] + [row]
    lists.shelve(target, index, [g for g in index["games"] if utc(g["kickoff"]) < at - KEEP])
    index["games"].sort(key=lambda g: (g["kickoff"], g["game"]))
    target.mkdir(parents=True, exist_ok=True)
    (target / "index.json").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


# ---- the loop

def anything_due(games, index, at, news=None):
    """Whether a run starting now has something to do or a game to wait for."""
    look = next_look(games, index, at)
    return bool(due(games, index, at, lambda g: True, news)) or bool(look and look - at <= REACH)


def code_version():
    """The code on disk. sync() can bring in newer code while a run waits, and a run must not mix the two."""
    return subprocess.run(["git", "rev-parse", "HEAD:nba", "HEAD:sim", "HEAD:feeds", "HEAD:picks", "HEAD:phone", "HEAD:news", "HEAD:matchups"], cwd=ROOT, capture_output=True, text=True).stdout


def loop(minutes, work, state, lineups_out, clock=now, sleep=time.sleep, version=lambda: "", idle=lambda: None, failed=None, news=None, arrived=None):
    """Does what is due, then waits for the next lineups. Returns True when a fresh run should take over: games are still ahead as
    this run's time ends, or the code changed while it waited. idle() is called every half hour of waiting. `failed` counts the tries that failed.
    news(now) returns the changes for `due`, read again every 10 minutes, and at once when arrived() says that there are new ones."""
    end, began = clock() + timedelta(minutes=minutes), version()
    failed, rested = {} if failed is None else failed, clock()
    while True:
        games, index = state(clock())
        if version() != began:
            print("the code changed, so a fresh run takes over", flush=True)
            return True
        jobs = [j for j in due(games, index, clock(), lineups_out, news(clock()) if news else None) if failed.get((j.game["game_id"], j.kind), 0) < 2]
        if jobs:
            try:
                good = {int(r["espn"]) for r in work(jobs)}
            except Exception:  # one bad download must not end a run that later games are waiting for
                traceback.print_exc()
                good = set()
            for j in jobs:
                if j.game["game_id"] not in good:
                    failed[j.game["game_id"], j.kind] = failed.get((j.game["game_id"], j.kind), 0) + 1
            if good:
                continue
        look = next_look(games, index, clock())
        if not minutes or look is None or look - clock() > REACH:
            return False
        if max(look, clock() + LOOK) > end:
            return True
        until = max(look, clock() + LOOK)
        if news and until > clock() + changes.LOOK:
            # A game made minutes ago waits for news.changes.SPACING, so look when that is over.
            until = min([clock() + changes.LOOK, *changes.settled([utc(g["as_of"]) for g in index["games"]], clock())])
            if clock() >= rested + CHECK:
                idle()
                rested = clock()
        print(f"waiting until {iso(until)}", flush=True)
        while (left := until - clock()) > timedelta(0):
            if left >= CHECK:
                idle()
            sleep(min(left, changes.POLL if arrived else CHECK).total_seconds())
            if arrived and arrived():
                print("new news", flush=True)
                break


def refresh_whatif(seconds=240):
    """Rebuilds the files for a game between any two teams with any players (nba/whatif.py). An extra: if it fails, the last ones stay."""
    from sim.live import publish, sh
    new, target = OUT / "whatif", DATA / "whatif"
    try:
        shutil.rmtree(new, ignore_errors=True)
        sh(sys.executable, "-m", "nba.whatif", "--out", str(OUT), timeout=seconds)
        teams = json.loads((new / "index.json").read_text(encoding="utf-8"))["teams"]
        if len(teams) != 30 or not all((new / f"{t}.json").exists() for t in teams) or not (new / "model.json").exists():
            raise ValueError("some teams are missing")
        return publish("Update NBA what-if matchups", lambda: shutil.copytree(new, target, dirs_exist_ok=True), ("data/sim-nba/whatif",))
    except Exception as e:
        print(f"::warning::the NBA what-if matchups were not updated: {e}", flush=True)
        return False


def main():
    from . import feed
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=0)
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--sims", type=int, default=SIMS)
    ap.add_argument("--anything-due", action="store_true", help="only say whether there is work, for the workflow")
    a = ap.parse_args()
    if a.anything_due:
        index = read_index(DATA)
        return print(f"work={'true' if LIVE and anything_due(feed.upcoming(now()), index, now(), lineups.with_reruns('nba', changes.safe('nba', index['games'], DATA, now()), now())) else 'false'}")
    if a.publish:
        if os.environ.get("GITHUB_ACTIONS") != "true" or not LIVE:
            raise SystemExit("--publish throws away uncommitted changes, so it only runs inside GitHub Actions while LIVE is True")
        from phone import news
        from picks import save as picks
        from sim.live import optional, publish, refresh_matchups, start_watch, sync

    def work(jobs):
        if a.publish:
            sync()
            optional("node", "update_props.mjs")  # fresh prop lines to read; publish() drops these files again
        rows = simulate(jobs, OUT, a.sims)
        if rows and a.publish:
            odds = picks.fetch_odds("nba", [r["espn"] for r in rows])

            def change():
                news.note("nba", rows, OUT, DATA)
                effects.record("nba", rows, OUT, DATA)
                take(rows, OUT, DATA, now())
                lineups.tried("nba", rows, now())
                picks.publish("nba", rows, odds)
            publish(f"Update NBA simulations for {len(rows)} game{'s' if len(rows) != 1 else ''}", change, ("data/sim-nba", "data/picks/nba", "data/alerts/nba.json"))
            refresh_matchups("nba", 180)
            refresh_whatif()
        elif rows:
            take(rows, OUT, OUT / "site", now())
        return rows

    def state(at):
        if a.publish:
            sync()
        return feed.upcoming(at), read_index(DATA if a.publish else OUT / "site")

    if a.all:
        jobs = [Job(g, "by hand") for g in state(now())[0] if g["spread"] is not None]
        ok = not jobs or len(work(jobs)) == len(jobs)
        if a.publish:
            picks.stop_if_lost()
        sys.exit(0 if ok else 1)
    failed, arrived = {}, changes.Arrivals("nba")

    def told(at):
        arrived.mark()
        return lineups.with_reruns("nba", changes.safe("nba", read_index(DATA)["games"], DATA, at), at)
    again = loop(a.minutes, work, state, feed.lineups_out, **(dict(version=code_version, idle=start_watch, news=told, arrived=arrived) if a.publish else {}), failed=failed)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"again={'true' if again else 'false'}\n")
    if lost := sorted(f"{game} ({kind})" for (game, kind), n in failed.items() if n >= 2):
        print(f"::error::not simulated after 2 tries (ESPN game id and kind of run): {', '.join(lost)}")
        sys.exit(1)
    if a.publish:
        picks.stop_if_lost()


if __name__ == "__main__":
    main()
