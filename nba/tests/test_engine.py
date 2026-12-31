"""Rules every simulated game must follow."""
import numpy as np
import pytest

from nba import players
from nba.engine import B, RATES, Noise, R, Sim, Teams, draw_minutes


def league_teams(games=2):
    """Average teams with an ordinary rotation."""
    avg = np.array(players.params()["average"])
    minutes = np.array([35, 34, 32, 30, 27, 22, 20, 16, 12, 7, 5, 0, 0], float)
    minutes *= 240 / minutes.sum()
    shape = (games, 2, len(minutes))
    rates = np.broadcast_to(avg / 5, shape + (len(RATES),)).copy()
    on = np.ones((games, 2))
    return Teams(rates=rates, minutes=np.broadcast_to(minutes, shape).copy(), spread=np.full(shape, 5.), starter=np.broadcast_to(np.where(np.arange(len(minutes)) < 5, .95, .03), shape).copy(),
                 play=np.where(minutes > 0, np.where(np.arange(len(minutes)) < 9, .99, .5), 0) * np.ones(shape), shot=on * 0, pace=np.ones(games), turnovers=on, trips=on, threes=on, average=avg)


@pytest.fixture(scope="module")
def sim():
    return Sim(league_teams(), 1500, seed=11, log=True).run()


def test_players_add_up_to_the_score(sim):
    assert (sim.box[..., B["PTS"]].sum(2) == sim.score).all()
    assert (sim.quarters.sum(1) == sim.score).all()


def test_box_scores_are_consistent(sim):
    b = {k: sim.box[..., i].astype(int) for k, i in B.items()}
    assert (sim.box >= 0).all()
    assert (b["PTS"] == 2 * b["FGM"] + b["3PM"] + b["FTM"]).all()
    for made, tried in (("FGM", "FGA"), ("3PM", "3PA"), ("FTM", "FTA"), ("3PA", "FGA"), ("3PM", "FGM"), ("ORB", "REB")):
        assert (b[made] <= b[tried]).all(), (made, tried)
    assert (b["AST"].sum(2) <= b["FGM"].sum(2)).all()
    assert (b["STL"].sum(2) <= b["TOV"].sum(2)[:, ::-1]).all()
    assert (b["BLK"].sum(2) <= (b["FGA"] - b["FGM"]).sum(2)[:, ::-1]).all()


def test_five_men_play_every_second(sim):
    length = 2880 + 300 * (sim.quarters[:, 4].sum(1) > 0)
    team = sim.box[..., B["SEC"]].sum(2) / 5
    regulation = length == 2880
    assert abs(team[regulation] - 2880).max() < 45  # seconds are rounded at random on every possession
    assert (team[~regulation] > 3100).all()


def test_nobody_plays_on_after_six_fouls(sim):
    assert sim.box[..., B["PF"]].max() == 6


def test_coaches_sit_men_in_foul_trouble(sim):
    """1.0% of men foul out (2024-25 and 2025-26). Without the bench and more careful play it was 3%."""
    out = lambda s: (s.box[..., B["PF"]][s.box[..., B["SEC"]] > 0] >= 6).mean()
    assert .006 < out(sim) < .018 < out(Sim(league_teams(), 400, seed=11, rules={"trouble": 0, "careful": 1}).run())


def test_whoever_shoots_well_plays_longer(sim):
    """A reserve makes more of his shots on his long nights, a star hardly, and neither makes more on average."""
    def shooting(s, k):
        b = s.box[:, :, k].reshape(-1, len(B)).astype(float)
        long = b[:, B["SEC"]] > b[:, B["SEC"]].mean()
        made = lambda rows: b[rows, B["FGM"]].sum() / b[rows, B["FGA"]].sum()
        return made(long) / made(~long), made(slice(None))

    apart = Sim(league_teams(), 1500, seed=11, noise=Noise(warm=0)).run()
    assert shooting(sim, 7)[0] > 1.1 and abs(shooting(sim, 0)[0] - 1) < .05
    for k in (0, 7):
        assert shooting(sim, k)[1] == pytest.approx(shooting(apart, k)[1], rel=.03)


def test_men_who_are_out_do_nothing(sim):
    assert sim.box[:, :, 11:].sum() == 0


def test_no_ties_and_clock_never_runs_back(sim):
    assert (sim.score[:, 0] != sim.score[:, 1]).all()
    period, clock = np.zeros(sim.n), np.full(sim.n, 720.)
    for rows, p, c, *_ in sim.log:
        later = p > period[rows]
        assert (p >= period[rows]).all() and (later | (c <= clock[rows] + 1e-3)).all()
        period[rows], clock[rows] = p, c


