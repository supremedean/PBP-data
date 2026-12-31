// Reads a bet slip pasted as text, one leg per line, into legs the tools understand. Pure: no page code, runs in node.
// It only matches players, teams and markets that are in tonight's data, and says plainly what it could not read.
var BDParse = (() => {
  const plain = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[’']/g, "").replace(/\.(?!\d)/g, "").replace(/[^a-z0-9+\-./ ]/g, " ").replace(/\s+/g, " ").trim();
  // Market words, most specific first. Each: [pattern, code].
  const WORDS = [
    [/\b(pts|points) ?\+ ?(reb|rebs|rebounds) ?\+ ?(ast|asts|assists)\b|\bpra\b|\bpts rebs asts\b/, "PRA"], [/\b(pts|points) ?\+ ?(reb|rebs|rebounds)\b|\bp\+r\b/, "P+R"], [/\b(pts|points) ?\+ ?(ast|asts|assists)\b|\bp\+a\b/, "P+A"], [/\b(reb|rebs|rebounds) ?\+ ?(ast|asts|assists)\b|\br\+a\b/, "R+A"],
    [/\bdouble[ -]double\b/, "DOUBLE_DOUBLE"], [/\bfirst (basket|field goal|fg)\b/, "FIRST_BASKET"], [/\b(first|1st) (td|touchdown)( scorer)?\b/, "FIRST_TD"],
    [/\b(anytime|any time) (td|touchdown)( scorer)?\b|\bto score( a (td|touchdown))?\b|\b(td|touchdown) scorer\b|\banytime\b/, "TD"],
    [/\bpass(ing)? (yds|yards)\b/, "PASSY"], [/\bpass(ing)? (tds?|touchdowns?)\b|\btouchdown passes\b|\btd passes\b/, "PASSTD"], [/\bcompletions\b|\bpass(es)? completed\b/, "CMP"], [/\bpass(ing)? (att|atts|attempts)\b/, "ATT"], [/\b(interceptions?|ints?)( thrown)?\b/, "INT"],
    [/\blong(est)? rush\b/, "LONGRUSH"], [/\brush(ing)? (yds|yards)\b/, "RUSHY"], [/\brush(ing)? (att|atts|attempts)\b|\bcarries\b/, "RUSH"],
    [/\blong(est)? (rec|reception)\b/, "LONGREC"], [/\b(rec|receiving) (yds|yards)\b/, "RECY"], [/\b(receptions|catches|recs?)\b/, "REC"],
    [/\b(fg|fgs|field goals?) made\b|\bmade (fg|fgs|field goals?)\b/, "FGM"], [/\bkicking (pts|points)\b/, "KPTS"],
    [/\b(threes|3s|3pm|3 ?pt(s|ers)?( made)?|3-pointers?( made)?|three pointers?( made)?|made threes)\b/, "3PM"], [/\b(points|pts)\b/, "PTS"], [/\b(rebounds|rebs?|boards)\b/, "REB"], [/\b(assists|asts?)\b/, "AST"], [/\b(steals|stls?)\b/, "STL"], [/\b(blocks|blks?)\b/, "BLK"],
  ];
  const SKIP = /^(parlay|sgp|same game|odds|total odds|to win|wager|stake|payout|risk|bet slip|betslip|\d+ ?(leg|pick)s?)\b/;
  function index(games) {
    const players = [], teams = [], lastSeen = new Map();
    for (const g of games) {
      for (const side of ["home", "away"]) { const t = g[side], nm = plain(t.name), words = nm.split(" "); teams.push({ g, side, keys: [...new Set([nm, words[words.length - 1], words.slice(0, -1).join(" "), plain(t.abbr)])].filter(k => k.length > 1) }); }
      for (const p of g.players) { const nm = plain(p.name), parts = nm.split(" "), noSuffix = parts.filter(w => !/^(jr|sr|ii|iii|iv)$/.test(w)), last = noSuffix[noSuffix.length - 1]; const e = { g, p, nm, short: noSuffix.join(" "), last, initial: noSuffix[0][0] + " " + last }; players.push(e); lastSeen.set(last, (lastSeen.get(last) || 0) + 1); }
    }
    return { players, teams, lastSeen };
  }
  const has = (line, key) => new RegExp("(^| )" + key.replace(/[+.]/g, "\\$&") + "( |$)").test(line);
  // text -> { legs: [{mid, side, line, typed}], parlay: American price or null, misses: [{text, why}] }
  function read(text, BD) {
    const games = BD.data().games, ix = index(games), legs = [], misses = [], waiting = []; let parlay = null;
    for (const rawLine of String(text || "").split(/\n|;|\u2022/)) {
      const raw = rawLine.trim(); if (!raw) continue;
      let line = plain(raw.replace(/[−–—]/g, "-").replace(/½/g, ".5"));
      if (!line) continue;
      // A price: the last signed whole number of three or more digits, or (for a parlay line) any.
      let typed = null; const pm = [...line.matchAll(/(^| |\()([+-]\d{3,6})(?![\d.])/g)].pop();
      if (pm) { typed = BD.readPrice(pm[2]); line = (line.slice(0, pm.index) + " " + line.slice(pm.index + pm[0].length)).replace(/\s+/g, " ").trim(); }
      if (SKIP.test(line) || !line) { if (typed != null && /parlay|sgp|odds|same game/.test(line + " " + plain(raw))) parlay = typed; continue; }
      // Who: a full name, then "j burrow", then a last name only one player tonight has.
      let who = ix.players.filter(e => has(line, e.nm) || has(line, e.short)).sort((a, b) => b.nm.length - a.nm.length)[0] || ix.players.find(e => has(line, e.initial)) || ix.players.find(e => ix.lastSeen.get(e.last) === 1 && e.last.length > 3 && has(line, e.last));
      let rest = line; if (who) for (const k of [who.nm, who.short, who.initial, who.last]) if (has(rest, k)) { rest = rest.replace(k, " "); break; }
      let code = null; for (const [re, c] of WORDS) if (re.test(rest)) { code = c; rest = rest.replace(re, " "); break; }
      const under = /\b(under|u)\b|(^| )u(?=\d)/.test(rest), over = /\b(over|o)\b|(^| )o(?=\d)/.test(rest), plus = rest.match(/(\d+(?:\.\d+)?)\+/), signed = rest.match(/(^| )([+-]\d+(?:\.\d+)?)( |$)/), num = rest.match(/(\d+(?:\.\d+)?)/);
      if (who) {
        const p = who.p, g = who.g, ms = BD.markets(g).filter(m => m.pid === p.id);
        if (!code) { misses.push({ text: raw, why: `Found ${p.name}, but not which market. Add words like "points" or "receiving yards".` }); continue; }
        const m = ms.find(x => x.code === code); if (!m) { misses.push({ text: raw, why: `${p.name} has no ${BD.NAMES[code] || code} market in tonight's numbers.` }); continue; }
        if (m.noLine) { legs.push({ mid: m.id, side: 0, line: null, typed }); continue; }
        let L = plus ? Math.ceil(+plus[1]) - .5 : num ? +num[1] : code === "TD" ? .5 : null;
        if (L == null) { L = BD.mainLine(m.rows); if (L == null) { misses.push({ text: raw, why: `No line given for ${p.name} ${m.name}.` }); continue; } }
        legs.push({ mid: m.id, side: under && !plus ? 1 : 0, line: L, typed });
        continue;
      }
      // No player: a team (spread or moneyline) or a game total.
      const found = ix.teams.filter(t => t.keys.some(k => has(line, k)));
      const gamesNamed = [...new Set(found.map(t => t.g))];
      if ((over || under) && num && !signed && (gamesNamed.length || !/[a-z]{3,}/.test(line.replace(/\b(over|under|total|points|pts|game|the)\b/g, "")))) { waiting.push({ raw, kind: "TOTAL", side: under ? 1 : 0, line: +num[1], typed, g: gamesNamed.length === 1 ? gamesNamed[0] : null }); continue; }
      if (found.length) {
        // Two teams named ("Ravens at Bengals -10.5"): the bet is on the one written nearest the number, else the first.
        const t = found.length === 1 ? found[0] : found.map(t => ({ t, at: Math.min(...t.keys.filter(k => has(line, k)).map(k => line.indexOf(k))) })).sort((a, b) => a.at - b.at)[signed && !/\b(ml|moneyline|to win)\b/.test(line) ? found.length - 1 : 0].t;
        const ms = BD.markets(t.g), sideNo = t.side === "home" ? 0 : 1;
        if (signed && !/\b(ml|moneyline|to win)\b/.test(line) && Math.abs(+signed[2]) <= 40) { const m = ms.find(x => x.code === "SPREAD"); legs.push({ mid: m.id, side: sideNo, line: sideNo ? -+signed[2] : +signed[2], typed }); }
        else { const m = ms.find(x => x.code === "ML"); legs.push({ mid: m.id, side: sideNo, line: null, typed }); }
        continue;
      }
      misses.push({ text: raw, why: "No player or team from tonight's games found in this line." });
    }
    // Totals written without teams belong to the game the other legs are in, when that is one game.
    const inGames = [...new Set(legs.map(l => l.mid.split("~")[0]))];
    for (const w of waiting) { const g = w.g || (inGames.length === 1 ? BD.game(inGames[0]) : null); if (!g) { misses.push({ text: w.raw, why: "Which game is this total for? Add the teams, like \"BAL CIN over 51.5\"." }); continue; } legs.push({ mid: g.id + "~TOTAL", side: w.side, line: w.line, typed: w.typed }); }
    return { legs, parlay, misses };
  }
  return { read, plain };
})();
if (typeof module !== "undefined") module.exports = BDParse;
