"""Writes the page's files for upcoming games.

    python -m firsttd.export [--at ISO] [--week N] [--games ID ...] [--within HOURS]

Every game comes from one view of the store at the as-of time. A game that has kicked off is never written again, so the
last file before kickoff is the one that gets graded.
"""
import argparse
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl

from sim.features.scoring import Usage
from sim.ingest.nflverse import get
from sim.ingest.store import AS_OF, Store
from sim.timeutil import UTC, iso, utc

from . import joint, labels, market, odds, store
from .team import TeamModel, baseline_x, implied

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "firsttd"
CALIBRATION = Path(__file__).with_name("params") / "calibration.json"
SEED = 20260101                 # the drive model and the shares are exact, so nothing is drawn; kept for the simulator's results
DAYS, LIMIT = 8, 100_000
ESPN = {"LA": "LAR", "WAS": "WSH"}
INACTIVES = timedelta(minutes=90)
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{0}/competitions/{0}/competitors/{1}/roster"
SIDES = ("home", "away")


def abbr(team):
    return ESPN.get(team, team)


def calibration():
    return json.loads(CALIBRATION.read_text()) if CALIBRATION.exists() else {}


def site_games():
    """The site's own schedule by ESPN id: names and DraftKings' current spread and total."""
    raw = (REPO / "data" / "schedule.js").read_text(encoding="utf-8")
    weeks = json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])["nflWeeks"]
    return {str(g["id"]): g for games in weeks.values() for g in games}


def site_line(g):
    """(home margin, total) or None. The site stores the home team's handicap, so the sign flips."""
    o = (g or {}).get("odds") or {}
    return (-float(o["spread"]), float(o["ou"])) if o.get("spread") is not None and o.get("ou") else None


# -- inactives on the day --------------------------------------------------------------------------------------------

def parse_inactives(roster):
    """ESPN ids of the players ESPN marks as not eligible, or an empty set when the list is not filled in yet.

    After a game the seven or so inactives have valid = false and didNotPlay = false. A list with too few or too many is ignored.
    """
    entries = roster.get("entries") or []
    out = {str(e["playerId"]) for e in entries if e.get("valid") is False and not e.get("didNotPlay")}
    return out if len(entries) >= 45 and 3 <= len(out) <= 12 else set()


def with_live_inactives(st, games, sites, now, fetch=lambda u: json.loads(get(u, tries=2, timeout=20)[0])):
    """nflverse posts inactives after the game, so from 90 minutes before kickoff they are read from ESPN. Returns (store, games with a list)."""
    soon = [g for g in games if g["kickoff"] - INACTIVES <= now < g["kickoff"] and g["espn"] in sites]
    if not soon:
        return st, set()
    from sim.ingest import nflverse
    ids = dict(nflverse.read("players").drop_nulls(["espn_id", "gsis_id"]).select(pl.col("espn_id").cast(pl.String), "gsis_id").iter_rows())
    rosters, new, done = st.table("rosters"), [], set()
    for g in soon:
        lists = {}
        for s in SIDES:
            try:
                lists[s] = {ids.get(e) for e in parse_inactives(fetch(CORE.format(g["espn"], sites[g["espn"]][s]["id"])))} - {None}
            except Exception as err:
                print(f"inactives {g['game_id']} skipped: {err}")
        if not all(lists.get(s) for s in SIDES):
            continue
        done.add(g["game_id"])
        for s in SIDES:
            club = rosters.filter((pl.col("team") == g[f"{s}_team"]) & (pl.col("season") == g["season"])).sort("as_of", maintain_order=True)
            here = club.filter(pl.col("game_id") == g["game_id"])
            club = (here if len(here) else club.filter(pl.col("game_id") == club["game_id"][-1])).unique("gsis_id", keep="last", maintain_order=True)
            gone = pl.col("gsis_id").is_in(list(lists[s]))
            club = club.filter(pl.col("status").is_in(["ACT", "INA"]) | gone).with_columns(pl.lit(g["game_id"]).alias("game_id"), pl.lit(g["week"]).cast(rosters.schema["week"]).alias("week"), pl.when(gone).then(pl.lit("INA")).otherwise(pl.lit("ACT")).alias("status"), pl.lit(now).cast(AS_OF).alias("as_of"))
            new.append(club.select(rosters.columns))
    if not new:
        return st, done
    return Store({**{f.stem: st.table(f.stem) for f in st.root.glob("*.parquet")}, "rosters": pl.concat([rosters, *new])}, st.root), done


