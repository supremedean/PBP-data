"""Keeps what the Matchups page said before each game and grades it afterwards, against the book's line and against what really happened.

    python -m matchups.track nfl|nba --backfill    save games already played, from the lists committed before they started

`save` runs with every refresh of the lists (sim.live.refresh_matchups): a game's rows are rewritten until it starts and never after.
`publish` runs with the grading of the saved picks (picks/grade.py), which already has the final numbers. Lines and prices come from the saved picks.

    data/matchups/games/<league>/<game>.json      what was said, one row per player and market
    data/matchups/results/<league>/<week>.csv     the same rows with the line and the result
    data/matchups/results/<league>/record.json    the totals

How it is judged was fixed on 2026-12-27, before any result was looked at:
  - A Nightmare is a score of 60 or more and a Trap one of 40 or less, with a change of at least 3%, as on the page.
  - A Nightmare counts as a bet on the over and a Trap as one on the under, at the last line saved before the game.
  - "top" has each player's strongest market once. "all" has every market. (Since later that day the page puts teammates with the same
    market on one row. The groups here stay as they were fixed.)
  - Players in one game rise and fall together, so a game is one piece of evidence in every range.

NBA scores changed on 2026-12-31: a league-wide drop in scoring had pushed most points scores toward Trap (matchups/REPORTS.md). `since` holds
the same totals for games from then on, so the two kinds of score are not mixed.

"trap_unders" is a test on NFL games not yet played when it was written, on 2026-12-31. The idea was found on weeks 1 to 16 of 2026 after looking,
so none of those games count. Don't change it; another cutoff is a new group.
  - The bet: the under, at the last line saved before the game, on a score of 25 or less for a back's rushing yards or carries or a quarterback's
    attempts or completions. One per player and game: his lowest score, ties in that order of markets. Pushes don't count.
  - It passes if at least 174 of the first 300 win and betting them returned more than was staked. It stops early if fewer than 80 of the first 150 win.
"""
import argparse
import csv
import io
import json
import subprocess
import traceback
from pathlib import Path

from sim.timeutil import iso, utc

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "data" / "matchups"
UP, DOWN, STANDS_OUT, STRONG = 60, 40, .03, 25   # the same limits as in sim-page.js; STRONG is the distance from 50 where a score is called strong
NO_LINE = ("TGT",)                               # listed on the page only when asked for, because no book has a line
KEPT = ("id", "name", "team", "pos", "stat", "score", "change", "avg", "vs", "confidence", "p_play")
FIELDS = ("game", "kickoff", "as_of", *KEPT, "first_line", "line", "over", "under", "book_over", "actual", "result")
NEW_SCORES = {"nba": "2026-12-31T12:00:00Z"}     # games from here on have the scores of the later method
TRAP_FROM, TRAP_SCORE, TRAP_MARKETS = "2026-12-31T12:00:00Z", 25, {"RUSHY": "RB", "RUSH": "RB", "ATT": "QB", "CMP": "QB"}
TRAP_BETS, TRAP_WINS, TRAP_LOOK, TRAP_LEAST = 300, 174, 150, 80
NUMBERS = ("score", "change", "avg", "vs", "p_play", "first_line", "line", "over", "under", "book_over", "actual")


# ---- before the game

def save(league, found, at, home=HOME):
    """Writes the rows of every game that has not started. `found` is the page's file. Returns the games written."""
    wrote, made = [], utc(found["as_of"])
    for g in found["games"]:
        if max(made, at) >= utc(g["kickoff"]):
            continue
        rows = [[r[k] for k in KEPT] for r in found["rows"] if r["game"] == g["game"]]
        head = {"schema": 1, "league": league, "game": g["game"], "kickoff": g["kickoff"], "as_of": found["as_of"], "columns": KEPT}
        tight = lambda x: json.dumps(x, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        path = home / "games" / league / f"{g['game']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(tight(head)[:-1] + ',"rows":[\n' + ",\n".join(map(tight, rows)) + "\n]}\n", encoding="utf-8")
        wrote.append(g["game"])
    return wrote


def backfill(league, home=HOME):
    """Saves games from the lists in this repository's history, each from the last one committed before it started."""
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    wrote = set()
    for line in reversed(git("log", "--first-parent", "--format=%H %cI", "--", f"data/matchups/{league}.json").splitlines()):
        commit, when = line.split()
        wrote |= set(save(league, json.loads(git("show", f"{commit}:data/matchups/{league}.json")), utc(when), home))
    return wrote


