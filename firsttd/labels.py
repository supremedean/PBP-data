"""Who scored each game's first touchdown, checked against ESPN and the site's own play log.

    python -m firsttd.labels [--seasons 2016-2026]

Writes data/firsttd/labels/<season>.csv and data/firsttd/labels/disagreements.csv.

Plays are put in order with nflverse's order_sequence, then play_id. Wall-clock time is stored with
each label but never decides the order.
"""
import argparse
import csv
import json
import re
import unicodedata
from pathlib import Path

import polars as pl

from sim.ingest import nflverse

from . import espn
from .seasons import default_seasons, download

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "data" / "firsttd" / "labels"
SETTLED = Path(__file__).with_name("settled.csv")
OFFENSE, DEFENSE, SPECIAL = "offense", "defense", "special"
COLUMNS = ["game_id", "play_id", "order_sequence", "qtr", "time", "game_seconds_remaining", "home_team", "away_team", "posteam", "play_type", "touchdown", "td_team", "td_player_id", "td_player_name",
           "pass_touchdown", "rush_touchdown", "pass", "rush", "yardline_100", "two_point_attempt", "play_deleted", "time_of_day", "desc", "total_home_score", "total_away_score"]
ORDER = ["order_sequence", "play_id"]


def play_kind(p):
    """(unit, type) of a touchdown play. Type is the kind of snap, so a teammate falling on a fumble at the end of a run is a rushing-play touchdown."""
    if p["play_type"] in ("kickoff", "punt", "field_goal", "extra_point"):
        return SPECIAL, "return"
    if p["td_team"] != p["posteam"]:
        return DEFENSE, "return"
    if p["pass_touchdown"] == 1:
        return OFFENSE, "pass"
    if p["rush_touchdown"] == 1:
        return OFFENSE, "rush"
    return OFFENSE, "pass" if p["pass"] == 1 else "rush"


def touchdowns(plays):
    """Every touchdown that stood, in play order.

    A penalty or a reversal leaves touchdown at 0 in nflverse, whatever the text says. A returned
    two-point or extra-point try is worth two points and is never a touchdown.
    """
    live = pl.col("play_type").fill_null("") != "no_play"
    t = plays.filter((pl.col("touchdown") == 1) & live & (pl.col("two_point_attempt").fill_null(0) != 1) & (pl.col("play_type").fill_null("") != "extra_point") & (pl.col("play_deleted").fill_null(0) != 1) & pl.col("td_team").is_not_null())
    t = t.sort("game_id", *ORDER)
    kinds = [play_kind(p) for p in t.iter_rows(named=True)]
    direct = (pl.col("pass_touchdown") == 1) | (pl.col("rush_touchdown") == 1)
    return t.with_columns(pl.Series("unit", [k[0] for k in kinds], dtype=pl.String), pl.Series("kind", [k[1] for k in kinds], dtype=pl.String), direct.fill_null(False).alias("direct"),
                          pl.int_range(pl.len()).over("game_id").alias("n"))


def first_touchdowns(plays):
    """One row per game in `plays`. Games without a touchdown get unit 'none'."""
    first = touchdowns(plays).filter(pl.col("n") == 0).drop("n", "home_team", "away_team")
    games = plays.group_by("game_id").agg(pl.col("home_team").first(), pl.col("away_team").first())
    return games.join(first, on="game_id", how="left").with_columns(pl.col("unit").fill_null("none"), pl.col("kind").fill_null("none")).sort("game_id")


def plain(name):
    text = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", text.replace(".", " ").replace("-", " ")).split()


def surname(short):
    """'A.St. Brown' to 'brown'; suffixes are dropped."""
    words = [w for w in plain(short) if w not in ("jr", "sr", "ii", "iii", "iv", "v")]
    return words[-1] if words else ""


def seconds(clock):
    m = re.fullmatch(r"(\d*):(\d\d)", clock or "")
    return int(m[1] or 0) * 60 + int(m[2]) if m else None


def scorer_part(text):
    """The scorer's part of ESPN's line: 'Dawson Knox 17 Yd pass from ...' to 'Dawson Knox'."""
    return re.split(r"\s+\d+\s+(?:Yd|Yard)", text, maxsplit=1)[0]


def compare_espn(label, first):
    """Reasons the two sources disagree. An empty list means they agree."""
    if label["unit"] == "none" or first is None:
        return [] if label["unit"] == "none" and first is None else ["only one source has a touchdown"]
    out = []
    if first["team"] != label["td_team"]:
        out.append("team")
    if first["q"] != label["qtr"]:
        out.append("quarter")
    if surname(label["td_player_name"]) not in plain(scorer_part(first["text"])):
        out.append("scorer")
    a, b = seconds(label["time"]), seconds(first["clock"])
    # nflverse has the clock at the snap, ESPN at the score.
    if a is None or b is None or not -1 <= a - b <= 25:
        out.append("clock")
    return out


SCORE_WORDS = re.compile(r"touchdown", re.I)


