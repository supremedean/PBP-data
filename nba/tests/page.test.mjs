// The Simulator tab on NBA files: every chart and link, on made-up games.
// Run: python -m nba.sample && node --test nba/tests/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const P = createRequire(import.meta.url)("../../sim-page.js"), dir = new URL("../cache/sample/", import.meta.url), read = p => JSON.parse(readFileSync(new URL(p, dir), "utf8"));
const index = read("index.json"), games = index.games.map(g => read(g.file)), near = (a, b, d = 1e-3) => assert.ok(Math.abs(a - b) <= d, `${a} is not ${b}`);

test("chances on the page match the exporter's", () => {
  let lines = 0;
  for (const d of games) for (const x of [d.margin, d.total, ...d.players.flatMap(p => Object.values(p.stats))])
    for (const [line, over, push] of [...(x.line ? [[x.line.value, x.line.over, x.line.push]] : []), ...(x.alts || [])]) { const c = P.split(x, line); near(c.over, over); near(c.push, push); lines++; }
  assert.ok(lines > 100);
});

test("the score map covers every sim and names its lowest band", () => {
  for (const d of games) {
    const c = P.heatmap(360, d.joint, "AAA", "BBB", d.meta.sims, [d.score.home.q[2], d.score.away.q[2]]);
    assert.ok(!/NaN|undefined/.test(c.svg) && c.svg.includes("under 85") && c.svg.includes("150+"));
  }
});

test("NBA links keep the league", () => {
  assert.deepEqual(P.readHash("#sim/nba"), { league: "nba", top: "games", game: null, player: null });
  assert.deepEqual(P.readHash("#sim/nba/record"), { league: "nba", top: "record" });
  assert.equal(P.readHash("#sim/nba-900/box").league, "nba");
  assert.deepEqual(P.readHash("#sim/nba-900/player/102/P+R"), { league: "nba", top: "games", game: "nba-900", tab: "box", player: "102", stat: "P+R" });
  assert.equal(P.readHash("#sim/2026_17_BUF_NE").league, "nfl");
});

test("every explained step has a label", () => {
  for (const d of games) for (const moves of [d.factors.margin, d.factors.total, ...Object.values(d.factors.players).flatMap(p => Object.values(p))]) assert.ok(moves.length <= d.factors.labels.length && moves.length >= 4);
});

test("replays rebuild to the stored score, clock and box", () => {
  for (const g of index.games) {
    const r = read(g.replay), name = n => r.names[n][0];
    for (const s of r.sims) {
      const plays = P.hoopPlays(s, r.codes, r.kinds), last = plays.at(-1), box = P.hoopBox(plays);
      assert.deepEqual(last.score, [s.home, s.away]);
      assert.equal([...box.values()].reduce((a, b) => a + b.PTS, 0), s.home + s.away);
      assert.deepEqual(P.stretches(plays).at(-1).score, [s.home, s.away]);
      assert.ok(plays.every((p, i) => p.end >= 0 && p.end <= p.clock && (!i || p.quarter > plays[i - 1].quarter || p.end <= plays[i - 1].end)));
      for (const p of plays) assert.ok(!/undefined|NaN/.test(P.hoopText(p, name)));
    }
    const plays = P.hoopPlays(r.sims[0], r.codes, r.kinds);
    for (let i = 0; i < plays.length; i += 7) assert.ok(!/NaN|undefined/.test(P.court(340, plays, i, [g.home, g.away], 500)));
  }
});

test("the game page shows edges with a warning that they have lost money", () => {
  const d = games[0], odds = { spread: -3, total: 220, homeSpread: -110, awaySpread: -110, over: -110, under: -110, homeWin: -150, awayWin: 130 }, tested = JSON.parse(readFileSync(new URL("../../data/sim-nba/edges.json", import.meta.url), "utf8"));
  const said = P.oddsHtml(d, odds, { book: "DraftKings" }, tested);
  assert.match(said, /<th scope="col">Bet at/); assert.match(said, /Warning: bets like these have lost money\.<\/b> We tested them on 2,205 games from 2023-24 to 2026-27.*−5\.0¢ on spreads, −2\.9¢ on totals and −11\.9¢ on picking winners.*not a pick/s);
  assert.doesNotMatch(P.oddsHtml(d, odds, {}, null), /Warning/);
});

test("first basket and double-double prices show what they assume", () => {
  const [named, likely] = games.map(P.firstsHtml);
  assert.match(named, /Both starting lineups are in/); assert.match(named, /DraftKings had no prices on first baskets or double-doubles/);
  assert.match(likely, /Starters aren't confirmed yet/); assert.match(likely, /book \+450/); assert.match(likely, /These aren't picks/);
  for (const h of [named, likely]) { assert.match(h, /refunds a bet on a player who doesn't start/); assert.doesNotMatch(h, /NaN|undefined|null|%<\/b>/); }
  const p = games[0].players.find(p => p.first_basket);
  assert.ok(named.includes(`<b>${P.odds(P.betAt(p.first_basket.p, 1 - p.first_basket.p))}</b>`));
  assert.equal(P.firstsHtml({ ...games[0], players: games[0].players.map(({ first_basket, double_double, ...p }) => p) }), "");
});
