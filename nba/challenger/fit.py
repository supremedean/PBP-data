"""Challenger model, steps 1 to 3: minutes, role (per-minute output) and the chance of every value.

    python -m nba.challenger.fit dev ROWS OUTDIR      # fit 2022-2025, tune on 2026, save settings
    python -m nba.challenger.fit final ROWS OUTDIR    # refit 2022-2026 with those settings, predict 2027
Each writes pred_<season>.parquet and pred_<season>_lineups.parquet. Research only.

    python -m nba.challenger.fit freeze ROWS OUTDIR   # the two final models for nba.challenger.shadow, without predicting
freeze takes the settings saved beside this file and writes LightGBM text, so the models load without pickle.
"""
import gzip
import hashlib
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl
import pickle

from scipy.optimize import minimize, minimize_scalar
from scipy.stats import nbinom

from .build import OUT

HERE = Path(__file__).resolve().parent
FILES = {False: "model.json.gz", True: "model_lineups.json.gz"}  # without and with lineups
PROPS = {"PTS": ("PTS",), "REB": ("REB",), "AST": ("AST",), "3PM": ("3PM",), "STL": ("STL",), "BLK": ("BLK",),
         "PRA": ("PTS", "REB", "AST"), "P+R": ("PTS", "REB"), "P+A": ("PTS", "AST"), "R+A": ("REB", "AST")}
TOP = 80
Q = np.arange(.05, 1, .1)  # ten equal slices of the minutes distribution
SKIP = {"game_id", "tip", "season", "team_id", "side", "player", "name", "minutes", "first", "starters_above"} | {"y_" + s for s in OUT}
BASE = dict(learning_rate=.04, num_leaves=31, min_data_in_leaf=150, feature_fraction=.7, bagging_fraction=.8, bagging_freq=1, lambda_l2=5., verbose=-1, num_threads=4, seed=3)


def cols(d, lineups):
    return [c for c in d.columns if c not in SKIP] + (["first", "starters_above"] if lineups else [])


def prepare(d):
    # How many of today's starters are ahead of him is only known with lineups; the column is harmless without.
    return d.with_columns(starters_above=(pl.col("first") * pl.col("slow")).sum().over("game_id", "team_id") - pl.col("first") * pl.col("slow"))


def train(X, y, params, rounds, init=None, valid=None):
    data = lgb.Dataset(X, y, init_score=init, free_raw_data=False)
    if valid is None:
        return lgb.train(BASE | params, data, rounds)
    vs = lgb.Dataset(valid[0], valid[1], init_score=valid[2], reference=data)
    return lgb.train(BASE | params, data, 3000, valid_sets=[vs], callbacks=[lgb.early_stopping(100, verbose=False)])


def scale(d, m, play, target):
    """Each team's expected minutes add up to `target`."""
    s = pl.DataFrame({"g": d["game_id"], "t": d["team_id"], "x": m * play}).with_columns(s=pl.col("x").sum().over("g", "t"))["s"].to_numpy()
    return np.clip(m * target / np.maximum(s, 1), .5, 44)


def theta(mu, ab):
    """How tightly counts sit around their mean; it may change with the size of the mean."""
    return np.exp(ab[0]) * np.maximum(mu.mean(1, keepdims=True) / 10, .005) ** ab[1]


def load_models(folder):
    """({lineups: Model}, a short hash of both) from a folder `freeze` wrote."""
    h = hashlib.sha256()
    for name in FILES.values():
        h.update(gzip.decompress((Path(folder) / name).read_bytes()))
    return {k: Model.load(Path(folder) / name) for k, name in FILES.items()}, h.hexdigest()[:10]


def freeze(d, out, settings=HERE):
    """Fits both final models on every season up to 2025-26 and saves them."""
    used = d.filter(pl.col("season") <= 2026)
    if used["season"].n_unique() < 5 or used["team_spread"].is_nan().mean() > .05:  # a short download would give another model
        raise SystemExit("seasons or closing lines are missing from the rows, so nothing is saved")
    out.mkdir(parents=True, exist_ok=True)
    for lineups, name in FILES.items():
        s = json.loads((Path(settings) / f"settings{'_lineups' if lineups else ''}.json").read_text())
        Model().fit(used, None, lineups, s).dump(out / name)
        print("saved", name, f"{(out / name).stat().st_size / 1e6:.1f} MB", flush=True)


