"""Joins the team model and the player shares into one set of probabilities per game.

For every game the players, each club's unlisted players, each defense and special teams, and "no touchdown" add up to 1,
and a player's chances are always in order: game's first <= his club's first <= any time.

A kick or punt returned by a listed player counts for him, as the books and exchanges we checked settle it. What is left of a
club's return and defensive touchdowns belongs to its defense and special teams.
"""
import numpy as np

from sim.features.scoring import load_params

RUSH, PASS, RETURN, NONE = range(4)


def split_game(game):
    """[games, 7] in team.OUTCOMES order to [games, side, (rush, pass, return)]."""
    g = np.atleast_2d(np.asarray(game, float))
    return np.stack([g[:, [0, 1, 4]], g[:, [2, 3, 5]]], axis=1)


def club_first(game, team):
    """Each club's own first touchdown, [games, side, (rush, pass, return, none)], made consistent with the game's first.

    Scoring the game's first touchdown means scoring your own first, so no entry may be smaller than the game's. Whatever the
    team model puts above that is kept in proportion.
    """
    g, t = split_game(game), np.asarray(team, float).reshape(-1, 2, 4)
    extra = np.concatenate([np.maximum(t[..., :3] - g, 0), np.maximum(t[..., 3:], 1e-9)], axis=-1)
    room = 1 - g.sum(-1, keepdims=True)
    extra *= room / extra.sum(-1, keepdims=True)
    return np.concatenate([g + extra[..., :3], extra[..., 3:]], axis=-1)


CHANCES = load_params()["count_chances"]     # a club's touchdowns are a binomial over this many chances, as in the shared usage module


LEAST_ACTIVE = 0.02                          # below this a player is as good as out and nothing is divided by his chance of playing


def chance_each(mean, n=CHANCES):
    """Chance per try of a binomial count whose average, given at least one, is `mean`. Bisection, because the average only rises with it."""
    m = np.clip(np.asarray(mean, float), 1 + 1e-9, 0.95 * n)
    lo, hi = np.full(m.shape, 1e-9), np.full(m.shape, 0.999)
    for _ in range(50):
        mid = (lo + hi) / 2
        high = n * mid / -np.expm1(n * np.log1p(-mid)) > m
        lo, hi = np.where(high, lo, mid), np.where(high, mid, hi)
    return (lo + hi) / 2


def later_miss(share, each, n=CHANCES):
    """E[(1 - share)^(N - 1)] when N is at least 1: the chance of missing out on every later touchdown."""
    q = np.clip(1 - share, 1e-9, 1)
    none = (1 - each) ** n
    return np.clip(((1 - each * (1 - q)) ** n - none) / (q * (1 - none)), 0, 1)


def sharpen(share, group, power):
    """Raises shares to a power and rescales them to 1 within each group. Above 1 favors the leaders, below 1 evens them out."""
    if power == 1:
        return share
    group = np.unique(group, return_inverse=True)[1]
    x = np.where(share > 0, np.maximum(share, 1e-12) ** power, 0.0)
    return x * (np.bincount(group, share) / np.maximum(np.bincount(group, x), 1e-12))[group]


