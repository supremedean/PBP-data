// The parlay price relay against a made-up PropLine. Run: node --test phone/tests/sgp.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { guard, price } from "../sender/sgp.js";

const ask = { league: "nba", home: "LA Clippers", away: "Boston Celtics", kickoff: "2027-01-02T00:00:00Z",
  legs: [{ stat: "PTS", side: "over", line: 24.5, player: "Jaren Jackson" }, { stat: "SPREAD", side: "Boston Celtics", line: -3.5 }] };
const event = { id: 7, home_team: "Los Angeles Clippers", away_team: "Boston Celtics", commence_time: "2027-01-02T00:10:00Z" };
const odds = { bookmakers: [{ key: "fanduel", markets: [
  { key: "player_points", outcomes: [{ name: "Over", description: "Jaren Jackson Jr.", point: 24.5 }] },
  { key: "spreads", outcomes: [{ name: "Boston Celtics", point: -3.5 }] }] }] };

function service(quote = { quoted: true, sgp_price: 264, independent_price: 250, correlation_factor: 1.04, priced_at: "x" }) {
  const sent = [];
  const fetch = async (url, init) => {
    sent.push({ url, init });
    const data = url.endsWith("/events") ? [event] : url.includes("/odds?") ? odds : quote;
    return { ok: true, json: async () => data };
  };
  return { fetch, key: "k", sent };
}

test("the picks go to the book under PropLine's names and only the price comes back", async () => {
  const s = service();
  assert.deepEqual(await price(s, ask), { book: "fanduel", price: 264, apart: 250, factor: 1.04, at: "x" });
  assert.deepEqual(JSON.parse(s.sent[2].init.body), { bookmaker: "fanduel", legs: [
    { market: "player_points", name: "Over", description: "Jaren Jackson Jr.", point: 24.5 }, { market: "spreads", name: "Boston Celtics", description: "", point: -3.5 }] });
  assert.ok(s.sent.every(x => x.url.startsWith("https://api.prop-line.com/v1/sports/basketball_nba/events") && !x.url.includes("k=") && x.init.headers["X-API-Key"] === "k"));
});

test("a pick the book doesn't list, a parlay it won't price and a bad ask say so", async () => {
  await assert.rejects(price(service(), { ...ask, legs: [ask.legs[0], { ...ask.legs[1], line: -9.5 }] }), { status: 422 });
  await assert.rejects(price(service({ quoted: false }), ask), { status: 422 });
  await assert.rejects(price(service(), { ...ask, legs: [ask.legs[0]] }), { status: 400 });
  await assert.rejects(price(service(), { ...ask, league: "toString" }), { status: 400 });
  await assert.rejects(price(service(), { ...ask, home: "Miami Heat" }), { status: 404 });
});

test("the Clippers match however they're written, and no key means not set up", async () => {
  const s = service(), odds2 = structuredClone(odds);
  odds2.bookmakers[0].markets[1].outcomes[0].name = "Los Angeles Clippers";
  const fetch = async (url, init) => url.includes("/odds?") ? { ok: true, json: async () => odds2 } : s.fetch(url, init);
  await price({ fetch, key: "k" }, { ...ask, legs: [ask.legs[0], { ...ask.legs[1], side: "LA Clippers" }] });
  await assert.rejects(price({ ...service(), key: undefined }, ask), { status: 503 });
});

test("only the code gets in, ten wrong ones lock it, and a day has a limit", async () => {
  const kept = new Map(), store = { get: async k => kept.get(k), put: async (k, v) => kept.set(k, v) }, now = Date.parse("2027-01-01T12:00:00Z");
  await assert.rejects(guard(store, "", "", now), { status: 503 });
  await guard(store, "right", "right", now);
  for (let i = 0; i < 10; i++) await assert.rejects(guard(store, "right", "no", now), { status: 401 });
  await assert.rejects(guard(store, "right", "right", now), { status: 429 });
  await guard(store, "right", "right", now + 3600001);
  kept.set("sgpUsed", { day: "2027-01-01", n: 1000 });
  await assert.rejects(guard(store, "right", "right", now + 3600001), { status: 429 });
  await guard(store, "right", "right", now + 86400000);
});
