"""Every market we store: one key and one DraftKings-style name each, and what each source calls it.

The names shown on the site stay in odds.js and feeds/contract.py. This file adds the markets those two don't have yet and the
sources' own names. A source name that isn't here is reported, never guessed.

    python -m oddsdb.registry      rewrites MARKETS.md
"""
from pathlib import Path

from feeds import contract

# Markets we collect but the site doesn't show yet.
EXTRA = {"LONGPASS": "Longest Completion", "PASSRUSHY": "Pass + Rush Yards", "RUSHRECY": "Rush + Rec Yards", "PRRY": "Pass + Rush + Rec Yards",
         "PRRTD": "Pass + Rush + Rec TDs", "RRTD": "Rush + Rec TDs", "XPM": "PAT Made", "SACK": "Sacks", "TACKLE": "Solo Tackles", "TA": "Tackles + Assists",
         "DEFINT": "Interceptions Made", "LAST_TD": "Last TD Scorer", "TRIPLE_DOUBLE": "Triple-Double", "FIRST_TEAM_BASKET": "Team First Basket",
         "FGMADE": "Field Goals Made", "FTM": "Free Throws Made", "FTA": "Free Throws Attempted", "TEAM_TOTAL": "Team Total", "ML3": "Moneyline (3-way)"}
MARKETS = {**contract.MARKETS, **EXTRA}
GAME = ("ML", "SPREAD", "TOTAL", "ML3")
YES_ONLY = ("TD", "FIRST_TD", "LAST_TD", "FIRST_BASKET", "FIRST_TEAM_BASKET", "DOUBLE_DOUBLE", "TRIPLE_DOUBLE")
PERIODS = contract.PERIODS
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "caesars": "Caesars", "pinnacle": "Pinnacle", "fanatics": "Fanatics"}


def subject_kind(market):
    return "game" if market in GAME else "team" if market == "TEAM_TOTAL" else "player"


# ---- The Odds API: https://the-odds-api.com/sports-odds-data/betting-markets.html, read 2026-12-26
_NFL = {"player_pass_yds": "PASSY", "player_pass_tds": "PASSTD", "player_pass_completions": "CMP", "player_pass_attempts": "ATT",
        "player_pass_interceptions": "INT", "player_pass_longest_completion": "LONGPASS", "player_rush_yds": "RUSHY", "player_rush_attempts": "RUSH",
        "player_rush_longest": "LONGRUSH", "player_reception_yds": "RECY", "player_receptions": "REC", "player_reception_longest": "LONGREC",
        "player_pass_rush_yds": "PASSRUSHY", "player_rush_reception_yds": "RUSHRECY", "player_pass_rush_reception_yds": "PRRY",
        "player_pass_rush_reception_tds": "PRRTD", "player_rush_reception_tds": "RRTD", "player_rush_tds": "RUSHTD", "player_reception_tds": "RECTD",
        "player_kicking_points": "KPTS", "player_field_goals": "FGM", "player_pats": "XPM", "player_sacks": "SACK", "player_solo_tackles": "TACKLE",
        "player_tackles_assists": "TA", "player_defensive_interceptions": "DEFINT"}
_NFL_YES = {"player_anytime_td": "TD", "player_1st_td": "FIRST_TD", "player_last_td": "LAST_TD"}
_NBA = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PM", "player_steals": "STL", "player_blocks": "BLK",
        "player_turnovers": "TOV", "player_points_rebounds_assists": "PRA", "player_points_rebounds": "P+R", "player_points_assists": "P+A",
        "player_rebounds_assists": "R+A", "player_blocks_steals": "S+B"}
_NBA_YES = {"player_double_double": "DOUBLE_DOUBLE", "player_triple_double": "TRIPLE_DOUBLE", "player_first_basket": "FIRST_BASKET",
            "player_first_team_basket": "FIRST_TEAM_BASKET"}
_NBA_MORE = {"player_field_goals": "FGMADE", "player_frees_made": "FTM", "player_frees_attempts": "FTA"}
_NO_ALTERNATE = {"player_blocks_steals", "player_defensive_interceptions"}
_PERIODS = {"": "game", "_h1": "1H", "_h2": "2H", "_q1": "1Q", "_q2": "2Q", "_q3": "3Q", "_q4": "4Q"}


