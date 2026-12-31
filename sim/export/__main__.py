"""Simulates one real game and writes its two files.

    python -m sim.export 2026_17_BUF_NE [--at 2026-12-26T12:00Z] [--sims 10000] [--out folder]
"""
import argparse
import hashlib
import json
from email.utils import parsedate_to_datetime
from pathlib import Path

import numpy as np
import polars as pl

from feeds import saved as feed
from news import changes

from ..backtest.players import averages, finished
from ..calibrate import misses, trust as belief
from ..engine.cast import CODES
from ..features import context
from ..ingest.ids import normalize
from ..ingest.store import Store
from ..project import project
from ..timeutil import iso, utc
from .. import prices, stakes
from . import game, out as missing, profile, replay, rerun, sample, stats

ROOT = Path(__file__).resolve().parents[2]
# Our own step names -> what the page shows: a label short enough for a phone, and what it means.
SEASON = {"PASSY": "pass_yards", "CMP": "completions", "ATT": "pass_att", "PASSTD": "pass_td", "RUSHY": "rush_yards", "RUSH": "carries", "RECY": "rec_yards", "REC": "receptions"}
STEPS = {"two average teams": ("Average teams", "Two league-average teams on a neutral field"),
         "team strength and style": ("Team strength", "How good each team is and how it likes to play"),
         "weather, rest and missing linemen or defenders": ("Conditions", "The weather, days off, travel, and starters on the offensive line or defense who are out"),
         "today's players": ("Today's players", "Who is expected to play, and how much"),
         "our own spread": ("Our own spread", "How well each team plays from snap to snap, its quarterback, and everyone who is out"),
         "the betting line": ("Betting line", "Moves both scores toward the market's spread and total")}


def versions(root, params=ROOT / "sim" / "params"):
    """What this run was made from: when the store was built, the newest file behind each table, and fingerprints.

    `inputs` covers every source file's date and `params` every saved parameter file, so any change shows up in one of them.
    """
    short = lambda *parts: hashlib.sha256(b"".join(parts)).hexdigest()[:12]
    built, newest = json.loads((root / "meta.json").read_text(encoding="utf-8")), {}
    for file, date in built["sources"].items():
        if date:
            table = file.removesuffix(".parquet").rstrip("0123456789").rstrip("_")
            newest[table] = max(newest.get(table, ""), iso(parsedate_to_datetime(date)))
    files = sorted(p for p in params.iterdir() if p.is_file())
    return {"format": game.SCHEMA, "store": iso(utc(built["built"])), "sources": newest, "inputs": short(json.dumps(built["sources"], sort_keys=True).encode()),
            "params": short(*(x for p in files for x in (p.name.encode(), p.read_bytes())))}


def site_game(espn, path=ROOT / "data" / "schedule.js"):
    """Names and colors the site already uses for a game."""
    text = path.read_text(encoding="utf-8")
    start = text.find(f'{{"id":"{espn}"')
    return json.JSONDecoder().raw_decode(text, start)[0] if espn and start >= 0 else None


def book_lines(espn, players, abbr, at, path=ROOT / "data" / "props.json", costs=(None, {})):
    """DraftKings lines the site had saved by `at`, matched to our players by team and name. Read as shared records, see feeds/CONTRACT.md.

    `costs` comes from sim/prices.py. A price for another line than the one we show is left out.
    """
    saved = json.loads(path.read_text(encoding="utf-8"))["games"] if path.exists() else {}
    espn = str(espn)
    out, missed = feed.nfl_lines(feed.history({"games": {espn: saved[espn]}} if espn in saved else {}, {}), players, abbr, at)
    names = {}
    for p in players:
        names.setdefault(normalize(p["name"]), []).append(p["id"])
    when, found = costs
    for (name, stat), (line, over, under) in found.items():
        who = names.get(normalize(name), [])
        if len(who) != 1:   # nobody we project, or two players with one name
            continue
        shown = out.get((who[0], stat))
        if shown is None and stat in prices.UNLISTED:
            shown = out[(who[0], stat)] = {"value": line, "open": None, "at": when, "book": "DraftKings", "price": None}
        if shown and shown["value"] == line:
            shown["price"] = [over, under]
    return out, missed


