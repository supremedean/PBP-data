"""Turns one simulated NBA game into the file the Simulator tab reads.

The layout is the NFL one in sim/export/FORMAT.md, with `meta.league` set to "nba". What differs is listed there under "NBA files".
"""
import json
from pathlib import Path

import numpy as np

from sim.calibrate.distribution import Recalibration, from_sims, logit, over, sigmoid
from sim.export import scenarios
from sim.export.game import SCHEMA, dist, r

from . import double, first, replay, rerun
from .backtest import actual
from .engine import B
from .features import STATS
from .project import PROPS, simulate

PLAYER = {"MIN": (), **{k: PROPS[k] for k in ("PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK")}, "TOV": ("TOV",)}
TEAM = ("REB", "AST", "3PM", "3PA", "FGM", "FGA", "FTM", "FTA", "TOV", "STL", "BLK")
STEP, START, BANDS = 5, 80, 15  # the score map runs from 80 to 154
LEAST_MINUTES = 6
SHORT = 1500  # sims for each step of the explanation
VIG = 1.07  # DraftKings' usual cut on a "20 or more points" price, which is offered on one side only
STEPS = (("Usual role", "Recent minutes and production, against an average opponent at an average pace"),
         ("Today's lineup", "Who is out, who starts if it has been announced, and rest"),
         ("Opponent and pace", "How fast both teams play, and what the opponent gives up"),
         ("Betting line", "Moves the average score to the betting line, which also covers home court and anything we don't model"))
LAST = ("DraftKings' price", "Pulls the chance toward the one in the book's price, because the simulator hasn't beaten the book")


def implied(price):
    return -price / (100 - price) if price < 0 else 100 / (100 + price)


def book_line(x, at):
    """(line for the page, the book's chance of the over with its cut removed, alternate lines) from one entry of props.json."""
    # "20 or more" pays from 20 up, so it is the same bet as over 19.5.
    alts = [(a - .5, price) for a, price in x.get("alts") or [] if a >= 1]
    if x.get("line") is not None and x.get("over") and x.get("under"):
        up, down = implied(x["over"]), implied(x["under"])
        return {"value": x["line"], "open": x.get("open"), "at": at, "book": "DraftKings", "price": [x["over"], x["under"]]}, up / (up + down), alts
    if not alts:
        return None, None, []
    value, price = min(alts, key=lambda a: abs(implied(a[1]) / VIG - .5))
    return {"value": value, "open": None, "at": at, "book": "DraftKings", "price": [price, None]}, min(.97, implied(price) / VIG), alts


def slide(low, probs, line, book, trust):
    """(corrected probabilities, the simulator's own chance of the over). The over ends up most of the way from the simulator's chance
    to the book's, and the rest of the distribution moves with it.

    Unlike the NFL, NBA props have prices, so the pull is toward the chance in the price rather than toward even.
    """
    raw = over(low, probs, line)
    if raw is None or not 1e-6 < raw < 1 - 1e-6:
        return probs, raw
    goal, a, b = sigmoid(logit(book) + trust * (logit(raw) - logit(book))), -30., 30.
    for _ in range(40):
        mid = (a + b) / 2
        p = over(*Recalibration(mid).apply(low, probs), line)
        a, b = (mid, b) if p is None or p > goal else (a, mid)
    return Recalibration((a + b) / 2).apply(low, probs)[1], raw


def toward(values, line, book, trust):
    """`slide` for the sims' own values. Every sim keeps its rank, so links between players survive."""
    low, probs = from_sims(values)
    new, raw = slide(low, probs, line, book, trust)
    if new is probs:
        return values, raw
    n = np.diff(np.rint(np.cumsum(new) * len(values)).astype(int), prepend=0)
    out = np.empty_like(values)
    out[np.argsort(values, kind="stable")] = np.repeat(low + np.arange(len(n)), n)
    return out, raw


def values(box, stat):
    if stat == "MIN":
        return np.rint(box[:, B["SEC"]] / 60).astype(int)
    return box[:, [B[x] for x in PLAYER[stat]]].sum(1).astype(int)


