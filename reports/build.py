"""Writes a model report for every finished game: what we said before it, what happened, and notes in plain language.

    python -m reports.build                 write what is missing into data/sim/reports and data/sim-nba/reports
    python -m reports.build --publish       the same, pushed by the scheduled workflow
    python -m reports.build --anything-due  only say whether there is work

A report only reads the last file from before the game and the saved picks. It changes neither. Results come from ESPN's box score as soon as
the game is over. NFL reports are written once more when the official stats have been graded (picks/grade.py). Layout: reports/README.md.
"""
import argparse
import json
import math
import re
import traceback
from datetime import timedelta

from picks import grade
from picks import save as picks
from sim.timeutil import iso, utc

SITES, HOME = picks.SITES, picks.HOME
OVER = {"nfl": timedelta(minutes=150), "nba": timedelta(minutes=110)}   # the earliest a game can be over
NFL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={}"
PLAYERS = "https://github.com/nflverse/nflverse-data/releases/download/players/players.parquet"
FORMAT = 5    # raise it when a report gains something, and the games still in the list get theirs written again
EVEN = .005   # a sportsbook this close to 50% leans neither way
SHOWN = 400   # games in the list the page loads
SINGLE = {"nfl": None, "nba": ("PTS", "REB", "AST", "3PM", "STL", "BLK")}   # NBA sums like points + rebounds repeat the others, so they are left out
MAIN = {"nfl": {"PASSY": 100, "RUSHY": 30, "RECY": 30}, "nba": {"PTS": 12, "REB": 6, "AST": 5}}   # props that can be a best or worst call, and the least projection for a best one
CALLS = 3
LEANS = 5
WORD = {"PASSY": "passing yards", "CMP": "completions", "ATT": "pass attempts", "PASSTD": "passing TDs", "INT": "interceptions", "RUSHY": "rushing yards", "RUSH": "carries", "RECY": "receiving yards", "REC": "catches",
        "PTS": "points", "REB": "rebounds", "AST": "assists", "3PM": "3-pointers", "STL": "steals", "BLK": "blocks"}
TEAM = {"nfl": {"PLAYS": "ran {} play", "PASSY": "had {} passing yard", "ATT": "threw {} pass", "RUSHY": "had {} rushing yard", "RUSH": "had {} carry", "SACK": "took {} sack", "TO": "had {} turnover", "FD": "had {} first down"},
        "nba": {"FGA": "took {} shot", "3PA": "took {} three", "3PM": "made {} three", "FTA": "took {} free throw", "REB": "had {} rebound", "AST": "had {} assist", "TOV": "had {} turnover"}}


# ---- what happened

def plain(name):
    import unicodedata
    text = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", text))


