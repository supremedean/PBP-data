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

from . import blend, joint, labels, market, odds, simlink, store
from .players_backtest import Simple
from .team import TeamModel, baseline_x, implied

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "firsttd"
CALIBRATION = Path(__file__).with_name("params") / "calibration.json"
SEED = 20260101                 # the drive model and the shares are exact, so nothing is drawn; kept for the simulator's results
DAYS, LIMIT = 8, 100_000
ESPN = {"LA": "LAR", "WAS": "WSH"}
INACTIVES = timedelta(minutes=90)
KEEP = timedelta(hours=12)      # a file with nothing new is still rewritten after this long, so its time shows it was checked
CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{0}/competitions/{0}/competitors/{1}/roster"
INJURIES = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries"
SIDES = ("home", "away")
CHANCES = ("game_first", "team_first", "anytime")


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
    """ESPN ids of the inactive players in a game roster, or an empty set when it does not hold a believable list.

    ESPN marks them valid = false with didNotPlay = true. Entries with valid = false alone are practice squad and reserve players.
    """
    entries = roster.get("entries") or []
    out = {str(e["playerId"]) for e in entries if e.get("valid") is False and e.get("didNotPlay") is True}
    return out if len(entries) >= 45 and 3 <= len(out) <= 12 else set()


def posted_inactives(feed, club, kickoff, now):
    """ESPN ids of a club's players who are out, once its inactive list has reached ESPN's injury feed. An empty set until then.

    The feed names each one within minutes of the list coming out, 90 minutes before kickoff. Two or more players newly marked
    out since then mean the list is in, and five minutes give the rest of it time to arrive.
    """
    rows = [i for t in feed.get("injuries") or [] if str(t.get("id")) == str(club) for i in t.get("injuries") or [] if i.get("status") == "Out"]
    fresh = sorted(utc(i["date"]) for i in rows if i.get("date") and kickoff - INACTIVES <= utc(i["date"]) <= now)
    if len(fresh) < 2 or now - fresh[0] < timedelta(minutes=5):
        return set()
    found = [re.search(r"/id/(\d+)", json.dumps((i.get("athlete") or {}).get("links") or [])) for i in rows]
    return {m[1] for m in found if m}


def with_live_inactives(st, games, sites, now, fetch=lambda u: json.loads(get(u, tries=2, timeout=20)[0])):
    """nflverse posts inactives after the game, so from 90 minutes before kickoff they are read from ESPN. Returns (store, games with a list)."""
    soon = [g for g in games if g["kickoff"] - INACTIVES <= now < g["kickoff"] and g["espn"] in sites]
    if not soon:
        return st, set()
    from sim.ingest import nflverse
    ids = dict(nflverse.read("players").drop_nulls(["espn_id", "gsis_id"]).select(pl.col("espn_id").cast(pl.String), "gsis_id").iter_rows())
    try:
        feed = fetch(INJURIES)
    except Exception as err:
        feed = {}
        print(f"injury feed skipped: {err}")
    rosters, new, done = st.table("rosters"), [], set()
    for g in soon:
        lists = {}
        for s in SIDES:
            club = sites[g["espn"]][s]["id"]
            found = posted_inactives(feed, club, g["kickoff"], now)
            if not found:
                try:
                    found = parse_inactives(fetch(CORE.format(g["espn"], club)))
                except Exception as err:
                    print(f"{g['game_id']}: no inactive list for {g[f'{s}_team']} yet ({err})")
            lists[s] = {ids.get(e) for e in found} - {None}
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


def simple_shares(simple, use, g, team):
    """The backtest's simple rule for one club, used as the yardstick for grading: {gsis_id: (rush share, pass share)}."""
    raw = use.raw(g["game_id"], team)
    out = simple.shares({"game_id": g["game_id"], "season": g["season"], "team": team, "raw": raw})
    both = [(out[(k, "td")] + out[(k, "volume")]) / 2 for k in ("rush", "pass")]
    return {who: (both[0][i], both[1][i]) for i, who in enumerate(raw["ids"])}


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


def monte_carlo(p, rows):
    """How far the simulator's numbers can be off from sampling alone, one standard error each."""
    top = max((r["game_first"] for r in rows if r["gsis_id"]), default=0)
    return {"sims": p["sims"], "as_of": p["as_of"], "error": [round(e, 5) for e in p["error"]], "top_player_error": round(simlink.standard_error(top, p["sims"]), 5)}


def fair(p):
    return market.fair(p) if p >= 5e-4 else None


