"""What was known about every player and team just before each game.

`walk` goes through the games in tip order and keeps a running state. A finished game enters the state only once it was over
(tip + 3.5 hours), so the rows it writes for a game cannot contain anything from that game or a later one.

    python -m nba.features        # writes nba/cache/rows.parquet, the table the models are fitted on
"""
import heapq
from collections import defaultdict, deque
from copy import deepcopy
from datetime import timedelta

import numpy as np
import polars as pl

from . import ingest

# The first six are the shooting stats.
STATS = ("two_a", "two_m", "three_a", "three_m", "fta", "ftm", "orb", "drb", "ast", "stl", "blk", "tov", "pf")
S = {s: i for i, s in enumerate(STATS)}
GROUPS = {"G": 0, "F": 1, "C": 2}
OVER = timedelta(hours=3.5)
FAST, SLOW = .5 ** (1 / 2), .5 ** (1 / 8)  # minutes: last two games against last eight
RATE = .5 ** (1 / 30)  # how much a player does per minute fades by half over 30 games
SHOOTING = .5 ** (1 / 80)  # how well he shoots says more about him for longer
NEW_SEASON, NEW_SHOOTING = .6, .8  # weight last season's evidence keeps on opening night
TEAM = .5 ** (1 / 25)
WINDOWS = (5, 10, 20, 60)  # his last games, for what he has been doing a minute lately
LEAGUE = .5 ** (1 / 100)  # what the league's last games say about steals
ASSISTED = .5 ** (1 / 200)  # the league's share of assisted baskets, in games of the whole league
LATELY = ("stl", "tov")
REST = 5  # a team's last games of the regular season, in which it may rest its regulars
PLAYOFFS = 3  # ESPN's season type; the play-in is 5


def group(position):
    return GROUPS.get((position or "F")[-1], 1)


def load(seasons):
    """(games, box) with one row per player in box, for finished NBA games."""
    g = pl.concat([ingest.games(s).filter("done").join(ingest.lines(s), on="game_id", how="left") for s in seasons]).sort("tip", "game_id")
    cols = {"field_goals_attempted": "fga", "field_goals_made": "fgm", "three_point_field_goals_attempted": "three_a", "three_point_field_goals_made": "three_m",
            "free_throws_attempted": "fta", "free_throws_made": "ftm", "offensive_rebounds": "orb", "defensive_rebounds": "drb", "assists": "ast", "steals": "stl",
            "blocks": "blk", "turnovers": "tov", "fouls": "pf"}
    b = pl.concat([pl.read_parquet(ingest.path("players", s)).select(
        "game_id", "team_id", pl.col("athlete_id").alias("player"), pl.col("athlete_display_name").alias("name"), pl.col("athlete_position_abbreviation").alias("pos"),
        pl.col("minutes").fill_null(0), "starter", "reason", *[pl.col(k).cast(pl.Float64).fill_null(0).alias(v) for k, v in cols.items()]) for s in seasons])
    b = b.with_columns(two_a=pl.col("fga") - pl.col("three_a"), two_m=pl.col("fgm") - pl.col("three_m")).drop("fga", "fgm")
    whole = b.group_by("game_id", "team_id").agg(pl.col("minutes").sum()).filter(pl.col("minutes").is_between(230, 330)).group_by("game_id").len().filter(pl.col("len") == 2)
    return g.filter(pl.col("game_id").is_in(whole["game_id"].implode())), b.filter(pl.col("player").is_not_null())


