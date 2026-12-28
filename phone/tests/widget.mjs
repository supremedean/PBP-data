// Draws phone/widget.js in a browser, with a small stand-in for the parts of Scriptable it uses, by hand:
//   node phone/tests/widget.mjs <answer of the sender's /widget as a JSON file> <folder for the picture>
// The real app lays text out a little differently, so this checks the script and gives an idea of the look, no more.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright"), [file, out] = process.argv.slice(2), full = JSON.parse(await readFile(file, "utf8")), code = await readFile(new URL("../widget.js", import.meta.url), "utf8");
const SIZES = { small: [170, 170], medium: [364, 170], large: [364, 382], accessoryRectangular: [172, 76] };
const browser = await chromium.launch(), page = await browser.newPage({ viewport: { width: 800, height: 660 }, deviceScaleFactor: 2, timezoneId: "America/New_York" }), errors = [];
page.on("pageerror", e => errors.push(e.message)); await page.setContent(`<body style="margin:0;padding:24px;display:flex;flex-wrap:wrap;gap:24px;align-items:flex-start;background:linear-gradient(#8fb3c4,#d9c7b0);font-family:-apple-system,Inter,Helvetica,Arial,sans-serif">`);
for (const [size, data] of [["small", full], ["medium", full], ["large", full], ["accessoryRectangular", full], ["medium", { plays: [], live: 0 }], ["small", null]]) await page.evaluate(async ([code, size, [w, h], data]) => {
  const box = document.createElement("div"), font = (n, b) => ({ n, b });
  class Stack {
    constructor(el, across) { this.el = el; Object.assign(el.style, { display: "flex", flexDirection: across ? "row" : "column", minWidth: 0 }); }
    addText(t) { if (typeof t !== "string") throw Error("addText needs text"); const e = this.el.appendChild(document.createElement("div")); e.textContent = t; e.style.cssText = "overflow:hidden;display:-webkit-box;-webkit-box-orient:vertical;line-height:1.22;min-width:0"; return { set font(f) { e.style.fontSize = f.n + "px"; e.style.fontWeight = f.b; }, set textColor(c) { e.style.color = c; }, set lineLimit(n) { e.style.webkitLineClamp = n; }, set minimumScaleFactor(_) {} }; }
    addSpacer(n) { const e = this.el.appendChild(document.createElement("div")); e.style.flex = n == null ? "1 1 0" : `0 0 ${n}px`; }
    addStack() { return new Stack(this.el.appendChild(document.createElement("div")), true); }
    layoutVertically() { this.el.style.flexDirection = "column"; } centerAlignContent() { this.el.style.alignItems = "center"; }
  }
  class ListWidget extends Stack { constructor() { super(box, false); } setPadding(...p) { box.style.padding = p.map(x => x + "px").join(" "); } set backgroundColor(c) { box.style.background = c; } }
  Object.assign(box.style, { width: w + "px", height: h + "px", boxSizing: "border-box", borderRadius: size.startsWith("acc") ? "8px" : "22px", overflow: "hidden", ...(size.startsWith("acc") && { background: "#0005", padding: "6px" }) });
  class Color { constructor(c) { return Object(c); } static dynamic(a) { return a; } static white() { return "#fff"; } }
  const Font = { systemFont: n => font(n, 400), boldSystemFont: n => font(n, 700), semiboldSystemFont: n => font(n, 600) };
  class Request { constructor() { this.response = { statusCode: 200 }; } async loadJSON() { if (!data) throw Error("offline"); return data; } }
  const FileManager = { local: () => ({ cacheDirectory: () => "", joinPath: (a, b) => b, writeString() {}, readString() { throw Error("none"); } }) };
  class DateFormatter { string(d) { return d.toLocaleString("en-US", this.dateFormat[0] === "E" ? { weekday: "short", hour: "numeric", minute: "2-digit" } : { hour: "numeric", minute: "2-digit" }); } }
  let done = null; const Script = { setWidget: x => { done = x; }, complete() {} };
  await new (Object.getPrototypeOf(async function () {}).constructor)("Color", "Font", "Request", "FileManager", "DateFormatter", "ListWidget", "Script", "config", code)(Color, Font, Request, FileManager, DateFormatter, ListWidget, Script, { widgetFamily: size, runsInWidget: true });
  if (!done) throw Error("no widget was set"); document.body.append(box);
  if (box.scrollHeight > h + 1) throw Error(`${size} is ${box.scrollHeight - h} too tall`);
}, [code, size, SIZES[size], data]);
if (out) await page.screenshot({ path: out + "/widget.png" }); await browser.close(); assert.deepEqual(errors, []); console.log("the widget draws at every size");
