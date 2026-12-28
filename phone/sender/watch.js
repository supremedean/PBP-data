// The alerts a visitor sets up: one team, player or league, what to be told about, and maybe a bet to follow. No clock, storage or
// network here, so the sender, the phone page and the tests all use the same rules.
const FOOTBALL = ["nfl", "cfb"], BASKETBALL = ["nba", "cbb"];
export const PLAYER_LEAGUES = [...FOOTBALL, ...BASKETBALL];   // leagues whose box scores we read
export const NEWS_LEAGUES = ["nfl", "nba", "nhl"];            // leagues with injury lists in data/news
export const DAY = 24 * 3600000, MOST = 40;
const FT_STATS = { PASSY: "passing yards", CMP: "completions", ATT: "pass attempts", PASSTD: "passing TDs", INT: "interceptions thrown", RUSHY: "rushing yards", RUSH: "carries", LONGRUSH: "longest rush", RECY: "receiving yards", REC: "receptions", LONGREC: "longest reception", TD: "touchdowns", RR: "rushing + receiving yards", PR: "passing + rushing yards", FGM: "field goals", KPTS: "kicking points" };
const BB_STATS = { PTS: "points", REB: "rebounds", AST: "assists", "3PM": "threes", PRA: "points + rebounds + assists", "P+R": "points + rebounds", "P+A": "points + assists", "R+A": "rebounds + assists", STL: "steals", BLK: "blocks", "S+B": "steals + blocks", TOV: "turnovers" };
export const statsOf = lg => FOOTBALL.includes(lg) ? FT_STATS : BASKETBALL.includes(lg) ? BB_STATS : {};

// What can be asked for, in the order it is shown: [key, words].
export function choices(lg, scope) {
  const football = FOOTBALL.includes(lg), basketball = BASKETBALL.includes(lg), news = NEWS_LEAGUES.includes(lg);
  if (scope === "player") return [["big", basketball ? "Big plays they make" : "Big plays and scores they're in"], ["half", "Stats at halftime"], ["final", "Final stats"], ...(news ? [["news", "Injury and lineup news"]] : [])];
  if (scope === "league") return [["big", "Big plays"], ["close", "Close games late"], ["final", "Every final score"]];
  return [["start", "Game starts"], ["big", "Big plays in their games"], ...(basketball ? [] : [["score", football ? "Every score in their games" : "Every goal in their games"]]), ["close", "Close game late"], ...(lg === "nhl" ? [] : [["half", "Halftime score"]]), ["final", "Final score"], ...(news ? [["news", "Injury and lineup news"]] : [])];
}
export const scopeOf = w => w.player ? "player" : w.team ? "team" : "league";

const text = (v, n = 60) => String(v ?? "").replace(/[\u0000-\u001f<>]/g, " ").trim().slice(0, n);
const id = v => /^\d{1,12}$/.test(String(v ?? "")) ? String(v) : "";
function cleanBet(b, lg, player) {
  if (!b || typeof b !== "object") return null;
  const line = Number(b.line), good = b.line !== "" && b.line != null && Number.isFinite(line) && Math.abs(line) < 1000;
  if (player) return Object.hasOwn(statsOf(lg), b.stat) && good && line >= 0 ? { m: "prop", stat: b.stat, line, over: b.over !== false } : null;
  if (b.m === "ml") return { m: "ml" };
  if (b.m === "spread" && good) return { m: "spread", line };
  if (b.m === "total" && good && line >= 0) return { m: "total", line, over: b.over !== false };
  return null;
}
// Only what we understand, or null.
export function cleanWatch(x, leagues, now) {
  if (!x || typeof x !== "object" || !leagues.includes(x.lg)) return null;
  const team = x.team && id(x.team.id) ? { id: id(x.team.id), abbr: text(x.team.abbr, 8), name: text(x.team.name) } : null;
  const player = x.player && id(x.player.id) && text(x.player.name) ? { id: id(x.player.id), name: text(x.player.name) } : null;
  if (x.team && !team || x.player && (!player || !team || !PLAYER_LEAGUES.includes(x.lg))) return null;
  const w = { lg: x.lg, ...(team && { team }), ...(player && { player }) }, bet = team && cleanBet(x.bet, x.lg, player);
  if (x.bet && !bet) return null;
  w.what = choices(w.lg, scopeOf(w)).map(c => c[0]).filter(k => Array.isArray(x.what) && x.what.includes(k));
  if (bet) w.bet = bet;
  if (!w.what.length && !bet) return null;
  // One that ends does so within eight days, long enough for next week's game.
  if (Number(x.until) > 0) w.until = Math.min(Math.max(Number(x.until), now + 60000), now + 8 * DAY);
  if (id(x.game)) w.game = id(x.game);
  return w;
}
export function betText(w) {
  const b = w.bet;
  if (!b) return "";
  if (b.m === "prop") return `${b.over ? "over" : "under"} ${b.line} ${statsOf(w.lg)[b.stat]}`;
  if (b.m === "ml") return "to win";
  if (b.m === "spread") return b.line === 0 ? "pick'em" : (b.line > 0 ? "+" : "") + b.line;
  return `game total ${b.over ? "over" : "under"} ${b.line}`;
}

