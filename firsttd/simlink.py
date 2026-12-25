"""Link to the snap-by-snap simulator: its first touchdowns, and the test that both models agree.

    python -m firsttd.simlink [--sims 40000] [--seed 1]

The drive model stays in charge until the simulator passes its own backtest. The simulator says so by writing
sim/params/backtest.json with {"passed": true}.

What is read from a play log (sim/engine/game.py, Game.play): sim, step, off, kind, scored, end_clock and qtr. If a later
version adds a `scorer` column of player IDs, the scorers are read too.

The simulator hands over one file per game with `publish`; export.py picks it up with `published`. See SCHEMA.md.
"""
import argparse
import csv
import json
import os
from datetime import timedelta
from pathlib import Path

import numpy as np

from sim.engine import game as gm
from sim.timeutil import iso, utc

REPO = Path(__file__).resolve().parents[1]
GATE = REPO / "sim" / "params" / "backtest.json"
OUTCOMES = ["home_rush", "home_pass", "away_rush", "away_pass", "home_dst", "away_dst", "none"]     # same order as team.OUTCOMES
TEAM_GAP, PLAYER_GAP, PLAYER_SHARE, ANYTIME_GAP = 0.02, 0.01, 0.20, 0.01
PUBLISHED = REPO / "data" / "sim" / "firsttd"
FRESH = timedelta(hours=24)
UNLISTED = ("other:home", "other:away", "dst:home", "dst:away")            # stand-ins for scorers without a player ID
KICKS = (gm.KICKOFF, gm.FREE_KICK, gm.ONSIDE)