def test_same_seed_same_games():
    a, b, c = (Sim(league_teams(1), 60, seed=s).run() for s in (3, 3, 4))
    assert (a.box == b.box).all() and not (a.box == c.box).all()


def test_better_shooting_wins(sim):
    t = league_teams(1)
    t.shot[0, 0] = .15
    s = Sim(t, 1500, seed=5).run().score
    assert 4 < (s[:, 0] - s[:, 1]).mean() < 10


def test_average_teams_look_like_the_nba(sim):
    """Per team per game against 2023-24 to 2025-26, whose averages moved by 1 to 9% from year to year."""
    real = {"PTS": 114.1, "FGA": 88.8, "3PA": 36.4, "FTA": 22.3, "REB": 43.7, "ORB": 11.0, "AST": 26.4, "STL": 8.0, "BLK": 5.0, "TOV": 13.3, "PF": 19.2}
    got = sim.box.sum(2).mean((0, 1))
    for k, v in real.items():
        assert abs(got[B[k]] / v - 1) < (.04 if k in ("PTS", "FGA") else .1), (k, got[B[k]], v)
    margin = (sim.score[:, 0] - sim.score[:, 1]).std()
    assert 12.5 < margin < 15.5
    assert .02 < (sim.quarters[:, 4].sum(1) > 0).mean() < .08


def test_stars_get_their_own_rate():
    """Five men share each chance. A star's rate must survive playing next to other good players."""
    from nba.project import anchor

    t = league_teams(1)
    t.rates[0, 0, :5, [R["two"], R["three"], R["ast"]]] *= 1.3
    t.rates[0, 0, 5:, [R["two"], R["three"], R["ast"]]] *= .7
    aim = t.rates[0, 0, 0, R["two"]] / t.rates[0, 0, 6, R["two"]]
    t = anchor(t, np.array([-6.]), np.array([228.]), seed=2, trials=(600, 600, 600))
    s = Sim(t, 3000, seed=9).run()
    b = s.box[:, 0, :11].sum(0)
    rate = (b[:, B["FGA"]] - b[:, B["3PA"]]) / b[:, B["SEC"]]
    assert rate[0] / rate[6] == pytest.approx(aim, rel=.08)
    assert (s.score[:, 0] - s.score[:, 1]).mean() == pytest.approx(6, abs=1.2)
    assert s.score.sum(1).mean() == pytest.approx(228, abs=1.5)


def test_lead_is_worth_less_than_it_looks(sim):
    """Leads shrink: about a tenth of a point per point of lead each quarter in real games."""
    q = sim.quarters[:, :4].astype(float)
    lead = q[:, 0, 0] + q[:, 1, 0] - q[:, 0, 1] - q[:, 1, 1]
    third = q[:, 2, 0] - q[:, 2, 1]
    assert -.18 < np.polyfit(lead, third, 1)[0] < -.03


def test_late_fouls_do_not_pile_up_margins():
    # Trailing teams once fouled until they were down 9 and then stopped, which made 9 and 10 the most common finals.
    s = Sim(league_teams(4), 4000, seed=21).run().score
    m = np.bincount(np.minimum(abs(s[:, 0] - s[:, 1]), 30), minlength=31) / len(s)
    assert m[9:11].sum() < 1.15 * m[6:8].sum()


def test_day_to_day_players_can_sit_out():
    # The rule that eight men always play once kept a day-to-day starter in every simulated game.
    t = league_teams(1)
    t.fit = np.ones_like(t.play)
    t.fit[0, 0, [1, 4, 9]] = .85, .4, .2
    m = draw_minutes(np.random.default_rng(1), t, np.zeros(20000, int))
    share = (m[:, 0] > 0).mean(0)
    assert share[1] == pytest.approx(.85, abs=.01) and share[4] == pytest.approx(.4, abs=.012) and share[9] < .2 + .01
    assert ((m > 0).sum(-1) >= 8).all() and m.sum(-1) == pytest.approx(240, abs=.5)
    # Teammates pick up his minutes.
    out = m[:, 0, 1] == 0
    assert m[out, 0, 0].mean() > m[~out, 0, 0].mean() and m[out, 0, 5].mean() > m[~out, 0, 5].mean() + 1


def test_a_side_never_runs_out_of_men():
    t = league_teams(1)
    t.fit = np.full_like(t.play, .1)
    m = draw_minutes(np.random.default_rng(1), t, np.zeros(2000, int))
    assert ((m > 0).sum(-1) >= 8).all() and (m[:, :, 11:] == 0).all()


def test_healthy_teams_draw_the_same_games_as_before():
    t = league_teams(1)
    a = draw_minutes(np.random.default_rng(3), t, np.zeros(50, int))
    t.fit = np.ones_like(t.play)
    assert (draw_minutes(np.random.default_rng(3), t, np.zeros(50, int)) == a).all()