export const follows = (w, event) => w.game ? w.game === String(event.id) : !w.team || event.competitions[0].competitors.some(c => String(c.team?.id) === w.team.id);

// ---- the state of a game

const seconds = c => { const m = String(c ?? "").match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/); return m ? (+m[1] || 0) * 60 + +m[2] : NaN; };
// One possession or so between the teams, with five minutes or less left.
export function isClose(lg, event) {
  const st = event.status || {}, [a, b] = event.competitions[0].competitors.map(c => Number(c.score || 0)), gap = Math.abs(a - b), q = st.period || 0;
  if (st.type?.state !== "in") return false;
  if (lg.includes(".")) return parseInt(st.displayClock) >= 80 && gap <= 1;
  const left = seconds(st.displayClock), last = lg === "nhl" ? 3 : lg === "cbb" ? 2 : 4;
  return q >= last && left <= 300 && gap <= (FOOTBALL.includes(lg) ? 8 : lg === "nhl" ? 1 : 5);
}
export const isHalf = event => event.status?.type?.name === "STATUS_HALFTIME";

// ---- box scores

// Every player's numbers in ESPN's box score, by player id.
export function readBox(lg, data) {
  const all = new Map(), num = v => Number(String(v ?? "").replace("+", "")) || 0;
  for (const t of data.boxscore?.players || []) for (const group of t.statistics || []) for (const a of group.athletes || []) {
    if (!a.stats?.length) continue;
    const s = all.get(String(a.athlete.id)) || {}, get = k => num(a.stats[(group.keys || []).indexOf(k)]), both = k => String(a.stats[(group.keys || []).indexOf(k)] ?? "").split(/[-/]/).map(num);
    if (BASKETBALL.includes(lg)) {
      const [PTS, REB, AST, STL, BLK] = ["points", "rebounds", "assists", "steals", "blocks"].map(get);
      Object.assign(s, { PTS, REB, AST, STL, BLK, TOV: get("turnovers"), "3PM": both("threePointFieldGoalsMade-threePointFieldGoalsAttempted")[0], PRA: PTS + REB + AST, "P+R": PTS + REB, "P+A": PTS + AST, "R+A": REB + AST, "S+B": STL + BLK });
    } else if (group.name === "passing") { const [CMP, ATT] = both("completions/passingAttempts"); Object.assign(s, { CMP, ATT, PASSY: get("passingYards"), PASSTD: get("passingTouchdowns"), INT: get("interceptions") }); }
    else if (group.name === "rushing") { Object.assign(s, { RUSH: get("rushingAttempts"), RUSHY: get("rushingYards"), LONGRUSH: get("longRushing") }); s.TD = (s.TD || 0) + get("rushingTouchdowns"); }
    else if (group.name === "receiving") { Object.assign(s, { REC: get("receptions"), RECY: get("receivingYards"), LONGREC: get("longReception") }); s.TD = (s.TD || 0) + get("receivingTouchdowns"); }
    else if (group.name === "kicking") Object.assign(s, { FGM: both("fieldGoalsMade/fieldGoalAttempts")[0], KPTS: get("totalKickingPoints") });
    else if (["kickReturns", "puntReturns", "defensive"].includes(group.name)) s.TD = (s.TD || 0) + get({ kickReturns: "kickReturnTouchdowns", puntReturns: "puntReturnTouchdowns", defensive: "defensiveTouchdowns" }[group.name]);
    all.set(String(a.athlete.id), s);
  }
  if (FOOTBALL.includes(lg)) for (const s of all.values()) { s.RR = (s.RUSHY || 0) + (s.RECY || 0); s.PR = (s.PASSY || 0) + (s.RUSHY || 0); }
  return all;
}
function statLine(lg, s) {
  if (!s) return "no stats yet";
  if (BASKETBALL.includes(lg)) return `${s.PTS} points, ${s.REB} rebounds, ${s.AST} assists`;
  const td = n => n ? `, ${n} TD${n === 1 ? "" : "s"}` : "", out = [];
  if (s.ATT) out.push(`${s.CMP}/${s.ATT}, ${s.PASSY} passing yards${td(s.PASSTD)}${s.INT ? `, ${s.INT} INT` : ""}`);
  if (s.RUSH) out.push(`${s.RUSHY} rushing yards on ${s.RUSH}`);
  if (s.REC) out.push(`${s.REC} catches for ${s.RECY}`);
  if (s.KPTS != null) out.push(`${s.FGM} field goals, ${s.KPTS} points`);
  if (!out.length && !s.TD) return "no stats yet";
  return out.join(", ") + (s.TD ? `${out.length ? ", " : ""}${s.TD} TD${s.TD === 1 ? "" : "s"}` : "");
}

