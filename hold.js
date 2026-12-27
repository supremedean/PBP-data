// Says when a coming game's projection is behind the betting line, so that the page hides its edges until the game is simulated again.
// Books take a game down or move its line when somebody is ruled out, often before the news reaches us. Our old numbers beside the new line look like an edge and are not one.
const GameHold = (() => {
  // How far DraftKings' line may drift from the one the run was aimed at. On 2026-12-26 only a star ruled out reached these; the other games moved by 2 at most.
  const SPREAD = 2.5, TOTAL = 4, DAY = 864e5;
  const known = v => typeof v === "number" && Number.isFinite(v), time = t => Date.parse(t) || 0;

  // The DraftKings line in ESPN's scoreboard for one game: { home_by, total }, "none" when it lists no line, or null when the game isn't there.
  function fromBoard(board, espn) {
    const game = (board?.events || []).find(e => String(e.id) === String(espn))?.competitions?.[0];
    if (!game) return null;
    const o = (game.odds || []).find(x => /draft ?kings/i.test(x?.provider?.name || "")), home = Number(o?.spread ?? NaN), total = Number(o?.overUnder ?? NaN);
    return known(home) || known(total) ? { home_by: known(home) ? 0 - home : null, total: known(total) ? total : null } : "none";
  }
  // Whether the board shows a line for some other game that hasn't started. When it shows none at all, the feed is at fault, not the book.
  const working = (board, espn) => (board?.events || []).some(e => String(e.id) !== String(espn) && e.status?.type?.state === "pre" && ![null, "none"].includes(fromBoard(board, e.id)));
  // The same from the file of all books' prices (oddsdb/publish.py), if it was read after the run. It can miss DraftKings alone for a while, so only FanDuel missing too means "none".
  function fromFile(file, as_of) {
    if (!file?.game || time(file.at) <= time(as_of)) return null;
    const row = k => (file.game[k] || []).find(r => r[0] === "draftkings"), s = row("SPREAD"), t = row("TOTAL");
    return known(s?.[1]) || known(t?.[1]) ? { home_by: known(s?.[1]) ? 0 - s[1] : null, total: known(t?.[1]) ? t[1] : null } : Object.values(file.game).some(l => l.some(r => r[0] === "fanduel")) ? null : "none";
  }

  // meta: of the game's simulator file. board: ESPN's scoreboard for its day. file: its prices. busy: one of the teams is playing another game now, when books
  // and our price feed drop its next one anyway. Returns null, or { why: "down" } or { why: "moved", from, to } with { home_by, total } on each side.
  function check(meta, { board = null, file = null, busy = false, now = Date.now() } = {}) {
    const was = meta?.market;
    if (!was || !(time(meta.kickoff) > now)) return null;
    const live = fromBoard(board, meta.espn), saved = fromFile(file, meta.as_of), line = live && live !== "none" ? live : saved && saved !== "none" ? saved : null;
    const off = (k, most) => line && known(line[k]) && known(was[k]) && Math.abs(line[k] - was[k]) >= most;
    if (live && live !== "none" || saved !== "none" && !(live === "none" && working(board, meta.espn))) return off("home_by", SPREAD) || off("total", TOTAL) ? { why: "moved", from: { home_by: was.home_by, total: was.total }, to: line } : null;
    return busy ? null : { why: "down" };
  }

  const fav = (meta, by) => by === 0 ? "even" : `${by > 0 ? meta.home.abbr : meta.away.abbr} −${Math.abs(by)}`;
  function text(meta, held) {
    if (held.why === "down") return "DraftKings has taken its lines down";
    const { from, to } = held, parts = [];
    if (known(from.home_by) && known(to.home_by) && from.home_by !== to.home_by) parts.push(`the spread went from ${fav(meta, from.home_by)} to ${fav(meta, to.home_by)}`);
    if (known(from.total) && known(to.total) && from.total !== to.total) parts.push(`the total went from ${from.total} to ${to.total}`);
    return parts.join(" and ");
  }

  // ---------- in the browser ----------
  const PATHS = { nfl: "football/nfl", nba: "basketball/nba" }, boards = new Map(), day = t => new Date(t).toLocaleDateString("en-CA", { timeZone: "America/New_York" }).replaceAll("-", "");
  function board(league, date) {
    const key = league + date, old = boards.get(key);
    if (old && Date.now() - old.at < 5e4) return old.answer;
    const answer = fetch(`https://site.api.espn.com/apis/site/v2/sports/${PATHS[league]}/scoreboard?dates=${date}`, { cache: "no-store", signal: AbortSignal.timeout(4000) }).then(r => r.ok ? r.json() : null).catch(() => null);
    boards.set(key, { at: Date.now(), answer });
    return answer;
  }
  // games: the site's schedule of the league. A game counts as being played from its start until it is final, for five hours at most.
  const playing = (games, meta, now = Date.now()) => games.some(g => String(g.id) !== String(meta.espn) && time(g.startUtc) <= now && now - time(g.startUtc) < 5 * DAY / 24 && !/FINAL|POSTPONED|CANCEL/.test(g.statusName || "") && [g.home?.abbr, g.away?.abbr].some(a => a === meta.home.abbr || a === meta.away.abbr));
  async function look(league, meta, { prices = async () => null, games = [] } = {}) {
    if (!PATHS[league] || !meta?.market || !(time(meta.kickoff) > Date.now())) return null;
    const [now, file] = await Promise.all([board(league, day(meta.kickoff)), Promise.resolve(prices(league, meta.espn)).catch(() => null)]);
    return check(meta, { board: now, file, busy: playing(games, meta) });
  }
  return { SPREAD, TOTAL, fromBoard, fromFile, check, text, playing, look };
})();
if (typeof module !== "undefined") module.exports = GameHold;