# -- one slate ---------------------------------------------------------------------------------------------------------

def upcoming(st, at, days=DAYS):
    """Games on the public schedule that kick off after `at` and within `days`."""
    s = st.view(at).read("schedule").filter((pl.col("kickoff") > at) & (pl.col("kickoff") <= at + timedelta(days=days)))
    return s.sort("kickoff", "game_id").to_dicts()


def history(view, team, log=None, espn=None, games=10):
    """A club's last games and its own first touchdown in each, newest first."""
    done = view.read("results").filter((pl.col("home_team") == team) | (pl.col("away_team") == team)).sort("kickoff").tail(games)
    plays = labels.touchdowns(view.read("plays").filter(pl.col("game_id").is_in(done["game_id"].implode())))
    first = {r["game_id"]: r for r in plays.filter(pl.col("td_team") == team).unique("game_id", keep="first", maintain_order=True).iter_rows(named=True)}
    out = []
    for g in done.sort("kickoff", descending=True).iter_rows(named=True):
        t, home = first.get(g["game_id"]), g["home_team"] == team
        row = {"game_id": g["game_id"], "espn": (espn or {}).get(g["game_id"]), "season": g["season"], "week": g["week"], "opp": abbr(g["away_team"] if home else g["home_team"]), "home": home, "date": iso(g["kickoff"]),
               "unit": "none", "kind": None, "scorer": None, "qtr": None, "clock": None, "wall": None, "yards": None, "game_first": False}
        if t:
            offense = t["unit"] == "offense" and t["direct"]
            row.update(unit=t["unit"], kind=t["kind"], scorer=t["td_player_name"], qtr=int(t["qtr"]), clock=(t["time"] or "").removeprefix("0") or None, yards=int(t["yardline_100"]) if offense and t["yardline_100"] else None,
                       game_first=t["n"] == 0, wall=log_time((log or {}).get(row["espn"]), t) or clean_time(t["time_of_day"]))
        out.append(row)
    return out


def clean_time(value):
    try:
        return iso(value)
    except ValueError:
        return None


def log_time(plays, td):
    """The real time of a touchdown from the site's play log: same quarter, names the scorer, nearest to nflverse's time."""
    rows = [p for p in plays or [] if p[1] == td["qtr"] and re.search("touchdown", p[3] or "", re.I) and labels.surname(td["td_player_name"]) in labels.plain(p[3]) and clean_time(p[0])]
    if not rows:
        return None
    if clean_time(td["time_of_day"]):
        rows.sort(key=lambda p: abs((utc(p[0]) - utc(td["time_of_day"])).total_seconds()))
        return iso(rows[0][0])
    return iso(rows[0][0]) if len(rows) == 1 else None


def goal_line(view, team, games=8):
    """Each player's part of the club's carries and targets in goal-to-go over its last games."""
    ids = view.read("results").filter((pl.col("home_team") == team) | (pl.col("away_team") == team)).sort("kickoff").tail(games)["game_id"]
    o = view.read("opps").filter(pl.col("game_id").is_in(ids.implode()) & (pl.col("team") == team)).group_by("gsis_id").agg((pl.col("carries_goal") + pl.col("targets_goal")).sum().alias("n"))
    total = o["n"].sum()
    return {g: n / total for g, n in o.iter_rows()} if total else {}


