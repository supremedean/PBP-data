// The price a book would give a same game parlay, asked from PropLine at that moment. The key stays here on Cloudflare, so the page never has it,
// and a passcode keeps others from spending it. PropLine sells this on its paid plans only; on the free one it answers without prices.
// Ask: POST /sgp {league, home, away, kickoff, legs: [{stat, side, line, player}]}. stat is the site's own name ("PTS", "RECY", "SPREAD"...),
// side is "over", "under" or, for SPREAD and ML, the team's name. A game line has no player. The answer is FanDuel's.
const API = "https://api.prop-line.com/v1", BOOK = "fanduel", DAILY = 1000, TRIES = 10, HOUR = 3600000, NEAR = 18 * HOUR;
const SPORTS = { nfl: "football_nfl", nba: "basketball_nba" };
const GAME = { ML: "h2h", SPREAD: "spreads", TOTAL: "totals" };
const PLAYER = {
  nfl: { PASSY: "player_pass_yds", PASSTD: "player_pass_tds", INT: "player_pass_interceptions", CMP: "player_pass_completions", ATT: "player_pass_attempts",
    RUSHY: "player_rush_yds", RUSH: "player_rush_attempts", RECY: "player_reception_yds", REC: "player_receptions", RUSHRECY: "player_rush_reception_yds" },
  nba: { PTS: "player_points", REB: "player_rebounds", AST: "player_assists", "3PM": "player_threes", STL: "player_steals", BLK: "player_blocks",
    "P+R": "player_points_rebounds", "P+A": "player_points_assists", "R+A": "player_rebounds_assists", PRA: "player_points_rebounds_assists", "S+B": "player_blocks_steals" },
};

const fail = (status, message) => Object.assign(Error(message), { status });
const plain = s => String(s ?? "").normalize("NFD").toLowerCase().replace(/\b(jr|sr|ii|iii|iv|v)\b\.?/g, "").replace(/[^a-z0-9]/g, "");
const other = m => m === "h2h" ? m : m.startsWith("player_") ? `${m}_alternate` : `alternate_${m}`;    // where a book's other lines sit
const team = s => plain(s).replace(/^losangelesclippers$/, "laclippers");    // the site and PropLine write this one differently, so both go through here

function read(body) {
  const { league, home, away, legs } = body, kickoff = Date.parse(body.kickoff);
  if (!Object.hasOwn(SPORTS, league) || !team(home) || !team(away) || Number.isNaN(kickoff)) throw fail(400, "Say which game.");
  if (!Array.isArray(legs) || legs.length < 2 || legs.length > 10) throw fail(400, "A same game parlay has 2 to 10 picks.");
  return { league, home: team(home), away: team(away), kickoff, legs: legs.map(l => {
    const game = Object.hasOwn(GAME, l?.stat), market = game ? GAME[l.stat] : Object.hasOwn(PLAYER[league], l?.stat) ? PLAYER[league][l.stat] : null;
    const side = String(l?.side ?? ""), line = l?.stat === "ML" ? null : l?.line;
    if (!market || !side || (line !== null && !Number.isFinite(line)) || (!game && !plain(l.player))) throw fail(400, "One of those picks can't be priced.");
    return { market, side: team(side), line, player: game ? "" : plain(l.player), label: `${game ? "" : l.player + " "}${side} ${line ?? ""} ${l.stat}`.trim() };
  }) };
}

// The pick as PropLine names it, from the book's own full game prices.
function named(event, leg) {
  for (const book of event.bookmakers ?? []) {
    if (book.key !== BOOK) continue;
    for (const m of book.markets ?? []) {
      if (m.period || (m.key !== leg.market && m.key !== other(leg.market))) continue;
      for (const o of m.outcomes ?? []) {
        if (team(o.name) === leg.side && (o.point ?? null) === leg.line && (!leg.player || plain(o.description) === leg.player))
          return { market: m.key, name: o.name, description: o.description ?? "", ...(o.point == null ? {} : { point: o.point }) };
      }
    }
  }
  throw fail(422, `FanDuel doesn't list ${leg.label} right now.`);
}

export async function price({ fetch, key }, body) {
  if (!key) throw fail(503, "Parlay prices aren't set up.");
  const want = read(body);
  const ask = async (path, init) => {
    const res = await fetch(`${API}${path}`, { ...init, headers: { "X-API-Key": key, "content-type": "application/json" }, signal: AbortSignal.timeout(15000) });
    if (!res.ok) { await res.body?.cancel(); throw fail(502, res.status === 422 ? "FanDuel won't price those picks together." : `The price service answered ${res.status}.`); }
    return res.json();
  };
  const sport = `/sports/${SPORTS[want.league]}/events`;
  const event = (await ask(sport)).find(e => team(e.home_team) === want.home && team(e.away_team) === want.away && Math.abs(Date.parse(e.commence_time) - want.kickoff) < NEAR);
  if (!event) throw fail(404, "That game has no prices.");
  const markets = [...new Set(want.legs.flatMap(l => [l.market, other(l.market)]))];
  const odds = await ask(`${sport}/${encodeURIComponent(event.id)}/odds?bookmakers=${BOOK}&markets=${markets.join(",")}`);
  const legs = want.legs.map(l => named(odds, l));
  const got = await ask(`${sport}/${encodeURIComponent(event.id)}/sgp`, { method: "POST", body: JSON.stringify({ bookmaker: BOOK, legs }) });
  if (!got.quoted || !Number.isFinite(got.sgp_price)) throw fail(422, "FanDuel won't price those picks together.");
  return { book: BOOK, price: got.sgp_price, apart: got.independent_price ?? null, factor: got.correlation_factor ?? null, at: got.priced_at ?? null };
}

// Who may ask, and how often. store: get and put, as a Durable Object's storage has them. Ten wrong codes lock it for an hour.
export async function guard(store, code, given, now) {
  if (!code) throw fail(503, "Parlay prices aren't set up.");
  const wrong = await store.get("sgpWrong") ?? { n: 0, at: 0 };
  if (wrong.n >= TRIES && now - wrong.at < HOUR) throw fail(429, "Too many wrong codes. Try again in an hour.");
  if (given !== code) {
    await store.put("sgpWrong", { n: now - wrong.at < HOUR ? wrong.n + 1 : 1, at: now });
    throw fail(401, "That code isn't right.");
  }
  const day = new Date(now).toISOString().slice(0, 10), used = await store.get("sgpUsed");
  const n = used?.day === day ? used.n : 0;
  if (n >= DAILY) throw fail(429, "Today's parlay prices are used up.");
  await store.put("sgpUsed", { day, n: n + 1 });
}
