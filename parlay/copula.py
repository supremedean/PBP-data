"""The maths shared by the fit and the test. parlay-page.js does the same sums in the browser."""
import math

import numpy as np
from scipy.stats import norm

# 20-point Gauss-Legendre on [0, 1]
_X, _W = np.polynomial.legendre.leggauss(20)
_X, _W = (_X + 1) / 2, _W / 2


def both(pa, pb, rho):
    """Chance that two legs both hit, given each one's chance and their correlation."""
    if abs(rho) < 1e-12:
        return pa * pb
    h, k = norm.ppf(pa), norm.ppf(pb)
    r = rho * _X
    s = 1 - r * r
    dens = np.exp(-(h * h - 2 * r * h * k + k * k) / (2 * s)) / (2 * math.pi * np.sqrt(s))
    return float(pa * pb + rho * np.sum(_W * dens))


def tetrachoric(pa, pb, p11):
    """The correlation that makes both(pa, pb, rho) equal p11."""
    lo, hi = -0.99, 0.99
    if p11 <= both(pa, pb, lo):
        return lo
    if p11 >= both(pa, pb, hi):
        return hi
    for _ in range(50):
        mid = (lo + hi) / 2
        if both(pa, pb, mid) < p11:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def nearest_ok(c):
    """A set of pair correlations can disagree with itself. Pull them all toward zero a little at a time until they fit together,
    the same way factor() in parlay-model.js does."""
    c, eye, k = np.array(c, float), np.eye(len(c)), 1.0
    while k > 0.01:
        m = eye + (c - eye) * k
        if np.linalg.eigvalsh(m).min() > 1e-6:
            return m
        k *= 0.97
    return eye


def hits(ps, corr, sims=200000, seed=1):
    """Chance of exactly 0..n hits among legs with chances ps and correlation matrix corr."""
    ps = np.asarray(ps, float)
    z = np.random.default_rng(seed).standard_normal((sims, len(ps))) @ np.linalg.cholesky(nearest_ok(corr)).T
    count = (z < norm.ppf(ps)).sum(axis=1)
    return np.bincount(count, minlength=len(ps) + 1) / sims
