# Tennis

The Tennis tab shows singles matches by day with live set scores, a win chance for each match, player pages and match pages. Built 2026-12-25.

## Where the numbers come from

| What | Source | Notes |
|---|---|---|
| Matches, set scores, live status | ESPN's public feed | Read by the page itself, every 30 seconds while a match is on. Singles only. |
| Results since 2013 | Same feed | 94,062 finished matches. Main draws all years; qualifying and smaller women's (125) events only from 2022. |
| Weekly rankings | ESPN | About the top 100 to 150 each week. Anyone lower counts as 200th in the formula and is left out of "similar opponents". |
| Court surface | `surfaces.py` | ESPN does not give it. Checked against 8,226 charted matches: 9 differ, each a single chart against many others. Events we could not confirm are left out of court splits. |
| Aces, serve, return, winners and errors by set | Match Charting Project | 4,289 matches since 2023, about one in nine. Volunteers pick the matches, so big matches and top players are over-represented. |

ESPN has no aces, serve stats, point-by-point or betting odds for tennis.

**Licence.** The Match Charting Project (Jeff Sackmann / TennisAbstract.com) is CC BY-NC-SA 4.0: credit it, do not use it commercially, and share what is made from it under the same licence. The `*-serve.json` files fall under that licence, and the page credits it. If this site ever earns money, remove `charting.py` and those files or get permission first.

## Win chance

Each player has an Elo rating for all matches and one per surface, updated after every match. The chance is a logistic formula on the overall gap, the surface gap and the ranking gap, stretched for best-of-five matches. The first-set chance is the match chance pulled toward 50% by a fitted share.

Update speeds were chosen on 2023 and 2024. The formula was then fitted on 2016 to 2024 and graded on 2025 and 2026. Lower Brier is better.

| 2025 and 2026 | Matches | Favorite won | Brier | Ranking only: favorite won | Ranking only: Brier |
|---|---|---|---|---|---|
| Men | 7,448 | 64.6% | 0.2175 | 63.7% | 0.2224 |
| Women | 11,918 | 65.1% | 0.2152 | 61.8% | 0.2277 |
| Men, first set | 7,448 | 61.6% | 0.2302 | | |
| Women, first set | 11,918 | 61.7% | 0.2281 | | |

- The chances are honest within a few points in most groups. The men's 65 to 70% group won 63% of the time, and women's favorites won slightly more than shown.
- It has not been compared with betting odds, because there is no free source for them here. Do not call a gap to a book's price an edge.
- It knows nothing about injuries, fatigue or the live score.
- Not shipped: the chance of a straight-sets win. Treating sets as independent gave 53% where women finished in two 67% of the time.

## Files

- `python -m tennis.build` writes `data/tennis`. `--check` compares the court table with the charts.
- `python -m tennis.fit` refits the formula and rewrites `params.json`.
- `.github/workflows/tennis.yml` runs the build twice a day.
- Tests: `python -m pytest tennis/tests -q`, `node --test tennis/tests/page.test.mjs`, and by hand `node tennis/tests/phone.mjs http://localhost:8123/index.html`.

## Next: a match simulator

A point-by-point simulator needs each player's chance to win a point on serve and on return. The charted matches give it by surface for the players who are charted often. For everyone else it has to come from games won and lost, which the set scores give.
