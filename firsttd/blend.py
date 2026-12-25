"""Mixes the model with the sportsbooks' first-touchdown prices.

On 2026 prices the closing market beat all three models it was tested against, and a weight learned on earlier weeks gave the
model almost nothing. So the market decides who scores first wherever a usable board exists, and the model fills in what the
board leaves out: unlisted players, defenses, "no touchdown", team first and anytime. The model's weight lives in
params/blend.json and may only be raised by a test on games it was not learned from.

Every step works on the whole set of outcomes for a game, so the chances still add to 1 and a player's three numbers stay in order.
"""
import json
from pathlib import Path

import numpy as np

from . import market
from .joint import LEAST_ACTIVE

SETTINGS = Path(__file__).with_name("params") / "blend.json"
LOW, HIGH = 0.90, 1.60           # a full board's prices add to this much. Outside it, prices are missing, stale or misread
MOST_LEFT = 0.35                 # and no more than this much of the game may be missing from it


def settings(path=SETTINGS):
    s = json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {}
    w = float(s.get("model_weight", 0.0))
    if not 0 <= w <= 1:
        raise ValueError(f"model_weight must be between 0 and 1, not {w}")
    return {"model_weight": w, "edges_shown": s.get("edges_shown") is True}


def complete(prices, names, model, active):
    """One book's board as chances for every outcome in `names`, or (None, why) when the board cannot be used.

    prices  {selection: American price}. Selections not in `names`, such as a name nobody could match, still take their part of the
            margin, and their chance goes to the outcomes the book did not price, which is where such a player sits in the model.
    model   the model's chance of each outcome, summing to 1. It is kept for outcomes the book does not price
    active  each outcome's chance of having action. A bet on a player who sits is refunded, so his price is about games he plays
    """
    priced = {k: market.implied(v) for k, v in prices.items() if v is not None}
    where = {n: i for i, n in enumerate(names)}
    here = [k for k in priced if k in where and active[where[k]] > LEAST_ACTIVE]
    strange = [k for k in priced if k not in where]
    if len(here) < 2:
        return None, "fewer than two listed players"
    at = np.array([where[k] for k in here])
    q = np.array([priced[k] * active[where[k]] for k in here] + [priced[k] for k in strange])
    rest = np.ones(len(names), bool)
    rest[at] = False
    left = float(model[rest].sum())
    if left > MOST_LEFT:
        return None, f"players worth {left:.0%} of the game are missing from it"
    if not LOW <= q.sum() + left <= HIGH:
        return None, f"its prices add to {q.sum() + left:.0%}"
    p = market.devig(q, 1 - left)
    out = np.where(rest, model, 0.0)
    out[at] = p[:len(here)]
    extra = p[len(here):].sum()
    if extra and left > 0:
        out[rest] *= 1 + extra / left
    return out / out.sum(), None


def consensus(boards, names, model, active):
    """(chances, books used, {book: why it was left out}). Books are averaged in log space with equal say. Chances are None without a usable board."""
    used, refused = {}, {}
    for book, prices in sorted(boards.items()):
        p, why = complete(prices, names, model, active)
        if p is None:
            refused[book] = why
        else:
            used[book] = p
    if not used:
        return None, [], refused
    p = np.exp(np.mean([np.log(np.clip(x, 1e-12, 1)) for x in used.values()], axis=0))
    p[model <= 0] = np.where(np.max(list(used.values()), axis=0)[model <= 0] > 0, p[model <= 0], 0)
    return p / p.sum(), list(used), refused


def mix(model, theirs, weight):
    """Weighted average in log space over the whole game. A weight of 0 is the market itself, 1 the model itself."""
    if weight == 0:
        return theirs
    if weight == 1:
        return model
    zero = (model <= 0) & (theirs <= 0)
    p = market.pool(model, theirs, weight)
    p[zero] = 0
    return p / p.sum()


def follow(new, game, team, anytime, side, club_old, club_new):
    """Team first and anytime after the game's first touchdown was moved from `game` to `new`.

    A player's team first is his game first plus the times the other club scored first and he was next for his. The second part
    keeps the club's total chance of scoring second, and moves between its players the way the prices moved them. His chance of
    scoring only later moves the same way. So game first <= team first <= anytime holds for any prices.

    club_old, club_new  each club's chance of scoring the game's first touchdown, before and after
    """
    out_t, out_a = np.array(team, float), np.array(anytime, float)
    for s in (0, 1):
        m = side == s
        g, n, t, a = game[m], new[m], team[m], anytime[m]
        lift = np.where(g > 0, (n / max(club_new[s], 1e-12)) / np.maximum(g / max(club_old[s], 1e-12), 1e-12), 1.0)
        second = np.maximum(t - g, 0)
        moved = second * lift
        if moved.sum() > 0:
            moved *= second.sum() / moved.sum() * (1 - club_new[s]) / max(1 - club_old[s], 1e-12)
        first = np.minimum(n + moved, 1)
        later = np.clip((a - t) / np.maximum(1 - t, 1e-12), 0, 1 - 1e-9)
        odds = later / (1 - later) * lift
        out_t[m], out_a[m] = first, first + (1 - first) * odds / (1 + odds)
    return out_t, out_a


def blend(names, side, game, team, anytime, dst, none, clubs, active, boards, weight):
    """One game. Returns None without a usable board, otherwise a dict with the new numbers.

    names     gsis_id of each player row; None for a club's unlisted players
    side      0 home, 1 away
    dst       (home, away) defense and special teams first, clubs their abbreviations
    clubs     (home, away)
    boards    {book: {selection: American price}}
    """
    game, team, anytime, side = (np.asarray(x) for x in (game, team, anytime, side))
    labels = [n if n else f"other:{s}" for n, s in zip(names, side)] + [market.DST + c for c in clubs] + [market.NO_TD]
    model = np.r_[game, dst, none].astype(float)
    p, used, refused = consensus(boards, labels, model, np.r_[np.asarray(active, float), 1, 1, 1])
    if p is None:
        return {"game": None, "books": [], "refused": refused}
    p = mix(model, p, weight)
    n = len(game)
    new, d = p[:n], p[n:n + 2]
    old_club = np.array([game[side == s].sum() + dst[s] for s in (0, 1)])
    new_club = np.array([new[side == s].sum() + d[s] for s in (0, 1)])
    t, a = follow(new, game, team, anytime, side, old_club, new_club)
    return {"game": new, "team": t, "any": a, "dst": d, "none": float(p[-1]), "club": new_club, "club_old": old_club, "books": used, "refused": refused}
