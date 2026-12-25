"""Prices, no-vig probabilities, edge and expected value.

A first-touchdown market is one bet with many outcomes: every listed player, the two defenses, and "no touchdown".
Anything the book does not list still has some chance, so the listed outcomes sum to less than 1 after the margin
is removed. An anytime market has only a "yes" side, so its margin can only be removed by assuming how many
players score; `devig_anytime` says so in its result.
"""
import json
from pathlib import Path

import numpy as np
from scipy.optimize import brentq, minimize_scalar

RULES = Path(__file__).with_name("rules.json")
NO_TD, DST = "NO_TD", "DST:"                 # selection keys other than a player's gsis_id; "DST:KC"
METHODS = ("multiplicative", "power", "shin")
NO_TD_RATE = 0.0052                          # 7 of 1,337 games from 2016 to 2020 had no touchdown. Later seasons are for testing, so they are not counted
DST_RATE = 0.0568                            # 76 of the same games began with a defense or return touchdown
UNLISTED = 0.02                              # assumed chance that a player the book left out scores first; replace it with the model's own number


# -- conversions -----------------------------------------------------------------------------------------------------

def decimal(american):
    """Total return per $1 staked."""
    a = float(american)
    if not np.isfinite(a) or abs(a) < 100:
        raise ValueError(f"not an American price: {american!r}")
    return 1 + (a / 100 if a > 0 else 100 / -a)


def implied(american):
    """Break-even probability, margin included."""
    return 1 / decimal(american)


def from_decimal(d):
    """American price for a decimal one."""
    if not d > 1:
        raise ValueError(f"not a decimal price: {d!r}")
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def fair(p):
    """American price that breaks even at probability p. None when p is 0 or 1."""
    return None if p is None or not 0 < p < 1 else from_decimal(1 / p)


# -- removing the margin ---------------------------------------------------------------------------------------------

def devig(q, total=1.0, method="power"):
    """No-vig probabilities for a set of break-even probabilities q, summing to `total`.

    multiplicative  the same share is taken off every price
    power           every price is raised to the same power, which takes more off longshots
    shin            Shin (1993): the margin protects the book from bettors who already know the result, also hitting longshots harder
    """
    q = np.asarray(q, float)
    if not len(q):
        return q
    if ((q <= 0) | (q >= 1)).any() or not 0 < total <= 1:
        raise ValueError("prices must imply chances between 0 and 1")
    s = q.sum()
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    if method == "multiplicative" or abs(s - total) < 1e-12 or len(q) == 1:
        return q * total / s
    if method == "power":
        gap = lambda k: (q ** k).sum() - total
        low, high = (1.0, 2.0) if s > total else (1e-6, 1.0)
        while gap(high) > 0 and high < 512:
            high *= 2
        # Below the total even at power zero cannot happen with two or more prices unless total > count.
        return q ** brentq(gap, low, high, xtol=1e-13)
    book = s / total
    if book <= 1:                                                 # no margin to explain, so Shin's model has no answer
        return q * total / s
    r = q / total                                                 # solve on a full book, then scale back
    if (r * r).sum() >= book:                                     # a near-certain favorite in a short list: no share of insiders explains it
        return devig(q, total, "power")
    solve = lambda z: (np.sqrt(z * z + 4 * (1 - z) * r * r / book) - z) / (2 * (1 - z))
    p = solve(brentq(lambda z: solve(z).sum() - 1, 0.0, 1 - 1e-9, xtol=1e-14))
    return p / p.sum() * total


def devig_first(prices, method="power", unlisted=UNLISTED, no_td=NO_TD_RATE, dst=DST_RATE):
    """No-vig chances for a first-touchdown market.

    prices    {selection: American price}. Selections are gsis_ids, "DST:<club>" and "NO_TD".
    unlisted  chance that a player the book does not list scores first
    no_td     chance of no touchdown, used only when the book does not price it
    dst       chance of a defense or return touchdown, used only when no defense is listed
    """
    names = [k for k, v in prices.items() if v is not None]
    left, assumed = unlisted, {"unlisted": unlisted}
    if NO_TD not in names:
        left, assumed["no_td"] = left + no_td, no_td
    if not any(n.startswith(DST) for n in names):
        left, assumed["dst"] = left + dst, dst
    q = np.array([implied(prices[n]) for n in names])
    p = devig(q, 1 - left, method)
    return {"p": dict(zip(names, map(float, p))), "assumed": assumed, "leftover": float(left), "hold": float(1 - (1 - left) / q.sum()) if len(q) else None, "book_sum": float(q.sum()), "method": method}


def unpriced(prices, chances, other, dst, none):
    """What a book's board leaves out, by our own numbers: the unlisted, no_td and dst arguments of devig_first.

    chances  {gsis_id: chance of scoring the game's first touchdown} for every player the model lists
    other    the model's chance for everyone it does not list
    dst      {club: chance} of a defense or return touchdown first
    none     chance of no touchdown
    """
    priced = {k for k, v in prices.items() if v is not None}
    left = other + sum(p for who, p in chances.items() if who not in priced)
    if any(k.startswith(DST) for k in priced):                    # one defense priced and the other not
        left += sum(p for club, p in dst.items() if DST + club not in priced)
    return {"unlisted": float(min(max(left, 0.0), 0.5)), "no_td": float(none), "dst": float(sum(dst.values()))}


