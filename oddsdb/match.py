"""Ties a source's games and players to ours, using only the site's own files.

Games: the same two teams within 12 hours. Players: one, and only one, player of those two teams with that name. When nobody has it, a short
first name counts (Cam for Cameron) if the last name is the same and only one of their players fits. Anything else stays
unmatched, keeps its prices, and waits in the review list; `resolve` settles it by hand. Nothing is ever given to a player on a guess.
"""
import json
import re
import unicodedata
from pathlib import Path

from sim.ingest.ids import normalize
from sim.timeutil import utc

ROOT = Path(__file__).resolve().parents[1]
NEAR = 12 * 3600
# Names a source writes that the rosters don't. Add one only after checking who it is.
ALIASES = {("nba", "Airious Bailey"): "Ace Bailey"}
TEAMS = {"Los Angeles Clippers": "LA Clippers"}  # a source's name to the site's


def first_last(name):
    words = unicodedata.normalize("NFKD", re.sub(r"\b(Jr|Sr|II|III|IV|V)\b\.?", "", name)).encode("ascii", "ignore").decode().lower().split()
    clean = [w for x in words if (w := re.sub("[^a-z]", "", x))]
    return (clean[0], "".join(clean[1:])) if len(clean) > 1 else (None, None)


def short(a, b):
    """Whether two (first, last) names differ only by a shorter first name of three letters or more."""
    return bool(a[0] and b[0]) and a[1] == b[1] and min(len(a[0]), len(b[0])) >= 3 and (a[0].startswith(b[0]) or b[0].startswith(a[0]))


def season_of(league, start_at):
    """The year a season starts in: NFL from June on, NBA from July on."""
    from datetime import datetime, timezone
    t = datetime.fromtimestamp(start_at, timezone.utc)
    return t.year if t.month >= {"nfl": 6, "nba": 7}[league] else t.year - 1


def pushed(path):
    raw = Path(path).read_text(encoding="utf-8")
    return json.loads(raw[raw.index("push(") + 5:raw.rindex(")")])


def site(root=ROOT):
    """(games, players) from the site's files: [(league, espn id, home name, away name, home abbr, away abbr, start, status)], {(league, team abbr): {(espn id or None, name)}}."""
    schedule, core = pushed(root / "data" / "schedule.js"), pushed(root / "data" / "core.js")
    games = [(lg, str(g["id"]), g["home"]["name"], g["away"]["name"], g["home"]["abbr"], g["away"]["abbr"], int(utc(g["startUtc"]).timestamp()), g["statusName"])
             for lg, key in (("nfl", "nflWeeks"), ("nba", "nbaDays")) for group in schedule.get(key, {}).values() for g in group]
    players = {}
    add = lambda lg, team, espn, name: players.setdefault((lg, team), set()).add((espn, name))
    for team, names in core.get("nbaRosters", {}).items():
        for p in names:
            add("nba", team, None, p["name"])
    for name, teams in core.get("playerTeamsNFL", {}).items():
        for team in teams:
            add("nfl", team, None, name)
    for people in core.get("footballPeople", {}).values():
        for name, team, espn in people:
            if ("nfl", team) in players:
                add("nfl", team, str(espn), name)
    props = json.loads((root / "data" / "props.json").read_text(encoding="utf-8"))
    for g in props["games"].values():
        for p in g["lines"]:
            add(g["lg"], p["team"], str(p["id"]), p["name"])
    return games, players


