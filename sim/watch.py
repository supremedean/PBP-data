"""Notices simulator runs that were missed or failed. The watch-runs workflow runs this. Standard library only.

    python -m sim.watch            print what is wrong
    python -m sim.watch --act      also start runs that are due, and keep one GitHub issue open while something is wrong

GitHub drops many scheduled starts and reports none of them, and a game that can't be simulated leaves no trace on the site. So this
compares what was published with what was planned, instead of trusting that a run took place.

It also lists projections far from every book, on a second issue (farcheck.py).

The issue is assigned to the owner of the repository, so GitHub emails them when it opens, when something new goes wrong and when it closes.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import urllib.request
from datetime import datetime, timedelta

import fetch_and_build
from nba import live as nba
from picks import grade as picks
from picks import save as saved_picks
from reports import build as reports

from . import doubts, farcheck, lineups, live, plan, prices
from .timeutil import EASTERN, UTC, iso, utc

LATE = {"daily": timedelta(minutes=90), "injuries": timedelta(minutes=60), "pregame": timedelta(minutes=15)}   # how long after its planned time a result may take
NBA_LATE = timedelta(minutes=45)   # the same for the NBA run three hours before the tip
LOOK_BACK = timedelta(hours=36)    # how long a lost pregame run stays on the list
FAILED_FOR = timedelta(hours=24)   # and a failed run
# This check runs every quarter hour and can only report on itself once it works again, so one or two runs lost to
# GitHub's network are nothing to email about.
OWN_FAILURES = 3
NEWS_QUIET = timedelta(hours=1)   # the news job is due every quarter hour, so this long after one ended GitHub has dropped its starts
SPACING, HURRY = timedelta(minutes=45), timedelta(minutes=10)   # least time between two starts of the same workflow; the short one close to a game
UNGRADED = {"nfl": timedelta(hours=44), "nba": timedelta(hours=30)}   # how long after the start every saved pick should have a result
UNSCORED = timedelta(hours=12)   # how long after its start a game may still be saved as not started
STILL_WAITING = timedelta(days=14)   # a game that old is left to whoever looks into it, not listed for ever
SITE = "https://supremedean.github.io/PBP-data/"
LABEL = "run-alert"
# The two free price services. Warn with room to spare: PropLine's day resets at 00:00 UTC, The Odds API's month on the 1st.
PROPLINE_DAY, PROPLINE_LOW, PROPLINE_LATE = 1000, 150, timedelta(hours=2)   # running low this close to the reset is no worry
MAC_QUIET, MAC_FRESH = timedelta(hours=2), timedelta(hours=2)
MAC_LEFT = 100   # the collector stops at 50 and the updater at 20, so above this a quiet collector isn't just holding back
CREDITS_MONTH, CREDITS_LOW = 500, 150                                       # 50 of these are never spent
REPO_LARGE = 700 * 1024            # KB. GitHub recommends a Pages repository stay under 1 GB, and every data commit adds to it
QUEUED_LONG = timedelta(minutes=15)   # the free plan runs 20 jobs at once; a longer wait for a machine means they are full or GitHub is behind
BAD = ("failure", "timed_out", "startup_failure")
# These stay up for hours and GitHub often drops the start that should follow, so one that has ended is started again. None publishes the site.
LONG = ("player-prices.yml", "price-run.yml", "openers.yml")
# Short jobs on a timetable GitHub may not keep: started when the newest run is this old.
EVERY = {"nba-challenger.yml": timedelta(hours=3), "site-check.yml": timedelta(hours=3), "tools-data.yml": timedelta(hours=1)}
# What each workflow does, and how old its last good run may get. The simulators have no limit here: their games are checked one by one.
WORKFLOWS = {
    "sim-run.yml": ("NFL simulator or its grading", None),
    "nba-run.yml": ("NBA simulator or its grading", None),
    "nba-challenger.yml": ("NBA challenger shadow run", timedelta(hours=9)),
    "update-pbp.yml": ("Site update (scores, lines and injuries)", timedelta(hours=9)),
    "firsttd.yml": ("First touchdown model", timedelta(hours=30)),
    "news.yml": ("News and injury lists", timedelta(hours=3)),
    "tennis.yml": ("Tennis update", timedelta(hours=30)),
    "player-prices.yml": ("Sportsbook player prices", timedelta(hours=9)),
    "price-run.yml": ("Price-only run", timedelta(hours=9)),
    "openers.yml": ("Our opening lines", timedelta(hours=9)),
    "game-reports.yml": ("Reports on finished games", None),
    "feed-check.yml": ("Play feed check", None),
    "site-check.yml": ("Check of the live site at phone width", None),
    "tools-data.yml": ("Player Lab and Bet desk data", timedelta(hours=9)),
    "watch-runs.yml": ("This check", None),
}


def when(t):
    t = t.astimezone(EASTERN)
    return f"{t:%a %b} {t.day}, {t.hour % 12 or 12}:{t:%M %p} Eastern"


def title(row):
    return f"{row['away']['abbr']} at {row['home']['abbr']}"


# ---- what is wrong. Each of these returns {key: sentence}; a key stays the same while the problem does

def nfl_late(games, index, at):
    """Coming games whose newest planned run should have been published by now."""
    names, out = {str(r["espn"]): title(r) for r in index["games"]}, {}
    missed = {}
    for g in games:
        past = [s for s in plan.slots(g) if s[0] + LATE[s[1]] <= at]
        if past and not (g.done and g.done >= past[-1][0]):
            missed.setdefault(past[-1], []).append(g)
    for (slot, kind), late in sorted(missed.items()):
        said = ", ".join(names.get(g.espn, f"ESPN game {g.espn}") for g in late)
        what = {"daily": "daily run", "injuries": "evening run after the injury reports", "pregame": "pregame run"}[kind]
        out[f"nfl {iso(slot)}"] = f"NFL {what} planned for {when(slot)} has not been published for {said}."
    return out


def nfl_lost(index, at):
    """Games that kicked off without a run in their last 90 minutes, or without the inactive list."""
    out, last = {}, timedelta(minutes=plan.PREGAME[0])
    for r in index["games"]:
        kickoff, done = utc(r["kickoff"]), utc(r["as_of"])
        if not at - LOOK_BACK < kickoff <= at:
            continue
        if done < kickoff - last:
            out[f"nfl lost {r['espn']}"] = f"NFL, {title(r)}: no pregame run. Its picks stand as they were on {when(done)}."
        elif not r.get("inactives"):
            out[f"nfl inactives {r['espn']}"] = f"NFL, {title(r)}: the last run, on {when(done)}, did not have the inactive list."
    return out


def nba_late(games, index, at):
    """NBA games with a line whose run three hours before the tip is missing, or that tipped off without one."""
    done, out, last = {int(r["espn"]): utc(r["as_of"]) for r in index["games"]}, {}, nba.SLOTS[-1]
    for g in games:
        if g["spread"] is not None and at < g["tip"] <= at + last - NBA_LATE and not (g["game_id"] in done and done[g["game_id"]] >= g["tip"] - last):
            out[f"nba {g['game_id']}"] = f"NBA, {title(g)}: tip-off is {when(g['tip'])}, and the run planned three hours before it has not been published."
    for r in index["games"]:
        tip = utc(r["kickoff"])
        if at - LOOK_BACK < tip <= at and utc(r["as_of"]) < tip - last:
            out[f"nba {r['espn']}"] = f"NBA, {title(r)}: no run in the last three hours before the tip. Its picks stand as they were on {when(utc(r['as_of']))}."
    return out


def ungraded(league, at, home=picks.HOME):
    """Finished games with saved picks that have no result. A grading run can succeed and still leave some out."""
    done, out = {}, {}
    for game, pick in picks.read_results(home, league):
        done.setdefault(game, set()).add(pick)
    for game, (_, saved) in picks.games(home, league).items():
        kickoff, want = utc(saved["kickoff"]), {x["id"] for x in saved_picks.rows_of(saved)}
        missing = want - done.get(game, set())
        if missing and at - STILL_WAITING < kickoff <= at - UNGRADED[league]:
            out[f"ungraded {game}"] = f"{league.upper()} grading, {saved['away']} at {saved['home']} on {when(kickoff)}: {len(missing)} of {len(want)} saved picks have no result."
    return out


def unscored(at, read=lambda: fetch_and_build.read_data(fetch_and_build.SCHEDULE_FILE)):
    """Games on the site still shown as not started long after their start. The update run can succeed and still not ask about them."""
    data = read()
    late = [g for key in fetch_and_build.SCHEDULE_KEYS for games in data.get(key, {}).values() for g in games
            if g.get("statusName") == "STATUS_SCHEDULED" and not g.get("timeTbd") and at - STILL_WAITING < utc(g["startUtc"]) <= at - UNSCORED]
    if not late:
        return {}
    first = min(late, key=lambda g: g["startUtc"])
    return {"unscored": f"The site still shows {len(late)} game{'s' if len(late) > 1 else ''} as not started more than {UNSCORED.seconds // 3600} hours after the start, "
                        f"the oldest {title(first)} on {when(utc(first['startUtc']))}."}


def read_page(url):
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def site_problems(read=read_page):
    """Whether the public site answers with a whole page."""
    try:
        if "</html>" in read(SITE):
            return {}
        why = "the page is cut off or empty"
    except Exception as e:
        why = str(e)
    return {"site": f"The website did not load: {why}."}


def quota_problems(at, propline, credits):
    """propline: {"at", "left"} as the price updater last saw it, or None. credits: The Odds API's remaining credits, or None."""
    out, day = {}, at.astimezone(UTC).date()
    reset = datetime.combine(day + timedelta(days=1), datetime.min.time(), UTC)
    if propline and utc(propline["at"]).date() == day and propline["left"] <= PROPLINE_LOW and reset - at > PROPLINE_LATE:
        out[f"quota propline {day}"] = f"PropLine: {propline['left']} of {PROPLINE_DAY} requests left today at {when(utc(propline['at']))}. They come back {when(reset)}."
    if credits is not None and credits <= CREDITS_LOW:
        out[f"quota credits {day:%Y-%m}"] = f"The Odds API: {credits} of {CREDITS_MONTH} credits left this month."
    return out


