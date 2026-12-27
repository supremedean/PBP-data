"""Challenger model, step 0: one row per available player per game with what was known before the tip.

Research only; nothing here is used by the live simulator. Same information as nba.backtest: games that were over
before the tip, who was available, the closing spread and total.

    python -m nba.challenger.build 2021 2027 OUT.parquet
"""
import heapq
import sys
from collections import defaultdict, deque

import numpy as np
import polars as pl

from .. import features
from ..features import OVER, S, STATS, State, available, load

OUT = ("PTS", "REB", "AST", "3PM", "STL", "BLK")
USE = OUT + ("FGA", "FTA", "TOV")  # what a role is read from
WINDOWS = (5, 15, 40)


def line(r):
    return np.array([2 * r["two_m"] + 3 * r["three_m"] + r["ftm"], r["orb"] + r["drb"], r["ast"], r["three_m"], r["stl"], r["blk"],
                     r["two_a"] + r["three_a"], r["fta"], r["tov"]], float)


class More:
    """History the live model's state does not keep."""

    def __init__(self):
        self.games = defaultdict(lambda: deque(maxlen=40))  # player -> (minutes, started, stats, season)
        self.allowed = defaultdict(lambda: [np.zeros((3, len(USE))), 0.])  # team -> what it gives up per game, by position group
        self.every = [np.zeros((3, len(USE))), 0.]
        self.absent = defaultdict(list)  # team -> role volume missing in its last games

    def add(self, game, sides, state):
        length = max(1, sum(r["minutes"] for r in sides[0][1]) / 240)
        for i, (team, rows) in enumerate(sides):
            got = np.zeros((3, len(USE)))
            for r in rows:
                if r["minutes"] > 0:
                    v = line(r)
                    self.games[r["player"]].append((r["minutes"] / length, bool(r["starter"]), v / length, game["season"]))
                    got[features.group(r["pos"])] += v / length
            rec = self.allowed[sides[1 - i][0]]
            rec[0], rec[1] = rec[0] * features.TEAM + got, rec[1] * features.TEAM + 1
            self.every[0], self.every[1] = self.every[0] * .999 + got, self.every[1] * .999 + 1

    def volume(self, state, team, here):
        """Per-game shots, assists and so on of regulars who are not available today."""
        out = np.zeros(len(USE))
        for p, m in state.regulars(team).items():
            if m >= 10 and p not in here and self.games[p]:
                h = list(self.games[p])[-10:]
                out += np.mean([x[2] for x in h], 0)
        return out

    def before(self, game, team, other, rows, feats, state, home):
        here = {r["player"] for r in rows}
        gone = self.volume(state, team, here)
        usual = np.mean(self.absent[team][-5:], 0) if self.absent[team] else np.zeros(len(USE))
        slow = np.array([f["slow"] for f in feats])
        order = (-slow).argsort().argsort()
        grp = np.array([f["group"] for f in feats])
        mean = self.every[0] / max(self.every[1], 1e-9)
        a, n = self.allowed[other]
        gives = (a + 8 * mean) / (n + 8) / np.maximum(mean, 1e-9) if self.every[1] else np.ones((3, len(USE)))
        spread = game["spread"] if game["spread"] is not None else np.nan
        total = game["total"] if game["total"] is not None else np.nan
        out = []
        for k, (r, f) in enumerate(zip(rows, feats)):
            h = list(self.games[r["player"]])
            m = np.array([x[0] for x in h]); st = np.array([x[1] for x in h], bool); v = np.array([x[2] for x in h]).reshape(-1, len(USE))
            d = {"game_id": game["game_id"], "tip": game["tip"], "season": game["season"], "team_id": team, "side": 1 - home, "player": r["player"], "name": r["name"],
                 "minutes": r.get("minutes", 0.), "first": float(f["first"] if "first" in f else bool(r.get("starter"))), "home": float(home), "playoffs": float(game["season_type"] == features.PLAYOFFS),
                 "team_spread": spread if home else -spread, "total": total, "team_total": total / 2 - (spread if home else -spread) / 2,
                 "group": f["group"], "games": f["games"], "fast": f["fast"], "slow": f["slow"], "mean": f["mean"], "started": f["started"], "moved": float(f["moved"]),
                 "away_days": f["away_days"], "gone_same": f["gone_same"], "gone_other": f["gone_other"], "b2b": float(f["back_to_back"]), "played": f["played"],
                 "last_game": f["last_game"], "five": f["five"], "evidence": f["evidence"],
                 "n_avail": len(rows), "supply": float(slow.sum()), "rank": int(order[k]), "rank_group": int((slow[grp == f["group"]] > slow[k]).sum()),
                 "supply_group": float(slow[grp == f["group"]].sum()), "above": float(slow[order < order[k]].sum()),
                 "n_hist": len(h), "m_last": m[-1] if len(h) else np.nan, "m3": m[-3:].mean() if len(h) else np.nan, "m10": m[-10:].mean() if len(h) else np.nan,
                 "m_sd10": m[-10:].std() if len(h) > 2 else np.nan, "m_max5": m[-5:].max() if len(h) else np.nan, "m_min5": m[-5:].min() if len(h) else np.nan,
                 "start5": st[-5:].mean() if len(h) else np.nan, "start20": st[-20:].mean() if len(h) else np.nan,
                 "m_start": m[-20:][st[-20:]].mean() if st[-20:].any() else np.nan, "m_bench": m[-20:][~st[-20:]].mean() if (~st[-20:]).any() and len(h) else np.nan,
                 "pace": f.get("pace_us", np.nan), "pace_them": f.get("pace_them", np.nan)}
            base, ev = np.asarray(f["sums"]), max(f["evidence"], 1e-9)
            league = np.asarray(f["base"])
            d["b_pts"] = (2 * base[S["two_m"]] + 3 * base[S["three_m"]] + base[S["ftm"]]) / ev
            d["b_reb"] = (base[S["orb"]] + base[S["drb"]]) / ev
            d["b_ast"], d["b_3pm"], d["b_stl"], d["b_blk"] = (base[S[s]] / ev for s in ("ast", "three_m", "stl", "blk"))
            d["l_pts"] = 2 * league[S["two_m"]] + 3 * league[S["three_m"]] + league[S["ftm"]]
            for w in WINDOWS:
                mm = m[-w:].sum() if len(h) else 0.
                d[f"min{w}"] = mm
                for j, s in enumerate(USE):
                    d[f"{s}_{w}"] = v[-w:, j].sum() / mm if mm > 0 else np.nan
            for j, s in enumerate(USE):
                d["gone_" + s], d["new_" + s], d["opp_" + s] = gone[j], gone[j] - usual[j], gives[f["group"], j]
                d["oppall_" + s] = float((gives[:, j] * mean[:, j]).sum() / max(mean[:, j].sum(), 1e-9))
            if "two_m" in r:  # a finished game; a coming one has no result yet
                for j, s in enumerate(OUT):
                    d["y_" + s] = line(r)[j]
            out.append(d)
        return out, gone