def simple_shares(rows):
    """The yardstick for grading: each active player's part of the club's recent carries and targets, with 3% kept for anyone unlisted."""
    out = {}
    for name in ("carries", "targets"):
        n = {r["gsis_id"]: sum(x[name] for x in r["usage"].get("recent", [])) / max(len(r["usage"].get("recent", [])), 1) for r in rows if r["gsis_id"] and r["p_active"] >= 0.5}
        total = sum(n.values())
        out[name] = {k: 0.97 * v / total for k, v in n.items()} if total else {}
    return out


def rule_lines(table):
    """One line per book from the settlement table. Unknown fields are said to be unknown."""
    say = {"void_if": lambda v: f"void if he has {v}" if v == "no snap" else f"void if {v}", "overtime_counts": lambda v: "overtime counts" if v else "overtime does not count"}
    ask = {"enters_after_first_td": "a player whose first snap comes after the touchdown", "returner_credited_to_player": "kick and punt returns"}
    out = {}
    for book, r in table.items():
        known = [f(r[k]["value"]) for k, f in say.items() if (r.get(k) or {}).get("value") is not None]
        unknown = [t for k, t in ask.items() if (r.get(k) or {}).get("value") is None]
        out[r.get("name", book)] = "; ".join(known + ([f"not confirmed: {' and '.join(unknown)}"] if unknown else []))
    return out


def fair(p):
    return market.fair(p) if p >= 5e-4 else None


