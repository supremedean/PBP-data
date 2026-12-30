"""Pick'em apps, saved apart from the sportsbooks: their main player lines only, for the private sheets (sheets/pickem.py).

They pay by how many picks of an entry hit, so the prices a source gives for them mean nothing. They never enter the odds database, so no average,
closing price, alert or public file can pick them up. Set by `aside` in the config, {league: [app]}, and asked for in the same request as the books.

    home/tracker/<app>/<league>/<source's game id>.jsonl

A line is added when something changed: {"at", "start", "home", "away", "set": [[market, player, line]], "gone": [[market, player]]}. Nothing is removed.
These files hold the app's lines, so they stay on this computer and out of the repo, like the database.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Board:
    app: str
    league: str
    ref: str
    home: str
    away: str
    start_at: int
    lines: dict = field(default_factory=dict)      # {(market, player as the source writes him): line}


def folder(home, app, league):
    return Path(home) / "tracker" / app / league


def read(path):
    """The saved changes, oldest first. A line cut short by a power loss is passed over."""
    out = []
    for text in path.read_text(encoding="utf-8").splitlines() if path.exists() else ():
        try:
            out.append(json.loads(text))
        except ValueError:
            continue
    return out


def now_up(changes):
    """{(market, player): line} as it stands after these changes."""
    up = {}
    for c in changes:
        up.update({(m, p): line for m, p, line in c["set"]})
        for m, p in c["gone"]:
            up.pop((m, p), None)
    return up


def save(home, board, at):
    """Adds what changed on one game's board. Returns how many lines did. A game that has started, and an empty board, change nothing."""
    path = folder(home, board.app, board.league) / f"{board.ref}.jsonl"
    if at >= board.start_at or not board.lines:
        return 0
    up = now_up(read(path))
    new = [[*k, line] for k, line in board.lines.items() if up.get(k) != line]
    gone = [list(k) for k in up if k not in board.lines]
    if new or gone:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps({"at": at, "start": board.start_at, "home": board.home, "away": board.away, "set": new, "gone": gone}, separators=(",", ":"), ensure_ascii=False)
        cut = path.exists() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
        with open(path, "a", encoding="utf-8") as f:
            f.write(("\n" if cut else "") + text + "\n")
    return len(new) + len(gone)


def first_last(changes, start):
    """{(market, player): [[first seen, line], [last changed, line], whether it was still up]} before `start`."""
    out = {}
    for c in changes:
        if c["at"] >= start:
            continue
        for m, p, line in c["set"]:
            row = out.setdefault((m, p), [[c["at"], line], [c["at"], line], True])
            if row[1][1] != line:
                row[1] = [c["at"], line]
            row[2] = True
        for m, p in c["gone"]:
            if (m, p) in out:
                out[m, p][2] = False
    return out
