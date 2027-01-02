// Game Simulator tab, NFL and NBA. Reads the files described in sim/export/FORMAT.md and draws them. Uses nothing else on the page.
const SimPage = (() => {
  const SCHEMA = 1;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  // Bets are named in odds.js, for the whole site. The rest are numbers nobody bets on here.
  const Prices = typeof Odds === "undefined" ? require("./odds.js") : Odds;
  const STAT = { ...Prices.NAMES, TGT: "Targets", SNAPS: "Snaps", PLAYS: "Plays", SACK: "Sacks Taken", TO: "Turnovers", FD: "First Downs", MIN: "Minutes", "3PA": "3-Point Attempts", FGA: "Field Goal Attempts", FTM: "Free Throws", FTA: "Free Throw Attempts", LONGPASS: "Longest Completion", PASSRUSHY: "Pass + Rush Yards", RUSHRECY: "Rush + Rec Yards" };
  const label = s => STAT[s], small = s => s === "TD" ? "Touchdowns" : Prices.SHORT[s] || STAT[s];
  // Phones show four of the Board's columns. A drop-down spanning more than are on screen makes the browser add empty ones and squeeze the rest.
  const WIDE = typeof matchMedia === "function" ? matchMedia("(min-width:900px)") : null;
  WIDE?.addEventListener("change", () => document.querySelectorAll("tr.smMore td[data-wide]").forEach(td => { td.colSpan = +td.dataset.wide - (WIDE.matches ? 0 : 2); }));
  const SIDES = ["home", "away"], SMALL = ["TD", "PASSTD", "RUSHTD", "RECTD", "INT", "FGM"], isNba = m => m.league === "nba";
  const sum = l => l.reduce((a, b) => a + b, 0), clamp = (v, a, b) => Math.min(b, Math.max(a, v));

  // ---------- numbers ----------
  const pct = v => v == null || !Number.isFinite(v) ? "—" : v > 0 && v < .01 ? "<1%" : v < 1 && v > .99 ? ">99%" : Math.round(v * 100) + "%";
  const num = (v, d = 1) => v == null ? "—" : (v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const signed = (v, d = 1) => Math.abs(v) < .5 / 10 ** d ? (0).toFixed(d) : (v > 0 ? "+" : "−") + Math.abs(v).toFixed(d);
  const size = d => d.total ??= sum(d.n);
  // Chances of landing over, on and under a line, straight from the counts.
  function split(d, line) {
    let over = 0, push = 0;
    d.n.forEach((n, i) => { const v = d.from + i; if (v > line) over += n; else if (v === line) push += n; });
    const all = size(d);
    return { over: over / all, push: push / all, under: Math.max(0, all - over - push) / all };
  }
  // American odds. Every price the site works out from a chance goes through betAt, so nothing else should convert one.
  const isPrice = v => Number.isFinite(v) && Math.abs(v) >= 100, implied = v => v < 0 ? -v / (100 - v) : 100 / (v + 100), pays = v => v < 0 ? 100 / -v : v / 100;
  // The book's chance of the over with its cut removed, or null without a price on both sides.
  const fairOver = p => isPrice(p?.[0]) && isPrice(p?.[1]) ? implied(p[0]) / (implied(p[0]) + implied(p[1])) : null;
  const odds = v => v == null ? "—" : (v < 0 ? "−" : "+") + Math.abs(v);
  // Prices are worked out and written in odds.js, for the whole site.
  const { betAt, html: px, text: pxText } = Prices;
  // The average result of betting 1 at a price, or null without one.
  const gain = (v, win, lose) => isPrice(v) ? win * pays(v) - lose : null;
  const money = v => v == null ? "" : Math.abs(v) < .005 ? "$0.00" : (v < 0 ? "−$" : "+$") + Math.abs(v).toFixed(2);
  const defaultLine = (d, stat) => d.line ? d.line.value : SMALL.includes(stat) ? .5 : Math.max(0, d.q[2]) + .5;
  const atLeastOne = d => d ? split(d, .5).over : 0;
  const niceStep = (span, most) => [1, 2, 3, 5, 10, 15, 20, 25, 50, 100].find(s => span / s <= most) || 200;
  // Groups the counts so the line always falls between two bars, or on a push of its own.
  function bins(d, most, line) {
    const all = size(d), at = p => { let c = 0; for (let i = 0; i < d.n.length; i++) if ((c += d.n[i]) >= p * all) return d.from + i; return d.from + d.n.length - 1; };
    const low = at(.003), high = at(.997), step = niceStep(high - low + 1, most), anchor = line == null ? (step > 1 ? 0 : low) : Math.floor(line) + 1, start = anchor + Math.floor((low - anchor) / step) * step;
    const count = Math.floor((high - start) / step) + 1, out = Array.from({ length: count }, (_, i) => ({ a: start + i * step, b: start + (i + 1) * step - 1, under: 0, push: 0, over: 0 }));
    d.n.forEach((n, i) => { const v = d.from + i, b = out[clamp(Math.floor((v - start) / step), 0, count - 1)]; b[line == null || v > line ? "over" : v === line ? "push" : "under"] += n / all; });
    return { step, bars: out, first: d.from < start, last: d.from + d.n.length - 1 > out[count - 1].b };
  }

  // ---------- time ----------
  const when = (iso, date = true) => new Intl.DateTimeFormat(undefined, { ...(date ? { weekday: "short", month: "short", day: "numeric" } : {}), hour: "numeric", minute: "2-digit", timeZoneName: "short", timeZone: "America/New_York" }).format(new Date(iso));
  const day = iso => new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(new Date(iso + "T12:00:00Z"));

  // ---------- replay ----------
  const CODES = new Map();
  { let i = 0; for (let c = 32; c < 127; c++) if (c !== 34 && c !== 92) CODES.set(String.fromCharCode(c), i++); for (let c = 0xC0; c < 0x180; c++) CODES.set(String.fromCharCode(c), i++); }
  const [RUN, PASS, SACK, SCRAMBLE, KNEEL, SPIKE, PUNT, FIELD_GOAL, KICKOFF, FREE_KICK, ONSIDE, PENALTY] = Array(12).keys();
  const [, COMPLETE, INCOMPLETE, THROWAWAY, INTERCEPTED, FUMBLE_LOST, GOOD] = Array(8).keys();
  const [, TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY] = Array(5).keys();
  const isKick = p => p.kind >= KICKOFF && p.kind <= ONSIDE, caught = p => p.kind === PASS && (p.result === COMPLETE || p.result === FUMBLE_LOST);
  // Unpacks one stored sim into plays with quarter, clock, score and down.
  function decode(sim, codes, playoff = false) {
    const read = k => [...sim[k]].map(c => CODES.get(c)), [k, c, y, g, d, a, w] = ["k", "c", "y", "g", "d", "a", "w"].map(read), score = [0, 0], passer = [null, null], changes = new Map(sim.pass.map(([i, p]) => [i, p]));
    let quarter = 1, left = sim.periods[0], clock = 1800;
    return k.map((code, i) => {
      while (!left && quarter < sim.periods.length) { left = sim.periods[quarter++]; if (quarter === 3) clock = 1800; else if (quarter > 4) clock = playoff || quarter > 5 ? 900 : 600; }
      left--;
      const [side, kind, result, scored, extra] = codes[code], p = { i, side, kind, result, scored, extra, quarter, clock, used: c[i], y: y[i], gain: g[i] - 50, down: d[i] ? (d[i] - 1) % 4 + 1 : 0, togo: d[i] ? Math.floor((d[i] - 1) / 4) + 1 : 0, who: a[i] - 1, win: w[i] / 90 };
      clock -= c[i]; p.end = clock;
      if (changes.has(i)) passer[side] = changes.get(i);
      p.passer = kind === PASS || kind === SPIKE || kind === SACK ? passer[side] : null;
      p.points = scored === THREE ? 3 : scored === SAFETY ? 2 : scored ? 6 + extra : 0;
      p.to = scored === SAFETY || scored === DEFENSIVE_TOUCHDOWN ? 1 - side : side;
      score[p.to] += p.points; p.score = [...score];
      return p;
    });
  }
  const clockText = (quarter, clock) => { const s = quarter === 1 || quarter === 3 ? clock - 900 : clock; return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
  const quarterText = q => q <= 4 ? "Q" + q : q === 5 ? "OT" : q - 4 + "OT";
  // A kickoff opens the drive that follows it.
  function drives(plays) {
    const out = []; let cur = null, lead = [];
    const half = p => p.quarter <= 2 ? 1 : p.quarter <= 4 ? 2 : p.quarter;
    const shut = (d, next) => {
      const p = d.plays.at(-1), snaps = d.plays.filter(p => !isKick(p) && p.kind !== PENALTY);
      d.result = p.scored === TOUCHDOWN ? "Touchdown" : p.scored === THREE ? "Field goal" : p.scored === SAFETY ? "Safety" : p.kind === FIELD_GOAL ? "Missed field goal" : p.kind === PUNT ? "Punt" : p.kind === PASS && p.result === INTERCEPTED ? "Interception" : p.result === FUMBLE_LOST && p.kind <= SPIKE ? "Fumble" : !next ? "End of game" : half(next) !== half(p) ? (p.quarter <= 2 ? "End of half" : p.quarter === 4 ? "End of regulation" : "End of period") : "Turnover on downs";
      if (p.scored === DEFENSIVE_TOUCHDOWN) d.result += ", returned for a touchdown";
      d.count = snaps.filter(p => p.kind <= SPIKE).length; d.time = sum(d.plays.filter(p => !isKick(p)).map(p => p.used)); d.points = sum(d.plays.map(p => p.points)); d.score = p.score;
      const first = d.plays.find(p => !isKick(p));
      d.yards = !first ? 0 : p.scored === TOUCHDOWN && !isKick(p) ? first.y : first.y - (p.kind === PUNT || p.kind === FIELD_GOAL || p.result === INTERCEPTED ? p.y : p.y - p.gain);
      if (!first) d.result = "Kick returned for a touchdown";
      out.push(d);
    };
    const over = p => p.scored || p.kind === PUNT || p.kind === FIELD_GOAL || p.kind <= SPIKE && (p.result === INTERCEPTED || p.result === FUMBLE_LOST);
    plays.forEach((p, i) => {
      if (isKick(p)) {
        if (cur) { shut(cur, p); cur = null; }
        lead.push(p);
        if (p.scored) { shut({ side: p.side, plays: lead }, plays[i + 1]); lead = []; }
        return;
      }
      if (cur && (cur.side !== p.side || half(cur.plays.at(-1)) !== half(p))) { shut(cur, p); cur = null; }
      if (!cur) { cur = { side: p.side, plays: [...lead, p] }; lead = []; } else cur.plays.push(p);
      if (over(p)) { shut(cur, plays[i + 1]); cur = null; }
    });
    if (cur || lead.length) shut(cur || { side: lead[0].side, plays: lead }, null);
    return out;
  }
  // Box score counted from plays, with the same rules as sim/export/stats.py.
  function boxOf(plays) {
    const box = new Map(), add = (who, stat, v = 1) => { if (who == null || who < 0) return; if (!box.has(who)) box.set(who, {}); const b = box.get(who); b[stat] = (b[stat] || 0) + v; }, most = (who, stat, v) => { if (who < 0) return; add(who, stat, 0); const b = box.get(who); b[stat] = Math.max(b[stat], v); };
    for (const p of plays) {
      const td = p.scored === TOUCHDOWN && p.kind <= SPIKE;
      if (p.kind === PASS || p.kind === SPIKE) add(p.passer, "ATT");
      if (p.kind === PASS) add(p.who, "TGT");
      if (p.kind === PASS && p.result === INTERCEPTED) add(p.passer, "INT");
      if (caught(p)) { add(p.passer, "CMP"); add(p.passer, "PASSY", p.gain); add(p.who, "REC"); add(p.who, "RECY", p.gain); most(p.who, "LONGREC", p.gain); if (td) { add(p.passer, "PASSTD"); add(p.who, "RECTD"); add(p.who, "TD"); } }
      if (p.kind === RUN || p.kind === SCRAMBLE || p.kind === KNEEL) { add(p.who, "RUSH"); add(p.who, "RUSHY", p.gain); most(p.who, "LONGRUSH", p.gain); if (td) { add(p.who, "RUSHTD"); add(p.who, "TD"); } }
      if (p.kind === FIELD_GOAL && p.result === GOOD) add(p.who, "FGM");
    }
    return box;
  }
  const yards = n => Math.abs(n) === 1 ? "1 yard" : Math.abs(n) + " yards", gainText = n => n > 0 ? "for " + yards(n) : n < 0 ? "for a loss of " + yards(n) : "for no gain";
  function describe(p, next, name, teams) {
    const who = p.who >= 0 ? name(p.who) : "", qb = p.passer != null ? name(p.passer) : "", own = (side, y) => y === 50 ? "midfield" : y > 50 ? `the ${teams[side].abbr} ${100 - y}` : `the ${teams[1 - side].abbr} ${y}`;
    let t;
    if (p.kind === RUN) t = `${who} runs ${gainText(p.gain)}`;
    else if (p.kind === SCRAMBLE) t = `${who} scrambles ${gainText(p.gain)}`;
    else if (p.kind === SACK) t = `${qb} is sacked ${gainText(p.gain)}`;
    else if (p.kind === KNEEL) t = `${who} kneels`;
    else if (p.kind === SPIKE) t = `${qb} spikes the ball`;
    else if (caught(p)) t = `${qb} to ${who} ${gainText(p.gain)}`;
    else if (p.kind === PASS) t = p.result === INTERCEPTED ? `${qb}'s pass for ${who} is intercepted` : p.result === THROWAWAY ? `${qb} throws it away` : `${qb} incomplete to ${who}`;
    else if (p.kind === PUNT) t = "Punt";
    else if (p.kind === FIELD_GOAL) t = `${p.y + 18}-yard field goal ${p.result === GOOD ? "is good" : "misses"}`;
    else if (p.kind === PENALTY) t = p.gain ? `Penalty, ${yards(p.gain)} ${p.gain > 0 ? "for" : "against"} the offense` : "Penalty, no yards";
    else t = p.kind === ONSIDE ? "Onside kick" : p.kind === FREE_KICK ? "Free kick" : "Kickoff";
    if (p.result === FUMBLE_LOST && p.kind <= SPIKE) t += ", fumble lost";
    const tried = p.extra === 2 ? "two-point try good" : p.extra === 1 ? "extra point good" : "no extra points";
    if (p.scored === TOUCHDOWN) t += isKick(p) ? `, returned for a touchdown (${tried})` : `. Touchdown, ${tried}`;
    else if (p.scored === DEFENSIVE_TOUCHDOWN) t += `, returned for a touchdown (${tried})`;
    else if (p.scored === SAFETY) t += ". Safety";
    else if ((isKick(p) || p.kind === PUNT) && next && !isKick(next)) t += `, ${teams[next.side].abbr} ball at ${own(next.side, next.y)}`;
    else if (next && next.side === p.side && next.down && p.kind <= SCRAMBLE && next.quarter - p.quarter < 2 && !(p.quarter === 2 && next.quarter === 3)) { const more = p.y - p.gain - next.y; if (more) t += `, plus ${yards(more)} on a penalty ${more > 0 ? "" : "against the offense"}`.trimEnd(); }
    return t;
  }

  // ---------- charts: each returns an SVG string for a given width ----------
  const tip = (...parts) => ` data-tip="${esc(parts.join("|"))}" tabindex="-1"`;
  const svg = (w, h, label, body) => `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${esc(label)}">${body}</svg>`;
  const text = (x, y, s, o = {}) => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}"${o.end ? ` text-anchor="${o.end}"` : ""}${o.c ? ` class="${o.c}"` : ""}>${esc(s)}</text>`;
  const bar = (x, y, w, h, c, top) => { const r = top ? Math.min(4, w / 2, h) : 0; return h <= 0 ? "" : `<path class="${c}" d="M${x.toFixed(1)} ${(y + h).toFixed(1)}V${(y + r).toFixed(1)}q0 ${-r} ${r} ${-r}h${(w - 2 * r).toFixed(1)}q${r} 0 ${r} ${r}V${(y + h).toFixed(1)}Z"/>`; };
  function histogram(w, d, o) {
    const h = o.height || 210, l = 6, r = 6, top = 34, base = h - 24, wide = w - l - r, b = bins(d, Math.floor(wide / 12), o.line), n = b.bars.length, unit = wide / n, max = Math.max(...b.bars.map(x => x.under + x.push + x.over)), X = v => l + (v - b.bars[0].a + .5) / b.step * unit - (b.step === 1 ? 0 : .5 / b.step * unit);
    const say = o.say || (v => num(v, 0)), range = (x, i) => (x.a === x.b ? say(x.a) : `${say(x.a)} to ${say(x.b)}`) + (!i && b.first ? " or less" : i === n - 1 && b.last ? " or more" : ""), gap = unit > 5 ? 2 : 1, thick = Math.min(unit - gap, 40), H = p => p / max * (base - top);
    const all = x => x.under + x.push + x.over, peak = b.bars.reduce((m, x, i) => all(x) > all(b.bars[m]) ? i : m, 0);
    let out = `<line class="axis" x1="${l}" x2="${w - r}" y1="${base}" y2="${base}"/>`;
    b.bars.forEach((x, i) => {
      const left = l + i * unit + (unit - thick) / 2, parts = [["under", x.under], ["push", x.push], ["over", x.over]].filter(p => p[1]);
      let y = base;
      out += `<g class="hit"${tip(pct(all(x)), range(x, i), `${say(x.a)} or more: ${pxText(split(d, x.a - 1).over)}`)}>`;
      parts.forEach(([side, v], j) => { const t = H(v); y -= t; out += bar(left, y + (j < parts.length - 1 && t > 4 ? 2 : 0), thick, t - (j < parts.length - 1 && t > 4 ? 2 : 0), o.classes?.[side] || side, j === parts.length - 1); });
      out += `<rect class="pad" x="${(l + i * unit).toFixed(1)}" y="${top}" width="${unit.toFixed(1)}" height="${base - top}"/></g>`;
    });
    const span = b.bars.at(-1).b - b.bars[0].a, room = 14 + 7 * Math.max(...[b.bars[0].a, b.bars.at(-1).b].map(v => String(say(v)).length)), t = [1, 2, 5, 10, 20, 25, 50, 100].find(s => span / s * room <= wide) || 200;
    for (let v = Math.ceil(b.bars[0].a / t) * t; v <= b.bars.at(-1).b; v += t) { const x = X(v), half = String(say(v)).length * 3.4; if (x > half && x < w - half) out += text(x, base + 17, say(v), { end: "middle" }); }
    const px = l + (peak + .5) * unit, py = base - H(all(b.bars[peak])) - 5;
    let lineX = null;
    if (o.line != null) {
      const whole = Number.isInteger(o.line); lineX = clamp(whole && b.step === 1 ? X(o.line) : l + (Math.floor(o.line) + 1 - b.bars[0].a) / b.step * unit, l, w - r);
      const label = o.lineLabel || `Line ${o.line}`, half = label.length * 3.4;
      out += `<line class="ref" x1="${lineX.toFixed(1)}" x2="${lineX.toFixed(1)}" y1="18" y2="${base}"/>` + text(clamp(lineX, half + 2, w - half - 2), 12, label, { end: "middle", c: "strong" });
    }
    if (lineX == null || Math.abs(lineX - px) > 24) out += text(clamp(px, 14, w - 14), py, pct(all(b.bars[peak])), { end: "middle" });
    const table = b.bars.map((x, i) => [range(x, i), pct(all(x))]);
    return { svg: svg(w, h, `${o.title}. Middle half of results ${say(d.q[1])} to ${say(d.q[3])}.`, out), table, head: [o.unit || "Result", "Chance"] };
  }
  function heatmap(w, joint, home, away, sims, mid) {
    w = Math.min(w, 520);
    const n = joint.n.length, s = joint.step, l = 34, b = 38, top = 18, cell = (w - l - 4) / n, h = top + cell * n + b, max = Math.max(...joint.n.flat()), base = joint.from || 0, low = i => base + i * s, band = i => i === n - 1 ? `${low(i)}+` : !i && base ? `under ${low(1)}` : `${low(i)}–${low(i) + s - 1}`;
    let out = "";
    joint.n.forEach((row, i) => row.forEach((v, j) => {
      const x = l + j * cell, y = top + (n - 1 - i) * cell;
      out += `<rect class="cell" x="${(x + 1).toFixed(1)}" y="${(y + 1).toFixed(1)}" width="${(cell - 2).toFixed(1)}" height="${(cell - 2).toFixed(1)}" rx="2" style="--v:${(v / max * 100).toFixed(1)}%"${tip((v / sims * 100).toFixed(1) + "%", `${home} ${band(i)}`, `${away} ${band(j)}`)}/>`;
    }));
    for (let i = 0; i < n; i += 2) out += text(l + (i + .5) * cell, top + n * cell + 15, low(i), { end: "middle" }) + text(l - 6, top + (n - .5 - i) * cell + 4, low(i), { end: "end" });
    const at = v => clamp((v - base + .5) / s, .2, n - .2), mx = l + at(mid[1]) * cell, my = top + (n - at(mid[0])) * cell;
    out += `<path class="even" d="M${l} ${top + n * cell}L${l + n * cell} ${top}"/><circle class="mid" cx="${mx.toFixed(1)}" cy="${my.toFixed(1)}" r="6"${tip(`${mid[0]}–${mid[1]}`, "Middle score for each team")}/>`;
    out += text(l + n * cell / 2, h - 5, `${away} points`, { end: "middle", c: "strong" }) + text(2, 11, `${home} points`, { c: "strong" });
    const flat = joint.n.flatMap((row, i) => row.map((v, j) => [v, i, j])).sort((p, q) => q[0] - p[0]).slice(0, 15);
    return { svg: svg(w, h, `Chance of each score. The most common bands are ${home} ${band(flat[0][1])}, ${away} ${band(flat[0][2])}.`, out), table: flat.map(([v, i, j]) => [`${home} ${band(i)}, ${away} ${band(j)}`, (v / sims * 100).toFixed(1) + "%"]), head: ["Score, 15 most common bands", "Chance"] };
  }
  // Steps that bring a sportsbook's number in. Everything before the first of them is our own.
  const BOOK_STEPS = ["Betting line", "DraftKings' price", "The player's line"];
  const ownSteps = f => { const i = f.labels.findIndex(l => BOOK_STEPS.includes(l)); return i < 0 ? f.labels.length : i; };
  function waterfall(w, f, steps, o) {
    const skip = o.skip || 0, names = f.labels.slice(skip), notes = f.notes?.slice(skip) || [], say = o.say || (v => num(v)), left = Math.min(118, w * .32), right = 50, row = 34, wide = w - left - right, ends = steps.reduce((a, v, i) => [...a, i ? a[i - 1] + v : v], []), last = ends.at(-1), mine = ownSteps(f) - skip, mixed = mine > 0 && mine < steps.length, ours = mixed ? ends[mine - 1] : last, book = o.book ?? null, shown = [...ends, ...(book == null ? [] : [book])], low = Math.min(...shown, o.zero ? 0 : Infinity), high = Math.max(...shown, o.zero ? 0 : -Infinity), pad = Math.max((high - low) * .12, .2), a = o.zero ? Math.min(0, low - pad) : low - pad, z = high + pad, X = v => left + (v - a) / (z - a) * wide, count = (mixed ? mine : steps.length) + 1 + (book == null ? 0 : 1) + (mixed ? 1 : 0), h = row * count + 8;
    let out = o.zero && a < 0 ? `<line class="axis" x1="${X(0)}" x2="${X(0)}" y1="0" y2="${h}"/>` : "";
    const table = [];
    const line = (i, name, from, to, cls, value, note) => {
      const y = i * row + 6, x = Math.min(X(from), X(to)), len = Math.max(Math.abs(X(to) - X(from)), 2);
      out += `<g class="hit"${tip(value, name, note || "")}>` + text(0, y + 15, name, { c: cls === "end" || cls === "theirs" ? "strong" : "" }) + ((cls.startsWith("end") || cls === "theirs") && !o.zero ? `<circle class="${cls}" cx="${X(to).toFixed(1)}" cy="${y + 10}" r="6"/>` : `<rect class="${cls}" x="${x.toFixed(1)}" y="${y}" width="${len.toFixed(1)}" height="20" rx="3"/>`) + text(Math.max(X(from), X(to)) + (cls.startsWith("end") || cls === "theirs" ? 11 : 6), y + 15, value, { c: "strong" }) + `<rect class="pad" x="0" y="${y - 6}" width="${w}" height="${row}"/></g>`;
      if (!cls.startsWith("end") && cls !== "theirs") out += `<line class="link" x1="${X(to).toFixed(1)}" x2="${X(to).toFixed(1)}" y1="${y + 20}" y2="${y + row}"/>`;
      table.push([name, value]);
    };
    const floor = o.zero ? 0 : a;
    line(0, names[0], floor, steps[0], "end", say(steps[0]), notes[0]);
    steps.slice(1, mixed ? mine : steps.length).forEach((v, i) => line(i + 1, names[i + 1], ends[i], ends[i + 1], Math.abs(v) < .05 ? "flat" : v > 0 ? "up" : "down", signed(v), notes[i + 1]));
    let at = mixed ? mine : steps.length;
    line(at++, "Model", floor, ours, "end", say(ours), "Before any sportsbook number");
    if (book != null) line(at++, o.bookName || "DraftKings", floor, book, "theirs", (o.sayBook || say)(book), "The line, for comparison");
    if (mixed) line(at++, "Sim uses", floor, last, "end mixed", say(last), "The model after moving to the line");
    return { svg: svg(w, h, `${o.title}: model ${say(ours)}${book == null ? "" : `, ${o.bookName || "DraftKings"} ${(o.sayBook || say)(book)}`}${mixed ? `, the sim uses ${say(last)}` : ""}`, out), table, head: ["Step", "Change"] };
  }
  function calibration(w, points) {
    w = Math.min(w, 460);
    const l = 40, b = 40, top = 8, s = w - l - 10, h = top + s + b, X = v => l + v * s, Y = v => top + (1 - v) * s;
    let out = `<path class="band" d="M${X(0)} ${Y(.03)}L${X(.97)} ${Y(1)}H${X(1)}V${Y(.97)}L${X(.03)} ${Y(0)}H${X(0)}Z"/>`;
    for (const v of [0, .25, .5, .75, 1]) out += `<line class="grid" x1="${l}" x2="${l + s}" y1="${Y(v)}" y2="${Y(v)}"/>` + text(l - 6, Y(v) + 4, pct(v), { end: "end" }) + text(X(v), top + s + 16, pct(v), { end: v === 1 ? "end" : "middle" });
    out += `<path class="ref" d="M${X(0)} ${Y(0)}L${X(1)} ${Y(1)}"/>`;
    for (const [p, hit, n] of points) {
      const e = 1.96 * Math.sqrt(Math.max(hit * (1 - hit), .01) / n);
      out += `<line class="err" x1="${X(p)}" x2="${X(p)}" y1="${Y(Math.min(1, hit + e)).toFixed(1)}" y2="${Y(Math.max(0, hit - e)).toFixed(1)}"/><g class="hit"${tip(`${pct(hit)} happened`, `Simulator said ${pct(p)}`, `${n.toLocaleString()} props`)}><circle class="dot" cx="${X(p).toFixed(1)}" cy="${Y(hit).toFixed(1)}" r="5"/><circle class="pad" cx="${X(p).toFixed(1)}" cy="${Y(hit).toFixed(1)}" r="13"/></g>`;
    }
    out += text(l + s / 2, h - 4, "What the simulator said", { end: "middle", c: "strong" });
    return { svg: svg(w, h, "How often it happened against what the simulator said", out), table: points.map(([p, hit, n]) => [pct(p), pct(hit), n.toLocaleString()]), head: ["Simulator said", "It happened", "Props"] };
  }
  function weeksChart(w, weeks) {
    const l = 38, r = 8, top = 12, base = 150, s = [...weeks.flatMap(x => [x.brier.sim, x.brier.old]), .25].filter(v => v != null), low = Math.floor(Math.min(...s) * 100 - .5) / 100, high = Math.ceil(Math.max(...s) * 100 + .5) / 100, X = i => l + (weeks.length > 1 ? i / (weeks.length - 1) : .5) * (w - l - r), Y = v => top + (high - v) / (high - low) * (base - top);
    let out = "";
    for (let v = low; v <= high + 1e-9; v += .02) out += `<line class="grid" x1="${l}" x2="${w - r}" y1="${Y(v)}" y2="${Y(v)}"/>` + text(l - 6, Y(v) + 4, v.toFixed(2), { end: "end" });
    out += `<line class="ref" x1="${l}" x2="${w - r}" y1="${Y(.25)}" y2="${Y(.25)}"/>`;
    for (const k of ["old", "sim"]) { const pts = weeks.map((x, i) => [x.brier[k], i]).filter(p => p[0] != null); out += `<polyline class="line ${k}" points="${pts.map(([v, i]) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}"/>`; }
    const each = (w - l - r) / Math.max(1, weeks.length - 1), every = Math.ceil(30 / each);
    weeks.forEach((x, i) => { out += `<g class="hit"${tip(ROUNDS[x.week] || `Week ${x.week}`, `Simulator ${x.brier.sim?.toFixed(3) ?? "—"}`, `Current model ${x.brier.old?.toFixed(3) ?? "—"}`, `${x.n} props, ${x.live ? "published before kickoff" : "backtest"}`)}><line class="cross" x1="${X(i)}" x2="${X(i)}" y1="${top}" y2="${base}"/><rect class="pad" x="${(X(i) - each / 2).toFixed(1)}" y="${top}" width="${each.toFixed(1)}" height="${base - top}"/></g>`; if (i % every === 0) out += text(X(i), base + 17, x.week, { end: "middle" }); });
    return { svg: svg(w, 186, "Brier score by week, lower is better", out + text((l + w) / 2, 183, "Week", { end: "middle" })), table: weeks.map(x => [`${x.season} ${ROUNDS[x.week] || `week ${x.week}`}`, x.brier.sim?.toFixed(3) ?? "—", x.brier.old?.toFixed(3) ?? "—", x.live ? "Live" : "Backtest"]), head: ["Week", "Simulator", "Current model", "Kind"] };
  }
  // Seconds since kickoff, for the win probability axis.
  const footballElapsed = (q, clock) => q <= 2 ? 1800 - clock : q <= 4 ? 3600 - clock : 3600 + (q - 5) * 900 + (900 - clock);
  const hoopElapsed = (q, clock) => q <= 4 ? q * 720 - clock : 2880 + (q - 4) * 300 - clock;
  function winLine(w, plays, upto, teams, nba = false) {
    const Q = nba ? 720 : 900, full = Q * 4, elapsed = nba ? hoopElapsed : footballElapsed, l = 40, r = 44, top = 8, base = 128, end = Math.max(full, elapsed(plays.at(-1).quarter, plays.at(-1).end)), X = s => l + s / end * (w - l - r), Y = v => top + (1 - v) * (base - top), done = upto >= plays.length - 1, final = plays.at(-1).score, shown = plays.slice(0, upto + 1);
    let out = [0, .5, 1].map(v => `<line class="${v === .5 ? "axis" : "grid"}" x1="${l}" x2="${w - r}" y1="${Y(v)}" y2="${Y(v)}"/>` + text(l - 5, Y(v) + 4, pct(v), { end: "end" })).join("") + [1, 2, 3].map(q => q * Q).map(s => `<line class="grid" x1="${X(s)}" x2="${X(s)}" y1="${top}" y2="${base}"/>`).join("") + [1, 2, 3, 4].map(q => text(X((q - .5) * Q), base + 16, "Q" + q, { end: "middle" })).join("") + (end > full ? text(X((full + end) / 2), base + 16, "OT", { end: "middle" }) : "");
    const after = plays[upto + 1], now = done ? final[0] === final[1] ? .5 : +(final[0] > final[1]) : after.win, last = plays[upto], x = X(elapsed(last.quarter, last.end));
    const pts = [...shown.map(p => [X(elapsed(p.quarter, p.clock)), p.win]), [x, now]];
    out += `<polyline class="line sim" points="${pts.map(([a, v]) => `${a.toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}"/><circle class="dot" cx="${x.toFixed(1)}" cy="${Y(now).toFixed(1)}" r="5"/>` + text(x + 9, clamp(Y(now) + 4, 14, base), pct(now), { c: "strong" });
    return { svg: svg(w, 150, `${teams[0].abbr} win probability, now ${pct(now)}`, out), now };
  }
  // The field, drawn the way it looks on TV: blue line for the ball, yellow for the first down.
  const football = `<ellipse class="fbSkin" rx="8.500" ry="5.500"/><path class="fbLace" d="M-3.500 0h7M-2-1.700v3.400M0-1.700v3.400M2-1.700v3.400"/>`.replace(/(\d)00\b/g, "$1");
  const fieldH = w => Math.round(clamp(w * .4, 184, 400));
  const laneY = (w, n) => { const h = fieldH(w), room = h * .5, lane = Math.min(w < 560 ? 13 : 20, room / Math.max(1, n)), top = h * .26 + Math.max(0, (room - lane * n) / 2); return j => top + (j + .5) * lane; };
  // ---------- Skycam (skycam.js): the same drawings from the broadcast camera, main site only ----------
  const Sky = typeof Skycam !== "undefined" ? Skycam : null, sky = () => !!Sky && Sky.on();
  // Yards run 0 to 120 from the left end line. The away side drives right, as on the flat field.
  const skyX = (side, y) => 10 + (side === 1 ? 100 - y : y);
  const skyRows = n => { const lane = Math.min(4.2, 30 / Math.max(1, n)), top = 11.6 + Math.max(0, (30 - lane * n) / 2); return j => top + (j + .5) * lane; };
  // The ball and its shadow, moving along their paths when the play is new.
  const skyBall = (V, art, route, ground, rest, move, flat = 3) => {
    const g = V.P(rest[0], rest[1], 0), q = V.P(...rest), shade = `<ellipse class="skShadow" rx="${(8 * g[2]).toFixed(1)}" ry="${(flat * g[2]).toFixed(1)}"/>`, go = route && move ? `style="--t:${move}ms;offset-path:path('` : "";
    return go ? `<g class="skBall go" ${go}${ground}')">${shade}</g><g class="skBall go" ${go}${route}')">${art}</g>` : `<g transform="translate(${g[0].toFixed(1)} ${g[1].toFixed(1)})">${shade}</g><g transform="translate(${q[0].toFixed(1)} ${q[1].toFixed(1)})">${art}</g>`;
  };
  const skyChip = (V, at, word, loss, wide) => { const q = V.P(...at); return `<g class="gain${loss ? " loss" : ""}" transform="translate(${clamp(q[0], wide / 2 + 3, V.W - wide / 2 - 3).toFixed(1)} ${Math.max(13, q[1]).toFixed(1)})"><rect x="${-wide / 2}" y="-10" width="${wide}" height="20" rx="4"/><text text-anchor="middle" dominant-baseline="central">${word}</text></g>`; };
  function skyField(w, plays, drive, i, teams, move) {
    const V = Sky.view("fb", w), { pts, disc, band } = Sky, H = 53.33, p = plays[i], next = plays[i + 1], size = clamp(w / 900, .85, 1.2);
    const seen = drive.plays.filter(q => q.i <= i && !isKick(q) && q.kind !== PENALTY), rowY = skyRows(seen.length);
    const finish = q => { const n = plays[q.i + 1]; if (q.scored === TOUCHDOWN) return 0; if (q.kind <= SPIKE) return q.result === INTERCEPTED ? q.y : clamp(q.y - q.gain, 0, 100); if (q.kind === FIELD_GOAL) return 0; return n && !isKick(n) ? 100 - n.y : q.y; };
    const live = next && !isKick(next) && next.down && !p.scored, x = live ? skyX(next.side, next.y) : null;
    let over = "", top = "", rest = live ? [x, H / 2, 0] : null, route = "", ground = "", chip = "";
    if (live) {
      const goal = next.togo >= next.y ? null : skyX(next.side, next.y - next.togo), aim = goal ?? skyX(next.side, 0);
      over += `<path class="skTogo" d="${pts(V, [[x, 0], [aim, 0], [aim, H], [x, H]], true)}"/><path class="skScrim" d="${band(V, x, .5, 0, H)}"/>` + (goal == null ? "" : `<path class="skFirst" d="${band(V, goal, .5, 0, H)}"/>`);
    }
    seen.forEach((q, j) => {
      const kick = q.kind === FIELD_GOAL, good = kick && q.result === GOOD, a = skyX(q.side, q.y), b = kick ? (q.side ? 120.4 : -.4) : skyX(q.side, finish(q)) + (q.scored === TOUCHDOWN ? (q.side ? 5 : -5) : 0), y = rowY(j), now = q.i === i, air = q.kind === PASS || q.kind === PUNT || kick, bad = q.kind <= SPIKE && (q.result === INTERCEPTED || q.result === FUMBLE_LOST) || kick && !good;
      // A pass or kick rises off the turf. A field goal ends between the uprights, or wide of them.
      const far = Math.abs(a - b), up = !air ? 0 : kick ? 7 : Math.min(11, 2.5 + far * .3), y1 = kick ? H / 2 + (good ? 0 : 5.5) : y, z1 = kick ? 6 : 0, at = u => [a + (b - a) * u, y + (y1 - y) * u, z1 * u + up * 4 * u * (1 - u)];
      const steps = air ? 20 : 1, line = Array.from({ length: steps + 1 }, (_, k) => at(k / steps)), flat = [[a, y], [b, y1]], s = V.P(a, y)[2];
      if (far >= .7) {
        if (now) { over += air ? `<path class="skShade" d="${pts(V, flat)}"/>` : ""; top += `<path class="skCasing" d="${pts(V, line)}"/><path class="skPlay now${move ? " draw" : ""}" pathLength="1" d="${pts(V, line)}"${move ? ` style="--t:${move}ms"` : ""}/>`; }
        else over += `<path class="skPlay${air ? " air" : ""}" stroke-width="${(1.8 * s).toFixed(1)}" d="${pts(V, flat)}"/>`;
      }
      over += `<path class="skStop" d="${disc(V, a, y, (now ? .6 : .45) * (w < 560 ? 1.5 : 1))}"/>`;
      if (bad) over += `<path class="skLost" d="${pts(V, [[b - 1, y1 - 1], [b + 1, y1 + 1]])}${pts(V, [[b + 1, y1 - 1], [b - 1, y1 + 1]])}"/>`;
      if (now) {
        rest = at(1); if (far >= .7) { route = pts(V, line); ground = pts(V, flat); }
        if (q.kind <= SCRAMBLE && !q.scored && !bad && q.gain) { const word = (q.gain > 0 ? "+" : "−") + Math.abs(q.gain); chip = skyChip(V, [b + (b >= a ? 3.4 : -3.4), y, 0], word, q.gain < 0, 14 + word.length * 8); }
      }
    });
    if (rest) { const s = V.P(...rest)[2] * size; top += skyBall(V, `<g transform="scale(${s.toFixed(2)})">${football}</g>`, route, ground, rest, move) + chip; }
    const where = live ? ` Ball on ${next.y === 50 ? "midfield" : `the ${teams[next.y > 50 ? next.side : 1 - next.side].abbr} ${next.y > 50 ? 100 - next.y : next.y}`}, ${["", "1st", "2nd", "3rd", "4th"][next.down]} and ${next.togo >= next.y ? "goal" : next.togo}.` : "";
    return Sky.stage(V, teams, `Field. ${teams[drive.side].abbr} drive, ${seen.length} plays so far.${where}`, over, top);
  }
  // Points on the board: the end zone lights up, cameras flash in the seats, and a banner says who scored.
  function skyCheer(w, plays, i, teams, name) {
    const V = Sky.view("fb", w), p = plays[i], team = teams[p.to], club = clubColor(team), three = p.scored === THREE, safety = p.scored === SAFETY, back = p.scored === DEFENSIVE_TOUCHDOWN || isKick(p), right = p.to === 1, x0 = right ? 110 : 0, c = V.P(x0 + 5, 26.67, 0);
    const title = three ? "Field goal" : safety ? "Safety" : "Touchdown", who = three ? `${p.y + 18} yards` : safety ? "" : back ? "on a return" : p.who >= 0 ? name(p.who) : "";
    const bits = three || safety ? "" : Array.from({ length: 28 }, (_, k) => { const a = k * 2.4, far = 45 + k * 37 % 90; return `<rect class="bit b${k % 3}" x="${(c[0] - 3).toFixed(1)}" y="${(c[1] - 3).toFixed(1)}" width="6" height="${5 + k % 4 * 2}" rx="1" style="--x:${(Math.cos(a) * far * (right ? 1 : -1) - (right ? far * .8 : -far * .8)).toFixed(0)}px;--y:${(Math.sin(a) * V.H * .36).toFixed(0)}px;--r:${k * 97 % 540}deg"/>`; }).join("");
    return `<svg width="${w}" height="${V.H}" viewBox="0 0 ${w} ${V.H}" style="--club:${club}"><path class="glow" d="${Sky.pts(V, [[x0, 0], [x0 + 10, 0], [x0 + 10, 53.33], [x0, 53.33]], true)}"/>${Sky.flashes(V)}${bits}</svg><div class="smBanner" style="--club:${club};--ink:${inkOn(club)}"><b>${title}</b><span>${esc([team.abbr + " +" + p.points, who].filter(Boolean).join(" · "))}</span></div>`;
  }
  function skyTurnover(w, plays, i, teams, what) {
    const V = Sky.view("fb", w), p = plays[i], next = plays[i + 1], team = teams[1 - p.side], club = clubColor(team), at = next ? skyX(next.side, next.y) : skyX(p.side, p.y);
    return `<svg width="${w}" height="${V.H}" viewBox="0 0 ${w} ${V.H}" style="--club:${club}"><path class="pick" d="${Sky.disc(V, at, 26.67, 3.2)}"/></svg><div class="smBanner smTurn" style="--club:${club};--ink:${inkOn(club)}"><b>${what === "int" ? "Interception" : what === "fumble" ? "Fumble" : "Turnover on downs"}</b><span>${esc(team.abbr)} ball</span></div>`;
  }
  function skyCourt(w, plays, i, teams, move, college) {
    const V = Sky.view("bb", w), { pts, disc } = Sky, p = plays[i], X = (side, x) => side ? 94 - x : x, size = clamp(w / 900, .85, 1.2), cross = (x, y, r) => pts(V, [[x - r, y - r], [x + r, y + r]]) + pts(V, [[x + r, y - r], [x - r, y + r]]);
    const shots = plays.slice(0, i + 1).filter(q => q.quarter === p.quarter && (q.kind === "MAKE" || q.kind === "MISS"));
    let over = "", top = ""; const big = w < 560 ? 1.5 : 1;
    for (const q of shots) {
      const [a, b] = shotSpot(q), x = X(q.side, a), now = q === p, club = clubColor(teams[q.side]), s = V.P(x, b)[2];
      over += q.kind === "MAKE" ? `<path class="skMade${now ? " now" : ""}" fill="${club}" d="${disc(V, x, b, (now ? 1.4 : 1.05) * big)}"/>` : `<path class="skMiss" stroke="#fff" stroke-width="${(4.6 * s).toFixed(1)}" d="${cross(x, b, big)}"/><path class="skMiss" stroke="${club}" stroke-width="${(2.4 * s).toFixed(1)}" d="${cross(x, b, big)}"/>`;
    }
    const ball = s => `<g transform="scale(${(s * 1.05).toFixed(2)})"><circle class="hoopBall" r="6.5"/><path class="hoopSeam" d="M-6.5 0h13M0-6.5v13M-4.6-4.6q4 4.6 0 9.2M4.6-4.6q-4 4.6 0 9.2"/></g>`;
    if (p.kind !== "TOV") {
      // The ball leaves the shooter's hands, tops out and drops to the rim. A miss bounces off toward the floor.
      const [a, b] = shotSpot(p), x = X(p.side, a), good = p.points > 0, hx = X(p.side, 5.25), hy = 25, away = p.side ? -1 : 1, up = 3 + Math.hypot(hx - x, hy - b) * .2;
      const line = Array.from({ length: 21 }, (_, k) => { const u = k / 20; return [x + (hx - x) * u, b + (hy - b) * u, 7.5 + 2.5 * u + up * 4 * u * (1 - u)]; });
      if (good) line.push([hx, hy, 7.6]); else line.push([hx + away * 2, hy + 1.2, 11.3], [hx + away * 4, hy + 2.6, 10.4], [hx + away * 6, hy + 4, 7.5]);
      const rest = line.at(-1), flat = line.map(q => [q[0], q[1], 0]);
      top += `<path class="skFlight" d="${pts(V, line)}"/>` + skyBall(V, ball(V.P(...rest)[2] * size), pts(V, line), pts(V, flat), rest, move, 2.6);
      if (good) { const word = "+" + p.points; top += skyChip(V, [hx + away * 6.5, hy, 12.5], word, false, 34); }
    } else top += skyBall(V, ball(V.P(X(p.side, 40), 25, 0)[2] * size), "", "", [X(p.side, 40), 25, 1], 0, 2.6);
    return Sky.stage(V, teams, `Court. ${teams[1].abbr} ${p.score[1]}, ${teams[0].abbr} ${p.score[0]}. ${shots.length} shots so far this period.`, over, top, { look: courtLook(teams[0], college), college });
  }
  function field(w, plays, drive, i, teams, move = 0) {
    if (sky()) return skyField(w, plays, drive, i, teams, move);
    const h = fieldH(w), zone = w / 12, px = v => zone + v / 100 * (w - 2 * zone), spot = (side, y) => side === 1 ? 100 - y : y, p = plays[i], next = plays[i + 1], yd = (w - 2 * zone) / 100, small = w < 560, f = v => v.toFixed(1), color = t => /^#[0-9a-f]{6}$/i.test(t.color || "") ? t.color : "#53667e";
    let out = `<rect class="turf" width="${w}" height="${f(h)}"/>`;
    for (let v = 0; v < 100; v += 10) out += `<rect class="mow" x="${f(px(v))}" width="${f(yd * 5)}" height="${f(h)}"/>`;
    // End zones carry the club's color and nickname.
    for (const [t, x, turn] of [[teams[1], 0, -90], [teams[0], w - zone, 90]]) {
      const word = String(t.name || t.abbr).split(" ").at(-1).toUpperCase(), size = Math.min(zone * .56, h * .86 / (word.length * .66));
      out += `<rect x="${f(x)}" width="${f(zone)}" height="${f(h)}" fill="${color(t)}"/><text class="zone" transform="translate(${f(x + zone / 2)} ${f(h / 2)}) rotate(${turn})" text-anchor="middle" dominant-baseline="central" style="font-size:${f(size)}px;fill:${inkOn(color(t))}">${esc(word)}</text>`;
    }
    for (let v = 0; v <= 100; v += small ? 10 : 5) out += `<line class="${v % 100 ? "yard" : "goal"}" x1="${f(px(v))}" x2="${f(px(v))}" y1="0" y2="${f(h)}"/>`;
    let marks = ""; for (let v = 1; v < 100; v++) if (small ? v % 2 && v % 5 : v % 5) for (const [a, b] of [[4, 5], [h * .4, 5], [h * .6 - 5, 5], [h - 9, 5]]) marks += `M${f(px(v))} ${f(a)}v${b}`;
    out += `<path class="hash" d="${marks}"/>`;
    for (let v = 10; v <= 90; v += 10) { const n = String(v > 50 ? 100 - v : v), size = small ? 13 : clamp(yd * 3, 17, 26); for (const [y, r] of [[h * .13, 180], [h * .87, 0]]) out += `<text class="yardNo" transform="translate(${f(px(v))} ${f(y)}) rotate(${r})" text-anchor="middle" dominant-baseline="central" style="font-size:${f(size)}px;letter-spacing:${f(yd * .5)}px">${n}</text>`; }
    out += `<rect class="edge" x="1.500" y="1.500" width="${w - 3}" height="${f(h - 3)}"/>`.replace(/1\.500/g, "1.5");
    const seen = drive.plays.filter(q => q.i <= i && !isKick(q) && q.kind !== PENALTY), rowY = laneY(w, seen.length);
    const finish = q => { const n = plays[q.i + 1]; if (q.scored === TOUCHDOWN) return 0; if (q.kind <= SPIKE) return q.result === INTERCEPTED ? q.y : clamp(q.y - q.gain, 0, 100); if (q.kind === FIELD_GOAL) return 0; return n && !isKick(n) ? 100 - n.y : q.y; };
    // Where the ball is now, with the ground still to gain.
    const live = next && !isKick(next) && next.down && !p.scored, x = live ? px(spot(next.side, next.y)) : null;
    if (live) {
      const goal = next.togo >= next.y ? null : px(spot(next.side, next.y - next.togo)), aim = goal ?? px(spot(next.side, 0));
      out += `<rect class="togo" x="${f(Math.min(x, aim))}" width="${f(Math.abs(aim - x))}" height="${f(h)}"/><line class="scrim" x1="${f(x)}" x2="${f(x)}" y1="0" y2="${f(h)}"/>` + (goal == null ? "" : `<line class="first" x1="${f(goal)}" x2="${f(goal)}" y1="0" y2="${f(h)}"/>`);
    }
    let ball = live ? [x, h / 2] : null, route = "", chip = "";
    seen.forEach((q, j) => {
      const a = px(spot(q.side, q.y)), b = px(spot(q.side, finish(q))) + (q.scored === TOUCHDOWN || q.kind === FIELD_GOAL ? (q.side ? zone / 2 : -zone / 2) : 0), y = rowY(j), now = q.i === i, air = q.kind === PASS || q.kind === PUNT || q.kind === FIELD_GOAL, bad = q.kind <= SPIKE && (q.result === INTERCEPTED || q.result === FUMBLE_LOST) || q.kind === FIELD_GOAL && q.result !== GOOD;
      const far = Math.abs(a - b), path = `M${f(a)} ${f(y)}` + (air ? `Q${f((a + b) / 2)} ${f(y - Math.min(h * .3, far * .32))} ${f(b)} ${f(y)}` : `L${f(b)} ${f(y)}`);
      if (far >= 2) out += (now ? `<path class="casing" d="${path}"/>` : "") + `<path class="play${air ? " air" : ""}${now ? " now" + (move ? " draw" : "") : ""}" pathLength="1" d="${path}"${now && move ? ` style="--t:${move}ms"` : ""}/>`;
      out += `<circle class="stop${now ? " now" : ""}" cx="${f(a)}" cy="${f(y)}" r="${now ? 3.5 : 2.5}"/>`;
      if (bad) out += `<path class="lost" d="M${f(b - 6)} ${f(y - 6)}l12 12m0 -12l-12 12"/>`;
      if (now) { ball = [b, y]; if (far >= 2) route = path; if (q.kind <= SCRAMBLE && !q.scored && !bad && q.gain) { const s = (q.gain > 0 ? "+" : "−") + Math.abs(q.gain), dir = b >= a ? 1 : -1, wide = 14 + s.length * 8; chip = `<g class="gain${q.gain < 0 ? " loss" : ""}" transform="translate(${f(clamp(b + dir * (13 + wide / 2), wide / 2 + 3, w - wide / 2 - 3))} ${f(y)})"><rect x="${-wide / 2}" y="-10" width="${wide}" height="20" rx="4"/><text text-anchor="middle" dominant-baseline="central">${s}</text></g>`; } }
    });
    out += chip;
    if (ball) out += route && move ? `<g class="fbBall go" style="--t:${move}ms;offset-path:path('${route}')">${football}</g>` : `<g class="fbBall" transform="translate(${f(ball[0])} ${f(ball[1])})">${football}</g>`;
    const where = live ? ` Ball on ${next.y === 50 ? "midfield" : `the ${teams[next.y > 50 ? next.side : 1 - next.side].abbr} ${next.y > 50 ? 100 - next.y : next.y}`}, ${["", "1st", "2nd", "3rd", "4th"][next.down]} and ${next.togo >= next.y ? "goal" : next.togo}.` : "";
    return svg(w, Math.round(h), `Field. ${teams[drive.side].abbr} drive, ${seen.length} plays so far.${where}`, out);
  }

  // ---------- basketball ----------
  // One stored game, event by event. The seconds count from the event before, or from the start of the period.
  function hoopEvents(sim, codes, kinds) {
    const read = k => [...sim[k]].map(c => CODES.get(c)), [k, c, a, w] = ["k", "c", "a", "w"].map(read);
    let quarter = 0, left = 0, end = 0;
    return k.map((code, i) => {
      if (!left) { left = sim.periods[quarter++]; end = quarter > 4 ? 300 : 720; }
      left--; end -= c[i];
      const [side, kind, n] = codes[code];
      return { side, kind: kinds[kind], n, who: a[i], quarter, end, win: w[i] / 90 };
    });
  }
  // Events into plays. A basket and its assist, or a miss with its block and rebound, are one play. Also takes games played by nba-engine.js.
  function hoopJoin(events) {
    const out = [], score = [0, 0];
    let quarter = 0, began = 0, win = null;
    for (const e of events) {
      if (e.quarter !== quarter) { quarter = e.quarter; began = quarter > 4 ? 300 : 720; }
      const { side, kind: what, n, who, end } = e, points = what === "MAKE" ? n : what === "FT" ? n % 10 : 0, last = out.at(-1), same = last && last.quarter === quarter && last.end === end;
      const extra = same && what === "FT" && n >= 10 && n < 20 && last.kind === "MAKE" && last.side === side && !last.free;
      score[side] += points;
      if (same && ["STL", "AST", "BLK", "ORB", "DRB"].includes(what)) last[what] = who;
      else if (extra) { last.free = n; last.points += points; }
      else out.push({ i: out.length, side, to: side, kind: what, n, who, quarter, clock: began, end, points, win: win ?? e.win });
      const p = out.at(-1); p.score = [...score]; p.after = win = e.win; began = end;
    }
    return out;
  }
  function hoopPlays(sim, codes, kinds) { return hoopJoin(hoopEvents(sim, codes, kinds)); }
  const minuteText = clock => Math.floor(clock / 60) + ":" + String(clock % 60).padStart(2, "0");
  function hoopText(p, name) {
    const who = name(p.who), shots = Math.floor(p.n / 10), good = p.n % 10;
    if (p.kind === "MAKE") return `${who} makes a ${p.n === 3 ? "three" : "two"}${p.AST != null ? `, assist by ${name(p.AST)}` : ""}${p.free ? `, fouled and ${p.free % 10 ? "makes" : "misses"} the free throw` : ""}`;
    const board = p.ORB != null ? `, ${name(p.ORB)} keeps it alive` : p.DRB != null ? `, rebound by ${name(p.DRB)}` : "";
    if (p.kind === "MISS") return (p.BLK != null ? `${name(p.BLK)} blocks ${who}'s ${p.n === 3 ? "three" : "shot"}` : `${who} misses a ${p.n === 3 ? "three" : "two"}`) + board;
    if (p.kind === "FT") return shots === 1 ? `${who} ${good ? "makes" : "misses"} the free throw${board}` : `${who} makes ${good} of ${shots} free throws${board}`;
    if (p.kind === "TOV") return p.STL != null ? `${name(p.STL)} steals it from ${who}` : `${who} turns it over`;
    return who;
  }
  // Stretches of three minutes, to jump around the game by.
  function stretches(plays) {
    const out = [];
    for (const p of plays) {
      const part = Math.min(p.quarter > 4 ? 1 : 3, Math.floor(((p.quarter > 4 ? 300 : 720) - p.end) / 180)), top = (p.quarter > 4 ? 300 : 720) - part * 180, last = out.at(-1);
      if (last && last.quarter === p.quarter && last.top === top) last.plays.push(p); else out.push({ quarter: p.quarter, top, low: Math.max(0, top - 180), plays: [p] });
    }
    for (const x of out) { x.points = [0, 1].map(k => sum(x.plays.filter(p => p.side === k).map(p => p.points))); x.score = x.plays.at(-1).score; }
    return out;
  }
  function hoopBox(plays) {
    const box = new Map(), add = (who, stat, v = 1) => { if (who == null) return; if (!box.has(who)) box.set(who, { PTS: 0, REB: 0, AST: 0, "3PM": 0 }); box.get(who)[stat] += v; };
    for (const p of plays) { add(p.who, "PTS", p.points); if (p.kind === "MAKE" && p.n === 3) add(p.who, "3PM"); add(p.AST, "AST"); add(p.ORB ?? p.DRB, "REB"); }
    return box;
  }
  const courtH = w => Math.round(clamp(w * 50 / 94, 170, 470));
  // The simulator knows twos from threes but not where they were taken, so a spot is made up from the play's number. It never changes.
  // Live games (live-page.js) carry the real spot.
  function shotSpot(p) {
    if (p.spot) return p.spot;
    const u = v => { const x = Math.sin((p.i + 1) * 127.1 + p.who * 311.7 + v * 74.7) * 43758.5453; return x - Math.floor(x); };
    if (p.kind === "FT") return [19, 25];
    if (p.n === 3) { const a = (u(1) - .5) * 2.35, r = 25 + u(2) * 2.2; return u(3) < .18 ? [4 + u(4) * 8, u(1) < .5 ? 1.8 : 48.2] : [5.25 + r * Math.cos(a), clamp(25 + r * Math.sin(a), 1.8, 48.2)]; }
    const far = u(3) > .6, r = far ? 8 + u(2) * 11 : 1.5 + u(2) * 5, a = (u(1) - .5) * (far ? 2.7 : 2.4);
    return [5.25 + r * Math.cos(a), 25 + r * Math.sin(a)];
  }
  // Each NBA home floor: [lane and center circle, border, trim, wood]. Colors follow the club's own; no logos are drawn.
  const COURTS = {
    ATL: ["#c8102e", "#1d1d1f", "#fdb927"], BOS: ["#007a33", "#007a33", "#ffffff", "parquet"], BKN: ["#111111", "#111111", "#ffffff", "gray"], CHA: ["#1d1160", "#00788c", "#a1a1a4"],
    CHI: ["#ce1141", "#111111", "#ffffff"], CLE: ["#860038", "#041e42", "#fdbb30"], DAL: ["#00538c", "#002b5e", "#b8c4ca"], DEN: ["#0e2240", "#0e2240", "#fec524"],
    DET: ["#1d42ba", "#1d42ba", "#c8102e"], GS: ["#1d428a", "#1d428a", "#ffc72c", "light"], HOU: ["#ce1141", "#1d1d1f", "#c4ced4"], IND: ["#002d62", "#002d62", "#fdbb30"],
    LAC: ["#0c2340", "#0c2340", "#c8102e", "light"], LAL: ["#552583", "#552583", "#fdb927", "light"], MEM: ["#12173f", "#12173f", "#5d76a9"], MIA: ["#98002e", "#111111", "#f9a01b", "light"],
    MIL: ["#00471b", "#00471b", "#eee1c6"], MIN: ["#0c2340", "#0c2340", "#78be20"], NO: ["#0c2340", "#0c2340", "#b4975a"], NY: ["#006bb6", "#006bb6", "#f58426"],
    OKC: ["#007ac1", "#007ac1", "#ef3b24"], ORL: ["#0077c0", "#111111", "#c4ced4"], PHI: ["#006bb6", "#002b5c", "#ed174c"], PHX: ["#1d1160", "#1d1160", "#e56020"],
    POR: ["#e03a3e", "#111111", "#ffffff"], SAC: ["#5a2d81", "#5a2d81", "#c4ced4"], SA: ["#111111", "#111111", "#c4ced4", "light"], TOR: ["#ce1141", "#111111", "#ffffff"],
    UTAH: ["#3e2680", "#1b0f3b", "#79a3dc"], WSH: ["#c8102e", "#002b5c", "#ffffff"],
  };
  const WOODS = { natural: ["#d9ab72", "#d0a066"], light: ["#e5bf88", "#ddb47b"], gray: ["#b9ab98", "#ae9f8b"], parquet: ["#d3a064", "#bd884e"] };
  // College clubs, and anyone not listed, get a floor in their own color.
  function courtLook(team, college) {
    const [paint, apron, trim, wood = "natural"] = !college && COURTS[team.abbr] || [clubColor(team), clubColor(team), "#ffffff"];
    return { paint, apron, trim, wood };
  }
  // The away team shoots at the right basket all game, so its shots stay on one side.
  function court(w, plays, i, teams, move = 0, college = false) {
    if (sky()) return skyCourt(w, plays, i, teams, move, college);
    const h = courtH(w), sx = w / 94, sy = h / 50, f = v => v.toFixed(1), p = plays[i], X = (side, x) => side ? w - x * sx : x * sx, Y = y => y * sy;
    const look = courtLook(teams[0], college), [wood, grain] = WOODS[look.wood], pad = clamp(w * .042, 12, 30);
    let out = `<rect class="wood" fill="${wood}" width="${w}" height="${h}"/>`;
    if (look.wood === "parquet") {
      const cols = 16, rows = 8, cw = w / cols, ch = h / rows;
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
        const across = (r + c) % 2;
        for (let k = 0; k < 2; k++) out += `<rect class="plank" fill="${grain}" x="${f(c * cw + (across ? k * cw / 2 : 0))}" y="${f(r * ch + (across ? 0 : k * ch / 2))}" width="${f(across ? cw / 4 : cw)}" height="${f(across ? ch : ch / 4)}"/>`;
      }
    } else for (let k = 1; k < 24; k += 2) out += `<rect class="plank" fill="${grain}" y="${f(k * h / 24)}" width="${w}" height="${f(h / 24)}"/>`;
    for (const side of [0, 1]) {
      // Home shoots at the left basket. Both ends are painted in the home club's colors, as on its real floor.
      const d = side ? -1 : 1, x = v => X(side, v), R = college ? 22.15 : 23.75, low = college ? 3.35 : 3, arc = Math.sqrt(R ** 2 - (25 - low) ** 2) + 5.25, key = college ? 6 : 8;
      const three = `M${f(x(0))} ${f(Y(low))}H${f(x(arc))}A${f(R * sx)} ${f(R * sy)} 0 0 ${side ? 0 : 1} ${f(x(arc))} ${f(Y(50 - low))}H${f(x(0))}`;
      out += `<path class="inside" d="${three}Z"/><path class="trim" stroke="${look.trim}" d="${three}"/>`;
      out += `<rect fill="${look.paint}" class="paint" x="${f(Math.min(x(0), x(19)))}" y="${f(Y(25 - key))}" width="${f(19 * sx)}" height="${f(2 * key * sy)}"/><path class="mark" d="M${f(x(0))} ${f(Y(25 - key))}H${f(x(19))}V${f(Y(25 + key))}H${f(x(0))}"/><ellipse class="mark" cx="${f(x(19))}" cy="${f(Y(25))}" rx="${f(6 * sx)}" ry="${f(6 * sy)}"/>`;
      for (const at of [7, 11, 14, 17]) out += `<path class="mark" d="M${f(x(at))} ${f(Y(25 - key))}v${f(-1.1 * sy)}M${f(x(at))} ${f(Y(25 + key))}v${f(1.1 * sy)}"/>`;
      out += `<path class="mark" d="${three}"/><path class="mark" d="M${f(x(5.25))} ${f(Y(21))}A${f(4 * sx)} ${f(4 * sy)} 0 0 ${side ? 0 : 1} ${f(x(5.25))} ${f(Y(29))}"/><path class="board" d="M${f(x(4))} ${f(Y(22))}V${f(Y(28))}"/><circle class="rim" cx="${f(x(5.25))}" cy="${f(Y(25))}" r="${f(Math.max(3, .9 * sx))}"/>`;
      out += `<text class="floor" text-anchor="middle" x="${f(x(38))}" y="${f(Y(46.5))}" style="font-size:${f(clamp(w * .032, 12, 24))}px">${esc(teams[side].abbr)}</text>`;
    }
    out += `<path class="mark" d="M${w / 2} 0V${h}"/><ellipse fill="${look.paint}" cx="${w / 2}" cy="${h / 2}" rx="${f(6 * sx)}" ry="${f(6 * sy)}"/><ellipse class="trim" stroke="${look.trim}" cx="${w / 2}" cy="${h / 2}" rx="${f(6 * sx)}" ry="${f(6 * sy)}"/><ellipse class="mark" cx="${w / 2}" cy="${h / 2}" rx="${f(7 * sx)}" ry="${f(7 * sy)}"/><text class="hub" text-anchor="middle" dominant-baseline="central" x="${w / 2}" y="${h / 2}" style="font-size:${f(3.6 * sx)}px;fill:${inkOn(look.paint)}">${esc(teams[0].abbr)}</text><rect class="dim" width="${w}" height="${h}"/>`;
    const shots = plays.slice(0, i + 1).filter(q => q.quarter === p.quarter && (q.kind === "MAKE" || q.kind === "MISS")), dot = clamp(w * .008, 3.2, 6);
    for (const q of shots) {
      const [a, b] = shotSpot(q), x = X(q.side, a), y = Y(b), now = q === p;
      out += q.kind === "MAKE" ? `<circle class="made${now ? " now" : ""}" fill="${clubColor(teams[q.side])}" cx="${f(x)}" cy="${f(y)}" r="${f(now ? dot * 1.35 : dot)}"/>` : `<path class="missed${now ? " now" : ""}" stroke="${clubColor(teams[q.side])}" d="M${f(x - dot)} ${f(y - dot)}l${f(2 * dot)} ${f(2 * dot)}m0 ${f(-2 * dot)}l${f(-2 * dot)} ${f(2 * dot)}"/>`;
    }
    const ball = `<circle class="hoopBall" r="6.5"/><path class="hoopSeam" d="M-6.5 0h13M0-6.5v13M-4.6-4.6q4 4.600 0 9.200M4.600-4.600q-4 4.600 0 9.200"/>`.replace(/(\d)00\b/g, "$1");
    if (p.kind !== "TOV") {
      const [a, b] = shotSpot(p), x = X(p.side, a), y = Y(b), good = p.points > 0, hx = X(p.side, 5.25), hy = Y(25), up = Math.min(h * .34, 26 + Math.hypot(hx - x, hy - y) * .45), route = `M${f(x)} ${f(y)}Q${f((x + hx) / 2)} ${f(Math.max(8, Math.min(y, hy) - up))} ${f(hx)} ${f(hy)}` + (good ? "" : `q${f((p.side ? -1 : 1) * 14)} -16 ${f((p.side ? -1 : 1) * 24)} 12`), end = good ? [hx, hy] : [hx + (p.side ? -1 : 1) * 24, hy + 12];
      out += `<path class="flight" d="${route}"/>` + (move ? `<g class="fbBall go" style="--t:${move}ms;offset-path:path('${route}')">${ball}</g>` : `<g class="fbBall" transform="translate(${f(end[0])} ${f(end[1])})">${ball}</g>`);
      if (good) { const t = "+" + p.points; out += `<g class="gain" transform="translate(${f(clamp(hx + (p.side ? -34 : 34), 20, w - 20))} ${f(hy - 20)})"><rect x="-17" y="-11" width="34" height="22" rx="4"/><text text-anchor="middle" dominant-baseline="central">${t}</text></g>`; }
    } else out += `<g class="fbBall" transform="translate(${f(X(p.side, 40))} ${f(h / 2)})">${ball}</g>`;
    // The border, with the home club's name along the two baselines.
    const full = String(teams[0].name || teams[0].abbr), nick = full.match(/(Trail Blazers|\S+)$/)?.[0] || full, city = full.slice(0, -nick.length).trim() || nick;
    const end = (word, x, turn) => `<text class="apron" text-anchor="middle" dominant-baseline="central" transform="translate(${f(x)} ${f(h / 2)}) rotate(${turn})" style="font-size:${f(pad * .62)}px;fill:${inkOn(look.apron)}">${esc(word.toUpperCase())}</text>`;
    out = `<rect fill="${look.apron}" width="${w}" height="${h}"/><g transform="translate(${f(pad)} ${f(pad * .55)}) scale(${((w - 2 * pad) / w).toFixed(4)} ${((h - 1.1 * pad) / h).toFixed(4)})">${out}<rect class="mark" x="1" y="1" width="${w - 2}" height="${h - 2}"/></g>${end(nick, pad / 2, -90)}${end(city, w - pad / 2, 90)}<rect class="trim" stroke="${look.trim}" x="1" y="1" width="${w - 2}" height="${h - 2}"/>`;
    return svg(w, h, `Court. ${teams[1].abbr} ${p.score[1]}, ${teams[0].abbr} ${p.score[0]}. ${shots.length} shots so far this period.`, out);
  }

  const clubColor = t => /^#[0-9a-f]{6}$/i.test(t.color || "") ? t.color : "#53667e";
  // White or near-black, whichever reads better on a club's color.
  const inkOn = hex => { const [r, g, b] = [1, 3, 5].map(i => (parseInt(hex.slice(i, i + 2), 16) / 255) ** 2.2); return .2126 * r + .7152 * g + .0722 * b > .22 ? "#17262b" : "#fff"; };
  // Drawn over the field when a play puts points on the board: the ball goes in, then a banner says who scored.
  function cheer(w, plays, drive, i, teams, name) {
    const p = plays[i];
    if (!p.points) return "";
    if (sky()) return skyCheer(w, plays, i, teams, name);
    const h = fieldH(w), zone = w / 12, team = teams[p.to], club = clubColor(team), field = p.scored === THREE, safety = p.scored === SAFETY, back = p.scored === DEFENSIVE_TOUCHDOWN || isKick(p), rows = drive.plays.filter(q => q.i <= i && !isKick(q) && q.kind !== PENALTY).length;
    // The away side drives right. A safety happens in that same end zone, because the other team is backed up there.
    const right = p.to === 1, x = right ? w - zone / 2 : zone / 2, spot = p.side === 1 ? 100 - p.y : p.y, from = zone + spot / 100 * (w - 2 * zone), y0 = back || safety ? h / 2 : laneY(w, rows)(Math.max(0, rows - 1)), y1 = field ? h / 2 - 22 : h / 2, lift = field ? h * .3 : p.kind === PASS && !back ? h * .16 : 0;
    const title = field ? "Field goal" : safety ? "Safety" : "Touchdown", who = field ? `${p.y + 18} yards` : safety ? "" : back ? "on a return" : p.who >= 0 ? name(p.who) : "";
    const bits = field || safety ? "" : Array.from({ length: 28 }, (_, k) => { const a = k * 2.4, far = 45 + k * 37 % 90; return `<rect class="bit b${k % 3}" x="${(x - 3).toFixed(1)}" y="${h / 2 - 3}" width="6" height="${5 + k % 4 * 2}" rx="1" style="--x:${(Math.cos(a) * far * (right ? 1 : -1) - (right ? far * .8 : -far * .8)).toFixed(0)}px;--y:${(Math.sin(a) * h * .42).toFixed(0)}px;--r:${k * 97 % 540}deg"/>`; }).join("");
    const posts = field ? `<path class="posts" d="M${x.toFixed(1)} ${h / 2 + 34}v-22M${(x - 13).toFixed(1)} ${h / 2 - 24}v36h26v-36"/>` : "";
    const ball = safety ? "" : `<g class="fly" style="--x:${(from - x).toFixed(1)}px;--y:${(y0 - y1).toFixed(1)}px"><g class="arc" style="--up:${(-lift).toFixed(1)}px"><g transform="translate(${x.toFixed(1)} ${y1.toFixed(1)})"><ellipse class="ball" rx="9" ry="5.5"/><path class="lace" d="M-4 0h8M-2 -2v4M0 -2v4M2 -2v4"/></g></g></g>`;
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="--club:${club}"><rect class="glow" x="${right ? w - zone : 0}" width="${zone}" height="${h}" rx="8"/>${posts}${bits}${ball}</svg><div class="smBanner" style="--club:${club};--ink:${inkOn(club)}"><b>${title}</b><span>${esc([team.abbr + " +" + p.points, who].filter(Boolean).join(" · "))}</span></div>`;
  }

  // Drawn over the field when the ball changes hands without a score. what: "int", "fumble" or "downs". Each moves differently and is named.
  function turnover(w, plays, i, teams, what) {
    if (sky()) return skyTurnover(w, plays, i, teams, what);
    const p = plays[i], next = plays[i + 1], team = teams[1 - p.side], club = clubColor(team), h = fieldH(w), zone = w / 12;
    const at = (side, y) => zone + (side === 1 ? 100 - y : y) / 100 * (w - 2 * zone), x0 = at(p.side, p.y), x = next ? at(next.side, next.y) : x0, y = h / 2 + h * .26;
    const ball = `<ellipse class="ball" rx="9" ry="5.5"/><path class="lace" d="M-4 0h8M-2 -2v4M0 -2v4M2 -2v4"/>`, f = v => v.toFixed(1);
    const art = what === "int" ? `<circle class="pick" cx="${f(x)}" cy="${f(y)}" r="17"/><g class="fly" style="--x:${f(x0 - x)}px;--y:0px"><g class="arc" style="--up:${f(-h * .3)}px"><g transform="translate(${f(x)} ${f(y)})">${ball}</g></g></g>`
      : what === "fumble" ? `<g transform="translate(${f(x)} ${f(y)})"><g class="loose" style="--x:${f(x0 - x || 28)}px;--drop:${f(-h * .34)}px"><g class="spin">${ball}</g></g></g>`
      : `<path class="wall" d="M${f(x)} ${f(h * .12)}V${f(h * .88)}"/>${[0, 1, 2, 3].map(k => `<circle class="try" cx="${f(x + (p.side === 1 ? 1 : -1) * (58 - k * 14))}" cy="${f(y)}" r="5" style="--n:${k}"/>`).join("")}`;
    const title = what === "int" ? "Interception" : what === "fumble" ? "Fumble" : "Turnover on downs";
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="--club:${club}">${art}</svg><div class="smBanner smTurn" style="--club:${club};--ink:${inkOn(club)}"><b>${title}</b><span>${esc(team.abbr)} ball</span></div>`;
  }

  // ---------- page ----------
  let onHub = null;
  let root, load, changed, schedule = () => [], scores = null, nowSlot = null, resize, renew = null, firstTd = null, news = null, prices = null, openers = null, hurt = null, dayLine = null, hub = null, gameLog = null, holding = null, timer = null, hold = 0, clean = null;
  const files = new Map(), loaded = new Map(), charts = new Map();
  const fresh = () => ({ league: "nfl", game: null, tab: "game", player: null, stat: null, mode: null, side: "home", target: "margin", sim: 0, at: 0, speed: 1, line: null, record: "all", open: new Set(), top: "games", wa: null, wh: null, wn: false, prop: "all", day: null, slot: null, list: "day", slant: "up", where: "all", team: "all", sure: "all", sort: "edge", only: "all", row: null, basis: "raw" });
  let st = fresh();
  const NFL_CLUBS = { ARI: "Arizona Cardinals", ATL: "Atlanta Falcons", BAL: "Baltimore Ravens", BUF: "Buffalo Bills", CAR: "Carolina Panthers", CHI: "Chicago Bears", CIN: "Cincinnati Bengals", CLE: "Cleveland Browns", DAL: "Dallas Cowboys", DEN: "Denver Broncos", DET: "Detroit Lions", GB: "Green Bay Packers", HOU: "Houston Texans", IND: "Indianapolis Colts", JAX: "Jacksonville Jaguars", KC: "Kansas City Chiefs", LA: "Los Angeles Rams", LAC: "Los Angeles Chargers", LV: "Las Vegas Raiders", MIA: "Miami Dolphins", MIN: "Minnesota Vikings", NE: "New England Patriots", NO: "New Orleans Saints", NYG: "New York Giants", NYJ: "New York Jets", PHI: "Philadelphia Eagles", PIT: "Pittsburgh Steelers", SEA: "Seattle Seahawks", SF: "San Francisco 49ers", TB: "Tampa Bay Buccaneers", TEN: "Tennessee Titans", WAS: "Washington Commanders" };
  const TABS = [["report", "Report"], ["game", "Game"], ["yours", "Your run"], ["replay", "Replay"], ["box", "Box score"], ["why", "Why"]];
  async function get(name, league = st.league) {
    const path = league + "/" + name;
    // New runs replace these files, so a page left open asks again after five minutes.
    if (Date.now() - (loaded.get(path) || 0) > 3e5) { files.delete(path); loaded.set(path, Date.now()); }
    if (!files.has(path)) files.set(path, Promise.resolve(load(name, league)).catch(e => { throw Object.assign(new Error(e.message), { missing: true }); }).then(d => { if (!d || d.schema !== SCHEMA) throw new Error("This page doesn't understand that file yet."); return d; }).catch(e => { files.delete(path); throw e; }));
    return files.get(path);
  }
  // The price files the page on screen was drawn with: where each came from, and when it was read.
  let priced = new Map();
  // The games on this page whose edges are hidden, because DraftKings took them down or moved their line since the model last ran them: { game: held }.
  let watched = [];
  const holdsOf = async metas => new Map((await Promise.all(metas.map(async m => [m.game, holding ? await holding(leagueOf(m), m).catch(() => null) : null]))).filter(([, h]) => h));
  const sameHolds = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
  async function holdsFor(files) {
    const holds = await holdsOf(files.map(d => d.meta));
    watched = [files.map(d => d.meta), holds];
    return holds;
  }
  const heldNote = (files, holds) => { const l = files.filter(d => holds.has(d.meta.game)); return l.length ? `<p class="smAlert"><b>${l.length === 1 ? "One game is" : `${l.length} games are`} left out until the model reruns ${l.length === 1 ? "it" : "them"} again.</b> ${l.map(d => `${esc(d.meta.away.abbr)} at ${esc(d.meta.home.abbr)}: ${esc(GameHold.text(d.meta, holds.get(d.meta.game)))}.`).join(" ")} That usually means news the model doesn't have yet.</p>` : ""; };
  const picksFile = name => `../picks/${st.league}/${name}`;   // saved picks sit next to the simulations, in data/picks
  const stamp = m => `<p class="smFoot">As of ${esc(when(m.as_of))} · ${m.sims.toLocaleString()} sims</p>`;
  // A titled box whose chart is drawn once its width is known.
  function chart(id, title, make, foot, o = {}) {
    charts.set(id, make);
    return `<section class="smCard ${o.cls || ""}"><h2>${esc(title)}</h2>${o.lead ? `<p class="smLead">${o.lead}</p>` : ""}${o.key || ""}<div class="smChart" data-chart="${id}"></div>${o.after || ""}<details data-fold="${id}" ${st.open.has(id) ? "open" : ""}><summary>Show as a table</summary><div data-table="${id}"></div></details>${foot}</section>`;
  }
  const tableHtml = (head, rows) => `<table><thead><tr>${head.map(x => `<th scope="col">${esc(x)}</th>`).join("")}</tr></thead><tbody>${rows.map(x => `<tr><th scope="row">${esc(x[0])}</th>${x.slice(1).map(v => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  function paint() {
    for (const el of root.querySelectorAll("[data-chart]")) {
      const make = charts.get(el.dataset.chart), w = Math.floor(el.clientWidth);
      if (!make || !w) continue;
      const c = make(w), t = root.querySelector(`[data-table="${el.dataset.chart}"]`);
      el.innerHTML = c.svg;
      if (t) t.innerHTML = tableHtml(c.head, c.table);
    }
  }
  const key = (...items) => `<div class="smKey">${items.map(([c, t]) => `<span><i class="${c}"></i>${esc(t)}</span>`).join("")}</div>`;
  const byText = (v, home, away) => Math.abs(v) < .05 ? "Even" : `${v > 0 ? home : away} by ${Math.abs(v) % 1 ? Math.abs(v).toFixed(1) : Math.abs(v)}`;
  const badge = t => `<i class="smBadge" style="background:${clubColor(t)}">${esc(t.abbr)}</i>`;
  const sampleBar = on => on ? `<p class="smSample" role="note"><b>Sample data.</b> These teams, players and lines are made up, so you can judge the page. Don't bet on them.</p>` : "";

  // ---------- weeks and days ----------
  // Every NFL week and NBA day has a tab: those with saved games, the one being played and the next one. They follow the site's
  // schedule and the clock, so a new tab appears by itself. A tab's key is also its address, like 2026-wk17 or 2026-12-26.
  const SLOT = /^\d{4}-(wk\d\d|\d\d-\d\d)$/, LONG = { nfl: 4, nba: 3 };   // hours until a game without a result counts as over
  const weekKey = (season, week) => `${season}-wk${String(week).padStart(2, "0")}`;
  const slotOf = g => isNba(g) ? dayKey(g.kickoff) : weekKey(g.season, g.week);
  function fromSchedule(g, league) {
    const t = Date.parse(g.startUtc), s = g.statusName || "", at = new Date(t), final = /^STATUS_FINAL/.test(s), off = /POSTPONED|CANCEL/.test(s);
    return { espn: String(g.id), kickoff: g.startUtc, tbd: !!g.timeTbd || g.statusText === "TBD", off, final, live: !final && !off && !/SCHEDULED/.test(s), text: g.statusText || "", home: g.home, away: g.away,
      slot: league === "nba" ? dayKey(t) : weekKey(at.getUTCFullYear() - (at.getUTCMonth() < 2 ? 1 : 0), g.week) };
  }
  // Which tabs to show and which one opens first. now: the first with a game still to finish. games: the saved rows, all: the schedule.
  function slotsOf(ix, all, league, time = Date.now()) {
    const saved = new Set([...Object.keys(ix.past || {}), ...ix.games.map(slotOf)]), left = new Set(), coming = new Set(all.map(g => g.slot)), known = new Set(all.map(g => g.espn));
    const open = (t, over) => !over && Date.parse(t) + LONG[league] * 36e5 > time;
    for (const g of all) if (open(g.kickoff, g.final || g.off) || g.live) left.add(g.slot);
    for (const g of ix.games) if (!known.has(String(g.espn)) && open(g.kickoff)) left.add(slotOf(g));
    const now = [...left].sort()[0] ?? [...saved].sort().at(-1) ?? null, today = league === "nba" ? dayKey(time) : now, from = today > now ? today : now;
    // Past midnight a late game can keep yesterday's tab open, so today's games and the day after both get theirs too.
    const next = [...coming].sort().find(k => k > from);
    return { now, keys: [...new Set([...saved, now, coming.has(from) ? from : null, now ? next : null].filter(Boolean))].sort() };
  }
  const ROUNDS = { 19: "Wild Card", 20: "Divisional", 21: "Conference", 22: "Super Bowl" };
  // How a sentence names a week: the playoffs go by their rounds, not by 19 to 22.
  const weekSaid = n => ({ 19: "the Wild Card round", 20: "the Divisional round", 21: "the Conference round", 22: "the Super Bowl" })[n] || `week ${n}`;
  function slotName(k) {
    const week = k.match(/wk(\d+)$/);
    if (week) return ROUNDS[+week[1]] || `Week ${+week[1]}`;
    return k === dayKey(Date.now() + 864e5) ? "Tomorrow" : dayName(k);
  }
  // The top of each page, laid out like a league's page under Scores: the dark bar, the strip of weeks or days, then the title.
  const dayText = (k, o) => new Date(k + "T12:00").toLocaleDateString("en-US", o), longDay = k => dayText(k, { weekday: "long", month: "long", day: "numeric" }), shortDay = k => dayText(k, { month: "short", day: "numeric" }), weekday = k => dayText(k, { weekday: "short" });
  const titleHtml = (title, note, extra = "") => `<div class="smTitle"><div><h1>${esc(title)}</h1><p>${esc(note)}</p></div>${extra ? `<p>${extra}</p>` : ""}</div>`;
  function railHtml(keys, pick, text) {
    const at = keys.indexOf(pick), step = (to, sign, name) => `<button type="button" class="step" aria-label="${name}" ${to ? `data-step="${to}"` : "disabled"}>${sign}</button>`;
    return `<div class="smRail" role="group" aria-label="${st.league === "nba" ? "Day" : "Week"}">${step(keys[at - 1], "‹", "Earlier")}<div class="smSlots">${keys.map(k => { const [top, sub] = text(k); return `<button type="button" data-slot="${k}" aria-pressed="${k === pick}"><b>${esc(top)}</b><small>${esc(sub)}</small></button>`; }).join("")}</div>${step(keys[at + 1], "›", "Later")}</div>`;
  }
  // The betting lists share a row of tabs. The games list and the track record have their own place in the site's tab bar.
  const LEADERS_TAB = false;  // hidden for now at Dean's ask; the page and its address still work
  const onBoard = () => st.top === "plays" && !st.day;
  const topBar = () => `<div class="smTop"><div>${["games", "record", "whatif"].includes(st.top) || st.top === "script" && scriptAtDesk() ? "" : `<div class="smTabs main" role="group" aria-label="Lines">${[["plays", "Board"], ["openers", "Openers"], ["matchups", "Matchups"], ...(scriptFor() && !scriptAtDesk() ? [["script", "Game script"]] : []), ...(LEADERS_TAB ? [["lists", "Leaders"]] : [])].map(([k, t]) => `<button type="button" data-top="${k}" ${(st.top === "plays" && !onBoard() ? "lists" : st.top) === k ? 'aria-current="page"' : ""}>${t}</button>`).join("")}</div>`}${onBoard() || LAYOUT && ["openers", "matchups"].includes(st.top) ? "" : `<div class="smLeague" role="group" aria-label="League">${[["nfl", "NFL"], ["nba", "NBA"]].map(([k, t]) => `<button type="button" data-league="${k}" aria-pressed="${st.top !== "whatif" && st.league === k}">${t}</button>`).join("")}${["games", "whatif"].includes(st.top) && whatifFor(st.league) ? `<button type="button" data-top="whatif" aria-pressed="${st.top === "whatif"}">Build a Line</button>` : ""}</div>`}</div></div>`;
  // The saved row of a game, also when it has left the main list.
  async function findRow(ix, id) {
    const here = ix.games.find(g => g.game === id), key = here ? null : Object.keys(ix.past || {}).find(k => ix.past[k].includes(id));
    return here || (key ? (await get(`lists/${key}.json`)).games.find(g => g.game === id) : undefined);
  }
  async function gamesHtml(ix) {
    // Reports on finished games. They can also know a final score before the site's schedule does.
    const reports = ix.sample ? new Map() : new Map((await get("reports/index.json").catch(() => null))?.games?.map(r => [String(r.espn), r]));
    const settle = g => { const f = reports.get(g.espn)?.final; return f && !g.final ? { ...g, final: true, live: false, text: f.overtime ? "Final/OT" : "Final", home: { ...g.home, score: f.home }, away: { ...g.away, score: f.away } } : g; };
    const all = ix.sample ? [] : schedule(st.league).map(g => settle(fromSchedule(g, st.league))), slots = slotsOf(ix, all, st.league);
    if (!slots.now) return `<p class="smNote">No simulated games yet.</p>`;
    nowSlot = slots.now;
    const pick = slots.keys.includes(st.slot) ? st.slot : slots.now, old = ix.past?.[pick] ? (await get(`lists/${pick}.json`)).games : [];
    const byId = new Map(all.map(g => [g.espn, g])), rows = new Map([...old, ...ix.games.filter(g => slotOf(g) === pick)].map(g => [String(g.espn), g]));
    const list = [...rows.values()].map(g => ({ g, real: byId.get(String(g.espn)) }));
    for (const real of all) if (real.slot === pick && !rows.has(real.espn)) list.push({ real });
    list.sort((a, b) => (a.g || a.real).kickoff.localeCompare((b.g || b.real).kickoff));
    const done = list.filter(x => x.g && x.real?.final && !tied(x.real)), right = done.filter(x => rightWinner(x.g, x.real)).length, missing = list.filter(x => !x.g && !x.real.final && !x.real.live && !x.real.off).length;
    const lead = done.length ? `Right winner in <b>${right} of ${done.length}</b> finished ${done.length === 1 ? "game" : "games"}` : "";
    // Games on each tab, counted from the schedule and the saved rows together.
    const count = k => new Set([...all.filter(g => g.slot === k).map(g => g.espn), ...ix.games.filter(g => slotOf(g) === k).map(g => String(g.espn))]).size || ix.past?.[k]?.length || 0;
    const nba = st.league === "nba", title = nba ? longDay(pick) : `NFL ${slotName(pick)}`, games = n => `${n} ${n === 1 ? "game" : "games"}`;
    const wait = missing ? `<p class="smNote">${missing === 1 ? "One game isn't" : `${missing} games aren't`} simulated yet. ${st.league === "nba" ? "An NBA game is simulated once its betting line is out, usually on the day of the game." : "NFL games are first simulated about a week before kickoff."}</p>` : "";
    const sims = list.find(x => x.g)?.g.sims, waiting = list.some(x => x.g && !x.real?.final && !x.real?.live);
    return `${railHtml(slots.keys, pick, k => nba ? [shortDay(k), `${k === dayKey(Date.now()) ? "Today" : weekday(k)}, ${count(k)}`] : [slotName(k).replace("Week", "Wk"), games(count(k))])}${titleHtml(title, `${nba ? "NBA " : ""}Game Simulator, ${games(list.length)}`, lead)}${wait}<div class="smGames">${list.map(x => gameRow(x.g, x.real, reports.has(String((x.g || x.real).espn)))).join("")}</div>${waiting ? `<p class="smNote">Games that haven't started show the average score and the fair price to win, from ${sims.toLocaleString()} sims of that game.</p>` : ""}${done.length ? `<p class="smNote">A green box means we picked the right winner, and a red one means we didn't. Finished games show the final score, with the average score we had before the game next to it.</p>` : ""}`;
  }
  const tied = real => real.home.score === real.away.score, rightWinner = (g, real) => !tied(real) && (g.win.home > g.win.away) === (real.home.score > real.away.score);
  // One game in the list. g: our saved row, real: the same game in the site's schedule. Either can be missing.
  function gameRow(g, real, report = false) {
    const x = g || real, score = real && (real.final || real.live), tenth = v => +v.toFixed(1), ours = g && `${esc(byText(tenth(tenth(g.score[0]) - tenth(g.score[1])), g.home.abbr, g.away.abbr))}, total ${tenth(tenth(g.score[0]) + tenth(g.score[1]))}`;   // from the two scores in the row, so they always add up
    const time = real?.tbd && !g ? "Time not set" : when(x.kickoff), status = real?.off ? "Postponed" : real?.final ? /OT/.test(real.text) ? "Final, overtime" : "Final" : real?.live ? `<b class="live">${esc(real.text || "Live")}</b>` : "Scheduled";
    const lost = w => real?.final && real[w].score < real[w === "home" ? "away" : "home"].score;
    const team = (w, i) => `<span class="smTeam${lost(w) ? " beaten" : ""}"><i style="background:${clubColor(x[w])}"></i><b>${esc(x[w].name)}</b><span>${g ? num(g.score[1 - i]) : ""}</span><strong>${score ? real[w].score : g ? px(g.win[w], g.win[w === "home" ? "away" : "home"]) : ""}</strong></span>`;
    const verdict = g && real?.final && !tied(real) ? rightWinner(g, real) ? "hit" : "miss" : "";   // a tie is neither
    const meta = !g ? score ? "Not simulated before the game" : real.off ? "" : "Not simulated yet" : real?.final ? `<b class="${verdict}">${{ hit: "✓ Right winner", miss: "✗ Wrong winner" }[verdict] || "Tie"}</b> · we had ${ours}${report ? " · see the report" : ""}` : score ? `We had ${ours}` : `${ours} · ${g.lineups ? "starting lineups in · " : ""}as of ${esc(when(g.as_of))}`;
    const inside = `<span class="smWhen"><span>${status}</span><span>${esc(time)}</span></span>${["away", "home"].map(team).join("")}${meta ? `<span class="smMeta">${meta}</span>` : ""}`;
    return g ? `<button type="button" class="smGame ${verdict}" data-game="${esc(g.game)}"${report ? ' data-open="report"' : ""}>${inside}</button>` : `<div class="smGame none">${inside}</div>`;
  }
  // Results come from the site's schedule, which its own score check keeps fresh. Redraws the list when a score on it changed.
  async function refresh() {
    if (root && await newPrices()) return draw();
    // A page of edges left open looks again whether a line has jumped.
    if (root && watched[0]?.length) {
      const mine = watched, now = await holdsOf(mine[0]);
      if (mine === watched && !sameHolds(mine[1], now)) draw();
      return;
    }
    if (!root || !scores || st.top !== "games" || st.game) return;
    const league = st.league, slot = st.slot || nowSlot, now = Date.now(), seen = () => JSON.stringify(schedule(league).filter(g => ids.has(g.id)).map(g => [g.statusName, g.statusText, g.home.score, g.away.score]));
    const games = schedule(league).filter(g => fromSchedule(g, league).slot === slot && Date.parse(g.startUtc) <= now), ids = new Set(games.map(g => g.id)), before = seen();
    if (!games.length) return;
    await scores(league, games);
    if (seen() !== before && st.top === "games" && !st.game && st.league === league) draw();
  }
  // As one tab of the game's preview, news, odds and scorers are left to the other tabs.
  function gameHtml(d, first, rep, costs = null, x = null, holds = new Map()) {
    const lean = !!shared, m = d.meta, H = m.home.abbr, A = m.away.abbr, foot = stamp(m), s = d.margin.line, t = d.total.line, cover = s && { over: s.over, push: s.push, under: Math.max(0, 1 - s.over - s.push) }, tot = t && { over: t.over, push: t.push, under: Math.max(0, 1 - t.over - t.push) };
    const tile = (label, value, note) => `<div><small>${esc(label)}</small><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`;
    const nba = isNba(m), best = p => p.over >= p.under, spreadName = v => v === 0 ? "pick 'em" : `${v > 0 ? H : A} −${Math.abs(v)}`;
    const names = new Map(d.players.map(p => [p.id, p])), quarters = ["Q1", "Q2", "Q3", "Q4", "H1", "H2"];
    if (lean) first = costs = x = null;   // those have their own tabs
    return `<section class="smCard"><h2>Fair price to win</h2><div class="smWin" role="img" aria-label="${esc(`${m.away.name} ${pct(d.win.away)}, ${m.home.name} ${pct(d.win.home)}, tie ${pct(d.win.tie)}`)}"><span class="away" style="flex:${d.win.away}"></span>${d.win.tie > .002 ? `<span class="tie" style="flex:${d.win.tie}"></span>` : ""}<span class="home" style="flex:${d.win.home}"></span></div><div class="smWinText"><span><i class="k away"></i>${esc(A)} ${px(d.win.away, d.win.home)}</span>${d.win.tie >= .005 ? `<span>Tie ${pct(d.win.tie)}</span>` : ""}<span><i class="k home"></i>${esc(H)} ${px(d.win.home, d.win.away)}</span></div>
    <div class="smTiles">${tile("Middle score", `${d.score.away.q[2]}–${d.score.home.q[2]}`, `${A}–${H}`)}${!lean && !nba && s && !bookLinesHtml(costs, A, H) ? tile("Spread", spreadName(s.value), "the book's line") : ""}${!lean && !nba && t && !bookLinesHtml(costs, A, H) ? tile("Total", t.value, "the book's line") : ""}${nba && cover ? tile("Spread", best(cover) ? odds(betAt(cover.over, cover.under)) : odds(betAt(cover.under, cover.over)), `or better on ${best(cover) ? spreadName(s.value).startsWith(H) ? `${H} −${Math.abs(s.value)}` : `${H} +${Math.abs(s.value)}` : s.value > 0 ? `${A} +${s.value}` : s.value < 0 ? `${A} −${Math.abs(s.value)}` : A}${cover.push ? `, push ${pct(cover.push)}` : ""}`) : ""}${nba && tot ? tile("Total", best(tot) ? odds(betAt(tot.over, tot.under)) : odds(betAt(tot.under, tot.over)), `or better on ${best(tot) ? "over" : "under"} ${t.value}${tot.push ? `, push ${pct(tot.push)}` : ""}`) : ""}${tile("Overtime", pct(d.win.overtime), "of sims")}</div>${nba && (s || t) ? `<p class="smNote">Spread and Total show the worst odds that break even on the side the simulator leans to, from its own chance. It has not been shown to beat the book.</p>` : ""}${!rep && Date.now() < Date.parse(m.kickoff) ? gameNews(d) : ""}${!lean && !rep && canRun(d) ? `<div class="smRun"><button type="button" class="smGo" data-run="1">Run your own game</button><span>Play it once and see how it ends for you.</span></div>` : ""}${foot}</section>
    ${!lean && !rep && Date.now() < Date.parse(m.kickoff) ? `<div data-news></div>` : ""}
    ${first && !lean ? `<section class="smCard ftSection">${firstTd.section(first, d, costs)}</section>` : ""}
    ${!lean && bookLinesHtml(costs, A, H) ? `<section class="smCard">${bookLinesHtml(costs, A, H)}</section>` : ""}
    ${!lean && !nba && !first && scorersHtml(d, costs) ? `<section class="smCard">${scorersHtml(d, costs)}</section>` : ""}
    ${!lean && nba && firstsHtml(d, costs) ? `<section class="smCard">${firstsHtml(d, costs)}${foot}</section>` : ""}
    ${x ? matchupCard(d, x) : ""}${lean ? "" : `${d.absent ? absentCard(d, foot) : ""}${d.stakes ? stakesCard(d, foot) : ""}${d.profile ? profileCard(d, foot) : ""}`}<div class="smGrid">${chart("margin", "Winning margin", w => histogram(w, d.margin, { title: "Winning margin", line: s?.value, lineLabel: s && `Spread: ${spreadName(s.value)}`, classes: { over: "home", under: "away", push: "push" }, say: v => v === 0 ? "Tie" : `${v > 0 ? H : A} ${Math.abs(v)}`, unit: "Margin" }), foot, { lead: s ? `To cover: ${esc(H)} ${px(s.over, cover.under)}, ${esc(A)} ${px(cover.under, s.over)}` : `Middle result: ${esc(byText(d.margin.q[2], H, A))}.`, key: key(["away", `${A} ${s ? "covers" : "side"}`], ["home", `${H} ${s ? "covers" : "side"}`]) })}
    ${chart("total", "Total points", w => histogram(w, d.total, { title: "Total points", line: t?.value, lineLabel: t && `Total: ${t.value}`, unit: "Points" }), foot, { lead: t ? `Over ${t.value} ${px(t.over, tot.under)}, under ${px(tot.under, t.over)}` : `Middle result: ${d.total.q[2]}.`, key: t ? key(["under", "Under"], ["over", "Over"]) : "" })}
    ${chart("joint", "Score map", w => heatmap(w, d.joint, H, A, m.sims, [d.score.home.q[2], d.score.away.q[2]]), foot, { lead: "The stronger the color, the more likely the score. The dot is the middle score, and the dashed line is a tie." })}
    <section class="smCard"><h2>Points by quarter</h2><table><thead><tr><th scope="col">Average</th>${quarters.map(q => `<th scope="col">${{ H1: "1st half", H2: "2nd half" }[q] || q}</th>`).join("")}</tr></thead><tbody>${["away", "home"].map(w => `<tr><th scope="row">${esc(m[w].abbr)}</th>${quarters.map(q => `<td>${num(d.periods[q][w].mean)}</td>`).join("")}</tr>`).join("")}</tbody></table>
    <h2 class="gap">Team totals</h2><table><thead><tr><th scope="col">Middle half of sims</th><th scope="col">${esc(A)}</th><th scope="col">${esc(H)}</th></tr></thead><tbody>${(isNba(m) ? ["FGA", "3PA", "3PM", "FTA", "REB", "AST", "TOV", "STL", "BLK"] : ["PLAYS", "FD", "PASSY", "ATT", "RUSHY", "RUSH", "SACK", "TO"]).map(k => `<tr><th scope="row">${STAT[k]}</th>${["away", "home"].map(w => { const q = d.team[w][k].q; return `<td>${q[1]}–${q[3]}</td>`; }).join("")}</tr>`).join("")}</tbody></table>${foot}</section>
    ${isNba(m) && !lean ? outCard(d, foot) : ""}${!lean && Date.now() < Date.parse(m.kickoff) && d.players.some(p => Object.values(p.stats).some(x => x.line)) ? aboveCard([d], foot, new Map([[m.game, costs]]), null, holds) : ""}</div>`;
  }
  // Who is missing, with the minutes he has been playing, so it's clear whose absence matters.
  function outCard(d, foot, most = Infinity) {
    const m = d.meta, short = Number.isFinite(most), by = o => short ? o.per_game || 0 : o.minutes, minutes = o => by(o) >= 1 ? `${by(o)} min` : "—";
    return `<section class="smCard wide"><h2>Who's out</h2><p class="smLead">${m.lineups ? "Both starting lineups are in, and this run uses them." : "Starting lineups aren't announced yet. The last run before the game uses them."}</p><div class="smTwo">${["away", "home"].map(w => { const list = m.out.filter(o => o.team === w), row = o => `<p><span>${esc(o.name)}<small>${esc([o.status, o.injury].filter(Boolean).join(", "))}</small></span><b>${minutes(o)}</b></p>`, top = short ? [...list].sort((a, b) => by(b) - by(a)) : list; return `<div><h3>${esc(m[w].name)}</h3>${top.slice(0, most).map(row).join("") || "<p>Nobody listed</p>"}${top.length > most ? `<details data-fold="outs-${w}"><summary>${top.length - most} more out</summary>${top.slice(most).map(row).join("")}</details>` : ""}</div>`; }).join("")}</div><p class="smNote">Minutes are his average ${short ? "in the games he played this season" : "over the team's last five games"}.</p>${foot}</section>`;
  }
  // NFL: who is missing, for how long, and what the team's games with and without him looked like. History only, never a forecast.
  function absentCard(d, foot, most = Infinity) {
    const m = d.meta, few = 3, count = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`, wins = r => r[0] + "–" + r[1] + (r[2] ? "–" + r[2] : "");
    const cause = x => x.status + (x.injury ? ` (${/^personal/i.test(x.injury) ? "personal reasons" : x.injury.toLowerCase()})` : "");
    const gone = x => !x.missed ? `Played in ${weekSaid(x.last_week)}, the team's last game` : `Missed the last ${x.missed === 1 ? "game" : `${x.missed} games`}, last played in ${weekSaid(x.last_week)}`;
    const row = (label, x, f) => `<tr><th scope="row">${label}</th><td>${f(x.with)}</td><td>${f(x.without)}</td></tr>`;
    // Teammates whose work changed. The first number is with him, the second without.
    const teammates = x => { const w = x.work, l = w?.moved || []; return !l.length ? "" : `<table class="smMates"><thead><tr><th scope="col">${w.stat === "carries" ? "Carries" : "Targets"} a game</th><th scope="col">With him</th><th scope="col">Without</th></tr></thead><tbody>${l.map(t => `<tr><th scope="row">${esc(t.name)}</th><td>${num(t.with)}<small>${count(t.with_games, "game")}</small></td><td>${num(t.without)}<small>${count(t.without_games, "game")}</small></td></tr>`).join("")}</tbody></table>`; };
    const player = x => {
      const a = x.with, b = x.without, defense = ["DL", "LB", "DB"].includes(x.group), score = defense ? "allowed" : "points", what = defense ? "points allowed" : "points scored";
      const notes = [b && b.games < few ? `Only ${count(b.games, "game")} without him, so this says very little.` : "", b && x.other_qb ? `${x.other_qb === b.games ? (b.games === 1 ? "That game" : "All of those games") : `${x.other_qb} of those ${b.games} games`} also had a different starting quarterback.` : "", x.neither ? `${count(x.neither, "game")} he only played a small part of ${x.neither === 1 ? "isn't" : "aren't"} counted.` : ""].filter(Boolean).join(" ");
      return `<li><p class="smOutName"><b>${esc(x.name)}</b> <span>${esc(x.pos)}, usually plays ${pct(x.usual)} of snaps${x.work?.own ? ` and gets ${num(x.work.own)} ${x.work.stat} a game` : ""}</span></p><p>${esc(cause(x))}. ${gone(x)}.</p>
      ${b ? `<p>Team without him: <b>${wins(b.record)}</b>, ${num(b[score])} ${what} a game. With him: <b>${wins(a.record)}</b>, ${num(a[score])}.</p><details data-fold="out-${esc(x.id)}"><summary>${x.work?.moved?.length ? "Who got his work, and more" : "More on those games"}</summary>${teammates(x)}<table class="smMates"><thead><tr><th scope="col">Team</th><th scope="col">With him<small>${count(a.games, "game")}</small></th><th scope="col">Without<small>${count(b.games, "game")}</small></th></tr></thead><tbody>${row("Points scored", x, y => num(y.points))}${row("Points allowed", x, y => num(y.allowed))}${row(defense ? "Yards allowed per play" : "Yards per play", x, y => num(y.yards_per_play))}${defense ? "" : row("Plays that were passes", x, y => pct(y.pass_share))}</tbody></table>${notes ? `<p class="smNote">${notes}</p>` : ""}</details>` : `<p>The team hasn't played without him this season, so there is nothing to compare.</p>`}</li>`;
    };
    // What this run already does about it: teammates at the same position whose snaps moved.
    const shifts = w => { const out = new Set(d.absent[w].players.filter(x => x.work).map(x => x.group)), l = d.players.filter(p => p.team === w && out.has(p.pos) && p.snap_share && p.p_play >= .5 && Math.abs(p.snap_share.projected - p.snap_share.recent) >= .05).sort((a, b) => (b.snap_share.projected - b.snap_share.recent) - (a.snap_share.projected - a.snap_share.recent)); return l.length ? `<h4>Snaps in this simulation, against lately</h4>${l.map(p => `<p class="smShift"><span>${esc(p.name)}<small>${esc(p.pos)}</small></span><b>${pct(p.snap_share.recent)} → ${pct(p.snap_share.projected)}</b></p>`).join("")}` : ""; };
    const team = w => { const t = d.absent[w], none = !t.players.length && !t.long.length && !t.others.length, short = Number.isFinite(most), list = short ? [...t.players].sort((a, b) => Math.round(b.usual * 100) - Math.round(a.usual * 100) || a.missed - b.missed) : t.players, moved = short ? shifts(w) : "", more = Math.max(0, list.length - most) + t.long.length + t.others.length;
      const rest = `${list.length > most ? `<ul class="smOut">${list.slice(most).map(player).join("")}</ul>` : ""}${moved}${t.long.length ? `<h4>Out nearly all season</h4><p class="smRest">${t.long.map(x => `${esc(x.name)} (${esc(x.pos)})`).join(", ")}. The team's numbers already come from games without them.</p>` : ""}${t.others.length ? `<h4>Also out, not regulars</h4><p class="smRest">${esc(t.others.join(", "))}</p>` : ""}`;
      return `<div><h3 class="smClub">${badge(m[w])}${esc(m[w].name)}</h3>${t.named ? "" : `<p class="smNote">The club hasn't said who is out yet, so this lists only its reserve lists and early news.</p>`}${none ? "<p>No regulars listed out.</p>" : ""}${short ? "" : shifts(w)}${t.players.length ? `<ul class="smOut">${list.slice(0, most).map(player).join("")}</ul>` : ""}${short && rest ? `<details data-fold="outs-${w}"><summary>${more ? `${more} more out` : "Changed snaps"}${more && moved ? ", and who gets the snaps" : ""}</summary>${rest}</details>` : rest}</div>`; };
    return `<section class="smCard smAbsent"><h2>Who's out</h2><p class="smLead">The simulation already knows about these absences. The records show what happened this season, against different opponents and often in few games. In past tests, teammates' earlier games without a player didn't help predict their next one.</p><div class="smTwo">${["away", "home"].map(team).join("")}</div>${foot}</section>`;
  }
  // For the page of an upcoming game: its Who's out tab, its share of the Matchup tab, and the three biggest absences of each team for the top card.
  const outHtml = d => { const foot = stamp(d.meta); return isNba(d.meta) ? outCard(d, foot, 3) : `${d.absent ? absentCard(d, foot, 3) : ""}${d.stakes ? stakesCard(d, foot) : ""}`; };
  const playHtml = (d, x) => `${x ? matchupCard(d, x) : ""}${d.profile ? profileCard(d, stamp(d.meta)) : ""}`;
  function topOut(d) {
    const m = d.meta, nba = isNba(m), all = w => nba ? m.out.filter(o => o.team === w).map(o => ({ name: o.name, by: o.per_game || 0, use: o.per_game >= 1 ? `${o.per_game} min a game` : o.status })) : (d.absent?.[w].players || []).map(p => ({ name: p.name, pos: p.pos, by: Math.round(p.usual * 100) - p.missed / 100, use: `${pct(p.usual)} of snaps` }));
    const team = w => ({ list: all(w).sort((a, b) => b.by - a.by).slice(0, 3) });
    return { away: team("away"), home: team("home"), count: nba ? m.out.length : ["away", "home"].reduce((n, w) => { const t = d.absent?.[w]; return n + (t ? t.players.length + t.long.length + t.others.length : 0); }, 0) };
  }
  // NFL, last two weeks: what each team still plays for and what teams in its place did in past seasons. Never used by the simulation.
  function stakesCard(d, foot) {
    const m = d.meta, x = d.stakes, final = x.week === x.last, some = v => v >= 1 ? "100%" : v <= 0 ? "0%" : v > .99 ? "over 99%" : v < .01 ? "under 1%" : pct(v);
    const club = w => {
      const t = x[w], can = t.can, out = can.every(s => !s), sure = !can.includes(0), set = l => l.length === 1 && l[0], low = Math.min(...can), top = Math.max(...can), name = esc(m[w].name), seed = s => `No. ${s} seed`;
      const status = out ? "Out of the playoffs." : set(can) ? `In the playoffs, and the ${seed(low)} is settled.` : sure ? `In the playoffs. Can still finish anywhere from the ${seed(low)} to the ${seed(top)}.` : `Not in yet: ${some(t.now.playoffs)} to make the playoffs.`;
      const swing = t.win && t.lose ? t.win.division - t.lose.division : 0;
      const reach = out && t.lose && t.win && t.lose.first_pick >= .005;
      const plays = [reach ? (t.win.first_pick >= 1 && t.lose.first_pick >= 1 ? "The first pick is theirs either way." : `Still in reach of the first pick: ${some(t.lose.first_pick)} with a loss, ${some(t.win.first_pick)} with a win.`) : "",
        !sure && t.win_can.length && !t.win_can.includes(0) ? "A win puts them in." : "", !out && set(t.lose_can) === 0 ? "A loss puts them out." : "",
        !out && !set(can) && set(t.win_can) ? `A win settles the ${seed(t.win_can[0])}${final ? "" : ", so regulars could rest next week"}.` : "", swing >= .3 ? `The division hangs on this game: ${some(t.win.division)} with a win, ${some(t.lose.division)} with a loss.` : ""].filter(Boolean);
      if (!plays.length && !out && !set(can)) plays.push("Nothing is decided by this game alone.");
      const p = t.group && x.past[t.group], quit = p && `${p.qb[0]} of ${p.qb[1]} usual quarterbacks sat or played under 60% of their usual snaps, and regular backs and receivers played ${pct(p.snaps)} of theirs`;
      const plan = t.settled != null && t.settled >= .05 ? `${some(t.settled)} chance that the seed is settled before this game. Teams in that place mostly rested: ${x.past.locked.qb[0]} of ${x.past.locked.qb[1]} usual quarterbacks sat or played under 60% of their usual snaps.`
        : p ? { locked: `Expect rest. In this place since 2013, ${quit}.`, minor: `Could go either way, since only small seeds are left to play for. In this place since 2013, ${quit}.`, open: `Expect the regulars to play. In this place since 2013, only ${quit}.`, out: `Expect a normal game. Since 2013, ${quit}, about the same as all season.` }[t.group]
        : set(can) ? "Could rest. Too few teams had their seed settled this early to say how they played." : out ? `Expect a normal game. In past seasons, teams that were out played their regulars about as much as before.${reach ? " Those that could still get the first pick didn't do worse than their season said." : ""}` : "Expect the regulars to play. In the past that held for teams with something left to play for.";
      const rows = (out ? [["Average pick", o => o.pick == null ? "—" : num(o.pick)], ["First pick", o => some(o.first_pick)]] : [...(sure ? [] : [["Playoffs", o => some(o.playoffs)]]), ["Division", o => some(o.division)], ["No. 1 seed", o => some(o.bye)]]).filter(([, f]) => new Set([t.now, t.win, t.lose].map(o => o && f(o))).size > 1);
      return `<div><h3 class="smClub">${badge(m[w])}${name}<span>${t.record[0]}–${t.record[1]}${t.record[2] ? `–${t.record[2]}` : ""}</span></h3><p class="smRest"><b>${status}</b> ${plays.join(" ")}</p>${!rows.length ? "" : `<table class="smMates"><thead><tr><th scope="col">${out ? "Draft" : "Chance"}</th><th scope="col">Now</th><th scope="col">Win</th><th scope="col">Loss</th></tr></thead><tbody>${rows.map(([label, f]) => `<tr><th scope="row">${label}</th>${[t.now, t.win, t.lose].map(o => `<td>${o ? f(o) : "—"}</td>`).join("")}</tr>`).join("")}</tbody></table>`}<h4>Game plan</h4><p class="smRest">${plan}</p></div>`;
    };
    return `<section class="smCard smProfile smStakes"><h2>What's at stake</h2><p class="smLead">What this game means for each team's season, and what teams in the same place did before. The simulation doesn't use this section, so check who is playing before you bet.</p><div class="smTwo">${["away", "home"].map(club).join("")}</div><p class="smNote">From playing out the rest of the season 3,500 times with the league's tiebreakers. A very rare finish can be missed.${x.open ? ` ${x.open} earlier ${x.open === 1 ? "game wasn't" : "games weren't"} finished when this was made.` : ""}</p>${foot}</section>`;
  }
  // NFL: how both teams have played this season. Each number: name in the table, how to show it, what it is, and the words when it is among the highest or lowest.
  const SHARE = v => pct(v), ONE = v => num(v), OFFENSE = [["points", "Points a game", ONE], ["pass_share", "Pass plays, close games", SHARE, "of plays in close games", "Passes a lot", "Runs a lot"], ["pace", "Seconds between snaps", ONE, "seconds between snaps", "Plays slowly", "Plays fast"], ["pass_yards", "Yards per pass play", ONE, "yards per pass play", "Gains a lot by passing", "Gains little by passing"], ["run_yards", "Yards per run", ONE, "yards per run", "Gains a lot by running", "Gains little by running"], ["deep", "Deep throws", SHARE, "of throws go 20+ yards", "Throws deep often", "Rarely throws deep"], ["play_action", "Play action", SHARE, "of pass plays fake a run first", "Uses play action a lot", "Uses little play action"], ["sacked", "Sacked", SHARE, "of pass plays end in a sack", "Gets sacked a lot", "Rarely gets sacked"]],
    DEFENSE = [["points", "Points allowed a game", ONE], ["pass_yards", "Yards per pass play", ONE, "yards allowed per pass play", "Has given up a lot by air", "Has given up little by air"], ["run_yards", "Yards per run", ONE, "yards allowed per run", "Has given up a lot on runs", "Has given up little on runs"], ["deep", "Deep throws faced", SHARE, "of throws against it go 20+ yards", "Has faced many deep throws", "Has faced few deep throws"], ["blitz", "Blitzes", SHARE, "of pass plays", "Blitzes a lot", "Rarely blitzes"], ["sacks", "Sacks", SHARE, "of pass plays", "Has sacked quarterbacks often", "Has had few sacks"], ...[["WR", "wide receivers"], ["TE", "tight ends"], ["RB", "running backs"]].map(([k, t]) => ["to_" + k, `Catch yards to ${k}s`, v => num(v, 0), "receiving yards a game", `Has given up a lot to ${t}`, `Has given up little to ${t}`])];
  function profileCard(d, foot) {
    const m = d.meta, x = d.profile, n = x.teams, edge = Math.floor(n / 4), nth = i => i + (i % 100 > 10 && i % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][i % 10] || "th");
    const place = i => i <= n / 2 ? i === 1 ? "highest" : `${nth(i)} highest` : i === n ? "lowest" : `${nth(n + 1 - i)} lowest`;
    // Only what is among the eight highest or lowest gets a line, the most unusual first.
    const traits = (list, have, most) => list.filter(([k, , , , high]) => high && have[k]).map(([k, , show, what, high, low]) => { const [v, i] = have[k], end = Math.min(i, n + 1 - i); return { end, html: `<p><span>${i <= n / 2 ? high : low}<small>${show(v)} ${what}</small></span><b>${place(i)}</b></p>` }; }).filter(t => t.end <= edge).sort((a, b) => a.end - b.end).slice(0, most).map(t => t.html).join("") || `<p class="smRest">Nothing stands out. It is close to average in what we track.</p>`;
    const share = (title, l) => l.length ? `<p class="smRest"><b>${title}:</b> ${l.map(p => `${esc(p.name)} ${pct(p.share)}${p.out ? " (out)" : ""}`).join(", ")}</p>` : "";
    const club = w => {
      const t = x[w], o = t.offense, f = t.defense, qb = d.players.filter(p => p.team === w && p.pos === "QB").sort((a, b) => b.p_play - a.p_play)[0], starts = qb && t.starts[qb.id] || 0;
      return `<div><h3 class="smClub">${badge(m[w])}${esc(m[w].name)}</h3><h4>Offense: ${num(o.points[0])} points a game, ${place(o.points[1])}</h4>${qb && starts < t.games / 2 ? `<p class="smRest">${esc(qb.name)} has started ${starts || "none"} of the team's ${t.games} games, so most of this came with another quarterback.</p>` : ""}${traits(OFFENSE, o, 4)}
      <h4>Who gets the ball</h4>${share("Targets", t.ball.targets)}${share("Carries", t.ball.carries)}<h4>Defense: ${num(f.points[0])} points allowed a game, ${place(f.points[1])}</h4>${traits(DEFENSE, f, 3)}</div>`;
    };
    const table = (title, list, side) => `<table class="smMates"><thead><tr><th scope="col">${title}</th>${["away", "home"].map(w => `<th scope="col">${esc(m[w].abbr)}</th>`).join("")}<th scope="col">League</th></tr></thead><tbody>${list.filter(([k]) => x.home[side][k] && x.away[side][k]).map(([k, label, show]) => `<tr><th scope="row">${label}</th>${["away", "home"].map(w => `<td>${show(x[w][side][k][0])}<small>${nth(x[w][side][k][1])}</small></td>`).join("")}<td>${show(x.home[side][k][2])}</td></tr>`).join("")}</tbody></table>`;
    const ball = w => ["targets", "carries"].filter(k => x[w].ball[k].length).map(k => `<table class="smMates"><thead><tr><th scope="col">${esc(m[w].abbr)}, share of ${k}</th><th scope="col">Season</th><th scope="col">Last ${x.lately}</th></tr></thead><tbody>${x[w].ball[k].map(p => `<tr><th scope="row">${esc(p.name)}<small>${esc(p.pos)}, ${p.games} ${p.games === 1 ? "game" : "games"}</small></th><td>${pct(p.share)}</td><td>${p.recent == null ? "didn't play" : pct(p.recent)}</td></tr>`).join("")}</tbody></table>`).join("");
    return `<section class="smCard smProfile"><h2>How they play</h2><p class="smLead">This season so far, ranked among ${n} teams. It is not a prediction, and the simulation doesn't use this section. In past seasons an offense's habits often lasted. What a defense gave up mostly didn't, and it didn't help the model project players.</p><div class="smTwo">${["away", "home"].map(club).join("")}</div>
    <details data-fold="profile" ${st.open.has("profile") ? "open" : ""}><summary>All the numbers</summary>${table("Offense", OFFENSE, "offense")}${table("Defense", DEFENSE, "defense")}<p class="smNote">1st is the highest number of ${n} teams, which isn't always the best. Nothing here is adjusted for opponents.</p>${["away", "home"].map(ball).join("")}<p class="smNote">Shares count only the games each player played for this team. The last column is the team's last ${x.lately} games.</p></details><p class="smNote">Play action and blitz charting: FTN Data via nflverse, CC BY-SA 4.0.</p>${foot}</section>`;
  }
  const cellValue = (d, mode) => !d ? "—" : mode === "median" ? num(d.q[2], 0) : mode === "mean" ? num(d.mean) : `${num(d.q[1], 0)}–${num(d.q[3], 0)}`;
  const GROUPS = [["Passing", "ATT", ["CMP", "ATT", "PASSY", "PASSTD", "INT"], ["Cmp", "Att", "Yds", "TD", "Int"]], ["Rushing", "RUSH", ["RUSH", "RUSHY", "RUSHTD"], ["Car", "Yds", "TD chance"]], ["Receiving", "TGT", ["TGT", "REC", "RECY", "RECTD"], ["Tgt", "Rec", "Yds", "TD chance"]], ["Kicking", "KPTS", ["FGM", "KPTS"], ["FGM", "Pts"]]], NBA_GROUPS = [["Player", "MIN", ["MIN", "PTS", "REB", "AST", "3PM"], ["Min", "Pts", "Reb", "Ast", "3PM"]]];
  const mainStat = stats => ["PTS", "RECY", "RUSHY", "PASSY"].find(s => stats.includes(s)) || "KPTS";
  function boxHtml(d, rep) {
    const mode = st.mode && (rep || st.mode !== "final") ? st.mode : rep ? "final" : "median", modes = `<div class="smBar"><div class="smSeg" role="group" aria-label="Show">${[...(rep ? [["final", "Final"]] : []), ["median", "Median"], ["mean", "Average"], ["range", "25th to 75th"]].map(([k, t]) => `<button type="button" data-mode="${k}" aria-pressed="${mode === k}">${t}</button>`).join("")}</div></div>`;
    if (mode === "final") return modes + finalBoxHtml(d, rep);
    const foot = stamp(d.meta), chance = s => s === "RUSHTD" || s === "RECTD";
    return `${modes}<p class="smNote">Tap a player for the full chart.${mode === "median" ? d.meta.trust ? " Medians don't add up to the team line." : " Medians don't add up to the team line. Averages do." : mode === "range" ? " Half of all sims land inside each range." : ""}${d.meta.trust ? " Stats with a book line are pulled toward that line, so even averages may not add up to the team." : ""}</p><div class="smGrid">${["away", "home"].map(w => `<section class="smCard"><h2 class="smClub">${badge(d.meta[w])}${esc(d.meta[w].name)} <span>${cellValue(d.score[w], mode)}</span></h2>${(isNba(d.meta) ? NBA_GROUPS : GROUPS).map(([title, main, stats, heads]) => {
      const list = d.players.filter(p => p.team === w && (p.stats[main]?.mean || 0) * p.p_play >= (main === "ATT" ? 3 : 1)).sort((a, b) => b.stats[main].mean - a.stats[main].mean);
      return list.length ? `<table class="smBox"><thead><tr><th scope="col">${title}</th>${heads.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${list.map(p => `<tr><th scope="row"><button type="button" class="smName" data-player="${esc(p.id)}" data-stat="${mainStat(stats)}">${esc(p.name)}${p.p_play < .97 ? ` <small>${pct(p.p_play)} to play</small>` : ""}</button></th>${stats.map(s => `<td>${chance(s) ? px(atLeastOne(p.stats[s])) : cellValue(p.stats[s], mode)}</td>`).join("")}</tr>`).join("")}</tbody></table>` : "";
    }).join("")}${foot}</section>`).join("")}</div>`;
  }
  // ---------- finished games ----------
  // Everything here comes from the game's report, which reports/build.py writes once the game is over.
  const source = r => r.source === "official" ? "Official stats" : `Stats from ESPN's box score${r.league === "nfl" ? ". The official ones replace them the next day" : ""}`, finals = r => `${r.away.abbr} ${r.final.away}, ${r.home.abbr} ${r.final.home}`;
  const quartersHtml = r => { const n = Math.max(r.periods.home.length, r.periods.away.length); return n ? `<table class="smQuarters"><thead><tr><th scope="col">Final</th>${Array.from({ length: n }, (_, i) => `<th scope="col">${i < 4 ? "Q" + (i + 1) : n > 5 ? "OT" + (i - 3) : "OT"}</th>`).join("")}<th scope="col">Total</th><th scope="col">We said</th></tr></thead><tbody>${["away", "home"].map(w => `<tr><th scope="row">${esc(r[w].abbr)}</th>${Array.from({ length: n }, (_, i) => `<td>${r.periods[w][i] ?? "—"}</td>`).join("")}<td><b>${r.final[w]}</b></td><td>${num(r.score[w].said)}</td></tr>`).join("")}</tbody></table>` : ""; };
  function finalBoxHtml(d, r) {
    const m = d.meta, ours = new Map(d.players.map(p => [p.id, p])), foot = `<p class="smFoot">${source(r)}. Projections as of ${esc(when(m.as_of))}.</p>`;
    const club = w => {
      const real = new Map(r.box[w].filter(x => x[0]).map(x => [x[0], x[2]])), people = [...r.box[w].map(([id, name, stats]) => ({ p: ours.get(id), name: ours.get(id)?.name || name, stats })), ...d.players.filter(p => p.team === w && !real.has(p.id)).map(p => ({ p, name: p.name, stats: null }))];
      return `<section class="smCard"><h2 class="smClub">${badge(m[w])}${esc(m[w].name)} <span>${r.final[w]}</span></h2>${(isNba(m) ? NBA_GROUPS : GROUPS).map(([title, main, stats, heads]) => {
        const said = (x, s) => x.p?.stats[s]?.mean * (x.p?.p_play ?? 1) || 0, list = people.filter(x => x.stats?.[main] || (main === "TGT" && x.stats?.REC) || said(x, main) >= (main === "ATT" ? 3 : 1)).sort((a, b) => (b.stats?.[main] || 0) - (a.stats?.[main] || 0) || said(b, main) - said(a, main));
        const cell = (x, s) => { const e = x.p?.stats[s]; return `<td>${x.stats ? `<b>${x.stats[s] || 0}</b>` : "—"}<small>${e ? num(e.mean, ["PASSTD", "INT", "RUSHTD", "RECTD", "FGM"].includes(s) || e.mean < 1 ? 1 : 0) : "—"}</small></td>`; };
        return list.length ? `<table class="smBox smFinal"><thead><tr><th scope="col">${title}</th>${heads.map(h => `<th scope="col">${h.replace(" chance", "")}</th>`).join("")}</tr></thead><tbody>${list.map(x => `<tr><th scope="row">${x.p ? `<button type="button" class="smName" data-player="${esc(x.p.id)}" data-stat="${mainStat(stats)}">${esc(x.name)}</button>` : esc(x.name)}${x.stats ? "" : "<small>no stats</small>"}</th>${stats.map(s => cell(x, s)).join("")}</tr>`).join("")}</tbody></table>` : "";
      }).join("")}${foot}</section>`;
    };
    return `<section class="smCard">${quartersHtml(r)}</section><p class="smNote">The large number is what happened. The small one below it is our average before the game, or a dash for players we didn't project.</p><div class="smGrid">${["away", "home"].map(club).join("")}</div>`;
  }
  // Our 80% range as a bar, our average as a tick and the result as a dot.
  function strip(x) {
    const a = Math.min(x.low, x.actual), b = Math.max(x.high, x.actual), at = v => (3 + 94 * (v - a) / (b - a || 1)).toFixed(1), ok = x.actual >= x.low && x.actual <= x.high;
    return `<span class="smStrip" role="img" aria-label="${esc(`Result ${x.actual}. We said ${x.said}, 80% range ${x.low} to ${x.high}.`)}"><i class="band" style="left:${at(x.low)}%;width:${(at(x.high) - at(x.low)).toFixed(1)}%"></i><i class="said" style="left:${at(clamp(x.said, a, b))}%"></i><i class="real ${ok ? "in" : "out"}" style="left:${at(x.actual)}%"></i></span>`;
  }
  const stripRow = (name, note, x) => `<li><span class="nm"><b>${name}</b><small>${note}</small></span>${strip(x)}<span class="v"><b>${x.actual}</b><small>we said ${num(x.said, x.said >= 10 ? 0 : 1)}</small></span></li>`;
  const stripKey = `<div class="smKey smStripKey"><span><i class="band"></i>Model 80% range</span><span><i class="said"></i>Model average</span><span><i class="real in"></i>Result inside</span><span><i class="real out"></i>Result outside</span></div>`;
  // What one player ended with, for his own page. Combined NBA stats are added up here.
  const PARTS = { PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"] };
  function resultLine(rep, p, stat) {
    if (!rep) return "";
    const got = rep.box[p.team].find(x => x[0] === p.id)?.[2], v = got && sum((PARTS[stat] || [stat]).map(s => got[s] || 0));
    return `<p class="smAlert">${got ? `<b>Final: ${v} ${esc(stat === "TD" ? v === 1 ? "touchdown" : "touchdowns" : small(stat))}.</b> Everything below is the projection from before the game.` : "<b>No stats in this game.</b> Everything below is the projection from before it."}</p>`;
  }
  const ENDED = { won: "Won", lost: "Lost", push: "Push", void: "Didn't play" }, SIDE = { over: "OVER", under: "UNDER" }, ended = v => `<span class="smEnded ${v}">${ENDED[v] || esc(v)}</span>`;
  // Who we expected to win, what the sportsbook expected, its lines, and how each ended. Right or wrong follows the same rule as the green or red box in the list of games.
  // by, total: our score as the list of games shows it.
  function versusHtml(r, by, total) {
    const w = r.favorite, x = r.lines, H = r.home.abbr, A = r.away.abbr, at = v => (v * 100).toFixed(1) + "%", won = r.final.home - r.final.away, points = r.final.home + r.final.away;
    const lead = `<p class="smLead">We expected the <b>${esc(r[w.side].name)}</b> to win. <span class="smEnded ${w.won == null ? "push" : w.won ? "won" : "lost"}">${w.won == null ? "Tied" : w.won ? "Right" : "Wrong"}</span></p>`;
    if (!x || x.spread == null && x.chance == null) return `<section class="smCard smVersus"><h2>The model and the sportsbook</h2>${lead}</section>`;
    const price = v => isPrice(v) ? ` ${odds(v)}` : "", signed = v => v === 0 ? "pick 'em" : (v > 0 ? "+" : "−") + Math.abs(v), side = (x.chance != null ? x.chance >= .5 : x.spread <= 0) ? "home" : "away", book = x.chance == null ? null : side === "home" ? x.chance : 1 - x.chance, ours = side === w.side ? w.chance : null;
    const cover = x.spread == null ? 0 : won + x.spread, over = x.total == null ? 0 : points - x.total, far = x.spread == null ? 0 : by + x.spread, more = x.total == null ? 0 : total - x.total;
    const row = (name, lines, book, us, end, note) => `<tr><th scope="row">${name}</th><td>${book}${lines.map(l => `<small>${l}</small>`).join("")}</td><td>${us}</td><td><b>${end}</b><small>${note}</small></td></tr>`;
    const rows = [row("Winner", isPrice(x.home) || isPrice(x.away) ? [`${esc(A)}${price(x.away)}`, `${esc(H)}${price(x.home)}`] : [], `${esc(r[side].abbr)}${book == null ? "" : ` ${at(book)}`}`, `${esc(r[w.side].abbr)} ${at(w.chance)}`, won ? `${esc(won > 0 ? H : A)} won` : "Tied", `${Math.max(r.final.away, r.final.home)}–${Math.min(r.final.away, r.final.home)}`),
      x.spread == null ? "" : row("Margin", [`${esc(A)} ${signed(-x.spread)}${price(x.away_spread) && ` (${price(x.away_spread).trim()})`}`, `${esc(H)} ${signed(x.spread)}${price(x.home_spread) && ` (${price(x.home_spread).trim()})`}`], esc(byText(-x.spread, H, A)), esc(byText(by, H, A)), won ? esc(byText(won, H, A)) : "Even", cover ? `${esc(cover > 0 ? H : A)} ${signed(cover > 0 ? x.spread : -x.spread)} covered` : "Push"),
      x.total == null ? "" : row("Total", [`OVER${price(x.over)}`, `UNDER${price(x.under)}`], x.total, total, points, over ? over > 0 ? "OVER" : "UNDER" : "Push")];
    const said = side === w.side ? `<b>We agreed with the sportsbook on the winner.</b>${book == null ? "" : ` It gave ${esc(r[side].abbr)} ${at(book)} with its cut taken out, and we gave them ${at(ours)}.`}` : `<b>We saw it differently from the sportsbook.</b> It had ${esc(r[side].abbr)} winning and we had ${esc(r[w.side].abbr)}.`;
    const apart = [Math.abs(far) >= 1 ? `our margin was ${num(Math.abs(far))} points better for ${esc(far > 0 ? H : A)}` : "", Math.abs(more) >= 1 ? `our total was ${num(Math.abs(more))} points ${more > 0 ? "higher" : "lower"}` : ""].filter(Boolean).join(" and ");
    return `<section class="smCard smVersus"><h2>The model and the sportsbook</h2>${lead}<table class="smPicked smEdges"><thead><tr><th scope="col">Line</th><th scope="col">Sportsbook</th><th scope="col">Model</th><th scope="col">Result</th></tr></thead><tbody>${rows.join("")}</tbody></table><p class="smNote">${said} ${apart ? `${apart[0].toUpperCase()}${apart.slice(1)}.` : "The model's margin and total were within a point of its lines."} We aim the simulator at its spread and total, so we usually land close.</p><p class="smNote">${x.source === "closing" ? "These are DraftKings' closing lines, from ESPN. We hadn't saved its prices before this game, so they can differ a little from the lines the model's picks used." : "DraftKings' lines and prices, as saved with the model's picks before the game."}</p></section>`;
  }
  // The saved spread, total and moneyline picks, by how far our chance was above the book's. Each is the side we liked more than the book did, so it can be an underdog we expected to lose.
  function gameLinesHtml(r, by, total) {
    const at = v => (v * 100).toFixed(1) + "%", gap = x => x.chance - x.book, H = r.home.abbr, A = r.away.abbr;
    const name = b => b.kind === "total" ? `${SIDE[b.side]} ${b.line}` : `${r[b.side].abbr} ${b.kind === "winner" ? "moneyline" : b.line === 0 ? "pick 'em" : (b.line > 0 ? "+" : "−") + Math.abs(b.line)}`;
    // Without a price, a pick to win is only our favorite again.
    const list = r.bets.filter(b => b.kind !== "winner" || b.book != null || b.side !== r.favorite.side).sort((a, b) => (b.book == null ? -1 : gap(b)) - (a.book == null ? -1 : gap(a))), priced = list.some(b => b.book != null);
    const why = b => {
      const liked = b.book == null ? "" : ` We gave it ${at(b.chance)} and the book gave it ${at(b.book)}, so we liked its price.`, t = esc(name(b));
      if (b.kind === "winner") return b.side === r.favorite.side ? "" : `<b>${t}:</b> we expected ${esc(r[r.favorite.side].abbr)} to win.${liked}`;
      if ((b.kind === "spread" ? (b.side === "home" ? by : -by) + b.line : (b.side === "over" ? 1 : -1) * (total - b.line)) >= 0) return "";
      return `<b>${t}:</b> our score had ${b.kind === "spread" ? esc(byText(by, H, A)) : `${total} points`}, but this still came in on ${at(b.chance)} of our sims.${b.book == null ? "" : ` The book gave it ${at(b.book)}, so we liked its price.`}`;
    };
    return `<section class="smCard"><h2>${priced ? "Biggest edges over the sportsbook" : "Model spread and total picks"}</h2>${priced ? `<p class="smLead">The side of each game line we liked for its price. That isn't always who we expected to win.</p>` : ""}<table class="smPicked smEdges"><thead><tr><th scope="col">Game line</th><th scope="col">Model</th>${priced ? `<th scope="col">Book</th>` : ""}<th scope="col">Result</th></tr></thead><tbody>${list.map(b => `<tr><th scope="row">${esc(name(b))}${isPrice(b.price) ? ` ${odds(b.price)}<small>needs ${at(implied(b.price))} to break even</small>` : ""}</th><td>${at(b.chance)}</td>${priced ? `<td>${b.book == null ? "—" : at(b.book)}</td>` : ""}<td>${ended(b.result)}</td></tr>`).join("")}</tbody></table>${list.map(why).filter(Boolean).map(t => `<p class="smNote">${t}</p>`).join("")}<p class="smNote">${priced ? "Biggest gap first, at the prices saved before the game. <b>Book</b> is its chance with its cut taken out. A bet is only worth making if the model's chance beats the break-even, and these gaps haven't been shown to beat the book." : "We saved the sportsbook's lines before this game but not its prices, so we can't say what chance it gave each side."} We aim the simulator at the book's spread and total, so those picks sit close to 50% and mostly come down to luck.</p></section>`;
  }
  function reportHtml(r, d) {
    const nba = r.league === "nba", H = r.home, A = r.away, p = r.props, by = +(r.score.home.said - r.score.away.said).toFixed(1), total = +(r.score.home.said + r.score.away.said).toFixed(1), one = (n, a) => `${n} ${n === 1 ? a : a + "s"}`, foot = `<p class="smFoot">Projections as of ${esc(when(r.as_of))}, ${r.sims.toLocaleString("en-US")} sims. ${source(r)}.</p>`;
    const tile = (l, v, note) => `<div><small>${l}</small><strong>${v}</strong><small>${note}</small></div>`;
    const who = x => d?.players.some(q => q.id === x.id) ? `<button type="button" class="smName" data-player="${esc(x.id)}" data-stat="${esc(x.stat)}">${esc(x.name)}</button>` : esc(x.name), pick = x => `${SIDE[x.side]} ${x.line} ${esc(small(x.stat))}`;
    const lean = (side, chance, result) => `<td>${SIDE[side] || "Even"}${chance == null ? "" : `<small>${pct(chance)}</small>`}${result ? `<small>${ended(result)}</small>` : ""}</td>`, b = p?.book_lean;
    const leanNote = `<p class="smNote"><b>Model lean</b> is the side the simulator made likelier on its own, before it's pulled toward the book.${nba ? " Our saved picks can be on the other side, when its price looked better." : ""} Near 50% it is a coin flip, so a player can lean over on one stat and under on another. <b>Book lean</b> is the side the sportsbook's prices made likelier, with its cut removed. ${b?.n ? `On the ${one(b.n, "prop")} where it leaned, the sportsbook was right on ${b.right} and the model was right on ${b.ours}.${r.players.some(x => !x.book) ? " A dash means we didn't have its prices on both sides." : ""}` : nba ? "We had no prices on both sides for this game, so it's blank." : "It's blank here because we had no prices for this game, only the lines. A line alone doesn't say which side the book likes."}</p>`;
    const people = r.players.reduce((m, x) => m.set(x.id, [...(m.get(x.id) || []), x]), new Map()), five = r.leans || [], hits = five.filter(x => x.result === "won").length;
    const teamRows = w => Object.entries(r.team[w] || {}).map(([k, x]) => stripRow(esc(STAT[k] || k), `80% range ${x.low} to ${x.high}`, x)).join("");
    const props = l => `<ul class="smStrips">${l.map(x => stripRow(who(x), `${esc(r[x.team].abbr)} · ${esc(small(x.stat))}, line ${x.line}`, x)).join("")}</ul>`;
    return `${r.how === "rebuilt" ? `<p class="smAlert"><b>Not part of our live record.</b> We started saving picks after this game began, so its picks were rebuilt from the last file published before the start.</p>` : ""}
    <section class="smCard"><h2>${esc(r.headline)}</h2><p class="smLead">The final score was ${esc(finals(r))}. We expected ${esc(A.abbr)} ${num(r.score.away.said)} and ${esc(H.abbr)} ${num(r.score.home.said)}.</p>${quartersHtml(r)}<ul class="smStrips">${["away", "home"].map(w => stripRow(esc(r[w].name), `80% range ${r.score[w].low} to ${r.score[w].high}`, r.score[w])).join("")}${stripRow("Total points", `80% range ${r.score.total.low} to ${r.score.total.high}`, r.score.total)}</ul>${stripKey}
    <div class="smTiles">${tile("Model favorite", r.favorite.won == null ? "Tied" : r.favorite.won ? "Won" : "Lost", `${esc(r[r.favorite.side].abbr)}, ${pct(r.favorite.chance)} to win`)}${p ? tile("Inside model 80% range", `${p.in} of ${p.n}`, `player props, we expected ${Math.round(p.in_expected)}`) + tile("Right side of the line", `${p.right} of ${p.decided}`, `we expected ${Math.round(p.right_expected)}`) + tile("Closer than the book", `${p.closer} of ${p.n}`, `the book's line was closer on ${p.line_closer}`) : ""}</div>
    <p class="smNote">${p ? `Props are the ${one(p.n, "player line")} from the book on players who played${nba ? ", without combined stats" : ""}. “Right side” is whether the side the simulator made likelier, over or under, came in. ` : ""}One game can't show whether the model is good or bad. Props in one game also rise and fall together. The <button type="button" class="smLink" data-top="record">track record</button> adds up all games.</p>${foot}</section>
    <section class="smCard"><h2>Notes on this game</h2><dl class="smNotes">${r.notes.map(([t, x]) => `<dt>${esc(t)}</dt><dd>${esc(x)}</dd>`).join("")}</dl></section>
    ${versusHtml(r, by, total)}
    <div class="smGrid smEven">${gameLinesHtml(r, by, total)}
    ${five.length ? `<section class="smCard"><h2>Model's ${five.length === 5 ? "five " : ""}biggest prop leans: ${hits}–${five.filter(x => x.result === "lost").length}</h2><table class="smPicked"><tbody>${five.map(x => `<tr><th scope="row">${who(x)}<b class="smLean">${pick(x)}</b><small>We projected ${num(x.said)}. Chance ${pct(x.chance)}${x.book == null ? "" : `, book ${pct(x.book)}`}</small></th><td><b>${x.actual ?? "—"}</b>${ended(x.result)}</td></tr>`).join("")}</tbody></table><p class="smNote">The player props where the simulator was furthest from the book${nba ? "'s prices" : ""}, one per player, all with a book line before the game. ${r.how === "rebuilt" ? "We hadn't started saving this list yet, so it was worked out afterwards by the same rule from the model's numbers before the game." : "The list was saved before the game."} Chances are the simulator's own, before it's pulled toward the book.${five.some(x => (x.said - x.line) * (x.side === "over" ? 1 : -1) < 0) ? " A projection is an average, so it can sit on the other side of the line from the likelier result." : ""} Big leans like these haven't been shown to beat the book.</p></section>` : ""}</div>
    ${r.best.length || r.worst.length ? `<section class="smCard smCalls"><h2>Closest calls and biggest misses</h2><div class="smPair">${r.best.length ? `<div><h3>Closest calls</h3>${props(r.best)}</div>` : ""}${r.worst.length ? `<div><h3>Biggest misses</h3>${props(r.worst)}</div>` : ""}</div></section>` : ""}
    <div class="smGrid smEven">${["away", "home"].map(w => `<section class="smCard"><h2 class="smClub">${badge(r[w])}${esc(r[w].name)}</h2><ul class="smStrips">${teamRows(w)}</ul></section>`).join("")}</div>
    ${p ? `<section class="smCard smLast"><h2>Every player with a line</h2><details data-fold="all-props" ${st.open.has("all-props") ? "open" : ""}><summary>Show all ${one(p.n, "prop")}</summary>${leanNote}${[...people.values()].map(l => `<h3>${who(l[0])} <small>${esc(r[l[0].team].abbr)}</small></h3><table class="smEvery"><thead><tr><th scope="col">Stat</th><th scope="col">We said</th><th scope="col">Line</th><th scope="col">Result</th><th scope="col">Model lean</th><th scope="col">Book lean</th></tr></thead><tbody>${l.map(x => `<tr><th scope="row">${esc(label(x.stat))}</th><td>${num(x.said)}<small>${x.low}–${x.high}</small></td><td>${x.line}</td><td><b>${x.actual}</b></td>${lean(x.lean.side, x.lean.chance, x.lean.result)}${x.book ? lean(x.book.side, x.book.chance, x.book.result) : "<td>—</td>"}</tr>`).join("")}</tbody></table>`).join("")}</details>${foot}</section>` : ""}`;
  }
  function minutesCard(d, p) {
    const s = p.stats.MIN, x = p.minutes;
    return `<section class="smCard"><h2>Projected minutes</h2><div class="smTiles two"><div><small>Minutes</small><strong>${num(x.projected)}</strong><small>${s.q[0]} to ${s.q[4]} in 80% of sims</small></div><div><small>Lately</small><strong>${num(x.recent)}</strong><small>average of recent games</small></div></div>${p.reasons.length ? `<ul class="smWhy">${p.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : `<p class="smNote">No news that changes his usual role.</p>`}${stamp(d.meta)}</section>`;
  }
  function snapsCard(d, p) {
    const s = p.stats.SNAPS, x = p.snap_share;
    if (!s && !x) return "";
    const moved = x && Math.abs(x.projected - x.recent) >= .03;
    return `<section class="smCard"><h2>Projected snaps</h2><div class="smTiles two">${s ? `<div><small>Snaps</small><strong>${num(s.mean, 0)}</strong><small>${s.q[0]} to ${s.q[4]} in 80% of sims</small></div>` : ""}${x ? `<div><small>Share of team snaps</small><strong>${pct(x.projected)}</strong><small>${moved ? `${x.projected > x.recent ? "up" : "down"} from ${pct(x.recent)} recently` : `about the same as recently (${pct(x.recent)})`}</small></div>` : ""}</div>${p.reasons?.length ? `<ul class="smWhy">${p.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : `<p class="smNote">No change from the recent role.</p>`}${stamp(d.meta)}</section>`;
  }
  const TESTED = "On this season's games so far, our first basket chances did about as well as DraftKings' closing prices and our double-double chances a little worse. Neither has been shown to make money.";
  const yesLine = (p, costs) => { const b = (x, stat) => { const top = bestAt(booksFor(costs, p.id, stat), null, "over"); return `<b>${odds(betAt(x.p, 1 - x.p))}</b> or better (${pct(x.p)}${top ? `, best price ${odds(top.over)} at ${esc(top.book)}` : x.price == null ? "" : `, book ${odds(x.price)}`})`; }, l = [p.first_basket?.starts >= .5 && `first basket at ${b(p.first_basket, "FIRST_BASKET")}, if he starts`, p.double_double && `double-double at ${b(p.double_double, "DOUBLE_DOUBLE")}`].filter(Boolean); return l.length ? `<p class="smNote">Also: ${l.join("; ")}.</p>` : ""; };
  // ---------- prices at each book ----------
  // One stat's rows from a price file: [{ book, line, over, under }]. A yes-only market has no line, and its price is the over.
  const bookName = (costs, key) => (costs.books[key] || key).replace(" Bet (Ontario)", " (ON)");   // short enough for a phone column
  const booksFor = (costs, id, stat) => (costs?.players?.[id]?.[stat] || []).map(([book, line, over, under]) => ({ book: bookName(costs, book), line, over, under }));
  // Do the books agree on a line? A price file's agree has [state, line most books use, how many use it, how many have a line, the lone book off it].
  // Null when it says nothing about this prop.
  function agreeOf(all, id, stat, name = k => k) {
    const [state, line, same, of, book] = all?.[id]?.[stat] || [];
    if (!["agree", "one", "split"].includes(state) || !Number.isFinite(line) || !Number.isFinite(same) || !Number.isFinite(of) || state === "one" && !book) return null;
    return { state, line, same, of, book: state === "one" ? name(book) : null };
  }
  const agreeTag = a => !a ? "" : `<span class="smAgree ${a.state}">${a.state === "one" ? `${esc(a.book)} alone is off` : a.state === "split" ? "Books are split" : a.same === a.of ? `All ${a.of} books agree` : `${a.same} of ${a.of} books agree`}</span>`;
  const agreeNote = a => !a ? "" : a.state === "one" ? `${a.same} of ${a.of} books are at ${a.line} right now. Only ${esc(a.book)} has another line, so its number may be out of date or a mistake.` : a.state === "split" ? `The books are split: the most common line right now is ${a.line}, at ${a.same} of ${a.of}.` : "";
  // NBA only: a book that hasn't moved while most others did. A price file's stale has [book, side it is still behind on, when first seen
  // waiting]. Empty when it says nothing about this prop. It is what our feed shows, so it is never called wrong or an edge.
  function staleOf(all, id, stat, name = k => k) {
    const list = all?.[id]?.[stat];
    return (Array.isArray(list) ? list : []).filter(w => Array.isArray(w) && w[0] && ["over", "under"].includes(w[1]) && Number.isFinite(Date.parse(w[2]))).map(([key, side, since]) => ({ key, book: name(key), side, since }));
  }
  const clockET = iso => new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" }).format(new Date(iso));
  const staleTag = list => !list.length ? "" : `<span class="smAgree smWait">${list.length > 1 ? `${list.length} books haven't moved` : `${esc(list[0].book)} hasn't moved`}</span>`;
  const staleNote = list => list.map(w => `${esc(w.book)} hasn't moved yet in our feed (${w.side} side). First seen ${clockET(w.since)} ET.${w.key === "bovada" ? " Bovada reportedly doesn't take New York bets." : ""}`).join(" ");
  // The best price on one side among the books at this line, or null.
  const bestAt = (rows, line, side) => rows.filter(r => r.line === line && isPrice(r[side])).reduce((a, r) => a && pays(a[side]) >= pays(r[side]) ? a : r, null);
  // Prices older than this have probably moved, so they are left out.
  const PRICES_LAST = 3 * 36e5, goodPrices = (costs, now = Date.now()) => costs?.v === 1 && now - Date.parse(costs.at) < PRICES_LAST && now < Date.parse(costs.kickoff) ? costs : null;
  // A market with one yes or no price instead of an over and an under at a line.
  const yesOnly = (stat, rows) => rows.every(r => r.line == null) || stat === "TD" && rows.every(r => r.line === .5);
  // Every book under each other with its line and prices. The best price on each side at the given line is marked.
  function booksTable(rows, line, yes, words = yes ? ["Scores", "Doesn't"] : ["Over", "Under"]) {
    const top = { over: bestAt(rows, line, "over"), under: bestAt(rows, line, "under") }, at = side => rows.filter(r => r.line === line && isPrice(r[side])).length;
    const cell = (r, side) => `<td>${!isPrice(r[side]) ? "—" : top[side] && r.line === line && r[side] === top[side][side] && at(side) > 1 ? `<b class="smBest">${odds(r[side])}</b>` : odds(r[side])}</td>`;
    return `<table class="smBooks"><thead><tr><th scope="col">Book</th>${yes ? "" : `<th scope="col">Line</th>`}${words.map(w => `<th scope="col">${w}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr><th scope="row">${esc(r.book)}</th>${yes ? "" : `<td>${r.line}</td>`}${cell(r, "over")}${cell(r, "under")}</tr>`).join("")}</tbody></table>`;
  }
  function pricesCard(costs, id, stat, line) {
    const rows = booksFor(costs, id, stat); if (!rows.length) return "";
    const yes = yesOnly(stat, rows), top = { over: bestAt(rows, line, "over"), under: bestAt(rows, line, "under") };
    const lead = !top.over && !top.under ? `No book has its main line at ${line} right now.` : `Best ${yes ? "price" : `prices at ${line}`}: ${[["over", yes ? "to score" : "over"], ["under", yes ? "not to score" : "under"]].filter(([k]) => top[k]).map(([k, t]) => `${t} <b>${odds(top[k][k])}</b> at ${esc(top[k].book)}`).join(", ")}.`;
    return `<section class="smCard"><h2>Prices at each book</h2><p class="smLead">${lead}</p>${booksTable(rows, line, yes)}<p class="smNote">${yes ? "" : "The highlighted price is the best at the line you picked. A book with another line isn't compared. "}Read ${esc(when(costs.at))}, so check the book before you bet.</p></section>`;
  }
  // DraftKings often moves a line after the run. A game file is then read at the line it has now: the simulator's own chance there is
  // recovered from the file (the pull toward the book shifts every line's log odds alike), pulled again the way the export does it,
  // and the distribution slid to match. nba/export.py's slide and sim/calibrate's toward_line are the rules copied here.
  const logOdds = p => Math.log(p / (1 - p)), sigmoid = z => 1 / (1 + Math.exp(-z)), open01 = p => p > 1e-6 && p < 1 - 1e-6;
  function moveLine(x, stat, meta, row, at) {
    const l = x.line, [, line, over, under] = row, nba = isNba(meta);
    // Only a price read after the run is news to it, and a yes-only price has no second side to go by.
    if (line == null || line === l.value || Date.parse(at) <= Date.parse(meta.as_of) || l.raw == null || !open01(l.raw) || nba && l.price?.[1] == null) return x;
    const priced = !nba && PRICED.includes(stat), book = nba || priced && meta.trust?.price ? fairOver([over, under]) : null, trust = priced && (book != null && meta.trust.price || meta.trust?.priced) || meta.trust;
    if (trust?.trust == null || nba && book == null) return x;
    const all = size(x);
    // The whole distribution slid by a shift of every chance's log odds, and the shift that puts the over at a line where it should be.
    const slide = (n, shift) => { let count = 0, done = 0; return n.map(v => { count += v; const f = count / all, to = f <= 0 ? 0 : f >= 1 - 1e-12 ? 1 : sigmoid(logOdds(f) + shift), step = to - done; done = to; return step * all; }); };
    const chanceAt = (n, v) => { const c = split({ from: x.from, n, total: all }, v); return c.over / (c.over + c.under); };
    const solve = (n, v, goal) => { let a = -30, b = 30; for (let i = 0; i < 40; i++) { const mid = (a + b) / 2, p = chanceAt(slide(n, mid), v); if (Number.isNaN(p) || p > goal) a = mid; else b = mid; } return (a + b) / 2; };
    const own = slide(x.n, solve(x.n, l.value, l.raw)), raw = chanceAt(own, line);   // the simulator before any pull
    if (!open01(raw)) return x;
    const chance = nba ? sigmoid(logOdds(book) + trust.trust * (logOdds(raw) - logOdds(book))) : sigmoid(logOdds(book ?? .5) + (trust.lift || 0) + trust.trust * (clamp(logOdds(raw), -4, 4) - logOdds(book ?? .5)));
    const n = slide(own, solve(own, line, chance)), slid = { ...x, n }, set = split(slid, line);
    const level = q => { let t = 0; return x.from + Math.max(0, n.findIndex(v => (t += v) >= q * all - 1e-9)); };
    return { ...slid, mean: n.reduce((a, v, i) => a + v * (x.from + i), 0) / all, q: [.1, .25, .5, .75, .9].map(level),
      line: { ...l, value: line, price: [over ?? null, under ?? null], over: set.over, push: set.push, raw, was: { value: l.value, over: l.over / (1 - l.push), price: l.price }, ...(nba ? { book_over: book } : {}) },
      ...(x.alts ? { alts: x.alts.map(([a, , , ...rest]) => { const c = split(slid, a); return [a, c.over, c.push, ...rest]; }) } : {}) };
  }
  // True when a side is worth a look only because the line moved after the run. A move often means news the model hasn't seen,
  // so such a side never ranks above one the run itself saw.
  function lateEdge(x, side) {
    const was = x.line?.was, price = was?.price?.[side === "over" ? 0 : 1];
    return !!was && !(isPrice(price) && (side === "over" ? was.over : 1 - was.over) - implied(price) >= .005);
  }
  const rank = r => r.edge - (r.late ? 2 : 0), movedFrom = x => x.line?.was ? `<small>was ${x.line.was.value}</small>` : "";
  // The game file with every player line DraftKings has moved. costs is the game's price file, or null to leave the file alone.
  function current(d, costs) {
    if (!costs?.players || !d?.players) return d;
    let changed = false;
    const players = d.players.map(p => {
      const rows = costs.players[p.id]; if (!rows) return p;
      let mine = null;
      for (const [stat, x] of Object.entries(p.stats)) {
        const row = x.line && rows[stat]?.find(r => r[0] === "draftkings"); if (!row) continue;
        const next = moveLine(x, stat, d.meta, row, costs.at);
        if (next !== x) (mine ||= { ...p.stats })[stat] = next;
      }
      if (!mine) return p;
      changed = true;
      return { ...p, stats: mine };
    });
    return changed ? { ...d, players } : d;
  }
  // The best price at any book for one bet, or null. A yes-only market has a null line.
  const topPrice = (costs, id, stat, line, side = "over") => bestAt(booksFor(costs, id, stat), line, side);
  // Spread, moneyline and total at each book, from the file's "game" key. A spread row holds the home team's line, then the home and away prices.
  function bookLinesHtml(costs, away, home) {
    const g = costs?.game; if (!g) return "";
    const rows = k => (g[k] || []).map(([book, line, over, under]) => ({ book: bookName(costs, book), line, over, under }));
    // DraftKings' line, the one the game lists and our simulation use; without it, the line most books have.
    const main = l => l.length ? l.find(r => r.book === "DraftKings")?.line ?? l.reduce((a, r) => l.filter(x => x.line === r.line).length > l.filter(x => x.line === a).length ? r.line : a, l[0].line) : null;
    const signedLine = v => v === 0 ? "pick" : (v > 0 ? "+" : "−") + Math.abs(v), spread = rows("SPREAD"), ml = rows("ML"), total = rows("TOTAL"), s = main(spread), t = main(total);
    const bets = [spread.length && [`${away} ${signedLine(-s)}`, bestAt(spread, s, "under"), "under"], spread.length && [`${home} ${signedLine(s)}`, bestAt(spread, s, "over"), "over"], ml.length && [`${away} moneyline`, bestAt(ml, null, "under"), "under"], ml.length && [`${home} moneyline`, bestAt(ml, null, "over"), "over"], total.length && [`Over ${t}`, bestAt(total, t, "over"), "over"], total.length && [`Under ${t}`, bestAt(total, t, "under"), "under"]].filter(b => b && b[1]);
    if (!bets.length) return "";
    const books = [...new Set([...spread, ...total, ...ml].map(r => r.book))], at = (l, book, text) => { const r = l.find(r => r.book === book); return `<td>${r ? text(r) : "—"}</td>`; }, price = v => isPrice(v) ? odds(v) : "—";
    const top = (l, line, side) => l.length ? bestAt(l, line, side) : null;
    const cell = (r, price, line) => r ? `<td><b>${line == null ? odds(price) : esc(line)}</b>${line == null ? "" : ` <span>${odds(price)}</span>`}<small>${esc(r.book)}</small></td>` : "<td>—</td>";
    const row = (team, side, at, ou) => { const sp = top(spread, s, side), win = top(ml, null, side), tot = top(total, t, ou); return `<tr><th scope="row">${esc(team)}</th>${cell(sp, sp?.[side], sp && signedLine(at))}${cell(win, win?.[side])}${cell(tot, tot?.[ou], tot && `${ou === "over" ? "O" : "U"} ${t}`)}</tr>`; };
    return `<h2>Game odds</h2><table class="smNight smLines smBoard"><thead><tr><th scope="col">Best price</th><th scope="col">Spread</th><th scope="col">Moneyline</th><th scope="col">Total</th></tr></thead><tbody>${row(away, "under", -s, "over")}${row(home, "over", s, "under")}</tbody></table>
    <details class="smBooksAll"><summary>Every book</summary><table class="smNight smLines"><thead><tr><th scope="col">Book</th><th scope="col">${esc(home)} spread</th><th scope="col">Total</th><th scope="col">${esc(away)} / ${esc(home)} ML</th></tr></thead><tbody>${books.map(b => `<tr><th scope="row">${esc(b)}</th>${at(spread, b, r => `${signedLine(r.line)}<small>${price(r.over)}</small>`)}${at(total, b, r => `${r.line}<small>${price(r.over)} / ${price(r.under)}</small>`)}${at(ml, b, r => `${price(r.under)}<small>${price(r.over)}</small>`)}</tr>`).join("")}</tbody></table></details>
    <p class="smNote">The best price at any book for ${[...spread, ...total].some(r => r.book === "DraftKings") ? "DraftKings' line. Other books' lines are under Every book" : "the line shown"}. Read ${esc(when(costs.at))}, so check the book before you bet.</p>`;
  }
  // NFL: who scores, with the best price at any book. Empty without a price file.
  function scorersHtml(d, costs) {
    const list = d.players.map(p => ({ p, any: topPrice(costs, p.id, "TD", .5), first: topPrice(costs, p.id, "FIRST_TD", null) })).filter(r => r.any || r.first).sort((a, b) => (a.any ? pays(a.any.over) : 1e9) - (b.any ? pays(b.any.over) : 1e9)).slice(0, 16);
    if (!list.length) return "";
    const cell = t => `<td>${t ? `<b>${odds(t.over)}</b><small>${esc(t.book)}</small>` : "—"}</td>`;
    return `<h2>Touchdown scorers</h2><table class="smNight smScorers"><thead><tr><th scope="col">Player</th><th scope="col">Anytime TD</th><th scope="col">First TD Scorer</th></tr></thead><tbody>${list.map(r => `<tr><th scope="row"><button type="button" class="pvPlayer smName" data-player="${esc(r.p.id)}" data-stat="TD" data-sim-game="${esc(d.meta.game)}" data-sim-player="${esc(r.p.id)}">${esc(r.p.name)}</button><small>${esc(d.meta[r.p.team].abbr)}</small></th>${cell(r.any)}${cell(r.first)}</tr>`).join("")}</tbody></table><p class="smNote">The best price among the books, read ${esc(when(costs.at))}. These are the books' prices, not the model's pick. Check the book before you bet.</p>`;
  }
  // NBA only: whether a projection is settled or still waiting on injury news (meta.waiting and players[].waiting, from the NBA model).
  // Null for a file without meta.waiting, which is from before the mark, so nothing is said. Settled is not the same as a good bet.
  const said = s => String(s || "in doubt").toLowerCase();
  function newsOf(d, p) {
    const w = d.meta.waiting; if (!w?.[p.team]) return null;
    const why = Array.isArray(p.waiting) ? p.waiting : [];
    if (!why.length) return { waiting: false, words: "Settled: the team has reported and no regular on it is in doubt." };
    if (why.includes("report")) return { waiting: true, words: `Waiting on news: ${d.meta[p.team].name} hasn't filed its injury report yet.` };
    if (why.includes("own")) return { waiting: true, words: `Waiting on news: ${p.name} is ${said(p.status)}.` };
    const mates = (w[p.team].players || []).filter(x => x.id !== p.id).map(x => `${x.name} is ${said(d.players.find(y => y.id === x.id)?.status)}`);
    return { waiting: true, words: `Waiting on news: ${mates.join(" and ") || "a teammate is in doubt"}.` };
  }
  // The same for a whole game: each team that is waiting and on whom. Empty once both teams are settled.
  function gameNews(d) {
    const w = d.meta.waiting; if (!w) return "";
    const lines = ["away", "home"].map(k => w[k]?.report ? `${d.meta[k].name} hasn't filed its injury report yet` : w[k]?.players?.length ? `${d.meta[k].name}: ${w[k].players.map(x => `${x.name} is ${said(d.players.find(y => y.id === x.id)?.status)}`).join(", ")}` : "").filter(Boolean);
    return lines.length ? `<p class="smAlert smNews"><b>Waiting on news.</b> ${lines.map(esc).join(". ")}. These numbers can change when the model runs again.</p>` : "";
  }
  function playerHtml(d, found, rep, costs = null, vs = null) {
    const p = d.players.find(p => p.id === st.player), back = `<button type="button" class="smBack" data-back>← Box score</button>`;
    if (!p) return back + `<p class="smNote">That player isn't in this game's projection.</p>`;
    const lead = { WR: ["RECY", "REC", "TD"], TE: ["RECY", "REC", "TD"], RB: ["RUSHY", "RUSH", "TD"] }[p.pos] || [], nba = isNba(d.meta), stats = [...lead.filter(s => p.stats[s]), ...Object.keys(p.stats).filter(s => s !== "SNAPS" && s !== "MIN" && !lead.includes(s))], first = nba ? "PTS" : ["PASSY", "RECY", "RUSHY", "KPTS"].filter(s => p.stats[s]).sort((a, b) => p.stats[b].mean - p.stats[a].mean)[0] || stats[0], stat = stats.includes(st.stat) ? st.stat : first, x = p.stats[stat], line = st.line ?? defaultLine(x, stat), c = split(x, line), own = x.line && line === x.line.value, m = d.meta, foot = stamp(m), price = own && x.line.price, corrected = m.trust && x.line;
    const early = found && firstTd.player(found, p.id), step = { PASSY: 10, RUSHY: 5, RECY: 5, LONGREC: 5, LONGRUSH: 2 }[stat] || 1, ladder = [...new Set([...(x.alts || []).map(a => a[0]), ...(x.alts ? [] : [-3, -2, -1, 1, 2, 3].map(k => defaultLine(x, stat) + k * step)), line, defaultLine(x, stat)])].filter(v => v > 0 && split(x, v).over > .003).sort((a, b) => a - b);
    const noun = STAT[stat].replace(/^Anytime TD$/, "Touchdowns"), book = own ? `${x.line.book} line${x.line.open != null && x.line.open !== x.line.value ? `, opened ${x.line.open}` : ""}` : x.line ? "your line" : "no book line, so this is near the middle result", steps = d.factors?.players[p.id]?.[stat];
    const rows = booksFor(costs, p.id, stat), scorer = bestAt(booksFor(costs, p.id, "FIRST_TD"), null, "over");
    const quote = (v, side) => { const top = bestAt(rows, line, side); return `or better · ${top ? `best ${odds(top[side])}, ${esc(top.book)}` : v == null ? "no book price" : `book ${odds(v)}`}`; }, posted = new Map((x.alts || []).filter(a => a[3] != null).map(a => [a[0], a[3]]));
    if (nba && x.line) posted.set(x.line.value, x.line.price[0]);
    return `${back}<section class="smCard"><div class="smHead">${badge(m[p.team])}<div><h1>${esc(p.name)}</h1><p>${esc(p.pos)} · ${esc(m[p.team].name)} ${p.team === "home" ? "vs" : "at"} ${esc(m[p.team === "home" ? "away" : "home"].name)} · ${esc(when(m.kickoff))}</p></div></div>${p.status || p.p_play < .97 ? `<p class="smAlert">${p.status ? `Listed as <b>${esc(p.status)}</b>. ` : ""}${p.p_play < .97 ? `Plays in ${pct(p.p_play)} of sims. The numbers below only count those.` : ""}</p>` : ""}${!rep && newsOf(d, p) ? `<p class="smNote smNews">${esc(newsOf(d, p).words)}</p>` : ""}
    ${resultLine(rep, p, stat)}<div class="smChips" role="group" aria-label="Stat">${stats.map(s => `<button type="button" data-pick="${s}" aria-pressed="${s === stat}">${label(s)}</button>`).join("")}</div>
    <div class="smTiles"><div><small>Line</small><input id="smLine" type="number" inputmode="decimal" step="0.5" min="0" value="${line}" aria-label="Line, type any number"><small>${esc(book)}</small></div><div><small>Bet the over at</small><strong>${odds(betAt(c.over, c.under))}</strong><small>${quote(price?.[0] ?? posted.get(line), "over")}</small></div><div><small>Bet the under at</small><strong>${odds(betAt(c.under, c.over))}</strong><small>${quote(price?.[1], "under")}</small></div><div><small>Median</small><strong>${num(x.q[2], 0)}</strong><small>average ${num(x.mean)}</small></div></div>${m.trust && x.line && nba ? `<p class="smAlert"><b>Pulled toward DraftKings' price.</b> In past games the simulator hasn't beaten that price, so this chart starts from it. With the book's cut removed, its price on over ${x.line.value} works out to ${odds(betAt(x.line.book_over, 1 - x.line.book_over))}. On its own, the simulator would have said ${odds(betAt(x.line.raw, 1 - x.line.raw))}.</p>` : m.trust && x.line ? `<p class="smAlert"><b>Pulled toward the book's line of ${x.line.value}.</b> In past games the simulator hasn't beaten the book, so this chart leans on the line.${x.line.raw != null ? ` On its own, the simulator would have put the over at ${odds(betAt(x.line.raw, 1 - x.line.raw))}.` : ""}</p>` : ""}${x.line?.was ? `<p class="smNote">DraftKings moved this line from ${x.line.was.value} after the model last ran. A move often means news the model hasn't seen.</p>` : ""}${c.push ? `<p class="smNote">${pct(c.push)} of sims land exactly on ${line}, which is a push. The prices allow for it.</p>` : ""}<p class="smNote">These are the worst odds that still break even${corrected ? " if our corrected chance is right" : " if the simulator's own chance is right. Nothing has corrected it, and it has been overconfident"}. They haven't been shown to beat the book.${price && m.prices_at ? ` DraftKings' prices are from ${esc(when(m.prices_at))} and may have moved since.` : ""}</p>${stat === "TD" ? `<p class="smNote">First touchdown of the game: bet at <b>${odds(betAt(p.first_td, 1 - p.first_td))}</b> or better, from the simulator's own chance.${early ? ` Our first touchdown model says <b>${early}</b>.` : ""} ${scorer ? `The best price is <b>${odds(scorer.over)}</b> at ${esc(scorer.book)}.` : "We have no book price for it."}</p>` : ""}${yesLine(p, costs)}${foot}</section>
    ${pricesCard(costs, p.id, stat, line)}
    ${vs ? playerMatchup(d, vs, p.id) : ""}<div class="smGrid">${chart("player", noun, w => histogram(w, x, { title: `${p.name}, ${noun}`, line, lineLabel: `${own ? "Line" : "Your line"} ${line}`, unit: noun, height: 230 }), foot, { lead: `Over ${line}: fair ${px(c.over, c.under)}${corrected ? " after the pull toward the book" : ""}. Half of sims land between ${num(x.q[1], 0)} and ${num(x.q[3], 0)}, and 80% between ${num(x.q[0], 0)} and ${num(x.q[4], 0)}.`, key: key(["under", "Under"], ["over", "Over"]) })}
    <section class="smCard"><h2>Other lines</h2><table><thead><tr><th scope="col">${esc(noun)}</th><th scope="col">Bet over at</th>${posted.size ? `<th scope="col">Book, over</th>` : ""}<th scope="col">Bet under at</th></tr></thead><tbody>${ladder.map(v => { const q = split(x, v); return `<tr${v === line ? ' class="on"' : ""}><th scope="row"><button type="button" class="smName" data-line="${v}">${v}</button></th><td>${odds(betAt(q.over, q.under))}</td>${posted.size ? `<td>${odds(posted.get(v))}</td>` : ""}<td>${odds(betAt(q.under, q.over))}</td></tr>`; }).join("")}</tbody></table><p class="smNote">${price && nba ? posted.size ? "Book is DraftKings' price on the over. " : "" : nba ? x.line ? "Book is DraftKings' price on the over. " : "DraftKings has no line for this, so nothing has checked these chances. " : price ? "" : own ? "We have no price for this line right now, so compare these with your own book. " : "Compare these with your own book. "}“Bet at” is the worst price that breaks even, so take that or better.</p>${foot}</section>
    ${nba ? minutesCard(d, p) : snapsCard(d, p)}${steps ? chart("why", `How we got ${num(sum(steps))}`, w => waterfall(w, d.factors, steps, { title: noun, skip: d.factors.from, book: x.line?.value, bookName: x.line?.book === "DraftKings" ? "DraftKings" : "The line" }), foot, { lead: "Averages. <b>Model</b> is before any sportsbook line, and <b>Sim uses</b> is after moving toward it." }) : ""}</div>`;
  }
  function whyHtml(d) {
    const f = d.factors, m = d.meta, H = m.home.abbr, A = m.away.abbr;
    if (!f) return `<p class="smNote">This run didn't save how each input moved the projection.</p>`;
    const nba = isNba(m), people = d.players.flatMap(p => (nba ? ["PTS", "REB", "AST", "3PM"] : ["PASSY", "RUSHY", "RECY", "REC", "TD"]).filter(s => f.players[p.id]?.[s] && p.stats[s].mean >= ({ TD: .15, REC: 1, PTS: 5, REB: 3, AST: 2, "3PM": 1 }[s] || 10)).map(s => [`${p.id}|${s}`, `${p.name}: ${s === "TD" ? "Touchdowns" : label(s)}`]));
    const pick = st.target, [id, stat] = pick.split("|"), steps = pick === "margin" ? f.margin : pick === "total" ? f.total : f.players[id]?.[stat] || f.margin, isMargin = steps === f.margin, onePlayer = !isMargin && steps !== f.total, line = onePlayer ? d.players.find(p => p.id === id)?.stats[stat]?.line : null, book = onePlayer ? line?.value : isMargin ? m.market?.home_by : m.market?.total, bookName = (onePlayer ? line?.book : m.market?.book) === "DraftKings" ? "DraftKings" : "The line", mine = ownSteps(f), sky = m.weather, title = isMargin ? "Margin" : steps === f.total ? "Total points" : people.find(p => p[0] === pick)?.[1];
    const opts = l => l.map(([v, t]) => `<option value="${esc(v)}" ${v === pick ? "selected" : ""}>${esc(t)}</option>`).join("");
    return `<div class="smBar"><label>Explain <select data-target><optgroup label="Game">${opts([["margin", "Winning margin"], ["total", "Total points"]])}</optgroup>${people.length ? `<optgroup label="Players">${opts(people)}</optgroup>` : ""}</select></label></div><div class="smGrid">${chart("why", title, w => waterfall(w, f, steps, { title, skip: onePlayer ? f.from : 0, zero: isMargin, book, bookName, sayBook: onePlayer ? v => num(v) : undefined, say: isMargin ? v => Math.abs(v) < .05 ? "Even" : `${v > 0 ? H : A} ${Math.abs(v).toFixed(1)}` : undefined }), stamp(m), { lead: `<b>Model</b> is the number before any sportsbook line.${mine < f.labels.length ? ` <b>Sim uses</b> is after moving to the line, so the sim's ${onePlayer ? "average" : "scores"} aren't a separate pick.` : ""}${nba && isMargin ? " The model doesn't count home court, so don't read the whole gap as a lean." : ""}${isMargin ? ` Plus moves toward ${esc(H)}, minus toward ${esc(A)}.` : ""}${onePlayer && line ? " The line is a middle and the model's is an average, so compare them loosely." : ""}` })}
    <section class="smCard"><h2>What each step means</h2><dl class="smNotes">${f.labels.slice(0, mine).map((l, i) => `<dt>${esc(l)}</dt><dd>${esc(f.notes?.[i] || "")}</dd>`).join("")}${mine < f.labels.length ? `<dt>Sim uses</dt><dd>${f.labels.slice(mine).map((l, i) => esc(f.notes?.[mine + i] || l)).join(". ")}.</dd>` : ""}</dl><h2 class="gap">What went in</h2><dl class="smNotes"><dt>Market</dt><dd>${m.market ? `${esc(byText(m.market.home_by, H, A))}, total ${m.market.total} (${esc(m.market.book)}${m.market.at ? `, ${esc(when(m.market.at))}` : ""})` : "No line used"}</dd>${nba ? `<dt>Starting lineups</dt><dd>${m.lineups ? "Announced, and used in this run" : "Not announced yet, so the likely starters were used"}</dd>` : `<dt>Weather</dt><dd>${m.roof === "dome" || m.roof === "closed" ? "Indoors" : sky ? `${Math.round(sky.temp_c * 1.8 + 32)}°F, wind ${Math.round(sky.wind_kmh * .621)} mph, gusts ${Math.round(sky.gust_kmh * .621)} mph${sky.snow_cm ? `, ${sky.snow_cm} cm of snow` : sky.precip_mm ? `, ${sky.precip_mm} mm of rain` : ""}${sky.at ? `<br>Forecast from ${esc(when(sky.at))}${new Date(m.as_of) - new Date(sky.at) > 36e5 ? ", the last one we could get" : ""}` : ""}` : m.unused?.includes("weather") ? "No forecast yet" : "No forecast reached this run, so the usual weather for this place and month was used"}</dd>`}<dt>Out</dt><dd>${m.out?.length ? m.out.map(o => `${esc(o.name)} (${esc(m[o.team].abbr)}, ${esc(o.status)})`).join(", ") : "Nobody listed"}</dd>${m.inactives ? `<dt>Inactive today</dt><dd>${["away", "home"].map(w => `${esc(m[w].abbr)}: ${esc((m.inactives[w] || []).join(", ") || "none")}`).join("<br>")}${m.inactives.at ? `<br>Announced ${esc(when(m.inactives.at))}` : ""}</dd>` : ""}<dt>Venue</dt><dd>${esc(m.venue)}${m.neutral ? ", neutral site" : ""}</dd></dl>${m.unused?.length ? `<p class="smAlert">Shown for reference: this version doesn't use the ${m.unused.join(" or the ")} yet.</p>` : ""}${m.trust ? `<p class="smNote">Player stats with a book line get one last step: they are pulled toward that line${nba ? "'s price" : ""}, because the simulator hasn't beaten the book in past games.</p>` : ""}<p class="smNote">The order of the steps matters a little, because inputs overlap.</p>${stamp(m)}</section></div>`;
  }

  // ---------- replay view ----------
  let rp = null;
  const FEATURED = [["typical", "Typical game"], ["upset", "Upset"], ["shootout", "Shootout"], ["blowout", "Blowout"]];
  // Everything the replay needs to know about one game, stored or just played. names: [[name, "home"|"away"], ..].
  function openPlays(d, id, file, plays, names) {
    const nba = isNba(d.meta), all = nba ? stretches(plays) : drives(plays), of = new Map();
    all.forEach(x => x.plays.forEach(p => of.set(p.i, x)));
    rp = { id, file, plays, nba, drives: all, of, person: n => names[n] && { team: names[n][1] }, name: n => names[n]?.[0] || "Reserve", teams: [d.meta.home, d.meta.away] };
  }
  function openSim(d, r, i, file) {
    const id = [file, r.as_of, i].join("|");
    if (rp?.id === id) return;
    if (rp && !rp.file) st.at = 0;  // the place in a game of your own means nothing here
    openPlays(d, id, file, isNba(d.meta) ? hoopPlays(r.sims[i], r.codes, r.kinds) : decode(r.sims[i], r.codes, d.meta.week > 18), r.names);
    st.at = clamp(st.at, 0, rp.plays.length - 1);
  }
  const stop = () => { clearTimeout(timer); timer = null; };
  function replayCards(d, foot) {
    const [home, away] = rp.plays.at(-1).score, unit = rp.nba ? "three minutes" : "drive";
    return `<section class="smCard smReplay"><div data-live="score"></div><div class="smField"><div data-live="field"></div><div class="smCheer" data-live="cheer" aria-hidden="true"></div></div>
    <p class="smLegend">${rp.nba ? `<span><b>●</b>Made</span><span><b>✕</b>Missed</span><span>Shots this period. The spots are made up: the simulator only knows twos from threes.</span>` : `<span><i style="background:#1d5fd0"></i>Ball</span><span><i style="background:#ffd60a"></i>First down</span><span>Curved lines are throws and kicks</span>`}</p>
    <div class="smControls"><button type="button" data-go="drive-1" aria-label="Previous ${unit}">⏮&#xFE0E;</button><button type="button" data-go="-1" aria-label="Previous play">‹</button><button type="button" class="main" data-play></button><button type="button" data-go="1" aria-label="Next play">›</button><button type="button" data-go="drive1" aria-label="Next ${unit}">⏭&#xFE0E;</button></div>
    <div class="smSeek"><input type="range" data-seek min="0" max="${rp.plays.length - 1}" value="${st.at}" aria-label="Play"><select data-speed aria-label="Speed">${[1, 2, 4].map(v => `<option value="${v}" ${v === st.speed ? "selected" : ""}>${v}×</option>`).join("")}</select></div>
    <h2>${esc(d.meta.home.abbr)} chance of winning</h2><div data-live="win"></div>${foot}</section>
    <div class="smGrid"><section class="smCard"><h2>Plays</h2><ol class="smFeed" data-live="feed"></ol></section><section class="smCard"><h2>${rp.nba ? "Three minutes at a time" : "Drives"}</h2><p class="smNote">Tap ${rp.nba ? "a stretch" : "a drive"} to jump to it. Final score: ${esc(d.meta.away.abbr)} ${away}, ${esc(d.meta.home.abbr)} ${home}.</p><div class="smDrives" data-live="drives"></div></section><section class="smCard wide"><h2>Box score so far</h2><div class="smTwo" data-live="box"></div></section></div>`;
  }
  function replayHtml(d, r, file) {
    openSim(d, r, st.sim, file);
    const kind = FEATURED.find(([k]) => r.featured[k] === st.sim)?.[0];
    return `<div class="smChips" role="group" aria-label="Choose a simulated game">${FEATURED.filter(([k]) => r.featured[k] != null).map(([k, t]) => `<button type="button" data-feature="${k}" aria-pressed="${k === kind}">${t}</button>`).join("")}<button type="button" data-random aria-pressed="${!kind}">Random</button></div>
    ${replayCards(d, `<p class="smFoot">${kind ? "" : "Random sim. "}Sim ${st.sim + 1} of ${r.sims.length} stored. ${esc(`As of ${when(r.as_of)} · ${r.of.toLocaleString()} sims`)}. One possible game, not a prediction.</p>${r.as_of < d.meta.as_of ? `<p class="smAlert">These replays come from an earlier run than the other tabs (${esc(when(d.meta.as_of))}), so they may miss late news.</p>` : ""}`)}`;
  }
  const downText = n => `${["", "1st", "2nd", "3rd", "4th"][n.down]} & ${n.togo >= n.y ? "goal" : n.togo}`;
  function drawReplay(moved = false) {
    if (!rp || !root.querySelector("[data-live=field]")) return;
    if (rp.nba) return drawHoops(moved);
    const { plays, teams, name } = rp, i = st.at, p = plays[i], next = plays[i + 1], drive = rp.of.get(i), live = k => root.querySelector(`[data-live=${k}]`), wide = live("field").clientWidth || 340, end = !next, ball = next ? next.side : p.side;
    live("score").innerHTML = `<div class="smScore">${[1, 0].map(s => `<span class="${s === ball && !end ? "ball" : ""}">${badge(teams[s])}<strong${moved && p.points && s === p.to ? ' class="up"' : ""}>${p.score[s]}</strong>${s === ball && !end ? `<svg class="has" viewBox="-10 -7 20 14" width="22" height="15" role="img" aria-label="has the ball">${football}</svg>` : ""}</span>`).join(`<span class="mid"><b>${end ? "Final" : quarterText(next.quarter) + " " + clockText(next.quarter, next.clock)}</b><small>${end ? (p.quarter > 4 ? "after overtime" : "") : next.down ? esc(downText(next)) : "Kickoff next"}</small></span>`)}</div><p class="smNow">${esc(describe(p, next, name, teams))}</p>`;
    clearTimeout(clean);
    hold = moved && p.points ? { 1: 2600, 2: 1700, 4: 1000 }[st.speed] : 0;
    live("field").innerHTML = field(wide, plays, drive, i, teams, hold ? hold * .36 : moved ? Math.min(650, 900 / st.speed) : 0);
    const party = live("cheer");
    party.style.setProperty("--t", hold + "ms");
    party.innerHTML = hold ? cheer(wide, plays, drive, i, teams, name) : "";
    if (hold) clean = setTimeout(() => { party.innerHTML = ""; }, hold);
    live("win").innerHTML = winLine(wide, plays, i, teams).svg;
    live("feed").innerHTML = plays.slice(0, i + 1).reverse().slice(0, 60).map(q => `<li class="${q.points ? "score" : ""}"><small>${quarterText(q.quarter)} ${clockText(q.quarter, q.clock)} · ${esc(teams[q.side].abbr)}${q.down ? " " + esc(downText(q)) : ""}</small>${esc(describe(q, plays[q.i + 1], name, teams))}${q.points ? ` <b>${esc(teams[1].abbr)} ${q.score[1]}, ${esc(teams[0].abbr)} ${q.score[0]}</b>` : ""}</li>`).join("");
    live("drives").innerHTML = rp.drives.map(x => `<button type="button" data-drive="${x.plays[0].i}" ${x === drive ? 'aria-current="true"' : ""}>${badge(teams[x.side])}<span><b>${esc(x.result)}</b><small>${x.count} ${x.count === 1 ? "play" : "plays"}, ${num(x.yards, 0)} yards, ${Math.floor(x.time / 60)}:${String(x.time % 60).padStart(2, "0")}</small></span><span class="end">${x.points ? `${x.score[1]}–${x.score[0]}` : ""}</span></button>`).join("");
    const box = boxOf(plays.slice(0, i + 1)), show = { ATT: b => `${b.CMP || 0} of ${b.ATT}, ${b.PASSY || 0} yds${b.PASSTD ? `, ${b.PASSTD} TD` : ""}${b.INT ? `, ${b.INT} int` : ""}`, RUSH: b => `${b.RUSH} for ${num(b.RUSHY || 0, 0)}${b.RUSHTD ? `, ${b.RUSHTD} TD` : ""}`, REC: b => `${b.REC} for ${num(b.RECY || 0, 0)}${b.RECTD ? `, ${b.RECTD} TD` : ""}` };
    live("box").innerHTML = ["away", "home"].map(w => `<div><h3>${esc(teams[w === "home" ? 0 : 1].name)}</h3>${[["Passing", "ATT", "PASSY"], ["Rushing", "RUSH", "RUSHY"], ["Receiving", "REC", "RECY"]].map(([t, k, by]) => { const list = [...box].filter(([n, b]) => b[k] && rp.person(n)?.team === w).sort((a, b) => (b[1][by] || 0) - (a[1][by] || 0)); return list.length ? `<h4>${t}</h4>${list.map(([n, b]) => `<p><span>${esc(name(n))}</span><b>${esc(show[k](b))}</b></p>`).join("")}` : ""; }).join("") || `<p>No stats yet</p>`}</div>`).join("");
    const play = root.querySelector("[data-play]"), seek = root.querySelector("[data-seek]");
    play.textContent = timer ? "Pause" : end ? "Replay" : "Play"; seek.value = i; seek.setAttribute("aria-valuetext", `${quarterText(p.quarter)} ${clockText(p.quarter, p.clock)}`);
    if (end && timer) { stop(); play.textContent = "Replay"; }
  }
  function drawHoops(moved) {
    const { plays, teams, name } = rp, i = st.at, p = plays[i], end = i === plays.length - 1, stretch = rp.of.get(i), live = k => root.querySelector(`[data-live=${k}]`), wide = live("field").clientWidth || 340;
    live("score").innerHTML = `<div class="smScore">${[1, 0].map(s => `<span>${badge(teams[s])}<strong${moved && p.points && s === p.side ? ' class="up"' : ""}>${p.score[s]}</strong></span>`).join(`<span class="mid"><b>${end ? "Final" : `${quarterText(p.quarter)} ${minuteText(p.end)}`}</b><small>${end && p.quarter > 4 ? "after overtime" : ""}</small></span>`)}</div><p class="smNow">${esc(hoopText(p, name))}</p>`;
    hold = moved && p.points ? { 1: 1900, 2: 1100, 4: 600 }[st.speed] : 0;
    live("field").innerHTML = court(wide, plays, i, teams, moved ? Math.min(800, 1100 / st.speed) : 0);
    live("win").innerHTML = winLine(wide, plays, i, teams, true).svg;
    live("feed").innerHTML = plays.slice(0, i + 1).reverse().slice(0, 60).map(q => `<li class="${q.points ? "score" : ""}"><small>${quarterText(q.quarter)} ${minuteText(q.end)} · ${esc(teams[q.side].abbr)}</small>${esc(hoopText(q, name))}${q.points ? ` <b>${esc(teams[1].abbr)} ${q.score[1]}, ${esc(teams[0].abbr)} ${q.score[0]}</b>` : ""}</li>`).join("");
    live("drives").innerHTML = rp.drives.map(x => { const [h, a] = x.points, best = h === a ? null : teams[h > a ? 0 : 1]; return `<button type="button" data-drive="${x.plays[0].i}" ${x === stretch ? 'aria-current="true"' : ""}>${best ? badge(best) : `<i class="smBadge even">Even</i>`}<span><b>${quarterText(x.quarter)}, ${minuteText(x.top)} to ${minuteText(x.low)}</b><small>${esc(teams[1].abbr)} ${a}, ${esc(teams[0].abbr)} ${h} in this stretch</small></span><span class="end">${x.score[1]}–${x.score[0]}</span></button>`; }).join("");
    const box = hoopBox(plays.slice(0, i + 1));
    live("box").innerHTML = [1, 0].map(s => { const list = [...box].filter(([n]) => rp.person(n).team === SIDES[s]).sort((a, b) => b[1].PTS - a[1].PTS || b[1].REB - a[1].REB); return `<div><h3>${esc(teams[s].name)}</h3>${list.length ? `<table><thead><tr><th scope="col">Player</th><th scope="col">Pts</th><th scope="col">Reb</th><th scope="col">Ast</th><th scope="col">3PM</th></tr></thead><tbody>${list.map(([n, b]) => `<tr><th scope="row">${esc(name(n))}</th><td>${b.PTS}</td><td>${b.REB}</td><td>${b.AST}</td><td>${b["3PM"]}</td></tr>`).join("")}</tbody></table>` : "<p>No stats yet</p>"}</div>`; }).join("");
    const play = root.querySelector("[data-play]"), seek = root.querySelector("[data-seek]");
    if (end) stop();
    play.textContent = timer ? "Pause" : end ? "Replay" : "Play"; seek.value = i; seek.setAttribute("aria-valuetext", `${quarterText(p.quarter)} ${minuteText(p.end)}`);
  }
  // Only stepping to the next play sets off a score. Jumping past one, or dragging, does not.
  function goTo(i, step = i === st.at + 1) { const before = st.at; st.at = clamp(i, 0, rp.plays.length - 1); drawReplay(step && st.at !== before); }
  function run() { stop(); hold = 0; const tick = () => { timer = setTimeout(() => { if (!root.isConnected || !root.querySelector("[data-play]")) return stop(); goTo(st.at + 1); if (timer) tick(); }, Math.max(1300 / st.speed, hold)); }; tick(); }

  // ---------- your own run ----------
  // The engines are in sim-engine.js (NFL) and nba-engine.js. Games played here stay on this page and are never saved.
  const MANY = 1000, own = new Map();
  let busy = null;
  const canRun = d => !!d.setup && (isNba(d.meta) ? typeof NbaEngine : typeof SimEngine) !== "undefined";
  // Starts over when a new simulation of the game has been published.
  function mine(d) {
    const id = d.meta.game;
    if (own.get(id)?.as_of !== d.meta.as_of) own.set(id, { as_of: d.meta.as_of, wins: [0, 0, 0], last: null, many: null, show: null, error: "" });
    return own.get(id);
  }
  const winner = ([home, away]) => home > away ? 0 : away > home ? 1 : 2;
  // Whole-number results as a distribution, like the ones in the files.
  function distOf(values) {
    const v = [...values].sort((a, b) => a - b), n = Array(v.at(-1) - v[0] + 1).fill(0);
    for (const x of v) n[x - v[0]]++;
    return { mean: sum(v) / v.length, q: [.1, .25, .5, .75, .9].map(p => v[Math.ceil(p * v.length) - 1]), from: v[0], n };
  }
  async function runOwn(d, count) {
    if (busy) return;
    const my = mine(d), here = () => st.game === d.meta.game && ["yours", "play"].includes(st.tab) && !st.player && st.top === "games", say = t => { const b = here() && root.querySelector(`[data-run="${count}"]`); if (b) b.textContent = t; };
    busy = count; my.error = ""; stop();
    try {
      await go({ tab: shared ? "play" : "yours", player: null });
      my.game ??= isNba(d.meta) ? NbaEngine.prepare(d.setup) : SimEngine.prepare(await get(d.setup.engine), d.setup);
      const seeds = crypto.getRandomValues(new Uint32Array(count));
      if (count === 1) { const g = my.game.play(seeds[0]); my.last = { seed: seeds[0], score: g.score, plays: g.plays || hoopJoin(g.events) }; my.wins[winner(my.last.score)]++; my.show = "one"; }
      else {
        const scores = [];
        // In short bursts, so that the page keeps answering.
        while (scores.length < count) {
          for (const until = performance.now() + 40; scores.length < count && performance.now() < until;) scores.push(my.game.score ? my.game.score(seeds[scores.length]) : my.game.play(seeds[scores.length]).score);
          say(`${scores.length.toLocaleString()} of ${count.toLocaleString()}`);
          await new Promise(r => setTimeout(r));
        }
        my.many = scores; my.show = "many";
      }
    } catch (e) { my.error = e.message || "Check your connection."; }
    busy = null;
    if (here()) await draw();
  }
  function manyCard(d, scores) {
    const m = d.meta, H = m.home.abbr, A = m.away.abbr, margins = scores.map(([h, a]) => h - a), totals = scores.map(([h, a]) => h + a), margin = distOf(margins), total = distOf(totals), s = d.margin.line, t = d.total.line, share = f => margins.filter(f).length / scores.length, avg = i => num(sum(scores.map(x => x[i])) / scores.length);
    const rows = [[`${A} wins`, pxText(share(v => v < 0), share(v => v > 0)), pxText(d.win.away, d.win.home)], [`${H} wins`, pxText(share(v => v > 0), share(v => v < 0)), pxText(d.win.home, d.win.away)], [`${A} average points`, avg(1), num(d.score.away.mean)], [`${H} average points`, avg(0), num(d.score.home.mean)],
      ...(s ? [[`${H} covers ${s.value > 0 ? "−" : "+"}${Math.abs(s.value)}`, pxText(split(margin, s.value).over, split(margin, s.value).under), pxText(s.over, 1 - s.over - s.push)]] : []), ...(t ? [[`Over ${t.value}`, pxText(split(total, t.value).over, split(total, t.value).under), pxText(t.over, 1 - t.over - t.push)]] : [])];
    const foot = `<p class="smFoot">Your ${scores.length.toLocaleString()} games · inputs as of ${esc(when(m.as_of))}</p>`;
    return `<div class="smGrid"><section class="smCard"><h2>Your ${scores.length.toLocaleString()} games</h2><p class="smLead">Chances from ${scores.length.toLocaleString()} games can be off by about ${Math.round(98 / Math.sqrt(scores.length))} points just by luck, so small gaps mean nothing.</p>${tableHtml(["", "Yours", `All ${m.sims.toLocaleString()}`], rows)}${foot}</section>${chart("mine", "Winning margin in your games", w => histogram(w, margin, { title: "Winning margin in your games", line: s?.value, lineLabel: s && "Spread", classes: { over: "home", under: "away", push: "push" }, say: v => v === 0 ? "Tie" : `${v > 0 ? H : A} ${Math.abs(v)}`, unit: "Margin" }), foot, { key: key(["away", `${A} ${s ? "covers" : "side"}`], ["home", `${H} ${s ? "covers" : "side"}`]) })}</div>`;
  }
  function yoursHtml(d) {
    if (!canRun(d)) return `<p class="smNote">You can't run this game yourself yet. It opens up with the next update of its simulation.</p>`;
    const m = d.meta, my = mine(d), teams = [m.home, m.away], [h, a, t] = my.wins, played = h + a + t, off = busy ? "disabled" : "", s = my.show === "one" && my.last;
    if (s) { const id = ["own", m.game, my.as_of, s.seed, played].join("|"); if (rp?.id !== id) { openPlays(d, id, null, s.plays, my.game.names); st.at = s.plays.length - 1; } }
    const result = s ? `${winner(s.score) === 2 ? "It ended in a tie" : `${teams[winner(s.score)].name} won`}, ${Math.max(...s.score)}–${Math.min(...s.score)}` : "";
    return `<section class="smCard"><h2>${result ? esc(result) : "Run your own"}</h2><p class="smLead">${result ? `That's one possible game, not a prediction. The full simulation has ${esc(m.away.abbr)} at ${pxText(d.win.away, d.win.home)} to win and ${esc(m.home.abbr)} at ${pxText(d.win.home, d.win.away)}.` : `Your browser plays this game ${isNba(m) ? "possession by possession, with today's teams and players" : "snap by snap, with today's teams, players and weather"}. Every run ends differently.`}</p>
    <div class="smRun"><button type="button" class="smGo" data-run="1" ${off}>${busy === 1 ? "Playing…" : played ? "Run it again" : "Run the game"}</button><button type="button" class="smBack" data-run="${MANY}" ${off}>${busy === MANY ? "Starting…" : `Run ${MANY.toLocaleString()} games`}</button></div>${my.error ? `<p class="smAlert" role="alert">That didn't work. ${esc(my.error)}</p>` : ""}${played > 1 ? `<p class="smNote">Your ${played} single games: ${esc(m.away.abbr)} won ${a}, ${esc(m.home.abbr)} won ${h}${t ? `, tied ${t}` : ""}.</p>` : ""}</section>
    ${s ? replayCards(d, `<p class="smFoot">Your own game · inputs as of ${esc(when(m.as_of))}. Press Replay to watch it from the ${isNba(m) ? "tip" : "kickoff"}.</p>`) : my.show === "many" ? manyCard(d, my.many) : ""}`;
  }

  // Says up front which weeks were graded from projections published before kickoff.
  function weeksNote(weeks) {
    const live = weeks.filter(w => w.live).length, back = weeks.length - live, count = n => `${n} ${n === 1 ? "week" : "weeks"}`;
    if (!weeks.length) return "";
    if (!live) return `These weeks are a backtest, replayed after the games. Live grades start with ${weekSaid(weeks.at(-1).week + 1)}.`;
    return `${count(live)} graded live, from projections published before kickoff.${back ? ` ${count(back)} ${back === 1 ? "is" : "are"} a backtest, replayed after the games.` : ""}`;
  }
  // Beating a coin flip can come from overs losing more often than not, so show what that alone would score.
  function overNote(s) {
    const n = s.calibration.reduce((a, c) => a + c[2], 0), hit = s.calibration.reduce((a, c) => a + c[1] * c[2], 0) / n;
    return n ? `That isn't proof of beating the book. Overs hit ${(hit * 100).toFixed(1)}% of the time on all ${n.toLocaleString("en-US")} props graded, and always giving that share would score ${(hit * (1 - hit)).toFixed(3)}.` : "";
  }
  // Bets the simulator gave an average gain, saved before the tip and graded after, next to the same bets in the past test.
  function betsHtml(b, foot) {
    const cell = v => !v?.n ? "<td>—</td>" : `<td>${v.record[0]}–${v.record[1]}${v.record[2] ? `–${v.record[2]}` : ""}<small>${signed(v.got * 100)}¢</small></td>`, l = b.live, n = l.all.n;
    const rows = [["all", "Every bet it liked"], ["spread", "Spreads"], ["total", "Totals"], ["win", "To win"], ["favorites", "Clear favorites to win"]];
    const sure = n > 1 && l.all.range[0] > 0 ? "So far that is more than luck would explain." : n > 1 && l.all.range[1] < 0 ? "So far they are losing by more than luck would explain." : "That is too few to rule out luck.";
    return `<section class="smCard"><h2>Bets the simulator liked</h2><p class="smLead">${n ? `${n.toLocaleString("en-US")} bets from ${b.games} game${b.games === 1 ? "" : "s"}, saved before the tip. ${sure}` : "We save these before each tip and grade them the next morning. None have been graded yet."}</p><table><thead><tr><th scope="col">Bet</th><th scope="col">Live</th><th scope="col">Past test</th></tr></thead><tbody>${rows.map(([k, t]) => `<tr><th scope="row">${t}</th>${cell(l[k])}${cell(b.past?.[k])}</tr>`).join("")}</tbody></table><p class="smNote">Won and lost, with the average result of each $1 bet below. ${b.past ? `The past test covers ${b.past.games.toLocaleString("en-US")} games from ${b.past.from}-${String(b.past.from + 1).slice(2)} on. ` : ""}A clear favorite is a team the book gives at least a 60% chance. These are not picks.</p>${foot}</section>`;
  }
  // How the picks saved before each game did. Files come from picks/grade.py.
  const LISTS = [["day", "Daily top 10", "The ten biggest edges of each day, as Best plays showed them.", 1100], ["game", "Each game", "Up to ten of the biggest edges in each game, one per player.", 1000], ["props", "All props", "Every prop with a line, on the side the simulator leaned to.", 1600], ["games", "Game picks", "A spread, a total and a winner for every game.", 1000]];
  const KIND = { spread: "Spreads", total: "Totals", winner: "Winners" };
  function savedHtml(x) {
    if (!x?.groups || !Object.keys(x.groups).length) return `<section class="smCard wide"><h2>Model's saved picks</h2><p class="smLead">We save every pick before its game starts and grade it the next morning. None have been graded yet.</p></section>`;
    const [key, name, what, enough] = LISTS.find(l => l[0] === st.list && x.groups[l[0]]) || LISTS.find(l => x.groups[l[0]]), g = x.groups[key], t = g.all, n = v => v.toLocaleString("en-US"), rec = v => `${v[0]}–${v[1]}${v[2] ? `–${v[2]}` : ""}`, cents = v => `${signed(v * 100)}¢`;
    const span = (r, f) => r ? `${f(r[0])} to ${f(r[1])}` : "too few games", tile = (l, v, note) => `<div><small>${l}</small><strong>${v}</strong><small>${note}</small></div>`;
    const cell = v => `<td>${rec(v.record)}<small>${v.rate == null ? "" : pct(v.rate)}</small></td><td>${v.range ? span(v.range.map(p => clamp(p, 0, 1)), pct) : "—"}</td><td>${v.money ? `${cents(v.money.got)}<small>${v.money.n === v.n ? "" : `on ${n(v.money.n)}`}</small>` : "—"}</td>`, row = (l, v) => `<tr><th scope="row">${esc(l)}<small>${n(v.n)} ${v.n === 1 ? "pick" : "picks"}</small></th>${cell(v)}</tr>`;
    const luck = t.n < enough ? `${n(t.n)} picks can't show whether this beats the book. That takes about ${n(enough)}, even for a large edge of 5 points.` : t.money?.range ? t.money.range[0] > 0 ? "It has made money by more than luck would explain." : t.money.range[1] < 0 ? "It has lost money by more than luck would explain." : "The return is still within what luck can explain." : "There are enough picks to read the win rate, but without prices we can't say if it would have paid.";
    const b = t.book, versus = b ? `On ${n(b.n)} priced picks, the model's chances scored ${b.ours.toFixed(3)} and the book's ${b.theirs.toFixed(3)}. Lower is better${b.range && (b.range[0] > 0 || b.range[1] < 0) ? "." : ", and the difference could be luck."}` : t.brier == null ? "" : `The model's chances scored ${t.brier.toFixed(3)}. A coin flip scores 0.250, and lower is better. The book's chances can't be scored without prices.`;
    const f = x.first_td, scorer = key === "games" && f ? ` First touchdowns: over ${n(f.games)} ${f.games === 1 ? "game" : "games"}, ${n(f.won)} came from players we listed, and we expected ${f.expected.toFixed(1)}.` : key === "games" ? [["first_basket", "First baskets"], ["double_double", "Double-doubles"]].filter(([k]) => x[k]).map(([k, t]) => ` ${t}: ${n(x[k].won)} came in over ${n(x[k].games)} ${x[k].games === 1 ? "game" : "games"}, and we expected ${x[k].expected.toFixed(1)}.${x[k].got == null ? "" : ` Betting every one of the ${n(x[k].priced)} with a price returned ${cents(x[k].got)} per $1.`}`).join("") : "";
    return `<section class="smCard wide"><h2>Model's saved picks</h2><p class="smLead">Saved before each game and graded after. Live picks only, no replays. ${esc(what)}</p><div class="smChips" role="group" aria-label="List">${LISTS.filter(l => x.groups[l[0]]).map(l => `<button type="button" data-list="${l[0]}" aria-pressed="${l[0] === key}">${l[1]}</button>`).join("")}</div><p class="smAlert">${luck}</p>
    <div class="smTiles">${tile("Record", rec(t.record), `${n(t.games)} ${t.games === 1 ? "game" : "games"}${t.void ? `, ${n(t.void)} void` : ""}`)}${tile("Won", t.rate == null ? "—" : pct(t.rate), `we expected ${t.expected == null ? "—" : pct(t.expected)}`)}${tile("Per $1", t.money ? cents(t.money.got) : "—", t.money ? `on ${n(t.money.n)} with a price` : "no prices")}${tile("Lines moved to model", t.moves ? pct(t.moves.toward / t.moves.n) : "—", t.moves ? `${pct(t.moves.away / t.moves.n)} moved against the model` : "not measured yet")}</div>
    <table class="smSaved"><thead><tr><th scope="col">${esc(name)}</th><th scope="col">Won–lost</th><th scope="col">Luck range</th><th scope="col">Per $1</th></tr></thead><tbody>${row("All", t)}${Object.entries(g.sides).sort().map(([k, v]) => row(k === "over" ? "Overs" : "Unders", v)).join("")}${Object.entries(g.stats).sort((a, b) => b[1].n - a[1].n).map(([k, v]) => row(KIND[k] || STAT[k] || k, v)).join("")}</tbody></table>
    <p class="smNote"><b>Luck range</b> is where the true win rate could be, given how many games we have. It needs five games. <b>Per $1</b> is the average result of a $1 bet and is blank when we had no price${st.league === "nfl" ? ". Many NFL props have none" : ""}. ${versus}${scorer}</p><p class="smFoot">${x.from ? `Games from ${esc(day(dayKey(x.from)))} to ${esc(day(dayKey(x.to)))} · ` : ""}updated ${esc(when(x.updated))}</p></section>`;
  }
  function recordHtml(x) {
    const s = x.stats.find(v => v.stat === st.record) || x.stats[0], g = x.games, all = s.stat === "all", name = v => v === "all" ? "All props" : STAT[v] || v, b = s.brier, b3 = v => v == null ? "—" : v.toFixed(3), foot = `<p class="smFoot">Games from ${esc(day(x.from))} to ${esc(day(x.to))} · updated ${esc(when(x.updated))}</p>`;
    const worst = Math.max(0, ...s.calibration.filter(c => c[2] >= 100).map(c => Math.abs(c[0] - c[1]))), few = !s.calibration.some(c => c[2] >= 100), row = (t, a, c) => `<tr><th scope="row">${t}</th><td>${a ?? "—"}</td><td>${c ?? "—"}</td></tr>`, wins = b.sim != null && b.old != null && b.sim < b.old;
    const rec = v => `${v[0]}–${v[1]}${v[2] ? `–${v[2]}` : ""}`;
    return `<div class="smBar"><label>Stat <select data-record>${x.stats.map(v => `<option value="${esc(v.stat)}" ${v === s ? "selected" : ""}>${esc(name(v.stat))}</option>`).join("")}</select></label></div>
    <section class="smCard"><h2>${esc(name(s.stat))}</h2><p class="smLead">Over ${s.n.toLocaleString()} props, the simulator ${b.sim == null ? "hasn't been scored yet" : `${wins ? "beat" : "didn't beat"} the site's current model${b.sim < .25 ? " and a coin flip" : ", but not a coin flip"}`}. Lower scores are better.${b.sim != null && b.sim < .25 ? " " + overNote(s) : ""}${b.book != null && b.book < b.sim ? " DraftKings' own prices did slightly better than the simulator." : ""}</p>${x.note ? `<p class="smAlert">${esc(x.note)}</p>` : ""}${x.weeks?.length ? `<p class="smAlert">${weeksNote(x.weeks)}</p>` : ""}<div class="smTiles"><div><small>Simulator</small><strong>${b3(b.sim)}</strong><small>Brier score</small></div><div><small>Current model</small><strong>${b3(b.old)}</strong><small>Brier score</small></div><div><small>Coin flip</small><strong>0.250</strong><small>Brier score</small></div><div><small>Book, no-vig</small><strong>${b3(b.book)}</strong><small>${b.book == null ? "needs prices we don't have" : "Brier score"}</small></div></div>${s.crps?.sim != null && s.crps.old != null ? `<p class="smNote">Scoring the whole range of outcomes (CRPS): simulator ${s.crps.sim.toFixed(2)}, current model ${s.crps.old.toFixed(2)}.</p>` : ""}${foot}</section>
    <div class="smGrid">${chart("calibration", "When it says 60%, does it happen 60% of the time?", w => calibration(w, s.calibration), foot, { lead: `Dots on the dashed line are perfect. The shaded band is our goal, within 3 points. ${few ? "No group has 100 props yet, so don't read much into this." : `The furthest group with 100 or more props is ${(worst * 100).toFixed(1)} points off.`} Thin bars show how much could be luck.` })}
    <section class="smCard"><h2>Ranges</h2><table><thead><tr><th scope="col">Range</th><th scope="col">Results inside</th><th scope="col">Goal</th></tr></thead><tbody>${row("50% range", s.inside["50"] == null ? null : (s.inside["50"] * 100).toFixed(1) + "%", "50%")}${row("80% range", s.inside["80"] == null ? null : (s.inside["80"] * 100).toFixed(1) + "%", "77 to 83%")}</tbody></table>
    <h2 class="gap">Did lines move toward the model?</h2>${s.clv?.n ? `<div class="smWin" role="img" aria-label="Line movement"><span class="home" style="flex:${s.clv.toward}"></span><span class="tie" style="flex:${s.clv.n - s.clv.toward - s.clv.away}"></span><span class="away" style="flex:${s.clv.away}"></span></div><div class="smWinText"><span><i class="k home"></i>Toward model <b>${pct(s.clv.toward / s.clv.n)}</b></span><span><i class="k tie"></i>No move <b>${pct(1 - (s.clv.toward + s.clv.away) / s.clv.n)}</b></span><span><i class="k away"></i>Away <b>${pct(s.clv.away / s.clv.n)}</b></span></div><p class="smNote">From the opening to the last line on ${s.clv.n.toLocaleString()} props. More moves toward us than away means the model saw it before the market did.</p>` : `<p class="smNote">Not measured yet.</p>`}${foot}</section>
    ${all && x.weeks?.length ? chart("weeks", "Week by week", w => weeksChart(w, x.weeks), foot, { lead: "Brier score for all props. Below the dashed line beats a coin flip.", key: key(["line sim", "Simulator"], ["line old", "Current model"]) }) : ""}
    ${all && x.bets ? betsHtml(x.bets, `<p class="smFoot">${x.bets.from ? `Live since ${esc(day(x.bets.from))} · ` : ""}updated ${esc(when(x.updated))}</p>`) : ""}
    ${all && g ? `<section class="smCard"><h2>Games</h2><table><thead><tr><th scope="col">Average miss, ${g.n} games</th><th scope="col">Simulator</th><th scope="col">Closing line</th></tr></thead><tbody>${row("Margin, points", num(g.margin.sim), num(g.margin.line))}${row("Total, points", num(g.total.sim), num(g.total.line))}${row("Winner, Brier score", b3(g.win_brier.sim), b3(g.win_brier.line))}</tbody></table>${g.ats ? `<p class="smNote">Against the spread ${rec(g.ats)}, over/under ${rec(g.ou)}. Records like those break even at ${odds(betAt(g.ats[0], g.ats[1]))} and ${odds(betAt(g.ou[0], g.ou[1]))}, and books usually charge −110.</p>` : `<p class="smNote">The simulator is aimed at the betting line, so the two should be about the same.</p>`}${foot}</section>` : ""}</div>`;
  }

  // ---------- best plays ----------
  // The rules here are replayed on past games by sim/backtest/plays.py and nba/plays.py, so change them together.
  const PROPS = { nfl: ["PASSY", "RUSHY", "RECY", "REC"], nba: ["PTS", "REB", "AST", "3PM", "PRA"] }, LEADERS = { nfl: ["PASSY", "PASSTD", "RUSHY", "RECY", "REC", "TD"], nba: ["PTS", "REB", "AST", "3PM", "PRA"] };
  const LEAST = { PASSY: 100, RUSHY: 15, RECY: 15, REC: 1.5, PTS: 8, REB: 3, AST: 2, "3PM": 1, PRA: 12 }, LISTED = ["PASSY", "CMP", "ATT", "PASSTD", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "FGM", "KPTS", "TD"], PRICED = ["REC", "PASSTD", "INT"], RANK_WITH_PRICES = false;
  const PLAYS = .5, PICKS = 10;
  // The simulator's average and range before the pull toward the book.
  const ownOf = x => x.line?.own || x, ownOver = l => l.raw ?? l.over / (1 - l.push);
  const leagueOf = m => isNba(m) ? "nba" : "nfl", likely = p => p.p_play >= PLAYS;
  // Most of one stat. Touchdowns are ranked by the chance of scoring at all.
  const leaders = (files, stat) => files.flatMap(d => d.players.filter(p => likely(p) && p.stats[stat]).map(p => ({ d, p, stat, x: p.stats[stat], value: stat === "TD" ? atLeastOne(p.stats[stat]) : ownOf(p.stats[stat]).mean }))).sort((a, b) => b.value - a.value);
  // Where the simulator on its own is furthest from the book, one prop per player. Until RANK_WITH_PRICES is on, NFL lines count as even, priced or not.
  // On PRICED props the book moves the price more than the line, so they are left out until then (sim/priced.py).
  // The page shows the list picks/save.py saved by this same rule. This copy is what the tests compare that file with.
  function gaps(files) {
    const out = [];
    for (const d of files) for (const p of d.players.filter(likely)) {
      const nba = isNba(d.meta), all = Object.entries(p.stats).filter(([s, x]) => x.line && x.line.push < 1 && (nba ? x.line.book_over != null && x.line.price?.[1] != null : LISTED.includes(s) && (!PRICED.includes(s) || RANK_WITH_PRICES && x.line.price?.[1] != null))).map(([stat, x]) => {
        const sim = ownOver(x.line), book = nba ? x.line.book_over : RANK_WITH_PRICES ? fairOver(x.line.price) ?? .5 : .5, over = sim > book;
        const c = split(x, x.line.value); // after the pull toward the book, so it sets the price but not the order
        return { d, p, stat, over, win: over ? c.over : c.under, lose: over ? c.under : c.over, line: x.line.value, price: x.line.price?.[over ? 0 : 1] ?? null, sim: over ? sim : 1 - sim, book: over ? book : 1 - book, gap: Math.abs(sim - book) };
      }).sort((a, b) => b.gap - a.gap);
      out.push(...all.slice(0, 1));
    }
    return out.sort((a, b) => b.gap - a.gap);
  }
  const who = (r, note) => `<th scope="row"><button type="button" class="smName" data-player="${esc(r.p.id)}" data-stat="${esc(r.stat)}" data-in="${esc(r.d.meta.game)}">${esc(r.p.name)}</button><small>${esc(r.d.meta[r.p.team].abbr)} ${note}${r.p.p_play < .97 ? ` · ${pct(r.p.p_play)} to play` : ""}</small></th>`;
  // The side the simulator leans to on each line, against the best price for it. edge is the model's chance of winning (after the lean on the
  // book, pushes aside) minus the chance the price implies. One play per player unless a stat is picked. Nothing here has been shown to win.
  function against(files, stat, costs = new Map(), now = Date.now(), every = false, holds = new Map(), last = () => false) {
    // last(game, player, stat): props to put below the rest, and to use for a player only when he has no other.
    const out = [], order = (a, b) => a.last - b.last || rank(b) - rank(a);
    for (const d of files) if (Date.parse(d.meta.kickoff) > now && !holds.has(d.meta.game)) for (const p of d.players.filter(likely)) {
      const all = (stat ? [stat] : PROPS[leagueOf(d.meta)]).map(s => {
        const x = p.stats[s], l = x?.line;
        // Without a price, the NFL correction treats a line as even, which these markets aren't.
        if (!l || !isNba(d.meta) && PRICED.includes(s) && !l.price) return null;
        const side = ownOver(l) >= .5 ? "over" : "under", c = split(x, l.value), win = c[side], lose = c[side === "over" ? "under" : "over"], top = topPrice(costs.get(d.meta.game), p.id, s, l.value, side);
        const price = top ? top[side] : l.price?.[side === "over" ? 0 : 1];
        return isPrice(price) && win + lose > 0 ? { d, p, stat: s, x, side, line: l.value, price, book: top ? top.book : "DraftKings", edge: win / (win + lose) - implied(price), late: lateEdge(x, side), last: last(d.meta.game, p.id, s) } : null;
      }).filter(r => r && (every || r.edge >= .005)).sort(order);
      out.push(...every ? all : all.slice(0, 1));
    }
    return out.sort(order);
  }
  // One player's lines in a coming game for his own page: first the ones with a model number, the biggest gap to the price on top, then the rest by the book alone.
  // Each row: { stat, line, side, price, book, edge, chance, was, books }. A row without a model number has no side. Nothing is compared while a game is held.
  function playerLines(file, costs, id, held = null, now = Date.now()) {
    const d = current(file, costs), games = new Map([[d.meta.game, costs]]);
    const ranked = held ? [] : against([d], null, games, now, true).filter(r => r.p.id === id).map(r => {
      const books = booksFor(costs, id, r.stat), c = split(r.x, r.line);
      return { stat: r.stat, line: r.line, side: r.side, price: r.price, book: r.book, edge: r.edge, late: r.late, chance: c[r.side] / (c.over + c.under), was: r.x.line.was?.value ?? null, books: books.length ? books : [{ book: r.book, line: r.line, [r.side]: r.price }] };
    });
    const seen = new Set(ranked.map(r => r.stat)), order = Object.keys(STAT), place = s => order.includes(s) ? order.indexOf(s) : order.length;
    const rest = Object.keys(costs.players?.[id] || {}).filter(s => !seen.has(s)).map(stat => {
      const books = booksFor(costs, id, stat), often = l => books.filter(b => b.line === l).length;
      return { stat, line: books.reduce((a, b) => often(b.line) > often(a) ? b.line : a, books[0]?.line), books };
    }).filter(r => r.books.some(b => isPrice(b.over) || isPrice(b.under))).sort((a, b) => place(a.stat) - place(b.stat));
    return [...ranked, ...rest];
  }
  // A team's players whose best line has the biggest gap to the model, one line each. A side that looks good only because the line moved is left out.
  function teamLines(file, costs, side, held = null, now = Date.now(), most = 4) {
    if (held) return [];
    const d = current(file, costs);
    return against([d], null, new Map([[d.meta.game, costs]]), now).filter(r => r.p.team === side && !r.late).slice(0, most).map(r => { const c = split(r.x, r.line); return { ...r, chance: c[r.side] / (c.over + c.under) }; });
  }
  // log (optional): a player's recent games. With it the list is the full board: recent hits, sorting, one game at a time and every book's price.
  function aboveCard(all, foot, costs = new Map(), log = null, holds = new Map()) {
    const files = all.filter(d => !holds.has(d.meta.game));
    if (!files.length) return `<section class="smCard wide"><h2>Sim against the line</h2>${heldNote(all, holds)}${foot}</section>`;
    const stats = PROPS[leagueOf(files[0].meta)], stat = stats.includes(st.prop) ? st.prop : null, every = against(files, stat, costs), board = all.length > 1 || !!log;
    const only = board && every.some(r => r.d.meta.game === st.only) ? st.only : "all", sort = board ? st.sort : "edge";
    // How often the player cleared this line, on the side picked, in his last ten games.
    const hits = r => { const last = log ? log(st.league, r.p.name, r.d.meta[r.p.team].abbr, r.stat).slice(0, 10) : []; return last.length ? { n: last.filter(v => r.side === "over" ? v > r.line : v < r.line).length, of: last.length } : null; };
    const recent = new Map(every.map(r => [r, hits(r)])), by = { edge: rank, hit: r => recent.get(r) && recent.get(r).of >= 5 ? recent.get(r).n / recent.get(r).of : -1, gap: r => Math.abs(ownOf(r.x).mean - r.line) / (r.line || 1) };
    const list = every.filter(r => only === "all" || r.d.meta.game === only).sort((a, b) => by[sort](b) - by[sort](a) || b.edge - a.edge).slice(0, board ? 40 : 12);
    const head = (k, t) => board ? `<th scope="col" aria-sort="${sort === k ? "descending" : "none"}"><button type="button" data-sort="${k}">${t}${sort === k ? " ▾" : ""}</button></th>` : `<th scope="col">${t}</th>`;
    const books = r => booksFor(costs.get(r.d.meta.game), r.p.id, r.stat).filter(b => b.line === r.line && isPrice(b[r.side]));
    const row = r => {
      const key = `${r.d.meta.game}|${r.p.id}|${r.stat}`, open = board && st.row === key, hit = recent.get(r), all = open ? books(r) : [];
      const price = `<b>${odds(r.price)}</b><small>${esc(r.book)}</small>`;
      return `<tr>${who(r, `${esc(small(r.stat))} · sim ${num(ownOf(r.x).mean)}`)}<td><b>${r.side === "over" ? "Over" : "Under"}</b><small>${r.line}</small>${movedFrom(r.x)}</td>${board ? `<td class="smHits"><b>${hit ? `${hit.n}/${hit.of}` : "—"}</b></td>` : ""}<td>${board ? `<button type="button" class="smAll" data-row="${esc(key)}" aria-expanded="${open}">${price}</button>` : price}</td><td><b>+${Math.round(r.edge * 100)}%</b></td></tr>${open ? `<tr class="smMore"><td colspan="5">${all.length ? all.map(b => `<span>${esc(b.book)} <b>${odds(b[r.side])}</b></span>`).join("") : "<span>Only DraftKings has this line right now.</span>"}</td></tr>` : ""}`;
    };
    const games = board && files.length > 1 ? `<label class="smPick">Game <select data-choose="only"><option value="all">Every game</option>${files.map(d => `<option value="${esc(d.meta.game)}"${d.meta.game === only ? " selected" : ""}>${esc(d.meta.away.abbr)} at ${esc(d.meta.home.abbr)}</option>`).join("")}</select></label>` : "";
    return `<section class="smCard wide"><h2>Sim against the line</h2><p class="smLead">Where the model's numbers beat the price by the most.</p>${heldNote(all, holds)}<div class="smChips" role="group" aria-label="Prop">${[["all", "All props"], ...stats.map(s => [s, label(s)])].map(([k, x]) => `<button type="button" data-prop="${k}" aria-pressed="${k === (stat || "all")}">${x}</button>`).join("")}</div>${games}${list.length ? `<table class="smPlays smVs${board ? " smBoard" : ""}"><thead><tr><th scope="col">Player</th><th scope="col">Pick</th>${board ? head("hit", "Last 10") : ""}<th scope="col">Best price</th>${head("edge", "Edge")}</tr></thead><tbody>${list.map(row).join("")}</tbody></table>` : `<p class="smNote">${files.every(d => Date.parse(d.meta.kickoff) <= Date.now()) ? "These games have started, so there is no list now." : "No price is better than the model's numbers right now."}</p>`}${board ? `<p class="smNote"><b>Last 10</b> is how many of the player's last games landed on the picked side of this line; a few games say little. Tap a price for every book.</p>` : ""}<p class="smNote"><b>Edge</b> is the model's chance for the pick minus the chance the price implies, so +5% means we give it 5 points more than the price needs to break even. The model's chance leans on the book, because the simulator alone has been overconfident. These edges haven't been shown to win. <b>Sim</b> is the simulator's own average before that lean.</p>${foot}</section>`;
  }
  const bestNote = (top, side = "over") => top ? `<small>best <span>${odds(top[side])}</span><br>${esc(top.book)}</small>` : "";
  function leadersCard(files, foot, costs = new Map()) {
    return `<section class="smCard wide"><h2>Projected leaders</h2><p class="smLead">The highest averages across the day's games. Anyone can have a bigger day, so the range shows where 80% of sims land. These are the simulator's own numbers, before it leans on the book.</p><div class="smLeaders">${LEADERS[leagueOf(files[0].meta)].map(s => { const td = s === "TD"; return `<table class="smPlays"><thead><tr><th scope="col">${td ? "Touchdowns" : label(s)}</th><th scope="col">${td ? "Scores" : "Average"}</th><th scope="col">${td ? "Average" : "Range"}</th></tr></thead><tbody>${leaders(files, s).slice(0, 5).map(r => `<tr>${who(r, esc(`${r.p.team === "home" ? "vs" : "at"} ${r.d.meta[r.p.team === "home" ? "away" : "home"].abbr}`) + (td ? bestNote(topPrice(costs.get(r.d.meta.game), r.p.id, "TD", .5)).replace(/<\/?small>|<br>/g, " ").replace("best", "· best") : ""))}<td><b>${td ? pct(r.value) : num(r.value)}</b></td><td>${td ? r.x.mean.toFixed(2) : `${ownOf(r.x).q[0]}–${ownOf(r.x).q[4]}`}</td></tr>`).join("")}</tbody></table>`; }).join("")}</div>${foot}</section>`;
  }
  // The day's saved list, in the shape the tables draw. picks/save.py ranks it by the rule in gaps() and saves it before the games.
  const savedPicks = saved => (saved?.rows || []).map(r => ({ ...r, d: { meta: { game: r.game, side: { abbr: r.team } } }, p: { id: r.player, name: r.name, p_play: r.p_play, team: "side" } }));
  function unproven(tested) {
    const t = tested?.edges, rate = v => v[1] == null ? "—" : pct(v[1]);
    const past = !t ? "" : `In a replay of this season, picking the ${PICKS} biggest gaps each day by these rules won ${rate(t.all)} of ${t.all[0].toLocaleString("en-US")} bets (unders ${rate(t.under)}, overs ${rate(t.over)}). ${t.got != null ? `At DraftKings' prices that ${t.got < 0 ? "lost" : "made"} ${Math.abs(t.got * 100).toFixed(1)}¢ per $1${t.range[0] < 0 && t.range[1] > 0 ? ", which is within the range of luck" : ""}.` : `That only pays at ${odds(betAt(t.all[1], 1 - t.all[1]))} or better, and we can't see what the book charged.`}`;
    return `<p class="smAlert"><b>These edges aren't proven.</b> ${past || "Treat them as something to look into, not as picks."}</p>`;
  }
  // What the files say is behind one listed bet, as { yes, no }: facts that point to its side and facts that point the other way.
  // d must be the run the bet was saved from. Only what has a direction counts: his minutes or snaps against lately, teammates out when that gives him more, and this
  // opponent (matchups/lists.py, by the lists' own cutoffs). A listed injury or a start says nothing about over or under, so it is left out.
  function behind(d, r, x = null) {
    const out = { yes: [], no: [] }, p = d && r.as_of && d.meta.as_of === r.as_of ? d.players.find(p => p.id === r.p.id) : null, add = (up, ...text) => out[up === r.over ? "yes" : "no"].push(...text);
    if (!p) return out;
    const reasons = p.reasons || [], min = p.minutes, snaps = p.snap_share;
    if (min?.projected != null && min.recent != null) {
      const by = min.projected - min.recent, said = reasons.find(t => /^About \d+ (more|fewer) minutes?\b/.test(t));
      // The sentence compares with his usual role and the numbers with lately. When they disagree there is no clear story.
      if (said) { const up = / more /.test(said); if (by && by > 0 === up) add(up, said); }
      else if (Math.abs(by) >= 2) add(by > 0, `Projected for ${num(min.projected, 0)} minutes, ${num(min.recent, 0)} lately`);
    }
    if (snaps?.projected != null && snaps.recent != null && Math.abs(snaps.projected - snaps.recent) >= .03) {
      const up = snaps.projected > snaps.recent;
      add(up, `Snaps ${up ? "up" : "down"} to ${pct(snaps.projected)} from ${pct(snaps.recent)}`, ...(up ? reasons.filter(t => / is (out|unlikely to play), usually /.test(t)).slice(0, 1) : []));
    }
    const m = x?.rows?.find(v => v.game === d.meta.game && v.id === p.id && v.stat === r.stat);
    if (m && Math.abs(m.change) >= STANDS_OUT && slant(m.score) === (m.change > 0 ? "up" : "down")) add(m.change > 0, m.against?.length ? `${d.meta[p.team === "home" ? "away" : "home"].abbr} ${m.against.join(" and ")}` : `This opponent moves his average ${upText(m.change)}`);
    return out;
  }
  function behindRow(b) {
    const part = (name, l) => l.length ? `<b>${name}</b> ${l.map(t => esc(t)).join(". ")}.` : "";
    return b.yes.length || b.no.length ? `<tr class="smBehind"><td colspan="4">${[part("Why", b.yes), part("Against it", b.no)].filter(Boolean).join(" ")}</td></tr>` : "";
  }
  function gapsCard(files, saved, foot, tested, costs = new Map(), holds = new Map(), matchups_ = null) {
    const byGame = new Map(files.map(d => [d.meta.game, d]));
    const nba = files.length && isNba(files[0].meta), begun = r => Date.parse(r.kickoff) <= Date.now(), list = savedPicks(saved).filter(r => begun(r) || !holds.has(r.game)), hid = savedPicks(saved).length - list.length;
    // The best price at any book for the same bet and line; the saved DraftKings price when the file has none.
    const tops = list.map(r => { const side = r.over ? "over" : "under", t = topPrice(costs.get(r.d.meta.game), r.p.id, r.stat, r.line, side); return t ? { price: t[side], book: t.book } : { price: r.price, book: "DraftKings" }; }), any = costs.size > 0;
    const each = list.map((r, i) => gain(tops[i].price, r.win, r.lose)), known = each.filter(v => v != null), pay = known.filter(v => v > 0).length, raw = files.some(d => !d.meta.trust);
    return `<section class="smCard wide"><h2>Biggest edges</h2><p class="smLead">Where the simulator on its own is furthest from the book, one prop per player. It skips the lean toward the book that the Board uses, so these edges read bigger than the Board's. We save this list with every simulation, and a pick locks when its game starts.${known.length ? ` At the book's prices, ${pay || "none"} of these ${known.length} would gain on average if our ${raw ? "" : "corrected "}chance is right.` : ""}</p>${unproven(tested)}${hid ? heldNote(files, holds) : ""}${list.length ? `<table class="smPlays"><thead><tr><th scope="col">Bet</th><th scope="col">Bet at<small>or better</small></th><th scope="col">Book</th><th scope="col">Per $1</th></tr></thead><tbody>${list.map((r, i) => `<tr>${who(r, `<b>${r.over ? "over" : "under"} ${r.line}</b> ${esc(small(r.stat))}${begun(r) ? " · locked" : r.gap >= .35 ? " · check news" : ""}`)}<td><b>${odds(betAt(r.win, r.lose))}</b></td><td>${tops[i].price == null ? "<small>No price</small>" : `${odds(tops[i].price)}${any ? `<small>${esc(tops[i].book)}</small>` : ""}`}</td><td>${money(each[i])}</td></tr>${behindRow(behind(byGame.get(r.game), r, matchups_))}`).join("")}</tbody></table>` : `<p class="smNote">${hid ? "Every pick on this list is from a game that is left out for now." : "No list has been saved for this day yet. It comes with the next simulation that has player lines."}</p>`}<p class="smNote"><b>Bet at</b> is the worst price that breaks even, from ${raw ? "the simulator's chance. Some of these games weren't corrected toward the book" : "our corrected chance, which leans on the book because the simulator alone has been overconfident"}. The <b>order</b> comes from the simulator's own chance before that, so the top bet isn't always the best price. ${any ? "<b>Book</b> is the best price at any book for the same line, or DraftKings' saved price where there is none. " : ""}${nba ? any ? "" : "<b>Book</b> is DraftKings' price." : `${any ? "" : "<b>Book</b> is DraftKings' price, usually read on game day and again shortly before kickoff, and only when it is for the same line. "}The order treats every line as even, whatever the price. Catches, passing touchdowns and interceptions are left out, because there the book often changes the price instead of the line.`} <b>Per $1</b> is the average gain or loss on each $1 bet at the book's price${known.length < list.length ? ", blank when we don't have one" : ""}.${list.some(r => r.gap >= .35) ? " “Check news” marks a gap so big that the book probably knows something we don't." : ""}</p>${foot}</section>`;
  }
  const dayKey = t => new Date(t).toLocaleDateString("en-CA", { timeZone: "America/New_York" }), dayName = k => k === dayKey(Date.now()) ? "Today" : new Date(k + "T12:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  // ---------- best plays of a finished day ----------
  // The same three lists with what happened. Results come from the reports on finished games (reports/build.py), so nothing here has to run:
  // a day fills in as its reports arrive. Only numbers from before each game are used. The biggest edges are the list that was saved then.
  // The other two aren't saved, so the page's rules are run on each game's last file from before it started.
  // done: one finished game's { d: its file, rep: its report }. The two must come from the same run.
  const sameRun = (d, rep) => !!rep && d.meta.as_of === rep.as_of && Date.parse(d.meta.as_of) < Date.parse(d.meta.kickoff);
  // What a player ended with, or null when he didn't play. The box score holds no zeros.
  function gotOf(rep, id, stat) {
    const got = SIDES.flatMap(w => rep.box[w]).find(x => x[0] === id)?.[2];
    return got ? sum((PARTS[stat] || [stat]).map(s => got[s] || 0)) : null;
  }
  // "won", "lost", "push", "void" (didn't play) or "wait" (no report yet), as picks/grade.py settles them.
  const settle = (v, line, over) => v === undefined ? "wait" : v === null ? "void" : v === line ? "push" : v > line === over ? "won" : "lost";
  const tallyOf = l => { const n = k => l.filter(x => x === k).length; return { won: n("won"), lost: n("lost"), push: n("push"), void: n("void"), wait: n("wait") }; };
  // The day's lists with results. rows: the day's games, files and reps: what could be loaded, by game.
  function dayDone(rows, files, reps, saved, stat = null) {
    const ready = rows.filter(g => files.has(g.game) && sameRun(files.get(g.game), reps.get(g.game))), all = ready.map(g => files.get(g.game)), of = r => gotOf(reps.get(r.d.meta.game), r.p.id, r.stat);
    const result = r => { const got = of(r), line = r.x.line?.value, over = r.x.line ? ownOver(r.x.line) >= .5 : null; return { ...r, got, line, over, lean: line == null ? null : settle(got, line, over), up: line == null ? null : settle(got, line, true) }; };
    const edges = savedPicks(saved).filter(r => Date.parse(r.as_of) < Date.parse(r.kickoff)).map(r => { const rep = reps.get(r.game), got = rep ? gotOf(rep, r.player, r.stat) : undefined, end = settle(got, r.line, r.over); return { ...r, got, end, back: !isPrice(r.price) || end === "wait" ? null : end === "won" ? pays(r.price) : end === "lost" ? -1 : 0 }; });
    return { ready, files: all, edges, vs: against(all, stat, new Map(), 0).slice(0, 12).map(r => ({ ...r, got: of(r), end: settle(of(r), r.line, r.side === "over") })), leaders: all.length ? LEADERS[leagueOf(all[0].meta)].map(s => [s, leaders(all, s).slice(0, 5).map(result)]) : [], early: rows.filter(g => reps.get(g.game)?.how === "rebuilt").length };
  }
  const outcome = (v, words = {}) => v === "wait" ? "<small>Not in yet</small>" : `<small class="smEnded ${v}">${words[v] || ENDED[v]}</small>`;
  const record = t => `${t.won}–${t.lost}${t.push ? `–${t.push}` : ""}`, plural = (n, a, b = a + "s") => `${n} ${n === 1 ? a : b}`;
  function doneHtml(day, rows, x, tested, stat) {
    const nba = isNba(rows[0]), foot = `<p class="smFoot">Results from ${x.ready.length} of ${plural(rows.length, "game")} · ${esc(dayName(day))}</p>`, stats = PROPS[leagueOf(rows[0])], ends = tallyOf(x.edges.map(r => r.end)), paid = x.edges.filter(r => r.back != null && r.end !== "void");
    const got = r => `<b>${r.got ?? "—"}</b>`, later = `<p class="smNote">Results come in soon after each game ends.</p>`, by = `This list wasn't saved that day. It's worked out by the same rule from our last numbers before each game, and results play no part in who is on it.`;
    const away = l => l.some(r => r.got === null) ? " Players who didn't play aren't counted." : "";
    const edges = `<section class="smCard wide"><h2>Biggest edges${ends.won + ends.lost + ends.push ? `: ${record(ends)}` : ""}</h2><p class="smLead">${x.edges.length ? `The list as it was saved before the games, one prop per player.${paid.length ? ` A $1 bet on each of the ${paid.length} with a price would have ${sum(paid.map(r => r.back)) < 0 ? "lost" : "made"} <b>$${Math.abs(sum(paid.map(r => r.back))).toFixed(2)}</b> in all at DraftKings' prices.` : ""}` : "No list was saved for this day."}</p>${x.edges.length ? `<table class="smPlays"><thead><tr><th scope="col">Bet</th><th scope="col">Model chance</th><th scope="col">Book</th><th scope="col">Result</th></tr></thead><tbody>${x.edges.map(r => `<tr>${who(r, `<b>${SIDE[r.over ? "over" : "under"]} ${r.line}</b> ${esc(small(r.stat))}`)}<td>${pct(r.sim)}</td><td>${isPrice(r.price) ? odds(r.price) : "<small>No price</small>"}</td><td>${got(r)}${outcome(r.end)}</td></tr>`).join("")}</tbody></table>` : ""}${x.early ? `<p class="smNote">We started saving this list during the day, so the ${x.early === 1 ? "game" : `${x.early} games`} that began before then ${x.early === 1 ? "isn't" : "aren't"} on it.</p>` : ""}<p class="smNote">Model chance is the simulator's own, before it leans on the book.${nba ? "" : " Bets without a price count as wins and losses, not money."}${away(x.edges)} One day is mostly luck. The <button type="button" class="smLink" data-top="record">track record</button> adds up every day.</p>${unproven(tested)}${foot}</section>`;
    const vs = tallyOf(x.vs.map(r => r.end));
    const versus = `<section class="smCard wide"><h2>Sim against the line${vs.won + vs.lost + vs.push ? `: ${record(vs)}` : ""}</h2><p class="smLead">Where the model's numbers beat DraftKings' price by the most.</p><div class="smChips" role="group" aria-label="Prop">${[["all", "All props"], ...stats.map(s => [s, label(s)])].map(([k, t]) => `<button type="button" data-prop="${k}" aria-pressed="${k === (stat || "all")}">${esc(t)}</button>`).join("")}</div>${x.vs.length ? `<table class="smPlays smVs"><thead><tr><th scope="col">Player</th><th scope="col">Pick</th><th scope="col">Price</th><th scope="col">Result</th></tr></thead><tbody>${x.vs.map(r => `<tr>${who(r, `${esc(small(r.stat))} · sim ${num(ownOf(r.x).mean)}`)}<td><b>${r.side === "over" ? "Over" : "Under"}</b><small>${r.line}</small></td><td><b>${odds(r.price)}</b></td><td>${got(r)}${outcome(r.end)}</td></tr>`).join("")}</tbody></table>` : `<p class="smNote">${!x.files.length ? "No results yet." : x.files.some(d => d.players.some(p => Object.values(p.stats).some(v => v.line?.price))) ? "No price was better than the model's numbers." : "We had no prices saved for these games, so there is nothing to compare."}</p>`}<p class="smNote">${by}${away(x.vs)}</p>${foot}</section>`;
    const every = x.leaders.flatMap(([, l]) => l), leans = tallyOf(every.map(r => r.lean)), range = every.filter(r => r.stat !== "TD" && r.got != null), held = range.filter(r => r.got >= ownOf(r.x).q[0] && r.got <= ownOf(r.x).q[4]).length;
    const leads = `<section class="smCard wide"><h2>Projected leaders</h2><p class="smLead">${range.length ? `<b>${held} of ${range.length}</b> landed in our 80% range${leans.won + leans.lost ? `. Our side of the book's line went <b>${record(leans)}</b>` : ""}.` : "The highest averages across the day's games."}</p><div class="smLeaders">${x.leaders.map(([s, l]) => { const td = s === "TD"; return `<table class="smPlays"><thead><tr><th scope="col">${td ? "Touchdowns" : label(s)}</th><th scope="col">${td ? "Scores" : "Sim"}</th><th scope="col">${td ? "Average" : "Line"}</th><th scope="col">Result</th></tr></thead><tbody>${l.map(r => `<tr>${who(r, esc(`${r.p.team === "home" ? "vs" : "at"} ${r.d.meta[r.p.team === "home" ? "away" : "home"].abbr}`))}<td>${td ? pct(r.value) : `${num(r.value)}<small>${ownOf(r.x).q[0]}–${ownOf(r.x).q[4]}</small>`}</td><td>${td ? r.x.mean.toFixed(2) : r.line == null ? "—" : `${r.line}<small>${SIDE[r.over ? "over" : "under"]}</small>`}</td><td>${got(r)}${r.got === null ? outcome("void") : td ? outcome(r.got ? "won" : "lost", { won: "Scored", lost: "No TD" }) : r.lean ? outcome(r.lean) : ""}</td></tr>`).join("")}</tbody></table>`; }).join("")}</div><p class="smNote">${by} Under each line is the side the simulator on its own made likelier, and Won or Lost is how that side did. These were projections, not bets we picked, and one player can be listed more than once.${away(every)}</p>${foot}</section>`;
    return `${x.ready.length < rows.length ? `<p class="smAlert"><b>${x.ready.length} of ${plural(rows.length, "game")}</b> ${x.ready.length === 1 ? "has" : "have"} a result so far, so these lists aren't complete.</p>` : ""}${!x.ready.length ? later : ""}<div class="smGrid">${edges}${versus}${leads}</div>`;
  }
  // Every day before today with simulated games: { day: [id] }. Reports know the days that have left the main list.
  function daysBefore(ix, reports, today) {
    const out = {};
    for (const g of [...ix.games, ...reports]) { const k = dayKey(g.kickoff); if (k < today) (out[k] ||= new Set()).add(g.game); }
    return out;
  }
  const priceFor = async (ix, row, league = st.league) => {
    if (!prices || ix.sample || Date.now() >= Date.parse(row.kickoff)) return null;
    const seen = priced, file = await prices(league, row.espn).then(goodPrices, () => null);
    seen.set(`${league}/${row.espn}`, { league, espn: row.espn, at: file?.at || null });
    return file;
  };
  // Has a newer price file arrived for anything on screen? Not while the reader is typing or has a list open, so nothing moves under them.
  async function newPrices() {
    const mine = priced;
    if (!mine.size || !prices || st.menu || root.contains(document.activeElement) && /^(INPUT|SELECT)$/.test(document.activeElement.tagName)) return false;
    const found = await Promise.all([...mine.values()].map(async v => { const file = await prices(v.league, v.espn).then(goodPrices, () => null); return !!file && file.at !== v.at; }));
    return mine === priced && found.some(Boolean);
  }
  async function playsHtml(ix) {
    const today = dayKey(Date.now()), reports = ix.sample ? [] : (await get("reports/index.json").catch(() => null))?.games || [], before = daysBefore(ix, reports, today), last = Object.keys(before).sort().at(-1);
    const days = [...new Set(ix.games.map(g => dayKey(g.kickoff)))].filter(k => k >= today).sort(), open = ix.games.filter(g => Date.parse(g.kickoff) > Date.now()).map(g => dayKey(g.kickoff)).sort()[0];
    if (!days.length && !last) return `<p class="smNote">No simulated games to pick from right now.</p>`;
    const pick = days.includes(st.day) || before[st.day] ? st.day : open || (days.includes(today) ? today : last), past = [...new Set([before[pick] ? pick : null, last].filter(Boolean))].sort();
    const name = k => k === dayKey(Date.now() - 864e5) ? "Yesterday" : k === last ? `Last games, ${dayName(k)}` : dayName(k), chips = `<div class="smChips" role="group" aria-label="Day">${[...past, ...days].map(k => `<button type="button" data-day="${k}" aria-pressed="${k === pick}">${esc(name(k))}</button>`).join("")}</div>`;
    const top = n => chips + titleHtml(`${st.league === "nba" ? "NBA" : "NFL"} Leaders and Results`, `${longDay(pick)}, ${n} simulated ${n === 1 ? "game" : "games"}`);
    const [tested, saved, log] = await Promise.all([get("plays.json").catch(() => null), get(picksFile(`days/${pick}.json`)).catch(() => null), gameLog ? gameLog().catch(() => null) : null]);
    if (before[pick]) {
      const rows = (await Promise.all([...before[pick]].map(id => findRow(ix, id).catch(() => null)))).filter(Boolean), found = new Map(reports.map(r => [r.game, r])), files = new Map(), reps = new Map();
      if (!rows.length) throw Object.assign(new Error("Check your connection."), { missing: true });
      await Promise.all(rows.flatMap(g => [get(g.file).then(d => files.set(g.game, d)).catch(() => null), found.has(g.game) ? get(found.get(g.game).file).then(r => reps.set(g.game, r)).catch(() => null) : null]));
      const stat = PROPS[leagueOf(rows[0])].includes(st.prop) ? st.prop : null;
      return top(rows.length) + doneHtml(pick, rows, dayDone(rows, files, reps, saved, stat), tested, stat);
    }
    const rows = ix.games.filter(g => dayKey(g.kickoff) === pick), costs = new Map(), asked = Promise.all(rows.map(g => priceFor(ix, g).then(c => c && costs.set(g.game, c)))), files = (await Promise.all(rows.map(g => get(g.file).catch(() => null)))).filter(Boolean);
    await asked;
    if (!files.length) throw Object.assign(new Error("Check your connection."), { missing: true });
    const [holds, vs] = await Promise.all([holdsFor(files), matchupFile().catch(() => null)]), times = files.map(d => d.meta.as_of).sort(), foot = `<p class="smFoot">${files.length} ${files.length === 1 ? "game" : "games"} · oldest run ${esc(when(times[0]))} · ${files[0].meta.sims.toLocaleString()} sims each</p>`;
    return `${top(files.length)}${files.length < rows.length ? `<p class="smAlert">${rows.length - files.length} of ${rows.length} games couldn't be loaded, so these lists miss their players.</p>` : ""}<div class="smGrid">${leadersCard(files, foot, costs)}${gapsCard(files, saved, foot, tested, costs, holds, vs)}</div>`;
  }

  // ---------- one row for Board, Openers and Matchups ----------
  // a, the default: a dense table, a column a book. ?v=b, a preview: the best price and the edge first, with the books in a strip of their own.
  // ?v=old, and always the work page: the three pages as they were before 2026-12-31. To go back for everyone, make DEFAULT_LAYOUT "".
  const DEFAULT_LAYOUT = "a", layoutFor = (work, search) => { if (work) return ""; const v = new URLSearchParams(search).get("v"); return v === "old" ? "" : v === "a" || v === "b" ? v : DEFAULT_LAYOUT; };
  const LAYOUT = (() => { if (typeof document === "undefined" || typeof location === "undefined" || !document.getElementById?.("simView")) return ""; return layoutFor(!!document.body?.hasAttribute?.("data-work"), location.search); })();
  // The Board as a quote screen (Dean's pick, 2026-12-31): the dense table with a row number, a Today column and a ticker of the day's moves.
  // Only with The Tape look, which the work page never has. Anything else keeps the table as it was.
  const TERM = () => LAYOUT === "a" && typeof document !== "undefined" && !!document.documentElement?.classList?.contains("tape");
  const clockOnly = iso => new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/New_York" }).format(new Date(iso));
  const shortWhen = iso => new Intl.DateTimeFormat("en-US", { weekday: "short", month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" }).format(new Date(iso));
  // The filter line. views and leagues: [data name, picked, choices, label]. lists as in filterBar. picks: [data name, label, picked, first choice, choices], one each.
  // books: [key, name, picked]. sorts: [picked, choices]. Phones, and layout b everywhere, keep the lists behind one Filters button.
  function lineBar({ views, leagues, days = null, lists = {}, picks = [], books = [], sorts = null, extra = "", search = true, dirty = false }) {
    const attr = k => `data-${k}`, press = ([k, now, all]) => all.map(([v, t]) => `<button type="button" ${attr(k)}="${esc(v)}" aria-pressed="${v === now}">${esc(t)}</button>`).join("");
    const seg = (x, cls = "") => x ? `<div class="lrSeg ${cls}" role="group" aria-label="${x[3]}">${press(x)}</div>` : "";
    const drop = (k, text, cls = "", on = false) => `<button type="button" class="lrDrop ${cls}${on ? " on" : ""}" data-menu="${k}" aria-expanded="${st.menu === k}">${text} <i aria-hidden="true">${st.menu === k ? "▴" : "▾"}</i></button>`;
    const cut = ([, l, on]) => on.length < l.length, mine = books.filter(b => b[2]).length, one = ([k, name, now, first, l]) => `<select data-choose="${k}" aria-label="${name}"><option value="all">${first}</option>${l.map(([v, t]) => `<option value="${esc(v)}" ${v === now ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
    const inside = Object.values(lists).filter(cut).length + picks.filter(p => p[2]).length, many = !!leagues || Object.keys(lists).length + picks.length > 0;
    const group = (name, html, end = "") => `<div class="lrGroup" role="group" aria-label="${name}"><h3>${name}${end}</h3><div class="smOptions">${html}</div></div>`;
    const ticks = (k, [name, l, on]) => group(name, l.map(([v, t]) => `<button type="button" data-tick="${esc(v)}" data-in="${k}" aria-pressed="${on.includes(v)}">${esc(t)}</button>`).join(""), `<span><button type="button" data-all="${k}">All</button><button type="button" data-none="${k}">None</button></span>`);
    const reset = `<button type="button" data-reset>Reset filters</button>`, done = `<div class="smMenuEnd">${dirty ? reset : ""}<button type="button" data-menu="${esc(st.menu || "")}">Done</button></div>`;
    const box = cls => `<label class="smSearch ${cls}"><span class="smSr">Search players, teams or stats</span><input type="search" data-search placeholder="Search player, team or stat" autocomplete="off" value="${esc(st.q || "")}"></label>`;
    const panel = st.menu === "vw" ? group(views[3], press(views)) + extra
      : st.menu === "bk" ? group("Books", `<button type="button" data-mybook="" aria-pressed="${!mine}">All</button>${books.map(([k, name, on]) => `<button type="button" ${orderAttr(name)} data-mybook="${esc(k)}" aria-pressed="${on}">${badgeFor(name)}<span aria-hidden="true">${esc(name)}</span></button>`).join("")}`)
      : st.menu === "find" ? box("")
      : st.menu === "fl" ? `<div class="n">${leagues ? group(leagues[3], press(leagues)) : ""}${days ? group(days[3], press(days)) : ""}</div>${sorts ? group("Sort by", sorts[1].map(([k, t]) => `<button type="button" data-sort="${k}" aria-pressed="${k === sorts[0]}">${t}</button>`).join("")) : ""}${Object.entries(lists).map(([k, l]) => ticks(k, l)).join("")}${picks.length ? `<div class="lrPicks">${picks.map(p => `<label>${p[1]}${one(p)}</label>`).join("")}</div>` : ""}`
      : lists[st.menu] ? ticks(st.menu, lists[st.menu]) : "";
    const apart = LAYOUT === "a" ? Object.entries(lists).map(([k, l]) => drop(k, `${l[0]}${cut(l) ? ` ${l[2].length}/${l[1].length}` : ""}`, "w", cut(l))).join("") + picks.map(p => `<span class="lrOne w${p[2] ? " on" : ""}">${one(p)}</span>`).join("") : "";
    const view = views[2].find(v => v[0] === views[1])?.[1] || "";
    return `<div class="lrBar">${seg(views, "w")}${drop("vw", view, "n on")}${seg(leagues, "w")}${seg(days, "w")}${apart}${many ? drop("fl", `Filters${inside ? ` (${inside})` : ""}`, LAYOUT === "a" ? "n" : "", inside > 0) : ""}${books.length > 1 ? drop("bk", `Books (${mine ? `${mine}/` : ""}${books.length})`, "", mine > 0) : ""}${extra ? `<span class="w">${extra}</span>` : ""}${search ? `<button type="button" class="lrDrop n${st.q ? " on" : ""}" data-menu="find" aria-expanded="${st.menu === "find"}" aria-label="Search"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M10.5 4a6.5 6.5 0 1 1 0 13 6.5 6.5 0 0 1 0-13m5 11.5 4.5 4.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg></button>${box("w")}` : ""}${dirty ? `<span class="w">${reset}</span>` : ""}</div>${panel ? `<div class="smMenu lrMenu">${panel}${done}</div>` : ""}`;
  }
  // The table. heads: the words over the shared places (gain, began, price, hit, model, extra, why), and a place without a word isn't drawn.
  // A row: { key, open, name, link (attributes when the name goes somewhere), tags, stale (a tag already written), game, when, bet, stat, note, gain, began, price, hit, model, extra: [big, small], bar: [filled, mark], facts, books: [html per column], why, more }.
  function lineTable({ label: name_, heads, rows, columns = [], sort = null, sorts = {}, wide = false, term = false }) {
    const b = LAYOUT === "b", th = (k, cls = "") => heads[k] ? `<th scope="col" role="columnheader" class="${cls}"${sorts[k] ? ` aria-sort="${sort === sorts[k] ? "descending" : "none"}"` : ""}>${sorts[k] ? `<button type="button" data-sort="${sorts[k]}">${heads[k]}${sort === sorts[k] ? " ▾" : ""}</button>` : heads[k]}</th>` : "";
    const two = (k, v, cls = "") => heads[k] ? `<td role="cell" class="lr-${k} ${cls}">${v ? `<b>${v[0]}</b>${v[1] ? `<small>${v[1]}</small>` : ""}` : ""}</td>` : "";
    const span = 2 + (term ? 1 : 0) + Object.keys(heads).filter(k => heads[k]).length + (b ? columns.length > 0 : columns.length);
    const bar = r => r.bar ? `<span class="lrMeter" aria-hidden="true" style="--f:${Math.round(r.bar[0] * 100)}%;--m:${Math.round(r.bar[1] * 100)}%"></span>` : "";
    const line = (r, i) => {
      const who = `${term ? `<td role="cell" class="lrNo">${i + 1}</td>` : ""}<th scope="row" role="rowheader" class="lrWho">${r.link ? `<button type="button" class="lrName" ${r.link}>${esc(r.name)}</button>` : `<button type="button" class="lrName" data-row="${esc(r.key)}" aria-expanded="${!!r.open}">${esc(r.name)} <i aria-hidden="true">${r.open ? "▴" : "▾"}</i></button>`}${(r.tags || []).map(([t, full, cls = ""]) => `<span class="lrTag ${cls}" title="${esc(full)}"><span aria-hidden="true">${cls === "warn" ? `!<i> ${esc(t)}</i>` : esc(t)}</span><span class="smSr">${esc(full)}</span></span>`).join("")}<small class="lrBetP">${esc(r.bet)}${r.bet && r.stat ? " " : ""}${esc(r.stat)}</small><small>${esc(r.game)}<span class="lrAt" title="${esc(when(r.when))}">${r.game ? " · " : ""}${esc(term ? clockOnly(r.when) : shortWhen(r.when))}</span>${(r.tags || []).filter(t => t[2] !== "warn").map(t => `<span class="lrP ${t[2] || ""}" aria-hidden="true">${t[2] === "own" ? "" : " · "}${esc(t[0])}</span>`).join("")}${r.late ? `${r.game ? " · " : `<span class="lrAt"> · </span>`}<span title="Updated after news">updated</span>` : ""}</small>${agreeTag(r.agree)}${r.stale || ""}</th>`;
      const bet = `<td role="cell" class="lr-bet"><b>${esc(r.bet || r.stat)}</b>${r.bet ? `<small>${esc(r.stat)}</small>` : ""}${r.note ? `<small>${r.note}</small>` : ""}${b ? `<small class="lrFacts">${(r.facts || []).filter(Boolean).join(" · ")}</small>` : ""}</td>`;
      const why = heads.why ? `<td role="cell" class="lr-why">${r.why || ""}</td>` : "";
      const cells = b ? `${who}${bet}${two("price", r.price)}${heads.gain ? `<td role="cell" class="lr-gain"><b class="${r.up ? "up" : ""}">${r.gain[0]}</b>${r.hit?.[2] && r.gain[1] ? `<small class="lrSide">${r.gain[1]}</small>` : ""}${bar(r)}${r.hit?.[2] ? `<small>${r.hit[2]}</small>` : r.gain[1] ? `<small>${r.gain[1]}</small>` : ""}</td>` : ""}${two("hit", r.hit)}${two("model", r.model)}${two("extra", r.extra)}${why}${columns.length ? `<td role="cell" class="lr-books"><div class="lrStrip">${r.books.map((h, i) => `<span class="lrBk${columns[i] === r.top ? " lrTop" : ""}">${h ? `${badgeFor(columns[i])}<span>${h}</span>` : ""}</span>`).join("")}</div></td>` : ""}`
        : `${who}${bet}${two("gain", r.gain, r.up ? "up" : "")}${two("began", r.began, "n")}${two("price", r.price, "n")}${two("hit", r.hit, r.up ? "up" : "")}${two("model", r.model)}${two("extra", r.extra)}${heads.today ? `<td role="cell" class="lr-today"${r.today ? ` data-today="${esc(JSON.stringify(r.today))}"` : ""}></td>` : ""}${why}${r.books.map(h => `<td role="cell" class="lrBk">${h}</td>`).join("")}`;
      return `<tr class="lrRow${r.open ? " lrOpen" : ""}" role="row"${r.more ? ` data-open="${esc(r.key)}"` : ""}>${cells}</tr>${r.open ? `<tr class="lrMore" role="row"><td role="cell" colspan="${span}"><div>${r.more()}</div></td></tr>` : ""}`;
    };
    const lead = `${term ? `<th scope="col" role="columnheader" class="lrNo"><span class="smSr">Row</span><span aria-hidden="true">#</span></th>` : ""}<th scope="col" role="columnheader" class="lrWho">Player</th><th scope="col" role="columnheader" class="lr-bet">${heads.why ? "Market" : "Bet"}</th>`;
    const head = b ? `${lead}${th("price")}${th("gain")}${th("hit")}${th("model")}${th("extra")}${th("why", "lr-why")}${columns.length ? `<th scope="col" role="columnheader" class="lr-books"><div class="lrStrip">${columns.map(c => `<span class="lrBk">${orderButton(c)}</span>`).join("")}</div></th>` : ""}`
      : `${lead}${th("gain")}${th("began", "n")}${th("price", "n")}${th("hit")}${th("model")}${th("extra")}${th("today")}${th("why", "lr-why")}${columns.map(c => `<th scope="col" role="columnheader" class="lrBk">${orderButton(c)}</th>`).join("")}`;
    return `<div class="${b ? "lrBox" : "smWideBox"}"><table class="lr lr${LAYOUT.toUpperCase()}${heads.why ? " lrText" : ""}${wide ? " lrWide" : ""}${term ? " lrTerm" : ""}" role="table" data-say="${esc(name_)}"><caption class="smSr">${esc(name_)}</caption><thead role="rowgroup"><tr role="row">${head}</tr></thead><tbody role="rowgroup">${rows.map(line).join("")}</tbody></table></div>`;
  }
  // The book cell: the line over its price. Outlined is the best one, dashed another line than the row's.
  const bookCell = (line, price, { best = false, other = false, under = "" } = {}) => `<small>${line ?? ""}</small>${price ? `<b class="lrPill${best ? " best" : other ? " other" : ""}">${price}</b>` : ""}${under}`;
  const lineNotes = (first, html) => `<p class="lrKey">${first}</p><details class="lrKey" data-fold="lr-notes"${st.open.has("lr-notes") ? " open" : ""}><summary>What the numbers mean</summary>${html}</details>`;
  const lineSwitch = () => LAYOUT === "b" ? `<p class="smNote">Preview of another layout. <a href="${esc(location.pathname + hash())}">Back to the usual one</a></p>` : "";

  // ---------- the prop board ----------
  // Every priced prop on coming games, both leagues together (Dean's pick of design B, 2026-12-26). Rows come from against().
  // The books a person can use, kept on this device. Empty means all of them.
  const myBooks = () => { try { return new Set(JSON.parse(localStorage.getItem("pbp-books")) || []); } catch { return new Set(); } };
  const keepBooks = keys => { try { keys.length ? localStorage.setItem("pbp-books", JSON.stringify(keys)) : localStorage.removeItem("pbp-books"); } catch {} };
  // Each sportsbook shows its own site icon, over a coloured badge with initials that stays if the icon can't load. The name is still read out.
  const BADGES = { DraftKings: ["DK", "#2f7d1e", "draftkings.com"], FanDuel: ["FD", "#1267c4", "fanduel.com"], BetMGM: ["MGM", "#85682c", "betmgm.com"], BetRivers: ["BR", "#1f3c88", "betrivers.com"], Fanatics: ["FAN", "#b3001b", "sportsbook.fanatics.com"], "Hard Rock Bet": ["HR", "#6b2fbf", "hardrock.bet"], "Hard Rock": ["HR", "#6b2fbf", "hardrock.bet"], "theScore (ON)": ["SC", "#b4471f", "thescore.bet"], theScore: ["SC", "#b4471f", "thescore.bet"], Pinnacle: ["PIN", "#0a3d62", "pinnacle.com"], Bovada: ["BOV", "#8f1111", "bovada.lv"], Betr: ["BTR", "#4c1d95", "betr.app"], BetOnline: ["BOL", "#8a1c1c", "betonline.ag"], LowVig: ["LV", "#1d5e8a", ""], "Bally Bet": ["BLY", "#b3123c", "ballys.com"], Novig: ["NV", "#155e4b", "novig.us"], ProphetX: ["PX", "#2b3a67", "prophetx.co"], Polymarket: ["PM", "#2452d8", "polymarket.com"], "Polymarket (US)": ["PMU", "#2452d8", "polymarket.com"], Underdog: ["UD", "#1f2937", "underdogfantasy.com"], Sleeper: ["SL", "#343a5e", "sleeper.com"], Dabble: ["DAB", "#5b21b6", "dabble.com"], ParlayPlay: ["PP", "#0f766e", "parlayplay.io"] };
  const badgeFor = name => { const [short, color, site] = BADGES[name] || [name.slice(0, 3).toUpperCase(), "#4b5563"]; return `<span class="smLogo" style="--club:${color}" title="${esc(name)}" aria-hidden="true">${esc(short)}${site ? `<img src="https://www.google.com/s2/favicons?domain=${site}&amp;sz=64" alt="" width="28" height="28" loading="lazy" referrerpolicy="no-referrer">` : ""}</span><span class="smSr">${esc(name)}</span>`; };
  // The reader's own order of the book columns, set by dragging on a computer or with the arrow keys. Books not moved follow, by name.
  const bookOrder = () => { try { const v = JSON.parse(localStorage.getItem("pbp-book-order")); return Array.isArray(v) ? v : []; } catch { return []; } };
  const inOrder = (list, name = x => x) => { const at = new Map(bookOrder().map((n, i) => [n, i])), rank = x => at.get(name(x)) ?? 1e3; return [...list].sort((a, b) => rank(a) - rank(b) || name(a).localeCompare(name(b))); };
  const DRAGS = typeof matchMedia === "function" && matchMedia("(pointer:fine)").matches;
  const orderAttr = name => `data-bkorder="${esc(name)}"${DRAGS ? ' draggable="true"' : ""}`;
  const orderButton = name => `<button type="button" class="smOrder" ${orderAttr(name)} aria-label="${esc(name)} column. ${DRAGS ? "Drag, or use the" : "Use the"} left and right arrow keys to move it.">${badgeFor(name)}</button>`;
  // Puts one book before or after another and keeps that order.
  function moveBook(name, target, after) {
    const shown = [...root.querySelectorAll("[data-bkorder]")].map(x => x.dataset.bkorder), all = inOrder([...new Set([...bookOrder(), ...shown])]).filter(n => n !== name), i = all.indexOf(target);
    if (name === target || i < 0) return;
    all.splice(i + (after ? 1 : 0), 0, name);
    try { localStorage.setItem("pbp-book-order", JSON.stringify(all)); } catch {}
    say(`${name} moved ${after ? "after" : "before"} ${target}`);
    return draw();
  }
  let boardRows = null;  // redraws the Board's rows alone, so typing in its search box keeps the cursor
  // League chips, then drop-downs that each take any number of picks, then search. The Board and Openers share it.
  function filterBar(leagues, lists) {
    const opener = ([k, [name, list, on]]) => `<button type="button" class="smDrop" data-menu="${k}" aria-expanded="${st.menu === k}">${name}${on.length < list.length ? ` · ${on.length} of ${list.length}` : ""} <i aria-hidden="true">${st.menu === k ? "▴" : "▾"}</i></button>`;
    const menu = lists[st.menu] ? `<div class="smMenu" role="group" aria-label="${lists[st.menu][0]}"><div class="smOptions">${lists[st.menu][1].map(([v, t]) => `<button type="button" data-tick="${esc(v)}" data-in="${st.menu}" aria-pressed="${lists[st.menu][2].includes(v)}">${esc(t)}</button>`).join("")}</div><div class="smMenuEnd"><button type="button" data-all="${st.menu}">Select all</button><button type="button" data-none="${st.menu}">Clear</button><button type="button" data-menu="${st.menu}">Done</button></div></div>` : "";
    return `<div class="smChips smFilters" role="group" aria-label="Filters">${leagues}${Object.entries(lists).map(opener).join("")}<button type="button" data-reset>Reset filters</button></div>${menu}<label class="smSearch"><span class="smSr">Search players, teams or stats</span><input type="search" data-search placeholder="Search player, team or stat" autocomplete="off" value="${esc(st.q || "")}"></label>`;
  }
  async function boardHtml() {
    const want = st.bl || (st.league === "nba" ? "nba" : "all"), preset = st.preset || "edges", now = Date.now(), all = [], costs = new Map(), days = [];
    let failed = 0, sample = false;
    await Promise.all((want === "all" ? ["nfl", "nba"] : [want]).map(async lg => {
      try {
        const ix = await get("index.json", lg), open = ix.games.filter(g => Date.parse(g.kickoff) > now).map(g => dayKey(g.kickoff)).sort()[0];
        sample ||= !!ix.sample;
        if (!open) return;
        const rows = ix.games.filter(g => dayKey(g.kickoff) === open && Date.parse(g.kickoff) > now);
        days.push([lg, open]);
        await Promise.all(rows.map(async g => {
          const [d, c] = await Promise.all([get(g.file, lg).catch(() => null), priceFor(ix, g, lg)]);
          if (!d) failed++; else all.push(current(d, c));
          if (c) costs.set(g.game, c);
        }));
      } catch { failed++; }
    }));
    // Last 10 comes from the box-score history, several large files. The Board is drawn without waiting for them and those cells
    // are filled when they arrive. A list ordered by Last 10 has to wait.
    let log = null;
    const coming = gameLog ? gameLog().then(f => (log = f), () => null) : null, holds = await holdsFor(all);
    if (preset === "hot" || st.sort === "hit") await coming;
    // A history that is already here has arrived by the next task.
    else if (coming) await Promise.race([coming, new Promise(done => setTimeout(done))]);
    all.sort((a, b) => Date.parse(a.meta.kickoff) - Date.parse(b.meta.kickoff) || a.meta.game.localeCompare(b.meta.game));
    const stats = [...new Set(["nfl", "nba"].filter(lg => all.some(d => leagueOf(d.meta) === lg)).flatMap(lg => PROPS[lg]))], picked = (saved, list) => saved ? saved.filter(v => list.includes(v)) : list, markets = picked(st.bm, stats), stat = markets.length === 1 ? markets[0] : null;
    const games = all.map(d => d.meta.game), played = picked(st.bg, games), shown = all.filter(d => played.includes(d.meta.game));
    // With one stat picked, only the games of the league that has it are asked, so the other league's players aren't looked up.
    const names = new Map([["draftkings", "DraftKings"]]);
    for (const c of costs.values()) for (const k of Object.keys(c.books || {})) names.set(k, bookName(c, k));
    // The extra books, exchanges and pick apps (the price file's "more") are shown beside the others and never set the best price or the edge.
    const extras = new Map();
    for (const c of costs.values()) for (const stats_ of Object.values(c.more?.players || {})) for (const rows of Object.values(stats_)) for (const [k] of rows) if (k !== "prizepicks") extras.set(k, bookName({ books: c.more.books || {} }, k));
    const moreFor = (game, id, s) => (costs.get(game)?.more?.players?.[id]?.[s] || []).filter(([k]) => extras.has(k)).map(([k, line, over, under]) => ({ key: k, book: extras.get(k), line, over, under }));
    // A book with no line for any projection here gets no button and no column.
    const has = new Set();
    for (const d of shown) for (const p of d.players) for (const s of PROPS[leagueOf(d.meta)]) if (p.stats[s]) { for (const b of booksFor(costs.get(d.meta.game), p.id, s)) has.add(b.book); for (const [k] of costs.get(d.meta.game)?.more?.players?.[p.id]?.[s] || []) has.add(extras.get(k)); }
    const every_ = new Map([...names, ...extras].filter(([, name]) => has.has(name)));
    const picks = new Set([...myBooks()].filter(k => every_.has(k))), mine = new Set([...picks].filter(k => names.has(k))), ok = new Set([...mine].map(k => names.get(k)));
    // Only my books' prices go in. A row left with DraftKings' saved price is dropped when DraftKings isn't one of them.
    const usable = !mine.size ? costs : new Map([...costs].map(([game, c]) => [game, { ...c, players: Object.fromEntries(Object.entries(c.players || {}).map(([id, s]) => [id, Object.fromEntries(Object.entries(s).map(([k, rows]) => [k, rows.filter(r => mine.has(r[0]))]))])) }]));
    const asked = shown.filter(d => PROPS[leagueOf(d.meta)].some(s => markets.includes(s)));
    const clubs = [...new Set(shown.flatMap(d => [d.meta.away.abbr, d.meta.home.abbr]))].sort(), teams = picked(st.bt, clubs), sides = picked(st.bo, ["over", "under"]);
    // Where a price opens at its book: the bet slip link for that exact line where the price file has one, else the book's page for the game.
    const keys = new Map([...names].map(([k, name]) => [name, k]));
    const betLink = (game, id, s, book, side) => { const c = costs.get(game), k = keys.get(book), url = c?.slips?.players?.[id]?.[s]?.[k]?.[side === "over" ? 0 : 1] || c?.links?.[k]; return /^https:\/\//.test(url || "") ? url : null; };
    const linked = (url, inner, book, price) => url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer" aria-label="${odds(price)}, open at ${esc(book)}">${inner}</a>` : inner;
    const agreed = (game, id, s) => { const c = costs.get(game); return agreeOf(c?.agree, id, s, k => bookName(c, k)); };
    // Main site only, and only the reader's books when some are ticked. It changes no price and no order.
    const main = !document.body?.hasAttribute?.("data-work");
    const waiting = (game, id, s) => { const c = costs.get(game); return main ? staleOf(c?.stale, id, s, k => bookName(c, k)).filter(w => !picks.size || picks.has(w.key)) : []; };
    const every = against(asked, stat, usable, now, preset !== "edges", holds, (...at) => agreed(...at)?.state === "one").filter(r => (!mine.size || ok.has(r.book)) && markets.includes(r.stat) && teams.includes(r.d.meta[r.p.team].abbr) && sides.includes(r.side));
    const hits = r => { const last = log ? log(leagueOf(r.d.meta), r.p.name, r.d.meta[r.p.team].abbr, r.stat).slice(0, 10) : []; return last.length ? { n: last.filter(v => r.side === "over" ? v > r.line : v < r.line).length, of: last.length } : null; };
    const recent = new Map(every.map(r => [r, hits(r)])), lastTen = r => { const h = recent.get(r); return h && h.of >= 5 ? `${h.n}/${h.of}` : coming && !log ? "…" : "—"; }, rate = r => recent.get(r) && recent.get(r).of >= 5 ? recent.get(r).n / recent.get(r).of : -1;
    const middle = r => ownOf(r.x).q?.[2] ?? ownOf(r.x).mean;
    const sort = preset === "hot" ? "hit" : st.sort, by = { edge: rank, hit: rate, gap: r => Math.abs(middle(r) - r.line) / (r.line || 1) };
    // Sorted by edge, a row where one book alone is off goes below the others. The other sorts are the reader's own and stay exact.
    const list = [...every].sort((a, b) => sort === "edge" && a.last - b.last || by[sort](b) - by[sort](a) || b.edge - a.edge), count = st.bn || 40;
    const head = (k, t) => `<th scope="col" aria-sort="${sort === k ? "descending" : "none"}">${preset === "hot" ? t : `<button type="button" data-sort="${k}">${t}${sort === k ? " ▾" : ""}</button>`}</th>`;
    const percent = v => `${Math.round(v * 100) > 0 ? "+" : Math.round(v * 100) < 0 ? "−" : ""}${Math.abs(Math.round(v * 100))}%`;
    const row = r => {
      const span = 7 + columns.length, m = r.d.meta, key = `${m.game}|${r.p.id}|${r.stat}`, open = st.row === key, other = m[r.p.team === "home" ? "away" : "home"].abbr;
      const player = `data-player="${esc(r.p.id)}" data-stat="${esc(r.stat)}" data-in="${esc(m.game)}" data-lg="${leagueOf(m)}"`, side = r.side === "over" ? "Over" : "Under";
      const c = split(r.x, r.line), chance = c[r.side] / (c.over + c.under), books = booksFor(usable.get(m.game), r.p.id, r.stat), best = bestAt(books, r.line, r.side);
      const beside = moreFor(m.game, r.p.id, r.stat), cells = columns.map(({ k: key_, name, extra }) => {
        if (extra) { const b = beside.find(x => x.key === key_);
          return `<td class="smAt">${b ? `<small>${b.line ?? ""}</small>${isPrice(b[r.side]) ? `<span class="${b.line != null && b.line !== r.line ? "other" : ""}">${odds(b[r.side])}</span>` : ""}` : ""}</td>`; }
        const k = books.find(x => x.book === name) || (!books.length && name === r.book ? { line: r.line, [r.side]: r.price } : null);
        return `<td class="smAt">${k && isPrice(k[r.side]) ? `<small>${k.line}</small>${linked(betLink(m.game, r.p.id, r.stat, name, r.side), `<span class="${k.line !== r.line ? "other" : best && k[r.side] === best[r.side] ? "best" : ""}">${odds(k[r.side])}</span>`, name, k[r.side])}` : ""}</td>`; }).join("");
      return `<tr class="smRow" data-open="${esc(key)}"><th scope="row"><button type="button" class="smName" data-row="${esc(key)}" aria-expanded="${open}">${esc(r.p.name)} <i aria-hidden="true">${open ? "▴" : "▾"}</i></button><small>${esc(m[r.p.team].abbr)} v ${esc(other)}<span class="n"> · ${esc(small(r.stat))}</span>${r.p.p_play < .97 ? ` · ${pct(r.p.p_play)} to play` : ""}</small><small class="w">${esc(when(m.kickoff))}</small>${agreeTag(agreed(m.game, r.p.id, r.stat))}${staleTag(waiting(m.game, r.p.id, r.stat))}</th><td class="w">${esc(small(r.stat))}</td><td class="w">${side}</td><td><b>${num(middle(r), Number.isInteger(middle(r)) ? 0 : 1)}</b><small>${side} ${r.line}</small>${movedFrom(r.x)}</td><td class="smHits"><b>${lastTen(r)}</b></td><td><button type="button" class="smAll" data-take="${esc(key)}" data-row="${esc(key)}" aria-expanded="${open}"><span class="smTake"><b class="n">${odds(r.price)}</b><em${r.edge >= .005 ? ' class="up"' : ""}>${percent(r.edge)}</em></span><small class="n">${esc(r.book)}</small></button></td><td><span class="smOdds${r.edge >= .005 ? " up" : ""}">${Math.round(chance * 100)}%</span><small>${fairPrice(chance) === "+100" ? "−100" : fairPrice(chance)}</small></td>${cells}</tr>${open ? `<tr class="smMore"><td colspan="${WIDE?.matches ? span : span - 2}" data-wide="${span}">${shop(r, side, player)}</td></tr>` : ""}`;
    };
    // The same row for the shared table.
    const line_ = r => {
      const m = r.d.meta, key = `${m.game}|${r.p.id}|${r.stat}`, home = r.p.team === "home", side = r.side === "over" ? "Over" : "Under", last = lastTen(r);
      const c = split(r.x, r.line), chance = c[r.side] / (c.over + c.under), fair = fairPrice(chance) === "+100" ? "−100" : fairPrice(chance), listed = booksFor(usable.get(m.game), r.p.id, r.stat), best = bestAt(listed, r.line, r.side), beside = moreFor(m.game, r.p.id, r.stat);
      const priced_ = listed.filter(k => isPrice(k[r.side])), same = priced_.filter(k => k.line === r.line).length, mid = num(middle(r), Number.isInteger(middle(r)) ? 0 : 1);
      const cells = columns.map(({ k: key_, name, extra }) => {
        if (extra) { const k = beside.find(x => x.key === key_); return k ? bookCell(k.line, isPrice(k[r.side]) ? odds(k[r.side]) : "", { other: k.line != null && k.line !== r.line }) : ""; }
        const k = listed.find(x => x.book === name) || (!listed.length && name === r.book ? { line: r.line, [r.side]: r.price } : null);
        return k && isPrice(k[r.side]) ? linked(betLink(m.game, r.p.id, r.stat, name, r.side), bookCell(k.line, odds(k[r.side]), { best: k.line === r.line && best && k[r.side] === best[r.side], other: k.line !== r.line }), name, k[r.side]) : "";
      });
      const player = `data-player="${esc(r.p.id)}" data-stat="${esc(r.stat)}" data-in="${esc(m.game)}" data-lg="${leagueOf(m)}"`, pill = `<span class="lrPill best">${odds(r.price)}</span>`;
      const news = newsOf(r.d, r.p);
      return { key, open: st.row === key, name: r.p.name, tags: [...r.p.p_play < .97 ? [[pct(r.p.p_play) + " to play", pct(r.p.p_play) + " to play"]] : [], ...news?.waiting ? [["waiting on news", news.words, "own"]] : [], ...sort === "edge" && r.late ? [["line moved", "The line moved after the model ran, so this one sits lower in the list.", "own"]] : []], game: `${m[r.p.team].abbr} ${home ? "vs" : "at"} ${m[home ? "away" : "home"].abbr}`, when: m.kickoff, bet: `${side} ${r.line}`, stat: small(r.stat), note: r.x.line?.was ? `was ${r.x.line.was.value}` : "",
        up: r.edge >= .005, gain: [percent(r.edge), LAYOUT === "a" ? `<span class="w">at ${odds(r.price)}</span>` : ""], bar: [chance, implied(r.price)], hit: [`${Math.round(chance * 100)}%`, fair, `${Math.round(chance * 100)}% model, ${Math.round(implied(r.price) * 100)}% needed`],
        price: [LAYOUT === "a" ? odds(r.price) : linked(betLink(m.game, r.p.id, r.stat, r.book, r.side), pill, r.book, r.price), esc(r.book)], model: [mid, LAYOUT === "b" ? `fair ${fair}` : r.x.line?.was ? `<span class="n">was ${r.x.line.was.value}</span>` : ""], extra: [last, LAYOUT === "b" && priced_.length ? `${same} of ${priced_.length} at ${r.line}` : ""],
        agree: agreed(m.game, r.p.id, r.stat), stale: staleTag(waiting(m.game, r.p.id, r.stat)), facts: [`Model ${mid}`, `fair ${fair}`, last === "—" ? "" : `last 10 <span data-last>${last}</span>`, priced_.length ? `${same}/${priced_.length} books` : ""], today: m.espn ? { league: leagueOf(m), espn: String(m.espn), id: r.p.id, stat: r.stat, side: r.side, key, who: r.p.name, what: small(r.stat), line: r.line } : null, top: r.book, books: cells, more: () => `<p class="lrWhen">${esc(m.away.abbr)} at ${esc(m.home.abbr)} · ${esc(when(m.kickoff))}</p>${shop(r, side, player)}` };
    };
    // The drop-down under a player: every ticked book's line and price for the side picked. The row's line comes first, best price first.
    const shop = (r, side, player) => {
      const listed = booksFor(usable.get(r.d.meta.game), r.p.id, r.stat).filter(b => isPrice(b[r.side]));
      const books = (listed.length ? listed : [{ book: r.book, line: r.line, [r.side]: r.price }]).sort((a, b) => (a.line !== r.line) - (b.line !== r.line) || (r.side === "over" ? a.line - b.line : b.line - a.line) || pays(b[r.side]) - pays(a[r.side]));
      const chance = line => { const c = split(r.x, line); return c.over + c.under > 0 ? c[r.side] / (c.over + c.under) : null; };
      const ours = chance(r.line), best = bestAt(books, r.line, r.side);
      const tile = b => { const p = chance(b.line), edge = p == null ? null : p - implied(b[r.side]); return `<li class="${b.line !== r.line ? "other" : best && b[r.side] === best[r.side] ? "best" : ""}">${TERM() ? badgeFor(b.book).replace(/<span class="smSr">.*?<\/span>$/, "") : ""}<span>${esc(b.book)}</span><b>${b.line}</b><strong>${linked(betLink(r.d.meta.game, r.p.id, r.stat, b.book, r.side), odds(b[r.side]), b.book, b[r.side])}</strong><small>${edge == null ? "" : percent(edge)}${b.line === r.line && best && b[r.side] === best[r.side] ? '<span class="smSr">, best price at this line</span>' : ""}</small></li>`; };
      const beside = moreFor(r.d.meta.game, r.p.id, r.stat).filter(b => !picks.size || picks.has(b.key));
      const plain = b => `<li>${TERM() ? badgeFor(b.book).replace(/<span class="smSr">.*?<\/span>$/, "") : ""}<span>${esc(b.book)}</span><b>${b.line ?? ""}</b><strong>${isPrice(b[r.side]) ? odds(b[r.side]) : "line only"}</strong><small></small></li>`;
      return `<div class="smShop"><p><b>${side} ${r.line}</b>${ours == null ? "" : ` · model chance ${pct(ours)}`}</p>${r.x.line.was ? `<p class="smShopNote">DraftKings moved the line from ${r.x.line.was.value} after the model last ran. A move often means news the model hasn't seen.${r.late ? " This side looks good only because of the move, so it ranks last." : ""}</p>` : ""}${(t => t ? `<p class="smShopNote">${t}</p>` : "")(agreeNote(agreed(r.d.meta.game, r.p.id, r.stat)))}${(t => t ? `<p class="smShopNote smWaitNote">${t}</p>` : "")(staleNote(waiting(r.d.meta.game, r.p.id, r.stat)))}<ul>${books.map(tile).join("")}</ul>${daySlot(leagueOf(r.d.meta), r.d.meta.espn, r.d.meta.game, r.d.meta.kickoff, r.p.id, r.stat, r.d.meta.home.abbr, false)}${beside.length ? `<p class="smShopNote">Also, for comparison only: exchanges, pick apps and other books. They don't set the best price or the edge.</p><ul>${beside.map(plain).join("")}</ul>` : ""}<p class="smShopNote">Outlined: best price at ${r.line}. Dashed: a book with a different line. The small number is the model's edge there.</p><button type="button" class="smBack" ${player}>Player page →</button></div>`;
    };
    const chip = (attr, value, now, text) => `<button type="button" data-${attr}="${value}" aria-pressed="${value === now}">${text}</button>`;
    const presets = `<div class="smChips" role="group" aria-label="Board">${[["edges", "Best edges"], ["all", "All props"]].map(([k, t]) => chip("preset", k, preset, t)).join("")}${chip("preset", "hot", preset, "Hot streaks")}</div>`;
    // Market and Game each take any number of picks. Everything is picked until something is switched off.
    const lists = { bm: ["Market", stats.map(v => [v, label(v)]), markets], bg: ["Game", all.map(d => [d.meta.game, `${d.meta.away.abbr} at ${d.meta.home.abbr}`]), played], bt: ["Team", clubs.map(v => [v, v]), teams], bo: ["Over/Under", [["over", "Over"], ["under", "Under"]], sides] };
    const filters = filterBar([["all", "All"], ["nfl", "NFL"], ["nba", "NBA"]].map(([k, t]) => chip("bl", k, want, t)).join(""), lists);
    const mineRow = every_.size > 1 ? `<div class="smChips smBooks" role="group" aria-label="Sportsbooks"><span>Books</span>${[["", "All"], ...inOrder(every_, x => x[1])].map(([k, name]) => `<button type="button" ${k ? orderAttr(name) : ""} data-mybook="${esc(k)}" aria-pressed="${k ? picks.has(k) : !picks.size}">${k ? badgeFor(name) : name}</button>`).join("")}</div>` : "";
    // How old the numbers are, up where the rows are read.
    const runs = all.map(d => d.meta.as_of).sort(), reads = [...costs.values()].map(c => c.at).sort();
    const age = runs.length ? `<p class="smAge${now - Date.parse(runs[0]) > 432e5 ? " old" : ""}">Oldest sim run ${esc(when(runs[0]))}${reads.length ? ` · prices read ${esc(when(reads[0], false))}` : ""}</p>` : "";
    // A run made before the books posted player lines has nothing to compare.
    const bare = days.map(([lg]) => lg).filter(lg => !all.some(d => leagueOf(d.meta) === lg && d.players.some(p => Object.values(p.stats).some(x => x.line)))).map(lg => lg.toUpperCase());
    const unlined = bare.length ? `<p class="smNote">The latest ${bare.join(" and ")} simulations have no player lines yet, so there are no ${bare.join(" or ")} rows yet. Player lines usually arrive the morning of the game.</p>` : "";
    const foot = all.length ? `<p class="smFoot">${days.sort((a, b) => b[0].localeCompare(a[0])).map(([lg, day]) => `${lg.toUpperCase()} ${esc(dayName(day))}`).join(" · ")}</p>` : "";
    const table_ = q => {
      const want_ = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const found = !want_.length ? list : list.filter(r => { const m = r.d.meta, text = `${r.p.name} ${m.away.abbr} ${m.home.abbr} ${m.away.name} ${m.home.name} ${label(r.stat)} ${small(r.stat)} ${r.side}`.toLowerCase(); return want_.every(w => text.includes(w)); });
      if (!found.length) return want_.length && list.length ? `<p class="smNote">Nothing matches that search.</p>` : `<p class="smNote">${!all.length ? failed ? "Couldn't load the board. Check your connection and reload." : "No coming games are simulated right now." : !markets.length || !played.length ? "Pick at least one market and one game." : preset === "edges" ? "No price is better than the model's numbers right now." : shown.every(d => holds.has(d.meta.game)) ? "Nothing to show until then." : "No priced props for this choice right now."}</p>`;
      const more_ = found.length > count ? `<button type="button" class="smBack" data-board="${count + 40}">Show more (${found.length - count} left)</button>` : "";
      if (LAYOUT) return lineTable({ label: `Board sorted by ${{ gap: "middle against the line", hit: "Last 10", edge: "edge" }[sort]}, ${plural(found.length, "row")}`, heads: { gain: "Edge", price: "Best price", hit: LAYOUT === "a" ? "Odds to hit" : "", model: "Model", extra: LAYOUT === "a" ? "Last 10" : "Last 10 · books", today: TERM() && dayLine ? "Today" : "" }, term: TERM(), rows: found.slice(0, count).map(line_), columns: columns.map(c => c.name), sort, sorts: preset === "hot" ? {} : { gain: "edge", model: "gap", extra: "hit" } }) + more_;
      return `<div class="smWideBox"><table class="smPlays smVs smBoard smProps smGridBoard" data-say="${esc(`Board sorted by ${{ gap: "middle against the line", hit: "Last 10", edge: "edge" }[sort]}, ${found.length} ${found.length === 1 ? "row" : "rows"}`)}"><caption class="smSr">Player props</caption><thead><tr><th scope="col">Player</th><th scope="col" class="w">Stat</th><th scope="col" class="w">O/U</th>${head("gap", "Model")}${head("hit", "Last 10")}${head("edge", `<span class="n">Price / edge</span><span class="w">Edge</span>`)}<th scope="col">Odds to hit</th>${columns.map(c => `<th scope="col">${orderButton(c.name)}</th>`).join("")}</tr></thead><tbody>${found.slice(0, count).map(row).join("")}</tbody></table></div>${found.length > count ? `<button type="button" class="smBack" data-board="${count + 40}">Show more (${found.length - count} left)</button>` : ""}`;
    };
    // Only books with a line for a row on the list get a column, in the reader's order. A row with only DraftKings' saved price counts for DraftKings.
    const onList = new Set();
    for (const r of list) { const books = booksFor(usable.get(r.d.meta.game), r.p.id, r.stat); if (!books.length) onList.add(r.book); for (const b of books) onList.add(b.book); for (const b of moreFor(r.d.meta.game, r.p.id, r.stat)) onList.add(extras.get(b.key)); }
    const columns = inOrder([...names, ...extras].filter(([k, name]) => (!picks.size || picks.has(k)) && onList.has(name)).map(([k, name]) => ({ k, name, extra: !names.has(k) })), c => c.name);
    boardRows = table_;
    const table = `<div data-rows>${table_(st.q || "")}</div>`;
    // Only the Last 10 cells change, so an open menu, the search box and the reader's place stay as they are.
    const late = coming && !log ? mine => coming.then(() => {
      if (mine !== turn) return;
      for (const r of every) recent.set(r, hits(r));
      const byKey = new Map(every.map(r => [`${r.d.meta.game}|${r.p.id}|${r.stat}`, r]));
      for (const tr of root.querySelectorAll("tr:is(.smRow,.lrRow)")) { const r = byKey.get(tr.dataset.open); if (r) for (const el of tr.querySelectorAll(".smHits b, .lr-extra b, [data-last]")) el.textContent = lastTen(r); }
    }) : null;
    if (LAYOUT) {
      const dirty = !!(picks.size || st.q || want !== "all" || [st.bm, st.bg, st.bt, st.bo].some(Boolean)), day = days.sort((a, b) => b[0].localeCompare(a[0])).map(([lg, day]) => `${lg.toUpperCase()} ${esc(dayName(day))}`).join(" · ");
      const top = lineBar({ views: ["preset", preset, [["edges", "Best edges"], ["all", "All props"], ["hot", "Hot streaks"]], "Board"], leagues: ["bl", want, [["all", "All"], ["nfl", "NFL"], ["nba", "NBA"]], "League"], lists, books: inOrder(every_, x => x[1]).map(([k, name]) => [k, name, picks.has(k)]), sorts: preset === "hot" ? null : [st.sort, [["edge", "Edge"], ["gap", "Model against the line"], ["hit", "Last 10"]]], dirty });
      const ages = runs.length ? `<p class="smAge${now - Date.parse(runs[0]) > 432e5 ? " old" : ""}">${plural(list.length, "prop")}${day ? ` · ${day}` : ""} · oldest sim run ${esc(when(runs[0]))}${reads.length ? ` · prices read ${esc(when(reads[0], false))}` : ""}</p>` : "";
      return { sample, late, html: `<h1 class="smSr">Prop board</h1>${top}${ages}${failed && all.length ? `<p class="smAlert">Some games couldn't be loaded, so their players are missing.</p>` : ""}${unlined}${heldNote(shown, holds)}${TERM() && dayLine ? `<div class="lrTick" data-ticker hidden></div>` : ""}<section class="lrCard">${table}</section>${lineNotes(`Tap a row for every book<span class="lrSwipe">, or swipe the table sideways</span>. <b>Edge</b> is the model's chance for that side minus the price's, and hasn't been shown to win.`, `<p><b>${LAYOUT === "a" ? "Odds to hit" : "Model chance"}</b> is the model's chance after it leans on the book, ${LAYOUT === "a" ? "with the same chance written as a price" : "and <b>fair</b> is the same chance written as a price. The bar is that chance, and the mark on it is the chance the best price needs"}. <b>Model</b> is the simulator's middle result before it leans on the book: half the sims land above it and half below. <b>Last 10</b> is how often the player landed on that side, shown from five games up. Neither <b>Last 10</b> nor <b>Hot streaks</b> has been tested as a way to win. ${TERM() && dayLine ? "<b>Today</b> is how the middle of the books moved since the prop opened: the line if it moved, else the chance of the row's side. <b>Moves today</b> lists those moves for the rows shown. " : ""}${TERM() ? "Filled" : "Outlined"}: the best price at the row's line. Dashed: a book with a different line. Times are Eastern.</p>`)}${lineSwitch()}` };
    }
    const html = `<h1 class="smSr">Prop board</h1>${presets}${filters}${mineRow}${age}${failed && all.length ? `<p class="smAlert">Some games couldn't be loaded, so their players are missing.</p>` : ""}${unlined}<section class="smCard wide">${heldNote(shown, holds)}${table}<p class="smNote">Tap a player for every book. <b>Edge</b> is the model's chance for that side minus the price's, and hasn't been shown to win. <b>Last 10</b> is how often the player landed on that side, shown from five games up. <b>Odds to hit</b> is the model's chance after it leans on the book, with the same chance written as a price. <b>Model</b> is the simulator's middle result before it leans on the book: half the sims land above it and half below. Neither <b>Last 10</b> nor <b>Hot streaks</b> has been tested as a way to win.</p>${foot}</section><p class="smMoreLinks"><button type="button" class="smBack" data-top="matchups">Matchups</button>${LEADERS_TAB ? `<button type="button" class="smBack" data-top="lists">Projected leaders and past results</button>` : ""}</p>`;
    return { html, sample, late };
  }

  // ---------- matchups ----------
  // matchups/lists.py plays each game against the real opponent and against an average one. A row is one player and one market:
  // avg and vs are his two averages without the betting line, change is the difference, and score says how unusual it is, 50 being neutral.
  const matchupFile = () => get(`../matchups/${st.league}.json`), MATCH_WORDS = [[90, "Exceptional"], [75, "Strong"], [60, "Moderate"]], SURE = ["High", "Moderate", "Low"], STANDS_OUT = .03;   // a smaller change is left off the lists, however unusual
  const slant = s => s >= 60 ? "up" : s <= 40 ? "down" : "even", strength = s => MATCH_WORDS.find(([v]) => (s >= 50 ? s : 100 - s) >= v)?.[1] || "Neutral", upText = v => `${v < 0 ? "−" : "+"}${Math.abs(v * 100).toFixed(0)}%`;
  // One row per player: his strongest market, when none is picked. up: the favorable list, else the unfavorable one.
  // most: how many players of one team, because an opponent often moves teammates alike. The bigger numbers go first when scores tie.
  function matchups(rows, { up = true, stat = null, pos = null, team = null, sure = null, most = 3, abbr = () => null } = {}) {
    const seen = new Set(), mates = {};
    return rows.filter(r => slant(r.score) === (up ? "up" : "down") && Math.abs(r.change) >= STANDS_OUT && (stat ? r.stat === stat : pos || r.stat !== "TGT") && (!pos || r.pos === pos) && (!team || abbr(r) === team) && (!sure || SURE.indexOf(r.confidence) <= SURE.indexOf(sure)))
      .sort((a, b) => (up ? b.score - a.score : a.score - b.score) || b.avg - a.avg).filter(r => { const k = r.game + r.id; return !seen.has(k) && seen.add(k); }).filter(r => { const k = r.game + r.team; return (mates[k] = (mates[k] || 0) + 1) <= most; });
  }
  // The list before anyone picks a market, position or team. An opponent often moves a whole team alike, so teammates with the same market share
  // the row of the one with the biggest numbers, in `also`. The first rows are five different teams with no market more than twice, while that lasts.
  function varied(rows, { up = true, sure = null, first = 5, most = 3 } = {}) {
    const all = matchups(rows.map(r => ({ ...r, id: `${r.id}|${r.stat}` })), { up, sure, most: Infinity }).map(r => ({ ...r, id: r.id.slice(0, r.id.lastIndexOf("|")) })), groups = new Map(), led = new Set(), mates = {}, top = [], rest = [], stats = {}, teams = new Set();
    for (const r of all) {
      const k = `${r.game} ${r.team} ${r.stat}`, who = r.game + r.id, t = r.game + r.team;
      if (groups.has(k)) { groups.get(k).also.push(r); continue; }
      if (led.has(who) || (mates[t] || 0) >= most) continue;
      const lead = { ...r, also: [] }; groups.set(k, lead); led.add(who); mates[t] = (mates[t] || 0) + 1;
      if (top.length < first && !teams.has(t) && (stats[r.stat] || 0) < 2) { top.push(lead); teams.add(t); stats[r.stat] = (stats[r.stat] || 0) + 1; } else rest.push(lead);
    }
    return [...top, ...rest];
  }
  const amount = v => num(v, v >= 100 ? 0 : 1);
  const scoreChip = r => `<b class="smMatch ${slant(r.score)}">${r.score}</b><small>${strength(r.score)}</small>`, because = r => [...r.why, ...(r.against.length ? ["Opponent " + r.against.join(" and ")] : [])];
  const matchNote = x => `<p class="smNote"><b>How to read it.</b> ${x.league === "nba" ? "We take his average against an average opponent and multiply it by what this defense lets players do, compared with the average defense. That is much the same for a whole team." : "We play each game twice, against this opponent and against an average one, with the same players and without the betting line."} Teammates helped or held back in the same stat share a row until you pick a market, position or team, and the first five rows mix teams and markets. The score is how unusual the difference is: 50 is neutral, 75 or more is strong, 25 or less is a strong trap. It isn't a chance to beat a line, and the book usually knows the matchup too. Confidence is how well this kind of change held up in past games.${x.league === "nba" ? "" : " Passing yards, receptions and receiving yards aren't listed, because their changes haven't clearly held up. Targets have no book line, so they show only when you choose that market or a position."}</p>`, matchFoot = x => `<p class="smFoot">As of ${esc(when(x.as_of))}${x.sims ? ` · ${x.sims.toLocaleString()} sims of each version` : ""}</p>`;
  function matchupsHtml(x, files, slot, chips, slots = []) {
    const nba = x.league === "nba", up = st.slant !== "down", of = new Map(files.map(d => [d.meta.game, d])), here = x.rows.filter(r => of.has(r.game) && Date.parse(of.get(r.game).meta.kickoff) > Date.now()), side = r => of.get(r.game).meta[r.team], other = r => of.get(r.game).meta[r.team === "home" ? "away" : "home"], abbr = r => side(r).abbr;
    const stats = Object.keys(x.tested).filter(s => here.some(r => r.stat === s)), spots = [...new Set(here.map(r => r.pos).filter(Boolean))].sort(), teams = [...new Set(here.map(abbr))].sort(), keep = (v, l) => l.includes(v) ? v : null;
    const stat = keep(st.prop, stats), pos = keep(st.where, spots), team = keep(st.team, teams), sure = keep(st.sure, SURE), list = (stat || pos || team ? matchups(here, { up, stat, pos, team, sure, abbr, most: team ? 99 : 3 }) : varied(here, { up, sure })).slice(0, 25);
    const pick = (id, name, now, all, l, text = v => v) => `<label>${name}<select data-choose="${id}"><option value="all">${all}</option>${l.map(v => `<option value="${esc(v)}" ${v === now ? "selected" : ""}>${esc(text(v))}</option>`).join("")}</select></label>`;
    const line = r => { const d = of.get(r.game).players.find(p => p.id === r.id)?.stats[r.stat]; return d?.line ? `<td>${d.line.value}<small>model <span>${amount(d.mean)}</span></small></td>` : "<td>—</td>"; };
    const mate = (r, a) => `<button type="button" class="smMate" data-player="${esc(a.id)}" data-stat="${esc(a.stat)}" data-in="${esc(a.game)}">${esc(a.name)}${a.score === r.score ? "" : ` ${a.score}`}</button>`;
    const row = r => `<tr><th scope="row"><button type="button" class="smName" data-player="${esc(r.id)}" data-stat="${esc(r.stat)}" data-in="${esc(r.game)}">${esc(r.name)}</button><small>${esc(abbr(r))} ${r.team === "home" ? "vs" : "at"} ${esc(other(r).abbr)} · <b>${esc(small(r.stat))}</b>${r.p_play < .97 ? ` · ${pct(r.p_play)} to play` : ""}</small></th><td>${scoreChip(r)}</td><td><b>${upText(r.change)}</b><small><span>${amount(r.avg)} → ${amount(r.vs)}</span></small></td>${line(r)}</tr><tr class="smBecause"><td colspan="4">${because(r).map(esc).join(". ")}${because(r).length ? ". " : ""}Confidence: ${esc(r.confidence.toLowerCase())}.${r.also?.length ? `<details class="smMates"><summary>${plural(r.also.length, "teammate")} too</summary>${r.also.map(a => mate(r, a)).join("")}</details>` : ""}</td></tr>`;
    if (LAYOUT) {
      const choose = (l, text = v => v) => l.map(v => [v, text(v)]), bar = matchupsBar({ days: slots.length > 1 ? ["day", slot, slots.map(k => [k, slotName(k)]), "Day"] : null, picks: [["prop", "Market", stat, "All markets", choose(stats, small)], ["where", "Position", pos, "All positions", choose(spots)], ["team", "Team", team, "All teams", choose(teams)], ["sure", "Confidence", sure, "Any confidence", [["High", "High"], ["Moderate", "Moderate or better"]]]] });
      const item = r => { const d = of.get(r.game).players.find(p => p.id === r.id)?.stats[r.stat], own = d?.line ? [`${d.line.value}`, `model ${amount(d.mean)}`] : ["—", ""], reasons = because(r);
        return { key: `${r.game}|${r.id}|${r.stat}`, name: r.name, link: `data-player="${esc(r.id)}" data-stat="${esc(r.stat)}" data-in="${esc(r.game)}"`, tags: r.p_play < .97 ? [[pct(r.p_play) + " to play", pct(r.p_play) + " to play"]] : [], game: `${abbr(r)} ${r.team === "home" ? "vs" : "at"} ${other(r).abbr}`, when: of.get(r.game).meta.kickoff, bet: "", stat: small(r.stat),
          gain: [upText(r.change), `${amount(r.avg)} → ${amount(r.vs)}`], hit: [`<span class="smMatch ${slant(r.score)}">${r.score}</span>`, strength(r.score)], model: own, facts: [d?.line ? `Book line ${own[0]}, ${own[1]}` : "No book line"], books: [],
          why: `<p>${reasons.map(esc).join(". ")}${reasons.length ? ". " : ""}Confidence: ${esc(r.confidence.toLowerCase())}.</p>${r.also?.length ? `<details class="smMates"><summary>${plural(r.also.length, "teammate")} too</summary>${r.also.map(a => mate(r, a)).join("")}</details>` : ""}` }; };
      // Spotlight: the top row of each list as a big card with its reasons, four runners-up under it, and the rest in the table. Wide screens show
      // both lists side by side; a phone shows the one the List switch picked. The table below always follows that switch.
      const listOf = u => u === up ? list : (stat || pos || team ? matchups(here, { up: u, stat, pos, team, sure, abbr, most: team ? 99 : 3 }) : varied(here, { up: u, sure })).slice(0, 25);
      const SPOT = 5, colorOf = c => /^#[0-9a-f]{6}$/i.test(c || "") ? c : "#3a4a72", inkOn = c => { const [r, g, b] = [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)); return r * .299 + g * .587 + b * .114 > 150 ? "#0b1224" : "#fff"; };
      const tag = r => `<i class="spTeam" style="background:${colorOf(side(r).color)};color:${inkOn(colorOf(side(r).color))}">${esc(abbr(r))}</i>`, where = r => `${tag(r)} ${esc(r.pos || "")}${r.pos ? " · " : ""}${r.team === "home" ? "vs" : "at"} ${esc(other(r).abbr)} · ${esc(new Intl.DateTimeFormat(undefined, { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: "America/New_York" }).format(new Date(of.get(r.game).meta.kickoff)))}${r.p_play < .97 ? ` · ${pct(r.p_play)} to play` : ""}`;
      const open_ = r => `data-player="${esc(r.id)}" data-stat="${esc(r.stat)}" data-in="${esc(r.game)}"`, lineOf = r => { const d = of.get(r.game).players.find(p => p.id === r.id)?.stats[r.stat]; return d?.line ? `Book line ${d.line.value} · Model ${amount(d.mean)}` : "No book line"; };
      const hero = r => `<article class="spHero"><div class="spTop"><div class="spScore"><b>${r.score}</b><span>${strength(r.score)}</span></div><div class="spWho"><h3><button type="button" class="smName" ${open_(r)}>${esc(r.name)}</button></h3><p class="spMeta">${where(r)}</p><p class="spStat">${esc(small(r.stat))}</p><p class="spFlow"><b>${amount(r.avg)}</b><span>avg opponent</span><b class="to">→ ${amount(r.vs)}</b><em>${upText(r.change)}</em></p></div></div>${because(r).length ? `<ul class="spWhy">${because(r).map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}<p class="spFoot">${lineOf(r)} · Confidence ${esc(r.confidence.toLowerCase())}</p>${r.also?.length ? `<details class="smMates"><summary>${plural(r.also.length, "teammate")} too</summary>${r.also.map(a => mate(r, a)).join("")}</details>` : ""}</article>`;
      const runner = r => `<li><b class="spNum">${r.score}</b><div><button type="button" class="smName" ${open_(r)}>${esc(r.name)}</button><p class="spMeta">${where(r)}</p><p class="spMeta">${esc(small(r.stat))} · ${esc(because(r)[0] || lineOf(r))}</p></div><div class="spChg"><b>${upText(r.change)}</b><span>${amount(r.avg)} → ${amount(r.vs)}</span></div></li>`;
      const column = u => { const l = listOf(u).slice(0, SPOT).sort((a, b) => u ? b.score - a.score : a.score - b.score); return `<section class="spCol ${u ? "hi" : "lo"}${u === up ? "" : " off"}" aria-label="${u ? "Nightmares" : "Traps"}"><div class="spHead"><h2>${u ? "Nightmares" : "Traps"}</h2><span>${u ? "this opponent should help" : "this opponent should hold back"}</span></div>${l.length ? `${hero(l[0])}${l.length > 1 ? `<ol class="spRun">${l.slice(1).map(runner).join("")}</ol>` : ""}` : `<p class="smNote">Nobody stands out with these choices.</p>`}</section>`; };
      const rest = list.slice(SPOT);
      return `<h1 class="smSr">Matchup Nightmares and Traps</h1>${bar}<p class="smAge">Who this opponent should help or hold back the most, compared with an average opponent · ${nba ? longDay(slot) : `NFL ${slotName(slot)}`}, ${plural(new Set(here.map(r => r.game)).size, "game")} still to play</p><div class="spTwo">${column(true)}${column(false)}</div>${rest.length ? `<div class="spHead rest"><h2>Everyone else</h2><span>${plural(rest.length, "more row")} of ${up ? "Nightmares" : "Traps"}</span></div><section class="lrCard">${lineTable({ label: `More Matchup ${up ? "Nightmares" : "Traps"}, ${plural(rest.length, "row")}`, heads: { gain: "Change", hit: "Score", model: "Book line", why: "Why" }, rows: rest.map(item) })}</section>` : ""}${lineNotes("The score is how unusual the change is, 50 being neutral. It isn't a chance to beat a line, and the book usually knows the matchup too.", `${matchNote(x)}<p class="smNote">“Model” is the site's normal projection, which leans on the betting line. The matchup isn't added on top of it.</p>`)}${matchFoot(x)}${lineSwitch()}`;
    }
    return `${chips}${titleHtml(`Matchup ${up ? "Nightmares" : "Traps"}`, `${nba ? longDay(slot) : `NFL ${slotName(slot)}`}, ${plural(new Set(here.map(r => r.game)).size, "game")} still to play`)}
    <div class="smChips" role="group" aria-label="List">${[["up", "Nightmares"], ["down", "Traps"]].map(([k, t]) => `<button type="button" data-slant="${k}" aria-pressed="${(k === "up") === up}">${t}</button>`).join("")}</div>
    <section class="smCard wide"><p class="smLead">${up ? "Players this opponent should help the most, compared with an average opponent." : "Players this opponent should hold back the most, compared with an average opponent."}</p>
    <div class="smPick">${pick("prop", "Market", stat, "All markets", stats, small)}${pick("where", "Position", pos, "All positions", spots)}${pick("team", "Team", team, "All teams", teams)}${pick("sure", "Confidence", sure, "Any", SURE.slice(0, 2), v => v === "High" ? "High" : "Moderate or better")}</div>
    ${list.length ? `<table class="smPlays smMatchups"><thead><tr><th scope="col">Player</th><th scope="col">Score</th><th scope="col">Change<small>avg → this</small></th><th scope="col">Book line</th></tr></thead><tbody>${list.map(row).join("")}</tbody></table>` : `<p class="smNote">Nobody stands out with these choices.</p>`}
    ${matchNote(x)}<p class="smNote">“Model” is the site's normal projection, which leans on the betting line. The matchup isn't added on top of it.</p>${matchFoot(x)}</section>`;
  }
  // How the two lists did against the book's last line, from matchups/track.py. Each player counts once, with his strongest market.
  // No rate, money or verdict before ENOUGH games: players in one game rise and fall together, so a game is one piece of evidence.
  const ENOUGH = 50, recordFile = () => get(`../matchups/results/${st.league}/record.json`).catch(() => null);
  function verdict(t) {
    if (t.games < ENOUGH) return "too early to tell";
    const [low, high] = t.money?.range || [-1, 1];
    return low > 0 ? "ahead so far" : high < 0 ? "behind so far" : "no clear edge";
  }
  function matchupRecord(d) {
    const rows = [["nightmares", "Nightmares", "over"], ["traps", "Traps", "under"]].map(([k, name, bet]) => [name, bet, d?.lists?.[k]?.top]).filter(([, , t]) => t && t.record[0] + t.record[1]);
    if (!rows.length) return "";
    const money = v => `${Math.round(v * 100) < 0 ? "−" : "+"}$${Math.abs(Math.round(v * 100))}`;
    return `<section class="smCard wide smMatchRecord"><h2>How the lists have done</h2><p class="smLead">The result of betting the over on every Nightmare and the under on every Trap, at the last line before the game. Each player counts once a game.</p>
    <table class="smPlays smMatchups"><thead><tr><th scope="col">List</th><th scope="col">Won–lost</th><th scope="col">Win rate</th><th scope="col">Per $100</th></tr></thead><tbody>${rows.map(([name, bet, t]) => `<tr><th scope="row">${name}<small>${bet}s, ${verdict(t)}</small></th><td>${t.record[0]}–${t.record[1]}</td><td>${t.games < ENOUGH ? "—" : pct(t.rate)}</td><td>${t.games < ENOUGH || !t.money ? "—" : money(t.money.got)}</td></tr>`).join("")}</tbody></table>
    <p class="smNote">${plural(d.games, "finished game")} since December 26. <b>Per $100</b> is the average gain or loss on a $100 bet, where a price was saved. At the usual price of −110 a bet has to win 52.4% of the time to break even. Win rate and money wait until a list has ${ENOUGH} games, because a short run is mostly luck.${d.league === "nba" ? " NBA scores were corrected on December 31, and earlier games count with the scores they had." : ""}</p></section>`;
  }
  // The filter line when there is nothing to narrow, so the other league stays one tap away.
  const matchupsBar = more => { const up = st.slant !== "down"; return lineBar({ views: ["slant", up ? "up" : "down", [["up", "Nightmares"], ["down", "Traps"]], "List"], leagues: ["league", st.league, [["nfl", "NFL"], ["nba", "NBA"]], "League"], search: false, ...more }); };
  async function matchupsPage(ix) {
    const [x, past] = await Promise.all([matchupFile().catch(() => null), recordFile().then(matchupRecord)]), left = x ? x.games.filter(g => Date.parse(g.kickoff) > Date.now()).map(slotKey) : [], keys = [...new Set(left)].sort();
    if (!keys.length) return (LAYOUT ? matchupsBar(null) : "") + titleHtml("Matchups", "Who this opponent helps or hurts most") + `<p class="smNote">No matchups to show right now. They come out with the simulations of the next games.</p>${past}`;
    const slot = keys.includes(st.day) ? st.day : keys[0], rows = ix.games.filter(g => slotOf(g) === slot && x.games.some(y => y.game === g.game)), files = (await Promise.all(rows.map(g => get(g.file).catch(() => null)))).filter(Boolean);
    return matchupsHtml(x, files, slot, keys.length > 1 ? `<div class="smChips" role="group" aria-label="Day">${keys.map(k => `<button type="button" data-day="${k}" aria-pressed="${k === slot}">${esc(slotName(k))}</button>`).join("")}</div>` : "", keys) + past;
  }
  const slotKey = g => st.league === "nba" ? dayKey(g.kickoff) : weekKey(g.season, g.week);
  // The three best and three worst matchups on the page of one coming game.
  function matchupCard(d, x) {
    const m = d.meta, here = (x?.rows || []).filter(r => r.game === m.game), side = (title, l) => `<div><h3>${title}</h3>${l.length ? l.map(r => `<p><span><button type="button" class="smName" data-player="${esc(r.id)}" data-stat="${esc(r.stat)}">${esc(r.name)}</button><small>${esc(m[r.team].abbr)} · ${esc(small(r.stat))} ${amount(r.avg)} → ${amount(r.vs)} (${upText(r.change)})${r.also?.length ? ` · ${plural(r.also.length, "teammate")} too` : ""}</small></span><b class="smMatch ${slant(r.score)}">${r.score}</b></p>`).join("") : `<p class="smRest">Nobody stands out.</p>`}</div>`;
    return here.length ? `<section class="smCard smVs"><h2>Best and worst matchups</h2><p class="smLead">Who this opponent helps or hurts most, compared with an average one, before the betting line. 50 is neutral.</p><div class="smTwo">${side("Nightmares for the defense", varied(here, { first: 0 }).slice(0, 3))}${side("Traps", varied(here, { up: false, first: 0 }).slice(0, 3))}</div><p class="smNote">A good matchup isn't a wrong price. The book usually knows it too.</p>${matchFoot(x)}</section>` : "";
  }
  // Every market of one player.
  function playerMatchup(d, x, id) {
    const mine = (x?.rows || []).filter(r => r.game === d.meta.game && r.id === id), order = Object.keys(x?.tested || {}), foe = mine.length && d.meta[mine[0].team === "home" ? "away" : "home"];
    return mine.length ? `<section class="smCard"><h2>This matchup</h2><p class="smLead">What the ${esc(foe.name)} do to his numbers, compared with an average opponent and before the betting line.</p><table class="smPlays smMatchups"><thead><tr><th scope="col">Market</th><th scope="col">Score</th><th scope="col">Average opponent</th><th scope="col">This opponent</th></tr></thead><tbody>${mine.sort((a, b) => order.indexOf(a.stat) - order.indexOf(b.stat)).map(r => `<tr><th scope="row">${esc(small(r.stat))}<small>${esc(r.confidence)} confidence</small></th><td>${scoreChip(r)}</td><td>${amount(r.avg)}</td><td>${amount(r.vs)}<small>${upText(r.change)}</small></td></tr>${because(r).length ? `<tr class="smBecause"><td colspan="4">${because(r).map(esc).join(". ")}.</td></tr>` : ""}`).join("")}</tbody></table>${matchNote(x)}${matchFoot(x)}</section>` : "";
  }

  // ---------- against the book ----------
  // The simulator next to today's odds, for the page of a game that hasn't started.
  // o: spread (the home team's, such as -3.5), total, and American prices awaySpread, homeSpread, awayWin, homeWin, over, under. Any may be missing.
  // book is the book's chance with its cut removed, and sim the simulator's. Both leave out pushes, which return the bet. at is the worst price that breaks even. value is the average result of betting 1.
  // beats is true when the price would pay by more than the luck in the number of sims, on the same line the run was aimed at. A moneyline moves with the spread. stale is the same after the line moved.
  function edges(d, o) {
    const m = d.meta, n = m.sims, out = [], moved = { spread: o.spread != null && m.market?.home_by != null && m.market.home_by !== -o.spread, total: o.total != null && m.market?.total != null && m.market.total !== o.total };
    const pair = (market, list) => {
      const both = list.every(b => isPrice(b.price)), cut = both ? implied(list[0].price) + implied(list[1].price) : null;
      list.forEach((b, i) => {
        const lose = list[1 - i].p, live = b.p + lose, sim = live ? b.p / live : null, priced = isPrice(b.price), book = both ? implied(b.price) / cut : null, value = gain(b.price, b.p, lose);
        const luck = priced ? 2 * (1 + pays(b.price)) * Math.sqrt(sim * (1 - sim) / n) : null;
        const good = value != null && value > luck, old = moved[market === "win" ? "spread" : market];
        out.push({ market, team: b.team, line: b.line, price: priced ? b.price : null, book, sim, edge: book == null || sim == null ? null : sim - book, at: betAt(b.p, lose), value, beats: good && !old, stale: good && old });
      });
    };
    if (o.spread != null) { const c = split(d.margin, -o.spread); pair("spread", [{ team: m.away.abbr, line: -o.spread, price: o.awaySpread, p: c.under }, { team: m.home.abbr, line: o.spread, price: o.homeSpread, p: c.over }]); }
    pair("win", [{ team: m.away.abbr, price: o.awayWin, p: d.win.away }, { team: m.home.abbr, price: o.homeWin, p: d.win.home }]);
    if (o.total != null) { const c = split(d.total, o.total); pair("total", [{ team: "Over", line: o.total, price: o.over, p: c.over }, { team: "Under", line: o.total, price: o.under, p: c.under }]); }
    return { bets: out, moved };
  }
  // One compact picture of our simulation: both teams, the average score and the fair price to win. Pressing it opens that game's simulation.
  // Dean asked for this in place of the longer section on 2026-12-26. The book's odds are in the table above it on the page.
  function scoreTile(d, note = "") {
    const m = d.meta, W = d.win, team = (w, o) => `<span class="smTeam">${badge(m[w])}<b>${esc(m[w].name)}</b><span class="n">${num(d.score[w].mean)}</span><span class="p">${px(W[w], W[o])}</span></span>`;
    return `<h2>Model simulation</h2><button type="button" class="smOurs" data-sim-game="${esc(m.game)}"><span class="smOursHead" aria-hidden="true"><span>Avg score</span><span>Fair to win</span></span>${team("away", "home")}${team("home", "away")}<span class="pvBar" aria-hidden="true">${["away", "home"].map(w => `<i style="flex:${W[w]};background:${clubColor(m[w])}"></i>`).join("")}</span><span class="smOursFoot"><span>${m.sims.toLocaleString("en-US")} sims, ${esc(when(m.as_of))}</span><b>Open the simulation ›</b></span></button>
    <p class="pvNote">${note ? `<b>${esc(note)}</b> ` : ""}These are the simulator's prices, and they haven't been shown to beat the book.</p>`;
  }
  // source: { book, at } says whose odds they are and when they were read (ISO), or no time if they came with the saved schedule.
  // tested is edges.json, how bets picked this way did in past seasons, or null.
  function oddsHtml(d, o, source, tested, held = null) {
    const m = d.meta, { bets, moved } = edges(d, o);
    if (held) return scoreTile(d, `Since this simulation ran, ${held.why === "down" ? "DraftKings took its lines down" : GameHold.text(m, held)}, so no edges show until the model runs it again.`);
    const line = v => v === 0 ? "pick" : (v > 0 ? "+" : "−") + Math.abs(v), name = b => b.market === "total" ? `${b.team} ${b.line}` : b.market === "win" ? `${b.team} to win` : `${b.team} ${line(b.line)}`;
    const fav = by => by === 0 ? "pick" : `${by > 0 ? m.home.abbr : m.away.abbr} −${Math.abs(by)}`, priced = bets.some(b => b.value != null), good = bets.filter(b => b.beats), shifts = [moved.spread && `the spread went from ${fav(m.market.home_by)} to ${fav(-o.spread)}`, moved.total && `the total went from ${m.market.total} to ${o.total}`].filter(Boolean);
    const from = `<p class="pvNote">Simulated ${esc(when(m.as_of))} · ${esc(source.book || "Odds")} ${source.at ? `odds read ${esc(when(source.at))}` : "odds from the last site update"}</p>`;
    const table = (heads, row) => `<table class="smOdds"><thead><tr><th scope="col">Bet</th>${heads}</tr></thead>${["spread", "win", "total"].map(k => bets.filter(b => b.market === k)).filter(l => l.length).map(l => `<tbody>${l.map(row).join("")}</tbody>`).join("")}</table>`, booked = b => `<td>${b.price == null ? "<small>No price</small>" : odds(b.price)}</td>`;
    // Dean chose on 2026-12-25 to show no edge on NFL games, because the tested bets didn't gain. So no model price sits next to the book's here.
    if (!isNba(m)) return scoreTile(d, shifts.length ? `Since this simulation ran, ${shifts.join(" and ")}, so it may be behind the news.` : "");
    const lead = !priced ? "No prices are listed yet, so there is nothing to compare the model with." : good.length ? `If the simulator is right, ${good.map(b => `<b>${esc(name(b))}</b> (${odds(b.price)})`).join(" and ")} would pay.` : bets.some(b => b.stale) ? "The line has moved since this simulation ran, so wait for the next run before reading an edge into it." : "No edge here. None of these prices would pay by more than luck, even if the simulator is right.";
    const past = [["spread", "spreads"], ["total", "totals"], ["win", "picking winners"]].map(([k, t]) => [tested?.markets?.[k], t]).filter(([x]) => x?.n), back = past.map(([x, t]) => `${signed(x.got * 100)}¢ on ${t}`);
    const row = b => `<tr><th scope="row">${esc(name(b))}</th><td><b>${odds(b.at)}</b></td>${booked(b)}<td>${money(b.value)}</td></tr>`;
    const losing = past.length > 0 && past.every(([x]) => x.got < 0), years = m.league === "nba" && tested ? `${tested.from}-${String(tested.from + 1).slice(2)} to ${tested.to}-${String(tested.to + 1).slice(2)}` : `${tested?.from} to ${tested?.to}`;
    return `${scoreTile(d)}<details class="smAgainst"><summary>Simulator against the odds</summary><p class="smOddsLead">${lead}</p>${past.length ? `<p class="smOddsBox"><b>${losing ? "Warning: bets like these have lost money." : "These edges aren't proven."}</b> We tested them on ${tested.games.toLocaleString("en-US")} games from ${years}. Per $1, the bets it expected to gain on returned ${back.length > 1 ? back.slice(0, -1).join(", ") + " and " + back.at(-1) : back[0]}.${past.some(([x]) => x.got > 0 && x.range?.[0] < 0) ? " A gain that small could be luck." : ""}${losing ? " Treat an edge as something to look into, not a pick." : ""}</p>` : ""}${shifts.length ? `<p class="smOddsBox">Since this simulation ran, ${esc(shifts.join(" and "))}. An edge there${moved.spread ? ", or on who wins," : ""} may only be the line moving.</p>` : ""}
    ${table(`<th scope="col">Bet at<small>or better</small></th><th scope="col">Book</th><th scope="col">Per $1</th>`, row)}
    <p class="pvNote"><b>Bet at</b> is the worst price that breaks even if the simulator is right. It uses the simulator's own chance, because we have no corrected one for spreads, totals or winners. <b>Per $1</b> is the average gain or loss on each $1 bet at the book's price, blank when there isn't one. The simulator is aimed at the betting line, so most gaps are small.</p>
    ${from}</details>`;
  }

  // The simulated score and players, for the page of an NBA game that hasn't started.
  const NIGHT = ["PTS", "REB", "AST", "3PM"];
  function playersHtml(d) {
    const m = d.meta, away = d.score.away.mean, home = d.score.home.mean, cell = s => s ? `<td><b>${s.mean.toFixed(1)}</b><small>${s.q[0]}–${s.q[4]}</small></td>` : "<td>—</td>";
    const row = p => `<tr><th scope="row"><button type="button" class="pvPlayer" data-sim-game="${esc(m.game)}" data-sim-player="${esc(p.id)}">${esc(p.name)}</button>${p.p_play < .95 ? `<small>${pct(p.p_play)} to play</small>` : ""}</th><td>${Math.round(p.minutes.projected)}</td>${NIGHT.map(k => cell(p.stats[k])).join("")}</tr>`;
    const team = side => `<div><h3>${esc(m[side].name)}</h3><table class="smNight"><thead><tr><th scope="col">Player</th><th scope="col">Min</th>${NIGHT.map(k => `<th scope="col">${k}</th>`).join("")}</tr></thead><tbody>${d.players.filter(p => p.team === side).sort((a, b) => b.minutes.projected * b.p_play - a.minutes.projected * a.p_play).slice(0, 9).map(row).join("")}</tbody></table></div>`;
    return `<h2>Tonight in the simulator</h2><p class="smOddsLead">On average, <b>${esc(m.away.name)} ${Math.round(away)}, ${esc(m.home.name)} ${Math.round(home)}</b>. ${m.lineups ? "Both starting lineups are in, and this run uses them." : "Starting lineups aren't announced yet, so the numbers can still change."}</p>
    <div class="pvGrid" style="margin:0">${["away", "home"].map(team).join("")}</div>
    <p class="pvNote">The big number is the average over ${m.sims.toLocaleString("en-US")} simulated games, counting only the ones he plays. About 8 in 10 land in the small range. Tap a player for his chances against each line.</p>`;
  }

  // NBA only: who makes the first basket and who gets a double-double, with DraftKings' prices next to the model's. Empty for files without them.
  function firstsHtml(d, costs = null) {
    if (!costs?.players) costs = null;   // a list's map() passes its index here
    const m = d.meta, players = d.players.filter(p => p.first_basket?.starts >= .5 || p.double_double?.p >= .1), opens = players.some(p => p.first_basket), sold = k => players.some(p => p[k]?.price != null);
    if (!players.length) return "";
    const book = (x, k, id) => { const top = x && topPrice(costs, id, k.toUpperCase(), null); return top ? bestNote(top) : x && sold(k) ? `<small>${x.price == null ? "no price" : `book ${odds(x.price)}`}</small>` : ""; }, cell = (x, k, id) => `<td>${x ? px(x.p) : "—"}${book(x, k, id)}</td>`, starts = p => p.first_basket?.starts >= .5, order = p => starts(p) ? 1 + p.first_basket.p * p.first_basket.starts : p.double_double.p / 2;
    const row = p => `<tr><th scope="row"><button type="button" class="pvPlayer smName" data-player="${esc(p.id)}" data-sim-game="${esc(m.game)}" data-sim-player="${esc(p.id)}">${esc(p.name)}</button>${starts(p) && !m.lineups && p.first_basket.starts < .95 ? "<small>may not start</small>" : p.p_play < .95 ? `<small>${pct(p.p_play)} to play</small>` : ""}</th>${opens ? cell(starts(p) ? p.first_basket : null, "first_basket", p.id) : ""}${cell(p.double_double?.p >= .02 || p.double_double?.price != null ? p.double_double : null, "double_double", p.id)}</tr>`;
    const team = side => `<div><h3>${esc(m[side].name)}</h3><table class="smNight smFirsts"><thead><tr><th scope="col">Player</th>${opens ? `<th scope="col">First basket<small>bet at</small></th>` : ""}<th scope="col">Double-double<small>bet at</small></th></tr></thead><tbody>${players.filter(p => p.team === side).sort((a, b) => order(b) - order(a)).map(row).join("")}</tbody></table></div>`;
    const missing = [["first_basket", "first baskets"], ["double_double", "double-doubles"]].filter(([k]) => (k !== "first_basket" || opens) && !sold(k)).map(([, t]) => t);
    return `<h2>${opens ? "First basket and double-doubles" : "Double-doubles"}</h2>${m.lineups ? `<p class="smOddsLead">Both starting lineups are in, and these prices use them.</p>` : `<p class="smOddsBox"><b>Starters aren't confirmed yet.</b> These are the likely ones. Lineups usually come out about 20 to 30 minutes before the tip, and the prices update then.</p>`}
    <div class="pvGrid smPair" style="margin:0">${["away", "home"].map(team).join("")}</div>
    <p class="smNote">The big number is the worst price that still breaks even if the model's chance is right, so take that or better. ${costs ? `“Best” is the best price among the books, read ${esc(when(costs.at))}. ` : missing.length < 2 ? `“Book” was DraftKings' price at ${esc(when(m.as_of))}. ` : ""}${missing.length && !costs ? `DraftKings had no prices on ${missing.join(" or ")} when this ran. ` : ""}${opens ? "Free throws don't count as the first basket, and DraftKings refunds a bet on a player who doesn't start, so that price assumes he does. " : ""}Double-double prices are pulled toward DraftKings' where it has one.</p>
    <p class="smNote"><b>These aren't picks.</b> ${TESTED} Even the likeliest first scorer usually isn't it.</p>`;
  }

  // ---------- the line's day ----------
  // How one prop's line and chance of the over moved since it opened, in the drop-down of a Board or Openers row. The points come from day/ on
  // the prices branch: [minutes since `from`, line, chance of the over in percent], each holding until the next. Two nulls mean no line was up.
  // They are the middle of the books, never one book's line. Nothing is asked for until a row is opened, and nothing shows without points.
  const dayFiles = new Map();
  function dayFile(league, espn) {
    const key = `${league}/${espn}`, had = dayFiles.get(key);
    if (had && Date.now() - had.at < 3e5) return had;
    // The last answer stays on screen while a newer one is fetched, so a page that redraws itself doesn't jump.
    const kept = { at: Date.now(), value: had?.value || null };
    kept.ready = Promise.resolve(dayLine ? dayLine(league, espn) : null).catch(() => null).then(x => { if (x?.v === 1) kept.value = x; else if (!x) dayFiles.delete(key); });
    dayFiles.set(key, kept);
    return kept;
  }
  const dayPoints = (file, id, stat) => {
    const list = id ? file?.players?.[id]?.[stat] : file?.game?.[stat];
    const good = Number.isFinite(file?.from) && Array.isArray(list) ? list.filter(p => Array.isArray(p) && Number.isFinite(p[0])).map(([t, line, over]) => ({ t: (file.from + t * 60) * 1e3, line: line ?? null, over: over ?? null })) : [];
    const first = good.findIndex(p => p.line != null || p.over != null);
    return first < 0 ? [] : good.slice(first);
  };
  const dayAt = (points, t) => points.findLast(p => p.t <= t) || points[0];
  // The model's opener for one prop or game line, and the news it was made again for, from the game's file on the openers branch.
  const daySaid = (g, id, stat) => ({ line: (id ? g?.props?.find(p => p.player === id && p.stat === stat) : g?.market?.[stat])?.line ?? null,
    news: (g?.reworked || []).filter(c => !c.undone).flatMap(c => (c.why || []).map(w => ({ t: Date.parse(w.seen || c.at), text: `${w.name} (${w.team}) went from ${w.from} to ${w.to}` }))).filter(n => Number.isFinite(n.t)) });
  // home: the home team's name, which a spread and a moneyline are about. told: the row already spells the news out.
  function dayHtml(points, { w, end, stat = "", home = "", model = null, news = [], told = false, over: done = false }) {
    if (!points.length || w < 120) return "";
    const from = points[0].t, to = Math.max(end, points.at(-1).t, from + 6e4), last = points.at(-1), lined = points.filter(p => p.line != null).map(p => p.line), pc = points.filter(p => p.over != null).map(p => p.over);
    const say_ = v => stat === "SPREAD" ? signedLine(v) : String(v), chance = stat === "ML" ? `Chance ${home} wins` : stat === "SPREAD" ? `Chance ${home} covers` : "Chance of the over", title = stat === "SPREAD" ? `${home} spread` : "Line";
    const left = 6, right = 48, x = t => left + (t - from) / (to - from) * (w - left - right), marks = news.filter(n => n.t >= from && n.t <= to), said = lined.length ? model : null;
    // A step path that breaks where there was no line.
    const path = (key, y) => points.map((p, i) => p[key] == null ? "" : `${i && points[i - 1][key] != null ? `V${y(p[key]).toFixed(1)}` : `M${x(p.t).toFixed(1)} ${y(p[key]).toFixed(1)}`}H${x(points[i + 1]?.t ?? to).toFixed(1)}`).join("");
    const panel = (key, name, top, tall, lo, hi, text, more) => {
      const y = v => top + 18 + (hi - v) / (hi - lo) * (tall - 18), now = last[key];
      return `<text class="strong" x="${left}" y="${top + 9}">${esc(name)}</text>${more(y)}<path class="dayLine" d="${path(key, y)}"/>${now == null ? "" : `<circle class="dayEnd" cx="${x(to)}" cy="${y(now).toFixed(1)}" r="4"/><text class="strong" x="${x(to) + 8}" y="${(y(now) + 4).toFixed(1)}">${esc(text(now))}</text>`}`;
    };
    const grid = (y, v) => `<line class="grid" x1="${left}" x2="${w - right}" y1="${y(v)}" y2="${y(v)}"/>`;
    const spans = [];   // top and bottom of each panel under its title, so a news mark never crosses the words
    let art = "", h = 0;
    if (lined.length) {
      const all = said == null ? lined : [...lined, said], pad = Math.max(.5, (Math.max(...all) - Math.min(...all)) * .12);
      art += panel("line", title, h, 92, Math.min(...all) - pad, Math.max(...all) + pad, say_, y => said == null ? "" : `<line class="ref" x1="${left}" x2="${w - right}" y1="${y(said)}" y2="${y(said)}"/>`); spans.push([h + 20, h + 92]); h += 104;
    }
    if (pc.length) {
      const far = Math.max(6, ...pc.map(v => Math.abs(v - 50))) * 1.1;
      art += panel("over", chance, h, 62, 50 - far, 50 + far, v => `${v}%`, y => `${grid(y, 50)}${Math.abs((last.over ?? 0) - 50) / far > .55 ? `<text x="${w - right + 8}" y="${y(50) + 4}">50%</text>` : ""}`); spans.push([h + 18, h + 62]); h += 72;
    }
    const foot = h; h += 16;
    const flags = marks.map(n => `${spans.map(([a, b]) => `<line class="dayNews" x1="${x(n.t).toFixed(1)}" x2="${x(n.t).toFixed(1)}" y1="${a}" y2="${b}"/>`).join("")}<path class="dayFlag" d="M${x(n.t).toFixed(1)} 22l-5 -8h10z"/>`).join("");
    // Bands wide enough for a finger, each reading what stood in its middle, and any news inside it.
    const n = Math.max(1, Math.floor((w - left - right) / 10)), wide = (w - left - right) / n;
    const bands = Array.from({ length: n }, (_, i) => { const t = from + (i + .5) / n * (to - from), p = dayAt(points, t), near = marks.filter(m => Math.abs(x(m.t) - x(t)) <= wide), cx = left + (i + .5) * wide;
      const value = p.line == null && p.over == null ? "No line up" : [p.line == null ? "" : `${stat === "SPREAD" ? `${home} ` : ""}${say_(p.line)}`, p.over == null ? "" : `${p.line == null ? chance : stat === "SPREAD" ? "covers" : "over"} ${p.over}%`].filter(Boolean).join(" · ");
      return `<g class="hit" data-tip="${esc([value, when(t), ...near.map(m => m.text)].join("|"))}"><rect class="pad" x="${(cx - wide / 2).toFixed(1)}" y="0" width="${wide.toFixed(1)}" height="${foot}"/><line class="cross" x1="${cx.toFixed(1)}" x2="${cx.toFixed(1)}" y1="14" y2="${foot - 6}"/></g>`; }).join("");
    const key = lined.length ? "line" : "over", show = v => key === "line" ? `${stat === "SPREAD" ? `${home} ` : ""}${say_(v)}` : `${v}%`, a = points[0][key] ?? points.find(p => p[key] != null)[key], b = last[key], moved = new Set(points.map(p => p[key]).filter(v => v != null)).size > 1;
    const lead = `${b == null ? `Opened ${show(a)}, no line up ${done ? "at the start" : "now"}` : !moved ? `${done ? "Stayed at" : "Still at"} ${show(b)}` : a === b ? `Moved and came back to ${show(b)}` : `${show(a)} → ${show(b)}`}`;
    const legend = [said == null ? "" : `<span><i class="dayRef"></i>Model's opener ${esc(show(said))}</span>`, marks.length ? `<span><i class="dayTri"></i>News</span>` : ""].filter(Boolean).join("");
    return `<h3>The line since it opened</h3><p><b>${esc(lead)}</b></p><svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(`The middle of the books since ${when(from)}: ${lead}.${pc.length ? ` ${chance} went from ${pc[0]}% to ${pc.at(-1)}%.` : ""}${said == null ? "" : ` The model's opener was ${show(said)}.`}`)}">${art}${flags}<text x="${left}" y="${h - 3}">${esc(when(from))}</text><text x="${w - right}" y="${h - 3}" text-anchor="end">${done ? "Start" : "Now"}</text>${bands}</svg>${legend ? `<p class="smLegend">${legend}</p>` : ""}${told ? "" : marks.map(m => `<p class="smNote"><b>News</b> ${esc(when(m.t))}: ${esc(m.text)}.</p>`).join("")}<p class="smNote">The middle of the books, not any one book's line${pc.length ? ", with the books' margin taken out of the chance" : ""}.</p>`;
  }
  const daySlot = (league, espn, game, kickoff, id, stat, home, told) => dayLine && espn ? `<div class="smDay" data-linefor="${esc(JSON.stringify({ league, espn, game, kickoff, id, stat, home, told }))}"></div>` : "";
  // Fills the slots of the rows that are open. Called after every draw, when an Openers row is opened and when the width changes.
  function drawDays() {
    for (const el of root.querySelectorAll("[data-linefor]")) {
      if (el.closest("details:not([open])")) continue;
      const q = JSON.parse(el.dataset.linefor), file = dayFile(q.league, q.espn), begun = Date.parse(q.kickoff) <= Date.now();
      let g = el.said || null;
      const fill = () => {
        const w = Math.min(720, el.clientWidth), points = dayPoints(file.value, q.id, q.stat);
        if (!el.isConnected || !points.length) { el.innerHTML = ""; return; }
        const { line, news: told } = daySaid(g, q.id, q.stat);
        el.innerHTML = dayHtml(points, { w, end: begun ? Date.parse(q.kickoff) : Date.now(), stat: q.stat, home: q.home, model: line, news: told, told: q.told, over: begun });
      };
      if (file.value) fill();
      file.ready.then(() => {
        fill();
        // Our opener is only worth asking for when there is something to draw it on.
        if (!g && el.innerHTML) openerFile(q.league, `games/${q.game}.json`).then(x => { if (x) { g = el.said = x; fill(); } }, () => null);
      });
    }
  }

  // The Today cells of the Board and the ticker over it, from the same day/ files as the chart in a row's drop-down. A cell reads
  // "11.5 ▼ 10.5" when the line moved, else the chance of the row's side when that moved, with a small step line of the chance.
  // Nothing is asked for twice: dayFile() keeps each game's file for five minutes.
  const moveOf = (q, file) => {
    const pts = dayPoints(file, q.id, q.stat).filter(p => p.line != null), own = v => v == null ? null : q.side === "under" ? 100 - v : v;
    if (!pts.length) return null;
    const a = pts[0], b = pts.at(-1), ca = own(a.over), cb = own(b.over);
    return { pts, own, kind: a.line !== b.line ? "line" : ca != null && cb != null && ca !== cb ? "chance" : pts.length > 1 ? "back" : "none", from: a.line !== b.line ? a.line : ca, to: a.line !== b.line ? b.line : cb, line: b.line };
  };
  const arrow = (from, to) => `<i class="${to > from ? "lrUp" : "lrDown"}" aria-hidden="true">${to > from ? "▲" : "▼"}</i><span class="smSr"> ${to > from ? "up to" : "down to"} </span>`;
  function moveSpark(m, end, w = 52, h = 20) {
    const pts = m.pts.filter(p => p.over != null);
    if (pts.length < 2) return "";
    const vs = pts.map(p => m.own(p.over)), lo = Math.min(...vs), hi = Math.max(...vs), from = pts[0].t, span = Math.max(end - from, 6e4);
    const x = t => (Math.min(t, end) - from) / span * (w - 4), y = v => hi === lo ? h / 2 : 3 + (hi - v) / (hi - lo) * (h - 6);
    const d = pts.map((p, i) => `${i ? `V${y(vs[i]).toFixed(1)}` : `M0 ${y(vs[i]).toFixed(1)}`}H${x(pts[i + 1]?.t ?? end).toFixed(1)}`).join("");
    return `<svg class="lrSpark ${vs.at(-1) > vs[0] ? "lrUp" : vs.at(-1) < vs[0] ? "lrDown" : ""}" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${d}"/><circle cx="${w - 4}" cy="${y(vs.at(-1)).toFixed(1)}" r="2.5"/></svg>`;
  }
  function drawMoves() {
    const cells = [...root.querySelectorAll("td[data-today]")], bar = root.querySelector("[data-ticker]");
    if (!cells.length) { if (bar) bar.hidden = true; return; }
    const asked = cells.map(el => { const q = JSON.parse(el.dataset.today); return { el, q, file: dayFile(q.league, q.espn) }; }), now = Date.now();
    const fill = () => {
      const moves = [];
      for (const { el, q, file } of asked) {
        if (!el.isConnected) continue;
        const m = moveOf(q, file.value);
        if (!m) { el.innerHTML = file.value ? `<span class="lrFlat">—</span>` : ""; continue; }
        const pc = m.kind === "chance" ? "%" : "";
        el.innerHTML = `<span class="lrMove">${m.kind === "none" ? `<span class="lrFlat">no move</span>` : m.kind === "back" ? `<span class="lrFlat">back to ${esc(m.line)}</span>` : `<b>${m.from}${pc} ${arrow(m.from, m.to)}${m.to}${pc}</b>`}${moveSpark(m, now)}</span>`;
        if (m.kind === "line" || m.kind === "chance" && Math.abs(m.to - m.from) >= 4) moves.push({ q, m });
      }
      if (!bar?.isConnected) return;
      // Lines before chances, the biggest moves first.
      moves.sort((a, b) => (a.m.kind !== "line") - (b.m.kind !== "line") || Math.abs(b.m.to - b.m.from) / (b.m.kind === "line" ? b.m.from || 1 : 100) - Math.abs(a.m.to - a.m.from) / (a.m.kind === "line" ? a.m.from || 1 : 100));
      bar.hidden = !moves.length;
      bar.innerHTML = moves.length ? `<span class="lrTickName">Moves today</span><div class="lrTickRun" role="group" aria-label="Moves today, for the rows shown">${moves.slice(0, 24).map(({ q, m }) => `<button type="button" data-row="${esc(q.key)}">${esc(q.who.split(" ").slice(1).join(" ") || q.who)} <i>${m.kind === "line" ? esc(q.what) : `${q.side === "over" ? "Over" : "Under"} ${q.line} ${esc(q.what)}`}</i> ${m.from}${m.kind === "chance" ? "%" : ""} ${arrow(m.from, m.to)}${m.to}${m.kind === "chance" ? "%" : ""}</button>`).join("")}</div>` : "";
    };
    fill();
    Promise.all([...new Set(asked.map(a => a.file.ready))]).then(fill);
  }

  // ---------- openers ----------
  // Our own lines, saved before the books post theirs, next to what each book opened and closed at. The files come from openers/ on their own branch.
  const OP_GAME = { SPREAD: "Spread", TOTAL: "Total", ML: "Moneyline" }, opStat = s => OP_GAME[s] || small(s) || s;
  const signedLine = v => v === 0 ? "pick" : (v > 0 ? "+" : "−") + Math.abs(v), fairPrice = p => p > 0 && p < 1 ? odds(betAt(p, 1 - p)) : "—";
  // One row per game line or prop, with the book whose opener is furthest from our number. A book's difference is our chance of the over at its
  // line minus its own chance with the margin taken off.
  function openerRows(games) {
    const out = [];
    for (const g of games) for (const r of [...Object.entries(g.market || {}).map(([stat, m]) => ({ ...m, stat, market: true })), ...(g.props || [])]) {
      const books = Object.entries(r.books || {}).map(([book, v]) => ({ book, ...v, diff: v.open && v.open[2] != null && v.open[3] != null ? v.open[3] - v.open[2] : null }));
      const known = books.filter(b => b.diff != null), mine = known.filter(b => !b.early);
      const best = (mine.length ? mine : known).sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff))[0];
      if (best) out.push({ ...r, g, books, best, side: best.diff >= 0 ? "over" : "under", move: opMove(r), agree: r.market ? null : agreeOf(g.agree, r.player, r.stat, bookTitle) });
    }
    const alone = r => r.agree?.state === "one";
    return out.sort((a, b) => alone(a) - alone(b) || Math.abs(b.best.diff) - Math.abs(a.best.diff));   // one book alone off the rest says little about the line
  }
  // A coming game without the props nobody can bet: players ruled out of it in the injury news (data/news/), and lines no book has had up for
  // three hours while the game's other props were still being read. `gone` says who was left out. The saved file and the record keep them all.
  const plainName = s => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z ]/g, "").replace(/ (jr|sr|ii|iii|iv|v)$/, "").trim();
  function stillUp(g, players) {
    const day = new Date(Date.parse(g.kickoff)).toLocaleDateString("en-CA", { timeZone: "America/New_York" });
    // The league's own report on this very day decides. Otherwise "out" can be about an earlier game, so a player due back by this game's day stays.
    const isOut = p => p.note?.to && p.note.day === day ? p.note.to === "out" : ["out", "reserve"].includes(p.level) && !(p.back && p.back <= day);
    const out = new Set(Object.values(players || {}).filter(isOut).map(p => `${p.team}|${plainName(p.name)}`));
    const read = p => Math.max(0, ...Object.values(p.books || {}).map(b => Date.parse((b.close || b.open)?.[0]) || 0)), last = Math.max(0, ...(g.props || []).map(read));
    const ruled = p => out.has(`${p.team}|${plainName(p.name)}`), down = p => read(p) > 0 && last - read(p) >= 3 * 36e5, names = l => [...new Set(l.map(p => p.name))];
    const props = (g.props || []).filter(p => !ruled(p)), up = props.filter(p => !down(p)), left = new Set(up.filter(p => read(p)).map(p => p.name));
    return { ...g, props: up, ...(g.first ? { first: g.first.filter(p => !ruled(p)) } : {}), gone: { out: names((g.props || []).filter(p => ruled(p) && read(p))), down: names(props.filter(down)).filter(n => !left.has(n)) } };
  }
  const goneNote = games => { const all = k => [...new Set(games.flatMap(g => g.gone?.[k] || []))].sort(), out = all("out"), down = all("down");
    return out.length || down.length ? `<p class="smNote">Left out: ${[out.length ? `${esc(out.join(", "))} (ruled out)` : "", down.length ? `${esc(down.join(", "))} (no book has a line up now)` : ""].filter(Boolean).join("; ")}.</p>` : ""; };
  // How far the books moved from their first number to their last, and whether it was toward ours. Null until there are both.
  function opMove(r) {
    const a = r.open, b = r.close;
    if (!a || !b || a[2] == null || b[2] == null) return null;
    const lined = a[1] != null && b[1] !== a[1], by = lined ? b[1] - a[1] : b[2] - a[2], ours = lined && r.line !== a[1] ? r.line - a[1] : (a[3] ?? r.over) - a[2];
    const size = a[3] != null && b[3] != null ? Math.abs((a[3] - a[2]) - (b[3] - b[2])) : Math.abs(b[2] - a[2]);
    return { size, moved: !!by, toward: !by || !ours ? 0 : Math.sign(by) === Math.sign(ours) ? 1 : -1 };
  }
  // What a player-prop gap has really been worth: our chance pulled toward the book's by the game file's "trust". Null for any kind of
  // line without one (NFL and game lines today), so no corrected number shows there.
  const clampP = p => Math.min(.995, Math.max(.005, p)), logit = p => Math.log(clampP(p) / (1 - clampP(p)));
  const opCorrected = (r, v) => { const t = r.g.trust, k = r.market ? t?.game : t?.[r.stat] ?? t?.props; if (!Number.isFinite(k) || v?.[2] == null || v[3] == null) return null; const fair = logit(v[2]); return 1 / (1 + Math.exp(-(fair + k * (logit(v[3]) - fair)))) - clampP(v[2]); };
  const opTeam = (g, side) => g[side === "over" ? "home" : "away"].abbr;
  // A line as the side reads it: the away team's spread is the home line turned around, and a moneyline is a price.
  const opLine = (r, side, line, chance) => r.stat === "ML" ? fairPrice(side === "over" ? chance : 1 - chance) : line == null ? "—" : r.stat === "SPREAD" ? signedLine(side === "over" ? line : -line) : line;
  const opSide = (r, side) => r.market && r.stat !== "TOTAL" ? opTeam(r.g, side) : side === "over" ? "Over" : "Under";
  const bookTitle = k => ({ draftkings: "DraftKings", fanduel: "FanDuel", betmgm: "BetMGM", pinnacle: "Pinnacle", fanatics: "Fanatics", betrivers: "BetRivers", hardrock: "Hard Rock", thescore: "theScore", bovada: "Bovada" })[k] || k;
  // A book's price on one side of an entry [read at, line, fair chance of the over, our chance there, over price, under price]. Files saved
  // without prices give the fair one, the book's margin taken out.
  const opPrice = (v, side) => { const real = v?.[side === "over" ? 4 : 5]; return isPrice(real) ? odds(real) : v?.[2] == null ? "—" : fairPrice(side === "over" ? v[2] : 1 - v[2]); };
  const hasPrices = r => r.books.some(b => [b.open, b.close].some(v => isPrice(v?.[4]) || isPrice(v?.[5])));
  const chanceOf = (side, p) => p == null ? null : side === "over" ? p : 1 - p;
  function opMore(r, side, now) {
    const g = r.g, started = Date.parse(g.kickoff) <= now, money = r.stat === "ML", name = r.market ? `${g.away.abbr} at ${g.home.abbr}` : r.name, under = r.market ? opStat(r.stat) : `${r.team} ${opStat(r.stat)}`;
    const each = v => v ? `<b>${esc(money ? opPrice(v, side) : `${opLine(r, side, v[1])} ${opPrice(v, side)}`)}</b>${chanceOf(side, v[3]) == null ? "" : `<small>model ${fairPrice(chanceOf(side, v[3]))}</small>`}` : "—";
    const table = `<table class="smPlays opBooks"><caption class="smSr">${esc(`${name}, ${under}: each book`)}</caption><thead><tr><th scope="col">${money ? "Book" : `Book · ${esc(opSide(r, side))}`}</th><th scope="col">Opened</th><th scope="col">${started ? "Closed" : "Now"}</th></tr></thead><tbody>${r.books.sort((a, b) => Math.abs(b.diff ?? 0) - Math.abs(a.diff ?? 0)).map(b => `<tr><th scope="row">${esc(bookTitle(b.book))}${b.early ? "<small>up before the model</small>" : ""}</th><td>${each(b.open)}</td><td>${each(b.close)}</td></tr>`).join("")}</tbody></table>`;
    const bet = r.bet ? `<p class="smNote">Tracked bet: ${esc(opSide(r, r.bet[1]))} ${r.stat === "ML" ? "" : esc(opLine(r, r.bet[1], r.bet[2]))} at ${odds(r.bet[3])}, ${esc(bookTitle(r.bet[0]))}.${r.bet[9] == null ? "" : ` Corrected edge ${signedPct(r.bet[9])}, raw ${signedPct(r.bet[7])}.`}</p>` : "";
    const done = r.result == null ? "" : `<p class="smNote">Result: <b>${esc(r.result === "void" ? "didn't play" : r.stat === "SPREAD" || r.stat === "ML" ? r.result === 0 ? "tie" : `${opTeam(g, r.result > 0 ? "over" : "under")} by ${Math.abs(r.result)}` : r.result)}</b></p>`;
    return `${table}${(t => t ? `<p class="smNote">${t}</p>` : "")(agreeNote(r.agree))}<p class="smNote">${hasPrices(r) ? "Book prices are what each book offered." : "Book prices here have the book\'s margin taken out, so the real price is a bit worse."} The model's price is its fair price for the same line.</p>${daySlot(g.lg || g.league, g.espn, g.game, g.kickoff, r.player || "", r.stat, g.home.abbr, reworkedOf(g, r).length > 0)}${newsNote(r)}${bet}${done}`;
  }
  // The same line for the shared table.
  function opLineRow(r, view, now, cols) {
    const g = r.g, diff = view === "diff", side = diff ? r.side : "over", money = r.stat === "ML", key = `op|${g.game}|${r.player || ""}|${r.stat}`, v = diff ? r.best.open : r.close || r.open, at = diff ? r.best.book : r.books.find(b => b.close && b.close[1] === v[1] && isPrice(b.close[4]))?.book, home = r.team === g.home.abbr;
    const chance = chanceOf(side, v[3]), theirs = chanceOf(side, v[2]), fixed = diff ? opCorrected(r, r.best.open) : null, news_ = reworkedOf(g, r).length, big = diff && Math.abs(r.best.diff) >= .2, read = x => opLine(r, side, x[1]), full = x => money ? opPrice(x, side) : `${read(x)} ${opPrice(x, side)}`;
    const books = cols.map(k => { const b = r.books.find(x => x.book === k), o = b?.open; if (!o) return "";
      const moved = !diff && b.close && full(b.close) !== full(o) ? `<small>now ${esc(full(b.close))}</small>` : "";
      return bookCell(`${money ? "" : esc(read(o))}${b.early ? `<span class="lrEarly"> early</span>` : ""}`, esc(opPrice(o, side)), { best: diff && k === r.best.book, other: diff && !money && o[1] !== v[1], under: moved }); });
    const word = diff ? "" : r.move.toward > 0 ? "to model" : r.move.toward < 0 ? "away" : r.move.moved ? "moved" : "no move", went = !diff && r.open?.[1] != null && r.close?.[1] !== r.open[1] ? `${read(r.open)} → ${read(r.close)}` : "";
    const own = money ? [fairPrice(chanceOf(side, r.over)), ""] : [esc(opLine(r, side, r.line)), fairPrice(chanceOf(side, r.over))], real = diff ? v : (at && r.books.find(b => b.book === at).close) || v, needs = chance == null || theirs == null ? "" : `${pct(chance)} model, ${pct(theirs)} book`;
    // Open to close: one book's real price at the line it opened at, and the model's fair price there when its own line is another.
    const first = !diff && r.open && r.books.find(b => b.open && b.open[1] === r.open[1] && isPrice(b.open[4])), began = diff || !r.open ? null : [esc(full(first ? first.open : r.open)), first ? esc(bookTitle(first.book)) : ""];
    if (LAYOUT === "a" && !diff && !money && r.open?.[1] != null && r.open[1] !== r.line && chanceOf(side, r.open[3]) != null) own[1] += `<br>${fairPrice(chanceOf(side, r.open[3]))} at ${esc(opLine(r, side, r.open[1]))}`;
    return { key, open: st.row === key, agree: Date.parse(g.kickoff) <= now ? null : r.agree, name: r.market ? `${g.away.abbr} at ${g.home.abbr}` : r.name, tags: [...(big ? [["Check news", "Very large gap, check the news", "warn"]] : []), ], late: news_ > 0, game: r.market ? "" : `${r.team} ${home ? "vs" : "at"} ${home ? g.away.abbr : g.home.abbr}`, when: g.kickoff,
      bet: money ? opSide(r, side) : `${opSide(r, side)} ${read(v)}`, stat: opStat(r.stat), note: "", up: false, gain: diff ? [`+${Math.round(Math.abs(r.best.diff) * 100)}%`, fixed == null ? "" : `${(Math.abs(fixed) * 100).toFixed(1)}% corrected`] : [word, esc(went)],
      bar: diff && chance != null ? [chance, theirs] : null, hit: chance == null ? null : [pct(chance), fairPrice(chance), diff ? needs : ""],
      price: [LAYOUT === "a" ? esc(opPrice(real, side)) : `<span class="lrPill best">${esc(opPrice(real, side))}</span>`, at ? `${esc(bookTitle(at))}${diff && r.best.early ? ", early" : ""}` : ""], model: own, extra: null, began, facts: [`Model ${own.filter(Boolean).join(", fair ")}`, diff ? needs : esc(went), fixed == null ? "" : `${(Math.abs(fixed) * 100).toFixed(1)}% corrected`], top: diff && at ? bookTitle(at) : "", books, more: () => `<p class="lrWhen">${esc(g.away.abbr)} at ${esc(g.home.abbr)} · ${esc(when(g.kickoff))}</p>${big ? `<p class="smNote"><b>Very large gap, check the news.</b></p>` : ""}${opMore(r, side, now)}` };
  }
  function opRow(r, view, now, cols = []) {
    const g = r.g, started = Date.parse(g.kickoff) <= now, side = view === "diff" ? r.side : "over", at = `${g.away.abbr} at ${g.home.abbr}`, money = r.stat === "ML";
    const name = r.market ? at : r.name, under = r.market ? `${opStat(r.stat)}${view === "moves" && r.stat !== "TOTAL" ? ` · ${g.home.abbr}` : ""}` : `${r.team} ${opStat(r.stat)}`;
    const cell = (v, ...notes) => `<span><b>${esc(v)}</b>${notes.filter(Boolean).map(n => `<small>${esc(n)}</small>`).join("")}</span>`;
    // Ours is our fair price at our own line, and also at the book's line when that differs, so the two prices can be set side by side.
    const theirs = view === "diff" ? r.best.open : r.open, moved = !money && theirs[1] != null && theirs[1] !== r.line && chanceOf(side, theirs[3]) != null;
    const ours = money ? cell(opLine(r, side, null, r.over)) : cell(opLine(r, side, r.line), fairPrice(chanceOf(side, r.over)), moved && `${fairPrice(chanceOf(side, theirs[3]))} at ${opLine(r, side, theirs[1])}`);
    // The row's own open and close are over all books and carry no price, so show one book's real price at that line where we have it.
    const quote = (v, key) => { const b = r.books.find(b => b[key] && b[key][1] === v[1] && isPrice(b[key][side === "over" ? 4 : 5])); return b ? [b[key], bookTitle(b.book)] : [v.slice(0, 4), ""]; };
    const book = (v, ...notes) => money ? cell(opPrice(v, side), ...notes) : cell(opLine(r, side, v[1]), opPrice(v, side), ...notes);
    // Phones show one book's numbers beside the gap. Wide screens drop those and give every book its own column.
    const only = (width, html) => html.replace("<span>", `<span class="${width}">`);
    const word = view === "moves" && (r.move.toward > 0 ? "to model" : r.move.toward < 0 ? "away" : r.move.moved ? "moved" : "no move");
    const gap = view === "diff" && cell(`+${Math.round(Math.abs(r.best.diff) * 100)}%`, opSide(r, side), opCorrected(r, r.best.open) != null && `corrected ${(Math.abs(opCorrected(r, r.best.open)) * 100).toFixed(1)}%`);
    const num = v => money ? opPrice(v, side) : `${opLine(r, side, v[1])} ${opPrice(v, side)}`;
    const perBook = cols.map(k => {
      const b = r.books.find(x => x.book === k), v = b?.open, label = `<i class="smSr">${esc(bookTitle(k))} opened </i>`;
      if (!v) return `<span class="opBk">${label}<b>—</b></span>`;
      const now_ = view === "moves" && b.close && num(b.close) !== num(v) ? `<small>now ${esc(num(b.close))}</small>` : "";
      return `<span class="opBk${view === "diff" && k === r.best.book ? " best" : ""}">${label}<b>${esc(money ? opPrice(v, side) : opLine(r, side, v[1]))}</b>${money ? "" : `<small>${esc(opPrice(v, side))}</small>`}${now_}${b.early ? "<small>early</small>" : ""}</span>`;
    }).join("");
    const cells = view === "diff" ? ours + only("n", book(r.best.open, bookTitle(r.best.book))) + gap + perBook
      : ours + only("n", book(...quote(r.open, "open"))) + only("n", book(...quote(r.close, "close"), word)) + only("w", cell(word, r.open?.[1] != null && r.close?.[1] !== r.open[1] ? `${opLine(r, side, r.open[1])} → ${opLine(r, side, r.close[1])}` : "")) + perBook;
    const lead = `<span class="opName"><b>${esc(name)}</b><small class="n">${esc(under)}${r.market ? "" : ` · ${esc(at)}`}${reworkedOf(g, r).length ? " · updated after news" : ""}</small><small class="w">${esc(at)}${reworkedOf(g, r).length ? " · updated after news" : ""}</small><small class="w">${esc(when(g.kickoff))}</small></span><span class="w">${esc(opStat(r.stat))}</span><span class="w">${esc(opSide(r, side))}</span>`;
    const tag = started ? "" : agreeTag(r.agree);
    return `<details class="opRow" data-fold="op-${esc(`${g.game}-${r.player || ""}-${r.stat}`)}"><summary>${lead}${cells}${view === "diff" && Math.abs(r.best.diff) >= .2 ? `<span class="opWarn"><i aria-hidden="true">!</i>Very large gap, check the news</span>` : ""}${tag}</summary>${opMore(r, side, now)}</details>`;
  }
  // Our lines made again because of major news (openers/README.md): the changes that stand, and our first line for this row.
  // Some changes made only props again that no book had yet, and such a row has a time of its own.
  const reworkedOf = (g, r) => (g.reworked || []).filter(c => !c.undone && (c.part !== "props" || !r.market && r.at === c.at));
  function newsNote(r) {
    const changes = reworkedOf(r.g, r); if (!changes.length) return "";
    const last = changes.at(-1), first = r.g.versions?.[0], was = r.was?.[0] || (r.market ? first?.market?.[r.stat] : first?.props?.find(p => p.player === r.player && p.stat === r.stat));
    const why = (last.why || []).map(w => `${w.name} (${w.team}) went from ${w.from} to ${w.to}`).join("; ");
    const line = !was ? "" : r.stat === "ML" ? ` The model's first price was ${fairPrice(was.over)}.` : ` The model's first line was ${opLine(r, "over", was.line, was.over)}.`;
    return `<p class="smNote"><b>Updated after news</b> ${esc(when(last.at))}${why ? `: ${esc(why)}` : ""}.${esc(line)}</p>`;
  }
  // First basket, apart from the lines: books sell only the yes side, and a bet is void if he doesn't start. No proven edge.
  function firstCard(games, open, now = Date.now()) {
    const coming = games.filter(g => Date.parse(g.kickoff) > now && g.first?.length).sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff));
    if (!coming.length) return "";
    const top = f => Object.entries(f.books || {}).map(([book, v]) => ({ book, price: (v.close || v.open)?.[4] })).filter(b => isPrice(b.price)).reduce((a, b) => a && pays(a.price) >= pays(b.price) ? a : b, null);
    const game = g => { const key = `first-${g.game}`, rows = [...g.first].sort((a, b) => b.over - a.over).map(f => { const best = top(f); return `<tr><th scope="row">${esc(f.name)}<small>${esc(f.team)}${f.starts < .97 ? ` · ${pct(f.starts)} to start` : ""}</small></th><td><b>${fairPrice(f.over)}</b><small>${pct(f.over)}</small></td><td><b>${best ? odds(best.price) : "—"}</b><small>${best ? esc(bookTitle(best.book)) : ""}</small></td></tr>`; });
      return `<details class="smBooksAll" data-fold="${esc(key)}"${open?.has(key) ? " open" : ""}><summary>${esc(g.away.abbr)} at ${esc(g.home.abbr)} · ${esc(when(g.kickoff))}</summary>${opTable(["Player", "Model", "Best price"], rows)}</details>`; };
    return `<section class="smCard wide"><h2>First basket</h2><p class="smLead">The model's fair price beside the best price a book has. Void if the player doesn't start.</p>${coming.map(game).join("")}<p class="smNote">Model is the price that breaks even if its chance is right and the player starts. These aren't picks: on past prices we were about level with the book.</p></section>`;
  }
  function firstRecord(x) {
    const f = x.first_basket; if (!f?.bets) return "";
    const rows = (x.first_basket.marks || Object.keys(f.bets)).filter(k => f.bets[k]).map(k => { const t = f.bets[k]; return opCells(esc(k), [t.n, t.won, units(t.units), rangeText(t.range)]); });
    return `<section class="smCard wide"><h2>First basket</h2>${opTable(["Expected profit at least", "Bets", "Won", "Units", "Likely range"], rows)}<p class="smNote">One unit on each at the opening price. Bets on players who didn't start are refunded and not counted. A range that includes zero doesn't show a profit, and there is no proven edge here.</p></section>`;
  }
  // Did making our lines again after news help? Our miss before and after, beside the books' opener, on the same lines.
  function reworkRecord(x) {
    const w = x.reworked; if (!w?.games) return "";
    const kinds = [["game", "Game lines"], ["props", "Player props"]].filter(([k]) => w.after?.[k]?.graded);
    if (!kinds.length) return "";
    return `<section class="smCard wide"><h2>Updates after news</h2>${opTable(["Average miss", ...kinds.map(([, t]) => t)], [["Model, first", k => n1(w.before?.[k]?.miss?.ours)], ["After the update", k => n1(w.after[k].miss?.ours)], ["Book opener", k => n1(w.after[k].miss?.open)]].map(([name, f]) => opCells(name, kinds.map(([k]) => f(k)))))}<p class="smNote">${w.games} ${w.games === 1 ? "game" : "games"} where the model's lines were made again before any book had them. Lower is better.</p></section>`;
  }
  function openerList(games, view, filter, count, open, now = Date.now(), keep = null) {
    let rows = openerRows(view === "diff" ? games.filter(g => Date.parse(g.kickoff) > now) : games).filter(r => (filter === "game" ? r.market : filter === "props" ? !r.market : true) && (!keep || keep(r)));
    if (view === "moves") rows = rows.filter(r => r.move).sort((a, b) => b.move.size - a.move.size);
    else {   // each player's biggest gap first, then everyone's second, so one player can't fill the top
      const seen = new Map(), nth = new Map(rows.map(r => { const k = r.player || `${r.g.game}-${r.stat}`, n = seen.get(k) || 0; seen.set(k, n + 1); return [r, n]; }));
      rows.sort((a, b) => (a.agree?.state === "one") - (b.agree?.state === "one") || nth.get(a) - nth.get(b));
    }
    const rest = filter === "game" ? [] : [...new Set(games.filter(g => Date.parse(g.kickoff) > now).flatMap(g => g.ours?.rest || []))].sort();
    const real = rows.some(hasPrices);
    const lead = view === "diff" ? "The book openers furthest from the model's, biggest gap first, one line a player before anyone's second. Tap a line to see every book." : "Where the books started and finished, biggest move first. Once a game starts, latest is the close.";
    const shown = rows.slice(0, count), seenBooks = new Set(shown.flatMap(r => r.books.filter(b => b.open).map(b => b.book)));
    const cols = inOrder(seenBooks, bookTitle);
    const colHead = cols.map(k => `<span class="opBkHead">${orderButton(bookTitle(k))}</span>`).join("");
    if (LAYOUT) {
      const notes = [view === "diff" ? "<b>Gap</b> is the model's chance for that side at the book's line minus the book's own chance." : "", view === "diff" && rows.some(r => opCorrected(r, r.best.open) != null) ? "<b>Corrected</b> shrinks that gap to what gaps like it have been worth in past games. It doesn't show a profit." : "", view === "diff" ? `${LAYOUT === "a" ? "<b>Odds to hit</b> is the model's chance at the book's line, with the same chance written as a price." : "The bar is the model's chance at the book's line, and the mark on it is the book's."}` : "Opened to latest: once a game starts, latest is the close.", "<b>Model</b> is the model's own opening line, with its fair price.", view === "diff" && rows.some(r => r.agree) ? "The small tag is about the books' lines right now, and a line where <b>one book alone is off</b> ranks last." : "", `Each book's place holds its opening number, ${view === "diff" ? "with the book furthest from the model outlined and a different line dashed" : "with its latest underneath when it changed"}. An empty place means no opening number is saved for that book on that line. “Early” means the book was up before the model.`, real ? "" : "Book prices have the book's margin taken out for now.", "Times are Eastern."].filter(Boolean).join(" ");
      return `<section class="lrCard">${rows.length ? lineTable({ label: `${view === "diff" ? "Openers, biggest gap first" : "Openers, biggest move first"}, ${plural(rows.length, "row")}`, heads: { gain: view === "diff" ? "Gap" : "Move", began: LAYOUT === "a" && view === "moves" ? "Opened" : "", price: view === "diff" ? "Book opened" : "Latest", hit: LAYOUT === "a" && view === "diff" ? "Odds to hit" : "", model: "Model" }, rows: shown.map(r => opLineRow(r, view, now, cols)), columns: cols.map(bookTitle), wide: view === "moves" }) : `<p class="smNote">${keep ? "Nothing matches these filters." : view === "diff" ? "No book has opened a line on a coming game yet." : "No lines to compare yet."}</p>`}</section>${rows.length > count ? `<button type="button" class="smBack" data-more="${count + 25}">Show more (${rows.length - count} left)</button>` : ""}${rest.length ? `<p class="smNote">No model player props for ${esc(rest.join(", "))} in the last week: they have little left to play for, and most such teams rest their regulars. The model's game lines don't know this.</p>` : ""}${lineNotes(`${view === "diff" ? "Biggest gap first, one line a player before anyone's second. <b>!</b> marks a very large gap: check the news." : "Biggest move first."} Tap a row for every book<span class="lrSwipe">, or swipe the table sideways</span>. These aren't picks, and the model's openers haven't been shown to beat a sportsbook.`, `<p>${notes}</p>`)}`;
    }
    const list = shown.map(r => opRow(r, view, now, cols)).join("").replace(/data-fold="([^"]*)"/g, (m, k) => open?.has(k) ? `${m} open` : m);
    return `<section class="smCard wide"><p class="smLead">${lead}</p>${rows.length ? `<div class="smWideBox"><div class="opGrid" style="--n:${cols.length || 1}"><div class="opHead"><span>Player</span><span class="w">Stat</span><span class="w">O/U</span>${view === "diff" ? `<span>Model</span><span class="n">Book opened</span><span>Gap</span>` : `<span>Model</span><span class="n">Opened</span><span class="n">Latest</span><span class="w">Move</span>`}${colHead}</div>${list}</div></div>${rows.length > count ? `<button type="button" class="smBack" data-more="${count + 25}">Show more (${rows.length - count} left)</button>` : ""}<p class="smNote opBkNote">Each book's column is its opening number, ${view === "diff" ? "with the book furthest from the model outlined" : "with its latest underneath when it changed"}. A dash means no opening number is saved for that book on that line.</p>` : `<p class="smNote">${keep ? "Nothing matches these filters." : view === "diff" ? "No book has opened a line on a coming game yet." : "No lines to compare yet."}</p>`}${rest.length ? `<p class="smNote">No model player props for ${esc(rest.join(", "))} in the last week: they have little left to play for, and most such teams rest their regulars. The model's game lines don't know this.</p>` : ""}<p class="smNote">${view === "diff" ? "<b>Gap</b> is the model's chance for that side at the book's line minus the book's own chance. " : ""}${view === "diff" && rows.some(r => r.agree) ? "The small tag is about the books' lines right now, and a line where <b>one book alone is off</b> ranks last. " : ""}${view === "diff" && rows.some(r => opCorrected(r, r.best.open) != null) ? "<b>Corrected</b> shrinks that gap to what gaps like it have been worth in past games. It doesn't show a profit. " : ""}${real ? "" : "Book prices have the book's margin taken out for now. "}These aren't picks, and the model's openers haven't been shown to beat a sportsbook.</p></section>`;
  }
  // Flat one-unit bets: how many, won and lost, units, and a 95% range that counts a game as one piece of evidence, as openers/record.py does.
  function tallyBets(rows) {
    const by = new Map(), t = { n: rows.length, won: 0, lost: 0, push: 0, units: 0, range: null };
    for (const b of rows) { const u = b.units || 0; t[u > 0 ? "won" : u < 0 ? "lost" : "push"]++; t.units += u; by.set(b.game, (by.get(b.game) || 0) + u); }
    const k = by.size, mean = t.units / k;
    if (k > 1) { const half = 1.96 * Math.sqrt(k / (k - 1) * [...by.values()].reduce((n, v) => n + (v - mean) ** 2, 0)); t.range = [t.units - half, t.units + half]; }
    return t;
  }
  const signedPct = v => `${v < 0 ? "−" : "+"}${(Math.abs(v) * 100).toFixed(1)}%`;
  const n1 = v => v == null ? "—" : v.toFixed(1), units = v => v == null ? "—" : (v > 0.05 ? "+" : v < -.05 ? "−" : "") + Math.abs(v).toFixed(1), rangeText = r => r ? `${units(r[0])} to ${units(r[1])}` : "—";
  const opTable = (head, rows) => `<div class="pvScroll"><table class="smPlays opRecord"><thead><tr>${head.map(t => `<th scope="col">${t}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  const opCells = (name, cells) => `<tr><th scope="row">${name}</th>${cells.map(c => `<td>${c}</td>`).join("")}</tr>`;
  const tallyCells = t => [t.n, `${t.won}–${t.lost}${t.push ? `–${t.push}` : ""}`, units(t.units), rangeText(t.range)], TALLY = ["Bets", "Won–lost", "Units", "Likely range"];
  // The graded bets with at least this much edge: our chance minus the chance the price implies. Voided bets don't count.
  function edgeResults(bets, min, basis = "raw") {
    const key = basis === "corrected" ? "corrected_edge" : "edge", some = bets.filter(b => b.result !== "void" && b.units != null && b[key] != null && b[key] >= min / 100 - 1e-9), props = some.filter(b => b.player), games = some.filter(b => !b.player);
    return `<p class="opEdgeNow"><b>${min ? `${min}% ${basis === "corrected" ? "corrected " : ""}edge or more` : basis === "corrected" ? "Every bet with a corrected edge" : "Every tracked bet"}</b> · ${some.length} ${some.length === 1 ? "bet" : "bets"}</p>${opTable(["", ...TALLY], [["Player props", props], ["Game lines", games]].filter(([name, l]) => basis !== "corrected" || name === "Player props" || l.length).map(([name, l]) => opCells(name, tallyCells(tallyBets(l)))))}${byBook(some)}`;
  }
  // The same bets, by the book each one was tracked at.
  function byBook(bets) {
    const books = [...new Set(bets.map(b => b.book).filter(Boolean))].sort((a, b) => bookTitle(a).localeCompare(bookTitle(b)));
    if (!books.length) return "";
    return `<h3>By book</h3>${opTable(["Book", ...TALLY], books.map(k => { const own = bets.filter(b => b.book === k), t = tallyBets(own); return opCells(esc(bookTitle(k)), tallyCells(new Set(own.map(b => b.game)).size < 5 ? { ...t, range: null } : t)); }))}<p class="smNote">Each bet sits with one book, the one whose opening price promised the most. So this shows where the model's best bets came from, not how good each book's openers were. A range needs five games.</p>`;
  }
  const betText = (stat, bet) => { const [book, side, line, price] = bet, game = stat in OP_GAME && stat !== "TOTAL"; return `${game ? side === "over" ? "Home" : "Away" : SIDE[side]} ${line == null ? "" : stat === "SPREAD" ? signedLine(side === "over" ? line : -line) : line}<small>${odds(price)} ${esc(bookTitle(book))}</small>`; };
  // Each book's opener against the model on the same lines (record.json's by_book, from openers/record.py). Books sell different lines, so only the lead compares them.
  function bookOpeners(x) {
    const list = [...(x.by_book || [])].sort((a, b) => bookTitle(a.book).localeCompare(bookTitle(b.book))), fixed2 = v => v == null ? "—" : `${v > .004 ? "+" : v < -.004 ? "−" : ""}${Math.abs(v).toFixed(2)}`;
    const tables = [["props", "Player props"], ["game", "Game lines"]].map(([k, t]) => { const rows = list.filter(b => b[k]?.graded);
      return rows.length ? `<h3>${t}</h3>${opTable(["Book", "Model miss", "Book’s miss", "Model lead"], rows.map(b => { const v = b[k], [lead, low, high] = v.lead || [];
        return opCells(`${esc(bookTitle(b.book))}<small>${v.graded.toLocaleString("en-US")} ${v.graded === 1 ? "line" : "lines"}, ${v.games} ${v.games === 1 ? "game" : "games"}</small>`, [v.miss?.ours == null ? "—" : v.miss.ours.toFixed(2), v.miss?.open == null ? "—" : v.miss.open.toFixed(2), `${fixed2(lead)}<small>${low == null || high == null ? "" : `${fixed2(low)} to ${fixed2(high)}`}</small>`]); }))}` : ""; }).join("");
    return tables ? `<section class="smCard wide"><h2>Each book’s openers against the model</h2>${tables}<p class="smNote">Miss is how far the line or average was from what happened, on the same lines for both. Lead above zero means the model was closer; the range under it allows for luck, and one that includes zero proves nothing. Books sell different lines, so compare books by lead, not by miss.</p></section>` : "";
  }
  // bets is every graded bet from bets/<month>.json, or null for a record saved without them. names gives "AWY at HOM" for a game id.
  function openerRecord(x, bets = null, edge = 0, names = new Map(), basis = "raw") {
    const fixed = !!bets?.some(b => b.corrected_edge != null), use = fixed ? basis : "raw";
    const bases = fixed ? `<div class="smChips" role="group" aria-label="Which edge">${[["raw", "Raw edge"], ["corrected", "Corrected edge"]].map(([k, t]) => `<button type="button" data-basis="${k}" aria-pressed="${k === use}">${t}</button>`).join("")}</div>` : "";
    const kinds = [["game", "Game lines"], ["props", "Player props"]].map(([k, t]) => [t, x.all?.[k]]).filter(([, v]) => v);
    if (!kinds.some(([, v]) => v.graded)) return `<section class="smCard wide"><p class="smNote">Nothing is graded yet. The record starts when games finish where our lines were saved before the books'.</p></section>`;
    const close = opTable(["", ...kinds.map(([t]) => t)], [["Lines graded", v => v.graded], ["Model average miss", v => n1(v.miss?.ours)], ["Book opener's miss", v => n1(v.miss?.open)], ["Book close's miss", v => n1(v.miss?.close)], ["Lines the books moved", v => v.moved ?? "—"], ["Of those, moved to model", v => v.toward_us == null ? "—" : pct(v.toward_us)]].map(([name, f]) => opCells(name, kinds.map(([, v]) => f(v)))));
    const note = "One unit on each, at the book's opening price. The likely range allows for luck and counts each game as one piece of evidence. A range that includes zero doesn't show a profit.";
    const betting = bets ? `${bases}<label class="opEdge">Smallest edge<input type="range" min="0" max="15" step="1" value="${edge}" data-edge=""></label><div data-edge-out>${edgeResults(bets, edge, use)}</div><p class="smNote">Edge is the model's chance minus the chance the price implies. ${fixed ? "A corrected edge is pulled toward the book's by how our edges held up in past games; only player props have one. " : ""}${note} Trying many settings will turn up one that looks good by luck.</p>`
      : `${kinds.map(([t, v]) => `<h3>${t}</h3>${opTable(["Expected profit at least", ...TALLY], Object.entries(v.bets || {}).map(([mark, b]) => opCells(esc(mark), tallyCells(b))))}`).join("")}<p class="smNote">${note}</p>`;
    const top = x.top, day = top?.days?.filter(d => d.bets?.length).sort((a, b) => b.day.localeCompare(a.day))[0], who = b => `${esc(b.name || names.get(b.game) || "Game line")}<small>${esc(opStat(b.stat))}${b.day ? ` · ${esc(dayName(b.day))}` : ""}</small>`;
    const tops = top ? `<section class="smCard wide"><h2>Each day's top player props</h2>${opTable(["", ...TALLY], ["10", "25"].filter(k => top[k]).map(k => opCells(`Top ${k}`, tallyCells(top[k]))))}${day ? `<details class="smBooksAll"><summary>${esc(dayName(day.day))} list</summary>${opTable(["Player", "Bet", "Units"], day.bets.map(b => opCells(`${b.rank}. ${who(b)}`, [betText(b.stat, b.bet), b.units == null ? "—" : units(b.units)])))}</details>` : ""}<p class="smNote">The biggest expected profits at the opening price, one a player, locked when the day's first game starts.</p></section>` : "";
    const extra = firstRecord(x) + reworkRecord(x);
    const stats = Object.entries(x.stats || {}).filter(([, v]) => v.bets?.["0%"]?.n);
    const latest = (x.bets || []).slice(0, 15).map(b => opCells(who(b), [betText(b.stat, b.bet), units(b.units)]));
    return `<section class="smCard wide"><h2>Us against the books</h2>${close}<p class="smNote">Miss is how far the line or average was from what happened, on average. Lower is better. Only lines the books opened after ours was saved count.</p></section>
    ${bookOpeners(x)}
    <section class="smCard wide"><h2>If we had bet the openers</h2>${betting}</section>${tops}${extra}
    ${stats.length ? `<section class="smCard wide"><h2>By stat</h2>${opTable(["Stat", "Bets", "Units", "Likely range"], stats.map(([s, v]) => opCells(esc(opStat(s)), [v.bets["0%"].n, units(v.bets["0%"].units), rangeText(v.bets["0%"].range)])))}</section>` : ""}
    ${latest.length ? `<section class="smCard wide"><h2>Latest tracked bets</h2>${opTable(["Player or game", "Bet", "Units"], latest)}</section>` : ""}`;
  }
  let graded = [];   // the bets behind the record's slider, so moving it needn't draw the page again
  // Saved openers files already read, kept five minutes so a filter tap redraws at once. A failed read is asked again.
  const openerFiles = new Map();
  function openerFile(league, path) {
    if (!openers) return Promise.resolve(null);
    const key = `${league}/${path}`, had = openerFiles.get(key);
    if (had && Date.now() - had.at < 3e5) return had.file;
    const file = Promise.resolve(openers(league, path)), kept = { at: Date.now(), file }, drop = () => { if (openerFiles.get(key) === kept) openerFiles.delete(key); };
    openerFiles.set(key, kept);
    file.then(d => { if (!d) drop(); }, drop);
    return file;
  }
  // Our openers' record against the books, one of the Record page's lists.
  async function openersRecordHtml() {
    const league = st.league, get = path => openerFile(league, path);
    const [x, ix] = await Promise.all([get("record.json"), get("index.json")]);
    if (!x) return `<section class="smCard wide"><p class="smNote">No openers record yet. It starts once games finish where the model's lines were saved before the books'.</p></section>`;
    const files = await Promise.all((x.bet_files || []).map(get)), whole = files.length && files.every(f => f?.columns && f.bets);
    graded = whole ? files.flatMap(f => f.bets.map(row => Object.fromEntries(f.columns.map((c, i) => [c, row[i]])))) : [];
    const names = new Map((ix?.games || []).map(g => [g.game, `${g.away.abbr} at ${g.home.abbr}`]));
    return (files.length && !whole ? `<p class="smAlert">The list of bets couldn't be loaded, so the edge slider and the book comparison are missing. Reload to try again.</p>` : "") + openerRecord(x, whole ? graded : null, st.edge || 0, names, st.basis);
  }
  // Whether the bets the model flags beat the last price before the game (group H of the openers' log, openers/LOG.md). It is judged
  // once, at 1,000 scored bets from 100 games, and says it is too early until then.
  function closingCard(h) {
    if (!h?.bets) return "";
    const pc = v => `${Math.round(v * 1000) < 0 ? "−" : Math.round(v * 1000) > 0 ? "+" : ""}${Math.abs(v * 100).toFixed(1)}%`, count = n => (+n).toLocaleString("en-US");
    const look = h.look, value = look ? look.value : h.value, range = look ? look.value_range : h.value_range, need = h.need || {};
    const verdict = look ? `<b>Judged at ${count(look.bets)} bets:</b> ${look.beats ? "the flagged bets beat the final price." : "the flagged bets didn't beat the final price."}` : `<b>Too early to judge.</b> It gets judged once, at ${count(need.bets)} scored bets from ${count(need.games)} games.`;
    const bar = (label, n, of) => `<p class="smCloseRow"><span>${label}</span><b>${count(n)} of ${count(of)}</b></p><progress class="smClose" max="${of}" value="${Math.min(n, of)}" aria-label="${label}, ${count(n)} of ${count(of)}"></progress>`;
    return `<section class="smCard"><h2>Did we beat the final price?</h2><p class="smLead">Each bet the model flags is saved at the price when first flagged, then checked against the last price before the game.</p>${
      value == null ? `<p>${count(h.bets)} bets flagged so far, and none scored yet.</p>` : `<p class="smCloseBig"><b>${pc(value)}</b> average worth of a bet at the final price</p>${range ? `<p class="smNote">Luck alone allows anything from ${pc(range[0])} to ${pc(range[1])}.</p>` : ""}${look ? "" : `<p class="smNote">${count(h.value == null ? 0 : (h.bands || []).reduce((n, [, t]) => n + t.beat, 0))} of ${count(h.scored)} beat the final price.</p>`}`
    }${bar("Bets scored", h.scored, need.bets)}${bar("Games", h.games, need.games)}<p>${verdict}</p><p class="smNote">Above zero would mean the bets were better than the final price. It is not money won or lost.</p></section>`;
  }
  // Everything that keeps score, one list at a time.
  const RECORDS = [["picks", "Saved picks"], ["edges", "Results by edge"], ["openers", "Openers vs the books"], ["accuracy", "Model accuracy"]];
  async function recordPage() {
    const view = st.rv || "picks", head = `${titleHtml(`${st.league === "nba" ? "NBA" : "NFL"} Track Record`, "How the simulator's picks, lines and projections have done")}<div class="smBar"><label>Show <select data-choose="rv">${RECORDS.map(([k, t]) => `<option value="${k}"${k === view ? " selected" : ""}>${t}</option>`).join("")}</select></label></div>`;
    if (view === "openers") return { html: head + await openersRecordHtml() };
    if (view === "edges") return { html: `${head}<div class="egHost" data-edges="${st.league}"></div>` };
    if (view === "picks") {
      const main = !document.body?.hasAttribute?.("data-work"), [saved, own] = await Promise.all([get(picksFile("record.json")).catch(() => null), main ? openerFile(st.league, "record.json").catch(() => null) : null]);
      return { html: `${head}<div class="rtHost" data-tape="${st.league}"></div>${savedHtml(saved)}${closingCard(own?.log?.H)}` };
    }
    const x = await get("record.json");
    return { html: head + recordHtml(x), sample: x.sample };
  }
  async function openersHtml() {
    const league = st.league, view = st.opv || "diff";
    const chips = `<div class="smChips" role="group" aria-label="Openers view">${[["diff", "Differences"], ["moves", "Open to close"]].map(([k, t]) => `<button type="button" data-opv="${k}" aria-pressed="${k === view}">${t}</button>`).join("")}<button type="button" data-openrecord="">Record →</button></div>`;
    // The same top line as the Board: league, Market, Game, Team, Over/Under, books and search.
    const want = st.bl || (league === "nba" ? "nba" : "all"), now = Date.now(), games = [];
    let lost = 0, asked = 0;
    await Promise.all((want === "all" ? ["nfl", "nba"] : [want]).map(async lg => {
      const read = path => openerFile(lg, path), ix = await read("index.json");
      const wanted = (ix?.games || []).filter(g => view === "diff" ? Date.parse(g.kickoff) > now : Date.parse(g.kickoff) > now - 3 * 864e5).slice(0, 24);
      // The price files say whether the books agree right now. Only a coming game has one, and the page does without it.
      const files = (await Promise.all(wanted.map(async g => { const [d, c] = await Promise.all([read(g.file), prices && Date.parse(g.kickoff) > now ? prices(lg, g.espn).then(goodPrices, () => null) : null]); return d && c?.agree ? { ...d, agree: c.agree } : d; }))).filter(g => g?.home && g.away);
      const players = view === "diff" && hurt ? await hurt(lg) : null;
      asked += wanted.length; lost += wanted.length - files.length; games.push(...files.map(g => ({ ...(view === "diff" ? stillUp(g, players) : g), lg })));
    }));
    const head = `${titleHtml(want === "all" ? "Openers" : `${want.toUpperCase()} Openers`, "The model's opening lines next to the books'")}${chips}`;
    games.sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff) || a.game.localeCompare(b.game));
    const rows = openerRows(games), stats = [...new Set(rows.map(r => r.stat))], ids = [...new Set(rows.map(r => r.g.game))];
    const clubs = [...new Set(rows.flatMap(r => [r.g.away.abbr, r.g.home.abbr]))].sort(), picked = (saved, list) => saved ? saved.filter(v => list.includes(v)) : list;
    const markets = picked(st.om, stats), played = picked(st.og, ids), teams = picked(st.ot, clubs), sides = picked(st.oo, ["over", "under"]);
    const names = inOrder(new Set(rows.flatMap(r => r.books.filter(b => b.open || b.close).map(b => b.book))), bookTitle);
    const mine = new Set([...myBooks()].filter(k => names.includes(k)));
    // Only my books go in, so the biggest gap is worked out from them.
    const only = books => Object.fromEntries(Object.entries(books || {}).filter(([k]) => mine.has(k)));
    const used = !mine.size ? games : games.map(g => ({ ...g, market: Object.fromEntries(Object.entries(g.market || {}).map(([k, m]) => [k, { ...m, books: only(m.books) }])), props: (g.props || []).map(p => ({ ...p, books: only(p.books) })) }));
    const words = q => q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const keep = q => r => {
      const g = r.g, teamOk = r.market ? teams.includes(g.home.abbr) || teams.includes(g.away.abbr) : teams.includes(r.team);
      // A spread or moneyline has no over or under, so narrowing that filter leaves them out.
      const sideOk = sides.length === 2 || (!r.market || r.stat === "TOTAL") && sides.includes(r.side);
      const text = `${r.name || ""} ${g.away.abbr} ${g.home.abbr} ${g.away.name || ""} ${g.home.name || ""} ${opStat(r.stat)} ${r.stat} ${r.side}`.toLowerCase();
      return markets.includes(r.stat) && played.includes(g.game) && teamOk && sideOk && words(q).every(w => text.includes(w));
    };
    const narrowed = q => mine.size || words(q).length || [st.om, st.og, st.ot, st.oo].some(Boolean);
    const chip = (k, t) => `<button type="button" data-bl="${k}" aria-pressed="${k === want}">${t}</button>`;
    const lists = { om: ["Market", stats.map(v => [v, opStat(v)]), markets], og: ["Game", ids.map(id => { const g = games.find(x => x.game === id); return [id, `${g.away.abbr} at ${g.home.abbr}`]; }), played], ot: ["Team", clubs.map(v => [v, v]), teams], oo: ["Over/Under", [["over", "Over"], ["under", "Under"]], sides] };
    const bookRow = names.length > 1 ? `<div class="smChips smBooks" role="group" aria-label="Sportsbooks"><span>Books</span>${[["", "All"], ...names.map(k => [k, bookTitle(k)])].map(([k, name]) => `<button type="button" ${k ? orderAttr(name) : ""} data-mybook="${esc(k)}" aria-pressed="${k ? mine.has(k) : !mine.size}">${k ? badgeFor(name) : name}</button>`).join("")}</div>` : "";
    const filters = filterBar([["all", "All"], ["nfl", "NFL"], ["nba", "NBA"]].map(([k, t]) => chip(k, t)).join(""), lists);
    const late = used.filter(g => g.ours?.early || g.ours?.props_early).length;
    const behind = late ? `<p class="smAlert">The books had lines up before the model on ${late === games.length ? "these games" : `${late} of these ${games.length} games`}. Those don't count in the record.</p>` : "";
    boardRows = q => openerList(used, view, "all", st.opn || (LAYOUT === "b" && !WIDE?.matches ? 15 : 25), st.open, now, narrowed(q) ? keep(q) : null) + (view === "diff" ? goneNote(used.filter(g => played.includes(g.game))) + firstCard(used.filter(g => played.includes(g.game)), st.open, now) : "");
    const body = games.length ? `<div data-rows>${boardRows(st.q || "")}</div>` : `<section class="smCard wide"><p class="smNote">No openers saved yet. The model's lines show up here once the first ones are saved.</p></section>`;
    if (LAYOUT) {
      const bar = lineBar({ views: ["opv", view, [["diff", "Differences"], ["moves", "Open to close"]], "Openers view"], leagues: ["bl", want, [["all", "All"], ["nfl", "NFL"], ["nba", "NBA"]], "League"], lists, books: names.map(k => [k, bookTitle(k), mine.has(k)]), extra: `<button type="button" class="lrDrop" data-openrecord="">Record →</button>`, dirty: !!(narrowed(st.q || "") || want !== "all") });
      return `<h1 class="smSr">${want === "all" ? "Openers" : `${want.toUpperCase()} Openers`}</h1>${bar}<p class="smAge"><span class="w">The model's opening lines next to the books'</span>${late ? `<span class="w"> · </span>The books were up first on ${late === games.length ? "these games" : `${late} of these ${games.length} games`}, which don't count in the record` : ""}</p>${lost ? `<p class="smAlert">${lost} of ${asked} games couldn't be loaded.</p>` : ""}${body}${lineSwitch()}`;
    }
    return head + filters + bookRow + (lost ? `<p class="smAlert">${lost} of ${asked} games couldn't be loaded.</p>` : "") + behind + body;
  }

  // ---------- what if: any two teams ----------
  // The page where players can be ruled in or out (whatif-page.js), for a league whose own script is loaded.
  const whatifFor = league => typeof WhatifPage === "undefined" ? null : league === "nba" ? typeof WhatifNba === "undefined" ? null : WhatifNba : typeof WhatifNfl === "undefined" ? null : WhatifNfl;
  function mountWhatif(el) {
    const league = st.league, code = abbr => league === "nfl" ? ({ LAR: "LA", WSH: "WAS" })[abbr] || abbr : abbr;
    // The games still to come, with each team's days of rest and the line on the site's schedule.
    const games = () => {
      const all = schedule(league), last = (abbr, at) => Math.max(...all.filter(g => [g.home.abbr, g.away.abbr].includes(abbr)).map(g => Date.parse(g.startUtc)).filter(t => t < at));
      return all.filter(g => Date.parse(g.startUtc) > Date.now()).map(g => {
        const start = Date.parse(g.startUtc), home = g.odds && typeof fmtSpreadPair === "function" ? fmtSpreadPair(g).home : null, total = Number(g.odds?.ou);
        return { id: String(g.id), start, away: code(g.away.abbr), home: code(g.home.abbr), neutral: !!g.neutral, get rest() { return [g.home, g.away].map(t => Math.min(9, (start - last(t.abbr, start)) / 864e5)); },
          book: { spread: home === "PK" ? 0 : home && home !== "—" ? Number(home) : null, total: total > 0 ? total : null } };
      });
    };
    const colors = {}, club = c => ({ abbr: league === "nfl" ? ({ LA: "LAR", WAS: "WSH" })[c] || c : c, color: colors[c], ...(league === "nfl" ? { name: NFL_CLUBS[c] } : {}) });
    for (const g of schedule(league)) for (const t of [g.away, g.home]) colors[code(t.abbr)] = t.color;
    return WhatifPage.mount(el, {
      engine: whatifFor(league), get, pair: [st.wa, st.wh], neutral: st.wn, games, club, fairPrice, pct, badge, small, when,
      changed: (wa, wh, wn, first) => { const before = hash(); Object.assign(st, { wa, wh, wn }); if (!first && hash() !== before) changed?.(hash()); },
    });
  }
  function whatifHtml() {
    const top = titleHtml("Build a Line", `Your own openers for any ${st.league.toUpperCase()} game`);
    if (!whatifFor(st.league)) return `${top}<p class="smNote" role="status">This page couldn't load. Reload it and try again.</p>`;
    return `${top}<label class="smPick wiLeague">League <select data-wleague>${["nfl", "nba"].map(k => `<option value="${k}" ${k === st.league ? "selected" : ""}>${k.toUpperCase()}</option>`).join("")}</select></label><div data-whatif></div>`;
  }

  // The page that asks "if this happens, what else moves?" (script-page.js). It plays the game in the browser, so it needs both engines.
  // Under the new look Game script lives in the Bet desk section, beside the slip check that prices what it builds.
  const scriptAtDesk = () => typeof TAPE !== "undefined" && TAPE;
  const scriptFor = () => typeof ScriptPage !== "undefined" && typeof ScriptCore !== "undefined" && typeof SimEngine !== "undefined" && typeof NbaEngine !== "undefined";
  async function mountScript(el) {
    const league = st.league, index = await get("index.json");
    if (!el.isConnected) return;
    ScriptPage.mount(el, { league, index, price: scriptAtDesk() ? priceAtDesk : null, game: st.sg, legs: st.sl, get, split, betAt, odds, pct, when, label, small, boxOf, booksFor, bestAt, isPrice, implied, pays,
      prices: espn => prices ? prices(league, espn).then(goodPrices, () => null) : null,
      changed: (sg, sl) => { const before = hash(); Object.assign(st, { sg, sl: [...sl] }); if (hash() !== before) changed?.(hash()); } });
  }
  const scriptHtml = () => `${titleHtml("Game script", "Pick what happens in a game. See which player lines move.")}${scriptFor() ? `<div data-script></div>` : `<p class="smNote" role="status">This page couldn't load. Reload it and try again.</p>`}`;

  // ---------- routing ----------
  // #sim, #sim/2026-wk17 (a week), #sim/plays, #sim/plays/2026-12-25 (a day), #sim/record, #sim/<game>/<tab> and #sim/<game>/player/<id>/<stat>
  // NBA pages have #sim/nba, #sim/nba/2026-12-26 (a day), #sim/nba/plays and #sim/nba/record. An NBA game's id starts with nba-, so its links look like the NFL's.
  function hash() { const e = encodeURIComponent, home = st.league === "nba" ? "#sim/nba" : "#sim"; return st.top === "lists" ? `${home}/${st.day ? "plays/" + st.day : "lists"}` : st.top === "openers" ? `${home}/openers${st.opv && st.opv !== "diff" ? "/" + st.opv : ""}` : st.top === "whatif" ? `${home}/whatif${st.wa && st.wh ? `/${st.wa}/${st.wh}${st.wn ? "/neutral" : ""}` : ""}`  : st.top === "script" ? `${home}/script${st.sg ? `/${e(st.sg)}${st.sl?.length ? "/" + st.sl.map(e).join(",") : ""}` : ""}` : st.top === "record" ? `${home}/record${st.rv && st.rv !== "picks" ? "/" + st.rv : ""}` : st.top !== "games" ? `${home}/${st.top}${["plays", "matchups"].includes(st.top) && st.day ? "/" + st.day : ""}` : !st.game ? st.slot && st.slot !== nowSlot ? `${home}/${st.slot}` : home : st.player ? `#sim/${e(st.game)}/player/${e(st.player)}${st.stat ? "/" + st.stat : ""}` : `#sim/${e(st.game)}/${st.tab}`; }
  const isClub = (league, c) => league === "nba" ? /^[A-Z]{2,4}$/.test(c || "") : !!NFL_CLUBS[c];
  function readHash(h) {
    const p = String(h || "").split("/").slice(1).map(v => { try { return decodeURIComponent(v); } catch { return ""; } });
    const league = /^nba(-|$)/.test(p[0] || "") ? "nba" : "nfl";
    if (p[0] === "nba") p.shift();
    if (p[0] === "record") return { league, top: p[0], ...(["edges", "openers", "accuracy"].includes(p[1]) ? { rv: p[1] } : {}) };
    if (p[0] === "lists") return { league, top: p[0] };
    if (p[0] === "whatif") return { league, top: p[0], wa: isClub(league, p[1]) ? p[1] : null, wh: isClub(league, p[2]) ? p[2] : null, wn: p[3] === "neutral" };
    if (p[0] === "script") return { league, top: p[0], sg: p[1] || null, sl: p[2] ? p[2].split(",").filter(Boolean).slice(0, 6) : [] };
    if (p[0] === "openers") return p[1] === "record" ? { league, top: "record", rv: "openers" } : { league, top: p[0], opv: p[1] === "moves" ? p[1] : "diff" };
    if (p[0] === "plays") return { league, top: p[0], day: /^\d{4}-\d\d-\d\d$/.test(p[1] || "") ? p[1] : null };
    if (p[0] === "matchups") return { league, top: p[0], day: SLOT.test(p[1] || "") ? p[1] : null };
    if (!p[0]) return { league, top: "games", game: null, player: null };
    if (SLOT.test(p[0])) return { league, top: "games", game: null, player: null, slot: p[0] };
    if (p[1] === "player") return { league, top: "games", game: p[0], tab: "box", player: p[2] || null, stat: STAT[p[3]] ? p[3] : null };
    return { league, top: "games", game: p[0], tab: TABS.some(t => t[0] === p[1]) || HUB.includes(p[1]) ? p[1] : "game", player: null, stat: null };
  }
  // shared: opens a tab of the game's preview, when this page is one tab of it.
  let turn = 0, shared = null, inHub = false;
  const HUB = ["charts", "box", "play"], hubNow = () => ["yours", "replay", "play"].includes(st.tab) ? "play" : st.tab === "box" ? "box" : "charts";
  // The Play it tab: a game of your own, and under it the saved ones until you have played.
  async function hubPlay(d, row) {
    const one = mine(d).show === "one", saved = row.replay && !one ? await get(row.replay).catch(() => null) : null;
    return `${yoursHtml(d)}${one && row.replay ? `<button type="button" class="smBack" data-saved>Watch a saved simulation instead</button>` : ""}${saved ? `<h2 class="gap">Saved simulations</h2>${replayHtml(d, saved, row.replay)}` : ""}`;
  }
  async function draw({ top = false } = {}) {
    const mine = ++turn;
    if (!["replay", "yours", "play"].includes(st.tab) || st.player || st.top !== "games") stop();
    let head = "", body, sample = false;
    shared = null; watched = []; priced = new Map(); if (!st.game || st.top !== "games") inHub = false;
    if (!root.firstChild) root.innerHTML = `${st.game && st.top === "games" ? "" : topBar()}<p class="smNote" role="status">Loading…</p>`;
    charts.clear();
    let shown = null, late = null;
    try {
      if (st.top === "record") { const r = await recordPage(); body = r.html; sample = r.sample; }
      else if (st.top === "openers") body = await openersHtml();
      else if (st.top === "whatif") body = whatifHtml();
      else if (st.top === "script") body = scriptHtml();
      else if (onBoard()) ({ html: body, sample, late } = await boardHtml());
      else if (st.top === "plays" || st.top === "lists") { const ix = await get("index.json"); sample = ix.sample; body = await playsHtml(ix); }
      else if (st.top === "matchups") { const ix = await get("index.json"); sample = ix.sample; body = await matchupsPage(ix); }
      else {
        const ix = await get("index.json"), row = st.game ? await findRow(ix, st.game) : null; sample = ix.sample;
        if (row) st.slot = slotOf(row);   // so "All games" goes back to its week or day
        if (!st.game) { body = await gamesHtml(ix); refresh(); }
        else if (!row) body = `<button type="button" class="smBack" data-top="games">← All games</button><p class="smNote">That game isn't simulated.</p>`;
        else {
          // A finished game has a report. Until then the page is the projection alone.
          const over = Date.parse(row.kickoff) + 54e5 < Date.now() ? (await get("reports/index.json").catch(() => null))?.games.find(g => g.game === st.game) : null, rep = over ? await get(over.file).catch(() => null) : null, tab = st.tab === "report" && !rep ? "game" : rep && ["yours", "replay", "play"].includes(st.tab) ? "report" : ["charts", "play"].includes(st.tab) ? "game" : st.tab;   // a finished game has nothing left to play
          const wants = firstTd && st.league === "nfl" && !ix.sample && (st.player || tab === "game"), [file, first, costs] = await Promise.all([get(row.file), wants ? firstTd.find(row).catch(() => null) : null, st.player || ["game", "box"].includes(tab) ? priceFor(ix, row) : null]), d = current(file, costs), m = d.meta; sample = d.sample; shown = d;
          // A finished game may have no report yet, so the score comes from the site's schedule.
          let result = null;
          if (!rep && !st.player && Date.now() > Date.parse(m.kickoff)) {
            const g = schedule(st.league).find(g => String(g.id) === String(m.espn));
            if (g && scores) await scores(st.league, [g]).catch(() => {});
            const real = g && fromSchedule(g, st.league);
            if (real?.final) result = real;
          }
          const verdict = result && !tied(result) ? rightWinner(row, result) ? "hit" : "miss" : "";
          const late = rep || result ? "" : Date.now() > Date.parse(m.kickoff) ? "This game has started. The projection was made before it began and doesn't change." : Date.now() - Date.parse(m.as_of) > 36e5 * 30 ? "This run is more than a day old, so check for injury news." : "";
          shared = !st.player && !rep && hub ? hub(st.league, m.espn) : null;
          inHub = !!shared;
          if (!shared && !st.player && HUB.includes(st.tab)) st.tab = st.tab === "box" ? "box" : "game";   // the game has started since
          head = st.player ? "" : shared ? `${shared.hero}${shared.row(hubNow())}${late ? `<p class="smAlert">${late}</p>` : ""}` : `<button type="button" class="smBack" data-top="games">← All games</button><div class="smHead game">${badge(m.away)}<div><h1>${esc(m.away.name)} at ${esc(m.home.name)}</h1><p>${esc(when(m.kickoff))}${m.venue ? " · " + esc(m.venue) : ""}</p>${rep ? `<p class="smFinalScore"><b>Final${rep.final.overtime ? " in overtime" : ""}: ${esc(finals(rep))}</b></p>` : result ? `<p class="smFinalScore"><b>Final${/OT/.test(result.text) ? " in overtime" : ""}: ${esc(finals({ away: m.away, home: m.home, final: { away: result.away.score, home: result.home.score } }))}</b> <span class="${verdict}">${{ hit: "✓ Right winner", miss: "✗ Wrong winner" }[verdict] || "Tie"}</span></p>` : ""}</div>${badge(m.home)}</div>${result && ["game", "why"].includes(tab) ? `<p class="smAlert">This is the projection from before the game, and it doesn't change.</p>` : ""}${rep && ["game", "why"].includes(tab) ? `<p class="smAlert">This is the projection from before the game, and it doesn't change. The model report shows how it did.</p>` : ""}${late ? `<p class="smAlert">${late}</p>` : ""}<div class="smTabs" role="group" aria-label="Game views">${TABS.filter(([k]) => k === "report" ? rep : k === "yours" ? !rep && canRun(d) : k !== "replay" || !rep && (row.replay || row.replay || !isNba(m) && Date.now() < Date.parse(m.kickoff))).map(([k, t]) => `<button type="button" data-tab="${k}" ${tab === k ? 'aria-current="page"' : ""}>${t}</button>`).join("")}</div>`;
          const vs = Date.now() < Date.parse(m.kickoff) && (st.player || tab === "game") ? await matchupFile().catch(() => null) : null;
          const holds = Date.now() < Date.parse(m.kickoff) ? await holdsFor([d]) : undefined;
          body = shared ? hubNow() === "play" ? await hubPlay(d, row) : hubNow() === "box" ? boxHtml(d, rep) + `<div class="smGrid smUnder">${aboveCard([d], stamp(m), new Map([[m.game, costs]]), null, holds)}</div>` : `${gameHtml(d, first, rep)}<h2 class="gap">Why the model lands here</h2>${whyHtml(d)}` : st.player ? playerHtml(d, first, rep, costs, vs) : tab === "report" ? reportHtml(rep, d) : tab === "replay" ? !row.replay ? `<p class="smNote">${Date.now() < Date.parse(m.kickoff) ? "The replay for this game isn't ready yet." : "Replays are kept for a few days after a game."} The other tabs are up to date.</p>` : replayHtml(d, await get(row.replay), row.replay) : tab === "box" ? boxHtml(d, rep) : tab === "why" ? whyHtml(d) : tab === "yours" ? yoursHtml(d) : gameHtml(d, first, rep, costs, vs, holds);
        }
      }
    } catch (e) {
      // The file arrived but this script can't draw it, which happens when the site was updated while the page was open or cached.
      if (!e.missing && mine === turn && renew?.()) return;
      body = `${LAYOUT && st.top === "matchups" ? matchupsBar(null) : ""}<p class="smNote" role="status">${e.missing ? `Couldn't load the simulator's results. ${esc(e.message || "")}` : "This page couldn't show these results. The site may have been updated, so reload the page."} <button type="button" class="smBack" data-retry>Try again</button></p>`;
    }
    if (mine !== turn) return;
    const focus = document.activeElement && root.contains(document.activeElement) ? Object.entries(document.activeElement.dataset)[0] : null;
    // The Books row stays where the reader scrolled it.
    const booksAt = root.querySelector(".smBooks")?.scrollLeft || 0, wideAt = root.querySelector(".smWideBox")?.scrollLeft || 0, stripAt = root.querySelector("thead .lrStrip")?.scrollLeft || 0;
    root.innerHTML = `${st.game && st.top === "games" ? "" : topBar()}${sampleBar(sample)}${head}${body}<p class="smNote smEnd">Every number is a chance or a range from simulated games, not a sure thing. Data: ${onBoard() ? "nflverse, SportsDataverse (CC BY 4.0), FTN Data, ESPN, DraftKings, Open-Meteo" : st.league === "nba" ? `<a href="https://sportsdataverse.org" rel="noopener">SportsDataverse</a> (CC BY 4.0), ESPN, DraftKings` : "nflverse, FTN Data, ESPN, Open-Meteo"}.</p>`;
    if (focus) root.querySelector(`[data-${focus[0]}="${CSS.escape(focus[1])}"]`)?.focus({ preventScroll: true });
    const edges = root.querySelector("[data-edges]");
    if (edges) globalThis.EdgesPage?.mount(edges, edges.dataset.edges, get);
    const tape = root.querySelector("[data-tape]");
    if (tape) globalThis.TapePage?.mount(tape, tape.dataset.tape, get, STAT);
    const what = root.querySelector("[data-whatif]");
    if (what) mountWhatif(what);
    const script = root.querySelector("[data-script]");
    if (script) mountScript(script).catch(() => { if (script.isConnected) script.innerHTML = `<p class="smAlert" role="status">The games couldn't be loaded. Reload the page and try again.</p>`; });
    say(root.querySelector("[data-say]")?.dataset.say);
    const slot = shown && root.querySelector("[data-news]");
    if (slot) news?.(slot, shown);
    if (st.game && st.top === "games" && !st.player && !shared) globalThis.jumpBar?.(root);
    if (inHub) onHub?.();
    drawDays(); drawMoves();
    try { paint(); drawReplay(); } catch (e) { if (!renew?.()) throw e; return; }
    for (const b of root.querySelectorAll(":is(.smChips:not(.smBooks),.smSlots) [aria-pressed=true], .smTabs.main [aria-current=page], .gameTabs.one [aria-current=page]")) b.parentNode.scrollLeft = b.offsetLeft - b.parentNode.offsetLeft - 40;
    const bookRow = root.querySelector(".smBooks");
    if (bookRow) bookRow.scrollLeft = booksAt;
    const wideBox = root.querySelector(".smWideBox");
    if (wideBox) wideBox.scrollLeft = wideAt;
    const strip_ = root.querySelector("thead .lrStrip");
    if (strip_) strip_.scrollLeft = stripAt;
    if (top) window.scrollTo(0, 0);
    late?.(mine);
  }
  // A screen reader hears what a sort or filter did. The box stays outside the page, which is rebuilt on every change.
  function say(text) {
    const box = document.getElementById("smSay") || Object.assign(document.body.appendChild(document.createElement("div")), { id: "smSay", className: "smSr" });
    box.setAttribute("role", "status");
    if (text && box.textContent !== text) box.textContent = text;
  }
  function go(next, top = true) {
    const before = hash(), was = { ...st };
    Object.assign(st, next);
    // Tabs of one game's page replace each other in history, so Back leaves the game.
    if (hash() !== before) changed?.(hash(), was.top === "games" && st.top === "games" && !!was.game && was.game === st.game && !was.player && !st.player);
    return draw({ top });
  }

  const viewShut = () => st.menu === "vw" ? { menu: null } : {};   // a phone's list of views takes one pick, so it closes
  function onClick(e) {
    const b = e.target.closest("button");
    // Anywhere on a Board row opens its books, not only the name or the price.
    if (!b) { if (e.target.closest("a")) return; const tr = e.target.closest("tr[data-open]"); if (tr && root.contains(tr)) go({ row: st.row === tr.dataset.open ? null : tr.dataset.open }, false); return; }
    if (!root.contains(b)) return;
    const d = b.dataset;
    if (d.league) go({ ...(st.top === "whatif" ? { top: "games" } : {}), league: d.league, wa: null, wh: null, wn: false, sg: null, sl: [], game: null, player: null, tab: "game", record: "all", prop: "all", day: null, slot: null, where: "all", team: "all", sure: "all", opn: 25 });
    else if (d.slot || d.step) go({ slot: d.slot || d.step }, false);
    else if (d.hub) HUB.includes(d.hub) ? go({ tab: d.hub }) : shared?.(d.hub);
    else if (d.side) shared?.team(+d.side);
    else if ("saved" in d) { own.get(st.game).show = null; st.at = 0; go({ tab: "play" }); }
    else if (d.top) go({ top: d.top, menu: null, game: null, player: null, tab: "game", day: null, at: 0, sim: 0 });
    else if (d.preset) go({ preset: d.preset, row: null, bn: 40, ...viewShut() }, false);
    else if (d.bl) go({ bl: d.bl, league: d.bl === "nba" ? "nba" : "nfl", prop: "all", bm: null, bg: null, bt: null, bo: null, menu: null, row: null, bn: 40 }, false);
    else if (d.board) go({ bn: +d.board }, false);
    else if ("reset" in d) { keepBooks([]); go({ bl: "all", league: "nfl", bm: null, bg: null, bt: null, bo: null, om: null, og: null, ot: null, oo: null, opn: 25, q: "", menu: null, preset: "edges", sort: "edge", row: null, bn: 40 }, false); }
    else if (d.menu) go({ menu: st.menu === d.menu ? null : d.menu }, false);
    else if (d.all || d.none) go({ [d.all || d.none]: d.all ? null : [], row: null, bn: 40 }, false);
    else if (d.tick) { const on = [...root.querySelectorAll(`.smMenu [data-tick][data-in="${d.in}"]`)].filter(x => (x.getAttribute("aria-pressed") === "true") !== (x === b)), every = root.querySelectorAll(`.smMenu [data-tick][data-in="${d.in}"]`).length; go({ [d.in]: on.length === every ? null : on.map(x => x.dataset.tick), row: null, bn: 40 }, false); }
    else if (d.slant) go({ slant: d.slant, ...viewShut() }, false);
    else if (d.game) go({ game: d.game, tab: d.open || "game", player: null, at: 0, sim: 0, target: "margin" });
    else if (d.tab) { if (d.tab !== st.tab) stop(); go({ tab: d.tab, player: null }); }
    else if (d.run) get("index.json").then(ix => findRow(ix, st.game)).then(row => get(row.file)).then(x => runOwn(x, +d.run)).catch(() => draw());
    else if (d.mode) go({ mode: d.mode }, false);
    else if (d.prop) go({ prop: d.prop }, false);
    else if (d.basis) go({ basis: d.basis }, false);
    else if (d.sort) go({ sort: d.sort }, false);
    else if ("mybook" in d) { const keys = myBooks(); if (!d.mybook) keys.clear(); else if (!keys.delete(d.mybook)) keys.add(d.mybook); keepBooks([...keys]); go({ bn: 40 }, false); }
    else if (d.row) go({ row: st.row === d.row ? null : d.row }, false);
    else if (d.opv) go({ opv: d.opv, opn: 25, ...viewShut() }, false);
    else if ("openrecord" in d) go({ top: "record", rv: "openers" });
    else if ("swap" in d) go({ wa: st.wh, wh: st.wa }, false);
    else if (d.field) go({ wn: d.field === "neutral" }, false);
    else if (d.opm) go({ opm: d.opm, opn: 25 }, false);
    else if (d.more) go({ opn: +d.more }, false);
    else if (d.list) go({ list: d.list }, false);
    else if (d.day) go({ day: d.day }, false);
    else if (d.player) go({ ...(d.lg ? { league: d.lg } : {}), ...(d.in ? { game: d.in, top: "games", tab: "box" } : {}), player: d.player, stat: d.stat || null, line: null });
    else if ("back" in d) go({ player: null, tab: "box", line: null });
    else if (d.pick) go({ stat: d.pick, line: null }, false);
    else if (d.line) go({ line: +d.line }, false);
    else if ("retry" in d) draw();
    else if (d.feature || "random" in d) get(rp.file).then(r => { stop(); let i = d.feature ? r.featured[d.feature] : st.sim; while (!d.feature && (i === st.sim || Object.values(r.featured).includes(i))) i = Math.floor(Math.random() * r.sims.length); go({ sim: i, at: 0 }, false); });
    else if ("play" in d) { if (timer) { stop(); drawReplay(); } else { if (st.at >= rp.plays.length - 1) st.at = 0; run(); drawReplay(); } }
    else if (d.go) { const m = d.go.match(/^drive(-?1)$/), k = rp.drives.indexOf(rp.of.get(st.at)); m ? goTo(rp.drives[k + +m[1]]?.plays[0].i ?? (+m[1] > 0 ? rp.plays.length - 1 : 0), false) : goTo(st.at + +d.go); }
    else if (d.drive) goTo(+d.drive, false);
  }
  function onInput(e) {
    const t = e.target, d = t.dataset;
    if ("search" in d) { st.q = t.value; const box = root.querySelector("[data-rows]"); if (box && boardRows) { box.innerHTML = boardRows(st.q); drawDays(); drawMoves(); } }
    else if ("seek" in d) goTo(+t.value, false);
    else if ("edge" in d) { st.edge = +t.value; root.querySelector("[data-edge-out]").innerHTML = edgeResults(graded, st.edge, st.basis); }
    else if (e.type !== "change") return;
    else if ("target" in d) go({ target: t.value }, false);
    else if ("record" in d) go({ record: t.value }, false);
    else if ("club" in d) go(d.club === "away" ? { wa: t.value, wh: t.value === st.wh ? st.wa : st.wh } : { wh: t.value, wa: t.value === st.wa ? st.wh : st.wa }, false);
    else if ("wleague" in d) go({ league: t.value, wa: null, wh: null, wn: false });
    else if ("choose" in d) go({ [d.choose]: t.value }, false);
    else if ("speed" in d) { st.speed = +t.value; if (timer) run(); }
    else if (t.id === "smLine") { const v = parseFloat(t.value); go({ line: Number.isFinite(v) && v >= 0 ? Math.round(v * 2) / 2 : null }, false); }
  }
  // One tooltip for every chart. Tapping works like hovering.
  function onPoint(e) {
    const box = document.getElementById("smTip") || Object.assign(document.body.appendChild(document.createElement("div")), { id: "smTip" }), el = e.type === "pointerleave" ? null : e.target.closest?.("[data-tip]");
    for (const x of root.querySelectorAll(".lit")) if (x !== el) x.classList.remove("lit");
    if (!el) { box.hidden = true; return; }
    el.classList.add("lit");
    box.replaceChildren(...el.dataset.tip.split("|").filter(Boolean).map((t, i) => Object.assign(document.createElement(i ? "span" : "b"), { textContent: t })));
    box.hidden = false;
    const x = clamp(e.clientX - box.offsetWidth / 2, 8, innerWidth - box.offsetWidth - 8), y = e.clientY - box.offsetHeight - 16;
    box.style.transform = `translate(${x}px,${y < 8 ? e.clientY + 20 : y}px)`;
  }
  // load(path) returns the parsed file for a path inside data/sim. onChange(hash) lets the host update the address bar.
  // renew() (optional) gets the newest page when this one can't draw a file. It returns false if that was just tried.
  // news(slot, game file) (optional) puts News & Updates on the page of one coming game.
  // firstTd (optional) brings the First TD numbers: find(row of index.json), section(found, game file) and player(found, id).
  // prices(league, espn id) (optional) brings the coming game's price file from oddsdb/publish.py, or null.
  // day(league, espn id) (optional) brings the file of how that game's lines moved since they opened, or null.
  // hold(league, meta of a game file) (optional) says when that projection is behind the betting line (hold.js), or null.
  // schedule(league) (optional) returns the site's games of a league, and scores(league, games) brings their results up to date.
  function mount(element, options) {
    schedule = options.schedule || (() => []); scores = options.scores || null;
    root = element; load = options.load; hub = options.hub || null; onHub = options.onHub || null; gameLog = options.log || null; holding = options.hold || null; changed = options.onChange; renew = options.renew || null; firstTd = options.firstTd || null; news = options.news || null; openers = options.openers || null; hurt = options.hurt || null; dayLine = options.day || null; prices = options.prices || null; root.classList.add("sim");
    let dragged = null;
    const orderAt = e => e.target.closest?.("[data-bkorder]");
    root.addEventListener("dragstart", e => { const x = orderAt(e); if (!x) return; dragged = x.dataset.bkorder; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", dragged); });
    root.addEventListener("dragover", e => { if (dragged && orderAt(e)) e.preventDefault(); });
    root.addEventListener("drop", e => { const x = orderAt(e); if (!dragged || !x) return; e.preventDefault(); const box = x.getBoundingClientRect(); moveBook(dragged, x.dataset.bkorder, e.clientX > box.left + box.width / 2); dragged = null; });
    root.addEventListener("dragend", () => { dragged = null; });
    root.addEventListener("keydown", e => {
      const x = orderAt(e), step = e.key === "ArrowLeft" ? -1 : e.key === "ArrowRight" ? 1 : 0;
      if (!x || !step || e.altKey || e.ctrlKey || e.metaKey) return;
      const name = x.dataset.bkorder, row = x.closest("thead tr, .opHead, .smBooks, .lrGroup"), list = [...row.querySelectorAll("[data-bkorder]")], next = list[list.indexOf(x) + step];
      e.preventDefault();
      if (next) moveBook(name, next.dataset.bkorder, step > 0)?.then(() => root.querySelector(`${row.matches(".smBooks") ? ".smBooks " : row.matches(".opHead") ? ".opHead " : row.matches(".lrGroup") ? ".lrGroup " : "thead "}[data-bkorder="${CSS.escape(name)}"]`)?.focus());
    });
    root.addEventListener("click", onClick); root.addEventListener("error", e => { if (e.target.matches?.(".smLogo img")) e.target.remove(); }, true); root.addEventListener("input", onInput); root.addEventListener("change", onInput);
    // Layout b: on a computer every row's strip of books follows the one being scrolled, so the columns stay under their logos.
    root.addEventListener("scroll", e => { const x = e.target; if (x.classList?.contains("lrStrip") && WIDE?.matches) for (const y of root.querySelectorAll(".lrStrip")) if (y !== x && y.scrollLeft !== x.scrollLeft) y.scrollLeft = x.scrollLeft; }, true);
    root.addEventListener("pointermove", onPoint); root.addEventListener("pointerdown", onPoint); root.addEventListener("pointerleave", onPoint);
    root.addEventListener("toggle", e => { const k = e.target.dataset?.fold; if (k) st.open[e.target.open ? "add" : "delete"](k); if (e.target.open && e.target.querySelector("[data-linefor]")) drawDays(); }, true);
    addEventListener("scroll", () => { const t = document.getElementById("smTip"); if (t) t.hidden = true; }, { passive: true });
    let wide = 0; resize = new ResizeObserver(() => { if (root.clientWidth && root.clientWidth !== wide) { wide = root.clientWidth; paint(); drawReplay(); drawDays(); } }); resize.observe(root);
    st = { ...fresh(), ...readHash(options.hash) };
    return draw();
  }
  const show = h => { st = { ...st, line: null, slot: null, rv: null, ...readHash(h) }; return draw({ top: true }); };
  const KINDS = { RUN, PASS, SACK, PUNT, FIELD_GOAL, KICKOFF, PENALTY, COMPLETE, INCOMPLETE, INTERCEPTED, FUMBLE_LOST, GOOD, TOUCHDOWN, DEFENSIVE_TOUCHDOWN, THREE, SAFETY };
  return { top: () => st?.top, inGame: () => inHub, enter: () => { inHub = true; }, outHtml, playHtml, topOut, list: () => st?.top === "games" && !st.game, KINDS, behind, slotsOf, slotOf, fromSchedule, gameRow, refresh, absentCard, stakesCard, profileCard, scoreTile, hoopPlays, hoopJoin, hoopText, hoopBox, stretches, court, turnover, mount, show, hash, readHash, split, betAt, odds, implied, pays, gain, isPrice, topPrice, against, leaders, gaps, matchups, varied, matchupRecord, matchupCard, playerMatchup, savedPicks, gapsCard, dayDone, doneHtml, daysBefore, savedHtml, edges, oddsHtml, playersHtml, scorersHtml, bookLinesHtml, openerRows, stillUp, goneNote, openerList, dayPoints, daySaid, dayHtml, openerRecord, firstCard, edgeResults, tallyBets, current, booksFor, bestAt, newsOf, gameNews, agreeOf, agreeTag, agreeNote, staleOf, staleTag, staleNote, layoutFor, goodPrices, yesOnly, booksTable, playerLines, teamLines, pricesCard, firstsHtml, bins, decode, drives, boxOf, describe, histogram, heatmap, waterfall, calibration, weeksChart, weeksNote, overNote, closingCard, winLine, field, cheer, distOf, clockText, stop, STAT, reportHtml, finalBoxHtml, strip };
})();
if (typeof module !== "undefined") module.exports = SimPage;

// Joins the tab to the site. The buttons stay hidden until real simulated games have been saved.
const simRoot = typeof document !== "undefined" && document.getElementById("simView") ? document.getElementById("simView") : null;
// Browsers keep the page's scripts for ten minutes, so new results can meet an old script. Fetches the newest ones, then reloads.
function simRenew() {
  const key = "simRenewed";
  try { if (Date.now() - Number(sessionStorage.getItem(key) || 0) < 6e5) return false; sessionStorage.setItem(key, String(Date.now())); } catch { return false; }
  Promise.allSettled([location.pathname, "hold.js", "sim-page.js", "sim-page.css", "sim-engine.js", "nba-engine.js", "whatif-nba.js", "whatif-nfl.js", "whatif-page.js", "script-core.js", "script-page.js", "script-page.css", "live-page.js", "live-sim.js", "firsttd-page.js", "bets.js", "bets.css"].map(f => fetch(f, { cache: "reload" }).then(r => r.arrayBuffer()))).then(() => location.reload());
  return true;
}
// Our saved openers and what the books did with them, on a branch of their own (openers/). Null when a file isn't there.
const simOpeners = (league, path) => fetch(`https://raw.githubusercontent.com/supremedean/PBP-data/openers/${league}/${path}`, { cache: "no-cache", signal: AbortSignal.timeout(15000) }).then(r => r.ok ? r.json() : null).catch(() => null);
// Every listed player's injury status (news/CONTRACT.md), kept a minute. Null when it can't be read, and then nobody is left out for it.
const simHurt = (() => {
  const kept = new Map();
  return lg => {
    const old = kept.get(lg);
    if (old && Date.now() - old.at < 6e4) return old.file;
    const file = fetch(`data/news/${lg}.json`, { cache: "no-cache", signal: AbortSignal.timeout(6000) }).then(r => r.ok ? r.json() : null).then(j => j?.players || null).catch(() => { kept.delete(lg); return null; });
    kept.set(lg, { at: Date.now(), file });
    return file;
  };
})();
// Each book's current player prices, on a branch of their own (oddsdb/publish.py). Asked for again after a minute; a slow answer is not waited for.
// The minute in the address gets past GitHub's five-minute cache.
const simPrices = (() => {
  const kept = new Map();
  return (league, espn) => {
    const name = `${league}/${espn}`, old = kept.get(name);
    if (old && Date.now() - old.at < 6e4) return old.file;
    const file = fetch(`https://raw.githubusercontent.com/supremedean/PBP-data/prices/${name}.json?t=${Math.floor(Date.now() / 6e4)}`, { signal: AbortSignal.timeout(4000) }).then(r => r.ok ? r.json() : null).catch(() => { kept.delete(name); return null; });
    kept.set(name, { at: Date.now(), file });
    return file;
  };
})();
// How a game's lines moved since they opened, on the same branch. Asked for when a reader opens a row.
const simDay = (league, espn) => fetch(`https://raw.githubusercontent.com/supremedean/PBP-data/prices/day/${league}/${espn}.json`, { signal: AbortSignal.timeout(8000) }).then(r => r.ok ? r.json() : null).catch(() => null);
// Whether a game's edges are hidden for now (hold.js).
const simHold = (league, meta) => GameHold.look(league, meta, { prices: simPrices, games: pfSchedule(league) });
const simFile = (path, league) => fetch(`data/sim${league === "nba" ? "-nba" : ""}/${path}`, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error(r.status === 404 ? "Nothing has been saved yet." : "Check your connection."); return r.json(); });
function simNews(slot, d) {
  const m = d.meta, lg = m.league === "nba" ? "nba" : "nfl", g = pfSchedule(lg).find(g => String(g.id) === String(m.espn));
  newsGame(slot, lg, g || { id: m.espn, startUtc: m.kickoff, away: m.away, home: m.home }, { view: "sim", fetchSummary: true }, "smCard");
}
// An upcoming game has one page: its preview, with the simulator as one of its tabs.
function simHub(lg, espn) {
  const g = pfSchedule(lg).find(g => String(g.id) === String(espn));
  if (!g || g.statusName !== "STATUS_SCHEDULED" || Date.parse(g.startUtc) <= Date.now()) return null;
  const open = tab => {
    if (preview) preview.top = 0;
    previewGame(lg, g, true); replaceAppHistory();
    if (preview) { preview.tab = tab; drawPreview(); }
  };
  open.hero = gameHero(g); open.row = now => gameTabRow(now, "hub"); open.team = i => showClub(lg, [g.away, g.home][i].abbr);
  return open;
}
// A player's recent games for the props board, from the saved box scores.
const simLog = () => loadHistory().then(() => (lg, name, team, stat) => playerLog(lg, name, team).map(e => statOf(e.line, stat)));
function drawSimHost() {
  const on = state.view === "sim";
  simRoot.classList.toggle("hidden", !on);
  if (!on) SimPage.stop();
}
function openSim(restore = false, hash = "#sim") {
  state.view = "sim";
  if (simRoot.classList.contains("sim")) SimPage.show(hash || "#sim");
  else SimPage.mount(simRoot, { load: simFile, renew: simRenew, hash: hash || "#sim", onChange: (hash, replace) => { if (replace) replaceAppHistory(); else pushAppHistory(); if (typeof drawShell === "function") drawShell(); }, hub: simHub, onHub: () => { if (state.view === "sim") drawShell(); }, log: simLog, schedule: pfSchedule, scores: (league, games) => syncScores(league, games), firstTd: { find: g => firstTdFor(g.espn, g.away.abbr, g.home.abbr), section: firstTdSection, player: firstTdPlayer }, news: simNews, prices: simPrices, day: simDay, openers: simOpeners, hurt: simHurt, hold: simHold });
  if (restore) replaceAppHistory(); else pushAppHistory();
  render(); window.scrollTo(0, 0);
}
if (simRoot) {
  const simLook = () => { if (state.view === "sim" && !document.hidden) SimPage.refresh(); };
  setInterval(simLook, 60000);
  document.addEventListener("visibilitychange", simLook);
  document.addEventListener("click", e => { const b = e.target.closest?.("[data-sim-game]"); if (b) openSim(state.view === "preview" && !b.dataset.simPlayer, "#sim/" + encodeURIComponent(b.dataset.simGame) + (b.dataset.simPlayer ? "/player/" + encodeURIComponent(b.dataset.simPlayer) : "")); });
  if (!document.body.hasAttribute("data-work")) simFile("index.json").then(ix => {
    if (ix.sample || !ix.games?.length) return;
    document.body.classList.add("hasSim");
    drawResearchBar();
  }).catch(() => {});
}
