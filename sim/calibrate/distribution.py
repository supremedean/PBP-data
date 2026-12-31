"""Whole-number distributions, stored as (low, probs) where probs[i] is the chance of low + i, and their recalibration.

Every probability on the page has to come from one distribution, or a line ladder could contradict itself. So Recalibration
bends the whole cumulative curve instead of adjusting P(over) at one line.
"""
import numpy as np


def from_sims(values):
    """(low, probs) from one whole number per simulated game."""
    values = np.asarray(values)
    low = int(values.min())
    return low, np.bincount(values - low) / len(values)


def at_most(low, probs, x):
    """P(value <= x)."""
    i = int(np.floor(x)) - low
    return 0.0 if i < 0 else min(1.0, float(np.sum(probs[:i + 1])))


def over(low, probs, line):
    """P(over) with pushes left out, or None when only a push is possible."""
    above, under = 1 - at_most(low, probs, line), at_most(low, probs, np.ceil(line) - 1)
    return above / (above + under) if above + under > 1e-12 else None


def quantile(low, probs, q):
    return low + int(np.searchsorted(np.cumsum(probs), q - 1e-9))


def mean(low, probs):
    return low + float(np.arange(len(probs)) @ probs)


def crps(low, probs, value):
    """How far the whole distribution is from the result, in the stat's own units. A single guess scores its plain miss."""
    if value < low:
        low, probs = value, np.r_[np.zeros(low - value), probs]
    elif value > low + len(probs) - 1:
        probs = np.r_[probs, np.zeros(value - low - len(probs) + 1)]
    return float(((np.cumsum(probs) - (np.arange(low, low + len(probs)) >= value)) ** 2).sum())


def inside(below, through, a, b):
    """Part of a result's own probability step that lies between quantiles a and b.

    For yards this is almost always 0 or 1. For small counts such as touchdowns a plain "was it in the range" check comes
    out far too high, because one value can cover half the distribution. Averaged over many results this one comes out at
    exactly b - a when the distributions are right.
    """
    return np.clip(np.minimum(through, b) - np.maximum(below, a), 0, None) / np.maximum(through - below, 1e-12)


def logit(p):
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return np.log(p / (1 - p))


def sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -700, 700)))


def fit_trust(p, hit, pull=20.0):
    """(lift, trust) so that sigmoid(lift + trust * logit(p)) fits how often P(over) at the book's line came true.

    trust near one means the model's disagreements with the book were right as often as it said; near zero means they were
    noise. The pull is toward zero, worth roughly 200 props: believe the line until there is evidence against it.
    """
    x, y, v = np.c_[np.ones(len(p)), logit(np.asarray(p, float))], np.asarray(hit, float), np.zeros(2)
    x[:, 1] = np.clip(x[:, 1], -4, 4)
    for _ in range(50):
        q = sigmoid(x @ v)
        step = np.linalg.solve((x * (q * (1 - q))[:, None]).T @ x + pull * np.eye(2), x.T @ (y - q) - pull * v)
        v = v + step
        if np.abs(step).max() < 1e-9:
            break
    return float(v[0]), float(np.clip(v[1], 0, 1))


def toward_line(low, probs, line, lift, trust, book=.5):
    """Slides the whole distribution until P(over) at the line is the trusted value, so the chart and every other line follow.

    `book` is the chance the line stands for: even, or the fair chance in its two prices.
    """
    raw = over(low, probs, line)
    if raw is None or not 1e-6 < raw < 1 - 1e-6:
        return low, probs
    goal, a, b = sigmoid(logit(book) + lift + trust * (np.clip(logit(raw), -4, 4) - logit(book))), -30.0, 30.0
    for _ in range(60):
        mid = (a + b) / 2
        p = over(*Recalibration(mid).apply(low, probs), line)
        a, b = (mid, b) if p is None or p > goal else (a, mid)
    return Recalibration((a + b) / 2).apply(low, probs)


class Recalibration:
    """Replaces a cumulative probability F with sigmoid(shift + stretch * logit(F)).

    shift moves the distribution (above zero means results ran lower than forecast) and stretch changes its width (below one
    means it was too narrow). (0, 1) leaves it alone, and a light pull toward that keeps small samples from overreacting.
    """

    def __init__(self, shift=0.0, stretch=1.0):
        self.shift, self.stretch = float(shift), float(stretch)

    def curve(self, f):
        f = np.asarray(f, float)
        return np.where(f <= 0, 0.0, np.where(f >= 1, 1.0, sigmoid(self.shift + self.stretch * logit(f))))

    def apply(self, low, probs):
        c = self.curve(np.clip(np.cumsum(probs), 0, 1))
        c[-1] = 1.0
        return low, np.diff(c, prepend=0.0)

    @classmethod
    def fit(cls, below, through, pull=20.0):
        """below and through are F(result - 1) and F(result). Maximum likelihood by Newton steps with numeric slopes."""
        # A result the forecast called impossible still has to count, but only as very unlikely.
        below, through = np.asarray(below, float), np.asarray(through, float)
        flat = through - below < 1e-4
        below, through = np.where(flat, np.clip(below - 5e-5, 0, 1), below), np.where(flat, np.clip(through + 5e-5, 0, 1), through)

        def loss(v):
            r = cls(v[0], np.exp(v[1]))
            return -np.log(np.maximum(r.curve(through) - r.curve(below), 1e-12)).sum() + pull * (v ** 2).sum() / 2

        v, h = np.zeros(2), 1e-3
        e = np.eye(2) * h
        for _ in range(50):
            here = loss(v)
            grad = np.array([(loss(v + d) - loss(v - d)) / (2 * h) for d in e])
            hess = np.array([[(loss(v + a + b) - loss(v + a - b) - loss(v - a + b) + loss(v - a - b)) / (4 * h * h) for b in e] for a in e])
            w, q = np.linalg.eigh(hess)
            step = -q @ ((q.T @ grad) / np.maximum(w, 1.0))
            while loss(v + step) > here and np.abs(step).max() > 1e-7:
                step /= 2
            v = v + step
            if np.abs(step).max() < 1e-6:
                break
        return cls(v[0], np.exp(v[1]))
