"""Inputs that exist only for games not played yet. Backtests never use this file.

Five things differ from a finished week in the nflverse files:
    rosters     the weekly file has no rows for a week until that week starts, so the newest roster is carried forward
    inactives   nflverse adds them after the game; ESPN lists who is out and who starts at quarterback before it. Until
                kickoff that list is last week's with today's names added, so ESPN's injury page and DraftKings overrule it
    quarterback until that list is out, the starter is the only quarterback DraftKings has passing lines for. The roster
                file can still have him on the practice squad or behind someone else
    injuries    nflverse's file can miss a day's report until the next morning; ESPN's feed has a time on every entry
    weather     when the free service doesn't answer, the forecast in the game's last published file is used again, with its own time
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import polars as pl

from ..snapshot import CORE, espn_injuries, get
from ..timeutil import EASTERN, final_injury_report, iso, utc
from .ids import team as nflverse_team
from .weather import OUT as SKY
from .store import AS_OF

def keep_forecasts(store, folder, now):
    """Gives each coming game without a fresh forecast the one it was last published with. Returns the games helped."""
    weather, rows = store.table("weather"), []
    soon = store.table("schedule").filter((pl.col("kickoff") > now) & (pl.col("as_of") <= now)).join(weather.filter(pl.col("kind") == "live"), on="game_id", how="anti")
    for g in soon.iter_rows(named=True):
        file = folder / f"{g['season']}-wk{g['week']:02d}" / f"{g['game_id']}.json"
        if not file.exists():
            continue
        meta = json.loads(file.read_text(encoding="utf-8"))["meta"]
        sky = meta.get("weather")
        # A forecast for another kickoff time is about other hours.
        if sky and utc(meta["kickoff"]) == g["kickoff"] and utc(sky["at"]) <= now:
            rows.append({"game_id": g["game_id"], "kind": "live", "as_of": utc(sky["at"]), **{k: sky[k] for k in SKY}})
    if rows:
        store.put("weather", pl.concat([weather, pl.DataFrame(rows, schema=weather.schema)]))
    return [r["game_id"] for r in rows]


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


SURE = timedelta(minutes=40)       # this close to kickoff the list is today's, so a leftover on the injury page doesn't hold it up


def current(found, news, kickoffs, now):
    """The lists without last week's. ESPN shows last week's list until it has today's, so one that has a ruled out player as dressed isn't out yet:
    the injury reports count for that game, and the run at the next planned time looks again. `kickoffs` is {ESPN game id: kickoff}.

    On 2026-12-27 a run at 2:55 pm had Mike Evans and Deebo Samuel playing at Kansas City, two days after both were ruled out. ESPN had the list at 2:56."""
    out = {p for p, (status, *_) in (news or {}).items() if status == "Out"}
    old = {espn for espn, sheet in found.items() if kickoffs[espn] - now > SURE and any(out & set(s["in"]) for s in sheet.values())}
    if old:
        print(f"last week's inactive list still shown for {sorted(old)}, not used")
    return {espn: sheet for espn, sheet in found.items() if espn not in old}


def confirmed(found, news):
    """The lists with only the players ESPN's injury page also has as out. Returns (lists, how many names were dropped).

    On 2026-12-25 the lists of three games had 55 names. Eleven of those players took the field, and the injury page had none of the eleven as out.
    A name that is dropped is not called in either: he keeps the status he had.

    A player the page has as out is not dressed and does not start, whatever the list says. On 2026-12-27, 90 minutes before kickoff, the lists
    were still last week's: they had two ruled out Falcons as dressed, and last week's quarterbacks as starters for three teams. Without the injury page (`news` is None) the lists are used as they are.
    """
    if news is None:
        return found, 0
    out = {p for p, (status, *_) in news.items() if NEWS.get(status) in ("Out", "Doubtful")}
    kept = {espn: {side: {"out": [p for p in s["out"] if p in out], "in": [p for p in s["in"] if p not in out], "qb": None if s["qb"] in out else s["qb"]}
                   for side, s in sheet.items()} for espn, sheet in found.items()}
    count = lambda lists: sum(len(s["out"]) for sheet in lists.values() for s in sheet.values())
    return kept, count(found) - count(kept)


def with_passers(found, listed, homes, news):
    """The lists with DraftKings' one listed passer as each team's starter, unless the injury page has him out. ESPN names last week's starter
    until kickoff. `listed` is from listed_passers, `homes` is {ESPN game id: (home team, away team)} in nflverse's names."""
    out = {p for p, (status, *_) in (news or {}).items() if NEWS.get(status) in ("Out", "Doubtful")}
    new = {}
    for espn, sheet in found.items():
        new[espn] = dict(sheet)
        for team, (player, _) in listed.get(espn, {}).items():
            side = dict(zip(homes.get(espn, ()), ("home", "away"))).get(nflverse_team(team))
            if side and player not in out:
                s = sheet[side]
                new[espn][side] = {"out": [p for p in s["out"] if p != player], "in": [p for p in s["in"] if p != player] + [player], "qb": player}
    return new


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
        known = [r for r in starters if r["home_qb_id"] or r["away_qb_id"]]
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