def compute(st, at, games, sites=None, saved=None):
    """File contents for each game, from one view at `at`. Reads nothing else that can change with time except the arguments.

    sites     the site's schedule by ESPN id, for names and for a spread and total when nflverse has none yet
    saved     price history from odds.py; only prices seen by `at` are used
    """
    at, sites = utc(at), sites or {}
    view = st.view(at)
    visible = view.read("schedule").filter(pl.col("game_id").is_in([g["game_id"] for g in games]))
    lines = {r["game_id"]: (r["spread_line"], r["total_line"]) for r in view.latest("lines", ["game_id"]).iter_rows(named=True)}
    log = json.loads((REPO / "logs" / "nfl.json").read_text(encoding="utf-8"))
    names = dict(view.read("schedule").select("game_id", "espn").iter_rows())
    ready = []
    for g in visible.sort("kickoff", "game_id").iter_rows(named=True):
        if at >= g["kickoff"]:
            raise ValueError(f"{g['game_id']}: {iso(at)} is not before kickoff")
        line, note = lines.get(g["game_id"]), None
        if line is None:
            line, note = site_line(sites.get(g["espn"])), "Spread and total are DraftKings' current numbers from ESPN"
        if line is None or None in line:
            print(f"{g['game_id']} skipped: no spread and total yet")
            continue
        home, away = implied(*line)
        ready.append({**g, "line": line, "line_note": note, "home_total": home, "away_total": away})
    if not ready:
        return []
    model, use, cal = TeamModel().fit(view), Usage(view), calibration()
    meta = json.loads((st.root / "meta.json").read_text()) if (st.root / "meta.json").exists() else {"sources": {}}
    clubs, table, out = {}, market.rules(), []
    for g, p in zip(ready, model.predict(view, ready)):
        shares, expected, named = {}, {}, True
        for s in SIDES:
            team = g[f"{s}_team"]
            shares[s] = use.team(g["game_id"], team)
            mu = use.team_touchdowns(g["game_id"], team, g[f"{s}_total"])
            expected[s] = (mu["rush"], mu["pass"])
            named &= bool(use.roster(g["game_id"], team)[1])
            if team not in clubs:
                clubs[team] = (goal_line(view, team), history(view, team, log, names))
        rows, dst, first = joint.table(p, shares, expected, cal)
        site, flags = sites.get(g["espn"]) or {}, []
        if g["line_note"]:
            flags.append(g["line_note"])
        if not named and g["kickoff"] - at < INACTIVES:
            flags.append("Inactives should be out by now but are not in the data yet")
        doubt = [r["name"] for r in rows if r["gsis_id"] and 0 < r["p_active"] < 0.9 and max(r["rush"], r["pass"]) >= 0.08]
        if doubt:
            flags.append("Not certain to play: " + ", ".join(doubt[:6]))
        head = lambda s: {"abbr": abbr(g[f"{s}_team"]), "name": (site.get(s) or {}).get("name") or abbr(g[f"{s}_team"])}
        season = str(g["season"])
        r4 = lambda v: round(float(v), 5)
        prices = board(saved or {}, g["game_id"], at, g["line"][1], float(sum(r["game_first"] for r in rows if r["gsis_id"] is None)))
        if not prices:
            flags.append("No sportsbook prices are available for this game, so no edge is shown")
        listed = []
        for r in sorted((r for r in rows if r["gsis_id"]), key=lambda r: -r["game_first"]):
            chance = {k: joint.given_active(r[k], r["p_active"]) for k in ("game_first", "team_first", "anytime")}
            if r["p_active"] == 0 and not r["reasons"]:
                continue
            listed.append({"id": r["gsis_id"], "espn": use_espn(st).get(r["gsis_id"]), "name": r["name"], "team": r["side"], "pos": r["pos"], **{k: r4(r[k]) for k in chance}, "fair": {k: fair(v) if r["p_active"] else None for k, v in chance.items()},
                           "books": priced(prices.get(r["gsis_id"]), chance), "snaps": [round(x, 3) for x in r["snaps"]], "p_active": round(r["p_active"], 3), "rush_share": round(r["rush"], 4), "pass_share": round(r["pass"], 4),
                           "goal_line_share": round(clubs[g[f"{r['side']}_team"]][0].get(r["gsis_id"], 0), 3), "recent": [{**x, "opp": abbr(x["opp"])} for x in r["usage"].get("recent", [])], "reasons": r["reasons"]})
        rest = {s: next(r for r in rows if r["gsis_id"] is None and r["side"] == s) for s in SIDES}
        q = p["game"]
        yard = model.baseline.predict(baseline_x(np.array([g["home_total"]]), np.array([g["away_total"]])))[0]
        for i, s in enumerate(SIDES):
            simple = simple_shares(shares[s])
            for r in listed:
                if r["team"] == s:
                    r["base"] = r4(yard[2 * i] * simple["carries"].get(r["id"], 0) + yard[2 * i + 1] * simple["targets"].get(r["id"], 0))
        out.append({
            "meta": {"game_id": g["game_id"], "espn": g["espn"], "week": g["week"], "season": g["season"], "kickoff": iso(g["kickoff"]), "as_of": iso(at), "seed": SEED, "source": "drive model", "inactives_known": named, "home": head("home"), "away": head("away"),
                     "spread": g["line"][0], "total": g["line"][1], "versions": {"store": meta.get("built"), **{k.removesuffix(".parquet"): v for k, v in sorted(meta["sources"].items()) if season in k or k.startswith(("games", "players"))}}, "calibration": {k: cal.get(k, 1.0) for k in ("power", "later")},
                     "rules": rule_lines(table), "flags": flags},
            "team": {"home_offense": r4(q[0] + q[1]), "away_offense": r4(q[2] + q[3]), "home_dst": r4(q[4]), "away_dst": r4(q[5]), "none": r4(q[6]), "split": {"home": {"rush": r4(q[0]), "pass": r4(q[1])}, "away": {"rush": r4(q[2]), "pass": r4(q[3])}},
                     "receives": {"home": r4(p["receives"]), "away": r4(1 - p["receives"])}, "opening_td": {s: r4(p["opening"][s]) for s in SIDES}, "drives": [{"n": d["n"], "p": r4(d["p"])} for d in p["drives"]], "q1": r4(p["q1"]), "first_for_team": {s: r4(1 - first[s][3]) for s in SIDES}},
            "players": listed,
            "other": {s: {"game_first": r4(rest[s]["game_first"]), "team_first": r4(rest[s]["team_first"]), "dst": r4(dst[s])} for s in SIDES},
            "baseline": [r4(v) for v in yard],
            "history": {s: clubs[g[f"{s}_team"]][1] for s in SIDES}})
    return out


