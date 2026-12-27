"""The challenger in the shadow of the live model: the same games, from the same facts, saved side by side and graded. The site reads none of it.

    python -m nba.challenger.shadow --out DIR [--branch nba-challenger] [--root ROOT] [--data DIR] [--model DIR]

It reads what the live runs knew (`inputs` in data/sim-nba/past, see sim/export/FORMAT.md), so it cannot slow or stop a live run. Each forecast
uses only the games that were over at the live run's own time, so one made after the game is the same as one made before it. DIR gets
games/<espn>.json and record.json, and --branch keeps them on that branch. The model comes from the branch nba-challenger-model. The marks it
is judged by are in SHADOW.md.

The challenger was tested knowing who sat out. Here it takes those who will more likely play than not as available, for ranks and for what is
missing. Someone doubtful gets his own numbers "if he plays", from a second look with him in, and takes nothing from his teammates' numbers.
"""
import argparse
import json
import sys
import tempfile
import traceback
from datetime import timedelta
from pathlib import Path

import numpy as np
import polars as pl

from oddsdb.publish import _git, fetch
from pricerun.run import push
from sim.calibrate.distribution import over

from .. import feed, ingest, record
from ..export import VIG, implied
from ..features import STATS
from ..live import iso, now, utc
from . import build, fit
from .score import z

ROOT = Path(__file__).resolve().parents[2]
MODEL_BRANCH = "nba-challenger-model"
FIRST = 2021  # the first season the frozen model's history starts from
COLUMNS = ("player", "name", "stat", "line", "over", "under", "book", "live_raw", "live_shown", "challenger", "blend", "live_mean", "challenger_mean", "live_minutes", "challenger_minutes")
WHO = ("book", "live_raw", "live_shown", "challenger", "blend")  # the chances that are graded
AGAINST = ("challenger", "blend")  # each set against the live model's own chance
RULES = 2  # goes up when forecasts are made in another way, which starts new groups in the record as a new model does
PLAYS = .5  # from this chance to play on, a player counts as available for his teammates
JUDGED, MARK = 150, 2.  # games with a last entry, and the z that counts (SHADOW.md)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")


def complain(what):
    print(f"::warning::{what}: {traceback.format_exc(limit=3)}", flush=True)


# ---- forecasting

def history():
    """Every finished game, from the release files and from ESPN for the ones they do not have yet."""
    seasons = range(FIRST, ingest.CURRENT + 1)
    ingest.download(seasons, names=("players", "schedule"))
    games = build.box(seasons)
    return build.History(games + feed.finished(now(), {g["game_id"] for g, _ in games}))


def player(pid, name, pos, chance, first):
    """A row of `inputs.who` as the box score row of a game still to come."""
    return dict.fromkeys(STATS, 0) | {"player": pid, "name": name, "pos": pos, "minutes": 0., "starter": bool(first), "reason": None}


def forecast(entry, espn, tip, past, models):
    """The rows for one live run, one for each of its props. `past` is a build.History, already at the run's time."""
    home, away = entry["teams"]
    # `spread` is the home team's line, as nba.ingest has it, so a home favorite is below zero.
    game = {"game_id": espn, "season": entry["season"], "season_type": entry["season_type"], "tip": tip, "home_id": home, "away_id": away, "spread": -entry["home_by"], "total": entry["total"]}
    model = models[bool(entry["lineups"])]

    def look(extra=None):
        """Forecasts with the likely players, and with one doubtful man more."""
        sides = [(t, [player(*x) for x in entry["who"][w] if x[3] >= PLAYS or x[0] == extra]) for t, w in ((home, "home"), (away, "away"))]
        pred = model.predict(fit.prepare(pl.DataFrame(past.ask(game, sides), infer_schema_length=None)))
        return {(x["player"], x["stat"]): x for x in pred.iter_rows(named=True) if extra in (None, x["player"])}
    found = look()
    offered = {int(k.split("|")[0]) for k in entry["props"]}
    for x in (x for w in ("home", "away") for x in entry["who"][w] if x[3] < PLAYS and x[0] in offered):
        found |= look(x[0])
    names = {x[0]: x[1] for w in ("home", "away") for x in entry["who"][w]}
    out = []
    for key, (line, up, down, raw, shown) in entry["props"].items():
        pid, stat = key.split("|")
        pid = int(pid)
        if stat not in fit.PROPS:
            continue
        x = found[pid, stat]
        chance = over(0, np.asarray(x["c_probs"], float), line)  # pushes left out, as for the live chance
        if chance is None:
            continue
        # The book's cut comes out as nba.export.book_line takes it out.
        book = implied(up) / (implied(up) + implied(down)) if down is not None else min(.97, implied(up) / VIG)
        out.append([pid, names[pid], stat, line, up, down, round(float(book), 4), raw, shown, round(float(chance), 4), round((raw + float(chance)) / 2, 4),
                    entry["means"].get(key), round(x["c_mean"], 2), entry["minutes"].get(str(pid)), round(x["c_minutes"], 2)])
    return out


