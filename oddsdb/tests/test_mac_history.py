"""The download of PropLine's past odds: what it asks, what it keeps, and when it stops."""
import email.message
import gzip
import io
import json
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from oddsdb.mac import history

NOW = datetime(2026, 12, 31, 18, tzinfo=timezone.utc)
CSV = "event_id,market,line,price_american,resolution,customer_token\n1,player_points,24.5,-110,won,secret-token\n"
GAMES = [{"id": 7, "commence_time": "2026-12-20T18:00:00Z", "espn_event_id": "401"}, {"id": 9, "commence_time": "2026-12-31T17:00:00Z"}]
MOVES = {"id": "7", "bookmakers": [{"key": "fanduel", "markets": [{"key": "h2h", "outcomes": [{"name": "A", "snapshots": [{"price": -110}, {"price": -120}]}]}]}]}


class Answer(io.BytesIO):
    def __init__(self, body, left=200_000, length=None):
        super().__init__(gzip.compress(body.encode()))
        self.headers = {"X-Daily-Remaining": str(left)} | ({"Content-Length": str(length)} if length else {})


def refuse(code, body="{}", **headers):
    m = email.message.Message()
    for k, v in headers.items():
        m[k.replace("_", "-")] = str(v)
    return urllib.error.HTTPError("https://x", code, "no", m, io.BytesIO(body.encode()))


class Web:
    """Answers by what the address asks for. `special` {part of the path: answer, error or function of the query} goes first."""

    def __init__(self, **special):
        self.special, self.asked = special, []

    def __call__(self, request, timeout):
        assert "X-api-key" not in request.headers and request.unredirected_hdrs["X-api-key"] == "k"
        url = urllib.parse.urlsplit(request.full_url)
        query = dict(urllib.parse.parse_qsl(url.query))
        self.asked.append((url.path, query))
        kind = "history" if url.path.endswith("odds/history") else "ids" if url.path.endswith("/ids") else "props" if "exports" in url.path else "books"
        out = self.special.get(kind)
        out = out(query) if callable(out) else out
        if isinstance(out, Exception):
            raise out
        if out is None:
            football = "football_nfl" in url.path
            out = {"history": json.dumps(MOVES), "ids": json.dumps(GAMES if football else []), "props": CSV, "books": "{}"}[kind]
        return out if isinstance(out, Answer) else Answer(out)

    def count(self, part):
        return sum(part in path for path, _ in self.asked)


def job(tmp_path, web, now=NOW, naps=None, **more):
    source = history.Source("k", web, (naps if naps is not None else []).append)
    return history.History(tmp_path / "history", source, lambda: now, tmp_path / "status.json", **more)


def test_everything_is_saved_once_and_only_finished_games(tmp_path):
    web = Web()
    done = job(tmp_path, web).run()
    assert done.stopped is None and not done.problems
    assert json.loads(gzip.open(tmp_path / "history/moves/football_nfl/2026-12/7.json.gz").read()) == MOVES
    weeks = sorted((tmp_path / "history/props/football_nfl").iterdir())
    assert len(weeks) == 27 and gzip.open(weeks[0], "rt").read() == CSV
    first, last = [q for p, q in web.asked if "exports" in p and q["sport"] == "football_nfl"][::26]
    assert first["since"] == "2026-07-05T18:00:00Z" and last["until"] == "2026-12-31T18:00:00Z"
    assert web.count("events/7") == 1 and web.count("events/9") == 0                       # 9 has only just begun
    before = len(web.asked)
    again = job(tmp_path, web).run()
    assert again.wrote == 0 and web.count("exports") == 27 * 7 and len(web.asked) == before + 7      # only the lists of games
    web.special["history"] = json.dumps(MOVES | {"id": "9"})
    later = job(tmp_path, web, NOW + timedelta(days=1)).run()
    assert later.wrote == 1 + 7                                                        # the game since, and the week that is still running


def test_the_status_holds_no_prices_and_no_token(tmp_path):
    job(tmp_path, Web()).run()
    text = (tmp_path / "status.json").read_text()
    status = json.loads(text)
    assert status["found"]["props"]["football_nfl"]["rows"] == 27 and status["running"] is False
    assert "secret-token" not in text and str(tmp_path) not in text and "-110" not in text


@pytest.mark.parametrize("error, why", [
    (refuse(429, '{"error_code": "daily_bandwidth_exceeded"}'), "today's allowance is used"),
    (refuse(429, "{}", Retry_After=20000), "today's allowance is used"),
    (refuse(401), "PropLine refused the key"),
])
def test_it_stops_when_it_must(tmp_path, error, why):
    web = Web(props=error)
    assert job(tmp_path, web).run().stopped == why and web.count("exports") == 1


def test_it_leaves_requests_for_the_collector(tmp_path):
    web = Web(ids=lambda q: Answer("[]", left=4_000))          # what a smaller plan has
    assert job(tmp_path, web).run().stopped == "too few requests left today" and len(web.asked) == 1


