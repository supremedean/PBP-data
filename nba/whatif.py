"""What the page needs to put any two teams against each other with any players in or out: the numbers behind each man, before anyone is counted out.

    python -m nba.whatif [--out nba/cache/out]      # writes the folder whatif there

The page (whatif-nba.js) then does by itself what openers/nba.py does for a game to come: minutes and rates from who plays, our own spread and total
from the ratings, a rough simulation and who plays (nba/strength.py), and the simulator aimed at those. No betting line goes in. The layout is in sim/export/FORMAT.md, and
nba/tests/test_whatif.py compares the page's sums with the ones here.
"""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import features, minutes, players, rates, rating, strength
from .engine import R, RATES
from .features import S, STATS
from .rerun import engine, short

FORMAT = 1
OUT = Path(__file__).resolve().parent / "cache" / "out"
REST = 2.  # days off for both teams


def model():
    """Everything that changes only when the model does. The trees are the ones for a game whose starters aren't known."""
    pack = lambda t: [x.tolist() for x in t]
    m, (volume, points) = minutes.load(), rates.load()
    p = players.params()
    d = {"schema": 1, "format": FORMAT, "engine": engine(p), "rates": list(RATES), "stats": list(STATS), "groups": list(features.GROUPS), "windows": list(features.WINDOWS),
         "facts": {"minutes": list(minutes.FACTS), "usual": list(minutes.USUAL_FACTS), "rates": list(rates.FACTS), "points": list(rates.POINT_FACTS)},
         "minutes": {"trees": pack(m["usual"]), "models": m["models"]},
         "volume": {k: {"trees": pack(volume[k]), "level": volume["level"][k]} for k in volume["trees"]}, "points": {"trees": pack(points["points"]), "level": points["level"]["points"]},
         "player": {"last": players.LAST, "prior": players.PRIOR, "shots": players.SHOTS, "assisted": players.ASSISTED, "closer": players.CLOSER, "play": p["play"], "spread_at": p["spread_at"], "spread": p["spread"], "spread_more": p["spread_more"], "pace": p["pace"], "pace_share": p["pace_share"]},
         "form": {"trip": rates.TRIP, "steady": rates.STEADY, "total": rates.TOTAL, "low": rates.LOW, "high": rates.HIGH, "cold": rates.COLD, "hot": rates.HOT, "columns": rates.RATES},
         "rating": {k: strength.params()[k] for k in ("margin", "total", "luck")}}
    d["id"] = hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:10]
    return d


def team(state, team_id, rows, facts, out, at, worth):
    """One team: every man on its roster as State.before sees him, and what those who left it still count for."""
    everyone = rows + [{"player": o["player"], "name": o["name"], "pos": o.get("pos")} for o in out]
    game = {"game_id": 0, "season": None, "tip": at, "home_id": team_id}
    game["season"] = max((p.season for p in state.players.values()), default=0)
    feats = state.before(game, team_id, everyone)
    here = {r["player"] for r in everyone}
    regulars, lately = state.regulars(team_id), state.recent[team_id][-10:]
    known = set().union(*lately)
    away = {p: next((n for n, x in enumerate(reversed(lately)) if p in x), 0) for p in known}
    mine = lambda p: p in known and state.players[p].sw and state.players[p].team == team_id
    chance, note = {r["player"]: facts[r["player"]]["chance"] for r in rows}, {r["player"]: facts[r["player"]].get("status") for r in rows} | {o["player"]: o["status"] for o in out}
    men, average = [], strength.base(state)
    for r, f in zip(everyone, feats):
        p = state.players.get(r["player"])
        numbers = {k: short(f[k], 6) for k in ("fast", "slow", "mean", "started", *minutes.ROLE, "away_days", "played", "last_game", "five", "evidence")}
        men.append({"id": str(r["player"]), "name": r["name"], "pos": "GFC"[f["group"]], "chance": chance.get(r["player"], 0.), "note": note.get(r["player"]), "games": f["games"], "moved": f["moved"], **numbers,
                    "sums": short(f["sums"], 6), "shooting": short(f["shooting"], 6), "windows": [[round(v, 2) for v in w] for w in f["windows"]],
                    "regular": short(regulars.get(r["player"], 0.), 6), "away": away.get(r["player"]), "worth": short(worth @ strength.rates(f["sums"], f["evidence"], average[f["group"]]), 6), "ours": bool(p and mine(r["player"]))})
    left = here  # those who played lately but aren't on the roster now count as missing whoever plays
    missing = np.mean(state.missing[team_id][-5:], 0) if state.missing[team_id] else np.zeros(3)
    absent = np.mean(state.absent[team_id][-5:], 0) if state.absent[team_id] else np.zeros(len(STATS))
    only = {p: m for p, m in regulars.items() if p not in left}
    rest = features.State()
    rest.players, rest.recent = state.players, {team_id: [{p: m for p, m in x.items() if p in only} for x in state.recent[team_id]]}
    gone = [[state.players[p].group, short(state.players[p].slow / state.players[p].sw, 6), away[p]] for p in known if p not in here and mine(p) and state.players[p].slow / state.players[p].sw >= 12]
    usual = strength.usual(state, team_id)
    return {"players": men, "usual": None if usual is None else short(worth @ usual, 6), "missing": short(missing, 6), "absent": short(absent, 6), "left": {"gone": short(rest.gone(team_id, set()), 6), "volume": short(rest.volume(team_id, set()), 6), "men": gone},
            "made": short(state.team(state.made, team_id), 6), "allowed": short(state.team(state.allowed, team_id), 6)}


