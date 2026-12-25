"""Scores shared by the game and player backtests."""
import numpy as np


def brier(p, hit):
    return float(np.mean((np.asarray(p, float) - hit) ** 2))


def log_loss(p, hit):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return float(-np.mean(np.where(hit, np.log(p), np.log(1 - p))))


def buckets(p, hit, edges=np.linspace(0, 1, 11)):
    """(from, to, count, average forecast, share that happened) for each bucket with anything in it."""
    p, hit = np.asarray(p, float), np.asarray(hit, float)
    which = np.clip(np.searchsorted(edges, p, "right") - 1, 0, len(edges) - 2)
    return [(float(edges[b]), float(edges[b + 1]), int(m.sum()), float(p[m].mean()), float(hit[m].mean())) for b in range(len(edges) - 1) if (m := which == b).any()]


def gap(diff, group):
    """Average difference and its z score, treating everything from one game as a single draw because those results move together."""
    diff = np.asarray(diff, float)
    _, g = np.unique(np.asarray(group), return_inverse=True)
    total = np.bincount(g, diff - diff.mean())
    se = np.sqrt((total ** 2).sum()) / len(diff)
    return float(diff.mean()), float(diff.mean() / se) if se > 0 else 0.0