class Player:
    __slots__ = ("fast", "slow", "fw", "sw", "total", "season", "games", "sums", "tally", "shooting", "minutes", "started", "group", "team", "last", "past", "log")

    def __init__(self, grp):
        self.fast = self.slow = self.fw = self.sw = self.total = self.minutes = 0.
        self.games = self.season = 0
        self.sums, self.tally, self.shooting, self.started, self.group, self.team, self.last = np.zeros(len(STATS)), np.zeros(len(STATS)), np.zeros(6), 0., grp, None, None
        self.past = deque(maxlen=WINDOWS[-1])  # minutes and box score of each of his last games, playoffs left out
        self.log = deque(maxlen=WINDOWS[-1])  # (started, team, minutes) of the same games

    def role(self, team):
        """What his last games say about his place in the rotation."""
        starts, minutes = [x for x, _, _ in self.log], [m for *_, m in self.log]
        last = starts[-1] if starts else False
        run = next((k for k, x in enumerate(reversed(starts)) if x != last), len(starts))
        before = starts[:len(starts) - run][-20:]
        older = minutes[-35:-5]
        return {"last_start": float(last), "run": float(run), "run_before": sum(x == last for x in before) / len(before) if before else 1.,  # in a row as a starter or a reserve; how often the same before
                "older": float(np.mean(older)) if len(older) >= 10 else -1., "unsteady": float(np.std(minutes[-15:])) if minutes else -1.,  # minutes before the last five games, and how much they jump
                "with_team": float(sum(t == team for _, t, _ in self.log))}

    def windows(self):
        """Minutes and box score totals over his last 5, 10, 20 and 60 games."""
        games = np.array(self.past).reshape(-1, len(STATS) + 1)
        return [games[-w:].sum(0).tolist() for w in WINDOWS]


NOBODY = Player(1)