def mac_problems(at, usage):
    """usage.json as the price updater last saved it. Only the updater and the Mac Mini's collector use the PropLine key, and with a game
    within a day the collector asks at least hourly. So a long stretch of nothing but the updater's requests means it has stopped."""
    if not usage or "others_at" not in usage or usage["left"] <= MAC_LEFT or at - utc(usage["at"]) > MAC_FRESH:
        return {}
    last = utc(usage["others_at"])
    if utc(usage["at"]) - last < MAC_QUIET:
        return {}
    return {"mac collector": f"The Mac Mini's odds collector looks stopped: nothing but the site's updater has used PropLine since {when(last)}. "
                             "Check that the Mac Mini is on, logged in, awake and online with over 5 GB of disk free. Prices it misses can't be collected later."}


def propline_usage(call):
    """What the price updater last saw, from the prices branch. None until it saves that."""
    try:
        return json.loads(base64.b64decode(call("contents/usage.json?ref=prices")["content"]))
    except RuntimeError:
        return None


def odds_credits(key):
    """Credits left, asked with the list of games, which is free. Nothing here may print the key."""
    if not key:
        return None
    service = prices.Service(key)
    try:
        service.events()
    except RuntimeError as e:
        print(f"The Odds API did not say how many credits are left: {e}")
    return service.left