class Matcher:
    def __init__(self, db, games, players):
        """games and players as `site()` gives them."""
        self.db, self.teams, self.events = db, {}, {}
        for lg, espn, home, away, h, a, start, state in games:
            row = db.execute("INSERT INTO event(league, season, espn_id, home, away, start_at, status) VALUES(?,?,?,?,?,?,?) ON CONFLICT(league, espn_id) DO UPDATE SET start_at=excluded.start_at, status=excluded.status RETURNING id",
                             (lg, season_of(lg, start), espn, h, a, start, state.replace("STATUS_", "").lower())).fetchone()[0]
            self.events.setdefault((lg, normalize(home), normalize(away)), []).append((start, row))
            self.teams[row] = (h, a)
        self.names, self.parts = {}, {}
        for (lg, team), people in players.items():
            for espn, name in people:
                self.names.setdefault((lg, team, normalize(name)), []).append((espn, name))
                self.parts.setdefault((lg, team), {})[normalize(name)] = first_last(name)

    def event(self, league, home, away, start_at):
        home, away = TEAMS.get(home, home), TEAMS.get(away, away)
        near = [(abs(s - start_at), e) for s, e in self.events.get((league, normalize(home), normalize(away)), []) if abs(s - start_at) <= NEAR]
        return min(near)[1] if near else None

    def _player(self, event_id, name):
        """(player id or None, how)."""
        e = self.db.execute("SELECT league, home, away FROM event WHERE id=?", (event_id,)).fetchone()
        alias = ALIASES.get((e["league"], name))
        folded, found = normalize(alias or name), {}
        if not any((e["league"], team, folded) in self.names for team in (e["home"], e["away"])):
            wanted = first_last(name)
            close = {key for team in (e["home"], e["away"]) for key, parts in self.parts.get((e["league"], team), {}).items() if short(wanted, parts)}
            if len(close) == 1:
                folded = alias = close.pop()
        for team in (e["home"], e["away"]):
            people = self.names.get((e["league"], team, folded), [])
            ids = {espn for espn, _ in people if espn}
            if len(ids) > 1:
                return None, "ambiguous"
            if people:
                found[team] = (next(iter(ids), None), people[0][1])
        # The same name on both teams is one traded player only when both give the same ID.
        ids = {espn for espn, _ in found.values() if espn}
        if not found:
            return None, "unmatched"
        if len(ids) > 1 or len(found) > 1 and any(espn is None for espn, _ in found.values()):
            return None, "ambiguous"
        team = next(t for t, (espn, _) in found.items() if espn or not ids)
        return self.known(e["league"], next(iter(ids), None), found[team][1], team), "alias" if alias else "name"

    def known(self, league, espn, name, team):
        folded = normalize(name)
        row = self.db.execute("SELECT id FROM player WHERE league=? AND espn_id=?", (league, espn)).fetchone() if espn else None
        if row is None:                      # someone saved by name before his ID was known
            row = self.db.execute("SELECT id FROM player WHERE league=? AND folded=? AND team=? AND espn_id IS NULL", (league, folded, team)).fetchone()
            if row and espn:
                self.db.execute("UPDATE player SET espn_id=? WHERE id=?", (espn, row[0]))
        if row is None and not espn:
            same = self.db.execute("SELECT id FROM player WHERE league=? AND folded=? AND team=?", (league, folded, team)).fetchall()
            row = same[0] if len(same) == 1 else None
        if row:
            self.db.execute("UPDATE player SET team=? WHERE id=?", (team, row[0]))
            return row[0]
        return self.db.execute("INSERT INTO player(league, espn_id, name, folded, team) VALUES(?,?,?,?,?)", (league, espn, name, folded, team)).lastrowid

    def player_ref(self, ref_id, name, at):
        """The id of this name in this game. An unmatched one is tried again on every look, because rosters change."""
        row = self.db.execute("SELECT id, player_id, how FROM player_ref WHERE event_ref_id=? AND name=?", (ref_id, name)).fetchone()
        if row and row["player_id"]:
            return row["id"]
        event = self.db.execute("SELECT event_id FROM event_ref WHERE id=?", (ref_id,)).fetchone()[0]
        who, how = self._player(event, name) if event else (None, "unmatched")
        if row is None:
            return self.db.execute("INSERT INTO player_ref(event_ref_id, name, player_id, how) VALUES(?,?,?,?)", (ref_id, name, who, how)).lastrowid
        if who or how != row["how"]:
            self.db.execute("UPDATE player_ref SET player_id=?, how=? WHERE id=?", (who, how, row["id"]))
        return row["id"]


def review(db):
    """Everyone still waiting for a match, with how many prices depend on it."""
    return [dict(r) for r in db.execute("""SELECT n.id, r.league, r.away || ' at ' || r.home AS game, n.name, n.how, count(s.id) AS selections FROM player_ref n
        JOIN event_ref r ON r.id = n.event_ref_id LEFT JOIN selection s ON s.player_ref_id = n.id WHERE n.player_id IS NULL GROUP BY n.id ORDER BY selections DESC""")]


def resolve(db, ref_id, player_id):
    """Settles one by hand. Saved prices don't change, only whose they are."""
    db.execute("UPDATE player_ref SET player_id=?, how='review' WHERE id=?", (player_id, ref_id))