class State:
    """Everything known so far. `add` takes a finished game; `before` describes an upcoming one."""

    def __init__(self, late=()):
        """`late` holds (game id, team) for each team's last games of a regular season. One in which it rested its regulars is then left out of its players' history."""
        self.late = late
        self.players, self.missing = {}, defaultdict(list)
        self.absent = defaultdict(list)  # team -> what those missing from its last games usually do
        self.recent = defaultdict(list)  # team -> minutes by player in its last games
        self.made, self.allowed = defaultdict(lambda: [np.zeros(len(STATS) + 1), 0.]), defaultdict(lambda: [np.zeros(len(STATS) + 1), 0.])
        self.league = [np.zeros((3, len(STATS))), np.zeros(3)]
        self.last = {}
        self.assisted = np.zeros(2)  # assists and baskets in the league's last games, playoffs left out
        self.lately = np.zeros(len(LATELY))  # these totals in the same games, fading faster

    def regulars(self, team):
        """Average minutes of each player over the team's last five games."""
        last, out = self.recent[team][-5:], defaultdict(float)
        for lineup in last:
            for p, m in lineup.items():
                out[p] += m / len(last)
        return out

    def per_game(self, player, season):
        """Average minutes in the games he played this season, or None. It stays the same while he is hurt, unlike `regulars`."""
        p = self.players.get(player)
        return p.total / p.games if p and p.season == season and p.games else None

    def gone(self, team, here):
        """Usual minutes missing today, by position group."""
        out = np.zeros(3)
        for p, m in self.regulars(team).items():
            if m >= 10 and p not in here:
                out[self.players[p].group] += m
        return out

    def volume(self, team, here):
        """What the regulars who are missing today usually do in a game, one number for each of STATS."""
        out = np.zeros(len(STATS))
        for p, m in self.regulars(team).items():
            x = self.players[p]
            if m >= 10 and p not in here and x.minutes:
                out += x.sums / x.minutes * x.slow / x.sw
        return out

    def rested(self, team, season, rows):
        """Whether half or more of the eight men who usually play most sat out or played less than half their usual minutes."""
        known = set().union(*self.recent[team][-10:])
        usual = {p: x.slow / x.sw for p in known if (x := self.players[p]).sw and x.team == team and x.season == season}
        minutes = {r["player"]: r["minutes"] for r in rows}
        return sum(minutes.get(p, 0.) < usual[p] / 2 for p in sorted(usual, key=usual.get)[-8:]) >= 4

    def add(self, game, sides):
        """Adds a finished game. Before the playoffs a rested one (see `late`) still counts for the teams, but says nothing about who plays how much."""
        off = [(t, rows) for t, rows in sides if (game["game_id"], t) in self.late and self.rested(t, game["season"], rows)]
        before = {r["player"]: deepcopy(self.players.get(r["player"])) for _, rows in off for r in rows if r["minutes"] > 0}
        self.count(game, sides)
        for p, x in before.items():
            if x:  # someone who had never played stays
                self.players[p], x.last = x, game["tip"]
        for t, _ in off:
            for table in (self.recent, self.missing, self.absent):
                table[t].pop()

    def count(self, game, sides):
        length = max(1, sum(r["minutes"] for r in sides[0][1]) / 240)  # overtime counts as longer, not as busier
        totals = []
        for team, rows in sides:
            here = {r["player"] for r in rows if r["minutes"] > 0}
            self.missing[team].append(self.gone(team, here))
            self.absent[team].append(self.volume(team, here))
            total = np.zeros(len(STATS) + 1)
            for r in rows:
                if r["minutes"] <= 0:
                    continue
                v, m = np.array([r[s] for s in STATS]), r["minutes"]
                p = self.players.get(r["player"])
                if p is None:
                    p = self.players[r["player"]] = Player(group(r["pos"]))
                if p.season != game["season"]:
                    p.sums *= NEW_SEASON; p.shooting *= NEW_SHOOTING; p.minutes *= NEW_SEASON; p.fw *= .5; p.sw *= .3; p.fast *= .5; p.slow *= .3
                    p.season, p.games, p.total, p.tally = game["season"], 0, 0., np.zeros(len(STATS))
                p.fast, p.fw = p.fast * FAST + m / length, p.fw * FAST + 1
                p.slow, p.sw = p.slow * SLOW + m / length, p.sw * SLOW + 1
                p.sums, p.minutes, p.tally = p.sums * RATE + v, p.minutes * RATE + m, p.tally + v
                p.shooting = p.shooting * SHOOTING + v[:6]
                if game.get("season_type") != PLAYOFFS:
                    p.past.append((m, *v))
                    p.log.append((bool(r["starter"]), team, m / length))
                p.started = p.started * FAST + (1 - FAST) * bool(r["starter"])
                p.total, p.games, p.team, p.last = p.total + m / length, p.games + 1, team, game["tip"]
                total[:-1] += v
                self.league[0][p.group] += v
                self.league[1][p.group] += m
            self.recent[team].append({r["player"]: r["minutes"] / length for r in rows if r["minutes"] > 0})
            total /= length
            totals.append(total)
        self.league = [x * .9985 for x in self.league]  # about 460 games
        if game.get("season_type") != PLAYOFFS:
            both = totals[0] + totals[1]
            self.assisted = self.assisted * ASSISTED + [both[S["ast"]], both[S["two_m"]] + both[S["three_m"]]]
            self.lately = self.lately * LEAGUE + [both[S["stl"]], both[S["tov"]]]
        # Possessions each side used: shots that ended one, trips to the line and turnovers.
        poss = [t[S["two_a"]] + t[S["three_a"]] + .44 * t[S["fta"]] + t[S["tov"]] - t[S["orb"]] for t in totals]
        for i, (team, _) in enumerate(sides):
            totals[i][-1] = (poss[0] + poss[1]) / 2
        for i, (team, _) in enumerate(sides):
            for table, v in ((self.made, totals[i]), (self.allowed, totals[1 - i])):
                rec = table[team]
                rec[0], rec[1] = rec[0] * TEAM + v, rec[1] * TEAM + 1
            self.last[team] = game["tip"]

    def new_season(self):
        for table in (self.made, self.allowed):
            for rec in table.values():
                rec[0], rec[1] = rec[0] * .25, rec[1] * .25

    def team(self, table, team, prior=8.):
        """A team's per-game totals (possessions last), pulled toward the league average by `prior` games."""
        every = [v[0] for v in table.values()], [v[1] for v in table.values()]
        mean = np.sum(every[0], 0) / max(1e-9, sum(every[1])) if every[1] else np.ones(len(STATS) + 1)
        v, n = table[team]
        return (v + prior * mean) / (n + prior) / np.maximum(mean, 1e-9)

    def expected(self, game, team, rows, facts):
        """`before` for a game to come, with `facts` by player from feed.available. For his teammates a man who will more likely sit out than play is
        out; he himself gets the numbers he would have if he played."""
        out = {f["player"]: f for f in self.before(game, team, rows)}
        likely = [r for r in rows if facts[r["player"]].get("chance", 1.) >= .5]
        if len(likely) < len(rows):
            out |= {f["player"]: f for f in self.before(game, team, likely)}
        return [out[r["player"]] | {k: v for k, v in facts[r["player"]].items() if k != "status"} for r in rows]

    def before(self, game, team, rows):
        """One dict per available player of `team`."""
        here = {r["player"] for r in rows}
        gone = self.gone(team, here)
        usual = np.mean(self.missing[team][-5:], 0) if self.missing[team] else np.zeros(3)
        rest = (game["tip"] - self.last[team]).total_seconds() / 86400 if team in self.last else 9.
        lately = self.recent[team][-5:]
        base = self.league[0] / np.maximum(self.league[1], 1)[:, None]
        line = game.get("spread")
        volume = self.volume(team, here)
        usually = np.mean(self.absent[team][-5:], 0) if self.absent[team] else np.zeros(len(STATS))
        role = {"absent": volume.tolist(), "newly_absent": (volume - usually).tolist()}
        role["assisted"] = float(self.assisted[0] / self.assisted[1]) if self.assisted[1] else None
        role["league_lately"] = (self.lately if self.lately[1] else np.zeros(len(LATELY))).tolist()
        role["league_five"] = float(5 * self.league[0][:, S["stl"]].sum() / max(1., self.league[1].sum()))  # steals a minute of five average men
        odds = {"favored": 0. if line is None else -line if team == game.get("home_id") else line, "gap": 6. if line is None else abs(line)}
        out = []
        for r in rows:
            p = self.players.get(r["player"])
            g = p.group if p else group(r["pos"])
            extra = gone - usual
            out.append({
                "game_id": game["game_id"], "season": game["season"], "team_id": team, "player": r["player"], "name": r["name"], "group": g,
                "games": p.games if p and p.season == game["season"] else 0,
                "fast": p.fast / p.fw if p and p.fw else 0., "slow": p.slow / p.sw if p and p.sw else 0.,
                "mean": p.total / p.games if p and p.games and p.season == game["season"] else (p.slow / p.sw if p and p.sw else 0.),
                "started": p.started if p else 0., "moved": bool(p and p.team != team),
                "away_days": min(60., (game["tip"] - p.last).total_seconds() / 86400) if p and p.last else 60.,
                "gone_same": extra[g], "gone_other": extra.sum() - extra[g], "back_to_back": rest < 1.6, "playoffs": game.get("season_type") == PLAYOFFS,
                "played": sum(r["player"] in x for x in lately) / max(1, len(lately)), "last_game": lately[-1].get(r["player"], 0.) if lately else 0.,
                "five": sum(x.get(r["player"], 0.) for x in lately) / max(1, len(lately)),
                "evidence": p.minutes if p else 0., "tally": (p.tally if p and p.season == game["season"] else np.zeros(len(STATS))).tolist(), "sums": (p.sums if p else np.zeros(len(STATS))).tolist(), "shooting": (p.shooting if p else np.zeros(6)).tolist(), "base": base[g].tolist(),
                "windows": p.windows() if p else np.zeros((len(WINDOWS), len(STATS) + 1)).tolist(), **(p or NOBODY).role(team), **odds, **role,
            })
        self.lineup(team, here, out)
        return out

    def lineup(self, team, here, out):
        """Adds what nba.minutes needs to know of the others: who is out or back, by position, and where each man ranks by usual minutes."""
        lately = self.recent[team][-10:]
        known = set().union(*lately)
        away = {p: next((n for n, x in enumerate(reversed(lately)) if p in x), 0) for p in known}  # games missed in a row
        usual = {p: x.slow / x.sw for p in known if (x := self.players[p]).sw and x.team == team}
        gone = [(self.players[p].group, m, away[p]) for p, m in usual.items() if p not in here and m >= 12]
        back = [(p, self.players[p].group, m) for p, m in usual.items() if p in here and m >= 20 and away[p]]
        mine = [f["slow"] * (.7 if f["moved"] else 1) for f in out]  # someone new to the team counts for less
        for rank, i in enumerate(np.argsort(-np.array(mine), kind="stable")):
            f = out[i]
            for name, same in (("same", True), ("other", False)):
                f["new_" + name] = sum(m for g, m, n in gone if (g == f["group"]) == same and not n)
                f["old_" + name] = sum(m for g, m, n in gone if (g == f["group"]) == same and n)
                f["back_" + name] = sum(m for p, g, m in back if (g == f["group"]) == same and p != f["player"])
            f |= {"rank": rank, "own_away": away.get(f["player"], 10), "regulars": sum(m >= 24 for m in mine),
                  "ahead": float(sum(m for m, x in zip(mine, out) if x["group"] == f["group"] and m > mine[i])), "same_group": sum(x["group"] == f["group"] and m >= 12 for m, x in zip(mine, out))}


