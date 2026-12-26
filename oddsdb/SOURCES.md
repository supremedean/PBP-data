# Where prices may come from

Read on 2026-12-26. Our reading of the terms, not legal advice. Prices and terms change, so check again before relying on them.

The goal is $0 a month. PropLine is the first to test. The Odds API is an optional fallback.

| Source | Books | Player props, alternates | History | Updates | Cost | May we store and show? |
|---|---|---|---|---|---|---|
| [PropLine](https://prop-line.com/) | DraftKings, FanDuel, Fanatics, BetMGM, BetRivers, Hard Rock, Bovada, Pinnacle, theScore (Ontario). Caesars, bet365 and Circa from $39 | Yes, both | Full history not on the free plan | 15 s to 2 min old in the first real answer. Launched April 2026, no uptime promise | Free 1,000 requests and 5 GB a day. One request covers a league | [Yes, with limits](https://prop-line.com/terms): store for good, also after cancelling, and show single prices on a site. No bulk redistribution or dataset. It says it holds no league licences |
| [The Odds API](https://the-odds-api.com/) | All six we want. Caesars and Fanatics on paid plans only. Pinnacle comes from its public site and may lag | Yes, both | Game lines from June 2020, props from May 2023, every 5 minutes | [60 s](https://the-odds-api.com/sports-odds-data/update-intervals.html) | Free 500 credits, $30 for 20,000, $59 for 100,000, $119 for 5 million a month. History costs 10 times as much | [Yes](https://the-odds-api.com/terms-and-conditions.html): storing for good and showing on a commercial site are allowed. Not as a feed or files |
| [SportsGameOdds](https://sportsgameodds.com/pricing) | 9 free, 77 at $99 to $149 | Yes, both | From $299 to $499 | 10 min free, 3 min | Free 2,500 objects a month | [No archive](https://sportsgameodds.com/terms): all data must be deleted within 30 days of leaving |
| [OddsPapi](https://oddspapi.io/blog/odds-api-pricing-2026-comparison/) | 300+ claimed | Not on the free plan | From January 2026 | Not stated | Free 250 requests, then a quote | [Silent](https://oddspapi.io/legal/terms) on storing and showing. Ask first |
| [TheRundown](https://therundown.io/blog/best-sports-odds-apis-2026) | DraftKings, FanDuel, BetMGM free | Paid only | None free, 30 days at $249 | 5 min free, 60 s | Free, $69, $249, $599 | [Free plan: 24 hours only, internal use only](https://therundown.io/terms-and-privacy) |
| [ParlayAPI](https://sportsapis.dev/apis/parlayapi) (third-party review) | About 30, with BetMGM and Caesars | Props yes, alternates not stated | 48 hours free | Not stated | Free 1,000 credits a month, 3 for a props call | Personal or internal use only. Ask first |
| [SportsDataIO](https://sportsdata.io/historical-odds) | Not named | Yes, props from 2020 | Lines from 2019 | Real time | Sales quote | By contract |
| [BigDataBall](https://www.bigdataball.com/datasets/nfl-data/) | Not stated | Not mentioned, so assume no | NFL lines 2020 to 2025 | None | $30 a season | Not checked |
| nflverse `games.csv` | One closing line | No | NFL spread, total and moneyline, already used | Weekly | Free | Already used here |
| [Kaggle NBA odds](https://www.kaggle.com/datasets/christophertreasure/nba-odds-data) | Not stated | No | 2008 to 2023, opening or closing not stated | None | Free | No licence stated |
| [Pinnacle's own API](https://github.com/pinnacleapi/pinnacleapi-documentation) | Pinnacle | Not checked | Not checked | Not checked | By application | Closed to the public since July 2025. It says it still helps academics and pregame handicapping projects |
| The sportsbooks' own sites | Themselves | Yes | No | Live | Free | **No.** They bar automated access. See below |
| Kalshi's API | Its own exchange | Not checked | Not checked | Not checked | Not checked | **No.** Section 3.1 of its developer agreement bars storing its data except for your own trading |
| ESPN's feeds | DraftKings | NBA prices, NFL lines only | Opening and last | About 12 min cache | Free | **No.** See below |

## Sportsbook sites

All bar automated collection, so none is read:

- [DraftKings](https://sportsbook.draftkings.com/legal/us-terms-of-use).
- [Caesars](https://www.caesars.com/sportsbook-and-casino/nv/support/terms-and-conditions-privacy/?state=nv).
- [FanDuel](https://fanduel.com/terms), section 6.
- BetMGM, section 4.3 of its Nevada terms.
- Fanatics, from a third party's quote of its Pennsylvania terms. We haven't read the terms themselves.

No sportsbook we checked offers an open API.

## ESPN

[Disney's terms](https://disneytermsofuse.com/english/) (section 2.B), which cover ESPN, bar reading its products with a script, scraping, building "any collection of data" and business use. The site has read ESPN's feeds since before this work, for schedules, scores and DraftKings lines. This package doesn't read ESPN, and shouldn't be extended to. Whether the site keeps doing so is the owner's decision.

## Build and collect

Collect through a source that allows it, and build everything else. Reading the sportsbooks ourselves isn't permitted and would break often. Our own database stays when a source goes away. Start with PropLine's free plan. Keep The Odds API as the fallback.