def rows(seasons, first):
    g, b = load(seasons)
    by = defaultdict(list)
    for r in b.iter_rows(named=True):
        by[r["game_id"], r["team_id"]].append(r)
    state, more, queue, season, out = State(), More(), [], None, []
    for i, game in enumerate(g.iter_rows(named=True)):
        while queue and queue[0][0] <= game["tip"]:
            _, _, old, sides = heapq.heappop(queue)
            for team, rs in sides:  # what was missing in that game, for "newly out" next time
                more.absent[team].append(more.volume(state, team, {r["player"] for r in rs if r["minutes"] > 0}))
            more.add(old, sides, state)
            state.add(old, sides)
        if season and season != game["season"]:
            state.new_season()
        season = game["season"]
        sides = [(t, by[game["game_id"], t]) for t in (game["home_id"], game["away_id"])]
        if game["season"] >= first:
            made = [state.team(state.made, t)[-1] for t, _ in sides]
            for j, (team, rs) in enumerate(sides):
                av = available(rs)
                feats = state.before(game, team, av)
                for f in feats:
                    f["pace_us"], f["pace_them"] = made[j], made[1 - j]
                out += more.before(game, team, sides[1 - j][0], av, feats, state, j == 0)[0]
        heapq.heappush(queue, (game["tip"] + OVER, i, game, sides))
    return pl.DataFrame(out, infer_schema_length=None)


def latest(seasons, extra=()):
    """(the live model's state, this model's extra history) after every finished game. `extra` is as in features.latest."""
    g, b = load(seasons)
    by = defaultdict(list)
    for r in b.iter_rows(named=True):
        by[r["game_id"], r["team_id"]].append(r)
    done = [(x, [(t, by[x["game_id"], t]) for t in (x["home_id"], x["away_id"])]) for x in g.iter_rows(named=True)]
    known, state, more, season = set(g["game_id"]), State(), More(), None
    for game, sides in sorted(done + [x for x in extra if x[0]["game_id"] not in known], key=lambda x: (x[0]["tip"], x[0]["game_id"])):
        if season and season != game["season"]:
            state.new_season()
        season = game["season"]
        for team, rs in sides:
            more.absent[team].append(more.volume(state, team, {r["player"] for r in rs if r["minutes"] > 0}))
        more.add(game, sides, state)
        state.add(game, sides)
    return state, more


def coming(x, state, more):
    """Rows for one game as the live run prepared it: x is (game, sides, context) with the live model's features."""
    game, sides, context = x
    out = []
    for j, (team, rows, feats) in enumerate(sides):
        feats = [f | {"pace_us": context[j][1][-1], "pace_them": context[1 - j][1][-1]} for f in feats]
        out += more.before(game, team, sides[1 - j][0], rows, feats, state, j == 0)[0]
    return pl.DataFrame(out, infer_schema_length=None)


if __name__ == "__main__":
    a, b, path = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    d = rows(range(a, b + 1), a + 1)
    d.write_parquet(path)
    print(d.shape, d.group_by("season").len().sort("season"))
