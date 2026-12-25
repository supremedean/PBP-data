"""Do missing linemen and defenders move a game beyond what the team ratings already say?

    python -m sim.backtest.absent [--write]

Starts from the shipped team effects, predicted week by week from earlier games only, and asks whether what is left over goes
with the number of starters missing on the offensive line or the defense. A change of quarterback is held fixed, because the
player model already covers it.

The rule, set before any result was seen. Chosen on 2021 to 2023: the effect has the expected direction with z above 1.64, and
improves the prediction of each season when fitted on the other two. Shipped: the same effect, frozen, improves 2024 to 2026,
where its own z is above 1.64 as well. With 54 tries, luck alone gets one through about one time in eight.
Needs sim/cache/backtest/leftovers_*.parquet from sim.backtest.tune.
"""
import argparse
import json
from collections import Counter
from datetime import UTC, datetime

import numpy as np
import polars as pl

from ..features import absent as ab
from ..ingest.store import Store
from ..models.absent import PATH
from ..models.strength import Strength, scored
from ..models.teams import SETTINGS, Effects
from .tune import CACHE, CHECK, LAST, TUNE

OUTCOMES = ["sack", "scramble", "run_yards", "complete", "after_catch", "air", "intercept"]
PULL = 400.0  # expects a missing starter to move an outcome by about 0.05 on the logit scale, 1 point of completion rate
BAR = 1.64
SHUFFLES = 200
# outcome, side whose starters are missing, position groups, expected direction. The first six are the ones the brief names.
IDEAS = [("sack", "off", "OL", 1), ("run_yards", "off", "OL", -1), ("scramble", "off", "OL", 1),
         ("complete", "def", "DL+LB+DB", 1), ("after_catch", "def", "DL+LB+DB", 1), ("run_yards", "def", "DL+LB+DB", 1),
         ("complete", "off", "OL", -1), ("air", "off", "OL", -1), ("sack", "def", "DL+LB", -1), ("sack", "def", "DL", -1), ("run_yards", "def", "DL+LB", 1), ("run_yards", "def", "DL", 1),
         ("complete", "def", "LB", 1), ("after_catch", "def", "LB", 1), ("complete", "def", "DB", 1), ("after_catch", "def", "DB", 1), ("air", "def", "DB", 1), ("intercept", "def", "DB", -1)]


def new_quarterback(store):
    """Whether each team starts someone other than the man who started most of its last five games."""
    g = store.table("gameday").join(store.table("schedule").select("game_id", "kickoff", "home_team", "away_team"), on="game_id").unique("game_id")
    q = pl.concat([g.select("game_id", "kickoff", pl.col(f"{s}_team").alias("team"), pl.col(f"{s}_qb_id").alias("qb")) for s in ("home", "away")]).sort("kickoff").rows()
    seen, out = {}, []
    for game, _, team, qb in q:
        last = seen.setdefault(team, [])[-5:]
        out.append((game, team, float(bool(last) and qb != Counter(last).most_common(1)[0][0])))
        seen[team].append(qb)
    return pl.DataFrame(out, schema={"game_id": pl.String, "team": pl.String, "new_qb": pl.Float64}, orient="row")


def surprises():
    """One row per game and offense: for each outcome `e_`, the surplus over the prediction made before the week, and `w_`, the evidence."""
    settings, out = json.loads(SETTINGS.read_text()), []
    for season in TUNE + CHECK + LAST:
        base = Effects(pl.read_parquet(CACHE / f"leftovers_{season}.parquet"))
        for week in range(1, 19):
            m = ((base.rows["season"] == season) & (base.rows["week"] == week)).to_numpy()
            if not m.any():
                continue
            at, d = base.when[m].min() - 0.01, {}
            for y in OUTCOMES:
                s = settings[y]
                o, f, h, c = base.fit(y, at, season, s["half_life"], s["carry"], s["off"], s["def"])
                w = base.rows[f"w_{y}"].to_numpy()[m]
                d[f"e_{y}"], d[f"w_{y}"] = base.rows[f"r_{y}"].to_numpy()[m] - w * (c + o[base.off[m]] + f[base.dfn[m]] + h * base.home[m]), w
            out.append(base.rows.filter(pl.Series(m)).select("game_id", "season", "week", "kickoff", "home_team", "posteam", "defteam").with_columns([pl.Series(k, v) for k, v in d.items()]))
    return pl.concat(out)


