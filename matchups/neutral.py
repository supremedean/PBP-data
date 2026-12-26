"""Plays each NFL game against the real opponent and against an average team, to see how much the opponent moves every player.

Both versions use the same players, venue, weather and random numbers and no betting line, so what differs is the opponent.
Nothing here changes the simulator: it is called as it is, with one side's opponent swapped for an average team.

The NBA has no such replay. Its simulator models only part of what a defense does, so its own opponent effect is too small (REPORTS.md).
matchups/nba.py measures what each defense allows directly, which held up better and needs no simulating.
"""
from datetime import timedelta

SIMS = 4000
# What the lists carry, and what splits each into chances and yards per chance.
NFL = {"PASSY": "pass_yards", "ATT": "pass_att", "CMP": "completions", "RUSHY": "rush_yards", "RUSH": "carries", "TGT": "targets", "REC": "receptions", "RECY": "rec_yards"}
AVERAGE = "AVG"     # no team has this name, so the NFL model gives it no strengths and no habits


def average_opponent(models):
    """The given sim.project.Models with a `swap` switch: None, or the side ("home" or "away") that keeps its own team."""
    class Swapped(models):
        swap = None
        kept = (None, None)

        def lineups(self, view):
            if self.kept[0] != view.at:
                self.kept = (view.at, super().lineups(view))
            return self.kept[1]

        def shifts(self, games, seed=0):
            games = [(AVERAGE if self.swap == "away" else h, AVERAGE if self.swap == "home" else a, n) for h, a, n in games]
            return super().shifts(games, seed)
    return Swapped


def nfl(store, games, at, sims=SIMS):
    """[{game, id, name, team ("home" or "away"), pos, p_play, avg: {stat: mean}, with: {stat: mean}}] for schedule rows of one season, as known at `at`."""
    from sim.project import Game, Models, box_score
    season, rows = games[0]["season"], []
    models = average_opponent(Models)(store.view(at), season)
    for g in games:
        view, box, seed = store.view(min(at, g["kickoff"] - timedelta(minutes=1))), {}, int(g["espn"] or 0) % 2 ** 31
        for swap in (None, "home", "away"):
            models.swap = swap
            s = models.prepare(view, [g], sims, seed, False)
            game = Game(models.league, sims, seed, g["game_type"] != "REG", s.shifts, s.cast)
            box[swap] = box_score(game, game.play())
        for j, side in enumerate(("home", "away")):
            for slot, r in enumerate(s.cast.players[0][j]):
                seen = {v: box[v]["snaps"][j, slot] > 0 for v in (None, side)}
                if min(x.sum() for x in seen.values()) < 50:
                    continue
                mean = lambda v: {k: float(box[v][name][j, slot][seen[v]].mean()) for k, name in NFL.items()}
                rows.append({"game": g["game_id"], "id": r["gsis_id"], "name": r["full_name"], "team": side, "pos": r["group"], "p_play": float(seen[None].mean()), "avg": mean(side), "with": mean(None)})
    return rows
