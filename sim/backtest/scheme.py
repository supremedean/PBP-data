"""Do some styles of offense do better or worse against some styles of defense than the two teams' ratings already say?

    python -m sim.backtest.scheme

Starts from the shipped team effects, predicted week by week from earlier games only. A matchup is the product of one
offensive and one defensive style, added on top of both teams' effects and of each style on its own.

Choosing uses 2021 to 2023 only: fit on two seasons, score the third. To allow for how many were tried, the bar is the best
result found when offenses are paired with the wrong defenses. What is found is then fitted on all three seasons, frozen,
and scored on 2024 to 2026. Needs sim/cache/backtest/leftovers_*.parquet from sim.backtest.tune.
"""
import argparse
import json

import numpy as np
import polars as pl

from ..features import scheme as sc
from ..ingest.store import Store
from ..models.teams import SETTINGS, Effects
from .tune import CACHE, CHECK, LAST, TUNE

HALF_LIFE, CARRY, PULL_GAMES = 16, 0.5, 2  # styles settle quickly, so they are pulled toward average only lightly
OUTCOMES = ["passes", "sack", "scramble", "air", "intercept", "complete", "after_catch", "run_yards"]
PULL = 400.0  # expects a matchup to move an outcome by about 0.05 on the logit scale, 1 point of completion rate
SHUFFLES = 1000
STYLES = OUTCOMES + list(sc.TYPICAL)

# outcome, offensive style, defensive style. Written down before any result was seen.
IDEAS = [(y, y, y) for y in OUTCOMES] + [
    ("sack", "throw_time", "pressure"), ("sack", "throw_time", "blitz"), ("sack", "pressure", "pressure"), ("sack", "pressure", "blitz"), ("sack", "air", "pressure"), ("sack", "play_action", "blitz"), ("sack", "throw_time", "two_high"),
    ("scramble", "scramble", "man"), ("scramble", "scramble", "blitz"), ("scramble", "scramble", "pressure"), ("scramble", "throw_time", "two_high"),
    ("air", "air", "two_high"), ("air", "air", "blitz"), ("air", "pressure", "pressure"), ("air", "play_action", "box"),
    ("intercept", "air", "two_high"), ("intercept", "pressure", "pressure"), ("intercept", "air", "blitz"),
    ("complete", "air", "two_high"), ("complete", "air", "pressure"), ("complete", "pressure", "pressure"), ("complete", "throw_time", "pressure"), ("complete", "play_action", "box"), ("complete", "play_action", "man"), ("complete", "motion", "man"), ("complete", "screen", "blitz"),
    ("after_catch", "screen", "blitz"), ("after_catch", "screen", "man"), ("after_catch", "motion", "man"), ("after_catch", "air", "two_high"), ("after_catch", "play_action", "box"),
    ("run_yards", "shotgun", "box"), ("run_yards", "motion", "box"), ("run_yards", "run_yards", "box"), ("run_yards", "passes", "two_high"), ("run_yards", "scramble", "man"), ("run_yards", "shotgun", "two_high"),
    ("passes", "passes", "two_high"), ("passes", "passes", "box"), ("passes", "passes", "pressure"), ("passes", "passes", "complete"), ("passes", "passes", "run_yards")]


