"""Small fitting helpers: multinomial logistic regression, log-odds blending and scores."""
import numpy as np
from scipy.optimize import minimize
from scipy.special import log_softmax, softmax


class Softmax:
    """Multinomial logistic regression with a ridge penalty. Inputs are standardized; the penalty is in units of rows."""

    def __init__(self, classes, ridge=20.0, start=None):
        """start: an earlier fit to begin from. It only saves time."""
        self.k, self.ridge, self.b = classes, ridge, None if start is None else start.b

    def fit(self, x, y, weight=None):
        self.mean, self.sd = x.mean(0), x.std(0) + 1e-9
        z = np.c_[np.ones(len(x)), (x - self.mean) / self.sd]
        w = np.ones(len(x)) if weight is None else weight
        hot = np.eye(self.k)[y]
        shape = (z.shape[1], self.k)

        def loss(flat):
            b = flat.reshape(shape)
            lp = log_softmax(z @ b, axis=1)
            g = z.T @ ((np.exp(lp) - hot) * w[:, None])
            g[1:] += self.ridge * b[1:]
            g[0] += 1e-3 * b[0]
            return -(w * (lp * hot).sum(1)).sum() + self.ridge / 2 * (b[1:] ** 2).sum() + 5e-4 * (b[0] ** 2).sum(), g.ravel()

        start = self.b if self.b is not None and self.b.shape == shape else np.zeros(shape)
        self.b = minimize(loss, start.ravel(), jac=True, method="L-BFGS-B", options={"maxiter": 300, "ftol": 1e-9}).x.reshape(shape)
        return self

    def predict(self, x):
        return softmax(np.c_[np.ones(len(x)), (x - self.mean) / self.sd] @ self.b, axis=1)


def blend(a, b, w):
    """Mix two sets of probabilities in log space and rescale. w is the weight on a."""
    p = np.exp(w * np.log(np.clip(a, 1e-9, 1)) + (1 - w) * np.log(np.clip(b, 1e-9, 1)))
    return p / p.sum(-1, keepdims=True)


def log_loss(p, y):
    return -np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1))


def brier(p, y):
    return ((p - np.eye(p.shape[1])[y]) ** 2).sum(1)


def paired(diff, seed=0, draws=4000, block=None):
    """Mean of a paired difference with a 95% bootstrap range. Resamples whole blocks when given."""
    rng = np.random.default_rng(seed)
    diff = np.asarray(diff, float)
    if block is not None:
        _, inv = np.unique(block, return_inverse=True)
        total, size = np.bincount(inv, diff), np.bincount(inv)
        pick = rng.integers(0, len(total), (draws, len(total)))
        means = total[pick].sum(1) / size[pick].sum(1)
    else:
        means = diff[rng.integers(0, len(diff), (draws, len(diff)))].mean(1)
    return float(diff.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))