def waiting(data, out):
    """(entries with props that have no forecast yet, oldest first, {espn: saved page}, how many files could not be read)."""
    todo, pages, failed = [], {}, 0
    for file in sorted((data / "past").glob("*.json")):
        try:
            d = read(file)
            if not d.get("inputs"):
                continue
            saved = out / "games" / file.name
            page = read(saved) if saved.exists() else {"game": d["game"], "espn": file.stem, "tip": d["tip"], "made": None, "model": None, "entries": []}
            done = {e["at"] for e in page["entries"]}
            new = [(utc(e["at"]), file.stem, e) for e in d["inputs"] if e.get("props") and e["at"] not in done and utc(e["at"]) < utc(d["tip"])]
            if new:
                pages[file.stem] = page | {"tip": d["tip"]}
                todo += new
        except Exception:
            complain(f"{file.name} not read")
            failed += 1
    return sorted(todo, key=lambda x: x[:2]), pages, failed


def forecasts(data, out, load_model, load_history):
    """Writes a forecast for every entry that has none. Returns how many failed."""
    todo, pages, failed = waiting(data, out)
    if not todo:
        return failed
    models, mark = load_model()
    mark = f"{mark}-r{RULES}"
    past = load_history()
    for at, espn, entry in todo:
        try:
            past.until(at)
            page = pages[espn]
            rows = forecast(entry, int(espn), utc(page["tip"]), past, models)
            if page["model"] not in (None, mark):
                print(f"{page['game']}: model {mark} after {page['model']}; the record keeps them apart", flush=True)
            made = iso(now())
            page |= {"made": made, "model": mark}
            page["entries"] = sorted(page["entries"] + [{"at": entry["at"], "lineups": entry["lineups"], "made": made, "model": mark, "rows": rows}], key=lambda e: e["at"])
            write(out / "games" / f"{espn}.json", page)
            print(f"{page['game']} at {entry['at']}: {len(rows)} props", flush=True)
        except Exception:
            complain(f"{espn} at {entry.get('at')} not forecast")
            failed += 1
    return failed


# ---- grading

def results(out, finished, at):
    """Adds each finished game's box score to its page, and looks again for a few days, as nba.record does. Returns how many failed."""
    failed = 0
    for file in sorted((out / "games").glob("*.json")):
        try:
            page = read(file)
            again, tip = "result" in page, utc(page["tip"])
            if tip > at - timedelta(hours=3) or again and tip < at - record.RECHECK:
                continue
            try:
                box = finished(page["espn"])
            except Exception:
                complain(f"{page['game']} not {'looked at again' if again else 'graded'}")
                failed += not again
                continue
            if box:
                ours = {r[0] for e in page["entries"] for r in e["rows"]}
                new = {str(p): box[1][p] for p in sorted(ours) if p in box[1]}  # whoever is not here did not play: void
                if page.get("result") != new:
                    write(file, page | {"result": new})
        except Exception:
            complain(f"{file.name} not graded")
            failed += 1
    return failed


def graded(pages, mark, which):
    """(chances, minutes, PRA means) to grade from the first or last entry of model `mark` in each finished game."""
    chances, minutes, means = [], [], []
    for page in pages:
        entries = [e for e in page["entries"] if e["model"] == mark and e["rows"]]
        if not entries or "result" not in page:
            continue
        game, seen = page["espn"], set()
        for row in entries[0 if which == "first" else -1]["rows"]:
            x = dict(zip(COLUMNS, row))
            real = page["result"].get(str(x["player"]))
            if real is None:
                continue
            if x["player"] not in seen and x["live_minutes"] is not None:
                seen.add(x["player"])
                minutes.append((game, abs(x["live_minutes"] - real["MIN"]), abs(x["challenger_minutes"] - real["MIN"])))
            y = real[x["stat"]]
            if x["stat"] == "PRA" and x["live_mean"] is not None:
                means.append((game, abs(x["live_mean"] - y), abs(x["challenger_mean"] - y), abs((x["live_mean"] + x["challenger_mean"]) / 2 - y)))
            # One-sided prices have no fair chance worth grading against, and a push grades nothing.
            if x["under"] is not None and y != x["line"]:
                chances.append(x | {"game": game, "hit": float(y > x["line"])})
    return chances, minutes, means


def compare(games, a, b):
    """[mean of a minus b, z], a game counting as one piece of evidence."""
    mean, score = z(games, np.asarray(a) - np.asarray(b))
    return [round(float(mean), 5), round(float(score), 2)]


