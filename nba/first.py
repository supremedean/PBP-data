"""Who makes the first basket. Free throws don't count, which is how DraftKings settles it, and it is always one of the ten starters.

A starter's chance is his side's chance of the first basket times his share of his side's first baskets. The side's chance comes from
who jumps for the opening tip and the spread. The share comes from how often he shoots in the first four minutes, how often he made his
team's first basket before, and how well he shoots. Who starts comes from nba/minutes.py until the lineups are out, for the men who play in the simulated games.

    python -m nba.first        # refits nba/params/first.json on 2023-24 to 2025-26, needs `python -m nba.ingest --seasons 2023 2027`
"""
import heapq
import json
from pathlib import Path

import numpy as np
import polars as pl

from . import features, ingest, minutes, players
from .engine import R, Sim, expit
from .shape import SEASONS

PATH = Path(__file__).resolve().parent / "params" / "first.json"
FADE = .5 ** (1 / 60)  # what he did in past starts fades by half over 60 of them
EARLY = 480  # seconds left in the quarter after the first four minutes
SHOTS, STARTS = 15 * 8, 60  # evidence at which his own early shots, and his own first baskets, count as much as his usual share of the shots
JUMP, SETTLE = .35, .04  # how far one tip moves a jumper's rating, and how that slows as he takes more


def events(season):
    """{game: what happened early} from the play-by-play file: the first basket, each team's first basket, the tip and the early shots."""
    d = pl.read_parquet(ingest.path("pbp", season), columns=["game_id", "game_play_number", "period_number", "season_type", "team_id", "shooter_player_id", "is_field_goal", "is_made_shot", "is_jump_ball",
                                                             "jump_ball_winner_player_id", "jump_ball_loser_player_id", "start_quarter_seconds_remaining"])
    d = d.filter(pl.col("season_type").is_in(ingest.GAME_TYPES)).sort("game_id", "game_play_number")
    made = d.filter("is_field_goal", "is_made_shot", pl.col("shooter_player_id").is_not_null())
    out = {}
    for game, who in made.group_by("game_id", maintain_order=True).first().select("game_id", "shooter_player_id").iter_rows():
        out[game] = {"first": who, "firsts": set(), "tip": None, "shots": {}}
    for game, who in made.group_by("game_id", "team_id", maintain_order=True).first().select("game_id", "shooter_player_id").iter_rows():
        out[game]["firsts"].add(who)
    tips = d.filter("is_jump_ball", pl.col("period_number") == 1, pl.col("start_quarter_seconds_remaining") >= 690)
    for game, won, lost in tips.group_by("game_id", maintain_order=True).first().select("game_id", "jump_ball_winner_player_id", "jump_ball_loser_player_id").iter_rows():
        if game in out and won and lost:
            out[game]["tip"] = won, lost
    shots = d.filter("is_field_goal", pl.col("period_number") == 1, pl.col("start_quarter_seconds_remaining") >= EARLY, pl.col("shooter_player_id").is_not_null())
    for game, who, n in shots.group_by("game_id", "shooter_player_id").len().iter_rows():
        if game in out:
            out[game]["shots"][who] = n
    return out


class History:
    """What each player did at the start of the games he started, and how well he jumps."""

    def __init__(self, saved=None):
        self.starts = {int(k): np.array(v, float) for k, v in (saved or {}).get("starts", {}).items()}  # [starts, his early shots, his side's, first baskets of his side]
        self.jumps = {int(k): tuple(v) for k, v in (saved or {}).get("jumps", {}).items()}  # (rating, tips taken)

    def add(self, lineups, seen):
        for five in lineups:
            side = sum(seen["shots"].get(p, 0) for p in five)
            for p in five:
                self.starts[p] = self.starts.get(p, np.zeros(4)) * FADE + (1, seen["shots"].get(p, 0), side, p in seen["firsts"])
        if seen["tip"]:
            won, lost = seen["tip"]
            miss = 1 - expit(self.rating(won) - self.rating(lost))
            for p, way in ((won, 1), (lost, -1)):
                x, n = self.jumps.get(p, (0., 0))
                self.jumps[p] = x + way * JUMP * miss / (1 + SETTLE * n) ** .5, n + 1

    def rating(self, p):
        return self.jumps.get(p, (0., 0))[0]

    def saved(self):
        return {"starts": {str(k): [round(float(x), 2) for x in v] for k, v in sorted(self.starts.items()) if v[0] > 3}, "jumps": {str(k): [round(float(x), 3), n] for k, (x, n) in sorted(self.jumps.items())}}


