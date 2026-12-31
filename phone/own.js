// The part of the phone page where someone sets up alerts of their own: by league, team or player, or from a screenshot of a bet slip.
// The screenshot is read on the phone. Only the alerts that are confirmed go to the sender.
import { DAY, MOST, PLAYER_LEAGUES, betText, choices, scopeOf, statsOf } from "./sender/watch.js";
import { gamesNamed, readSlip } from "./slip.js";

const PATHS = { nfl: "football/nfl", nba: "basketball/nba", nhl: "hockey/nhl", cfb: "football/college-football", cbb: "basketball/mens-college-basketball" }, HOUR = 3600000;
const USUAL = { team: ["close", "final", "news"], player: ["big", "final", "news"], league: ["close"] };
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const path = lg => PATHS[lg] || "soccer/" + lg, memo = new Map();
function espn(rest) {
  if (!memo.has(rest)) memo.set(rest, fetch("https://site.api.espn.com/apis/site/v2/sports/" + rest, { signal: AbortSignal.timeout(20000) }).then(r => { if (!r.ok) throw 0; return r.json(); }).catch(() => { memo.delete(rest); throw Error("ESPN didn't answer. Try again in a moment."); }));
  return memo.get(rest);
}
const teamOf = t => ({ id: String(t.id), abbr: t.abbreviation || "", name: t.shortDisplayName || t.name || t.displayName, full: t.displayName || t.name || "" });
const teams = async lg => ((await espn(`${path(lg)}/teams?limit=1000`)).sports?.[0]?.leagues?.[0]?.teams || []).map(x => teamOf(x.team)).sort((a, b) => a.full.localeCompare(b.full));
const roster = async (lg, id) => ((await espn(`${path(lg)}/teams/${id}/roster`)).athletes || []).flatMap(a => a.items || a).filter(a => a.id && a.displayName).map(a => ({ id: String(a.id), name: a.displayName }));
const slim = t => ({ id: t.id, abbr: t.abbr, name: t.name });

// Games that are on or still to come: a week of football, and two days of the rest.
async function gamesSoon() {
  // ESPN takes one day at a time. Until 5 am Eastern, last night's games can still be on.
  const ET = { timeZone: "America/New_York" }, late = Number(new Date().toLocaleString("en-US", { ...ET, hour: "2-digit", hourCycle: "h23" })) < 5, day = d => new Date(Date.now() + d * DAY).toLocaleDateString("en-CA", ET).replace(/-/g, "");
  const jobs = Object.keys(PATHS).flatMap(lg => Array.from({ length: (lg === "nfl" || lg === "cfb" ? 7 : 2) + late }, (_, i) => [lg, day(i - late)])), games = new Map();
  let bad = null, read = 0;
  await Promise.all([1, 2, 3, 4, 5, 6].map(async () => {
    while (jobs.length) {
      const [lg, date] = jobs.shift();
      try {
        for (const e of (await espn(`${path(lg)}/scoreboard?dates=${date}${lg === "cfb" ? "&groups=80&limit=500" : lg === "cbb" ? "&groups=50&limit=500" : ""}`)).events || []) {
          if (e.status?.type?.state === "post" || e.competitions?.[0]?.competitors?.length !== 2) continue;
          const side = k => teamOf(e.competitions[0].competitors.find(c => c.homeAway === k).team);
          games.set(lg + e.id, { id: String(e.id), lg, start: Date.parse(e.date), away: side("away"), home: side("home") });
        }
        read++;
      } catch (err) { bad = err; }
    }
  }));
  if (!read) throw bad;
  return [...games.values()].sort((a, b) => a.start - b.start);
}
async function playersIn(games) {
  const jobs = games.filter(g => PLAYER_LEAGUES.includes(g.lg)).flatMap(g => [g.away, g.home].map(team => ({ g, team }))), out = [];
  await Promise.all([1, 2, 3, 4].map(async () => { while (jobs.length) { const { g, team } = jobs.shift(); for (const p of await roster(g.lg, team.id)) out.push({ ...p, lg: g.lg, team, game: g }); } }));
  return out;
}
export async function findBets(text) {
  const all = await gamesSoon(), named = gamesNamed(text, all);
  let got = named.length ? readSlip(text, all, await playersIn(named)) : null;
  // Some slips name no teams. Then every NFL and NBA team that plays soon is looked through.
  if (!got?.legs.length || got.unread.length || got.legs.some(x => !x.bet)) { const wide = readSlip(text, all, await playersIn([...new Set([...named, ...all.filter(g => g.lg === "nfl" || g.lg === "nba")])])), good = r => r ? r.legs.filter(x => x.bet).length : -1; if (good(wide) > good(got)) got = wide; }
  return got;
}

