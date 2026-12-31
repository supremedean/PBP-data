"""Numbers for a game between any two teams, as they stand today: expected points, spread, total and winner.

    python -m sim.whatif [--out data/sim/whatif.json]

Team ratings already give expected points for any pair. What they miss is who is hurt now and how well teams have played beyond the
score, so a sample of pairs is simulated with today's players, aimed at our own spread (models/handicap.py), and what that adds or takes away
is split into one number for each team's offense and one for its defense. The file is a few kilobytes and the page works out every pair from it (`price` shows how).
"""
import argparse
import json
import os
from datetime import datetime
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import polars as pl

from . import whatif_players as players
from .engine.cast import Cast
from .engine.game import QUALITY, Game
from .ingest.store import Store
from .models import absent
from .models.strength import MARGIN_SCALE, RESPONSE, TOTAL_SCALE, anchor
from .models.teams import matchup
from .project import Models
from .timeutil import UTC, iso

ROOT = Path(__file__).resolve().parents[1]
ROUNDS = 12          # opponents each team is simulated against at home, and as many away
SIMS = 600
HOLD = .25           # pulls the injury numbers a little toward zero, in games
SPARES = ((1, 0), (2, 0), (1, 1), (2, 1), (1, 0), (1, 1))   # which backup quarterback each round tries too, and on which side
ROUNDS_ON = 2        # corrections from there to our own spread
SHARED = {}


class Today:
    """The usual playing time table, with every team read from its own next game."""

    def __init__(self, usage, games):
        self.usage, self.games, self.table = usage, games, usage.table

    def team(self, _, team):
        return self.usage.team(self.games[team]["game_id"], team)

    def kicker(self, _, team):
        return self.usage.kicker(self.games[team]["game_id"], team)


class Instead(Today):
    """The same, with the quarterback listed `place` spots behind the starter playing in `where`, a set of (game, team)."""

    def __init__(self, today, place, where):
        self.usage, self.games, self.table, self.place, self.where = today.usage, today.games, today.table, place, where

    def team(self, game, team):
        d, n = super().team(game, team)
        if (game, team) not in self.where or self.place >= n:
            return d, n
        k = pl.int_range(pl.len())
        return d.with_columns(pl.when(k < n).then((k == self.place).cast(pl.Float64)).otherwise("p_active").alias("p_active")), n


def next_games(view, season):
    """{team: its next game this season}, or its last one when there is none left."""
    games, out = view.latest("schedule", ["game_id"]).filter(pl.col("season") == season).sort("kickoff").to_dicts(), {}
    for g in games:
        for t in (g["home_team"], g["away_team"]):
            if t not in out or out[t]["kickoff"] <= view.at:
                out[t] = g
    return out


def missing(view, games):
    """{team: (what its own absences do to its offense, what they give the offense it faces)}: injured linemen and defenders."""
    params, out = json.loads(absent.PATH.read_text()), {}
    for t, g in games.items():
        found, home = absent.shifts(view, g), g["home_team"] == t
        mine = lambda side: {k: float(v[0 if home == (side == "off") else 1]) for k, v in found.items() if params[k]["side"] == side}
        out[t] = mine("off"), mine("def")
    return out


def power(view, models, usage, games):
    """{team: (points better than an average team today by our own spread, [the same with each of its quarterbacks, the starter first])}."""
    out, h = models.handicap.missing(view, list({g["game_id"]: g for g in games.values()}.values())), models.handicap
    lines = {t: [(r["gsis_id"], r["p_active"]) for r in usage.team(g["game_id"], t)[0].iter_rows(named=True) if r["group"] == "QB"] for t, g in games.items()}
    return {t: (h.with_passers(t, lines[t], out[g["game_id"], t]), [h.points(t, q, out[g["game_id"], t]) for q, _ in lines[t]]) for t, g in games.items()}


def rated(models, home, away):
    """Points by the team ratings alone, with the home field of our own spread."""
    (h, a), edge = models.strength.expect(home, away, True), models.handicap.params["home"]
    return h + edge / 2, a - edge / 2