def github_problems(at, size, pages, queued):
    """size: the repository in KB. pages: runs that publish the site, newest first. queued: runs still waiting for a machine."""
    out = {}
    if size >= REPO_LARGE:
        out["github size"] = f"The repository is {size / 1024:.0f} MB. GitHub recommends staying under 1 GB for a Pages site."
    last = next((r for r in pages if r["conclusion"] in ("success", *BAD)), None)   # a cancelled build was replaced by a newer one
    if last and last["conclusion"] in BAD:
        out["github pages"] = f"The newest publish of the website failed, on {when(utc(last['created_at']))}. [What it said]({last['html_url']})"
    if waiting := [r for r in queued if at - utc(r["created_at"]) > QUEUED_LONG]:
        out["github queue"] = f"{len(waiting)} job{'s have' if len(waiting) > 1 else ' has'} waited over {QUEUED_LONG.seconds // 60} minutes for a GitHub machine."
    return out


def doubt_problems(at, folder=live.DATA):
    """Coming NFL games with a projection that looks like a fault in our inputs (doubts.py). One entry a game, so it is emailed once."""
    return {f"doubt {game}": f"NFL {game}, projections that look wrong, so check the inputs: {'; '.join(found)}." for game, found in doubts.coming(folder, at).items()}


def workflow_problems(runs, at):
    """runs: {workflow file: its newest runs on main, newest first, as GitHub lists them}."""
    out = {}
    for file, (name, limit) in WORKFLOWS.items():
        mine = runs.get(file, [])
        failed = [r for r in mine if r["conclusion"] in BAD and at - utc(r["created_at"]) < FAILED_FOR]
        if len(failed) >= (OWN_FAILURES if file == "watch-runs.yml" else 1):   # one entry however often it fails, or a game that can't be simulated would send an email every hour
            out[f"failed {file}"] = f"{name}: {len(failed)} failed run{'s' if len(failed) > 1 else ''} in the last day, the newest on {when(utc(failed[0]['created_at']))}. [What it said]({failed[0]['html_url']})"
        # When it ended, not when it started: some of these stay for hours. "skipped" is switched off on purpose.
        good = next((utc(r.get("updated_at") or r["created_at"]) for r in mine if r["conclusion"] in ("success", "skipped")), None)
        if limit and mine and (good is None or at - good > limit) and not any(r["status"] != "completed" for r in mine):
            out[f"old {file}"] = f"{name}: no good run {f'since {when(good)}' if good else 'among its newest runs'}."
    return out