def briers(rows):
    if not rows:
        return {"props": 0, "games": 0}
    games = [r["game"] for r in rows]
    miss = {w: (np.array([r[w] for r in rows]) - np.array([r["hit"] for r in rows])) ** 2 for w in WHO}
    return {"props": len(rows), "games": len(set(games)), "brier": {w: round(float(v.mean()), 5) for w, v in miss.items()}, **{f"{w}-live": compare(games, miss[w], miss["live_raw"]) for w in AGAINST}}


def misses(rows, names):
    """Average misses in [(game, live, others...)], and each of the others against the live one."""
    if not rows:
        return {"n": 0}
    games, *cols = zip(*rows)
    return {"n": len(rows), "miss": {w: round(float(np.mean(v)), 4) for w, v in zip(names, cols)}, **{f"{w}-live": compare(games, v, cols[0]) for w, v in zip(names[1:], cols[1:])}}


def summary(found):
    chances, minutes, means = found
    stats = {s: briers([r for r in chances if r["stat"] == s]) for s in fit.PROPS}
    return briers(chances) | {"stats": {s: v for s, v in stats.items() if v["props"]}, "minutes": misses(minutes, ("live", "challenger")), "pra_mean": misses(means, ("live", "challenger", "blend"))}


def passes(s, who):
    """The marks of SHADOW.md for the blend or the challenger, on a summary of last entries."""
    d = s.get(f"{who}-live")
    worse = any(v[f"{who}-live"][0] > 0 and v[f"{who}-live"][1] >= MARK for v in s["stats"].values())
    pra = s["pra_mean"].get(f"{who}-live", [0, 0])
    return bool(d) and d[0] < 0 and d[1] <= -MARK and not worse and not (pra[0] > 0 and pra[1] >= MARK)


def verdict(pages, mark):
    """Judged once, on the first JUDGED games by tip that have a graded last entry."""
    counted = [p for p in pages if graded([p], mark, "last")[0]]
    if len(counted) < JUDGED:
        return {"games": len(counted), "blend": "too early", "challenger": "too early"}
    s = summary(graded(counted[:JUDGED], mark, "last"))
    return {"games": JUDGED, **{w: "passes" if passes(s, w) else "fails" for w in ("blend", "challenger")}, "last": s}


def tally(out):
    """Rebuilds record.json. A verdict once given stays. Returns how many pages could not be read."""
    pages, failed = [], 0
    for file in sorted((out / "games").glob("*.json")):
        try:
            page = read(file)
            graded([page], page["model"], "last")  # a page that cannot be graded must not cost the others their record
            utc(page["tip"])
            pages.append(page)
        except Exception:
            complain(f"{file.name} left out of the record")
            failed += 1
    pages.sort(key=lambda p: (utc(p["tip"]), p["espn"]))
    file = out / "record.json"
    old = read(file)["models"] if file.exists() else {}
    models = dict(old)
    for mark in sorted({e["model"] for p in pages for e in p["entries"]}):
        given = old.get(mark, {}).get("verdict")
        models[mark] = {w: summary(graded(pages, mark, w)) for w in ("first", "last")} | {"verdict": given if given and given["blend"] != "too early" else verdict(pages, mark)}
    write(file, {"schema": 1, "models": models})
    return failed


def run(data, out, load_model, load_history, finished, at=None):
    """Forecasts, grades and rebuilds the record. One part's trouble does not stop the others. Returns how many things failed."""
    failed = 0
    for name, part in (("forecasts", lambda: forecasts(data, out, load_model, load_history)), ("results", lambda: results(out, finished, at or now())), ("record", lambda: tally(out))):
        try:
            failed += part()
        except Exception:
            complain(f"{name} failed")
            failed += 1
    return failed


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m nba.challenger.shadow", description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=str(ROOT), help="the repository")
    ap.add_argument("--branch", help="keep the files on this branch; without it nothing is pushed")
    ap.add_argument("--data", help="the published NBA folder; ROOT/data/sim-nba if not given")
    ap.add_argument("--model", help=f"a folder with the frozen model; read from the {MODEL_BRANCH} branch if not given")
    a = ap.parse_args(argv)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if a.branch and _git(a.root, "ls-remote", "origin", f"refs/heads/{a.branch}"):
        # Starting empty after a failed read would delete every earlier forecast, so this must work.
        _git(a.root, "fetch", "--depth", "1", "origin", a.branch)
        fetch(a.root, out, a.branch)
        if not any(out.iterdir()):
            raise SystemExit(f"could not read the {a.branch} branch")
    with tempfile.TemporaryDirectory() as t:
        def load_model():
            if a.model:
                return fit.load_models(a.model)
            fetch(a.root, t, MODEL_BRANCH)
            return fit.load_models(t)
        failed = run(Path(a.data) if a.data else Path(a.root) / "data" / "sim-nba", out, load_model, history, record.finished)
    if a.branch and any(out.iterdir()):
        push(a.root, out, a.branch, "Challenger shadow run")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
