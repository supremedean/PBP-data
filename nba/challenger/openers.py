"""The mixed openers in the shadow: our opening props, the challenger's for the same moment, and half and half, on every new game. The site reads none of it.

    python -m nba.challenger.openers --out DIR [--branch nba-challenger-openers] [--root ROOT] [--data DIR] [--model DIR]
    python -m nba.challenger.openers --freeze DIR        # fits the model once: seasons up to 2025-26, no line among its facts

It reads finished games from the `openers` branch, which has our chances and the books' prices of the time, and works out what the challenger would have said
when our lines were made, from the games that were over by then. So it can't slow or change the openers. The marks it is judged by are in OPENERS.md.
Books' prices aren't kept, except the one each bet was made at: what stays is their fair chance, as the openers do after a week.
"""
import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import polars as pl

from oddsdb.probability import expected_value, implied
from openers.lines import bet, ours_at, won
from oddsdb.closing import BOOKS, FRESH
from pricerun.combine import SHAPES, solve, split
from pricerun.run import push
from oddsdb.publish import _git, fetch

from ..live import utc
from . import build, fit
from .shadow import FIRST, MARK, ROOT, compare, complain, history, player, read, write

BRANCH, MODEL_BRANCH, NAME = "nba-challenger-openers", "nba-challenger-openers-model", "model_openers.json.gz"
START = "2026-12-31T08:00:00Z"  # games that tip before this were seen by nobody but don't count: the marks are for what comes after them
LINE = ["team_spread", "total", "team_total"]  # facts taken from a book's line, which nobody has yet
RULES, PLAYS, RECENT = 1, .5, 3
TRUST, EDGE = .331, .02  # the openers' correction, and the corrected edge from which a bet counts
JUDGED = 150
WHO = ("live", "challenger", "blend")
COLUMNS = ("player", "name", "stat", "line", "fair", *WHO, "result")


def freeze(folder, d=None):
    """Fits the model on every season up to 2025-26."""
    d = fit.prepare((d if d is not None else build.rows(range(FIRST, 2027), FIRST + 1)).drop(LINE)).filter(pl.col("season") <= 2026)
    if d["season"].n_unique() < 5:
        raise SystemExit("seasons are missing, so nothing is saved")
    folder.mkdir(parents=True, exist_ok=True)
    fit.Model().fit(d, None, False, json.loads((fit.HERE / "settings.json").read_text())).dump(folder / NAME)
    print(f"saved {NAME}, {len(d)} rows", flush=True)


def load(folder):
    file = Path(folder) / NAME
    return fit.Model.load(file), hashlib.sha256(file.read_bytes()).hexdigest()[:10]


def squad(past, team, who):
    """Box score rows of those a team would have: the men our page had as likely to play, and whoever else played for it in its last few games."""
    lately = set().union(*past.state.recent[team][-RECENT:])
    ids = [int(p) for p, (_, chance) in who.items() if chance >= PLAYS and past.state.players.get(int(p)) and past.state.players[int(p)].team == team]
    ids += sorted(p for p in lately if str(p) not in who and past.state.players[p].team == team)
    return [player(p, "", "GFC"[past.state.players[p].group], 1., False) for p in ids]


def ladder(probs):
    """[[half point, chance over it]] from the chance of each count, as openers/nba.py writes it."""
    over = 1 - np.cumsum(probs)
    return [[k + .5, float(p)] for k, p in enumerate(over) if .001 <= p <= .999]


def forecast(page, teams, before, past, model):
    """{(player, stat): ladder} for one game, from what was known when our lines were made. `past` is a build.History already at that time.
    `before` has the tip of each team's last game on the schedule, which can be later than that."""
    tip = utc(page["kickoff"])
    game = {"game_id": int(page["espn"]), "season": page["season"], "season_type": 2, "tip": tip, "home_id": teams[0], "away_id": teams[1], "spread": None, "total": None}
    rows = past.ask(game, [(t, squad(past, t, page["ours"]["who"])) for t in teams])
    for r in rows:
        r["b2b"] = float(before[r["side"]] is not None and (tip - before[r["side"]]).total_seconds() < 1.6 * 86400)
    found = model.predict(fit.prepare(pl.DataFrame(rows, infer_schema_length=None).drop(LINE)))
    return {(str(x["player"]), x["stat"]): ladder(x["c_probs"]) for x in found.iter_rows(named=True)}


