import json
from datetime import datetime, timezone

from reports import feedcheck


def play(i, text="Run for 3.", wall="2026-12-27T18:00:00Z", home=0):
    return {"id": str(i), "text": text, "wallclock": wall, "clock": {"displayValue": "9:00"}, "period": {"number": 1},
            "awayScore": 0, "homeScore": home}


def test_compare_counts_real_differences_only():
    found = feedcheck.compare([play(1, "Run  for 3."), play(2), play(3)], [play(1, " Run for 3."), play(2, home=7), play(4)])
    assert [d["field"] for d in found["differ"]] == ["score"]
    assert len(found["only_summary"]) == 1 and len(found["only_quick"]) == 1


def test_each_finished_game_is_compared_once(tmp_path):
    event = {"id": "9", "shortName": "AAA @ BBB", "date": "2026-12-27T18:00Z", "status": {"type": {"state": "post"}}}
    playing = {**event, "id": "10", "status": {"type": {"state": "in"}}}

    def read(url):
        if "scoreboard" in url:
            return {"events": [event, playing]}
        return {"items": [play(1)]} if "/plays" in url else {"drives": {"previous": [{"plays": [play(1)]}]}}

    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    assert feedcheck.main(read, tmp_path, now) == 1
    assert feedcheck.main(read, tmp_path, now) == 0
    assert list(json.loads((tmp_path / "feed-check.json").read_text())) == ["9"]
    assert "AAA @ BBB" in (tmp_path / "feed-check.md").read_text()
