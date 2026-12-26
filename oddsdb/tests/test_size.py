import pytest

from oddsdb import size

SMALL = dict(books=2, players=False, extras=False, hours=6)


def test_synthetic_game_is_the_same_every_time(tmp_path):
    rows = []
    for name in ("a", "b"):
        db, ref = size.synth(tmp_path / f"{name}.db", books=1, hours=3)
        rows.append([tuple(r) for r in db.execute("SELECT selection_id, seen_at, line, price FROM tick ORDER BY 1, 2")])
        assert not db.execute("SELECT 1 FROM issue").fetchone()
        db.close()
    assert rows[0] == rows[1] and len(rows[0]) > 500


def test_measure_forecast_and_report(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    small = size.measure(tmp_path / "a", polls=300, **SMALL)
    large = size.measure(tmp_path / "b", polls=300, books=2, hours=6)
    assert 10 < large["sqlite_tick"] < 80 and 30 < large["sqlite_selection"] < 300 and 30 < large["sqlite_poll"] < 150
    file, each = size.per_tick(small, large)
    assert 1 < each < 30 and 1000 < file < 30_000
    totals = [size.forecast(s, 1, False, small, large)["total"] for s in size.SCENARIOS]
    assert totals == sorted(totals)
    for s in size.SCENARIOS:
        low, high = (size.forecast(s, 3, h, small, large) for h in (False, True))
        assert low["total"] < high["total"] and low["with_backup"] == 2 * low["total"]
        assert size.forecast(s, 10, False, small, large)["total"] > low["total"]
    text = size.report(small, large)
    assert "| 5. Scenario 3 + live |" in text and "10 years" in text


@pytest.mark.parametrize("n, shown", [(512, "512 B"), (2500, "2.5 KB"), (3.2e9, "3.2 GB"), (1.5e12, "1.5 TB")])
def test_human(n, shown):
    assert size.human(n) == shown
