"""Writes desk/past.json: for every NFL game since 2015, which player legs went over an ordinary line. Bet desk counts from it how often the legs
of a slip hit together in past games (desk/past.js). Public nflverse files only, no book prices. Run by hand, after a week is played:
    python3 desk/past_build.py <folder of pw_YEAR.parquet and games.parquet> desk/past.json
pw_YEAR.parquet is stats_player_week_YEAR.parquet and games.parquet is schedules/games.parquet, from github.com/nflverse/nflverse-data releases.
The stand-in lines are the backtest's own (thread "Find mispriced same game parlays", 2026-12-31)."""
import base64, json, sys, numpy as np, pandas as pd
DL, OUT = sys.argv[1], sys.argv[2]
pw = pd.concat([pd.read_parquet(f"{DL}/pw_{y}.parquet") for y in range(2015, 2027)], ignore_index=True)
g = pd.read_parquet(f"{DL}/games.parquet")
g = g[(g.season >= 2015) & g.result.notna() & g.spread_line.notna() & g.total_line.notna()]
pw = pw[pw.game_id.isin(g.game_id)].copy()
pw["rushrec"] = pw.rushing_yards.fillna(0) + pw.receiving_yards.fillna(0)
STAT = {"PASSY": "passing_yards", "ATT": "attempts", "CMP": "completions", "PASSTD": "passing_tds", "INT": "passing_interceptions", "QRUSHY": "rushing_yards",
        "RUSHY": "rushing_yards", "RUSH": "carries", "REC": "receptions", "RECY": "receiving_yards", "RUSHRECY": "rushrec"}
cols = sorted(set(STAT.values()) | {"targets"})
pw[cols] = pw[cols].fillna(0)
order = g.set_index("game_id").gameday
pw["day"] = pw.game_id.map(order)
pw = pw.sort_values(["player_id", "day"])
# trailing means from earlier games only
grp = pw.groupby("player_id")
for c in cols:
    pw["t_" + c] = grp[c].transform(lambda s: s.shift().ewm(halflife=3, min_periods=3).mean())
pw["n_prior"] = grp.cumcount()
ROLES = {"QB": ["PASSY", "ATT", "CMP", "PASSTD", "INT", "QRUSHY"], "RB1": ["RUSHY", "RUSH", "REC", "RECY"], "RB2": ["RUSHY", "RUSH"],
         "WR1": ["REC", "RECY"], "WR2": ["REC", "RECY"], "WR3": ["REC", "RECY"], "TE1": ["REC", "RECY"]}
rows = []
for (gid, team), d in pw.groupby(["game_id", "team"]):
    pick = {}
    q = d[(d.position == "QB") & (d.attempts >= 15)].sort_values("attempts", ascending=False)
    if len(q): pick["QB"] = q.iloc[0]
    rb = d[(d.position == "RB") & d.t_carries.notna()].sort_values("t_carries", ascending=False)
    for i in range(min(2, len(rb))): pick[f"RB{i+1}"] = rb.iloc[i]
    wr = d[(d.position == "WR") & d.t_targets.notna()].sort_values("t_targets", ascending=False)
    for i in range(min(3, len(wr))): pick[f"WR{i+1}"] = wr.iloc[i]
    te = d[(d.position == "TE") & d.t_targets.notna()].sort_values("t_targets", ascending=False)
    if len(te): pick["TE1"] = te.iloc[0]
    for role, p in pick.items():
        for s in ROLES[role]:
            c = STAT[s]
            rows.append((gid, team, role, s, p.player_id, p.player_display_name, p["t_" + c], p[c]))
L = pd.DataFrame(rows, columns=["game_id", "team", "role", "stat", "player_id", "player", "trail", "actual"]).dropna(subset=["trail"])
gi = g.set_index("game_id")
L["season"] = L.game_id.map(gi.season); L["week"] = L.game_id.map(gi.week)
home = L.team.values == L.game_id.map(gi.home_team).values
sp = L.game_id.map(gi.spread_line).values  # positive = home favoured
tot = L.game_id.map(gi.total_line).values
L["tspread"] = np.where(home, sp, -sp)          # this team's expected margin
L["itt"] = tot / 2 + L.tspread / 2
L["side"] = np.where((L.tspread > 0) | ((L.tspread == 0) & home), "A", "B")
# proxy line: a fit on 2015-2024 of result on trailing mean and the game's spread and total, scaled so half go over
fit = L.season <= 2024
L["line"] = np.nan
for (role, s), d in L.groupby(["role", "stat"]):
    if s == "PASSTD": L.loc[d.index, "line"] = 1.5; continue
    if s == "INT": L.loc[d.index, "line"] = 0.5; continue
    X = np.c_[np.ones(len(d)), d.trail, d.itt, d.tspread, d.trail * d.itt]
    f = fit.loc[d.index].values
    b = np.linalg.lstsq(X[f], d.actual.values[f], rcond=None)[0]
    pred = np.clip(X @ b, 0.5, None)
    lo, hi = 0.3, 1.5
    for _ in range(40):
        c = (lo + hi) / 2
        r = (d.actual.values[f] > np.floor(c * pred[f]) + 0.5).mean()
        lo, hi = (c, hi) if r > 0.5 else (lo, c)
    L.loc[d.index, "line"] = np.floor(c * pred) + 0.5
L["over"] = (L.actual > L.line).astype(int)
L["leg"] = L.side + "_" + L.role + "_" + L.stat.where(~((L.role == "QB") & (L.stat == "RUSHY")), "QRUSHY")
W = L.pivot_table(index=["season", "game_id"], columns="leg", values="over").sort_index()
def bits(flags):   # one bit a game, lowest bit first
    return base64.b64encode(np.packbits(flags, bitorder="little").tobytes()).decode()
json.dump({"games": len(W), "since2025": int((W.index.get_level_values(0) <= 2024).sum()), "to": int(W.index.get_level_values(0).max()),
           "legs": {k: [bits(W[k].notna().values), bits(W[k].values == 1)] for k in W.columns}}, open(OUT, "w"), separators=(",", ":"))
