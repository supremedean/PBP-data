// Reads ESPN's answers into news items and player states. Another provider is another file with the same exports.
// Needs model.js first. Runs in Node (import for the side effect) and in the browser as globalThis.NewsEspn.
// ESPN's comments, descriptions and article text are read at most for who reported something, and never kept.
(function (root) {
  const M = root.NewsModel;
  const PATHS = { nfl: "nfl", nba: "nba", cfb: "college-football", cbb: "mens-college-basketball", nhl: "nhl", soccer: "soccer" };
  const clean = t => String(t || "").replace(/\s+/g, " ").trim();
  const web = url => /^https?:\/\//.test(url || "") ? url.replace(/^http:/, "https:") : "";
  const iso = t => { const d = new Date(t); return Number.isNaN(d.getTime()) ? null : d.toISOString(); };
  const hash = s => { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return (h >>> 0).toString(36); };
  const item = (o, now) => ({ tags: [], teams: [], players: [], game: null, change: null, ...o, seen: new Date(now).toISOString(), breaking: M.breaking(o, now) });
  const unique = (list, key) => [...new Map(list.map(x => [key(x), x])).values()];

  function items(lg, answer, teamsById = {}, now = Date.now()) {
    if (!Array.isArray(answer?.articles)) throw Error("no articles in the answer");
    const out = [];
    for (const a of answer.articles) {
      const title = clean(a?.headline), url = web(a?.links?.web?.href), at = iso(a?.published || a?.lastModified);
      if (!title || !url || !at || a.id == null || a.premium) continue;
      const c = M.classify(title, a.type);
      if (c.skip) continue;
      const cats = a.categories || [], of = type => cats.filter(x => x.type === type);
      const event = of("event").map(x => x.eventId || x.event?.id).find(Boolean) || url.match(/gameId[=/](\d+)/)?.[1];
      if (a.type === "Preview" && !event) continue;
      let teams = unique(of("team").filter(x => x.teamId), x => x.teamId).map(x => teamsById[x.teamId] || x.team?.abbreviation).filter(Boolean);
      const players = unique(of("athlete").filter(x => x.athleteId), x => x.athleteId).map(x => ({ id: String(x.athleteId), name: clean(x.description || x.athlete?.description) })).filter(p => p.name);
      // A round-up about many teams is about none of them.
      if (teams.length > 4) { if (!["cfb", "cbb", "soccer"].includes(lg) || !players.length) continue; teams = []; }
      out.push(item({ id: "e" + a.id, kind: c.kind, tags: c.tags, title, at, confidence: c.confidence, source: { name: "ESPN", url }, teams, players: players.slice(0, 8), game: event ? String(event) : null }, now));
    }
    return out;
  }

  // Who reported it, from the end of a comment: only a name and an outlet ever leave this function.
  function credit(comment) {
    const text = clean(comment), name = "((?:[A-Z][\\p{L}.'’-]*\\s){1,3}[A-Z][\\p{L}.'’-]+)";
    const outlet = "((?:the\\s|The\\s)?[A-Z0-9][^,;]{1,60}?)";
    const said = text.match(new RegExp(",\\s" + name + "(?:\\sof\\s" + outlet + ")?\\sreports\\.", "u")) || text.match(new RegExp("(?:\\bper|\\b[Aa]ccording to)\\s" + name + "\\sof\\s" + outlet + "\\.$", "u"));
    const official = /official (web)?site|team'?s? website/i.test(text), coach = text.match(new RegExp("[Cc]oach\\s" + name + "\\s(?:said|announced|confirmed|told|ruled)", "u"));
    const by = said ? said[1] + (said[2] ? ", " + said[2] : "") : coach ? "coach " + coach[1] : official ? "the club's official site" : null;
    return { by, confirmed: !!coach || official };
  }

  // What a note says about one NBA game: {to, day}, or null. The same rule as `said` in nba/feed.py, so the reruns and the simulator agree.
  // ESPN's status often stays at "Out" while the note has the team's report for tonight.
  const WORD = { "ruled out": "out", "listed as out": "out", "won't play": "out", doubtful: "doubtful", questionable: "questionable", probable: "active" };
  const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
  const SAID = new RegExp(`^[\\s\\S]*\\b(${Object.keys(WORD).join("|")})\\b[^.]*?\\b(${DAYS.join("|")})\\b`, "i");
  const CLEARED = /\b(will play|will start|will return|is available|available to play|been cleared|(?:hasn't|has not|won't|not|isn't) (?:yet )?(?:be |been )?(?:officially )?ruled out)\b/i;
  function note(comment, at) {
    const text = String(comment || "").replace(/\u2019/g, "'"), found = text.match(SAID);
    if (!found || !at || CLEARED.test(text)) return null;
    // The day is the first one from the eve of the note's own date on, in Eastern time.
    const day = new Date(new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date(at)) + "T12:00:00Z");
    day.setUTCDate(day.getUTCDate() + (DAYS.indexOf(found[2].toLowerCase()) - day.getUTCDay() + 8) % 7 - 1);
    return { to: WORD[found[1].toLowerCase()], day: day.toISOString().slice(0, 10) };
  }

  function players(lg, answer) {
    if (!Array.isArray(answer?.injuries)) throw Error("no injury list in the answer");
    const out = {};
    for (const team of answer.injuries) for (const i of team.injuries || []) {
      const a = i.athlete || {}, links = a.links || [];
      const id = links.map(l => String(l.href || "").match(/\/id\/(\d+)/)?.[1]).find(Boolean) || String(a.id || "").match(/^\d+$/)?.[0];
      if (!id || !i.status || !a.displayName) continue;
      const at = iso(i.date);
      if (out[id] && (out[id].at || "") > (at || "")) continue;
      const d = i.details || {}, part = [d.side, d.type].filter(x => x && x !== "Not Specified" && x !== "Other").join(" ");
      const who = credit(i.shortComment), inactive = d.fantasyStatus?.description === "INACTIVE";
      out[id] = {
        name: a.displayName, team: a.team?.abbreviation || "", pos: a.position?.abbreviation || "", status: i.status, level: M.level(i.status),
        injury: part, back: d.returnDate || "", at, by: who.by || (inactive ? "the club's inactive list" : "ESPN's injury list"), url: web(links.find(l => (l.rel || []).includes("playercard"))?.href || links[0]?.href),
        club: null, conflict: false, confirmed: who.confirmed || inactive
      };
      const said = lg === "nba" && i.status !== "Active" ? note(i.shortComment, at) : null;
      if (said) out[id].note = said;
    }
    return out;
  }

  // "left knee", "coach's decision", but ACL stays in capitals.
  const small = s => s.split(" ").map(w => /^[A-Z]{2,}$/.test(w) ? w : w.toLowerCase()).join(" ");
  const SAY = { questionable: "questionable", doubtful: "doubtful", out: "out", reserve: "placed on injured reserve" };
  function sentence(p, level, from) {
    if (level === "active") return `${p.name} off the injury report`;
    let say = SAY[level];
    if (level === "questionable" && /day-to-day/i.test(p.status)) say = "day-to-day";
    if (level === "out" && /suspen/i.test(p.status)) say = "suspended";
    if (level === "reserve" && !/injured reserve/i.test(p.status)) say = "on " + small(p.status);
    return `${p.name} ${say}${p.injury && say !== "suspended" ? ` (${small(p.injury)})` : ""}`;
  }

  // One item from a player's state, or from a change to it.
  function injuryItem(lg, p, id, now, change) {
    const level = change ? change.to : p.level, at = (change ? change.at : p.at) || new Date(now).toISOString();
    const o = {
      id: change ? "c" + change.id : `i${id}-${level}-${at.slice(0, 16).replace(/\D/g, "")}`, kind: "injury", tags: [], title: sentence(p, level, change?.from), at,
      confidence: (change ? change.confirmed : p.confirmed) ? "confirmed" : "reported", source: { name: (change ? change.by : p.by) || "ESPN's injury list", url: (change ? change.url : p.url) || `https://www.espn.com/${PATHS[lg]}/injuries` },
      teams: p.team ? [p.team] : [], players: [{ id: String(id), name: p.name }]
    };
    if (change) Object.assign(o, { change: change.id, from: change.from, to: change.to });
    return item(o, now);
  }

  // Splits only before a verb that starts a transaction, so "Jr." and "L.A." stay whole.
  const VERBS = /(?<=[.;])\s+(?=(?:Signed|Re-signed|Placed|Waived|Released|Activated|Acquired|Claimed|Traded|Recalled|Assigned|Reassigned|Reinstated|Elevated|Designated|Promoted|Fired|Hired|Named|Agreed|Sent|Granted|Loaned|Exercised|Declined|Converted|Announced|Returned|Transferred|Suspended|Terminated|Added|Removed|Restored|Selected|Optioned)\b)/;
  function moves(lg, answer, now = Date.now()) {
    if (!Array.isArray(answer?.transactions)) throw Error("no transactions in the answer");
    const out = [];
    for (const t of answer.transactions) {
      const at = iso(t.date), abbr = t.team?.abbreviation, club = t.team?.name || t.team?.shortDisplayName || t.team?.displayName || abbr;
      if (!at || !abbr) continue;
      for (const line of clean(t.description).split(VERBS)) {
        const what = line.replace(/[.;]\s*$/, "");
        if (!what) continue;
        const coach = /\b(coach|coordinator)\b/i.test(what) && /^(Fired|Hired|Named|Promoted)/.test(what);
        out.push(item({
          id: `m${t.team.id || abbr}-${at.slice(0, 10)}-${hash(what)}`, kind: "roster", tags: coach ? ["coaching"] : [], title: `${club}: ${what[0].toLowerCase()}${what.slice(1)}`, at, dayOnly: true,
          confidence: "confirmed", source: { name: "ESPN transactions", url: `https://www.espn.com/${PATHS[lg]}/transactions` }, teams: [abbr]
        }, now));
      }
    }
    return out;
  }

  // What a game's own page adds. Anything ESPN doesn't say stays null.
  function fromSummary(lg, answer, now = Date.now()) {
    const sides = {};
    for (const c of answer?.header?.competitions?.[0]?.competitors || []) if (c.team) sides[c.homeAway] = { id: String(c.team.id), abbr: c.team.abbreviation };
    const game = answer?.header?.id ? String(answer.header.id) : null, w = answer?.gameInfo?.weather;
    const num = v => Number.isFinite(v) ? v : null;
    let weather = null, starters = null, goalies = null;
    if (w && Number.isFinite(w.temperature)) {
      const text = [`${w.temperature}°F`, Number.isFinite(w.gust) ? `wind gusts ${w.gust} mph` : "", Number.isFinite(w.precipitation) ? `${w.precipitation}% chance of precipitation` : ""].filter(Boolean).join(", ");
      weather = { temp_f: w.temperature, gust_mph: num(w.gust), precip: num(w.precipitation), text, link: web(w.link?.href) };
    }
    const lineup = {};
    if (lg === "nba") for (const t of answer?.boxscore?.players || []) {
      const side = t.team?.abbreviation === sides.home?.abbr ? "home" : "away";
      lineup[side] = (t.statistics?.[0]?.athletes || []).filter(a => a.starter).map(a => a.athlete?.displayName).filter(Boolean);
    }
    if (lg === "soccer") for (const t of answer?.rosters || []) lineup[t.homeAway] = (t.roster || []).filter(a => a.starter).map(a => a.athlete?.displayName).filter(Boolean);
    if (lineup.home?.length || lineup.away?.length) starters = { home: lineup.home || [], away: lineup.away || [] };
    if (lg === "nhl" && answer?.goalies) {
      // ESPN lists a club's goalies without saying who starts. Only one it marks counts.
      const pick = side => {
        const g = (answer.goalies[side + "Team"]?.athletes || []).find(a => a.status || a.starter);
        return g ? { name: g.displayName, status: g.status?.name || g.status?.type || (typeof g.status === "string" ? g.status : "Starter") } : null;
      };
      const home = pick("home"), away = pick("away");
      if (home || away) goalies = { home, away };
    }
    let found = [];
    if (Array.isArray(answer?.news?.articles)) {
      const names = Object.fromEntries(Object.values(sides).map(s => [s.id, s.abbr]));
      found = items(lg, answer.news, names, now).filter(i => i.game === game || i.teams.some(t => Object.values(names).includes(t)));
    }
    return { weather, starters, goalies, items: found };
  }

  root.NewsEspn = { items, players, moves, fromSummary, injuryItem, credit };
})(globalThis);
