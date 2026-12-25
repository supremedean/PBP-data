"""Inputs that exist only for games not played yet. Backtests never use this file.

Three things differ from a finished week in the nflverse files:
    rosters     the weekly file has no rows for a week until that week starts, so the newest roster is carried forward
    inactives   nflverse adds them after the game; ESPN lists who is out and who starts at quarterback before it
    quarterback until that list is out, the starter is the only quarterback DraftKings has passing lines for. The roster
                file can still have him on the practice squad or behind someone else
"""
import json
from concurrent.futures import ThreadPoolExecutor

import polars as pl

from ..snapshot import CORE, get
from ..timeutil import iso
from .ids import team as nflverse_team
from .store import AS_OF

FIELD = (40, 56)   # players dressed for a team; a list outside this is not finished
LEAST_OUT = 3


def carry_rosters(store, now):
    """Gives each coming game without a roster its teams' newest one. Returns how many teams were filled in."""
    rosters = store.table("rosters")
    soon = store.table("schedule").filter((pl.col("kickoff") > now) & (pl.col("as_of") <= now))
    sides = pl.concat([soon.select("game_id", "season", "week", "kickoff", pl.col(s).alias("team")) for s in ("home_team", "away_team")])
    missing = sides.join(rosters.select("game_id", "team").unique(), on=["game_id", "team"], how="anti")
    known = rosters.join(store.table("schedule").select("game_id", "kickoff"), on="game_id")
    last = known.filter(pl.col("kickoff") == pl.col("kickoff").max().over("team")).sort("as_of").unique(["team", "gsis_id"], keep="last", maintain_order=True)
    # Sitting out one game says nothing about the next. Injured reserve and the practice squad carry over.
    new = missing.drop("kickoff").join(last.drop("game_id", "season", "week", "kickoff", "as_of"), on="team").with_columns(pl.col("status").replace("INA", "ACT"), pl.lit(now).cast(AS_OF).alias("as_of"))
    if len(new):
        store.put("rosters", pl.concat([rosters, new.select(rosters.columns)]))
    return missing.height


def read_sheet(espn):
    """{"home": {"out": [ESPN ids], "in": [...], "qb": id or None}, "away": ...}, or None while either team's list is not out."""
    event = json.loads(get(f"{CORE}{espn}/competitions/{espn}"))
    return {c["homeAway"]: json.loads(get(f"{CORE}{espn}/competitions/{espn}/competitors/{c['id']}/roster"))["entries"] for c in event["competitors"]}


def parse_sheet(sides):
    out = {}
    for side, entries in sides.items():
        gone = [str(e["playerId"]) for e in entries if e.get("didNotPlay")]
        dressed = [e for e in entries if not e.get("didNotPlay")]
        if len(gone) < LEAST_OUT or not FIELD[0] <= len(dressed) <= FIELD[1]:
            return None
        qbs = [str(e["playerId"]) for e in dressed if e.get("starter") and (e.get("position") or {}).get("$ref", "").split("?")[0].endswith("/positions/8")]
        out[side] = {"out": gone, "in": [str(e["playerId"]) for e in dressed], "qb": qbs[0] if len(qbs) == 1 else None}
    return out if set(out) == {"home", "away"} else None


def sheets(espn_ids):
    def one(espn):
        try:
            return espn, parse_sheet(read_sheet(espn))
        except Exception as err:
            print(f"inactives {espn}: not available ({err})")
            return espn, None
    with ThreadPoolExecutor(4) as ex:
        return {k: v for k, v in ex.map(one, espn_ids) if v}


