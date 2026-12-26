"""The shared quote shape, on made-up records. No request leaves the machine."""
import json
import re
from pathlib import Path

import pytest

from feeds import contract

HERE = Path(__file__).parent
RECORDS = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))
receptions, runner, spread, points, double = RECORDS


def test_the_examples_follow_the_contract():
    assert [contract.problems(r) for r in RECORDS] == [[]] * len(RECORDS)
    assert all("synthetic" in r["flags"] for r in RECORDS)


def test_names_match_the_site():
    js = (HERE.parents[1] / "odds.js").read_text(encoding="utf-8")
    block = js[js.index("const NAMES = {") + 15:js.index("const SHORT")]
    site = {a or b: name for a, b, name in re.findall(r'(?:"([^"]+)"|(\w+)): "([^"]+)"', block)}
    assert site == contract.PROPS


def test_a_chance_needs_both_sides_priced():
    assert contract.fair(points) == {"over": .5, "under": .5}
    assert sum(contract.fair(receptions).values()) == pytest.approx(1)
    assert contract.fair(receptions)["over"] > .5
    assert contract.fair(spread) == {"home": .5, "away": .5}
    assert contract.fair(runner) is None and contract.fair(double) is None
    moved = {**points, "outcomes": [points["outcomes"][0], {**points["outcomes"][1], "line": 26.5}]}
    assert contract.fair(moved) is None


def test_what_a_pregame_run_may_use():
    assert contract.usable(receptions, "2030-01-06T15:30:00Z")
    assert not contract.usable(receptions, "2030-01-06T14:00:00Z")          # not read yet
    assert not contract.usable(receptions, "2030-01-06T17:00:00Z")          # two hours old, near kickoff
    assert contract.usable(points, "2030-01-06T20:00:00Z")                  # five hours old, three before the start
    assert contract.age_flags({**receptions, "source_updated_utc": "2030-01-06T18:05:00Z"}, "2030-01-06T19:00:00Z") == ["after_start"]


def test_bad_records_are_named():
    assert contract.problems({**points, "name": "PTS"})
    assert contract.problems({**points, "outcomes": [{"side": "over", "line": 25.5, "price": 0}]})
    nobody = {**points["subject"], "id": None}
    assert contract.problems({**points, "subject": nobody})
    assert not contract.problems({**points, "subject": nobody, "flags": ["unmatched"]})
    assert not contract.usable({**points, "flags": ["unmatched"]}, "2030-01-06T16:00:00Z")
