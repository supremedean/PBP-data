import json
import shutil
import sqlite3
import urllib.error
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from oddsdb import collect, db, schedule
from oddsdb.adapters.the_odds_api import Error, Meta, TheOddsAPI

from .test_the_odds_api import KEY, Answer, outcome

NOW = int(datetime(2026, 12, 2, 12, tzinfo=timezone.utc).timestamp())
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class Service:
    """A pretend The Odds API, reached through the opener."""
    def __init__(self):
        self.games = {"g1": NOW + 3 * 3600}
        self.price, self.left, self.fail, self.asked, self.markets = -150, 5_000_000, None, [], True

    def event(self, ref, markets):
        home = {"key": "h2h", "outcomes": [outcome("Seattle Seahawks", self.price), outcome("New England Patriots", 130)]}
        prop = {"key": "player_receptions", "outcomes": [outcome("Over", -110, 4.5, "A Man"), outcome("Under", -110, 4.5, "A Man")]}
        offered = [m for m in (home, prop) if m["key"] in markets and self.markets]
        return {"id": ref, "commence_time": iso(self.games[ref]), "home_team": "Seattle Seahawks", "away_team": "New England Patriots",
                "bookmakers": [{"key": "draftkings", "markets": offered}]}

    def __call__(self, address, timeout):
        address = getattr(address, "full_url", address)
        path, query = address.split("?")
        query = dict(p.split("=", 1) for p in query.split("&"))
        path = path.split("/americanfootball_nfl/")[1]
        self.asked.append(path)
        if self.fail == "down":
            raise urllib.error.URLError(address)
        if self.fail:
            raise urllib.error.HTTPError(address, self.fail, address, {}, None)
        cost, markets = 0, query.get("markets", "").split(",")
        if path == "events":
            body = [self.event(r, []) for r in self.games]
        elif path == "odds":
            cost, body = 3, [self.event(r, markets) for r in self.games]
        else:
            cost, body = len(markets), self.event(path.split("/")[1], markets)
        self.left -= cost
        return Answer(body, {"x-requests-remaining": str(self.left), "x-requests-last": str(cost)})


def site(folder):
    (folder / "data").mkdir(parents=True)
    game = {"id": "401", "startUtc": iso(NOW + 3 * 3600), "statusName": "STATUS_SCHEDULED", "home": {"name": "Seattle Seahawks", "abbr": "SEA"},
            "away": {"name": "New England Patriots", "abbr": "NE"}}
    (folder / "data" / "schedule.js").write_text(f'x.push({json.dumps({"nflWeeks": {"1": [game]}})});')
    (folder / "data" / "core.js").write_text('x.push({"playerTeamsNFL":{"A Man":["SEA"]}});')
    (folder / "data" / "props.json").write_text('{"games":{}}')
    return folder


@pytest.fixture
def world(tmp_path):
    clock, service = Clock(), Service()
    config = schedule.load({**collect.DEFAULTS, "preset": "full", "leagues": ["nfl"], "books": ["draftkings"], "min_free_gb": 0, "notify": False,
                            "site": str(site(tmp_path / "repo")), "groups": {"periods": {"on": False}, "alternates": {"on": False}}})

    def make(adapters=None, **kw):
        return collect.Collector(tmp_path / "home", config, adapters or [TheOddsAPI(KEY, service, clock=clock)], key=KEY, clock=clock,
                                 monotonic=clock, sleep=clock.sleep, rng=lambda: 1.0, **kw)

    return SimpleNamespace(clock=clock, service=service, config=config, make=make, home=tmp_path / "home", tmp=tmp_path)


def run(c, world, seconds, step=None):
    end = world.clock.t + seconds
    while world.clock.t < end:
        world.clock.t += max(1, step or c.step())
        if step:
            c.step()


def rows(c, sql, *args):
    return [tuple(r) for r in c.db.execute(sql, args)]


def moneyline(c):
    return rows(c, "SELECT price, status FROM observation WHERE market='ML' AND side='home' ORDER BY seen_at")


def test_only_changes_are_saved_and_a_vanished_market_is_gone(world):
    c = world.make()
    c.step()
    assert moneyline(c) == [(-150, 0)]
    assert rows(c, "SELECT DISTINCT event_id IS NOT NULL, player_match FROM observation WHERE market='REC'") == [(1, "name")]
    run(c, world, 700)
    assert moneyline(c) == [(-150, 0)] and rows(c, "SELECT count(*) > 2 FROM poll WHERE ok=1 AND ask_id IS NOT NULL")[0][0]
    world.service.price = -170
    run(c, world, 400)
    assert moneyline(c) == [(-150, 0), (-170, 0)]
    world.service.markets = False
    run(c, world, 400)
    assert moneyline(c)[-1] == (None, 1)
    assert rows(c, "SELECT sum(cost) FROM poll")[0][0] == 5_000_000 - world.service.left