def _the_odds_api(props, yes, more=()):
    out = {}
    for suffix, period in _PERIODS.items():
        for name, key in (("h2h", "ML"), ("spreads", "SPREAD"), ("totals", "TOTAL"), ("team_totals", "TEAM_TOTAL")):
            out[name + suffix] = (key, period, False)
        for name, key in (("alternate_spreads", "SPREAD"), ("alternate_totals", "TOTAL"), ("alternate_team_totals", "TEAM_TOTAL")):
            out[name + suffix] = (key, period, True)
    for name, key in props.items():
        out[name] = (key, "game", False)
        if name not in _NO_ALTERNATE:
            out[name + "_alternate"] = (key, "game", True)
    out.update({name: (key, "game", False) for name, key in {**yes, **dict(more)}.items()})
    return out


SOURCES = {"the-odds-api": {"nfl": _the_odds_api(_NFL, _NFL_YES, {"player_pass_yds_q1": "PASSY"}), "nba": _the_odds_api(_NBA, _NBA_YES, _NBA_MORE)}}
for _name, _key in (("player_points_q1", "PTS"), ("player_rebounds_q1", "REB"), ("player_assists_q1", "AST")):
    SOURCES["the-odds-api"]["nba"][_name] = (_key, "1Q", False)
SOURCES["the-odds-api"]["nfl"]["player_pass_yds_q1"] = ("PASSY", "1Q", False)
SOURCE_BOOKS = {"the-odds-api": {"draftkings": "draftkings", "fanduel": "fanduel", "betmgm": "betmgm", "williamhill_us": "caesars", "pinnacle": "pinnacle",
                                 "fanatics": "fanatics"}}

# What to ask The Odds API for. A bigger group costs more credits per look.
GROUPS = {
    "lines": {s: ["h2h", "spreads", "totals"] for s in ("nfl", "nba")},
    "props": {"nfl": [n for n in _NFL if n not in ("player_pass_rush_reception_tds", "player_rush_reception_tds", "player_rush_tds", "player_sacks",
                                                   "player_solo_tackles", "player_tackles_assists", "player_defensive_interceptions")] + list(_NFL_YES)[:2],
              "nba": [*_NBA, "player_double_double", "player_triple_double"]},
    "alternates": {s: ["alternate_spreads", "alternate_totals"] + [n for n, m in SOURCES["the-odds-api"][s].items() if m[2] and n.startswith("player_")] for s in ("nfl", "nba")},
    "periods": {s: ["team_totals"] + [n + p for p in ("_h1", "_q1") for n in ("h2h", "spreads", "totals")] for s in ("nfl", "nba")},
}


def lookup(source, league, raw):
    """(market key, period, alternate), or None when this source's name isn't known."""
    return SOURCES.get(source, {}).get(league, {}).get(raw)


def page():
    rows = ["# Market registry", "", "Written by `python -m oddsdb.registry`. Edit `oddsdb/registry.py`, not this file.", "",
            "| Our key | Name on the site | For | The Odds API |", "|---|---|---|---|"]
    raw = {}
    for league, names in SOURCES["the-odds-api"].items():
        for n, (key, period, alternate) in names.items():
            if period == "game" and not alternate:
                raw.setdefault(key, []).append(f"`{n}`")
    for key, name in MARKETS.items():
        rows.append(f"| `{key}` | {name} | {subject_kind(key)} | {', '.join(dict.fromkeys(raw.get(key, []))) or 'not offered'} |")
    rows += ["", "Alternates end in `_alternate` (players) or start with `alternate_` (games). `_h1`, `_h2` and `_q1` to `_q4` are halves and quarters.",
             "Books: " + ", ".join(f"`{raw_name}` is {BOOKS[key]}" for raw_name, key in SOURCE_BOOKS["the-odds-api"].items()) + ".", ""]
    return "\n".join(rows)


if __name__ == "__main__":
    Path(__file__).with_name("MARKETS.md").write_text(page(), encoding="utf-8")