def players(game, team, expected, index, side, rush, pass_, rush_full, pass_full, ret, later=1.0, active=1.0, tilt=(0.0, 1.0)):
    """Probabilities for many players in many games at once.

    game      [games, 7]     the game's first touchdown, team.OUTCOMES order
    team      [games, 2, 4]  each club's first touchdown: rush, pass, return, none
    expected  [games, 2, 2]  each club's expected rushing and receiving touchdowns
    index, side              which game and which club (0 home, 1 away) each row belongs to
    later                    calibration of the chance of scoring after the club's first touchdown; 1 leaves it alone
    tilt                     (shift, slope) on the log odds of scoring only later, a second calibration. Slope must be above 0, so it never reorders anyone
    active                   each row's chance of playing. Shares are averages over playing (with it) and not playing (zero)
    the rest                 each row's shares; over a club's rows they add to 1
    """
    g, t = split_game(game), club_first(game, team)
    a, b = g[index, side], t[index, side]
    share = np.stack([rush, pass_, ret], axis=-1)
    game_first, team_first = (a * share).sum(-1), (b[:, :3] * share).sum(-1)
    any_td = np.maximum(1 - b[:, NONE], 1e-12)
    # Later touchdowns do not grow in step with a share, so they are worked out as if he plays and then weighted by the
    # chance that he does. Using his averaged share would overstate a doubtful player's anytime chance.
    plays = np.clip(np.broadcast_to(np.asarray(active, float), any_td.shape), LEAST_ACTIVE, 1)
    returns = b[:, RETURN] / any_td                                        # part of a club's touchdowns that are not by the offense
    mu = np.maximum(np.asarray(expected, float).reshape(-1, 2, 2)[index, side], 1e-6)
    offense = mu.sum(-1)
    each = chance_each(offense / (1 - np.minimum(returns, 0.9)) / any_td)
    full = (1 - returns) * (mu[:, 0] * rush_full + mu[:, 1] * pass_full) / offense + returns * ret
    early = np.minimum(team_first / plays / any_td, 1)
    found = 1 - later_miss(np.clip(full / plays, 0, 1), each)
    if tuple(tilt) != (0.0, 1.0):
        x = np.clip(found, 1e-9, 1 - 1e-9)
        found = np.where(found > 0, 1 / (1 + np.exp(np.clip(-(tilt[0] + tilt[1] * np.log(x / (1 - x))), -500, 500))), 0.0)
    anytime = team_first + plays * later * any_td * (1 - early) * found
    return game_first, team_first, np.clip(np.maximum(anytime, team_first), 0, 1)


def check(game_first, team_first, anytime, dst, none, tol=1e-6):
    """Raises if a game breaks the rules on sums and order."""
    total = float(np.sum(game_first) + np.sum(dst) + none)
    if abs(total - 1) > tol:
        raise ValueError(f"probabilities add to {total:.6f}")
    if np.any(game_first > team_first + tol) or np.any(team_first > anytime + tol) or np.any(np.asarray(game_first) < -tol) or np.any(np.asarray(anytime) > 1 + tol):
        raise ValueError("a player's probabilities are out of order")


def given_active(p, p_active):
    """Chance if he plays. Books void a bet on a player who does not take a snap, so this is what a price is compared with."""
    return min(1.0, p / p_active) if p_active and p_active > LEAST_ACTIVE else p


def table(prediction, shares, expected, calibration=None):
    """One game. `shares` is {"home": [...], "away": [...]} from Usage.team, `expected` {"home": (rush, pass), "away": ...}.

    Returns (rows, dst, first): rows are the share rows with game_first, team_first and anytime added, dst is each club's defense
    and special teams after listed returners, first is each club's own first-touchdown split.
    """
    rows = [{**p, "side": s} for s in ("home", "away") for p in shares[s]]
    col = lambda k: np.array([float(r.get(k) or 0) for r in rows])
    side = np.array([0 if r["side"] == "home" else 1 for r in rows])
    ret = np.array([0.0 if r["gsis_id"] is None else float(r.get("return") or 0) for r in rows])
    cal = {"power": 1.0, "later": 1.0, "tilt": (0.0, 1.0), **(calibration or {})}
    game, team = np.array([prediction["game"]]), np.array([[prediction["team"]["home"], prediction["team"]["away"]]])
    g, t, a = players(game, team, np.array([[expected["home"], expected["away"]]]), np.zeros(len(rows), int), side,
                      *(sharpen(col(k), side, cal["power"]) for k in ("rush", "pass", "rush_full", "pass_full")), ret, cal["later"], np.array([float(r.get("p_active", 1.0)) for r in rows]), cal["tilt"])
    dst = {s: float(prediction["game"][4 + i] * (1 - ret[side == i].sum())) for i, s in enumerate(("home", "away"))}
    check(g, t, a, list(dst.values()), prediction["game"][6])
    for r, x, y, z in zip(rows, g, t, a):
        r.update(game_first=float(x), team_first=float(y), anytime=float(z))
    first = club_first(game, team)[0]
    return rows, dst, {"home": first[0].tolist(), "away": first[1].tolist()}
