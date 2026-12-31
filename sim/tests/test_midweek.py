from datetime import datetime, timedelta, timezone

import numpy as np
import polars as pl
import pytest

from sim.ingest.store import AS_OF, Store
from sim.models import midweek as mw

UTC = timezone.utc
KICK = datetime(2026, 11, 8, 18, tzinfo=UTC)                        # a Sunday
WED, THU, SAT = (datetime(2026, 11, d, 1, tzinfo=UTC) for d in (5, 6, 7))    # 8 pm Eastern the day before
DNP, LP, FP = (k for v in ("DNP", "LP", "FP") for k, x in mw.SHORT.items() if x == v)


def setup(reports, status="none"):
    """reports: [(player, practice status, injury, seen, estimated)] for a team with players a and b, both in the last game."""
    side = {"game_id": "g", "team": "A"}
    inj = pl.DataFrame([{**side, "gsis_id": p, "practice_status": s, "report_primary_injury": i, "as_of_estimated": e, "as_of": t} for p, s, i, t, e in reports],
                       schema={"game_id": pl.String, "team": pl.String, "gsis_id": pl.String, "practice_status": pl.String, "report_primary_injury": pl.String, "as_of_estimated": pl.Boolean, "as_of": AS_OF})
    sched = pl.DataFrame([{"game_id": "g", "home_team": "A", "away_team": "B", "home_rest": 7, "away_rest": 7, "as_of": KICK - timedelta(days=90)}]).with_columns(pl.col("as_of").cast(AS_OF))
    df = pl.DataFrame([{**side, "gsis_id": p, "group": "WR", "kickoff": KICK, "report": status, "played_game": False} for p in "ab"])
    last = pl.DataFrame([{**side, "gsis_id": p, "last_code": 3, "later": False} for p in "ab"])
    return lambda at: mw.chances(Store({"injuries": inj, "schedule": sched}).view(at), df, last, np.array([0.7, 0.7]))


def test_each_practice_day_moves_the_chance():
    out, back = (setup([("a", x, "Ankle", WED, False), ("a", y, "Ankle", THU, False)]) for x, y in ((DNP, DNP), (DNP, FP)))
    first, second = out(WED)[0], out(THU)[0]
    assert second < first < 0.7 and second < 0.45 and back(THU)[0] > 0.9
    assert out(THU)[1] == 0.7                                        # not on the report: not ours to say


def test_a_morning_copy_belongs_to_the_day_before():
    again = setup([("a", DNP, "Ankle", WED, False), ("a", DNP, "Ankle", WED + timedelta(hours=11), False)])
    assert again(WED + timedelta(hours=12))[0] == pytest.approx(again(WED)[0])


def test_what_leaves_the_chance_alone():
    assert setup([("a", DNP, None, WED, False)])(WED)[0] == 0.7      # no injury named, mostly a day off
    assert setup([("a", DNP, "Ankle", WED, True)])(WED)[0] == 0.7    # nobody knows when that was public
    assert setup([("a", DNP, "Ankle", WED, False)])(SAT)[0] == 0.7   # game statuses are out
    assert setup([("a", DNP, "Ankle", WED, False)], "out")(WED)[0] == 0.7
    assert setup([("a", DNP, "Ankle", THU, False)])(WED)[0] == 0.7   # not seen yet


def test_rest_and_injury_groups():
    assert mw.injury_group("Not injury related - resting player") == "rest" and mw.injury_group("right Hamstring") == "hamstring" and mw.injury_group("") is None
    assert setup([("a", DNP, "Not injury related - resting player", WED, False)])(WED)[0] > 0.9