def whole(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


BOX = {"passing": {"passingYards": "PASSY", "passingTouchdowns": "PASSTD", "interceptions": "INT"}, "rushing": {"rushingAttempts": "RUSH", "rushingYards": "RUSHY", "rushingTouchdowns": "RUSHTD", "longRushing": "LONGRUSH"},
       "receiving": {"receptions": "REC", "receivingYards": "RECY", "receivingTouchdowns": "RECTD", "longReception": "LONGREC", "receivingTargets": "TGT"}, "kicking": {"totalKickingPoints": "KPTS"}}
NFL_STATS = ("PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSH", "RUSHY", "RUSHTD", "LONGRUSH", "REC", "RECY", "RECTD", "LONGREC", "TGT", "FGM", "KPTS")


def nfl_box(s):
    """{side: {ESPN id: (name, stats)}} for everyone in ESPN's box score, defenders included."""
    side = {c["team"]["id"]: c["homeAway"] for c in s["header"]["competitions"][0]["competitors"]}
    out = {"home": {}, "away": {}}
    for team in s["boxscore"].get("players", []):
        for group in team["statistics"]:
            for a in group["athletes"]:
                name, stats = out[side[team["team"]["id"]]].setdefault(str(a["athlete"]["id"]), (a["athlete"]["displayName"], dict.fromkeys(NFL_STATS, 0)))
                v = dict(zip(group["keys"], a.get("stats") or []))
                stats.update({ours: whole(v.get(k)) for k, ours in BOX.get(group["name"], {}).items()})
                if group["name"] == "passing":
                    stats["CMP"], stats["ATT"] = map(whole, v["completions/passingAttempts"].split("/"))
                if group["name"] == "kicking":
                    stats["FGM"] = whole(v["fieldGoalsMade/fieldGoalAttempts"].split("/")[0])
    return out


def first_scorer(s):
    """The name of who scored the first touchdown, None if nobody did, or "unknown" when ESPN's text can't be read."""
    first = next((x for x in s.get("scoringPlays", []) if (x.get("scoringType") or {}).get("name") == "touchdown"), None)
    if not first:
        return None
    found = re.match(r"(.+?) -?\d+ (?:Yd|Yrd|Yard)", first["text"])
    return found[1] if found else "unknown"


def final_box(people, zeros):
    """{side: [[our id or None, name, {stat: value}]]}. Only numbers other than zero are kept, and players with none who aren't ours are left out."""
    slim = {w: [[who, name, {k: v for k, v in got.items() if v}] for who, name, got in l.values()] for w, l in people.items()}
    return {w: [x for x in l if x[0] or x[2]] + zeros[w] for w, l in slim.items()}


def periods(head):
    """{side: points in each quarter and overtime}."""
    return {c["homeAway"]: [whole(x.get("displayValue")) for x in c.get("linescores", [])] for c in head["competitors"]}


def closing(s):
    """DraftKings' last lines before the game, which ESPN keeps in the summary of a finished game. None when it has none."""
    return picks.parse_odds({"items": s.get("pickcenter")})


def nfl_happened(s, main, espn_ids, dressed):
    """What the report needs from ESPN's summary. espn_ids: {ESPN id: gsis id}. dressed: ESPN ids that played, or None if not known."""
    head = s["header"]["competitions"][0]
    score = {c["homeAway"]: int(c["score"]) for c in head["competitors"]}
    box, ours = nfl_box(s), {p["id"]: p for p in main["players"]}
    names = {}
    for p in main["players"]:
        names.setdefault((p["team"], plain(p["name"])), []).append(p["id"])
    stats, played, seen, zeros = {}, set(), {}, {"home": [], "away": []}
    for side, people in box.items():
        for espn, (name, got) in people.items():
            seen.setdefault(side, set()).add(plain(name))
            got["TD"] = got["RUSHTD"] + got["RECTD"]
            same = names.get((side, plain(name)), [])
            who = espn_ids.get(espn) if espn_ids.get(espn) in ours else same[0] if len(same) == 1 else None
            if who:
                played.add(who)
                stats |= {(who, k): v for k, v in got.items()}
            people[espn] = who, name, got
    # Someone who played without touching the ball isn't in the box score. That is a zero, not a void bet.
    for espn in dressed or ():
        who = espn_ids.get(espn)
        if who in ours and who not in played:
            played.add(who)
            stats |= {(who, k): 0 for k in (*NFL_STATS, "TD")}
            zeros[ours[who]["team"]].append([who, ours[who]["name"], {}])
    scorer = first_scorer(s)
    if scorer not in (None, "unknown"):
        same = [i for side in ("home", "away") for i in names.get((side, plain(scorer)), [])]
        scorer = same[0] if len(same) == 1 else f"other|{scorer}"
    side = {c["team"]["id"]: c["homeAway"] for c in head["competitors"]}
    team = {}
    for t in s["boxscore"].get("teams", []):
        v, w = {x["name"]: x["displayValue"] for x in t["statistics"]}, side[t["team"]["id"]]
        team[w] = {"PLAYS": whole(v.get("totalOffensivePlays")), "FD": whole(v.get("firstDowns")), "TO": whole(v.get("turnovers")), "RUSH": whole(v.get("rushingAttempts")), "RUSHY": whole(v.get("rushingYards")),
                   "SACK": whole((v.get("sacksYardsLost") or "").split("-")[0]), "ATT": sum(x["ATT"] for *_, x in box[w].values()), "PASSY": sum(x["PASSY"] for *_, x in box[w].values())}
    return {"truth": grade.Truth(score["home"], score["away"], stats, played, scorer), "team": team, "seen": seen, "minutes": {}, "box": final_box(box, zeros), "periods": periods(head), "closing": closing(s)}


def read_nfl(row, main, ids):
    from sim.ingest import live
    from sim.ingest.nflverse import get
    s = json.loads(get(NFL.format(row["espn"]))[0])
    if not s["header"]["competitions"][0]["status"]["type"]["completed"]:
        return None
    try:
        sheet = live.parse_sheet(live.read_sheet(row["espn"]))
    except Exception as e:   # then a player without a single stat stays ungraded until the official stats
        print(f"{row['game']}: who dressed is not known: {e}")
        sheet = None
    return nfl_happened(s, main, ids(), sheet and {p for w in sheet.values() for p in w["in"]})


def nba_happened(s, main):
    from nba import feed
    from nba.backtest import actual
    from nba.record import STATS
    head = s["header"]["competitions"][0]
    score = {c["homeAway"]: int(c["score"]) for c in head["competitors"]}
    side, stats, minutes, seen, team, box = {int(c["team"]["id"]): c["homeAway"] for c in head["competitors"]}, {}, {}, {}, {}, {}
    for t, rows in feed.box_rows(s).items():
        rows = [r for r in rows if r["minutes"] > 0]
        for r in rows:
            who = str(r["player"])
            minutes[who] = r["minutes"]
            seen.setdefault(side[t], set()).add(plain(r["name"]))
            stats |= {(who, k): actual(r, k) for k in STATS}
        box[side[t]] = [[str(r["player"]), r["name"], {k: v for k, v in {"MIN": int(r["minutes"]), "TOV": r["tov"], **{k: actual(r, k) for k in SINGLE["nba"]}}.items() if v}] for r in rows]
        add = lambda *k: sum(r[x] for r in rows for x in k)
        team[side[t]] = {"FGA": add("two_a", "three_a"), "3PA": add("three_a"), "3PM": add("three_m"), "FTA": add("fta"), "AST": add("ast"), "TOV": add("tov"), "REB": add("orb", "drb")}
    return {"truth": grade.Truth(score["home"], score["away"], stats, set(minutes)), "team": team, "seen": seen, "minutes": minutes, "box": box, "periods": periods(head), "closing": closing(s)}


def read_nba(row, main, ids):
    from nba import feed
    s = feed.ask(f"{feed.SITE}summary?event={row['espn']}")
    return nba_happened(s, main) if s["header"]["competitions"][0]["status"]["type"]["completed"] else None


def official(league, game, home=HOME):
    """The graded rows of one game, once picks/grade.py has them."""
    return [x for (g, _), x in grade.read_results(home, league).items() if g == game]


def correct(happened, rows):
    """Puts the official player numbers in place of ESPN's, so the report and the track record can't disagree."""
    t, box = happened["truth"], {who: got for l in happened["box"].values() for who, _, got in l if who}
    for x in rows:
        if x["kind"] == "prop":
            _, who, stat = x["id"].split("|")
            if x["result"] == "void":
                t.stats.pop((who, stat), None)
                t.played.discard(who)
            else:
                t.stats[who, stat] = int(float(x["actual"]))
                t.played.add(who)
                if who in box:
                    box[who][stat] = t.stats[who, stat]


# ---- numbers

def share(d, low=-math.inf, high=math.inf):
    """How many of the sims landed from low to high, both included."""
    return sum(n for i, n in enumerate(d["n"]) if low <= d["from"] + i <= high) / sum(d["n"])


def inside(d, v):
    return d["q"][0] <= v <= d["q"][4]


def span(d, v):
    return {"said": round(d["mean"], 1), "low": d["q"][0], "high": d["q"][4], "actual": v}


def amount(v):
    return f"{v:.0f}" if abs(v) >= 10 else f"{v:.1f}".removesuffix(".0")


def percent(p):
    return "under 1%" if p < .01 else "over 99%" if p > .99 else f"{p * 100:.0f}%"


def count(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def did(words, n):
    """"had {} carry" with 2 gives "had 2 carries"."""
    more = re.sub(r"y$", "ie", words) if words.endswith("carry") else words + "e" if words.endswith("pass") else words
    return words.format(n) if n == 1 else more.format(n) + "s"


def listed(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def props(main, saved, t):
    """Every prop with a line whose player played, next to what he did."""
    people, out = {p["id"]: p for p in main["players"]}, []
    for x in picks.rows_of(saved):
        d = people.get(x["player"], {}).get("stats", {}).get(x["stat"]) if x["kind"] == "prop" else None
        if not d:
            continue
        actual, result = grade.settle(x, t)
        if result == "void":
            continue
        book, (lean, expected) = book_lean(x), our_lean(x)
        lean["result"] = outcome(lean["side"], x["side"], result)
        if book and book["side"] != "even":
            book["result"] = outcome(book["side"], x["side"], result)
        out.append({"id": x["player"], "name": x["name"], "team": people[x["player"]]["team"], "stat": x["stat"], "side": x["side"], "line": x["line"], **span(d, actual), "result": result, "lean": lean, "book": book, "rank": x["rank"],
                    "in": inside(d, actual), "aim": share(d, d["q"][0], d["q"][4]), "chance": expected})
    return out


def book_lines(saved, last):
    """The sportsbook's spread, total and moneyline for the page, with prices for both sides where we have them.

    The ones saved with our picks come first. ESPN's closing lines stand in only for a game whose prices were never saved.
    """
    out, sides = dict.fromkeys(("spread", "total", "home_spread", "away_spread", "over", "under", "home", "away")), {"over": "under", "under": "over", "home": "away", "away": "home"}
    for x in picks.rows_of(saved):
        if x["kind"] in ("spread", "total", "winner"):
            end = "_spread" if x["kind"] == "spread" else ""
            out[x["side"] + end], out[sides[x["side"]] + end] = x["price"], x["other"]
            if x["kind"] == "spread":
                out["spread"] = x["line"] if x["side"] == "home" else -x["line"]
            if x["kind"] == "total":
                out["total"] = x["line"]
    use = last if last and picks.fair(out["home"], out["away"]) is None else None
    out = {k: use[k] for k in out} if use else out
    chance = picks.fair(out["home"], out["away"])
    return out | {"chance": chance and round(chance, 4), "source": "closing" if use else "saved"}


FLIP = {"over": "under", "under": "over"}


def our_lean(x):
    """The side the simulator on its own made likelier. It can differ from the saved pick: an NBA pick is the side that looked better than its price."""
    same = x["sim"] >= .5
    fair = x["win"] / (x["win"] + x["lose"])
    return {"side": x["side"] if same else FLIP[x["side"]], "chance": round(max(x["sim"], 1 - x["sim"]), 4)}, fair if same else 1 - fair


def outcome(side, pick, result):
    """How a side did, given how the pick on the same line did."""
    return result if side == pick or result == "push" else "lost" if result == "won" else "won"


def book_lean(x):
    """The side the sportsbook's prices make likelier: {side, chance, result}, with its cut removed. Side is "even" when neither is.

    None unless it had a price on both sides. With one price its cut is a guess, and with none a line says nothing about which side it likes.
    """
    if x["book"] is None or not picks.is_price(x["price"]) or not picks.is_price(x["other"]):
        return None
    if abs(x["book"] - .5) < EVEN:
        return {"side": "even", "chance": .5, "result": None}
    return {"side": x["side"] if x["book"] > .5 else FLIP[x["side"]], "chance": round(max(x["book"], 1 - x["book"]), 4)}


def leans(main, saved, t):
    """Our five biggest prop leans before the game and how each ended: the first five of the saved list, with the ranks they were saved with.

    A game whose picks were rebuilt has no saved list, so the same rule is run on its numbers from before the game. Results play no part in
    the choice: a player who didn't play keeps his place.
    """
    people, rows = {p["id"]: p for p in main["players"]}, [x for x in picks.rows_of(saved) if x["kind"] == "prop"]
    ranked = sorted((x for x in rows if x["rank"]), key=lambda x: x["rank"]) if saved["how"] == "live" else picks.biggest(rows, saved["league"] == "nba")
    out = []
    for x in ranked[:LEANS]:
        actual, result = grade.settle(x, t)
        out.append({"id": x["player"], "name": x["name"], "team": people[x["player"]]["team"], "stat": x["stat"], "side": x["side"], "line": x["line"], "said": round(x["mean"], 1), "chance": x["sim"], "book": x["book"], "price": x["price"],
                    "actual": None if result == "void" else actual, "result": result})
    return out


def tally(rows):
    """Counts over all props. `expected` is what our own chances add up to."""
    decided = [x for x in rows if x["result"] != "push"]
    both = [x for x in decided if x["book"] and x["book"]["result"]]
    ours, book = [abs(x["said"] - x["actual"]) for x in rows], [abs(x["line"] - x["actual"]) for x in rows]
    return {"n": len(rows), "in": sum(x["in"] for x in rows), "in_expected": round(sum(x["aim"] for x in rows), 1), "decided": len(decided), "right": sum(x["lean"]["result"] == "won" for x in decided), "right_expected": round(sum(x["chance"] for x in decided), 1),
            "closer": sum(a < b for a, b in zip(ours, book)), "line_closer": sum(b < a for a, b in zip(ours, book)),
            "book_lean": {"n": len(both), "right": sum(x["book"]["result"] == "won" for x in both), "ours": sum(x["lean"]["result"] == "won" for x in both)}}


def calls(rows, league):
    """(best, worst): the props nearest to our projection for the width of the range, and those furthest outside the range. One per player."""
    main = MAIN[league]
    off = lambda x: abs(x["actual"] - x["said"]) / max(1, x["high"] - x["low"])

    def top(l):
        out = {}
        for x in l:
            out.setdefault(x["id"], x)
        return list(out.values())[:CALLS]
    mine = sorted((x for x in rows if x["stat"] in main), key=off)
    best = top(x for x in mine if x["said"] >= main[x["stat"]] and x["in"])
    return best, top(x for x in reversed(mine) if not x["in"] and max(x["said"], x["actual"]) >= main[x["stat"]])


# ---- notes

RATE = {"PASSY": ("ATT", "threw", "time", "the number of throws", "yards per throw"), "RUSHY": ("RUSH", "carried", "time", "the number of carries", "yards per carry"), "RECY": ("TGT", "was thrown", "pass", "the number of targets", "yards per target")}


def why(x, main, happened, league):
    """Whether a miss came from how much work a player got or from what came of it. Empty when we can't tell."""
    p, t = next(p for p in main["players"] if p["id"] == x["id"]), happened["truth"]
    if league == "nba":
        need, work, verb, one, did, rate = (p.get("minutes") or {}).get("projected"), happened["minutes"].get(x["id"]), "played", "minute", "playing time", f"{WORD[x['stat']]} per minute"
    else:
        by, verb, one, did, rate = RATE[x["stat"]]
        need, work = p["stats"].get(by, {}).get("mean"), t.stats.get((x["id"], by))
    if not need or work is None:
        return ""
    said = f"{x['name']} had {count(x['actual'], WORD[x['stat']].removesuffix('s'), WORD[x['stat']])}. We expected {amount(x['said'])}. "
    if work <= 0 or x["actual"] <= 0:
        return said + f"{x['name']} {verb} {count(int(work), one, 'passes' if one == 'pass' else None)}. We expected {amount(need)}."
    volume, made = math.log(work / need), math.log(x["actual"] / work / (x["said"] / need))
    up, d = x["actual"] > x["said"], 2 if league == "nba" else 1
    each = f"{rate} ({x['actual'] / work:.{d}f} against our {x['said'] / need:.{d}f})"
    more = f"{did} ({work:.0f} against our {amount(need)})"
    # Only a cause that pushed the same way as the miss explains it.
    a, b = (abs(v) if (v > 0) == up else 0 for v in (volume, made))
    return said + ("Most of the miss came from " + more if a > 2 * b else "Most of the miss came from " + each if b > 2 * a else f"The miss came from both {more} and {each}") + "."


def a_chance(p):
    text = percent(p)
    return f"{'an' if re.match(r'8|11%|18%|under|over', text) else 'a'} {text} chance"


def notes(main, saved, happened, rows, worst, league):
    """[title, text] pairs. Each states something counted from the files, never a guess about why a game went as it did.

    Short sentences with one idea each, and real numbers instead of words like "about what we expected" (Dean's ask)."""
    m, t, out = main["meta"], happened["truth"], []
    H, A, margin, total = m["home"]["name"], m["away"]["name"], t.home - t.away, t.home + t.away
    won = "home" if margin > 0 else "away"
    if margin:
        d = main["margin"]
        big = share(d, low=margin) if margin > 0 else share(d, high=margin)
        out.append(["The winner", f"We gave the {m[won]['name']} {a_chance(main['win'][won])} to win. They won by {abs(margin)}. A win by {abs(margin)} or more came up in {percent(big)} of our sims."])
    else:
        out.append(["The winner", f"The game ended in a tie. That happened in {percent(main['win']['tie'])} of our sims."])
    d = main["total"]
    low = total < d["mean"]
    tail = share(d, high=total) if low else share(d, low=total)
    out.append(["Scoring", f"The teams scored {total} points. We expected {amount(d['mean'])}. A total of {total} or {'less' if low else 'more'} came up in {percent(tail)} of our sims{', so this was an unusual game for us' if tail < .1 else ''}."])
    if len(happened["periods"]["home"]) > 4:
        out.append(["Overtime", f"The game went to overtime. That adds to everyone's numbers. It happened in {percent(main['win']['overtime'])} of our sims."])
    # Team numbers outside the range, the most surprising first. Attempts and yards of one kind go together, so a team gets one of each kind.
    odd = []
    for w in ("away", "home"):
        for k, word in TEAM[league].items():
            d, v = main["team"][w].get(k), happened["team"].get(w, {}).get(k)
            if d and v is not None and not inside(d, v):
                odd.append((min(share(d, high=v), share(d, low=v)), f"The {m[w]['name']} {did(word, v)}. We expected {amount(d['mean'])}, with an 80% range of {d['q'][0]} to {d['q'][4]}."))
    n = sum(1 for w in ("away", "home") for k in TEAM[league] if k in main["team"][w] and k in happened["team"].get(w, {}))
    if odd:
        out.append(["Team numbers", "\n".join([text for _, text in sorted(odd)[:3]] + [f"{n - len(odd)} of the {n} team numbers we checked landed in our 80% ranges."])])
    elif n:
        out.append(["Team numbers", f"All {n} team numbers we checked landed in our 80% ranges."])
    if text := "\n".join(filter(None, (why(x, main, happened, league) for x in worst))):
        out.append(["The biggest player misses", text])
    # Who was listed out before the game but shows up in the box score.
    gone = {w: (m.get("inactives") or {}).get(w, []) if league == "nfl" else [o["name"] for o in m.get("out", []) if o["team"] == w] for w in ("away", "home")}
    wrong = [f"{n} ({m[w]['abbr']})" for w in gone for n in gone[w] if plain(n) in happened["seen"].get(w, ())]
    if wrong:
        out.append(["Wrong absences", f"{listed(wrong)} played after being listed as out. Our run left {'that player' if len(wrong) == 1 else 'them'} out."])
    missing = sorted({x["name"] for x in picks.rows_of(saved) if x["kind"] == "prop" and x["player"] not in t.played})
    if missing:
        out.append(["Didn't play", f"{listed(missing)} had a line but no result in the box score. We left {'that player' if len(missing) == 1 else 'them'} out of the counts."])
    td = sorted((x for x in picks.rows_of(saved) if x["kind"] == "first_td"), key=lambda x: -x["sim"])
    if td and t.first != "unknown":
        i = next((i for i, x in enumerate(td) if x["player"] == t.first), None)
        out.append(["First touchdown", "Nobody scored a touchdown." if t.first is None else f"{td[i]['name']} scored it. We gave that {a_chance(td[i]['sim'])}. That was number {i + 1} of the {len(td)} players on our list." if i is not None
                    else f"{t.first.removeprefix('other|') if t.first.startswith('other|') else 'A player'} scored it. That player wasn't on our list."])
    over, decided = sum(x["actual"] > x["line"] for x in rows), sum(x["actual"] != x["line"] for x in rows)
    if decided:
        out.append(["Overs and unders", f"Overs won {over} of {decided} props in this game."])
    return out


def headline(main, t):
    """What we picked and whether it was right, in one sentence. The page adds the score and the one we expected."""
    liked = "home" if main["win"]["home"] >= main["win"]["away"] else "away"
    end = "the game ended in a tie" if t.home == t.away else "they won" if (t.home > t.away) == (liked == "home") else "they lost"
    return f"We picked the {main['meta'][liked]['name']} to win and {end}."


# ---- one report

def report(row, main, saved, happened, at, graded=()):
    league = saved["league"]
    if saved["as_of"] != main["meta"]["as_of"] or utc(main["meta"]["as_of"]) >= utc(saved["kickoff"]):
        raise ValueError(f"{row['game']}: the game file and the saved picks are not from the same run before the game")
    t = happened["truth"]
    correct(happened, graded)
    every = props(main, saved, t)
    rows = [x for x in every if not SINGLE[league] or x["stat"] in SINGLE[league]]
    best, worst = calls(rows, league)
    bets = []
    for x in picks.rows_of(saved):
        if x["kind"] in ("spread", "total", "winner"):
            actual, result = grade.settle(x, t)
            bets.append({k: x[k] for k in ("kind", "side", "line", "price")} | {"book": x["book"] if picks.is_price(x["price"]) and picks.is_price(x["other"]) else None, "chance": round(x["win"] / (x["win"] + x["lose"]), 4), "result": result})
    m, slim = main["meta"], lambda l: [{k: v for k, v in x.items() if k not in ("aim", "chance")} for x in l]
    liked = "home" if main["win"]["home"] >= main["win"]["away"] else "away"
    return {"schema": 1, "sample": False, "league": league, "game": row["game"], "espn": row["espn"], "kickoff": saved["kickoff"], "as_of": m["as_of"], "sims": m["sims"], "how": saved["how"], "built": iso(at), "source": "official" if graded else "espn",
            "home": m["home"], "away": m["away"], "final": {"home": t.home, "away": t.away, "overtime": len(happened["periods"]["home"]) > 4}, "headline": headline(main, t),
            "favorite": {"side": liked, "chance": main["win"][liked], "won": None if t.home == t.away else (t.home > t.away) == (liked == "home")},
            "score": {**{w: span(main["score"][w], v) for w, v in (("away", t.away), ("home", t.home))}, "total": span(main["total"], t.home + t.away)}, "lines": book_lines(saved, happened.get("closing")), "bets": bets, "props": tally(rows) if rows else None,
            "leans": leans(main, saved, t), "best": slim(best), "worst": slim(worst), "team": {w: {k: span(main["team"][w][k], v) for k, v in happened["team"].get(w, {}).items() if k in main["team"][w]} for w in ("away", "home")}, "box": happened["box"], "periods": happened["periods"], "notes": notes(main, saved, happened, rows, worst, league), "players": slim(rows)}


# ---- files

def folder(league, sites=SITES):
    return sites[league] / "reports"


def due(league, at, sites=SITES, home=HOME):
    """List rows of games that are probably over and have no report, an older kind of report, or official stats that their report doesn't use yet."""
    done = {g["game"]: g["source"] if g.get("format") == FORMAT else "old" for g in picks.load(folder(league, sites) / "index.json", {"games": []})["games"]}
    over = [r for r in picks.load(sites[league] / "index.json", {"games": []})["games"] if utc(r["kickoff"]) + OVER[league] < at]
    waiting = [r for r in over if done.get(r["game"]) == "espn"] if league == "nfl" else []
    graded = {g for g, _ in grade.read_results(home, league)} if waiting else set()
    return [r for r in over if done.get(r["game"], "old") == "old"] + [r for r in waiting if r["game"] in graded]


def saved_picks(league, row, home=HOME):
    f = next((home / league).glob(f"*-wk*/{row['game']}.json"), None)
    return picks.load(f) if f else None


def make(at, sites=SITES, home=HOME, read=None):
    """{league: [report]} for everything that is due and really over."""
    read, out, known = read or {"nfl": read_nfl, "nba": read_nba}, {}, {}

    def ids():
        if not known:
            import io
            import polars as pl
            from sim.ingest.nflverse import get
            known.update({str(a): b for a, b in pl.read_parquet(io.BytesIO(get(PLAYERS)[0]), columns=["espn_id", "gsis_id"]).drop_nulls().iter_rows()})
        return known
    failed = []
    for league in sites:
        for row in due(league, at, sites, home):
            saved = saved_picks(league, row, home)
            if not saved:
                print(f"{row['game']}: no saved picks, so no report")
                continue
            try:
                main = picks.load(sites[league] / row["file"])
                happened = read[league](row, main, ids)
                if happened:
                    out.setdefault(league, []).append(report(row, main, saved, happened, at, official(league, row["game"], home) if league == "nfl" else ()))
            except Exception:   # one unreadable game must not hold up the others
                traceback.print_exc()
                failed.append(row["game"])
    return out, failed


def write(reports, sites=SITES):
    dump = lambda f, d: f.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    for league, new in reports.items():
        to = folder(league, sites)
        to.mkdir(parents=True, exist_ok=True)
        games = {g["game"]: g for g in picks.load(to / "index.json", {"games": []})["games"]}
        for r in new:
            dump(to / f"{r['game']}.json", r)
            games[r["game"]] = {k: r[k] for k in ("game", "espn", "kickoff", "home", "away", "final", "headline", "source")} | {"format": FORMAT, "file": f"reports/{r['game']}.json"}
        dump(to / "index.json", {"schema": 1, "sample": False, "games": sorted(games.values(), key=lambda g: (g["kickoff"], g["game"]), reverse=True)[:SHOWN]})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", action="store_true", help="commit to main and push")
    ap.add_argument("--anything-due", action="store_true", help="only say whether there is work, for the workflow")
    a = ap.parse_args()
    at = picks.now()
    if a.anything_due:
        return print(f"work={'true' if any(due(l, at) for l in SITES) else 'false'}")
    if a.publish:
        from sim.live import only_in_actions, publish, sync
        only_in_actions()
        sync()
    new, failed = make(at)
    n = sum(map(len, new.values()))
    print(f"{count(n, 'report')} written: {', '.join(r['game'] for l in new.values() for r in l) or 'no game has finished since the last look'}")
    if n:
        change = lambda: write(new)
        publish(f"Add model reports for {count(n, 'finished game')}", change, ("data/sim/reports", "data/sim-nba/reports")) if a.publish else change()
    if failed:
        raise SystemExit(f"no report for {', '.join(failed)}")


if __name__ == "__main__":
    main()