def expected_scorers(total):
    """Different players with an offensive touchdown in a game, from the closing total. Fitted on 1,337 games, 2016 to 2020."""
    return max(0.5, SCORERS[0] + SCORERS[1] * float(total))


SCORERS = (-1.0563, 0.11367)


def devig_anytime(prices, expected, method="power"):
    """No-vig chances for "yes" prices only.

    ASSUMPTION: the listed players' chances sum to `expected`, the number of different players likely to score
    (expected_scorers(total), less a little for unlisted players). Nothing in the prices themselves can confirm it, so these
    numbers are weaker than the first-touchdown ones, and `assumed` is always True.
    """
    names = [k for k, v in prices.items() if v is not None]
    q = np.array([implied(prices[n]) for n in names])
    if not len(q) or not 0 < expected < len(q):
        return {"p": {}, "assumed": True, "method": method, "expected": expected}
    if method == "multiplicative":
        p = np.minimum(q * expected / q.sum(), 0.99)
    else:                                                         # Shin's model needs outcomes that exclude each other, so power is used
        p = q ** brentq(lambda k: (q ** k).sum() - expected, 1e-6, 64, xtol=1e-12)
    return {"p": dict(zip(names, map(float, p))), "assumed": True, "method": "multiplicative" if method == "multiplicative" else "power", "expected": float(expected)}


def team_view(novig, club_of):
    """The market's own team split: sum each club's players. club_of maps gsis_id to club."""
    out = {}
    for k, p in novig.items():
        name = "none" if k == NO_TD else f"{k[len(DST):]} dst" if k.startswith(DST) else club_of.get(k, "unknown")
        out[name] = out.get(name, 0.0) + p
    return out


# -- settlement ------------------------------------------------------------------------------------------------------

def rules(path=RULES):
    return json.loads(path.read_text(encoding="utf-8"))["books"]


def rule(book, name, table=None):
    """(value, verified). An unknown book or field is (None, False); nothing is assumed."""
    r = ((table or rules()).get(book) or {}).get(name) or {}
    return r.get("value"), bool(r.get("verified"))


def settle_first(book, p_offense, p_return=0.0, p_void=0.0, p_late=0.0, table=None):
    """Chances that a first-touchdown bet on a player wins, is refunded, or loses, under one book's rules.

    p_offense  he scores the game's first touchdown on offense
    p_return   he scores it on a kick or punt return
    p_void     he does not play
    p_late     he plays, but his first snap comes after the first touchdown
    """
    credit, credit_ok = rule(book, "returner_credited_to_player", table)
    late, late_ok = rule(book, "enters_after_first_td", table)
    notes = []
    if p_return and not credit_ok:
        notes.append("return touchdowns are left out: this book's rule on them is not confirmed")
    if p_late and not late_ok:
        notes.append("a player who enters after the first touchdown is counted as a loss: this book's rule is not confirmed")
    win = p_offense + (p_return if credit and credit_ok else 0.0)
    void = p_void + (p_late if late == "void" and late_ok else 0.0)
    return {"win": win, "void": void, "lose": max(0.0, 1 - win - void), "notes": notes}


def value(american, win, void=0.0):
    """Expected profit per $1 staked. A void returns the stake."""
    return win * (decimal(american) - 1) - max(0.0, 1 - win - void)


def closing_value(american, closing_novig):
    """Closing line value per $1: what the price taken was worth at the no-vig chance the market closed at. Above 0 beats the close."""
    return decimal(american) * closing_novig - 1


def quote(american, settled, novig=None, at=None):
    """What the page shows for one price. Edge compares chances given that the bet has action, as the book's price does."""
    action = 1 - settled["void"]
    p = settled["win"] / action if action > 0 else 0.0
    return {"price": int(american), "novig": None if novig is None else round(novig, 5), "edge": None if novig is None else round(p - novig, 5), "ev": round(value(american, settled["win"], settled["void"]), 4), "at": at}


# -- blending --------------------------------------------------------------------------------------------------------

def pool(model, market, w):
    """Weighted average in log space, rescaled to sum to 1. w is the weight on the model."""
    p = w * np.log(np.clip(model, 1e-9, 1)) + (1 - w) * np.log(np.clip(market, 1e-9, 1))
    p = np.exp(p - p.max())
    return p / p.sum()


def learn_weight(games, least=50):
    """The model weight that scores best on earlier games.

    games: list of (model probabilities, market probabilities, index of what happened), each a full set summing to 1.
    Returns {"w", "loss", "loss_model", "loss_market", "n"}; w is None with fewer than `least` games.
    """
    loss = lambda w: float(np.mean([-np.log(max(pool(m, k, w)[y], 1e-12)) for m, k, y in games]))
    if len(games) < least:
        return {"w": None, "n": len(games)}
    best = minimize_scalar(loss, bounds=(0, 1), method="bounded", options={"xatol": 1e-4})
    ends = {0.0: loss(0.0), 1.0: loss(1.0), float(best.x): float(best.fun)}
    w = min(ends, key=ends.get)
    return {"w": w, "loss": ends[w], "loss_model": ends[1.0], "loss_market": ends[0.0], "n": len(games)}


def compare_methods(games):
    """Log loss of each de-vig method. games: list of (prices dict, winning selection or None if unlisted)."""
    out = {}
    for m in METHODS:
        p = [devig_first(prices, m) for prices, _ in games]
        out[m] = float(np.mean([-np.log(max(d["p"].get(won, d["leftover"]), 1e-12)) for d, (_, won) in zip(p, games)])) if games else None
    return out
