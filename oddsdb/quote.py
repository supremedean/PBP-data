"""What every adapter and importer hands to the database: a Look, holding the Quotes one source gave for one game at one moment."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Quote:
    book: str                    # our book key, or the source's own when we don't have one
    raw_market: str              # the source's own name, untouched
    side: str                    # over, under, home, away, draw, yes, no
    price: int | None            # American, None when the source shows a line without a price
    line: float | None = None    # in the market's own unit; a spread belongs to its side
    player: str | None = None    # the name as the source writes it
    team: str | None = None      # home or away, for team totals
    updated_at: int | None = None  # when the source says it changed, epoch seconds
    slip: str | None = None        # a link that puts this pick on the book's bet slip; only the site's read asks for it


@dataclass
class Look:
    source: str
    league: str                  # nfl or nba
    ref: str                     # the source's own game id
    home: str                    # full team names as the source writes them
    away: str
    start_at: int                # epoch seconds
    seen_at: int                 # when we read it, or the source's snapshot time for past data
    asked: list                  # raw market names asked for: only these can be found missing
    books: list                  # our book keys asked for
    quotes: list = field(default_factory=list)
    live: bool = False
    links: dict = field(default_factory=dict)   # {book: its page for this game}
