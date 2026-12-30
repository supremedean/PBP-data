"""Every market we store: one key and one DraftKings-style name each, and what each source calls it.

The names shown on the site stay in odds.js and feeds/contract.py. This file adds the markets those two don't have yet and the
sources' own names. A source name that isn't here is reported, never guessed.

    python -m oddsdb.registry      rewrites MARKETS.md
"""
import re
from pathlib import Path

from feeds import contract

# Markets we collect but the site doesn't show yet.
EXTRA = {"LONGPASS": "Longest Completion", "PASSRUSHY": "Pass + Rush Yards", "RUSHRECY": "Rush + Rec Yards", "PRRY": "Pass + Rush + Rec Yards",
         "PRRTD": "Pass + Rush + Rec TDs", "RRTD": "Rush + Rec TDs", "XPM": "PAT Made", "SACK": "Sacks", "TACKLE": "Solo Tackles", "TA": "Tackles + Assists",
         "DEFINT": "Interceptions Made", "LAST_TD": "Last TD Scorer", "TRIPLE_DOUBLE": "Triple-Double", "FIRST_TEAM_BASKET": "Team First Basket",
         "FGMADE": "Field Goals Made", "FTM": "Free Throws Made", "FTA": "Free Throws Attempted", "TEAM_TOTAL": "Team Total", "ML3": "Moneyline (3-way)",
         "GOAL": "Anytime Goalscorer", "FIRST_GOAL": "First Goalscorer", "SOG": "Shots on Goal", "SAVES": "Saves", "SHOTBLK": "Blocked Shots",
         "PPP": "Power Play Points", "TOTAL_SOG": "Total Shots on Goal"}
MARKETS = {**contract.MARKETS, **EXTRA}
TOTALS = ("TOTAL", "TOTAL_SOG")
GAME = ("ML", "SPREAD", "ML3", *TOTALS)
YES_ONLY = ("TD", "FIRST_TD", "LAST_TD", "FIRST_BASKET", "FIRST_TEAM_BASKET", "DOUBLE_DOUBLE", "TRIPLE_DOUBLE", "GOAL", "FIRST_GOAL")
PERIODS = (*contract.PERIODS, "1P", "2P", "3P")
NO_ROSTERS = ("nhl", "ncaab")             # the site has no rosters for these leagues, so their players wait for nobody
BOOKS = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "caesars": "Caesars", "pinnacle": "Pinnacle", "fanatics": "Fanatics",
         "betrivers": "BetRivers", "hardrock": "Hard Rock Bet", "thescore": "theScore Bet (Ontario)", "bovada": "Bovada"}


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
_HOCKEY = {"": "game", "_p1": "1P", "_p2": "2P", "_p3": "3P"}
_HALVES = {"": "game", "_h1": "1H", "_h2": "2H"}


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

# ---- PropLine: https://prop-line.com/llms-full.txt, read 2026-12-26. Raw names are ours, built by adapters/propline.py.
_PL_NFL = {"player_pass_yds": "PASSY", "player_pass_tds": "PASSTD", "player_pass_interceptions": "INT", "player_pass_completions": "CMP",
           "player_pass_attempts": "ATT", "player_longest_completion": "LONGPASS", "player_rush_yds": "RUSHY", "player_rush_tds": "RUSHTD",
           "player_rush_attempts": "RUSH", "player_rush_longest": "LONGRUSH", "player_reception_yds": "RECY", "player_receptions": "REC",
           "player_reception_tds": "RECTD", "player_reception_longest": "LONGREC", "player_pass_rush_yds": "PASSRUSHY",
           "player_rush_reception_yds": "RUSHRECY", "player_anytime_td": "TD", "player_1st_td": "FIRST_TD", "player_last_td": "LAST_TD",
           "player_sacks": "SACK", "player_solo_tackles": "TACKLE", "player_tackles_assists": "TA", "player_defensive_interceptions": "DEFINT",
           "player_field_goals_made": "FGM", "player_extra_points_made": "XPM", "player_kicking_points": "KPTS"}