// ---- reading a picture on the phone

function script(src) { return new Promise((yes, no) => { const s = document.createElement("script"); s.src = src; s.onload = yes; s.onerror = () => no(Error("The text reader didn't load. Check your connection and try again.")); document.head.append(s); }); }
// `more` goes to the reader. The bet log (bets.js) uses it to start the worker from its own file, because the main site's script policy blocks blob: workers.
export async function readPicture(file, progress = () => {}, more = {}) {
  const here = new URL("./ocr/", import.meta.url).href;
  if (!window.Tesseract) await script(here + "tesseract.min.js");
  const pic = await createImageBitmap(file).catch(() => { throw Error("That file isn't a picture this phone can open."); });
  // Slips are often light text on a dark screen, which the reader handles worse, so those are turned around. Small pictures are enlarged.
  const scale = Math.min(Math.max(1500 / pic.width, .5), 3), c = Object.assign(document.createElement("canvas"), { width: Math.round(pic.width * scale), height: Math.round(Math.min(pic.height * scale, 9000)) }), x = c.getContext("2d", { willReadFrequently: true });
  x.drawImage(pic, 0, 0, pic.width * scale, pic.height * scale);
  const d = x.getImageData(0, 0, c.width, c.height), v = d.data;
  let sum = 0;
  for (let i = 0; i < v.length; i += 4) { const g = Math.max(v[i], v[i + 1], v[i + 2]) * .5 + (v[i] * .3 + v[i + 1] * .59 + v[i + 2] * .11) * .5; v[i] = g; sum += g; }
  const dark = sum / (v.length / 4) < 110;
  for (let i = 0; i < v.length; i += 4) v[i] = v[i + 1] = v[i + 2] = dark ? 255 - v[i] : v[i];
  x.putImageData(d, 0, 0);
  const reader = await window.Tesseract.createWorker("eng", 1, { ...more, workerPath: here + "worker.min.js", corePath: here + "tesseract-core-simd-lstm.wasm.js", langPath: here.replace(/\/$/, ""), logger: m => { if (m.status === "recognizing text") progress(m.progress); } });
  try { await reader.setParameters({ tessedit_pageseg_mode: "6" }); return (await reader.recognize(c)).data.text; } finally { reader.terminate(); }
}

// ---- the page

