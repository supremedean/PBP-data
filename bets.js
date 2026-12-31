// The bet log (#bets): type in a bet, and once its game starts see whether its price beat the closing price. Loaded only when the page is opened.
// Bets are kept in this browser's storage and nowhere else. What it asks the network for is the site's own files: the simulated games, the books'
// prices, the closing prices (close/<league>/<ESPN id>.json on the prices branch, rules in feeds/CONTRACT.md) and the reports of finished games.
const BetsPage = (() => {
  const KEY = "pbp-bets", esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const known = v => typeof v === "number" && Number.isFinite(v), PRICE = typeof Odds !== "undefined" ? Odds : require("./odds.js");

  // ---------- what can be logged ----------
  const LINES = { __proto__: null, SPREAD: "Spread", TOTAL: "Total", ML: "Moneyline" };
  const YES = { __proto__: null, TD: "Anytime TD", FIRST_TD: "First TD", DOUBLE_DOUBLE: "Double-Double", FIRST_BASKET: "First Basket" };
  const STATS = {
    __proto__: null,
    nfl: ["PASSY", "PASSTD", "CMP", "ATT", "INT", "RUSHY", "RUSH", "LONGRUSH", "RECY", "REC", "LONGREC", "FGM", "KPTS", "TD", "FIRST_TD"],
    nba: ["PTS", "REB", "AST", "3PM", "PRA", "P+R", "P+A", "R+A", "STL", "BLK", "TOV", "DOUBLE_DOUBLE", "FIRST_BASKET"],
  };
  const PARTS = { PRA: ["PTS", "REB", "AST"], "P+R": ["PTS", "REB"], "P+A": ["PTS", "AST"], "R+A": ["REB", "AST"] };
  const BOOKS = { __proto__: null, draftkings: "DraftKings", fanduel: "FanDuel", betmgm: "BetMGM", caesars: "Caesars", bet365: "bet365", fanatics: "Fanatics", betrivers: "BetRivers", hardrock: "Hard Rock Bet", thescore: "theScore Bet", bovada: "Bovada", pinnacle: "Pinnacle", other: "Another book" };
  const ENDS = { __proto__: null, won: "Won", lost: "Lost", push: "Push", void: "Refunded" };
  const sidesOf = stat => stat === "SPREAD" || stat === "ML" ? ["home", "away"] : YES[stat] ? ["yes"] : ["over", "under"];
  const lined = stat => stat !== "ML" && !YES[stat];
  const nameOf = stat => LINES[stat] || YES[stat] || PRICE.NAMES[stat] || stat, shortOf = stat => YES[stat] || PRICE.SHORT[stat] || stat;

  // ---------- the closing price ----------
  const decimal = odds => odds > 0 ? 1 + odds / 100 : 1 + 100 / -odds;
  // split() of pricerun/combine.py: the chance of over, given no push, for a stat with this mean. Its result follows a negative binomial.
  const WIDTH = 900;
  function split(mean, [a, b], line) {
    const spread = Math.max(a * mean + b * mean ** 2, mean * 1.0001), size = mean ** 2 / (spread - mean), step = Math.log(mean / (size + mean));
    let log = -size * Math.log1p(mean / size), under = 0, over = 0;
    for (let k = 0; k < WIDTH; k++) {
      if (k) log += Math.log((k - 1 + size) / k) + step;
      if (k < line) under += Math.exp(log); else if (k > line) over += Math.exp(log);
    }
    return over / (over + under);
  }
  // The part of a closing file that one bet needs, which is kept with the bet because the files go after 60 days. Null when it holds nothing for it.
  function slice(file, bet) {
    if (file?.v !== 1) return null;
    const { stat } = bet, early = v => known(v) ? v : null, chance = v => known(v) && v > 0 && v < 100;
    if (LINES[stat]) {
      const g = file.game?.[stat], lines = (g?.lines || []).filter(r => chance(r[1]) && (stat === "ML" || known(r[0]))).map(r => [known(r[0]) ? r[0] : null, r[1], r[2]]);
      return lines.length ? { lines, early: early(g.early) } : null;
    }
    if (YES[stat]) { const y = file.yes?.[bet.player.id]?.[stat]; return y && chance(y[0]) ? { yes: [y[0], y[1]], early: early(y[2]) } : null; }
    const p = file.players?.[bet.player.id]?.[stat], shape = file.shapes?.[stat];
    return p && known(p[0]) && chance(p[1]) ? { prop: [p[0], p[1], known(p[2]) ? p[2] : null, p[3]], shape: known(shape?.[0]) && known(shape?.[1]) ? [shape[0], shape[1]] : null, early: early(p[4]) } : null;
  }
  const verdict = (v, near) => Math.abs(v) < near ? "even" : v > 0 ? "better" : "worse";
  // The bet against the close. `value` is what $1 on the bet's price was worth at the close's fair chance, less the $1, when it doesn't push.
  //   { kind: "price", chance, value, line, moved, verdict }   line: where it closed, from the bet's side. moved: worked out for a line that wasn't the closing one
  //   { kind: "points", points, line }                         the books closed on another line. Only the move is known, not its worth: a far line at a
  //                                                            short price would look like a big win, so this never counts as beating the close
  //   { kind: "yes", mine, close, verdict }                    both with the book's cut still in, so only better or worse can be said
  function grade(bet, close) {
    if (!close) return null;
    const turned = bet.side === "away" || bet.side === "under", own = v => bet.stat === "SPREAD" && turned ? 0 - v : v;
    const priced = (over, line, moved) => { const chance = turned ? 1 - over : over, value = chance * decimal(bet.odds) - 1; return { kind: "price", chance, value, line, moved, verdict: verdict(value, .001) }; };
    // More points than the close is better for a spread or an under, fewer for an over.
    const points = line => { const d = bet.stat === "SPREAD" || bet.side === "under" ? bet.line - line : line - bet.line; return { kind: "points", points: d, line }; };
    if (close.yes) { const mine = 100 / decimal(bet.odds); return { kind: "yes", mine, close: close.yes[0], verdict: verdict(close.yes[0] - mine, .05) }; }
    if (close.lines) {
      const hit = close.lines.find(r => bet.stat === "ML" || own(r[0]) === bet.line);
      return hit ? priced(hit[1] / 100, bet.stat === "ML" ? null : bet.line, false) : points(own(close.lines[0][0]));
    }
    const [line, chance, mean] = close.prop;
    if (line === bet.line) return priced(chance / 100, line, false);
    return mean > 0 && close.shape && bet.line >= 0 && bet.line < WIDTH - 1 ? priced(Math.min(Math.max(split(mean, close.shape, bet.line), 1e-4), 1 - 1e-4), line, true) : points(line);
  }

  // ---------- won or lost ----------
  // From a finished game's report (reports/build.py). { v, got } when it can tell, { ask } with the reason when it can't, null without a report.
  function result(bet, report) {
    const f = report?.final;
    if (!known(f?.home) || !known(f?.away) || String(report.espn) !== bet.game.espn) return null;
    const settle = d => ({ v: d > 0 ? "won" : d < 0 ? "lost" : "push" }), by = (f.home - f.away) * (bet.side === "away" ? -1 : 1), score = `${report.away.abbr} ${f.away}, ${report.home.abbr} ${f.home}`;
    if (bet.stat === "ML") return { ...settle(by), got: score };
    if (bet.stat === "SPREAD") return { ...settle(by + bet.line), got: score };
    if (bet.stat === "TOTAL") return { ...settle((f.home + f.away - bet.line) * (bet.side === "over" ? 1 : -1)), got: score };
    if (/^FIRST_/.test(bet.stat)) return { ask: "Our box scores don't say who scored first. Mark it below." };
    const box = [...report.box?.home || [], ...report.box?.away || []].find(x => x[0] === bet.player.id)?.[2];
    if (!box) return { ask: "He isn't in our final box score, so he may not have played. Mark it below." };
    // Dressed with nothing recorded: a book voids it if he never got on, which the report can't show.
    if (!Object.values(box).some(v => v)) return { ask: "He has no stats in our box score, so he may not have played. Mark it below." };
    const n = k => box[k] || 0;
    // The report counts rushing and receiving touchdowns only, so none there doesn't settle a lost bet.
    if (bet.stat === "TD") return n("TD") > 0 ? { v: "won", got: `${n("TD")} TD` } : { ask: "No rushing or receiving touchdown. Our box scores leave out returns and recoveries, so mark it below." };
    if (bet.stat === "DOUBLE_DOUBLE") { const c = ["PTS", "REB", "AST", "STL", "BLK"].filter(k => n(k) >= 10).length; return { v: c > 1 ? "won" : "lost", got: `${n("PTS")} points, ${n("REB")} rebounds, ${n("AST")} assists` }; }
    const got = (PARTS[bet.stat] || [bet.stat]).reduce((t, k) => t + n(k), 0);
    return { ...settle((got - bet.line) * (bet.side === "over" ? 1 : -1)), got: String(got) };
  }
  const profit = bet => bet.result?.v === "won" ? bet.stake * (decimal(bet.odds) - 1) : bet.result?.v === "lost" ? -bet.stake : 0;

  function summary(bets) {
    const graded = bets.map(b => grade(b, b.close)).filter(g => g?.verdict), priced = graded.filter(g => g.kind === "price"), n = k => bets.filter(b => b.result?.v === k).length, settled = bets.filter(b => b.result);
    return { bets: bets.length, open: bets.length - settled.length, won: n("won"), lost: n("lost"), push: n("push"), void: n("void"),
      compared: graded.length, better: graded.filter(g => g.verdict === "better").length, worse: graded.filter(g => g.verdict === "worse").length, even: graded.filter(g => g.verdict === "even").length,
      priced: priced.length, value: priced.length ? priced.reduce((t, g) => t + g.value, 0) / priced.length : null, money: settled.reduce((t, b) => t + profit(b), 0), staked: settled.filter(b => b.result.v === "won" || b.result.v === "lost").reduce((t, b) => t + b.stake, 0) };
  }

  // ---------- keeping them ----------
  const words = (v, most = 60) => String(v ?? "").replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, most);
  function cleanClose(c, bet) {
    const early = known(c?.early) ? c.early : null, nums = r => Array.isArray(r) && r.every(v => v === null || known(v));
    const f = { v: 1, game: {}, players: {}, yes: {}, shapes: {} }, id = bet.player?.id;
    if (LINES[bet.stat] && Array.isArray(c?.lines) && c.lines.every(nums)) f.game[bet.stat] = { early, lines: c.lines };
    else if (YES[bet.stat] && nums(c?.yes)) f.yes[id] = { [bet.stat]: [...c.yes.slice(0, 2), early] };
    else if (nums(c?.prop)) { f.players[id] = { [bet.stat]: [...c.prop.slice(0, 4), early] }; if (nums(c.shape)) f.shapes[bet.stat] = c.shape; }
    return slice(f, bet);
  }
  const lineOk = (stat, v) => known(v) && Number.isInteger(v * 2) && (stat === "SPREAD" ? Math.abs(v) < 100 : v >= 0 && v < 1000);
  const oddsOk = v => Number.isInteger(v) && Math.abs(v) >= 100 && Math.abs(v) <= 100000, stakeOk = v => known(v) && v > 0 && v <= 1e6;
  // One bet as this page keeps it, or null when it isn't one. Text pasted in passes through here too, so nothing in it is taken on trust.
  function clean(b) {
    if (!b || typeof b !== "object" || !STATS[b.lg]) return null;
    const line = lined(b.stat) ? b.line : null, team = t => ({ abbr: words(t?.abbr, 5), name: words(t?.name, 40) }), g = b.game || {};
    if (!LINES[b.stat] && !STATS[b.lg].includes(b.stat) || !sidesOf(b.stat).includes(b.side) || line !== null && !lineOk(b.stat, line) || lined(b.stat) && line === null) return null;
    if (!oddsOk(b.odds) || !stakeOk(b.stake) || !/^[\w-]{1,40}$/.test(b.id || "") || !/^\d{1,12}$/.test(g.espn || "") || !Date.parse(g.kickoff) || !Date.parse(b.at)) return null;
    const player = LINES[b.stat] ? null : { id: words(b.player?.id, 20), name: words(b.player?.name), team: words(b.player?.team, 5) };
    if (player && (!/^[\w-]+$/.test(player.id) || !player.name)) return null;
    const out = { id: b.id, at: new Date(b.at).toISOString(), lg: b.lg, game: { espn: g.espn, kickoff: new Date(g.kickoff).toISOString(), away: team(g.away), home: team(g.home) }, stat: b.stat, player, side: b.side, line, book: BOOKS[b.book] ? b.book : "other", odds: b.odds, stake: b.stake };
    const close = cleanClose(b.close, out);
    if (close) out.close = close;
    if (b.result && ENDS[b.result.v]) out.result = { v: b.result.v, by: b.result.by === "you" ? "you" : "site", ...(b.result.got && { got: words(b.result.got) }), ...(b.result.sure && { sure: true }) };
    return out;
  }
  function parse(text) {
    let rows; try { rows = JSON.parse(text); } catch { return null; }
    if (rows?.v !== 1 || !Array.isArray(rows.bets)) return null;
    const bets = [...new Map(rows.bets.map(clean).filter(Boolean).map(b => [b.id, b])).values()];
    return { bets, bad: rows.bets.length - bets.length };
  }
  const write = bets => JSON.stringify({ v: 1, bets });
  // Bets in both keep this browser's copy, unless only the pasted one has a result or a close.
  const merge = (mine, more) => { const all = new Map(mine.map(b => [b.id, b])); for (const b of more) { const old = all.get(b.id); all.set(b.id, old ? { ...b, ...old } : b); } return [...all.values()]; };

  // ---------- examples ----------
  // Made-up teams and players, marked against made-up closes and box scores by the same rules as real bets. They are never saved.
  function examples(now = Date.now()) {
    const at = h => new Date(now + h * 36e5).toISOString(), game = (n, h) => ({ espn: String(n), kickoff: at(h), away: { abbr: "AWY", name: "Away Team" }, home: { abbr: "HOM", name: "Home Team" } });
    const old = game(1, -30), hoops = game(2, -26), next = game(3, 20), who = (id, name, team = "HOM") => ({ id, name: `Example ${name}`, team });
    const nfl = { v: 1, game: { SPREAD: { early: 5, lines: [[-4.5, 50.4, 5], [-4, 51.9, 2]] }, ML: { early: 5, lines: [[null, 64.8, 9]] } }, players: { "e-1": { RECY: [58.5, 50.6, 70.936, 9, 5] }, "e-2": { RUSHY: [49.5, 49.3, 56.468, 8, 5] } }, yes: { "e-2": { TD: [47.9, 8, 5] } }, shapes: { RECY: [37.0182, .0003], RUSHY: [23.8101, .0003] } };
    const nba = { v: 1, game: { TOTAL: { early: 4, lines: [[228.5, 50.2, 6]] } }, players: { "e-3": { PTS: [24.5, 53.8, 26.262, 9, 4] }, "e-4": { REB: [8.5, 47.1, 8.539, 8, 4] } }, yes: {}, shapes: { PTS: [3.2214, .0003], REB: [1.2599, .0103] } };
    const report = (g, home, away, box) => ({ espn: g.espn, home: g.home, away: g.away, final: { home, away }, box: { home: box, away: [] } });
    const ends = { 1: report(old, 27, 20, [["e-1", "", { REC: 6, RECY: 71 }], ["e-2", "", { RUSH: 14, RUSHY: 44, TD: 1 }]]), 2: report(hoops, 112, 109, [["e-3", "", { PTS: 23, REB: 4 }], ["e-4", "", { PTS: 9, REB: 11 }]]) };
    const rows = [["nfl", next, "RECY", who("e-1", "Receiver"), "over", 61.5, "fanduel", -112, 25], ["nba", hoops, "PTS", who("e-3", "Guard"), "over", 23.5, "draftkings", -115, 25], ["nba", hoops, "REB", who("e-4", "Center"), "over", 8.5, "betmgm", 105, 20], ["nba", hoops, "TOTAL", null, "under", 230.5, "caesars", -110, 25],
      ["nfl", old, "RECY", who("e-1", "Receiver"), "over", 54.5, "fanduel", -110, 25], ["nfl", old, "RUSHY", who("e-2", "Back"), "over", 49.5, "draftkings", -118, 20], ["nfl", old, "TD", who("e-2", "Back"), "yes", null, "fanatics", 125, 10], ["nfl", old, "SPREAD", null, "home", -3.5, "betrivers", -110, 25], ["nfl", old, "ML", null, "home", null, "draftkings", -205, 30]];
    return rows.map(([lg, game, stat, player, side, line, book, odds, stake], i) => { const b = { id: `example-${i}`, at: at(-31 - i), lg, game, stat, player, side, line, book, odds, stake }, close = game === next ? null : slice(lg === "nfl" ? nfl : nba, b), end = result(b, ends[game.espn]); return { ...b, ...(close && { close }), ...(end?.v && { result: { ...end, by: "site", sure: true } }) }; });
  }

  // ---------- a slip's bets ----------
  // What phone/slip.js found, turned into entries for the form. `skip` names the ones this log can't hold.
  function fromSlip(legs, text) {
    const out = [], skip = [], prices = [...new Set([...String(text).replace(/[−–—]/g, "-").matchAll(/(?:^|\s)([+-]\d{3,5})(?![\d.])/gm)].map(m => Number(m[1])))].filter(oddsOk);
    for (const x of legs) {
      const b = x.bet, stat = !b ? "" : b.m === "ml" ? "ML" : b.m === "spread" ? "SPREAD" : b.m === "total" ? "TOTAL" : b.stat, home = x.team?.abbr === x.game?.home?.abbr, name = x.player?.name || x.team?.name || "A bet";
      if (b && (!(LINES[stat] || STATS[x.lg]?.includes(stat)) || YES[stat] && (b.over === false || b.line !== .5))) { skip.push(name); continue; }
      out.push({ game: `${x.lg}/${x.game.id}`, who: x.player?.id || (stat && LINES[stat] ? stat : ""), stat, side: YES[stat] ? "yes" : b?.m === "ml" || b?.m === "spread" ? home ? "home" : "away" : b?.over === false ? "under" : "over", line: b?.line ?? null, odds: legs.length === 1 && prices.length === 1 ? prices[0] : null, name });
    }
    return { legs: out, skip };
  }

  // ---------- words ----------
  const ET = { timeZone: "America/New_York" }, minus = s => String(s).replace("-", "−"), signed = v => v > 0 ? `+${v}` : v ? minus(v) : "PK";
  const when = t => `${new Date(t).toLocaleString("en-US", { ...ET, weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })} ET`;
  const cash = v => `${v < -.004 ? "−" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: Number.isInteger(Math.round(v * 100) / 100) ? 0 : 2, maximumFractionDigits: 2 })}`, gain = v => (v > .004 ? "+" : "") + cash(v);
  const share = v => { const r = Math.round(Math.abs(v) * 1000) / 10; return `${v > 0 && r ? "+" : v < 0 && r ? "−" : ""}${r.toFixed(1)}%`; };
  const plural = (n, a) => `${n.toLocaleString("en-US")} ${a}${n === 1 ? "" : "s"}`;
  const titleOf = b => b.stat === "SPREAD" ? `${b.game[b.side].abbr} ${signed(b.line)}` : b.stat === "ML" ? `${b.game[b.side].abbr} to win` : b.stat === "TOTAL" ? `${b.side.toUpperCase()} ${b.line} total` : b.side === "yes" ? `${b.player.name}, ${nameOf(b.stat)}` : `${b.player.name} ${b.side.toUpperCase()} ${b.line} ${shortOf(b.stat)}`;
  const TAGS = { better: "Beat the close", worse: "Worse than the close", even: "Even with the close" };
  // The verdict and the sentence under it.
  function closeText(b) {
    const g = grade(b, b.close);
    if (!g) return null;
    const line = v => b.stat === "SPREAD" ? signed(v) : v;
    if (g.kind === "yes") return { tag: g.verdict === "even" ? "Same price as the close" : `${g.verdict === "better" ? "Better" : "Worse"} price than the close`, verdict: g.verdict, text: `Your price implies ${g.mine.toFixed(1)}%, the closing average ${g.close.toFixed(1)}%. Both include the books' cut, so there is no value to work out.` };
    if (g.kind === "points") return { tag: g.points ? `Line moved ${Math.abs(g.points)} ${g.points > 0 ? "your way" : "against you"}` : "Same line as the close", verdict: "moved", text: `It closed at ${line(g.line)}. The price can't be compared at your line, so this one doesn't count either way.` };
    return { tag: g.verdict === "even" ? TAGS.even : `${TAGS[g.verdict]}, ${share(g.value)}`, verdict: g.verdict, text: `${g.moved ? `It closed at ${line(g.line)}. For your ${line(b.line)} the fair closing price would be about` : "Fair closing price"} ${PRICE.show(PRICE.fair(g.chance))} (${(g.chance * 100).toFixed(1)}%).${g.moved ? " That is an estimate." : ""}` };
  }

  // ---------- the page ----------
  // io: { games(), file(lg, path), prices(lg, espn), close(lg, espn) -> file, null when there is none, or throws, slip() -> { text(picture, progress), read(text, games, players) } }
  function mount(root, io) {
    let again = false, bets = [], broken = "", unsaved = false, show = null, note = "", gone = null, checking = false, checked = 0;
    const seen = {}, asks = new Map(), open = new Set();       // seen: what a game's closing file said. asks: why a result needs the reader
    const store = {
      read() { let raw = null; try { raw = localStorage.getItem(KEY); } catch { unsaved = true; } if (!raw) return []; const got = parse(raw); if (got && !got.bad) return got.bets; broken = raw; try { localStorage.setItem(KEY + "-unread", raw); } catch {} return got?.bets || null; },
      save() { try { localStorage.setItem(KEY, write(bets)); unsaved = false; } catch { unsaved = true; } },
    };
    // Another tab may have changed them since, so each change starts from what is saved.
    const change = f => { if (!unsaved) bets = store.read() || bets; bets = f(bets); store.save(); draw(); };
    bets = store.read() || [];
    try { broken = localStorage.getItem(KEY + "-unread") || ""; } catch {}
    root.innerHTML = `<div class="btHead"><h1>Bet log <span class="tag">Preview</span></h1><p>Did your price beat the close? Your bets stay in this browser. Nothing you enter is sent anywhere.</p></div>
<div class="btGrid"><section class="panel btForm" aria-labelledby="btAdd"><h2 id="btAdd">Add a bet</h2><div id="btQueue" role="status"></div>
<form novalidate><label class="field">Game<select name="game"><option value="">Loading games…</option></select></label>
<div class="btTwo"><label class="field">Player or line<select name="who" disabled></select></label><label class="field" data-stat>Market<select name="stat" disabled></select></label></div>
<div class="btTwo"><label class="field">Book<select name="book">${Object.entries(BOOKS).map(([k, t]) => `<option value="${k}">${t}</option>`).join("")}</select></label><div class="field" data-side><span id="btSide">Side</span><div class="seg" role="group" aria-labelledby="btSide"></div></div></div>
<div class="btNums"><label class="field" data-line>Line<span class="btSigned"><button type="button" data-sign="line" aria-label="Change the line's sign">−</button><input name="line" inputmode="decimal" autocomplete="off"></span></label><div class="field"><label for="btOdds">Odds</label><span class="btSigned"><button type="button" data-sign="odds" aria-label="Change the sign of the odds">−</button><input id="btOdds" name="odds" inputmode="numeric" autocomplete="off"></span></div><label class="field">Stake ($)<input name="stake" inputmode="decimal" autocomplete="off"></label></div>
<p class="quiet" id="btFrom"></p><p class="btSay" role="alert"></p><button type="submit" class="primary btGo">Add bet</button></form>
<details class="btFold"><summary>Read a slip screenshot</summary><p class="quiet">The picture is read on this device and isn't uploaded. The reader is about 7 MB the first time. You check each bet before it is added.</p><label class="plain btFile">Pick a screenshot<input type="file" accept="image/*"></label><label class="field">Or paste the slip's text<textarea id="btSlip" rows="4"></textarea></label><button type="button" class="plain" data-do="slip">Find the bets</button><p class="btSay" id="btSlipSay" role="status"></p></details></section>
<div class="btMain"><div id="btNote" role="status"></div><div id="btSum"></div><div id="btList"></div>
<details class="panel btFold"><summary>Save or restore a copy</summary><p class="quiet">This browser holds the only copy. Clearing its data deletes your bets, and Safari can do that by itself after a week without a visit. Keep this text in a note or an email to yourself.</p><div class="btActs"><button type="button" class="plain" data-do="copy">Copy my bets as text</button></div><label class="field">Your bets as text<textarea id="btText" rows="4" spellcheck="false" autocapitalize="off"></textarea></label><button type="button" class="plain" data-do="restore">Add the bets in this text</button><p class="btSay" id="btTextSay" role="status"></p></details></div></div>`;
    const $ = s => root.querySelector(s), form = $("form"), f = form.elements, side = $("[data-side] .seg");
    let games = [], file = null, costs = null, queue = [], turn = 0, touched = false, fromBook = "";

    // ---- the form
    const option = (v, t, on) => `<option value="${esc(v)}"${on ? " selected" : ""}>${esc(t)}</option>`;
    const game = () => games.find(g => g.key === f.game.value), man = () => file?.players.find(p => p.id === f.who.value), stat = () => LINES[f.who.value] ? f.who.value : man() ? f.stat.value : "", sideNow = () => side.querySelector("[aria-pressed=true]")?.dataset.v || "";
    function drawGames() {
      const now = Date.now(), day = g => new Date(g.start).toLocaleString("en-US", { ...ET, weekday: "short", hour: "numeric", minute: "2-digit" }), rows = list => list.map(g => option(g.key, `${g.away.abbr} at ${g.home.abbr}, ${day(g)}`)).join("");
      const next = games.filter(g => g.start > now), old = games.filter(g => g.start <= now && g.start > now - 4 * 864e5).reverse(), group = (t, l) => l.length ? `<optgroup label="${t}">${rows(l)}</optgroup>` : "";
      f.game.innerHTML = games.length ? option("", "Pick a game") + group("NBA", next.filter(g => g.lg === "nba")) + group("NFL", next.filter(g => g.lg === "nfl")) + group("Started, last 4 days", old) : option("", "No simulated games right now");
    }
    function drawWho() {
      const g = game(), team = w => { const l = (file?.players || []).filter(p => p.team === w); return l.length ? `<optgroup label="${esc(g[w].name)}">${l.map(p => option(p.id, p.name)).join("")}</optgroup>` : ""; };
      f.who.disabled = !file; f.who.innerHTML = !g ? "" : !file ? option("", "Loading…") : option("", "Pick one") + `<optgroup label="Game lines">${Object.entries(LINES).map(([k, t]) => option(k, t)).join("")}</optgroup>` + team("away") + team("home");
      drawStat();
    }
    const statsFor = p => { const has = { ...p.stats, ...costs?.players?.[p.id] }; if (p.stats.TD) has.FIRST_TD = 1; if (p.stats.PTS) has.DOUBLE_DOUBLE = has.FIRST_BASKET = 1; return STATS[game().lg].filter(k => has[k]); };
    function drawStat(want) {
      const p = man(), list = p ? statsFor(p) : [], usual = ["PTS", "PASSY", "RUSHY", "RECY"].filter(k => list.includes(k)).sort((a, b) => (p.stats[b]?.mean || 0) - (p.stats[a]?.mean || 0))[0];
      $("[data-stat]").hidden = !p; f.stat.disabled = !p; f.stat.innerHTML = list.map(k => option(k, shortOf(k), k === (want || usual))).join("");
      drawSide();
    }
    function drawSide(want) {
      const s = stat(), g = game(), list = s ? sidesOf(s) : ["over", "under"], on = list.includes(want) ? want : list.includes(sideNow()) ? sideNow() : list[0];
      side.innerHTML = (s === "SPREAD" || s === "ML" ? ["away", "home"] : list).map(k => `<button type="button" data-v="${k}" aria-pressed="${k === on}"${s ? "" : " disabled"}>${{ over: "Over", under: "Under", yes: "Yes" }[k] || esc(g[k].abbr)}</button>`).join("");
      $("[data-line]").hidden = !!s && !lined(s); $('[data-sign="line"]').hidden = s !== "SPREAD";
      fill();
    }
    const put = (name, v) => { const b = $(`[data-sign="${name}"]`), signed = !b.hidden; f[name].value = v == null ? "" : signed ? Math.abs(v) : v; if (v != null && signed) b.textContent = v < 0 ? "−" : "+"; };
    const take = name => { const raw = f[name].value.trim().replace(/[−–]/g, "-").replace(/[$\s]/g, "").replace(",", "."), b = root.querySelector(`[data-sign="${name}"]`); if (!raw || !/^[+-]?(\d+\.?\d*|\.\d+)$/.test(raw)) return NaN; const v = Number(raw); return !b || b.hidden || /^[+-]/.test(raw) ? v : b.textContent === "−" ? 0 - v : v; };
    // The chosen book's price now goes in, unless something was typed. Older than three hours it isn't called current, as elsewhere on the site.
    function fill() {
      fromBook = "";
      if (!touched) {
        const s = stat(), k = sideNow(), rows = !s || !costs ? null : LINES[s] ? costs.game?.[s] : costs.players?.[f.who.value]?.[s], row = rows?.find(r => r[0] === f.book.value), price = row?.[k === "under" || k === "away" ? 3 : 2];
        put("line", row && known(row[1]) && lined(s) ? s === "SPREAD" && k === "away" ? 0 - row[1] : row[1] : null); put("odds", oddsOk(price) ? price : null);
        if (row && oddsOk(price)) fromBook = `Price at ${BOOKS[f.book.value]} as of ${new Date(costs.at).toLocaleTimeString("en-US", { ...ET, hour: "numeric", minute: "2-digit" })} ET. Change it to what you got.`;
        else if (s && costs) fromBook = `${BOOKS[f.book.value]} has no current price for this here, so enter yours.`;
      }
      const g = game();
      $("#btFrom").textContent = g && g.start <= Date.now() ? "This game has started. Only add a bet made before it did: a live price can't be compared with the close." : fromBook;
    }
    async function pickGame() {
      const mine = ++turn, g = game(); file = costs = null; touched = false; drawWho();
      if (!g) return;
      const [d, p] = await Promise.all([io.file(g.lg, g.file).catch(() => null), g.start > Date.now() ? io.prices(g.lg, g.espn).catch(() => null) : null]);
      if (mine !== turn) return;
      file = d || { players: [] }; costs = p?.v === 1 && Date.now() - Date.parse(p.at) < 3 * 36e5 ? p : null;
      drawWho(); if (!d) say("This game's players didn't load. You can still add a game line.");
    }
    const say = (t, el) => { $(".btForm form .btSay").textContent = t; if (t) $("#btFrom").textContent = ""; el?.focus(); };
    function add() {
      const g = game(), s = stat(), p = man();
      if (!g) return say("Pick a game.", f.game);
      if (!s) return say("Pick a player or a game line.", f.who);
      const line = lined(s) ? take("line") : null, odds = take("odds"), stake = take("stake");
      if (line !== null && !lineOk(s, line)) return say(s === "SPREAD" ? "Enter the spread, such as −3.5." : "Enter the line, such as 24.5.", f.line);
      if (!oddsOk(odds)) return say("Enter American odds, such as −110 or +150.", f.odds);
      if (!stakeOk(stake)) return say("Enter your stake in dollars.", f.stake);
      const bet = clean({ id: crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`, at: new Date().toISOString(), lg: g.lg, game: { espn: g.espn, kickoff: g.kickoff, away: g.away, home: g.home }, stat: s, player: p ? { id: p.id, name: p.name, team: g[p.team].abbr } : null, side: sideNow(), line, book: f.book.value, odds, stake: Math.round(stake * 100) / 100 });
      if (!bet) return say("That bet couldn't be read. Check each field.");
      say(""); show = null; note = `Added ${titleOf(bet)}.`; gone = null; change(all => [...all, bet]);
      try { localStorage.setItem(KEY + "-book", bet.book); } catch {}
      touched = false; if (queue.length) { queue.shift(); nextLeg(); } else { f.who.value = ""; drawStat(); }
      $("#btFrom").textContent = note; note = "";
      check();
    }

    // ---- a slip
    async function nextLeg() {
      const x = queue[0], box = $("#btQueue");
      box.innerHTML = x ? `<p><span>From your slip${queue.length > 1 ? `, ${queue.length} to go` : ""}: <b>${esc(x.name)}</b>. Check it, then add it.</span> <button type="button" class="textBtn" data-do="skip">Skip</button></p>` : "";
      if (!x) { f.who.value = ""; drawStat(); return; }
      f.game.value = x.game; await pickGame(); if (queue[0] !== x) return;
      f.who.value = x.who; drawStat(x.stat); drawSide(x.side); touched = true;
      put("line", x.line); put("odds", x.odds); fill();
      $("#btAdd").scrollIntoView({ block: "start" });
    }
    async function readSlip(text, tell) {
      const reader = await io.slip(), next = games.filter(g => g.start > Date.now()), as = g => ({ id: g.espn, lg: g.lg, start: g.start, ...Object.fromEntries(["away", "home"].map(w => [w, { id: g[w].abbr, abbr: g[w].abbr, name: g[w].name.split(" ").pop(), full: g[w].name }])) });
      tell("Finding the players and teams…");
      const all = next.map(as), named = reader.named(text, all), men = async list => (await Promise.all(list.map(async g => { const d = await io.file(g.lg, games.find(x => x.key === `${g.lg}/${g.id}`).file).catch(() => null); return (d?.players || []).map(p => ({ id: p.id, name: p.name, lg: g.lg, team: g[p.team], game: g })); }))).flat();
      let got = named.length ? reader.read(text, all, await men(named)) : null;
      if (!got?.legs.length) got = reader.read(text, all, await men(all));
      const { legs, skip } = fromSlip(got.legs, text);
      queue = legs;
      tell(`${legs.length ? `Found ${plural(legs.length, "bet")}.${legs.length > 1 ? " If this was one parlay, don't add its legs: the log counts each as a bet of its own." : ""}` : "No bets on upcoming NFL or NBA games were found. Try pasting the text, or enter them by hand."}${skip.length ? ` This log can't hold: ${skip.join(", ")}.` : ""}${got.unread.length ? ` Couldn't read: ${got.unread.slice(0, 4).join("; ")}.` : ""}`);
      if (legs.length) await nextLeg();
    }

    // ---- the list
    const shown = () => show || bets;
    function sumHtml() {
      const s = summary(shown());
      if (!s.bets) return `<section class="panel btEmpty"><h2>No bets yet</h2><p>Add one, or see how the page looks with made-up bets.</p><button type="button" class="plain" data-do="examples">Try with examples</button></section>`;
      const tile = (t, v, d, c = "") => `<div><small>${t}</small><strong class="${c}">${v}</strong><span>${d}</span></div>`;
      const plus = s.money > .004 ? "hit" : s.money < -.004 ? "miss" : "", ends = [`${s.won} won`, `${s.lost} lost`, s.push && `${s.push} push`, s.void && `${s.void} refunded`].filter(Boolean).join(", ");
      return `<section class="panel btSum" aria-label="Summary"><div class="btTiles">${tile("Your price against the close", s.value == null ? "—" : share(s.value), s.priced ? `average of ${plural(s.priced, "bet")}` : "after a game starts")}${tile("Beat the close", s.compared ? `${s.better} of ${s.compared}` : "—", s.compared ? `${s.worse} worse${s.even ? `, ${s.even} even` : ""}` : "nothing to compare yet")}${tile("Money", s.won + s.lost + s.push + s.void ? gain(s.money) : "—", s.staked ? `on ${cash(s.staked)} staked` : "nothing settled yet", plus)}${tile("Bets", s.bets, `${ends}, ${s.open} open`)}</div>
<p class="btWarn"><b>A few bets mean little.</b> Money is mostly luck for hundreds of bets. The price against the close settles sooner, but still takes dozens.</p>
<details class="btFold"><summary>What the close is</summary><p class="quiet">The average of several books just before the start, with their cut taken out. 0% means your price was exactly fair by that average. Because every book adds a cut, a bet at the closing price itself lands a few percent below 0. Beating the close is a good sign, not proof that a bet was good. A bet at a line the books didn't list at the close shows only how far the line moved. Touchdown and other yes-only bets count as better or worse but not in the average, because their close still has the cut in it.</p></details></section>`;
    }
    function row(b) {
      const now = Date.now(), started = Date.parse(b.game.kickoff) <= now, c = closeText(b), ask = !b.result && asks.get(b.id), r = b.result, p = profit(b);
      const close = c ? `<p class="btClose"><b class="btTag ${c.verdict}">${esc(c.tag)}</b> <span>${esc(c.text)}</span></p>` : started ? `<p class="btClose quiet">${show || seen[key(b)] === "none" ? "No closing price" : seen[key(b)] === "error" ? `Couldn't load the closing price. <button type="button" class="textBtn" data-do="check">Try again</button>` : "Checking the closing price…"}</p>` : `<p class="btClose quiet">Compared with the close after the start.</p>`;
      const end = r ? `<b class="btEnd ${r.v}">${ENDS[r.v]}</b><span>${gain(p)}</span>` : `<span class="quiet">${ask ? "Needs you" : started ? "No result yet" : "Open"}</span>`;
      const marks = show ? "" : `<div class="btMarks" role="group" aria-label="Result">${[["", "Automatic"], ...Object.entries(ENDS)].map(([k, t]) => `<button type="button" data-mark="${k}" aria-pressed="${k ? r?.by === "you" && r.v === k : r?.by !== "you"}">${t}</button>`).join("")}</div><button type="button" class="textBtn" data-do="drop">Delete this bet</button>`;
      const facts = [r?.got && `Final: ${esc(r.got)}.`, r?.by === "you" && "You marked this result.", ask && esc(ask), b.close?.early != null && `Close read ${plural(b.close.early, "minute")} before the start${known(b.close.prop?.[3] ?? b.close.yes?.[1]) ? `, from ${b.close.prop?.[3] ?? b.close.yes?.[1]} books` : ""}.`, `Added ${when(b.at)}.`].filter(Boolean).join(" ");
      return `<li data-id="${esc(b.id)}"><div class="btTop"><div><h3>${esc(titleOf(b))}</h3><p>${PRICE.show(b.odds)} at ${esc(BOOKS[b.book])}, ${cash(b.stake)}</p><p class="quiet">${esc(b.game.away.abbr)} at ${esc(b.game.home.abbr)}, ${when(b.game.kickoff)}</p></div><div class="btRight">${end}</div></div>${close}<details class="btFold"${open.has(b.id) || ask ? " open" : ""}><summary>${show ? "Details" : "Details and result"}</summary><p class="quiet">${facts}</p>${marks}</details></li>`;
    }
    const key = b => `${b.lg}/${b.game.espn}`;
    function draw() {
      const list = [...shown()].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)), openOnes = list.filter(b => !b.result), done = list.filter(b => b.result), part = (t, l) => l.length ? `<section class="btBets"><h2>${t} <small>${l.length}</small></h2><ul>${l.map(row).join("")}</ul></section>` : "";
      const focus = root.contains(document.activeElement) && document.activeElement.closest("#btList li")?.dataset.id, mark = document.activeElement?.dataset?.mark;
      $("#btSum").innerHTML = sumHtml(); $("#btList").innerHTML = part("Open", openOnes) + part("Settled", done) + (!show && bets.length ? `<button type="button" class="textBtn btTry" data-do="examples">Try with examples</button>` : "");
      const warn = [unsaved && "This browser isn't letting the page save. Your bets will be gone when you leave: copy them as text below.", broken && `Some saved bets couldn't be read. Their text was kept. <button type="button" class="textBtn" data-do="unread">Show the text</button>`].filter(Boolean);
      $("#btNote").innerHTML = `${show ? `<p class="btExample"><b>These are made-up examples.</b> They aren't saved${bets.length ? ", and your own bets are untouched" : ""}. <button type="button" class="plain" data-do="examples">Remove examples</button></p>` : ""}${warn.map(t => `<p class="flag">${t}</p>`).join("")}${note ? `<p class="btDid">${esc(note)} ${gone ? `<button type="button" class="textBtn" data-do="undo">Undo</button>` : ""}</p>` : ""}`;
      if (focus) root.querySelector(`li[data-id="${CSS.escape(focus)}"] ${mark != null ? `[data-mark="${mark}"]` : "summary"}`)?.focus({ preventScroll: true });
    }

    // ---- closing prices and results
    const memo = new Map(), once = (k, f) => { if (!memo.has(k)) memo.set(k, f().catch(e => { memo.delete(k); throw e; })); return memo.get(k); };
    async function check() {
      if (checking) { again = true; return; } checking = true; again = false; checked = Date.now();
      try {
        const now = Date.now(), closes = {}, ends = {}, started = bets.filter(b => Date.parse(b.game.kickoff) <= now), need = new Set(started.filter(b => !b.close).map(key));
        await Promise.all([...need].map(async k => { const [lg, id] = k.split("/"); try { const c = await io.close(lg, id); closes[k] = c && !(Date.parse(c.kickoff) > now) ? c : null; seen[k] = "none"; } catch { seen[k] = "error"; } }));
        // An NFL result can still change until the official stats are in.
        await Promise.all(["nfl", "nba"].map(async lg => {
          const mine = started.filter(b => b.lg === lg && b.result?.by !== "you" && !b.result?.sure); if (!mine.length) return;
          try { const index = await io.file(lg, "reports/index.json"); for (const id of new Set(mine.map(b => b.game.espn))) { const g = index.games?.find(g => String(g.espn) === id); if (g && !index.sample) ends[`${lg}/${id}`] = await once(`${lg}/${g.file}/${g.source}`, () => io.file(lg, g.file)); } } catch { /* asked again on the next look */ }
        }));
        asks.clear();
        change(all => all.map(b => {
          const close = !b.close && closes[key(b)] ? slice(closes[key(b)], b) : null, rep = b.result?.by === "you" ? null : ends[key(b)], end = rep ? result(b, rep) : null;
          if (end?.ask) asks.set(b.id, end.ask);
          const settled = end?.v ? { result: { v: end.v, by: "site", got: end.got, ...((rep.source === "official" || b.lg === "nba" || now - Date.parse(b.game.kickoff) > 4 * 864e5) && { sure: true }) } } : {};
          return { ...b, ...(close && { close }), ...settled };
        }));
      } finally { checking = false; } if (again) check();
    }

    // ---- what the reader does
    form.addEventListener("submit", e => { e.preventDefault(); add(); });
    form.addEventListener("change", e => {
      const n = e.target.name; say("");
      if (n === "game") pickGame(); else if (n === "who") { if (!queue.length) touched = false; drawStat(); } else if (n === "stat") { if (!queue.length) touched = false; drawSide(); } else if (n === "book") fill();
    });
    form.addEventListener("input", e => { if (["line", "odds"].includes(e.target.name)) { touched = true; const m = e.target.value.match(/^\s*([+−-])/), b = $(`[data-sign="${e.target.name}"]`); if (m && !b.hidden) { b.textContent = m[1] === "+" ? "+" : "−"; e.target.value = e.target.value.replace(/^\s*[+−-]/, ""); } } });
    const DO = {
      examples() { show = show ? null : examples(); note = ""; gone = null; draw(); $("#btNote").scrollIntoView({ block: "nearest" }); },
      check, skip() { queue.shift(); touched = false; nextLeg(); },
      drop(li) { const id = li.dataset.id; gone = bets.find(b => b.id === id); note = `Deleted ${titleOf(gone)}.`; change(all => all.filter(b => b.id !== id)); $("#btNote button")?.focus(); },
      undo() { const b = gone; gone = null; note = ""; change(all => all.some(x => x.id === b.id) ? all : [...all, b]); },
      unread() { const box = $("#btText"); box.closest("details").open = true; box.value = broken; box.focus(); $("#btTextSay").textContent = "This is the text that couldn't be read. Copy it somewhere safe. This notice won't show again."; broken = ""; try { localStorage.removeItem(KEY + "-unread"); } catch {} draw(); },
      async copy() { const box = $("#btText"), out = $("#btTextSay"); box.value = write(bets); if (!bets.length) { box.value = ""; out.textContent = "There are no bets to copy yet."; return; } try { await navigator.clipboard.writeText(box.value); out.textContent = `Copied ${plural(bets.length, "bet")}. Paste them somewhere safe.`; } catch { box.focus(); box.select(); out.textContent = "Copying isn't allowed here. The text is selected, so copy it yourself."; } },
      restore() { const got = parse($("#btText").value.trim()), out = $("#btTextSay"); if (!got) { out.textContent = "That isn't text copied from this page."; return; } const had = bets.length; show = null; note = ""; change(all => merge(all, got.bets)); out.textContent = `Added ${plural(bets.length - had, "bet")}.${got.bets.length - (bets.length - had) ? ` ${got.bets.length - (bets.length - had)} were here already.` : ""}${got.bad ? ` ${got.bad} couldn't be read.` : ""}`; check(); },
      async slip() { const t = $("#btSlip").value; if (t.trim()) await slipping(tell => readSlip(t, tell)); },
    };
    const slipping = async job => { const out = $("#btSlipSay"), tell = t => { out.textContent = t; }; try { await job(tell); } catch (e) { tell(e?.message || "That didn't work. Try again."); } };
    root.addEventListener("click", e => {
      const b = e.target.closest("button"); if (!b) return;
      const li = b.closest("li[data-id]");
      if (b.dataset.do) DO[b.dataset.do](li);
      else if (b.dataset.sign) { b.textContent = b.textContent === "−" ? "+" : "−"; touched = true; }
      else if (b.parentElement === side) drawSide(b.dataset.v), side.querySelector(`[data-v="${b.dataset.v}"]`)?.focus();
      else if (b.dataset.mark != null && li) { const v = b.dataset.mark; note = ""; change(all => all.map(x => { if (x.id !== li.dataset.id) return x; const { result: _, ...rest } = x; return v ? { ...rest, result: { v, by: "you" } } : rest; })); if (!v) check(); }
    });
    root.addEventListener("toggle", e => { const li = e.target.closest?.("li[data-id]"); if (li) open[e.target.open ? "add" : "delete"](li.dataset.id); }, true);
    $("input[type=file]").addEventListener("change", e => { const pic = e.target.files[0]; e.target.value = ""; if (pic) slipping(async tell => { tell("Reading the picture…"); const reader = await io.slip(), t = await reader.text(pic, p => tell(`Reading the picture, ${Math.round(p * 100)}%`)); $("#btSlip").value = t.trim(); await readSlip(t, tell); }); });
    addEventListener("storage", e => { if (e.key === KEY) { bets = store.read() || bets; draw(); } });
    document.addEventListener("visibilitychange", () => { if (!document.hidden && root.offsetParent && Date.now() - checked > 12e4) check(); });

    try { const b = localStorage.getItem(KEY + "-book"); if (BOOKS[b]) f.book.value = b; } catch {}
    drawSide(); $("[data-stat]").hidden = true; draw(); check();
    io.games().then(l => { games = l; drawGames(); });
    return { look() { games.length && !f.game.value && drawGames(); if (Date.now() - checked > 12e4) check(); } };
  }
  return { KEY, STATS, YES, LINES, BOOKS, decimal, split, slice, grade, result, profit, summary, clean, parse, write, merge, examples, fromSlip, titleOf, closeText, mount };
})();