def with_absences(d, missing):
    counts = "^(listed|fresh|net)_.*$"
    for side, team in (("off", "posteam"), ("def", "defteam")):
        d = d.join(missing.select("game_id", pl.col("team").alias(team), pl.col(counts).name.prefix(f"{side}_")), on=["game_id", team], how="left", maintain_order="left")
    return d


def assemble():
    store = Store()
    d = with_absences(surprises(), ab.history(store))
    return d.join(new_quarterback(store).rename({"team": "posteam"}), on=["game_id", "posteam"], how="left", maintain_order="left").with_columns(pl.col("new_qb").fill_null(0.0))


class Test:
    """One idea with one way of counting. Columns: level, new quarterback, starters missing."""

    def __init__(self, d, idea, kind):
        y, side, groups, self.sign = idea
        self.e, self.w, self.season = d[f"e_{y}"].to_numpy(), d[f"w_{y}"].to_numpy(), d["season"].to_numpy()
        self.count = sum(d[f"{side}_{kind}_{g}"].to_numpy() for g in groups.split("+"))
        self.x = np.stack([np.ones(len(d)), d["new_qb"].to_numpy(), self.count], 1)
        self.early, self.late = np.isin(self.season, TUNE), np.isin(self.season, CHECK + LAST)

    def size(self, m, count=None):
        """Effect of one missing starter and its standard error, which comes from the spread between games."""
        x = self.x if count is None else np.c_[self.x[:, :2], count]
        x, e, w = x[m], self.e[m], self.w[m]
        inv = np.linalg.inv((x * w[:, None]).T @ x + 1e-6 * np.eye(3))
        beta = inv @ (x.T @ e)
        g = x * (e - w * (x @ beta))[:, None]
        return beta[2], np.sqrt((inv @ (g.T @ g) @ inv)[2, 2])

    def z(self, m, count=None):
        """Standard errors from zero, positive in the expected direction."""
        size, error = self.size(m, count)
        return self.sign * size / error

    def fit(self, m):
        x, w = self.x[m], self.w[m]
        return np.linalg.solve((x * w[:, None]).T @ x + np.diag([5.0, PULL, PULL]), x.T @ self.e[m])

    def gain(self, fit, on):
        """Log-likelihood per game won by counting missing starters, when fitted on one set and scored on another."""
        full = self.fit(fit)
        x, w = self.x[fit][:, :2], self.w[fit]
        plain = np.linalg.solve((x * w[:, None]).T @ x + np.diag([5.0, PULL]), x.T @ self.e[fit])
        point = lambda t: self.e[on] * t - 0.5 * self.w[on] * t * t
        return point(self.x[on] @ full) - point(self.x[on][:, :2] @ plain)

    def tune(self):
        return np.concatenate([self.gain(self.early & (self.season != s), self.season == s) for s in TUNE])

    def check(self):
        return self.gain(self.early, self.late)

    def chosen(self):
        return self.z(self.early) > BAR and self.tune().sum() > 0

    def ships(self):
        return self.chosen() and self.z(self.late) > BAR and self.check().sum() > 0


def shuffled(d, rng):
    """Every team's absences swapped with those of another team in the same week."""
    order, week = np.arange(len(d)), d["season"].to_numpy() * 100 + d["week"].to_numpy()
    for k in np.unique(week):
        i = np.flatnonzero(week == k)
        order[i] = rng.permutation(i)
    return order


def planted(d, idea, kind, size):
    """The same data with a real effect per missing starter added."""
    y, side, groups, sign = idea
    count = sum(pl.col(f"{side}_{kind}_{g}") for g in groups.split("+"))
    return d.with_columns(pl.col(f"e_{y}") + sign * size * pl.col(f"w_{y}") * count)


