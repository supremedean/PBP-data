# Phone version and alerts

`phone.html` puts the site on a phone's home screen and turns on alerts that arrive when it is closed. **It is a test for Dean's phone.** No page links to it, and connecting a phone takes a setup code.

| Part | What it does |
|---|---|
| `phone.html`, `phone/phone.js`, `phone/phone.css`, `phone.webmanifest` | Instructions, connecting, the switches, the test button and the counts |
| `sw.js` | Shows an alert, opens the right page when it is tapped and counts the tap. It keeps no copies of the site |
| `phone/news.py` | Compares each new simulation with the one it replaces and notes injuries that matter in `data/alerts/` |
| `phone/sender/`, `wrangler.jsonc` | The sender, on Cloudflare's free plan. `core.js` decides what to send, `push.js` encrypts and signs it |

## Alerts

- **Injuries.** A main player (half the snaps, 24 minutes, 40 yards or 150 passing yards) newly out or back in, or a smaller role whose change moved a teammate's projection by 15% or more. At most one for each team and simulation. They can only be as quick as the simulations.
- **Top 10.** The day's saved list, once per league: after 8 am Eastern when it is fresh and full, or two hours before the first game. It carries the "aren't proven" wording.
- **Big plays.** The rules in `alerts.js`, read from ESPN every 30 seconds while games are on.
- Limits: 10, 20 or 40 a day, with the last 5 kept for injuries and the top 10, plus quiet hours. On December 20, 2026 the rules found 159 big plays in 12 NFL games, so a busy Sunday passes any limit.
- Each alert is written down before it is sent, so it is never sent twice, not even after a crash.

## Private things

The sender makes its own push keys and keeps them, the phones' push addresses and the counts in its own storage at Cloudflare. None of that is ever in this repo, and neither is the sender's address, because it carries the account's name. The phone keeps it. The setup code is a secret in Cloudflare. After ten wrong codes nobody can connect for an hour.

## Setting it up

1. Make a free account at Cloudflare and stay on the free plan.
2. Workers & Pages, Create, import a Git repository, and pick this one. Keep the name `pbp-alerts` and the suggested settings, then deploy.
3. In the Worker's Settings, under Variables and Secrets, add a **Secret** named `SETUP_CODE` with a long code of your own.
4. In Settings, Build, set the watch paths to include `phone/*`, `alerts.js` and `wrangler.jsonc`, so data updates don't start builds.
5. On the phone, open `phone.html`, follow it, and type the Worker's address and the setup code.

To stop all alerts, disconnect on the phone page or delete the Worker.

## Parlay prices

The same Worker answers `POST /sgp` with FanDuel's own price for a same game parlay (`sender/sgp.js`), for the Bet desk. It needs two more **Secrets** in Cloudflare: `PROPLINE_API_KEY`, and `SGP_CODE`, a long passcode of your own that the page asks for once. Without them it answers that it isn't set up. It gives at most 1,000 prices a day, and PropLine's paid plan is needed for prices.

## Tests

`python -m pytest -q phone/tests` and `node --test phone/tests/sender.test.mjs phone/tests/sgp.test.mjs`. `phone/tests/phone.mjs` runs page, sender and service worker together by hand.