def starters(rows):
    return [r["player"] for r in rows if r["starter"]]


def current(season, at=None):
    """The history up to now: the saved one up to last season, plus this season's games in the release files."""
    out, seen = History(json.loads(PATH.read_text())["history"]), events(season)
    games, box = features.load([season])
    lineups = {}
    for game, team, who in box.filter("starter").select("game_id", "team_id", "player").iter_rows():
        lineups.setdefault(game, {}).setdefault(team, []).append(who)
    for game in games["game_id"]:
        if game in seen:
            out.add(lineups[game].values(), seen[game])
    return out


def inputs(feats, history):
    """For one side's players: the three numbers behind each man's share, on the log scale but not yet compared with his teammates,
    then his jumping rating and how sure it is that he jumps. `shares` finishes the first two once it is known who starts."""
    r = np.array([players.rates(f) for f in feats])
    tried = r[:, [R["two"], R["three"]]]
    made = (tried * r[:, [R["fg2"], R["fg3"]]]).sum(1)
    seen = np.array([history.starts.get(f["player"], np.zeros(4)) for f in feats])
    jump = np.array([history.jumps.get(f["player"], (0., 0)) for f in feats])
    return {"tried": tried.sum(1), "made": made, "seen": seen, "rating": jump[:, 0], "order": 1000. * np.array([f["group"] == 2 for f in feats]) + jump[:, 1]}


def shares(x, five, w):
    """Each starter's share of his side's first baskets. five: [n, 5] places in the side's list."""
    tried, made, seen = x["tried"][five], x["made"][five], x["seen"][five]
    usual, scored = tried / tried.sum(1, keepdims=True), made / made.sum(1, keepdims=True)
    early = (seen[..., 1] + SHOTS * usual) / (seen[..., 2] + SHOTS)
    before = (seen[..., 3] + STARTS * scored) / (seen[..., 0] + STARTS)
    v = np.exp(np.stack([np.log(early), np.log(before), np.log(made / tried)], -1) @ np.asarray(w))
    return v / v.sum(1, keepdims=True)


def tip(x, five):
    """Rating of the man who jumps: the center with the most tips, or whoever has taken the most."""
    return x["rating"][five[np.arange(len(five)), x["order"][five].argmax(1)]]


def home_first(jumps, spread, w):
    """Chance that the home side makes the first basket. jumps is the home jumper's rating minus the other's."""
    return expit(w[0] + w[1] * jumps + w[2] * (spread or 0.))


def chances(starts, sides, spread, fit):
    """[side][player]: (chance of the first basket if he starts, chance he starts), over simulated lineups starts: [sims, 2, players].

    sides holds `inputs` for the players in the same order as the simulation."""
    five = [np.flatnonzero(starts[:, j].ravel()).reshape(-1, 5) % starts.shape[2] for j in (0, 1)]
    home = home_first(tip(sides[0], five[0]) - tip(sides[1], five[1]), spread, fit["side"])
    out = []
    for j, x in enumerate(sides):
        p = shares(x, five[j], fit["share"]) * (home if j == 0 else 1 - home)[:, None]
        total = np.bincount(five[j].ravel(), p.ravel(), starts.shape[2])
        n = np.bincount(five[j].ravel(), minlength=starts.shape[2])
        out.append([(float(t / k) if k else 0., float(k / len(starts))) for t, k in zip(total, n)])
    return out