def points(d):
    """Points per missing starter: what the betting line takes off or adds, and what then happened, both against our own rating."""
    store = Store()
    rows, lines = scored(store.table("plays")), store.table("lines").unique("game_id", keep="last")
    rated, own = Strength(rows), []
    for (season, _), g in d.group_by("season", "week", maintain_order=True):
        r = rated.rate(datetime.fromtimestamp(g["kickoff"].min().timestamp() - 3600, UTC), season)
        for game, home, off, dfn in g.select("game_id", "home_team", "posteam", "defteam").iter_rows():
            own.append((game, off, r.expect(off, dfn)[0] if off == home else r.expect(dfn, off)[1]))
    x = d.join(pl.DataFrame(own, schema=["game_id", "posteam", "own"], orient="row"), on=["game_id", "posteam"]).join(lines.select("game_id", "spread_line", "total_line"), on="game_id").join(rows.select("game_id", "posteam", "points"), on=["game_id", "posteam"])
    by = pl.when(pl.col("posteam") == pl.col("home_team")).then(1).otherwise(-1) * pl.col("spread_line")
    x = x.with_columns(((pl.col("total_line") + by) / 2 - pl.col("own")).alias("line_gap"), (pl.col("points") - pl.col("own")).alias("real_gap"), (pl.col("points") - (pl.col("total_line") + by) / 2).alias("line_miss"))
    print("\npoints for the offense per starter missing, against our own rating (standard error)")
    print(f"{'count':8}{'seasons':10}{'starters':24}{'betting line':>16}{'real score':>16}{'score vs line':>16}")
    for kind in ab.KINDS:
        for label, use in (("2021-23", TUNE), ("2024-26", CHECK + LAST)):
            s = x.filter(pl.col("season").is_in(use))
            m = np.stack([np.ones(len(s)), s["new_qb"], s[f"off_{kind}_OL"], *[s[f"def_{kind}_{g}"] for g in ("DL", "LB", "DB")]], 1)
            inv, cells = np.linalg.inv(m.T @ m), []
            for y in ("line_gap", "real_gap", "line_miss"):
                b = inv @ m.T @ s[y].to_numpy()
                e = m * (s[y].to_numpy() - m @ b)[:, None]
                cells.append((b, np.sqrt(np.diag(inv @ (e.T @ e) @ inv))))
            for j, name in enumerate(("offensive line", "defensive line", "linebackers", "defensive backs"), 2):
                print(f"{kind:8}{label:10}{name:24}" + "".join(f"{b[j]:+9.2f} ({se[j]:.2f})" for b, se in cells))


# What shipped. For linemen, `listed` and `fresh` were level on 2021 to 2023 (gain 0.95 and 0.88); `fresh` had the higher z there.
SHIPPED = {"run_yards": (IDEAS[1], "fresh"), "after_catch": (IDEAS[4], "net")}


def save(d):
    """The effects as fitted on 2021 to 2023, which are the ones the later seasons confirmed."""
    out = {}
    for y, ((_, side, groups, _), kind) in SHIPPED.items():
        t = Test(d, *SHIPPED[y])
        out[y] = {"side": side, "count": kind, "groups": groups.split("+"), "effect": round(float(t.fit(t.early)[2]), 4), "center": round(float(np.average(t.count[t.early], weights=t.w[t.early])), 3)}
    PATH.write_text("{\n" + ",\n".join(f' "{y}": {json.dumps(v)}' for y, v in out.items()) + "\n}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="save the shipped effects to sim/params/absent.json")
    a = ap.parse_args()
    d = assemble()
    d.write_parquet(CACHE / "absent.parquet")
    tests = {(i, k): Test(d, i, k) for i in IDEAS for k in ab.KINDS}
    print(f"{len(d)} team games, {len(tests)} tests")
    rng, best = np.random.default_rng(7), []
    for _ in range(SHUFFLES // 5):
        order = shuffled(d, rng)
        best.append(max(t.z(t.early, t.count[order]) for t in tests.values()))
    print(f"strongest z luck alone reaches one time in 20: {np.quantile(best, 0.95):.2f}")
    print(f"{'outcome':12}{'side':5}{'missing':10}{'count':8}{'effect':>8}{'z':>6}{'gain':>7}  | 2024-26: {'effect':>8}{'z':>6}{'gain':>7}{'z gain':>7}  | {'z if 0.05':>9}")
    for (i, k), t in tests.items():
        g, c, late = t.tune(), t.check(), t.size(t.late)[0]
        power = Test(planted(d, i, k, 0.05), i, k).z(t.early) - t.z(t.early)
        verdict = "  SHIPS" if t.ships() else "  chosen, fails later" if t.chosen() else ""
        print(f"{i[0]:12}{i[1]:5}{i[2]:10}{k:8}{t.size(t.early)[0]:+8.3f}{t.z(t.early):6.2f}{g.sum():7.2f}  | {'':9}{late:+8.3f}{t.z(t.late):6.2f}{c.sum():7.2f}{c.sum() / (c.std() * len(c) ** 0.5):7.2f}  | {power:9.1f}{verdict}")
    points(d)
    if a.write:
        save(d)


if __name__ == "__main__":
    main()