def assemble():
    """One row per game and offense, 2021 on: surplus over the base prediction, evidence, and both teams' styles as known then."""
    store, settings = Store(), json.loads(SETTINGS.read_text())
    plays = store.table("plays")
    seasons = sorted(plays["season"].unique())
    sc.fetch(seasons)
    tables = {k: Effects(v.drop("kickoff").rename({"as_of": "kickoff"})) for k, v in sc.rows(plays, store.table("ftn"), seasons).items()}
    # Only games already public count toward a typical amount of evidence, so take it from the first season held.
    typical = {n: e.rows.filter((pl.col("season") == e.rows["season"].min()) & (pl.col(f"w_{n}") > 0))[f"w_{n}"].mean() for n, s in sc.SOURCE.items() for e in [tables[s]]}
    out = []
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
                d[f"e_{y}"] = base.rows[f"r_{y}"].to_numpy()[m] - w * (c + o[base.off[m]] + f[base.dfn[m]] + h * base.home[m])
                d[f"w_{y}"], d[f"off_{y}"], d[f"def_{y}"] = w, o[base.off[m]], f[base.dfn[m]]
            for n, source in sc.SOURCE.items():
                e = tables[source]
                if (e.when < at).any():
                    pull = PULL_GAMES * typical[n]
                    o, f, _, _ = e.fit(n, at, season, HALF_LIFE, CARRY, pull, pull)
                    o, f = dict(zip(e.teams, o)), dict(zip(e.teams, f))
                else:
                    o = f = {}
                d[f"off_{n}"], d[f"def_{n}"] = (np.array([x.get(t, 0.0) for t in base.rows[c].to_numpy()[m]]) for x, c in ((o, "posteam"), (f, "defteam")))
            out.append(base.rows.filter(pl.Series(m)).select("game_id", "season", "week", "posteam", "defteam").with_columns([pl.Series(k, v) for k, v in d.items()]))
    out = pl.concat(out)
    early = out.filter(pl.col("season").is_in(TUNE))
    return out.with_columns([pl.col(f"{s}_{n}") / early.filter(pl.col(f"{s}_{n}") != 0)[f"{s}_{n}"].std() for s in ("off", "def") for n in STYLES])


def solve(x, e, w, pull=PULL):
    return np.linalg.solve((x * w[:, None]).T @ x + np.diag([5.0] + [pull] * (x.shape[1] - 1)), x.T @ e)


class Test:
    """One idea. Columns: level, offensive style, defensive style, product."""

    def __init__(self, d, idea):
        y, a, b = idea
        self.e, self.w, self.season = d[f"e_{y}"].to_numpy(), d[f"w_{y}"].to_numpy(), d["season"].to_numpy()
        self.a, self.b = d[f"off_{a}"].to_numpy(), d[f"def_{b}"].to_numpy()
        self.x = self.columns(self.b)
        self.use = [s for s in TUNE if s >= 2022 or not {a, b} & {n for n, k in sc.SOURCE.items() if k == "ftn"}]

    def columns(self, partner):
        return np.stack([np.ones(len(self.a)), self.a, self.b, self.a * partner], 1)

    def z(self, m, partner=None):
        """How many standard errors the product is from zero, given both styles on their own."""
        size, error = self.product(m, partner)
        return size / error

    def product(self, m, partner=None):
        """Size of the product and its standard error, which comes from the spread between games."""
        x = self.x if partner is None else self.columns(partner)
        x, e, w = x[m], self.e[m], self.w[m]
        inv = np.linalg.inv((x * w[:, None]).T @ x + np.diag([1e-6] * 4))
        beta = inv @ (x.T @ e)
        g = x * (e - w * (x @ beta))[:, None]
        return beta[3], np.sqrt((inv @ (g.T @ g) @ inv)[3, 3])

    def gain(self, fit, on):
        """Log-likelihood per game won by the product, and by the two styles alone, when fitted on one set and scored on another."""
        point = lambda k: (lambda t: self.e[on] * t - 0.5 * self.w[on] * t * t)(self.x[on][:, :k] @ solve(self.x[fit][:, :k], self.e[fit], self.w[fit]))
        level, styles, full = point(1), point(3), point(4)
        return full - styles, styles - level

    def tune(self):
        parts = [self.gain(np.isin(self.season, self.use) & (self.season != s), self.season == s) for s in self.use]
        return [np.concatenate(p) for p in zip(*parts)]

    def check(self):
        return self.gain(np.isin(self.season, self.use), np.isin(self.season, CHECK + LAST))


def ratio(g):
    return g.sum() / (g.std() * len(g) ** 0.5 + 1e-12)


def wrong_partners(d, rng):
    """Every defense swapped with another one that played the same week."""
    order = np.arange(len(d))
    week = d["season"].to_numpy() * 100 + d["week"].to_numpy()
    for k in np.unique(week):
        i = np.flatnonzero(week == k)
        order[i] = rng.permutation(i)
    return order


def planted(d, idea, size):
    """The same data with a real matchup effect added, to see whether the test would find it."""
    y, a, b = idea
    return d.with_columns(pl.col(f"e_{y}") + size * pl.col(f"w_{y}") * pl.col(f"off_{a}") * pl.col(f"def_{b}"))


