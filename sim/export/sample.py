"""Made-up games for building and testing the page. The engine and the export are real; the teams, players and inputs are not.

    python -m sim.export.sample [folder]

Writes data/sim-style files for two invented games, an index and an invented track record, all marked as samples.
"""
import sys
from pathlib import Path

import numpy as np
import polars as pl

from ..engine import game as gm
from ..models.league import League
from ..models.strength import anchor
from ..engine.cast import Cast
from ..models.tables import Q
from ..models.usage import SHARE_BINS, share_row
from . import game, profile as profiles, replay, rerun, stats

OUT = Path(__file__).resolve().parents[1] / "cache" / "sample"
AS_OF, SIMS, STAGE_SIMS = "2026-12-25T05:10:00Z", 10_000, 4_000
#        slot, position, usual snap share, targets per snap, carries per snap
ROSTER = [("QB 1", "QB", 1.00, 0, .05), ("QB 2", "QB", 0, 0, .05), ("RB 1", "RB", .62, .10, .60), ("RB 2", "RB", .33, .13, .55), ("RB 3", "RB", .06, .08, .45), ("WR 1", "WR", .90, .24, .01),
          ("WR 2", "WR", .82, .20, .01), ("WR 3", "WR", .64, .17, .02), ("WR 4", "WR", .22, .14, 0), ("TE 1", "TE", .78, .18, 0), ("TE 2", "TE", .36, .09, 0)]
TEAMS = {"HCG": ("Harbor City Gulls", "Gulls", "#0f4c81"), "SFB": ("Summit Falls Bison", "Bison", "#8a3b12"), "LKP": ("Lakeport Pilots", "Pilots", "#5b2a86"), "CRO": ("Cedar Ridge Owls", "Owls", "#1f6b45")}
GAMES = [
    {"game": "2026_17_SFB_HCG", "home": "HCG", "away": "SFB", "kickoff": "2026-12-27T18:00:00Z", "seed": 11, "strength": (24.8, 20.6), "market": (3.0, 46.5), "blend": (25.3, 21.4), "pace": (-.25, -.10), "weather": (0, 0),
     "out": ("home", "WR 2"), "roof": "dome", "venue": "Harbor Dome", "sky": None, "note": "Both offenses like to hurry"},
    {"game": "2026_17_LKP_CRO", "home": "CRO", "away": "LKP", "kickoff": "2026-12-28T01:20:00Z", "seed": 12, "strength": (20.3, 22.0), "market": (-2.5, 39.5), "blend": (18.6, 20.9), "pace": (.20, .15), "weather": (-.22, -.22),
     "out": ("away", "RB 1"), "roof": "outdoors", "venue": "Ridge Field", "sky": {"temp_c": -4, "wind_kmh": 34, "gust_kmh": 55, "precip_mm": 0, "snow_cm": 0.5, "at": "2026-12-25T00:00:00Z"}, "note": "Both offenses take their time"},
]


def shares(rng, sims, out=None):
    """Snap share for each player in each sim. When someone sits, his snaps go to the next men at his position."""
    base = np.array([p[2] for p in ROSTER])
    names, pos = [p[0] for p in ROSTER], np.array([p[1] for p in ROSTER])
    if out:
        i = names.index(out)
        behind = np.flatnonzero((pos == pos[i]) & (np.arange(len(pos)) != i))
        room = 0.95 - base[behind]
        base[behind] += base[i] * room / room.sum()
        base[i] = 0
    a = np.where(base[:, None] > 0, rng.beta(np.maximum(base, .01)[:, None] * 22, np.maximum(1 - base, .02)[:, None] * 22, (len(base), sims)), 0)
    a[pos == "QB"] = base[pos == "QB"][:, None]
    return base, a


