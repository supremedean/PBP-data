"""Saves every pick before its game starts: all props with a book line, the game's spread, total and winner, first touchdowns, and the
day's ten biggest edges. The scheduled runs call `save` each time they publish. Layout and rules: picks/README.md.

    python -m picks.save nfl             save what is published now for games that haven't started
    python -m picks.save nfl --rebuild   also add games that started before picks were saved, from their last pregame file

A game's picks are rewritten by each run until it kicks off, and never after. Standard library only.
"""
import argparse
import json
import math
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from sim.priced import PRICED, RANK_WITH_PRICES, numbers
from sim.timeutil import EASTERN, UTC, iso, utc

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "data" / "picks"
SITES = {"nfl": ROOT / "data" / "sim", "nba": ROOT / "data" / "sim-nba"}
ODDS = "https://sports.core.api.espn.com/v2/sports/{0}/events/{1}/competitions/{1}/odds"
SPORT = {"nfl": "football/leagues/nfl", "nba": "basketball/leagues/nba"}
TOP, PLAYS = 10, .5  # picks in a list, and the least chance to play that gets a player on one
LISTED = {"PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "FGM", "KPTS", "TD"}  # NFL props that can make a list
COLUMNS = ["id", "kind", "player", "name", "team", "stat", "side", "line", "price", "other", "sim", "win", "lose", "book", "mean", "own", "p_play", "open", "rank", "model", "first"]


def now():
    return datetime.now(UTC).replace(microsecond=0)


def r(x, places=4):
    return None if x is None else round(float(x), places)


def load(path, empty=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty


def is_price(v):
    return isinstance(v, (int, float)) and abs(v) >= 100


def implied(v):
    return -v / (100 - v) if v < 0 else 100 / (100 + v)


def payout(v):
    """What a winning bet of 1 pays on top of the stake."""
    return 100 / -v if v < 0 else v / 100


def fair(a, b):
    """The book's chance of side a with its cut removed, or None unless both sides have a price."""
    return implied(a) / (implied(a) + implied(b)) if is_price(a) and is_price(b) else None


def day_of(kickoff):
    return utc(kickoff).astimezone(EASTERN).date().isoformat()


# ---- the book's prices for games

def parse_odds(d):
    """{spread (the home team's), total, home_spread, away_spread, home, away, over, under} from ESPN's DraftKings entry."""
    x = next((i for i in d.get("items") or [] if str((i.get("provider") or {}).get("id")) == "100"), None)
    if not x:
        return None
    h, a, ok = x.get("homeTeamOdds") or {}, x.get("awayTeamOdds") or {}, lambda v: int(v) if is_price(v) else None
    return {"spread": x.get("spread"), "total": x.get("overUnder"), "home_spread": ok(h.get("spreadOdds")), "away_spread": ok(a.get("spreadOdds")), "home": ok(h.get("moneyLine")), "away": ok(a.get("moneyLine")), "over": ok(x.get("overOdds")), "under": ok(x.get("underOdds"))}


def fetch_odds(league, events):
    """{event: prices and when they were read}. A game that can't be read is left out, and its prices stay blank."""
    def one(e):
        try:
            with urllib.request.urlopen(urllib.request.Request(ODDS.format(SPORT[league], e), headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as f:
                o = parse_odds(json.load(f))
            return e, o and {**o, "at": iso(now())}
        except Exception as err:
            print(f"odds for {e} skipped: {err}", flush=True)
            return e, None
    with ThreadPoolExecutor(6) as ex:
        return {e: o for e, o in ex.map(one, map(str, events)) if o}


# ---- one game's rows

def edge(sim, book):
    """(whether the first side is the pick, how far the simulator is from the book). Without a price the book counts as even."""
    b = .5 if book is None else book
    return sim > b, abs(sim - b)


def prop_rows(main, first):
    """Every prop with a line. `side` is where the simulator on its own differs from the book, as on the Best plays page."""
    nba, out = main["meta"].get("league") == "nba", []
    for p in main["players"]:
        for stat, x in p["stats"].items():
            line = x.get("line")
            if not line or line["push"] >= 1:
                continue
            a, b = line.get("price") or (None, None)
            shown = line["over"] / (1 - line["push"])
            sim = line["raw"] if line.get("raw") is not None else shown
            book = line["book_over"] if line.get("book_over") is not None else fair(a, b)
            over, gap = edge(sim, book if nba or RANK_WITH_PRICES else None)
            under = 1 - line["over"] - line["push"]
            out.append({"id": f"prop|{p['id']}|{stat}", "kind": "prop", "player": p["id"], "name": p["name"], "team": main["meta"][p["team"]]["abbr"], "stat": stat, "side": "over" if over else "under", "line": line["value"],
                        "price": a if over else b, "other": b if over else a, "sim": r(sim if over else 1 - sim), "win": r(line["over"] if over else under), "lose": r(under if over else line["over"]),
                        "book": None if book is None else r(book if over else 1 - book), "mean": x["mean"], "own": (line.get("own") or {}).get("mean"), "p_play": p["p_play"], "open": line.get("open"), "rank": None, "model": None,
                        "first": first.get(f"prop|{p['id']}|{stat}") or [main["meta"]["as_of"], line["value"], r(shown), a, b, "over" if over else "under"],
                        "_gap": gap})
    for i, x in enumerate(biggest(out, nba), 1):
        x["rank"] = i
    return out


def apart(x):
    """How far the simulator is from the book on a saved row. Without a price the book counts as even."""
    return x["sim"] - (.5 if x["book"] is None else x["book"])


def biggest(rows, nba):
    """Up to ten props for a game, one per player, by the size of the disagreement. Uses nothing but numbers from before the game."""
    def fits(x):
        under = x["other"] if x["side"] == "over" else x["price"]
        return x["p_play"] >= PLAYS and (x["book"] is not None and under is not None if nba else x["stat"] in LISTED and (x["stat"] not in PRICED or RANK_WITH_PRICES and under is not None))
    best = {}
    for x in sorted(filter(fits, rows), key=lambda x: -x.get("_gap", apart(x))):
        best.setdefault(x["player"], x)
    return list(best.values())[:TOP]


def split(d, line):
    """(over, under) shares of a distribution at a line; the rest is a push."""
    n = sum(d["n"])
    return sum(c for i, c in enumerate(d["n"]) if d["from"] + i > line) / n, sum(c for i, c in enumerate(d["n"]) if d["from"] + i < line) / n


def game_rows(main, odds, first):
    """Spread, total and winner, at the prices read when the picks were saved."""
    m, o, out = main["meta"], odds or {}, []
    market = m.get("market") or {}
    spread = o.get("spread") if o.get("spread") is not None else None if market.get("home_by") is None else -market["home_by"]
    total = o.get("total") if o.get("total") is not None else market.get("total")
    bets = [("spread", ("home", "away"), spread, split(main["margin"], -spread), "home_spread", "away_spread", main["margin"]["mean"])] if spread is not None else []
    bets += [("total", ("over", "under"), total, split(main["total"], total), "over", "under", main["total"]["mean"])] if total is not None else []
    bets += [("winner", ("home", "away"), None, (main["win"]["home"], main["win"]["away"]), "home", "away", main["margin"]["mean"])]
    for kind, sides, line, (pa, pb), ka, kb, mean in bets:
        if pa + pb <= 0:
            continue
        a, b = o.get(ka), o.get(kb)
        sim, book = pa / (pa + pb), fair(a, b)
        yes, _ = edge(sim, book)
        side = sides[0 if yes else 1]
        out.append({**dict.fromkeys(COLUMNS), "id": kind, "kind": kind, "team": m[side]["abbr"] if side in ("home", "away") else None, "side": side, "line": -line if kind == "spread" and not yes else line,
                    "price": a if yes else b, "other": b if yes else a, "sim": r(sim if yes else 1 - sim), "win": r(pa if yes else pb), "lose": r(pb if yes else pa), "book": None if book is None else r(book if yes else 1 - book), "mean": mean,
                    "first": first.get(kind) or [m["as_of"], line, r(sim), a, b, side]})
    return out


def first_td_rows(main, model, first):
    """Each player's chance of the first touchdown, from the simulator and from the first touchdown model, if he plays."""
    theirs, out = {p["id"]: p for p in (model or {}).get("players", [])}, []
    for p in main["players"]:
        if not p.get("first_td"):
            continue
        t, key = theirs.get(p["id"], {}), f"first_td|{p['id']}"
        prices = [b["game_first"]["price"] for b in (t.get("books") or {}).values() if is_price((b.get("game_first") or {}).get("price"))]
        price = max(prices, key=payout, default=None)
        out.append({**dict.fromkeys(COLUMNS), "id": key, "kind": "first_td", "player": p["id"], "name": p["name"], "team": main["meta"][p["team"]]["abbr"], "stat": "FIRSTTD", "side": "yes", "price": price,
                    "sim": r(p["first_td"]), "win": r(p["first_td"]), "lose": r(1 - p["first_td"]), "p_play": p["p_play"], "model": t.get("game_first"), "first": first.get(key) or [main["meta"]["as_of"], None, r(p["first_td"]), price, None, "yes"]})
    return out


def yes_rows(main, first):
    """NBA players' chances of the first basket, if they start, and of a double-double, if they play."""
    out = []
    for p in main["players"]:
        for kind, stat in (("first_basket", "FIRSTFG"), ("double_double", "DD")):
            x, key = p.get(kind), f"{kind}|{p['id']}"
            if not x:
                continue
            own = x.get("raw", x["p"])
            out.append({**dict.fromkeys(COLUMNS), "id": key, "kind": kind, "player": p["id"], "name": p["name"], "team": main["meta"][p["team"]]["abbr"], "stat": stat, "side": "yes", "price": x["price"],
                        "sim": own, "win": x["p"], "lose": r(1 - x["p"]), "p_play": x.get("starts", p["p_play"]), "first": first.get(key) or [main["meta"]["as_of"], None, x["p"], x["price"], None, "yes"]})
    return out


def dump(head, rows):
    """One row per line, so a change shows up as the rows that changed."""
    tight = lambda x: json.dumps(x, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return tight(head)[:-1] + ',"rows":[\n' + ",\n".join(map(tight, rows)) + "\n]}\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def rows_of(saved):
    """A saved game's rows as dicts."""
    return [dict(zip(saved["columns"], x)) for x in saved["rows"]]


def seen_before(league, site, main, saved):
    """{row id: [when, line, our chance of the over, price, other price, the side we leaned to]} from the first time each was published."""
    if saved:
        # A prop can be gone for one run, for example while its line is older than an injury, and must not start over when it is back.
        return {**published(league, site, main), **saved.get("gone", {}), **{x["id"]: x["first"] for x in rows_of(saved)}}
    return published(league, site, main)


def published(league, site, main):
    """What the simulator's own files say was published first."""
    m = main["meta"]
    if league == "nba":  # these kept no price, so which side we leaned to can't be told
        return {f"prop|{k}": [*v, None, None, None] for k, v in (load(site / "past" / f"{m['espn']}.json") or {}).get("first", {}).items()}
    old = (load(site / f"{m['season']}-wk{m['week']:02d}" / "first.json") or {}).get(m["game"], {})
    # The correction leans a little to the under, so the simulator's own lean flips at its `lift`, not at even.
    even = lambda k: 1 / (1 + math.exp(-numbers(m.get("trust") or {}, k.split("|")[1])[0]))
    return {f"prop|{k}": [*v, None, None, "over" if v[2] > even(k) else "under"] for k, v in old.items()}


def place(league, main):
    """(season, week, folder name)"""
    m = main["meta"]
    if league == "nba":
        from nba.record import week_of
        week = week_of(utc(m["kickoff"]))
    else:
        week = m["week"]
    return m["season"], week, f"{m['season']}-wk{week:02d}"


def game_file(league, main, home=HOME):
    return home / league / place(league, main)[2] / f"{main['meta']['game']}.json"


def save_game(league, main, odds, at, home=HOME, site=None, how="live"):
    """Writes one game's picks. Returns its rows, or None when the game has started and its picks are locked."""
    m, path, site = main["meta"], game_file(league, main, home), site or SITES[league]
    if utc(m["as_of"]) >= utc(m["kickoff"]):
        raise ValueError(f"{m['game']}: not simulated before kickoff")
    saved = load(path)
    if saved and utc(saved["kickoff"]) <= at or how == "live" and utc(m["kickoff"]) <= at:
        return None
    first = seen_before(league, site, main, saved)
    rows = prop_rows(main, first) + game_rows(main, odds, first)
    if league == "nfl":
        rows += first_td_rows(main, load(ROOT / "data" / "firsttd" / f"{m['season']}-wk{m['week']:02d}" / f"{m['game']}.json"), first)
    else:
        rows += yes_rows(main, first)
    if how != "live":  # nobody saw a list for these games
        for x in rows:
            x["rank"] = None
    season, week, _ = place(league, main)
    v = m.get("versions") or {}
    head = {"schema": 1, "league": league, "game": m["game"], "espn": m["espn"], "season": season, "week": week, "kickoff": m["kickoff"], "home": m["home"]["abbr"], "away": m["away"]["abbr"], "how": how, "as_of": m["as_of"], "saved": iso(at),
            "sims": m["sims"], "model": {"code": v.get("code"), "params": v.get("params"), "trust": m.get("trust")}, "aimed": m.get("market") and {k: m["market"].get(k) for k in ("home_by", "total")}, "odds_at": (odds or {}).get("at"), "props_at": m.get("prices_at"), "columns": COLUMNS}
    # NBA files say which projections still waited on news. {} means none did, and without the key nobody asked.
    if m.get("waiting"):
        head["waiting"] = {p["id"]: p["waiting"] for p in main["players"] if p.get("waiting")}
    # Only what this file knew before: rows it had that are missing now, with their first line, price and side.
    now = {x["id"] for x in rows}
    known = {**saved.get("gone", {}), **{x["id"]: x["first"] for x in rows_of(saved)}} if saved else {}
    if gone := {k: v for k, v in known.items() if k not in now}:
        head["gone"] = gone
    write(path, dump(head, [[x[k] for k in COLUMNS] for x in rows]))
    return rows


# ---- the day's list

def listed(main, rows):
    """A game's ranked props as the page draws them."""
    m = main["meta"]
    return [{"id": x["id"], "game": m["game"], "kickoff": m["kickoff"], "as_of": m["as_of"], **{k: x[k] for k in ("player", "name", "team", "stat")}, "over": x["side"] == "over", **{k: x[k] for k in ("line", "price", "sim")},
             "book": x["book"] if x["book"] is not None and (m.get("league") == "nba" or RANK_WITH_PRICES) else .5, "gap": r(x["_gap"]), "win": x["win"], "lose": x["lose"], "p_play": x["p_play"]} for x in rows if x.get("rank")]


def day_list(old, candidates, at):
    """The day's ten. Picks whose game has started stay exactly as they were, with their rank, and the biggest open edges fill the other places."""
    kept = [x for x in old if utc(x["kickoff"]) <= at]
    taken = {x["rank"] for x in kept}
    free = [i for i in range(1, TOP + 1) if i not in taken]
    fresh = sorted((x for x in candidates if utc(x["kickoff"]) > at), key=lambda x: (-x["gap"], x["id"]))
    return sorted(kept + [{"rank": i, **x} for i, x in zip(free, fresh)], key=lambda x: x["rank"])


class NotSaved(Exception):
    """Some picks could not be saved. Everything else was."""


def save(league, at=None, odds=None, home=HOME, site=None, only=None, failed=None):
    """Saves the picks of every published game that hasn't started, then the list of each day they are on.

    `only` limits which games' files are rewritten; the lists always use every game of the day. `odds` comes from fetch_odds.
    One bad game or list doesn't stop the others. `failed` collects them as {(league, game or day): why}, and one that is saved later is
    taken off. Without it, NotSaved is raised once the rest is saved.
    """
    at, site, days, lost, wrote = at or now(), site or SITES[league], {}, {}, 0
    bad = {} if failed is None else failed

    def attempt(name, what):
        try:
            return True, what()
        except Exception as err:
            traceback.print_exc()
            print(f"::error title=Picks were not saved::{league} {name}: {type(err).__name__} {err}", flush=True)
            bad[league, name] = f"{type(err).__name__} {err}"
            return False, None

    def one(row):
        main = load(site / row["file"])
        m = main["meta"]
        fresh = only is None or row["game"] in only or not game_file(league, main, home).exists()
        rows = save_game(league, main, (odds or {}).get(str(m["espn"])), at, home, site) if fresh else prop_rows(main, {})
        return fresh and rows is not None, None if rows is None else (day_of(m["kickoff"]), listed(main, rows))

    def one_day(day, candidates):
        path = home / league / "days" / f"{day}.json"
        old = load(path) or {}
        # A game that failed keeps the places it had, or one bad file would take its picks off the list.
        kept = [{k: v for k, v in x.items() if k != "rank"} for x in old.get("rows", []) if x["game"] in lost.get(day, ())]
        rows = day_list(old.get("rows", []), candidates + kept, at)
        if rows != old.get("rows") and (rows or day in days):
            write(path, dump({"schema": 1, "league": league, "day": day, "saved": iso(at)}, rows))

    for row in (load(site / "index.json") or {"games": []})["games"]:
        if utc(row["kickoff"]) <= at or row.get("sample"):
            continue
        good, found = attempt(row["game"], lambda: one(row))
        if not good:
            lost.setdefault(day_of(row["kickoff"]), set()).add(row["game"])
            continue
        if found[0]:          # only a real save makes up for a failed one
            wrote += 1
            bad.pop((league, row["game"]), None)
        if found[1]:
            days.setdefault(found[1][0], []).extend(found[1][1])
    for day in sorted({*days, *lost}):
        if attempt(day, lambda: one_day(day, days.get(day, [])))[0]:
            bad.pop((league, day), None)
    print(f"picks: {wrote} {league} games saved, {len(days)} daily lists checked", flush=True)
    if failed is None and bad:
        raise NotSaved("; ".join(f"{name}: {why}" for (_, name), why in bad.items()))
    return wrote


FAILED = {}  # what this run could not save, and hasn't since


def publish(league, rows, odds, home=HOME, site=None):
    """What the scheduled runs call after putting `rows` on the site. A failure never stops publishing. It is kept in FAILED, and `stop_if_lost` ends the run red."""
    try:
        wrote = save(league, odds=odds, home=home, site=site, only={x["game"] for x in rows}, failed=FAILED)
        FAILED.pop((league, "every game"), None)
        return wrote
    except Exception as err:
        traceback.print_exc()
        print(f"::error title=Picks were not saved::{league}: {err}", flush=True)
        FAILED[league, "every game"] = f"{type(err).__name__} {err}"
        return 0


def stop_if_lost():
    """The last thing a scheduled run does: it fails when picks are still not saved, so that someone looks."""
    if FAILED:
        print(f"::error title=Picks were not saved::{'; '.join(f'{league} {name}: {why}' for (league, name), why in FAILED.items())}", flush=True)
        raise SystemExit(1)


def rebuild(league, at=None, home=HOME, site=None):
    """Adds games that started before picks were saved, from the last file published before kickoff. They get no ranks, because no list
    was saved, and no game prices, because none were read at the time."""
    at, site, n = at or now(), site or SITES[league], 0
    files = [f for f in site.glob("*-wk*/*.json" if league == "nfl" else "games/*.json")
             if f.name not in ("first.json", "engine.json") and "replay" not in f.name and not f.name.endswith(".updates.json")]
    for f in sorted(files):
        main = load(f)
        if utc(main["meta"]["kickoff"]) <= at and not game_file(league, main, home).exists():
            n += save_game(league, main, None, at, home, site, "rebuilt") is not None
    print(f"picks: {n} {league} games rebuilt")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("league", choices=list(SITES))
    ap.add_argument("--rebuild", action="store_true")
    a = ap.parse_args()
    if a.rebuild:
        rebuild(a.league)
    games = (load(SITES[a.league] / "index.json") or {"games": []})["games"]
    save(a.league, odds=fetch_odds(a.league, [g["espn"] for g in games if utc(g["kickoff"]) > now()]))


if __name__ == "__main__":
    main()
