// Player Lab: small drawing helpers shared by every page. Charts are plain SVG.

const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (x, d = 1) => x == null || isNaN(x) ? "–" : (Math.round(x * 10 ** d) / 10 ** d).toFixed(d).replace(/\.0+$/, "");
const pct = r => r == null ? "–" : Math.round(r * 100) + "%";
const signed = (x, d = 1) => { if (x == null || isNaN(x)) return "–"; const r = +x.toFixed(d); return (r > 0 ? "+" : r < 0 ? "−" : "") + fmt(Math.abs(r), d); };
const price = x => x == null ? "" : x > 0 ? "+" + x : "−" + Math.abs(x);
const shortDate = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
const teamName = (lg, t) => (DB[lg].meta.teams[t] || [t])[0];
const teamColor = (lg, t) => (DB[lg].meta.teams[t] || [0, "#48626a"])[1];
function when(utc) {
  const d = new Date(utc.length === 17 ? utc.replace("Z", ":00Z") : utc);
  return d.toLocaleString("en-US", { timeZone: "America/New_York", weekday: "short", hour: "numeric", minute: "2-digit" }) + " ET";
}

// Tint for a hit rate: green above half, red below, stronger the further from even. Under 3 games gets no tint.
function tone(rate, n) {
  if (rate == null || n < 3) return "";
  const k = Math.round(Math.min(1, Math.abs(rate - 0.5) * 2) * 46);
  return `style="--tone:var(--${rate >= 0.5 ? "hit" : "miss"});--k:${k}%"`;
}
function rateCell(t, tag = "td") {
  if (!t || !t.n) return `<${tag} class="rate none">–</${tag}>`;
  return `<${tag} class="rate" ${tone(t.rate, t.n)} title="Over in ${t.o} of ${t.n}${t.p ? `, ${t.p} landed on the line` : ""}"><b>${pct(t.rate)}</b><small>${t.o}/${t.n}</small></${tag}>`;
}
function chips(items, cur, act, cls = "") {
  return `<div class="chips ${cls}" role="group">${items.map(([v, label, extra]) => `<button type="button" class="chip" data-act="${act}" data-v="${esc(v)}" aria-pressed="${Array.isArray(cur) ? cur.includes(v) : v === cur}"${extra || ""}>${esc(label)}</button>`).join("")}</div>`;
}
function tile(label, value, sub = "", cls = "") {
  return `<div class="tile ${cls}"><span>${label}</span><strong>${value}</strong>${sub ? `<small>${sub}</small>` : ""}</div>`;
}
function niceTicks(lo, hi, want = 4) {
  const span = hi - lo || 1, raw = span / want, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) || raw, out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

// One bar per game against the chosen line. A dark tick on a bar is the book's own line that day.
function barChart(lg, es, stat, line, W) {
  const n = es.length;
  if (!n) return `<p class="empty">No games match these filters.</p>`;
  const padL = 32, padR = 10, padT = 20, padB = 36, H = 240;
  let bw = (W - padL - padR) / n;
  if (bw < 15) { bw = 15; W = padL + padR + n * bw; }
  if (bw > 84) bw = 84;
  W = Math.min(W, padL + padR + n * bw);
  const vals = es.map(e => sv(lg, e, stat)), books = es.map(e => bookLine(e, stat));
  const hi = Math.max(line * 1.15, ...vals, ...books.filter(Boolean).map(b => b[0])) * 1.08 || 1, lo = Math.min(0, ...vals);
  const y = v => padT + (H - padT - padB) * (1 - (v - lo) / (hi - lo));
  const every = Math.ceil(32 / bw);
  let s = `<svg class="bars" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(STAT_NAME[stat])} by game against a line of ${line}">`;
  for (const t of niceTicks(lo, hi)) s += `<line class="grid" x1="${padL}" x2="${W - padR}" y1="${y(t)}" y2="${y(t)}"/><text class="axis" x="${padL - 5}" y="${y(t) + 3}" text-anchor="end">${t}</text>`;
  es.forEach((e, i) => {
    const v = vals[i], x = padL + i * bw, cls = v > line ? "hit" : v < line ? "miss" : "push";
    const top = Math.min(y(v), y(0)), h = Math.max(2, Math.abs(y(v) - y(0)));
    s += `<g class="bar ${cls}" data-act="bar" data-k="${e.k}" tabindex="0"><rect class="tap" x="${x}" y="0" width="${bw}" height="${H}"/><rect class="b" x="${x + bw * 0.14}" y="${top}" width="${bw * 0.72}" height="${h}" rx="2"/>`;
    if (bw >= 20) s += `<text class="val" x="${x + bw / 2}" y="${top - 4}" text-anchor="middle">${fmt(v, 0)}</text>`;
    if (books[i]) s += `<line class="book" x1="${x + bw * 0.06}" x2="${x + bw * 0.94}" y1="${y(books[i][0])}" y2="${y(books[i][0])}"/>`;
    if (i % every === (n - 1) % every) s += `<text class="axis" x="${x + bw / 2}" y="${H - padB + 13}" text-anchor="middle">${e.home ? "" : "@"}${e.opp}</text><text class="axis dim" x="${x + bw / 2}" y="${H - padB + 25}" text-anchor="middle">${shortDate(e.date)}</text>`;
    s += `</g>`;
  });
  s += `<line class="line" x1="${padL}" x2="${W - padR}" y1="${y(line)}" y2="${y(line)}"/><text class="lineLabel" x="${W - padR}" y="${y(line) - 5}" text-anchor="end">${line}</text></svg>`;
  return `<div class="scrollX">${s}</div>`;
}