def cast(log, sims, seed, out):
    """Gives every pass and carry to one of the made-up players, in the engine's own slot columns."""
    rng = np.random.default_rng(seed)
    usual, share = zip(*(shares(rng, sims, out[1] if out and out[0] == w else None) for w in ("home", "away")))
    log = stats.ordered(log)
    n, off, sim = len(log["sim"]), log["off"], log["sim"]
    # Now and then a starting quarterback leaves early, or sits once the game is out of reach.
    leaves = np.where(rng.random((2, sims)) < 0.03, rng.integers(0, 3600, (2, sims)), 9999)
    left = np.where(log["qtr"] <= 2, log["clock"] + 1800, np.where(log["qtr"] <= 4, log["clock"], 0))
    backup = (3600 - left > leaves[off, sim]) | ((log["qtr"] == 4) & (np.abs(log["home"] - log["away"]) >= 24) & (log["clock"] < 480))
    qb = np.where(backup, 1, 0)
    kind, air = log["kind"], log["air"]
    m = stats.masks(log)
    passer = np.where(m["throw"] | m["sack"], qb, -1)
    player = np.full(n, -1)
    pos = np.array([p[1] for p in ROSTER])

    def pick(rows, weight):
        c = np.cumsum(weight, 0)
        return (rng.random(len(rows)) * c[-1] > c).sum(0)

    rows = np.flatnonzero(kind == gm.PASS)
    fit = np.select([pos == "RB", pos == "TE"], [0, 1], 2)
    depth = np.array([[3.0, .5, .12], [1.0, 1.2, .5], [.7, 1.1, 1.4]])[fit][:, np.digitize(air[rows], [3, 15])]
    on = np.stack(share)[off[rows], :, sim[rows]].T
    player[rows] = pick(rows, on * np.array([p[3] for p in ROSTER])[:, None] * depth)
    rows = np.flatnonzero(kind == gm.RUN)
    on = np.stack(share)[off[rows], :, sim[rows]].T.copy()
    on[0], on[1] = qb[rows] == 0, qb[rows] == 1
    player[rows] = pick(rows, on * np.array([p[4] for p in ROSTER])[:, None])
    own = (kind == gm.SCRAMBLE) | (kind == gm.KNEEL)
    player[own] = qb[own]
    plays = stats.team_stats(log, sims)["PLAYS"]
    snaps = np.concatenate([np.concatenate([np.round(share[s] * plays[s]), np.zeros((1, sims))]) for s in (0, 1)])
    late = np.bincount((off * sims + sim)[m["snap"] & backup], minlength=2 * sims).reshape(2, sims)
    size = len(ROSTER) + 1
    for s in (0, 1):
        snaps[s * size], snaps[s * size + 1] = plays[s] - late[s], late[s]
    slots = np.arange(2 * size).reshape(2, size)
    return stats.attach({**log, "passer": passer, "player": player}, slots[:, :-1], slots[:, -1]), snaps.astype(int), usual


def people(g, usual):
    out = []
    for s, w in enumerate(("home", "away")):
        nick = TEAMS[g[w]][1]
        for i, (name, pos, share, _, _) in enumerate(ROSTER):
            gone, now = g["out"] == (w, name), float(usual[s][i])
            why = ["Listed out"] if gone else [f"{nick} {g['out'][1]} is out, so those snaps move here"] if now > share + .005 else []
            out.append({"id": f"{g[w]}-{name.replace(' ', '')}", "name": f"{nick} {name}", "team": w, "pos": pos, "snap_share": {"recent": round(share, 3), "projected": round(now, 3)}, "reasons": why, "status": "Out" if gone else None})
        out.append({"id": f"{g[w]}-K1", "name": f"{nick} K 1", "team": w, "pos": "K", "snap_share": None, "reasons": [], "status": None})
    return out


def stage_runs(league, g):
    """The same game rebuilt one input at a time."""
    n, add = lambda *v: np.array(v, float), lambda a, b: {k: a.get(k, 0) + b.get(k, 0) for k in {*a, *b}}
    level = gm.Game(league, STAGE_SIMS, 1)
    level.play()
    mean = float(level.score.mean())
    steps = [("Average teams", "Two league-average teams on a neutral field", {}, None)]
    strong = anchor(league, [{}], [g["strength"]], seed=2)[0][0]
    steps.append(("Team strength", f"Ratings expect {g['strength'][0]} to {g['strength'][1]}, against {mean:.1f} each for average teams", strong, None))
    style = {"passes": n(.18, -.12), "air": n(.10, -.08), "sack": n(-.08, .10)}
    steps.append(("Matchup", "How each offense's style meets the other defense", add(strong, style), None))
    steps.append(("Pace", g["note"], add(steps[-1][2], {"pace": n(*g["pace"])}), None))
    steps.append(("Weather", "Indoors, so nothing changes" if g["sky"] is None else "Strong wind takes away deep passes", add(steps[-1][2], {"complete": n(*g["weather"]), "air": n(*g["weather"])}), None))
    hurt = n(*[-.12 if g["out"][0] == w else 0 for w in ("home", "away")])
    steps.append(("Injuries", f"{TEAMS[g[g['out'][0]]][1]} {g['out'][1]} is out", add(steps[-1][2], {"complete": hurt, "run_yards": hurt}), g["out"]))
    steps.append(("Market", f"Pulled toward the line: {TEAMS[g['home' if g['market'][0] > 0 else 'away']][1]} by {abs(g['market'][0]):g}, total {g['market'][1]:g}", anchor(league, [steps[-1][2]], [g["blend"]], seed=3)[0][0], g["out"]))
    return steps


