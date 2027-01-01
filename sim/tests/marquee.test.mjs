// NFL and College Football Playoff games lead the live games on the Scores page, whatever the heat.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const window = {};
vm.runInNewContext(readFileSync(new URL("../../marquee.js", import.meta.url), "utf8"), { window });

test("marked games come first", () => {
  const box = { innerHTML: "" }, row = (id, lg, first) => ({ lg, first, league: lg.toUpperCase(), status: "Live", g: { id, away: { name: id, abbr: id, score: 0 }, home: { name: "Home", abbr: "H", score: 0 } } });
  window.Marquee.draw(box, [row("Hockey", "nhl"), row("Football", "nfl", true), row("Hoops", "nba")], () => {}, () => "");
  assert.ok(box.innerHTML.indexOf("Football") < box.innerHTML.indexOf("Hockey"));
  assert.match(box.innerHTML, /NFL and playoff games first/);
});