def mixed(a, b):
    """Half of each ladder, where both have the rung."""
    b = dict(b)
    return [[k, (p + b[k]) / 2] for k, p in a if k in b]


def worth(row, stat, x, kickoff):
    """Expected profit of bet `x` if the books' closing line is right, or None without a fresh one from enough books."""
    at, line, fair, _, n = row["close"]
    if n < BOOKS or not 0 < (kickoff - utc(at)).total_seconds() <= FRESH:
        return None
    over, tie = split(solve(line, fair, SHAPES["nba"][stat]), SHAPES["nba"][stat], x[2])
    return expected_value(x[3], over if x[1] == "over" else 1 - over, tie)


def told(page):
    """When the list of who plays (`ours.who`) was last written: with our props, or with news after them."""
    ours = page["ours"]
    return max([ours.get("props_at") or ours["at"], *(x["at"] for x in page.get("reworked", []) if not x.get("undone"))], key=utc)


def made(page, row):
    """When this prop was made. News can remake some props and leave those a book already has."""
    return row.get("at") or page["ours"].get("props_at") or page["ours"]["at"]


def compared(page, theirs):
    """(rows for the chances, {who: bets}) of one finished game. A prop from before the last news is left out, because the challenger would know more than we did."""
    rows, bets, kickoff, newest = [], {w: [] for w in WHO}, utc(page["kickoff"]), told(page)
    for r in page["props"]:
        if made(page, r) != newest:
            continue
        stat, y = r["stat"], r.get("result")
        other = theirs.get((r["player"], stat))
        if not other or stat not in fit.PROPS or not isinstance(y, (int, float)) or not r.get("open") or any(b.get("early") for b in r["books"].values()):
            continue
        at, line, fair = r["open"][:3]
        ladders = {"live": r["ladder"], "challenger": other, "blend": mixed(r["ladder"], other)}
        said = {w: ours_at({"ladder": x}, line) for w, x in ladders.items()}
        if None in said.values():
            continue
        rows.append([r["player"], r["name"], stat, line, fair, *(round(said[w][0], 4) for w in WHO), y])
        first = [(b, x["open"][1], *x["open"][4:6]) for b, x in r["books"].items() if x["open"][0] == at and len(x["open"]) > 5]
        for w in WHO:
            x = bet({"ladder": ladders[w]}, first, at, TRUST)
            if x and x[9] >= EDGE:
                gain, hit = worth(r, stat, x, kickoff), won(stat, y, x[2], x[1])
                price = 1 / implied(x[3]) - 1
                bets[w].append([r["player"], stat, x[1], x[2], x[0], x[3], x[8], None if gain is None else round(gain, 4), 0. if hit is None else round(price, 4) if hit else -1.])
    return rows, bets


def games(source, out):
    """Finished games of the openers branch that aren't in `out` yet, by the time our lines were made."""
    todo = []
    for file in sorted((source / "nba" / "games").glob("*.json")):
        page = read(file)
        if page.get("graded") and not (out / "games" / file.name).exists() and page["ours"].get("who") and page["kickoff"] >= START and not page["ours"].get("props_early", page["ours"].get("early")):
            todo.append(page)
    return sorted(todo, key=lambda p: (utc(told(p)), p["espn"]))


def forecasts(source, out, load_model, load_games):
    """Compares every finished game that has not been. Returns how many failed."""
    todo, failed = games(source, out), 0
    if not todo:
        return 0
    model, mark = load_model()
    every = load_games()
    teams = {g["game_id"]: (g["home_id"], g["away_id"]) for g, _ in every}
    past = build.History(every)
    for page in todo:
        try:
            past.until(utc(told(page)))
            sides, tip = teams[int(page["espn"])], utc(page["kickoff"])
            before = [max((g["tip"] for g, _ in every if t in (g["home_id"], g["away_id"]) and g["tip"] < tip and g["game_id"] != int(page["espn"])), default=None) for t in sides]
            rows, bets = compared(page, forecast(page, sides, before, past, model))
            write(out / "games" / f"{page['game']}.json", {"game": page["game"], "tip": page["kickoff"], "at": told(page), "ours": page["ours"].get("props_model") or page["ours"].get("model"), "model": f"{mark}-r{RULES}", "columns": COLUMNS, "rows": rows, "bets": bets})
            print(f"{page['game']}: {len(rows)} props, bets {({w: len(b) for w, b in bets.items()})}", flush=True)
        except Exception:
            complain(f"{page['game']} not compared")
            failed += 1
    return failed