def ready(path=GATE):
    """True only when the simulator has recorded that it passed its own backtest."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("passed") is True
    except (OSError, ValueError, AttributeError):
        return False


def touchdowns(log):
    """Every simulated touchdown in play order: sim, side (0 home), kind (0 rush, 1 pass, 2 return), drive number, quarter, scorer.

    A scramble is a rushing touchdown, as in the official scoring.
    """
    order = np.lexsort((log["step"], log["sim"]))
    r = {k: v[order] for k, v in log.items()}
    sim, off, kick = r["sim"], r["off"].astype(int), np.isin(r["kind"], KICKS)
    new_sim = np.r_[True, sim[1:] != sim[:-1]]
    # A possession starts at the first snap after a kickoff or after the ball changes hands.
    turn = ~kick & np.r_[True, (off[1:] != off[:-1]) | kick[:-1] | new_sim[1:]]
    count = np.cumsum(turn)
    before = np.maximum.accumulate(np.where(new_sim, count - turn, 0))
    drive = count - before
    own, other = r["scored"] == gm.TOUCHDOWN, r["scored"] == gm.DEFENSIVE_TOUCHDOWN
    at = np.flatnonzero(own | other)
    kind = np.where(other | kick, 2, np.where(r["kind"] == gm.PASS, 1, 0))
    # The log's quarter is the one the play began in, which is how a scorer's quarter is recorded.
    out = {"sim": sim[at], "side": np.where(other, 1 - off, off)[at], "kind": kind[at], "drive": drive[at], "qtr": r["qtr"][at].astype(int), "returned_kick": (own & kick)[at]}
    if "scorer" in r:
        out["scorer"] = r["scorer"][at]
    return out


def receivers(log, sims):
    """Which side received the opening kickoff in each sim."""
    out = np.zeros(sims, int)
    first = log["step"] == 0
    out[log["sim"][first]] = log["off"][first]
    return out


def frequencies(log, sims):
    """First-touchdown frequencies in the same shape team.predict returns, plus Monte Carlo standard errors and counts."""
    t, opener = touchdowns(log), receivers(log, sims)
    first = np.unique(t["sim"], return_index=True)[1]                      # rows are in play order within each sim
    side, kind = t["side"][first], t["kind"][first]
    counts = np.zeros(7)
    np.add.at(counts, np.where(kind == 2, 4 + side, 2 * side + kind), 1)
    counts[6] = sims - len(first)
    game = counts / sims
    team = {}
    for s, name in enumerate(("home", "away")):
        mine = np.flatnonzero(t["side"] == s)
        own = mine[np.unique(t["sim"][mine], return_index=True)[1]]
        p = np.bincount(t["kind"][own], minlength=3) / sims
        team[name] = [*map(float, p), float(1 - p.sum())]
    offense = kind < 2
    opening = [float(((t["drive"][first] == 1) & offense & (side == s) & (opener[t["sim"][first]] == s)).sum() / sims) for s in (0, 1)]
    drive = np.maximum(t["drive"][first], 1)                               # a returned opening kick counts with drive 1
    return {"game": game.tolist(), "error": np.sqrt(game * (1 - game) / sims).tolist(), "team": team, "opening": {"home": opening[0], "away": opening[1]},
            "drives": [{"n": n, "p": float((drive == n).sum() / sims)} for n in range(1, 7)], "q1": float((t["qtr"][first] == 1).sum() / sims), "receives": float((opener == 0).mean()), "sims": sims, "source": "simulator"}


def scorers(log, sims):
    """{player: (P first, P club's first, P anytime)} once the simulator names scorers; {} until then."""
    t = touchdowns(log)
    if "scorer" not in t:
        return {}
    who, sim, side = t["scorer"], t["sim"], t["side"]
    first = np.unique(sim, return_index=True)[1]
    club = np.unique(sim.astype(np.int64) * 2 + side, return_index=True)[1]
    out = {}
    for p in np.unique(who):
        if p in ("", None):
            continue
        m = who == p
        out[str(p)] = (float(m[first].sum() / sims), float(m[club].sum() / sims), float(len(np.unique(sim[m])) / sims))
    return out


def as_prediction(game_id, freq):
    return {"game_id": game_id, **{k: freq[k] for k in ("game", "team", "opening", "drives", "q1", "receives")}, "error": freq["error"], "source": "simulator", "sims": freq["sims"]}


def results(log, sims):
    """Everything a published file says about one game. Without a `scorer` column there are no players, only clubs.

    A touchdown whose scorer is empty belongs to the club's unlisted players, or to its defense and special teams if it was a return.
    """
    out = {**frequencies(log, sims), "players": {}, "other": {}, "dst": {}}
    if "scorer" not in log:
        return out
    own = np.asarray(log["scored"]) == gm.TOUCHDOWN
    side = np.where(own, log["off"], 1 - np.asarray(log["off"])).astype(int)
    back = ~own | np.isin(log["kind"], KICKS)
    name = [str(w) if w else UNLISTED[2 * b + s] for w, b, s in zip(log["scorer"], back, side)]
    who = scorers({**log, "scorer": np.array(name, dtype=object)}, sims)
    part = {k: list(who.pop(k, (0.0, 0.0, 0.0))) for k in UNLISTED}
    return {**out, "players": {k: list(v) for k, v in who.items()}, "other": {s: part[f"other:{s}"] for s in ("home", "away")}, "dst": {s: part[f"dst:{s}"][0] for s in ("home", "away")}}


def publish(game, found, as_of, inactives_known, folder=PUBLISHED):
    """Writes one game for the first touchdown model. `game` needs game_id, season, week and kickoff; `found` comes from `results`."""
    if utc(as_of) >= utc(game["kickoff"]):
        raise ValueError(f"{game['game_id']}: {iso(as_of)} is not before kickoff")
    path = Path(folder) / f"{game['season']}-wk{game['week']:02d}" / f"{game['game_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {**as_prediction(game["game_id"], found), **{k: found[k] for k in ("players", "other", "dst")}, "as_of": iso(as_of), "inactives_known": bool(inactives_known)}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)
    return path


def published(game, at, folder=PUBLISHED):
    """The simulator's file for a game if it can be used at `at`: made by then, before kickoff and within a day. Otherwise None."""
    path = Path(folder) / f"{game['season']}-wk{game['week']:02d}" / f"{game['game_id']}.json"
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        made = utc(d["as_of"])
        good = d["game_id"] == game["game_id"] and len(d["game"]) == 7 and d["sims"] > 0 and {"team", "opening", "drives", "q1", "receives", "error", "inactives_known"} <= set(d)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"{game['game_id']}: simulator file not usable: {err!r}")
        return None
    return d if good and made <= at and made < game["kickoff"] and at - made <= FRESH else None


def standard_error(p, sims):
    return float(np.sqrt(p * (1 - p) / sims))


def club_chances(game):
    """Home, away, and no touchdown, counting each club's returns as its own."""
    g = game
    return {"home": g[0] + g[1] + g[4], "away": g[2] + g[3] + g[5], "none": g[6]}


def reconcile(drive, sim, drive_players=None, sim_players=None):
    """Reasons the two models disagree, as sentences for the page. An empty list means they agree.

    Clubs: within 2 points. A player's first touchdown: within 1 point or 20% of the value, whichever is wider.
    Anytime: within 1 point, which allows for the simulator's sampling error.
    """
    flags, a, b = [], club_chances(drive["game"]), club_chances(sim["game"])
    for k, name in (("home", "Home club first"), ("away", "Away club first"), ("none", "No touchdown")):
        if abs(a[k] - b[k]) > TEAM_GAP + 1e-9:
            flags.append(f"{name}: drive model {a[k]:.1%}, simulator {b[k]:.1%}")
    dp, sp = drive_players or {}, sim_players or {}
    for p in sorted({*dp, *sp}) if dp and sp else []:
        x, y = dp.get(p, (0, 0, 0)), sp.get(p, (0, 0, 0))
        if abs(x[0] - y[0]) > max(PLAYER_GAP, PLAYER_SHARE * max(x[0], y[0])) + 1e-9:
            flags.append(f"{p} first touchdown: drive model {x[0]:.1%}, simulator {y[0]:.1%}")
        if abs(x[2] - y[2]) > ANYTIME_GAP + 1e-9:
            flags.append(f"{p} anytime touchdown: drive model {x[2]:.1%}, simulator {y[2]:.1%}")
    return flags


def simulate(sims=40_000, seed=1):
    """First touchdowns from the simulator as it stands: two league-average clubs."""
    from sim.models.league import League
    return frequencies(gm.Game(League(), sims, seed).play(), sims)


def actual(seasons=(2024, 2025, 2026), folder=REPO / "data" / "firsttd" / "labels"):
    """Shares of real first touchdowns, sides pooled: rush, pass, defense or return, none, first quarter."""
    rows = [r for s in seasons for r in csv.DictReader((folder / f"{s}.csv").open(encoding="utf-8")) if r["unit"]]
    n, hit = len(rows), lambda f: sum(map(f, rows)) / len(rows)
    return {"n": n, "rush": hit(lambda r: r["unit"] == "offense" and r["kind"] == "rush"), "pass": hit(lambda r: r["unit"] == "offense" and r["kind"] == "pass"), "return": hit(lambda r: r["unit"] in ("defense", "special")),
            "none": hit(lambda r: r["unit"] == "none"), "q1": hit(lambda r: r["qtr"] == "1")}


def pooled(pred):
    g = pred["game"]
    return {"rush": g[0] + g[2], "pass": g[1] + g[3], "return": g[4] + g[5], "none": g[6], "q1": pred["q1"]}


def report(sim, drive=None):
    """Table comparing the simulator, the drive model if given, and real games."""
    real, s, d = actual(), pooled(sim), pooled(drive) if drive else None
    out = [f"| First touchdown | Real, {real['n']} games | Simulator, {sim['sims']:,} games |" + (" Drive model |" if d else ""), "|---|---|---|" + ("---|" if d else "")]
    for k, name in (("rush", "Rushing"), ("pass", "Receiving"), ("return", "Defense or return"), ("none", "None in the game"), ("q1", "Scored in the first quarter")):
        out.append(f"| {name} | {real[k]:.1%} ± {1.96 * np.sqrt(real[k] * (1 - real[k]) / real['n']):.1%} | {s[k]:.1%} |" + (f" {d[k]:.1%} |" if d else ""))
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sims", type=int, default=40_000)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    f = simulate(a.sims, a.seed)
    print(report(f))
    print(f"opening drive touchdown {sum(f['opening'].values()):.1%}; simulator ready: {ready()}")