def lines(log, sims, players, snaps):
    """Pretend lines near the middle of each distribution, off by a little so the two sides differ."""
    s, rng, out = stats.player_stats(stats.ordered(log), sims, len(players), snaps), np.random.default_rng(5), {}
    floor = {"PASSY": 100, "CMP": 8, "ATT": 12, "PASSTD": .7, "RUSHY": 9, "RUSH": 4, "RECY": 12, "REC": 1.5}
    for i, p in enumerate(players):
        for k, least in floor.items():
            v = s[k][i]
            if v.mean() >= least:
                value = max(0.5, float(np.floor(np.median(v) * rng.normal(1, .07))) + .5)
                move = LADDER_MOVE.get(k, 1) * int(rng.integers(-1, 2))
                out[(p["id"], k)] = {"value": value, "open": max(0.5, value + move), "at": "2026-12-25T03:05:09Z", "book": "Sample book", "price": None}
    return out


LADDER_MOVE = {"PASSY": 6, "RUSHY": 3, "RECY": 3}


class Lineups:
    """Stands in for the fitted usage model, so that the real Cast can put the made-up players on the field."""

    def __init__(self, g, seed=4):
        rng, level = np.random.default_rng(seed), (np.arange(2 * SHARE_BINS) % SHARE_BINS + .5) / SHARE_BINS
        row = lambda p, wild: np.sort(np.rint(1000 * rng.beta(p * wild, (1 - p) * wild, Q)))
        self.table = {k: np.stack([row(p, 22) for p in level]).astype(np.int16) for k in ("RB", "WR", "TE")}
        self.table["QB"] = np.stack([np.r_[np.linspace(0, 990, early), np.full(Q - early, 1000)] for early in (90, 40)]).astype(np.int16)
        self.g = g

    def team(self, _, abbr):
        w, rows = "home" if abbr == self.g["home"] else "away", []
        base = shares(np.random.default_rng(0), 1, self.g["out"][1] if self.g["out"][0] == w else None)[0]
        for (name, pos, _, targets, carries), share in zip(ROSTER, base.tolist()):
            if share or pos == "QB":
                rows.append({"gsis_id": f"{abbr}-{name.replace(' ', '')}", "full_name": f"{TEAMS[abbr][1]} {name}", "group": pos, "p_active": 1.0 if pos == "QB" else .97, "snap_share": .97 if pos == "QB" else share, "share_usual": 1.0 if name == "QB 1" else .1,
                             "last_partial": False, "targets_per_snap": float(targets), "carries_per_snap": float(carries), "close_targets_factor": 1.2 if pos == "TE" else 1.0, "close_carries_factor": 1.3 if name == "RB 1" else 1.0})
        return pl.DataFrame(rows), 2

    def kicker(self, _, abbr):
        return {"gsis_id": f"{abbr}-K1", "full_name": f"{TEAMS[abbr][1]} K 1"}


EFFECTS = {("qb", "complete", "HCG-QB1"): .10, ("qb", "scramble", "SFB-QB1"): .30, ("rec", "air", "HCG-WR1"): .25, ("rec", "after_catch", "SFB-TE1"): .15, ("run", "run_yards", "HCG-RB1"): .08}


def dressed(g, sims, seed=0):
    """The made-up lineups as the engine takes them. Returns the usage stand-in too."""
    usage = Lineups(g)
    return Cast(usage, EFFECTS, {}, [(g["game"], g["home"], g["away"])], sims, seed), usage


