"""Builds the data files for the Player Lab preview from the site's saved data.

Run from the repo root: python3 lab/build.py
Fetch the saved prices first: git fetch origin prices:refs/remotes/origin/prices
Reads data/schedule.js, data/core.js, data/history, data/lines, data/props.json,
data/injuries.json and data/sim/whatif-players.json. Writes lab/data/*.json.
Reads nothing from the network.
"""
import json, glob, os, datetime, math

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "lab", "data")
os.makedirs(OUT, exist_ok=True)


def js(path):
    c = open(os.path.join(ROOT, path)).read()
    return json.loads(c[c.index("push(") + 5:c.rindex(")")])


def jf(path, default=None):
    try:
        return json.load(open(os.path.join(ROOT, path)))
    except Exception:
        return default


STATS = {
    "nba": ["PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", "PF", "MIN"],
    "nfl": ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "RUSHTD", "RECY", "REC", "RECTD"],
    "nhl": ["G", "A", "PTS", "SOG", "BLK", "HIT", "PIM", "PM", "MIN"],
}
QSTATS = {"nba": ["PTS", "REB", "AST", "3PM", "MIN"], "nfl": STATS["nfl"], "nhl": []}
SCHED = {"nba": "nbaDays", "nfl": "nflWeeks", "nhl": "nhlDays"}

sched = js("data/schedule.js")
core = js("data/core.js")
props = jf("data/props.json", {"games": {}})
inj = jf("data/injuries.json", {})
whatif = jf("data/sim/whatif-players.json", {"teams": {}})

hist_box, hist_q, lines = {}, {}, {}
for f in sorted(glob.glob(os.path.join(ROOT, "data/history/*.json"))):
    d = json.load(open(f))
    hist_box.update(d.get("teamLines", {}))
    hist_q.update(d.get("splits", {}))
for f in sorted(glob.glob(os.path.join(ROOT, "data/lines/*.json"))):
    lines.update(json.load(open(f)))


def et_date(utc):
    t = datetime.datetime.strptime(utc[:16], "%Y-%m-%dT%H:%M") - datetime.timedelta(hours=5)
    return t.strftime("%Y-%m-%d")


def num(v):
    if v is None:
        return 0
    if isinstance(v, float):
        return round(v, 1)
    return v


now = datetime.datetime.utcnow()
meta = {"built": now.strftime("%Y-%m-%dT%H:%MZ"), "leagues": {}}

nfl_pos = {}
for team, t in whatif.get("teams", {}).items():
    for p in t.get("players", []):
        nfl_pos[p["name"]] = p.get("pos") or p.get("group")
nba_pos = {}
for team, ps in core.get("nbaRosters", {}).items():
    for p in ps:
        nba_pos[p["name"]] = p.get("pos")

