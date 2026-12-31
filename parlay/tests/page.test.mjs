// The page's own rules for linking two legs. Run with: node --test parlay/tests/page.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
const M = createRequire(import.meta.url)("../../parlay-model.js"), model = JSON.parse(fs.readFileSync("data/parlay/model.json", "utf8"));
const leg = (name, team, stat, side = "over", role = "", game = "g1") => ({ game, team, name, stat, side, role });

test("teammates use the same-team link, and an under flips its sign", () => {
  const qb = leg("A", "KC", "PASSY", "over", "QB"), wr = leg("B", "KC", "RECY", "over", "WR1");
  const up = M.link(model, qb, wr), down = M.link(model, qb, { ...wr, side: "under" });
  assert.ok(up.rho > .25 && up.games > 1000 && up.why === "teammates");
  assert.equal(down.rho, -up.rho);
});
test("legs in different games are unrelated", () => assert.equal(M.link(model, leg("A", "KC", "PASSY", "over", "QB"), leg("B", "DEN", "PASSY", "over", "QB", "g2")).rho, 0));
test("opponents use the other table", () => assert.equal(M.link(model, leg("A", "KC", "PASSY", "over", "QB"), leg("B", "DEN", "PASSY", "over", "QB")).why, "opponents"));
test("two players given one role are treated as neighbours, not as one player", () => {
  const k = M.link(model, leg("A", "KC", "RECY", "over", "WR3"), leg("B", "KC", "RECY", "over", "WR3"));
  assert.ok(Math.abs(k.rho) < .5 && k.games > 0);
});
test("one player's two stats are strongly linked", () => assert.ok(M.link(model, leg("A", "KC", "RECY", "over", "WR1"), leg("A", "KC", "REC", "over", "WR1")).rho > .6));
test("an unknown player gets a guessed role", () => assert.deepEqual(M.role(model, leg("Nobody Atall", "KC", "RECY")), { role: "WR3", guessed: true }));
test("chance at a line comes from the counts", () => { assert.equal(M.chance({ from: 0, n: [1, 1, 1, 1] }, 1.5, "over"), .5); assert.equal(M.chance({ from: 0, n: [1, 1, 1, 1] }, 1, "under"), .25); });
test("six even unrelated legs hit one time in 64", () => assert.ok(Math.abs(M.hits(Array(6).fill(.5), M.matrix(model, [1, 2, 3, 4, 5, 6].map(i => leg("P" + i, "KC", "RECY", "over", "WR1", "g" + i))))[6] - 1 / 64) < .002));
