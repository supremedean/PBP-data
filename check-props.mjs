// Quick checks for the usage changes in props-model.js. Usage: node check-props.mjs
import assert from "node:assert/strict";
import "./props-model.js";
const M = globalThis.PropModel;
const day = 864e5, start = Date.parse("2026-10-01T00:00Z");
let id = 0;
const game = (i, away, home) => ({ id: String(++id), startUtc: new Date(start + i * 7 * day).toISOString(), away: { abbr: away }, home: { abbr: home } });

// 1. NFL: relief games no longer drag a starting quarterback down.
{
  const ix = new M.Index("nfl");
  const starts = [240, 210, 260, 230], relief = [0, 2, 0];
  let i = 0;
  for (const yards of [relief[0], starts[0], relief[1], starts[1], relief[2], starts[2], starts[3]]) {
    const isStart = yards > 10;
    const box = { CLE: { QB2: { PASSY: yards, ATT: isStart ? 30 : 1, CMP: isStart ? 20 : 1, PASSTD: 1 }, QB1: { PASSY: isStart ? 0 : 230, ATT: isStart ? 0 : 30, CMP: isStart ? 0 : 20, PASSTD: 1 }, RB: { RUSH: 15, RUSHY: 60 } }, PIT: { QBP: { PASSY: 200, ATT: 30, CMP: 20, PASSTD: 1 } } };
    ix.add(game(i++, "CLE", "PIT"), box, {});
  }
  const p = ix.project({ name: "QB2", team: "CLE", opp: "PIT", stat: "PASSY" });
  assert.ok(p.mean > 200 && p.mean < 270, `starter projection should sit near his starts, got ${p.mean.toFixed(1)}`);
  assert.equal(p.usage.partial.size, 3, "three relief games are left out");
  assert.equal(p.games, 4);
  const rush = ix.project({ name: "RB", team: "CLE", opp: "PIT", stat: "RUSHY" });
  assert.equal(rush.usage, null, "rushing has no usage filter yet");
  console.log("ok  NFL relief games left out:", p.mean.toFixed(1), "yards");
}

// 2. NFL: never leaves fewer than 3 games, and changes nothing for a steady starter.
{
  const ix = new M.Index("nfl");
  for (let i = 0; i < 5; i++) ix.add(game(i, "BUF", "MIA"), { BUF: { QB: { PASSY: 250, ATT: 32, CMP: 21, PASSTD: 2 } }, MIA: { Q: { PASSY: 200, ATT: 30, CMP: 20, PASSTD: 1 } } }, {});
  const p = ix.project({ name: "QB", team: "BUF", opp: "MIA", stat: "PASSY" });
  assert.equal(p.usage.partial.size, 0);
  assert.equal(p.games, 5);
  console.log("ok  steady starter unchanged:", p.mean.toFixed(1), "yards");
}

// 3. NBA: a player's numbers without an injured star feed his projection when that star is out.
{
  const ix = new M.Index("nba", {});
  const line = (min, pts) => ({ MIN: min, PTS: pts, REB: 3, AST: 2, "3PM": 1, STL: 1, BLK: 0 });
  for (let i = 0; i < 20; i++) {
    const starOut = i % 5 === 4;
    const lal = { Star: starOut ? { MIN: 0, PTS: 0 } : line(36, 30), Wing: starOut ? line(37, 21) : line(26, 9), Big: line(30, 14), Guard: line(28, 12), Bench: line(15, 6) };
    ix.add({ id: String(++id), startUtc: new Date(start + i * 2 * day).toISOString(), away: { abbr: "LAL" }, home: { abbr: "PHI" } }, { LAL: lal, PHI: { P: line(30, 15) } }, {});
  }
  const at = start + 41 * day;
  const plain = ix.project({ name: "Wing", team: "LAL", opp: "PHI", stat: "PTS", at, out: [] });
  const without = ix.project({ name: "Wing", team: "LAL", opp: "PHI", stat: "PTS", at, out: ["Star"] });
  assert.ok(without.mean > plain.mean + 3, `projection should rise without the star: ${plain.mean.toFixed(1)} -> ${without.mean.toFixed(1)}`);
  assert.ok(without.steps.some(s => s[0].startsWith("Without Star")), "the step is shown in How we got");
  const reb = ix.project({ name: "Wing", team: "LAL", opp: "PHI", stat: "REB", at, out: ["Star"] });
  assert.ok(reb.minutes > plain.minutes, "minutes rise for every stat; per-minute rate changes only for scoring stats");
  console.log("ok  NBA without the star:", plain.mean.toFixed(1), "->", without.mean.toFixed(1), "points");
}

// 4. Role-change guard.
{
  assert.equal(M.roleChange(.86, .37), true, "big gap against a priced line");
  assert.equal(M.roleChange(.55, .05), false, "small gap");
  assert.equal(M.roleChange(.95, null), true, "no price: very lopsided chance");
  assert.equal(M.roleChange(.62, null), false, "no price: ordinary lean");
  assert.equal(M.roleChange(null, null), false);
  console.log("ok  role-change guard");
}
console.log("All props checks passed.");
