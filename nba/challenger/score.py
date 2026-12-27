"""Challenger against the live simulator on the same players and games.

    python -m nba.challenger.score LIVE.parquet PRED.parquet [BOOK.parquet]
LIVE is what `python -m nba.backtest SEASON --out` wrote; PRED comes from nba.challenger.fit.
"""
import sys
from collections import defaultdict

import numpy as np
import polars as pl

TOP = 80
c = pl.col


def z(games, v):
    """(mean, z) with a game as one piece of evidence."""
    v, t = np.asarray(v, float), defaultdict(float)
    for g, x in zip(games, v):
        t[g] += x
    s = np.array(list(t.values()))
    return v.mean(), s.sum() / np.sqrt(len(s) / (len(s) - 1) * ((s - s.mean()) ** 2).sum() + 1e-18) if len(s) > 1 else 0.


def crps(P, y):
    return ((np.cumsum(P, 1) - (np.arange(TOP + 1)[None] >= y[:, None])) ** 2).sum(1)


def inside(P, y, lo=.1, hi=.9):
    C = np.cumsum(P, 1)
    at, below = C[np.arange(len(y)), np.minimum(y, TOP)], np.where(y > 0, C[np.arange(len(y)), np.maximum(y - 1, 0)], 0.)
    return ((np.minimum(at, hi) - np.maximum(below, lo)).clip(0) / np.maximum(at - below, 1e-9)).mean()


def main(live, pred, book=None, floor=12):
    d = pl.read_parquet(live).filter(c("sim_minutes") >= floor).join(pl.read_parquet(pred).select("game_id", "player", "stat", "c_minutes", "c_mean", "c_probs"), on=["game_id", "player", "stat"], how="inner")
    print("games", d["game_id"].n_unique(), "rows", len(d))
    one = d.filter(c("stat") == "PTS")
    a, b = (one["sim_minutes"] - one["minutes"]).abs().to_numpy(), (one["c_minutes"] - one["minutes"]).abs().to_numpy()
    print(f"minutes miss: live {a.mean():.3f}  challenger {b.mean():.3f}  change {100 * (b.mean() / a.mean() - 1):+.1f}%  z {z(one['game_id'], b - a)[1]:+.1f}")
    print(f"{'stat':5} {'live':>7} {'chal':>7} {'change':>7} {'z':>5} | {'blend':>7} {'z':>5} | in80 live/chal | miss live/chal")
    for st in d["stat"].unique(maintain_order=True):
        x = d.filter(c("stat") == st)
        L, C, y, g = np.array(x["probs"].to_list()), np.array(x["c_probs"].to_list()), x["actual"].to_numpy(), x["game_id"].to_numpy()
        cl, cc, cb = crps(L, y), crps(C, y), crps((L + C) / 2, y)
        k = np.arange(TOP + 1)
        print(f"{st:5} {cl.mean():7.4f} {cc.mean():7.4f} {100 * (cc.mean() / cl.mean() - 1):+6.2f}% {z(g, cc - cl)[1]:+5.1f} | {100 * (cb.mean() / cl.mean() - 1):+6.2f}% {z(g, cb - cl)[1]:+5.1f} |"
              f" {inside(L, y):.3f} {inside(C, y):.3f} | {np.abs(L @ k - y).mean():.3f} {np.abs(C @ k - y).mean():.3f}")
    if book:
        lg, sg = lambda p: np.log(p / (1 - p)), lambda v: 1 / (1 + np.exp(-v))
        bk = pl.read_parquet(book).filter((c("bad") == 0) & c("book").is_not_null())
        x = d.join(bk.select("game_id", "player", "stat", "line", "book", "y"), on=["game_id", "player", "stat"], how="inner").filter(c("y") != c("line"))
        k, ln = np.arange(TOP + 1)[None], x["line"].to_numpy()[:, None]

        def over(col):
            P = np.array(x[col].to_list())
            a, u = (P * (k > ln)).sum(1), (P * (k < ln)).sum(1)
            return np.clip(a / (a + u), .005, .995)
        pl_, pc, f, y, g = over("probs"), over("c_probs"), np.clip(x["book"].to_numpy(), .01, .99), (x["y"] > x["line"]).to_numpy() * 1., x["game_id"].to_numpy()
        br = lambda p: (p - y) ** 2
        print(f"\nAt DraftKings' closing line: {len(y)} props, {len(set(g))} games")
        print(f"Brier: DraftKings {br(f).mean():.4f}  live {br(pl_).mean():.4f}  challenger {br(pc).mean():.4f}  blend {br((pl_ + pc) / 2).mean():.4f}   challenger minus live z {z(g, br(pc) - br(pl_))[1]:+.1f}")

        def many(X, off):
            b = np.zeros(X.shape[1])
            for _ in range(10):
                p = sg(off + X @ b); H = (X * (p * (1 - p))[:, None]).T @ X; b += np.linalg.solve(H, X.T @ (y - p))
            p, t = sg(off + X @ b), defaultdict(lambda: np.zeros(len(b)))
            for i, v in zip(g, X * (y - p)[:, None]):
                t[i] += v
            M, Hi = sum(np.outer(v, v) for v in t.values()), np.linalg.inv(H)
            return b, b / np.sqrt(np.diag(Hi @ M @ Hi))
        for name, X in (("live alone", [pl_]), ("challenger alone", [pc]), ("both", [pl_, pc])):
            w, zz = many(np.column_stack([lg(p) - lg(f) for p in X]), lg(f))
            print(f"weight beside the price, {name}: " + "  ".join(f"{a:+.3f} (z {b:+.1f})" for a, b in zip(w, zz)))
        w, zz = many(np.column_stack([lg(pl_), lg(pc)]), np.zeros(len(y)))
        print("no price, live and challenger together: " + "  ".join(f"{a:+.3f} (z {b:+.1f})" for a, b in zip(w, zz)))


if __name__ == "__main__":
    main(*sys.argv[1:])
