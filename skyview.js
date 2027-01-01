// The soccer pitch and the tennis court in the Skycam look: seen from above and behind, with a full house. Main site only.
// Both are plain SVG text, so the soccer and tennis pages can put them straight into their HTML.
(function (root) {
  "use strict";
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const lum = h => { const n = parseInt(String(h).replace("#", ""), 16), f = v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(n >> 16) + .7152 * f(n >> 8 & 255) + .0722 * f(n & 255); };
  const hex = c => /^#?[0-9a-f]{6}$/i.test(c || "") ? "#" + String(c).replace("#", "") : "#8792a8";
  // A team color that reads on the page: near-black clubs turn white at night, near-white ones turn slate by day.
  const paint = (c, night) => { c = hex(c); const l = lum(c); return night ? (l < .06 ? "#e9edf7" : c) : (l > .8 ? "#8792a8" : c); };
  const ink = c => lum(hex(c)) > .45 ? "#0b1224" : "#ffffff";
  // Two teams must be told apart on the pitch, so an away color close to the home one gives way to yellow.
  const apart = (a, b) => { const p = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)), [x, y] = [p(a), p(b)]; return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]) > 90; };
  const rng = seed => () => (seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296;
  // The crowd: one tile of fans, repeated. The same seed always gives the same crowd, so a refresh doesn't reshuffle it.
  function crowd(id, colors, night, seed) {
    const r = rng(seed), W = 144, H = 72; let s = "";
    for (let y = 3; y < H; y += 6) for (let x = 1.5 + (y % 12 > 5 ? 3 : 0); x < W - 1; x += 6) s += `<circle cx="${(x + r() - .5).toFixed(1)}" cy="${(y + r()).toFixed(1)}" r="2.1" fill="${colors[Math.floor(r() * colors.length)]}"/>`;
    return `<pattern id="${id}" width="${W}" height="${H}" patternUnits="userSpaceOnUse"><rect width="${W}" height="${H}" fill="${night ? "#0c1326" : "#5d6a80"}"/>${s}</pattern>`;
  }
  // A flat rectangle seen from above and behind: u runs across (0 to 1), v runs away from the camera (0 near, 1 far).
  function view(w, yb, yt, Wn, Wf) {
    const P = (u, v) => { const k = (1 - v) / Wn + v / Wf, ww = 1 / k; return [w / 2 + (u - .5) * ww, yb + (yt - yb) * (v / Wf) / k, ww]; };
    const pt = (u, v) => { const [x, y] = P(u, v); return `${x.toFixed(1)},${y.toFixed(1)}`; };
    return { P, pt, poly: l => l.map(([u, v]) => pt(u, v)).join(" ") };
  }
  const sky = night => night ? "#050912" : "#9fc4ea";

  // The pitch. T is { home: { c }, away: { c } } with colors already painted. shots: { side, x, y (0 to 100, toward the goal that side attacks), on, goal, label }.
  // Home attacks to the right. Everything is drawn in meters on a 105 by 68 pitch.
  function pitch(w, h, night, T, id, shots = [], label = "") {
    const V = view(w, h - 14, h * .34, w * .985, w * .6), L = 105, Wd = 68, u = x => x / L, v = y => y / Wd, q = n => n.toFixed(1);
    const ln = (x1, y1, x2, y2) => { const a = V.P(u(x1), v(y1)), b = V.P(u(x2), v(y2)); return `<line x1="${q(a[0])}" y1="${q(a[1])}" x2="${q(b[0])}" y2="${q(b[1])}"/>`; };
    const box = (x1, y1, x2, y2) => `<polygon points="${V.poly([[u(x1), v(y1)], [u(x2), v(y1)], [u(x2), v(y2)], [u(x1), v(y2)]])}"/>`;
    const arc = (cx, cy, r, a0, a1) => { const p = []; for (let i = 0; i <= 40; i++) { const a = a0 + (a1 - a0) * i / 40; p.push(V.pt(u(cx + r * Math.cos(a)), v(cy + r * Math.sin(a)))); } return `<polyline points="${p.join(" ")}"/>`; };
    let stripes = ""; for (let i = 0; i < 14; i += 2) stripes += `<polygon points="${V.poly([[i / 14, 0], [(i + 1) / 14, 0], [(i + 1) / 14, 1], [i / 14, 1]])}" fill="#fff" opacity="${night ? .05 : .08}"/>`;
    const fl = V.P(0, 1), fr = V.P(1, 1), nl = V.P(0, 0), nr = V.P(1, 0), g = night ? ["#1f7a3d", "#155c2e"] : ["#3fa34d", "#2f8a3e"];
    const goalAt = x => { const a = V.P(u(x), v(34 - 3.66)), b = V.P(u(x), v(34 + 3.66)), ha = 2.44 * a[2] / L * 1.6, hb = 2.44 * b[2] / L * 1.6, dx = x ? 14 : -14;
      return `<polygon points="${q(a[0])},${q(a[1])} ${q(a[0])},${q(a[1] - ha)} ${q(b[0])},${q(b[1] - hb)} ${q(b[0])},${q(b[1])} ${q(b[0] + dx)},${q(b[1])} ${q(a[0] + dx)},${q(a[1])}" fill="#ffffff18"/><polyline points="${q(a[0])},${q(a[1])} ${q(a[0])},${q(a[1] - ha)} ${q(b[0])},${q(b[1] - hb)} ${q(b[0])},${q(b[1])}" fill="none" stroke="#fff" stroke-width="2.4" stroke-linejoin="round"/>`; };
    // About four fans in five wear the home colors.
    const hc = T.home.c === "#e9edf7" ? "#f4f6fb" : T.home.c, home = [hc, hc, night ? "#aeb6c8" : "#1b1e26", "#f4f6fb"], fans = [...home, ...home, ...home, ...home, T.away.c, T.away.c, T.away.c, "#f1d9b5"];
    const at = s => V.P(u((s.side === "home" ? s.x : 100 - s.x) * 1.05), v((s.side === "home" ? s.y : 100 - s.y) * .68));
    const marks = shots.filter(s => !s.goal).map(s => { const [x, y, ww] = at(s), c = T[s.side].c; return `<circle cx="${q(x)}" cy="${q(y)}" r="${q(Math.max(3.2, 6.2 * ww / (w * .985)))}" fill="${s.on ? c : "none"}" stroke="${c}" stroke-width="2" opacity=".92"><title>${esc(s.label)}</title></circle>`; }).join("");
    // A goal gets a ball and a flag with the scorer. A flag that would cover an earlier one stands higher.
    const taken = [], goals = shots.filter(s => s.goal).map(s => { const [x, y] = at(s), c = T[s.side].c, tw = s.label.length * 8.6 + 16, left = s.side === "home", x0 = left ? x - tw : x;
      let up = 44; while (up < 240 && y - up > 30 && taken.some(([a, b, t]) => x0 < a + b + 4 && a < x0 + tw + 4 && Math.abs(y - up - t) < 30)) up += 10;
      taken.push([x0, tw, y - up]);
      return `<line x1="${q(x)}" y1="${q(y)}" x2="${q(x)}" y2="${q(y - up)}" stroke="#fff" stroke-width="1.5" opacity=".8"/><circle cx="${q(x)}" cy="${q(y)}" r="13" fill="${c}" opacity=".28"/><circle cx="${q(x)}" cy="${q(y)}" r="7" fill="#fff" stroke="${c}" stroke-width="3"/><rect x="${q(left ? x - tw : x)}" y="${q(y - up - 13)}" width="${q(tw)}" height="26" rx="5" fill="${c}"/><text x="${q(left ? x - tw / 2 : x + tw / 2)}" y="${q(y - up + 6)}" text-anchor="middle" style="font:800 17px 'Big Shoulders Display',sans-serif;letter-spacing:.04em;fill:${ink(c)}">${esc(s.label.toUpperCase())}</text>`; }).join("");
    return `<svg class="svPitch" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label || "The pitch")}" style="background:${sky(night)}">
<defs>${crowd(id + "c", fans, night, 7)}<linearGradient id="${id}g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${g[1]}"/><stop offset="1" stop-color="${g[0]}"/></linearGradient><linearGradient id="${id}s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${sky(night)}" stop-opacity="${night ? .9 : .55}"/><stop offset="1" stop-color="#000" stop-opacity="0"/></linearGradient><radialGradient id="${id}l" cx=".5" cy=".45" r=".7"><stop offset="0" stop-color="#fff" stop-opacity="${night ? .13 : 0}"/><stop offset="1" stop-color="#000" stop-opacity="${night ? .3 : 0}"/></radialGradient></defs>
<polygon points="0,0 ${w},0 ${w},${q(nr[1])} ${q(nr[0])},${q(nr[1])} ${q(fr[0])},${q(fr[1])} ${q(fl[0])},${q(fl[1])} ${q(nl[0])},${q(nl[1])} 0,${q(nl[1])}" fill="url(#${id}c)"/>
<rect width="${w}" height="${q(h * .34)}" fill="url(#${id}s)"/>
<polygon points="${q(fl[0] - 6)},${q(fl[1] - 9)} ${q(fr[0] + 6)},${q(fr[1] - 9)} ${q(fr[0])},${q(fr[1])} ${q(fl[0])},${q(fl[1])}" fill="${night ? "#0b1224" : "#1b2540"}"/>
<polygon points="${V.poly([[-.012, -.02], [1.012, -.02], [1.006, 1.012], [-.006, 1.012]])}" fill="${g[1]}"/>
<polygon points="${V.poly([[0, 0], [1, 0], [1, 1], [0, 1]])}" fill="url(#${id}g)"/>${stripes}
<g fill="none" stroke="#fff" stroke-width="2" stroke-opacity=".86" stroke-linejoin="round">${box(0, 0, L, Wd)}${ln(L / 2, 0, L / 2, Wd)}${arc(L / 2, Wd / 2, 9.15, 0, Math.PI * 2)}${box(0, 34 - 20.16, 16.5, 34 + 20.16)}${box(L - 16.5, 34 - 20.16, L, 34 + 20.16)}${box(0, 34 - 9.16, 5.5, 34 + 9.16)}${box(L - 5.5, 34 - 9.16, L, 34 + 9.16)}${arc(11, 34, 9.15, -.93, .93)}${arc(L - 11, 34, 9.15, Math.PI - .93, Math.PI + .93)}</g>
<polygon points="${V.poly([[0, 0], [1, 0], [1, 1], [0, 1]])}" fill="url(#${id}l)"/>
${goalAt(0)}${goalAt(L)}${marks}${goals}
</svg>`;
  }

  // Court and apron colors by surface. Indoor hard courts are listed as Hard.
  const SURF = { Hard: ["#2c66b8", "#1f8a63"], Clay: ["#c8632c", "#a84f20"], Grass: ["#4a9a3c", "#357f30"] };
  const surf = s => SURF[s] || ["#5b6f8f", "#44546e"];
  // The court from behind the near baseline, in meters. names: [near player, far player].
  function court(w, h, night, surface, id, names) {
    const V = view(w, h - 6, h * .33, w * 1.04, w * .5), [cc, ap] = surf(surface), A = 16, Len = 32, u = x => (x + (A - 10.97) / 2) / A, v = y => (y + (Len - 23.77) / 2) / Len, q = n => n.toFixed(1);
    const ln = (x1, y1, x2, y2, sw = 2.4) => { const a = V.P(u(x1), v(y1)), b = V.P(u(x2), v(y2)); return `<line x1="${q(a[0])}" y1="${q(a[1])}" x2="${q(b[0])}" y2="${q(b[1])}" stroke-width="${sw}"/>`; };
    const fl = V.P(0, 1), fr = V.P(1, 1), n1 = V.P(u(-.9), v(23.77 / 2)), n2 = V.P(u(10.97 + .9), v(23.77 / 2)), nh = 1.07 * n1[2] / A * 1.5;
    const fans = ["#f4f6fb", "#f4f6fb", "#dfe6f2", "#c9d6ea", "#f1d9b5", "#9fb7dd", "#e8c7c7", "#b8d8c0", night ? "#55617c" : "#2a3350"];
    let stripes = ""; if (surface === "Grass") for (let i = 0; i < 12; i += 2) stripes += `<polygon points="${V.poly([[u(10.97 * i / 12), v(0)], [u(10.97 * (i + 1) / 12), v(0)], [u(10.97 * (i + 1) / 12), v(23.77)], [u(10.97 * i / 12), v(23.77)]])}" fill="#fff" opacity=".07"/>`;
    const plate = (txt, x, y, big) => { const tw = txt.length * (big ? 12.2 : 9) + 22; return `<rect x="${q(x - tw / 2)}" y="${q(y - (big ? 19 : 14))}" width="${q(tw)}" height="${big ? 36 : 27}" rx="6" fill="#070c1ad9"/><text x="${q(x)}" y="${q(y + (big ? 8 : 6))}" text-anchor="middle" style="font:800 ${big ? 25 : 18}px 'Big Shoulders Display',sans-serif;letter-spacing:.05em;fill:#fff">${esc(txt.toUpperCase())}</text>`; };
    const near = V.P(.5, v(-2.2)), far = V.P(.5, v(23.77 + 3.4));
    return `<svg class="svCourt" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(surface ? `A ${surface.toLowerCase()} court from behind the baseline` : "A court from behind the baseline")}" style="background:${sky(night)}">
<defs>${crowd(id + "c", fans, night, 21)}<linearGradient id="${id}s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${sky(night)}" stop-opacity="${night ? .92 : .5}"/><stop offset="1" stop-color="#000" stop-opacity="0"/></linearGradient><radialGradient id="${id}l" cx=".5" cy=".5" r=".75"><stop offset="0" stop-color="#fff" stop-opacity="${night ? .12 : .04}"/><stop offset="1" stop-color="#000" stop-opacity="${night ? .34 : .06}"/></radialGradient></defs>
<rect width="${w}" height="${h}" fill="url(#${id}c)"/><rect width="${w}" height="${q(h * .33)}" fill="url(#${id}s)"/>
<polygon points="${q(fl[0] - 10)},${q(fl[1] - 30)} ${q(fr[0] + 10)},${q(fr[1] - 30)} ${q(fr[0])},${q(fr[1])} ${q(fl[0])},${q(fl[1])}" fill="${night ? "#0d2a1c" : "#17402a"}"/>
<polygon points="${V.poly([[0, 0], [1, 0], [1, 1], [0, 1]])}" fill="${ap}"/>
<polygon points="${V.poly([[u(0), v(0)], [u(10.97), v(0)], [u(10.97), v(23.77)], [u(0), v(23.77)]])}" fill="${cc}"/>${stripes}
<g stroke="#fff" stroke-opacity=".92">${ln(0, 0, 10.97, 0, 3.4)}${ln(0, 23.77, 10.97, 23.77, 2)}${ln(0, 0, 0, 23.77)}${ln(10.97, 0, 10.97, 23.77)}${ln(1.37, 0, 1.37, 23.77)}${ln(9.6, 0, 9.6, 23.77)}${ln(1.37, 5.485, 9.6, 5.485)}${ln(1.37, 18.285, 9.6, 18.285)}${ln(5.485, 5.485, 5.485, 18.285)}${ln(5.485, 0, 5.485, .35)}${ln(5.485, 23.42, 5.485, 23.77)}</g>
<polygon points="${V.poly([[0, 0], [1, 0], [1, 1], [0, 1]])}" fill="url(#${id}l)"/>
<polygon points="${q(n1[0])},${q(n1[1])} ${q(n2[0])},${q(n2[1])} ${q(n2[0])},${q(n2[1] - nh)} ${q(n1[0])},${q(n1[1] - nh)}" fill="#0b122499"/><line x1="${q(n1[0])}" y1="${q(n1[1] - nh)}" x2="${q(n2[0])}" y2="${q(n2[1] - nh)}" stroke="#fff" stroke-width="3"/><line x1="${q(n1[0])}" y1="${q(n1[1])}" x2="${q(n1[0])}" y2="${q(n1[1] - nh - 2)}" stroke="#dfe6f2" stroke-width="3"/><line x1="${q(n2[0])}" y1="${q(n2[1])}" x2="${q(n2[0])}" y2="${q(n2[1] - nh - 2)}" stroke="#dfe6f2" stroke-width="3"/>
${names ? plate(names[1], far[0], far[1] - 4, false) + plate(names[0], near[0], near[1] - 10, true) : ""}
</svg>`;
  }
  // A small flat court for lists.
  const mini = (surface, size = 46) => { const [cc, ap] = surf(surface); return `<svg class="svMini" viewBox="0 0 40 56" width="${Math.round(size * 40 / 56)}" height="${size}" aria-hidden="true"><rect width="40" height="56" fill="${ap}"/><rect x="6" y="6" width="28" height="44" fill="${cc}" stroke="#fff" stroke-width="1.4"/><path d="M10 6v44M30 6v44M10 17h20M10 39h20M20 17v22M4 28h32" stroke="#fff" stroke-width="1.2" fill="none"/></svg>`; };
  const night = () => typeof document !== "undefined" && document.documentElement.classList.contains("afterDark");
  // On only in The Tape look, so the work page and the earlier look never get these drawings.
  const on = () => typeof document !== "undefined" && document.documentElement.classList.contains("tape");
  root.Skyview = { pitch, court, mini, paint, ink, apart, surf, night, on };
  if (typeof module !== "undefined") module.exports = root.Skyview;
})(globalThis);
