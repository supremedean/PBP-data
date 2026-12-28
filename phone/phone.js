// The phone page. In a browser it explains how to add the site to the home screen. Opened from there it connects the phone to the alert
// sender (phone/sender) with a setup code, and holds the switches. Once connected it goes straight on to the site.
(async () => {
  const KEY = "pbp-phone", main = document.getElementById("phone"), esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const LEAGUES = [["nfl", "NFL"], ["nba", "NBA"], ["nhl", "NHL"], ["cfb", "College football"], ["cbb", "College basketball"], ["eng.1", "Premier League"], ["uefa.champions", "Champions League"], ["esp.1", "La Liga"], ["ita.1", "Serie A"], ["ger.1", "Bundesliga"], ["fra.1", "Ligue 1"], ["usa.1", "MLS"], ["mex.1", "Liga MX"], ["fifa.world", "World Cup"]];
  const KINDS = [["injury", "Injuries that move a projection", "A main player is ruled out or back in, or anyone whose absence moves a teammate's projection by 15% or more."], ["top10", "Top 10 props are ready", "Once a day for each league, on days with games. These edges aren't proven."], ["big", "Big plays", "Touchdowns, turnovers, long plays and late lead changes, as in \"Today's big plays\" on Today."]];
  const app = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true, apple = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1;
  const canPush = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  let mine = null, url = "", publicKey = "", state = null, prompt = null;
  try { mine = JSON.parse(localStorage.getItem(KEY)); } catch {}
  const save = () => { try { mine ? localStorage.setItem(KEY, JSON.stringify(mine)) : localStorage.removeItem(KEY); } catch {} };
  addEventListener("beforeinstallprompt", e => { e.preventDefault(); prompt = e; const b = document.getElementById("install"); if (b) b.hidden = false; });

  async function ask(path, { method = "GET", body } = {}) {
    let res, data = {};
    try { res = await fetch(url + path, { method, cache: "no-store", signal: AbortSignal.timeout(15000), headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...(mine?.token ? { Authorization: "Bearer " + mine.token } : {}) }, body: body && JSON.stringify(body) }); } catch { throw Error("The alert sender didn't answer. Check your connection and try again."); }
    try { data = await res.json(); } catch {}
    if (!res.ok) throw Object.assign(Error(data.error || "The alert sender had a problem. Try again in a minute."), { status: res.status });
    return data;
  }
  // The sender's address is kept on the phone and in no public file, because it carries the owner's account name. sw.js reads it from the cache.
  const address = text => { try { const u = new URL(/^https?:\/\//i.test(text.trim()) ? text.trim() : "https://" + text.trim()); return u.protocol === "https:" && /\.workers\.dev$/.test(u.hostname) || u.hostname === "localhost" ? u.origin : ""; } catch { return ""; } };
  const tell = async () => { try { await (await caches.open("pbp-phone")).put("phone/sender", new Response(url)); } catch {} };
  const say = (text, bad = false) => { const el = main.querySelector(".say"); if (el) { el.textContent = text; el.classList.toggle("bad", bad); } };
  const bytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
  const worker = async () => { await navigator.serviceWorker.register("sw.js"); return navigator.serviceWorker.ready; };
  // The phone can be given a new push address at any time, so each opening checks that the sender has the current one.
  async function renew() {
    if (!canPush || Notification.permission !== "granted") return;
    const reg = await worker();
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes((await ask("/key")).key) });
    if (sub.endpoint === mine.endpoint) return;
    await ask("/me", { method: "PUT", body: { sub: sub.toJSON() } });
    mine.endpoint = sub.endpoint; save();
  }

  // ---- adding to the home screen

  function install() {
    main.innerHTML = `<h1>Put Play by Play on your phone</h1><p>Add it to your home screen and it opens full screen, like an app.${apple ? " On an iPhone, alerts only work from there." : ""}</p>
<div ${/Android/.test(navigator.userAgent) ? "hidden" : ""}><h2>iPhone</h2><ol><li>Open this page in Safari. Alerts need iOS 16.4 or later.</li><li>Tap the Share button, the square with an arrow pointing up. In newer versions it is behind the ••• button.</li><li>Scroll down and tap <b>Add to Home Screen</b>, then <b>Add</b>. If it shows an "Open as Web App" switch, leave it on.</li><li>Open Play by Play from your home screen to finish.</li></ol></div>
<div ${apple ? "hidden" : ""}><h2>Android</h2><button type="button" class="go" id="install" ${prompt ? "" : "hidden"}>Install Play by Play</button><ol><li>Open this page in Chrome and tap the ⋮ menu.</li><li>Tap <b>Add to Home screen</b>, then <b>Install</b>.</li><li>Open Play by Play from your home screen to finish.</li></ol></div>
<p class="soft">On a computer, open this page's address on your phone instead.</p>`;
    main.querySelector("#install").onclick = async () => { await prompt?.prompt(); };
  }

  // ---- connecting

  function setup() {
    const old = !canPush ? "This phone can't receive alerts from a website. An iPhone needs iOS 16.4 or later (Settings, General, Software Update)." : "";
    main.innerHTML = `<h1>Turn on phone alerts</h1><p>Injuries that move a projection, the day's top 10 props and big plays, even when the site is closed.</p>
${old ? `<p class="say">${old}</p>` : `<p class="soft">This is a test for now, so it needs the sender's address and the setup code.</p><form><label class="field">Sender address<input name="sender" type="text" inputmode="url" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false" placeholder="name.account.workers.dev" required></label><label class="field">Setup code<input name="code" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" required></label><button class="go">Turn on alerts</button></form><p class="say" role="status"></p>`}
<div class="foot"><button type="button" class="plain" id="skip">Not now, open the site</button></div>`;
    main.querySelector("#skip").onclick = () => { mine = mine || {}; save(); location.href = "index.html"; };
    const form = main.querySelector("form");
    if (!form) return;
    // The key is fetched as soon as the address is in, so that nothing slow stands between the tap and the phone's own question.
    const find = async () => { const to = address(form.sender.value); if (!to) throw Error("That address doesn't look right. It ends in workers.dev."); if (to !== url || !publicKey) { url = to; publicKey = ""; publicKey = (await ask("/key")).key; } };
    form.sender.onchange = () => find().then(() => say(""), err => say(err.message, true));
    form.onsubmit = async e => {
      e.preventDefault();
      const code = form.code.value, b = form.querySelector("button");
      b.disabled = true;
      try {
        // Phones only show their permission question right after a tap, so it comes before anything slow.
        if (await Notification.requestPermission() !== "granted") throw Error(apple ? "Notifications are blocked. Turn them on in Settings, Notifications, Play by Play, then try again." : "Notifications are blocked. Allow them for this site in your phone's settings, then try again.");
        say("Connecting…");
        await find();
        const reg = await worker(), sub = await reg.pushManager.getSubscription() || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(publicKey) });
        const got = await ask("/pair", { method: "POST", body: { code, sub: sub.toJSON(), settings: { tz: Intl.DateTimeFormat().resolvedOptions().timeZone } } });
        await tell();
        mine = { token: got.token, sender: url, endpoint: sub.endpoint, settings: got.settings }; save(); state = got;
        await loadOwn();
        settings(); say("Alerts are on. Send yourself a test below.");
      } catch (err) { say(err.message, true); b.disabled = false; }
    };
  }

  // ---- the switches

  // The visitor's own alerts have a file of their own, loaded with the switches.
  let own = null;
  const loadOwn = async () => { own ||= (await import("./own.js")).ownAlerts({ main, ask, leagues: LEAGUES, sender: () => url, state: () => state, took: got => { state = got; }, back: text => { settings(); say(typeof text === "string" ? text : ""); scrollTo(0, 0); } }); };
  const when = at => new Date(at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
  function ago(at) { const m = Math.round((Date.now() - at) / 60000); return !at ? "not yet" : m < 1 ? "less than a minute ago" : m < 90 ? `${m} minute${m === 1 ? "" : "s"} ago` : when(at); }
  function settings() {
    const s = state.settings, chips = (name, list) => `<div class="chips" role="group" aria-label="Leagues">${list.map(([k, t]) => `<button type="button" data-chip="${name}" data-k="${k}" aria-pressed="${s[name].includes(k)}">${esc(t)}</button>`).join("")}</div>`;
    const row = ([k, t, more]) => `<label class="row"><span><b>${t}</b><small>${esc(more)}</small></span><input type="checkbox" role="switch" name="${k}" ${s[k] ? "checked" : ""}></label>`;
    const c = state.counts, total = KINDS.reduce((n, [k]) => n + (c[k]?.limit || 0), 0), silent = state.checked && Date.now() - state.checked > 15 * 60000;
    main.innerHTML = `<h1>Phone alerts</h1><p class="say" role="status"></p>
${silent ? `<p class="say bad">The sender last looked for news ${ago(state.checked)}. It should do that every few minutes, so alerts may be missing.</p>` : ""}
<button type="button" class="go" id="test">Send me a test</button>
<h2>Which alerts</h2><div class="rows">${KINDS.map(row).join("")}</div>
${own.section()}
<h2>Injuries and top 10 for</h2>${chips("sims", LEAGUES.slice(0, 2))}
<h2>Big plays from</h2>${chips("leagues", LEAGUES)}<p class="soft">College games count when a ranked team plays, and every bowl.</p>
<button type="button" class="plain" id="widget">Put big plays on your home screen</button>
<h2>How many, and when</h2><div class="rows"><label class="row"><span><b>Most in a day</b><small>${state.today} sent today. The last 5 places are kept for injuries and the top 10, because big plays alone can fill a day.</small></span><select name="limit">${[10, 20, 40].map(n => `<option ${n === s.limit ? "selected" : ""}>${n}</option>`).join("")}</select></label>
<label class="row"><span><b>Quiet hours</b><small>Nothing is sent. An injury or top 10 still worth knowing comes when they end. Big plays don't.</small></span><input type="checkbox" role="switch" name="quiet" ${s.quiet ? "checked" : ""}></label>
<label class="row" ${s.quiet ? "" : "hidden"}><span><b>Let 24-hour alerts through</b><small>Bets and other alerts that end by themselves still come during quiet hours.</small></span><input type="checkbox" role="switch" name="late" ${s.late ? "checked" : ""}></label></div>
<div class="times" ${s.quiet ? "" : "hidden"}><input type="time" name="from" aria-label="Quiet from" value="${s.from}"> to <input type="time" name="to" aria-label="Quiet until" value="${s.to}"></div>
<h2>Sent and opened, last 30 days</h2><table><thead><tr><th scope="col">Alert</th><td>Sent</td><td>Opened</td></tr></thead><tbody>${[...KINDS, ["own", "Your own alerts"]].map(([k, t]) => `<tr><th scope="row">${t}</th><td>${c[k]?.sent || 0}</td><td>${c[k]?.opened || 0}</td></tr>`).join("")}</tbody></table>${total ? `<p class="soft">${total} more ${total === 1 ? "was" : "were"} held back by the daily limit.</p>` : ""}
${state.last.length ? `<h2>Latest</h2><ul class="last">${state.last.map(x => `<li>${esc(x.title)}<small>${esc(when(x.at))}${x.status === "sent" ? x.opened ? ", opened" : "" : ", not delivered"}</small></li>`).join("")}</ul>` : ""}
<p class="soft">Last looked for news: ${ago(state.checked)}.${state.trouble ? ` Trouble reading ${esc(state.trouble)}.` : ""}</p>
<div class="foot"><button type="button" class="plain" id="off">Disconnect this phone</button></div>`;
    own.wire();
    main.querySelector("#widget").onclick = () => own.widget();
    main.querySelector("#test").onclick = async e => { e.target.disabled = true; say("Sending…"); try { state = await ask("/test", { method: "POST", body: {} }); settings(); say("Sent. It should arrive within a few seconds."); } catch (err) { again(err); } };
    main.querySelector("#off").onclick = async () => {
      try { await ask("/me", { method: "DELETE" }); } catch (err) { if (err.status !== 401) return say(err.message, true); }
      try { await (await (await worker()).pushManager.getSubscription())?.unsubscribe(); } catch {}
      mine = {}; save(); setup();
    };
    main.onchange = e => { const t = e.target; if (t.name) change({ [t.name]: t.type === "checkbox" ? t.checked : t.name === "limit" ? Number(t.value) : t.value }); };
    for (const b of main.querySelectorAll("[data-chip]")) b.onclick = () => { const k = b.dataset.k, was = state.settings[b.dataset.chip]; change({ [b.dataset.chip]: was.includes(k) ? was.filter(v => v !== k) : [...was, k] }); };
  }
  function again(err) { if (err.status === 401) { mine = {}; save(); setup(); } else settings(); say(err.message, true); }
  let queue = Promise.resolve();
  function change(part) {
    // Shown at once, then saved in order, so quick taps don't undo each other.
    state.settings = { ...state.settings, ...part };
    const top = scrollY, name = document.activeElement?.name, k = document.activeElement?.dataset?.k, chip = document.activeElement?.dataset?.chip;
    settings(); scrollTo(0, top); (name ? main.querySelector(`[name="${name}"]`) : k && main.querySelector(`[data-chip="${chip}"][data-k="${k}"]`))?.focus({ preventScroll: true });
    queue = queue.then(async () => { const got = await ask("/me", { method: "PUT", body: { settings: part } }); state = { ...got, settings: state.settings }; mine.settings = got.settings; save(); say(""); }).catch(async err => { try { state = await ask("/me"); } catch {} again(err); });
  }

  // ---- which of these to show

  url = mine?.sender || "";
  // Opened from the home screen by a phone that has made its choice: on to the site, after a short check of its push address.
  if (app && mine && location.hash !== "#settings") {
    if (mine.token) try { await Promise.race([renew(), new Promise(r => setTimeout(r, 1200))]); } catch {}
    return location.replace("index.html");
  }
  if (!app && (apple || !mine) && location.hash !== "#settings") return install();
  if (!mine?.token || !url) return setup();
  tell();
  try { [state] = await Promise.all([ask("/me"), loadOwn()]); mine.settings = state.settings; save(); settings(); if (!state.connected) mine.endpoint = ""; renew().catch(() => {}); } catch (err) {
    if (err.status === 401) { mine = {}; save(); setup(); say(err.message, true); } else main.innerHTML = `<h1>Phone alerts</h1><p class="say bad">${esc(err.message)}</p><div class="foot"><button type="button" class="plain" onclick="location.reload()">Try again</button></div>`;
  }
})();
