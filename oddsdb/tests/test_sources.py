"""The collector with PropLine, and which source and key a config means."""
import json
import urllib.error
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from oddsdb import aside, collect, health, match, registry, schedule
from oddsdb import db as odds
from oddsdb.adapters.propline import PropLine
from oddsdb.adapters.the_odds_api import TheOddsAPI

from .test_collect import NOW, Clock, Service, iso, moneyline, rows, run, site
from .test_the_odds_api import KEY, Answer, outcome

PL_KEY = "pl-secret-key-9"


class Slate:
    """A pretend PropLine."""
    def __init__(self, clock):
        self.clock, self.games = clock, {"p1": NOW + 3 * 3600}
        self.price, self.remaining, self.fail, self.headers, self.markets, self.asked = -150, 999, None, {}, True, []

    def __call__(self, request, timeout):
        self.asked.append(self.clock())
        assert PL_KEY not in request.full_url
        if self.fail:
            raise urllib.error.HTTPError(request.full_url, self.fail, "no", self.headers, None)
        offered = [{"key": "h2h", "line_type": "main", "outcomes": [outcome("Seattle Seahawks", self.price)]}] if self.markets else []
        body = [{"id": ref, "commence_time": iso(start), "home_team": "Seattle Seahawks", "away_team": "New England Patriots",
                 "bookmakers": [{"key": "draftkings", "markets": offered}]} for ref, start in self.games.items()]
        return Answer(body, {"X-Daily-Remaining": str(self.remaining)})


@pytest.fixture
def world(tmp_path):
    clock = Clock()
    slate, service = Slate(clock), Service()
    settings = {**collect.NEW, "leagues": ["nfl"], "books": ["draftkings"], "min_free_gb": 0, "notify": False, "site": str(site(tmp_path / "repo"))}

    def make(**more):
        config = schedule.load({**settings, **more})
        adapters = [PropLine(PL_KEY, slate, clock=clock)] + ([TheOddsAPI(KEY, service, clock=clock)] if config["fallback"] else [])
        return collect.Collector(tmp_path / "home", config, adapters, key=[PL_KEY, KEY], clock=clock, monotonic=clock, sleep=clock.sleep, rng=lambda: 1.0)

    return SimpleNamespace(clock=clock, slate=slate, service=service, make=make, home=tmp_path / "home")


def test_target_frequencies_fit_the_day():
    config = schedule.preset("propline")
    by = schedule.day_requests(config)
    assert by == {"nfl": 287, "nba": 360, "nhl": 25, "ncaab": 25}
    assert sum(by.values()) <= config["size"] - config["reserve"] and not config["enabled"]


def test_day_budget_widens_far_first_and_keeps_the_last_look():
    config, now = schedule.preset("propline"), schedule.day_start(NOW)
    starts = {"nfl": [now + 20 * 3600]}
    rich = schedule.DayBudget(config, 900, now, starts)
    assert rich.keep == 1 and set(rich.factors.values()) == {1}
    short = schedule.DayBudget(config, 100, now, starts)
    order = [short.factors[w] for w in sorted(short.factors, key=lambda w: -(w or 1e12))]
    assert order[0] > 1 and order == sorted(order, reverse=True)
    last = schedule.DayBudget(config, 1, now, starts)
    assert last.allow(True) and not last.allow()
    assert not schedule.DayBudget(config, 0, now, starts).allow(True)


def test_one_request_a_league_saves_and_marks_gone(world):
    c = world.make()
    c.step()
    assert len(world.slate.asked) == 1 and moneyline(c) == [(-150, 0)]
    run(c, world, 900)
    assert 3 <= len(world.slate.asked) <= 5                                        # every 5 minutes three hours out
    assert rows(c, "SELECT sum(cost) FROM poll")[0][0] == len(world.slate.asked)
    world.slate.markets = False
    run(c, world, 400)
    assert moneyline(c)[-1] == (None, 1)
    r = health.report(c.db, world.home, c.config, world.clock.t)
    assert r["today"]["used"] == len(world.slate.asked) and r["today"]["left"] == min(1000 - r["today"]["used"], 999) and r["credits"] is None and not r["stale"]


def test_a_failed_request_marks_nothing_and_retry_after_is_kept(world):
    c = world.make()
    c.step()
    world.slate.fail, world.slate.headers = 429, {"Retry-After": "7200"}
    run(c, world, 400)
    before = len(world.slate.asked)
    run(c, world, 3600)
    assert len(world.slate.asked) == before and moneyline(c) == [(-150, 0)]
    world.slate.fail, world.slate.price = None, -170
    world.slate.games["p1"] = NOW + 9 * 3600
    run(c, world, 3600)
    assert moneyline(c)[-1] == (-170, 0)