// How often each result came up, with the line marked.
function histogram(vals, line, W) {
  if (vals.length < 3) return "";
  const lo = Math.min(...vals), hi = Math.max(...vals), span = hi - lo;
  const whole = vals.every(v => Number.isInteger(v));
  const step = whole && span <= 16 ? 1 : niceTicks(lo, hi, 10)[1] - niceTicks(lo, hi, 10)[0] || 1;
  const start = Math.floor(lo / step) * step, nb = Math.max(1, Math.floor((hi - start) / step) + 1);
  const bins = Array(nb).fill(0);
  for (const v of vals) bins[Math.min(nb - 1, Math.floor((v - start) / step))]++;
  const H = 150, padB = 22, padT = 14, padL = 8, bw = (W - padL * 2) / nb, top = Math.max(...bins);
  let s = `<svg class="hist" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="How often each result came up">`;
  const every = Math.ceil(30 / bw);
  bins.forEach((c, i) => {
    const a = start + i * step, x = padL + i * bw, h = (H - padB - padT) * c / top;
    const cls = step === 1 ? (a > line ? "hit" : a < line ? "miss" : "push") : a >= line ? "hit" : a + step <= line ? "miss" : "push";
    s += `<rect class="${cls}" x="${x + 1}" y="${H - padB - h}" width="${Math.max(1, bw - 2)}" height="${h}" rx="2"><title>${step === 1 ? a : `${a} to ${a + step - (whole ? 1 : 0)}`}: ${c} game${c === 1 ? "" : "s"}</title></rect>`;
    if (c && bw >= 16) s += `<text class="val" x="${x + bw / 2}" y="${H - padB - h - 3}" text-anchor="middle">${c}</text>`;
    if (i % every === 0) s += `<text class="axis" x="${x + (step === 1 ? bw / 2 : 0)}" y="${H - 6}" text-anchor="${step === 1 ? "middle" : "start"}">${a}</text>`;
  });
  const lx = padL + ((line - start) / step + (step === 1 ? 0.5 : 0)) * bw;
  if (lx > padL && lx < W - padL) s += `<line class="line" x1="${lx}" x2="${lx}" y1="${padT - 6}" y2="${H - padB}"/>`;
  return s + `</svg>`;
}

// A tiny run of recent games, for lists.
function spark(vals, line, w = 92, h = 26) {
  const v = vals.slice(-10), n = v.length;
  if (!n) return "";
  const hi = Math.max(...v, line ?? 0) || 1, bw = w / 10;
  let s = `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">`;
  v.forEach((x, i) => {
    const bh = Math.max(1.5, (h - 2) * Math.max(0, x) / hi);
    s += `<rect class="${line == null ? "plain" : x > line ? "hit" : x < line ? "miss" : "push"}" x="${(10 - n + i) * bw + 1}" y="${h - bh}" width="${bw - 2}" height="${bh}" rx="1"/>`;
  });
  if (line != null) s += `<line class="line" x1="0" x2="${w}" y1="${h - (h - 2) * line / hi}" y2="${h - (h - 2) * line / hi}"/>`;
  return s + `</svg>`;
}

