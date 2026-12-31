// The "Game script" page (#sim/script): pick what happens in an upcoming game (who wins and by how much, the total, any player over or
// under his line, a doubtful player in or out) and see how often every other line goes over in the games where it did, and how often
// all of it happens together. The sums are in script-core.js, which plays the game in the visitor's browser. SimPage mounts this page
// and hands it its own helpers, so prices and names are written the same way as everywhere else.
// How well the links between results match real games is in sim/tests/SCRIPT.md. Read it before changing a warning here.
const ScriptPage = (() => {
  const Core = typeof ScriptCore !== "undefined" ? ScriptCore : typeof require === "function" ? require("./script-core.js") : null;
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const BIG = { nfl: 14, nba: 15 }, CLOSE = { nfl: 8, nba: 5 }, SWING = { nfl: 7, nba: 12 };
  const FIRST = 4000, ENOUGH = 800, FEW = 150, LEGS = 6, SHOWN = 40;
  const MARKETS = { nfl: ["PASSY", "PASSTD", "CMP", "ATT", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "TD"], nba: ["PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK"] };
  // Before a book has lines, the main markets of players with a real part get a line at the model's own middle.
  const MAIN = { nfl: { PASSY: 100, RUSHY: 20, RECY: 20, REC: 2 }, nba: { PTS: 8, REB: 4, AST: 3, PRA: 14 } };
  // Links that real games don't back up as the simulator has them (sim/tests/SCRIPT.md).
  const SHAKY = { nfl: ["PASSY", "ATT", "CMP"], nba: ["PTS", "PRA", "P+R", "P+A"] };
  const line = v => String(v), signed = v => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v), count = n => n.toLocaleString("en-US");
  let kept = null;   // the games played for the last game opened, so coming back to it is instant

  function rowsOf(file, league, o) {
    const booked = file.players.some(p => Object.values(p.stats).some(x => x.line)), rows = [];
    for (const p of file.players) for (const stat of MARKETS[league]) {
      const x = p.stats[stat];
      if (!x || (booked ? !x.line : !(x.mean >= MAIN[league][stat]))) continue;
      const at = x.line ? x.line.value : Math.max(0, x.q[2]) + .5, c = o.split(x, at);
      if (c.over > .02 && c.under > .02) rows.push({ key: p.id + "|" + stat, p, stat, x, line: at, book: !!x.line, c });
    }
    return { rows, booked };
  }
  // Everything that can be picked about the game itself. `m` legs are about the margin and `t` legs about the total: one of each at most.
  function gameLegs(file, league) {
    const H = file.meta.home.abbr, A = file.meta.away.abbr, out = [], M = file.margin, T = file.total, S = Core.shares;
    const add = (code, group, label, lo, hi, row, at) => { const p = Math.min(1, hi) - Math.max(0, lo); if (p > .03 && p < .97) out.push({ code, group, label, key: group === "t" ? "total" : "margin", lo, hi, p, row, at }); };
    add("w.h", "m", `${H} wins`, 1 - file.win.home, 1.01, "Winner"); add("w.a", "m", `${A} wins`, 0, file.win.away, "Winner");
    const sp = M.line?.value ?? file.meta.market?.home_by;
    if (sp != null) { const s = S(M, sp); add("s.h", "m", `${H} ${sp === 0 ? "PK" : signed(-sp)}`, s.below + s.at, 1.01, "Spread", sp); add("s.a", "m", `${A} ${sp === 0 ? "PK" : signed(sp)}`, 0, s.below, "Spread", sp); }
    const big = BIG[league], close = CLOSE[league];
    add("m.h", "m", `${H} by ${big}+`, S(M, big).below, 1.01, "Margin", big); { const s = S(M, -big); add("m.a", "m", `${A} by ${big}+`, 0, s.below + s.at, "Margin", big); }
    { const a = S(M, -close), b = S(M, close); add("m.c", "m", `Decided by ${close} or less`, a.below, b.below + b.at, "Margin"); }
    const tot = T.line?.value ?? file.meta.market?.total;
    if (tot != null) {
      const s = S(T, tot); add("t.o", "t", `Over ${line(tot)}`, s.below + s.at, 1.01, "Total", tot); add("t.u", "t", `Under ${line(tot)}`, 0, s.below, "Total", tot);
      const hi = Math.ceil(tot + SWING[league]), lo = Math.floor(tot - SWING[league]), l = S(T, lo);
      add("g.hi", "t", `${hi} points or more`, S(T, hi).below, 1.01, "Total", hi); add("g.lo", "t", `${lo} points or fewer`, 0, l.below + l.at, "Total", lo);
    }
    return out;
  }
  // A code from the address, as a leg. Null when the game no longer has it (a line pulled, a player ruled out).
  function legOf(code, ctx) {
    const game = ctx.game.find(l => l.code === code); if (game) return game;
    const [kind, id, a, b] = code.split(".");
    if (kind === "p") {
      const stat = b ? a : null, r = ctx.rows.find(r => r.key === id + "|" + stat); if (!r || !["o", "u"].includes(b)) return null;
      return b === "o" ? { code, key: r.key, lo: 1 - r.c.over, hi: 1.01, p: r.c.over, label: `${r.p.name} OVER ${line(r.line)} ${ctx.o.label(r.stat)}`, row: r }
        : { code, key: r.key, lo: 0, hi: r.c.under, p: r.c.under, label: `${r.p.name} UNDER ${line(r.line)} ${ctx.o.label(r.stat)}`, row: r };
    }
    if (kind === "x") { const p = ctx.file.players.find(p => p.id === id); return p && ["1", "0"].includes(a) ? { code, plays: id, on: a === "1", p: null, label: `${p.name} ${a === "1" ? "plays" : "sits"}`, who: p } : null; }
    return null;
  }
  const codeOf = (r, side) => `p.${r.p.id}.${r.stat}.${side}`;
  // An American price as the chance it needs to break even, or null.
  const needs = text => { const v = Number(String(text).replace(/[−–]/g, "-").replace(/\s/g, "")); return Number.isFinite(v) && Math.abs(v) >= 100 ? v < 0 ? -v / (100 - v) : 100 / (v + 100) : null; };

  // The picks as Bet desk slip legs: a player line, or the winner, spread or total. A margin or a points mark is the same bet as an
  // alternate spread or total half a point away. "Decided by N or less" and who plays aren't bets the desk can price.
  function deskLegs(mine) {
    const legs = [], left = [];
    for (const l of mine) {
      const side = l.code.endsWith(".a") || l.code.endsWith(".u") || l.code === "g.lo" ? 1 : 0;
      if (l.row?.key) legs.push({ pid: l.row.p.id, code: l.row.stat, side: l.code.endsWith(".u") ? 1 : 0, line: l.row.line });
      else if (/^w\./.test(l.code)) legs.push({ code: "ML", side, line: null });
      else if (/^s\./.test(l.code)) legs.push({ code: "SPREAD", side, line: -l.at });
      else if (l.code === "m.h") legs.push({ code: "SPREAD", side: 0, line: .5 - l.at });
      else if (l.code === "m.a") legs.push({ code: "SPREAD", side: 1, line: l.at - .5 });
      else if (/^t\./.test(l.code)) legs.push({ code: "TOTAL", side: l.code === "t.u" ? 1 : 0, line: l.at });
      else if (l.code === "g.hi") legs.push({ code: "TOTAL", side: 0, line: l.at - .5 });
      else if (l.code === "g.lo") legs.push({ code: "TOTAL", side: 1, line: l.at + .5 });
      else left.push(l.label);
    }
    return { legs, left };
  }

  // o: { league, index (index.json), game, legs (codes from the address), get, split, betAt, odds, pct, badge, when, label, small, boxOf, changed(game, codes), now }
  function mount(el, o) {
    const st = { game: o.game, codes: (o.legs || []).slice(0, LEGS), team: "all", market: "all", sort: "move", more: false, price: "", own: false, all: null };
    const live = () => el.isConnected, clock = o.now || Date.now();
    const games = (o.index.games || []).filter(g => !g.sample && g.file && Date.parse(g.kickoff) > clock).sort((a, b) => Date.parse(a.kickoff) - Date.parse(b.kickoff));
    if (!Core) { el.innerHTML = `<p class="smNote" role="status">This page couldn't load. Reload it and try again.</p>`; return; }
    if (!games.length) { el.innerHTML = `<p class="smNote" role="status">No ${o.league.toUpperCase()} game is waiting to be played right now. Game scripts open when the next games are simulated.</p>`; return; }
    if (!games.some(g => g.game === st.game)) { st.game = games[0].game; st.codes = []; }
    let ctx = null, sample = null, turn = 0, costs = null;
    const price = p => p == null ? "—" : p >= .999 ? "always" : p <= .001 ? "never" : o.odds(o.betAt(p, 1 - p));
    const share = p => p == null ? "—" : o.pct(p).replace("<", "&lt;").replace(">", "&gt;");
    const picker = () => `<div class="smChips gsGames" role="group" aria-label="Game">${games.map(g => `<button type="button" data-gs-game="${esc(g.game)}" aria-pressed="${g.game === st.game}"><b>${esc(g.away.abbr)} @ ${esc(g.home.abbr)}</b><small>${esc(o.when(g.kickoff))}</small></button>`).join("")}</div>`;
    const legs = () => st.codes.map(c => legOf(c, ctx)).filter(Boolean);

    // One-tap scripts: the ways a game usually gets described. Each is one or two picks about the game itself.
    function stories() {
      const m = ctx.file.meta, home = ctx.file.win.home >= ctx.file.win.away, fav = home ? "h" : "a", dog = home ? "a" : "h", F = m[home ? "home" : "away"].abbr, D = m[home ? "away" : "home"].abbr, has = c => ctx.game.some(l => l.code === c);
      return [["m." + fav, `${F} rolls`, `${F} wins by ${BIG[o.league]} or more`], ["w." + dog, `${D} upset`, `${D} wins outright`], ["m.c", "Down to the wire", `Decided by ${CLOSE[o.league]} or less`], ["g.hi", "Shootout", "A high-scoring game"], ["g.lo", o.league === "nba" ? "Slow night" : "Defensive grind", "A low-scoring game"]]
        .filter(x => has(x[0])).map(([code, name, what]) => ({ code, name, what, leg: legOf(code, ctx) }));
    }
    function scriptCard() {
      const on = new Set(st.codes), mine = legs(), groups = ["Winner", "Spread", "Margin", "Total"].map(name => [name, ctx.game.filter(l => l.row === name)]).filter(g => g[1].length);
      const doubt = sample ? ctx.file.players.filter(p => sample.players.has(p.id) && p.p_play > .05 && p.p_play < .95 && ctx.rows.some(r => r.p === p)).slice(0, 4) : [];
      const chip = l => `<button type="button" data-gs-leg="${esc(l.code)}" aria-pressed="${on.has(l.code)}">${esc(l.label)}<small>${price(l.p)}</small></button>`;
      const told = stories(), own = st.own || mine.some(l => !told.some(t => t.code === l.code));
      return `<section class="smCard gsScript"><h2>1. Pick what happens</h2>
        <div class="gsStories" role="group" aria-label="Start with a story">${told.map(t => `<button type="button" data-gs-leg="${esc(t.code)}" aria-pressed="${on.has(t.code)}"><b>${esc(t.name)}</b><span>${esc(t.what)}</span><small>${share(t.leg.p)} of games · fair ${price(t.leg.p)}</small></button>`).join("")}</div>
        <details class="gsOwn" ${own ? "open" : ""}><summary>Build your own: winner, spread, total${doubt.length ? ", who plays" : ""}</summary>
        ${groups.map(([name, list]) => `<div class="gsPick"><span>${name}</span><div class="smChips" role="group" aria-label="${name}">${list.map(chip).join("")}</div></div>`).join("")}
        ${doubt.length ? `<div class="gsPick"><span>Who plays</span><div class="smChips" role="group" aria-label="Who plays">${doubt.map(p => `<button type="button" data-gs-leg="x.${esc(p.id)}.1" aria-pressed="${on.has(`x.${p.id}.1`)}">${esc(p.name)} plays</button><button type="button" data-gs-leg="x.${esc(p.id)}.0" aria-pressed="${on.has(`x.${p.id}.0`)}">${esc(p.name)} sits</button>`).join("")}</div></div>` : ""}</details>
        <p class="smNote">Add any player line with <b>O</b> or <b>U</b> in the list of lines below. Up to ${LEGS} picks.</p>
        ${mine.length ? `<ul class="gsLegs" aria-label="Your script">${mine.map(l => `<li><span>${esc(l.label)}</span><button type="button" data-gs-drop="${esc(l.code)}" aria-label="Remove ${esc(l.label)}">×</button></li>`).join("")}<li class="clear"><button type="button" data-gs-clear>Clear all</button></li></ul>` : ""}
      </section>`;
    }
    // Every number on the page for the picks as they stand.
    function work() {
      const mine = legs(), all = mine.length ? Core.together(sample, mine) : null;
      for (const l of mine) if (l.plays != null) l.p = Core.together(sample, [l]).p;
      const rows = ctx.rows.filter(r => sample.vals.has(r.key)).map(r => {
        if (!all) return { r, over: r.c.over, under: r.c.under, move: 0, avg: null, n: null, clear: false };
        const O = Core.given(sample, all.mask, { key: r.key, lo: 1 - r.c.over, hi: 1.01 }), U = Core.given(sample, all.mask, { key: r.key, lo: 0, hi: r.c.under });
        if (O.n < FEW) return { r, over: null, under: null, move: null, avg: null, n: O.n, clear: false };
        return { r, over: O.p, under: U.p, move: O.p - r.c.over, n: O.n, se: O.se, clear: Math.abs(O.p - r.c.over) >= 2 * O.se, avg: Core.average(sample, all.mask, r.key, r.x) };
      });
      return { mine, all, rows, apart: mine.reduce((a, l) => a * (l.p ?? 1), 1) };
    }
    function togetherCard(w) {
      if (!w.all) return `<section class="smCard gsTogether"><h2>2. How often it happens</h2><p class="smLead">Nothing picked yet. Start with the story you expect, such as <b>${esc(ctx.game[0]?.label || "a winner")}</b>, or a player you like to go over.</p></section>`;
      const { all, mine, apart } = w, p = all.p, se = Math.sqrt(p * (1 - p) / all.judged), many = mine.length > 1, link = p / apart;
      const said = !many ? "" : link > 1.08 ? `These picks help each other: together they happen <b>${link.toFixed(link >= 2 ? 1 : 2)} times</b> as often as multiplying them says.` : link < .93 ? `These picks work against each other: together they happen only <b>${link.toFixed(2)} times</b> as often as multiplying them says.` : "These picks barely affect each other.";
      const thin = all.hits < ENOUGH ? `<p class="smAlert">Only ${count(all.hits)} of ${count(all.judged)} simulated games fit this script${sample.m >= sample.most ? ", and that is as many as this page plays" : ""}. The numbers below are rough${all.hits < FEW ? ", and lines without enough games show a dash" : ""}.</p>` : "";
      const sat = all.judged < sample.m ? ` Games where a player you picked doesn't play are left out, as a book would void that leg.` : "";
      return `<section class="smCard gsTogether"><h2>2. How often it happens</h2>
        <div class="smTiles ${many ? "" : "two"}"><div><small>${many ? "All together" : "Your pick"}</small><strong>${price(p)}</strong><small>fair price · ${share(p)} of games, give or take ${Math.max(1, Math.round(se * 200))} points</small></div>
        ${many ? `<div><small>If you multiply the picks</small><strong>${price(apart)}</strong><small>${share(apart)} · what unrelated picks would pay</small></div>` : ""}
        <div class="gsYours"><small><label for="gsPrice">Your book's price</label></small><input id="gsPrice" type="text" inputmode="text" autocomplete="off" placeholder="+450" value="${esc(st.price)}" aria-describedby="gsVerdict"><small>American odds</small></div></div>
        <p class="smNote" id="gsVerdict" role="status">${verdict(p)}</p>
        ${said ? `<p class="smLead">${said}</p>` : ""}${thin}
        ${o.price && deskLegs(mine).legs.length ? `<p class="gsDesk"><button type="button" data-gs-price>Price ${many ? "this stack" : "this pick"} in Bet desk</button><span>Compare the books, and ask FanDuel for its own same game price.</span></p>` : ""}
        <p class="gsShare"><button type="button" data-gs-copy>Copy summary</button>${typeof navigator !== "undefined" && navigator.share ? `<button type="button" data-gs-share>Share</button>` : ""}<span role="status" data-gs-copied></span></p>
        <p class="smNote">From ${count(sample.m)} plays of this game in your browser.${sat} A fair price only breaks even if the model is right. Books build these links into same-game parlay prices too, and nothing here has been tested against their prices.</p></section>`;
    }
    function verdict(p) {
      const need = needs(st.price);
      if (!st.price.trim()) return "Type the price your book offers for this to compare it with the model's number.";
      if (need == null) return "That doesn't look like American odds. Try +450 or −120.";
      return `That price needs this to happen ${share(need)} of the time to break even. The model has it at ${share(p)}, which is ${p > need ? "more often. That is a gap to look into, not a proven edge" : "less often"}.`;
    }
    const isMine = r => st.codes.includes(codeOf(r, "o")) || st.codes.includes(codeOf(r, "u"));
    const best = (r, side, at = r.line) => costs ? o.bestAt(o.booksFor(costs, r.p.id, r.stat), at, side) : null;
    // The lines the script moves most, three each way. Only moves that luck alone doesn't explain.
    function movers(w) {
      const clear = w.rows.filter(x => x.clear && !isMine(x.r)).sort((a, b) => b.move - a.move);
      return { up: clear.filter(x => x.move > 0).slice(0, 3), down: clear.filter(x => x.move < 0).reverse().slice(0, 3) };
    }
    function moversCard(w) {
      if (!w.all) return "";
      const { up, down } = movers(w);
      if (!up.length && !down.length) return `<section class="smCard gsMovers"><h2>3. What moves most</h2><p class="smLead">Nothing moves clearly with this script. Either it barely touches the players, or too few simulated games fit it to tell.</p></section>`;
      const card = (x, side) => {
        const r = x.r, win = side === "o" ? x.over : x.under, lose = side === "o" ? x.under : x.over, usual = side === "o" ? r.c.over : r.c.under, top = best(r, side === "o" ? "over" : "under");
        return `<li class="${shaky(w, r) ? "warn" : ""}"><div><button type="button" class="smName" data-sim-game="${esc(ctx.file.meta.game)}" data-sim-player="${esc(r.p.id)}">${esc(r.p.name)}</button><small>${esc(r.p.pos || "")} · ${esc(ctx.file.meta[r.p.team].abbr)}</small></div>
          <p><b>${side === "o" ? "OVER" : "UNDER"} ${line(r.line)}</b> ${esc(o.label(r.stat))}</p>
          <p class="gsBig"><strong>${share(win)}</strong><span>usually ${share(usual)}</span></p>
          <p class="gsFair">Fair ${price(win / (win + lose))}${top ? ` · best ${o.odds(top[side === "o" ? "over" : "under"])}, ${esc(top.book)}` : ""}${shaky(w, r) ? ` · <span class="gsWarn">check note</span>` : ""}</p>
          <button type="button" class="gsPlus" data-gs-leg="${esc(codeOf(r, side))}" aria-label="Add ${esc(r.p.name)} ${side === "o" ? "over" : "under"} ${line(r.line)} ${esc(o.label(r.stat))} to the script">Add to script</button></li>`;
      };
      return `<section class="smCard gsMovers"><h2>3. What moves most</h2><div class="gsTwo">
        ${up.length ? `<div><h3>Overs that gain</h3><ul>${up.map(x => card(x, "o")).join("")}</ul></div>` : ""}${down.length ? `<div><h3>Unders that gain</h3><ul>${down.map(x => card(x, "u")).join("")}</ul></div>` : ""}</div>
        <p class="smNote">The big number is how often that side hits in the simulated games that fit your script. “Best” is the best current price among the books for that line.</p></section>`;
    }
    // Every book's price on every line, judged as if the script happens: what a $1 bet returns on average in the games that fit.
    function offers(w) {
      if (!costs || !w.all) return [];
      const out = [];
      for (const r of ctx.rows) {
        if (!sample.vals.has(r.key) || isMine(r) || shaky(w, r)) continue;
        const top = {};
        for (const b of o.booksFor(costs, r.p.id, r.stat)) {
          if (b.line == null) continue;
          const c = o.split(r.x, b.line); if (!(c.over > .03 && c.under > .03)) continue;
          const O = Core.given(sample, w.all.mask, { key: r.key, lo: 1 - c.over, hi: 1.01 }), U = Core.given(sample, w.all.mask, { key: r.key, lo: 0, hi: c.under });
          if (O.n < FEW * 2) continue;
          for (const [side, win, lose, usual] of [["over", O.p, U.p, c.over / (c.over + c.under)], ["under", U.p, O.p, c.under / (c.over + c.under)]]) {
            if (!o.isPrice(b[side])) continue;
            const need = o.implied(b[side]), p = win / (win + lose), back = win * o.pays(b[side]) - lose;
            // Worth showing only when the script itself makes the price good: about fair or worse on a usual day (a price the model
            // already likes is the Board's business, and is often one book's stale line), and past the price by more than luck in the script.
            if (usual - need <= .03 && p - need >= Math.max(.04, 2 * O.se) && (!top[side] || back > top[side].back)) top[side] = { r, side, book: b.book, at: b.line, odds: b[side], need, p, usual, back };
          }
        }
        out.push(...Object.values(top));
      }
      return out.sort((a, b) => b.back - a.back).slice(0, 6);
    }
    function offersCard(w) {
      if (!w.all) return "";
      if (!costs) return "";
      const list = offers(w);
      return `<section class="smCard gsOffers"><h2>4. Prices that pay if it happens</h2>${list.length ? `<p class="smLead">If the game goes the way you picked, these current prices pay more than the model's chance asks, though on a usual day they are about fair or worse. They are the books' prices on the plain line, so the bet still loses when your script doesn't happen.</p>
        <div class="gsScroll"><table class="gsTable"><thead><tr><th scope="col">Player</th><th scope="col">Price</th><th scope="col">In this script</th><th scope="col" class="w">Usually</th></tr></thead><tbody>${list.map(x => `<tr><th scope="row"><button type="button" class="smName" data-sim-game="${esc(ctx.file.meta.game)}" data-sim-player="${esc(x.r.p.id)}">${esc(x.r.p.name)}</button><small>${x.side === "over" ? "OVER" : "UNDER"} ${line(x.at)} ${esc(o.small(x.r.stat))}</small></th>
          <td><b>${o.odds(x.odds)}</b><small>${esc(x.book)} · needs ${share(x.need)}</small></td><td><b>${share(x.p)}</b><small>fair ${price(x.p)}</small></td><td class="w"><b>${share(x.usual)}</b><small>fair ${price(x.usual)}</small></td></tr>`).join("")}</tbody></table></div>` : `<p class="smLead">No current price stands out under this script: none beats the model's chance by more than luck could explain.</p>`}
        <p class="smNote">Prices read ${esc(o.when(costs.at))} from the books we follow; check your book before betting. This shows where a script and a price disagree. It is not a list of picks, and the model hasn't been shown to beat these books.</p></section>`;
    }
    // The script in a few plain lines, for a message or a note.
    function summary(w) {
      const m = ctx.file.meta, { up, down } = movers(w), say = (x, side) => `${x.r.p.name} ${side === "o" ? "over" : "under"} ${line(x.r.line)} ${o.small(x.r.stat)} ${o.pct(side === "o" ? x.over : x.under)} (usually ${o.pct(side === "o" ? x.r.c.over : x.r.c.under)})`;
      return [`${m.away.abbr} @ ${m.home.abbr}, ${o.when(m.kickoff)}`, `If: ${w.mine.map(l => l.label).join(" + ")}`, `Model: happens ${o.pct(w.all.p)} of the time, fair ${price(w.all.p)}`,
        ...(up.length ? ["Overs that gain: " + up.map(x => say(x, "o")).join("; ")] : []), ...(down.length ? ["Unders that gain: " + down.map(x => say(x, "u")).join("; ")] : []),
        "Simulated chances from Play by Play, not picks.", location.href].join("\n");
    }
    const shaky = (w, r) => SHAKY[o.league].includes(r.stat) && w.mine.some(l => o.league === "nfl" ? l.group === "m" && (r.p.pos === "QB") : ["m.h", "m.a"].includes(l.code));
    function tableCard(w) {
      const H = ctx.file.meta.home, A = ctx.file.meta.away, on = new Set(st.codes), any = !!w.all;
      const markets = [...new Set(w.rows.map(x => x.r.stat))];
      let rows = w.rows.filter(x => (st.team === "all" || x.r.p.team === st.team) && (st.market === "all" || x.r.stat === st.market));
      const picked = x => on.has(codeOf(x.r, "o")) || on.has(codeOf(x.r, "u")), rank = x => picked(x) ? 9 : x.move == null ? -2 : !x.clear ? -1 : Math.abs(x.move);
      rows.sort(st.sort === "up" ? (a, b) => (b.move ?? -9) - (a.move ?? -9) : st.sort === "down" ? (a, b) => (a.move ?? 9) - (b.move ?? 9) : st.sort === "name" || !any ? (a, b) => (a.r.p.team < b.r.p.team ? -1 : a.r.p.team > b.r.p.team ? 1 : 0) || ctx.file.players.indexOf(a.r.p) - ctx.file.players.indexOf(b.r.p) : (a, b) => rank(b) - rank(a));
      const total = rows.length, flagged = rows.some(x => any && shaky(w, x.r)); if (!st.more) rows = rows.slice(0, SHOWN);
      const bar = x => { const v = Math.max(-.3, Math.min(.3, x.move)) / .3 * 50; return `<i class="gsBar ${x.clear ? "" : "quiet"}" aria-hidden="true"><i style="${v >= 0 ? `left:50%;width:${v}%` : `right:50%;width:${-v}%`}"></i></i>`; };
      const body = rows.map(x => {
        const r = x.r, t = ctx.file.meta[r.p.team], lean = x.over == null ? null : x.over >= x.under ? "OVER" : "UNDER", mineO = on.has(codeOf(r, "o")), mineU = on.has(codeOf(r, "u"));
        const chance = mineO || mineU ? `<b>Your pick</b><small>${mineO ? "OVER" : "UNDER"} · usually ${share(mineO ? r.c.over : r.c.under)}</small>` : x.over == null ? `<b>—</b><small>too few games</small>` : any ? `<b>${share(x.over)}</b>${bar(x)}<small>${x.clear ? `${signed(Math.round(x.move * 100))} · usually ${share(r.c.over)}` : `usually ${share(r.c.over)} · no clear move`}</small>` : `<b>${share(x.over)}</b>`;
        return `<tr class="${any && x.clear && !(mineO || mineU) ? "moved" : ""}${mineO || mineU ? " mine" : ""}"><th scope="row"><button type="button" class="smName" data-sim-game="${esc(ctx.file.meta.game)}" data-sim-player="${esc(r.p.id)}">${esc(r.p.name)}</button><small>${esc(r.p.pos || "")} · ${esc(t.abbr)}</small><small class="n"><b>${line(r.line)}</b> ${esc(o.small(r.stat))}${any && shaky(w, r) ? ` · <span class="gsWarn">check note</span>` : ""}</small></th>
          <td class="d"><b>${line(r.line)}</b><small>${esc(o.small(r.stat))}${r.book ? "" : " · no book line"}${any && shaky(w, r) ? ` · <span class="gsWarn">check note</span>` : ""}</small></td>
          <td class="gsChance">${chance}</td>
          <td class="w">${lean && !(mineO || mineU) ? `<b>${lean} ${price(lean === "OVER" ? x.over / (x.over + x.under) : x.under / (x.over + x.under))}</b><small>fair in this script</small>` : "—"}</td>
          <td class="w">${x.avg != null ? `<b>${x.avg.toFixed(1)}</b><small>usually ${r.x.mean.toFixed(1)}</small>` : `<b>${r.x.mean.toFixed(1)}</b>`}</td>
          <td class="gsAdd"><button type="button" data-gs-leg="${esc(codeOf(r, "o"))}" aria-pressed="${mineO}" aria-label="${mineO ? "Remove" : "Add"} ${esc(r.p.name)} over ${line(r.line)} ${esc(o.label(r.stat))}">O</button><button type="button" data-gs-leg="${esc(codeOf(r, "u"))}" aria-pressed="${mineU}" aria-label="${mineU ? "Remove" : "Add"} ${esc(r.p.name)} under ${line(r.line)} ${esc(o.label(r.stat))}">U</button></td></tr>`;
      }).join("");
      const sel = (name, value, opts) => `<label>${name}<select data-gs-set="${name === "Team" ? "team" : name === "Market" ? "market" : "sort"}">${opts.map(([k, t]) => `<option value="${esc(k)}" ${k === value ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>`;
      const open = st.all ?? !any;
      return `<details class="smCard gsMoves" ${open ? "open" : ""} data-gs-all><summary><h2>${any ? `Every line in this script (${total})` : "3. Every player line"}</h2></summary>
        <div class="smPick gsSet">${sel("Team", st.team, [["all", "Both teams"], ["away", A.abbr], ["home", H.abbr]])}${sel("Market", st.market, [["all", "All markets"], ...markets.map(k => [k, o.label(k)])])}${sel("Sort", st.sort, [["move", "Biggest move"], ["up", "Over gains most"], ["down", "Under gains most"], ["name", "By player"]])}</div>
        <div class="gsScroll"><table class="gsTable"><thead><tr><th scope="col">Player</th><th scope="col" class="d">Line</th><th scope="col">${any ? "Over, in this script" : "Over"}</th><th scope="col" class="w">Lean</th><th scope="col" class="w">Average</th><th scope="col"><span class="smSr">Add to script</span></th></tr></thead><tbody>${body || `<tr><td colspan="6">No lines match those filters.</td></tr>`}</tbody></table></div>
        ${total > rows.length ? `<button type="button" class="gsMore" data-gs-more>Show all ${total} lines</button>` : ""}
        <p class="smNote">${any ? `“Over, in this script” is how often the line goes over in the simulated games that fit your picks. “No clear move” means the change is within what luck alone gives with this many games.` : `How often each line goes over across all simulated games, after the model's pull toward the book's line.`}${ctx.booked ? "" : " No book has posted player lines for this game yet, so each line here is the model's own middle."}</p>
        ${flagged ? `<p class="smAlert gsWarnNote"><b>Check note.</b> ${o.league === "nfl" ? "In real games from 2021 to 2025, a quarterback's passing numbers barely moved with who won or by how much. The simulator links them more strongly, so treat those rows as overstated." : "This season's real games are too few to confirm how a blowout moves a top scorer's points, and they lean the other way from the simulator."}</p>` : ""}</details>`;
    }
    const notes = () => `<details class="smCard gsHow"><summary>How this works, and how far to trust it</summary>
      <p class="smNote">The page plays this game thousands of times in your browser with the same play-by-play engine the model uses, and keeps every player's box score from every game. Picking “${esc(ctx.game[0]?.label || "a winner")}” keeps only the games where that happened, then counts how often each line went over in those.</p>
      <p class="smNote">Each line's usual chance is the published one, pulled toward the book's line. The games in your browser only decide which results go together.</p>
      <p class="smNote"><b>Checked against real games.</b> We compared 18 kinds of NFL links with every game from 2021 to 2025, and 10 kinds of NBA links with this season. 17 of the NFL links were within 5 points of real games: a quarterback's yards with his receivers' (real +15, simulator +15), receivers and backs with the game total, the lead back with winning (+12 and +10). One was off: the simulator ties a quarterback's passing yards to a big win much more than real games do (+8 against 0), so those rows carry a note. One was close to the bar: real quarterbacks throw more in a blowout loss, and the simulator hardly shows it. Nine of the 10 NBA links matched within what one season can show.</p>
      <p class="smNote"><b>What it is not.</b> This is a way to think a game through, not a list of picks. The model hasn't been shown to beat the books, it doesn't know news that broke after its last run (${esc(o.when(ctx.file.meta.as_of))}), and no combination price here has been tested against results.</p></details>`;

    function paint() {
      if (!live()) return;
      const w = work();
      el.querySelector("[data-gs-out]").innerHTML = scriptCard() + togetherCard(w) + moversCard(w) + offersCard(w) + tableCard(w) + notes();
      return w;
    }
    // Plays more games while too few fit the picks.
    async function deepen() {
      const mine = ++turn;
      for (;;) {
        const w = work();
        if (!w.all || w.all.hits >= ENOUGH || sample.m >= sample.most || mine !== turn || !live()) return;
        const to = Math.min(sample.most, sample.m * 2), note = el.querySelector("[data-gs-run]");
        await Core.run(sample, to, done => { if (note && live()) note.innerHTML = `<p class="smNote gsBusy" role="status">Few games fit this script, so playing more: ${count(done)} of ${count(to)}…</p>`; return live() && mine === turn; }, o.boxOf);
        if (note) note.innerHTML = "";
        if (mine !== turn || !live()) return;
        paint();
      }
    }
    async function open() {
      const mine = ++turn, row = games.find(g => g.game === st.game);
      el.innerHTML = `${picker()}<div data-gs-run><p class="smNote gsBusy" role="status">Loading ${esc(row.away.abbr)} at ${esc(row.home.abbr)}…</p></div><div data-gs-out></div>`;
      el.querySelector(".gsGames [aria-pressed=true]")?.scrollIntoView?.({ block: "nearest", inline: "center" });
      try {
        if (kept?.id !== row.game || kept.as_of !== row.as_of) {
          const file = await o.get(row.file);
          if (!file.setup) throw new Error("old");
          const { rows, booked } = rowsOf(file, o.league, o), game = o.league === "nba" ? NbaEngine.prepare(file.setup) : SimEngine.prepare(await o.get(file.setup.engine), file.setup);
          kept = { id: row.game, as_of: row.as_of, ctx: { file, rows, booked, o, game: gameLegs(file, o.league) }, sample: Core.start(o.league, file, game, rows.map(r => r.key)) };
        }
        if (mine !== turn || !live()) return;
        ({ ctx, sample } = kept); ctx.o = o;
        // An address typed by hand can hold picks that can't both happen. The later one wins, as when tapping.
        st.codes = st.codes.filter(c => legOf(c, ctx)).reduce((kept, c) => [...kept.filter(k => !clash(legOf(c, ctx), k)), c], []);
        const note = el.querySelector("[data-gs-run]");
        if (sample.m < FIRST) await Core.run(sample, FIRST, done => { if (live() && mine === turn) note.innerHTML = `<p class="smNote gsBusy" role="status">Playing ${esc(row.away.abbr)} at ${esc(row.home.abbr)} ${count(FIRST)} times: ${count(done)} done…</p><progress max="${FIRST}" value="${done}"></progress>`; return live() && mine === turn; }, o.boxOf);
        if (mine !== turn || !live()) return;
        note.innerHTML = "";
        paint(); deepen();
        // The books' current prices come after the page is up, and it never waits for them.
        costs = null;
        Promise.resolve(o.prices?.(row.espn)).then(c => { if (c && st.game === row.game && sample === kept?.sample && live()) { costs = c; paint(); } }).catch(() => {});
      } catch (e) {
        if (mine !== turn || !live()) return;
        el.querySelector("[data-gs-run]").innerHTML = `<p class="smAlert" role="status">${e.message === "old" ? "This game was simulated before game scripts existed. It opens after its next run." : "This game couldn't be played here. Reload the page and try again."}</p>`;
      }
    }
    const clash = (leg, c) => { const l = legOf(c, ctx); return !l || leg.group && l.group === leg.group || leg.row?.key && l.row?.key === leg.row.key || leg.plays != null && l.plays === leg.plays; };
    function toggle(code) {
      const at = st.codes.indexOf(code);
      if (at >= 0) st.codes.splice(at, 1);
      else {
        const leg = legOf(code, ctx); if (!leg) return;
        // One pick about the margin, one about the total, one side of a line, and a player either plays or sits.
        st.codes = st.codes.filter(c => !clash(leg, c));
        if (st.codes.length >= LEGS) st.codes.shift();
        st.codes.push(code);
      }
      changed();
    }
    function changed() { o.changed?.(st.game, st.codes); paint(); deepen(); }
    el.addEventListener("click", e => {
      // What the reader opened or folded stays that way when the numbers are drawn again.
      const fold = e.target.closest("summary")?.parentElement; if (fold?.matches("[data-gs-all]")) st.all = !fold.open; else if (fold?.matches(".gsOwn")) st.own = !fold.open;
      const b = e.target.closest("button"); if (!b || !el.contains(b)) return;
      const d = b.dataset;
      if (d.gsGame) { if (d.gsGame !== st.game) { st.game = d.gsGame; st.codes = []; st.team = st.market = "all"; st.more = false; o.changed?.(st.game, st.codes); open(); } }
      else if (d.gsLeg) { e.stopPropagation(); if (sample) toggle(d.gsLeg); }
      else if (d.gsDrop) toggle(d.gsDrop);
      else if ("gsClear" in d) { st.codes = []; changed(); }
      else if ("gsMore" in d) { st.more = true; paint(); }
      else if ("gsPrice" in d) o.price({ game: st.game, ...deskLegs(legs()), at: clock });
      else if ("gsCopy" in d || "gsShare" in d) {
        const w = work(); if (!w.all) return;
        const text = summary(w), done = t => { const n = el.querySelector("[data-gs-copied]"); if (n) n.textContent = t; };
        if ("gsShare" in d) navigator.share({ text }).catch(() => {});
        else (navigator.clipboard?.writeText(text) || Promise.reject()).then(() => done("Copied."), () => done("Copying isn't allowed here. Share the page's address instead."));
      }
    });
    el.addEventListener("change", e => { const k = e.target.dataset?.gsSet; if (k) { st[k] = e.target.value; st.more = false; paint(); } });
    el.addEventListener("input", e => { if (e.target.id !== "gsPrice") return; st.price = e.target.value; const w = work(); if (w.all) el.querySelector("#gsVerdict").innerHTML = verdict(w.all.p); });
    open();
    return { game: () => st.game, codes: () => st.codes };
  }
  return { mount, needs, gameLegs, rowsOf, legOf, deskLegs };
})();
if (typeof module !== "undefined") module.exports = ScriptPage;