const verdict = d => d > 0 ? "won" : d < 0 ? "lost" : "push";
// Where a bet stands: { now, result }. `result` is only the end of the game's story, or null for a prop whose player has no numbers.
export function standing(w, game, stats) {
  const b = w.bet, home = game.home.id === w.team.id, us = home ? game.home : game.away, them = home ? game.away : game.home;
  if (b.m === "prop") { const v = stats?.[b.stat] ?? (stats ? 0 : null); return { now: v, result: v == null ? null : verdict(b.over ? v - b.line : b.line - v) }; }
  if (b.m === "total") { const v = game.home.score + game.away.score; return { now: v, result: verdict(b.over ? v - b.line : b.line - v) }; }
  return { now: us.score - them.score, result: verdict(us.score + (b.m === "spread" ? b.line : 0) - them.score) };
}
export const scoreText = g => `${g.away.abbr} ${g.away.score}, ${g.home.abbr} ${g.home.score}`;
// One line of a halftime or final alert. A pure score watch adds nothing to the title, so it gives "".
export function line(w, game, stats, over) {
  if (!w.bet) return w.player ? `${w.player.name}: ${over && !stats ? "no stats listed" : statLine(w.lg, stats)}` : "";
  const s = standing(w, game, stats), who = w.player?.name || w.team.abbr;
  if (w.bet.m === "prop") return s.now == null ? `${who} ${betText(w)}: ${over ? "no stats listed, so check your book" : "no stats yet"}` : `${who} ${betText(w)}: ${s.now}${over ? `, ${s.result}` : ""}`;
  if (w.bet.m === "total") return `${betText(w)[0].toUpperCase()}${betText(w).slice(1)}: ${s.now}${over ? `, ${s.result}` : " so far"}`;
  return `${who} ${betText(w)}: ${over ? s.result : s.now ? `${s.now > 0 ? "up" : "down"} ${Math.abs(s.now)}` : "tied"}`;
}
// A prop is settled early only when its number is already past the line.
export function passed(w, stats) { const v = stats?.[w.bet.stat]; return v != null && v > w.bet.line; }