def test_a_429_pauses_then_recovers(world):
    c = world.make()
    c.step()
    world.service.fail = 429
    run(c, world, 600)
    assert rows(c, "SELECT count(*) FROM poll WHERE ok=0 AND error LIKE '429%'")[0][0] >= 1
    assert len(world.service.asked) < 40
    world.service.fail, world.service.price = None, -175
    run(c, world, 900)
    assert moneyline(c)[-1] == (-175, 0)


def test_outage_and_restart_pick_up_where_they_left(world):
    c = world.make()
    c.step()
    world.service.fail = "down"
    run(c, world, 1800)
    assert rows(c, "SELECT count(*) FROM poll WHERE ok=0")[0][0] >= 3 and c.breaker["the-odds-api"] >= 5
    c.close()
    world.service.fail = None
    before, again = len(world.service.asked), world.make()
    again.step()
    assert world.service.asked[before:] == ["events", "odds", "events/g1/odds"]    # overdue after the outage
    before = len(world.service.asked)
    again.close()
    third = world.make()
    world.clock.t += 5
    third.step()
    assert world.service.asked[before:] == ["events"]                              # just read, so only the free list


def test_started_games_are_left_alone_and_a_new_start_is_followed(world):
    world.service.games = {"g1": NOW + 900}
    c = world.make()
    c.step()
    world.service.games["g1"] = NOW + 5 * 3600                                     # rescheduled
    run(c, world, 400)
    assert rows(c, "SELECT was, start_at FROM start_change") == [(NOW + 900, NOW + 5 * 3600)]
    assert rows(c, "SELECT start_at FROM event_ref") == [(NOW + 5 * 3600,)]
    world.clock.t = NOW + 5 * 3600 + 1
    before, polls = len(world.service.asked), rows(c, "SELECT count(*) FROM poll WHERE ask_id IS NOT NULL")
    run(c, world, 900)
    assert set(world.service.asked[before:]) == {"events"}
    assert rows(c, "SELECT count(*) FROM poll WHERE ask_id IS NOT NULL") == polls


def test_a_short_budget_still_gets_the_last_look(world):
    world.service.games = {"g1": NOW + 2 * 3600}
    lines, props = 3, len(schedule.markets("props", "nfl"))
    world.service.left = world.config["reserve"] + lines + props + 2
    c = world.make()
    c.step()
    assert world.service.asked == ["events"]                                       # an early look would eat what is kept
    run(c, world, 2 * 3600 - 500)
    assert world.service.asked.count("odds") == 1 and world.service.asked.count("events/g1/odds") == 1
    assert NOW + 2 * 3600 - rows(c, "SELECT min(at) FROM poll WHERE ask_id IS NOT NULL")[0][0] <= 600
    assert world.service.left >= world.config["reserve"]


def test_one_failing_source_does_not_stop_another(world):
    class Broken:
        name = "broken"
        calls = 0

        def events(self, league):
            Broken.calls += 1
            raise Error("refused with 401", 401, False, Meta())

    class Crashing:
        name = "crashing"

        def events(self, league):
            raise KeyError(KEY)

    c = world.make([Broken(), Crashing(), TheOddsAPI(KEY, world.service, clock=world.clock)])
    c.step()
    run(c, world, 1200)
    assert moneyline(c) and Broken.calls <= 2
    assert KEY not in (world.home / "logs" / "collect.jsonl").read_text()


def test_key_never_reaches_the_disk(world):
    world.service.fail = 500
    c = world.make()
    run(c, world, 120)
    world.service.fail = None
    run(c, world, 1000)
    c.log("oops", detail=f"apiKey={KEY}")
    c.close()
    assert list((world.home / "raw").rglob("*.gz"))
    import gzip
    for f in world.home.rglob("*"):
        if f.is_file():
            data = gzip.decompress(f.read_bytes()) if f.suffix == ".gz" else f.read_bytes()
            assert KEY.encode() not in data, f