# ---- starting what is due

def should_start(runs, at, close):
    """Whether to start a workflow that has work: not while one is running or waiting, and not again right after a start that didn't help."""
    if any(r["status"] != "completed" for r in runs):
        return False
    asked = max((utc(r["created_at"]) for r in runs if r["event"] == "workflow_dispatch"), default=None)
    return asked is None or at - asked >= (HURRY if close else SPACING)


def news_quiet(runs, at):
    """Whether to start the news job: nothing running or waiting, and the newest run ended a while ago."""
    return bool(runs) and should_start(runs, at, False) and at - utc(runs[0].get("updated_at") or runs[0]["created_at"]) > NEWS_QUIET


def stopped(runs, at):
    """Whether to start a long job again: none running or waiting. A skipped run means it is switched off."""
    return bool(runs) and runs[0]["conclusion"] != "skipped" and should_start(runs, at, False)


def overdue(runs, at, every):
    """Whether to start a short job: its newest run began `every` or longer ago. A skipped run means it is switched off."""
    return stopped(runs, at) and at - utc(runs[0]["created_at"]) >= every


def starts(nfl_games, nba_games, nba_index, runs, at):
    """The simulator workflows to start now."""
    out = []
    redo = {league: lineups.requests(league, at) for league in ("nfl", "nba")}
    if plan.LIVE and live.anything_due(nfl_games, at, redo["nfl"]) and should_start(runs["sim-run.yml"], at, bool(redo["nfl"]) or any(j.kind == "pregame" for j in plan.due(nfl_games, at))):
        out.append("sim-run.yml")
    if nba.LIVE and nba.anything_due(nba_games, nba_index, at, redo["nba"]) and should_start(runs["nba-run.yml"], at, any(g["tip"] - at < timedelta(hours=1) for g in nba_games)):
        out.append("nba-run.yml")
    return out


# ---- GitHub

def api(path, method="GET", **body):
    r = subprocess.run(["gh", "api", "-X", method, "/".join(filter(None, ["repos", os.environ["GITHUB_REPOSITORY"], path])), *(["--input", "-"] if body else [])],
                       input=json.dumps(body) if body else None, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"{method} {path}: {r.stderr.strip()}")
    return json.loads(r.stdout or "null")


def newest_runs():
    """Runs of each workflow that count for the site: those on main, without the test runs of pull requests."""
    return {f: [r for r in api(f"actions/workflows/{f}/runs?branch=main&per_page=50")["workflow_runs"] if r["event"] != "pull_request"] for f in WORKFLOWS}


def read_keys(body):
    found = re.search(r"<!-- keys (.*) -->", body or "")
    return set(json.loads(found[1])) if found else set()


def body_of(problems, at):
    return "\n".join(["Something on the site or in its jobs needs a look. This list is kept up to date, and the issue closes by itself once it is empty.", "",
                      *(f"- {problems[k]}" for k in sorted(problems)), "", f"Last change {when(at)}. A missed run is started again by itself if there is still time.",
                      f"<!-- keys {json.dumps(sorted(problems))} -->"])


def report(problems, at, call=api, owner=None):
    """Opens, updates or closes the one alert issue. Comments only on something new, because each comment is an email."""
    old = next(iter(call(f"issues?labels={LABEL}&state=open&per_page=1")), None)
    known = read_keys(old["body"]) if old else set()
    if not old and not problems or old and problems and known == set(problems):
        return "no change"
    if not old:
        call("issues", "POST", title="Simulator runs need a look", body=body_of(problems, at), labels=[LABEL], assignees=[owner] if owner else [])
        return "opened"
    here = f"issues/{old['number']}"
    if not problems:
        call(f"{here}/comments", "POST", body=f"Nothing is late or failing any more, as of {when(at)}.")
        call(here, "PATCH", state="closed", state_reason="completed")
        return "closed"
    call(here, "PATCH", body=body_of(problems, at))
    if new := sorted(set(problems) - known):
        call(f"{here}/comments", "POST", body="\n".join(["New:", "", *(f"- {problems[k]}" for k in new)]))
        return "added"
    return "shortened"


# ---- the check

