"""The one shape for a sportsbook line or price, for both simulators. CONTRACT.md explains it. Standard library only, no requests.

A record is one book's one market for one subject, as read at one moment. It holds what the book offered and nothing a model said.
"""
from datetime import timedelta

from sim.timeutil import utc

SCHEMA = "quote/1"
# Our market keys, named as DraftKings writes them. The first block must match NAMES in odds.js.
PROPS = {"PASSY": "Pass Yards", "CMP": "Completions", "ATT": "Pass Attempts", "PASSTD": "Pass TDs", "INT": "Interceptions", "RUSHY": "Rush Yards",
         "RUSH": "Rush Attempts", "LONGRUSH": "Longest Rush", "RUSHTD": "Rush TDs", "RECY": "Receiving Yards", "REC": "Receptions",
         "LONGREC": "Longest Reception", "RECTD": "Receiving TDs", "TD": "Anytime TD", "FGM": "FG Made", "KPTS": "Kicking Points",
         "PTS": "Points", "REB": "Rebounds", "AST": "Assists", "3PM": "Threes", "PRA": "Pts + Reb + Ast", "P+R": "Pts + Reb",
         "P+A": "Pts + Ast", "R+A": "Reb + Ast", "STL": "Steals", "BLK": "Blocks", "S+B": "Steals + Blocks", "TOV": "Turnovers"}
OTHER = {"ML": "Moneyline", "SPREAD": "Spread", "TOTAL": "Total", "FIRST_TD": "First TD Scorer", "FIRST_BASKET": "First Basket",
         "DOUBLE_DOUBLE": "Double-Double"}
MARKETS = {**PROPS, **OTHER}
PERIODS = ("game", "1H", "2H", "1Q", "2Q", "3Q", "4Q")
PAIRS = ({"over", "under"}, {"home", "away"}, {"yes", "no"})
SOURCES = ("espn", "the-odds-api", "nflverse", "propline")
FLAGS = ("after_start", "stale", "one_sided", "sides_inferred", "unmatched", "closing_unproven", "no_read_time", "synthetic")
# Proposed limits on the age of a read, to be tuned once the update job's real timing is known.
STALE, STALE_NEAR, NEAR = timedelta(hours=6), timedelta(minutes=90), timedelta(hours=2)


def is_price(v):
    return type(v) is int and abs(v) >= 100


def implied(price):
    return -price / (100 - price) if price < 0 else 100 / (100 + price)


def fair(record):
    """{side: chance with the book's cut removed}, or None unless the record has both sides of a pair, priced, at one line."""
    outcomes = {o["side"]: o for o in record["outcomes"]}
    if len(record["outcomes"]) != 2 or set(outcomes) not in PAIRS or not all(is_price(o["price"]) for o in outcomes.values()):
        return None
    a, b = (o["line"] for o in outcomes.values())
    if record["market"] == "SPREAD":
        if a is None or b is None or a != -b:
            return None
    elif a != b:
        return None
    chances = {side: implied(o["price"]) for side, o in outcomes.items()}
    return {side: p / sum(chances.values()) for side, p in chances.items()}


def age_flags(record, at):
    """The flags that depend on when the record is used. `at` is the consumer's as-of time."""
    when = record["source_updated_utc"] or record["retrieved_utc"]
    if not when:
        return []
    start, read, at = utc(record["event"]["start_utc"]), utc(when), utc(at)
    flags = []
    if read >= start:
        flags.append("after_start")
    if min(at, start) - read > (STALE_NEAR if start - at <= NEAR else STALE):
        flags.append("stale")
    return flags


def usable(record, at):
    """Whether a pregame run dated `at` may use it: read by then, before the start, fresh, and matched to a subject."""
    if not record["retrieved_utc"] or utc(record["retrieved_utc"]) > utc(at):
        return False
    return not {"after_start", "stale", "unmatched"} & {*record["flags"], *age_flags(record, at)}


def problems(record):
    """What is wrong with a record. An empty list means it follows the contract."""
    out = []
    need = {"schema", "sport", "event", "subject", "market", "name", "raw_key", "alternate", "period", "settlement", "book", "open_line",
            "outcomes", "source", "source_updated_utc", "retrieved_utc", "snapshot", "flags"}
    if set(record) != need:
        return [f"fields missing or unknown: {sorted(need ^ set(record))}"]
    if record["schema"] != SCHEMA or record["sport"] not in ("nfl", "nba"):
        out.append("schema or sport")
    if record["market"] not in MARKETS or record["name"] != MARKETS.get(record["market"]):
        out.append("market or name")
    if record["period"] not in PERIODS or record["source"] not in SOURCES or set(record["flags"]) - set(FLAGS):
        out.append("period, source or flags")
    if not record["event"].get("id") or not record["event"].get("start_utc") or not (record["retrieved_utc"] or "no_read_time" in record["flags"]) or not record["snapshot"]:
        out.append("event, retrieval time or snapshot")
    subject = record["subject"]
    if subject.get("type") not in ("player", "team", "game"):
        out.append("subject type")
    elif subject["type"] != "game" and not subject.get("id") and not subject.get("ids", {}).get("gsis") and "unmatched" not in record["flags"]:
        out.append("a subject without an id must be flagged unmatched")
    if not record["outcomes"]:
        out.append("no outcomes")
    for o in record["outcomes"]:
        if set(o) != {"side", "line", "price"} or o["side"] not in set().union(*PAIRS):
            out.append("outcome shape")
        elif o["price"] is not None and not is_price(o["price"]):
            out.append("price")   # missing is null, never 0 and never an assumed -110
    return out
