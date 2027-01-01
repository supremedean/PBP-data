// One missing brace silently drops or narrows every rule after it, so each stylesheet's braces have to close.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import test from "node:test";

const root = new URL("../../", import.meta.url);

test("every stylesheet closes its braces", () => {
  for (const name of readdirSync(root).filter(f => f.endsWith(".css"))) {
    let depth = 0;
    const css = readFileSync(new URL(name, root), "utf8").replace(/\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, "");
    for (const c of css) {
      depth += c === "{" ? 1 : c === "}" ? -1 : 0;
      assert.ok(depth >= 0, `${name} has a } too many`);
    }
    assert.equal(depth, 0, `${name} is missing a }`);
  }
});
