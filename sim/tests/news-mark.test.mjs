import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { newsOf, gameNews } = createRequire(import.meta.url)("../../sim-page.js");
const players = [{ id: "1", team: "home", name: "Aaron Gordon" }, { id: "2", team: "home", name: "Jamal Murray", status: "Questionable", waiting: ["own"] }];
const meta = { home: { name: "Denver" }, away: { name: "Utah" }, waiting: { home: { report: false, players: [{ id: "2", name: "Jamal Murray" }] }, away: { report: true, players: [] } } };

test("a projection says whether it is settled or what it waits on", () => {
  const d = { meta, players };
  assert.equal(newsOf(d, players[1]).words, "Waiting on news: Jamal Murray is questionable.");
  assert.equal(newsOf(d, { ...players[0], waiting: ["teammate"] }).words, "Waiting on news: Jamal Murray is questionable.");
  assert.equal(newsOf(d, { ...players[0], team: "away", waiting: ["report"] }).words, "Waiting on news: Utah hasn't filed its injury report yet.");
  assert.equal(newsOf(d, players[0]).waiting, false);
  assert.match(gameNews(d), /Utah hasn&#39;t filed.*Denver: Jamal Murray is questionable/);
});

test("a file from before the mark says nothing", () => {
  const d = { meta: { home: meta.home, away: meta.away }, players };
  assert.equal(newsOf(d, players[0]), null);
  assert.equal(gameNews(d), "");
});