# ---- after the game

def grade(saved, picks, truth):
    """One row per saved matchup of a finished game. picks is that game's saved picks, or None. result is the side of the line that came in,
    void if he didn't play, and empty when there was no line."""
    from picks.save import fair, rows_of
    lines, out = {x["id"]: x for x in rows_of(picks) if x["kind"] == "prop"} if picks else {}, []
    for row in saved["rows"]:
        r = dict(zip(saved["columns"], row))
        x, actual = lines.get(f"prop|{r['id']}|{r['stat']}"), truth.stats.get((r["id"], r["stat"]))
        line = over = under = first = None
        if x:
            line, first = x["line"], x["first"][1]
            over, under = (x["price"], x["other"]) if x["side"] == "over" else (x["other"], x["price"])
        book = fair(over, under)
        result = "void" if actual is None else None if line is None else "over" if actual > line else "under" if actual < line else "push"
        out.append({"game": saved["game"], "kickoff": saved["kickoff"], "as_of": saved["as_of"], **r, "first_line": first, "line": line, "over": over, "under": under, "book_over": None if book is None else round(book, 4), "actual": actual, "result": result})
    return out


def read(home, league):
    """Every graded row, with numbers as numbers and blanks as None."""
    out = []
    for f in sorted((home / "results" / league).glob("*.csv")):
        with f.open(encoding="utf-8", newline="") as s:
            out += [{k: None if v == "" else float(v) if k in NUMBERS else v for k, v in r.items()} for r in csv.DictReader(s)]
    return out


def side(r):
    """over for a Nightmare, under for a Trap, None for a matchup that doesn't stand out."""
    if abs(r["change"]) < STANDS_OUT:
        return None
    return "over" if r["score"] >= UP else "under" if r["score"] <= DOWN else None


def top(rows):
    """Each player's strongest market in a game, as the page lists him."""
    best = {}
    for r in sorted((r for r in rows if r["stat"] not in NO_LINE), key=lambda r: (-abs(r["score"] - 50), -r["avg"])):
        best.setdefault((r["game"], r["id"], side(r)), r)
    return list(best.values())


def tally(rows, way):
    """How one set of rows did when `way` is bet on all of them. `edge` is how much more often it came in than the book's own chance, its cut removed."""
    from picks.grade import returned, spread_of
    played = [r for r in rows if r["result"] != "void"]
    lined = [r for r in played if r["line"] is not None]
    decided = [r for r in lined if r["result"] != "push"]
    won, games = lambda r: r["result"] == way, lambda l: [r["game"] for r in l]
    out = {"n": len(played), "games": len(set(games(played))), "void": len(rows) - len(played), "record": [sum(map(won, decided)), sum(not won(r) for r in decided), len(lined) - len(decided)]}
    if decided:
        rate, luck = spread_of([float(won(r)) for r in decided], games(decided))
        out |= {"rate": round(rate, 4), "range": luck}
    if both := [r for r in decided if r["book_over"] is not None]:
        chance = lambda r: r["book_over"] if way == "over" else 1 - r["book_over"]
        gap, luck = spread_of([won(r) - chance(r) for r in both], games(both))
        out["edge"] = {"n": len(both), "book": round(sum(map(chance, both)) / len(both), 4), "gap": round(gap, 4), "range": luck}
    if priced := [r for r in lined if r[way] is not None]:
        got, luck = spread_of([returned("push" if r["result"] == "push" else "won" if won(r) else "lost", r[way]) or 0. for r in priced], games(priced))
        out["money"] = {"n": len(priced), "got": round(got, 4), "range": luck}
    if usual := sum(r["avg"] for r in played):
        # His average against an average opponent, what this opponent should have made of it, and what happened.
        out["change"] = {"said": round(sum(r["vs"] for r in played) / usual - 1, 4), "was": round(sum(r["actual"] for r in played) / usual - 1, 4)}
    return out


