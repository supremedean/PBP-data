"""One player key: nflverse's gsis_id. ESPN, PFR and plain names all map to it."""
import re
import unicodedata

import polars as pl

TEAM = {"LAR": "LA", "WSH": "WAS"}
# Box scores saved before ESPN IDs were kept use these names; nflverse lists the player differently.
ALIASES = {
    "Joshua Palmer": "Josh Palmer", "Matt Hibner": "Matthew Hibner", "Drew Ogletree": "Andrew Ogletree",
    "Hollywood Brown": "Marquise Brown", "Greg Desrosiers Jr.": "Gregory Desrosiers",
}


def team(abbr):
    return TEAM.get(abbr, abbr)


def normalize(name):
    text = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", text)
    return re.sub(r"[^a-z]", "", text)


class IdMap:
    def __init__(self, players, rosters=None):
        self.pfr = dict(players.drop_nulls(["pfr_id", "gsis_id"]).select("pfr_id", "gsis_id").iter_rows())
        self.espn = {str(a): b for a, b in players.drop_nulls(["espn_id", "gsis_id"]).select("espn_id", "gsis_id").iter_rows()}
        self.names = {}
        if rosters is not None:
            for e, g in rosters.drop_nulls(["espn_id", "gsis_id"]).select(pl.col("espn_id").cast(pl.Float64, strict=False).cast(pl.Int64), "gsis_id").iter_rows():
                if e is not None:
                    self.espn.setdefault(str(e), g)
            shown = dict(players.drop_nulls("gsis_id").select("gsis_id", "display_name").iter_rows())
            for t, g, *names in rosters.drop_nulls("gsis_id").select("team", "gsis_id", "full_name", "first_name", "last_name", "football_name").unique().iter_rows():
                full, first, last, nick = names
                for n in {full, shown.get(g), f"{first} {last}", f"{nick or first} {last}"}:
                    self.names.setdefault((t, normalize(n)), set()).add(g)

    def by_name(self, name, abbr):
        """The player's ID, or None when nobody or more than one player fits."""
        key = normalize(ALIASES.get(name, name))
        found = self.names.get((team(abbr), key), set())
        return next(iter(found)) if len(found) == 1 else None