def one(league, g, sims=SIMS):
    runs = []
    for label, note, shift, out in stage_runs(league, g):
        last = label == "Market"
        n = sims if last else STAGE_SIMS
        log, snaps, usual = cast(gm.Game(league, n, g["seed"], shifts=shift).play(), n, g["seed"], out)
        runs.append((label, note, log, n))
    who = people(g, usual)
    averages(who, log, sims, snaps, g["seed"])
    team = lambda a: {"abbr": a, "name": TEAMS[a][0], "color": TEAMS[a][2]}
    meta = {"game": g["game"], "espn": None, "season": 2026, "week": 17, "kickoff": g["kickoff"], "as_of": AS_OF, "seed": g["seed"], "versions": {"engine": "sample", "league": "2026-12-25"}, "neutral": False, "venue": g["venue"], "roof": g["roof"],
            "home": team(g["home"]), "away": team(g["away"]), "market": {"home_by": g["market"][0], "home_by_open": g["market"][0] - .5, "total": g["market"][1], "total_open": g["market"][1] + 1, "at": "2026-12-25T03:05:09Z", "book": "Sample book"},
            "weather": g["sky"], "out": [{"name": p["name"], "team": p["team"], "pos": p["pos"], "status": p["status"]} for p in who if p["status"]]}
    main = game.build(log, sims, who, meta, lines(log, sims, who, snaps), snaps, runs, sample=True, trust={"lift": -.05, "trust": .25})
    main["absent"], main["profile"] = absent(g, who), profile(g, who)
    plays, (lineups, usage) = stats.ordered(log), dressed(g, 1)
    home, betas = replay.fit_win_probability(plays, replay.home_result(stats.period_points(plays, sims).sum(1)))
    main["setup"] = rerun.setup("2026-wk17/engine.json", False, shift, [rerun.side(lineups, s) for s in (0, 1)], betas)
    return main, replay.build(log, sims, who, meta, sample=True, home=home), usage


def absent(g, who):
    """Pretend records of the team's games with and without the player who is out."""
    w, name = g["out"]
    p, mate = next(p for p in who if p["team"] == w and p["status"]), next(p for p in who if p["team"] == w and p["name"].endswith("TE 1"))
    games = lambda n, won, points: {"games": n, "record": [won, n - won, 0], "points": points, "allowed": 22.4, "yards_per_play": 5.6, "pass_share": .58}
    stat = "carries" if p["pos"] == "RB" else "targets"
    row = {"id": p["id"], "name": p["name"], "pos": p["pos"], "group": p["pos"], "status": "Out", "injury": "Hamstring", "usual": p["snap_share"]["recent"], "missed": 2, "last_week": 14, "with": games(12, 7, 24.1), "without": games(2, 1, 19.5), "neither": 1, "other_qb": 1,
           "work": {"stat": stat, "own": 7.8, "moved": [{"id": mate["id"], "name": mate["name"], "with": 4.1, "with_games": 12, "without": 7.5, "without_games": 2}]}}
    new = {**row, "id": f"{g[w]}-T1", "name": f"{TEAMS[g[w]][1]} T 1", "pos": "T", "group": "OL", "missed": 0, "last_week": 16, "without": None, "neither": 0, "work": None}
    long = [{"id": f"{g[w]}-CB9", "name": f"{TEAMS[g[w]][1]} CB 9", "pos": "CB", "status": "Injured reserve or another list", "injury": None, "missed": 15, "last_week": None}]
    empty = {"games": 15, "named": False, "players": [], "long": [], "others": []}
    return {"home": empty, "away": empty, w: {"games": 15, "named": True, "players": [row, new], "long": long, "others": [f"{TEAMS[g[w]][1]} S 9"]}}


def profile(g, who):
    """Pretend season numbers: one team stands out in many ways, the other in none."""
    middle = {"points": 23.1, "pass_share": .57, "pace": 38.3, "pass_yards": 6.3, "run_yards": 4.1, "deep": .118, "play_action": .228, "sacked": .066, "blitz": .31, "sacks": .066, "to_WR": 148.1, "to_TE": 53.2, "to_RB": 32.4}
    out = {"teams": 32, "lately": 4}
    for w, places in (("home", (2, 5, 31, 1, 16, 32, 8, 25, 12)), ("away", (16,) * 9)):
        team = [p for p in who if p["team"] == w]
        number = lambda names: {k: [round(middle[k] * (1 + (16 - n) / 80), 4), n, middle[k]] for k, n in zip(names, places)}
        name = lambda end: next(p for p in team if p["name"].endswith(end))
        person = lambda end, games, share, recent: {"out": recent is None, "id": name(end)["id"], "name": name(end)["name"], "pos": name(end)["pos"], "games": games, "share": share, "recent": recent}
        out[w] = {"games": 15, "offense": number(profiles.OFFENSE), "defense": number(profiles.DEFENSE), "starts": {name("QB 1")["id"]: 15 if w == "home" else 3},
                  "ball": {"targets": [person("WR 1", 15, .262, .291), person("TE 1", 9, .184, None)], "carries": [person("RB 1", 15, .583, .512)]}}
    return out


