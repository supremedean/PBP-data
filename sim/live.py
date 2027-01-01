"""Simulates every coming game that is due, and publishes the result. The scheduled workflow runs this.

    python -m sim.live                          simulate what is due into sim/cache/out and stop
    python -m sim.live --games 2026_17_BUF_NE   these games now, due or not (or --all for the coming week)
    python -m sim.live --minutes 320 --publish  stay for the pregame runs in the next 320 minutes, and push each result

GitHub often starts scheduled runs hours late, so a run that finds a pregame time in the next 11 hours waits for it instead of
relying on another start. It waits for a daily or evening run in the next 5 hours too. While it waits it hears within seconds of news,
and simulates only the games whose players' availability changed. Only --publish touches git.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import zlib
from datetime import datetime, timedelta
from multiprocessing import get_context
from pathlib import Path

from matchups import track
from news import changes, effects

from . import lineups, lists, plan, prices
from .timeutil import UTC, iso, utc

ROOT = Path(__file__).resolve().parents[1]
DATA, OUT = ROOT / "data" / "sim", ROOT / "sim" / "cache" / "out"
MATCHUPS = ROOT / "sim" / "cache" / "matchups"
KEEP = timedelta(days=4)            # how long a finished game stays in the list with its replay
MARGIN = timedelta(minutes=12)      # time a pregame run needs to finish
REACH = timedelta(hours=11)         # wait for pregame times this far ahead, so an 8 am run on a game day covers the night game
NEAR = timedelta(hours=5)           # what one run can wait for by itself
TRIES = 2
BREATH = timedelta(minutes=1)       # before trying again after a crash, such as a download that failed
SITE_JOB = "update-pbp.yml"         # the site's own update job, which GitHub should start every 4 hours
SITE_OVERDUE = timedelta(hours=5)
FIRST_TD_JOB = "firsttd.yml"        # the first touchdown model, which must also run once inactives are out
WATCH_JOB = "watch-runs.yml"        # looks for missed and failed runs, see sim/watch.py
CHECK = timedelta(minutes=30)       # how often a waiting run looks at the site's job and starts the watch
LEAST_PLAYERS = 6                   # a team with fewer projected players means its roster was missing
EMPTY = {"schema": 1, "sample": False, "games": []}


def now():
    return datetime.now(UTC).replace(microsecond=0)


def sh(*command, check=True, **k):
    print("$", " ".join(command), flush=True)
    return subprocess.run(command, cwd=ROOT, check=check, text=True, **k)


# ---- simulating

def seed_of(game_id):
    """The same game keeps its seed, so changes between runs come from the inputs."""
    return zlib.crc32(game_id.encode()) % 2 ** 31


def problems(main):
    """Why a result must not be published, or an empty list."""
    out = []
    for w in ("home", "away"):
        team = [p for p in main["players"] if p["team"] == w and p["pos"] != "K"]
        if len(team) < LEAST_PLAYERS or not any(p["pos"] == "QB" for p in team):
            out.append(f"only {len(team)} players for {main['meta'][w]['abbr']}")
    if utc(main["meta"]["as_of"]) >= utc(main["meta"]["kickoff"]):
        out.append("not from before kickoff")
    return out


SHARED = {}


def start_worker(at, season):
    from .ingest.store import Store
    from .project import Models
    store = Store()
    SHARED.update(store=store, at=at, models=Models(store.view(at), season))


def doubts(main):
    """sim/doubts.py on a finished file. Only a note for the log, so a fault in it must not cost the game."""
    from .doubts import far
    try:
        return far(main)
    except Exception as e:
        return [f"could not be checked ({type(e).__name__}: {e})"]


def one(task):
    """Simulates one game into a scratch folder. Returns its list entry, or the reason there is none."""
    from .export import game as files
    from .export.__main__ import export
    game_id, sims, replay, notes, folder = task
    try:
        began = time.time()
        main, row, _, missed = export(SHARED["store"], game_id, SHARED["at"], sims, seed_of(game_id), folder, SHARED["models"])
        if bad := problems(main):
            return game_id, None, "; ".join(bad)
        main["meta"]["versions"] |= notes["versions"]
        if notes["inactives"]:
            main["meta"]["inactives"] = notes["inactives"]
        files.write(folder / row["file"], main)
        if not replay:
            (folder / row["replay"]).unlink()
        return game_id, {**row, "inactives": bool(notes["inactives"]), "replay": row["replay"] if replay else None}, f"{sims:,} sims in {time.time() - began:.0f}s, {len(missed)} listed players without a projection" + "".join(f"\n  far from the books: {x}" for x in doubts(main))
    except Exception:
        return game_id, None, traceback.format_exc(limit=3)


def build_store():
    """Fresh inputs, plus what only exists for coming games. Returns the notes for each game's file."""
    import polars as pl
    from .ingest import build, live, nflverse
    from .ingest.ids import IdMap
    at = now()
    season = plan_season(at)
    seasons = range(season - 6, season + 1)
    versions = nflverse.download(seasons, season)
    store = build.build(seasons, at, True, None)
    old_sky = live.keep_forecasts(store, DATA, at)
    filled = live.carry_rosters(store, at)
    soon = store.table("schedule").filter((pl.col("kickoff") > at) & (pl.col("kickoff") < at + timedelta(minutes=100)))
    ids = IdMap(nflverse.read("players"), nflverse.read("rosters", season)).espn
    fresh = live.fresh_news()
    sheets, dropped = live.confirmed(live.current(live.sheets(soon["espn"].to_list()), fresh, dict(soon.select("espn", "kickoff").iter_rows()), at), fresh)
    listed = ROOT / "data" / "props.json"
    listed = json.loads(listed.read_text(encoding="utf-8")) if listed.exists() else {}
    homes = {g["espn"]: (g["home_team"], g["away_team"]) for g in soon.iter_rows(named=True)}
    sheets = live.with_passers(sheets, live.listed_passers(listed, list(sheets)), homes, fresh)
    found = live.add_sheets(store, sheets, ids, at)
    saved = {**live.read_news(DATA / "injuries"), **(fresh or {})}
    live.keep_news(store, saved, ids)
    news = live.add_news(store, saved, ids, at)
    week = store.table("schedule").filter((pl.col("kickoff") > at) & (pl.col("kickoff") < at + plan.AHEAD + timedelta(days=1)) & ~pl.col("game_id").is_in(list(found)))
    lost = live.add_passers(store, live.listed_passers(listed, week["espn"].to_list()), ids, at)
    store.save()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    # The exporter reads this for the versions in each game file.
    (store.root / "meta.json").write_text(json.dumps({"built": at.isoformat(), "seasons": f"{seasons[0]}-{season}", "sources": versions}, indent=1, sort_keys=True))
    print(f"store built in {(now() - at).seconds}s, {filled} rosters carried forward, {news} injury reports newer at ESPN, inactives known for {sorted(found) or 'no games'}, {dropped} listed as inactive but not on the injury page, no new forecast for {old_sky or 'no games'}", flush=True)
    return at, season, {"code": commit}, found, lost