def test_a_burst_limit_is_waited_out(tmp_path):
    naps, first = [], [refuse(429, '{"error_code": "burst_limit_exceeded", "note": "not your daily limit"}', Retry_After=7)]
    web = Web(history=lambda q: first.pop() if first else None)
    assert job(tmp_path, web, naps=naps).run().stopped is None and 7 in naps and web.count("events/7") == 2


def test_blanked_out_prices_are_never_saved(tmp_path):
    empty = {"id": "7", "redacted": True, "bookmakers": []}
    done = job(tmp_path, Web(history=json.dumps(empty))).run()
    assert not any(n.startswith("moves/") for n in done.done)                               # so it is asked for again


def test_three_refusals_end_a_league_but_not_the_rest(tmp_path):
    many = [{"id": n, "commence_time": "2026-12-20T18:00:00Z"} for n in range(1, 9)]
    web = Web(ids=json.dumps(many), history=refuse(403))
    done = job(tmp_path, web).run("moves")
    assert web.count("odds/history") == 3 * 7 and done.stopped is None and len(done.problems) == 7


def test_a_game_or_week_too_big_for_one_answer_comes_in_parts(tmp_path):
    web = Web(history=lambda q: None if "relative_from" in q or q["relative_to"] != "0" else TimeoutError(),
              props=lambda q: TimeoutError() if history.when(q["until"]) - history.when(q["since"]) > timedelta(days=4) else None)
    done = job(tmp_path, web).run()
    saved = json.loads(gzip.open(tmp_path / "history/moves/football_nfl/2026-12/7.json.gz").read())
    assert len(saved["parts"]) == 3 and done.done["moves/football_nfl/2026-12/7.json.gz"]["rows"] == 6
    assert "props/football_nfl/2026-12-14_2026-12-17.csv.gz" in done.done and "props/football_nfl/2026-12-17_2026-12-21.csv.gz" in done.done


def test_a_cut_off_answer_isnt_saved(tmp_path):
    done = job(tmp_path, Web(history=lambda q: Answer(json.dumps(MOVES), length=99_999))).run("moves")
    assert not any(n.startswith("moves/") for n in done.done) and "no whole answer" in done.problems[0]


def test_a_week_that_comes_back_smaller_doesnt_replace_ours(tmp_path):
    row = CSV.splitlines(True)[1]
    job(tmp_path, Web(props=CSV + row)).run("props")
    job(tmp_path, Web(), NOW + timedelta(days=1)).run("props")
    newest = sorted((tmp_path / "history/props/football_nfl").iterdir())[-1]
    assert gzip.open(newest, "rt").read() == CSV + row


def test_no_more_games_than_the_day_allows(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "GAMES", 3)
    many = [{"id": n, "commence_time": f"2026-12-{n:02}T18:00:00Z"} for n in range(1, 9)]
    web = Web(ids=json.dumps(many))
    web.special["history"] = lambda q: json.dumps(MOVES | {"id": web.asked[-1][0].split("/")[-3]})
    done = job(tmp_path, web).run("moves")
    assert done.stopped == "today's games of moves are used" and web.count("odds/history") == 3
    assert job(tmp_path, web, NOW + timedelta(days=1)).run("moves").wrote == 3


def test_a_strange_game_id_never_becomes_a_path(tmp_path):
    done = job(tmp_path, Web(ids=json.dumps([{"id": "../../x", "commence_time": "2026-12-20T18:00:00Z"}]))).run("moves")
    assert "another shape" in done.problems[0] and not done.done


def test_drive_gets_each_file_once_and_only_so_much(tmp_path, monkeypatch):
    drive = tmp_path / "GoogleDrive-me@example.com" / "PlayByPlay backup"
    drive.mkdir(parents=True)
    done = job(tmp_path, Web(), drive=lambda: drive).run()
    assert not done.problems and (drive / "history/moves/football_nfl/2026-12/7.json.gz").is_file() and (drive / "history/done.json").is_file()
    sent = (drive / "history/moves/football_nfl/2026-12/7.json.gz").stat().st_mtime_ns
    job(tmp_path, Web(), drive=lambda: drive).run()
    assert (drive / "history/moves/football_nfl/2026-12/7.json.gz").stat().st_mtime_ns == sent
    monkeypatch.setattr(history, "DRIVE", 300)
    other = job(tmp_path / "b", Web(), drive=lambda: drive).run()
    assert "may; the rest" in other.problems[0] and 0 < sum("sent" in d for d in other.done.values()) < 3
    gone = job(tmp_path / "c", Web(), drive=lambda: tmp_path / "GoogleDrive-me@example.com" / "x" / "y").run()
    assert "me@example.com" not in (tmp_path / "c" / "status.json").read_text() and gone.problems


def test_a_full_disk_stops_it(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "SPARE", 10 ** 18)
    assert job(tmp_path, Web()).run().stopped == "this Mac's disk is getting full"


def test_the_key_is_read_like_the_collector_reads_it():
    ran = []
    history.key(run=lambda args, **k: ran.append(args) or type("R", (), {"returncode": 0, "stdout": "k\n"})())
    from oddsdb.collect import KEYS
    assert KEYS["propline"][1] in ran[0]
