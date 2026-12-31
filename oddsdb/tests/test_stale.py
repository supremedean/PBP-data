import json

from oddsdb import stale


def rows(prices):
    return [[book, 24.5, over, under] for book, (over, under) in prices.items()]


def page(at, prices, **more):
    return {"at": at, "players": {"1": {"PTS": rows(prices)}}, **more}


EVEN, SHORT = (-110, -110), (-160, 125)
OLD = dict.fromkeys("abcde", EVEN)
NEW = {**dict.fromkeys("abcd", SHORT), "e": EVEN}
T0, T5, T10 = "2026-12-31T00:00:00Z", "2026-12-31T00:05:00Z", "2026-12-31T00:10:00Z"


def test_the_book_that_has_not_moved_is_flagged_and_stays_until_it_does():
    first = stale.flags("nba", page(T5, NEW), page(T0, OLD))
    assert first == {"1": {"PTS": [["e", "over", T5]]}}
    again = stale.flags("nba", page(T10, NEW), page(T5, NEW, stale=first))
    assert again == first                                                      # nothing else moved, it is still waiting
    assert stale.flags("nba", page(T10, dict.fromkeys("abcde", SHORT)), page(T5, NEW, stale=first)) == {}


def test_nothing_is_flagged_without_a_recent_move_or_outside_the_nba():
    assert stale.flags("nba", page(T5, NEW), page(T0, NEW)) == {}              # apart, but nobody just moved
    assert stale.flags("nba", page("2026-12-31T00:30:00Z", NEW), page(T0, OLD)) == {}   # the last read is too old
    assert stale.flags("nfl", page(T5, NEW), page(T0, OLD)) == {} and stale.flags("nba", page(T5, NEW), None) == {}


def test_reading_every_minute_still_compares_five_minutes_back(tmp_path):
    from oddsdb import publish
    path, marks, found = tmp_path / "1.json", {}, []
    for minute in range(9):
        new = page(f"2026-12-31T00:{minute:02}:00Z", OLD if minute < 2 else NEW)      # four books move at minute 2
        if flags := publish._stale("nba", new, path, marks):
            new["stale"] = flags
        found.append(flags.get("1", {}).get("PTS"))
        path.write_text(json.dumps(new), encoding="utf-8")
    since = [["e", "over", "2026-12-31T00:04:00Z"]]                                    # the first read with one 4 minutes back, the least the check takes
    assert found == [None] * 4 + [since] * 5
