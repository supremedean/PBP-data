// The News & Updates section on player, team and game pages. It reads data/news/ (news/CONTRACT.md), asks ESPN for a team's newest
// headlines, and shows what a change did to a simulator's projection. The rules for sorting and freshness are in news/model.js.
// A page asks for section(key, options) each time it draws. The same element comes back, so a chosen filter survives the redraws.
var NewsPage = (() => {
 const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
 const norm = s => String(s || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]/g, "");
 const safeUrl = u => /^https?:\/\//i.test(u || "") ? u : "";
 const PATHS = { nfl: "football/nfl", nba: "basketball/nba", nhl: "hockey/nhl", cfb: "football/college-football", cbb: "basketball/mens-college-basketball" };
 const NAMES = { nfl: "the NFL", nba: "the NBA", nhl: "the NHL", cfb: "college football", cbb: "college basketball", soccer: "soccer" };
 // ESPN keeps no injury list for these, also when the saved file can't be read to say so.
 const NO_LIST = ["cfb", "cbb", "soccer"];
 const KINDS = [["injury", "Injuries", "Injury"], ["lineup", "Lineups", "Lineup"], ["roster", "Roster", "Roster"], ["news", "News", "News"]];
 const LEVELS = { active: "Available", questionable: "Questionable", doubtful: "Doubtful", out: "Out", reserve: "Injured reserve", starting: "Starting", backup: "Not starting" };
 // ESPN's injury words can repeat, as in "Concussion Concussion".
 const tidy = s => String(s || "").replace(/\b(\w+)( \1\b)+/gi, "$1");
 // ESPN files healthy players a team leaves inactive under injuries too, due back at the next game. That was one game's choice, not an injury.
 const scratch = p => /^coach.?s decision$/i.test(p.injury || "") && /^out$/i.test(p.status || "");
 const hurtWords = (p, at) => scratch(p) ? `Inactive${at ? ` ${dayOf(at)}` : ""}, coach's decision` : [p.status, tidy(p.injury)].filter(Boolean).join(" · ");
 // Injured reserve here and "Out" on the club's report say the same thing.
 const clash = p => !!p?.conflict && !!p.club && !(p.level === "reserve" && /^out$/i.test(p.club.status));
 const DOWN = ["out", "doubtful", "reserve"], FIVE = 3e5, ROWS = 5;

 // ---------- words and times ----------
 function clock(iso) {
  if (typeof formatWallClock === "function") return formatWallClock(iso);
  const d = new Date(iso), f = o => new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", ...o }).format(d);
  return { dateStr: f({ month: "short", day: "numeric", year: "numeric" }), short: f({ hour: "numeric", minute: "2-digit" }), tz: "ET" };
 }
 const good = iso => Number.isFinite(Date.parse(iso));
 const full = iso => { if (!good(iso)) return ""; const c = clock(iso); return `${c.dateStr} ${c.short} ${c.tz}`; };
 const dayOf = iso => clock(iso).dateStr.replace(/, \d{4}$/, "");
 // The time alone today, with the date before it on any other day.
 const when = (iso, now = Date.now()) => { if (!good(iso)) return ""; const c = clock(iso), t = `${c.short} ${c.tz}`; return c.dateStr === clock(new Date(now).toISOString()).dateStr ? t : `${dayOf(iso)}, ${t}`; };
 // A date with no time, such as an expected return.
 const calendar = day => /^\d{4}-\d\d-\d\d/.test(day || "") ? new Date(day.slice(0, 10) + "T12:00:00Z").toLocaleDateString("en-US", { timeZone: "UTC", month: "short", day: "numeric" }) : "";
 function ago(iso, now = Date.now()) {
  const min = Math.floor((now - Date.parse(iso)) / 6e4);
  if (!Number.isFinite(min)) return "";
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  if (min < 1440) return `${Math.floor(min / 60)} hr ago`;
  const days = Math.floor(min / 1440);
  return `${days} ${days === 1 ? "day" : "days"} ago`;
 }
 const confidenceWord = i => i.confidence === "rumor" ? "Rumor" : i.confidence === "confirmed" ? "Confirmed" : i.kind === "news" ? "" : "Reported";

 // ---------- which items, and how much they matter ----------
 // about: { view, teams: [abbr], player: { id, name }, game: id, feed: ids ESPN listed for these teams }
 function matches(item, about) {
  const clubs = item.teams || [], people = item.players || [];
  if (about.view === "player") {
   const { id, name } = about.player, me = norm(name);
   return people.some(p => id && String(p.id) === String(id) || norm(p.name) === me && (!clubs.length || !about.teams.length || clubs.some(t => about.teams.includes(t)))) || me.length > 5 && norm(item.title).includes(me);
  }
  if (about.view === "soccer" && !about.teams.length) return true;
  return !!about.game && String(item.game) === String(about.game) || clubs.some(t => about.teams.includes(t)) || !!about.feed?.has(item.id);
 }
 function hot(item, now = Date.now()) {
  if (item.confidence === "rumor") return false;
  if (item.to && DOWN.includes(item.to) && now - Date.parse(item.at) < 48 * 36e5) return true;
  return !!globalThis.NewsModel?.breaking(item, now);
 }
 function freshness(source, now, soon) {
  if (globalThis.NewsModel) return NewsModel.freshness(source, now, { soon });
  return source?.coverage === "none" ? "none" : !source?.at ? "unavailable" : now - Date.parse(source.at) > (soon ? 27e5 : 108e5) ? "stale" : "ok";
 }
 const severity = status => { const l = globalThis.NewsModel ? NewsModel.level(status) : "questionable"; return { out: 0, doubtful: 1, questionable: 2, active: 3, reserve: 4 }[l]; };
 // One sentence about what a source can't tell us right now, or "" when it can. what: "Injury list", "Headlines" or "Roster moves".
 function sourceNote(lg, source, what, now, soon) {
  const state = freshness(source, now, soon);
  if (state === "none") return what === "Injury list" ? `ESPN keeps no injury list for ${NAMES[lg]}, so check the team.` : "";
  if (state === "unavailable") return `${what} not read yet, so we can't say what is new.`;
  if (state === "stale") return `${what} last checked ${when(source.at, now)}. This may be out of date.`;
  return source.ok === false ? `The last ${what.toLowerCase()} check failed. Showing what we had at ${when(source.at, now)}.` : "";
 }

 // ---------- the simulators ----------
 const statName = k => ({ MIN: "Minutes", TGT: "Targets", SNAPS: "Snaps" })[k] || (typeof Odds !== "undefined" && Odds.SHORT[k]) || (typeof SimPage !== "undefined" && SimPage.STAT[k]) || k;
 // How big a move is, so that yards, points and catches can be compared.
 const SCALE = { PASSY: 30, RUSHY: 10, RECY: 10, PTS: 3, MIN: 4, REB: 1.5, AST: 1.2, "3PM": .5, TGT: 1.5, RUSH: 2, CMP: 3, ATT: 4, REC: 1, SNAPS: 8, PRA: 5, "P+R": 4, "P+A": 4, "R+A": 2 };
 const weigh = (stat, a, b) => Math.abs(b - a) / (SCALE[stat] || 1);
 // Small averages, such as touchdowns, need a second decimal to show a move.
 const number = v => Number.isFinite(v) ? v.toFixed(v && Math.abs(v) < 1 ? 2 : 1) : "none";
 const abbrOf = (row, team) => team === "home" || team === "away" ? row?.[team]?.abbr || team : team;
 // players: [[id, name, team, stat, before, after], ..]
 function topMoves(players, most = 6) {
  return (players || []).filter(p => Number.isFinite(p[4]) && Number.isFinite(p[5]) && Math.abs(p[5] - p[4]) >= .05).sort((a, b) => weigh(b[3], b[4], b[5]) - weigh(a[3], a[4], a[5])).slice(0, most);
 }
 function lineText([by, total], home, away) {
  const side = !Number.isFinite(by) ? "" : by === 0 ? "pick 'em" : `${by > 0 ? home : away} −${Math.abs(by)}`;
  return [side, Number.isFinite(total) ? `total ${total}` : ""].filter(Boolean).join(", ");
 }
 const lineMoved = line => !!line?.[0] && !!line[1] && (line[0][0] !== line[1][0] || line[0][1] !== line[1][1]);
 // Every listed player: his number in the first projection, and in the newest one.
 function originalVsCurrent(doc) {
  const now = new Map();
  for (const u of doc.updates || []) for (const [id, name, team, stat, , after] of u.players || []) now.set(id + "|" + stat, { id, name, team, stat, after });
  return [...now.values()].map(x => ({ ...x, before: doc.baseline?.players?.[x.id]?.stats?.[x.stat] })).filter(x => Number.isFinite(x.before) && Number.isFinite(x.after));
 }
 const whyIds = doc => new Set((doc?.updates || []).flatMap(u => (u.why || []).map(c => c.id)));
 const samePlayer = (name, player) => norm(name) === norm(player);

 // ---------- loading ----------
 // Each answer is kept for five minutes, a failed one for half a minute. "loading" while the first read is out.
 const cache = new Map();
 function read(url, init, shape, wake) {
  let e = cache.get(url);
  if (!e) cache.set(url, e = { state: "loading", data: null, at: 0, promise: null, waiting: new Set() });
  const due = Date.now() - e.at > (e.state === "ok" ? FIVE : 3e4);
  if (due && !e.promise) {
   e.promise = fetch(url, { ...init, ...(AbortSignal.timeout ? { signal: AbortSignal.timeout(10000) } : {}) })
    .then(r => { if (!r.ok) throw Object.assign(Error("unavailable"), { status: r.status }); return r.json(); })
    .then(j => { e.data = shape ? shape(j) : j; e.state = "ok"; })
    .catch(err => { e.state = err.status === 404 ? "missing" : "failed"; })
    .then(() => { e.at = Date.now(); e.promise = null; const list = [...e.waiting]; e.waiting.clear(); for (const f of list) f(); });
  }
  if (e.promise && wake) e.waiting.add(wake);
  return e;
 }
 const newsFile = (lg, wake) => read(`data/news/${lg}.json`, { cache: "no-cache" }, j => { if (j?.schema !== 1 || !Array.isArray(j.items)) throw Error("not news/1"); return j; }, wake);
 const clubsById = lg => Object.fromEntries(typeof pfClubs === "undefined" ? [] : [...pfClubs].filter(([k, t]) => k.startsWith(lg + ":") && t.id).map(([, t]) => [String(t.id), t.abbr]));
 const headlines = (lg, id, wake) => read(`https://site.api.espn.com/apis/site/v2/sports/${PATHS[lg]}/news?team=${encodeURIComponent(id)}&limit=20`, {}, j => NewsEspn.items(lg, j, clubsById(lg), Date.now()), wake);
 const summary = (lg, id, wake) => read(`https://site.api.espn.com/apis/site/v2/sports/${PATHS[lg]}/summary?event=${encodeURIComponent(id)}`, {}, null, wake);
 const simDir = lg => lg === "nba" ? "data/sim-nba/" : "data/sim/";
 // work.html shows the news and the facts, never what the simulator makes of them.
 const work = () => typeof document !== "undefined" && !!document.body?.hasAttribute?.("data-work");
 // The simulator's saved numbers for one coming game: its row, its game file and what changed.
 function sim(lg, espn, wake) {
  if (work()) return null;
  const ix = read(simDir(lg) + "index.json", { cache: "no-cache" }, null, wake);
  const row = !ix.data?.sample && ix.data?.games?.find(g => String(g.espn) === String(espn));
  if (!row) return null;
  const file = row.file ? read(simDir(lg) + row.file, { cache: "no-cache" }, null, wake).data : null;
  const updates = row.updates && !work() ? read(simDir(lg) + row.updates, { cache: "no-cache" }, null, wake) : null;
  return { row, file, doc: updates?.data?.updates?.length ? updates.data : null, waiting: updates?.state === "loading" };
 }

 // How much one hurt player usually plays, from 0 to 1, by the simulator's file. Quarterbacks and the players who catch and run come before
 // linemen and defenders who play as much. null when the file doesn't know him.
 const MATTER = { QB: 1.5, RB: 1.15, WR: 1.15, TE: 1.15 }, REGULAR = .5;
 function part(file, side, name, pos) {
  if (!file) return null;
  const nba = file.meta?.league === "nba", p = (file.players || []).find(x => x.team === side && samePlayer(x.name, name)), o = (nba ? file.meta?.out : file.absent?.[side]?.players || [])?.find(x => (!nba || x.team === side) && samePlayer(x.name, name));
  const known = [p?.minutes?.projected / 36, p?.minutes?.recent / 36, p?.snap_share?.projected, p?.snap_share?.recent, nba ? Math.max(o?.minutes || 0, o?.per_game || 0) / 36 : o?.usual].filter(Number.isFinite);
  return known.length ? Math.min(1, Math.max(...known)) * (MATTER[pos || p?.pos || o?.pos] || 1) : null;
 }
 // The players who will be missed most come first: usual playing time, and how sure it is that he sits. Then the same order as without a file.
 function byPart(list, file, side) {
  const sits = status => [1, .9, .5, 0, 1][severity(status)] ?? .5;
  const rows = list.map(p => ({ p, part: part(file, side, p.name, p.pos) }));
  rows.sort((a, b) => (b.part || 0) * sits(b.p.status) - (a.part || 0) * sits(a.p.status) || severity(a.p.status) - severity(b.p.status));
  const regulars = rows.filter(r => r.part >= REGULAR).length;
  return { list: rows.map(r => r.p), show: rows.some(r => r.part) ? Math.min(5, Math.max(3, regulars)) : 0 };
 }

 // ---------- what changed ----------
 // The coming and just started games whose projection changed on news: [{ lg, row, doc }].
 function changedGames(wake, now = Date.now()) {
  if (work()) return [];
  return ["nfl", "nba"].flatMap(lg => {
   const ix = read(simDir(lg) + "index.json", { cache: "no-cache" }, null, wake).data;
   return ix?.sample ? [] : (ix?.games || []).filter(g => g.updates && Date.parse(g.kickoff) > now - 5 * 36e5).map(row => ({ lg, row, doc: read(simDir(lg) + row.updates, { cache: "no-cache" }, null, wake).data })).filter(x => x.doc?.updates?.length);
  });
 }
 const last = name => String(name || "").replace(/\s+(jr|sr|ii|iii|iv|v)\.?$/i, "").split(/\s+/).slice(1).join(" ") || String(name || "");
 // One update's players, the one with the biggest numbers first.
 const sized = u => { const size = w => Math.max(0, ...(u.players || []).filter(p => samePlayer(p[1], w.name)).map(p => weigh(p[3], 0, Math.max(p[4] || 0, p[5] || 0)))); return [...(u.why || [])].sort((a, b) => size(b) - size(a)); };
 // Each player's change over all updates: out and back in is no change. size: 3 or more is a regular (24 minutes, or 30 receiving yards).
 function netChanges(doc) {
  const by = new Map();
  for (const u of doc?.updates || []) for (const w of u.why || []) {
   const mine = (u.players || []).filter(p => samePlayer(p[1], w.name)).map(p => weigh(p[3], 0, Math.max(p[4] || 0, p[5] || 0))), base = doc.baseline?.players?.[w.player]?.stats?.MIN;
   const old = by.get(w.player), size = Math.max(old?.size || 0, Number.isFinite(base) ? base / 8 : 0, Number.isFinite(base) ? 0 : Math.max(0, ...mine));
   by.set(w.player, { ...w, from: old ? old.from : w.from, size });
  }
  return [...by.values()].filter(c => DOWN.includes(c.from) !== DOWN.includes(c.to)).sort((a, b) => b.size - a.size);
 }
 // The line before the news, since the list shows today's beside it: "was HOU −8.5", or the total when only that moved, or "" for a small move.
 function wasText(from, to, home, away) {
  if (Number.isFinite(from?.[0]) && Number.isFinite(to?.[0]) && Math.abs(from[0] - to[0]) >= 1) return `was ${from[0] === 0 ? "even" : `${from[0] > 0 ? home : away} −${Math.abs(from[0])}`}`;
  return Number.isFinite(from?.[1]) && Number.isFinite(to?.[1]) && Math.abs(from[1] - to[1]) >= 2 ? `total was ${from[1]}` : "";
 }
 // The line under a game in the list: { who, line }, or null when nobody who matters changed. now: [home by, total] on the list, if it has a line.
 function reasonFor({ row, doc }, now = null) {
  const line = wasText(doc.updates[0].line?.[0], Number.isFinite(now?.[0]) ? now : doc.updates.at(-1).line?.[1], row.home.abbr, row.away.abbr), all = netChanges(doc), big = all.filter(c => c.size >= 3), list = big.length ? big : line ? all.slice(0, 1) : [];
  if (!list.length) return null;
  const out = list.filter(c => DOWN.includes(c.to)), back = list.filter(c => !DOWN.includes(c.to));
  // A second name only where a phone has room for it.
  const names = (l, word) => {
   if (!l.length) return "";
   const two = l.slice(0, 2).map(c => last(c.name)).join(", "), n = l.length > 1 && two.length <= 20 ? 2 : 1;
   return `${word}: ${n === 2 ? two : last(l[0].name)}${l.length > n ? ` +${l.length - n}` : ""}`;
  };
  return { who: [names(out.filter(c => c.to !== "doubtful"), "Out"), names(out.filter(c => c.to === "doubtful"), "Doubtful"), names(back, "Back")].filter(Boolean).join(" · "), line };
 }
 function reason(lg, espn, odds, wake) {
  const x = changedGames(wake).find(g => g.lg === lg && String(g.row.espn) === String(espn));
  if (!x) return "";
  // The list's own line is newer than the one the simulator last saw.
  const m = /^(\S+)\s+[-−]([\d.]+)$/.exec(odds?.details || ""), by = m ? (m[1] === x.row.home.abbr ? 1 : m[1] === x.row.away.abbr ? -1 : NaN) * Number(m[2]) : /^(even|pk|pick)/i.test(odds?.details || "") ? 0 : NaN;
  const why = reasonFor(x, [by, Number(odds?.ou) || NaN]);
  return why ? `<span class="slWhy"><span>${esc(why.who)}</span>${why.line ? `<b>${esc(why.line)}</b>` : ""}</span>` : "";
 }
 // One entry for each time news changed a projection, newest first.
 const feedRows = (games, now = Date.now()) => games.flatMap(({ lg, row, doc }) => doc.updates.map(u => ({ lg, row, u }))).filter(x => now - Date.parse(x.u.at) < 2 * 864e5).sort((a, b) => b.u.at.localeCompare(a.u.at));
 const today = { el: null, more: false, open: null, html: "", list: [] };
 function feedHtml(rows, more, now) {
  const entry = ({ lg, row, u }, i) => {
   const H = row.home.abbr, A = row.away.abbr, line = u.line, moved = lineMoved(line), [b, a] = u.score || [], pair = v => `${A} ${v[1].toFixed(1)}, ${H} ${v[0].toFixed(1)}`;
   return `<li class="wcRow"><p class="wcTop"><time datetime="${esc(u.at)}">${esc(when(u.at, now))}</time><button type="button" class="wcGame" data-wcgame="${i}">${esc(A)} at ${esc(H)}<small>${lg.toUpperCase()}</small></button></p>
 <ul class="npWhy">${sized(u).map(w => changeLine(w, now)).join("")}</ul>
 <dl class="wcNums">${moved ? `<div><dt>Line</dt><dd>${esc(lineText(line[0], H, A))} → <b>${esc(lineText(line[1], H, A))}</b></dd></div>` : ""}${b && a ? `<div><dt>Model score</dt><dd>${esc(pair(b))} → <b>${esc(pair(a))}</b></dd></div>` : ""}</dl></li>`;
  };
  return `<div class="bpHead"><h2>What changed</h2><span>News that moved the model's numbers, newest first</span></div><ul class="wcList">${(more ? rows : rows.slice(0, ROWS)).map(entry).join("")}</ul>${rows.length > ROWS ? `<button type="button" class="bpMore" data-wcmore aria-expanded="${more}">${more ? "Show fewer" : `Show ${rows.length - ROWS} more`}</button>` : ""}<p class="npFoot">The time is when the model's new numbers were ready. A line can also move for other reasons.</p>`;
 }
 // The section on Today. open(lg, espn id) opens a game; lgs: the leagues to show.
 function whatChanged(el, lgs, open) {
  Object.assign(today, { lgs, open });
  if (today.el !== el) {
   Object.assign(today, { el, html: "" });
   el.classList.add("np", "wc");
   el.addEventListener("click", ev => {
    const b = ev.target.closest("button");
    if (!b) return;
    if ("wcmore" in b.dataset) { today.more = !today.more; drawChanged(); el.querySelector("[data-wcmore]")?.focus({ preventScroll: true }); }
    else if (b.dataset.wcgame) { const x = today.list[b.dataset.wcgame]; if (x) today.open(x.lg, String(x.row.espn)); }
   });
  }
  drawChanged();
 }
 function drawChanged() {
  const { el, lgs } = today, now = Date.now();
  if (!el) return;
  const list = feedRows(changedGames(drawChanged, now).filter(x => lgs.includes(x.lg)), now), html = list.length ? feedHtml(list, today.more, now) : "";
  today.list = list;
  el.hidden = !html;
  if (html !== today.html) el.innerHTML = today.html = html;
 }

 // ---------- pieces ----------
 const sourceLink = (url, text) => safeUrl(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text);
 function row(i, changed, now) {
  const kind = i.tags?.includes("coaching") ? "Coaching" : KINDS.find(k => k[0] === i.kind)?.[2] || "News", loud = hot(i, now), word = confidenceWord(i);
  const time = i.dayOnly ? `<time datetime="${esc(i.at)}">${esc(dayOf(i.at))}</time>` : `<time datetime="${esc(i.at)}" title="${esc(full(i.at))}" aria-label="${esc(full(i.at))}">${esc(ago(i.at, now))}</time>`;
  return `<li class="npRow${loud ? " hot" : ""}"><p class="npMeta"><b class="npKind">${loud ? "Breaking · " : ""}${esc(kind)}</b>${word ? `<span class="npWord${i.confidence === "rumor" ? " rumor" : ""}">${word}</span>` : ""}${changed ? `<span class="npTag">Changed the projection</span>` : ""}</p>
 ${safeUrl(i.source?.url) ? `<a class="npTitle" href="${esc(i.source.url)}" target="_blank" rel="noopener">${esc(i.title)}</a>` : `<p class="npTitle">${esc(i.title)}</p>`}<p class="npFrom">${esc(i.source?.name || "")}${i.source?.name ? " · " : ""}${time}</p></li>`;
 }
 // Who is hurt on one team. The game page's own list is the freshest, then the saved league list.
 function injuries(c, club) {
  const { lg, o, data, listState } = c, states = Object.values(data?.players || {}).filter(p => p.team === club.abbr), find = name => states.find(p => samePlayer(p.name, name));
  const live = o.report ? o.report.filter(n => n.team === club.abbr) : null;
  let list = null, note = "";
  if (live?.length) list = live.map(n => ({ name: n.name, pos: n.pos, status: n.status, injury: n.injury, back: n.returnDate, state: find(n.name) }));
  else if (states.length) list = states.map(p => ({ ...p, state: p }));
  else if (o.saved?.some(n => n.team === club.abbr) && !data) { list = o.saved.filter(n => n.team === club.abbr).map(n => ({ name: n.name, pos: n.pos, status: n.status, injury: n.injury })); note = "Saved with the last site update."; }
  if (!list) {
   if (NO_LIST.includes(lg) || listState === "none") return `<p class="npNote">ESPN keeps no injury list for ${NAMES[lg]}, so check the team.</p>`;
   if (live) return `<p class="npNote">ESPN lists no injuries for ${esc(club.abbr)}.</p>`;
   if (listState === "ok" && data.sources.injuries.ok !== false) return `<p class="npNote">ESPN lists no injuries for ${esc(club.abbr)}.</p>`;
   return `<p class="npNote">${o.loading || c.fileState === "loading" ? "Checking ESPN…" : "Injury report unavailable right now."}</p>`;
  }
  const item = p => {
   const back = scratch(p) ? "" : calendar(p.back), mine = p.state, club = clash(mine) ? `Club report: ${mine.club.status}` : "";
   return `<li><span><b>${esc(p.name)}</b>${p.pos ? ` <small>${esc(p.pos)}</small>` : ""}</span><span>${esc(hurtWords(p, mine?.at))}${back ? `<small>Expected back ${esc(back)}</small>` : ""}${club ? `<small class="npClash">${esc(club)}</small>` : ""}</span></li>`;
  };
  const onGame = o.view === "game" || o.view === "sim", ranked = byPart(list, onGame ? c.sim?.file : null, o.teams?.[0]?.abbr === club.abbr ? "away" : "home");
  list = ranked.list;
  const cap = ranked.show || (onGame ? 14 : list.length);
  return `<ul class="npHurt">${list.slice(0, cap).map(item).join("")}</ul>${list.length > cap ? `<details data-npfold="hurt-${esc(club.abbr)}"><summary>${list.length - cap} more${ranked.show ? ", by playing time" : ""}</summary><ul class="npHurt">${list.slice(cap).map(item).join("")}</ul></details>` : ""}${note ? `<p class="npNote">${note}</p>` : ""}`;
 }
 // The player's own line: what we know about whether he plays.
 function status(c) {
  const { lg, o, data, now, listState } = c, p = c.state, live = o.report?.find(n => samePlayer(n.name, o.name));
  let html = "";
  if (p) {
   const back = scratch(p) ? "" : calendar(p.back), club = p.club;
   html = `<p class="npNow">${scratch(p) ? `<b>${esc(hurtWords(p, p.at))}</b>` : `<b>${esc(p.status)}</b>${p.injury ? ` ${esc(tidy(p.injury))}` : ""}`}${back ? `<span>Expected back ${esc(back)}</span>` : ""}</p><p class="npNote">Reported by ${sourceLink(p.url, p.by || "ESPN's injury list")}${p.at ? `, <time datetime="${esc(p.at)}" title="${esc(full(p.at))}">${esc(when(p.at, now))}</time>` : ""}.</p>`;
   if (club) html += `<p class="npNote">Club report: ${esc([club.status, club.practice].filter(Boolean).join(", "))}${club.at ? ` (first read ${esc(when(club.at, now))})` : ""}.</p>`;
   if (clash(p)) html += `<p class="npNote npClash">The club and ESPN don't agree on this.</p>`;
   if (live?.status && live.status !== p.status) html += `<p class="npNote npClash">The next game's ESPN page now says ${esc(live.status)}.</p>`;
  } else if (live?.status) {
   const back = scratch(live) ? "" : calendar(live.returnDate);
   html = `<p class="npNow">${scratch(live) ? `<b>${esc(hurtWords(live))}</b>` : `<b>${esc(live.status)}</b>${live.injury ? ` ${esc(tidy(live.injury))}` : ""}`}${back ? `<span>Expected back ${esc(back)}</span>` : ""}</p><p class="npNote">From the next game's ESPN page.</p>`;
  } else if (NO_LIST.includes(lg) || listState === "none") html = `<p class="npNote">ESPN keeps no injury list for ${NAMES[lg]}, so check the team.</p>`;
  else if (listState === "ok" && data.sources.injuries.ok !== false) html = `<p class="npNow">Not on ESPN's injury list.</p>`;
  else if (c.fileState !== "loading") html = `<p class="npNote">We can't check his status right now.</p>`;
  return html;
 }
 // Starters, inactives and weather for one game.
 function facts(c) {
  const { lg, o } = c, sum = o.summary && globalThis.NewsEspn ? safeSummary(lg, o.summary) : null, m = c.sim?.file?.meta, teams = o.teams;
  const out = [];
  if (lg === "nba") {
   // Announced lineups also reach the simulator, which marks each starter.
   const fromSim = side => m?.lineups ? (c.sim.file.players || []).filter(p => p.team === side && p.reasons?.some(r => /announced as a starter/i.test(r))).map(p => p.name) : [];
   out.push(["Starters", teams.map((t, i) => { const side = i ? "home" : "away", list = sum?.starters?.[side]?.length ? sum.starters[side] : fromSim(side); return `<p><b>${esc(t.abbr)}</b> ${list.length ? esc(list.join(", ")) : "Not announced yet"}</p>`; }).join("")]);
  }
  if (lg === "nhl") out.push(["Starting goalies", teams.map((t, i) => { const g = sum?.goalies?.[i ? "home" : "away"]; return `<p><b>${esc(t.abbr)}</b> ${g ? `${esc(g.name)} <small>${esc(g.status)}</small>` : "Not announced yet"}</p>`; }).join("")]);
  if (lg === "nfl" && m) out.push(["Inactives", m.inactives ? teams.map((t, i) => `<p><b>${esc(t.abbr)}</b> ${esc((m.inactives[i ? "home" : "away"] || []).join(", ") || "none")}</p>`).join("") + (m.inactives.at ? `<p class="npNote">Announced ${esc(when(m.inactives.at, c.now))}</p>` : "") : "<p>Not announced yet</p>"]);
  if (lg === "nfl" || lg === "cfb") {
   const sky = m?.weather, indoor = /^(dome|closed)$/i.test(m?.roof || "") || o.summary?.gameInfo?.venue?.indoor;
   const wet = sky?.snow_cm ? `${sky.snow_cm} cm of snow` : sky?.precip_mm ? `${sky.precip_mm} mm of rain` : "";
   const text = sky ? [`${Math.round(sky.temp_c * 1.8 + 32)}°F`, `wind ${Math.round(sky.wind_kmh * .621)} mph`, `gusts ${Math.round(sky.gust_kmh * .621)} mph`, wet].filter(Boolean).join(", ") : sum?.weather?.text;
   if (!indoor && text) out.push(["Weather", `<p>${esc(text)}</p><p class="npNote">${sky ? `${work() ? "Forecast" : "Forecast used by the simulation"}${sky.at ? `, from ${esc(when(sky.at, c.now))}` : ""}` : sourceLink(sum.weather.link, "ESPN forecast")}</p>`]);
  }
  return out.length ? `<div class="npFacts">${out.map(([title, body]) => `<div><h3>${title}</h3>${body}</div>`).join("")}</div>` : "";
 }
 function safeSummary(lg, answer) { try { return NewsEspn.fromSummary(lg, answer, Date.now()); } catch { return null; } }
 const changeLine = (c, now) => `<li><b>${esc(c.name)}</b> <span class="npTo">${esc(LEVELS[c.from] || c.from)} → ${esc(LEVELS[c.to] || c.to)}</span><small>${sourceLink(c.url, c.by || "ESPN's injury list")}${c.seen || c.at ? `, ${esc(when(c.at || c.seen, now))}` : ""}</small></li>`;
 const moveList = (list, meta, who = true) => `<ul class="npMoves">${list.map(([, name, team, stat, before, after]) => `<li><span>${who ? `${esc(name)} <small>${esc(abbrOf(meta, team))} · ${esc(statName(stat))}</small>` : esc(statName(stat))}</span><b>${number(before)} → ${number(after)}</b></li>`).join("")}</ul>`;
 // What the newest change did to our numbers.
 function effect(c) {
  const s = c.sim, doc = s?.doc;
  if (!doc) return "";
  const u = doc.updates.at(-1), meta = s.row, H = meta.home.abbr, A = meta.away.abbr, o = c.o, name = `${A} at ${H}`;
  if (o.view === "player") {
   let mine = (u.players || []).filter(p => samePlayer(p[1], o.name) && Number.isFinite(p[4]) && Number.isFinite(p[5]));
   if (!mine.length) mine = originalVsCurrent(doc).filter(x => samePlayer(x.name, o.name)).map(x => [x.id, x.name, x.team, x.stat, x.before, x.after]);
   const me = (u.why || []).filter(w => samePlayer(w.name, o.name));
   if (!mine.length && !me.length) return "";
   return `<div class="npSim"><h3>The projection for ${esc(name)} changed</h3><ul class="npWhy">${(u.why || []).map(w => changeLine(w, c.now)).join("")}</ul>${mine.length ? moveList(mine, meta, false) : ""}<p class="npNote">Updated ${esc(when(u.at, c.now))}. Original projection from ${esc(when(doc.baseline?.at, c.now))}.</p></div>`;
  }
  const [before, after] = u.score || [], pair = v => v ? `${A} ${v[1].toFixed(1)}, ${H} ${v[0].toFixed(1)}` : "";
  const price = p => typeof Odds !== "undefined" ? Odds.html(p) : `${Math.round(p * 100)}%`;
  const wins = u.win ? [[H, u.win[0], u.win[1]], [A, 1 - u.win[0], 1 - u.win[1]]].reverse() : [];
  const moves = topMoves(u.players), all = originalVsCurrent(doc);
  return `<div class="npSim"><h3>The projection changed</h3><ul class="npWhy">${(u.why || []).map(w => changeLine(w, c.now)).join("")}</ul>
 <dl class="npFigures">${before && after ? `<div><dt>Projected score</dt><dd>${esc(pair(before))} → <b>${esc(pair(after))}</b></dd></div>` : ""}${wins.map(([t, b, a]) => `<div><dt>${esc(t)} to win, fair price</dt><dd>${price(b)} → ${price(a)}</dd></div>`).join("")}</dl>
 ${moves.length ? `<h4>Biggest player changes</h4>${moveList(moves, meta)}` : ""}
 <p class="npNote">Updated ${esc(when(u.at, c.now))}. Original projection from ${esc(when(doc.baseline?.at, c.now))}.</p>
 ${lineMoved(u.line) ? `<p class="npNote"><b>The betting line also moved from ${esc(lineText(u.line[0], H, A))} to ${esc(lineText(u.line[1], H, A))}, so not all of this is the injury.</b></p>` : ""}
 ${u.unlined?.length ? `<p class="npNote">${esc(u.unlined.join(" and "))} player lines were read before this news, so they are left out for now.</p>` : ""}
 ${all.length ? `<details data-npfold="all"><summary>Original and current projection, all listed players</summary>${moveList(all.map(x => [x.id, x.name, x.team, x.stat, x.before, x.after]), meta)}</details>` : ""}</div>`;
 }
 // What happens to the others if a doubtful regular plays or sits, counted from the same simulated games.
 function scenarios(c) {
  const meta = c.sim?.row, mine = c.o.view === "player" ? c.o.name : null;
  const list = (c.sim?.file?.scenarios || []).map(s => {
   let rows = s.players || [];
   if (mine && !samePlayer(s.name, mine)) rows = rows.filter(r => samePlayer(r[1], mine));
   return { ...s, rows: [...rows].filter(r => Number.isFinite(r[3]) || Number.isFinite(r[4])).sort((a, b) => weigh(b[2], b[4] || 0, b[3] || 0) - weigh(a[2], a[4] || 0, a[3] || 0)).slice(0, 6) };
  }).filter(s => s.rows.length);
  if (!list.length || !meta) return "";
  const one = s => `<div class="npIf"><h3>If ${esc(s.name)} plays or sits (${Math.round(s.p * 100)}% to play)</h3><ul class="npSplit"><li class="head"><span>Player</span><span>Plays</span><span>Sits</span></li>${s.rows.map(([, name, stat, plays, sits]) => `<li><span>${esc(name)} <small>${esc(statName(stat))}</small></span><b>${number(plays)}</b><b>${number(sits)}</b></li>`).join("")}</ul></div>`;
  return list.slice(0, 2).map(one).join("") + (list.length > 2 ? `<details data-npfold="ifs"><summary>${list.length - 2} more ${list.length === 3 ? "player" : "players"} in doubt</summary>${list.slice(2).map(one).join("")}</details>` : "");
 }

 // ---------- the section ----------
 const sections = new Map();
 function draw(s) {
  const o = s.o, lg = o.lg, now = Date.now(), wake = () => draw(s), teams = o.teams || [], file = newsFile(lg, wake), data = file.data;
  const soon = ["nfl", "nba"].includes(lg) && !!o.game?.startUtc && Date.parse(o.game.startUtc) - now < 6 * 36e5 && now - Date.parse(o.game.startUtc) < 4 * 36e5;
  const feeds = globalThis.NewsEspn && PATHS[lg] && o.view !== "soccer" ? teams.filter(t => t.id).map(t => headlines(lg, t.id, wake)) : [];
  const own = o.fetchSummary && o.game ? summary(lg, o.game.id, wake) : null;
  const view = { ...o, summary: own ? own.data : o.summary, report: o.report };
  if (own?.data && !o.report) view.report = readReport(own.data);
  const simData = ["nfl", "nba"].includes(lg) && o.game && o.view !== "live" && Date.parse(o.game.startUtc) > now ? sim(lg, o.game.id, wake) : null;
  const listState = data ? freshness(data.sources?.injuries, now, soon) : null;
  const states = Object.entries(data?.players || {}), state = o.view === "player" ? states.find(([, p]) => samePlayer(p.name, o.name) && teams.some(t => t.abbr === p.team)) || (states.filter(([, p]) => samePlayer(p.name, o.name)).length === 1 && !teams.length ? states.find(([, p]) => samePlayer(p.name, o.name)) : null) : null;
  const c = { lg, o: view, data, now, listState, fileState: file.state, sim: simData, state: state?.[1] };

  // Items: the saved file, then ESPN's newest headlines for these teams and what the game's page lists.
  const fresh = feeds.flatMap(f => f.data || []);
  if (view.summary && globalThis.NewsEspn) fresh.push(...safeSummary(lg, view.summary)?.items || []);
  let all = data?.items || [];
  if (fresh.length) all = globalThis.NewsModel ? NewsModel.mergeItems(all, fresh, now) : [...new Map([...all, ...fresh].map(i => [i.id, i])).values()];
  const named = o.view === "player" ? state?.[0] || all.flatMap(i => i.players || []).find(p => samePlayer(p.name, o.name))?.id : null;
  const about = { view: o.view, teams: teams.map(t => t.abbr), player: { id: named, name: o.name }, game: o.game?.id, feed: o.view === "player" ? null : new Set(feeds.flatMap(f => f.data || []).map(i => i.id)) };
  let items = all.filter(i => matches(i, about));
  items = globalThis.NewsModel ? NewsModel.rank(items, { teams: about.teams, player: named, game: about.game, now }) : items.sort((a, b) => b.at.localeCompare(a.at));

  const changed = whyIds(simData?.doc), counts = Object.fromEntries(KINDS.map(([k]) => [k, items.filter(i => i.kind === k).length]));
  if (s.filter !== "all" && !counts[s.filter]) s.filter = "all";
  const shown = s.filter === "all" ? items : items.filter(i => i.kind === s.filter), cut = s.more ? shown : shown.slice(0, ROWS);

  const loading = file.state === "loading" || feeds.some(f => f.state === "loading" && !f.data);
  const liveFailed = feeds.some(f => f.state === "failed" || f.state === "missing"), liveOk = feeds.length && feeds.every(f => f.data);
  const notes = [];
  if (!data && file.state !== "loading") notes.push("Saved news and injury lists aren't available right now.");
  if (data) {
   const list = sourceNote(lg, data.sources?.injuries, "Injury list", now, soon);
   // The injury lists above already say a league has none.
   if (list && !(listState === "none" && (o.view === "game" || o.view === "sim" || o.view === "team" || o.view === "player"))) notes.push(list);
   if (!liveOk) { const n = sourceNote(lg, data.sources?.news, "Headlines", now, soon); if (n) notes.push(n); }
   const moves = sourceNote(lg, data.sources?.moves, "Roster moves", now, soon);
   if (moves && !["all", "news"].includes(s.filter) || data.sources?.moves?.ok === false && moves) notes.push(moves);
  }
  if (liveFailed) notes.push(data ? "Couldn't reach ESPN just now, so these are the saved headlines." : "Couldn't reach ESPN just now.");

  // "Nothing new" needs the saved two weeks behind it. ESPN's newest headlines alone can't say that.
  const trusted = data && (liveOk || freshness(data.sources?.news, now, soon) === "ok" && data.sources.news.ok !== false);
  const empty = loading ? "Checking for news…" : trusted ? "Nothing new in the last two weeks." : liveOk ? "Nothing in ESPN's newest headlines." : data ? "Nothing saved, but there may be news we don't have." : "We couldn't get any news right now.";
  const footer = [];
  const checked = data && [data.sources?.news, data.sources?.injuries, data.sources?.moves].filter(x => x?.at && x.coverage !== "none").map(x => x.at).sort()[0];
  if (liveOk) footer.push(`Headlines checked ${when(new Date(Math.min(...feeds.map(f => f.at))).toISOString(), now)}.`);
  if (checked) footer.push(`${liveOk ? "Saved lists last" : "Last"} checked ${when(checked, now)}.`);
  footer.push(`Headlines${NO_LIST.includes(lg) ? "" : " and injury lists"} from ESPN${lg === "nfl" ? ", club reports from nflverse" : ""}.`);

  const chips = items.length ? `<div class="chips npChips" role="group" aria-label="Show">${[["all", "All", items.length], ...KINDS.map(([k, t]) => [k, t, counts[k]])].filter(x => x[2]).map(([k, t, n]) => `<button type="button" data-npfilter="${k}" aria-pressed="${s.filter === k}">${t} <small>${n}</small></button>`).join("")}</div>` : "";
  // A league with no list says so once, not once for each team.
  const noList = NO_LIST.includes(lg) && !view.report?.length;
  const hurt = o.view === "game" || o.view === "sim" || o.view === "team" ? noList ? `<h3>Injuries</h3><p class="npNote">ESPN keeps no injury list for ${NAMES[lg]}, so check the team.</p>` : `<div class="npTeams${teams.length > 1 ? " two" : ""}">${teams.map(t => `<div><h3>${teams.length > 1 ? `${esc(t.abbr)} injuries` : "Injuries"}</h3>${injuries(c, t)}</div>`).join("")}</div>` : "";
  let html = `<h2>News &amp; Updates</h2>${o.view === "player" ? status(c) : ""}${o.view === "game" || o.view === "sim" ? facts(c) : ""}${hurt}${work() ? "" : effect(c) + scenarios(c)}${chips}
 ${cut.length ? `<ul class="npList">${cut.map(i => row(i, !!i.change && changed.has(i.change), now)).join("")}</ul>` : `<p class="npNote npEmpty" role="status">${empty}</p>`}
 ${shown.length > ROWS ? `<button type="button" class="moreRows" data-npmore aria-expanded="${s.more}">${s.more ? "Show fewer" : `Show ${shown.length - ROWS} more`}</button>` : ""}
 ${notes.map(n => `<p class="npNote npWarn">${esc(n)}</p>`).join("")}<p class="npFoot">${esc(footer.join(" "))}</p>`;
  // On a game page with its own Who's out tab, the injury lists are there and the rest is on the first tab.
  if (o.part === "news" && hurt) html = html.replace(hurt, "");
  else if (o.part === "injuries") html = `<details data-npfold="report"><summary>ESPN injury report, with questionable players and return dates</summary>${hurt}</details>`;
  s.el.classList.toggle("npWaiting", loading);
  if (html === s.html) return;
  s.html = html;
  const held = s.el.contains(document.activeElement) ? document.activeElement : null, key = held && (held.dataset.npfilter ? `[data-npfilter="${held.dataset.npfilter}"]` : "npmore" in held.dataset ? "[data-npmore]" : null);
  s.el.innerHTML = html;
  for (const d of s.el.querySelectorAll("details[data-npfold]")) d.open = s.open.has(d.dataset.npfold);
  if (key) s.el.querySelector(key)?.focus({ preventScroll: true });
 }
 // The injury list inside a game's ESPN page, for the pages that don't read it themselves.
 function readReport(answer) {
  return typeof extractInjuriesAndDnps === "function" ? extractInjuriesAndDnps(answer).injuries : null;
 }
 function make(key, cls) {
  const el = document.createElement("section");
  el.className = "np " + cls;
  const s = { key, el, o: null, filter: "all", more: false, open: new Set(), html: "" };
  el.addEventListener("click", ev => {
   const b = ev.target.closest("button");
   if (!b) return;
   if (b.dataset.npfilter) { s.filter = b.dataset.npfilter; s.more = false; }
   else if ("npmore" in b.dataset) s.more = !s.more;
   else return;
   draw(s);
  });
  el.addEventListener("toggle", ev => { const k = ev.target.dataset?.npfold; if (k) s.open[ev.target.open ? "add" : "delete"](k); }, true);
  return s;
 }
 // o: { view: player, team, game, sim, live or soccer; lg; teams: [{ abbr, id }], away first; name: the player; game: { id, startUtc };
 //      report: ESPN injuries from the game's page; saved: an older list; summary: that page's answer, or fetchSummary; loading }
 function section(key, o, cls = "panel") {
  let s = sections.get(key);
  if (!s) {
   sections.set(key, s = make(key, cls));
   if (sections.size > 12) sections.delete(sections.keys().next().value);
  }
  s.o = o;
  draw(s);
  return s.el;
 }
 // Times move on and the files are read again after five minutes, on whatever section is in front.
 if (typeof document !== "undefined") setInterval(() => { if (document.hidden) return; if (today.el?.isConnected && today.el.offsetParent) drawChanged(); for (const s of sections.values()) if (s.el.isConnected && s.el.offsetParent) draw(s); }, 6e4);

 return { section, reason, whatChanged, reasonFor, wasText, netChanges, feedRows, feedHtml, byPart, hurtWords, safeUrl, ago, when, calendar, confidenceWord, matches, hot, freshness, sourceNote, topMoves, lineText, lineMoved, originalVsCurrent, whyIds, statName };
})();
if (typeof module !== "undefined") module.exports = NewsPage;
