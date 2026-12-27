"""Notes when a player newly ruled out, or back in, changes a projection by a lot. The sender in phone/sender turns the notes into phone alerts.

The scheduled runs call `note` just before new game files replace the published ones, so each game is compared with what the site
showed until then. Notes go to data/alerts/<nfl or nba>.json and stay for three days. Standard library only.
"""
import json
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from sim.timeutil import UTC, iso, utc

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "data" / "alerts"
KEEP = timedelta(days=3)
IN, OUT = .75, .2           # chances to play that count as in and out
GONE, LIKELY = .02, .3     # an "Out" player still in a file: no chance at all, or enough of one to call him questionable
WAS = .5                    # a player already unlikely to play is no news when he is ruled out
SHARE, MINUTES = .5, 24     # snaps or minutes of a player whose absence is always worth an alert
SOME_SHARE, SOME_MINUTES = .25, 12  # of one whose absence is worth it only when a teammate's projection moves a lot
YARDS, PASSING = 40, 150    # the same for rushing plus receiving yards, and for passing yards
MOVED = .15                 # a teammate's projection must move by this share of itself, and by at least this many:
UNITS = {"PASSY": 20, "RUSHY": 8, "RECY": 8, "PTS": 3, "REB": 2, "AST": 1.5}
LEAST = {"PASSY": 100, "RUSHY": 15, "RECY": 15, "PTS": 8, "REB": 3, "AST": 2}  # and one of the two projections must reach this
NAMES = {"PASSY": "passing yards", "RUSHY": "rushing yards", "RECY": "receiving yards", "PTS": "points", "REB": "rebounds", "AST": "assists"}


def mean(player, stat):
    return (player["stats"].get(stat) or {}).get("mean", 0.)


def role(p):
    """2 for a main player, 1 for one with some role, else 0."""
    share, minutes = (p.get("snap_share") or {}).get("projected", 0), (p.get("minutes") or {}).get("projected", 0)
    if share >= SHARE or minutes >= MINUTES or mean(p, "RUSHY") + mean(p, "RECY") >= YARDS or mean(p, "PASSY") >= PASSING:
        return 2
    return int(share >= SOME_SHARE or minutes >= SOME_MINUTES)


def ruled_out(main, side):
    """Names on one side that the file itself says are out. A player who only went missing from the data is not news."""
    m = main["meta"]
    listed = {o["name"] for o in m.get("out") or [] if o["team"] == side} | set((m.get("inactives") or {}).get(side) or [])
    notes = [r for p in main["players"] if p["team"] == side for r in p["reasons"]]
    return listed | {r.split(" is out")[0] for r in notes if " is out" in r}


def is_doubtful(player):
    """NBA files name the status they used. A doubtful player gets a small chance, which must not read as ruled out.
    One ESPN lists as out but due back by this game stays among the players, so his chance decides."""
    word = str(player.get("status") or "")
    return word.startswith("Doubtful") or word.startswith("Out") and GONE < player["p_play"] < LIKELY


def is_out(player, name, names):
    """Out, or as good as: a doubtful player counts too, so say which with `is_doubtful`."""
    return player["p_play"] <= OUT or is_doubtful(player) if player else name in names


def movers(old, new, side, skip):
    """The teammates whose projections moved most, biggest first: (name, stat, before, after). One stat each."""
    before, best = {p["id"]: p for p in old["players"]}, []
    for p in new["players"]:
        if p["team"] != side or p["id"] in skip or p["id"] not in before or p["p_play"] < WAS:
            continue
        found = []
        for stat, least in UNITS.items():
            a, b = mean(before[p["id"]], stat), mean(p, stat)
            if abs(b - a) >= max(least, MOVED * a) and max(a, b) >= LEAST[stat]:
                found.append((abs(b - a) / least, p["name"], stat, a, b))
        best += [max(found)] if found else []
    return [x[1:] for x in sorted(best, reverse=True)]


def main_stat(p):
    """What a player was projected for, in words."""
    stat = max((s for s in UNITS if s in p["stats"]), key=lambda s: mean(p, s) / LEAST[s], default=None)
    return f"{mean(p, stat):.0f} {NAMES[stat]}" if stat and mean(p, stat) >= .5 else None


def changes(old, new):
    """The alerts for one game, given its published file and the one about to replace it. At most one for each team."""
    out, m = [], new["meta"]
    if utc(m["as_of"]) <= utc(old["meta"]["as_of"]):
        return out
    for side in ("away", "home"):
        a, b = ({p["id"]: p for p in f["players"] if p["team"] == side} for f in (old, new))
        gone_now, gone_before = ruled_out(new, side), ruled_out(old, side)
        lost = [p for i, p in a.items() if p["p_play"] >= WAS and role(p) and is_out(b.get(i), p["name"], gone_now)]
        back = [p for i, p in b.items() if p["p_play"] >= IN and role(p) and is_out(a.get(i), p["name"], gone_before)]
        moved = movers(old, new, side, {p["id"] for p in lost + back})
        # A small role alone is no alert, unless it moved a teammate.
        lost, back = ([p for p in ps if role(p) == 2 or moved] for ps in (lost, back))
        if not lost and not back:
            continue
        lost.sort(key=lambda p: -role(p)); back.sort(key=lambda p: -role(p))
        unsure = [p for p in lost if p["id"] in b and is_doubtful(b[p["id"]])]
        gone = [p for p in lost if p not in unsure]
        names = lambda ps: ", ".join(p["name"] for p in ps[:3]) + (f" and {len(ps) - 3} more" if len(ps) > 3 else "")
        title = f"{m[side]['abbr']}: " + "; ".join([f"{names(gone)} out"] * bool(gone) + [f"{names(unsure)} doubtful"] * bool(unsure) + [f"{names(back)} back in"] * bool(back))
        said = [f"{p['name']} was projected for {s}." for p in lost[:1] if (s := main_stat(p))] + [f"{p['name']} is projected for {s}." for p in back[:1] if (s := main_stat(p))]
        said.append("Biggest changes: " + ", ".join(f"{n} {x:.0f} to {y:.0f} {NAMES[s]}" for n, s, x, y in moved[:3]) + "." if moved else "No teammate's projection moved much.")
        key = "|".join([m["game"], side] + sorted(f"{p['id']}-{'doubtful' if p in unsure else 'out'}" for p in lost) + sorted(f"{p['id']}-in" for p in back))
        out.append({"id": key, "at": m["as_of"], "league": m.get("league", "nfl"), "game": m["game"], "kickoff": m["kickoff"], "title": title, "body": f"{m['away']['abbr']} at {m['home']['abbr']}. " + " ".join(said)})
    return out


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def note(league, rows, source, target, home=HOME, at=None):
    """What the scheduled runs call before `rows` go from `source` to `target`. A failure is reported but never stops publishing."""
    try:
        at, path = at or datetime.now(UTC).replace(microsecond=0), home / f"{league}.json"
        kept = [x for x in (read(path) or {}).get("alerts", []) if utc(x["at"]) > at - KEEP]
        known = {x["id"] for x in kept}
        for row in rows:
            old = read(target / row["file"])
            if old and utc(row["kickoff"]) > at:
                kept += [x for x in changes(old, read(source / row["file"])) if x["id"] not in known]
        text = '{"schema":1,"alerts":[' + ",".join("\n" + json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in kept) + "\n]}\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return len(kept) - len(known)
    except Exception as err:
        traceback.print_exc()
        print(f"::error title=Injury alerts were not saved::{league}: {err}", flush=True)
        return 0