def rematches(d, y):
    """If a pairing had something of its own, whatever the cause, the surprise in the first meeting of a season would show up again in the second."""
    d = d.sort("season", "week").with_columns((pl.col(f"e_{y}") / pl.col(f"w_{y}").clip(1e-9).sqrt()).alias("q"))
    g = d.group_by("season", "posteam", "defteam").agg(pl.len(), pl.col("q").first().alias("one"), pl.col("q").last().alias("two")).filter(pl.col("len") == 2)
    return len(g), np.corrcoef(g["one"], g["two"])[0, 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="show every idea, not only the ten strongest")
    a = ap.parse_args()
    d = assemble()
    d.write_parquet(CACHE / "scheme.parquet")
    print(len(d), "team games;", len(IDEAS), "ideas")
    tests = {i: Test(d, i) for i in IDEAS}
    tuned = {i: np.isin(t.season, t.use) for i, t in tests.items()}
    z = {i: t.z(tuned[i]) for i, t in tests.items()}
    grid = [Test(d, (y, a, b)) for y in OUTCOMES for a in STYLES for b in STYLES]
    grid_use = [np.isin(t.season, t.use) for t in grid]
    rng, best, grid_null = np.random.default_rng(7), [], []
    for k in range(SHUFFLES):
        order = wrong_partners(d, rng)
        best.append(max(abs(t.z(tuned[i], t.b[order])) for i, t in tests.items()))
        if k < 20:
            grid_null.append(np.mean([abs(t.z(m, t.b[order])) > 2 for t, m in zip(grid, grid_use)]))
    bar = np.quantile(best, 0.95)
    print(f"bar for |z| after {len(IDEAS)} tries: {bar:.2f}")
    print(f"{'outcome':12}{'offense':12}{'defense':12}{'z':>6}{'gain':>8}{'styles':>8}  | later seasons: {'z':>5}{'gain':>8}{'z gain':>8}{'styles':>8}")
    for i in sorted(IDEAS, key=lambda i: -abs(z[i]))[:None if a.all else 10]:
        t = tests[i]
        (g, s), (cg, cs), late = t.tune(), t.check(), np.isin(t.season, CHECK + LAST)
        print(f"{i[0]:12}{i[1]:12}{i[2]:12}{z[i]:6.2f}{g.sum():8.2f}{s.sum():8.2f}  | {'':15}{t.z(late):5.2f}{cg.sum():8.2f}{ratio(cg):8.2f}{cs.sum():8.2f}{'  PASSES' if abs(z[i]) > bar and g.sum() > 0 else ''}")
    real = [t.z(m) for t, m in zip(grid, grid_use)]
    later = [t.z(np.isin(t.season, CHECK + LAST)) for t in grid]
    print(f"every pairing of styles ({len(grid)}): {100 * np.mean(np.abs(real) > 2):.1f}% beyond 2 standard errors, {100 * np.mean(grid_null):.1f}% (from {100 * min(grid_null):.1f} to {100 * max(grid_null):.1f}) with the wrong defenses")
    print(f"agreement between the early and late seasons across all pairings: correlation {np.corrcoef(real, later)[0, 1]:.3f}")
    print(f"{'':12}{'largest effect still plausible':>32}{'z if 0.05 were planted':>25}{'if 0.10':>9}{'rematch correlation':>21}")
    for y in OUTCOMES:
        mine = [i for i in IDEAS if i[0] == y]
        edge = max(abs(size) + 1.96 * error for size, error in (tests[i].product(np.ones(len(d), bool)) for i in mine))
        # Averaged over this outcome's ideas, measured from what the real data show.
        found = [np.mean([abs(Test(planted(d, i, s), i).z(tuned[i]) - z[i]) for i in mine]) for s in (0.05, 0.10)]
        print(f"{y:12}{edge:32.3f}{found[0]:25.1f}{found[1]:9.1f}{rematches(d, y)[1]:21.3f}")
    print(f"rematches: {rematches(d, 'sack')[0]} pairs, chance alone gives about {1 / rematches(d, 'sack')[0] ** 0.5:.3f} either way")


if __name__ == "__main__":
    main()
