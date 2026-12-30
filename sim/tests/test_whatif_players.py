import numpy as np

from sim import whatif_players as wp
from sim.whatif import sample

TEAMS = [f"T{i:02}" for i in range(16)]


def squad(*active):
    return {"players": [{"id": "qb", "group": "QB", "active": .9, "share": .97}, *({"id": f"p{i}", "group": "WR", "active": a, "share": .8 - i / 10} for i, a in enumerate(active))]}


def test_the_quality_a_pair_needs_is_split_by_team():
    rng = np.random.default_rng(1)
    off, dfn = rng.normal(0, 3, 16), rng.normal(0, 2, 16)
    at = {t: i for i, t in enumerate(TEAMS)}
    rows = [(h, a, 0, 0, 0, .5 + off[at[h]] + dfn[at[a]] + 1, .5 + off[at[a]] + dfn[at[h]] - 1) for k in range(1, 8) for h, a in sample(k, TEAMS)]
    base, home, o, d, miss = wp.quality(rows, TEAMS)
    assert abs(home - 2) < .01 and miss < .01
    assert all(abs(base + o[at[h]] + d[at[a]] + home / 2 - q) < .02 for h, a, *_, q, _ in rows)


def test_only_what_changes_is_kept():
    before = {"a": (.5, .1, .2), "b": (.5, .1, .2), "gone": (.4, .1, .1)}
    move = wp.changed(before, {"a": (.6, .1, .1), "b": (.501, .1, .2)}, ["a", "b", "gone"])
    assert list(move) == ["a"] and move["a"] == [.405, 0, -.693]


def test_one_player_per_team_sits_in_each_run():
    runs = wp.asks({"A": squad(.95, .5, .001), "B": squad(.9)})
    assert runs == [("out", {"A": "p0", "B": "p0"}), ("out", {"A": "p1"}), ("in", {"A": "p1"}), ("in", {"A": "p2"})]


def test_the_newest_week_has_the_tables(tmp_path):
    assert wp.newest_engine(tmp_path) is None
    for week in ("2026-wk09", "2026-wk17"):
        (tmp_path / week).mkdir()
        (tmp_path / week / "engine.json").write_text("{}")
    (tmp_path / "2026-wk18").mkdir()
    assert wp.newest_engine(tmp_path) == "2026-wk17/engine.json"