def both_models(p, shares, expected, cal, sim, lead):
    """One game from the drive model, and from the simulator when it has a file. Returns (prediction, rows, dst, first, flags).

    With lead the simulator's numbers are the ones shown, unless they break a rule on sums or order. Either way the two are compared.
    """
    drive = (p, *joint.table(p, shares, expected, cal))
    if sim is None:
        return (*drive, [])
    try:
        rows, dst, first = joint.table(sim, shares, expected, cal)
        if sim.get("players"):
            for r in rows:
                r["game_first"], r["team_first"], r["anytime"] = map(float, sim["players"].get(r["gsis_id"], (0, 0, 0)) if r["gsis_id"] else sim["other"][r["side"]])
            dst = {s: float(sim["dst"][s]) for s in SIDES}
            joint.check(*(np.array([r[k] for r in rows]) for k in CHANCES), list(dst.values()), sim["game"][6])
    except (ValueError, KeyError, TypeError) as err:
        return (*drive, [f"The simulator's numbers for this game were left out: {err}"])
    named = lambda rs: {r["gsis_id"]: tuple(r[k] for k in CHANCES) for r in rs if r["gsis_id"]}
    names, notes = {r["gsis_id"]: r["name"] for r in rows if r["gsis_id"]}, simlink.reconcile(p, sim, named(drive[1]), named(rows))
    notes = [f"Models disagree. {re.sub(r'^[0-9]{2}-[0-9]{7}', lambda m: names.get(m[0], m[0]), x)}" for x in notes]
    if len(notes) > 6:
        notes = notes[:5] + [f"Models disagree on {len(notes) - 5} more numbers"]
    return (*((sim, rows, dst, first) if lead else drive), notes)


