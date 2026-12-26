"""Shared statistics: how much of what a player or team did in one situation is real, and how to say it.

Everything here works on plain numbers; `split`, `reliability` and `effective` also take arrays or polars columns.
"""
import math

# Lowest score of each band but the last. The same distance from 50 on either side gets the mirror name.
BANDS = ((90, "Exceptional favorable"), (75, "Strong favorable"), (60, "Moderately favorable"))
AGAINST = ((10, "Exceptional unfavorable"), (25, "Strong unfavorable"), (40, "Moderately unfavorable"))


def split(y, e, own, k):
    """His ratio in one situation: `y` seen, `e` expected at the league rate, `own` his overall ratio, `k` how hard it is pulled to 1.

    1 means he does there what his overall level says he should.
    """
    return (y + k) / (own * e + k)


def effective(weights):
    """How many equally weighted plays the weighted ones are worth."""
    weights = list(weights)
    total = sum(weights)
    return total * total / sum(w * w for w in weights) if total else 0.0


def reliability(e, k):
    """The share of the estimate that is his own evidence; the rest is the pull to average."""
    return e / (e + k)


def confidence(rel):
    return "High" if rel >= .6 else "Moderate" if rel >= .35 else "Low"


def score(change, spread):
    """0 to 100: where a change of `change` (0.1 is 10% more) sits, given how much such changes usually spread. 50 is neutral."""
    if change is None or spread is None or spread <= 0:
        return None
    if change <= -1:
        return 0
    return round(50 * (1 + math.erf(math.log1p(change) / (1.6 * spread) / math.sqrt(2))))


def band(score):
    if score is None:
        return None
    return next((name for least, name in BANDS if score >= least), None) or next((name for most, name in AGAINST if score <= most), "Neutral")
