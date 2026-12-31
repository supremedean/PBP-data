"""The bet log prices a line in the browser (split in bets.js). bets-split.json holds Python's answers, and must keep holding them."""
import json
from pathlib import Path

import pytest

from pricerun.combine import SHAPES, split


def test_the_saved_answers_are_still_pythons():
    saved = json.loads(Path(__file__).with_name("bets-split.json").read_text(encoding="utf-8"))
    assert saved["shapes"] == SHAPES, "the shapes changed: work out bets-split.json again"
    for league, stat, mean, line, over in saved["rows"]:
        assert split(mean, SHAPES[league][stat], line)[0] == pytest.approx(over, abs=1e-12), (league, stat, mean, line)
