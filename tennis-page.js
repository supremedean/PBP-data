// The Tennis tab: matches with live set scores and win chances, player pages and match pages.
// Live scores come straight from ESPN. Past results, ratings and serve stats come from data/tennis (made by tennis/build.py).
const TennisPage = (() => {
  const COURTS = ["Hard", "Clay", "Grass"], TOURS = { atp: "Men", wta: "Women" }, SLAMS = ["154", "172", "188", "189"];
  const ESPN = "https://site.api.espn.com/apis/site/v2/sports/tennis";
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const sum = (l, f) => l.reduce((n, x) => n + f(x), 0), mean = (l, f) => l.length ? sum(l, f) / l.length : null;
  const odds = typeof Odds === "undefined" ? require("./odds.js") : Odds, pct = v => v == null ? "–" : Math.round(v * 100) + "%", one = v => v == null ? "–" : v.toFixed(1);
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : /(ch|s)$/.test(word) ? "es" : "s"}`;

  // ---------- Dates. A day runs on Eastern Time, like the rest of the site. ----------
  const dayOf = utc => { const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(utc)).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}`; };
  const addDays = (iso, n) => new Date(Date.parse(iso + "T12:00Z") + n * 864e5).toISOString().slice(0, 10);
  const dayText = (iso, o = { weekday: "short", month: "short", day: "numeric" }) => new Intl.DateTimeFormat("en-US", { ...o, timeZone: "UTC" }).format(new Date(iso + "T12:00Z"));
  const longDay = iso => dayText(iso, { weekday: "long", month: "long", day: "numeric", year: "numeric" }), shortDay = iso => dayText(iso, { month: "short", day: "numeric", year: "numeric" });
  const timeText = utc => new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "numeric", minute: "2-digit" }).format(new Date(utc)) + " ET";

  // ---------- Win chances: the same formula as tennis/ratings.py ----------
  const sigmoid = x => 1 / (1 + Math.exp(-x));
  const rating = (p, court) => p[4 + (COURTS.indexOf(court) + 1)];
  function chance(model, a, b, court, best, unranked = 200) {
    const x = [(a[4] - b[4]) / 400, (rating(a, court) - rating(b, court)) / 400, Math.log((b[2] || unranked) / (a[2] || unranked))];
    return sigmoid(x.reduce((n, v, i) => n + v * model.weights[i], 0) * (best === 5 ? model.five : 1));
  }
  const firstSet = (model, p) => sigmoid(model.first * Math.log(p / (1 - p)));

  // ---------- ESPN's scoreboard, as small objects. Singles only. ----------
  function bestOf(tour, event, stage) {
    const tid = event.split("-")[0];
    if (tour !== "atp") return 3;
    if (tid === "865") return 5;
    const early = /Qualif/.test(stage) || stage === "Group Stage";
    return SLAMS.includes(tid) && (!early || tid === "188" && stage === "Qualifying Final") ? 5 : 3;
  }
  function slim(board) {
    const out = [];
    for (const ev of board.events || []) for (const g of ev.groupings || []) {
      const name = g.grouping?.displayName; if (name !== "Men's Singles" && name !== "Women's Singles") continue;
      for (const c of g.competitions || []) {
        const tour = name[0] === "M" ? "atp" : "wta", type = c.status?.type || {}, stage = c.round?.displayName || "", two = [...c.competitors || []].sort((a, b) => a.order - b.order);
        if (two.length !== 2) continue;
        out.push({ id: String(c.id), event: ev.id, name: ev.name.trim(), major: !!ev.major, tour, utc: c.date, timed: c.timeValid !== false, state: type.state, status: type.name, detail: type.shortDetail || type.description || "", round: stage, best: bestOf(tour, ev.id, stage),
          court: c.venue?.court || "", place: c.venue?.fullName || "", tv: c.broadcast || "",
          people: two.map(p => ({ id: String(p.id), name: p.athlete?.displayName || "TBD", flag: p.athlete?.flag?.alt || "", won: !!p.winner, serving: !!p.possession, sets: (p.linescores || []).map(s => [Math.trunc(s.value ?? 0), s.tiebreak ?? null]) })) });
      }
    }
    return out;
  }
  const known = m => m.people.every(p => !p.id.startsWith("-") && p.name !== "TBD");

  // ---------- Past matches, seen from one player's side ----------
  // A stored match: id, date, event, round, best of, player A, player B, winner (0 or 1), retired, rank A, rank B, A's chance in %, sets.
  function historyOf(id, files) {
    const out = [];
    for (const f of files) for (const m of f.matches) {
      const me = String(m[5]) === id ? 0 : String(m[6]) === id ? 1 : -1; if (me < 0) continue;
      const [event, name, court, short] = f.events[m[2]];
      out.push({ id: String(m[0]), utc: m[1] + "Z", event, name, court, short, round: m[3], best: m[4], opp: String(m[6 - me]), won: m[7] === me, retired: !!m[8], rank: m[9 + me], oppRank: m[10 - me], chance: m[11] == null ? null : (me ? 100 - m[11] : m[11]) / 100, sets: m[12].map(s => me ? [s[1], s[0], s[2]] : s) });
    }
    return out.sort((a, b) => b.utc.localeCompare(a.utc));
  }
  // A stored chart: match id or null, date, event, round, surface, player A, player B, A's stats, B's stats. Stats are [whole match, set 1, set 2, ...].
  function chartsOf(id, files) {
    const out = [];
    for (const f of files) for (const c of f.matches) {
      const me = String(c[5]) === id ? 0 : String(c[6]) === id ? 1 : -1;
      if (me >= 0) out.push({ match: c[0] == null ? null : String(c[0]), utc: c[1] + "T17:00Z", court: c[4], stats: c[7 + me] });
    }
    return out;
  }
  // A set counts only when it was finished, so a retirement never drags an average down.
  const finished = s => { const hi = Math.max(s[0], s[1]), lo = Math.min(s[0], s[1]); return hi >= 6 && (hi - lo >= 2 || hi === 7); };
  function setLine(list, n) {
    const sets = list.filter(m => !m.short && m.sets[n] && finished(m.sets[n])).map(m => m.sets[n]);
    return { n: sets.length, won: mean(sets, s => +(s[0] > s[1])), mine: mean(sets, s => s[0]), theirs: mean(sets, s => s[1]), total: mean(sets, s => s[0] + s[1]), tie: mean(sets, s => +(s[0] + s[1] === 13)), over: line => mean(sets, s => +(s[0] + s[1] > line)) };
  }
  function matchLine(list, best) {
    const full = list.filter(m => !m.short && !m.retired && m.best === best && m.sets.every(finished));
    return { n: full.length, won: mean(full, m => +m.won), mine: mean(full, m => sum(m.sets, s => s[0])), theirs: mean(full, m => sum(m.sets, s => s[1])), total: mean(full, m => sum(m.sets, s => s[0] + s[1])), tie: mean(full, m => +m.sets.some(s => s[0] + s[1] === 13)), sets: mean(full, m => m.sets.length) };
  }
  // Serve points, aces, double faults, first serves in, first won, second won, break points faced, saved, return points, return won, winners, unforced.
  const SERVE = [["Aces", s => s[1]], ["Double faults", s => s[2]], ["First serves in", s => s[3], s => s[0]], ["First-serve points won", s => s[4], s => s[3]], ["Second-serve points won", s => s[5], s => s[0] - s[3]], ["Break points faced", s => s[6]], ["Break points saved", s => s[7], s => s[6]], ["Return points won", s => s[9], s => s[8]], ["Winners", s => s[10]], ["Unforced errors", s => s[11]]];
  // n is 0 for the whole match, 1 for the first set and so on. Counts are averages. Shares are pooled over all the points.
  function serveLine(charts, n) {
    const rows = charts.map(c => c.stats[n]).filter(Boolean);
    return { n: rows.length, values: SERVE.map(([, top, base]) => !rows.length ? null : base ? (sum(rows, base) ? sum(rows, top) / sum(rows, base) : null) : mean(rows, top)) };
  }
  const near = (list, rank, band) => list.filter(m => m.oppRank != null && Math.abs(m.oppRank - rank) <= band);
  const inSpan = (list, span, court, now = Date.now()) => list.filter(m => (span === "all" || (span === "52" ? Date.parse(m.utc) >= now - 364 * 864e5 : m.utc.slice(0, 4) === span)) && (court === "All" || m.court === court));
  const record = list => { const w = list.filter(m => m.won).length; return { w, l: list.length - w, share: list.length ? w / list.length : null, text: `${w}–${list.length - w}` }; };
  const scoreText = sets => sets.map(s => `${s[0]}–${s[1]}${s[2] == null ? "" : `<sup>${s[2]}</sup>`}`).join("&ensp;");

  // ---------- Address ----------
  function readHash(h = "") {
    const [, view, a, b, c] = h.replace(/^#/, "").split("/").map(decodeURIComponent), base = { view: "day", date: null, tour: "atp", id: null, rank: null };
    if (view === "day" && /^\d{4}-\d\d-\d\d$/.test(a || "")) return { ...base, date: a };
    if (view === "players") return { ...base, view, tour: TOURS[a] ? a : "atp" };
    if (view === "player" && TOURS[a] && b) return { ...base, view, tour: a, id: b, rank: +c || null };
    if (view === "match" && /^\d{4}-\d\d-\d\d$/.test(a || "") && b) return { ...base, view, date: a, id: b };
    return base;
  }
  function writeHash(s) {
    if (s.view === "players") return "#tennis/players/" + s.tour;
    if (s.view === "player") return `#tennis/player/${s.tour}/${s.id}${s.rank ? "/" + s.rank : ""}`;
    if (s.view === "match") return `#tennis/match/${s.date}/${s.id}`;
    return s.date ? "#tennis/day/" + s.date : "#tennis";
  }

  // ---------- Page ----------
  let root, changed, st, index, timer = 0, turn = 0, depth = 0; // depth: pages opened from inside the tab, so Back knows where it leads
  const files = new Map(), days = new Map();
  const get = path => { if (!files.has(path)) files.set(path, fetch("data/tennis/" + path, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error("Past matches could not be loaded."); return r.json(); }).catch(e => { files.delete(path); throw e; })); return files.get(path); };
  const board = async dates => {
    const got = await Promise.allSettled(Object.keys(TOURS).map(t => fetch(`${ESPN}/${t}/scoreboard?dates=${dates}`, { cache: "no-store", signal: AbortSignal.timeout(15000) }).then(r => { if (!r.ok) throw new Error(); return r.json(); })));
    if (got.every(g => g.status === "rejected")) throw new Error("ESPN's scores could not be loaded. Check your connection and try again.");
    return [...new Map(got.flatMap(g => g.status === "fulfilled" ? slim(g.value) : []).map(m => [m.id, m])).values()].sort((a, b) => a.utc.localeCompare(b.utc));
  };
  async function loadDay(date, fresh = 0) {
    const old = days.get(date);
    if (old && (Date.now() - old.at < fresh || !fresh && !old.list.some(m => m.state !== "post"))) return old;
    try { const now = { at: Date.now(), list: (await board(date.replaceAll("-", ""))).filter(m => dayOf(m.utc) === date) }; days.set(date, now); return now; }
    catch (e) { if (old) return { ...old, stale: true }; throw e; }
  }
  const courtOf = event => index?.surfaces[event.split("-")[0]] ?? null;
  // The chance before the match. For a finished one it is the stored number, because today's ratings already know the result.
  function chanceOf(m, players, past) {
    if (m.state === "post") { const r = past?.get(m.id); return r?.[11] == null ? null : (String(r[5]) === m.people[0].id ? r[11] : 100 - r[11]) / 100; }
    const [a, b] = m.people.map(p => players?.[m.tour]?.[p.id]);
    return a && b && Math.min(a[8], b[8]) >= index.known ? chance(index.model.tours[m.tour], a, b, courtOf(m.event), m.best, index.unranked) : null;
  }
  const isLive = m => m.state === "in";
  const statusText = m => isLive(m) ? `<b class="tnLive">Live</b>` : m.state === "pre" ? (m.timed ? timeText(m.utc) : "Time to be set") : ({ STATUS_FINAL: "Finished", STATUS_RETIRED: "Retired", STATUS_WALKOVER: "Walkover" })[m.status] || esc(m.detail);
  const seg = (attr, now, list) => `<div class="smSeg tnSeg">${list.map(([v, t]) => `<button type="button" data-${attr}="${v}" aria-pressed="${String(v) === String(now)}">${esc(t)}</button>`).join("")}</div>`;
  const nameLink = (tour, id, name, rank) => index && !String(id).startsWith("-") ? `<button type="button" class="tnName" data-player="${tour}/${esc(id)}${rank ? "/" + rank : ""}">${esc(name)}</button>` : esc(name);
  const tabs = () => `<h1>Tennis</h1><nav class="smTabs" aria-label="Tennis pages"><button type="button" data-top="day"${st.view === "day" || st.view === "match" ? ' aria-current="page"' : ""}>Matches</button><button type="button" data-top="players"${st.view === "day" || st.view === "match" ? "" : ' aria-current="page"'}>Players</button></nav>`;
  const table = (head, rows, label) => `<div class="smScroll"><table class="tnTable" aria-label="${esc(label)}"><thead><tr>${head.map(h => `<th scope="col">${h}</th>`).join("")}</tr></thead><tbody>${rows.map(([h, ...c]) => `<tr><th scope="row">${h}</th>${c.map(v => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;

  // The Skycam drawings (skyview.js) load on the main site only, and show only in The Tape look.
  const sky = () => typeof Skyview !== "undefined" && Skyview.on();
  const family = name => name.split(" ").slice(1).join(" ") || name;
  function matchCard(m, players, past, mini = false) {
    const p = chanceOf(m, players, past), live = isLive(m), most = Math.max(...m.people.map(x => x.sets.length));
    const row = (x, i) => { const other = m.people[1 - i], pre = p == null ? null : i ? 1 - p : p, rank = players?.[m.tour]?.[x.id]?.[2];
      return `<span class="tnSide${m.state === "post" && !x.won ? " lost" : ""}"><span class="tnWho">${esc(x.name)}${rank && m.state !== "post" ? ` <small>${rank}</small>` : ""}</span><span class="tnPct">${pre == null ? "" : odds.html(pre)}</span><span class="tnSets">${Array.from({ length: most }, (_, n) => { const s = x.sets[n], o = other.sets[n]; return `<b class="${s && o && s[0] > o[0] ? "up" : ""}">${s ? s[0] : ""}${s && o && s[1] != null && s[0] < o[0] ? `<sup>${s[1]}</sup>` : ""}</b>`; }).join("")}</span></span>`; };
    const inside = `<span class="tnMeta"><span>${statusText(m)}${m.round ? " · " + esc(m.round) : ""}</span><span>${esc([m.court, m.state === "post" ? "" : m.tv].filter(Boolean).join(" · "))}</span></span>${m.people.map(row).join("")}`;
    const body = mini && sky() ? `${Skyview.mini(courtOf(m.event))}<span class="tnIn">${inside}</span>` : inside, cls = `tnMatch${mini && sky() ? " tnSky" : ""}`;
    return known(m) ? `<button type="button" class="${cls}${live ? " on" : ""}" data-match="${m.id}">${body}</button>` : `<div class="${cls}">${body}</div>`;
  }
  function dayHtml(day, players, past, next) {
    const list = day.list.filter(m => (st.sex === "all" || m.tour === st.sex) && (known(m) || m.people.some(p => p.name !== "TBD"))), groups = new Map();
    for (const m of list) { const k = m.event + m.tour; groups.set(k, [...groups.get(k) || [], m]); }
    const order = m => isLive(m) ? 0 : m.state === "pre" ? 1 : 2, weight = g => (g[0].major ? 0 : 10) + Math.min(...g.map(order));
    const today = dayOf(Date.now()), bar = `<div class="tnBar"><button type="button" class="smBack" data-move="-1" aria-label="Previous day">←</button><input type="date" id="tnDate" value="${st.date || today}" aria-label="Choose a day"><button type="button" class="smBack" data-move="1" aria-label="Next day">→</button>${(st.date || today) === today ? "" : '<button type="button" class="smBack" data-top="day">Today</button>'}${seg("sex", st.sex, [["all", "All"], ["atp", "Men"], ["wta", "Women"]])}</div>`;
    const cards = [...groups.values()].sort((a, b) => weight(a) - weight(b) || a[0].name.localeCompare(b[0].name)).map(g => `<section class="tnEvent"><h2>${esc(g[0].name)}</h2><p class="smFoot tnUnder">${TOURS[g[0].tour]}${courtOf(g[0].event) ? " · " + courtOf(g[0].event) + " court" : ""}${g[0].place ? " · " + esc(g[0].place) : ""}</p><div class="tnGrid">${g.sort((a, b) => order(a) - order(b) || a.utc.localeCompare(b.utc)).map(m => matchCard(m, players, past, true)).join("")}</div></section>`).join("");
    const off = `<div class="smCard"><h2>No singles matches ${(st.date || today) === today ? "today" : "on this day"}</h2>${next?.length ? `<p class="smLead">Coming up next. Matches appear once the draw is made.</p>${table(["Tournament", "Starts", "Court"], next.map(e => [`<button type="button" class="tnName" data-day="${e.date}">${esc(e.name)}</button>`, dayText(e.date), e.court || "–"]), "Coming tournaments")}` : ""}${index ? `<p class="smRun"><button type="button" class="smBack" data-day="${dayOf(index.last_match)}">See the last matches, ${dayText(dayOf(index.last_match))}</button></p>` : ""}</div>`;
    const shown = list.some(m => chanceOf(m, players, past) != null);
    return `${tabs()}${bar}<p class="smLead tnDay">${longDay(st.date || today)}</p>${day.stale ? '<p class="smAlert">ESPN did not answer, so these scores may be behind.</p>' : ""}${cards || off}${shown ? `<p class="smFoot smEnd">Percentages are our estimate of each player's chance to win, made before the match. Small numbers after names are world rankings. Ratings include results through ${shortDay(dayOf(index.last_match))}. ${gradeText()}</p>` : ""}`;
  }
  function gradeText() {
    const t = index.model.tours, r = k => Math.round(t[k].record.right * 100);
    return `On matches since ${index.model.test_from}, which the formula never saw, its favorite won ${r("atp")}% of men's matches and ${r("wta")}% of women's. Picking the better-ranked player got ${Math.round(t.atp.ranking_only.right * 100)}% and ${Math.round(t.wta.ranking_only.right * 100)}%. It has not been tested against betting odds.`;
  }
  async function nextEvents(today) {
    const all = await board(`${today.replaceAll("-", "")}-${addDays(today, 28).replaceAll("-", "")}`).catch(() => []), first = new Map();
    for (const m of all) { const d = dayOf(m.utc); if (d > today && !/Qualif/.test(m.round) && (!first.has(m.event) || d < first.get(m.event).date)) first.set(m.event, { name: m.name, date: d, court: courtOf(m.event) }); }
    return [...first.values()].sort((a, b) => a.date.localeCompare(b.date)).slice(0, 8);
  }

  // ---------- Player and match pages ----------
  const spanBar = () => `<div class="tnBar">${seg("span", st.span, [["52", "Last 52 weeks"], ...[...index.years].reverse().slice(0, 2).map(y => [y, String(y)]), ["all", `Since ${index.years[0]}`]])}${seg("court", st.court, [["All", "All courts"], ...COURTS.map(c => [c, c])])}</div>`;
  const lineName = n => ["Match", "Set 1", "Set 2", "Set 3", "Set 4", "Set 5"][n];
  function setsTable(list) {
    const rows = [0, 1, 2, 3, 4].map(n => [lineName(n + 1), setLine(list, n)]).filter(([, r]) => r.n);
    for (const [best, name] of [[3, "Match, best of 3"], [5, "Match, best of 5"]]) { const r = matchLine(list, best); if (r.n) rows.push([name, r]); }
    return rows.length ? table(["", "Played", "Won", "Games won", "Games lost", "Total games", "With a tiebreak"], rows.map(([h, r]) => [h, r.n, pct(r.won), one(r.mine), one(r.theirs), `<b>${one(r.total)}</b>`, pct(r.tie)]), "Sets and games") : '<p class="smNote">No finished matches with this filter.</p>';
  }
  const LINES = [8.5, 9.5, 10.5, 12.5];
  function linesTable(list) {
    const s = setLine(list, 0); if (!s.n) return "";
    return `<h3 class="tnGap">First set total games</h3>${table(["Over", ...LINES], [["How often", ...LINES.map(l => pct(s.over(l)))]], "First set total games over a line")}`;
  }
  function serveTable(charts, total) {
    if (!charts.length) return `<p class="smNote">None of ${total === 1 ? "this match" : `these ${total} matches`} has been charted, so there are no aces or serve stats to show here.</p>`;
    const cols = [0, 1, 2, 3, 4, 5].map(n => serveLine(charts, n)).filter(c => c.n), f = i => v => v == null ? "–" : SERVE[i][2] ? pct(v) : one(v);
    return `${table(["Average", ...cols.map((c, n) => `${lineName(n)}<br><small>${c.n}</small>`)], SERVE.map(([h], i) => [h, ...cols.map(c => f(i)(c.values[i]))]), "Serve stats by set")}<p class="smFoot">From ${plural(charts.length, "charted match")} out of ${total} played. Small numbers are how many matches or sets each column holds. Volunteers chart mostly big matches, so weaker opponents are missing. Data: <a href="https://github.com/JeffSackmann/tennis_MatchChartingProject" target="_blank" rel="noopener">Match Charting Project</a> by Jeff Sackmann / TennisAbstract.com, <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/" target="_blank" rel="noopener">CC BY-NC-SA 4.0</a>.</p>`;
  }
  // Best court: highest share won among courts with at least ten matches.
  function bestCourt(list) {
    const all = COURTS.map(c => [c, record(list.filter(m => m.court === c))]).filter(([, r]) => r.w + r.l >= 10).sort((a, b) => b[1].share - a[1].share);
    return all.length > 1 ? all[0] : null;
  }
  function courtTable(list, charts, p) {
    const best = bestCourt(list), rows = COURTS.map(c => { const l = list.filter(m => m.court === c), r = record(l), s = setLine(l, 0), g = matchLine(l, 3), v = serveLine(charts.filter(x => x.court === c), 0); return [`${c}${best?.[0] === c ? ' <span class="tnBest">Best</span>' : ""}`, r.text, pct(r.share), pct(s.won), one(s.total), one(g.total), v.n ? one(v.values[0]) : "–", rating(p, c)]; });
    return `${best ? `<p class="smLead">Wins most on <b>${best[0].toLowerCase()}</b>: ${best[1].text}, ${pct(best[1].share)} of matches.</p>` : ""}${table(["", "Record", "Won", "First sets won", "First set games", "Best-of-3 games", "Aces a match", "Rating"], rows, "Results by court")}<p class="smFoot">Rating is today's strength on that court; 1500 is an average player when first seen. “Best” needs at least 10 matches on two courts.</p>`;
  }
  const spot = (m, names) => `<tr><th scope="row"><span class="tnOpp">${m.won ? "Beat" : "Lost to"} ${nameLink(st.tour2 || st.tour, m.opp, names[m.opp]?.[0] || "Unknown")}${m.oppRank ? ` <small>${m.oppRank}</small>` : ""}</span><small class="tnSub">${shortDay(dayOf(m.utc))} · ${esc(m.name)}${m.court ? " · " + m.court : ""}${m.round ? " · " + esc(m.round) : ""}</small></th><td class="tnScore">${scoreText(m.sets)}${m.retired ? " ret." : ""}</td>`;
  function resultsTable(list, names, charts, count, more = "more") {
    const aces = new Map(charts.filter(c => c.match).map(c => [c.match, c.stats[0][1]]));
    return `<div class="smScroll"><table class="tnTable tnList" aria-label="Matches"><thead><tr><th scope="col">Match</th><th scope="col">Score</th><th scope="col">Aces</th><th scope="col">Fair price before</th></tr></thead><tbody>${list.slice(0, count).map(m => `${spot(m, names)}<td>${aces.get(m.id) ?? "–"}</td><td>${odds.html(m.chance)}</td></tr>`).join("")}</tbody></table></div>${list.length > count ? `<p class="smRun"><button type="button" class="smBack" data-${more}>Show more</button></p>` : ""}`;
  }
  const BANDS = [5, 10, 25, 50];
  function similarCard(list, names, charts, name, rank, fixed) {
    if (!rank) return `<section class="smCard"><h2>Against similar opponents</h2><p class="smNote">${esc(name)} has no current ranking. Type one to see results against players ranked close to it.</p><label class="tnRank">Opponents ranked near <input id="tnRank" type="number" inputmode="numeric" min="1" max="200" value=""></label></section>`;
    const l = near(list, rank, st.band), r = record(l), s = setLine(l, 0), g = matchLine(l, 3), expected = l.filter(m => m.chance != null), v = serveLine(charts.filter(c => l.some(m => m.id === c.match)), 0);
    return `<section class="smCard"><h2>${esc(name)} against similar opponents</h2><div class="tnBar">${fixed ? `<p class="smLead">Opponents ranked near ${rank}, like ${esc(fixed)}.</p>` : `<label class="tnRank">Opponents ranked near <input id="tnRank" type="number" inputmode="numeric" min="1" max="200" value="${rank}"></label>`}${seg("band", st.band, BANDS.map(b => [b, "±" + b]))}</div>${l.length ? `<div class="smTiles"><div><small>Record</small><strong>${r.text}</strong></div><div><small>Won first set</small><strong>${pct(s.won)}</strong></div><div><small>First set games</small><strong>${one(s.total)}</strong></div><div><small>${v.n ? "Aces a match" : "Best-of-3 games"}</small><strong>${v.n ? one(v.values[0]) : one(g.total)}</strong></div></div>${expected.length >= 5 ? `<p class="smNote">Won ${pct(mean(expected, m => +m.won))} of these. The win chances before each match added up to ${pct(mean(expected, m => m.chance))}.</p>` : ""}${resultsTable(l, names, charts, st.near, "near")}` : `<p class="smNote">No matches against players ranked ${Math.max(1, rank - st.band)} to ${rank + st.band} with this filter.</p>`}<p class="smFoot">Rankings are from the week of each match. ESPN lists about the top 150, so lower-ranked opponents are not counted.</p></section>`;
  }
  async function pastOf(tour, serve = true) {
    const [past, charts] = await Promise.all([Promise.all(index.years.map(y => get(`${tour}-${y}.json`))), serve ? Promise.all(index.years.map(y => get(`${tour}-${y}-serve.json`))) : []]);
    return { past, charts };
  }
  async function playerHtml() {
    const [players, { past, charts }] = await Promise.all([get(st.tour + "-players.json"), pastOf(st.tour)]), p = players[st.id];
    if (!p) throw new Error("This player has no matches here.");
    const every = historyOf(st.id, past), list = inSpan(every, st.span, st.court), noCourt = inSpan(every, st.span, "All"), ch = chartsOf(st.id, charts), chart = inSpan(ch, st.span, st.court), r = record(list), s = setLine(list, 0), v = serveLine(chart, 0);
    return `${tabs()}<button type="button" class="smBack" data-back>← Back</button><div class="smHead"><div><h1>${esc(p[0])}</h1><p>${[p[1], p[2] ? `Ranked ${p[2]}` : "Not in the ranking list", p[3] ? p[3].toLocaleString("en-US") + " points" : ""].filter(Boolean).map(esc).join(" · ")}</p></div></div>${spanBar()}
<div class="smTiles tnTop"><div><small>Record</small><strong>${r.text}</strong></div><div><small>Won first set</small><strong>${pct(s.won)}</strong></div><div><small>First set games</small><strong>${one(s.total)}</strong></div><div><small>Aces a match</small><strong>${v.n ? one(v.values[0]) : "–"}</strong></div></div>
<section class="smCard"><h2>By set and by match</h2>${setsTable(list)}${linesTable(list)}<p class="smFoot">Only finished sets count. Games won and lost are averages.</p></section>
<section class="smCard"><h2>Aces and serve stats</h2>${serveTable(chart, list.length)}</section>
<section class="smCard"><h2>By court</h2>${courtTable(noCourt, inSpan(ch, st.span, "All"), p)}</section>
${similarCard(list, players, chart, p[0], st.rank || p[2])}
<section class="smCard"><h2>Matches</h2>${list.length ? resultsTable(list, players, chart, st.count) : '<p class="smNote">No matches with this filter.</p>'}</section><p class="smFoot smEnd">Tour-level main draws, plus qualifying and smaller women's events from 2022. Results through ${shortDay(dayOf(index.last_match))}.</p>`;
  }
  async function matchHtml() {
    const day = await loadDay(st.date, st.fresh), m = day.list.find(x => x.id === st.id);
    if (!m) throw new Error("This match is not on ESPN's list for that day. It may have moved to another day.");
    st.tour2 = m.tour;
    const [players, { past, charts }] = await Promise.all([get(m.tour + "-players.json"), pastOf(m.tour)]), stored = new Map(past.flatMap(f => f.matches).map(r => [String(r[0]), r])), P = chanceOf(m, { [m.tour]: players }, stored), court = courtOf(m.event), old = stored.get(m.id);
    const model = index.model.tours[m.tour], F = P == null ? null : firstSet(model, P), who = m.people.map(p => p.name), before = m.state === "post" ? l => l.filter(x => x.id !== m.id && x.utc < m.utc) : l => l;
    const now = m.state === "post" ? Date.parse(m.utc) : Date.now(), side = m.people.map(p => { const every = before(historyOf(p.id, past)), ch = before(chartsOf(p.id, charts).map(c => ({ ...c, id: c.match }))); return { every, list: inSpan(every, st.span, st.court, now), all: inSpan(every, st.span, "All", now), charts: inSpan(ch, st.span, st.court, now), rank: old ? old[String(old[5]) === p.id ? 9 : 10] : players[p.id]?.[2] ?? null }; });
    const bar = (title, v) => `<h2 class="gap">${title}</h2><div class="smWin"><span class="away" style="flex:${v}"></span><span class="home" style="flex:${1 - v}"></span></div><div class="smWinText"><span><i class="away"></i>${esc(who[0])} ${odds.html(v)}</span><span><i class="home"></i>${esc(who[1])} ${odds.html(1 - v)}</span></div>`;
    const met = side[0].every.filter(x => x.opp === m.people[1].id), cmp = side.map(s => { const f = setLine(s.list, 0), g = matchLine(s.list, m.best), v = serveLine(s.charts, 0), v1 = serveLine(s.charts, 1), val = (x, i) => x.values[i]; return [record(s.list).text, pct(f.won), one(f.mine), one(f.total), pct(f.over(9.5)), pct(f.tie), one(g.total), g.n ? g.sets.toFixed(1) : "–", one(val(v, 0)), one(val(v1, 0)), one(val(v, 1)), pct(val(v, 2)), pct(val(v, 3)), pct(val(v, 4)), pct(val(v, 6)), pct(val(v, 7)), String(v.n)]; });
    const labels = ["Record", "First sets won", "Games won in first set", "First set total games", "First set over 9.5 games", "First set tiebreaks", `Total games, best of ${m.best}`, "Sets a match", "Aces a match", "Aces in first set", "Double faults a match", "First serves in", "First-serve points won", "Second-serve points won", "Break points saved", "Return points won", "Charted matches"];
    const names = players;
    const head = `<div class="smCard"><p class="smFoot tnUnder">${esc(m.name)}${court ? ` · ${court} court` : ""}${m.round ? " · " + esc(m.round) : ""} · ${dayText(st.date)}</p>${matchCard(m, { [m.tour]: players }, stored).replace("<button type=\"button\"", "<div").replace(/<\/button>$/, "</div>")}<p class="tnLinks">${m.people.map((p, i) => players[p.id] ? nameLink(m.tour, p.id, p.name, side[1 - i].rank) : "").filter(Boolean).join("")}</p>
${P == null ? '<p class="smNote">No win chance here, because one of the players has too few earlier matches.</p>' : `${bar("Fair price to win", P)}${bar("Fair price to win the first set", F)}<p class="smFoot">Made before the match from past results${court ? `, results on ${court.toLowerCase()} courts` : ""} and rankings. It does not follow the live score or know about injuries. Ratings include results through ${shortDay(dayOf(index.last_match))}. ${gradeText()}</p>`}</div>`;
    const compare = `<h2 class="tnGap">How they compare${m.state === "post" ? " going into the match" : ""}</h2>${spanBar()}<section class="smCard">${table(["", ...who.map(esc)], labels.map((l, i) => [l, cmp[0][i], cmp[1][i]]), "How they compare")}<p class="smFoot">Aces, serve and return numbers come from the matches volunteers charted, mostly big ones. Data: <a href="https://github.com/JeffSackmann/tennis_MatchChartingProject" target="_blank" rel="noopener">Match Charting Project</a> by Jeff Sackmann / TennisAbstract.com, <a href="https://creativecommons.org/licenses/by-nc-sa/4.0/" target="_blank" rel="noopener">CC BY-NC-SA 4.0</a>.</p></section>`;
    const flat = `<section class="smCard"><h2>By court</h2>${table(["", ...COURTS], m.people.map((p, i) => [esc(p.name), ...COURTS.map(c => { const r = record(side[i].all.filter(x => x.court === c)); return r.w + r.l ? `${r.text}<br><small>${pct(r.share)}</small>` : "–"; })]), "Record by court")}</section>`;
    const rest = `<section class="smCard"><h2>Past meetings since ${index.years[0]}</h2>${met.length ? `<p class="smLead">${esc(who[0])} ${record(met).text} ${esc(who[1])}</p>${resultsTable(met, names, side[0].charts, 10)}` : '<p class="smNote">None.</p>'}</section>
${m.people.map((p, i) => side[1 - i].rank ? similarCard(side[i].list, names, side[i].charts, p.name, side[1 - i].rank, who[1 - i]) : "").join("")}`;
    const top = `${tabs()}<button type="button" class="smBack" data-back>← Back</button>`;
    if (!sky()) return `${top}${head}\n${compare}\n${flat}\n${rest}`;
    // The Skycam page: the court in its surface's color beside the score, then this match set by set when volunteers charted it.
    const own = m.people.map(p => chartsOf(p.id, charts).find(c => c.match === m.id)?.stats), most = own.every(Boolean) ? Math.min(own[0].length, own[1].length) : 0;
    const cell = (r, [, up, base]) => !r ? "–" : base ? (base(r) ? pct(up(r) / base(r)) : "–") : String(up(r));
    const bySet = most ? `<section class="smCard"><div class="tnTwo"><h2>This match, set by set</h2><span><b class="tnA">${esc(family(who[0]))}</b> then <b class="tnB">${esc(family(who[1]))}</b></span></div>${table(["", "Match", ...Array.from({ length: most - 1 }, (_, n) => `Set ${n + 1}`)], SERVE.map(row => [row[0], ...Array.from({ length: most }, (_, n) => `<b class="tnA">${cell(own[0][n], row)}</b> <b class="tnB">${cell(own[1][n], row)}</b>`)]), "This match, set by set")}<p class="smFoot">From the Match Charting Project's chart of this match.</p></section>` : "";
    const tiles = `<section class="smCard"><h2>By court</h2><div class="tnSurf">${COURTS.map(c => `<div style="background:${Skyview.surf(c)[0]}"><small>${c}</small>${m.people.map((p, i) => { const r = record(side[i].all.filter(x => x.court === c)); return `<span><span>${esc(family(p.name))}</span><b>${r.w + r.l ? r.text : "–"}</b><em>${r.w + r.l ? pct(r.share) : ""}</em></span>`; }).join("")}</div>`).join("")}</div></section>`;
    return `${top}<div class="tnSkyGrid"><div><section class="smCard tnCourt">${Skyview.court(492, 500, Skyview.night(), court, "tnc", who.map(family))}${court ? `<p class="smFoot"><b>${court} court.</b> The court takes the surface's color: green grass, orange clay, blue hard.</p>` : ""}</section>${tiles}</div><div>${head}${bySet}</div></div>\n${compare}\n${rest}`;
  }
  async function playersHtml() {
    const players = await get(st.tour + "-players.json"), q = st.q.trim().toLowerCase(), plain = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const all = Object.entries(players).filter(([, p]) => q ? plain(p[0]).includes(plain(q)) : p[2]).sort((a, b) => (a[1][2] || 1e4) - (b[1][2] || 1e4) || b[1][4] - a[1][4]);
    return `${tabs()}<div class="tnBar">${seg("tour", st.tour, Object.entries(TOURS))}<input type="search" id="tnFind" placeholder="Find a player" aria-label="Find a player" value="${esc(st.q)}"></div><section class="smCard"><h2>${q ? "Players" : "World rankings"}</h2>${all.length ? table(["Player", "Rank", "Rating", ...COURTS], all.slice(0, st.count * 5).map(([id, p]) => [`${nameLink(st.tour, id, p[0])}<small class="tnSub">${esc(p[1])}</small>`, p[2] ?? "–", p[4], ...COURTS.map(c => rating(p, c))]), "Players") : '<p class="smNote">Nobody by that name.</p>'}${all.length > st.count * 5 ? '<p class="smRun"><button type="button" class="smBack" data-more>Show more</button></p>' : ""}<p class="smFoot">Rankings from ${shortDay(dayOf(index.ranked[st.tour]))}. Ratings go up with each win and down with each loss, more so for surprises. They cover every tour-level match since 2013.</p></section>`;
  }
  async function draw({ top = false, quiet = false } = {}) {
    const mine = ++turn, put = html => { if (mine !== turn) return false; const keep = document.activeElement?.id, at = document.activeElement?.selectionStart; root.innerHTML = html; if (keep && root.querySelector("#" + keep)) { const e = root.querySelector("#" + keep); e.focus({ preventScroll: true }); if (e.type === "search") e.setSelectionRange(at, at); } return true; };
    clearTimeout(timer);
    if (!quiet) put(`${tabs()}<p class="smNote" role="status">Loading…</p>`);
    if (top) scrollTo(0, 0);
    try {
      if (!index) index = await get("index.json").catch(() => null);
      if (!index && st.view !== "day") throw new Error("Past matches could not be loaded. Check your connection.");
      if (st.view === "players") return void put(await playersHtml());
      if (st.view === "player") return void put(await playerHtml());
      const today = dayOf(Date.now()), date = st.date || today;
      if (st.view === "match") { if (!put(await matchHtml())) return; }
      else {
        const day = await loadDay(date, st.fresh), next = day.list.length || date < today ? null : await nextEvents(date);
        // Scores first; the files behind the win chances follow.
        if (!quiet && !put(dayHtml(day, null, null, next))) return;
        if (index && day.list.length) {
          const tours = [...new Set(day.list.map(m => m.tour))], year = +date.slice(0, 4), players = {}, past = new Map();
          await Promise.allSettled(tours.flatMap(t => [get(t + "-players.json").then(p => { players[t] = p; }), index.years.includes(year) && day.list.some(m => m.tour === t && m.state === "post") ? get(`${t}-${year}.json`).then(f => { for (const r of f.matches) past.set(String(r[0]), r); }) : null]));
          if (!put(dayHtml(day, players, past, next))) return;
        }
      }
      // Live scores refresh by themselves while the page is open.
      if (days.get(date)?.list.some(m => isLive(m) || m.state === "pre" && m.timed && Date.parse(m.utc) < Date.now() + 6e5)) timer = setTimeout(() => refresh(), 30000);
    } catch (e) { put(`${tabs()}<p class="smAlert" role="alert">${esc(e.message)}</p><button type="button" class="smBack" data-again>Try again</button>`); }
  }
  async function refresh() { if (document.hidden) { timer = setTimeout(() => refresh(), 5000); return; } st.fresh = 20000; try { await draw({ quiet: true }); } finally { st.fresh = 0; } }
  const go = (next, o = { top: true }) => { const old = writeHash(st); st = { ...st, count: 20, near: 8, ...next }; if (writeHash(st) !== old) depth++; changed(writeHash(st)); return draw(o); };
  function onClick(e) {
    const b = e.target.closest("button"); if (!b || !root.contains(b)) return; const d = b.dataset, quiet = { quiet: true };
    if (d.top) go(d.top === "day" ? { view: "day", date: null } : { view: "players" });
    else if (d.day) go({ view: "day", date: d.day });
    else if (d.move) go({ view: "day", date: addDays(st.date || dayOf(Date.now()), +d.move) });
    else if (d.match) go({ view: "match", id: d.match, date: st.date || dayOf(Date.now()), court: "All" });
    else if (d.player) { const [tour, id, rank] = d.player.split("/"); go({ view: "player", tour, id, rank: +rank || null }); }
    else if ("back" in d) { if (depth) history.back(); else go({ view: st.view === "match" ? "day" : "players" }); }
    else if (d.sex) { st.sex = d.sex; draw(quiet); }
    else if (d.tour) go({ tour: d.tour }, quiet);
    else if (d.span) { st.span = d.span; draw(quiet); }
    else if (d.court) { st.court = d.court; draw(quiet); }
    else if (d.band) { st.band = +d.band; draw(quiet); }
    else if ("more" in d) { st.count += 20; draw(quiet); }
    else if ("near" in d) { st.near += 20; draw(quiet); }
    else if ("again" in d) draw();
  }
  function onInput(e) {
    const t = e.target;
    if (t.id === "tnFind" && e.type === "input") { st.q = t.value; st.count = 20; draw({ quiet: true }); }
    else if (t.id === "tnDate" && e.type === "change" && /^\d{4}-\d\d-\d\d$/.test(t.value)) go({ view: "day", date: t.value });
    else if (t.id === "tnRank" && e.type === "change") { const v = Math.round(+t.value); go({ rank: v >= 1 && v <= 200 ? v : null }, { quiet: true }); }
  }
  const START = { sex: "all", span: "52", court: "All", band: 25, count: 20, near: 8, q: "", fresh: 0 };
  function mount(element, options) {
    root = element; changed = options.onChange; root.classList.add("sim", "tennis");
    // The court has a night and a day version, so a match page follows the dark mode switch.
    if (typeof MutationObserver !== "undefined" && typeof Skyview !== "undefined") { let dark = Skyview.night(); new MutationObserver(() => { const now = Skyview.night(); if (now !== dark) { dark = now; if (st?.view === "match" && !root.classList.contains("hidden")) draw({ quiet: true }); } }).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] }); }
    root.addEventListener("click", onClick); root.addEventListener("input", onInput); root.addEventListener("change", onInput);
    st = { ...START, ...readHash(options.hash) }; return draw();
  }
  const show = h => { depth = Math.max(0, depth - 1); st = { ...st, count: 20, near: 8, ...readHash(h) }; return draw(); };
  return { mount, show, refresh, stop: () => { clearTimeout(timer); turn++; }, hash: () => writeHash(st), readHash, writeHash, chance, firstSet, slim, bestOf, historyOf, chartsOf, setLine, matchLine, serveLine, near, inSpan, record, finished, bestCourt, dayOf, addDays, SERVE };
})();
if (typeof module !== "undefined") module.exports = TennisPage;

// Joins the tab to the site.
const tennisRoot = typeof document !== "undefined" && document.getElementById("leagueBtnTennis") ? document.getElementById("tennisView") : null;
function drawTennisHost() {
  const on = state.view === "tennis", b = document.getElementById("leagueBtnTennis");
  tennisRoot.classList.toggle("hidden", !on);
  document.body.classList.toggle("onTennis", on);
  if (on) b.setAttribute("aria-current", "page"); else { b.removeAttribute("aria-current"); TennisPage.stop(); }
}
function openTennis(restore = false, hash = "#tennis") {
  state.view = "tennis";
  if (tennisRoot.classList.contains("tennis")) TennisPage.show(hash || "#tennis");
  else TennisPage.mount(tennisRoot, { hash: hash || "#tennis", onChange: () => pushAppHistory() });
  if (restore) replaceAppHistory(); else pushAppHistory();
  render(); window.scrollTo(0, 0);
}
if (tennisRoot) document.getElementById("leagueBtnTennis").onclick = () => openTennis();
