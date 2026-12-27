"""How often players with each injury status really played.

    python -m nba.health        # after python -m nba.ingest; reads data/sim-nba/past

The chances in nba/feed.py (CHANCE, LISTED, UNLISTED) are guesses, because no free archive says what the reports were before past games.
Every run now saves the reports it saw, see `health` in sim/export/FORMAT.md. Refit a chance once it has about 150 graded cases.
"""
import json

from .feed import word
from .live import DATA, utc

EARLY = 2.  # hours before the tip: later than this, news and lineups have settled most of it


def seen(players, hurt, facts, lines, at, day=None):
    """{player id: [when, status, injury, expected return, whether DraftKings offers his props, the chance we gave him]} for the listed
    players of one team. The fifth is None while it offers fewer than five of his teammates. When the word came from the NBA's own report
    for the game on `day`, "report" stands at the end."""
    offered = {p for p, _ in lines} & players
    out = {}
    for p in sorted(players & hurt.keys()):
        status, what, back, report = word(hurt[p], day)
        if not report:
            status, what, back = hurt[p][:3]
        if status:
            out[str(p)] = [at, status, what, back, int(p in offered) if len(offered) >= 5 else None, facts[p]["chance"] if p in facts else 0.] + ["report"] * report
    return out


def merge(old, new, at):
    """Each player's reports, oldest first, kept when something changed. A player who left the list gets one entry without a status."""
    out = {p: list(v) for p, v in old.items()}
    for p, v in new.items():
        if p not in out or out[p][-1][1:] != v[1:]:
            out.setdefault(p, []).append(v)
    for p in out.keys() - new.keys():
        if out[p][-1][1] is not None:
            out[p].append([at, None, "", None, None, None])
    return out


def last(reports, tip, hours=EARLY):
    """A player's newest report from at least so many hours before the tip, or None."""
    known = [v for v in reports if (tip - utc(v[0])).total_seconds() >= hours * 3600]
    return known[-1] if known else None


def cases(folder, played):
    """(status, offered, our chance, whether he played) for every listed player of the finished games in `played`: {game id: {player id: minutes}}.
    "Out, due back" is a player listed as out whose expected return is no later than the game, so he still got a chance."""
    out = []
    for file in sorted((folder / "past").glob("*.json")):
        d = json.loads(file.read_text(encoding="utf-8"))
        minutes = played.get(int(file.stem))
        for p, reports in (d.get("health") or {}).items() if minutes else ():
            v = last(reports, utc(d["tip"]))
            if v and v[1]:
                out.append((v[1] + ", due back" * (v[1] == "Out" and v[5] > 0), v[4], v[5], minutes.get(int(p), 0) > 0))
    return out


def table(rows):
    """[(status, offered, cases, our average chance, share who played)], most cases first."""
    groups = {}
    for status, offered, chance, on in rows:
        groups.setdefault((status, offered), []).append((chance, on))
    return sorted(((*k, len(v), sum(c for c, _ in v) / len(v), sum(on for _, on in v) / len(v)) for k, v in groups.items()), key=lambda x: -x[2])


def main():
    from . import features, ingest
    _, box = features.load([ingest.CURRENT])
    played = {}
    for game, player, minutes in box.select("game_id", "player", "minutes").iter_rows():
        played.setdefault(int(game), {})[int(player)] = minutes
    print(f"{'status':18}{'props offered':>14}{'cases':>7}{'we said':>9}{'played':>8}")
    for status, offered, n, said, on in table(cases(DATA, played)):
        print(f"{status:18}{ {1: 'yes', 0: 'no', None: 'not known'}[offered]:>14}{n:7}{said:9.0%}{on:8.0%}")


if __name__ == "__main__":
    main()