@pytest.mark.parametrize("by", ["our count", "the server's count"])
def test_stops_at_the_reserve_and_resumes_at_00_utc(world, by):
    world.slate.games = {"p1": NOW + 30 * 3600}
    if by == "the server's count":
        world.slate.remaining = 50
    c = world.make(**({"size": 53} if by == "our count" else {}))
    c.step()
    run(c, world, 12 * 3600 - 60)                                                  # to just before midnight
    sent = len(world.slate.asked)
    assert (1 < sent <= 3 if by == "our count" else sent == 1) and (by == "our count" or "propline" in c.spent)
    world.slate.remaining = 999
    world.clock.t = schedule.day_start(NOW) + schedule.DAY + 1
    c.step()
    assert len(world.slate.asked) == sent + 1 and not c.spent
    text = (world.home / "logs" / "collect.jsonl").read_text()
    assert PL_KEY not in text and (by == "our count" or "requests spent" in text)


def test_the_fallback_runs_only_when_named_and_needed(world):
    c = world.make(fallback="the-odds-api")
    c.step()
    run(c, world, 600)
    assert world.slate.asked and not world.service.asked
    world.slate.fail = 500
    run(c, world, 2 * 3600)
    assert "odds" in world.service.asked
    assert rows(c, "SELECT DISTINCT source FROM observation ORDER BY source") == [("propline",), ("the-odds-api",)]
    world.slate.fail = None
    run(c, world, 1800)
    before = len(world.service.asked)
    run(c, world, 1800)
    assert len(world.service.asked) == before


def test_no_fallback_by_default(world):
    c = world.make()
    world.slate.fail = 500
    run(c, world, 3600)
    assert c.fallback is None and not world.service.asked and [a.name for a in c.adapters] == ["propline"]


def test_what_a_config_means(tmp_path):
    new = collect.read_config(tmp_path / "config.json")
    assert (new["source"], new["fallback"], new["preset"], new["enabled"]) == ("propline", None, "propline", False)
    assert new["books"] == list(registry.SOURCE_BOOKS["propline"].values()) and schedule.fallback(new) is None
    for old in ({"enabled": True}, {"preset": "standard"}):
        (tmp_path / "old.json").write_text(json.dumps(old))
        got = collect.read_config(tmp_path / "old.json")
        assert got["source"] == "the-odds-api" and got.get("fallback") is None
    assert schedule.load({"source": "propline"})["preset"] == "propline" and schedule.load({"source": "the-odds-api"})["preset"] == "free"
    for bad in ({"source": "propline", "preset": "lean"}, {"source": "other"}, {"fallback": "other"}):
        with pytest.raises(ValueError):
            schedule.load(bad)


def test_only_named_sources_keys_are_looked_for(tmp_path, monkeypatch, capsys):
    services = []

    def keychain(args, **k):
        services.append(args[args.index("-s") + 1])
        return SimpleNamespace(returncode=0, stdout="from-keychain\n")

    assert collect.find_key({"ODDS_API_KEY": "x"}, keychain, "darwin", "propline") == "from-keychain" and services == ["playbyplay-propline"]
    assert collect.find_key({"PROPLINE_API_KEY": "p"}, keychain, "darwin", "propline") == "p"
    made = []
    monkeypatch.setattr(collect.sys, "platform", "linux")
    monkeypatch.setattr(collect.Collector, "serve", lambda self, once: made.append([a.name for a in self.adapters]))
    home = tmp_path / "h"
    home.mkdir()
    env = {"ODDS_API_KEY": KEY}
    (home / "config.json").write_text(json.dumps({**collect.NEW, "enabled": True}))
    assert collect.main(["--once", "--home", str(home)], env=env) == 0
    out = capsys.readouterr().out
    assert not made and "PROPLINE_API_KEY" in out and "ODDS_API_KEY" not in out and KEY not in out
    (home / "config.json").write_text(json.dumps({**collect.NEW, "enabled": True, "fallback": "the-odds-api"}))
    collect.main(["--once", "--home", str(home)], env=env)
    collect.main(["--once", "--home", str(home)], env={**env, "PROPLINE_API_KEY": PL_KEY})
    assert made == [["the-odds-api"], ["propline", "the-odds-api"]]


def test_light_leagues_only_get_what_the_others_leave():
    config, now = {**schedule.preset("propline"), "others": 0}, schedule.day_start(NOW)
    main, extra = {"nfl": [now + 20 * 3600]}, {"nhl": [now + 23 * 3600], "ncaab": [now + 18 * 3600 + 1800]}
    alone = schedule.DayBudget(config, 900, now, main)
    need = 900 - alone.room
    for spare in (900, need + 60, need + 20, need + 1, need, 10, 0):
        budget, before = schedule.DayBudget(config, spare, now, {**main, **extra}), schedule.DayBudget(config, spare, now, main)
        assert (budget.factors, budget.keep, budget.allow(), budget.allow(True)) == (before.factors, before.keep, before.allow(), before.allow(True))
    at = lambda spare: schedule.DayBudget(config, spare, now, {**main, **extra})
    assert at(900).light_factor == 1 and 1 < at(need + 20).light_factor <= schedule.MAX_STRETCH
    unlisted = schedule.DayBudget(config, need + 60, now, extra, main)                 # our schedule knows the game, the source doesn't list it yet
    assert unlisted.room == at(need + 60).room < schedule.DayBudget(config, need + 60, now, extra).room
    few = at(need + 1)
    assert few.light_factor is None and few.allow(True, light=True) and not few.allow(light=True)
    few.spend(light=True)
    assert not few.allow(True, light=True) and not at(need).allow(True, light=True)