def build(state, ratings, clubs, at):
    """clubs is [({"id", "abbr", "name", "color"}, rows, facts, out)], the last three as feed.available gives them."""
    base = state.league[0] / np.maximum(state.league[1], 1)[:, None]
    five = 5 * state.league[0][:, S["stl"]].sum() / max(1., state.league[1].sum())
    d = {"schema": 1, "format": FORMAT, "as_of": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "rest": REST, "base": short(base, 6), "assisted": short(state.assisted[0] / state.assisted[1], 6) if state.assisted[1] else None, "steals": short(players.steals({"league_lately": state.lately, "league_five": five}, players.params()["average"]), 6),
         "rating": {"average": short(ratings.average, 6), "home": short(ratings.home, 6)}, "teams": {}}
    worth = np.array(strength.params()["worth"])
    for club, rows, facts, out in clubs:
        t = club["id"]
        d["teams"][club["abbr"]] = {"id": str(t), "name": club["name"], "color": club["color"], "scores": short(ratings.scores[t], 6), "allows": short(ratings.allows[t], 6), "luck": short(ratings.luck(t), 6), **team(state, t, rows, facts, out, at, worth)}
    return d


def today(at):
    """The same from what is known right now."""
    from . import feed, ingest
    seasons = range(ingest.CURRENT - 2, ingest.CURRENT + 1)
    ingest.download(seasons, names=("players", "schedule"))
    games, box = features.load(seasons)
    extra = feed.finished(at, set(games.filter(games["season"] == ingest.CURRENT)["game_id"].to_list()))
    ratings, hurt, coming = rating.past(games, box, extra), feed.injuries(), feed.upcoming(at, 2)
    state, _ = features.latest(seasons, extra, features.postseason(coming))
    clubs = []
    for club in feed.clubs():
        g = next((g for g in sorted(coming, key=lambda g: g["tip"]) if club["id"] in (g["home_id"], g["away_id"])), None)
        clubs.append((club, *feed.available({"game_id": None, "tip": g["tip"] if g else at}, club["id"], hurt, {})))
    return build(state, ratings, clubs, at)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    m, d = model(), today(datetime.now(timezone.utc).replace(microsecond=0))
    save(a.out, d, m)
    print(f"{len(d['teams'])} teams, {sum(f.stat().st_size for f in (a.out / 'whatif').iterdir()):,} bytes")


def save(folder, d, m):
    """The list of teams, one file for each and the model: whatif/index.json, whatif/<team>.json and whatif/model.json."""
    from sim.export.game import write
    head = ("id", "name", "color", "scores", "allows", "luck")
    write(folder / "whatif" / "index.json", {**d, "model": m["id"], "teams": {k: {x: t[x] for x in head} for k, t in d["teams"].items()}})
    for k, t in d["teams"].items():
        write(folder / "whatif" / f"{k}.json", {"schema": 1, "as_of": d["as_of"], **{x: v for x, v in t.items() if x not in head}})
    (folder / "whatif" / "model.json").write_text(json.dumps(m, separators=(",", ":")), encoding="utf-8")  # about 4 MB, and the same until the model changes


if __name__ == "__main__":
    main()
