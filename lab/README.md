# Player Lab (preview)

A preview of player research tools, not part of the live site. Nothing links to it and `fetch_and_build.py` does not touch it.

Seven pages in one: an answer card for one player, line and side (the Model's chance, DraftKings' price, past results, who is out, and the case for and against), a slate table of every posted line against each player's own games, a player page (any line, game by game, splits, by quarter, record against the book's own lines), with and without teammates, what each defense gives up, side by side comparison, and league-wide movers. NBA, NFL and NHL.

- `python3 lab/build.py` rebuilds `lab/data/` from the site's saved files (`data/history`, `data/lines`, `data/props.json`, `data/schedule.js`, `data/core.js`, `data/injuries.json`). It reads nothing from the network.
- On the site, the newest files are read from the `tools-data` branch, which `tools-data.yml` rebuilds. The copy in `lab/data/` is the fallback.
- `lab-data.js` holds every calculation, `lab-ui.js` the charts, `lab-views.js` the pages, `lab-main.js` state and clicks.
- To look at it: `cd lab && python3 -m http.server`, then open the address it prints.

Everything shown is a count of past results. None of it is a tested edge.
