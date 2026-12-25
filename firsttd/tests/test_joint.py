"""Hard rule 5: probabilities add to 1 and are in order, whatever the inputs."""
import numpy as np
import pytest

from firsttd import joint as jt


def random_games(seed, n=40, per=12):
    rng = np.random.default_rng(seed)
    game = rng.dirichlet([3, 4, 3, 4, .3, .3, .1], n)
    # Deliberately not consistent with `game`, so the repair is tested too.
    team = rng.dirichlet([3, 4, .4, .6], (n, 2))
    mu = rng.uniform(.1, 3, (n, 2, 2))
    index, side = np.repeat(np.arange(n), 2 * per), np.tile(np.repeat([0, 1], per), n)
    shares = [rng.dirichlet(np.full(per, .3), 2 * n).ravel() for _ in range(4)]
    ret = rng.dirichlet(np.full(per, .3), 2 * n).ravel() * .4
    return game, team, mu, index, side, *shares, ret


@pytest.mark.parametrize("seed", range(6))
def test_sums_and_order(seed):
    a = random_games(seed)
    g, t, y = jt.players(*a)
    game, index, side, ret = a[0], a[3], a[4], a[-1]
    for i in range(len(game)):
        dst = [game[i, 4 + s] * (1 - ret[(index == i) & (side == s)].sum()) for s in (0, 1)]
        jt.check(g[index == i], t[index == i], y[index == i], dst, game[i, 6])
    first = jt.club_first(game, a[1])
    assert np.allclose(first.sum(-1), 1) and (first[..., :3] >= jt.split_game(game) - 1e-12).all()
    # A club's players and returns add up to its chance of scoring at all.
    for s in (0, 1):
        m = (index == 0) & (side == s)
        assert t[m].sum() + first[0, s, 2] * (1 - ret[m].sum()) == pytest.approx(1 - first[0, s, 3])


def test_check_refuses_bad_numbers():
    with pytest.raises(ValueError):
        jt.check(np.array([.5]), np.array([.6]), np.array([.7]), [.1, .1], .1)
    with pytest.raises(ValueError):
        jt.check(np.array([.7]), np.array([.6]), np.array([.7]), [.1, .1], .1)


def test_anytime_matches_a_simulation():
    rng = np.random.default_rng(3)
    game, team = np.array([[.2, .25, .2, .2, .02, .03, .1]]), np.array([[[.35, .5, .05, .1], [.4, .4, .05, .15]]])
    mu = np.array([[[1.1, 1.6], [1, 1.2]]])
    row = [np.array([v]) for v in (.4, .1, .3, .15, 0.)]
    got = jt.players(game, team, mu, np.array([0]), np.array([0]), *row)[2][0]
    first = jt.club_first(game, team)[0, 0]
    any_td, back = 1 - first[3], first[2] / (1 - first[3])
    each = jt.chance_each(2.7 / (1 - back) / any_td)
    n = 400_000
    count = rng.binomial(jt.CHANCES, each, 8 * n)
    count = count[count > 0][:n]
    kind = rng.choice(3, n, p=first[:3] / any_td)
    hit = rng.random(n) < np.array([.4, .1, 0])[kind]
    full = (1 - back) * (1.1 * .3 + 1.6 * .15) / 2.7
    hit |= rng.random(n) > (1 - full) ** (count - 1)
    assert got == pytest.approx(any_td * hit.mean(), abs=.003)


def test_chance_each():
    for m in (1.0001, 1.2, 2, 3.5, 6):
        x = jt.chance_each(m)
        assert jt.CHANCES * x / (1 - (1 - x) ** jt.CHANCES) == pytest.approx(m, rel=1e-4)


def test_table():
    p = {"game": [.2, .25, .2, .2, .02, .03, .1], "team": {"home": [.35, .5, .05, .1], "away": [.4, .4, .05, .15]}}
    me = lambda i, r, c, k=0: {"gsis_id": i, "name": i or "Other players", "rush": r, "pass": c, "rush_full": r, "pass_full": c, "return": k}
    club = [me("a", .7, .1, .1), me("b", .2, .7), me(None, .1, .2, .9)]
    rows, dst, first = jt.table(p, {"home": club, "away": club}, {"home": (1.1, 1.6), "away": (1, 1.2)})
    assert sum(r["game_first"] for r in rows) + sum(dst.values()) + .1 == pytest.approx(1)
    assert dst["home"] == pytest.approx(.018) and rows[0]["game_first"] == pytest.approx(.2 * .7 + .25 * .1 + .02 * .1)
    assert jt.given_active(.1, .5) == .2 and jt.given_active(.1, 1) == .1


def test_doubtful_player_is_his_playing_chance_times_what_he_does_if_he_plays():
    """All three chances, divided by his chance of playing, are what they would be if he were sure to play."""
    game, team = np.array([[.2, .25, .2, .2, .02, .03, .1]]), np.array([[[.35, .5, .05, .1], [.4, .4, .05, .15]]])
    mu, row = np.array([[[1.1, 1.6], [1, 1.2]]]), np.array([.4, .1, .3, .15, 0.])
    run = lambda share, active: np.array(jt.players(game, team, mu, np.array([0]), np.array([0]), *share[:, None], active=np.array([active]))).ravel()
    sure = run(row, 1.0)
    for p in (.25, .5, .9):
        assert run(row * p, p) / p == pytest.approx(sure)
    assert run(row * .5, 1.0)[2] / .5 > sure[2] + .02                               # ignoring the doubt would overstate him
    assert run(row * 0, 0.0) == pytest.approx(0)


def test_calibration_keeps_the_rules():
    a = random_games(9)
    group = a[3] * 2 + a[4]
    for power in (.8, 1.3):
        s = [jt.sharpen(x, group, power) for x in a[5:9]]
        assert np.allclose(np.bincount(group, s[0]), 1)
        g, t, y = jt.players(*a[:5], *s, a[-1], later=.9)
        assert (g <= t + 1e-12).all() and (t <= y + 1e-12).all() and (y <= 1).all()