def averages(who, log, sims, snaps, seed):
    """Pretend season averages: some players are projected over theirs and some under."""
    s, rng = stats.player_stats(stats.ordered(log), sims, len(who), snaps), np.random.default_rng(seed)
    for i, p in enumerate(who):
        p["season"] = None if p["pos"] == "K" else {"games": 2 if p["name"].endswith("RB 3") else 15, **{k: round(float(s[k][i].mean() * rng.normal(.95, .15)), 2) for k in ("PASSY", "CMP", "ATT", "PASSTD", "RUSHY", "RUSH", "RECY", "REC", "TD") if s[k][i].mean() > .02}}


def record():
    """An invented scorecard. The numbers only exist to show what the page looks like."""
    rng, out = np.random.default_rng(8), []
    for stat, n, sim, old in (("all", 5252, .247, .265), ("PASSY", 251, .249, .281), ("CMP", 247, .248, .268), ("ATT", 248, .251, .294), ("PASSTD", 232, .240, .242), ("RUSHY", 583, .248, .270), ("RUSH", 468, .249, .287), ("RECY", 1582, .246, .259), ("REC", 1641, .247, .257)):
        bins = np.maximum(1, (n * np.array([.01, .04, .11, .20, .24, .20, .12, .06, .02])).astype(int))
        chance = np.linspace(.12, .88, 9) + rng.normal(0, .008, 9)
        out.append({"stat": stat, "n": n, "brier": {"sim": sim, "old": old, "book": None}, "crps": {"sim": None, "old": None}, "inside": {"50": round(.5 + rng.normal(0, .012), 3), "80": round(.8 + rng.normal(0, .012), 3)},
                    "calibration": [[round(float(p), 3), round(float(rng.binomial(k, p) / k), 3), int(k)] for p, k in zip(chance, bins)],
                    "clv": {"n": int(n * .8), "toward": int(n * .30), "away": int(n * .27), "move": round(float(rng.normal(.02, .01)), 3)}})
    weeks = [{"season": 2026, "week": w, "n": int(rng.integers(280, 370)), "brier": {"sim": round(float(rng.normal(.247, .006)), 3), "old": round(float(rng.normal(.264, .007)), 3)}, "live": w >= 15} for w in range(1, 17)]
    p = np.linspace(.15, .85, 8)
    games = {"n": 224, "margin": {"sim": 9.7, "line": 9.5}, "total": {"sim": 10.4, "line": 10.3}, "win_brier": {"sim": .214, "line": .211}, "ats": [108, 109, 7], "ou": [110, 112, 2],
             "calibration": [[round(float(x), 3), round(float(rng.binomial(28, x) / 28), 3), 28] for x in p]}
    return {"schema": 1, "sample": True, "updated": AS_OF, "from": "2026-09-10", "to": "2026-12-22", "lines": "last", "stats": out, "games": games, "weeks": weeks}


def index_row(main, folder):
    m = main["meta"]
    return {**{k: m[k] for k in ("game", "espn", "season", "week", "kickoff", "as_of", "sims", "home", "away")}, "sample": main["sample"], "file": f"{folder}/{m['game']}.json", "replay": f"{folder}/{m['game']}-replay.json",
            "win": main["win"], "home_by": main["margin"]["q"][2], "total": main["total"]["q"][2], "score": [main["score"]["home"]["mean"], main["score"]["away"]["mean"]]}


def make(folder=OUT, sims=SIMS):
    folder, league, rows = Path(folder), League(), []
    for g in GAMES:
        main, stored, usage = one(league, g, sims)
        rows.append(index_row(main, "2026-wk17"))
        sizes = [game.write(folder / rows[-1][k], d) for k, d in (("file", main), ("replay", stored))]
        print(g["game"], "game file {:,} bytes, replay file {:,} bytes".format(*sizes))
    game.write(folder / "2026-wk17" / "engine.json", rerun.engine_file(league, usage.table, AS_OF, sample=True))
    game.write(folder / "record.json", record())
    game.write(folder / "plays.json", {"schema": 1, "sample": True, "from": "2026-09-10", "to": "2026-12-22", "edges": {"days": 50, "all": [500, .55], "over": [120, .48], "under": [380, .57]}, "above": {"beat": [1200, .55], "rest": [3100, .36], "line": [1100, .47], "every": [4200, .48]}})
    game.write(folder / "index.json", {"schema": 1, "sample": True, "updated": AS_OF, "games": rows})


if __name__ == "__main__":
    make(*sys.argv[1:2])