def prepare(at):
    view = Store().view(at)
    season = view.latest("schedule", ["game_id"]).filter(pl.col("kickoff") <= at)["season"].max()
    models, games = Models(view, season), next_games(view, season)
    usage, *effects = models.lineups(view)
    SHARED.update(view=view, season=season, models=models, usage=Today(usage, games), effects=effects, gone=missing(view, games), teams=sorted(games), games=games, power=power(view, models, usage, games))


def sample(shift, teams):
    """Pairs that meet `shift` places apart in the list, so every team is home once and away once."""
    return [(t, teams[(i + shift) % len(teams)]) for i, t in enumerate(teams)]


def simulate(shifts, cast, sims, seed):
    """Home and away points, [side, pair, sim]."""
    names = sorted(set().union(*shifts))
    game = Game(SHARED["models"].league, sims * len(shifts), seed, False, {k: np.concatenate([np.repeat(s.get(k, np.zeros(2))[:, None], sims, 1) for s in shifts], 1) for k in names}, cast)
    game.play()
    return game.score.reshape(2, len(shifts), sims)


def play(task):
    """Each pair with today's players: ([(home, away, points, points, wins, quality, quality)], [(team, place, quality)]). A tie is half a win.

    The second list is only made with `spare`, (place, side): what an offense needs on top when the quarterback that many spots behind the starter plays
    for the home (0) or away (1) team, so that the margin falls as far as our own spread says he costs. The other team keeps its starter.
    """
    pairs, sims, seed, spare = task
    m, gone, power = SHARED["models"], SHARED["gone"], SHARED["power"]
    own, added = anchor(m.league, [matchup(m.effects, *p, False) for p in pairs], [rated(m, *p) for p in pairs], max(sims, SIMS), seed)
    shifts = []
    for (h, a), s in zip(pairs, own):
        out = [{**gone[h][0]}, {**gone[a][0]}]
        for side, rival in ((0, a), (1, h)):
            for k, v in gone[rival][1].items():
                out[side][k] = out[side].get(k, 0) + v
        shifts.append({k: s.get(k, np.zeros(2)) + np.array([o.get(k, 0) for o in out]) for k in {*s, *out[0], *out[1]}})
    lineup = [(f"{h}-{a}", h, a) for h, a in pairs]
    cast = Cast(SHARED["usage"], *SHARED["effects"], lineup, sims, seed)
    # The total stays what the engine gives with these players. The margin is our own spread.
    total, margin = simulate(shifts, cast, sims, seed).sum(0).mean(1), np.array([m.handicap.params["home"] + power[h][0] - power[a][0] for h, a in pairs])
    shifts, more = anchor(m.league, shifts, np.stack([total + margin, total - margin], 1) / 2, sims, seed, ROUNDS_ON, cast)
    score = simulate(shifts, cast, sims, seed)
    wins = ((score[0] > score[1]) + .5 * (score[0] == score[1])).mean(1)
    rows = [(h, a, *score[:, j].mean(1), wins[j], *(added + more)[j]) for j, (h, a) in enumerate(pairs)]
    if spare is None:
        return rows, []
    place, side = spare
    teams, sign = [p[side] for p in pairs], 1 - 2 * side
    there = np.array([len(power[t][1]) > place for t in teams])
    want = sign * (score[0] - score[1]).mean(1) + [power[t][1][place] - power[t][0] if ok else 0 for t, ok in zip(teams, there)]
    other = Cast(Instead(SHARED["usage"], place, {(g, p[side]) for (g, *_), p in zip(lineup, pairs)}), *SHARED["effects"], lineup, sims, seed)
    extra = np.zeros(len(pairs))
    for r in range(ROUNDS_ON):
        got = simulate([{k: s.get(k, np.zeros(2)) + QUALITY.get(k, 0) * q * np.eye(2)[side] for k in {*s, *QUALITY}} for s, q in zip(shifts, extra)], other, sims, seed)
        extra += np.where(there, want - sign * (got[0] - got[1]).mean(1), 0) / RESPONSE
    return rows, [(t, place, float(q)) for t, q, ok in zip(teams, extra, there) if ok]


def roles(task):
    return players.run(task, SHARED)


