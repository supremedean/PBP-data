"""Three small building blocks: shrunken rates, quantile tables and logistic models on category codes."""
import numpy as np

Q = 1000  # points kept per distribution


def rates(code, hit, n, k=20, within=()):
    """Hit rate per code, pulled toward its parent groups by k pseudo-plays. Parents run from narrow to broad."""
    code, hit = np.asarray(code), np.asarray(hit, float)
    base = np.full(n, hit.mean())
    for w in reversed(within):
        size = w.max() + 1
        base = (np.bincount(w[code], hit, minlength=size)[w] + 5 * base) / (np.bincount(w[code], minlength=size)[w] + 5)
    return (np.bincount(code, hit, minlength=n) + k * base) / (np.bincount(code, minlength=n) + k)


def points(values):
    return np.quantile(np.asarray(values), (np.arange(Q) + 0.5) / Q, method="inverted_cdf")


def table(code, values, n, least=40, within=()):
    """One sorted sample of values per code. A thin code uses the first of its parent groups with enough plays, then everything."""
    code, values = np.asarray(code, int), np.asarray(values)
    out = np.zeros((n, Q), np.int16)
    for c in range(n):
        pools = [code == c] + [w[code] == w[c] for w in within]
        out[c] = points(next((values[m] for m in pools if m.sum() >= least), values))
    return out


def censored(values, ended):
    """Gain distribution when plays that reached the end zone only show a minimum (Kaplan-Meier)."""
    values, ended = np.asarray(values), np.asarray(ended, bool)
    steps = np.unique(values[ended])
    alive = np.array([(values >= v).sum() for v in steps])
    done = np.array([(values[ended] == v).sum() for v in steps])
    cdf = 1 - np.cumprod(1 - done / alive)
    at = np.searchsorted(cdf, (np.arange(Q) + 0.5) / Q)
    return np.append(steps, 99)[at].astype(np.int16)


def censored_table(code, values, ended, n, least=60):
    """Thin codes use the next one up, so codes should be ordered from near to far."""
    code, values, ended = map(np.asarray, (code, values, ended))
    out = np.zeros((n, Q), np.int16)
    for c in range(n):
        m = code == c
        if m.sum() < least:
            m = np.abs(code - c) <= 1
        out[c] = censored(values[m], ended[m]) if m.sum() >= least else censored(values, ended)
    return out


def rank(tab, code, value):
    """Where each value sits in its league distribution, 0 to 1, taking the middle of ties."""
    out = np.empty(len(value))
    for c in np.unique(code):
        m = code == c
        out[m] = (np.searchsorted(tab[c], value[m], "left") + np.searchsorted(tab[c], value[m], "right")) / (2 * Q)
    return out


def tilt(p, shift):
    """Move a probability by a shift on the logit scale. On a quantile, a positive shift means larger values."""
    if np.ndim(shift) == 0 and shift == 0:
        return p
    e = np.exp(shift)
    return p * e / (1 - p + p * e)


def scale(p, shift):
    """Move the chance of a rare event in proportion to a shift.

    Team and player effects are fitted as straight-line changes in the rate. For a rare event tilt() would turn a large one into far
    more than was fitted, and would raise the average whenever shifts vary. A shift of 1 about doubles the rate here.
    """
    return np.clip(p * (1 + (1 - p) * shift), p / 5, 0.9)


def draw(tab, code, u):
    return tab[code, (u * Q).astype(np.int32)]


class Logit:
    """Logistic model whose inputs are category codes, so a prediction is a few table lookups."""

    def __init__(self, coefs):
        self.coefs = coefs

    @staticmethod
    def fit(codes, y, sizes, ridge=2.0, rounds=8):
        y = np.asarray(y, float)
        start = np.cumsum([1] + list(sizes))
        cols = [np.asarray(c) + s for c, s in zip(codes, start)]
        width = start[-1]
        beta = np.zeros(width)
        beta[0] = np.log(y.mean() / (1 - y.mean()))
        penalty = np.full(width, ridge)
        penalty[0] = 1e-6
        full = [np.zeros(len(y), int)] + cols
        for _ in range(rounds):
            p = 1 / (1 + np.exp(-sum(beta[c] for c in full)))
            w, r = p * (1 - p), y - p
            grad = sum(np.bincount(c, r, minlength=width) for c in full) - penalty * beta
            hess = np.diag(penalty)
            for a in full:
                for b in full:
                    hess += np.bincount(a * width + b, w, minlength=width * width).reshape(width, width)
            beta += np.linalg.solve(hess, grad)
        return Logit([beta[:1]] + [beta[s:s + n] for s, n in zip(start, sizes)])

    def logit(self, *codes):
        return self.coefs[0][0] + sum(b[c] for b, c in zip(self.coefs[1:], codes))

    def predict(self, *codes, shift=0):
        return 1 / (1 + np.exp(-self.logit(*codes) - shift))
