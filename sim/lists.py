"""Where games go when they leave index.json: one short list per NFL week or NBA day, so the page can still show and open them.

index.json holds the games of the last few days and the coming ones. Its `past` names every older list and the games in it.
"""
import json

from .timeutil import EASTERN, utc


def group(row):
    """The tab a game belongs to: 2026-wk16 for the NFL, the Eastern day for the NBA."""
    return utc(row["kickoff"]).astimezone(EASTERN).date().isoformat() if row.get("league") == "nba" else f"{row['season']}-wk{int(row['week']):02d}"


def shelve(folder, index, gone):
    """Moves finished games from the index to their lists. Their game files stay. Their replays, the largest files, go."""
    for row in gone:
        if row.get("replay"):
            (folder / row["replay"]).unlink(missing_ok=True)
        key = group(row)
        file = folder / "lists" / f"{key}.json"
        rows = json.loads(file.read_text(encoding="utf-8"))["games"] if file.exists() else []
        rows = sorted([r for r in rows if r["game"] != row["game"]] + [{**row, "replay": None}], key=lambda r: (r["kickoff"], r["game"]))
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"schema": 1, "sample": index["sample"], "games": rows}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        index.setdefault("past", {})[key] = [r["game"] for r in rows]
    names = {r["game"] for r in gone}
    index["games"] = [g for g in index["games"] if g["game"] not in names]