def variants(x, p):
    """The game as it looks before each input is added: (game, settings, whether opponents count)."""
    game, sides, context = x
    blank = {**game, "spread": None, "total": None}
    plain = [(t, rows, [{k: v for k, v in f.items() if k not in ("first",)} | {"gone_same": 0., "gone_other": 0., "back_to_back": False} for f in feats]) for t, rows, feats in sides]
    still = {**p, "pace": 0., "opponent": dict.fromkeys(p["opponent"], 0.)}
    return [((blank, plain, context), still), ((blank, sides, context), still), ((blank, sides, context), p)]


def averages(sim, who):
    """(margin, total, {player: {stat: average when he plays}})"""
    out = {}
    for _, j, k, row in who:
        box = sim.box[:, j, k]
        box = box[box[:, B["SEC"]] > 0]
        if len(box) > 100:
            out[row["player"]] = {s: float(values(box, s).mean()) for s in PLAYER}
    m = sim.score.mean(0, dtype=float)
    return m[0] - m[1], m.sum(), out


def reasons(f, change, gone):
    """Why a player's minutes differ today. `change` is what today's lineup did to his average, in minutes."""
    out = []
    if f.get("first") is not None:
        out.append("Announced as a starter today" if f["first"] else "Not in today's announced starting five")
    if change is not None and abs(change) >= 1:
        because = f" with {gone} out" if gone and change > 0 else " because of who is available and rest"
        n = round(abs(change))
        out.append(f"About {n} {'more' if change > 0 else 'fewer'} minute{'' if n == 1 else 's'}{because}")
    if f["back_to_back"]:
        out.append("Second game in two days")
    if f["moved"]:
        out.append("New to this team, so his role is less certain")
    return out


def season(f):
    """His games this season and his average in them, for the stats that have props. None before his first game."""
    n, total = f["games"], dict(zip(STATS, f["tally"]))
    return {"games": n, **{s: r(actual(total, s) / n, 2) for s in PROPS}} if n else None


def liked(game, score):
    """Every bet at the book's price the simulator gives an average gain. Kept from before the tip, to see whether such bets pay."""
    from sim.backtest.edges import sides
    if not game.get("prices"):
        return None
    rows = sides(score[:, 0], score[:, 1], 0, 0, game["prices"] | {"spread_line": -game["spread"], "total_line": game["total"]})
    return [{k: b[k] if k in ("market", "side", "line", "price") else r(float(b[k]), 4) for k in ("market", "side", "line", "price", "sim", "book", "said")} for b in rows if b["said"] > 0]


DOUBT, REGULAR = (.1, .9), 15  # chances to play that leave a man in doubt (a probable one isn't), and the minutes from which his teammates wait for the answer


def in_doubt(chance):
    return DOUBT[0] <= chance < DOUBT[1]


def waiting(sides, facts, told, minutes):
    """(what each team still has to say, {player id: why his numbers can still move}). With both lineups out nothing is left to say.

    told: {"home": whether the team's word on this game is in the NBA's report, "away": ...}; minutes: {player id: projected minutes when he plays}.
    On 442 games of 2026-27 replayed 18 hours ahead DraftKings' close beat us about four times as much on waiting props as on settled ones (nba/REPORTS.md)."""
    teams, why = {}, {}
    final = all(any(f.get("first") for f in feats) for _, _, feats in sides)
    for w, (_, rows, _) in zip(("home", "away"), sides):
        chance = {r["player"]: facts[r["player"]]["chance"] for r in rows if r["player"] in minutes}
        silent = not final and not told.get(w)
        open_ = [] if final else [p for p, c in chance.items() if in_doubt(c) and minutes[p] >= REGULAR]
        names = {r["player"]: r["name"] for r in rows}
        teams[w] = {"report": silent, "players": [{"id": str(p), "name": names[p]} for p in open_]}
        for p, c in chance.items():
            # A doubtful man's own numbers wait too, but his teammates' already count him as out.
            found = [k for k, yes in (("report", silent), ("own", not final and c < DOUBT[1]), ("teammate", any(q != p for q in open_))) if yes]
            if found:
                why[p] = found
    return teams, why


