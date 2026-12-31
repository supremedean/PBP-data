"""Fits how NFL player results move together, by role, on past seasons.

    python -m parlay.fit --raw <folder of nflverse stats_player_week files> [--first 2016 --last 2025]

A leg is one player's stat going over. A player's role is his place on his team that week (QB, RB1, RB2,
WR1 to WR3, TE1, TE2), ranked by the throws, carries or targets he was getting before the game among those
who played. "Over" means above his usual number before the game, scaled so half of all results are over,
which is what a sportsbook line aims for. For every pair of role and stat, on the same team and on opposing
teams, the fit stores the correlation that reproduces how often both went over.
"""
import argparse
import json
import urllib.request
from pathlib import Path

import numpy as np
import polars as pl

from .copula import tetrachoric

URL = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{}.parquet"
STATS = {"PASSY": "passing_yards", "CMP": "completions", "ATT": "attempts", "PASSTD": "passing_tds",
         "RUSHY": "rushing_yards", "RUSH": "carries", "RECY": "receiving_yards", "REC": "receptions"}
ROLE_STATS = {"QB": ["PASSY", "CMP", "ATT", "PASSTD", "RUSHY", "RUSH"], "RB": ["RUSHY", "RUSH", "RECY", "REC"],
              "WR": ["RECY", "REC"], "TE": ["RECY", "REC"]}
DEPTH = {"QB": 1, "RB": 2, "WR": 3, "TE": 2}
RANK_BY = {"QB": "attempts", "RB": "carries", "WR": "targets", "TE": "targets"}
NODES = [f"{pos}{'' if pos == 'QB' else i + 1}|{s}" for pos in DEPTH for i in range(DEPTH[pos]) for s in ROLE_STATS[pos]]
HALF_LIFE, MIN_GAMES, SHRINK = 5, 3, 200
ESPN = {"LA": "LAR", "WAS": "WSH"}


def download(raw, seasons):
    raw = Path(raw)
    raw.mkdir(parents=True, exist_ok=True)
    for s in seasons:
        f = raw / f"pw_{s}.parquet"
        if not f.exists():
            req = urllib.request.Request(URL.format(s), headers={"User-Agent": "Mozilla/5.0 (compatible; PBP-Sim/1.0)"})
            f.write_bytes(urllib.request.urlopen(req, timeout=90).read())


def load(raw, seasons):
    cols = ["player_id", "player_display_name", "position", "season", "week", "game_id", "team", "opponent_team", "targets", *STATS.values()]
    frames = [pl.read_parquet(Path(raw) / f"pw_{s}.parquet", columns=cols).with_columns(pl.col(c).cast(pl.Float64) for c in ["targets", *STATS.values()]) for s in seasons]
    df = pl.concat(frames, how="vertical_relaxed").filter(pl.col("position").is_in(list(DEPTH)) & pl.col("game_id").is_not_null())
    return df.fill_null(0).sort("player_id", "season", "week")


def expected(df):
    """Each player's usual number before each game: a weighted average of his earlier games, newest counting most."""
    w = 0.5 ** (1 / HALF_LIFE)
    out = {c: np.full(df.height, np.nan) for c in ["targets", *STATS.values()]}
    ids = df["player_id"].to_numpy()
    cols = {c: df[c].to_numpy() for c in out}
    start = 0
    for end in range(1, df.height + 1):
        if end == df.height or ids[end] != ids[start]:
            for c, v in cols.items():
                num = den = 0.0
                for i in range(start, end):
                    if i - start >= MIN_GAMES:
                        out[c][i] = num / den
                    num, den = num * w + v[i], den * w + 1
            start = end
    return df.with_columns(pl.Series("x_" + c, v) for c, v in out.items())


def roles(df):
    """Rank the players who played, within team, game and position, by what they were getting before the game."""
    parts = []
    for pos, depth in DEPTH.items():
        d = df.filter((pl.col("position") == pos) & pl.col("x_" + RANK_BY[pos]).is_not_nan())
        d = d.with_columns(pl.col("x_" + RANK_BY[pos]).rank("ordinal", descending=True).over("game_id", "team").alias("rank")).filter(pl.col("rank") <= depth)
        parts.append(d.with_columns(pl.format("{}{}", pl.lit(pos), pl.col("rank")).str.replace("QB1", "QB").alias("role")))
    return pl.concat(parts)


