from types import SimpleNamespace

from oddsdb import collect, health

from .test_collect import NOW, rows, run, world  # noqa: F401  (world is a fixture)


def test_a_healthy_collector_then_a_stalled_one(world):
    c = world.make()
    c.step()
    run(c, world, 900)
    r = health.report(c.db, world.home, world.config, world.clock.t)
    assert r["upcoming"] == 1 and r["books"] == {"draftkings": 1.0} and r["markets"]["ML"] == 1.0
    assert r["requests"]["success"] == 1 and r["duplicates"] == 0 and not r["stale"] and not r["inconsistent"]
    assert r["credits"] == {"left": world.service.left, "spent_this_month": 5_000_000 - world.service.left}
    assert health.problems(r) == []
    later = health.report(c.db, world.home, world.config, world.clock.t + 7200)
    assert {s["group"] for s in later["stale"]} == {"lines", "props"} and any("late" in p for p in health.problems(later))


def test_jumps_failures_and_issues_are_reported(world):
    c = world.make()
    c.step()
    world.service.price = 300
    run(c, world, 400)
    world.service.fail = 500
    run(c, world, 900)
    r = health.report(c.db, world.home, world.config, world.clock.t)
    assert len(r["moves"]) == 1 and r["requests"]["errors"]
    text = " ".join(health.problems(r))
    assert "jumped" in text and "requests failed" in text


def test_command_line(world, capsys):
    assert health.main(["--home", str(world.home)]) == 1 and "can't be read" in capsys.readouterr().out
    assert not world.home.exists()
    c = world.make()
    c.step()
    health.main(["--home", str(world.home), "--json"])
    assert '"duplicates": 0' in capsys.readouterr().out
    health.main(["--home", str(world.home)])
    assert "Odds collection at" in capsys.readouterr().out


def test_notifications_at_most_hourly_and_only_new(tmp_path):
    shown = []
    ran = lambda args, **k: shown.append(args[-1]) or SimpleNamespace(returncode=0)
    say = lambda found, now: health.notify(found, tmp_path, now, ran, "darwin")
    assert say(["3 player names are waiting for a match."], 10_000)
    assert not say(["4 player names are waiting for a match."], 20_000)       # the same problem
    assert not say(["Only 2 GB of disk is free."], 10_100)                    # too soon
    assert say(["Only 2 GB of disk is free."], 20_000) and len(shown) == 2
    assert not health.notify(["x"], tmp_path, 90_000, ran, "linux")


def test_missing_backup_and_archive_errors_are_problems(world):
    world.config["backup"] = str(world.tmp / "backup")
    c = world.make()
    c.step()
    r = health.report(c.db, world.home, world.config, world.clock.t)
    text = " ".join(health.problems(r))
    assert "No backup" in text and "daily archive run" in text      # the folder isn't there
    (world.tmp / "backup" / "db").mkdir(parents=True)
    (world.tmp / "backup" / "db" / "odds-2026-12-02.db").write_bytes(b"x")
    assert health.report(c.db, world.home, world.config, world.clock.t)["backup"]["last"]