NEWS = {"Out": "Out", "Doubtful": "Doubtful", "Injured Reserve": "Out", "Questionable": "Questionable"}
SETTLED = timedelta(hours=12)      # entries from a game and the hours after it are about that game
FILE_LAG = timedelta(hours=16)     # by then nflverse's file has the final report; it was up to 11 hours behind on 2026-12-25
OVERRULED = timedelta(hours=24)    # nflverse needs to be this much newer to overrule ESPN, because it is late itself


def read_news(folder):
    """ESPN's newest entry for each player, from the changes sim.snapshot saved: {ESPN id: (status, injury, source time, expected return or None)}."""
    out = {}
    for f in sorted(folder.glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            _, source, player, _, status, _, injury, at, *back = json.loads(line)
            if source == "espn" and at:
                out[player] = (status, injury, utc(at), back[0] if back else None)
    return out


def fresh_news():
    """ESPN's injury page as it is now, in the form of read_news, or None if it can't be read. The saved copy can be an hour old, and most
    inactives are added to the page in the quarter of an hour after the teams name them."""
    try:
        rows = [(player, (status, injury, utc(at), back)) for _, player, _, status, _, injury, at, back in espn_injuries() if at]
    except Exception as err:
        print(f"ESPN's injury page not available ({err})")
        return None
    return dict(rows) or None


def still_listed(saved, fresh):
    """The saved entries that still count: a player ESPN has taken off its page is cleared. A page with less than half of the listed players
    is a broken one and clears nobody."""
    listed = {p for p, (status, *_) in saved.items() if status in NEWS}
    if not fresh or 2 * len(listed & set(fresh)) < len(listed):
        return {**saved, **(fresh or {})}
    return dict(fresh)


def keep_news(store, news, espn_to_gsis):
    """Saves ESPN's entries as they are, for the game page. Unlike a club's report, they name the injury of players on reserve."""
    rows = [(espn_to_gsis[p], status, injury, at) for p, (status, injury, at, *_) in news.items() if p in espn_to_gsis]
    store.put("news", pl.DataFrame(rows, schema={"gsis_id": pl.String, "status": pl.String, "injury": pl.String, "as_of": AS_OF}, orient="row"))


def add_news(store, news, espn_to_gsis, now):
    """Puts ESPN's newer injury news into the store as seen now, for each player's next game only. Returns how many reports changed.

    Out, doubtful and injured reserve count at once. ESPN also calls a player questionable long before his club does, so that
    counts only while the club's final report can still be missing. An entry from before the last game is about that game,
    unless it has him out and not back until after the next one. On 2026-12-27 next week's games had Bucky Irving, out until February, at 92%.
    """
    schedule, injuries = store.table("schedule"), store.table("injuries")
    sides = pl.concat([schedule.select("game_id", "season", "week", "kickoff", pl.col(s).alias("team")) for s in ("home_team", "away_team")])
    coming = sides.filter(pl.col("kickoff") > now).sort("kickoff").unique("team", keep="first", maintain_order=True)
    before = dict(sides.filter(pl.col("kickoff") <= now).group_by("team").agg(pl.col("kickoff").max()).iter_rows())
    who = store.table("rosters").join(coming.select("game_id", "team", "kickoff"), on=["game_id", "team"]).sort("as_of")
    who = {r["gsis_id"]: r for r in who.unique("gsis_id", keep="last", maintain_order=True).iter_rows(named=True)}
    known = injuries.filter(pl.col("as_of") <= now).join(coming.select("game_id", "team"), on=["game_id", "team"], how="semi")
    known = {r["gsis_id"]: r for r in known.sort("as_of", maintain_order=True).unique("gsis_id", keep="last", maintain_order=True).iter_rows(named=True)}
    # When each status was first seen. The file's own rows for coming games only say "now".
    first = {(g, p, s): t for g, p, s, t in injuries.filter(~pl.col("as_of_estimated")).group_by("game_id", "gsis_id", "report_status").agg(pl.col("as_of").min()).iter_rows()}
    rows = []
    for espn, (status, injury, at, *back) in news.items():
        r = who.get(espn_to_gsis.get(espn))
        if status not in NEWS or not r or r["status"] != "ACT" or at > now:
            continue
        misses = NEWS[status] == "Out" and back and back[0] and back[0][:10] > f"{r['kickoff'].astimezone(EASTERN):%Y-%m-%d}"
        if r["team"] in before and at < before[r["team"]] + SETTLED and not misses:
            continue
        old, new = known.get(r["gsis_id"], {}), NEWS[status]
        said = old.get("report_status")
        if said == new or new == "Questionable" and (said or now >= final_injury_report(r["kickoff"]) + FILE_LAG):
            continue
        if said and first.get((r["game_id"], r["gsis_id"], said), at) > at + OVERRULED:
            continue
        rows.append({**{k: r[k] for k in ("season", "week", "game_id", "team", "gsis_id", "position", "full_name")}, "report_status": new, "report_primary_injury": old.get("report_primary_injury") or injury,
                     "practice_status": old.get("practice_status"), "as_of_estimated": False, "as_of": now})
    if rows:
        store.put("injuries", pl.concat([injuries, pl.DataFrame(rows, schema=injuries.schema)]))
    return len(rows)
