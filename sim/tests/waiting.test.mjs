// "Hasn't moved yet": the price file's stale field, as the Board words it.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const P = createRequire(import.meta.url)("../../sim-page.js");
const name = k => ({ betmgm: "BetMGM", bovada: "Bovada", betrivers: "BetRivers" })[k] || k, plain = h => h.replace(/<[^>]*>/g, "").replace(/\s/g, " ");
const all = { a: { REB: [["betmgm", "over", "2026-12-31T05:20:11Z"]], PTS: [["bovada", "under", "2026-12-31T23:05:00Z"], ["betrivers", "over", "2026-12-31T05:20:11Z"]] } };

test("a book that hasn't moved: a tag and a plain sentence with the time in ET", () => {
  const one = P.staleOf(all, "a", "REB", name), two = P.staleOf(all, "a", "PTS", name);
  assert.equal(plain(P.staleTag(one)), "BetMGM hasn't moved");
  assert.equal(plain(P.staleNote(one)), "BetMGM hasn't moved yet in our feed (over side). First seen 12:20 AM ET.");
  assert.equal(plain(P.staleTag(two)), "2 books haven't moved");
  assert.equal(plain(P.staleNote(two)), "Bovada hasn't moved yet in our feed (under side). First seen 6:05 PM ET. Bovada reportedly doesn't take New York bets. BetRivers hasn't moved yet in our feed (over side). First seen 12:20 AM ET.");
  assert.doesNotMatch(P.staleNote(two) + P.staleTag(two), /wrong|mistake|pick|edge/i);
});
test("a missing or broken field shows nothing", () => {
  for (const [field, id, stat] of [[undefined, "a", "REB"], [{}, "a", "REB"], [all, "b", "REB"], [all, "a", "AST"], [{ a: { REB: [["betmgm", "both", "2026-12-31T05:20:11Z"], ["betmgm", "over", null], null] } }, "a", "REB"]]) {
    const list = P.staleOf(field, id, stat, name);
    assert.deepEqual(list, []); assert.equal(P.staleTag(list), ""); assert.equal(P.staleNote(list), "");
  }
});