for lg in ["nba", "nfl", "nhl"]:
    stats = STATS[lg]
    games, gidx, teams = [], {}, {}
    upcoming = []
    allg = []
    for key, gs in sched[SCHED[lg]].items():
        for g in gs:
            allg.append((g, key))
    allg.sort(key=lambda x: x[0]["startUtc"])
    for g, key in allg:
        for side in ("away", "home"):
            teams[g[side]["abbr"]] = [g[side]["name"], g[side].get("color") or "#48626a"]
        o = g.get("odds") or {}
        sp = o.get("spread")
        # schedule's spread is from the home side: negative means the home team is favored
        if sp is not None and o.get("awayFav") and sp > 0:
            pass
        rec = [g["id"], et_date(g["startUtc"]), g["away"]["abbr"], g["home"]["abbr"],
               g["away"].get("score"), g["home"].get("score"), sp, o.get("ou")]
        if lg == "nfl":
            rec.append(int(key))
        final = g["id"] in hist_box
        if final:
            gidx[g["id"]] = len(games)
            games.append(rec)
        elif (g.get("statusName") == "STATUS_SCHEDULED"):
            dt = datetime.datetime.strptime(g["startUtc"][:16], "%Y-%m-%dT%H:%M")
            horizon = 8 if lg == "nfl" else 2
            if now - datetime.timedelta(hours=4) <= dt <= now + datetime.timedelta(days=horizon):
                pl = (props.get("games", {}).get(g["id"]) or {}).get("lines", [])
                rows = []
                for l in pl:
                    line, over, under = l.get("line"), l.get("over"), l.get("under")
                    if line is None and l.get("alts"):
                        # a ladder such as 2+ at +183: take the rung priced nearest even money
                        best = min(l["alts"], key=lambda a: abs((100 / (a[1] + 100) if a[1] > 0 else -a[1] / (-a[1] + 100)) - 0.5))
                        line, over = best[0] - 0.5, best[1]
                    if line is None:
                        continue
                    rows.append([l["name"], l["team"], l["stat"], line, over, under, l.get("open"), l.get("alts") or [], [[m[0][:16], m[1], m[2], m[3]] for m in (l.get("moves") or [])]])
                upcoming.append({"id": g["id"], "at": g["startUtc"], "away": g["away"]["abbr"], "home": g["home"]["abbr"],
                                 "spread": sp, "total": o.get("ou"), "lines": rows})

    lineups = core.get("nbaLineups", {}) if lg == "nba" else {}
    players = {}
    for gid, gi in gidx.items():
        box = hist_box[gid]
        qs = hist_q.get(gid) or {}
        ln = lines.get(gid) or {}
        lu = lineups.get(gid) or {}
        for team, ps in box.items():
            lum = {x[0]: x for x in lu.get(team, [])}
            for name, st in ps.items():
                if lg in ("nba", "nhl") and not st.get("MIN"):
                    continue
                if lg == "nfl" and not any(st.get(k) for k in stats):
                    continue
                p = players.setdefault(name, {"n": name, "p": None, "t": team, "g": [], "l": [], "q": []})
                start = -1
                if name in lum:
                    start = 1 if lum[name][2] else 0
                    p["p"] = lum[name][1]
                p["g"].append([gi, team, start] + [num(st.get(k)) for k in stats])
                pl = ln.get(name)
                p["l"].append({k: v for k, v in pl.items() if v and v[0] is not None} if pl else 0)
                pq = (qs.get(team) or {}).get(name)
                if pq and QSTATS[lg]:
                    qq = {}
                    for k in QSTATS[lg]:
                        arr = [num(x.get(k)) for x in pq[:4]]
                        if lg == "nfl" and len(pq) > 4:  # overtime counts with the fourth quarter
                            arr[3] += sum(num(x.get(k)) for x in pq[4:])
                        if any(arr):
                            qq[k] = arr
                    p["q"].append(qq or 0)
                else:
                    p["q"].append(0)
    out = []
    for name, p in players.items():
        order = sorted(range(len(p["g"])), key=lambda i: p["g"][i][0])
        p["g"] = [p["g"][i] for i in order]
        p["l"] = [p["l"][i] for i in order]
        p["q"] = [p["q"][i] for i in order]
        p["t"] = p["g"][-1][1]
        if lg == "nfl":
            pos = nfl_pos.get(name)
            if not pos:
                tot = [sum(r[3 + stats.index(k)] for r in p["g"]) for k in ("ATT", "RUSH", "REC")]
                pos = "QB" if tot[0] > 8 * len(p["g"]) else "RB" if tot[1] > tot[2] else "WR"
            if pos in ("FB", "HB"):
                pos = "RB"
            p["p"] = pos
        elif lg == "nba":
            p["p"] = p["p"] or nba_pos.get(name) or ""
        else:
            p["p"] = ""
        if not any(p["l"]):
            del p["l"]
        if not any(p["q"]):
            del p["q"]
        out.append(p)
    out.sort(key=lambda p: p["n"])

    def dump(name, rows):
        with open(os.path.join(OUT, name), "w") as f:
            f.write("[\n" + ",\n".join(json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in rows) + "\n]\n")

    dump(f"{lg}-games.json", games)
    dump(f"{lg}-players.json", out)
    injm = {}
    for r in inj.get(lg, []) or []:
        injm[r["name"]] = [r.get("status") or "", r.get("injury") or "", r.get("back") or ""]
    meta["leagues"][lg] = {"stats": stats, "teams": teams, "upcoming": upcoming, "inj": injm,
                           "games": len(games), "players": len(out),
                           "through": games[-1][1] if games else None}
    print(lg, len(games), "games", len(out), "players", len(upcoming), "upcoming",
          sum(len(u["lines"]) for u in upcoming), "lines")