def split(rows, teams, expect):
    """What today's players add to each offense, and to the offense each defense faces: least squares on simulated minus rated points."""
    at, x, y = {t: i for i, t in enumerate(teams)}, [], []
    for h, a, ph, pa, *_ in rows:
        for o, d, got, rated in ((h, a, ph, expect(h, a)[0]), (a, h, pa, expect(h, a)[1])):
            line = np.zeros(2 * len(teams))
            line[at[o]] = line[len(teams) + at[d]] = 1
            x.append(line)
            y.append(got - rated)
    x, y = np.array(x), np.array(y)
    b = np.linalg.solve(x.T @ x + HOLD * np.eye(x.shape[1]), x.T @ y)
    return b[:len(teams)], b[len(teams):]


def price(file, home, away, neutral=False):
    """{home and away points, spread as the home team's line, total, home win chance} of one pair. The page does the same sums."""
    h, a = file["teams"][home], file["teams"][away]
    edge = 0 if neutral else file["home"] / 2
    x, y = file["base"] + h["off"] + a["def"] + edge, file["base"] + a["off"] + h["def"] - edge
    from math import erf
    chance = .5 + .5 * erf((x - y) / file["spread"] / 2 ** .5)
    return {"home": x, "away": y, "line": -round((x - y) * 2) / 2, "total": round((x + y) * 2) / 2, "win": chance}


def spread_of(rows):
    """The standard deviation that turns an expected margin into the simulated chance to win, fitted on all pairs."""
    from math import erf
    gap, won = np.array([r[2] - r[3] for r in rows]), np.array([r[4] for r in rows])
    miss = lambda s: sum((.5 + .5 * erf(g / s / 2 ** .5) - w) ** 2 for g, w in zip(gap, won))
    return float(min(np.arange(8, 20, .05), key=miss))


def table(rows, at):
    m, teams = SHARED["models"], SHARED["teams"]
    r = m.strength
    more, gives = split(rows, teams, lambda h, a: rated(m, h, a))
    # The rating's own points, rewritten as one number per offense and defense: margins and totals are scaled differently there.
    u, v = (MARGIN_SCALE + TOTAL_SCALE) / 2, (TOTAL_SCALE - MARGIN_SCALE) / 2
    off = {t: u * r.off.get(t, 0) + v * r.dfn.get(t, 0) for t in teams}
    dfn = {t: u * r.dfn.get(t, 0) + v * r.off.get(t, 0) for t in teams}
    return {"schema": 1, "as_of": iso(at), "sims": SIMS * len(rows), "base": round(float(r.level), 3), "home": m.handicap.params["home"], "spread": round(spread_of(rows), 2),
            "teams": {t: {"off": round(float(off[t] + more[i]), 2), "def": round(float(dfn[t] + gives[i]), 2), "today": [round(float(more[i]), 2), round(float(gives[i]), 2)]} for i, t in enumerate(teams)}}


def build(at, rounds=ROUNDS, sims=SIMS, workers=None, engine=None):
    """The file, the simulated pairs, and with `engine` (see players.newest_engine) what the page needs to play them with players in or out."""
    os.environ.update(POLARS_MAX_THREADS="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    prepare(at)      # polars can't be used in a forked process, so each worker prepares for itself too
    teams = SHARED["teams"]
    tasks = [(sample(1 + k * 31 // rounds, teams), sims, k, SPARES[k % len(SPARES)] if engine else None) for k in range(rounds)]
    with get_context("spawn").Pool(workers or os.cpu_count(), prepare, (at,)) as pool:
        done = list(pool.imap(play, tasks))
        runs = pool.map(roles, players.asks(players.squads(SHARED)), chunksize=1) if engine else None
    rows, spare = ([r for part in done for r in part[i]] for i in (0, 1))
    return table(rows, at), rows, players.file(SHARED, rows, runs, engine, iso(at), spare) if engine else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "sim" / "whatif.json")
    a = ap.parse_args()
    file, _, squads = build(datetime.now(UTC).replace(microsecond=0), engine=players.newest_engine(ROOT / "data" / "sim"))
    a.out.write_text(json.dumps(file, separators=(",", ":")), encoding="utf-8")
    print(f"{a.out.name}: {len(file['teams'])} teams, {a.out.stat().st_size:,} bytes")
    if squads:
        out = a.out.with_name("whatif-players.json")
        players.save(out, squads)
        print(f"{out.name}: {out.stat().st_size:,} bytes, quality off by {squads['quality']['miss']} points")