// Range strips on one scale: thin line from the 10th to the 90th percentile, box for the middle half, tick at the median.
function rangeStrips(rows, line, W) {
  const lo = Math.min(0, ...rows.map(r => r.s.min)), hi = Math.max(...rows.map(r => r.s.max), line ?? 0) * 1.04 || 1;
  const padL = 6, padR = 6, rowH = 34, H = rows.length * rowH + 22, x = v => padL + (W - padL - padR) * (v - lo) / (hi - lo);
  let s = `<svg class="strips" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Range of results for each player">`;
  for (const t of niceTicks(lo, hi, 5)) s += `<line class="grid" x1="${x(t)}" x2="${x(t)}" y1="0" y2="${H - 18}"/><text class="axis" x="${x(t)}" y="${H - 5}" text-anchor="middle">${t}</text>`;
  rows.forEach((r, i) => {
    const cy = i * rowH + rowH / 2;
    s += `<g style="--c:var(--c${i + 1})"><line class="whisk" x1="${x(r.s.p10)}" x2="${x(r.s.p90)}" y1="${cy}" y2="${cy}"/><rect class="box" x="${x(r.s.p25)}" y="${cy - 9}" width="${Math.max(2, x(r.s.p75) - x(r.s.p25))}" height="18" rx="3"/><line class="med" x1="${x(r.s.med)}" x2="${x(r.s.med)}" y1="${cy - 12}" y2="${cy + 12}"/>`;
    for (const v of r.s.vals) s += `<circle class="dot" cx="${x(v)}" cy="${cy}" r="2"/>`;
    s += `</g>`;
  });
  if (line != null) s += `<line class="line" x1="${x(line)}" x2="${x(line)}" y1="0" y2="${H - 18}"/>`;
  return s + `</svg>`;
}

// Several players' recent games on one chart, newest at the right.
function linesChart(series, line, W) {
  const n = Math.max(...series.map(s => s.vals.length));
  if (n < 2) return "";
  const padL = 32, padR = 12, padT = 12, padB = 24, H = 220;
  const hi = Math.max(line ?? 0, ...series.flatMap(s => s.vals)) * 1.08 || 1, lo = Math.min(0, ...series.flatMap(s => s.vals));
  const x = i => padL + (W - padL - padR) * (n === 1 ? 0.5 : i / (n - 1)), y = v => padT + (H - padT - padB) * (1 - (v - lo) / (hi - lo));
  let s = `<svg class="lines" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Recent games for each player">`;
  for (const t of niceTicks(lo, hi)) s += `<line class="grid" x1="${padL}" x2="${W - padR}" y1="${y(t)}" y2="${y(t)}"/><text class="axis" x="${padL - 5}" y="${y(t) + 3}" text-anchor="end">${t}</text>`;
  s += `<text class="axis" x="${padL}" y="${H - 6}">${n} games ago</text><text class="axis" x="${W - padR}" y="${H - 6}" text-anchor="end">Latest</text>`;
  if (line != null) s += `<line class="line" x1="${padL}" x2="${W - padR}" y1="${y(line)}" y2="${y(line)}"/>`;
  series.forEach((sr, k) => {
    const off = n - sr.vals.length;
    s += `<g style="--c:var(--c${k + 1})"><polyline class="ln" points="${sr.vals.map((v, i) => `${x(i + off)},${y(v)}`).join(" ")}"/>${sr.vals.map((v, i) => `<circle class="pt" cx="${x(i + off)}" cy="${y(v)}" r="3"><title>${esc(sr.name)}: ${fmt(v)}</title></circle>`).join("")}</g>`;
  });
  return s + `</svg>`;
}

// Four bars for the four quarters (or three periods' worth where that is all there is).
function quarterBars(avgs, W) {
  const hi = Math.max(...avgs) || 1, H = 120, bw = Math.min(90, (W - 20) / avgs.length);
  let s = `<svg class="qbars" width="${bw * avgs.length + 20}" height="${H}" role="img" aria-label="Average by quarter">`;
  avgs.forEach((a, i) => {
    const h = (H - 44) * a / hi;
    s += `<rect x="${10 + i * bw + bw * 0.15}" y="${H - 22 - h}" width="${bw * 0.7}" height="${Math.max(1, h)}" rx="3"/><text class="val" x="${10 + i * bw + bw / 2}" y="${H - 27 - h}" text-anchor="middle">${fmt(a)}</text><text class="axis" x="${10 + i * bw + bw / 2}" y="${H - 6}" text-anchor="middle">Q${i + 1}</text>`;
  });
  return s + `</svg>`;
}