def test_vanished_volume_never_gets_a_database(world):
    volume = world.tmp / "drive"
    world.config["volume"] = str(volume)
    home = volume / "odds"
    c = world.make(ismount=lambda p: False)
    c.home = home
    assert c.step() == 60 and not volume.exists() and not world.service.asked
    c.ismount = lambda p: True
    c.step()
    assert (home / "odds.db").exists()
    c.ismount = lambda p: False
    shutil.rmtree(volume)
    world.clock.t += 600
    assert c.step() == 60 and not volume.exists()
    c.ismount = lambda p: True                                                    # back, but empty: still nothing new
    assert c.step() == 60 and not (home / "odds.db").exists()
    assert collect.unavailable("/Volumes/Gone/odds") and not collect.unavailable(world.tmp)


def test_low_disk_and_second_instance(world):
    world.config["min_free_gb"] = 5
    c = world.make(disk_usage=lambda p: SimpleNamespace(free=1e9))
    assert c.step() == 60 and not world.service.asked and "GB free" in (world.home / "state.json").read_text()
    with pytest.raises(collect.Stop):
        world.make().step()
    c.disk_usage = lambda p: SimpleNamespace(free=1e12)
    c.step()
    assert world.service.asked


def test_off_without_enabled_or_key(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(collect.sys, "platform", "linux")
    home = tmp_path / "h"
    assert collect.main(["--once", "--home", str(home)], env={}) == 0
    assert "off" in capsys.readouterr().out and json.loads((home / "config.json").read_text())["enabled"] is False
    (home / "config.json").write_text('{"enabled": true}')
    assert collect.main(["--once", "--home", str(home)], env={}) == 0
    assert "no key" in capsys.readouterr().out and not (home / "odds.db").exists()


def test_key_from_the_keychain():
    ran = lambda *a, **k: SimpleNamespace(returncode=0, stdout="abc\n")
    assert collect.find_key({}, ran, "darwin") == "abc"
    assert collect.find_key({"ODDS_API_KEY": "env"}, ran, "darwin") == "env"
    assert collect.find_key({}, lambda *a, **k: SimpleNamespace(returncode=44, stdout=""), "darwin") is None
    assert collect.find_key({}, ran, "linux") is None


def test_site_files_are_refreshed_with_validators(world):
    seen, sim = [], world.tmp / "repo" / "data" / "sim"
    sim.mkdir()
    rows = [{"file": f"{n}.json", "kickoff": iso(NOW + days * 86400)} for n, days in (("near", 1), ("far", 30))]
    (sim / "index.json").write_text(json.dumps({"games": rows}))
    for r in rows:
        (sim / r["file"]).write_text(json.dumps({"meta": {"home": {"abbr": "SEA"}, "away": {"abbr": "NE"}}, "players": [{"name": "New Guy", "team": "home"}]}))

    def opener(request, timeout):
        seen.append(dict(request.header_items()))
        if "If-none-match" in seen[-1]:
            raise urllib.error.HTTPError(request.full_url, 304, "", {}, None)
        name = request.full_url.split("/data/")[1]
        return Answer((world.tmp / "repo" / "data" / name).read_bytes(), {"ETag": '"1"'})

    world.config["site_url"] = "https://example.test"
    c = world.make(opener=opener)
    c.step()
    assert (world.home / "site" / "data" / "core.js").exists() and len(seen) == 5 and not (world.home / "site/data/sim/far.json").exists()
    assert c.matcher.names["nfl", "SEA", "newguy"] == [(None, "New Guy")]
    world.clock.t += 3601
    c.step()
    assert len(seen) == 10 and c.matched[0] == str(world.home / "site")


def test_scarce_credits_go_to_the_closest_game(world):
    world.service.games = {"far": NOW + 7 * 3600, "near": NOW + 500}
    world.config["groups"]["lines"]["on"] = False
    world.service.left = world.config["reserve"] + len(schedule.markets("props", "nfl")) + 1
    c = world.make()
    c.step()
    assert world.service.asked == ["events", "events/near/odds"]


@pytest.mark.parametrize("fault", ["refused by the database", "started says the answer"])
def test_a_bad_answer_is_not_bought_again_and_again(world, monkeypatch, fault):
    if fault == "refused by the database":
        def record(*a, **k):
            raise sqlite3.IntegrityError("no")
        monkeypatch.setattr(db, "record", record)
    else:
        event = world.service.event
        world.service.event = lambda ref, markets: {**event(ref, markets), **({"commence_time": iso(NOW - 60)} if markets else {})}
    c = world.make()
    c.step()
    run(c, world, 240)
    assert world.service.asked.count("odds") == 1 and world.service.asked.count("events/g1/odds") <= 1
