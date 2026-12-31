"""Matchup Nightmares and Traps: which players this opponent helps or hurts most, compared with an average opponent.

    python -m matchups.lists nfl [--out data/matchups] [--sims n]
    python -m matchups.lists nba

Reads the simulator's published games that have not started and writes <out>/<league>.json for the Matchups page. NFL games are played
against the real and an average opponent (neutral.py). NBA players' averages are multiplied by what the defense allows (nba.py). It changes no projection. The scheduled simulator runs call it after they publish
(sim.live.refresh_matchups). The NFL needs the store of a simulator run (sim.ingest.build); the NBA downloads the release files it lacks.

A score says how unusual the opponent's effect is. It is not a chance to beat a line, and a good matchup is not a wrong price.
"""
import argparse
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from . import neutral, pull

ROOT = Path(__file__).resolve().parents[1]
DATA = {"nfl": ROOT / "data" / "sim", "nba": ROOT / "data" / "sim-nba"}
SCHEMA = 1
LEAST_PLAY = .5     # below this chance to play, a player is left out
DOUBT = .8          # below this one, confidence drops a level

# From replays of past games against the real and an average opponent (REPORTS.md, "How much an opponent moves an NFL player" and the NBA one).
# share: how much of the simulated change came true, at most 1. proof: that share divided by its error. spread: the usual size of the change (log), luck removed.
# least: the average he needs against an average opponent to be listed. A market without proof of 2 is not listed at all.
TESTED = json.loads((Path(__file__).resolve().parent / "tested.json").read_text(encoding="utf-8"))
SPLIT = {"PASSY": ("ATT", "Pass attempts", "yards per attempt"), "RUSHY": ("RUSH", "Carries", "yards per carry"), "RECY": ("TGT", "Targets", "yards per target"), "REC": ("TGT", "Targets", "catch rate"), "CMP": ("ATT", "Pass attempts", "completion rate")}
LEVELS = ("Low", "Moderate", "High")
# Numbers about the opponent, shown only when they point the same way as the change. Words: (text, names of the two ends, 1 if a high number helps the player).
NFL_FACTS = {"RUSHY": ("run_yards",), "RUSH": ("run_yards",), "PASSY": ("pass_yards", "sacks"), "CMP": ("pass_yards", "sacks"), "ATT": ("pass_yards",), "RECY": ("pass_yards",), "REC": ("pass_yards",)}
MORE = ("most", "fewest")
NFL_WORDS = {"run_yards": ("allows {v:.1f} yards per run ({place})", MORE, 1), "pass_yards": ("allows {v:.1f} yards per pass play ({place})", MORE, 1), "sacks": ("gets a sack on {v:.0%} of pass plays ({place})", MORE, -1)}
NBA_FACTS = {"PTS": ("pts", "fta", "rim_a", "t3a"), "PRA": ("pts", "ast", "drb"), "AST": ("ast",), "REB": ("drb", "orb"), "3PM": ("t3m", "t3a"), "BLK": ("blk", "rim_a")}
NBA_WORDS = {k: ("allows {v:.0%} {way} " + text + " ({place})", MORE, 1) for k, text in {"pts": "points than average", "fta": "free throws", "rim_a": "shots at the rim", "t3a": "three-point tries", "t3m": "made threes",
             "ast": "assists than average", "drb": "defensive rebounds than average", "orb": "offensive rebounds than average", "blk": "blocks than average"}.items()}
PRA = ("PTS", "REB", "AST")


def utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def upcoming(league, at, data=None):
    """(index entry, game file) for every published game that has not started."""
    folder = data or DATA[league]
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    return [(g, json.loads((folder / g["file"]).read_text(encoding="utf-8"))) for g in index["games"] if utc(g["kickoff"]) > at]


def confidence(proof, p_play):
    level = 2 if proof >= 4 else 1 if proof >= 3 else 0
    return LEVELS[max(0, level - (p_play < DOUBT))]


def nth(i):
    return f"{i}{'th' if 10 < i % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(i % 10, 'th')}"


