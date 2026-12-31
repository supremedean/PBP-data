// Provider-free news rules: sort headlines, remove repeats, rank them and compare player states.
// Runs in Node (import for the side effect) and in the browser as globalThis.NewsModel.
(function (root) {
  const HOUR = 36e5, DAY = 864e5, MAX_ITEMS = 150, FULL = 25, KEEP = 14 * DAY;
  const MOST = { injury: 80, roster: 60 };   // so one busy kind doesn't push the others out
  const DOWN = new Set(["out", "doubtful", "reserve"]);

  // Pieces about betting, fantasy and watching are not news about a team or player.
  const SKIP = /\b(betting(?! (firms?|scandals?|sponsor))|best bets?|bets?\b|DFS|DraftKings|FanDuel|fantasy|parlay|rankings|picks(?! up)|predictions|prop plays?|player props|(game|full|nfl|nba|nhl) highlights|highlights(?=:|$)|how to watch|where to watch|when and where|watch live|tickets|cheat sheet|mock draft)\b|\bodds (for|to|on)\b|\b(betting|title|championship) odds\b/i;
  const INJURY = /\b(injur\w*|surgery|rules? out|ruled out|out (with|for the season|indefinitely|at least)|sidelined|concussion|hamstring|ankle|knee|groin|quad|achilles|fracture\w*|broken|torn|ACL|MCL|illness|rehab|day-to-day|questionable|doubtful|on-court workouts|(targeting|eyeing) \w+ return)\b|\bout for\b.*\b(weeks?|months?)\b/i;
  const ROSTER = /\b(sign(s|ed|ing)?\b(?! of)|re-signs?|re-signed|trade[ds]?(?! rumou?r)\b|acquir\w*|waive[ds]?|releases?|released by|after release|claims? off|hires?|hired|hiring|to hire|fired|to promote|promotes?|promoted|extension|new (\w+ )?(deal|contract)|reach(es)? deal|agrees? to|transfer (portal|rumou?rs?|move)|transfer\b|transfers?\b|portal|enter (the )?(\d{4} )?(nfl |nba )?draft|declares? for|returning (to|for|TE|QB|WR|RB)|announces? returns?|elevates?|recalls?|loan|retire[sd]?|retires from|retirement|appoints?|steps? down|resigns?|head coach|coach job|as manager|free agen\w*|exploring split|contract|January move|(move|eye) for|should sign|could sign|to sign)\b/i;
  const LINEUP = /\b(lineup|will start|to start|starting (lineup|five|XI|job)|bench(ed|ing)?|rotation|rotate|dropped|load management|depth chart|early sub|banned|suspended|suspension|ready to face|will play|to return (from|vs|against)|misses? .{0,40}\b(clash|game|match)|absence|inactives?)\b/i;
  const RUMOR = /\b(rumou?rs?|reportedly|linked (with|to)|consider(s|ing)?|expected to (sign|join|leave|trade)|eye(s|ing)?|make move for|interested in|mulling|weighing|could (sign|trade|leave|join|exit|replace)|candidate|exploring|should sign|wants?\b|set for .{0,30}\b(move|transfer)|in talks|negotiations|if .{0,30}\bexit)\b/i;
  const COACH = /\b(coach(es|ing)?|manager|coordinator)\b/i, COACH_MOVE = /\b(hires?|hired|hiring|to hire|fire[sd]?|firing|promot\w+|resign\w*|steps? down|sack(ed|s)|appoint\w*|candidate|new deal|permanent|extension|remain)\b|\bas (head )?(coach|manager)\b/i;

  function classify(headline, type) {
    const text = String(headline || ""), tags = [];
    if (type === "Media" || type === "Recap" || !text || SKIP.test(text)) return { kind: "news", tags, confidence: "reported", skip: true };
    const coaching = COACH.test(text) && COACH_MOVE.test(text);
    if (coaching) tags.push("coaching");
    // Hiring an athletic director is not a roster or coaching move.
    const office = /athletic director|\bAD\b/.test(text) && !coaching;
    const kind = type === "Preview" ? "news" : INJURY.test(text) ? "injury" : coaching || ROSTER.test(text) && !office ? "roster" : LINEUP.test(text) ? "lineup" : "news";
    const rumor = RUMOR.test(text) && (kind === "roster" || /transfer|rumou?r/i.test(text));
    return { kind, tags, confidence: rumor ? "rumor" : "reported", skip: false };
  }

  // Our four levels for a source's status word. An unknown word is read as questionable, never as active.
  function level(status) {
    const s = String(status || "").toLowerCase();
    if (/^(active|probable)$/.test(s)) return "active";
    if (/reserve|physically unable|\bpup\b|non-football|\bir\b/.test(s)) return "reserve";
    if (s.includes("doubtful")) return "doubtful";
    if (/\bout\b|suspen|inactive/.test(s)) return "out";
    return "questionable";
  }

  // Merging compares every pair of items, so each title's words and each time are worked out once. Cleared when large,
  // because the collector runs for a long time.
  const memo = make => { const seen = new Map(); return key => { let v = seen.get(key); if (v === undefined) { if (seen.size > 5000) seen.clear(); seen.set(key, v = make(key)); } return v; }; };
  const ms = memo(Date.parse);
  const words = memo(t => new Set(String(t).toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9 ]+/g, " ").split(" ").filter(Boolean)));
  function near(a, b) {
    if (a.change && b.change && a.change !== b.change) return false;
    if (Math.abs(ms(a.at) - ms(b.at)) > DAY) return false;
    const ids = x => [...(x.teams || []), ...(x.players || []).map(p => p.id)];
    const A = ids(a), B = ids(b);
    if ((A.length || B.length) && !A.some(x => B.includes(x))) return false;
    const x = words(a.title), y = words(b.title);
    let both = 0;
    for (const w of x) if (y.has(w)) both++;
    // A roster line that only adds detail to another is the same move.
    if (a.kind === "roster" && b.kind === "roster" && a.dayOnly && b.dayOnly && both === Math.min(x.size, y.size) && both >= 4) return true;
    return both / (x.size + y.size - both) >= .85;
  }

  function mergeItems(old, fresh, now) {
    const byId = new Map((old || []).map(i => [i.id, i]));
    for (const i of fresh || []) { const was = byId.get(i.id); byId.set(i.id, was ? { ...i, seen: was.seen, change: i.change || was.change, ...(was.from && !i.from ? { from: was.from, to: was.to } : {}) } : i); }
    // Earliest first, so of two tellings the first one stays.
    const list = [...byId.values()].filter(i => now - Date.parse(i.at) <= KEEP).sort((a, b) => a.at.localeCompare(b.at) || a.seen.localeCompare(b.seen) || a.id.localeCompare(b.id));
    const kept = [];
    for (const i of list) if (!kept.some(k => near(k, i))) kept.push(i);
    const count = {};
    return kept.reverse().filter(i => (count[i.kind] = (count[i.kind] || 0) + 1) <= (MOST[i.kind] || MAX_ITEMS)).slice(0, MAX_ITEMS);
  }

  // Compares one good read of an injury list with the states before it.
  // oldState: {players, at: time of the last good read or null}. readPlayers: {id: state}, active ones included.
  function refresh(oldState, readPlayers, now) {
    const before = oldState?.players || {}, known = !!oldState?.at, when = new Date(now).toISOString(), players = {}, changes = [];
    // ESPN's NFL page has only each team's 25 newest entries. A player whose entry is older than all of a full list was pushed off it, not cleared.
    const lists = {};
    for (const p of Object.values(readPlayers)) (lists[p.team] ||= []).push(p.at || "");
    const pushed = p => lists[p.team]?.length >= FULL && (p.at || "") <= lists[p.team].reduce((a, b) => a < b ? a : b);
    const listed = Object.entries(before).filter(([id, p]) => readPlayers[id] || !pushed(p)).length;
    const count = Object.entries(readPlayers).filter(([id, p]) => p.level !== "active" || before[id]).length;
    if (listed >= 20 && count < listed * .6) return { players: before, changes, suspect: true };
    const change = (id, p, from, to) => changes.push({ id: `${id}-${to}-${when.replace(/\D/g, "").slice(0, 12)}`, seen: when, at: p.at || when, player: id, name: p.name, team: p.team, pos: p.pos, from, to, status: to === "active" ? "Active" : p.status, injury: p.injury, by: p.by, url: p.url, confirmed: !!p.confirmed });
    for (const [id, p] of Object.entries(readPlayers)) {
      const was = before[id];
      if (p.level === "active") { if (was && known) change(id, p, was.level, "active"); continue; }
      players[id] = { ...p, seen: was && was.status === p.status ? was.seen : when };
      if (known && (!was || was.level !== p.level)) change(id, players[id], was ? was.level : "active", p.level);
    }
    for (const [id, was] of Object.entries(before)) {
      if (readPlayers[id]) continue;
      if (pushed(was)) { players[id] = { ...was }; delete players[id].gone; continue; }
      // Missing once can be a bad read. He is active when two good reads 5 minutes apart don't have him.
      if (was.gone && now - Date.parse(was.gone) >= 5 * 6e4) change(id, { ...was, at: when, by: "ESPN's injury list", confirmed: false }, was.level, "active");
      else players[id] = { ...was, gone: was.gone || when };
    }
    return { players, changes, suspect: false };
  }

  // Whether an item deserves a flag: a big change in who can play, or a trade, signing or coaching move, within 6 hours.
  function breaking(item, now = Date.now()) {
    const age = now - Date.parse(item.at);
    if (!(age <= 6 * HOUR) || item.confidence === "rumor") return false;
    if (item.to) return DOWN.has(item.to) || item.to === "active" && DOWN.has(item.from);
    if (item.kind === "injury" || item.dayOnly) return false;
    return !!item.tags?.includes("coaching") && COACH_MOVE.test(item.title) || item.kind === "roster" && /\b(trade[ds]?|acquir\w*|signs?|signed|to sign)\b/i.test(item.title);
  }

  function rank(items, { team, player, teams, game, now = Date.now() } = {}) {
    const clubs = new Set([team, ...(teams || [])].filter(Boolean));
    const score = i => {
      const mine = !!player && (i.players || []).some(p => String(p.id) === String(player)), match = !!game && String(i.game) === String(game), club = (i.teams || []).some(t => clubs.has(t));
      const about = mine || match || club || !player && !game && !clubs.size;
      const age = Math.max(0, now - Date.parse(i.at)) / HOUR;
      const tier = about && i.to && age <= 48 ? 100 : i.breaking ? 80 : i.kind === "injury" || i.kind === "lineup" ? 60 : i.kind === "roster" ? 40 : 20;
      return tier + (mine ? 30 : match ? 20 : club ? 10 : 0) - age - (i.confidence === "rumor" ? 20 : 0);
    };
    return [...items].map(i => [score(i), i]).sort((a, b) => b[0] - a[0] || b[1].at.localeCompare(a[1].at)).map(x => x[1]);
  }

  // soon: an NFL or NBA team of the page plays within 6 hours.
  function freshness(source, now, { soon = false } = {}) {
    if (source?.coverage === "none") return "none";
    if (!source?.at) return "unavailable";
    const age = now - Date.parse(source.at);
    return age > 3 * HOUR || soon && age > 45 * 6e4 ? "stale" : "ok";
  }

  root.NewsModel = { classify, level, mergeItems, refresh, rank, freshness, breaking, MAX_ITEMS };
})(globalThis);
