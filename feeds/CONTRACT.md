# Shared odds contract, `quote/1` (draft)

For both simulators. Code and checks: `contract.py`. Made-up examples: `tests/fixtures.json`. Nothing reads this yet.

A record is **one book's one market for one subject, as read at one moment**. It holds only what the book offered. Model outputs stay in the
simulators' own files and join on `(sport, event.id, subject.id, market, period, outcomes[].line)`.

| Field | Meaning |
|---|---|
| `schema`, `sport` | `quote/1`; `nfl` or `nba` |
| `event` | `id` (ESPN event id, the key both sports share), `ids` (other sources' ids, such as `odds_api`, `nflverse`), `home`, `away` (ESPN short names), `start_utc` |
| `subject` | `type` (`player`, `team`, `game`), `id` (ESPN athlete or team id), `ids` (such as `gsis` for the NFL), `name`, `team`, `match` (`id`, `name+team`, `unmatched`) |
| `market`, `name`, `raw_key`, `alternate` | Our key (`PASSY`, `PTS`, `SPREAD`), the DraftKings-style display name, the source's own key or label untouched, and whether it is an alternate line |
| `period` | `game` (with overtime), `1H`, `2H`, `1Q` to `4Q`. Play-by-play quarter labels stay as they are elsewhere |
| `settlement` | `includes_overtime`, `push`, `void` (when a player bet is refunded, else null). This is how the site grades it, not the book's full rules |
| `book` | `draftkings`, `fanduel`, ... |
| `outcomes` | `[{side, line, price}]`. Sides: `over`/`under`, `home`/`away`, `yes`/`no`. `line` in the market's own unit (yards, points, catches), null when the market has none. A home spread of -3.5 means home gives 3.5 |
| `source` | `espn`, `the-odds-api`, `nflverse` |
| `source_updated_utc`, `retrieved_utc` | When the source says it changed (null if it doesn't say) and when we read it |
| `snapshot` | Id of the read this came from. A game file records the one it used |
| `flags` | `after_start`, `stale`, `one_sided`, `sides_inferred`, `unmatched`, `closing_unproven`, `synthetic` |

Rules:
- Missing is `null` or no record. Never 0, never an assumed -110 or even chance.
- A line without prices is a line. A price has a valid American number. A model number is neither and is never stored here.
- `fair()` gives the book's chance with its cut removed only for two priced, complementary sides of one record at one line.
- `usable(record, as_of)` is the gate for a pregame run: read by then, before the start, matched, and no older than 6 hours (90 minutes inside the last 2 hours).
- A name match must be unique within the two teams, or the record is `unmatched`.
- Records from `the-odds-api` are not written to any file the public can download until Dean settles the terms question.

## Moving the simulators over

1. Add readers that turn what we already save (`data/props.json`, `data/schedule.js`, `data/sim/lines`) into records. No new requests, nothing published.
2. Parity test: for every saved game, the NFL and NBA readers get the same lines and prices from records as they do today.
3. Each simulator switches its own reader (`book_lines` in `sim/export`, `board` and `book_line` in `nba`, `parse_odds` in `picks`). No projection math changes.
4. Add the prop price fetch (PR 82) as one more source behind the same shape, with one credit budget shared by everything that uses the key.