def board(saved, gid, at, total, unlisted):
    """Prices and no-vig chances by player and book, as the board stood at `at`: {gsis_id: {book: {kind: {...}}}}. Empty without prices."""
    out = {}
    for kind, name in (("first", "game_first"), ("anytime", "anytime")):
        for book, b in odds.latest(saved, gid, at, kind).items():
            clean = market.devig_first(b["prices"], unlisted=unlisted) if kind == "first" else market.devig_anytime(b["prices"], market.expected_scorers(total))
            for who, price in b["prices"].items():
                p = clean["p"].get(who)
                out.setdefault(who, {}).setdefault(book, {})[name] = {"price": price, "novig": None if p is None else round(p, 5), "at": b["at"], **({"novig_assumed": True} if clean["assumed"] is True else {})}
    return out


def priced(books, chance):
    """Adds the model's edge and expected value to each book's price."""
    out = {}
    for book, kinds in (books or {}).items():
        out[book] = {k: {**v, "edge": None if v["novig"] is None else round(chance[k] - v["novig"], 4), "ev": round(chance[k] * market.decimal(v["price"]) - 1, 4)} for k, v in kinds.items()}
    return out


_espn = {}


def use_espn(st):
    if not _espn:
        from sim.ingest import nflverse
        if nflverse.path("players").exists():
            _espn.update(nflverse.read("players").drop_nulls(["espn_id", "gsis_id"]).select("gsis_id", pl.col("espn_id").cast(pl.String)).iter_rows())
    return _espn


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    if path.name != "index.json" and len(text.encode()) >= LIMIT:
        raise ValueError(f"{path.name} is {len(text.encode()):,} bytes; the limit is {LIMIT:,}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write(files, now, out=OUT):
    """Writes each game that has not kicked off, then the index."""
    done = []
    for f in files:
        m = f["meta"]
        if now >= utc(m["kickoff"]):
            print(f"{m['game_id']} has kicked off, left alone")
            continue
        write_json(out / f"{m['season']}-wk{m['week']:02d}" / f"{m['game_id']}.json", f)
        done.append(m["game_id"])
    write_index(now, out)
    return done


def write_index(now, out=OUT):
    weeks, ahead = [], []
    for d in sorted(out.glob("20*-wk*")):
        season, week = int(d.name[:4]), int(d.name[7:])
        kick = {f.stem: utc(json.loads(f.read_text(encoding="utf-8"))["meta"]["kickoff"]) for f in d.glob("*.json")}
        if not kick:
            continue
        weeks.append({"season": season, "week": week, "dir": d.name, "games": sorted(kick, key=lambda g: (kick[g], g))})
        # A game counts as current until it is over, about four hours after kickoff.
        if max(kick.values()) + timedelta(hours=4) > now:
            ahead.append(d.name)
    if weeks:
        latest = weeks[-1]["season"]
        write_json(out / "index.json", {"updated": iso(now), "season": latest, "weeks": weeks, "current": ahead[0] if ahead else weeks[-1]["dir"]})


def saved_prices(games):
    """Every price saved for these games' weeks, by game."""
    out = {}
    for season, week in {(g["season"], g["week"]) for g in games}:
        out.update(odds.read(odds.path(season, week)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--at")
    ap.add_argument("--week", type=int)
    ap.add_argument("--games", nargs="*")
    ap.add_argument("--within", type=float, help="only games kicking off within this many hours")
    a = ap.parse_args()
    now = datetime.now(UTC).replace(microsecond=0)
    at = min(utc(a.at), now) if a.at else now
    st, sites = store.load(), site_games()
    games = [g for g in upcoming(st, at, a.within / 24 if a.within else DAYS) if (not a.week or g["week"] == a.week) and (not a.games or g["game_id"] in a.games)]
    games = [g for g in games if (sites.get(g["espn"]) or {}).get("statusText") != "TBD"]
    st, live = with_live_inactives(st, games, sites, at) if not a.at else (st, set())
    files = compute(st, at, games, sites, saved=saved_prices(games))
    done = write(files, now)
    print(f"{len(done)} of {len(games)} games written as of {iso(at)}")


if __name__ == "__main__":
    main()