def place(rank, teams, ends):
    """The place from the nearer end, or None in the middle of the league: there it explains nothing. Rank 1 has the highest number."""
    back = teams + 1 - rank
    near, name = (rank, ends[0]) if rank <= back else (back, ends[1])
    return None if near > teams // 3 else name if near == 1 else f"{nth(near)} {name}"


def split(stat, row, share=1.):
    """'Carries +6%, yards per carry +4%': the change in chances and in what he does with them, scaled like the whole change."""
    if not (parts := SPLIT.get(stat)) or not row["avg"].get(parts[0]):
        return None
    whole, chances = 1 + share * (row["with"][stat] / row["avg"][stat] - 1), 1 + share * (row["with"][parts[0]] / row["avg"][parts[0]] - 1)
    say = lambda v: "about the same" if abs(v) < .01 else f"{'+' if v > 0 else '−'}{abs(v):.0%}"
    return f"{parts[1]} {say(chances - 1)}, {parts[2]} {say(whole / chances - 1)}"


def facts(stat, up, ranks, names, words, teams):
    """Up to two numbers about the opponent that fit the direction of the change. ranks is {key: (value, rank)}."""
    out = []
    for k in names.get(stat, ()):
        if k not in ranks:
            continue
        (value, rank), (text, ends, sign) = ranks[k], words[k]
        where = place(rank, teams, ends)
        if where and where.endswith(ends[0]) == (up == (sign > 0)):
            out.append(text.format(v=value, place=where, way="more" if up else "fewer"))
    return out[:2]


def listed(league, rows, about):
    """The page's rows. about(row) gives (ranks of his opponent, facts by stat, their words, number of teams)."""
    out = []
    for r in rows:
        if r["p_play"] < LEAST_PLAY:
            continue
        for stat, t in TESTED[league].items():
            if t["proof"] < 2 or stat not in r["avg"] or r["avg"][stat] < t["least"] or t.get("pos") and r["pos"] not in t["pos"]:
                continue
            avg, raw = r["avg"][stat], r["with"][stat] / r["avg"][stat] - 1
            share = min(1, t["share"])
            change = raw * share
            up = change > 0
            why = [x for x in [split(stat, r, share)] if x]
            against = facts(stat, up, *about(r))
            out.append({"game": r["game"], "id": r["id"], "name": r["name"], "team": r["team"], "pos": r["pos"], "stat": stat, "p_play": round(r["p_play"], 3), "avg": round(avg, 2), "vs": round(avg * (1 + change), 2), "change": round(change, 4),
                        "score": pull.score(raw, t["spread"]), "confidence": confidence(t["proof"], r["p_play"]), "why": why, "against": against})
    return sorted(out, key=lambda x: (-abs(x["score"] - 50), -abs(x["change"]), x["id"], x["stat"]))


# ---- the two leagues

def nfl_one(job):
    game, at, sims = job
    import polars as pl
    from sim.ingest.store import Store
    store = Store()
    return neutral.nfl(store, store.table("schedule").filter(pl.col("game_id") == game).to_dicts(), at, sims)


