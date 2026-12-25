// First TD, a section of the Simulator tab. Uses the site's helpers from index.html. The numbers come from data/firsttd, written by firsttd/export.py.
const firsttdRoot = document.getElementById("firsttdView"), firsttdButton = document.getElementById("firsttdButton");
const { openFirstTd, drawFirstTd, firstTdState, firstTdHash, readFirstTdHash, firstTdFor, firstTdSection, firstTdPlayer, simGame } = (() => {
  const root = firsttdRoot, esc = v => escapeHtml(String(v ?? ""));
  const MARKETS = { game_first: "First TD", team_first: "Team's first TD", anytime: "Anytime TD" }, TABS = [["board", "Board"], ["games", "By game"], ["history", "History"], ["record", "Model record"]];
  const ft = { tab: "board", game: null, player: null, market: "game_first", book: "", at: "all", pos: "all", q: "", limit: 30, filters: false, team: "", bucket: "game_first", span: "past", dir: "", index: null, files: new Map(), record: null, state: "idle", missing: 0, ladder: false, folds: new Map() };

  // -- Words and numbers ---------------------------------------------------------------------------------------------
  const finite = v => typeof v === "number" && Number.isFinite(v);
  const pct = v => !finite(v) ? "—" : v > 0 && v < .001 ? "<0.1%" : v > .999 && v < 1 ? ">99.9%" : (v * 100).toFixed(Math.abs(v) < .995 ? 1 : 0) + "%";
  const whole = v => !finite(v) ? "—" : v > 0 && v < .005 ? "<1%" : Math.round(v * 100) + "%";
  const points = v => !finite(v) ? "—" : (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(1);
  const price = v => !finite(v) ? "—" : v > 0 ? "+" + Math.round(v) : "−" + Math.abs(Math.round(v));
  const cents = v => !finite(v) ? "—" : (v >= 0 ? "+" : "−") + "$" + Math.abs(v).toFixed(2);
  const breakEven = a => a < 0 ? -a / (100 - a) : 100 / (a + 100), payout = a => a < 0 ? 100 / -a : a / 100;
  // This tab shows the reader's own time zone.
  const clock = new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
  const exact = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });
  const day = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  const time = (iso, f = clock) => { const d = new Date(iso); return iso && !Number.isNaN(+d) ? f.format(d) : "—"; };
  const asOf = (f, prices) => `<p class="ftAsOf">As of <time datetime="${esc(f.meta.as_of)}">${esc(time(f.meta.as_of))}</time>${prices && f.meta.market?.books?.length ? `. First TD chances follow prices from ${esc(f.meta.market.books.join(", "))}` : ""}</p>`;
  const options = (list, value) => list.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(value) ? "selected" : ""}>${esc(l)}</option>`).join("");
  const sideName = (f, side) => f.meta[side].abbr, title = f => `${f.meta.away.abbr} @ ${f.meta.home.abbr}`;
  const started = f => Date.parse(f.meta.kickoff) <= Date.now(), unsure = p => finite(p.p_active) && p.p_active < .9, plays = p => finite(p.p_active) && p.p_active > 0 ? p.p_active : 1;
  const weekTag = f => new Set(files().map(x => x.meta.week)).size > 1 && f.meta.week !== files()[0].meta.week ? ` · ${esc(nflWeekShort(f.meta.week))}` : "";
  const statusText = p => p.p_active === 0 ? "Out" : unsure(p) ? `To be confirmed, ${whole(p.p_active)} to play` : "";
  const credits = `<p class="ppNote ftCredits">Data: nflverse (past plays, snaps, rosters, injuries) and ESPN (schedule, betting lines, play times). Estimates, not advice.</p>`;
  const files = () => [...ft.files.values()].sort((a, b) => Date.parse(a.meta.kickoff) - Date.parse(b.meta.kickoff) || a.meta.game_id.localeCompare(b.meta.game_id));

  // -- Prices the reader types in ------------------------------------------------------------------------------------
  const KEY = "pbp-firsttd-prices-v1";
  let typed = {};
  try { typed = JSON.parse(localStorage.getItem(KEY)) || {}; for (const k in typed) if (!(Date.now() - typed[k][1] < 12 * 864e5)) delete typed[k]; } catch { typed = {}; }
  const priceKey = (f, p, market) => [f.meta.game_id, p.id, market].join("|");
  function setPrice(key, text) {
    const v = /^\s*even\s*$/i.test(text) ? 100 : Number(String(text).trim().replace(/[−–]/, "-"));
    if (!String(text).trim()) delete typed[key];
    else if (!Number.isFinite(v) || Math.abs(v) < 100) { showToast("Type American odds, like +850 or -120."); return false; }
    else typed[key] = [Math.round(v), Date.now()];
    try { localStorage.setItem(KEY, JSON.stringify(typed)); } catch { /* kept until the page closes */ }
    return true;
  }
  // The price to compare with. A typed price has no other players to remove the book's cut with, so it is judged against its break-even chance.
  // Books refund a player who never plays, so his chance here is the one he has if he plays.
  // Edges stay hidden until the model has passed its test against closing prices, which the files say with edges_shown.
  const edgesOn = f => f?.meta?.edges_shown === true;
  function offer(f, p, market = ft.market) {
    const mine = typed[priceKey(f, p, market)], model = p[market] / plays(p);
    if (mine) { const need = breakEven(mine[0]); return { price: mine[0], need, novig: null, edge: edgesOn(f) ? model - need : null, ev: edgesOn(f) ? model * (1 + payout(mine[0])) - 1 : null, book: "Your price", typed: true }; }
    const found = Object.entries(p.books || {}).filter(([b, m]) => m?.[market] && (!ft.book || b === ft.book)).map(([b, m]) => ({ ...m[market], ...(edgesOn(f) ? {} : { edge: null, ev: null }), book: b, need: breakEven(m[market].price) }));
    return found.sort((a, b) => (b.ev ?? -9) - (a.ev ?? -9) || a.need - b.need)[0] || null;
  }
  const books = () => [...new Set(files().flatMap(f => f.players.flatMap(p => Object.keys(p.books || {}))))].sort();

  // -- Notes about how fresh a projection is -------------------------------------------------------------------------
  function warnings(f) {
    const now = Date.now(), kick = Date.parse(f.meta.kickoff), made = Date.parse(f.meta.as_of), hours = (Math.min(now, kick) - made) / 36e5, out = (f.meta.flags || []).filter(x => !/^No sportsbook prices/.test(x)).map(x => /[.!?]$/.test(x) ? x : x + ".");
    if (now >= kick) out.unshift("This game has started. These are the numbers from before kickoff.");
    else if (hours > 26) out.unshift(`These numbers are ${Math.round(hours)} hours old. News since then isn't in them.`);
    if (!f.meta.inactives_known) out.push(now >= kick || kick - now < 80 * 6e4 ? "The inactive list wasn't in this run, so a player shown here may not have played." : "Inactives aren't known yet. They come out about 90 minutes before kickoff.");
    return out;
  }
  const alerts = (f, p) => { const w = warnings(f).filter(x => !p || !/^Not certain to play/.test(x)); if (p && statusText(p)) w.unshift(statusText(p) + "."); return w.length ? `<ul class="ftWarn">${w.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""; };
  const fold = (key, name, body) => `<details data-ft-fold="${key}" ${ft.folds.get(key) ? "open" : ""}><summary>${name}</summary>${body}</details>`;

  // -- Board ---------------------------------------------------------------------------------------------------------
  // The bets that aren't on a named player: each team's defense or special teams, and no touchdown at all.
  function extras(f) {
    const row = (id, name, team, pos, v) => ({ id, name, team, pos, extra: true, game_first: v, fair: { game_first: v < .0005 ? null : american(v) }, p_active: 1 });
    return [...["away", "home"].map(s => row("dst-" + s, `${sideName(f, s)} defense or special teams`, s, "D/ST", f.team[s + "_dst"])), row("none", "No touchdown", "", "No TD", f.team.none)];
  }
  const american = v => Math.round(v >= .5 ? -100 * v / (1 - v) : 100 * (1 - v) / v);
  // All upcoming leaves out games that have kicked off, unless one is picked or nothing else is left.
  const boardFiles = () => { const all = files(), next = all.filter(f => !started(f)); return ft.at !== "all" ? all.filter(f => f.meta.game_id === ft.at) : ft.dir || !next.length ? all : next; };
  function boardRows() {
    const q = pfNormalize(ft.q), rows = [];
    for (const f of boardFiles()) for (const p of [...f.players, ...extras(f)]) {
      if (p.p_active === 0) continue;
      if (ft.pos !== "all" && p.pos !== ft.pos || !finite(p[ft.market])) continue;
      const team = p.team ? sideName(f, p.team) : "";
      if (q && !pfNormalize(p.name).includes(q) && pfNormalize(team) !== q && !(p.id === "none" && ["home", "away"].some(s => pfNormalize(sideName(f, s)) === q))) continue;
      rows.push({ f, p, team, o: offer(f, p) });
    }
    return rows.sort((a, b) => (b.o?.edge != null) - (a.o?.edge != null) || (a.o?.edge != null ? b.o.edge - a.o.edge : 0) || b.p[ft.market] - a.p[ft.market]);
  }
  const priceInput = (f, p, market = ft.market) => { const k = priceKey(f, p, market), v = typed[k]; return `<input class="ftPrice" data-price="${esc(k)}" type="text" inputmode="text" autocomplete="off" placeholder="+000" value="${v ? (v[0] > 0 ? "+" : "") + v[0] : ""}" aria-label="Type a book's price for ${esc(p.name)}, ${esc(MARKETS[market])}">`; };
  const weekSelect = (cls = "") => ft.index.weeks.length > 1 ? `<label class="${cls}">Week<select data-ft="dir">${options([["", "All upcoming"], ...ft.index.weeks.map(w => [w.dir, nflWeekName(w.week)])], ft.dir)}</select></label>` : "";
  function boardHtml() {
    const all = files(), list = books(), rows = boardRows(), shown = rows.slice(0, ft.limit), priced = rows.some(r => r.o && !r.o.typed), found = [...new Set([...all.flatMap(f => f.players.map(p => p.pos)), ...(ft.market === "game_first" ? ["D/ST", "No TD"] : [])])], order = ["QB", "RB", "WR", "TE"], anyOffer = rows.some(r => r.o), hasEdge = rows.some(r => finite(r.o?.edge)), used = boardFiles(), hidden = all.length - used.length;
    const positions = found.sort((a, b) => a.includes("D") - b.includes("D") || (order.indexOf(a) + 9) % 9 - (order.indexOf(b) + 9) % 9 || a.localeCompare(b)), n = [ft.at !== "all", ft.pos !== "all", ft.book, ft.dir].filter(Boolean).length;
    const oldest = used.reduce((a, f) => a && a.meta.as_of < f.meta.as_of ? a : f, null), going = used.filter(started).length;
    const seg = `<div class="ftSeg" role="group" aria-label="Bet type">${Object.entries(MARKETS).map(([k, v]) => `<button type="button" data-market="${k}" aria-pressed="${ft.market === k}">${v}</button>`).join("")}</div>`;
    const filters = `<div class="ppFilters board ftFilters ${ft.filters ? "open" : ""}"><label class="find">Find<input data-ft="q" type="search" placeholder="Player or team" value="${esc(ft.q)}"></label><button type="button" class="ppMoreFilters" data-filters aria-expanded="${ft.filters}">Filters${n ? " · " + n : ""}</button><label class="extra">Game<select data-ft="at">${options([["all", "All games"], ...all.map(f => [f.meta.game_id, title(f)])], ft.at)}</select></label><label class="extra">Position<select data-ft="pos">${options([["all", "All positions"], ...positions.map(p => [p, p])], ft.pos)}</select></label>${list.length ? `<label class="extra">Book<select data-ft="book">${options([["", "Best price"], ...list.map(b => [b, b])], ft.book)}</select></label>` : ""}${weekSelect("extra")}</div>`;
    const note = priced && !hasEdge ? "Sorted by our chance, which follows the sportsbooks' prices with their cut removed. We don't show edges, because the model hasn't yet beaten closing prices." : priced ? "Sorted by edge: our chance minus the book's chance once its cut is removed. A big edge often means news we don't have, so check it before trusting it." : "No free source we use has touchdown prices, so players are ranked by our chance. Type your book's price to see the chance it needs.";
    const kind = priced ? "priced" : anyOffer ? "" : "bare";
    const row = ({ f, p, team, o }) => {
      const good = o && o.ev > 0, about = `${p.team ? `${esc(team)} ${p.team === "home" ? "vs" : "@"} ${esc(sideName(f, p.team === "home" ? "away" : "home"))}` : esc(title(f))}${p.extra ? "" : ` · ${esc(p.pos)}`}${weekTag(f)}${unsure(p) ? ` · <em>${whole(p.p_active)} to play</em>` : ""}`;
      return `<div class="ftRow ${kind}" role="row"><span role="cell"><button type="button" class="ftName" ${p.extra ? `data-open-game="${esc(f.meta.game_id)}"` : `data-player="${esc(f.meta.game_id + "|" + p.id)}"`}>${esc(p.name)}</button><small>${about}</small></span><span role="cell"><b>${pct(p[ft.market])}</b></span>${priced ? `<span role="cell" class="wide">${o && finite(o.novig) ? pct(o.novig) : "—"}</span>` : ""}<span role="cell">${price(p.fair?.[ft.market])}</span>${priced ? `<span role="cell">${o ? price(o.price) + `<small>${esc(o.book)}</small>` : "—"}</span>` : ""}<span role="cell" class="ftEnter">${priceInput(f, p)}</span>${anyOffer ? `<span role="cell" class="ftEdge ${good ? "hot" : ""}">${o && !hasEdge ? `<b>${pct(o.need)}</b>` : o ? `<b>${points(o.edge)}</b><small>${cents(o.ev)} per $1</small>` : `<span class="ftBlank">—</span>`}</span>` : ""}</div>`;
    };
    return seg + filters + `<p class="ppNote tight">${note}</p>${oldest ? `<p class="ftAsOf">${used.length} ${used.length === 1 ? "game" : "games"} · numbers from ${esc(time(oldest.meta.as_of))}${going ? ` · ${going === used.length ? "all" : going + " of " + used.length} started` : ""}${hidden && ft.at === "all" ? ` · ${hidden} started, under Games` : ""}</p>` : ""}`
      + (rows.length ? `<div class="ppList ftBoard" role="table" aria-label="${esc(MARKETS[ft.market])} chances"><div class="ftRow ftHead ${kind}" role="row"><span role="columnheader">Player</span><span role="columnheader">Model</span>${priced ? `<span role="columnheader" class="wide">No-vig</span>` : ""}<span role="columnheader">Fair</span>${priced ? `<span role="columnheader">Book</span>` : ""}<span role="columnheader" class="ftEnter">Your price</span>${anyOffer ? `<span role="columnheader">${hasEdge ? "Edge" : "Needs"}</span>` : ""}</div>${shown.map(row).join("")}${rows.length > shown.length ? `<button type="button" class="ppMore" data-more>Show more (${rows.length - shown.length})</button>` : ""}</div>` : `<p class="ppNote">No players match those filters.</p>`)
      + `<p class="ppNote"><b>Model</b> is our overall chance, which counts the chance he sits out. <b>Fair</b> is the price with no profit for anyone <b>if he plays</b>, because books refund a bet on a player who never takes the field. ${hasEdge ? "<b>Edge</b> is in percentage points and also assumes he plays. With a price you type, it's measured against the chance you need to break even. The <b>dollars</b> are what each $1 bet would win or lose on average if our chance is right, and they turn green only when that's a gain." : "<b>Needs</b> is how often he must score, in games he plays, for the price to break even."} These are estimates and they miss often: even the likeliest first scorer usually isn't it.</p>${credits}`;
  }

  // -- One game ------------------------------------------------------------------------------------------------------
  const colors = { home: "var(--ft-a)", away: "var(--ft-b)", dst: "var(--ft-c)", none: "var(--ft-n)" };
  function outcomes(f) {
    const t = f.team, h = sideName(f, "home"), a = sideName(f, "away");
    return [["away", `${a} offense`, t.away_offense], ["home", `${h} offense`, t.home_offense], ["dst", "Defense or special teams", t.home_dst + t.away_dst, `${a} ${pct(t.away_dst)}, ${h} ${pct(t.home_dst)}`], ["none", "No touchdown", t.none]];
  }
  function stack(f, small) {
    const list = outcomes(f), label = list.map(([, n, v]) => `${n} ${pct(v)}`).join(", ");
    const bar = `<div class="ftStack" role="img" aria-label="${esc("Who scores the first touchdown: " + label)}">${list.map(([k, n, v, more]) => `<i style="flex-grow:${Math.max(v, .004)};background:${colors[k]}" data-tip="${esc(`${n}: ${pct(v)}${more ? ` (${more})` : ""}`)}">${v > .2 ? `<b>${whole(v)}</b>` : ""}</i>`).join("")}</div>`;
    return bar + `<ul class="ftLegend">${list.filter(([k]) => !small || k !== "none").map(([k, n, v, more]) => `<li><i style="background:${colors[k]}"></i>${esc(n)} <b>${pct(v)}</b>${more && !small ? `<small>${esc(more)}</small>` : ""}</li>`).join("")}</ul>`;
  }
  const top = (f, n) => [...f.players].sort((a, b) => b.game_first - a.game_first).slice(0, n);
  function gamesHtml() {
    const list = [...files()].sort((a, b) => started(a) - started(b)), pick = weekSelect();
    return `${pick ? `<div class="ppFilters ftOne">${pick}</div>` : ""}<p class="ppNote">Who scores the first touchdown in each game.</p><div class="ppGrid">${list.map(f => `<section class="ppCard ftGame"><h2><button type="button" class="ftName" data-open-game="${esc(f.meta.game_id)}">${esc(title(f))}</button></h2><p class="ftWhen">${esc(time(f.meta.kickoff))}${weekTag(f)}${started(f) ? " · <em>Started</em>" : ""}</p>${stack(f, true)}<table><thead><tr><th>Likeliest first scorers</th><th>Team</th><th>Model</th><th>Fair</th></tr></thead><tbody>${top(f, 3).map(p => `<tr><th><button type="button" class="ftName plain" data-player="${esc(f.meta.game_id + "|" + p.id)}">${esc(p.name)}</button></th><td>${esc(sideName(f, p.team))}</td><td>${pct(p.game_first)}</td><td>${price(p.fair?.game_first)}</td></tr>`).join("")}</tbody></table>${asOf(f)}</section>`).join("")}</div>${credits}`;
  }
  function ladder(f) {
    const market = ft.market, all = [...f.players].filter(p => finite(p[market]) && p.p_active !== 0).sort((a, b) => b[market] - a[market]), list = all.slice(0, ft.ladder ? all.length : 12), rows = list.map(p => { const o = offer(f, p, market); return { p, m: p[market], b: o ? o.novig ?? o.need : null, o }; }), out = f.players.filter(p => p.p_active === 0), rest = market === "game_first" ? [...extras(f).map(p => [p.team ? sideName(f, p.team) + " D/ST" : p.name, p.game_first, p.team || "none"]), ...(ft.ladder ? [["Anyone else", (f.other?.home?.game_first || 0) + (f.other?.away?.game_first || 0), "none"]] : [])] : [];
    const max = Math.max(.05, ...rows.flatMap(r => [r.m, r.b || 0])) * 1.04, step = [.02, .05, .1, .2, .25].find(s => max / s <= 4.5) || .25, ticks = Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step), at = v => (v / max * 100).toFixed(2) + "%", any = rows.some(r => r.b !== null), doubt = rows.some(r => unsure(r.p));
    return `<section class="ppCard"><div class="ppBar"><h2>Player ladder</h2><div><select data-ft="market" aria-label="Bet type">${options(Object.entries(MARKETS), market)}</select></div></div>
    <ul class="ftLegend"><li><i class="dot" style="background:${colors.away}"></i>${esc(sideName(f, "away"))}, our chance</li><li><i class="dot" style="background:${colors.home}"></i>${esc(sideName(f, "home"))}, our chance</li>${any ? `<li><i class="gem"></i>The book's chance if he plays</li>` : ""}${doubt ? `<li><i class="dot hollow" style="--c:var(--pp-text-muted)"></i>Not confirmed to play</li>` : ""}</ul>
    <div class="ftLadder">${rows.map(({ p, m, b, o }) => `<button type="button" data-player="${esc(f.meta.game_id + "|" + p.id)}" data-tip="${esc(`${p.name} (${sideName(f, p.team)}): model ${pct(m)}${unsure(p) ? `, ${whole(p.p_active)} to play` : ""}${b === null ? "" : `, ${o.typed ? "your price needs" : "book"} ${pct(b)}${finite(o.edge) ? `, edge ${points(o.edge)} points` : ""} if he plays`}`)}"><span>${esc(p.name)}</span><span class="track">${ticks.map(t => `<s style="left:${at(t)}"></s>`).join("")}${b === null ? `<u style="left:0;width:${at(m)};background:${colors[p.team]}"></u>` : `<u class="gap" style="left:${at(Math.min(m, b))};width:${at(Math.abs(m - b))}"></u><i class="gem" style="left:${at(b)}"></i>`}<i class="dot ${unsure(p) ? "hollow" : ""}" style="left:${at(m)};--c:${colors[p.team]};background:${colors[p.team]}"></i></span><b>${pct(m)}</b></button>`).join("")}${rest.map(([n, v, k]) => `<div class="other"><span>${esc(n)}</span><span class="track">${ticks.map(t => `<s style="left:${at(t)}"></s>`).join("")}<u style="left:0;width:${at(v)};background:${colors[k]}"></u><i class="dot" style="left:${at(v)};background:${colors[k]}"></i></span><b>${pct(v)}</b></div>`).join("")}<div class="axis" aria-hidden="true"><span></span><span class="track">${ticks.map(t => `<em style="left:${at(t)}">${Math.round(t * 100)}%</em>`).join("")}</span><b></b></div></div>
    ${all.length > 12 ? `<button type="button" class="ppText" data-ladder>${ft.ladder ? "Show the top 12" : `Show all ${all.length} players`}</button>` : ""}${any ? "" : `<p class="ppNote">No book prices for this game, so only our chance is shown. A price typed on the board appears here too.</p>`}${out.length ? `<p class="ppNote">Out: ${esc(out.map(p => `${p.name} (${sideName(f, p.team)})`).join(", "))}.</p>` : ""}${asOf(f, true)}</section>`;
  }
  function gameHtml() {
    const f = ft.files.get(ft.game), back = `<button type="button" class="ppBack" data-back="games">← All games</button>`;
    if (!f) return back + `<p class="ppNote">There are no first touchdown numbers for that game.</p>`;
    const t = f.team, a = sideName(f, "away"), h = sideName(f, "home"), m = f.meta, tile = (name, v, more) => `<div><small>${name}</small><strong>${v}</strong><small>${more}</small></div>`, late = t.drives?.length ? Math.max(0, 1 - t.none - t.drives.reduce((n, d) => n + d.p, 0)) : 0;
    const drives = [...(t.drives || []).map(d => [String(d.n), d.p, `Drive ${d.n} of the game`]), ["Later", late, "Any later drive"]], big = Math.max(...drives.map(d => d[1]));
    const spread = finite(m.spread) ? m.spread === 0 ? "Even" : `${m.spread > 0 ? h : a} −${Math.abs(m.spread)}` : "", schedule = pfSchedule("nfl").some(g => String(g.id) === String(m.espn));
    return `${back}<section class="ppCard ftTop"><h1>${esc(title(f))}</h1><p class="ftWhen">${esc(time(m.kickoff))}${spread ? ` · ${esc(spread)}` : ""}${finite(m.total) ? `, total ${m.total}` : ""}</p>${alerts(f)}<h2>Who scores first</h2>${stack(f)}${asOf(f)}</section>
    <div class="ppBig ftTiles">${tile(`${esc(a)} gets the opening kickoff`, whole(t.receives.away), `${esc(h)} ${whole(t.receives.home)}`)}${tile("Touchdown on the opening drive", pct(t.opening_td.home + t.opening_td.away), `${esc(a)} ${pct(t.opening_td.away)}, ${esc(h)} ${pct(t.opening_td.home)}`)}${tile("First touchdown in the 1st quarter", "about " + whole(t.q1), "either team, a rougher estimate")}${tile("Scores at least one", `${whole(t.first_for_team.away)} / ${whole(t.first_for_team.home)}`, `${esc(a)} / ${esc(h)}`)}</div>
    <div class="ppCols">${ladder(f)}<div class="ppStack"><section class="ppCard"><h2>Which drive it comes on</h2><div class="ftCols" role="img" aria-label="${esc(drives.map(d => `${d[2]}: ${pct(d[1])}`).join("; "))}">${drives.map(([n, v, tip]) => `<div data-tip="${esc(`${tip}: ${pct(v)}`)}"><b>${whole(v)}</b><i style="height:${(v / big * 100).toFixed(1)}%"></i><small>${n}</small></div>`).join("")}</div><p class="ppNote">Both teams' drives counted together. No touchdown at all: ${pct(t.none)}.</p>${asOf(f)}</section>
    <section class="ppCard"><h2>On the ground or through the air</h2><table><thead><tr><th>First TD of the game</th><th>Rush</th><th>Pass</th></tr></thead><tbody>${["away", "home"].map(s => `<tr><th>${esc(sideName(f, s))}</th><td>${pct(t.split[s].rush)}</td><td>${pct(t.split[s].pass)}</td></tr>`).join("")}</tbody></table>${asOf(f)}</section></div></div>
    <div class="ppGrid">${["away", "home"].map(s => `<section class="ppCard"><h2>${esc(m[s].name || m[s].abbr)}: recent first touchdowns</h2>${historyTable(f.history?.[s] || [])}</section>`).join("")}</div>
    ${schedule ? `<div class="ppLinks ftLinks"><button type="button" data-preview="${esc(m.espn)}">Game page</button></div>` : ""}${Object.keys(m.rules || {}).length ? `<section class="ppCard ftRules">${fold("rules", "How books settle it", `<table><tbody>${Object.entries(m.rules).map(([b, r]) => `<tr><th>${esc(b)}</th><td>${esc(String(r).split(/;\s*/).map(x => x[0].toUpperCase() + x.slice(1)).join(". "))}.</td></tr>`).join("")}</tbody></table>`)}</section>` : ""}<p class="ppNote">Made by our ${esc(m.source)}${m.seed != null ? `, seed ${esc(m.seed)}` : ""}.</p>${credits}`;
  }

  // -- One player ----------------------------------------------------------------------------------------------------
  // Bars over his last games. A hollow bar is a game he left early or barely played.
  function bars(list, parts, max, fmt, name) {
    const text = g => parts.map(p => `${p.name.toLowerCase()} ${fmt(p.of(g))}`).join(", ");
    return `<div class="ftBars" role="img" aria-label="${esc(`${name}, oldest first: ` + list.map(g => `week ${g.week} ${text(g)}${g.partial ? ", partial game" : ""}`).join("; "))}">${list.map(g => { const total = parts.reduce((n, p) => n + p.of(g), 0); return `<div data-tip="${esc(`Week ${g.week} vs ${g.opp}: ${text(g)}${g.snap_n != null ? ` (${g.snap_n} snaps)` : ""}${g.partial ? ". Partial game" : ""}`)}"><span class="col"><b>${fmt(total)}</b>${parts.filter(p => p.of(g) > 0).reverse().map(p => `<i class="${g.partial ? "hollow" : ""}" style="height:${(p.of(g) / max * 100).toFixed(1)}%;--c:${p.color}"></i>`).join("")}</span><small>W${esc(g.week)}<br>${esc(g.opp)}</small></div>`; }).join("")}</div>`;
  }
  function usage(f, p) {
    const list = p.recent || [], num = v => String(Math.round(v || 0)), rz = [{ name: "Carries", color: "var(--ft-a)", of: g => g.rz_carries || 0 }, { name: "Targets", color: "var(--ft-b)", of: g => g.rz_targets || 0 }], most = Math.max(3, ...list.map(g => (g.rz_carries || 0) + (g.rz_targets || 0)), ...list.map(g => g.goal_touches || 0));
    if (!list.length) return `<section class="ppCard"><h2>Recent usage</h2><p class="ppNote">No recent games to show.</p></section>`;
    return `<section class="ppCard ftUsage"><h2>Last ${list.length} ${list.length === 1 ? "game" : "games"}</h2>${list.some(g => g.partial) ? `<ul class="ftLegend"><li><i style="background:var(--pp-text-muted)"></i>Normal game</li><li><i class="hollow" style="--c:var(--pp-text-muted)"></i>Partial game</li></ul>` : ""}
    <h3>Share of snaps</h3>${bars(list, [{ name: "Snaps", color: "var(--ft-a)", of: g => g.snaps || 0 }], 1, whole, "Share of snaps")}
    <h3>Red zone chances</h3><ul class="ftLegend"><li><i style="background:var(--ft-a)"></i>Carries</li><li><i style="background:var(--ft-b)"></i>Targets</li></ul>${bars(list, rz, most, num, "Red zone chances")}
    <h3>Goal-line touches</h3>${bars(list, [{ name: "Touches", color: "var(--ft-a)", of: g => g.goal_touches || 0 }], most, num, "Goal-line touches")}
    ${fold("usage", "Show as a table", `<div class="ftScroll"><table><thead><tr><th>Game</th><th>Snaps</th><th>Carries</th><th>Targets</th><th>RZ car.</th><th>RZ tgt.</th><th>Goal line</th><th>TDs</th></tr></thead><tbody>${[...list].reverse().map(g => `<tr><th>W${esc(g.week)} ${esc(g.opp)}${g.partial ? " <em>partial</em>" : ""}</th><td>${whole(g.snaps)}</td>${["carries", "targets", "rz_carries", "rz_targets", "goal_touches", "tds"].map(k => `<td>${num(g[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`)}${asOf(f)}</section>`;
  }
  function playerHtml() {
    const f = ft.files.get(ft.game), p = f?.players.find(p => p.id === ft.player), back = `<button type="button" class="ppBack" data-back="${f ? "game" : "board"}">← ${f ? esc(title(f)) : "Board"}</button>`;
    if (!p) return back + `<p class="ppNote">There are no first touchdown numbers for that player in this game.</p>`;
    const g = pfSchedule("nfl").find(g => String(g.id) === String(f.meta.espn)), color = g?.[p.team]?.color, [mean, low, high] = p.snaps || [], sold = Object.keys(p.books || {}).length > 0;
    return `${back}<section class="ppCard ftTop"><div class="nameLine">${nameBadge(p.name, color)}<div><h1>${esc(p.name)}</h1><p class="ftWhen">${esc(sideName(f, p.team))} ${p.team === "home" ? "vs" : "@"} ${esc(sideName(f, p.team === "home" ? "away" : "home"))} · ${esc(p.pos)} · ${esc(time(f.meta.kickoff))}</p></div></div>${alerts(f, p)}
    <div class="ftScroll"><table class="ftPrices ${sold ? "" : "bare"}"><thead><tr><th>Bet</th><th>Model</th><th>Fair</th>${sold ? "<th>Book</th>" : ""}<th>Your price</th><th>${edgesOn(f) ? "Edge" : "Needs"}</th></tr></thead><tbody>${Object.entries(MARKETS).map(([k, n]) => { const o = offer(f, p, k); return `<tr><th>${n}</th><td data-label="Model"><b>${pct(p[k])}</b></td><td data-label="Fair">${price(p.fair?.[k])}</td>${sold ? `<td data-label="Book">${o && !o.typed ? `${price(o.price)}<small>${esc(o.book)}${finite(o.novig) ? ", " + pct(o.novig) + " no-vig" : ""}</small>` : "—"}</td>` : ""}<td data-label="Your price">${priceInput(f, p, k)}</td><td data-label="${edgesOn(f) ? "Edge" : "Needs"}" class="${o?.ev > 0 ? "hot" : ""}">${o && !edgesOn(f) ? pct(o.need) : o ? `${points(o.edge)}<small>${cents(o.ev)} per $1</small>` : "—"}</td></tr>`; }).join("")}</tbody></table></div><p class="ppNote">Model is his overall chance. ${edgesOn(f) ? "Fair and edge are if he plays." : "Fair is if he plays. Needs is how often he must score for the price to break even."}</p>${asOf(f, true)}</section>
    <div class="ppCols">${usage(f, p)}<div class="ppStack"><section class="ppCard"><h2>What we expect</h2><table><tbody><tr><th>Chance of playing</th><td>${whole(p.p_active)}</td></tr><tr><th>Share of snaps if playing</th><td>${whole(mean)}${finite(low) ? `<small>likely ${whole(low)} to ${whole(high)}</small>` : ""}</td></tr><tr><th>Share of the team's rushing TDs</th><td>${whole(p.rush_share)}</td></tr><tr><th>Share of the team's receiving TDs</th><td>${whole(p.pass_share)}</td></tr><tr><th>Share of goal-line chances</th><td>${whole(p.goal_line_share)}</td></tr></tbody></table>${asOf(f)}</section>${p.reasons?.length ? `<section class="ppCard"><h2>What moved him</h2><ul class="ftReasons">${p.reasons.map(r => `<li>${esc(r[0].toUpperCase() + r.slice(1))}</li>`).join("")}</ul></section>` : ""}<div class="ppLinks"><button type="button" data-player-page>Player page</button></div></div></div><p class="ppNote">The first touchdown is one play, so even good numbers miss most of the time.</p>${credits}`;
  }

  // -- First touchdown history ---------------------------------------------------------------------------------------
  const kinds = { rush: "Run", pass: "Catch", return: "Return" };
  const inSchedule = id => pfSchedule("nfl").find(g => String(g.id) === String(id) && g.statusName !== "STATUS_SCHEDULED");
  function historyTable(list) {
    if (!list.length) return `<p class="ppNote">No games saved.</p>`;
    return `<ul class="ftHist">${list.map(h => { const none = h.unit === "none", how = none ? "" : h.unit === "offense" ? kinds[h.kind] || "" : h.unit === "defense" ? "Defense" : "Special teams"; return `<li><div><strong>${none ? "No touchdown" : esc(h.scorer)}</strong><small>${[how, finite(h.yards) && !none ? h.yards + " yds" : "", none ? "" : `${h.qtr > 4 ? "OT" : "Q" + h.qtr} ${esc(h.clock)}`].filter(Boolean).join(" · ")}${h.game_first && !none ? ` · <em>game's first</em>` : ""}</small></div><div><span>${h.home === false ? "@" : "vs"} ${esc(h.opp)}, ${esc(nflWeekShort(h.week))}${h.season === ft.index?.season ? "" : " " + esc(h.season)}</span><small>${h.wall ? esc(time(h.wall, exact)) : esc(time(h.date, day))}</small></div>${!none && inSchedule(h.espn) ? `<button type="button" class="ppText" data-play="${esc([h.espn, h.qtr, h.clock, h.wall || "", h.scorer].join("|"))}" aria-label="Open ${esc(h.scorer)}'s touchdown in the play-by-play">Play ›</button>` : ""}</li>`; }).join("")}</ul>`;
  }
  function historyHtml() {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone.replace(/^.*\//, "").replace(/_/g, " ") + " time";
    const teams = [...new Map(files().flatMap(f => ["away", "home"].map(s => [f.meta[s].abbr, [f.meta[s].abbr, f.meta[s].name || f.meta[s].abbr, f.history?.[s] || []]]))).values()].sort((a, b) => a[1].localeCompare(b[1])), list = teams.find(t => t[0] === ft.team) || teams[0];
    if (!list) return "";
    const n = list[2].length, first = list[2].filter(h => h.game_first && h.unit !== "none").length;
    return `<div class="ppFilters ftOne"><label>Team<select data-ft="team">${options(teams, list[0])}</select></label></div><section class="ppCard"><h2>${esc(list[1])}</h2>${n ? `<p>Scored the game's first touchdown in ${first} of ${n} recent games. That's too few games to say much alone.</p>` : ""}${historyTable(list[2])}</section><p class="ppNote">Each team's own first touchdown in its last 10 games. Times are the real moment of the play in your time zone (${esc(zone)}), from the play log, and aren't available for past seasons. The game clock is from the snap, so the play-by-play can show a few seconds less. “Play” opens it in the play-by-play.</p>${credits}`;
  }
  // The play in the open game that best fits: same quarter, a touchdown, closest in real time, then on the game clock.
  function findTouchdown(row) {
    const [, q, clk, wall, scorer] = row, last = pfNormalize(String(scorer).replace(/\s+(?:jr|sr|ii|iii|iv|v)\.?$/i, "").split(/[\s.]+/).at(-1));
    let from = null, best = null;
    const pick = plays => { let low = Infinity, found = null; for (const p of plays) { if (Number(p.q) !== Number(q) || !/touchdown/i.test(p.tx) && !p.sc || !pfNormalize(p.tx).includes(last)) continue; const real = wall && p.wc ? Math.abs(Date.parse(p.wc) - Date.parse(wall)) / 1000 : NaN, off = Number.isFinite(real) ? real : Math.abs(clockSeconds(p.clk) - clockSeconds(clk)); if (off < low) { low = off; found = p; } } return low < 240 ? found : null; };
    return (p, i, plays) => { if (from !== plays) { from = plays; best = pick(plays); } return p === best; };
  }

  // -- Track record --------------------------------------------------------------------------------------------------
  function calibration(list) {
    const all = list; list = all.filter(c => c.n >= 30); if (!list.length) list = all;
    const w = Math.max(280, Math.min(560, (root.clientWidth || 360) - 34)), h = Math.min(340, w * .8), l = 40, b = 38, r = 12, t = 12, max = Math.min(1, Math.max(...list.flatMap(c => [c.predicted, c.high ?? c.actual])) * 1.08), step = [.05, .1, .2, .25].find(s => max / s <= 5.5) || .25;
    const x = v => l + v / max * (w - l - r), y = v => h - b - v / max * (h - b - t), ticks = Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step);
    return `<svg class="ftCal" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc("Our chance against how often it happened. " + list.map(c => `${c.bucket}: said ${pct(c.predicted)}, happened ${pct(c.actual)}, ${c.n} times`).join("; "))}">${ticks.map(v => `<line class="grid" x1="${l}" x2="${w - r}" y1="${y(v)}" y2="${y(v)}"/><text x="${l - 6}" y="${y(v) + 4}" text-anchor="end">${Math.round(v * 100)}%</text><text x="${x(v)}" y="${h - b + 17}" text-anchor="middle">${Math.round(v * 100)}%</text>`).join("")}<line class="ideal" x1="${x(0)}" y1="${y(0)}" x2="${x(max)}" y2="${y(max)}"/>${list.map(c => `<g data-tip="${esc(`${c.bucket}: we said ${pct(c.predicted)}, it happened ${pct(c.actual)} of ${c.n.toLocaleString()} (likely ${pct(c.low)} to ${pct(c.high)})`)}"><rect x="${x(c.predicted) - 12}" y="${t}" width="24" height="${h - b - t}" fill="transparent"/>${finite(c.low) ? `<line class="range" x1="${x(c.predicted)}" x2="${x(c.predicted)}" y1="${y(c.low)}" y2="${y(Math.min(c.high, max))}"/>` : ""}<circle cx="${x(c.predicted)}" cy="${y(c.actual)}" r="5"/></g>`).join("")}<text x="${(l + w - r) / 2}" y="${h - 4}" text-anchor="middle">Our chance</text></svg>`;
  }
  const calTable = list => `<table><thead><tr><th>Our chance</th><th>Times</th><th>Said</th><th>Happened</th></tr></thead><tbody>${list.map(c => `<tr><th>${esc(c.bucket)}</th><td>${c.n.toLocaleString()}</td><td>${pct(c.predicted)}</td><td>${pct(c.actual)}<small>${finite(c.low) ? `${pct(c.low)} to ${pct(c.high)}` : ""}</small></td></tr>`).join("")}</tbody></table>`;
  const score = v => !finite(v) ? "—" : String(+v.toFixed(4));
  // The saved test names in plain words. Tests not listed here go under "More tests".
  const TESTS = { "Player-level first TD log loss, whole game": ["Who scores the game's first touchdown", "log"], "Team-level first TD log loss": ["Which team scores first", "log"], "First scorer among the top 3 names": ["First scorer was one of the top 3 names", "hit"],
    "Team first TD Brier, per player": ["Each player's chance of his team's first touchdown", "miss"], "Anytime TD Brier, per player": ["Each player's chance of any touchdown", "miss"] };
  function tests(list) {
    const row = (x, known) => {
      const [name, kind] = known || [x.name, /top \d/i.test(x.name) ? "hit" : ""], show = kind === "hit" ? pct : v => finite(v) ? v.toFixed(3) : "—", m = /difference ([+−-]?[\d.]+), 95% range ([+−-]?[\d.]+) to ([+−-]?[\d.]+)/.exec(x.note || ""), [low, high] = m ? [m[2], m[3]].map(v => Number(v.replace("−", "-"))) : [];
      const good = m && (kind === "hit" ? low > 0 : high < 0), bad = m && (kind === "hit" ? high < 0 : low > 0), gap = v => kind === "hit" ? points(v) : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(Math.max(Math.abs(low), Math.abs(high)) < .002 ? 4 : 3);
      return `<tr><th>${esc(name)}<small>${m ? `<span class="ftVerdict ${good ? "hot" : ""}">${good ? "Better" : bad ? "Worse" : "Too close to call"}</span> · gap likely ${gap(low)} to ${gap(high)}${kind === "hit" ? " points" : ""}` : esc(x.note || "")}</small></th><td>${show(x.model)}</td><td>${show(x.baseline)}</td></tr>`;
    };
    const table = rows => `<table class="ftTests"><thead><tr><th>Test</th><th>Model</th><th>Simpler</th></tr></thead><tbody>${rows}</tbody></table>`, main = list.filter(x => TESTS[x.name]), more = list.filter(x => !TESTS[x.name]);
    if (!main.length) return table(more.map(x => row(x)).join(""));
    return table(main.map(x => row(x, TESTS[x.name])).join("")) + (more.length ? fold("tests", "More tests", table(more.map(x => row(x)).join(""))) : "");
  }
  function recordHtml() {
    const rec = ft.record, back = rec?.backtest;
    if (!back) return `<p class="ppNote">The track record hasn't been saved yet. Until it is, treat every number here as untested.</p>`;
    const s = back.seasons || [], both = back.metrics_2026?.length, now = both && ft.span === "now", years = `${s[0]} to ${s.at(-1)}`, games = now ? back.games_2026 : back.games, list = (now ? back.metrics_2026 : back.metrics) || [];
    const cal = (now ? back.calibration_2026 : back.calibration)?.[ft.bucket] || [], m = back.market, live = rec.live, when = `<p class="ftAsOf">As of ${esc(time(rec.updated))}</p>`, hit = l => l?.find(x => /top 3/.test(x.name)), a = hit(back.metrics), b = hit(back.metrics_2026);
    const span = both ? `<div class="ftSeg ftSpan" role="group" aria-label="Seasons">${[["past", years], ["now", "2026"]].map(([k, v]) => `<button type="button" data-span="${k}" aria-pressed="${(now ? "now" : "past") === k}">${esc(v)}</button>`).join("")}</div>` : "";
    return `<section class="ppCard"><h2>Do the chances hold up?</h2><p>We replayed ${back.games.toLocaleString()} games from ${esc(years)}${both ? `, then ${back.games_2026.toLocaleString()} from 2026,` : ""} in order, using only what was known before each kickoff.${a ? ` One of our three likeliest names scored first in ${whole(a.model)} of ${both ? "the older games" : "them"}${b ? ` and ${whole(b.model)} of the 2026 games. The simpler method got ${whole(a.baseline)} and ${whole(b.baseline)}` : ""}.` : ""}</p>${span}<div class="ftSeg" role="group" aria-label="Bet type">${Object.entries(MARKETS).map(([k, v]) => `<button type="button" data-bucket="${k}" aria-pressed="${ft.bucket === k}">${v}</button>`).join("")}</div>${cal.length ? `<h3>How often it happened, ${now ? "2026" : esc(years)}</h3><div class="ftCalWrap">${calibration(cal)}<div><p class="ppNote">When we said 10%, did it happen about 10% of the time? Dots on the dashed line are perfect. Each upright line is the range the real rate likely sits in.${cal.some(c => c.n < 30) ? " Groups with under 30 cases are in the table only." : ""}</p>${calTable(cal)}</div></div>` : `<p class="ppNote">Nothing saved for this bet type.</p>`}${when}</section>
    <div class="ppGrid"><section class="ppCard"><h2>Against a simpler method${both ? `, ${now ? "2026" : esc(years)}` : ""}</h2>${tests(list)}<p class="ppNote">Except for the top 3 row, numbers are error scores, so <b>lower is better</b>. The first two are “log loss”, which punishes being confident and wrong. The others are the average squared miss (“Brier score”). The simpler method splits each team's expected points from the betting line by its players' recent usage and average touchdown rates. ${finite(games) ? `${games.toLocaleString()} games. ` : ""}If the likely gap includes zero, it could be luck.</p>${when}</section>
    <div class="ppStack"><section class="ppCard"><h2>Against the books</h2>${m ? `<p>On ${m.games.toLocaleString()} games with prices, the error score (log loss, lower is better) was ${score(m.log_loss_model)} for the model and ${score(m.log_loss_market)} for the book.</p>${m.bets ? `<p>Betting $1 on each of ${m.bets.toLocaleString()} edges returned <b>${points(m.roi)}%</b>, with a range of ${points(m.roi_low)}% to ${points(m.roi_high)}%.${m.roi_low < 0 && m.roi_high > 0 ? " That range includes zero, so this could be luck." : ""}</p>` : ""}` : `<p>Assume this doesn't beat a sportsbook. On 209 games of 2026, the books' closing prices named the first scorer better than the models this one was built from. So where we have prices our numbers follow them, and we show no edges until a final test after the season is passed.</p>`}${when}</section>
    <section class="ppCard"><h2>Published projections, graded</h2>${live?.games ? `<p>${live.games} graded ${live.games === 1 ? "game" : "games"}. One of our top three picks scored first in ${whole(live.top3)} of them. Error score (log loss, lower is better) ${score(live.log_loss_model)}, against ${score(live.log_loss_baseline)} for the simpler method.</p>${live.weeks?.length ? `<table><thead><tr><th>Week</th><th>Games</th><th>Top 3 hit</th><th>Error</th></tr></thead><tbody>${live.weeks.map(w => `<tr><th>${esc(nflWeekName(w.week))}</th><td>${w.games}</td><td>${w.top3_hits}</td><td>${score(w.log_loss)}</td></tr>`).join("")}</tbody></table>` : ""}` : `<p>None yet. Games shown on this tab are graded here after they're played.</p>`}${when}</section></div></div>${back.notes?.length ? `<section class="ppCard ftNotes"><h2>Limits</h2><ul class="ftReasons">${back.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></section>` : ""}${credits}`;
  }

  // -- Drawing -------------------------------------------------------------------------------------------------------
  function drawFirstTd() {
    if (state.view !== "firsttd") return;
    const active = root.contains(document.activeElement) ? document.activeElement : null, attr = active && [...active.attributes].find(a => a.name.startsWith("data-") && a.name !== "data-tip"), caret = active?.dataset.ft === "q" ? active.selectionStart : null;
    const one = ft.tab === "game" || ft.tab === "player", head = `<h1>Game simulator</h1><nav class="ppTabs" aria-label="Simulator"><button type="button" data-sim="#sim">Games</button><button type="button" data-sim="here" aria-current="page">First TD</button><button type="button" data-sim="#sim/record">Track record</button></nav><h2 class="ftTitle">First touchdown</h2>`, nav = `<nav class="ppTabs ftNav" aria-label="First touchdown">${TABS.map(([k, n]) => `<button type="button" data-tab="${k}" ${ft.tab === k ? 'aria-current="page"' : ""}>${n}</button>`).join("")}</nav>`;
    let html;
    if (ft.tab === "record" && ft.state !== "loading" && ft.state !== "idle") html = head + nav + recordHtml();
    else if (ft.state === "idle" || ft.state === "loading") html = head + `<p class="ppNote" role="status">Loading games…</p>`;
    else if (ft.state === "none") html = head + nav + `<p class="ppNote" role="status">No games have been published yet. Check back closer to the next week of games.</p>`;
    else if (ft.state === "failed") html = head + nav + `<p class="ppNote" role="status">Couldn't load the numbers. Check your connection.</p><button type="button" class="ppBack" data-retry>Try again</button>`;
    else html = (one ? "" : head + nav + (ft.missing ? `<p class="ppNote" role="status">${ft.missing} ${ft.missing === 1 ? "game" : "games"} didn't load.</p>` : "")) + ({ board: boardHtml, games: gamesHtml, game: gameHtml, player: playerHtml, history: historyHtml })[ft.tab]();
    hideTip(); root.innerHTML = html;
    if (attr) { const el = root.querySelector(`[${attr.name}="${CSS.escape(attr.value)}"]`); el?.focus({ preventScroll: true }); if (caret !== null) el?.setSelectionRange(caret, caret); }
  }
  const tip = document.createElement("div");
  tip.className = "ftTip"; tip.hidden = true; document.body.append(tip);
  function hideTip() { tip.hidden = true; }
  function showTip(el, x, y) {
    tip.textContent = el.dataset.tip; tip.hidden = false;
    const box = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight, cx = x ?? box.left + box.width / 2, cy = (y ?? box.top) - h - 12;
    tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, cx - w / 2)) + "px"; tip.style.top = (cy < 8 ? (y ?? box.bottom) + 18 : cy) + "px";
  }
  root.addEventListener("pointermove", e => { const el = e.target.closest("[data-tip]"); el ? showTip(el, e.clientX, e.clientY) : hideTip(); });
  root.addEventListener("pointerdown", e => { const el = e.target.closest("[data-tip]"); el ? showTip(el, e.clientX, e.clientY) : hideTip(); });
  root.addEventListener("pointerleave", hideTip); addEventListener("scroll", hideTip, { passive: true });
  root.addEventListener("focusin", e => { if (e.target.dataset.tip && e.target.matches(":focus-visible")) showTip(e.target); });
  root.addEventListener("focusout", hideTip);
  let width = 0; addEventListener("resize", () => { if (state.view === "firsttd" && ft.tab === "record" && root.clientWidth !== width) { width = root.clientWidth; drawFirstTd(); } });

  // -- Loading -------------------------------------------------------------------------------------------------------
  const get = f => fetch("data/firsttd/" + f, { cache: "no-cache" }).then(r => { if (r.status === 404) return null; if (!r.ok) throw Error("Unavailable"); return r.json(); });
  let ticket = 0;
  // Loads the week picked, or with no pick every week from the current one on.
  async function load(dir = ft.dir) {
    const mine = ++ticket, quiet = ft.state === "ready" && dir === ft.dir && (!ft.game || ft.files.has(ft.game)); if (!quiet) { ft.state = "loading"; drawFirstTd(); }
    try {
      const [index, record] = await Promise.all([get("index.json"), get("record.json").catch(() => null)]);
      if (mine !== ticket) return;
      ft.index = index; ft.record = record || ft.record; ft.loaded = Date.now();
      const all = index?.weeks || [], now = all.findIndex(w => w.dir === index.current), next = all.slice(now < 0 ? -1 : now);
      let weeks = all.filter(w => w.dir === dir); if (!weeks.length) { dir = ""; weeks = next; }
      if (ft.game && !weeks.some(w => w.games.includes(ft.game))) { const old = all.find(w => w.games.includes(ft.game)); if (old) { dir = next.includes(old) ? "" : old.dir; weeks = dir ? [old] : next; } }
      const ids = weeks.flatMap(w => w.games.map(id => `${w.dir}/${id}.json`));
      if (!ids.length) { ft.files = new Map(); ft.state = "none"; drawFirstTd(); return; }
      const got = await Promise.all(ids.map(f => get(f).catch(() => null)));
      if (mine !== ticket) return;
      if (quiet && !got.some(Boolean)) return;
      ft.dir = dir; ft.files = new Map(got.filter(Boolean).map(f => [f.meta.game_id, f])); ft.missing = got.filter(f => !f).length; ft.state = ft.files.size ? "ready" : "failed";
      if (ft.at !== "all" && !ft.files.has(ft.at)) ft.at = "all";
      if (ft.book && !books().includes(ft.book)) ft.book = "";
    } catch { if (mine !== ticket || quiet) return; ft.state = "failed"; }
    drawFirstTd();
  }

  // -- Links and events ----------------------------------------------------------------------------------------------
  const firstTdState = () => ({ tab: ft.tab, game: ft.game, player: ft.player });
  const firstTdHash = () => "#firsttd" + (ft.tab === "board" ? "" : ft.tab === "game" ? "/game/" + encodeURIComponent(ft.game) : ft.tab === "player" ? "/player/" + encodeURIComponent(ft.game) + "/" + encodeURIComponent(ft.player) : "/" + ft.tab);
  function readFirstTdHash(hash) {
    const [tab, game, player] = hash.split("/").slice(1).map(v => { try { return decodeURIComponent(v); } catch { return ""; } });
    if (tab === "player" && game && player) return { tab, game, player };
    if (tab === "game" && game) return { tab, game };
    return { tab: ["games", "history", "record"].includes(tab) ? tab : "board" };
  }
  function openFirstTd(restore = false, to = null) {
    Object.assign(ft, { tab: "board", game: null, player: null }, to || {});
    state.view = "firsttd";
    if (restore) replaceAppHistory(); else pushAppHistory();
    const known = !ft.game || ft.files.has(ft.game) || ft.state !== "ready", stale = Date.now() - (ft.loaded || 0) > 10 * 6e4;
    render(); window.scrollTo(0, 0);
    if (ft.state !== "loading" && (ft.state !== "ready" || !known || stale)) load();
  }
  const go = to => { ft.from = ft.tab === "board" ? window.scrollY : ft.from; Object.assign(ft, { game: null, player: null, ladder: false }, to); pushAppHistory(); drawFirstTd(); window.scrollTo(0, to.tab === "board" ? ft.from || 0 : 0); };
  firsttdButton.onclick = () => openFirstTd();
  root.addEventListener("input", e => { if (e.target.dataset.ft === "q") { ft.q = e.target.value; ft.limit = 30; drawFirstTd(); } });
  root.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.dataset.price) e.target.blur(); });
  root.addEventListener("change", e => {
    const el = e.target, key = el.dataset.ft;
    if (el.dataset.price) { setPrice(el.dataset.price, el.value); setTimeout(drawFirstTd, 0); return; } // after focus has moved on
    if (!key || key === "q") return;
    if (key === "dir") { load(el.value); return; }
    ft[key] = el.value; ft.limit = 30; drawFirstTd();
  });
  root.addEventListener("toggle", e => { if (e.target.dataset?.ftFold) ft.folds.set(e.target.dataset.ftFold, e.target.open); }, true);
  root.addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if (d.sim) d.sim === "here" ? go({ tab: "board" }) : openSim(false, d.sim);
    else if (d.tab) go({ tab: d.tab });
    else if (d.player) { const [game, player] = d.player.split("|"); go({ tab: "player", game, player }); }
    else if (d.openGame) go({ tab: "game", game: d.openGame });
    else if (d.back) go(d.back === "game" ? { tab: "game", game: ft.game } : { tab: d.back });
    else if (d.market) { ft.market = d.market; ft.limit = 30; drawFirstTd(); }
    else if (d.span) { ft.span = d.span; drawFirstTd(); }
    else if (d.bucket) { ft.bucket = d.bucket; drawFirstTd(); }
    else if ("filters" in d) { ft.filters = !ft.filters; drawFirstTd(); }
    else if ("more" in d) { ft.limit += 40; drawFirstTd(); }
    else if ("ladder" in d) { ft.ladder = !ft.ladder; drawFirstTd(); }
    else if ("retry" in d) load();
    else if (d.play) { const row = d.play.split("|"), g = inSchedule(row[0]); if (g) openPlay("nfl", g, findTouchdown(row)); }
    else if (d.preview) { const g = pfSchedule("nfl").find(g => String(g.id) === d.preview); if (g) teamOpenGame("nfl", g); }
    else if ("playerPage" in d) { const f = ft.files.get(ft.game), p = f.players.find(p => p.id === ft.player); pfStart({ lg: "nfl", team: sideName(f, p.team), name: p.name }); }
  });
  // -- The section other pages show --------------------------------------------------------------------------------
  // The simulator and the page of an upcoming game show the same numbers as this tab, so a player never has two.
  const CLUB = { LAR: "LA", WSH: "WAS" }, kept = new Map();
  function keep(file) {
    const old = kept.get(file);
    if (old && Date.now() - old.at < 5 * 6e4) return old.got;
    const got = get(file).catch(() => { kept.delete(file); return null; });
    kept.set(file, { at: Date.now(), got });
    return got;
  }
  // Finds a game by ESPN's id and club names. Gives null when there are no numbers for it.
  async function firstTdFor(espn, away, home) {
    const index = await keep("index.json"), tail = `_${CLUB[away] || away}_${CLUB[home] || home}`;
    for (const w of [...index?.weeks || []].reverse()) for (const id of w.games.filter(id => id.endsWith(tail))) {
      const f = await keep(`${w.dir}/${id}.json`);
      if (f && String(f.meta.espn) === String(espn)) return f;
    }
    return null;
  }
  // A player's chance and fair price in games he plays, the way the simulator words its own numbers.
  function firstTdPlayer(f, id) {
    const p = f?.players.find(p => p.id === id);
    return p && finite(p.game_first) && p.p_active !== 0 ? { chance: pct(p.game_first / plays(p)), fair: price(p.fair?.game_first) } : null;
  }
  // The simulator's file for a game, found by ESPN's id. Null when it isn't simulated.
  async function simGame(espn, league = "nfl") {
    const index = await simFile("index.json", league), row = index.sample ? null : index.games?.find(g => String(g.espn) === String(espn));
    return row ? simFile(row.file, league) : null;
  }
  // What the simulator counted for each player. Its files count only sims where he plays, so the chance here adds in the ones where he sits.
  function simChances(d) {
    const cell = (v, on) => ({ chance: v * on, fair: v > 0 && v < 1 ? american(v) : null });
    return new Map((d?.players || []).map(p => { const t = p.stats.TD, any = t ? t.n.reduce((n, x, i) => n + (t.from + i > 0 ? x : 0), 0) / t.n.reduce((n, x) => n + x, 0) : 0; return [p.id, { first: cell(p.first_td || 0, p.p_play), any: cell(any, p.p_play) }]; }));
  }
  const opener = (f, p) => `data-first-td="${esc(f.meta.game_id + (p ? "|" + p.id : ""))}"`;
  // sim is the simulator's file for the same game, or null.
  function firstTdSection(f, sim) {
    const counted = simChances(sim), rank = p => counted.get(p.id)?.first.chance || 0, both = counted.size > 0;
    const list = side => {
      const all = f.players.filter(p => p.team === side && p.p_active !== 0 && finite(p.game_first)).sort((a, b) => b.game_first - a.game_first), simTop = [...all].sort((a, b) => rank(b) - rank(a)).slice(0, both ? 6 : 0);
      return all.filter((p, i) => i < 6 || simTop.includes(p));
    };
    const cell = (v, fair, cls = "") => `<td${cls && ` class="${cls}"`}>${finite(v) ? `<b>${whole(v)}</b><small>${price(fair)}</small>` : "—"}</td>`;
    const first = (v, fair) => `<td><b>${pct(v)}</b><small>${price(fair)}</small></td>`;
    const row = p => { const s = counted.get(p.id); return `<tr><th scope="row"><button type="button" class="ftOpen" ${opener(f, p)}>${esc(p.name)}</button>${unsure(p) ? `<small>${whole(p.p_active)} to play</small>` : ""}</th>${first(p.game_first, p.fair?.game_first)}${both ? first(s?.first.chance, s?.first.fair) : ""}${cell(p.anytime, p.fair?.anytime, "ftGap")}${both ? cell(s?.any.chance, s?.any.fair) : ""}</tr>`; };
    const heads = both ? `<tr><th></th><th scope="colgroup" colspan="2">First TD</th><th scope="colgroup" colspan="2" class="ftGap">Anytime TD</th></tr><tr><th scope="col">Player</th><th scope="col">Model</th><th scope="col">Sim</th><th scope="col" class="ftGap">Model</th><th scope="col">Sim</th></tr>` : `<tr><th scope="col">Player</th><th scope="col">First TD</th><th scope="col" class="ftGap">Anytime</th></tr>`;
    return `<h2>First touchdown</h2><p class="ftSub">Who scores first${both ? ", by the First TD model" : ""}</p>${stack(f)}
    <div class="ftTwo${both ? " both" : ""}">${["away", "home"].map(s => `<div><h3>${esc(f.meta[s].name || f.meta[s].abbr)}</h3><table><thead>${heads}</thead><tbody>${list(s).map(row).join("")}</tbody></table></div>`).join("")}</div>
    ${alerts(f)}<p class="ftSub">${both ? `<b>Model</b> is our first touchdown model. <b>Sim</b> counts who scored in ${sim.meta.sims.toLocaleString()} simulated games. Over the 2021 to 2025 regular seasons the two were about equally accurate. Neither has been shown to beat a sportsbook. ` : ""}The big number is the overall chance. The small one is the fair price, with no profit for anyone, if the player plays. Even the likeliest first scorer usually isn't it.</p>
    <button type="button" class="ftOpen ftAll" ${opener(f)}>All players and details</button>${both ? `<p class="ftAsOf">Model as of ${esc(time(f.meta.as_of))} · Sim as of ${esc(time(sim.meta.as_of))}</p>` : asOf(f, true)}`;
  }
  document.addEventListener("click", e => {
    const b = e.target.closest?.("[data-first-td]"); if (!b) return;
    const [game, player] = b.dataset.firstTd.split("|");
    openFirstTd(false, player ? { tab: "player", game, player } : { tab: "game", game });
  });
  return { openFirstTd, drawFirstTd, firstTdState, firstTdHash, readFirstTdHash, firstTdFor, firstTdSection, firstTdPlayer, simGame };
})();
