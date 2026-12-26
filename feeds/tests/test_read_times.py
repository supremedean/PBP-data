"""The update job saves when each game's lines were last read, and the readers use it. ESPN is a stand-in on this machine."""
import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from feeds import contract, saved
from sim.timeutil import utc

FIRST, LATER = "2030-01-05T12:00:00.000Z", "2030-01-06T15:00:00.000Z"


def schedule():
    game = {"id": "1", "startUtc": "2030-01-06T18:00Z", "statusName": "STATUS_SCHEDULED", "home": {"id": "10", "abbr": "AAA"}, "away": {"id": "20", "abbr": "BBB"}}
    return "(window.PBP_DATA??=[]).push(" + json.dumps({"nflWeeks": {"1": [game]}, "nbaDays": {}}) + ");"


class Espn(BaseHTTPRequestHandler):
    broken = False   # when set, the lines can't be read

    def do_GET(self):
        if "propBets" in self.path:
            if Espn.broken:
                return self.answer(500, {})
            item = {"athlete": {"$ref": "x/athletes/7"}, "type": {"name": "Total Receptions"}, "current": {"target": {"value": 4.5}}}
            return self.answer(200, {"pageCount": 1, "items": [item]})
        if "/roster" in self.path:
            return self.answer(200, {"athletes": [{"id": "7", "displayName": "Example Receiver"}] if "/10/" in self.path else []})
        self.answer(200, {"injuries": []})

    def answer(self, code, data):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *args):
        pass


def test_a_line_is_fresh_when_it_was_read_again_and_old_when_it_was_not(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "schedule.js").write_text(schedule(), encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Espn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}/"

    def run(at, broken=False):
        Espn.broken = broken
        env = {**{k: v for k, v in os.environ.items() if "proxy" not in k.lower()}, "ESPN_API": address, "ESPN_CORE": address, "NOW": str(int(utc(at).timestamp() * 1000))}
        subprocess.run(["node", str(saved.ROOT / "update_props.mjs")], cwd=tmp_path, env=env, check=True, capture_output=True, timeout=60)
        return json.loads((tmp_path / "data" / "props.json").read_text(encoding="utf-8"))

    def receptions(file):
        return next(r for r in saved.current(file, saved.schedule(tmp_path / "data" / "schedule.js")) if r["market"] == "REC")

    try:
        first = run(FIRST)
        assert first["read"] == {"1": FIRST}
        again = run(LATER)                       # the same line: its move keeps the old time, the read time moves
        assert again["read"] == {"1": LATER} and again["games"]["1"]["lines"][0]["moves"][0][0] == FIRST
        assert contract.usable(receptions(again), "2030-01-06T16:00:00Z")
        run(FIRST)
        failed = run(LATER, broken=True)         # the old lines stay, and so does their real time
        assert failed["read"] == {"1": FIRST} and receptions(failed)["retrieved_utc"] == FIRST
        assert not contract.usable(receptions(failed), "2030-01-06T16:00:00Z")
    finally:
        server.shutdown()


def test_a_file_without_read_times_still_reads():
    board = {"updated": LATER, "games": {"1": {"lg": "nfl", "at": "2030-01-06T18:00Z", "lines": [{"id": "7", "stat": "REC", "line": 4.5, "alts": []}]}}}
    assert saved.current(board, {})[0]["retrieved_utc"] == LATER
    unknown = saved.current({**board, "read": {}}, {})[0]
    assert unknown["retrieved_utc"] is None and "no_read_time" in unknown["flags"] and not contract.problems(unknown)