def build(x, p, facts, outs, lines, at, sims, seed, trust, props_at, versions=None, starts=None, prices=None, health=None, who=None, told=None):
    """(game file, index entry, replay file, record of every prop for grading). x is (game, sides, context), as nba.features.walk yields it.

    starts is a first.History and prices what feed.specials gives. Without starts there are no first basket chances.
    health is the injury reports this run saw, from nba.health.seen, kept in the record.
    who is {"home": [[player id, name, position, chance to play, first or None]], "away": [...]}, the players this run took as available.
    With it the record also keeps `inputs`, what the run knew, for nba.challenger.shadow.
    told is {"home": whether the team has reported for this game, "away": ...}. Without it the file says nothing about what is still open."""
    game, sides, _ = x
    available, means, minutes = who, {}, {}
    sim, who = simulate([x], p, seed, sims, trials=(250, 250, 500, 5000), log=True)
    score = sim.score.astype(int)
    margin, total = score[:, 0] - score[:, 1], score.sum(1)
    before = [averages(*simulate([y], q, seed, SHORT)) for y, q in variants(x, p)] + [averages(sim, who)]
    named = all(any(f.get("first") for f in feats) for _, _, feats in sides)
    pull = trust["lineups"] if named else trust["trust"]
    feats = {f["player"]: f for _, _, fs in sides for f in fs}
    usual = {t: ", ".join(o["name"] for o in outs[w] if o.get("usual", 0) >= 10) for w, (t, _, _) in zip(("home", "away"), sides)}

    opener = first.of_sim(sim, 0, who, sides, game["spread"], starts) if starts else {}
    prices, twice = prices or {"first": {}, "double": {}}, double.params()

    players, record, moves, seated, plain_box = [], {}, {}, {}, {}
    for _, j, k, row in who:
        pid, box = row["player"], sim.box[:, j, k]
        on = box[:, B["SEC"]] > 0
        found = {s: book_line(lines[pid, s], props_at) for s in PLAYER if (pid, s) in lines}
        if on.mean() < .02 or box[on, B["SEC"]].mean() / 60 < LEAST_MINUTES and not found:
            continue
        f, name = feats[pid], str(pid)
        # Before a report some men on no list miss sims (nba/early.py). What we show stays the chance his status gives: nothing is known against him.
        plays = min(1., on.mean() * f.get("sure", 1.) / f["chance"]) if f.get("sure") else on.mean()
        shift = [b[2][pid]["MIN"] for b in before[:2]] if all(pid in b[2] for b in before[:2]) else None
        minutes[name] = r(box[on, B["SEC"]].mean() / 60, 2)
        entry = {"id": name, "name": row["name"], "team": ("home", "away")[j], "pos": "GFC"[f["group"]], "status": facts[pid].get("status"), "p_play": r(plays),
                 "minutes": {"projected": r(box[on, B["SEC"]].mean() / 60, 1), "recent": r(f["slow"], 1)}, "season": season(f), "reasons": reasons(f, None if shift is None else shift[1] - shift[0], usual[sides[j][0]]), "stats": {}}
        for s in PLAYER:
            v, (line, book, alts), raw = values(box, s), found.get(s, (None, None, [])), None
            mine = v[on]
            plain = mine.mean()
            if line:
                v = v.copy()
                v[on], raw = toward(v[on], line["value"], book, pull)
                if raw is None:
                    line, alts = None, []
            if not line and v[on].mean() < .02:
                continue
            entry["stats"][s] = d = dist(v[on], line, [a for a, _ in alts], raw, mine)
            for a, (_, price) in zip(d.get("alts", []), alts):
                a.append(price)
            if line:
                d["line"]["book_over"] = r(book, 4)
                record[f"{pid}|{s}"] = [line["value"], *line["price"], r(raw, 4), r(d["line"]["over"] / max(1e-9, 1 - d["line"]["push"]), 4)]
                means[f"{pid}|{s}"] = r(plain, 2)  # before the pull to the line
            path = [b[2].get(pid, {}).get(s) for b in before]
            if None not in path and s != "MIN":
                moves.setdefault(name, {})[s] = [r(path[0], 2)] + [r(b - a, 2) for a, b in zip(path, path[1:])] + ([r(v[on].mean() - plain, 2)] if line else [])
        if opener.get(pid, (0, 0))[1] >= .05:
            entry["first_basket"] = {"p": r(opener[pid][0], 4), "starts": r(opener[pid][1]), "price": prices["first"].get(pid)}
        mine, price = double.own(box[on], twice), prices["double"].get(pid)
        if mine >= .01 or price:
            entry["double_double"] = {"p": r(double.shown(mine, price, twice), 4), "raw": r(mine, 4), "price": price}
        players.append(entry)
        seated[name], plain_box[name] = on, {s: values(box, s) for s in entry["stats"]}
    news = None
    if told is not None:
        news, why = waiting(sides, facts, told, {int(k): v for k, v in minutes.items()})
        for entry in players:
            if int(entry["id"]) in why:
                entry["waiting"] = why[int(entry["id"])]
    side = lambda v: {"home": dist(v[:, 0]), "away": dist(v[:, 1])}
    quarters = sim.quarters.astype(int)
    band = np.clip((score - START) // STEP, 0, BANDS - 1)
    change = lambda i: [r(before[0][i], 2)] + [r(b[i] - a[i], 2) for a, b in zip(before, before[1:])]
    home_by = -game["spread"]
    line = lambda value: {"value": value, "at": at, "book": game["book"]}
    key = f"nba-{game['game_id']}"
    club = lambda t: {k: t[k] for k in ("abbr", "name", "color")}
    meta = {"league": "nba", "game": key, "espn": str(game["game_id"]), "season": game["season"], "kickoff": game["tip"].strftime("%Y-%m-%dT%H:%M:%SZ"), "as_of": at, "sims": sims, "seed": seed,
            "versions": versions or {}, "neutral": game["neutral"], "venue": game["venue"], "home": club(game["home"]), "away": club(game["away"]),
            "market": {"home_by": home_by, "total": game["total"], "at": at, "book": game["book"]}, "trust": {"trust": pull}, "lineups": named, **({"waiting": news} if news else {}),
            "out": [{"team": w, "name": o["name"], "status": o["status"], "injury": o["injury"], "minutes": r(o.get("usual", 0), 0), "per_game": r(o["per_game"], 0) if o.get("per_game") else None} for w in ("away", "home") for o in outs[w]]}
    main = {
        "schema": SCHEMA, "sample": False, "meta": meta,
        "win": {"home": r((margin > 0).mean(), 4), "away": r((margin < 0).mean(), 4), "tie": 0, "overtime": r((quarters[:, 4].sum(1) > 0).mean(), 4)},
        "margin": dist(margin, line(home_by)), "total": dist(total, line(game["total"])), "score": side(score),
        "joint": {"step": STEP, "from": START, "n": np.bincount(band[:, 0] * BANDS + band[:, 1], minlength=BANDS * BANDS).reshape(BANDS, BANDS).tolist()},
        "periods": {k: side(quarters[:, q].sum(1)) for k, q in {"Q1": [0], "Q2": [1], "Q3": [2], "Q4": [3], "H1": [0, 1], "H2": [2, 3]}.items()},
        "team": {w: {s: dist(sim.box[:, j, :, B[s]].sum(1).astype(int)) for s in TEAM} for j, w in enumerate(("home", "away"))},
        "players": players,
        "factors": {"labels": [s[0] for s in STEPS] + [LAST[0]], "notes": [s[1] for s in STEPS] + [LAST[1]], "margin": change(0), "total": change(1), "from": 0, "players": moves}}
    if doubt := scenarios.build(players, seated, plain_box, {q["id"] for q in players if q["minutes"]["projected"] >= 12}):
        main["scenarios"] = doubt
    row = {"game": key, "league": "nba", "espn": meta["espn"], "season": game["season"], "kickoff": meta["kickoff"], "as_of": at, "sims": sims, "home": meta["home"], "away": meta["away"], "sample": False,
           "file": f"games/{key}.json", "replay": f"games/{key}.replay.json", "win": main["win"], "home_by": r(margin.mean(), 1), "total": r(total.mean(), 1), "score": [r(v, 1) for v in score.mean(0)], "lineups": named}
    past = {"as_of": at, "lineups": named, "home_by": home_by, "total": game["total"], "win": main["win"]["home"], "bets": liked(game, score), "props": record, "health": health or {}}
    if available is not None:
        past["inputs"] = [{"at": at, "lineups": named, "home_by": home_by, "total": game["total"], "season": game["season"], "season_type": game.get("season_type"),
                           "teams": [t for t, _, _ in sides], "who": available, "means": means, "minutes": minutes, "props": record}]
    games, curve = replay.build(sim, who, meta)
    main["setup"] = rerun.setup(sim, who, curve)
    return main, row, games, past


def load_trust():
    return json.loads((Path(__file__).resolve().parent / "params" / "trust.json").read_text())