def trap_unders(rows):
    """The one fixed test (see the top of this file), on its first 300 bets."""
    order, best = list(TRAP_MARKETS), {}
    for r in sorted((r for r in rows if r["kickoff"] >= TRAP_FROM and r["score"] <= TRAP_SCORE and r["pos"] == TRAP_MARKETS.get(r["stat"]) and r["result"] in ("over", "under", "push")), key=lambda r: (r["score"], order.index(r["stat"]))):
        best.setdefault((r["game"], r["id"]), r)
    bets = sorted((r for r in best.values() if r["result"] != "push"), key=lambda r: (r["kickoff"], r["game"], r["id"]))[:TRAP_BETS]
    wins = lambda n: sum(r["result"] == "under" for r in bets[:n])
    out = {"from": TRAP_FROM, "state": "running", **tally(bets, "under")}
    if len(bets) >= TRAP_LOOK and wins(TRAP_LOOK) < TRAP_LEAST:
        out["state"] = "stopped"
    elif len(bets) == TRAP_BETS:
        out["state"] = "passed" if wins(TRAP_BETS) >= TRAP_WINS and out.get("money", {}).get("got", 0) > 0 else "failed"
    return out


def record(league, rows, at):
    out = {"schema": 1, "league": league, "updated": iso(at), **totals(rows)}
    if later := [r for r in rows if league in NEW_SCORES and r["kickoff"] >= NEW_SCORES[league]]:
        out["since"] = totals(later)
    if league == "nfl":
        out["trap_unders"] = trap_unders(rows)
    return out


def totals(rows):
    out = {"from": min((r["kickoff"] for r in rows), default=None), "to": max((r["kickoff"] for r in rows), default=None), "games": len({r["game"] for r in rows}), "lists": {}}
    first = {(r["game"], r["id"], r["stat"]) for r in top([r for r in rows if side(r)])}
    for name, way in (("nightmares", "over"), ("traps", "under")):
        every = [r for r in rows if side(r) == way]
        shown = [r for r in every if (r["game"], r["id"], r["stat"]) in first]
        parts = lambda k: {v: tally([r for r in every if r[k] == v], way) for v in sorted({r[k] for r in every})}
        out["lists"][name] = {"top": tally(shown, way), "strong": tally([r for r in shown if abs(r["score"] - 50) >= STRONG], way), "all": tally(every, way), "stats": parts("stat"), "confidence": parts("confidence")}
    # What the same bets did on everyone else, to tell a good list from a night of overs.
    rest = [r for r in rows if side(r) is None]
    out["rest"] = {"over": tally(rest, "over"), "under": tally(rest, "under")}
    return out


def update(league, truth, at, home=HOME, picks_home=None):
    """Grades the saved games in `truth` ({game: picks.grade.Truth}), again if a stat was corrected, and rewrites the totals. Returns the games graded."""
    from picks import grade as picks
    files, done = picks.games(picks_home or picks.HOME, league), []
    for name, t in sorted(truth.items()):
        path = home / "games" / league / f"{name}.json"
        if not path.exists():
            continue
        saved = json.loads(path.read_text(encoding="utf-8"))
        if utc(saved["as_of"]) >= utc(saved["kickoff"]):
            raise ValueError(f"{name}: matchups not from before the game")
        f, game = files.get(name, (None, None))
        sheet = home / "results" / league / f"{f.parent.name if f else 'other'}.csv"
        rows = []
        if sheet.exists():
            with sheet.open(encoding="utf-8", newline="") as s:
                rows = [r for r in csv.DictReader(s) if r["game"] != name]
        rows += [{k: picks.text(v) for k, v in r.items()} for r in grade(saved, game, t)]
        buffer = io.StringIO()
        w = csv.DictWriter(buffer, FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["kickoff"], r["game"])))
        sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.write_text(buffer.getvalue(), encoding="utf-8")
        done.append(name)
    if done:
        (home / "results" / league / "record.json").write_text(json.dumps(record(league, read(home, league), at), separators=(",", ":")), encoding="utf-8")
    print(f"matchups: {len(done)} {league} games graded")
    return done


def publish(league, truth, at):
    """What the grading of the picks calls. A failure is reported on the run's page but never stops the picks."""
    try:
        return update(league, truth, at)
    except Exception as err:
        traceback.print_exc()
        print(f"::error title=Matchups were not graded::{league}: {err}", flush=True)
        return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league", choices=("nfl", "nba"))
    ap.add_argument("--backfill", action="store_true", required=True)
    a = ap.parse_args()
    print(f"{len(backfill(a.league))} games saved from the lists published before they started")


if __name__ == "__main__":
    main()