def compute(st, at, games, sites=None, saved=None, sims=None, lead=False):
    """File contents for each game, from one view at `at`. Reads nothing else that can change with time except the arguments.

    sites     the site's schedule by ESPN id, for names and for a spread and total when nflverse has none yet
    saved     price history from odds.py; only prices seen by `at` are used
    sims      the simulator's published files by game; `lead` puts them in charge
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
    model, use, cal, simple, mix = TeamModel().fit(view), Usage(view), calibration(), Simple(view.read), blend.settings()
    meta = json.loads((st.root / "meta.json").read_text()) if (st.root / "meta.json").exists() else {"sources": {}}
    clubs, table, out = {}, market.rules(), []
    squads = set(view.read("rosters").select("season", "team").unique().iter_rows())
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
        sim = (sims or {}).get(g["game_id"])
        if sim and (utc(sim["as_of"]) > at or (named and not sim["inactives_known"])):
            sim = None                                                   # made without news this run has
        p, rows, dst, first, flags = both_models(p, shares, expected, cal, sim, lead)
        mixed = with_market(rows, dst, p, first, [g[f"{s}_team"] for s in SIDES], {b: x["prices"] for b, x in odds.latest(saved or {}, g["game_id"], at).items()}, mix)
        q, dst, first_for = mixed["game"], mixed["dst"], mixed["first_for_team"]
        flags += mixed["flags"]
        site, led = sites.get(g["espn"]) or {}, p.get("source") == "simulator"
        if g["line_note"]:
            flags.append(g["line_note"])
        old = [abbr(g[f"{s}_team"]) for s in SIDES if (g["season"], g[f"{s}_team"]) not in squads]
        if old:
            flags.append(f"This season's roster is not out yet for {' and '.join(old)}, so last season's is used")
        if not named and g["kickoff"] - at < INACTIVES:
            flags.append("Inactives should be out by now but are not in the data yet")
        doubt = [r["name"] for r in rows if r["gsis_id"] and 0 < r["p_active"] < 0.9 and any(x.startswith("listed") for x in r["reasons"]) and max(r["rush"], r["pass"]) >= 0.08]
        if doubt:
            flags.append("Not certain to play: " + ", ".join(doubt[:6]))
        head = lambda s: {"abbr": abbr(g[f"{s}_team"]), "name": (site.get(s) or {}).get("name") or abbr(g[f"{s}_team"])}
        season = str(g["season"])
        r4 = lambda v: round(float(v), 5)
        prices = board(saved or {}, g["game_id"], at, g["line"][1], {r["gsis_id"]: float(r["model_first"]) for r in rows if r["gsis_id"]}, float(sum(r["model_first"] for r in rows if r["gsis_id"] is None)),
                       {g[f"{s}_team"]: float(mixed["model_dst"][s]) for s in SIDES}, float(p["game"][6]), float(sum(r["anytime"] for r in rows if r["gsis_id"] is None)))
        if not prices:
            flags.append("No sportsbook prices are available for this game, so these are the model's numbers alone")
        listed = []
        for r in sorted((r for r in rows if r["gsis_id"]), key=lambda r: -r["game_first"]):
            chance = {k: joint.given_active(r[k], r["p_active"]) for k in CHANCES}
            if r["p_active"] == 0 and not r["reasons"]:
                continue
            listed.append({"id": r["gsis_id"], "espn": use_espn(st).get(r["gsis_id"]), "name": r["name"], "team": r["side"], "pos": r["pos"], **{k: r4(r[k]) for k in chance}, "model_first": r4(r["model_first"]), "fair": {k: fair(v) if r["p_active"] else None for k, v in chance.items()},
                           "books": priced(prices.get(r["gsis_id"]), r, mix["edges_shown"]), "snaps": [round(x, 3) for x in r["snaps"]], "p_active": round(r["p_active"], 3), "rush_share": round(r["rush"], 4), "pass_share": round(r["pass"], 4),
                           "goal_line_share": round(clubs[g[f"{r['side']}_team"]][0].get(r["gsis_id"], 0), 3), "recent": [{**x, "opp": abbr(x["opp"])} for x in r["usage"].get("recent", [])], "reasons": r["reasons"]})
        rest = {s: next(r for r in rows if r["gsis_id"] is None and r["side"] == s) for s in SIDES}
        yard = model.baseline.predict(baseline_x(np.array([g["home_total"]]), np.array([g["away_total"]])))[0]
        for i, s in enumerate(SIDES):
            yardstick = simple_shares(simple, use, g, g[f"{s}_team"])
            for r in listed:
                if r["team"] == s:
                    r["base"] = r4(np.dot(yard[2 * i:2 * i + 2], yardstick.get(r["id"], (0, 0))))
        out.append({
            "meta": {"game_id": g["game_id"], "espn": g["espn"], "week": g["week"], "season": g["season"], "kickoff": iso(g["kickoff"]), "as_of": iso(at), "seed": SEED, "source": "simulator" if led else "drive model", "monte_carlo": monte_carlo(p, rows) if led else None, "inactives_known": named, "home": head("home"), "away": head("away"),
                     "spread": g["line"][0], "total": g["line"][1], "versions": {"store": meta.get("built"), **{k.removesuffix(".parquet"): v for k, v in sorted(meta["sources"].items()) if season in k or k.startswith(("games", "players"))}}, "calibration": {"power": cal.get("power", 1.0), "tilt": cal.get("tilt", [0.0, 1.0])},
                     "market": {"books": mixed["books"], "model_weight": mix["model_weight"] if mixed["books"] else 1.0}, "edges_shown": mix["edges_shown"],
                     "rules": rule_lines(table), "flags": flags},
            "team": {"home_offense": r4(q[0] + q[1]), "away_offense": r4(q[2] + q[3]), "home_dst": r4(q[4]), "away_dst": r4(q[5]), "none": r4(q[6]), "split": {"home": {"rush": r4(q[0]), "pass": r4(q[1])}, "away": {"rush": r4(q[2]), "pass": r4(q[3])}},
                     "receives": {"home": r4(p["receives"]), "away": r4(1 - p["receives"])}, "opening_td": {s: r4(p["opening"][s]) for s in SIDES}, "drives": [{"n": d["n"], "p": r4(d["p"])} for d in p["drives"][:6]], "q1": r4(p["q1"]), "first_for_team": {s: r4(first_for[s]) for s in SIDES}},
            "players": listed,
            "other": {s: {"game_first": r4(rest[s]["game_first"]), "team_first": r4(rest[s]["team_first"]), "dst": r4(dst[s])} for s in SIDES},
            "baseline": [r4(v) for v in yard],
            "history": {s: clubs[g[f"{s}_team"]][1] for s in SIDES}})
    return out


def board(saved, gid, at, total, chances, other=0.0, dst=None, none=0.0, other_any=0.0):
    """Prices and no-vig chances by player and book, as the board stood at `at`: {gsis_id: {book: {kind: {...}}}}. Empty without prices.

    chances, other, dst, none  the model's first-touchdown numbers, used only for what a book leaves out (market.unpriced)
    other_any                  the model's expected scorers it does not list
    """
    out = {}
    for kind, name in (("first", "game_first"), ("anytime", "anytime")):
        for book, b in odds.latest(saved, gid, at, kind).items():
            if kind == "first":
                clean = market.devig_first(b["prices"], **market.unpriced(b["prices"], chances, other, dst or {}, none))
            else:
                clean = market.devig_anytime(b["prices"], market.expected_scorers(total) - other_any)
            for who, price in b["prices"].items():
                p = clean["p"].get(who)
                out.setdefault(who, {}).setdefault(book, {})[name] = {"price": price, "novig": None if p is None else round(p, 5), "at": b["at"], **({"novig_assumed": True} if clean["assumed"] is True else {})}
    return out


def with_market(rows, dst, p, first, clubs, boards, mix):
    """Moves one game's numbers to the sportsbooks' prices where there is a usable board. Changes the rows in place.

    Each row keeps the model's own number in model_first. Timing (drives, first quarter, opening kickoff) always stays the model's.
    """
    q = [float(x) for x in p["game"]]
    out = {"game": q, "dst": dst, "model_dst": dst, "first_for_team": {s: 1 - first[s][3] for s in SIDES}, "books": [], "flags": []}
    for r in rows:
        r["model_first"] = r["game_first"]
    if not boards:
        return out
    side = np.array([SIDES.index(r["side"]) for r in rows])
    b = blend.blend([r["gsis_id"] for r in rows], side, *([r[k] for r in rows] for k in CHANCES), [dst[s] for s in SIDES], q[6], clubs, [r["p_active"] if r["gsis_id"] else 1.0 for r in rows], boards, mix["model_weight"])
    out["flags"] = [f"{book}'s prices were not used: {why}" for book, why in b["refused"].items()]
    if b["game"] is None:
        return out
    game, club, club_old = np.zeros(7), b["club"], b["club_old"]
    for r, new, t, a, s in zip(rows, b["game"], b["team"], b["any"], side):
        # A player's first touchdown is a rush, a catch or a return in the proportions the model gives him.
        parts = np.array([q[2 * s] * r["rush"], q[2 * s + 1] * r["pass"], q[4 + s] * (r.get("return") or 0 if r["gsis_id"] else 0)])
        parts = parts / parts.sum() if parts.sum() > 0 else np.array([.5, .5, 0])
        game[[2 * s, 2 * s + 1, 4 + s]] += new * parts
        r.update(game_first=float(new), team_first=float(t), anytime=float(a))
    game[4:6] += b["dst"]
    game[6] = b["none"]
    dst = {s: float(b["dst"][i]) for i, s in enumerate(SIDES)}
    joint.check(b["game"], b["team"], b["any"], b["dst"], b["none"])
    scores = {s: club[i] + (out["first_for_team"][s] - club_old[i]) * (1 - club[i]) / (1 - club_old[i]) for i, s in enumerate(SIDES)}
    return {**out, "game": game.tolist(), "dst": dst, "first_for_team": scores, "books": b["books"]}


def priced(books, r, edges=True):
    """Adds the model's edge and expected value to each book's price, unless edges are switched off. A bet on a player who sits out is refunded."""
    out = {}
    for book, kinds in (books or {}).items():
        out[book] = {}
        for k, v in kinds.items():
            void = 1 - r["p_active"]
            settled = market.settle_first(book, r["game_first"], p_void=void) if k == "game_first" else {"win": r["anytime"], "void": void}
            out[book][k] = {**v, **market.quote(v["price"], settled, v["novig"], v["at"])}
            if not edges:
                out[book][k] = {x: y for x, y in out[book][k].items() if x not in ("edge", "ev")}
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


def news(f):
    """What a reader would notice. Two files with the same news differ only in when they were made and from which downloads."""
    return {**f, "meta": {k: v for k, v in f["meta"].items() if k not in ("as_of", "versions")}}


def same(path, f, now):
    """True when the saved file already says all this and is recent enough that the page does not call it old."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        return now - utc(old["meta"]["as_of"]) < KEEP and news(old) == news(json.loads(json.dumps(f)))
    except (OSError, ValueError, KeyError):
        return False