def add_sheets(store, found, espn_to_gsis, now):
    """Puts inactives and starting quarterbacks into the store as seen now. Returns {game_id: {"at", "home": [names], "away": [names]}}."""
    schedule, rosters, gameday = store.table("schedule"), store.table("rosters"), store.table("gameday")
    out, changed, starters = {}, [], []
    for espn, sheet in found.items():
        g = schedule.filter((pl.col("espn") == espn) & (pl.col("kickoff") > now))
        if not len(g):
            continue
        g, note = g.row(0, named=True), {"at": iso(now)}
        row = {"game_id": g["game_id"], "roof": None, "as_of": now}
        for side in ("home", "away"):
            ids = lambda k: [espn_to_gsis[x] for x in sheet[side][k] if x in espn_to_gsis]
            mine = rosters.filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == g[f"{side}_team"])).sort("as_of").unique("gsis_id", keep="last", maintain_order=True)
            gone, dressed = mine.filter(pl.col("gsis_id").is_in(ids("out"))), mine.filter(pl.col("gsis_id").is_in(ids("in")))
            # Dressed players include practice squad call-ups, whom the roster file still lists as practice squad.
            changed += [gone.with_columns(pl.lit("INA").alias("status")), dressed.with_columns(pl.lit("ACT").alias("status"))]
            row[f"{side}_qb_id"], note[side] = espn_to_gsis.get(sheet[side]["qb"]), sorted(gone["full_name"].to_list())
        starters.append(row)
        out[g["game_id"]] = note
    if out:
        store.put("rosters", pl.concat([rosters, *[c.with_columns(pl.lit(now).cast(AS_OF).alias("as_of")).select(rosters.columns) for c in changed]]))
        known = [r for r in starters if r["home_qb_id"] and r["away_qb_id"]]
        if known:
            store.put("gameday", pl.concat([gameday, pl.DataFrame(known, schema=gameday.schema)]))
    return out


def listed_passers(saved, espn_ids):
    """{espn: {ESPN team: (ESPN id, name)}} where DraftKings lists exactly one passer for a team. `saved` is data/props.json."""
    out = {}
    for espn in espn_ids:
        found = {}
        for x in saved.get("games", {}).get(espn, {}).get("lines", []):
            if x["stat"] == "PASSY":
                found.setdefault(x["team"], set()).add((str(x["id"]), x["name"]))
        if one := {team: next(iter(who)) for team, who in found.items() if len(who) == 1}:
            out[espn] = one
    return out


def add_passers(store, listed, espn_to_gsis, now):
    """Makes each listed passer his team's starter from now on, unless he is ruled out. Call it only for games whose inactive
    list is not out. Returns {game_id: [names we could not place]}: such a game would be simulated with the wrong quarterback."""
    schedule, rosters, injuries = store.table("schedule"), store.table("rosters"), store.table("injuries")
    changed, starters, lost = [], [], {}
    for espn, teams in listed.items():
        g = schedule.filter((pl.col("espn") == espn) & (pl.col("kickoff") > now))
        if not len(g):
            continue
        g = g.row(0, named=True)
        row = {"game_id": g["game_id"], "home_qb_id": None, "away_qb_id": None, "roof": None, "as_of": now}
        out = injuries.filter((pl.col("game_id") == g["game_id"]) & (pl.col("as_of") <= now)).sort("as_of").unique("gsis_id", keep="last").filter(pl.col("report_status").is_in(["Out", "Doubtful"]))["gsis_id"].to_list()
        for team, (player, name) in teams.items():
            side = next((s for s in ("home", "away") if g[f"{s}_team"] == nflverse_team(team)), None)
            who = espn_to_gsis.get(player)
            if who in out:
                continue
            mine = rosters.filter((pl.col("game_id") == g["game_id"]) & (pl.col("team") == nflverse_team(team)) & (pl.col("gsis_id") == who)).sort("as_of").tail(1) if side and who else rosters.clear()
            if not len(mine):
                lost.setdefault(g["game_id"], []).append(name)
                continue
            if mine["status"][0] != "ACT":
                changed.append(mine.with_columns(pl.lit("ACT").alias("status"), pl.lit(now).cast(AS_OF).alias("as_of")))
            row[f"{side}_qb_id"] = who
        if row["home_qb_id"] or row["away_qb_id"]:
            starters.append(row)
    if changed:
        store.put("rosters", pl.concat([rosters, *changed]))
    if starters:
        store.put("gameday", pl.concat([store.table("gameday"), pl.DataFrame(starters, schema=store.table("gameday").schema)]))
    return lost