def people(cast):
    """The players list, plus where each of the engine's slots sits in it."""
    from ..models.usage import SLOTS
    players, slots, kickers = [], np.full((2, SLOTS), -1), np.full(2, -1)
    for s, w in enumerate(("home", "away")):
        for j, r in enumerate(cast.players[0][s]):
            slots[s, j] = len(players)
            share, usual = r["snap_share"], r["share_usual"]
            players.append({"id": r["gsis_id"], "name": r["full_name"], "team": w, "pos": r["group"], "reasons": r["reasons"], "status": None if r["report"] == "none" else r["report"].capitalize(),
                            # Quarterbacks play all or nothing, so a share would mislead.
                            "snap_share": None if r["group"] == "QB" or usual is None else {"recent": round(usual, 3), "projected": round(share, 3)}})
        k = cast.kickers[0][s]
        kickers[s] = len(players)
        players.append({"id": k["gsis_id"] if k else f"{w}-kicker", "name": k["full_name"] if k else "Kicker", "team": w, "pos": "K", "reasons": [], "status": None, "snap_share": None})
    return players, slots, kickers


def season_averages(view, season):
    """{player: {"games": how many he has played this season, stat: his average in them}}, from the games finished by then."""
    d = finished(None, view).filter(pl.col("season") == season).with_columns(td=pl.col("rush_td") + pl.col("rec_td"))
    d = d.group_by("gsis_id").agg(pl.len().alias("games"), *[pl.col(c).mean().alias(k) for k, c in {**SEASON, "TD": "td"}.items()])
    return {r.pop("gsis_id"): {"games": r.pop("games"), **{k: game.r(v, 2) for k, v in r.items() if v > 0}} for r in d.iter_rows(named=True)}


def by_player(means, slots, count):
    """A step's box score averages under the site's stat names: {stat: [one per player]}. None before players are added."""
    if means is None:
        return None
    s, j = np.nonzero(slots >= 0)
    out = {}
    for code, parts in CODES.items():
        if code in stats.PLAYER_STATS:
            out[code] = np.zeros(count)
            out[code][slots[s, j]] = sum(means[k] for k in parts)[s, j]
    return out


