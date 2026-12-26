"""The readers on the site's real saved files: the simulators get the same lines and prices from records as from the files themselves."""
import json

from feeds import contract, saved
from nba import feed
from nba.export import book_line
from sim.export.__main__ import book_lines
from sim.ingest.ids import normalize, team as nflverse_team
from sim.timeutil import iso, utc

GAMES = saved.schedule()
PROPS = json.loads((saved.ROOT / "data" / "props.json").read_text(encoding="utf-8"))
BOARD = {"updated": "2030-01-06T15:00:00Z", "games": {"1": {"lg": "nfl", "at": "2030-01-06T18:00Z", "lines": [
    {"id": "7", "name": "A B Jr.", "team": "LAR", "stat": "REC", "line": None, "open": 4.5, "over": None, "under": None, "alts": [[5, -110]],
     "moves": [["2030-01-05T12:00:00Z", 4.5, -130, 100], ["2030-01-06T12:00:00Z", 5.5, None, None]]}]}}}


def nfl_games(props):
    return {e: g for e, g in props["games"].items() if g["lg"] == "nfl"}


def straight(espn, players, abbr, at, props):
    """The NFL simulator's own reader from before it used records, kept as the reference."""
    ids, out, missed = {(abbr[p["team"]], normalize(p["name"])): p["id"] for p in players}, {}, set()
    for x in props["games"].get(espn, {}).get("lines", []):
        seen = [m for m in x["moves"] if utc(m[0]) <= at and m[1] is not None]
        who = ids.get((nflverse_team(x["team"]), normalize(x["name"])))
        if not who:
            missed.add(x["name"])
        elif seen:
            t, value, over, under = seen[-1]
            out[who, x["stat"]] = {"value": value, "open": x.get("open"), "at": iso(utc(t)), "book": "DraftKings", "price": [over, under] if over and under else None}
    return out, sorted(missed)


def check_nfl(props):
    for espn, game in nfl_games(props).items():
        # Our players, as the simulator would have them: one for each name and team on the board.
        people = sorted({(x["name"], nflverse_team(x["team"])) for x in game["lines"]})
        abbr = {team: team for _, team in people}
        players = [{"id": f"p{i}", "name": name, "team": team} for i, (name, team) in enumerate(people[1:])]  # one left out, to be reported missed
        times = sorted({m[0] for x in game["lines"] for m in x["moves"]})
        for at in map(utc, ["2020-01-01T00:00:00Z", *times, game["at"]]):
            assert book_lines(espn, players, abbr, at, path=_Saved(props)) == straight(espn, players, abbr, at, props)


class _Saved:
    """Stands in for a path, so book_lines can read a made-up board."""
    def __init__(self, data):
        self.data = data

    def exists(self):
        return True

    def read_text(self, encoding):
        return json.dumps(self.data)


def test_every_record_follows_the_contract():
    records = saved.current(PROPS, GAMES) + saved.history(PROPS, GAMES) + saved.game_lines(GAMES)
    for path in sorted((saved.ROOT / "data" / "sim" / "lines").glob("*.json")):
        records += saved.kept(json.loads(path.read_text(encoding="utf-8")), GAMES)
    assert records
    assert [(r["event"]["id"], r["market"], p) for r in records if (p := contract.problems(r))][:5] == []


def test_nfl_lines_are_the_same():
    check_nfl(PROPS)
    check_nfl(BOARD)   # a line that went, and a move without prices
    assert book_lines("no such game", [], {}, utc("2030-01-06T12:00:00Z"), path=_Saved(BOARD)) == ({}, [])


def test_nba_lines_and_prices_are_the_same():
    at, mine = feed.board()
    assert at == PROPS["updated"]
    # The NBA simulator's own reader from before it used records, kept as the reference.
    board = {int(k): {(int(x["id"]), x["stat"]): x for x in g["lines"] if str(x.get("id", "")).isdigit()} for k, g in PROPS["games"].items() if g["lg"] == "nba"}
    for game, entries in board.items():
        for key, x in entries.items():
            if x.get("line") is None and not x.get("alts"):
                continue   # nothing to read, so no record
            assert book_line(mine[game][key], at) == book_line(x, at), (game, key)
    assert sum(map(len, mine.values())) == sum(1 for e in board.values() for x in e.values() if x.get("line") is not None or x.get("alts"))


def test_a_missing_price_stays_missing():
    for r in saved.current(PROPS, GAMES) + saved.game_lines(GAMES):
        if any(o["price"] is None for o in r["outcomes"]):
            assert contract.fair(r) is None