def test_hockey_and_college_games_are_saved_without_calling_for_a_match(world):
    world.slate.games = {"p1": NOW + 9 * 3600}
    c = world.make(leagues=["nhl"])
    c.step()
    run(c, world, 9 * 3600 - 60)
    assert 9 <= len(world.slate.asked) <= 11 and NOW + 9 * 3600 - 600 <= world.slate.asked[-1] and c.factors["light"] == 1
    assert rows(c, "SELECT count(*) FROM tick")[0][0] == 1 and rows(c, "SELECT event_id FROM event_ref") == [(None,)]
    r = health.report(c.db, world.home, c.config, world.clock.t)
    assert not r["stale"] and not r["unmatched_games"] and not rows(c, "SELECT 1 FROM issue WHERE kind='game'")


def test_college_games_match_without_the_nickname(tmp_path):
    db = odds.connect(tmp_path / "odds.db")
    game = lambda espn, home, away, start=NOW: ("ncaab", espn, home, away, home[:3], away[:3], start, "STATUS_SCHEDULED")
    m = match.Matcher(db, [game("1", "Arizona State Sun Devils", "Drake Bulldogs"), game("2", "Arizona Wildcats", "Duke Blue Devils"),
                           game("3", "UMass Lowell River Hawks", "Massachusetts Minutemen")], {})
    espn = lambda home, away, at=NOW: (i := m.event("ncaab", home, away, at)) and db.execute("SELECT espn_id FROM event WHERE id=?", (i,)).fetchone()[0]
    assert espn("Arizona St.", "Drake") == "1" and espn("Arizona", "Duke Blue Devils") == "2" and espn("UMass Lowell", "UMass Minutemen") == "3"
    assert espn("Drake", "Arizona St.") is None and espn("Arizona St.", "Drake", NOW + 86400) is None and espn("Arizona", "") is None
    for short, full in (("Utah", "Utah State Aggies"), ("Texas", "Texas Tech Red Raiders"), ("Penn", "Pennsylvania Quakers"), ("Miami", "Miami (OH) RedHawks"),
                        ("North Carolina", "North Carolina A&T Aggies"), ("Texas", "Texas A&M-San Antonio Jaguars"),
                        ("Bryant", "Bryant & Stratton (OH) Bobcats"), ("Purdue", "Purdue Fort Wayne Mastodons")):
        assert not match.same_college(short, full)
    assert match.same_college("St. John's", "St. John's Red Storm") and match.same_college("American", "American University Eagles")
    assert m.event("nhl", "Arizona St.", "Drake", NOW) is None
    assert match.season_of("ncaab", NOW) == match.season_of("nhl", NOW) == match.season_of("nba", NOW)


def test_a_pickem_app_costs_no_request_and_never_reaches_the_database(world, monkeypatch):
    plain = world.slate.__class__.__call__

    def with_app(self, request, timeout):
        answer = plain(self, request, timeout)
        body = json.loads(answer.read())
        if "prizepicks" in request.full_url:
            body[0]["bookmakers"].append({"key": "prizepicks", "markets": [{"key": "player_receptions", "line_type": "main", "outcomes": [outcome("Over", 100, 4.5, "A Man")]}]})
        return Answer(body, answer.headers)

    monkeypatch.setattr(Slate, "__call__", with_app)
    c = world.make(aside={"nfl": ["prizepicks"]})
    c.step()
    run(c, world, 600)
    asked, path = len(world.slate.asked), aside.folder(world.home, "prizepicks", "nfl") / "p1.jsonl"
    assert aside.now_up(aside.read(path)) == {("REC", "A Man"): 4.5} and len(aside.read(path)) == 1
    assert rows(c, "SELECT DISTINCT book FROM observation") == [("draftkings",)] and rows(c, "SELECT count(*) FROM issue") == [(0,)] and rows(c, "SELECT DISTINCT books FROM ask") == [("draftkings",)]
    assert "prizepicks" not in health.report(c.db, world.home, c.config, NOW + 600)["books"]
    monkeypatch.setattr(aside, "save", lambda *a: 1 / 0)
    run(c, world, 600)
    assert len(world.slate.asked) > asked and "aside not saved" in (world.home / "logs" / "collect.jsonl").read_text()


def test_only_the_nba_asks_for_prizepicks():
    assert schedule.preset("propline")["aside"] == {"nba": ["prizepicks"]} and "prizepicks" not in {*registry.BOOKS, *registry.SOURCE_BOOKS["propline"]}
    assert schedule.load({"aside": {}})["aside"] == {}