def plan_season(at):
    from .snapshot import season_of
    return season_of(at)


def ids_of(espn):
    import polars as pl
    from .ingest.store import Store
    d = Store().table("schedule").filter(pl.col("espn").is_in(list(espn)))
    return {e: (g, k) for e, g, k in d.select("espn", "game_id", "kickoff").iter_rows()}


def simulate(jobs, out=OUT, workers=None):
    """Runs the jobs and updates `out`. Returns {espn: list entry} for the ones that worked."""
    at, season, versions, found, lost = build_store()
    known, scratch, done = ids_of(j.espn for j in jobs), out.with_name("scratch"), {}
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    tasks, back = [], {}
    for j in sorted(jobs, key=lambda j: j.kickoff):
        game_id, kickoff = known.get(j.espn, (None, None))
        if not game_id or at >= min(kickoff, j.kickoff):
            print(f"{j.espn}: not on the nflverse schedule, or already started")
            continue
        if game_id in lost:
            print(f"{game_id}: not simulated, because DraftKings expects a quarterback we can't place: {', '.join(lost[game_id])}")
            continue
        back[game_id] = (j, min(kickoff, j.kickoff))
        tasks.append((game_id, j.sims, j.replay, {"versions": versions, "inactives": found.get(game_id)}, scratch))
    if not tasks:
        return done
    workers = min(workers or os.cpu_count(), len(tasks))
    # One thread each: the games themselves are what runs side by side.
    os.environ.update(POLARS_MAX_THREADS="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    index = read_index(out)
    with get_context("spawn").Pool(workers, start_worker, (at, season)) as pool:
        for game_id, row, note in pool.imap_unordered(one, tasks):
            job, kickoff = back[game_id]
            if row and now() >= kickoff:
                row, note = None, "kicked off while it was being simulated, so it is not published"
            print(f"{game_id} {job.kind}: {note}", flush=True)
            if row:
                done[job.espn] = take(row, scratch, out, index)
    write_index(out, index, now())
    return done


# ---- the published folder

def read_index(folder):
    f = folder / "index.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else dict(EMPTY, games=[])


def take(row, source, target, index):
    """Brings one game's files and list entry into `target`, keeping an older replay when there is no new one."""
    old = next((g for g in index["games"] if g["game"] == row["game"]), {})
    for name in filter(None, (row["file"], row["replay"])):
        if (source / name).exists():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target / name)
    from .export.rerun import same_format  # here, because planning runs without NumPy
    tables = Path(row["file"]).with_name("engine.json")
    if (source / tables).exists() and not same_format(target / tables):
        # What the page replays games with. It hardly changes within a week, so the first run's file stays.
        shutil.copyfile(source / tables, target / tables)
    keep_first(target / row["file"])
    row = {**row, "replay": row["replay"] or old.get("replay")}
    index["games"] = [g for g in index["games"] if g["game"] != row["game"]] + [row]
    return row