// Joins the page to the site. template.html loads this file and calls openBets when the address is #bets.
const betsIo = {
  file: (lg, path) => fetch(`data/sim${lg === "nba" ? "-nba" : ""}/${path}`, { cache: "no-cache", signal: AbortSignal.timeout(15000) }).then(r => { if (!r.ok) throw Error("Check your connection."); return r.json(); }),
  async games() {
    const lists = await Promise.all(["nfl", "nba"].map(lg => betsIo.file(lg, "index.json").then(ix => ix.sample ? [] : ix.games.map(g => ({ key: `${lg}/${g.espn}`, lg, espn: String(g.espn), kickoff: g.kickoff, start: Date.parse(g.kickoff), away: g.away, home: g.home, file: g.file })), () => [])));
    return lists.flat().sort((a, b) => a.start - b.start);
  },
  prices: (lg, espn) => simPrices(lg, espn),
  // Null only when GitHub says there is no such file. Anything else that goes wrong throws, so that it is never told as "no closing price".
  close: (lg, espn) => fetch(`https://raw.githubusercontent.com/supremedean/PBP-data/prices/close/${lg}/${espn}.json?t=${Math.floor(Date.now() / 6e4)}`, { signal: AbortSignal.timeout(10000) }).then(r => { if (r.status === 404) return null; if (!r.ok) throw Error(r.status); return r.json(); }),
  // The reader of the phone alerts page. The picture never leaves the browser, and this page looks the names up in the site's own files.
  async slip() { const [own, slip] = await Promise.all([import("./phone/own.js"), import("./phone/slip.js")]); return { text: (pic, progress) => own.readPicture(pic, progress, { workerBlobURL: false }), named: slip.gamesNamed, read: slip.readSlip }; },
};
if (typeof module !== "undefined") module.exports = BetsPage;