def scales(df):
    """Per role and stat, the share of his usual number that half of all results beat."""
    out = {}
    for node in NODES:
        role, stat = node.split("|")
        d = df.filter((pl.col("role") == role) & (pl.col("x_" + STATS[stat]) > 0))
        out[node] = float((d[STATS[stat]] / d["x_" + STATS[stat]]).median())
    return out


def table(df, scale):
    """One row per team and game, one column per node: 1 over, 0 not, NaN nobody in that role."""
    keys = df.select("game_id", "team", "opponent_team").unique().sort("game_id", "team")
    index = {(g, t): i for i, (g, t, _) in enumerate(keys.iter_rows())}
    over = np.full((keys.height, len(NODES)), np.nan)
    for j, node in enumerate(NODES):
        role, stat = node.split("|")
        d = df.filter((pl.col("role") == role) & (pl.col("x_" + STATS[stat]) > 0))
        for g, t, a, x in d.select("game_id", "team", STATS[stat], "x_" + STATS[stat]).iter_rows():
            over[index[g, t], j] = a > scale[node] * x
    other = np.array([index.get((g, o), -1) for g, t, o in keys.iter_rows()])
    return keys, over, other


def correlations(a, b, same):
    """Correlation of every column of a with every column of b, and how many games each rests on."""
    n = len(NODES)
    rho, count = np.eye(n) if same else np.zeros((n, n)), np.zeros((n, n), int)
    for i in range(n):
        for j in range(n):
            if same and (j < i or i == j):
                continue
            ok = ~np.isnan(a[:, i]) & ~np.isnan(b[:, j])
            m = int(ok.sum())
            if m < 300:
                continue
            x, y = a[ok, i], b[ok, j]
            r = tetrachoric(x.mean(), y.mean(), float((x * y).mean())) * m / (m + SHRINK)
            rho[i, j], count[i, j] = r, m
            if same:
                rho[j, i], count[j, i] = r, m
    return rho, count


def fit(df):
    scale = scales(df)
    keys, over, other = table(df, scale)
    same, n_same = correlations(over, over, True)
    has = other >= 0
    opp, n_opp = correlations(over[has], over[other[has]], False)
    opp, n_opp = (opp + opp.T) / 2, (n_opp + n_opp.T) // 2
    return {"nodes": NODES, "scale": scale, "same": same, "opp": opp, "n_same": n_same, "n_opp": n_opp, "team_games": int(keys.height)}


def key(name):
    """A name without case, dots or a trailing Jr., so two sources agree on who it is."""
    words = "".join(ch for ch in name.lower().replace("-", " ") if ch.isalnum() or ch == " ").split()
    while words and words[-1] in ("jr", "sr", "ii", "iii", "iv", "v"):
        words.pop()
    return " ".join(words)


def current_roles(df, season):
    """Each team's roles in its latest game of the season, for the page to start from."""
    d = df.filter(pl.col("season") == season)
    last = d.group_by("team").agg(pl.col("week").max().alias("week"))
    out = {}
    for team, name, role in d.join(last, on=["team", "week"]).select("team", "player_display_name", "role").iter_rows():
        out.setdefault(ESPN.get(team, team), {})[key(name)] = role
    return out


def prepare(raw, seasons):
    return roles(expected(load(raw, seasons)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="parlay/cache")
    ap.add_argument("--first", type=int, default=2016)
    ap.add_argument("--last", type=int, default=2025)
    ap.add_argument("--now", type=int, default=2026, help="season whose latest roles the page starts from")
    ap.add_argument("--out", default="data/parlay/model.json")
    a = ap.parse_args()
    seasons = list(range(a.first, a.now + 1))
    download(a.raw, seasons)
    df = prepare(a.raw, seasons)
    m = fit(df.filter(pl.col("season") <= a.last))
    out = {"schema": 1, "seasons": [a.first, a.last], "team_games": m["team_games"], "nodes": NODES,
           "same": np.round(m["same"], 3).tolist(), "opp": np.round(m["opp"], 3).tolist(),
           "n_same": m["n_same"].tolist(), "n_opp": m["n_opp"].tolist(),
           "roles": current_roles(df, a.now)}
    old = Path(a.out)
    if old.exists():   # the test results are written by parlay.test and stay
        out["test"] = json.loads(old.read_text()).get("test")
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(json.dumps(out, separators=(",", ":")))
    print(f"{m['team_games']} team games, {len(NODES)} role stats, wrote {a.out}")


if __name__ == "__main__":
    main()
