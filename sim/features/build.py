"""Everything the simulator may know about one game at one moment.

    python -m sim.features.build 2026_16_BUF_MIA [--at 2026-12-26T12:00Z]
"""
import argparse
import json
from datetime import datetime

import polars as pl

from ..ingest.store import Store
from ..timeutil import UTC, iso, pregame, utc
from . import context, player, team


class Slate:
    """Shares the league-wide tables between games projected at the same moment."""

    def __init__(self, store, at):
        self.view = store.view(at)
        self.ratings, self.style, self.usage = team.ratings(self.view), team.style(self.view), player.usage(self.view)

    def game(self, game_id):
        v = self.view
        found = v.read("schedule").filter(pl.col("game_id") == game_id)
        if not len(found):
            raise KeyError(f"{game_id} was not on the public schedule at {iso(v.at)}")
        g = found.row(0, named=True)
        if v.at >= g["kickoff"]:
            raise ValueError(f"{game_id}: {iso(v.at)} is not before kickoff {iso(g['kickoff'])}")
        row = lambda df, t: next(iter(df.filter(pl.col("team") == t).drop("team").iter_rows(named=True)), {})
        where = context.venue(v, g)
        teams = {side: {"team": g[f"{side}_team"], **row(self.ratings, g[f"{side}_team"]), **row(self.style, g[f"{side}_team"]), "starters_out": context.absences(v, game_id, g[f"{side}_team"])} for side in ("home", "away")}
        return {"game_id": game_id, "season": g["season"], "week": g["week"], "kickoff": g["kickoff"], "at": v.at, "venue": where, "weather": context.forecast(v, g, where), "market": context.market(v, game_id),
                "teams": teams, "players": {side: player.team_players(v, game_id, g[f"{side}_team"], self.usage).to_dicts() for side in ("home", "away")}}


def features(store, game_id, at=None):
    """Features for one game, by default as of the last second before kickoff."""
    if at is None:
        s = store.table("schedule").filter(pl.col("game_id") == game_id)
        at = min(pregame(s["kickoff"][0]), datetime.now(UTC))
    return Slate(store, utc(at)).game(game_id)


def to_json(f):
    return json.dumps(f, default=lambda x: iso(x) if isinstance(x, datetime) else str(x), indent=1, sort_keys=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("game_id")
    ap.add_argument("--at")
    a = ap.parse_args()
    print(to_json(features(Store(), a.game_id, a.at)))
