from datetime import timedelta

from sim import farcheck
from sim.timeutil import utc

AT = utc("2027-01-03T16:00:00Z")


def stat(median, own=None):
    return {"mean": median, "q": [0, 0, median, 0, 0], **({"line": {"own": {"q": [0, 0, own, 0, 0]}}} if own is not None else {})}


def game(*players, kickoff="2027-01-03T18:00:00Z"):
    return {"meta": {"game": "2026_17_A_B", "espn": "1", "kickoff": kickoff, "home": {"abbr": "B"}}, "players": list(players)}


def player(pid, stats, pos="WR", reasons=()):
    return {"id": pid, "name": pid, "pos": pos, "stats": stats, "reasons": list(reasons)}


def page(players, at="2027-01-03T15:50:00Z"):
    return {"at": at, "players": players}


def rows(line, books=3):
    return [[f"book{i}", line, -110, -110] for i in range(books)]


def test_two_stats_far_from_three_books_is_a_case():
    g = game(player("far", {"RECY": stat(50, own=20), "REC": stat(2)}), player("one", {"RECY": stat(20), "REC": stat(5)}),
             player("few", {"RECY": stat(5), "REC": stat(1)}), player("small", {"STL": stat(0), "BLK": stat(0)}))
    prices = page({"far": {"RECY": rows(50.5), "REC": rows(4.5)}, "one": {"RECY": rows(50.5), "REC": rows(4.5)},
                   "few": {"RECY": rows(50.5, 2), "REC": rows(4.5, 2)}, "small": {"STL": rows(1.5), "BLK": rows(0.5)}})
    found = farcheck.cases("nfl", g, prices, AT)
    assert list(found) == ["nfl 1 far"] and "RECY 20 against 50.5" in found["nfl 1 far"]      # the model's own number, not the published one


def test_quarterbacks():
    backup = player("backup", {"ATT": {"mean": 1}}, pos="QB")
    starter = player("starter", {"ATT": {"mean": 33}}, pos="QB", reasons=["Expected to start"])
    prices = page({"backup": {"PASSY": rows(220.5, 1)}, "starter": {"TD": rows(0.5)}})
    assert set(farcheck.cases("nfl", game(backup, starter), prices, AT)) == {"nfl 1 backup qb", "nfl 1 starter qb"}
    later = game(starter, kickoff="2027-01-04T18:00:00Z")      # books may not have him up yet
    assert farcheck.cases("nfl", later, prices, AT) == {}
    assert farcheck.cases("nfl", game(starter), page(prices["players"], at="2027-01-03T06:00:00Z"), AT) == {}      # old prices say nothing


def test_report_lists_each_case_once_and_comments_only_on_quarterbacks():
    issues, calls = [], []

    def call(path, method="GET", **body):
        calls.append((method, path))
        if method == "GET":
            return issues
        if path == "issues":
            issues.append({"number": 7, "body": body["body"]})
        elif method == "PATCH":
            issues[0]["body"] = body["body"]

    assert farcheck.report({}, AT, call) == "no change"
    assert farcheck.report({"a": "A --> odd."}, AT, call) == "opened"
    assert farcheck.report({}, AT, call) == "no change" and farcheck.report({"a": "A --> odd."}, AT, call) == "no change"
    assert farcheck.report({"b": "B."}, AT + timedelta(days=8), call) == "added"
    assert not any(path.endswith("comments") for _, path in calls)
    assert farcheck.report({"nfl 1 2 qb": "Q."}, AT + timedelta(days=8), call) == "added"
    assert [path for _, path in calls if path.endswith("comments")] == ["issues/7/comments"]
    seen = farcheck.read_seen(issues[0]["body"])
    assert set(seen) == {"a", "b", "nfl 1 2 qb"} and seen["a"][1] == "A --> odd."
    assert "Week of 2026-12-28: 1" in issues[0]["body"] and "Week of 2027-01-11: 2" in issues[0]["body"]
    assert farcheck.report({"c": "C."}, AT + timedelta(weeks=20), call) == "added"
    assert set(farcheck.read_seen(issues[0]["body"])) == {"c"}      # old weeks drop off


def test_the_issue_body_and_the_fetching_are_capped(tmp_path):
    bodies = []
    farcheck.report({f"k{i}": "x" * 200 for i in range(400)}, AT, lambda path, method="GET", **body: bodies.append(body.get("body")) or ([] if method == "GET" else None))
    assert len(farcheck.read_seen(bodies[-1])) == farcheck.MOST and len(bodies[-1]) < 65536
    (tmp_path / "index.json").write_text('{"games": [{"espn": "1", "kickoff": "2027-01-03T18:00:00Z"}]}')
    times = iter([0, farcheck.SECONDS])
    out, bad = farcheck.find(AT, {"nfl": tmp_path}, get=None, clock=lambda: next(times))
    assert out == {} and bad == ["nfl 1: not read, out of time"]
