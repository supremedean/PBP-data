// Reads the clubs' official practice and game report from NFL.com's public injuries page. It has the day's report the same evening; nflverse's copy often only the next morning.
// Only facts are kept: who, the practice status and the game status.
export const HOME = "https://www.nfl.com/injuries/";
const TEAMS = {
  Cardinals: "ARI", Falcons: "ATL", Ravens: "BAL", Bills: "BUF", Panthers: "CAR", Bears: "CHI", Bengals: "CIN", Browns: "CLE", Cowboys: "DAL", Broncos: "DEN", Lions: "DET", Packers: "GB", Texans: "HOU", Colts: "IND",
  Jaguars: "JAX", Chiefs: "KC", Raiders: "LV", Chargers: "LAC", Rams: "LAR", Dolphins: "MIA", Vikings: "MIN", Patriots: "NE", Saints: "NO", Giants: "NYG", Jets: "NYJ", Eagles: "PHI", Steelers: "PIT", "49ers": "SF",
  Seahawks: "SEA", Buccaneers: "TB", Titans: "TEN", Commanders: "WSH"
};
const HEADS = ["Player", "Position", "Injuries", "Practice Status", "Game Status"];
const PRACTICE = /^(Did Not Participate In|Limited Participation in|Full Participation in) Practice$/i, GAME = /^(Out|Doubtful|Questionable)$/;
const CODES = { amp: "&", quot: '"', apos: "'", nbsp: " ", lt: "<", gt: ">" };
const text = s => s.replace(/<[^>]*>/g, " ").replace(/&(?:#(\d+)|#x([\da-f]+)|(\w+));/gi, (all, d, x, name) => d ? String.fromCodePoint(d) : x ? String.fromCodePoint(parseInt(x, 16)) : CODES[name] ?? all).replace(/\s+/g, " ").trim();
const cells = (row, tag) => [...row.matchAll(new RegExp(`<${tag}\\b[^>]*>([\\s\\S]*?)</${tag}>`, "g"))].map(m => text(m[1]));

// {season, week, rows: [{team, name, pos, injury, practice, status}]}. Throws when the page is not laid out as we know it, so nothing is half read.
export function parse(html) {
  const season = html.match(/>\s*(\d{4}) NFL Injury Report\s*</), week = html.match(/>\s*Injuries - WEEK (\d+)\s*</i), rows = [], seen = new Set();
  if (!season || !week) throw Error("not the injury page we know");
  const parts = html.split(/<div class="d3-o-section-sub-title">/).slice(1);
  if (!parts.length) throw Error("no teams on the injury page");
  for (const part of parts) {
    const club = text(part.slice(0, part.indexOf("</span>"))), team = TEAMS[club];
    if (!team) throw Error("an unknown team: " + club);
    if (seen.has(team)) throw Error("a team twice: " + club);
    seen.add(team);
    const from = part.indexOf("<table"), to = part.indexOf("</table>", from);
    if (from < 0) continue;                       // a club with nothing to report yet
    if (to < 0) throw Error("a table that is cut off: " + club);
    const [head, ...list] = part.slice(from, to).split(/<tr\b/).slice(1);
    if (cells(head || "", "th").join("|") !== HEADS.join("|")) throw Error("other columns than we know: " + club);
    for (const row of list) {
      const [name, pos, injury, practice, status, ...more] = cells(row, "td");
      if (!name || status === undefined || more.length || practice && !PRACTICE.test(practice) || status && !GAME.test(status)) throw Error(`a row that can't be read: ${name} (${club})`);
      rows.push({ team, name, pos, injury, practice: practice || null, status: status || null });
    }
  }
  return { season: Number(season[1]), week: Number(week[1]), rows };
}