_PL_NBA = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PM", "player_steals": "STL",
           "player_blocks": "BLK", "player_turnovers": "TOV", "player_points_rebounds": "P+R", "player_points_assists": "P+A",
           "player_rebounds_assists": "R+A", "player_points_rebounds_assists": "PRA", "player_blocks_steals": "S+B",
           "player_double_double": "DOUBLE_DOUBLE", "player_triple_double": "TRIPLE_DOUBLE", "player_field_goals_made": "FGMADE",
           "player_free_throws_made": "FTM", "player_free_throws_attempted": "FTA", "player_first_basket": "FIRST_BASKET",
           "team_first_basket_scorer": "FIRST_TEAM_BASKET"}
# Hockey and college names were read from real answers for both leagues on 2026-12-29.
_PL_NHL = {"player_goals": "GOAL", "player_first_goal": "FIRST_GOAL", "player_assists": "AST", "player_points": "PTS", "player_shots_on_goal": "SOG",
           "goalie_saves": "SAVES", "player_blocked_shots": "SHOTBLK", "player_power_play_points": "PPP"}
_PL_NCAAB = {n: k for n, k in _PL_NBA.items() if k in ("PTS", "REB", "AST", "3PM", "STL", "BLK", "TOV", "P+R", "P+A", "R+A", "PRA", "S+B", "DOUBLE_DOUBLE")}
_TD_RUNGS = {"player_2plus_td": "TD", "player_3plus_td": "TD"}
_NHL_RUNGS = {"player_goals_2plus": "GOAL", "player_goals_3plus": "GOAL", "player_points_1plus": "PTS", "player_points_2plus": "PTS", "player_points_3plus": "PTS"}
RUNGS = {n: int(re.search(r"\d", n)[0]) - 0.5 for n in (*_TD_RUNGS, *_NHL_RUNGS)}      # keys that are one rung of a ladder, and their lines


def _propline(props, rungs=None, periods=_PERIODS):
    out = {}
    for suffix, period in periods.items():
        for name, key in (("h2h", "ML"), ("spreads", "SPREAD"), ("totals", "TOTAL"), ("team_totals", "TEAM_TOTAL")):
            out[name + suffix] = (key, period, False)
        for name, key in (("alternate_spreads", "SPREAD"), ("alternate_totals", "TOTAL"), ("alternate_team_totals", "TEAM_TOTAL")):
            out[name + suffix] = (key, period, True)
        for name, key in props.items():
            out[name + suffix] = (key, period, False)
            if key not in YES_ONLY:
                out[name + "_alternate" + suffix] = out[name + "_milestone" + suffix] = (key, period, True)
        for name, key in (rungs or {}).items():
            out[name + suffix] = (key, period, True)
    return out


SOURCES["propline"] = {"nfl": _propline(_PL_NFL, _TD_RUNGS), "nba": _propline(_PL_NBA), "nhl": _propline(_PL_NHL, _NHL_RUNGS, _HOCKEY),
                       "ncaab": _propline(_PL_NCAAB, periods=_HALVES)}
SOURCES["propline"]["nhl"]["total_shots_on_goal"] = ("TOTAL_SOG", "game", False)
for _suffix, _period in _HOCKEY.items():                     # Hard Rock's "2+ Goals" comes under the anytime key
    SOURCES["propline"]["nhl"]["player_goals_milestone" + _suffix] = ("GOAL", _period, True)
# Caesars, bet365 and Circa need a paid PropLine plan, so they are never asked for. theScore's prices are its Ontario book's.
SOURCE_BOOKS["propline"] = {**{b: b for b in ("draftkings", "fanduel", "fanatics", "betmgm", "betrivers", "hardrock", "bovada", "pinnacle")},
                            "thescorebet": "thescore"}

# Shown on the site beside the books above, but kept apart from them: not collected, and left out of best price, consensus and fair
# chances. Keys are PropLine's own. Pick apps sell picks, not prices. Kalshi is left out: its terms bar storing its data.
MORE_BOOKS = {"betonlineag": "BetOnline", "lowvig": "LowVig", "ballybet": "Bally Bet", "bookmaker": "BookMaker", "novig": "Novig",
              "prophetx": "ProphetX", "polymarket": "Polymarket", "polymarket_us": "Polymarket (US)"}