def pmf(mu, ab):
    """Chance of 0..TOP for mean `mu` [rows, slices], averaged over the minutes slices."""
    k = np.arange(TOP + 1)[None, None, :]
    mu = np.maximum(mu, 1e-6)
    th = theta(mu, ab)[..., None]
    return nbinom.pmf(k, th, th / (th + mu[..., None])).mean(1)


class Model:
    def fit(self, tr, va, lineups, settings=None):
        """`va` is the tuning season (dev) or None (final, with `settings` from dev)."""
        self.f, self.lineups, s = cols(tr, lineups), lineups, settings or {}
        X, on = tr.select(self.f).to_numpy(), tr["minutes"].to_numpy() > 0
        Xv, onv = (va.select(self.f).to_numpy(), va["minutes"].to_numpy() > 0) if va is not None else (None, None)
        m = tr["minutes"].to_numpy()
        mv = va["minutes"].to_numpy() if va is not None else None

        def go(name, Xa, ya, params, init=None, vsel=None, yv=None, initv=None):
            if va is not None:
                b = train(Xa, ya, params, 0, init, (Xv[vsel], yv, initv))
                s[name] = int(b.best_iteration * 1.1)
                print(name, s[name], flush=True)
                return b
            return train(Xa, ya, params, s[name], init)

        self.play = go("play", X, on.astype(float), {"objective": "binary"}, vsel=slice(None), yv=onv.astype(float) if va is not None else None)
        self.min = go("min", X[on], m[on], {"objective": "l2"}, vsel=onv, yv=mv[onv] if va is not None else None)
        self.q = [go(f"q{i}", X[on], m[on], {"objective": "quantile", "alpha": float(a), "learning_rate": .08}, vsel=onv, yv=mv[onv] if va is not None else None) for i, a in enumerate(Q)]
        # Minutes forecasts for the training rows come from models that never saw that season, so the role models learn from honest ones.
        oof = np.zeros(len(tr))
        seasons = tr["season"].to_numpy()
        for x in np.unique(seasons):
            a = seasons == x
            oof[a] = train(X[~a & on], m[~a & on], {"objective": "l2"}, s["min"]).predict(X[a])
        ok = m >= 1
        Xr = np.column_stack([X, oof])
        if va is not None:
            pv = self.min.predict(Xv)
            Xrv, okv = np.column_stack([Xv, pv]), mv >= 1
        self.rate = {}
        for st in OUT:
            y = tr["y_" + st].to_numpy()
            self.rate[st] = go("r_" + st, Xr[ok], y[ok], {"objective": "poisson"}, np.log(m[ok]), okv if va is not None else None,
                               va["y_" + st].to_numpy()[okv] if va is not None else None, np.log(mv[okv]) if va is not None else None)
        self.s = s
        if va is not None:
            self.tune(va)
        return self

    def dump(self, path):
        text = lambda b: b.model_to_string()
        saved = {"f": self.f, "lineups": self.lineups, "s": self.s, "play": text(self.play), "min": text(self.min), "q": [text(b) for b in self.q], "rate": {k: text(b) for k, b in self.rate.items()}}
        with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as z:  # mtime 0: the same model gives the same bytes
            z.write(json.dumps(saved).encode())

    @classmethod
    def load(cls, path):
        d, m = json.loads(gzip.decompress(Path(path).read_bytes())), cls()
        book = lambda text: lgb.Booster(model_str=text)
        m.f, m.lineups, m.s = d["f"], d["lineups"], d["s"]
        m.play, m.min, m.q, m.rate = book(d["play"]), book(d["min"]), [book(t) for t in d["q"]], {k: book(t) for k, t in d["rate"].items()}
        return m

    def raw(self, d):
        X = d.select(self.f).to_numpy()
        play, m = self.play.predict(X), np.clip(self.min.predict(X), .5, 44)
        if self.lineups:
            play = np.where(d["first"].to_numpy() > 0, 1., play)
        qs = np.sort(np.column_stack([b.predict(X) for b in self.q]), 1)
        rate = {st: np.exp(self.rate[st].predict(np.column_stack([X, m]), raw_score=True)) for st in OUT}
        return play, m, qs, rate

    def slices(self, d, play, m, qs):
        if self.s.get("scale"):
            m = scale(d, m, play, self.s["scale"])
        return m, np.clip(m[:, None] + self.s.get("widen", 1.) * (qs - qs.mean(1, keepdims=True)), .5, 53)

    def means(self, m, M, rate, st):
        """Expected count in each minutes slice: his rate at the forecast minutes, bent by how output grows with extra minutes."""
        return rate[st][:, None] * m[:, None] * (M / m[:, None]) ** self.s["grow_" + st]

    def tune(self, va):
        s = self.s
        play, m, qs, rate = self.raw(va)
        real, on = va["minutes"].to_numpy(), va["minutes"].to_numpy() > 0
        # Team totals: keep the scaling only if it lowers the minutes miss.
        best = (np.abs(m - real)[on].mean(), None)
        for target in (238., 240., 242.):
            e = np.abs(scale(va, m, play, target) - real)[on].mean()
            if e < best[0] - .005:
                best = (e, target)
        s["scale"] = best[1]
        s["widen"] = 1.
        m2, M = self.slices(va, play, m, qs)
        ok = real >= 1
        for st in OUT:
            y = va["y_" + st].to_numpy()

            def loss(a):
                mu = rate[st][ok] * m2[ok] * (real[ok] / m2[ok]) ** a
                return (mu - y[ok] * np.log(mu)).sum()
            s["grow_" + st] = float(minimize_scalar(loss, bounds=(.3, 1.6), method="bounded").x)
        for prop, parts in PROPS.items():
            use = on & (m2 >= 10)  # the players props are offered on
            y = np.minimum(sum(va["y_" + st].to_numpy() for st in parts), TOP).astype(int)[use]
            mu = np.maximum(sum(self.means(m2, M, rate, st) for st in parts)[use], 1e-6)

            def loss(ab):
                th = theta(mu, ab)
                return -np.log(np.maximum(nbinom.pmf(y[:, None], th, th / (th + mu)).mean(1), 1e-12)).sum()
            s["theta_" + prop] = [float(v) for v in minimize(loss, [2.5, 1.], method="Nelder-Mead", options={"xatol": .01, "fatol": .5, "initial_simplex": [[2.5, 1.], [3., 1.], [2.5, 1.5]]}).x]

    def predict(self, d):
        play, m, qs, rate = self.raw(d)
        m, M = self.slices(d, play, m, qs)
        out = d.select("game_id", "team_id", "player", "name", "minutes").with_columns(pl.Series("c_play", play), pl.Series("c_minutes", m), pl.Series("c_sd", M.std(1)))
        frames = []
        for prop, parts in PROPS.items():
            p = pmf(sum(self.means(m, M, rate, st) for st in parts), self.s["theta_" + prop])
            p /= p.sum(1, keepdims=True)
            frames.append(out.with_columns(stat=pl.lit(prop), actual=sum(d["y_" + st] for st in parts).cast(pl.Int64), c_mean=pl.Series(p @ np.arange(TOP + 1)), c_probs=pl.Series(p.astype(np.float32).tolist())))
        return pl.concat(frames)


if __name__ == "__main__":
    mode, rows, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    d = prepare(pl.read_parquet(rows))
    if mode == "freeze":
        freeze(d, out)
        sys.exit()
    for lineups in (False, True):
        tag = "_lineups" if lineups else ""
        file = out / f"settings{tag}.json"
        if mode == "retune":  # the tuning step again, on models already fitted
            model, va = pickle.load(open(out / f"model{tag}.pkl", "rb")), d.filter(pl.col("season") == 2026)
            model.tune(va)
            file.write_text(json.dumps(model.s, indent=1))
            test = 2026
        elif mode == "dev":
            model = Model().fit(d.filter(pl.col("season") <= 2025), d.filter(pl.col("season") == 2026), lineups)
            file.write_text(json.dumps(model.s, indent=1))
            pickle.dump(model, open(out / f"model{tag}.pkl", "wb"))
            test = 2026
        else:
            model = Model().fit(d.filter(pl.col("season") <= 2026), None, lineups, json.loads(file.read_text()))
            test = 2027
        model.predict(d.filter(pl.col("season") == test)).write_parquet(out / f"pred_{test}{tag}.parquet")
        print(mode, tag, json.dumps({k: v for k, v in model.s.items()}), flush=True)