def available(rows):
    """Everyone dressed and able to play. Injured, resting and suspended players are named before the game; a coach's decision is not."""
    return [r for r in rows if r["minutes"] > 0 or (r["reason"] or "").upper().startswith("COACH")]


def walk(seasons, first=None, state=None, early=timedelta(0)):
    """Yields (game, [(team, rows available, features)] for home then away, context) for games from season `first` on.

    `early` leaves out what happened that long before the tip, for a forecast made that far ahead."""
    g, b = load(seasons)
    by = defaultdict(list)
    for r in b.iter_rows(named=True):
        by[r["game_id"], r["team_id"]].append(r)
    state, queue, season = state or State(), [], None
    for i, game in enumerate(g.iter_rows(named=True)):
        while queue and queue[0][0] <= game["tip"] - early:
            state.add(*heapq.heappop(queue)[2:])
        if season and season != game["season"]:
            state.new_season()
        season = game["season"]
        sides = [(t, by[game["game_id"], t]) for t in (game["home_id"], game["away_id"])]
        if first is None or game["season"] >= first:
            teams = [(t, state.team(state.made, t), state.team(state.allowed, t)) for t, _ in sides]
            yield game, [(t, a, state.before(game, t, a)) for t, a in ((t, available(rows)) for t, rows in sides)], teams
        heapq.heappush(queue, (game["tip"] + OVER, i, game, sides))