def write(files, now, out=OUT):
    """Writes each game that has not kicked off, then the index. A game with nothing new keeps its file, so it adds nothing to the repository."""
    done, kept = [], 0
    for f in files:
        m = f["meta"]
        if now >= utc(m["kickoff"]):
            print(f"{m['game_id']} has kicked off, left alone")
            continue
        path = out / f"{m['season']}-wk{m['week']:02d}" / f"{m['game_id']}.json"
        if same(path, f, now):
            kept += 1
            continue
        write_json(path, f)
        done.append(m["game_id"])
    if kept:
        print(f"{kept} unchanged, left alone")
    write_index(now, out, touch=bool(done))
    return done


def write_index(now, out=OUT, touch=True):
    """The list of weeks. Without `touch` it is written only if the list itself changed."""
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
        new, path = {"season": latest, "weeks": weeks, "current": ahead[0] if ahead else weeks[-1]["dir"]}, out / "index.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if touch or any(old.get(k) != v for k, v in new.items()):
            write_json(path, {"updated": iso(now), **new})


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
    sims = {g["game_id"]: d for g in games if (d := simlink.published(g, at))}
    files = compute(st, at, games, sites, saved=saved_prices(games), sims=sims, lead=simlink.ready())
    done = write(files, now)
    print(f"{len(done)} of {len(games)} games written as of {iso(at)}")


if __name__ == "__main__":
    main()