def export(store, game_id, at=None, sims=10_000, seed=0, out=ROOT / "data" / "sim", models=None):
    p = project(store, game_id, at, sims, seed, models=models)
    g, view, (players, slots, kickers) = p.info, store.view(p.at), people(p.cast)
    usual = season_averages(view, g["season"])
    for x in players:
        x["season"] = usual.get(x["id"])
    misses.mark(players, averages(finished(None, view), g["season"]))
    log = stats.attach(p.log, slots, kickers)
    snaps = np.zeros((len(players), sims), int)
    for s, j in zip(*np.nonzero(slots >= 0)):
        snaps[slots[s, j]] = p.box["snaps"][s, j]
    espn, abbr = g.get("espn"), {"home": g["home_team"], "away": g["away_team"]}
    site, place, line = site_game(espn), context.venue(view, g), context.market(view, game_id)
    side = lambda w: {k: site[w][k] for k in ("abbr", "name", "color")} if site else {"abbr": abbr[w], "name": abbr[w], "color": "#53667e"}
    sky = context.forecast(view, g, place)
    meta = {"game": game_id, "espn": espn, "season": g["season"], "week": g["week"], "kickoff": iso(g["kickoff"]), "as_of": iso(p.at), "seed": seed, "versions": versions(store.root), "neutral": g["location"] == "Neutral",
            "venue": place.get("stadium"), "roof": place.get("roof"), "home": side("home"), "away": side("away"),
            "market": {"home_by": line["home_by"], "total": line["total"], "at": iso(line["as_of"]), "book": "nflverse line"} if line.get("total") is not None and line.get("home_by") is not None else None,
            "weather": {**{k: sky[k] for k in ("temp_c", "wind_kmh", "gust_kmh", "precip_mm", "snow_cm")}, "at": iso(sky["as_of"])} if sky.get("as_of") and sky.get("temp_c") is not None else None,
            # The page says so when one of these did not reach the projection.
            "unused": [k for k, used in (("market", p.line), ("weather", p.weather)) if not used],
            "out": [{"name": n, "team": w, "pos": q, "status": s} for w in ("home", "away") for n, q, s in out_list(view, game_id, abbr[w])]}
    costs = prices.read(espn, p.at)
    lines, missed = book_lines(espn, players, abbr, p.at, costs=costs)
    meta["prices_at"] = costs[0]
    # Lines from before a regular was ruled out would hold his teammates where they were.
    if old := changes.outdated("nfl", espn, ROOT / "data" / "sim", p.at):
        who = {x["id"] for x in players if x["team"] in old}
        lines = {k: v for k, v in lines.items() if k[0] not in who}
    misses.spare(players, lines)
    steps = [(*STEPS.get(s["name"], (s["name"][0].upper() + s["name"][1:], "")), *s["score"], s["players"] and misses.correct(by_player(s["players"], slots, len(players)), players)) for s in p.steps]
    settings = belief.load()
    # The correction was fitted on finished games, so a run dated before the last of them must not use it.
    main = game.build(log, sims, players, meta, lines, snaps, steps=steps, trust=settings if utc(settings["last_kickoff"]) < p.at else None)
    folder = f"{g['season']}-wk{g['week']:02d}"
    row, engine, plays = sample.index_row(main, folder), f"{folder}/engine.json", stats.ordered(log)
    main["absent"], main["profile"], main["stakes"] = section(missing, view, g), section(profile, view, g), section(stakes, view, g)
    home, betas = replay.fit_win_probability(plays, replay.home_result(p.game.score))
    main["setup"] = rerun.setup(engine, p.game.playoff, p.shifts, [rerun.side(p.cast, s) for s in (0, 1)], betas)
    (out / folder).mkdir(parents=True, exist_ok=True)
    rerun.write_once(out / engine, lambda: rerun.engine_file(p.league, p.usage.table, iso(p.at)))
    sizes = game.write(out / row["file"], main), game.write(out / row["replay"], replay.build(log, sims, players, meta, home=home))
    return main, row, sizes, missed


def section(part, view, g):
    """A part only the page shows, such as who is out or how the teams play. A fault here must not stop a projection."""
    try:
        return part.build(view, g)
    except Exception as e:
        print(f"{g['game_id']}: no {part.__name__.rpartition('.')[2]} section ({type(e).__name__}: {e})", flush=True)
        return None


def out_list(view, game_id, team):
    d = context.injury_report(view, game_id).filter((pl.col("team") == team) & pl.col("report_status").is_in(["Out", "Doubtful"]))
    who = view.latest("rosters", ["game_id", "gsis_id"]).filter(pl.col("team") == team).sort("as_of").unique("gsis_id", keep="last").select("gsis_id", "full_name", "position")
    return d.join(who, on="gsis_id").sort("full_name").select("full_name", "position", "report_status").rows()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("game_id")
    ap.add_argument("--at")
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "sim")
    a = ap.parse_args()
    main, row, sizes, missed = export(Store(), a.game_id, a.at, a.sims, a.seed, a.out)
    print(f"{row['file']} {sizes[0]:,} bytes, {row['replay']} {sizes[1]:,} bytes, {sum('line' in d for p in main['players'] for d in p['stats'].values())} lines matched")
    if missed:
        print("no projection for: " + ", ".join(missed))