def dispatch(file, problems, *extra, run=subprocess.run):
    """Starts a workflow. A start that fails is listed, and must not stop the other starts and checks."""
    print("starting", file)
    try:
        r = run(["gh", "workflow", "run", file, "--ref", "main", *extra], timeout=60, capture_output=True, text=True)
        said = r.stderr.strip() if r.returncode else None
    except (OSError, subprocess.SubprocessError) as e:
        said = type(e).__name__
    if said is None:
        return
    print(f"{file} did not start: {said}")
    if "disabled" not in said:   # switching a job off under Actions is on purpose
        problems[f"start {file}"] = f"{WORKFLOWS[file][0]}: a run that is due could not be started."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", action="store_true", help="start what is due and keep the alert issue")
    ap.add_argument("--test", action="store_true", help="add a made-up problem, to see whether the alert arrives. The next check clears it")
    a = ap.parse_args()
    at, problems = datetime.now(UTC).replace(microsecond=0), {}
    index, nba_index = live.read_index(live.DATA), nba.read_index(nba.DATA)
    games, runs = plan.games(at, index), newest_runs()
    try:
        from nba import feed
        nba_games = feed.upcoming(at)
    except Exception as e:   # ESPN being down must not hide the rest
        print(f"NBA schedule not available: {e}")
        nba_games = []
    if a.act:
        live.start_site_job(at)
        for file in starts(games, nba_games, nba_index, runs, at):
            dispatch(file, problems, "-f", "publish=true")
        if news_quiet(runs["news.yml"], at):
            dispatch("news.yml", problems, "-f", "publish=true")
        for file in LONG:
            if stopped(runs[file], at):
                dispatch(file, problems)
        for file, every in EVERY.items():
            if overdue(runs[file], at, every):
                dispatch(file, problems)
        # A look at a game that is still being played finds nothing and ends, so this may start one every time.
        if any(reports.due(league, at) for league in reports.SITES) and not any(r["status"] != "completed" for r in runs["game-reports.yml"]):
            dispatch("game-reports.yml", problems, "-f", "publish=true")
    if plan.LIVE:
        problems |= nfl_late(games, index, at) | nfl_lost(index, at)
    if nba.LIVE:
        problems |= nba_late(nba_games, nba_index, at)
    problems |= workflow_problems(runs, at) | site_problems()
    try:
        problems |= unscored(at)
    except Exception as e:   # an unreadable schedule is itself something to hear about
        problems["unscored"] = f"The site's schedule file could not be read: {type(e).__name__}."
    try:
        problems |= lineups.problems(at)
    except Exception as e:   # the other checks matter more than this one
        problems["lineups"] = f"The pre-game lineup check did not run: {type(e).__name__}."
    try:
        usage, credits = propline_usage(api), odds_credits(os.environ.get("ODDS_API_KEY"))
        print(f"requests left: PropLine {usage['left'] if usage else 'not saved yet'}, The Odds API {credits if credits is not None else 'not asked'}")
        problems |= quota_problems(at, usage, credits) | mac_problems(at, usage)
    except Exception as e:   # the other checks matter more than this one
        print(f"request limits not checked: {type(e).__name__}")
    try:
        problems |= github_problems(at, api("")["size"], api("actions/runs?event=dynamic&per_page=20")["workflow_runs"], api("actions/runs?status=queued&per_page=50")["workflow_runs"])
    except Exception as e:
        print(f"GitHub's own limits not checked: {e}")
    for league in UNGRADED:
        try:
            problems |= ungraded(league, at)
        except Exception as e:   # a bad picks file is itself something to hear about
            problems[f"grading {league}"] = f"{league.upper()} saved picks could not be read: {e}"
    try:
        problems |= doubt_problems(at)
    except Exception as e:
        problems["doubts"] = f"The check for wrong-looking NFL projections did not run: {type(e).__name__}."
    try:       # kept apart from the alert issue: these are leads to check, not failed jobs
        far, bad = farcheck.find(at, {"nfl": live.DATA, "nba": nba.DATA})
        print("\n".join(far.values()) or "no projection is far from the books", *bad, sep="\n")
        if a.act:
            print("far from the books:", farcheck.report(far, at, api, owner=os.environ.get("GITHUB_REPOSITORY_OWNER")))
    except Exception as e:
        problems["farcheck"] = f"The check for projections far from the books did not run: {type(e).__name__}."
    if a.test:
        problems["test"] = "This is a test of the alert. Nothing is wrong."
    print("\n".join(problems.values()) or "nothing is late or failing")
    if a.act:
        print("issue:", report(problems, at, owner=os.environ.get("GITHUB_REPOSITORY_OWNER")))


if __name__ == "__main__":
    main()
