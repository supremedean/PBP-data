"""How big the odds database gets: bytes per tick measured on synthetic games saved through db.record and archive.write, then a forecast.

    python -m oddsdb.size      prints markdown (takes about a minute)

Every input is a named constant with where it came from. "Measured" means from the site's saved DraftKings files on 2026-12-26;
"assumed" means nobody has measured it yet.
"""
import random
import sys
import tempfile
import time
from pathlib import Path

from . import archive
from . import db as odds
from . import match as matching
from . import registry
from .quote import Look, Quote

GAMES = {"nfl": 285, "nba": 1320}            # games a year: 272 + 13 playoff; 1,230 + about 90 play-in and playoff
SEASON_MONTHS = {"nfl": 5, "nba": 6.5}       # for the busiest month in hot storage
MAIN_LINES = {"nfl": 41.8, "nba": 86.8}      # measured: main player prop lines a game
PLAYERS = {"nfl": 15.1, "nba": 13.6}         # measured: players with a prop, a game
ALTERNATES = {"nfl": 345, "nba": 717}        # alternate prop prices a game. NBA measured; NFL assumed, at NBA's 8.3 per main line
GAME_ALTERNATES = 40                         # assumed: alternate spread and total prices a game
GAME_PRICES = 6                              # moneyline, spread and total, two sides each
PERIOD_PRICES = 16                           # team totals, and 1H and 1Q moneyline, spread and total (schedule.py's "periods" group)
HOURS = {"nfl": 140, "nba": 26}              # hours a game is on the board before it starts
LIVE_HOURS = {"nfl": 3.2, "nba": 2.4}
LIVE_EVERY = 60                              # seconds
LIVE_SHARE = (0.5, 0.9)                      # assumed: share of prices that changed from one live look to the next, low and high
# Changes per price per hour, (main, alternate). Measured from saves 3.8 hours apart (NBA main 72% of prices moved, alternates 81%;
# NFL 11.4% of lines). NFL's own 0.03 counts only lines, but prices move when lines don't, so NFL's low case uses NBA's rates.
RATE_LOW = (0.19, 0.21)
RATE_HIGH_TIMES = 5                          # finer looking sees more changes
# Looks a game before the start, from schedule.py's TARGET: every minute in the last hour, 5 minutes to 6 hours, 15 minutes to a day, then hourly.
LOOKS = {s: 60 + 60 + 72 + max(HOURS[s] - 24, 0) for s in HOURS}
KEEP_DAYS = archive.KEEP_DAYS
HORIZONS = (("1 month", 1 / 12), ("1 year", 1), ("3 years", 3), ("5 years", 5), ("10 years", 10))
# name, books, main props, alternates and periods, live, request groups
SCENARIOS = (("1. Game lines, 6 books", 6, False, False, False, 1),
             ("2. + player props", 6, True, False, False, 2),
             ("3. + alternates and periods", 6, True, True, False, 4),
             ("4. Scenario 3, 15 books", 15, True, True, False, 4),
             ("5. Scenario 3 + live", 6, True, True, True, 4))
LEVELS = (3, 9, 15)

_NAMES = {"nfl": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions", "player_pass_tds", "player_rush_attempts", "player_pass_attempts",
                  "player_pass_completions", "player_anytime_td", "player_pass_interceptions"],
          "nba": ["player_points", "player_rebounds", "player_assists", "player_threes", "player_points_rebounds_assists", "player_points_rebounds",
                  "player_points_assists", "player_rebounds_assists", "player_steals", "player_blocks"]}
START = 1_798_900_000


