// Skycam: the football field, basketball court and hockey rink seen from the broadcast camera, inside a full bowl.
// Each surface is drawn flat in its own real units (yards or feet) and tilted in 3D by CSS. Everything that stands up
// or moves is drawn in an overlay through the view's P(x, y, z), which does the same sum as the CSS tilt, so the two line up.
// sim-page.js (field, court) and live-page.js (rink) draw their plays through a view and wrap them with stage().
// The main site only: the work page never loads this file.
const Skycam = (() => {
  "use strict";
  const f = v => String(Math.round(v * 100) / 100);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const rng = seed => { let s = seed >>> 0; return () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296; };
  const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
  const lum = hex => { const [r, g, b] = rgb(hex).map(v => (v / 255) ** 2.2); return .2126 * r + .7152 * g + .0722 * b; };
  const inkOn = hex => lum(hex) > .22 ? "#101a2c" : "#ffffff";
  const mix = (a, b, t) => { const A = rgb(a), B = rgb(b); return "#" + A.map((v, i) => Math.round(v + (B[i] - v) * t).toString(16).padStart(2, "0")).join(""); };
  // A club's color made bright enough to show in dark stands.
  const lit = hex => lum(hex) < .12 ? mix(hex, "#ffffff", .45) : lum(hex) < .25 ? mix(hex, "#ffffff", .22) : hex;
  const colorOf = t => /^#[0-9a-f]{6}$/i.test(t?.color || "") ? t.color.toLowerCase() : "#53667e";
  // For paint on a dark floor (ribbon board, benches, center mark): a club in black would read as a hole, so it turns charcoal.
  const paintOf = t => { const c = colorOf(t); return lum(c) < .012 ? mix(c, "#8fa0c0", .3) : c; };
  // Each NFL club's second color, for the end zone lettering and a share of the crowd. Other leagues fall back to white.
  const SECOND = { ARI: "#ffb612", ATL: "#a5acaf", BAL: "#9e7c0c", BUF: "#c60c30", CAR: "#101820", CHI: "#c83803", CIN: "#101820", CLE: "#ff3c00", DAL: "#869397", DEN: "#002244", DET: "#b0b7bc", GB: "#ffb612", HOU: "#a71930", IND: "#a2aaad", JAX: "#d7a22a", KC: "#ffb81c", LA: "#ffd100", LAC: "#ffc20e", LV: "#a5acaf", MIA: "#fc4c02", MIN: "#ffc62f", NE: "#c60c30", NO: "#101820", NYG: "#a71930", NYJ: "#ffffff", PHI: "#a5acaf", PIT: "#101820", SEA: "#69be28", SF: "#b3995d", TB: "#34302b", TEN: "#4b92db", WSH: "#ffb612" };
  const secondOf = (t, sport) => /^#[0-9a-f]{6}$/i.test(t?.alt || "") ? t.alt.toLowerCase() : sport === "fb" && SECOND[t?.abbr] || "#ffffff";
  const names = t => { const full = String(t?.name || t?.abbr || ""), nick = full.match(/(Trail Blazers|Maple Leafs|Blue Jackets|Red Wings|Golden Knights|Red Sox|White Sox|Blue Jays|\S+)$/)?.[0] || full, city = full.slice(0, -nick.length).trim() || nick; return { nick, city, full }; };
  const WORLD = { fb: { x0: 0, y0: 0, w: 120, h: 53.33, m: 5 }, bb: { x0: 0, y0: 0, w: 94, h: 50, m: 5 }, hk: { x0: -100, y0: -42.5, w: 200, h: 85, m: 8 } };
  const on = () => typeof document !== "undefined" && !document.body.hasAttribute("data-work");
  const night = () => document.documentElement.classList.contains("afterDark");

  // ---------- the camera ----------
  const views = new Map();
  function view(sport, W) {
    const key = sport + W; if (views.has(key)) return views.get(key);
    const wd = WORLD[sport], tw = wd.w + 2 * wd.m, th = wd.h + 2 * wd.m, cx = wd.x0 + wd.w / 2, cy = wd.y0 + wd.h / 2;
    // A phone gets a higher camera, so the surface stays tall enough to read.
    const tilt = W < 560 ? 40 : 52, a = tilt * Math.PI / 180, c = 1.25, r = th / tw, sin = Math.sin(a), cos = Math.cos(a);
    const near = c / (c - r / 2 * sin), pw = W / near, ph = pw * r, d = c * pw, k = pw / tw;
    const proj = (u, v, hh) => { const Y = v * cos - hh * sin, Z = v * sin + hh * cos, s = d / (d - Z); return [u * s, Y * s, s]; };
    const head = W * (sport === "fb" ? .17 : .14), oy = head - proj(0, -ph / 2, 0)[1], H = Math.round(oy + proj(0, ph / 2, 0)[1]);
    // The camera's distance is part of the surface's own transform. Safari on a phone ignored it when it was set on the box
    // around the surface, which left the ice flat under shots drawn in 3D. The surface's center sits on the camera's axis, so the sum is the same.
    const V = { sport, W, H, k, plane: `left:${f((W - pw) / 2)}px;top:${f(oy - ph / 2)}px;width:${f(pw)}px;height:${f(ph)}px;-webkit-transform:perspective(${f(d)}px) rotateX(${tilt}deg);transform:perspective(${f(d)}px) rotateX(${tilt}deg)`,
      P: (x, y, z = 0) => { const [X, Y, s] = proj((x - cx) * k, (y - cy) * k, z * k); return [W / 2 + X, oy + Y, s]; } };
    if (views.size > 12) views.clear();
    views.set(key, V); return V;
  }
  const pts = (V, list, close) => list.map((p, i) => { const q = V.P(p[0], p[1], p[2] || 0); return (i ? "L" : "M") + f(q[0]) + " " + f(q[1]); }).join("") + (close ? "Z" : "");
  const disc = (V, x, y, r, z = 0, n = 18) => pts(V, Array.from({ length: n }, (_, i) => [x + r * Math.cos(i / n * 6.2832), y + r * Math.sin(i / n * 6.2832), z]), true);
  // A stripe across the surface with real width, so it narrows with distance.
  const band = (V, x, w, y0, y1) => pts(V, [[x - w / 2, y0], [x + w / 2, y0], [x + w / 2, y1], [x - w / 2, y1]], true);

  // ---------- shared paint ----------
  // The page's own rules size and color every svg text, so these set both inline.
  const text = (attrs, size, fill, word, more = "") => `<text ${attrs} style="font-family:var(--disp,inherit);font-weight:800;font-size:${f(size)}px;fill:${fill};${more}">${esc(word)}</text>`;
  const softDef = (id, dev) => `<filter id="${id}" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="${dev}"/></filter>`;
  // Fine grain for turf and wood, made once as a small tile.
  let grainTile = null;
  function grain() {
    if (grainTile == null) { try { const cv = document.createElement("canvas"), r = rng(7); cv.width = cv.height = 96; const c = cv.getContext("2d"), img = c.createImageData(96, 96); for (let i = 0; i < img.data.length; i += 4) { const v = r() < .5 ? 0 : 255; img.data[i] = img.data[i + 1] = img.data[i + 2] = v; img.data[i + 3] = Math.floor(r() * 46); } c.putImageData(img, 0, 0); grainTile = cv.toDataURL("image/png"); } catch { grainTile = ""; } }
    return grainTile;
  }
  const grainDef = (id, size) => grain() ? `<pattern id="${id}" width="${size}" height="${size}" patternUnits="userSpaceOnUse"><image href="${grain()}" width="${size}" height="${size}" preserveAspectRatio="none"/></pattern>` : "";
  // Light from the towers or the rafters: pools on the surface and dark toward the edges.
  function lighting(id, x, y, w, h, dark, pools, strength = 1) {
    let o = `<defs><radialGradient id="${id}v" cx="50%" cy="50%" r="72%"><stop offset=".45" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="${dark ? .62 : .2}"/></radialGradient><radialGradient id="${id}p"><stop offset="0" stop-color="#fff" stop-opacity="${(dark ? .2 : .1) * strength}"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>`;
    for (const [px, py, pr] of pools) o += `<ellipse cx="${f(x + px * w)}" cy="${f(y + py * h)}" rx="${f(pr * w)}" ry="${f(pr * w * .8)}" fill="url(#${id}p)"/>`;
    return o + `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="url(#${id}v)"/>`;
  }

  // ---------- football field ----------
  function artFootball(T, dark, id) {
    const [home, away] = T, W = 120, H = 53.33, m = 5, mid = H / 2;
    const ends = [[away, 0, -90], [home, 110, 90]];
    let o = `<defs>${grainDef(id + "g", 9)}${softDef(id + "s", 2.2)}<pattern id="${id}h" width="2.4" height="2.4" patternUnits="userSpaceOnUse" patternTransform="rotate(35)"><rect width="1.2" height="2.4" fill="#fff" opacity=".07"/></pattern>`;
    for (const [t, x] of ends) o += `<linearGradient id="${id}e${x}" x1="${x ? 1 : 0}" x2="${x ? 0 : 1}" y1="0" y2="0"><stop offset="0" stop-color="${colorOf(t)}"/><stop offset="1" stop-color="${mix(colorOf(t), "#000000", .22)}"/></linearGradient>`;
    o += `</defs>`;
    const yards = [], hash = [];
    for (let v = 5; v <= 95; v += 5) yards.push(`M${10 + v} 0V${H}`);
    for (let v = 1; v < 100; v++) if (v % 5) for (const y of [.5, 23.25, 29.42, H - 1.17]) hash.push(`M${10 + v} ${f(y)}v.67`);
    o += `<rect x="${-m}" y="${-m}" width="${W + 2 * m}" height="${H + 2 * m}" fill="${dark ? "#16361f" : "#2b6a3a"}"/>`;
    // Bench areas along both sidelines, then the white border.
    o += `<rect x="35" y="${-m + .7}" width="50" height="1.9" rx=".5" fill="${colorOf(away)}" opacity=".85"/><rect x="35" y="${f(H + m - 2.6)}" width="50" height="1.9" rx=".5" fill="${colorOf(home)}" opacity=".85"/>`;
    o += `<rect x="-2" y="-2" width="${W + 4}" height="${H + 4}" fill="#f4f6f2"/><rect width="${W}" height="${H}" fill="${dark ? "#2a6b3d" : "#3c8a4b"}"/>`;
    for (let v = 0; v < 100; v += 5) o += `<rect x="${10 + v}" width="5" height="${H}" fill="${v % 10 ? "#000" : "#fff"}" opacity=".07"/>`;
    // End zones carry the club's color and nickname.
    for (const [t, x, turn] of ends) {
      const word = names(t).nick.toUpperCase(), size = Math.min(7.4, H * .86 / (word.length * .56)), c = colorOf(t);
      o += `<rect x="${x}" width="10" height="${H}" fill="url(#${id}e${x})"/><rect x="${x}" width="10" height="${H}" fill="url(#${id}h)"/>` + text(`transform="translate(${x + 5} ${f(mid)}) rotate(${turn})" text-anchor="middle" dominant-baseline="central"`, size, inkOn(c), word, `letter-spacing:.25px;stroke:${secondOf(t, "fb")};stroke-width:.16px;paint-order:stroke;opacity:.96`);
    }
    o += `<path d="${yards.join("")}" stroke="#fff" stroke-width=".13" opacity=".9"/><path d="M10 0V${H}M110 0V${H}" stroke="#fff" stroke-width=".3"/><path d="${hash.join("")}" stroke="#fff" stroke-width=".11" opacity=".85"/>`;
    for (let v = 10; v <= 90; v += 10) { const n = String(v > 50 ? 100 - v : v); for (const [y, turn] of [[12.5, 180], [H - 12.5, 0]]) o += `<g transform="rotate(${turn} ${10 + v} ${f(y)})" opacity=".92">${text(`x="${10 + v - .75}" y="${f(y + 1.5)}" text-anchor="end"`, 4.3, "#fff", n[0])}${text(`x="${10 + v + .75}" y="${f(y + 1.5)}"`, 4.3, "#fff", n[1])}${v === 50 ? "" : `<path fill="#fff" d="M${10 + v + (v < 50 ? -4.6 : 4.6)} ${f(y - .1)}l${v < 50 ? 1.1 : -1.1} -.55v1.1z"/>`}</g>`; }
    const hc = colorOf(home);
    o += `<circle cx="60" cy="${f(mid)}" r="5.4" fill="${hc}" opacity=".94"/><circle cx="60" cy="${f(mid)}" r="5.4" fill="none" stroke="${secondOf(home, "fb")}" stroke-width=".35"/><circle cx="60" cy="${f(mid)}" r="4.7" fill="none" stroke="#fff" stroke-width=".12" opacity=".8"/>` + text(`x="60" y="${f(mid + .1)}" text-anchor="middle" dominant-baseline="central"`, 4.6, inkOn(hc), home.abbr);
    // A day game gets the stand's shadow across one corner, as in a late afternoon kickoff.
    if (!dark) o += `<path d="M${-m} ${f(H * .5)}L${W * .58} ${H + m}H${-m}Z" fill="#06210f" opacity=".3" filter="url(#${id}s)"/>`;
    o += lighting(id, -m, -m, W + 2 * m, H + 2 * m, dark, [[.1, .08, .34], [.9, .08, .34], [.1, .92, .34], [.9, .92, .34], [.5, .5, .4]]);
    return o + (grain() ? `<rect x="${-m}" y="${-m}" width="${W + 2 * m}" height="${H + 2 * m}" fill="url(#${id}g)" style="mix-blend-mode:overlay"/>` : "");
  }

  // ---------- basketball court ----------
  const WOODS = { natural: ["#d8a86b", "#d19f61", "#ddb074", "#cb985b", "#d5a466"], light: ["#e6c38d", "#e0ba82", "#ebca97", "#dab279", "#e3bf88"], gray: ["#b9ab98", "#ae9f8b", "#c2b5a3", "#a89985", "#b5a793"], parquet: ["#d2a064", "#c18d52", "#d9aa6f", "#b98248", "#cc9a5e"] };
  // look: { paint, apron, trim, wood } as sim-page.js keeps for each NBA floor.
  function artCourt(T, dark, id, look, college) {
    const [home] = T, W = 94, H = 50, m = 5, R = college ? 22.15 : 23.75, low = college ? 3.35 : 3, key = college ? 6 : 8, arc = Math.sqrt(R ** 2 - (25 - low) ** 2) + 5.25;
    const X = (s, v) => s ? W - v : v, sw = s => s ? 0 : 1;
    const three = s => `M${X(s, 0)} ${low}H${f(X(s, arc))}A${R} ${R} 0 0 ${sw(s)} ${f(X(s, arc))} ${50 - low}H${X(s, 0)}`;
    const lines = s => { let p = `M${X(s, 0)} ${25 - key}H${X(s, 19)}V${25 + key}H${X(s, 0)}M${X(s, 19)} 19A6 6 0 0 ${sw(s)} ${X(s, 19)} 31M${X(s, 5.25)} 21A4 4 0 0 ${sw(s)} ${X(s, 5.25)} 29M${X(s, 28)} 0v3M${X(s, 28)} 50v-3`; for (const at of [7, 8, 11, 14]) p += `M${X(s, at)} ${25 - key}v-.8M${X(s, at)} ${25 + key}v.8`; return p + three(s); };
    const dashed = s => `M${X(s, 19)} 19A6 6 0 0 ${s ? 1 : 0} ${X(s, 19)} 31`;
    const tones = WOODS[look.wood] || WOODS.natural, rnd = rng(11), { nick, city } = names(home);
    let o = `<defs>${grainDef(id + "g", 8)}${softDef(id + "s", 1.6)}<clipPath id="${id}c"><rect width="${W}" height="${H}"/></clipPath></defs>`;
    o += `<rect x="${-m}" y="${-m}" width="${W + 2 * m}" height="${H + 2 * m}" fill="${look.apron}"/><rect width="${W}" height="${H}" fill="${tones[0]}"/><g clip-path="url(#${id}c)">`;
    if (look.wood === "parquet") {
      const n = 3.125; for (let r = 0; r < 16; r++) for (let c = 0; c < 31; c++) { const across = (r + c) % 2; for (let k = 0; k < 4; k++) o += `<rect x="${f(c * n + (across ? k * n / 4 : 0))}" y="${f(r * n + (across ? 0 : k * n / 4))}" width="${f(across ? n / 4 : n)}" height="${f(across ? n : n / 4)}" fill="${tones[1 + Math.floor(rnd() * 4)]}" opacity="${f(.45 + rnd() * .5)}"/>`; }
    } else {
      const rows = 30, rh = H / rows; for (let r = 0; r < rows; r++) { let x = -rnd() * 8; while (x < W) { const len = 5 + rnd() * 8; o += `<rect x="${f(x)}" y="${f(r * rh)}" width="${f(len - .06)}" height="${f(rh - .05)}" fill="${tones[1 + Math.floor(rnd() * 4)]}" opacity="${f(.4 + rnd() * .6)}"/>`; x += len; } }
    }
    o += `</g>`;
    // The area inside the arc is stained a shade darker; the lane and center circle carry the club's color.
    for (const s of [0, 1]) o += `<path d="${three(s)}Z" fill="#3b1f08" opacity=".12"/><rect x="${Math.min(X(s, 0), X(s, 19))}" y="${25 - key}" width="19" height="${2 * key}" fill="${look.paint}" opacity=".93"/>`;
    o += `<circle cx="47" cy="25" r="8.6" fill="${look.trim}" opacity=".9"/><circle cx="47" cy="25" r="7.6" fill="${look.paint}"/>` + text(`x="47" y="25.15" text-anchor="middle" dominant-baseline="central"`, Math.min(5.4, 13 / Math.max(2, String(home.abbr).length * .56)), inkOn(look.paint), home.abbr);
    o += `<g fill="none" stroke="#fff" stroke-width=".2"><path d="${lines(0)}${lines(1)}M47 0V16.4M47 33.6V50"/><path d="${dashed(0)}${dashed(1)}" stroke-dasharray=".9 .9"/><rect x=".1" y=".1" width="${W - .2}" height="${H - .2}" stroke-width=".34"/></g>`;
    for (const s of [0, 1]) o += `<path d="M${X(s, 4)} 22V28" stroke="#f4f6f8" stroke-width=".4"/><circle cx="${X(s, 5.25)}" cy="25" r=".75" fill="none" stroke="#f2591c" stroke-width=".26"/>`;
    const ink = inkOn(look.apron), end = (word, x, turn) => text(`transform="translate(${x} 25) rotate(${turn})" text-anchor="middle" dominant-baseline="central"`, Math.min(3.1, 44 / (word.length * .56)), ink, word, "letter-spacing:.3px;opacity:.95");
    o += end(nick.toUpperCase(), -m / 2, -90) + end(city.toUpperCase(), W + m / 2, 90) + text(`x="47" y="${f(H + m / 2 + .2)}" text-anchor="middle" dominant-baseline="central"`, Math.min(2.4, 70 / (names(home).full.length * .62)), ink, names(home).full.toUpperCase(), "letter-spacing:.5px;opacity:.8");
    // The shine of the rafters' lights on the varnish.
    let shine = ""; for (let i = 0; i < 7; i++) for (const y of [14, 36]) shine += `<ellipse cx="${f(8 + i * 13)}" cy="${y}" rx="3.4" ry="1.5" fill="#fff" opacity="${dark ? .2 : .13}"/>`;
    o += `<g filter="url(#${id}s)" clip-path="url(#${id}c)">${shine}</g>` + lighting(id, -m, -m, W + 2 * m, H + 2 * m, dark, [[.5, .5, .5]], .6);
    return o + (grain() ? `<rect width="${W}" height="${H}" fill="url(#${id}g)" style="mix-blend-mode:soft-light"/>` : "");
  }

  // ---------- hockey rink ----------
  function artRink(T, dark, id) {
    const [home, away] = T, m = 8, x0 = -100, y0 = -42.5, W = 200, H = 85, R = 28, rnd = rng(5), hc = paintOf(home), ac = paintOf(away), red = "#c8313f", blue = "#1c4fb5";
    const board = (grow = 0) => `<rect x="${x0 - grow}" y="${y0 - grow}" width="${W + 2 * grow}" height="${H + 2 * grow}" rx="${R + grow}"`;
    let o = `<defs>${softDef(id + "s", 3)}<clipPath id="${id}c">${board()}/></clipPath><radialGradient id="${id}i" cx="50%" cy="50%" r="70%"><stop offset="0" stop-color="${dark ? "#f7fcff" : "#ffffff"}"/><stop offset="1" stop-color="${dark ? "#c9dde8" : "#dbe9f1"}"/></radialGradient></defs>`;
    let circles = ""; const spots = [];
    for (const x of [-69, 69]) for (const y of [-22, 22]) { circles += `<circle cx="${x}" cy="${y}" r="15"/><path d="M${x - 2} ${y - 15}v-2M${x + 2} ${y - 15}v-2M${x - 2} ${y + 15}v2M${x + 2} ${y + 15}v2M${x - 6} ${y - 1.5}h4v-3M${x + 6} ${y - 1.5}h-4v-3M${x - 6} ${y + 1.5}h4v3M${x + 6} ${y + 1.5}h-4v3"/>`; spots.push([x, y]); }
    for (const x of [-20, 20]) for (const y of [-22, 22]) spots.push([x, y]);
    o += `<rect x="${x0 - m}" y="${y0 - m}" width="${W + 2 * m}" height="${H + 2 * m}" fill="${dark ? "#182236" : "#3a465c"}"/>`;
    // Benches on the far side, penalty boxes on the near side.
    o += `<g stroke="#fff" stroke-opacity=".3" stroke-width=".3"><rect x="-74" y="${y0 - 5.6}" width="46" height="3.6" rx=".8" fill="${hc}"/><rect x="28" y="${y0 - 5.6}" width="46" height="3.6" rx=".8" fill="${ac}"/></g><rect x="-22" y="${-y0 + 2}" width="18" height="3.6" rx=".8" fill="${hc}" opacity=".8"/><rect x="4" y="${-y0 + 2}" width="18" height="3.6" rx=".8" fill="${ac}" opacity=".8"/>`;
    o += `${board(1.6)} fill="${hc}"/>${board()} fill="url(#${id}i)"/><g clip-path="url(#${id}c)">`;
    for (let x = -96; x < 100; x += 24) o += `<rect x="${x}" y="${y0}" width="12" height="${H}" fill="#bcd6e3" opacity=".2"/>`;
    // Paint sits under the ice, so it is a touch soft.
    o += `<g opacity=".9" fill="none"><path d="M-89 ${y0}V${-y0}M89 ${y0}V${-y0}" stroke="${red}" stroke-width=".35"/><path d="M-25 ${y0}V${-y0}M25 ${y0}V${-y0}" stroke="${blue}" stroke-width="1.1"/><path d="M0 ${y0}V${-y0}" stroke="${red}" stroke-width="1.1"/><path d="M0 ${y0}V${-y0}" stroke="#fff" stroke-width=".35" stroke-dasharray="1.6 1.6"/><g stroke="${red}" stroke-width=".35">${circles}</g><path d="M-10 ${-y0}A10 10 0 0 1 10 ${-y0}" stroke="${red}" stroke-width=".35"/>`;
    for (const x of [-89, 89]) { const d = x > 0 ? 1 : -1; o += `<path d="M${x} -4A6 6 0 0 ${x > 0 ? 0 : 1} ${x} 4Z" fill="#7fc4ee" fill-opacity=".7" stroke="${red}" stroke-width=".35"/><path d="M${x} -11L${x + d * 11} -14M${x} 11L${x + d * 11} 14" stroke="${red}" stroke-width=".3"/>`; }
    o += `</g><circle r="15" fill="${hc}" opacity=".9"/><circle r="15" fill="none" stroke="${mix(hc, "#ffffff", .6)}" stroke-width=".8"/><circle r="12.6" fill="none" stroke="#fff" stroke-width=".3" opacity=".7"/>` + text(`y=".3" text-anchor="middle" dominant-baseline="central"`, 10.5, inkOn(hc), home.abbr);
    o += spots.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="1.1" fill="${red}"/>`).join("");
    // Skate marks, heaviest around the nets, and the lights' glare on the sheet.
    let cuts = ""; for (let i = 0; i < 170; i++) { const near = rnd() < .5, x = near ? (rnd() < .5 ? -1 : 1) * (55 + rnd() * 40) : -95 + rnd() * 190, y = -40 + rnd() * 80, a = rnd() * 6.28, len = 3 + rnd() * 9, bend = (rnd() - .5) * 5; cuts += `M${f(x)} ${f(y)}q${f(Math.cos(a) * len / 2 + bend)} ${f(Math.sin(a) * len / 2 - bend)} ${f(Math.cos(a) * len)} ${f(Math.sin(a) * len)}`; }
    o += `<path d="${cuts}" fill="none" stroke="#8fb3c7" stroke-width=".14" opacity=".5"/>`;
    let shine = ""; for (let i = 0; i < 8; i++) for (const y of [-20, 20]) shine += `<ellipse cx="${-84 + i * 24}" cy="${y}" rx="6" ry="2.4" fill="#fff" opacity="${dark ? .9 : .6}"/>`;
    o += `<g filter="url(#${id}s)">${shine}</g><rect x="${x0}" y="${y0}" width="${W}" height="${H}" fill="none" stroke="#28405a" stroke-opacity="${dark ? .35 : .15}" stroke-width="14" rx="${R}" filter="url(#${id}s)"/></g>`;
    const { nick, city } = names(home), end = (word, x, turn) => text(`transform="translate(${x} 0) rotate(${turn})" text-anchor="middle" dominant-baseline="central"`, Math.min(5, 70 / (word.length * .56)), "#fff", word, "letter-spacing:.5px;opacity:.85");
    o += end(nick.toUpperCase(), x0 - m / 2 - .6, -90) + end(city.toUpperCase(), -x0 + m / 2 + .6, 90);
    return o + (dark ? lighting(id, x0 - m, y0 - m, W + 2 * m, H + 2 * m, true, [], 1) : "");
  }

  // ---------- the bowl ----------
  const edges = wd => ({ xa: wd.x0 - wd.m, xb: wd.x0 + wd.w + wd.m, ya: wd.y0 - wd.m, yb: wd.y0 + wd.h + wd.m, D: wd.w * .5, Z: wd.w * .3 });
  // The ribbon board along the front row in the home club's color, and the light towers at night.
  function ribbon(V, T, dark, id) {
    const { xa, xb, ya } = edges(WORLD[V.sport]), home = T[0], hc = paintOf(home), rz = WORLD[V.sport].w * .03, rib = pts(V, [[xa, ya, 0], [xb, ya, 0], [xb, ya, rz], [xa, ya, rz]], true), a = V.P(xa, ya, rz * .5), b = V.P(xb, ya, rz * .5), size = (V.P(0, ya, 0)[1] - V.P(0, ya, rz)[1]) * .72, word = names(home).full.toUpperCase();
    let o = `<defs><radialGradient id="${id}l"><stop offset="0" stop-color="#fff" stop-opacity=".95"/><stop offset=".15" stop-color="#dfe9ff" stop-opacity=".5"/><stop offset="1" stop-color="#9dbdff" stop-opacity="0"/></radialGradient></defs><path d="${rib}" fill="${hc}"/><path d="${rib}" fill="#fff" opacity=".08"/><path d="${pts(V, [[xa, ya, rz], [xb, ya, rz]])}" stroke="#fff" stroke-opacity=".55" stroke-width="1" fill="none"/>`;
    for (const t of [.17, .5, .83]) o += text(`x="${f(a[0] + (b[0] - a[0]) * t)}" y="${f(a[1])}" text-anchor="middle" dominant-baseline="central"`, size, inkOn(hc), word, `letter-spacing:${f(size * .12)}px`);
    if (dark) for (const t of [.1, .37, .63, .9]) o += `<circle cx="${f(V.W * t)}" cy="${f(V.H * .012)}" r="${f(V.W * .06)}" fill="url(#${id}l)"/>`;
    return o;
  }
  // The crowd, a full house: every fan is drawn one by one, row by row from the top of the stand down, so near rows
  // overlap far ones. About 8 fans in 10 wear the home club's colors; visiting fans and neutral jackets are scattered through.
  const SKIN = ["#f1c9a5", "#e0ac7e", "#c68b5a", "#8d5a3b", "#5c3a25"];
  function crowd(V, T, dark) {
    const cv = document.createElement("canvas"), dpr = Math.min(2, window.devicePixelRatio || 1); cv.width = Math.round(V.W * dpr); cv.height = Math.round(V.H * dpr);
    const c = cv.getContext("2d"); c.scale(dpr, dpr);
    const { xa, xb, ya, yb, D, Z } = edges(WORLD[V.sport]), [home, away] = T, r = rng(21);
    const stands = [
      ["left", (u, t) => [xa - D * t, ya - D * t + (yb + D * .4 - ya + D * t) * u, Z * t], 9],
      ["right", (u, t) => [xb + D * t, ya - D * t + (yb + D * .4 - ya + D * t) * u, Z * t], 9],
      ["far", (u, t) => [xa - D * t + (xb - xa + 2 * D * t) * u, ya - D * t, Z * t], 22],
    ];
    const outline = fn => { c.beginPath(); [[0, 0], [1, 0], [1, 1], [0, 1]].forEach(([u, t], i) => { const q = V.P(...fn(u, t)); i ? c.lineTo(q[0], q[1]) : c.moveTo(q[0], q[1]); }); c.closePath(); };
    const floor = V.P(0, ya, 0)[1], g = c.createLinearGradient(0, floor, 0, 0);
    c.fillStyle = dark ? "#05070f" : "#aebfd6"; c.fillRect(0, 0, V.W, V.H);
    g.addColorStop(0, dark ? "#1a2544" : "#5d6b84"); g.addColorStop(1, dark ? "#05070f" : "#8e9db6");
    for (const [, fn] of stands) { outline(fn); c.fillStyle = g; c.fill(); }
    const hc = colorOf(home), alt = secondOf(home, V.sport), main = mix(lit(hc), hc, .5), second = lum(alt) < .03 ? mix(alt, "#ffffff", .2) : alt, visit = mix(lit(colorOf(away)), colorOf(away), .5);
    const tone = hex => { const v = (r() - .5) * .34; return v > 0 ? mix(hex, "#ffffff", v) : mix(hex, "#000000", -v); };
    const base = clamp(V.W / 250, 1.8, 4.4);
    for (const [name, fn, sections] of stands) {
      const rows = [], at = name === "far" ? .5 : 0;
      // Rows climb the stand, leaving two walkways.
      for (let t = .03; t < 1;) { const p = V.P(...fn(at, t)), q = V.P(...fn(at, t + .01)), step = Math.max(.004, .01 * 1.75 * base * p[2] / Math.max(.2, Math.hypot(q[0] - p[0], q[1] - p[1]))); if (Math.abs(t - .3) > .016 && Math.abs(t - .62) > .016) rows.push(t); t += step; if (p[1] < -base * 4 && name === "far") break; }
      for (const t of rows.reverse()) {
        const a = V.P(...fn(0, t)), b = V.P(...fn(1, t)), n = Math.floor(Math.hypot(b[0] - a[0], b[1] - a[1]) / (2.05 * base * (a[2] + b[2]) / 2));
        for (let i = 0; i < n; i++) {
          const u = (i + .5 + (r() - .5) * .3) / n, who = r(), stand = r(), skin = r(), sway = r(), shade = tone(who < .62 ? main : who < .8 ? second : who < .9 ? visit : who < .95 ? "#e9edf4" : "#39455e");
          if (u * sections % 1 < .055) continue;   // an aisle
          const [x, y, sc] = V.P(...fn(u, t)); if (x < -8 || x > V.W + 8 || y < -8 || y > V.H + 8) continue;
          const q = base * sc, yy = y - (stand < .22 ? q * .5 : 0) - (sway - .5) * q * .3;
          c.fillStyle = shade; c.beginPath(); c.ellipse(x, yy, q, q * 1.12, 0, 0, 6.2832); c.fill();
          c.fillStyle = SKIN[Math.floor(skin * SKIN.length)]; c.beginPath(); c.arc(x, yy - q * 1.2, q * .5, 0, 6.2832); c.fill();
        }
      }
    }
    // Light falls off toward the top rows.
    const fade = c.createLinearGradient(0, floor, 0, 0); fade.addColorStop(0, dark ? "rgba(2,4,10,0)" : "rgba(174,191,214,0)"); fade.addColorStop(1, dark ? "rgba(2,4,10,.6)" : "rgba(174,191,214,.5)");
    for (const [, fn] of stands) { outline(fn); c.fillStyle = fade; c.fill(); }
    return cv.toDataURL("image/jpeg", .86);
  }
  // Camera flashes in the seats after a score.
  function flashes(V) {
    const far = V.P(0, WORLD[V.sport].y0 - WORLD[V.sport].m, 0)[1], r = rng(3); let o = "";
    for (let i = 0; i < 34; i++) o += `<circle class="skFlash" cx="${f(r() * V.W)}" cy="${f(r() * far * .92)}" r="${f(1 + r() * 1.6)}" style="animation-delay:${f(-r() * .5)}s;animation-duration:${f(.3 + r() * .5)}s"/>`;
    return o;
  }

  // ---------- things that stand up ----------
  function standing(V) {
    const sport = V.sport; let o = "";
    if (sport === "fb") {
      const mid = 53.33 / 2, half = 3.083;
      for (const x of [-.4, 120.4]) {
        const neck = x < 60 ? x - 1.6 : x + 1.6, s = V.P(x, mid, 3.33)[2];
        const d = pts(V, [[neck, mid, 0], [neck, mid, 2.4], [x, mid, 3.33]]) + pts(V, [[x, mid - half, 13.3], [x, mid - half, 3.33], [x, mid + half, 3.33], [x, mid + half, 13.3]]);
        o += `<path d="${d}" fill="none" stroke="#3a2a00" stroke-width="${f(.42 * V.k * s)}" stroke-linecap="round" stroke-linejoin="round" opacity=".55"/><path d="${d}" fill="none" stroke="#ffd21f" stroke-width="${f(.24 * V.k * s)}" stroke-linecap="round" stroke-linejoin="round"/>`;
      }
      for (const x of [0, 10, 110, 120]) for (const y of [0, 53.33]) o += `<path d="${pts(V, [[x, y, 0], [x, y, .5]])}" stroke="#ff7a1a" stroke-width="${f(.3 * V.k)}" stroke-linecap="round"/>`;
    }
    if (sport === "bb") for (const s of [0, 1]) {
      const X = v => s ? 94 - v : v, sc = V.P(X(4), 25, 11)[2];
      o += `<path d="${pts(V, [[X(-3.5), 25, 0], [X(-2.5), 25, 8.5], [X(4), 25, 10.6]])}" fill="none" stroke="#1b2233" stroke-width="${f(.55 * V.k * sc)}" stroke-linecap="round" stroke-linejoin="round"/>`;
      o += `<path d="${pts(V, [[X(4), 22, 9], [X(4), 28, 9], [X(4), 28, 12.5], [X(4), 22, 12.5]], true)}" fill="#dff1ff" fill-opacity=".28" stroke="#fff" stroke-width="${f(.12 * V.k * sc)}"/><path d="${pts(V, [[X(4), 24, 10], [X(4), 26, 10], [X(4), 26, 11.5], [X(4), 24, 11.5]], true)}" fill="none" stroke="#fff" stroke-width="${f(.08 * V.k * sc)}"/>`;
      let net = ""; for (let i = 0; i < 8; i++) { const a = i / 8 * 6.2832; net += pts(V, [[X(5.25) + .75 * Math.cos(a), 25 + .75 * Math.sin(a), 10], [X(5.25) + .45 * Math.cos(a + .5), 25 + .45 * Math.sin(a + .5), 8.6]]); }
      o += `<path d="${net}" stroke="#fff" stroke-width="${f(.05 * V.k * sc)}" opacity=".85" fill="none"/><path d="${disc(V, X(5.25), 25, .75, 10)}" fill="none" stroke="#f2591c" stroke-width="${f(.16 * V.k * sc)}"/>`;
    }
    if (sport === "hk") for (const x of [-89, 89]) {
      const d = x > 0 ? 1 : -1, sc = V.P(x, 0, 2)[2], back = x + d * 3.4;
      o += `<path d="${pts(V, [[x, -3, 4], [back, -3, 0], [back, 3, 0], [x, 3, 4]], true)}" fill="#fff" fill-opacity=".45" stroke="#e6ebf0" stroke-width="${f(.1 * V.k)}"/>`;
      o += `<path d="${pts(V, [[x, -3, 0], [x, -3, 4], [x, 3, 4], [x, 3, 0]])}" fill="none" stroke="#d3202f" stroke-width="${f(.28 * V.k * sc)}" stroke-linecap="round" stroke-linejoin="round"/>`;
    }
    return o;
  }
  // The boards and glass around the rink: the far side behind the ice, the near side in front of it.
  function boards(V, near) {
    const R = 28, n = 10, P = [];
    const corner = (cx, cy, a0) => { for (let i = 0; i <= n; i++) { const a = a0 + i / n * Math.PI / 2; P.push([cx + R * Math.cos(a), cy + R * Math.sin(a)]); } };
    corner(72, 14.5, 0); corner(-72, 14.5, Math.PI / 2); corner(-72, -14.5, Math.PI); corner(72, -14.5, Math.PI * 1.5); P.push(P[0]);
    let wall = "", glass = "", cap = "", posts = "";
    for (let i = 0; i < P.length - 1; i++) {
      const a = P[i], b = P[i + 1];
      if ((a[1] + b[1]) / 2 > 6 !== near) continue;
      wall += pts(V, [[a[0], a[1], 0], [b[0], b[1], 0], [b[0], b[1], 3.5], [a[0], a[1], 3.5]], true);
      cap += pts(V, [[a[0], a[1], 3.5], [b[0], b[1], 3.5]]);
      if (!near) glass += pts(V, [[a[0], a[1], 3.5], [b[0], b[1], 3.5], [b[0], b[1], 9], [a[0], a[1], 9]], true);
    }
    if (!near) for (let x = -64; x <= 64; x += 16) posts += pts(V, [[x, -42.5, 3.5], [x, -42.5, 9]]);
    return near ? `<path d="${wall}" fill="#101a2e" fill-opacity=".92"/><path d="${cap}" stroke="#dfe7f0" stroke-width="${f(.5 * V.k)}" fill="none" stroke-linecap="round"/>`
      : `<path d="${wall}" fill="#f4f7fa"/><path d="${glass}" fill="#cfe6ff" fill-opacity=".1" stroke="#fff" stroke-opacity=".28" stroke-width=".6"/><path d="${posts}" stroke="#fff" stroke-opacity=".35" stroke-width=".8"/><path d="${cap}" stroke="#f5c518" stroke-width="${f(.35 * V.k)}" fill="none"/>`;
  }

  // ---------- the stage ----------
  // Everything that doesn't change from play to play is made once for a game, width and mode, then reused.
  const made = new Map();
  let sheet = null, serial = 0;
  function still(V, T, opts) {
    const dark = night(), key = [V.sport, V.W, dark, opts.college ? 1 : 0, ...T.flatMap(t => [t?.abbr, t?.color])].join("|");
    if (made.has(key)) return made.get(key);
    const id = "sk" + (++serial), wd = WORLD[V.sport];
    if (!sheet) { sheet = document.createElement("style"); document.head.append(sheet); }
    if (made.size >= 6) { made.clear(); sheet.textContent = ""; }
    // The crowd is one picture. It lives in a style rule, so a redraw of the play doesn't load it again.
    try { sheet.append(`.${id}{background-image:url(${crowd(V, T, dark)})}`); } catch { /* no canvas: the stands stay plain */ }
    const art = V.sport === "fb" ? artFootball(T, dark, id) : V.sport === "bb" ? artCourt(T, dark, id, opts.look, opts.college) : artRink(T, dark, id);
    const out = {
      open: `<div class="sky ${id}${dark ? "" : " skyDay"}" style="height:${V.H}px"><svg class="skBack" viewBox="0 0 ${V.W} ${V.H}" aria-hidden="true">${ribbon(V, T, dark, id)}${V.sport === "hk" ? boards(V, false) : ""}</svg><div class="skPlane" style="${V.plane}"><svg viewBox="${wd.x0 - wd.m} ${wd.y0 - wd.m} ${wd.w + 2 * wd.m} ${wd.h + 2 * wd.m}" preserveAspectRatio="none" aria-hidden="true">${art}</svg></div>`,
      stand: standing(V), front: V.sport === "hk" ? boards(V, true) : "",
    };
    made.set(key, out); return out;
  }
  // over: what the play draws on the surface. top: what it draws above the posts, hoops and nets, such as the ball.
  function stage(V, teams, label, over, top = "", opts = {}) {
    const s = still(V, teams, opts);
    return `${s.open}<svg class="skOver" viewBox="0 0 ${V.W} ${V.H}" role="img" aria-label="${esc(label)}">${over}${s.stand}${top}${s.front}</svg></div>`;
  }
  return { on, view, stage, pts, disc, band, flashes, colorOf, lit, inkOn, f };
})();
if (typeof module !== "undefined") module.exports = Skycam;
