"""The alarm for numbers no book is near."""
import copy

from sim import live
from sim.doubts import far


def stat(mean, line=None, raw=.5):
    return {"mean": mean, **({"line": {"value": line, "raw": raw, "own": {"mean": mean}}} if line else {})}


def player(name, team, pos="QB", p_play=1.0, **stats):
    return {"name": name, "team": team, "pos": pos, "p_play": p_play, "stats": stats}


GAME = {"meta": {"home": {"abbr": "SEA"}, "away": {"abbr": "DEN"}}, "players": [
    player("Starter", "home", ATT=stat(33, 31.5), PASSY=stat(240, 228.5)), player("Backup", "home", p_play=.1, ATT=stat(14)),
    player("Other", "away", ATT=stat(30, 32.5)), player("Back", "home", "RB", RUSHY=stat(70, 60.5, .6), REC=stat(1.4, 2.5, .15))]}


def changed(change):
    d = copy.deepcopy(GAME)
    change({p["name"]: p for p in d["players"]})
    return far(d)


def test_an_ordinary_game_raises_nothing():
    assert far(GAME) == []


def test_the_wrong_starter_is_named():
    def swap(p):
        p["Starter"].update(p_play=.1), p["Starter"]["stats"].update(ATT=stat(6, 31.5), PASSY=stat(40, 228.5)), p["Backup"].update(p_play=.99, stats={"ATT": stat(32)})
    found = changed(swap)
    assert any("we expect Backup" in x and "Starter" in x for x in found) and sum(x.startswith("Starter (SEA)") for x in found) == 2


def test_a_starter_no_book_prices_is_named_unless_he_is_in_doubt():
    def bare(p, chance=1.0):
        p["Starter"].update(p_play=chance, stats={"ATT": stat(33)})
    assert changed(bare) == ["SEA: the book has no passing line for Starter, but it has one for the other team's quarterback"]
    assert changed(lambda p: bare(p, .6)) == []
    assert changed(lambda p: (bare(p), p["Other"].update(stats={"ATT": stat(30)}))) == []      # nothing is posted yet


def test_a_line_far_out_in_our_numbers_is_named():
    assert changed(lambda p: p["Back"]["stats"].update(RUSHY=stat(12, 60.5, .03))) == ["Back (SEA) RUSHY: we give the over of 60.5 a chance of 3%"]


def test_a_broken_file_costs_no_game():
    assert live.doubts({"players": [{}], "meta": {}})[0].startswith("could not be checked")
