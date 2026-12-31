// Big play alerts: a banner for each big play in the leagues a visitor picks, while the site is open.
// What counts as big is decided by bigPlays below, which "Today's big plays" on Home and the phone alerts (phone/sender) also use.
var Alerts = (() => {
  const SPORTS = [["nfl", "NFL"], ["nba", "NBA"], ["nhl", "NHL"], ["cfb", "College football"], ["cbb", "College basketball"]];
  const SOCCER = [["eng.1", "Premier League"], ["uefa.champions", "Champions League"], ["esp.1", "La Liga"], ["ita.1", "Serie A"], ["ger.1", "Bundesliga"], ["fra.1", "Ligue 1"], ["usa.1", "MLS"], ["mex.1", "Liga MX"], ["fifa.world", "World Cup"]];
  const NAMES = Object.fromEntries([...SPORTS, ...SOCCER]), SHORT = { cfb: "CFB", cbb: "CBB" };
  const PATHS = { nfl: "football/nfl", nba: "basketball/nba", nhl: "hockey/nhl", cfb: "football/college-football", cbb: "basketball/mens-college-basketball" };
  const EVERY = 20000, IDLE = 300000, RECENT = 6 * 60000, SHOW = 12000, KEEP = 30, PAGE = 40;
  const isSoccer = lg => lg.includes(".");
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);

  // A play is worth a banner if it just happened. ESPN can take minutes to write up a review, and a page that has just opened must not replay old news.
  function fresh(wall, first, opened, now) {
    const at = Date.parse(wall);
    return Number.isFinite(at) ? at >= opened && now - at < RECENT : !first;
  }
  // The leagues' scoreboards list every game. College has too many, so only games with a ranked team count, plus every bowl.
  function wanted(lg, event) {
    if (lg !== "cfb" && lg !== "cbb") return true;
    return lg === "cfb" && event.season?.type === 3 || event.competitions[0].competitors.some(c => c.curatedRank?.current >= 1 && c.curatedRank.current <= 25);
  }
  // Soccer's scoreboard carries the goals and red cards itself. A goal is known by its number, because ESPN can change the scorer later.
  function soccerPlays(game, details) {
    const count = {}, score = { [game.home.id]: 0, [game.away.id]: 0 };
    return (details || []).filter(d => !d.shootout && (d.scoringPlay || d.redCard)).map(d => {
      const team = String(d.team?.id), kind = d.redCard ? "red" : "goal", who = d.athletesInvolved?.[0]?.displayName || "", club = [game.home, game.away].find(t => t.id === team)?.name || "";
      const n = count[kind + team] = (count[kind + team] || 0) + 1;
      if (kind === "goal") score[team] = (score[team] || 0) + 1;
      return { id: kind + team + "-" + n, tag: d.redCard ? "RED CARD" : d.ownGoal ? "OWN GOAL" : d.penaltyKick ? "PENALTY GOAL" : "GOAL", tx: [who, club && (who ? `(${club})` : club)].filter(Boolean).join(" "), as: score[game.away.id], hs: score[game.home.id], when: d.clock?.displayValue || "", wc: "" };
    });
  }
  function readGame(event) {
    const comp = event.competitions[0], side = k => { const c = comp.competitors.find(c => c.homeAway === k) || {}, t = c.team || {}; return { id: String(t.id || ""), abbr: t.abbreviation || "", name: t.shortDisplayName || t.displayName || "", color: t.color ? "#" + t.color : "", score: Number(c.score || 0) }; };
    return { id: String(event.id), startUtc: event.date, statusName: event.status?.type?.name || "", statusText: event.status?.type?.shortDetail || "", away: side("away"), home: side("home") };
  }
  const period = (lg, q, clk) => (lg === "cbb" ? q <= 2 ? "H" + q : "OT" : lg === "nhl" ? q <= 3 ? "P" + q : "OT" : q <= 4 ? "Q" + q : "OT") + (clk ? " " + clk : "");
  // Which plays are big, for "Today's big plays" on Home, the banners here and the phone alerts.
  function footballBigPlay(text,scoring){
   // After a replay reversal only the final ruling counts.
   const tx=String(text||"").split(/play was REVERSED\.?/i).at(-1).trim();
   if(!tx||/\bNo Play\b|two-point|extra point|\bkneels\b/i.test(tx)&&!/touchdown|\bTD\b/i.test(tx))return null;
   const yards=Number(tx.match(/\bfor (?:a )?(\d+)[ -]*(?:yards?|yds?)\b/i)?.[1]||tx.match(/\b(\d+)[ -]*(?:yards?|yds?) (?:pass|run|rush|interception|fumble|punt|kickoff)/i)?.[1]||0);
   if(scoring&&/touchdown|\bTD\b/i.test(tx))return yards>=20?yards+"-YD TOUCHDOWN":"TOUCHDOWN";
   if(scoring&&/\bsafety\b/i.test(tx))return "SAFETY";
   const kick=Number(tx.match(/(\d+)[ -]*(?:yards?|yds?) (?:field goal|FG)/i)?.[1]||0);
   if(kick)return scoring&&kick>=50?kick+"-YD FIELD GOAL":null;
   if(/\bintercept(?:ed|ion)\b/i.test(tx))return "INTERCEPTION";
   if(/fumbles?\b/i.test(tx)&&/recovered by (?!same)/i.test(tx)&&/RECOVERED by [A-Z]{2,3}-/.test(tx))return "FUMBLE LOST";
   if(yards<20||/punts?\b|kicks?\b|kickoff|penalty|incomplete|sacked/i.test(tx))return null;
   return yards+(/\bpass\b/i.test(tx)?"-YD CATCH":"-YD RUN");
  }
  const clock = clk => { const m = String(clk ?? "").match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/); return m ? (+m[1] || 0) * 60 + +m[2] : NaN; };
  // [place in the list, tag] of each big play. `as` and `hs` are the score after the play, `sc` whether it scored.
  function bigPlays(lg, plays) {
    const out = [];
    let away = 0, home = 0;
    plays.forEach((p, i) => {
      let tag = null;
      const left = clock(p.clk);
      if (lg === "nfl" || lg === "cfb") tag = footballBigPlay(p.tx, p.sc);
      else if (lg === "nhl") { if (p.sc && p.q <= 4) tag = p.q === 4 ? "OVERTIME GOAL" : "GOAL"; }
      else if (p.sc) {
        const before = Math.sign(away - home), after = Math.sign(p.as - p.hs), lastPeriod = lg === "cbb" ? p.q >= 2 : p.q >= 4;
        const feet = Number(p.tx.match(/(\d+)-foot/)?.[1] || 0), shot = !/free throw/i.test(p.tx);
        if (shot && left <= 1) tag = "BUZZER BEATER";
        else if (lastPeriod && left <= 300 && before !== after) tag = after === 0 ? "TIES IT LATE" : "GO-AHEAD " + (shot ? "SHOT" : "FREE THROW");
        else if (shot && feet >= 32) tag = feet + "-FOOT THREE";
      }
      if (p.sc) { away = p.as; home = p.hs; }
      if (tag) out.push([i, tag]);
    });
    return out;
  }
  // The players who made a play. ESPN also lists the snapper, whoever kicked the extra point after a touchdown and the like.
  function makers(list) {
    const id = x => x.athlete?.$ref?.match(/athletes\/(\d+)/)?.[1], of = f => (list || []).filter(x => f(x.type || "")).map(id).filter(Boolean), scorers = of(t => t === "scorer"), after = of(t => t === "patScorer").filter(i => !scorers.includes(i));
    return [...new Set(of(t => !/snapper|holder|tackle|assistedBy|patScorer|defender|rebounder|fouler|offense|^sub/i.test(t)))].filter(i => !after.includes(i));
  }
  // The big plays since the last look at a game. The phone alerts read games the same way, so what this needs from the page is passed in.
  async function readPlays(lg, seen, base, get, pick) {
    const items = [];
    base += `/plays?limit=${PAGE}&page=`;
    let page = seen.page || 1, data = await get(base + page);
    const last = data.pageCount || 1;
    if (last > page) { if (seen.page) items.push(...data.items); for (page = seen.page ? page + 1 : last; page <= last; page++) items.push(...(data = await get(base + page)).items); }
    else items.push(...data.items || []);
    seen.page = last;
    const teams = [seen.game.away, seen.game.home];
    const plays = items.filter(p => p.text).map(p => ({ id: String(p.id), wc: p.wallclock || "", q: p.period?.number || 0, clk: p.clock?.displayValue || "", tx: p.text, short: p.shortText || "", as: Number(p.awayScore || 0), hs: Number(p.homeScore || 0), sc: p.scoringPlay ? 1 : 0, tm: teams.find(t => t.id === p.team?.$ref?.match(/teams\/(\d+)/)?.[1])?.abbr || "", who: makers(p.participants) }));
    if (!plays.length) return [];
    // The rules compare each score with the one before, so begin from the score at the first play of this page.
    const start = last === 1 && !seen.before ? [] : [{ ...(seen.before || plays[0]), id: "start", sc: 1 }];
    const big = pick(lg, seen.game, [...start, ...plays]).filter(p => p.id !== "start" && !(start.length && !seen.before && p.id === plays[0].id));
    // The next look starts at the newest page, so remember the last play of the page before it.
    const turn = (Math.ceil(items.length / PAGE) - 1) * PAGE;
    if (turn > 0) seen.before = plays[turn - 1];
    return big.map(p => ({ ...p, tx: (lg === "nfl" || lg === "cfb") && p.short || p.tx.replace(/ 's/g, "'s"), when: period(lg, p.q, p.clk) }));
  }
  const boardPath = lg => `${isSoccer(lg) ? "soccer/" + lg : PATHS[lg]}/scoreboard${lg === "cfb" ? "?groups=80&limit=500" : lg === "cbb" ? "?groups=50&limit=500" : ""}`;
  const rules = { NAMES, SHORT, PATHS, isSoccer, fresh, wanted, soccerPlays, readGame, period, footballBigPlay, bigPlays, readPlays, boardPath };
  if (typeof document === "undefined") return rules;

  const settings = { leagues: [], sound: false, away: false };
  try { const saved = JSON.parse(localStorage.getItem("pbp-alerts") || "{}"); settings.leagues = (Array.isArray(saved.leagues) ? saved.leagues : []).filter(k => Object.hasOwn(NAMES, k)); settings.sound = saved.sound === true; settings.away = saved.away === true; } catch {}
  const save = () => { try { localStorage.setItem("pbp-alerts", JSON.stringify(settings)); } catch {} };
  // Phones pause a page in the background, so notices outside the page are only offered on a computer.
  const canNotify = "Notification" in window && matchMedia("(hover:hover) and (pointer:fine)").matches;
  const notifies = () => canNotify && settings.away && Notification.permission === "granted";

  const boards = new Map(), games = new Map(), opened = new Map(settings.leagues.map(k => [k, Date.now()]));
  let list = [], timer = 0, busy = false, failed = false, unread = 0, audio = null;
  const el = id => document.getElementById(id), bell = el("alertsButton"), panel = el("alertsPanel"), stack = el("alertStack");

  async function get(url) {
    // The moment in the address keeps ESPN's cache from handing back an old answer.
    const res = await fetch(url + (url.includes("?") ? "&" : "?") + "t=" + Math.floor(Date.now() / 10000), { cache: "no-store", signal: AbortSignal.timeout(10000) });
    if (!res.ok) throw Error("ESPN " + res.status);
    return res.json();
  }
  function add(lg, seen, plays, first) {
    const now = Date.now(), news = [];
    for (const p of plays) {
      if (seen.ids.has(p.id)) continue;
      seen.ids.add(p.id);
      const item = { ...p, lg, game: seen.game, at: Date.parse(p.wc) || now };
      if (first && !p.wc) continue;
      list.push(item);
      if (fresh(p.wc, first, opened.get(lg) || now, now) && !sentToPhone(lg)) news.push(item);
    }
    list = list.sort((a, b) => b.at - a.at).slice(0, KEEP);
    news.slice(-3).forEach(announce);
    if (news.length || plays.length) drawPanel();
  }
  async function checkGame(lg, event) {
    const key = lg + event.id, live = event.status?.type?.state;
    let seen = games.get(key);
    // One more look after the final whistle catches a winner at the buzzer.
    if (live !== "in" && !(live === "post" && seen && !seen.done)) return;
    const first = !seen, last = event.competitions[0].situation?.lastPlay, mark = last ? last.id + last.text : "";
    if (first) seen = { ids: new Set(), page: 0, at: 0 };
    seen.game = readGame(event);
    if (isSoccer(lg)) add(lg, seen, soccerPlays(seen.game, event.competitions[0].details), first);
    else if (first || live === "post" || mark !== seen.mark || Date.now() - seen.at > 60000) { const plays = await readPlays(lg, seen, coreFeed(lg, seen.game.id), get, pickBigPlays); if (settings.leagues.includes(lg)) add(lg, seen, plays, first); seen.mark = mark; seen.at = Date.now(); }
    if (live === "post") seen.done = true;
    games.set(key, seen);
  }
  async function checkLeague(lg) {
    const board = boards.get(lg) || { next: 0 };
    if (Date.now() < board.next) return;
    const data = await get("https://site.api.espn.com/apis/site/v2/sports/" + boardPath(lg));
    const events = (data.events || []).filter(e => e.competitions?.[0]?.competitors?.length === 2 && wanted(lg, e)), queue = [...events];
    const now = Date.now(), on = events.some(e => e.status?.type?.state === "in"), starts = events.filter(e => e.status?.type?.state === "pre").map(e => Date.parse(e.date)).filter(t => t > now);
    let bad = 0;
    await Promise.all([1, 2, 3].map(async () => { while (queue.length) try { await checkGame(lg, queue.shift()); } catch { bad++; } }));
    boards.set(lg, { live: events.filter(e => e.status?.type?.state === "in").length, next: on || bad ? 0 : Math.min(now + IDLE, ...starts) });
    if (bad) throw Error("Some games didn't load");
  }
  async function check() {
    clearTimeout(timer);
    // The work page stays quiet, even on a device that has alerts turned on for the main site.
    if (document.body.hasAttribute("data-work")) return;
    if (busy || !settings.leagues.length || document.hidden && !notifies()) return;
    busy = true;
    const done = await Promise.allSettled(settings.leagues.map(checkLeague));
    busy = false; failed = done.some(r => r.status === "rejected");
    if (!panel.hidden) drawPanel();
    clearTimeout(timer); timer = setTimeout(check, EVERY);
  }

  // On a phone signed up for alerts (phone.html), a play sent as a notification doesn't get a banner too.
  const phone = () => { try { return JSON.parse(localStorage.getItem("pbp-phone")); } catch { return null; } };
  const sentToPhone = lg => { const s = phone()?.settings; return Boolean(s?.big && s.leagues?.includes(lg)); };
  const label = lg => SHORT[lg] || NAMES[lg], score = p => `${p.game.away.abbr} ${p.as}, ${p.game.home.abbr} ${p.hs}`;
  const card = p => `<span class="alTop"><b>${esc(p.tag)}</b><span>${esc(label(p.lg))} · ${esc(p.when)}</span></span><span class="alText">${esc(p.tx)}</span><span class="alScore">${esc(score(p))}</span>`;
  function announce(p) {
    const box = document.createElement("div"), close = () => { clearTimeout(box.timer); box.remove(); };
    box.className = "alert"; box.innerHTML = `<button type="button" class="alOpen">${card(p)}</button><button type="button" class="alClose" aria-label="Dismiss">×</button>`;
    box.querySelector(".alOpen").onclick = () => { close(); open(p); };
    box.querySelector(".alClose").onclick = close;
    const wait = () => { box.timer = setTimeout(close, SHOW); };
    // A mouse or the keyboard on a banner holds it. A finger can't leave it, so a touch doesn't.
    const hold = () => clearTimeout(box.timer), resume = () => { hold(); wait(); };
    box.onpointerenter = e => { if (e.pointerType === "mouse") hold(); }; box.onpointerleave = resume; box.onfocusin = hold; box.onfocusout = resume;
    stack.prepend(box); while (stack.children.length > 3) stack.lastChild.remove(); wait();
    if (panel.hidden) { unread++; drawBell(); }
    if (settings.sound) beep();
    if (document.hidden && notifies()) try { const n = new Notification(`${p.tag} · ${score(p)}`, { body: `${p.tx} (${label(p.lg)}, ${p.when})`, tag: p.lg + p.game.id + p.id }); n.onclick = () => { window.focus(); n.close(); open(p); }; } catch {}
  }
  function open(p) {
    showPanel(false);
    if (isSoccer(p.lg)) { state.league = "soccer"; state.view = "scoreboard"; state.soccerDate = getEtIsoDate(p.game.startUtc); state.soccerLeague = "All"; state.soccerSearch = ""; pushAppHistory(); render(); return; }
    // The saved schedule can be hours old and still call this game scheduled.
    openPlay(p.lg, { ...p.game, ...pfSchedule(p.lg).find(g => String(g.id) === p.game.id), statusName: p.game.statusName }, p.id);
  }
  // Browsers only allow sound after a tap, so the first tap on the page readies it.
  function ready() { if (!settings.sound) return; try { audio ||= new (window.AudioContext || window.webkitAudioContext)(); if (audio.state !== "running") audio.resume().catch(() => {}); } catch {} }
  function beep() {
    if (audio?.state !== "running") return;
    [[660, 0], [880, .14]].forEach(([hz, wait]) => { const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + wait; o.frequency.value = hz; g.gain.setValueAtTime(.12, t); g.gain.exponentialRampToValueAtTime(.001, t + .3); o.connect(g).connect(audio.destination); o.start(t); o.stop(t + .3); });
  }

  function drawBell() {
    bell.classList.toggle("on", settings.leagues.length > 0); bell.dataset.count = unread ? Math.min(unread, 9) + (unread > 9 ? "+" : "") : "";
    bell.setAttribute("aria-label", `Big play alerts, ${settings.leagues.length ? "on" : "off"}${unread ? `, ${unread} new` : ""}`);
  }
  function drawPanel() {
    if (panel.hidden) return;
    const at = document.activeElement?.closest?.("#alertsPanel [data-al]")?.dataset.al, top = panel.scrollTop;
    const chip = ([k, name]) => `<button type="button" data-al="${k}" aria-pressed="${settings.leagues.includes(k)}">${esc(name)}</button>`;
    const live = settings.leagues.reduce((n, k) => n + (boards.get(k)?.live || 0), 0), read = settings.leagues.every(k => boards.has(k));
    const status = !settings.leagues.length ? "Pick a league to turn alerts on." : failed ? "ESPN didn't answer for some games. Trying again shortly." : !read ? "Checking for live games…" : live ? `Watching ${live} live game${live === 1 ? "" : "s"}.` : "No live games in these leagues right now. Alerts start when one does.";
    const shown = list.filter(p => settings.leagues.includes(p.lg)).slice(0, 10);
    panel.innerHTML = `<div class="alHead"><h2>Big play alerts</h2><button type="button" data-al="close" aria-label="Close alerts">×</button></div>
<p class="alNote" role="status">${status}</p>
<div class="alPick" role="group" aria-label="Leagues">${SPORTS.map(chip).join("")}</div>
<h3>Soccer</h3><div class="alPick" role="group" aria-label="Soccer leagues">${SOCCER.map(chip).join("")}</div>
<h3>How</h3><div class="alPick" role="group" aria-label="How alerts reach you">${chip(["sound", "Sound"]).replace(/aria-pressed="\w+"/, `aria-pressed="${settings.sound}"`)}${canNotify ? chip(["away", "Also when I'm in another tab"]).replace(/aria-pressed="\w+"/, `aria-pressed="${notifies()}"`) : ""}</div>
${phone() ? `<p class="alNote"><a href="phone.html#settings">Phone alerts</a> also reach you when the site is closed.</p>` : ""}<p class="alNote">${phone() ? "The ones here" : "Alerts"} work while this site is open${canNotify ? "" : " on your screen"}. College alerts cover ranked teams, and every bowl.</p>
${shown.length ? `<h3>Latest</h3><div class="alList">${shown.map((p, i) => `<button type="button" class="alOpen" data-al="play${i}">${card(p)}</button>`).join("")}</div>` : ""}`;
    panel.scrollTop = top; if (at) panel.querySelector(`[data-al="${at}"]`)?.focus({ preventScroll: true });
    panel.shown = shown;
  }
  function showPanel(on) {
    if (panel.hidden === !on) return;
    const inside = panel.contains(document.activeElement);
    panel.hidden = !on; bell.setAttribute("aria-expanded", String(on));
    if (on) { unread = 0; drawBell(); drawPanel(); } else if (inside) bell.focus({ preventScroll: true });
  }
  async function press(k) {
    if (k === "close") return showPanel(false);
    if (k.startsWith("play")) return open(panel.shown[Number(k.slice(4))]);
    if (k === "sound") { settings.sound = !settings.sound; if (settings.sound) { ready(); setTimeout(beep, 80); } }
    else if (k === "away") {
      if (notifies()) settings.away = false;
      else { settings.away = await Notification.requestPermission().catch(() => "denied") === "granted"; if (!settings.away) showToast("Your browser is blocking notifications for this site."); }
    } else {
      const on = !settings.leagues.includes(k);
      settings.leagues = on ? [...settings.leagues, k] : settings.leagues.filter(v => v !== k);
      // Turning a league on starts from now, whatever was read before.
      if (on) { opened.set(k, Date.now()); boards.delete(k); }
    }
    save(); drawBell(); drawPanel(); check();
  }
  bell.onclick = () => showPanel(panel.hidden);
  panel.onclick = e => { const b = e.target.closest("[data-al]"); if (b) press(b.dataset.al); };
  document.addEventListener("click", e => { if (!panel.hidden && !e.composedPath().some(n => n === panel || n === bell || n === stack)) showPanel(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape") showPanel(false); });
  // Browser Back changes the page under the panel, so the panel closes with it.
  window.addEventListener("popstate", () => showPanel(false));
  document.addEventListener("pointerup", ready);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { boards.forEach(b => { b.next = 0; }); check(); } });
  drawBell(); check();
  return { check, settings, ...rules };
})();
if (typeof module !== "undefined") module.exports = Alerts;