def of_sim(sim, i, who, sides, spread, history, fit=None):
    """{player: (chance of the first basket if he starts, chance he starts)} for game i of a simulation."""
    fit = fit or json.loads(PATH.read_text())
    named = [{f["player"]: f for f in feats} for _, _, feats in sides]
    order = [[r["player"] for g, j, _, r in who if g == i and j == side] for side in (0, 1)]
    x = [inputs([named[j][p] for p in order[j]], history) for j in (0, 1)]
    part = slice(i * sim.sims, (i + 1) * sim.sims)
    starts, rng = sim.starts[part].copy(), np.random.default_rng(i + 1)
    for j, (_, _, feats) in enumerate(sides):
        if not feats[0].get("playoffs") and sum(f.get("first") or 0 for f in feats) != 5:
            # His lineup isn't out: nba/minutes.py says more of who starts than the simulated games do. The men who play are the same.
            chance, n = dict(zip((f["player"] for f in feats), minutes.starting(feats))), len(order[j])
            starts[:, j] = False
            starts[:, j, :n] = minutes.lineups(rng, np.array([chance[p] for p in order[j]]), sim.minutes[part][:, j, :n] > 0)
    got = chances(starts, x, spread, fit)
    return {p: got[j][k] for j in (0, 1) for k, p in enumerate(order[j])}


def walk(seasons, first):
    """Yields (game, sides, context, what happened early, history before the game) in tip order."""
    seen, history, queue = {}, History(), []
    for s in seasons:
        seen |= events(s)
    for i, (game, sides, context) in enumerate(features.walk(seasons)):
        while queue and queue[0][0] <= game["tip"]:
            history.add(*heapq.heappop(queue)[2:])
        lineups, now = [starters(rows) for _, rows, _ in sides], seen.get(game["game_id"])
        if now and all(len(x) == 5 for x in lineups):
            if game["season"] >= first:
                yield game, sides, context, now, history
            heapq.heappush(queue, (game["tip"] + features.OVER, i, lineups, now))


def newton(slope_and_bend, w):
    for _ in range(50):
        g, h = slope_and_bend(w)
        w = w - np.linalg.solve(h + 1e-6 * np.eye(len(w)), g)
    return w


def fit():
    five, share, won, side, home, last = np.arange(5)[None], [], [], [], [], None
    for game, sides, _, seen, history in walk(range(SEASONS[0] - 1, SEASONS[-1] + 1), SEASONS[0]):
        rated = []
        for _, rows, feats in sides:
            x = inputs([f for r, f in zip(rows, feats) if r["starter"]], history)
            rated.append(float(tip(x, five)[0]))
            who = [p in seen["firsts"] for p in starters(rows)]
            if sum(who) == 1:
                share.append([np.log(shares(x, five, w)[0]) for w in np.eye(3)])
                won.append(who)
        side.append([1., rated[0] - rated[1], game["spread"] or 0.])
        home.append(seen["first"] in starters(sides[0][1]))
        last = history
    share, won, side, home = np.array(share).transpose(0, 2, 1), np.array(won, float), np.array(side), np.array(home, float)

    def split(w):  # one of five
        p = np.exp(share @ w)
        p /= p.sum(1, keepdims=True)
        mean = (p[..., None] * share).sum(1)
        return ((p - won)[..., None] * share).sum((0, 1)), np.einsum("nk,nka,nkb->ab", p, share, share) - mean.T @ mean

    def which(w):  # home or away
        p = expit(side @ w)
        return side.T @ (p - home), (side * (p * (1 - p))[:, None]).T @ side
    return {"seasons": list(SEASONS), "games": len(home), "share": newton(split, np.zeros(3)).round(4).tolist(), "side": newton(which, np.zeros(3)).round(4).tolist(), "history": last.saved()}


if __name__ == "__main__":
    found = fit()
    PATH.write_text(json.dumps(found, separators=(",", ":")) + "\n")
    print({k: v for k, v in found.items() if k != "history"}, {k: len(v) for k, v in found["history"].items()}, PATH.stat().st_size, "bytes")
