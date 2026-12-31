// "Model leans" on an NFL or NBA game page: the saved spread, total, moneyline and top props, marked Won or Lost once the game's
// report is in. It reads the saved picks (data/picks) and reports (data/sim*/reports) and works out nothing new before the game.
(function (global) {
  "use strict";
  const PARTS = { "PRA": ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"], "S+B": ["STL", "BLK"] };
  const root = lg => "data/sim" + (lg === "nba" ? "-nba" : "");
  const files = new Map();
  // Kept a minute, so an open page picks up a report soon after it's written.
  function read(path, as = "json") {
    const hit = files.get(path);
    if (hit && Date.now() - hit.at < 60000) return hit.file;
    const file = fetch(path, { cache: "no-cache" }).then(r => r.ok ? r[as]() : null).catch(() => null);
    files.set(path, { at: Date.now(), file });
    return file;
  }
  // The folder a game's picks are saved in: the NFL's week is in the game's name, the NBA's is counted from October 20, 2026 (nba/record.py).
  function folder(lg, name, kickoff) {
    if (lg === "nfl") { const [season, week] = name.split("_"); return `${season}-wk${week}`; }
    const day = new Date(kickoff).toLocaleDateString("en-CA", { timeZone: "America/New_York" });
    const week = Math.floor((Date.parse(day) - Date.parse("2026-10-20")) / 6048e5) + 1;
    return `${+day.slice(0, 4) + (+day.slice(5, 7) >= 8 ? 1 : 0)}-wk${String(week).padStart(2, "0")}`;
  }
  const rows = file => (file?.rows || []).map(r => Object.fromEntries(file.columns.map((c, i) => [c, r[i]])));
  // The official results file (picks/grade.py). A stat ESPN corrects after the report was written is right there, and a later row
  // for the same bet replaces an earlier one.
  function official(csv, game) {
    const table = String(csv || "").split(/\r?\n/).filter(Boolean).map(line => [...line.matchAll(/(?:^|,)("(?:[^"]|"")*"|[^,]*)/g)].map(m => m[1].replace(/^"|"$/g, "").replace(/""/g, '"')));
    const [head, ...body] = table, out = new Map();
    for (const r of body) {
      const x = Object.fromEntries(head.map((c, i) => [c, r[i]]));
      if (x.game === game && x.result) out.set(x.id, { result: x.result, got: x.actual === "" ? null : +x.actual });
    }
    return out;
  }

  // What a prop ended on: the report's number, or the box score's for sums it leaves out. Null when he didn't play.
  function actual(report, p) {
    const said = report.players.find(x => x.id === p.player && x.stat === p.stat);
    if (said) return said.actual;
    const line = [...report.box.home, ...report.box.away].find(x => x[0] === p.player);
    return line ? (PARTS[p.stat] || [p.stat]).reduce((n, k) => n + (line[2][k] || 0), 0) : null;
  }
  const settle = (got, p) => got == null ? "void" : got === p.line ? "push" : (got > p.line) === (p.side === "over") ? "won" : "lost";

  // A game line is saved on the side that looked better than its price. A lean is the side we made likelier, so turn it round
  // when that was the other one.
  function likelier(picks, x) {
    if (x.chance >= .5) return x;
    const side = { home: "away", away: "home", over: "under", under: "over" }[x.side];
    return { ...x, side, team: x.team == null ? null : picks[side], line: x.kind === "spread" && x.line ? -x.line : x.line, price: x.other ?? null, chance: 1 - x.chance, result: { won: "lost", lost: "won" }[x.result] || x.result };
  }

  // Saved picks and report, as the two lists the card shows. Null when nothing was saved for the game.
  function build(picks, report, graded = new Map()) {
    const all = rows(picks), chance = x => x.win / (x.win + x.lose);
    const bet = k => report?.bets.find(b => b.kind === k);
    const lines = ["spread", "total", "winner"].map(k => all.find(x => x.kind === k)).filter(Boolean)
      .map(x => likelier(picks, { kind: x.kind, team: x.team, side: x.side, line: x.line, price: x.price, other: x.other, chance: chance(x), result: graded.get(x.id || x.kind)?.result || bet(x.kind)?.result || null }));
    const ending = x => graded.has(x.id) ? graded.get(x.id) : report ? { got: actual(report, x), result: settle(actual(report, x), x) } : { got: null, result: null };
    let top = all.filter(x => x.kind === "prop" && x.rank).sort((a, b) => a.rank - b.rank).slice(0, 10)
      .map(x => ({ name: x.name, team: x.team, stat: x.stat, side: x.side, line: x.line, price: x.price, chance: chance(x), ...ending(x) }));
    // Games from before the lists were saved have only the report's five, with the simulator's chance before it leans on the book.
    const own = !top.length && !!report;
    if (own) top = report.leans.map(x => ({ name: x.name, team: report[x.team].abbr, stat: x.stat, side: x.side, line: x.line, price: x.price, chance: x.chance, got: x.actual, result: x.result }));
    return lines.length || top.length ? { lines, top, own, done: !!report || graded.size > 0 } : null;
  }

  async function load(lg, espn) {
    const id = String(espn), find = index => index?.games?.find(g => g.espn === id);
    const done = find(await read(root(lg) + "/reports/index.json"));
    const report = done ? await read(root(lg) + "/" + done.file) : null;
    const game = report ? report : find(await read(root(lg) + "/index.json"));
    if (!game) return null;
    const where = folder(lg, game.game, game.kickoff), picks = await read(`data/picks/${lg}/${where}/${game.game}.json`);
    if (!picks) return null;
    return build(picks, report, report ? official(await read(`data/picks/${lg}/results/${where}.csv`, "text"), game.game) : new Map());
  }

  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const WORD = { won: "Won", lost: "Lost", push: "Push", void: "Didn't play" };
  const badge = r => r ? `<b class="pkEnd pk-${r}">${WORD[r] || e(r)}</b>` : "";
  const price = p => p == null ? "" : ` <span class="pkPrice">${p > 0 ? "+" : ""}${p}</span>`;
  const pct = v => Math.round(v * 100) + "%";
  const even = x => Math.round(x.chance * 100) < 53;   // as shown, so two rows at 53% read the same
  function record(list) {
    const n = r => list.filter(x => x.result === r).length;
    return `${n("won")} won, ${n("lost")} lost${n("push") ? `, ${n("push")} push` : ""}`;
  }
  function lineName(x) {
    if (x.kind === "spread") return `${e(x.team)} ${x.line > 0 ? "+" : ""}${x.line === 0 ? "PK" : x.line}`;
    if (x.kind === "total") return `${x.side === "over" ? "Over" : "Under"} ${x.line}`;
    return e(x.team);
  }
  const KIND = { spread: "Spread", total: "Total", winner: "Winner" };
  // The record so far, for a heading: "Props 6 won, 3 lost".
  const summary = d => d.done ? [d.lines.length && `Game lines ${record(d.lines)}`, d.top.length && `Props ${record(d.top)}`].filter(Boolean).join(" · ") : "";

  // headed: the caller already shows the record in its heading.
  function html(d, started, headed) {
    const names = global.Odds?.NAMES || {};
    const row = (label, pick, note, result) => `<li><span><small>${label}</small>${pick}</span><span class="pkRight">${note ? `<small>${note}</small>` : ""}${badge(result)}</span></li>`;
    return `${d.done ? headed ? "" : `<p class="pkRecord">${summary(d)}</p>` : started ? `<p class="pvNote">Won or Lost shows once the game is over and graded.</p>` : ""}
      ${d.lines.length ? `<h3>Game lines</h3><ul class="pkList">${d.lines.map(x => row(KIND[x.kind], `<strong>${lineName(x)}${price(x.price)}</strong>`, `${pct(x.chance)}${even(x) ? ", toss-up" : ""}`, x.result)).join("")}</ul>` : ""}
      ${d.top.length ? `<h3>Top ${d.top.length} props</h3><ul class="pkList">${d.top.map(x => row(`${e(x.name)} · ${e(x.team)}`, `<strong>${x.side === "over" ? "OVER" : "UNDER"} ${x.line} ${e(names[x.stat] || x.stat)}${price(x.price)}</strong>`, `${pct(x.chance)}${!d.own && even(x) ? ", toss-up" : ""}${x.got == null ? "" : `, got ${x.got}`}`, x.result)).join("")}</ul>` : ""}
      <p class="pvNote">${d.own ? "Prop percents are the simulation's own, before it leans on the book, so they read bigger than the Board's." : "The percent is the model's chance after it leans on the book, the same as on the Board. Props are ranked by how far the simulation on its own is from the book, so they aren't in order of percent."} These leans haven't been shown to make money.</p>`;
  }

  global.PicksCard = { load, build, official, html, summary, folder, settle, actual };
  if (typeof module !== "undefined") module.exports = global.PicksCard;
})(typeof window !== "undefined" ? window : globalThis);
