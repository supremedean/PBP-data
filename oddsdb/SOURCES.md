# Where prices may come from

Read on 2026-12-26. Our reading of the terms, not legal advice. Prices and terms change, so check again before paying.

| Source | Books | Player props, alternates | History | Updates | Cost | May we store and show? |
|---|---|---|---|---|---|---|
| [The Odds API](https://the-odds-api.com/) | All six we want. Caesars and Fanatics on paid plans only. Pinnacle comes from its public site and may lag | Yes, both | Game lines from June 2020, props from May 2023, every 5 minutes | [60 s](https://the-odds-api.com/sports-odds-data/update-intervals.html) | Free 500 credits, $30 for 20,000, $59 for 100,000, $119 for 5 million a month. History costs 10 times as much | [Yes](https://the-odds-api.com/terms-and-conditions.html): storing for good and showing on a commercial site are allowed. Not as a feed or files |
| [SportsGameOdds](https://sportsgameodds.com/pricing) | 9 free, 77 at $99 to $149 | Yes, both | From $299 to $499 | 10 min free, 3 min | Free 2,500 objects a month | [No archive](https://sportsgameodds.com/terms): all data must be deleted within 30 days of leaving |
| [OddsPapi](https://oddspapi.io/blog/odds-api-pricing-2026-comparison/) | 300+ claimed | Not on the free plan | From January 2026 | Not stated | Free 250 requests, then a quote | [Silent](https://oddspapi.io/legal/terms) on storing and showing. Ask first |
| [TheRundown](https://therundown.io/blog/best-sports-odds-apis-2026) | DraftKings, FanDuel, BetMGM free | Paid only | None free, 30 days at $249 | 5 min free, 60 s | $69, $249, $599 | Public display starts at $249 |
| [SportsDataIO](https://sportsdata.io/historical-odds) | Not named | Yes, props from 2020 | Lines from 2019 | Real time | Sales quote | By contract |
| [BigDataBall](https://www.bigdataball.com/datasets/nfl-data/) | Not stated | Not mentioned, so assume no | NFL lines 2020 to 2025 | None | $30 a season | Not checked |
| nflverse `games.csv` | One closing line | No | NFL spread, total and moneyline, already used | Weekly | Free | Already used here |
| [Kaggle NBA odds](https://www.kaggle.com/datasets/christophertreasure/nba-odds-data) | Not stated | No | 2008 to 2023, opening or closing not stated | None | Free | No licence stated |
| [Pinnacle's own API](https://github.com/pinnacleapi/pinnacleapi-documentation) | Pinnacle | Not checked | Not checked | Not checked | By application | Closed to the public since July 2025. It says it still helps academics and pregame handicapping projects |
| DraftKings, Caesars sites | Themselves | Yes | No | Live | Free | **No.** [DraftKings](https://sportsbook.draftkings.com/legal/us-terms-of-use) and [Caesars](https://www.caesars.com/sportsbook-and-casino/nv/support/terms-and-conditions-privacy/?state=nv) bar automated access |
| ESPN's feeds | DraftKings | NBA prices, NFL lines only | Opening and last | About 12 min cache | Free | **No.** See below |

FanDuel, BetMGM and Fanatics terms were not read. No sportsbook we checked offers an open API, so assume the same answer.

## ESPN

[Disney's terms](https://disneytermsofuse.com/english/) (section 2.B), which cover ESPN, bar reading its products with a script, scraping, building "any collection of data" and business use. The site has read ESPN's feeds since before this work, for schedules, scores and DraftKings lines. This package doesn't read ESPN, and shouldn't be extended to. Whether the site keeps doing so is the owner's decision.

## Build or buy

Buy the prices, build everything else. Reading six sportsbooks ourselves isn't permitted, would break often, and saves at most $119 a month. Our own database is what a subscription can't give: it stays when the plan ends.
