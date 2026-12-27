"""Which injury news is worth an alert."""
import copy
import json

from phone import news


def player(pid, name, share, p_play=.99, reasons=(), **stats):
    return {"id": pid, "name": name, "team": "home", "pos": "WR", "p_play": p_play, "snap_share": {"recent": share, "projected": share}, "reasons": list(reasons), "stats": {k: {"mean": v} for k, v in stats.items()}}


def game(as_of, players, out=()):
    return {"meta": {"game": "2026_16_GB_CHI", "as_of": as_of, "kickoff": "2026-12-25T18:00:00Z", "home": {"abbr": "CHI"}, "away": {"abbr": "GB"}, "out": [{"name": n, "team": "home", "pos": "WR", "status": "Out"} for n in out]}, "players": players}


BEFORE = game("2026-12-25T15:00:00Z", [player("1", "Star", .9, RECY=70), player("2", "Second", .6, RECY=40), player("3", "Third", .3, RECY=18), player("4", "Fourth", .1, RECY=4)])


def after(change, out=()):
    players = copy.deepcopy(BEFORE["players"])
    return game("2026-12-25T16:30:00Z", change(players) or players, out)


def test_a_star_ruled_out():
    new = after(lambda ps: [player("2", "Second", .7, reasons=["Star is out, usually 90% of snaps"], RECY=55), *ps[2:]])
    (a,) = news.changes(BEFORE, new)
    assert a["title"] == "CHI: Star out"
    assert "Star was projected for 70 receiving yards." in a["body"] and "Second 40 to 55 receiving yards" in a["body"]
    assert news.changes(new, {**new, "meta": {**new["meta"], "as_of": "2026-12-25T17:30:00Z"}}) == []


def test_missing_from_the_data_is_not_out():
    assert news.changes(BEFORE, after(lambda ps: ps[1:])) == []
    assert len(news.changes(BEFORE, after(lambda ps: ps[1:], out=["Star"]))) == 1


def test_a_small_role_needs_a_teammate_who_moved():
    assert news.changes(BEFORE, after(lambda ps: ps[:2] + ps[3:], out=["Third"])) == []
    assert news.changes(BEFORE, after(lambda ps: ps[:3], out=["Fourth"])) == []

    def moved(ps):
        ps[1]["stats"]["RECY"]["mean"] = 50
        return ps[:2] + ps[3:]
    assert news.changes(BEFORE, after(moved, out=["Third"]))[0]["title"] == "CHI: Third out"


def test_projections_moving_alone_are_not_injury_news():
    def line(ps):
        ps[0]["stats"]["RECY"]["mean"] = 95
    assert news.changes(BEFORE, after(line)) == []


def test_back_in():
    old = game("2026-12-25T15:00:00Z", BEFORE["players"][1:], out=["Star"])
    assert news.changes(old, after(lambda ps: ps))[0]["title"] == "CHI: Star back in"


def test_note_writes_once_and_never_raises(tmp_path):
    site, fresh, home = tmp_path / "site", tmp_path / "new", tmp_path / "alerts"
    new = after(lambda ps: ps[1:], out=["Star"])
    for folder, main in ((site, BEFORE), (fresh, new)):
        folder.mkdir()
        (folder / "g.json").write_text(json.dumps(main))
    rows, at = [{"file": "g.json", "kickoff": "2026-12-25T18:00:00Z"}], news.utc("2026-12-25T16:31:00Z")
    assert news.note("nfl", rows, fresh, site, home, at) == 1
    assert news.note("nfl", rows, fresh, site, home, at) == 0
    assert len(json.loads((home / "nfl.json").read_text())["alerts"]) == 1
    assert news.note("nba", rows, fresh, site, home, news.utc("2026-12-25T18:00:00Z")) == 0, "the game has begun"
    assert news.note("nfl", rows, fresh, site, home, news.utc("2026-12-29T18:00:00Z")) == 0
    assert json.loads((home / "nfl.json").read_text())["alerts"] == [], "old notes go"
    (fresh / "g.json").write_text("broken")
    assert news.note("nfl", rows, fresh, site, home, at) == 0


def test_a_doubtful_player_is_not_announced_as_out():
    new = after(lambda ps: [{**ps[0], "p_play": .2, "status": "Doubtful (left ankle)"}, *ps[1:]])
    (a,) = news.changes(BEFORE, new)
    assert a["title"] == "CHI: Star doubtful" and "-doubtful" in a["id"]