def log_first(plays):
    """First touchdown in the site's play log: the first play after which a score rises by six or more.

    The score column can lag a play, so the row returned is the last one before the rise whose text names a touchdown.
    """
    away = home = 0
    for i, (wall, q, clock, text, a, h) in enumerate(plays):
        if a - away >= 6 or h - home >= 6:
            for j in range(i, max(-1, i - 4), -1):
                if SCORE_WORDS.search(plays[j][3] or ""):
                    return {"wall": plays[j][0], "q": plays[j][1], "clock": plays[j][2], "text": plays[j][3], "side": "away" if a - away >= 6 else "home"}
            return {"wall": wall, "q": q, "clock": clock, "text": text, "side": "away" if a - away >= 6 else "home"}
        away, home = a, h
    return None


def compare_log(label, first):
    if label["unit"] == "none" or first is None:
        return [] if label["unit"] == "none" and first is None else ["only one source has a touchdown"]
    out = []
    if (label["home_team"] if first["side"] == "home" else label["away_team"]) != label["td_team"]:
        out.append("team")
    if first["q"] != label["qtr"]:
        out.append("quarter")
    if surname(label["td_player_name"]) not in plain(first["text"]):
        out.append("scorer")
    return out


def read_settled(path=SETTLED):
    with open(path, encoding="utf-8") as f:
        return {(r["game_id"], r["source"]): r for r in csv.DictReader(f)}


def unsettled(out=None):
    """Games whose saved label is still open: the sources disagree and nobody has ruled on it."""
    rows = [r for f in sorted((out or OUT).glob("20*.csv")) for r in csv.DictReader(f.open(encoding="utf-8"))]
    return [r["game_id"] for r in rows if r["status"] == "open"]


def build(seasons):
    games = nflverse.read("games").filter(pl.col("season").is_in(list(seasons)) & pl.col("home_score").is_not_null()).select("game_id", "season", "week", "game_type", "espn", "gameday")
    plays = pl.concat([nflverse.read("pbp", s, COLUMNS) for s in seasons], how="vertical_relaxed")
    lab = games.join(first_touchdowns(plays), on="game_id", how="left").sort("gameday", "game_id")
    site = json.loads((REPO / "logs" / "nfl.json").read_text(encoding="utf-8"))
    feed = espn.summaries(lab["espn"].to_list())
    settled, rows, bad = read_settled(), [], []
    for r in lab.iter_rows(named=True):
        if r["unit"] is None:
            r.update(espn_ok=None, log_ok=None, status="waiting for play-by-play")
            rows.append(r)
            continue
        checks = {"espn": None if feed.get(r["espn"]) is None else compare_espn(r, espn.first_touchdown(feed[r["espn"]])),
                  "log": compare_log(r, log_first(site[r["espn"]])) if r["espn"] in site else None}
        r["log_wall"] = (log_first(site[r["espn"]]) or {}).get("wall") if r["espn"] in site else None
        open_issue = False
        for source, why in checks.items():
            if why:
                done = settled.get((r["game_id"], source))
                open_issue |= done is None
                shown = espn.first_touchdown(feed[r["espn"]]) if source == "espn" else log_first(site[r["espn"]])
                bad.append({"game_id": r["game_id"], "source": source, "differs_on": " ".join(why), "nflverse": f"{r['td_team']} Q{r['qtr']:.0f} {r['time']} {r['td_player_name']}" if r["td_team"] else "no touchdown",
                            "other": f"Q{shown['q']} {shown['clock']} {shown['text'][:140]}" if shown else "no touchdown", "settled": done["ruling"] if done else "OPEN"})
        r.update(espn_ok=None if checks["espn"] is None else not checks["espn"], log_ok=None if checks["log"] is None else not checks["log"])
        r["status"] = "open" if open_issue else "unchecked" if checks["espn"] is None else "settled" if any(checks.values()) else "agreed"
        rows.append(r)
    keep = ["game_id", "season", "week", "espn", "unit", "kind", "direct", "td_team", "td_player_id", "td_player_name", "qtr", "time", "play_id", "yardline_100", "time_of_day", "log_wall", "espn_ok", "log_ok", "status"]
    return pl.DataFrame(rows, infer_schema_length=None).select(keep), bad


def write(lab, bad):
    OUT.mkdir(parents=True, exist_ok=True)
    whole = [pl.col(c).cast(pl.Int32) for c in ("qtr", "play_id", "yardline_100")]
    for (season,), g in lab.group_by("season"):
        g.sort("week", "game_id").with_columns(whole).write_csv(OUT / f"{season}.csv")
    with open(OUT / "disagreements.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["game_id", "source", "differs_on", "nflverse", "other", "settled"], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(bad, key=lambda b: (b["game_id"], b["source"])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seasons", default=default_seasons())
    lo, hi = (int(x) for x in ap.parse_args().seasons.split("-"))
    download(lo, hi)
    lab, bad = build(range(lo, hi + 1))
    write(lab, bad)
    print(lab.group_by("season", "status").len().sort("season", "status"))
    print(lab.group_by("unit", "kind").len().sort("len"))
    for b in bad:
        print(b)


if __name__ == "__main__":
    main()
