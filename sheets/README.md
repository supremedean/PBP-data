# Private tracking sheets

Excel files, for opening in Google Sheets, with everything tracked about each bet. They hold the books' prices, so they are made on the Mac Mini and
never go in this repo or on a public branch.

    python -m sheets.run [--home DIR] [--once]      DIR defaults to ~/PlayByPlay/odds; files go in DIR/../sheets

| File | Contents |
|---|---|
| `NBA sim edges 2026-12.xlsx`, `NFL sim edges 2026-12.xlsx` | The current simulator against the book, from `data/picks`. A tab for each day, biggest edge first, and a Record tab |
| `NBA all props, week of 2026-12-22.xlsx`, same for NFL | One row per player prop, a tab for each day: our opener, every book's first and last price, the simulator, the price-only run, the result and profit. Game lines have tabs of their own. Weeks start on Tuesday |
| `NBA openers vs PrizePicks 2026-12.xlsx` | Our NBA opening projections beside PrizePicks' standard lines, a tab for each day, the biggest differences first, and a Record tab. `pickem.py` makes it from the files of `oddsdb/aside.py`. Its lines are for this sheet alone: never the site, the repo or the other sheets' averages |
| `csv/NBA all props 2026-12.csv` | The same prop and game line rows, a month to a file |

- `sync.py` copies `data/picks` and the `openers` and `price-run` branches into DIR/tracker, only what changed. Nothing is ever deleted there: the
  `openers` branch drops the books' prices a week after a game, and the copy keeps them.
- `rows.py` turns one game into rows. Book prices come from the odds database, or from our copy of the openers where it has none.
  First means the first we saw, last the last before the start. Alternate lines and every move in between stay in the odds database.
- `files.py` writes the files. A game's rows are kept in DIR/tracker/rows once it is ten days old, has every
  result and the last sync had no errors. They don't change after that, and files with only such games are left alone.
- `run.py` does it every 30 minutes, as a job apart from the collector. It also writes each finished day's prices for research (`oddsdb/extract.py`).

**Edge** in the simulator sheets is the simulator's own chance minus the book's with its cut removed. A pick saved without a price gets the best last
price for its line from our own collection, and the books' average as the book's chance. Without either the line counts as even. The Top 10 column is
the site's daily list, which can be in another order. **Edge after adjusting** is the corrected chance minus the chance the price implies.
