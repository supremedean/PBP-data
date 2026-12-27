"""Closing lines before 2023-24, which ESPN keeps in other fields than nba.ingest reads. Only the freeze needs them.

    python -m nba.challenger.oldlines
"""
import json
import statistics
from concurrent.futures import ThreadPoolExecutor

from .. import ingest
from ..net import get

SEASONS = (2021, 2022, 2023)


def closing(items):
    """(home spread, total), the median over the books listed. The spread has no sign of its own here, so the favorite gives it."""
    spreads, totals = [], []
    for it in items:
        if "live" in it["provider"]["name"].lower():
            continue
        s, t = it.get("spread"), it.get("overUnder")
        home, away = (it.get("homeTeamOdds") or {}).get("favorite"), (it.get("awayTeamOdds") or {}).get("favorite")
        if s is not None and abs(s) <= 30 and (home or away or s == 0):
            spreads.append(-abs(s) if home else abs(s))
        if t is not None and 170 <= t <= 290:
            totals.append(t)
    return (statistics.median(spreads) if spreads else None, statistics.median(totals) if totals else None)


def one(game):
    try:
        return game, closing(json.loads(get(ingest.ODDS.format(game), timeout=20)).get("items", []))
    except (OSError, ValueError):
        return game, None


def main():
    for season in SEASONS:
        todo = [str(g) for g in ingest.games(season).filter("done")["game_id"]]
        with ThreadPoolExecutor(8) as ex:
            have = {g: v for g, v in ex.map(one, todo) if v}
        lined = sum(v[0] is not None and v[1] is not None for v in have.values())
        print(season, len(todo), "games,", lined, "with closing lines", flush=True)
        if lined < .95 * len(todo):  # a model fitted without its lines would be another model
            raise SystemExit(f"too few closing lines for {season}: ESPN did not answer")
        (ingest.RAW / f"lines_{season}.json").write_text(json.dumps(have))


if __name__ == "__main__":
    main()