// `ctx` is what phone.js shares: { main, ask, leagues, state(), took(state), back() }.
export function ownAlerts(ctx) {
  const { main } = ctx, day = at => new Date(at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }), league = lg => ctx.leagues.find(l => l[0] === lg)?.[1] || lg;
  const say = (text, bad) => { const el = main.querySelector(".say"); el.textContent = text; el.classList.toggle("bad", Boolean(bad)); if (text) el.scrollIntoView({ block: "nearest" }); };
  const title = w => w.player ? `${w.player.name} (${w.team.abbr})` : w.team ? w.team.name : `All ${league(w.lg)}`;
  const about = w => [w.bet && `Bet: ${betText(w)}`, ...choices(w.lg, scopeOf(w)).filter(c => w.what.includes(c[0])).map(c => c[1])].filter(Boolean).join(", ");
  const page = (h, body) => { main.onchange = null; main.innerHTML = `<button type="button" class="plain" id="back">Back</button><h1>${h}</h1><p class="say" role="status"></p>${body}`; main.querySelector("#back").onclick = ctx.back; scrollTo(0, 0); };
  const options = (list, sel) => list.map(([v, t]) => `<option value="${esc(v)}" ${v === sel ? "selected" : ""}>${esc(t)}</option>`).join("");
  const field = (name, label, list, sel) => `<label class="field">${label}<select name="${name}">${options(list, sel)}</select></label>`;
  const row = (name, t, on, more = "") => `<label class="row"><span><b>${t}</b>${more ? `<small>${more}</small>` : ""}</span><input type="checkbox" role="switch" name="${name}" ${on ? "checked" : ""}></label>`;
  async function send(watches, button) {
    button.disabled = true;
    try { ctx.took(await ctx.ask("/watch", { method: "POST", body: { watches } })); ctx.back(watches.length === 1 ? "Saved. You'll hear about it from now on." : `Saved ${watches.length} alerts.`); } catch (err) { say(err.message, true); button.disabled = false; }
  }

  // The list on the main settings page.
  function section() {
    const { watches = [], ownToday = 0 } = ctx.state();
    return `<h2>Your own alerts</h2>${watches.length ? `<div class="rows">${watches.map(w => `<div class="row"><span><b>${esc(title(w))}</b><small>${esc(about(w))}${w.until ? `. Ends ${esc(day(w.until))}` : ""}</small></span><button type="button" class="plain" data-drop="${esc(w.id)}" aria-label="Remove ${esc(title(w))}">Remove</button></div>`).join("")}</div>` : `<p>Pick a team, a player or a whole league, and what you want to hear about.</p>`}
<div class="two"><button type="button" class="plain" id="addOwn">Add an alert</button><button type="button" class="plain" id="addSlip">Add from a bet slip</button></div>
<p class="soft">These don't use up the daily limit below. They have their own, 40 a day${ownToday ? `, and ${ownToday} went out today` : ""}.</p>`;
  }
  function wire() {
    main.querySelector("#addOwn").onclick = () => build();
    main.querySelector("#addSlip").onclick = slip;
    for (const b of main.querySelectorAll("[data-drop]")) b.onclick = async () => { b.disabled = true; try { ctx.took(await ctx.ask("/unwatch", { method: "POST", body: { id: b.dataset.drop } })); ctx.back("Removed."); } catch (err) { say(err.message, true); b.disabled = false; } };
  }

  async function build() {
    const f = { lg: "nfl", team: "", player: "", what: null, day: false, stat: "", over: true, line: "" };
    let clubs = [], men = [], turn = 0;
    async function draw(focus) {
      const mine = ++turn, scope = f.player ? "player" : f.team ? "team" : "league", list = choices(f.lg, scope), what = f.what || USUAL[scope].filter(k => list.some(c => c[0] === k));
      page("Add an alert", `<form>${field("lg", "League", ctx.leagues, f.lg)}${field("team", "Team", [["", clubs.length ? `All ${league(f.lg)}` : "Loading teams…"], ...clubs.map(t => [t.id, t.full])], f.team)}
${f.team && PLAYER_LEAGUES.includes(f.lg) ? field("player", "Player", [["", men.length ? "The whole team" : "Loading players…"], ...men.map(p => [p.id, p.name])], f.player) : ""}
<h2>Tell me about</h2><div class="rows">${list.map(([k, t]) => row("what-" + k, t, what.includes(k), k === "score" ? "This can be a lot of alerts." : k === "close" ? closeText(f.lg) : "")).join("")}</div>
${f.player ? `<h2>Follow a line</h2><p class="soft">Leave it on "No line" unless you have a bet on it. You hear when it is passed, at halftime and at the end.</p>${field("stat", "Stat", [["", "No line"], ...Object.entries(statsOf(f.lg))], f.stat)}${f.stat ? `<div class="two">${field("over", "Side", [["1", "Over"], ["", "Under"]], f.over ? "1" : "")}<label class="field">Line<input name="line" inputmode="decimal" value="${esc(f.line)}" placeholder="24.5" autocomplete="off"></label></div>` : ""}` : ""}
<h2>For how long</h2><div class="rows">${row("day", "Only the next 24 hours", f.day, "It stays until a game already being played is over, and comes during quiet hours too.")}</div>
<button class="go">Save this alert</button></form>`);
      f.what = f.what && what;
      const form = main.querySelector("form");
      if (focus) form[focus]?.focus({ preventScroll: true });
      form.onchange = async e => {
        const { name, value } = e.target, top = scrollY;
        if (name.startsWith("what-")) { f.what = list.map(c => c[0]).filter(k => form["what-" + k].checked); return; }
        if (name === "day") { f.day = e.target.checked; return; }
        if (name === "line") { f.line = value; return; }
        f[name] = name === "over" ? value === "1" : value;
        if (name === "lg") { f.team = f.player = f.stat = ""; f.what = null; clubs = men = []; }
        if (name === "team") { f.player = f.stat = ""; f.what = null; men = []; }
        if (name === "player") { f.stat = ""; f.what = null; }
        await draw(name); scrollTo(0, top);
        if (name === "lg" || name === "team") await fill(name);
      };
      form.onsubmit = e => {
        e.preventDefault();
        const team = clubs.find(t => t.id === f.team), player = men.find(p => p.id === f.player), what = list.map(c => c[0]).filter(k => form["what-" + k].checked), line = Number(String(form.line?.value ?? "").replace(",", "."));
        if (f.stat && !(line >= 0 && form.line.value.trim())) return say("Type the line as a number, such as 24.5.", true);
        if (!what.length && !f.stat) return say("Turn on at least one thing to hear about.", true);
        send([{ lg: f.lg, ...(team && { team: slim(team) }), ...(player && { player }), what, ...(f.stat && { bet: { stat: f.stat, line, over: f.over } }), ...(f.day && { until: Date.now() + DAY }) }], form.querySelector(".go"));
      };
      return mine;
    }
    // Lists come from ESPN after the page is drawn. An answer for a league or team that was changed meanwhile is dropped.
    async function fill(which) {
      const { lg, team } = f;
      try {
        const got = which === "lg" ? await teams(lg) : team && PLAYER_LEAGUES.includes(lg) ? (await roster(lg, team)).sort((a, b) => a.name.localeCompare(b.name)) : [];
        if (f.lg !== lg || f.team !== team || !main.querySelector("form [name=lg]")) return;
        if (which === "lg") clubs = got; else men = got;
        const top = scrollY; await draw(); scrollTo(0, top);
      } catch (err) { if (main.querySelector(".say")) say(err.message, true); }
    }
    await draw(); fill("lg");
  }
  const closeText = lg => lg.includes(".") ? "80 minutes gone and a goal or less between them." : `Five minutes left and ${lg === "nhl" ? "a goal" : lg === "nfl" || lg === "cfb" ? "8 points" : "5 points"} or less between them.`;

  function slip() {
    page("Add from a bet slip", `<p>Pick a screenshot of your slip. It is read here on your phone and never uploaded. You check every bet before anything is saved.</p>
<label class="go pick">Pick a screenshot<input type="file" accept="image/*"></label>
<details><summary>Or paste the slip's text</summary><p class="soft">On an iPhone, open the screenshot in Photos, hold a finger on its text, tap Select All, then Copy.</p><textarea rows="6" aria-label="The slip's text"></textarea><button type="button" class="plain" id="read">Find the bets</button></details><div id="found"></div>`);
    const input = main.querySelector("input[type=file]"), box = main.querySelector("textarea");
    const run = async text => { say("Finding the players and teams…"); const got = await findBets(text); say(""); confirm(got, text); };
    const guard = async job => { try { await job(); } catch (err) { say(err.message || "That didn't work. Try again.", true); } };
    input.onchange = () => { const file = input.files[0]; input.value = ""; if (file) guard(async () => { say("Reading the picture. The first time takes longer, because the reader is about 7 MB."); run.text = await readPicture(file, p => say(`Reading the picture, ${Math.round(p * 100)}%`)); box.value = run.text.trim(); await run(run.text); }); };
    main.querySelector("#read").onclick = () => box.value.trim() && guard(() => run(box.value));
  }
  function confirm({ legs, unread }) {
    const found = main.querySelector("#found");
    if (!legs.length) { found.innerHTML = ""; return say("No bets on games in the next few days were found. Try pasting the text below, or add them by hand with Add an alert.", true); }
    const shown = legs.slice(0, MOST), dates = g => g.start < Date.now() ? "on now" : day(g.start);
    found.innerHTML = `<h2>Check these against your slip</h2><p class="soft">Fix anything that was misread, and turn off what you don't want.</p><div class="legs">${shown.map((x, i) => `<fieldset data-i="${i}"><label class="row"><span><b>${esc(x.player?.name || (x.bet?.m === "total" ? `${x.game.away.abbr} at ${x.game.home.abbr}` : x.team.full))}</b><small>${esc(league(x.lg))}, ${esc(x.game.away.abbr)} at ${esc(x.game.home.abbr)}, ${esc(dates(x.game))}</small></span><input type="checkbox" role="switch" name="on" aria-label="Follow this bet" ${x.bet ? "checked" : ""}></label>
<div class="bet">${x.player ? `<select name="over" aria-label="Side">${options([["1", "Over"], ["", "Under"]], x.bet?.over === false ? "" : "1")}</select><input name="line" inputmode="decimal" aria-label="Line" value="${esc(x.bet?.line ?? "")}" autocomplete="off"><select name="stat" aria-label="Stat">${x.bet ? "" : `<option value="">Pick a stat</option>`}${options(Object.entries(statsOf(x.lg)), x.bet?.stat)}</select>` : x.bet.m === "ml" ? "<span>To win</span>" : x.bet.m === "spread" ? `<span>Spread</span><input name="line" inputmode="text" aria-label="Spread" value="${x.bet.line > 0 ? "+" : ""}${x.bet.line}" autocomplete="off">` : `<select name="over" aria-label="Side">${options([["1", "Over"], ["", "Under"]], x.bet.over ? "1" : "")}</select><input name="line" inputmode="decimal" aria-label="Game total" value="${x.bet.line}" autocomplete="off"><span>total points</span>`}</div></fieldset>`).join("")}</div>
${unread.length ? `<p class="say bad">These lines looked like bets, but no player or team was found: ${esc(unread.slice(0, 5).join("; "))}. Add them by hand.</p>` : ""}
<div class="rows">${row("plays", "Also their big plays", false, "Every touchdown or long play these players are in, and big plays in games you bet on.")}${row("news", "Also injury news about them", true)}</div>
<p class="soft">You hear when a player prop passes its line, how each bet stands at halftime, and how it ended. Each one goes away by itself after 24 hours, or after its game if that is later. The sender decides won or lost from ESPN's numbers, so your sportsbook has the last word.</p>
<button type="button" class="go" id="save">Turn on these alerts</button>`;
    found.querySelector("h2").scrollIntoView({ block: "start" });
    found.querySelector("#save").onclick = e => {
      const plays = found.querySelector("[name=plays]").checked, news = found.querySelector("[name=news]").checked, out = [];
      for (const el of found.querySelectorAll("fieldset")) {
        if (!el.querySelector("[name=on]").checked) continue;
        const x = shown[el.dataset.i], get = n => el.querySelector(`[name=${n}]`)?.value.trim().replace(",", "."), bet = { m: x.player ? "prop" : x.bet.m };
        if (x.player) bet.stat = get("stat");
        if (get("over") != null) bet.over = get("over") === "1";
        if (get("line") != null) { bet.line = Number(get("line")); if (!get("line") || !Number.isFinite(bet.line)) return say(`Check the line for ${x.player?.name || x.team.name}.`, true); }
        if (x.player && !bet.stat) return say(`Pick a stat for ${x.player.name}.`, true);
        const can = choices(x.lg, x.player ? "player" : "team").map(c => c[0]);
        out.push({ lg: x.lg, team: slim(x.team), ...(x.player && { player: x.player }), game: x.game.id, what: [plays && "big", news && "news"].filter(k => k && can.includes(k)), bet, until: Math.max(Date.now() + DAY, x.game.start + 6 * HOUR) });
      }
      if (!out.length) return say("Turn on at least one bet to follow.", true);
      send(out, e.target);
    };
  }

  // ---- the home screen widget

  async function widget() {
    page("Big plays on your home screen", `<p>A widget with the latest big plays from the leagues you picked under "Big plays from". Tap a play to open it on the site.</p><p class="soft">It runs in Scriptable, a free app from the App Store. iPhone only. The iPhone decides when a widget refreshes, often every 5 to 20 minutes, so it runs behind your alerts.</p>
<ol><li>Install <a href="https://apps.apple.com/us/app/scriptable/id1405459188">Scriptable</a>.</li><li><button type="button" class="go" id="copy" disabled>Copy the widget</button></li><li>Open Scriptable, tap +, and paste. Tap the title at the top, name it Big plays, then tap Done.</li><li>On your home screen, hold an empty spot, tap Edit, then Add Widget, and pick Scriptable. The medium size fits best.</li><li>Hold the new widget, tap Edit Widget, and pick Big plays under Script.</li></ol><p class="soft">What you copy holds a private key to your sender. It can only read big plays, but don't share it. Disconnecting this phone ends it.</p>`);
    const b = main.querySelector("#copy");
    try {
      // Fetched before the tap, because an iPhone only allows copying right after one.
      const [{ key }, res] = await Promise.all([ctx.ask("/widget", { method: "POST", body: {} }), fetch(new URL("./widget.js", import.meta.url), { cache: "no-store" })]);
      if (!res.ok) throw Error("The widget didn't load. Try again in a moment.");
      const code = (await res.text()).replace("__SENDER__", ctx.sender()).replace("__KEY__", key);
      b.disabled = false;
      b.onclick = async () => { try { await navigator.clipboard.writeText(code); b.textContent = "Copied"; } catch { say("This phone didn't allow copying. Try again.", true); } };
    } catch (err) { if (b.isConnected) say(err.message, true); }
  }
  return { section, wire, widget };
}
