// What past games did, for the player legs of one game on the slip: how often they all hit together, against how often legs with nothing to do
// with each other would have. desk/past.json holds which legs went over an ordinary line in every NFL game since 2015 (desk/past_build.py);
// the count is made here, for the exact mix on the slip. Past hit rates, not an edge.
var BDPast = (() => {
  const FEW = 200, SHOWN = 120;
  let table = null, asked = false, failed = false;
  // A game's players by the backtest's names: the passer, two backs by carries, three wideouts and a tight end by catches.
  function roles(players) {
    const out = new Map(), by = (pos, stats, n, name) => players.filter(p => p.pos === pos && (p.pp ?? 1) >= .5 && stats.some(s => p.st[s]))
      .map(p => [p, p.st[stats.find(s => p.st[s])]]).sort((a, b) => BD.mean(b[1]) - BD.mean(a[1])).slice(0, n).forEach(([p], i) => out.set(p.id, name + (n > 1 ? i + 1 : "")));
    by("QB", ["PASSY"], 1, "QB"); by("RB", ["RUSH", "RUSHY"], 2, "RB"); by("WR", ["REC", "RECY"], 3, "WR"); by("TE", ["REC", "RECY"], 1, "TE");
    return out;
  }
  // The leg's name in the table, or null when past games can't speak for it: a team or game line, a player outside those roles, or a line far
  // from the ordinary one.
  function name(m, leg) {
    if (m.kind !== "player" || m.noLine || !m.dist) return null;
    const g = BD.game(m.gid), player = g.players.find(p => p.id === m.pid); if (!player) return null;
    const role = roles(g.players.filter(p => p.side === player.side)).get(m.pid); if (!role) return null;
    const spread = BD.mainLine(g.px.SPREAD), homeLed = spread != null && spread !== 0 ? spread < 0 : !(g.margin && BD.mean(g.margin) < 0);
    const usual = BD.mainLine(m.rows) ?? Math.floor(BD.mean(m.dist)) + .5;
    if (m.code === "PASSTD" ? leg.line !== 1.5 : m.code === "INT" ? leg.line !== .5 : Math.abs(leg.line - usual) > Math.max(1, .15 * usual)) return null;
    return ((player.side === "home") === homeLed ? "A" : "B") + "_" + role + "_" + (role === "QB" && m.code === "RUSHY" ? "QRUSHY" : m.code);
  }
  const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
  // picks: [{name, side}], side 0 over and 1 under. Counts the games from `from` on that have every leg.
  function count(t, picks, from = 0) {
    const legs = picks.map(p => ({ has: bytes(t.legs[p.name][0]), over: bytes(t.legs[p.name][1]), side: p.side, hits: 0 }));
    let games = 0, all = 0; const last = [];        // last: how many legs hit in each counted game, oldest first
    for (let i = from; i < t.games; i++) {
      const at = i >> 3, bit = 1 << (i & 7); if (legs.some(l => !(l.has[at] & bit))) continue;
      games++; let every = true;
      let n = 0; for (const l of legs) { if (!!(l.over[at] & bit) === (l.side === 0)) { l.hits++; n++; } else every = false; }
      if (every) all++; last.push(n);
    }
    const apart = games ? legs.reduce((a, l) => a * l.hits / games, 1) : 0;
    return { games, all, rate: games ? all / games : 0, apart, times: apart ? all / games / apart : null, last: last.slice(-SHOWN) };
  }
  const pct = p => (p * 100).toFixed(p < .095 ? 1 : 0) + "%";
  // legs: the slip's figures. fanduel: {price, apart} when FanDuel has priced this slip. again: draws the slip once the table has arrived.
  function html(legs, fanduel, again) {
    const same = legs.filter(x => legs.some(y => y !== x && y.m.gid === x.m.gid)); if (!same.length) return "";
    const card = body => `<div class="together"><h3>What past games did</h3>${body}</div>`;
    const gid = same[0].m.gid, mine = same.filter(x => x.m.gid === gid);
    if (BD.game(gid).lg !== "nfl") return card(`<p class="note">NBA player legs have barely moved together in past games, so there is nothing useful to count here.</p>`);
    if (!table) {
      if (!asked) { asked = true; fetch("past.json").then(r => r.ok ? r.json() : Promise.reject()).then(t => { table = t; again(); }, () => { failed = true; again(); }); }
      return card(`<p class="note" role="status">${failed ? "The past games couldn't be loaded. Reload the page to try again." : "Counting past games…"}</p>`);
    }
    const used = [], left = [];
    for (const x of mine) { const n = name(x.m, x.l); if (n && table.legs[n] && !used.some(u => u.name === n)) used.push({ name: n, side: x.l.side, x }); else left.push(x); }
    const out = left.length ? `<p class="note">Not counted: ${left.map(x => BD.esc((x.m.kind === "player" ? x.m.who + " " : "") + BD.lineText(x.m, x.l.line, x.l.side) + (x.m.kind === "player" ? " " + x.m.short : ""))).join(", ")}. Past games cover ordinary player lines for quarterbacks, the two lead backs, three receivers and the tight end.</p>` : "";
    if (used.length < 2) return card(`<p class="note">Past games need at least two player legs of this game that they can count.</p>${out}`);
    const c = count(table, used), recent = count(table, used, table.since2025), who = used.length === mine.length ? `All ${used.length} legs` : `The ${used.length} counted legs`;
    if (c.games < FEW || c.times == null) return card(`<p class="note">Too few past games had all of these players' roles to say anything.</p>${out}`);
    // The books' own view of the same thing: what they would pay if unrelated, over what they do pay.
    const whole = !left.length && used.length === legs.length, theirs = whole && fanduel?.apart != null ? BD.dec(fanduel.apart) / BD.dec(fanduel.price) : null;
    const full = c.last.filter(v => v === used.length).length;
    const code = `<div class="pastBars" role="img" aria-label="The last ${c.last.length} of those games. ${who} hit in ${full} of them.">${c.last.map(v => `<i class="${v === used.length ? "all" : ""}" style="height:${Math.round(12 + 88 * v / used.length)}%"></i>`).join("")}</div>`;
    return card(`${code}<p>${who} hit together in <b class="num">${pct(c.rate)}</b> of ${c.games.toLocaleString("en-US")} past games. Legs with nothing to do with each other would have hit ${pct(c.apart)}, so these came in <b class="num">${c.times.toFixed(2)} times</b> as often.</p>
      <p class="note">${recent.games >= FEW && recent.times != null ? `Since 2025 alone: ${recent.times.toFixed(2)} times, from ${recent.games.toLocaleString("en-US")} games. ` : ""}${theirs ? `FanDuel's price treats them as ${theirs.toFixed(2)} times as likely as unrelated legs. ` : ""}</p>
      <p class="note">Counted from NFL games since 2015, matching each player by role, at a line that player cleared about half the time. Each bar is one of the last ${c.last.length} of those games, newest on the right: taller means more legs hit, and the marked bars are games where every counted leg did. Your lines and players differ, so this is history and not an edge.</p>${out}`);
  }
  return { html, count, name, roles };
})();