# The simulator's own numbers for games that have not started: how often each result came up in its runs,
# who it has as out, and how each average was built. Read from the published files in data/sim and data/sim-nba.
def prices(lg, espn):
    import subprocess
    try:
        return json.loads(subprocess.run(["git", "-C", ROOT, "show", f"origin/prices:{lg}/{espn}.json"], capture_output=True, check=True).stdout)
    except Exception:
        return {}


def model(lg):
    base = "data/sim" if lg == "nfl" else "data/sim-nba"
    idx = jf(base + "/index.json", {"games": []})
    rec = jf(base + "/record.json", {"stats": []})
    want = {u["id"]: u for u in meta["leagues"][lg]["upcoming"]}
    keep = set(STATS[lg]) | {"PRA", "P+R", "P+A", "R+A", "TD"}
    out = {"record": {s["stat"]: [s["n"], s["brier"].get("sim"), s["brier"].get("book")] for s in rec.get("stats", [])},
           "record_from": rec.get("from"), "record_to": rec.get("to"), "games": {}, "players": {}}
    for g in idx.get("games", []):
        if g.get("espn") not in want or g.get("sample"):
            continue
        d = jf(base + "/" + g["file"])
        if not d:
            continue
        side = {"home": d["meta"]["home"]["abbr"], "away": d["meta"]["away"]["abbr"]}
        fac = d.get("factors") or {}
        outs = []
        if lg == "nba":
            for o in d["meta"].get("out") or []:
                outs.append([side[o["team"]], o["name"], o.get("status") or "", o.get("injury") or "", o.get("per_game")])
        else:
            for sd_ in ("home", "away"):
                for o in ((d.get("absent") or {}).get(sd_) or {}).get("players", []):
                    outs.append([side[sd_], o["name"], o.get("status") or "", o.get("injury") or "", o.get("pos")])
        out["games"][g["espn"]] = {"as_of": d["meta"]["as_of"][:16] + "Z", "out": outs, "labels": (fac.get("labels") or [])[fac.get("from", 0):],
                                   "lineups": d["meta"].get("lineups")}
        # current prices from the nine books, from the repo's own `prices` branch (already collected; nothing is requested here)
        pr = prices(lg, g["espn"])
        out["games"][g["espn"]]["prices_at"] = pr.get("at")
        names = pr.get("books", {})
        for p in d["players"]:
            st = {}
            bk = {}
            for k, rows in (pr.get("players", {}).get(p["id"]) or {}).items():
                if k in keep:
                    good = [[names.get(r[0], r[0]), r[1], r[2], r[3]] for r in rows if r[1] is not None]
                    if good:
                        bk[k] = good
            for k, v in p["stats"].items():
                if k not in keep or not v.get("n"):
                    continue
                r = {"f": v["from"], "n": v["n"], "m": v["mean"]}
                ln = v.get("line")
                if ln:
                    r["l"] = [ln.get("value"), ln.get("over"), ln.get("raw")]
                steps = ((fac.get("players") or {}).get(p["id"]) or {}).get(k)
                if steps:
                    r["s"] = steps
                st[k] = r
            if st:
                out["players"][p["name"]] = {"g": g["espn"], "t": side[p["team"]], "pp": p.get("p_play"), "st": p.get("status"),
                                             "why": p.get("reasons") or [], "min": p.get("minutes") or p.get("snap_share"), "s": st, "bk": bk}
    json.dump(out, open(os.path.join(OUT, f"{lg}-model.json"), "w"), separators=(",", ":"), ensure_ascii=False)
    print(lg, "model:", len(out["games"]), "games", len(out["players"]), "players")

model("nba")
model("nfl")
json.dump({}, open(os.path.join(OUT, "nhl-model.json"), "w"))
json.dump(meta, open(os.path.join(OUT, "meta.json"), "w"), separators=(",", ":"), ensure_ascii=False)
for f in sorted(os.listdir(OUT)):
    print(f, os.path.getsize(os.path.join(OUT, f)))