def keep_first(file):
    """Notes each prop's line and our chance of the over the first time both exist. Later runs overwrite the game file, but
    whether lines moved toward us can only be judged on what we said before they moved."""
    main, notes = json.loads(file.read_text(encoding="utf-8")), file.with_name("first.json")
    kept = json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else {}
    mine = kept.setdefault(main["meta"]["game"], {})
    for p in main["players"]:
        for stat, d in p["stats"].items():
            line = d.get("line")
            if line and line["push"] < 1:
                mine.setdefault(f"{p['id']}|{stat}", [main["meta"]["as_of"], line["value"], round(line["over"] / (1 - line["push"]), 4)])
    notes.write_text("{\n" + ",\n".join(f"{json.dumps(g)}:{json.dumps(kept[g], separators=(',', ':'))}" for g in sorted(kept)) + "\n}\n", encoding="utf-8")


def write_index(folder, index, at):
    """Moves finished games to the list of their week. Their main files stay for grading and looking back; their replays go."""
    lists.shelve(folder, index, [g for g in index["games"] if utc(g["kickoff"]) < at - KEEP])
    index["games"].sort(key=lambda g: (g["kickoff"], g["game"]))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.json").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def copy(source, target, rows):
    """Brings simulated games into the repo's folder. Skips any that started since, so nothing is published after kickoff."""
    index, at = read_index(target), now()
    for row in rows:
        if utc(row["kickoff"]) <= at:
            print(f"{row['game']}: kicked off before it could be published")
        else:
            take(row, source, target, index)
    write_index(target, index, at)


# ---- git, only with --publish

def only_in_actions():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("--publish throws away uncommitted changes, so it only runs inside GitHub Actions")
    if not plan.LIVE:
        raise SystemExit("publishing is switched off: LIVE is False in sim/plan.py")


def sync():
    """The newest site data and code. Anything uncommitted here is a download we can repeat."""
    for i in range(TRIES + 1):
        if sh("git", "fetch", "-q", "origin", "main", check=i == TRIES).returncode == 0:
            break
        time.sleep(5 * (i + 1))
    sh("git", "reset", "-q", "--hard", "origin/main")