def closing(games):
    """(game id, team) for each team's last REST games of each regular season in `games`, which must be over."""
    by = defaultdict(list)
    for g in sorted(games, key=lambda g: g["tip"]):
        if g.get("season_type", 2) == 2:
            for t in (g["home_id"], g["away_id"]):
                by[g["season"], t].append((g["game_id"], t))
    return {x for played in by.values() for x in played[-REST:]}


def postseason(games):
    """Whether these coming games are all play-in or playoff games, so that `latest` should look past the nights teams rested their regulars."""
    return bool(games) and all(g.get("season_type", 2) != 2 for g in games)


def latest(seasons, extra=(), rest=False):
    """The state after every finished game. `extra` holds (game, sides) for games the release files do not have yet. `rest`: see `postseason`."""
    g, b = load(seasons)
    by = defaultdict(list)
    for r in b.iter_rows(named=True):
        by[r["game_id"], r["team_id"]].append(r)
    done = [(x, [(t, by[x["game_id"], t]) for t in (x["home_id"], x["away_id"])]) for x in g.iter_rows(named=True)]
    known, season = set(g["game_id"]), None
    done += [x for x in extra if x[0]["game_id"] not in known]
    state = State(closing([x for x, _ in done]) if rest else ())
    for game, sides in sorted(done, key=lambda x: (x[0]["tip"], x[0]["game_id"])):
        if season and season != game["season"]:
            state.new_season()
        season = game["season"]
        state.add(game, sides)
    return state, known


def table(seasons, first):
    rows = []
    for _, sides, _ in walk(seasons, first):
        for _, players, feats in sides:
            for r, f in zip(players, feats):
                rows.append(f | {"minutes": r["minutes"], "starter": bool(r["starter"])} | {"y_" + s: r[s] for s in STATS})
    return pl.DataFrame(rows, infer_schema_length=None)


if __name__ == "__main__":
    d = table(range(2023, ingest.CURRENT + 1), 2024)
    d.write_parquet(ingest.RAW.parent / "rows.parquet")
    print(d.shape)