PICK_APPS = {"underdog": "Underdog", "draftkings_pick6": "DraftKings Pick6", "sleeper": "Sleeper",
             "dabble": "Dabble", "parlayplay": "ParlayPlay"}              # PrizePicks is left out at Dean's ask (2026-12-30)
PRICED_APPS = ("underdog",)          # its price includes the pick's payout multiplier; the others' prices mean nothing

# What to ask The Odds API for. A bigger group costs more credits per look.
GROUPS = {
    "lines": {s: ["h2h", "spreads", "totals"] for s in ("nfl", "nba")},
    "props": {"nfl": [n for n in _NFL if n not in ("player_pass_rush_reception_tds", "player_rush_reception_tds", "player_rush_tds", "player_sacks",
                                                   "player_solo_tackles", "player_tackles_assists", "player_defensive_interceptions")] + list(_NFL_YES)[:2],
              "nba": [*_NBA, "player_double_double", "player_triple_double"]},
    "alternates": {s: ["alternate_spreads", "alternate_totals"] + [n for n, m in SOURCES["the-odds-api"][s].items() if m[2] and n.startswith("player_")] for s in ("nfl", "nba")},
    "periods": {s: ["team_totals"] + [n + p for p in ("_h1", "_q1") for n in ("h2h", "spreads", "totals")] for s in ("nfl", "nba")},
}


def _split(names):
    """The same four groups for PropLine. One request brings them all, so a bigger group costs nothing more."""
    pick = lambda want: [n for n, m in names.items() if want(*m)]
    return {"lines": pick(lambda k, p, a: p == "game" and not a and subject_kind(k) == "game"),
            "props": pick(lambda k, p, a: p == "game" and not a and subject_kind(k) == "player"),
            "alternates": pick(lambda k, p, a: p == "game" and a),
            "periods": pick(lambda k, p, a: p != "game" or k == "TEAM_TOTAL" and not a)}


_PL_SPLIT = {league: _split(names) for league, names in SOURCES["propline"].items()}
PROPLINE_GROUPS = {group: {league: _PL_SPLIT[league][group] for league in _PL_SPLIT} for group in GROUPS}


def groups(source):
    return PROPLINE_GROUPS if source == "propline" else GROUPS


def lookup(source, league, raw):
    """(market key, period, alternate), or None when this source's name isn't known."""
    return SOURCES.get(source, {}).get(league, {}).get(raw)


def page():
    shown = {"propline": "PropLine", "the-odds-api": "The Odds API"}
    rows = ["# Market registry", "", "Written by `python -m oddsdb.registry`. Edit `oddsdb/registry.py`, not this file.", "",
            "| Our key | Name on the site | For | " + " | ".join(shown.values()) + " |", "|" + "---|" * (3 + len(shown))]
    raw = {}
    for source in shown:
        for names in SOURCES[source].values():
            for n, (key, period, alternate) in names.items():
                if period == "game" and (not alternate or n in RUNGS):
                    raw.setdefault((source, key), []).append(f"`{n}`")
    for key, name in MARKETS.items():
        theirs = " | ".join(", ".join(dict.fromkeys(raw.get((source, key), []))) or "not offered" for source in shown)
        rows.append(f"| `{key}` | {name} | {subject_kind(key)} | {theirs} |")
    rows += ["", "The Odds API: alternates end in `_alternate` (players) or start with `alternate_` (games). `_h1`, `_h2` and `_q1` to `_q4` are halves and quarters, `_p1` to `_p3` hockey periods.",
             "PropLine sends one key and marks each row with `line_type`, `period` and `team`. We store it under the same style of name, plus `_milestone` for N+ rungs."]
    rows += [f"Books at {title}: " + ", ".join(f"`{raw_name}` is {BOOKS[key]}" for raw_name, key in SOURCE_BOOKS[source].items()) + "." for source, title in shown.items()]
    return "\n".join(rows + [""])


if __name__ == "__main__":
    Path(__file__).with_name("MARKETS.md").write_text(page(), encoding="utf-8")
