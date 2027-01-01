// Player Lab: state, routing and clicks.

const TABS = [["sheet", "Sheet"], ["answer", "Answer"], ["player", "Player"], ["teammates", "With / without"], ["defense", "Defenses"], ["compare", "Compare"], ["movers", "Movers"]];
const VIEW = { sheet: viewSheet, answer: viewAnswer, player: viewPlayer, teammates: viewMates, defense: viewDefense, compare: viewCompare, movers: viewMovers };
const KEY = "playerlab-v2";   // v2: the Sheet is the first page
const S = {
  lg: "nba", tab: "sheet", side: "over", player: {}, stat: null, line: null, win: 10, filt: [], minMin: 0, logAll: false,
  wwMode: "with", mateSel: {}, defPos: null, defStat: null, defNext: false, defTeam: {},
  cmp: {}, mov: "minUp", movStat: null, movNext: true,
  shGame: {}, shStat: {}, shOnly: [], shSort: "game", shSel: {}, shAll: false, shTable: false,
  slGame: {}, slStat: {}, slSort: "game", slDir: 1, slQ: "", slMin: false, slAll: false, dark: null
};
function save() { try { localStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { } }
function restore(extra) {
  try { Object.assign(S, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) { }
  if (extra && typeof extra === "object") Object.assign(S, extra);
  if (!LEAGUES.includes(S.lg)) S.lg = "nba";
}

const view = () => document.getElementById("view");
function render(keepScroll) {
  if (!META || LEAGUES.some(l => !DB[l]?.model)) return;   // a phone can fire `resize` while the files are still arriving
  const el = view(), old = keepScroll ? [...el.querySelectorAll(".scroll,.scrollX")].map(x => x.scrollLeft) : null;
  document.documentElement.classList.toggle("afterDark", S.dark ?? matchMedia("(prefers-color-scheme: dark)").matches);
  document.getElementById("lgSeg").innerHTML = LEAGUES.map(l => `<button type="button" data-act="lg" data-v="${l}" aria-pressed="${l === S.lg}">${LG_NAME[l]}</button>`).join("");
  document.getElementById("tabs").innerHTML = TABS.map(([k, n]) => `<a href="#${k}" ${k === S.tab ? 'aria-current="page"' : ""}>${n}</a>`).join("");
  const W = Math.min(el.clientWidth, 1180) - 2 * parseFloat(getComputedStyle(el).paddingLeft) - (innerWidth <= 600 ? 26 : 34);   // the room inside a card
  el.innerHTML = VIEW[S.tab](W);
  if (S.tab === "sheet") sheetAfter();
  const now = [...el.querySelectorAll(".scroll,.scrollX")];
  now.forEach((x, i) => {
    if (old && old[i] != null && old.length === now.length) x.scrollLeft = old[i];
    else if (x.querySelector("svg.bars")) x.scrollLeft = x.scrollWidth;
    else { const on = x.querySelector('[aria-pressed="true"]'); if (on && x.classList.contains("scroll")) x.scrollLeft = Math.max(0, on.getBoundingClientRect().left - x.getBoundingClientRect().left - 60); }
  });
  const m = META.leagues[S.lg];
  document.getElementById("foot").innerHTML = `${LG_NAME[S.lg]}: ${m.games} finished games and ${m.players} players through ${new Date(m.through + "T12:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric" })}. Lines are DraftKings' last listed line for each game. Built ${new Date(META.built.replace("Z", ":00Z")).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })} ET from the site's saved data. It is rebuilt several times a day.`;
  save();
}
function go(tab) {
  S.tab = tab;
  if (location.hash !== "#" + tab) { try { history.replaceState(null, "", "#" + tab); } catch (e) { location.hash = tab; } }
  render(); scrollTo(0, 0);
}
function resetPlayerView() { S.line = null; S.filt = []; S.logAll = false; }

const ACT = {
  lg(v) { S.lg = v; S.stat = null; resetPlayerView(); S.slAll = false; S.shAll = false; },
  dark() { S.dark = !document.documentElement.classList.contains("afterDark"); },
  pick(v, el) {
    const lg = el.dataset.lg;
    for (const r of document.querySelectorAll(".results")) r.innerHTML = "";
    for (const i of document.querySelectorAll("[data-search]")) i.value = "";
    if (el.dataset.target === "cmp") {
      if (lg !== S.lg) { S.lg = lg; S.stat = null; S.line = null; }
      const list = S.cmp[lg] ||= [];
      if (!list.includes(v) && list.length < 4) list.push(v);
      S.line = list.length === 1 ? null : S.line;
      return;
    }
    S.lg = lg; S.player[lg] = v; resetPlayerView();
    if (el.dataset.stat) S.stat = el.dataset.stat;
    if (el.dataset.line) S.line = +el.dataset.line;
    if (el.dataset.side) S.side = el.dataset.side;
    if (S.tab !== "player" && S.tab !== "teammates" && S.tab !== "answer") return go(S.tab === "sheet" ? "answer" : "player"), false;
    scrollTo(0, 0);
  },
  stat(v) { S.stat = v; S.line = null; },
  side(v) { S.side = v; },
  altLine(v) { S.line = +v; S.side = "over"; scrollTo(0, 0); },
  line(v) { const cur = parseFloat(document.getElementById("lineIn").value); S.line = Math.max(0.5, (isNaN(cur) ? 0.5 : cur) + +v); },
  setLine(v) { S.line = +v; },
  win(v) { S.win = v === "all" ? "all" : +v; },
  filt(v) { S.filt = S.filt.includes(v) ? S.filt.filter(x => x !== v) : [...S.filt, v]; },
  logAll() { S.logAll = !S.logAll; },
  wwMode(v) { S.wwMode = v; },
  mate(v, el) { const p = curPlayer(), m = S.mateSel[p.n] ||= {}, n = el.dataset.n; if (m[n] === v) delete m[n]; else m[n] = v; },
  mateClear() { const p = curPlayer(); delete S.mateSel[p.n]; },
  defPos(v) { S.defPos = v; }, defStat(v) { S.defStat = v; }, defNext(v) { S.defNext = v === "next"; },
  defTeam(v) { S.defTeam[S.lg] = S.defTeam[S.lg] === v ? "" : v; },
  cmpDrop(v) { S.cmp[S.lg] = (S.cmp[S.lg] || []).filter(x => x !== v); },
  mov(v) { S.mov = v; }, movStat(v) { S.movStat = v; }, movNext(v) { S.movNext = v === "next"; },
  slGame(v) { S.slGame[S.lg] = v; S.slAll = false; }, slStat(v) { S.slStat[S.lg] = v; S.slAll = false; },
  slSort(v) { if (v === "game") { S.slSort = "game"; S.slDir = 1; } else if (S.slSort === v) S.slDir = -S.slDir; else { S.slSort = v; S.slDir = 1; } },
  shGame(v) { S.shGame[S.lg] = v; S.shAll = false; delete S.shSel[S.lg]; }, shStat(v) { S.shStat[S.lg] = v; S.shAll = false; delete S.shSel[S.lg]; },
  shOnly(v) { S.shOnly = S.shOnly.includes(v) ? S.shOnly.filter(x => x !== v) : [...S.shOnly, v]; S.shAll = false; delete S.shSel[S.lg]; },
  shSel(v) { const cur = S.shSel[S.lg], stat = sheetStat(S.lg); S.shSel[S.lg] = { n: cur && cur.n === v && cur.stat === stat && innerWidth <= 760 ? "" : v, stat }; },
  shOpen() { return go("answer"), false; },
  shCmp(v) { const l = S.cmp[S.lg] ||= []; if (!l.includes(v) && l.length < 4) l.push(v); },
  shAll() { S.shAll = true; }, shTable() { S.shTable = !S.shTable; scrollTo(0, 0); },
  slMin() { S.slMin = !S.slMin; }, slAll() { S.slAll = true; },
  bar(v, el) {
    const p = curPlayer(), info = document.getElementById("barInfo");
    for (const b of document.querySelectorAll(".bar.on")) b.classList.remove("on");
    el.classList.add("on");
    if (p && info) info.innerHTML = barInfoText(p, +el.dataset.k);
    return false;
  }
};

document.addEventListener("click", ev => {
  const el = ev.target.closest("[data-act]");
  if (!el) { if (!ev.target.closest(".search")) for (const r of document.querySelectorAll(".results")) r.innerHTML = ""; return; }
  const fn = ACT[el.dataset.act];
  if (fn && fn(el.dataset.v, el) !== false) render(true);
});
document.addEventListener("keydown", ev => {
  if (ev.key === "Enter" && ev.target.matches("[data-act][tabindex]")) ev.target.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  if (ev.key === "Enter" && ev.target.matches("[data-search]")) { const first = ev.target.parentNode.querySelector(".results button"); if (first) first.click(); }
});
document.addEventListener("input", ev => {
  const t = ev.target;
  if (t.dataset.search) document.getElementById("res-" + t.dataset.search).innerHTML = searchResults(t.value, t.dataset.search);
  else if (t.id === "slQ") {
    S.slQ = t.value; S.slAll = false; render(true);
    const n = document.getElementById("slQ"); n.focus(); n.setSelectionRange(n.value.length, n.value.length);
  }
});
document.addEventListener("change", ev => {
  const t = ev.target;
  if (t.id === "lineIn") { const v = parseFloat(t.value); if (!isNaN(v) && v >= 0) { S.line = v; render(true); } }
  if (t.id === "minMin") { S.minMin = +t.value; render(true); }
  if (t.id === "shSort") { S.shSort = t.value; S.shAll = false; render(true); }
});
addEventListener("hashchange", () => { let h = location.hash.slice(1); if (h === "slate") h = "sheet"; if (VIEW[h] && h !== S.tab) go(h); });
let rz; addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => render(true), 150); });

async function start(saved) {
  try { await loadAll(); } catch (e) { view().innerHTML = `<p class="empty">The saved games did not load. Reload the page to try again.</p>`; return; }
  restore(saved);
  const h = location.hash.slice(1) === "slate" ? "sheet" : location.hash.slice(1);
  if (VIEW[h]) S.tab = h; else if (!VIEW[S.tab]) S.tab = "sheet";
  render();
  window.claude?.hot?.snapshot?.(() => S);
}
if (window.claude?.hot?.ready) window.claude.hot.ready(start); else start(window.claude?.hot?.data);