def _price(rng, spread=15):
    p = -110 + 5 * rng.randint(-spread // 5 - 2, spread // 5 + 2)
    return p if p <= -100 else p + 200


def synth(path, league="nba", books=2, players=True, extras=True, hours=None, every=900, rates=RATE_LOW, seed=1):
    """One game saved through db.record. Returns (connection, event_ref id). The same arguments give the same prices."""
    rng = random.Random(seed)
    hours = HOURS[league] if hours is None else hours
    people = [(str(1000 + i), f"Test Player{chr(65 + i)}") for i in range(round(PLAYERS[league]))]
    db = odds.connect(Path(path))
    matcher = matching.Matcher(db, [(league, "1", "Home Club", "Away Club", "HOM", "AWY", START, "STATUS_SCHEDULED")], {(league, "HOM"): set(people)})
    # Each item is one thing that moves as a whole: [raw market, player, line, [(side, price)], is alternate]
    items = [["h2h", None, None, [("home", -150), ("away", 130)], False], ["spreads", None, -3.5, [("home", -110), ("away", -110)], False],
             ["totals", None, 44.5, [("over", -110), ("under", -110)], False]]
    if extras:
        items += [["team_totals", team, 21.5, [("over", -115), ("under", -105)], False] for team in ("home", "away")]
        for part in ("_h1", "_q1"):
            items += [["h2h" + part, None, None, [("home", -140), ("away", 120)], False], ["spreads" + part, None, -2.5, [("home", -110), ("away", -110)], False],
                      ["totals" + part, None, 22.5, [("over", -110), ("under", -110)], False]]
        items += [[name, None, base + i + 0.5, [(side, _price(rng, 300))], True] for name, base, side in (("alternate_spreads", -12, "home"), ("alternate_totals", 34, "over"))
                  for i in range(GAME_ALTERNATES // 2)]
    if players:
        names, lines = _NAMES[league], round(MAIN_LINES[league])
        mains = [(names[(i // len(people)) % len(names)], people[i % len(people)][1], rng.randint(2, 30) + 0.5) for i in range(lines)]
        items += [[m, who, None, [("yes", _price(rng, 200))], False] if m == "player_anytime_td" else
                  [m, who, line, [("over", _price(rng)), ("under", _price(rng))], False] for m, who, line in mains]
        ladders = [x for x in mains if x[0] != "player_anytime_td"]
        for i in range(ALTERNATES[league] if extras else 0):
            m, who, line = ladders[i % len(ladders)]
            items.append([m + "_alternate", who, line + 1 + i // len(ladders), [("over", _price(rng, 300))], True])
    names = [f"book{i}" for i in range(books)] if books > len(registry.BOOKS) else list(registry.BOOKS)[:books]
    db.executemany("INSERT OR IGNORE INTO book(key, name) VALUES(?,?)", [(b, b) for b in names])
    boards = {b: [[*x[:3], list(x[3]), x[4]] for x in items] for b in names}
    asked = sorted({x[0] for x in items})
    step = every
    for n in range(int(hours * 3600 // step)):
        seen = START - int(hours * 3600) + n * step
        quotes = []
        for book, board in boards.items():
            for x in board:
                if n and rng.random() < min(rates[x[4]] * step / 3600, 1):
                    x[3] = [(side, _price(rng, 300 if x[4] else 15)) for side, _ in x[3]]
                    if x[2] is not None and not x[4] and rng.random() < 0.2:
                        x[2] += rng.choice((-1, 1))
                market, who, line = x[:3]
                team = who if market == "team_totals" else None
                for side, price in x[3]:
                    shown = line if line is None or not market.startswith("spreads") or side == "home" else -line
                    quotes.append(Quote(book, market, side, price, shown, None if team else who, team, seen - rng.randint(0, 120)))
        look = Look("the-odds-api", league, "0123456789abcdef0123456789abcdef", "Home Club", "Away Club", START, seen, asked, names, quotes)
        odds.record(db, look, matcher, ms=rng.randint(150, 900), bytes=rng.randint(4000, 90000), cost=rng.randint(1, 30))
    return db, db.execute("SELECT id FROM event_ref").fetchone()[0]


def _file_size(db, path):
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path.stat().st_size


def _more_polls(db, ref, n, seed=2):
    """Poll rows as a long-watched game has them: too few in the synthetic game to measure."""
    rng = random.Random(seed)
    ask = db.execute("SELECT ask_id, at FROM poll ORDER BY at DESC LIMIT 1").fetchone()
    with odds.transaction(db):
        for i in range(n):
            odds.log_poll(db, "the-odds-api", ask[1] + 60 * (i + 1), True, ref, ask[0], ms=rng.randint(150, 900), bytes=rng.randint(4000, 90000),
                          rows=rng.randint(30, 3000), changed=rng.randint(0, 300), gone=0, cost=rng.randint(1, 30))


def measure(home, levels=LEVELS, polls=5000, **shape):
    """Real sizes for one synthetic game."""
    home = Path(home)
    path = home / "odds.db"
    empty = home / "empty.db"
    blank = odds.connect(empty)
    nothing = _file_size(blank, empty)
    blank.close()
    db, ref = synth(path, **shape)
    count = lambda t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    out = {t + "s": count(t) for t in ("tick", "selection", "poll")}
    full = _file_size(db, path)
    out["parquet"] = {}
    for level in levels:
        began = time.perf_counter()
        file = archive.write(db, ref, home / f"z{level}", level=level)
        took = time.perf_counter() - began
        out["parquet"][level] = {"bytes": file.stat().st_size, "polls": archive._polls_path(file).stat().st_size, "seconds": took}
        db.execute("DELETE FROM archive")
    archive.write(db, ref, home)
    if not archive.verify(db, ref, home):
        raise RuntimeError("the synthetic archive did not verify")
    db.execute("DELETE FROM tick")
    db.execute("VACUUM")
    no_ticks = _file_size(db, path)
    db.execute("DELETE FROM poll")
    db.execute("VACUUM")
    bare = _file_size(db, path)
    out.update(sqlite_tick=(full - no_ticks) / out["ticks"], sqlite_selection=(bare - nothing) / out["selections"])
    # Polls on their own, many of them.
    odds.log_poll(db, "the-odds-api", START, True, ref, db.execute("SELECT id FROM ask LIMIT 1").fetchone()[0])
    _more_polls(db, ref, polls)
    with_polls = _file_size(db, path)
    file = home / "polls.parquet"                # the same frame and settings archive.write uses
    archive._polls(db, ref).sort("at").write_parquet(file, compression="zstd", compression_level=archive.ZSTD)
    out.update(sqlite_poll=(with_polls - bare) / polls, parquet_poll=file.stat().st_size / (polls + 1))
    db.close()
    return out


def measurements():
    """A small game (lines only) and a large one (everything), so Parquet's per-file cost can be told from its cost per tick."""
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        return measure(a, books=6, players=False, extras=False), measure(b, books=3)


def per_tick(small, large, level=archive.ZSTD):
    """(bytes per file, bytes per further tick) in Parquet."""
    s, l = small["parquet"][level]["bytes"], large["parquet"][level]["bytes"]
    each = (l - s) / (large["ticks"] - small["ticks"])
    return max(s - each * small["ticks"], 0), each


def game(scenario, league, high, m):
    """One game's (ticks, selections, polls) in a scenario."""
    _, books, props, extras, live, groups = scenario
    times = RATE_HIGH_TIMES if high else 1
    main = GAME_PRICES + (2 * MAIN_LINES[league] if props else 0) + (PERIOD_PRICES if extras else 0)
    alternate = (ALTERNATES[league] + GAME_ALTERNATES) if extras else 0
    ticks = books * (main * (1 + RATE_LOW[0] * times * HOURS[league]) + alternate * (1 + RATE_LOW[1] * times * HOURS[league]))
    selections = books * (main + alternate)
    polls = LOOKS[league] * groups
    if live:
        looks = LIVE_HOURS[league] * 3600 / LIVE_EVERY
        ticks += selections * looks * LIVE_SHARE[high]
        polls += looks * groups
    return ticks, selections, polls


def forecast(scenario, years, high, small, large):
    """Bytes after `years`: {"sqlite", "parquet", "total", "with_backup", "retention"}."""
    file, each = per_tick(small, large)
    kept = parquet = hot = 0.0
    for league, games in GAMES.items():
        ticks, selections, polls = game(scenario, league, high, large)
        n = games * years
        parquet += n * (file + ticks * each + polls * large["parquet_poll"])
        kept += n * (selections * large["sqlite_selection"] + polls * large["sqlite_poll"])
        in_hot = min(games / SEASON_MONTHS[league] * (KEEP_DAYS + 7) / 30, n)       # the busiest month, plus a week of games not yet played
        hot += in_hot * ticks * large["sqlite_tick"]
    sqlite = kept + hot
    total = sqlite + parquet
    # archive.backup keeps 7 daily, 4 weekly and 3 monthly copies of the database.
    months = max(round(years * 12), 1)
    copies = (11 + min(3, months)) * sqlite
    return {"sqlite": sqlite, "parquet": parquet, "total": total, "with_backup": 2 * total, "retention": parquet + copies}


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if n >= 100 or unit == "B" else f"{n:.1f} {unit}"
        n /= 1000


def report(small, large):
    out = ["# Odds storage", "", "## Measured on synthetic games saved through db.record", "",
           "| | lines only, 6 books | everything, 3 books |", "|---|---|---|"]
    row = lambda name, f: out.append(f"| {name} | {f(small)} | {f(large)} |")
    row("ticks / selections / polls", lambda m: f"{m['ticks']:,} / {m['selections']:,} / {m['polls']:,}")
    row("SQLite bytes per tick (with its key)", lambda m: f"{m['sqlite_tick']:.1f}")
    row("SQLite bytes per selection (with indexes, kept forever)", lambda m: f"{m['sqlite_selection']:.0f}" if m['sqlite_selection'] >= 1 else "too few to measure")
    row("SQLite bytes per poll (with indexes, kept forever)", lambda m: f"{m['sqlite_poll']:.0f}")
    for level in small["parquet"]:
        row(f"Parquet zstd {level}: bytes per tick (write time)", lambda m, l=level: f"{m['parquet'][l]['bytes'] / m['ticks']:.2f} ({m['parquet'][l]['seconds'] * 1000:.0f} ms)")
    row("Parquet bytes per poll (over 5,000 polls)", lambda m: f"{m['parquet_poll']:.1f}")
    file, each = per_tick(small, large)
    out += ["", f"At zstd {archive.ZSTD}, a game's file costs about {human(file)} plus {each:.1f} bytes a tick.", "",
            "## Forecast, low - high", "", "This computer plus one full backup copy of the database and the archive:", "",
            "| Scenario | " + " | ".join(h for h, _ in HORIZONS) + " |", "|---|" + "---|" * len(HORIZONS)]
    cell = lambda s, y, key: f"{human(forecast(s, y, False, small, large)[key])} - {human(forecast(s, y, True, small, large)[key])}"
    out += [f"| {s[0]} | " + " | ".join(cell(s, y, "with_backup") for _, y in HORIZONS) + " |" for s in SCENARIOS]
    out += ["", "The backup drive as archive.backup fills it today (7 daily, 4 weekly and 3 monthly database copies, uncompressed, and every archive file once):", "",
            "| Scenario | " + " | ".join(h for h, _ in HORIZONS) + " |", "|---|" + "---|" * len(HORIZONS)]
    out += [f"| {s[0]} | " + " | ".join(cell(s, y, "retention") for _, y in HORIZONS) + " |" for s in SCENARIOS]
    out += ["", "After one year, on this computer:", "", "| Scenario | SQLite | Parquet |", "|---|---|---|"]
    out += [f"| {s[0]} | {cell(s, 1, 'sqlite')} | {cell(s, 1, 'parquet')} |" for s in SCENARIOS]
    out += ["", "Inputs: " + f"{GAMES['nfl']} NFL and {GAMES['nba']:,} NBA games a year; {HOURS['nfl']} and {HOURS['nba']} hours on the board; "
            f"{LOOKS['nfl']} and {LOOKS['nba']} looks a game per request group; {RATE_LOW[0]} to {RATE_LOW[0] * RATE_HIGH_TIMES:.2f} changes per price per hour "
            f"(alternates {RATE_LOW[1]} to {RATE_LOW[1] * RATE_HIGH_TIMES:.2f}); NFL alternates, game alternates and the live change share are assumed. "
            "Every book is taken to offer as much as DraftKings, so many books lean high. 1 month is a twelfth of a year, not an in-season month. "
            "Synthetic prices compress differently from real ones.", ""]
    return "\n".join(out)


def main():
    print(report(*measurements()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