def grade(pages):
    """Brier scores and bets over these games. A game counts as one piece of evidence."""
    rows = [dict(zip(COLUMNS, r)) | {"game": p["game"]} for p in pages for r in p["rows"] if r[-1] != r[3]]
    out = {"games": len({r["game"] for r in rows}), "props": len(rows)}
    if not rows:
        return out
    names, stat = np.array([r["game"] for r in rows]), np.array([r["stat"] for r in rows])
    miss = {w: np.array([(r[w] - (r["result"] > r["line"])) ** 2 for r in rows]) for w in ("fair", *WHO)}
    out |= {"brier": {w: round(float(m.mean()), 5) for w, m in miss.items()}, "blend-live": compare(names, miss["blend"], miss["live"]),
            "stats": {s: compare(names[stat == s], miss["blend"][stat == s], miss["live"][stat == s]) for s in fit.PROPS if len(set(names[stat == s])) > 1}, "bets": {}}
    for w in WHO:
        bets = [b for p in pages for b in p["bets"][w]]
        close = [b[7] for b in bets if b[7] is not None]
        out["bets"][w] = {"n": len(bets), "units": round(sum(b[8] for b in bets), 2), "closed": len(close), "value": round(float(np.mean(close)), 4) if close else None}
    return out


def passes(s):
    """The marks of OPENERS.md."""
    worse = any(m > 0 and z >= MARK for m, z in s["stats"].values())
    blend, live = s["bets"]["blend"]["value"], s["bets"]["live"]["value"]
    return bool(s["blend-live"][0] < 0 and s["blend-live"][1] <= -MARK and not worse and None not in (blend, live) and blend >= live)


def tally(out):
    """Rebuilds record.json. A verdict once given stays."""
    pages = sorted((read(f) for f in (out / "games").glob("*.json")), key=lambda p: (utc(p["tip"]), p["game"]))
    file = out / "record.json"
    old = read(file)["models"] if file.exists() else {}
    models = dict(old)
    for mark in sorted({p["model"] for p in pages}):
        some = [p for p in pages if p["model"] == mark and p["rows"]]
        given = old.get(mark, {}).get("verdict", {})
        if given.get("blend", "too early") == "too early":
            given = {"games": len(some), "blend": "too early"} if len(some) < JUDGED else (lambda s: {"games": JUDGED, "blend": "passes" if passes(s) else "fails", "then": s})(grade(some[:JUDGED]))
        models[mark] = {"all": grade(some), "verdict": given}
    write(file, {"schema": 1, "models": models})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m nba.challenger.openers", description=__doc__.split("\n")[0])
    ap.add_argument("--freeze", type=Path)
    ap.add_argument("--out")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--branch", help="keep the files on this branch; without it nothing is pushed")
    ap.add_argument("--data", help="a folder with the openers branch; read from the branch if not given")
    ap.add_argument("--model", help=f"a folder with the frozen model; read from the {MODEL_BRANCH} branch if not given")
    a = ap.parse_args(argv)
    if a.freeze:
        return freeze(a.freeze)
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    def take(branch, folder):
        _git(a.root, "fetch", "--depth", "1", "origin", branch)
        fetch(a.root, folder, branch)
        if not any(Path(folder).iterdir()):
            raise SystemExit(f"could not read the {branch} branch")
    if a.branch and _git(a.root, "ls-remote", "origin", f"refs/heads/{a.branch}"):
        take(a.branch, out)  # starting empty after a failed read would delete every earlier game, so this must work
    with tempfile.TemporaryDirectory() as t:
        source, model = Path(a.data or f"{t}/openers"), Path(a.model or f"{t}/model")
        for given, branch, folder in ((a.data, "openers", source), (a.model, MODEL_BRANCH, model)):
            if not given:
                folder.mkdir()
                take(branch, folder)
        failed = forecasts(source, out, lambda: load(model), lambda: list(history().todo))
    tally(out)
    if a.branch and any(out.iterdir()):
        push(a.root, out, a.branch, "Mixed openers shadow run")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