def publish(message, change, paths=("data/sim",), tries=4):
    """Applies change() on top of the newest main and pushes. The site's own update job pushes too, so a refused push starts over."""
    for i in range(tries):
        sync()
        change()
        sh("git", "add", *paths)
        if sh("git", "diff", "--staged", "--quiet", check=False).returncode == 0:
            return False
        sh("git", "commit", "-q", "-m", message)
        if sh("git", "push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            return True
        time.sleep(3 * (i + 1))
    raise RuntimeError("could not push after several tries")


def optional(*command, seconds=240):
    """A step we can do without: if it fails or hangs, the last saved data stays in use."""
    try:
        sh(*command, check=False, timeout=seconds)
    except subprocess.TimeoutExpired:
        print("gave up after", seconds, "seconds")


def snapshot():
    optional(sys.executable, "-m", "sim.snapshot")


def refresh():
    """New lines and injury reports, as the site's update job gets them."""
    optional("node", "update_props.mjs")
    snapshot()


def refresh_matchups(league, seconds=600):
    """Rebuilds the Matchups page's file from the games on the site. It is an extra: if it fails, the last one stays and the games are already out."""
    file, target = MATCHUPS / f"{league}.json", ROOT / "data" / "matchups" / f"{league}.json"
    try:
        file.unlink(missing_ok=True)
        sh(sys.executable, "-m", "matchups.lists", league, "--out", str(MATCHUPS), timeout=seconds)
        found = json.loads(file.read_text(encoding="utf-8"))
        if not found["rows"]:
            return False

        def change():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
            track.save(league, found, now())
        return publish(f"Update {league.upper()} matchups", change, ("data/matchups",))
    except Exception as e:
        print(f"::warning::the {league.upper()} matchups were not updated: {e}", flush=True)
        return False


def refresh_whatif(seconds=600):
    """Rebuilds the numbers for a game between any two teams (sim/whatif.py). An extra too: if it fails, the last ones stay."""
    file = OUT / "whatif.json"
    try:
        for x in (file, file.with_name("whatif-players.json")):
            x.unlink(missing_ok=True)
        file.parent.mkdir(parents=True, exist_ok=True)
        sh(sys.executable, "-m", "sim.whatif", "--out", str(file), timeout=seconds)
        if len(json.loads(file.read_text(encoding="utf-8"))["teams"]) != 32:
            raise ValueError("some teams are missing")
        players = file.with_name("whatif-players.json")    # the same teams with every player, for the games visitors play with someone in or out
        if len(json.loads(players.read_text(encoding="utf-8"))["teams"]) != 32:
            raise ValueError("some teams are missing")
        return publish("Update what-if matchups", lambda: [shutil.copyfile(x, DATA / x.name) for x in (file, players)], ("data/sim/whatif.json", "data/sim/whatif-players.json"))
    except Exception as e:
        print(f"::warning::the what-if matchups were not updated: {e}", flush=True)
        return False


def publish_games(rows):
    from phone import news
    from picks import save as picks
    odds = picks.fetch_odds("nfl", [r["espn"] for r in rows])

    def change():
        news.note("nfl", rows, OUT, DATA)
        effects.record("nfl", rows, OUT, DATA)
        copy(OUT, DATA, rows)
        lineups.tried("nfl", rows, now())
        picks.publish("nfl", rows, odds)
        # Our sightings of lines and injuries were dropped by the reset, so look again on top of the newest files.
        snapshot()
    return publish(f"Update simulations for {len(rows)} game{'s' if len(rows) != 1 else ''}", change, ("data/sim", "data/picks/nfl", "data/alerts/nfl.json"))


# ---- the loop

def start_site_job(at, run=sh):
    """Starts the site's update job if its newest run, in any state, is over 5 hours old. So it never starts one twice in a row."""
    try:
        newest = run("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/{SITE_JOB}/runs?per_page=1",
                     "--jq", ".workflow_runs[0].created_at", capture_output=True, timeout=60).stdout.strip()
        if at - utc(newest) <= SITE_OVERDUE:
            return False
        run("gh", "workflow", "run", SITE_JOB, "--ref", "main", timeout=60)
        print(f"started the site's update job, last run {newest}", flush=True)
        return True
    except Exception as e:   # the simulator must go on without it
        print(f"could not check the site's update job: {e}", flush=True)
        return False


def start_first_td(jobs, run=sh):
    """Starts the first touchdown model after a pregame run or one for news, because GitHub's own scheduled starts can come after kickoff."""
    if not any(j.kind in ("pregame", "news") for j in jobs):
        return False
    try:
        run("gh", "workflow", "run", FIRST_TD_JOB, "--ref", "main", timeout=60)
        return True
    except Exception as e:   # the simulator must go on without it
        print(f"could not start the first touchdown model: {e}", flush=True)
        return False


def start_watch(run=sh):
    """Has the watch look at every run now. GitHub drops many of its own scheduled starts, but not the ones a run asks for."""
    try:
        run("gh", "workflow", "run", WATCH_JOB, "--ref", "main", timeout=60)
    except Exception as e:   # the simulator must go on without it
        print(f"could not start the watch: {e}", flush=True)


def code_version():
    """The code on disk. sync() can bring in newer code while a run waits, and a run must not mix the two."""
    return subprocess.run(["git", "rev-parse", "HEAD:sim", "HEAD:feeds", "HEAD:picks", "HEAD:phone", "HEAD:news", "HEAD:matchups"], cwd=ROOT, capture_output=True, text=True).stdout


def loop(minutes, work, state, clock=now, sleep=time.sleep, idle=lambda at: None, version=lambda: "", failed=None, news=None, arrived=None):
    """Does what is due, then waits for the next pregame time, and does any daily or evening run that comes up on the way.

    work(jobs) returns the games that worked. state(now) returns the plan's games. GitHub ends a job after six hours, so
    when the next pregame time is too late for this run, it waits until a fresh run could reach it and returns True: start one.
    It also returns True when the code changed while it waited. idle(now) is called every half hour of waiting.
    `failed` counts the tries that failed, by game and planned time. news(now) returns the changes for plan.due, read again every 10 minutes,
    and at once when arrived() says that there are new ones.
    """
    end, began, began_at = clock() + timedelta(minutes=minutes), version(), clock() - CHECK
    failed, rested = {} if failed is None else failed, began_at
    while True:
        games = state(clock())
        if version() != began:
            print("the code changed, so a fresh run takes over", flush=True)
            return True
        jobs = [j for j in plan.due(games, clock(), news(clock()) if news else None) if failed.get((j.espn, j.slot), 0) < TRIES]
        if jobs:
            try:
                good = work(jobs)
            except Exception:   # one bad download must not end a run that later games are waiting for
                traceback.print_exc()
                good = {}
                sleep(BREATH.total_seconds())
            for j in jobs:
                if j.espn not in good:
                    failed[(j.espn, j.slot)] = failed.get((j.espn, j.slot), 0) + 1
            continue
        at = clock()
        ahead = plan.next_pregame(games, at)
        planned = plan.next_planned(games, at)
        if not minutes or planned is None:
            return False
        if ahead is None or ahead - at > REACH:
            # No pregame time to wait for, but a daily or evening run this close should not depend on another start either.
            if planned - at > NEAR:
                return False
            ahead = planned
        here = ahead + MARGIN <= end
        until = ahead if here else min(ahead - NEAR, end)
        # Other runs queue behind this one, so it must also do the planned runs that come before the pregame time.
        stop = planned if planned < until and planned + MARGIN <= end else until
        if stop > at:
            print(f"waiting until {iso(stop)}, for the run planned at {iso(ahead)}", flush=True)
        # A game made minutes ago waits for news.changes.SPACING, so look when that is over.
        look = min([stop, clock() + changes.LOOK, *changes.settled([g.done for g in games], clock())]) if news else stop
        while (left := look - clock()) > timedelta(0):
            if not news or clock() >= rested + CHECK:
                idle(clock())
                rested = clock()
            sleep(min(left, changes.POLL if arrived else CHECK).total_seconds())
            if arrived and arrived():
                print("new news", flush=True)
                break
        else:
            if look == stop == until and not here:
                return True


def anything_due(games, at, news=None):
    """Whether a run starting now has something to simulate or a planned time to wait for."""
    ahead, planned = plan.next_pregame(games, at), plan.next_planned(games, at)
    return bool(plan.due(games, at, news)) or bool(ahead and ahead - at <= REACH) or bool(planned and planned - at <= NEAR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=0, help="how long this run may wait for pregame times")
    ap.add_argument("--publish", action="store_true", help="commit to main and push after each batch")
    ap.add_argument("--games", nargs="*", default=[], help="nflverse ids to simulate now")
    ap.add_argument("--all", action="store_true", help="every game of the coming week, due or not")
    ap.add_argument("--quick", action="store_true", help=f"{plan.QUICK_SIMS:,} sims instead of {plan.FULL_SIMS:,}")
    ap.add_argument("--anything-due", action="store_true", help="only say whether there is work, for the workflow")
    a = ap.parse_args()
    if a.anything_due:
        at = now()
        index = read_index(DATA)
        return print(f"work={'true' if plan.LIVE and anything_due(plan.games(at, index), at, lineups.with_reruns('nfl', changes.safe('nfl', index['games'], DATA, at), at)) else 'false'}")
    if a.publish:
        only_in_actions()
        from picks import save as picks
    folder = DATA if a.publish else OUT

    def work(jobs):
        if a.publish:
            sync()
            refresh()
            prices.prepare([j.espn for j in jobs], now(), DATA)
        if a.quick:
            jobs = [plan.Job(j.espn, j.kickoff, j.slot, j.kind, plan.QUICK_SIMS, j.replay) for j in jobs]
        done = simulate(jobs)
        if a.publish and done:
            publish_games(list(done.values()))
        if a.publish:
            start_first_td(jobs)
        if a.publish and done:
            refresh_matchups("nfl")
            if any(j.kind != "pregame" for j in jobs):     # the last run before kickoff changes little and others may wait behind it
                refresh_whatif()
        return done

    def state(at):
        if a.publish:
            sync()
        return plan.games(at, read_index(folder))

    if a.games or a.all:
        at = now()
        jobs = [plan.Job(g.espn, g.kickoff, at, "by hand", plan.FULL_SIMS, g.kickoff - at <= plan.REPLAY) for g in state(at)]
        if a.games:
            names = {e: g for e, (g, _) in ids_of(j.espn for j in jobs).items()}
            if late := set(a.games) - set(names.values()):
                raise SystemExit(f"not among the coming week's games: {', '.join(sorted(late))}")
            jobs = [j for j in jobs if names.get(j.espn) in a.games]
        ok = len(work(jobs)) == len(jobs) and bool(jobs)
        if a.publish:
            picks.stop_if_lost()
        sys.exit(0 if ok else 1)

    def idle(at):
        start_site_job(at)
        start_watch()
    failed = {}
    arrived = changes.Arrivals("nfl")

    def told(at):
        arrived.mark()
        return lineups.with_reruns("nfl", changes.safe("nfl", read_index(DATA)["games"], DATA, at), at)
    again = loop(a.minutes, work, state, **(dict(idle=idle, version=code_version, news=told, arrived=arrived) if a.publish else {}), failed=failed)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"again={'true' if again else 'false'}\n")
    if lost := sorted(f"{espn} at {iso(slot)}" for (espn, slot), n in failed.items() if n >= TRIES):
        # The rest is published by now. Ending in red is what makes the failure visible.
        print(f"::error::not simulated after {TRIES} tries (ESPN game id and planned time): {', '.join(lost)}")
        sys.exit(1)
    if a.publish:
        picks.stop_if_lost()


if __name__ == "__main__":
    main()