def run(one, jobs, workers=None):
    """(results, what failed) with each job in its own process. One game that fails must not empty the list."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    os.environ.update(POLARS_MAX_THREADS="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    out, lost = [], []
    if jobs:
        with ProcessPoolExecutor(min(workers or os.cpu_count(), len(jobs)), mp_context=get_context("spawn")) as pool:
            for job in [pool.submit(one, j) for j in jobs]:
                try:
                    out.append(job.result())
                except Exception as e:
                    lost.append(f"{type(e).__name__}: {e}")
    return out, lost


def nfl(games, at, sims, workers=None):
    files = {g["game"]: d for g, d in games}
    done, lost = run(nfl_one, [(game, at, sims) for game in files], workers)
    rows = [r for part in done for r in part]

    def about(r):
        profile = files[r["game"]].get("profile")
        them = profile[{"home": "away", "away": "home"}[r["team"]]]["defense"] if profile else {}
        return {k: (v[0], v[1]) for k, v in them.items()}, NFL_FACTS, NFL_WORDS, (profile or {}).get("teams", 32)
    # Only players the simulator itself projects.
    known = {(game, p["id"]) for game, d in files.items() for p in d["players"]}
    return listed("nfl", [r for r in rows if (r["game"], r["id"]) in known], about), lost


def nba(games, at, sims=None):
    """His average against an average opponent, as the simulator already publishes it, times what this defense lets players do compared with their usual."""
    import polars as pl
    from nba import ingest
    from . import nba as profiles
    season = profiles.season_of(at)
    ingest.download((season - 1, season), names=("players", "schedule", "pbp"))  # both seasons, or the players' usual numbers would start from nothing
    data = profiles.shots(profiles.recent(season))
    known = profiles.opponents(at, season, data)
    ratio, where = {}, {}
    for team, stat, value, rank in known.select("team", "stat", "ratio", "place").iter_rows():
        ratio.setdefault(team, {})[stat] = value
        where.setdefault(team, {})[stat] = (abs(value - 1), int(rank))
    ids = {r["game_id"]: r for r in ingest.games(season).iter_rows(named=True)}
    mix = {str(p): (o + 5 * .25) / (o + d + 5) for p, o, d in data.filter(pl.col("season") == season).group_by("player").agg(pl.col("orb").sum(), pl.col("drb").sum()).iter_rows()}
    rows, lost, against = [], [], {}
    for row, d in games:
        g = ids.get(int(row["espn"]))
        if g is None or min(len(ratio.get(g[w], ())) for w in ("home_id", "away_id")) == 0:
            lost.append(f"{row['game']}: not in the release files")
            continue
        steps = d["factors"]["players"]
        for w, o in (("home", "away"), ("away", "home")):
            r = ratio[g[o + "_id"]]
            against[row["game"], w] = where[g[o + "_id"]]
            for p in d["players"]:
                if p["team"] != w or p["id"] not in steps:
                    continue
                # The first two steps are his usual role and today's lineup, both against an average opponent.
                avg = {k: max(0., sum(v[:2])) for k, v in steps[p["id"]].items()}
                own = mix.get(p["id"], .25)
                times = {"PTS": r["pts"], "AST": r["ast"], "3PM": r["t3m"], "BLK": r["blk"], "REB": own * r["orb"] + (1 - own) * r["drb"]}
                mean = {k: avg[k] * v for k, v in times.items() if avg.get(k)}
                if all(k in mean for k in PRA) and avg.get("PRA"):
                    mean["PRA"] = avg["PRA"] * sum(mean[k] for k in PRA) / sum(avg[k] for k in PRA)
                rows.append({"game": row["game"], "id": p["id"], "name": p["name"], "team": w, "pos": p["pos"], "p_play": p["p_play"], "avg": {k: avg[k] for k in mean}, "with": mean})
    return listed("nba", rows, lambda r: (against[r["game"], r["team"]], NBA_FACTS, NBA_WORDS, len(ratio))), lost


def build(league, at, sims=None, data=None):
    sims = (sims or neutral.SIMS) if league == "nfl" else None  # the NBA list needs no extra simulations
    games = upcoming(league, at, data)
    rows, lost = {"nfl": nfl, "nba": nba}[league](games, at, sims) if games else ([], [])
    done = {r["game"] for r in rows}
    return {"schema": SCHEMA, "league": league, "as_of": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "sims": sims, "tested": {k: {x: t[x] for x in ("share", "spread", "proof")} for k, t in TESTED[league].items() if t["proof"] >= 2},
            "games": [{k: g[k] for k in ("game", "kickoff", "season")} | ({"week": g["week"]} if "week" in g else {}) for g, _ in games if g["game"] in done], "rows": rows}, lost


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league", choices=("nfl", "nba"))
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "matchups")
    ap.add_argument("--data", type=Path, help="folder with the simulated games, if not the published one")
    ap.add_argument("--sims", type=int)
    a = ap.parse_args()
    found, lost = build(a.league, datetime.now(timezone.utc).replace(microsecond=0), a.sims, a.data)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{a.league}.json").write_text(json.dumps(found, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(f"{len(found['rows'])} matchups in {len(found['games'])} games" + "".join(f"\n  left out: {x}" for x in lost))


if __name__ == "__main__":
    main()
