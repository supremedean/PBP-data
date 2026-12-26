"""The shared statistics: neutral is 50, both directions count the same, and no evidence means no difference."""
import pytest

from matchups import pull


def test_score_is_50_at_no_change_and_symmetric():
    assert pull.score(0, .1) == 50
    for change in (.01, .07, .3):
        up, down = pull.score(change, .1), pull.score(1 / (1 + change) - 1, .1)
        assert up > 50 > down and up + down == 100
    assert pull.score(None, .1) is None and pull.score(.1, None) is None and pull.score(-1, .1) == 0


@pytest.mark.parametrize("score, name", [
    (100, "Exceptional favorable"), (90, "Exceptional favorable"), (89, "Strong favorable"), (75, "Strong favorable"), (74, "Moderately favorable"), (60, "Moderately favorable"),
    (59, "Neutral"), (41, "Neutral"), (40, "Moderately unfavorable"), (26, "Moderately unfavorable"), (25, "Strong unfavorable"), (11, "Strong unfavorable"), (10, "Exceptional unfavorable"), (0, "Exceptional unfavorable")])
def test_band_edges(score, name):
    assert pull.band(score) == name
    assert pull.band(None) is None


def test_pulling():
    assert pull.split(0, 0, 1.3, 8) == 1          # no evidence: just his overall level
    assert pull.split(30, 20, 1.5, 8) == 1        # exactly his overall level
    assert 1 < pull.split(20, 10, 1, 8) < 2
    assert pull.effective([1, 1, 1, 1]) == 4 and pull.effective([1, 0, 0]) == 1 and pull.effective([]) == 0
    assert pull.reliability(0, 8) == 0 and pull.reliability(8, 8) == .5
    assert [pull.confidence(x) for x in (.6, .59, .35, .34)] == ["High", "Moderate", "Moderate", "Low"]
