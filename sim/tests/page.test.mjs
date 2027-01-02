// The simulator page: arithmetic, replay unpacking and every chart, on the sample files.
// Run: python -m sim.export.sample && node --test sim/tests/page.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const need = createRequire(import.meta.url), P = need("../../sim-page.js"), E = need("../../sim-engine.js"), dir = new URL("../cache/sample/", import.meta.url);
const read = p => JSON.parse(readFileSync(new URL(p, dir), "utf8"));
const index = read("index.json"), games = index.games.map(g => [read(g.file), read(g.replay)]), record = read("record.json");
const near = (a, b, d = 1e-3) => assert.ok(Math.abs(a - b) <= d, `${a} is not ${b}`);
const add = l => l.reduce((a, b) => a + b, 0);

test("chances on the page match the exporter's", () => {
  let lines = 0;
  for (const [d] of games) for (const x of [d.margin, d.total, ...d.players.flatMap(p => Object.values(p.stats))]) {
    for (const [line, over, push] of [...(x.line ? [[x.line.value, x.line.over, x.line.push]] : []), ...(x.alts || [])]) { const c = P.split(x, line); near(c.over, over); near(c.push, push); near(c.over + c.push + c.under, 1, 1e-9); lines++; }
  }
  assert.ok(lines > 300);
});

test("bet at: the worst price that still breaks even", () => {
  assert.equal(P.betAt(.5, .5), 100);
  assert.equal(P.betAt(.55, .45), -122); // 122.2, and -123 would lose
  assert.equal(P.betAt(.45, .55), 123); // 122.2, and +122 would lose
  assert.equal(P.betAt(.6, .4), -150); assert.equal(P.betAt(.4, .6), 150);
  assert.equal(P.betAt(.501, .499), 100); // -100 and +100 are the same price
  assert.equal(P.betAt(.5, .4), -125); // a 10% push returns the bet
  assert.equal(P.betAt(.45, .45), 100);
  for (const [w, l] of [[0, 1], [1, 0], [0, 0], [null, 1], [NaN, .5]]) assert.equal(P.betAt(w, l), null);
  assert.equal(P.betAt(.0001, .9999), 999900); assert.equal(P.betAt(.9999, .0001), -999900);
  assert.equal(P.odds(-122), "−122"); assert.equal(P.odds(145), "+145"); assert.equal(P.odds(12400), "+12400"); assert.equal(P.odds(null), "—");
  // Never a loss at the price shown, and always one at the next worse price.
  for (let win = 1; win < 1000; win++) for (const push of [0, 37]) {
    const lose = 1000 - win - push; if (lose <= 0) continue;
    const v = P.betAt(win / 1000, lose / 1000), worse = v === 100 ? -101 : v - 1;
    assert.ok(P.gain(v, win / 1000, lose / 1000) > -1e-9, `${win} ${push}`); assert.ok(P.gain(worse, win / 1000, lose / 1000) < 0, `${win} ${push}`);
  }
  assert.equal(P.gain(null, .5, .5), null); near(P.implied(-110), 110 / 210);
});

test("bars hold every sim and never straddle the line", () => {
  for (const [d] of games) for (const x of [d.margin, d.total, ...d.players.flatMap(p => Object.values(p.stats))]) for (const line of [null, x.q[2], x.q[2] + .5, x.line?.value ?? null]) for (const most of [8, 25, 60]) {
    const b = P.bins(x, most, line);
    near(add(b.bars.map(r => r.under + r.push + r.over)), 1, 1e-9);
    assert.ok(b.bars.length <= most + 2 && b.bars.length >= 1);
    if (line != null) for (const r of b.bars) assert.ok(!(r.under && r.over));
  }
});

test("replays rebuild to the stored final score and legal drives", () => {
  for (const [d, r] of games) {
    const teams = [d.meta.home, d.meta.away], used = new Set();
    for (const s of r.sims) {
      const plays = P.decode(s, r.codes), all = P.drives(plays);
      assert.deepEqual(plays.at(-1).score, [s.home, s.away]);
      assert.equal(add(all.map(x => x.plays.length)), plays.length);
      assert.deepEqual(all.flatMap(x => x.plays.map(p => p.i)), plays.map(p => p.i));
      assert.equal(add(all.map(x => x.points)), s.home + s.away);
      plays.forEach((p, i) => {
        assert.ok(p.clock >= p.end && p.end >= 0, "clock runs forward and never below zero");
        assert.ok(p.win >= 0 && p.win <= 1);
        if (p.quarter === 1 || p.quarter === 3) assert.ok(p.clock > 900 && p.clock <= 1800); else if (p.quarter < 5) assert.ok(p.clock <= 900);
        const t = P.describe(p, plays[i + 1], n => "P" + n, teams);
        assert.ok(t && !/undefined|null|NaN/.test(t), t);
      });
      for (const x of all) { used.add(x.result); assert.ok(x.yards >= -99 && x.yards <= 100 && x.time >= 0); }
    }
    for (const k of ["Touchdown", "Field goal", "Punt", "Interception", "Turnover on downs", "End of half", "End of game"]) assert.ok(used.has(k), k);
  }
});

test("replay box scores add up", () => {
  for (const [d, r] of games) for (const s of r.sims) {
    const box = [...P.boxOf(P.decode(s, r.codes))], total = k => add(box.map(([, b]) => b[k] || 0));
    assert.equal(total("PASSY"), total("RECY")); assert.equal(total("CMP"), total("REC")); assert.equal(total("PASSTD"), total("RECTD"));
    assert.ok(total("CMP") <= total("ATT") && total("TGT") <= total("ATT"));
  }
});

test("a game played in the browser reads like a stored one", () => {
  for (const [d] of games) for (const playoff of [false, true]) {
    const g = E.prepare(read(d.setup.engine), { ...d.setup, playoff }), teams = [d.meta.home, d.meta.away], seen = new Set();
    for (let seed = 0; seed < 300; seed++) {
      const { score, plays } = g.play(seed), all = P.drives(plays), box = [...P.boxOf(plays)], total = k => add(box.map(([, b]) => b[k] || 0));
      seen.add(score.join());
      assert.deepEqual(plays.at(-1).score, score); assert.equal(add(all.map(x => x.points)), add(score)); assert.equal(add(all.map(x => x.plays.length)), plays.length);
      if (playoff) assert.notEqual(score[0], score[1]);
      assert.equal(total("PASSY"), total("RECY")); assert.equal(total("CMP"), total("REC"));
      plays.forEach((p, i) => {
        const next = plays[i + 1], t = P.describe(p, next, n => g.names[n][0], teams);
        assert.ok(t && !/undefined|null|NaN/.test(t), t);
        assert.ok(p.clock >= p.end && p.end >= 0 && p.used === p.clock - p.end && p.win > 0 && p.win < 1);
        if (p.down) assert.ok(p.y >= 1 && p.y <= 99 && p.togo >= 1 && p.togo <= p.y && p.down <= 4);
        if (next && (next.quarter === p.quarter || p.quarter % 2 && p.quarter < 4)) assert.equal(next.clock, p.end);
      });
      if (seed < 5) plays.forEach((p, i) => { assert.doesNotMatch(P.field(340, plays, all.find(x => x.plays.includes(p)), i, teams) + P.winLine(340, plays, i, teams).svg, /NaN|undefined/); });
    }
    assert.ok(seen.size > 200, "runs differ");
    assert.deepEqual(g.play(7), g.play(7));
  }
});

test("your runs land on the published chances", () => {
  // The sample's own players are drawn a little differently, so this only catches the wrong team, line or sign.
  for (const [d] of games) {
    const g = E.prepare(read(d.setup.engine), d.setup), x = Array.from({ length: 2000 }, (_, i) => g.play(i).score), m = P.distOf(x.map(([h, a]) => h - a));
    near(P.split(m, 0).over, d.win.home, .07); near(m.mean, d.margin.mean, 2); near(add(x.flat()) / 2000, d.total.mean, 3);
    assert.equal(add(m.n), 2000);
  }
});

test("every chart draws on a phone and a wide screen", () => {
  const draw = (c, w) => { assert.match(c.svg ?? c, /^<svg /); assert.doesNotMatch(c.svg ?? c, /NaN|undefined|Infinity/, "bad number at width " + w); };
  for (const w of [290, 340, 560, 1100]) {
    for (const [d, r] of games) {
      for (const x of [d.margin, d.total]) draw(P.histogram(w, x, { title: "t", line: x.line.value }), w);
      for (const p of d.players) for (const [k, x] of Object.entries(p.stats)) { draw(P.histogram(w, x, { title: "t", line: x.line?.value }), w); if (d.factors.players[p.id][k]) draw(P.waterfall(w, d.factors, d.factors.players[p.id][k], { title: "t" }), w); }
      draw(P.heatmap(w, d.joint, "H", "A", d.meta.sims, [21, 20]), w);
      draw(P.waterfall(w, d.factors, d.factors.margin, { title: "t", zero: true }), w);
      const plays = P.decode(r.sims[0], r.codes), all = P.drives(plays), of = i => all.find(x => x.plays.some(p => p.i === i));
      plays.forEach((p, i) => { draw(P.field(w, plays, of(i), i, [d.meta.home, d.meta.away]), w); draw(P.winLine(w, plays, i, [d.meta.home, d.meta.away]), w); });
    }
    for (const s of record.stats) draw(P.calibration(w, s.calibration), w);
    draw(P.weeksChart(w, record.weeks), w); draw(P.weeksChart(w, record.weeks.slice(0, 1)), w);
  }
});

test("the last step of each factor chart is the projection shown elsewhere", () => {
  for (const [d] of games) { near(add(d.factors.margin), d.margin.mean, .05); for (const p of d.players) for (const [k, x] of Object.entries(p.stats)) if (d.factors.players[p.id][k]) near(add(d.factors.players[p.id][k]), x.mean, .05); }
});

test("the track record says which weeks are a backtest and what overs alone would score", () => {
  const w = (week, live) => ({ week, live });
  assert.equal(P.weeksNote([w(14, false), w(15, false)]), "These weeks are a backtest, replayed after the games. Live grades start with week 16.");
  assert.equal(P.weeksNote([w(14, false), w(15, false), w(16, true)]), "1 week graded live, from projections published before kickoff. 2 weeks are a backtest, replayed after the games.");
  assert.equal(P.weeksNote([w(16, true), w(17, true)]), "2 weeks graded live, from projections published before kickoff.");
  assert.match(P.overNote({ calibration: [[.4, .45, 600, .02], [.5, .5, 400, .02]] }), /Overs hit 47\.0% of the time on all 1,000 props graded, and always giving that share would score 0\.249\./);
  assert.equal(P.overNote({ calibration: [] }), "");
});

test("every score in a replay gets its own animation, and nothing else does", () => {
  const seen = new Set();
  for (const [d, r] of games) for (const s of r.sims.slice(0, 60)) {
    const plays = P.decode(s, r.codes), all = P.drives(plays), teams = [d.meta.home, d.meta.away];
    plays.forEach((p, i) => {
      const html = P.cheer(340, plays, all.find(x => x.plays.includes(p)), i, teams, n => r.names[n]?.[0] || "Reserve");
      assert.doesNotMatch(html, /NaN|undefined|Infinity/);
      if (!p.points) return assert.equal(html, "");
      seen.add(html.match(/<b>(.*?)<\/b>/)[1]);
      assert.ok(html.includes(`${teams[p.to].abbr} +${p.points}`));
    });
  }
  assert.deepEqual([...seen].sort(), ["Field goal", "Safety", "Touchdown"]);
});

test("names from the data cannot inject markup", () => {
  const bad = '<img src=x onerror=1>"', c = P.waterfall(300, { labels: [bad, "b"], notes: [bad, bad] }, [1, 2], { title: bad });
  assert.ok(!c.svg.includes("<img"));
});

test("links open the right view", () => {
  assert.deepEqual(P.readHash("#sim/record"), { league: "nfl", top: "record" });
  assert.deepEqual(P.readHash("#sim/nba/record/edges"), { league: "nba", top: "record", rv: "edges" });
  assert.deepEqual(P.readHash("#sim/openers/record"), { league: "nfl", top: "record", rv: "openers" });
  assert.equal(P.readHash("#sim").game, null);
  assert.equal(P.readHash("#sim/2026_17_A_B/replay").tab, "replay");
  assert.deepEqual({ ...P.readHash("#sim/2026_17_A_B/player/00-0012345/RECY") }, { league: "nfl", top: "games", game: "2026_17_A_B", tab: "box", player: "00-0012345", stat: "RECY" });
  assert.equal(P.readHash("#sim/x/%E0%A4%A/").tab, "game");
});

test("clock text", () => { assert.equal(P.clockText(1, 1800), "15:00"); assert.equal(P.clockText(2, 65), "1:05"); assert.equal(P.clockText(3, 901), "0:01"); });

test("odds next to the simulator: no-vig chance, edge and value", () => {
  // 100 sims: the home team wins by 7 in 50, by 3 in 10 and loses by 1 in 40. Every game has 40 points except 30 with 50.
  const count = pairs => { const from = Math.min(...pairs.map(p => p[0])), n = Array(Math.max(...pairs.map(p => p[0])) - from + 1).fill(0); for (const [v, k] of pairs) n[v - from] = k; return { from, n }; };
  const made = () => ({ meta: { game: "g", sims: 100, as_of: "2026-12-25T13:00:00Z", home: { abbr: "HOM" }, away: { abbr: "AWY" }, market: { home_by: 3, total: 44.5 } }, margin: count([[7, 50], [3, 10], [-1, 40]]), total: count([[40, 70], [50, 30]]), win: { home: .6, away: .4, tie: 0 }, score: { home: { mean: 24.6 }, away: { mean: 20 } } });
  const nba = () => { const d = made(); d.meta.league = "nba"; return d; };
  const all = { spread: -3, total: 44.5, awaySpread: -110, homeSpread: -110, awayWin: 150, homeWin: -180, over: -120, under: 100 }, { bets, moved } = P.edges(made(), all), [as, hs, aw, hw, over, under] = bets;
  assert.deepEqual(moved, { spread: false, total: false });
  near(as.book, .5); near(hs.sim, 50 / 90); near(hs.edge, 50 / 90 - .5); near(hs.value, .5 * 100 / 110 - .4); // a push returns the bet
  assert.equal(as.line, 3); assert.equal(hs.line, -3);
  near(aw.book + hw.book, 1); near(aw.value, .4 * 1.5 - .6); near(over.sim, .3); near(under.value, .7 - .3);
  assert.deepEqual(bets.map(b => b.beats), [false, false, false, false, false, true]); // the spread gain is within luck at 100 sims
  // A line that moved since the run is measured at the new number and never highlighted.
  const late = P.edges(made(), { ...all, spread: 1.5, total: 52.5 });
  assert.deepEqual(late.moved, { spread: true, total: true });
  near(late.bets[1].sim, 1); assert.ok(late.bets.every(b => !b.beats));
  assert.match(P.oddsHtml(nba(), { ...all, spread: 1.5, total: null }, {}, null), /line has moved since.*spread went from HOM −3 to AWY −1.5/s);
  // Lines without prices, and no odds at all.
  assert.ok(P.edges(made(), { spread: -3, total: 44.5 }).bets.every(b => b.edge === null && b.value === null && b.sim > 0));
  assert.match(P.oddsHtml(nba(), {}, {}, null), /No prices are listed/);
  const said = P.oddsHtml(nba(), all, { book: "DraftKings" }, { games: 1200, from: 2021, to: 2026, markets: { spread: { n: 9, got: -.081 }, total: { n: 0 }, win: { n: 5, got: .02, range: [-.1, .14] } } });
  assert.deepEqual(bets.map(b => b.at), [125, -125, 150, -150, 234, -233]); // spread: 50 wins, 40 losses, 10 pushes
  assert.ok(!/%/.test(said.match(/<table.*<\/table>/s)[0])); assert.match(said, /−125.*−110.*\+\$0\.05/s);
  assert.match(P.oddsHtml(nba(), { spread: -3 }, {}, null), /<b>−125<\/b><\/td><td><small>No price<\/small><\/td><td><\/td>/);
  // NFL pages show the score and our fair price to win in one tile that opens the simulation, and no edge in any form.
  const nfl = P.oddsHtml(made(), all, { book: "DraftKings" }, null);
  assert.match(nfl, />20\.0<.*>24\.6</s); assert.match(nfl, /<button[^>]*data-sim-game="g"/); assert.match(nfl, /haven't been shown to beat the book/); assert.doesNotMatch(nfl, /Bet at|Per \$1|would pay|−110/);
  assert.match(P.oddsHtml(made(), { ...all, total: 50 }, {}, null), /total went from 44\.5 to 50/);
  assert.match(said, /data-sim-game="g"/); assert.match(said, /<b>Under 44.5<\/b> \(\+100\) would pay/); assert.match(said, /returned −8.1¢ on spreads and \+2.0¢ on picking winners\. A gain that small could be luck/);
});

test("best plays: leaders and gaps follow their rules", () => {
  const files = games.map(g => g[0]), all = files.flatMap(d => d.players), own = x => x.line ? x.line.own.mean : x.mean;
  const top = P.leaders(files, "RECY");
  assert.equal(top[0].value, Math.max(...all.filter(p => p.p_play >= .5).map(p => p.stats.RECY ? own(p.stats.RECY) : 0)));
  const td = P.leaders(files, "TD");
  assert.ok(td[0].value <= 1 && td.every((r, i) => !i || r.value <= td[i - 1].value));
  const gaps = P.gaps(files);
  assert.ok(gaps.length > 5 && new Set(gaps.map(r => r.p.id)).size === gaps.length);
  for (const r of gaps) { const l = r.p.stats[r.stat].line; near(r.sim - r.book, r.gap, 1e-9); assert.equal(r.over, l.raw > .5); assert.equal(r.book, .5); }
});

test("best plays skip players without a price or a likely role", () => {
  const x = { mean: 80, q: [40, 60, 80, 100, 120], from: 79, n: [1, 0, 1], line: { value: 79.5, over: .5, push: 0, raw: .7 } }, make = o => ({ meta: { league: "nfl" }, players: [{ id: "a", p_play: 1, season: { games: 5, RECY: 50 }, stats: { RECY: x }, ...o }] });
  assert.equal(P.leaders([make({ p_play: .1 })], "RECY").length + P.gaps([make({ p_play: .1 })]).length, 0);
  const nba = { ...make({}), meta: { league: "nba" } };
  assert.equal(P.gaps([nba]).length, 0);
  nba.players[0].stats = { PTS: { ...x, line: { ...x.line, raw: .4, book_over: .55, price: [-130, 105] } } };
  const [g] = P.gaps([nba]); assert.equal(g.over, false); near(g.sim, .6, 1e-9); near(g.book, .45, 1e-9); assert.equal(g.price, 105);
});

test("props the book reprices stay off the edges, and a price changes no NFL edge", () => {
  const x = (raw, price) => ({ mean: 3, q: [1, 2, 3, 4, 5], from: 2, n: [1, 0, 1], line: { value: 2.5, over: .5, push: 0, raw, price } }), make = stats => [{ meta: { league: "nfl" }, players: [{ id: "a", p_play: 1, stats }] }];
  for (const s of ["REC", "PASSTD", "INT"]) { assert.equal(P.gaps(make({ [s]: x(.9) })).length, 0); assert.equal(P.gaps(make({ [s]: x(.9, [-150, 120]) })).length, 0); }
  const [bare] = P.gaps(make({ RECY: x(.7) })), [paid] = P.gaps(make({ RECY: x(.7, [-150, 120]) }));
  assert.equal(paid.price, -150); assert.deepEqual({ ...paid, d: 0, p: 0, price: null }, { ...bare, d: 0, p: 0, price: null });
  assert.equal(P.gaps(make({ REC: x(.9), RECY: x(.6) }))[0].stat, "RECY");
});

test("best plays links", () => {
  assert.deepEqual(P.readHash("#sim/plays"), { league: "nfl", top: "plays", day: null });
  assert.deepEqual(P.readHash("#sim/nba/plays"), { league: "nba", top: "plays", day: null });
  assert.deepEqual(P.readHash("#sim/nba/plays/2026-12-25"), { league: "nba", top: "plays", day: "2026-12-25" });
  assert.equal(P.readHash("#sim/plays/nonsense").day, null);
});

test("the saved list on Best plays is the one the page's own rule would make", () => {
  const list = P.gaps(games.map(g => g[0]).filter(d => d.meta.game)).slice(0, 10);
  const saved = { rows: list.map((r, i) => ({ rank: i + 1, game: r.d.meta.game, kickoff: r.d.meta.kickoff, player: r.p.id, name: r.p.name, team: r.d.meta[r.p.team].abbr, p_play: r.p.p_play, ...Object.fromEntries(["stat", "over", "line", "price", "sim", "book", "gap", "win", "lose"].map(k => [k, r[k]])) })) };
  const html = P.gapsCard(games.map(g => g[0]), saved, "", null);
  assert.equal(html.match(/data-player=/g).length, 10); assert.ok(list.every(r => html.includes(`data-player="${r.p.id}" data-stat="${r.stat}" data-in="${r.d.meta.game}"`))); assert.doesNotMatch(html, /undefined|NaN/);
  assert.match(P.gapsCard(games.map(g => g[0]), { rows: saved.rows.map(r => ({ ...r, kickoff: "2020-01-01T18:00:00Z" })) }, "", null), /· locked/);
  assert.match(P.gapsCard(games.map(g => g[0]), null, "", null), /No list has been saved/);
});

test("the live record says how little a few picks prove, and leaves returns blank without prices", () => {
  const few = { n: 10, games: 3, record: [6, 4, 0], void: 1, rate: .6, range: null, expected: .55, brier: .243 }, many = { ...few, n: 2000, games: 300, record: [1100, 890, 10], rate: .553, range: [.52, .586], money: { n: 2000, got: .04, range: [.01, .07] }, book: { n: 2000, ours: .246, theirs: .247, gap: -.001, range: [-.002, .0004] }, moves: { n: 1000, toward: 400, away: 300 } };
  const x = t => ({ updated: "2026-12-26T14:00:00Z", from: "2026-12-26T01:15:00Z", to: "2026-12-26T01:15:00Z", games: 3, groups: { day: { all: t, sides: { over: t, under: t }, stats: { RECY: t } } } });
  const a = P.savedHtml(x(few)), b = P.savedHtml(x(many));
  assert.match(a, /10 picks can't show whether this beats the book/); assert.match(a, /no prices/); assert.match(a, /Dec 25, 2026/); assert.doesNotMatch(a + b, /undefined|NaN/);
  assert.match(b, /made money by more than luck/); assert.match(b, /52% to 59%/); assert.match(b, /difference could be luck/); assert.match(b, /\+4\.0¢/);
  assert.match(P.savedHtml(null), /None have been graded yet/); assert.match(P.savedHtml({ groups: {} }), /None have been graded yet/);
});

test("how they play: standouts with their place, shares of the ball, and no promise", () => {
  for (const [d] of games) {
    const html = P.profileCard(d, ""), [away, home] = html.split('<h3 class="smClub">').slice(1);
    assert.match(home, /points a game, 2nd highest/); assert.match(home, /Plays fast<small>[\d.]+ seconds between snaps<\/small><\/span><b>2nd lowest/); assert.match(home, /Rarely throws deep<small>\d+% of throws go 20\+ yards<\/small><\/span><b>lowest/);
    assert.match(away, /Nothing stands out/); assert.match(away, /has started 3 of the team's 15 games/); assert.doesNotMatch(home.split("<details")[0], /has started/);
    assert.match(html, /TE 1 18% \(out\)/); assert.match(html, /didn't play/); assert.match(html, /not a prediction/); assert.match(html, /FTN Data/);
    assert.ok(!/undefined|NaN|null/.test(html));
  }
});

test("who's out: how long, both records, and how few games they rest on", () => {
  for (const [d] of games) {
    const html = P.absentCard(d, ""), out = d.absent.home.players.length ? d.absent.home : d.absent.away, [x] = out.players;
    assert.ok(html.includes(x.name) && html.includes("Out (hamstring)") && html.includes("Missed the last 2 games, last played in week 14"));
    assert.ok(html.includes("<b>1–1</b>, 19.5") && html.includes("<b>7–5</b>, 24.1") && html.includes("Only 2 games without him"));
    assert.ok(html.includes("hasn't played without him") && html.includes("hasn't said who is out") && html.includes("Out nearly all season"));
    assert.ok(!/undefined|NaN|null/.test(html));
  }
});

test("weeks and days get their own tabs, and the next one appears by itself", () => {
  const club = (abbr, score = 0) => ({ abbr, name: abbr, color: "#112233", score });
  const game = (id, startUtc, week, statusName = "STATUS_SCHEDULED") => ({ id, startUtc, week, statusName, statusText: "", home: club("HOM", 21), away: club("AWY", 19) });
  const nfl = [game("1", "2026-12-28T01:20Z", 16), game("2", "2026-12-29T01:15Z", 16), game("3", "2027-01-03T18:00Z", 17), game("4", "2027-01-10T18:00Z", 18)];
  const all = nfl.map(g => P.fromSchedule(g, "nfl")), row = { game: "2026_16_AWY_HOM", espn: "1", season: 2026, week: 16, kickoff: "2026-12-28T01:20:00Z" };
  const ix = { games: [row], past: { "2026-wk15": ["2026_15_AWY_HOM"] } }, at = t => P.slotsOf(ix, all, "nfl", Date.parse(t));
  assert.deepEqual(all.map(g => g.slot), ["2026-wk16", "2026-wk16", "2026-wk17", "2026-wk18"]);
  assert.deepEqual(at("2026-12-28T12:00Z"), { now: "2026-wk16", keys: ["2026-wk15", "2026-wk16", "2026-wk17"] });
  assert.deepEqual(at("2026-12-29T12:00Z"), { now: "2026-wk17", keys: ["2026-wk15", "2026-wk16", "2026-wk17", "2026-wk18"] });
  assert.equal(at("2027-02-20T12:00Z").now, "2026-wk16"); // after the season, the last week we simulated

  // A West Coast game past midnight Eastern keeps its own day open until it ends.
  const nba = s => [game("5", "2026-12-26T03:30Z", null, s), game("6", "2026-12-26T18:00Z"), game("7", "2026-12-28T00:00Z")].map(g => P.fromSchedule(g, "nba")), late = Date.parse("2026-12-26T05:30Z");
  assert.deepEqual(P.slotsOf({ games: [] }, nba("STATUS_IN_PROGRESS"), "nba", late), { now: "2026-12-25", keys: ["2026-12-25", "2026-12-26", "2026-12-27"] });
  assert.deepEqual(P.slotsOf({ games: [] }, nba("STATUS_FINAL"), "nba", late), { now: "2026-12-26", keys: ["2026-12-26", "2026-12-27"] });
  assert.deepEqual(P.slotsOf({ games: [] }, [], "nba", late), { now: null, keys: [] });

  assert.deepEqual(P.readHash("#sim/2026-wk17"), { league: "nfl", top: "games", game: null, player: null, slot: "2026-wk17" });
  assert.deepEqual(P.readHash("#sim/nba/2026-12-26"), { league: "nba", top: "games", game: null, player: null, slot: "2026-12-26" });
  assert.equal(P.readHash("#sim/2026_16_AWY_HOM").game, "2026_16_AWY_HOM");
});

test("rows show the final score next to what we had", () => {
  const g = index.games[0], real = (home, away, statusName = "STATUS_FINAL") => P.fromSchedule({ id: g.espn, startUtc: g.kickoff, week: g.week, statusName, statusText: "Final", home: { ...g.home, score: home }, away: { ...g.away, score: away } }, "nfl");
  const home = g.win.home > g.win.away, won = P.gameRow(g, home ? real(97, 3) : real(3, 97)), lost = P.gameRow(g, home ? real(3, 97) : real(97, 3), true);
  assert.match(won, /<strong>97<\/strong>/); assert.match(won, /Right winner/); assert.doesNotMatch(won, /see the report|data-open/);
  assert.match(lost, /Wrong winner/); assert.match(lost, /data-open="report"/);
  assert.match(won, /class="smGame hit"/); assert.match(lost, /class="smGame miss"/);
  assert.match(P.gameRow(g, real(20, 20)), /class="smGame ".*>Tie</s); // a tie is neither right nor wrong
  assert.doesNotMatch(P.gameRow(g, real(0, 0, "STATUS_SCHEDULED")), /winner|<strong>0</);
  assert.match(P.gameRow(null, real(0, 0, "STATUS_SCHEDULED")), /^<div.*Not simulated yet/s);
});

test("a finished game's report and final box score", () => {
  const [d] = games[0], m = d.meta, p = d.players.find(x => x.stats.PASSY?.mean > 100), x = { id: p.id, name: p.name, team: p.team, stat: "PASSY", side: "over", line: 200.5, said: 220.4, low: 140, high: 300, actual: 90, result: "lost", rank: 1, in: false, lean: { side: "over", chance: .51, result: "lost" }, book: null };
  const span = { said: 21, low: 10, high: 33, actual: 20 };
  const r = { league: "nfl", how: "rebuilt", source: "espn", as_of: m.as_of, sims: 10000, home: m.home, away: m.away, headline: "<b>x</b>", final: { home: 20, away: 13, overtime: true }, periods: { home: [3, 7, 0, 3, 7], away: [7, 3, 0, 3, 0] }, score: { home: span, away: span, total: span }, favorite: { side: "home", chance: .6, won: true },
    bets: [{ kind: "spread", side: "away", line: 3.5, price: -102, chance: .5, result: "lost" }], props: { n: 1, in: 0, in_expected: .8, decided: 1, right: 0, right_expected: .5, closer: 0, line_closer: 1 }, leans: [{ ...x, chance: .61, book: .5, actual: 90 }, { ...x, side: "under", chance: .58, book: null, actual: null, result: "void" }], best: [], worst: [x], players: [x], team: { home: { TO: span }, away: {} }, notes: [["Scoring", "a & b"]],
    box: { home: [], away: [], [p.team]: [[p.id, p.name, { ATT: 20, CMP: 9, PASSY: 90 }], [null, "New Guy", { TGT: 2, REC: 1, RECY: 8 }]] } };
  const html = P.reportHtml(r, d), box = P.finalBoxHtml(d, r);
  for (const t of ["&lt;b&gt;x", "Not part of our live record", "0 of 1", "0–1", "OT", "a &amp; b", "Result 90. We said 220.4, 80% range 140 to 300."]) assert.ok(html.includes(t), t);
  assert.ok(!P.reportHtml({ ...r, how: "live" }, d).includes("Not part of our live record")); assert.ok(!/undefined|NaN/.test(html + box));
  assert.match(box, /<b>90<\/b><small>\d+<\/small>/); assert.match(box, /New Guy.*?<b>8<\/b><small>—<\/small>/s);
  assert.match(html, /OVER 200\.5.*?Chance 61%, book 50%.*?<b>90<\/b>.*?Lost.*?UNDER 200\.5.*?Didn't play/s); assert.match(html, /worked out afterwards by the same rule/); assert.match(html, /Closest calls and biggest misses/); assert.ok(!P.reportHtml({ ...r, worst: [] }, d).includes("biggest misses"));
  // Who we expected to win stands apart from the bets we liked for their price, so an underdog's moneyline can't be read as our winner.
  const score = { ...r.score, home: { ...span, said: 21.5 }, away: { ...span, said: 17.5 } }, H = m.home.abbr, A = m.away.abbr;
  const spread = { kind: "spread", side: "away", line: 3.5, price: -102, chance: .4988, book: .4836, result: "lost" }, total = { kind: "total", side: "under", line: 40.5, price: -110, book: .51, chance: .513, result: "won" }, dog = { kind: "winner", side: "away", line: null, price: 170, book: .356, chance: .379, result: "lost" };
  const said = P.reportHtml({ ...r, score, bets: [spread, total, dog] }, d), order = [`${A} moneyline +170`, `${A} +3.5 −102`, "UNDER 40.5 −110"].map(t => said.indexOf(t));
  assert.ok(said.includes(`We expected the <b>${m.home.name}</b> to win. <span class="smEnded won">Right`)); assert.ok(!said.includes(" to win<small>"));
  assert.ok(order.every((v, i) => v > (order[i - 1] ?? 0)), "the biggest gap first"); assert.match(said, /needs 37\.0% to break even.*?37\.9%<\/td><td>35\.6%/);
  assert.ok(said.includes(`we expected ${H} to win. We gave it 37.9% and the book gave it 35.6%, so we liked its price.`)); assert.ok(said.includes(`our score had ${H} by 4, but this still came in on 49.9% of our sims. The book gave it 48.4%`));
  assert.ok(!P.reportHtml({ ...r, score, bets: [{ ...spread, line: 4.5 }] }, d).includes("our score had")); assert.match(P.reportHtml({ ...r, score, favorite: { ...r.favorite, won: false } }, d), /Wrong/);
  // The sportsbook's lines next to ours, and how each ended: 20-13 to the home team.
  const lines = { spread: -7.5, total: 33, home_spread: -110, away_spread: -110, home: -320, away: 260, over: -105, under: -115, chance: .733, source: "saved" }, versus = l => P.reportHtml({ ...r, score, lines: { ...lines, ...l } }, d).split("Biggest edges")[0];
  assert.match(versus({}), new RegExp(`${H} 73\\.3%<small>${A} \\+260</small><small>${H} −320</small></td><td>${H} 60\\.0%</td><td><b>${H} won</b><small>20–13</small>`));
  assert.ok(versus({}).includes(`<b>${H} by 7</b><small>${A} +7.5 covered</small>`)); assert.match(versus({}), /<b>33<\/b><small>Push/); assert.match(versus({}), /We agreed with the sportsbook on the winner.*?Our margin was 3\.5 points better for .*? and our total was 6\.0 points higher/);
  assert.match(versus({ chance: .45, source: "closing" }), /We saw it differently.*?closing lines, from ESPN/s); assert.ok(!/undefined|NaN|null/.test(versus({ home: null, away: null, chance: null, over: null })));
  // Without saved prices there is no edge to show, and the pick to win would only repeat the favorite.
  const bare = P.reportHtml({ ...r, score, bets: [spread, { ...dog, side: "home" }].map(b => ({ ...b, price: null, book: null })) }, d);
  assert.match(bare, /Model spread and total picks/); assert.ok(!/moneyline|Biggest edges|Book<\/th>/.test(bare.split("Closest calls")[0]));
  // The sportsbook's lean, and why it is missing.
  assert.match(html, /It's blank here because we had no prices for this game/);
  const priced = P.reportHtml({ ...r, props: { ...r.props, book_lean: { n: 1, right: 1, ours: 0 } }, players: [{ ...x, book: { side: "under", chance: .57, result: "won" } }] }, d);
  assert.match(priced, /<td>OVER<small>51%<\/small>.*?Lost.*?<td>UNDER<small>57%<\/small>.*?Won/); assert.match(priced, /the sportsbook was right on 1 and the model was right on 0/);
  // A dot outside the range is a miss, and nothing leaves the strip.
  const at = [...P.strip(x).matchAll(/left:([\d.]+)%/g)].map(v => +v[1]); assert.ok(at.every(v => v >= 0 && v <= 100)); assert.match(P.strip(x), /real out/); assert.match(P.strip({ ...x, actual: 140 }), /real in/);
  assert.match(P.strip({ said: 0, low: 0, high: 0, actual: 0 }), /real in/);
});

test("a finished day: saved edges, leaders and sim against the line next to what happened", () => {
  const x = (mean, line, raw) => ({ mean, q: [10, 15, 20, 25, 30], from: 0, n: [1, 1], line: line && { value: line, over: .5, push: 0, raw, price: [110, 110] } }), kickoff = "2026-12-25T18:00:00Z", as_of = "2026-12-25T17:30:00Z";
  const player = (id, stats, o = {}) => ({ id, name: id, team: "home", p_play: 1, season: { games: 5, PTS: 10 }, stats, ...o });
  const file = (game, players, o = {}) => ({ meta: { league: "nba", game, kickoff, as_of, home: { abbr: "HOM" }, away: { abbr: "AWY" }, ...o }, players });
  const report = (box, o = {}) => ({ as_of, how: "live", box: { home: box, away: [] }, ...o });
  const pick = (id, stat, over, line, price, o = {}) => ({ rank: 1, game: "nba-1", kickoff, as_of, player: id, name: id, team: "HOM", stat, over, line, price, sim: .6, book: .5, gap: .1, win: .5, lose: .5, p_play: 1, ...o });
  const rows = ["nba-1", "nba-2"].map(game => ({ league: "nba", game, kickoff }));
  const files = new Map([["nba-1", file("nba-1", [player("a", { PTS: x(20, 18.5, .7) }), player("b", { PTS: x(18, 18.5, .3) }), player("c", { PTS: x(16) }), player("out", { PTS: x(15, 12.5, .6) })])], ["nba-2", file("nba-2", [player("later", { PTS: x(40, 30.5, .9) })])]]);
  const reps = new Map([["nba-1", report([["a", "a", { PTS: 25, REB: 5, AST: 2 }], ["b", "b", { PTS: 18 }], ["c", "c", {}]])]]);
  const saved = { rows: [pick("a", "PRA", true, 30.5, -120), pick("b", "PTS", true, 18.5, 105), pick("b", "PTS", false, 18, 100), pick("out", "PTS", true, 12.5, -110), pick("c", "REB", false, .5, null), pick("later", "PTS", true, 30.5, 100, { game: "nba-2" }), pick("late", "PTS", true, 1, 100, { as_of: kickoff })] };
  const d = P.dayDone(rows, files, reps, saved);
  assert.deepEqual(d.edges.map(r => [r.got, r.end]), [[32, "won"], [18, "lost"], [18, "push"], [null, "void"], [0, "won"], [undefined, "wait"]]);   // a pick saved after the start is dropped
  near(d.edges[0].back, 100 / 120); assert.deepEqual(d.edges.slice(1).map(r => r.back), [-1, 0, 0, null, null]);
  assert.deepEqual(d.vs.map(r => [r.p.id, r.side, r.end]), [["b", "under", "won"]]);   // only a side the corrected chance still backs
  assert.deepEqual(d.leaders[0][1].map(r => [r.p.id, r.got, r.lean]), [["a", 25, "won"], ["b", 18, "won"], ["c", 0, null], ["out", null, "void"]]);   // only the game with a report
  const html = P.doneHtml("2026-12-25", rows, d, null, null);
  assert.match(html, /Biggest edges: 2–1–1/); assert.match(html, /each of the 3 with a price would have lost <b>\$0\.17/); assert.match(html, /1 of 2 games<\/b> has a result/); assert.match(html, /aren't proven/); assert.match(html, /wasn't saved that day/); assert.match(html, /Didn't play/); assert.match(html, /Not in yet/);
  assert.match(html, /Sim against the line: 1–0/); assert.doesNotMatch(html, /undefined|NaN|null/);
  // A game file from another run than the report's, or from after the start, is left out rather than shown.
  assert.equal(P.dayDone(rows, files, new Map([["nba-1", report([], { as_of: "2026-12-25T10:00:00Z" })]]), saved).ready.length, 0);
  assert.doesNotMatch(P.doneHtml("2026-12-25", rows, P.dayDone(rows, files, new Map(), null), null, null), /undefined|NaN|null/);
  assert.deepEqual(Object.keys(P.daysBefore({ games: rows }, [{ game: "nba-0", kickoff: "2026-12-24T03:00:00Z" }], "2026-12-25")), ["2026-12-23"]);
});

test("prices at each book: best at the line, and old or started prices are left out", () => {
  const now = Date.parse("2026-12-27T12:00:00Z"), costs = { v: 1, at: "2026-12-27T11:00:00Z", kickoff: "2026-12-27T18:00:00Z", books: { a: "Book A", b: "Book B", c: "Book C" }, players: { p: { RECY: [["a", 62.5, -115, -105], ["b", 62.5, 100, -130], ["c", 64.5, 120, null]] } } };
  const rows = P.booksFor(costs, "p", "RECY");
  assert.equal(P.bestAt(rows, 62.5, "over").book, "Book B");
  assert.equal(P.bestAt(rows, 62.5, "under").book, "Book A");
  assert.equal(P.bestAt(rows, 64.5, "under"), null);
  assert.equal(P.goodPrices(costs, now), costs);
  assert.equal(P.goodPrices(costs, now + 3 * 36e5), null);
  assert.equal(P.goodPrices(costs, Date.parse(costs.kickoff)), null);
  assert.equal(P.pricesCard(costs, "p", "REC", 4.5), "");
});

test("matchup lists: one row per player, the right side of neutral, strongest first", () => {
  const r = (id, stat, score, more = {}) => ({ game: "g", id, stat, score, change: (score - 50) / 500, confidence: "High", pos: "RB", team: id, avg: 60, ...more });
  const rows = [r("a", "RUSH", 70), r("a", "RUSHY", 90), r("b", "RUSHY", 80, { confidence: "Low" }), r("c", "RUSHY", 55), r("d", "RUSHY", 20, { pos: "QB" }), r("e", "RUSHY", 5), r("f", "RUSHY", 95, { change: .02 }), r("b", "RUSHY", 85, { game: "h" })];
  const ids = o => P.matchups(rows, o).map(x => `${x.id} ${x.stat} ${x.score}`);
  assert.deepEqual(ids(), ["a RUSHY 90", "b RUSHY 85", "b RUSHY 80"]);   // 55 is neutral, 2% is too small, and two games are two rows
  assert.deepEqual(ids({ up: false }), ["e RUSHY 5", "d RUSHY 20"]);
  assert.deepEqual(ids({ stat: "RUSH" }), ["a RUSH 70"]);
  assert.deepEqual(ids({ sure: "Moderate" }), ["a RUSHY 90", "b RUSHY 85"]);
  assert.deepEqual(ids({ up: false, pos: "QB" }), ["d RUSHY 20"]);
  const mates = [1, 2, 3, 4].map(n => r("m" + n, "PTS", 90, { team: "home", avg: n * 5 }));
  assert.deepEqual(P.matchups(mates).map(x => x.id), ["m4", "m3", "m2"]); assert.equal(P.matchups(mates, { most: 99 }).length, 4);
});

test("the first matchups mix teams and markets, and teammates in one stat share a row", () => {
  const r = (id, team, stat, score, avg, game = "g") => ({ game, id, name: id, stat, score, team, avg, change: (score - 50) / 500, confidence: "High", pos: "G" });
  const rows = [r("a", "home", "3PM", 90, 2), r("b", "home", "3PM", 90, 4), r("b", "home", "PTS", 80, 20), r("c", "home", "PTS", 85, 15), r("d", "away", "3PM", 88, 3), r("e", "home", "3PM", 87, 3, "h"), r("f", "away", "AST", 70, 6, "h"), r("g", "home", "REB", 10, 6), r("h", "home", "TGT", 99, 6)];
  const got = o => P.varied(rows, o).map(x => [x.id + " " + x.stat, x.also.map(a => a.id).join()]);
  // b leads the threes with the bigger number. Threes come twice at most, and c's points wait because his team is up already, but nobody is lost.
  assert.deepEqual(got({}), [["b 3PM", "a"], ["d 3PM", ""], ["f AST", ""], ["e 3PM", ""], ["c PTS", "b"]]);
  assert.deepEqual(got({ first: 0 }).map(x => x[0]), ["b 3PM", "d 3PM", "e 3PM", "c PTS", "f AST"]);
  assert.deepEqual(got({ up: false }), [["g REB", ""]]);
});

test("the matchup lists' record gives no verdict on a short run", () => {
  const t = (w, l, games, range) => ({ top: { n: w + l, games, record: [w, l, 0], rate: w / (w + l), money: { n: w + l, got: .256, range } } });
  const show = (a, b, more = {}) => P.matchupRecord({ league: "nfl", games: a.top.games, lists: { nightmares: a, traps: b }, ...more });
  const early = show(t(15, 7, 11, [.1, .4]), t(7, 6, 11, null));
  assert.match(early, /15–7</); assert.ok(!/68%|\$26/.test(early)); assert.equal(early.match(/too early to tell/g).length, 2); assert.ok(!early.includes("NBA"));
  const late = show(t(200, 100, 60, [.1, .4]), t(100, 200, 60, [-.4, -.1]), { league: "nba" });
  assert.match(late, /ahead so far.*67%.*\+\$26.*behind so far.*NBA scores were corrected/s); assert.match(show(t(100, 100, 60, [-.1, .1]), t(1, 1, 60, null)), /no clear edge.*no clear edge/s);
  assert.equal(P.matchupRecord(null), ""); assert.equal(show(t(0, 0, 3, null), t(0, 0, 3, null)), "");
});

test("the matchups page has its own address, for a week or a day", () => {
  assert.equal(P.readHash("#sim/matchups/2026-wk16").day, "2026-wk16"); assert.equal(P.readHash("#sim/nba/matchups").league, "nba"); assert.equal(P.readHash("#sim/matchups/nonsense").day, null);
});

test("game prices: best per side at the usual line, and nothing without a game key", () => {
  const costs = { v: 1, at: "2026-12-27T11:00:00Z", kickoff: "2026-12-27T18:00:00Z", books: { a: "Book A", b: "Book B" }, players: {}, game: { SPREAD: [["a", -2.5, -120, 100], ["b", -2.5, -105, -115]], ML: [["a", null, -180, 155], ["b", null, -170, 140]] } };
  const h = P.bookLinesHtml(costs, "AWY", "HOM");
  assert.match(h, /<th scope="row">AWY<\/th><td><b>\+2\.5<\/b> <span>\+100<\/span><small>Book A<\/small><\/td><td><b>\+155<\/b><small>Book A<\/small><\/td><td>—<\/td>/);
  assert.match(h, /<th scope="row">HOM<\/th><td><b>−2\.5<\/b> <span>−105<\/span><small>Book B<\/small>/);
  assert.doesNotMatch(h, /O \d|NaN|undefined/);
  assert.equal(P.bookLinesHtml({ ...costs, game: undefined }, "AWY", "HOM"), "");
});

test("game prices: DraftKings' line leads, even when more books have another", () => {
  const costs = { v: 1, at: "2026-12-27T11:00:00Z", kickoff: "2026-12-27T18:00:00Z", books: { draftkings: "DraftKings", a: "Book A", b: "Book B" }, players: {}, game: { TOTAL: [["draftkings", 40.5, -116, -103], ["a", 41, -105, -115], ["b", 41, -110, -110]] } };
  const h = P.bookLinesHtml(costs, "AWY", "HOM");
  assert.match(h, /O 40\.5<\/b> <span>−116<\/span><small>DraftKings/);
  assert.doesNotMatch(h, /O 41/);
  assert.match(h, /DraftKings' line\./);
});

test("sim against the line: the leaned side, the best price and the odds difference", () => {
  const stat = { mean: 66, q: [30, 45, 66, 80, 100], from: 0, n: [], line: { value: 58.5, over: .56, push: 0, raw: .62, price: null } };
  const x = { ...stat, n: [44, 56], from: 58 };   // 56% over 58.5
  const d = { meta: { game: "g", kickoff: "2030-01-01T00:00:00Z" }, players: [{ id: "p", name: "A", team: "home", p_play: 1, stats: { RUSHY: x, REC: x } }] };
  const costs = new Map([["g", { books: { a: "Book A", b: "Book B" }, players: { p: { RUSHY: [["a", 58.5, -120, 100], ["b", 58.5, 100, -130]] } } }]]);
  const [top, ...rest] = P.against([d], null, costs);
  assert.equal(rest.length, 0);
  assert.equal(top.stat, "RUSHY"); assert.equal(top.side, "over"); assert.equal(top.price, 100); assert.equal(top.book, "Book B");
  near(top.edge, .06);
  assert.equal(P.against([d], "REC", costs).length, 0);                                       // no price to correct an NFL catches line
  assert.equal(P.against([d], null, costs, Date.parse("2031-01-01T00:00:00Z")).length, 0);    // the game has started
});

test("openers: the biggest gap first, the side it favors, and which way the books moved", () => {
  const game = { game: "nba-1", kickoff: "2030-01-01T00:00:00Z", home: { abbr: "HOM" }, away: { abbr: "AWY" },
    market: { SPREAD: { line: 2.5, over: .5, open: ["t", 6.5, .5, .62, 2], close: ["t", 5.5, .5, .59, 2], books: { draftkings: { open: ["t", 6.5, .5, .62], close: ["t", 5.5, .5, .59] }, fanduel: { open: ["t", 7.5, .5, .65], early: true } } } },
    props: [{ player: "p", name: "<A>", team: "HOM", stat: "PTS", line: 12.5, over: .48, open: ["t", 13.5, .5, .4, 1], close: ["t", 14.5, .5, .35, 1], books: { betmgm: { open: ["t", 13.5, .5, .4], close: ["t", 14.5, .5, .35] } } },
      { player: "q", name: "No book", team: "AWY", stat: "REB", line: 4.5, over: .5, books: {} }] };
  const rows = P.openerRows([game]);
  assert.deepEqual(rows.map(r => [r.stat, r.side, r.best.book]), [["SPREAD", "over", "draftkings"], ["PTS", "under", "betmgm"]]);   // a line up before ours doesn't lead
  assert.equal(rows[0].move.toward, 1);
  assert.equal(rows[1].move.toward, -1);
  const html = P.openerList([game], "diff", "all", 25, new Set(), Date.parse("2029-01-01T00:00:00Z"));
  assert.match(html, /\+12%<\/b><small>HOM/); assert.match(html, /\+10%<\/b><small>Under/); assert.match(html, /&lt;A&gt;/); assert.doesNotMatch(html, /undefined|NaN|null|<A>/);
  assert.doesNotMatch(P.openerList([game], "moves", "game", 25, new Set()), /PTS|Points|undefined|NaN/);
  assert.match(P.openerList([game], "diff", "all", 25, new Set(), Date.parse("2031-01-01T00:00:00Z")), /No book has opened a line on a coming game/);
  assert.match(P.openerRecord({ all: { game: { graded: 0 } } }), /Nothing is graded yet/);
});

test("openers: a ruled-out player and a line every book took down are left out of the differences", () => {
  const row = (name, at, team = "KC") => ({ player: name, name, team, stat: "REC", line: 2.5, over: .4, books: { draftkings: { open: ["2026-12-28T20:00:00Z", 1.5, .38, .65], close: [at, 1.5, .38, .65] } } });
  const now = "2027-01-01T04:30:00Z", g = { game: "g", kickoff: "2027-01-03T01:00:00Z", home: { abbr: "LAC" }, away: { abbr: "KC" }, props: [row("Xavier Worthy", now), row("Kenneth Walker III", now), row("Pulled Line", "2026-12-31T22:00:00Z"), row("Late Read", "2027-01-01T03:00:00Z"), row("Back Today", now), row("Same Name", now, "LAC"), { ...row("No Book", now), books: {} }] };
  const p = (name, level, back = "2027-01-10", team = "KC") => ({ name, team, level, back });
  const news = { 1: p("Xavier Worthy", "out"), 2: p("Kenneth Walker", "reserve", null), 3: p("Back Today", "out", "2027-01-02"), 4: p("Same Name", "out"), 5: p("Late Read", "questionable") };
  const x = P.stillUp(g, news);
  assert.deepEqual(x.props.map(r => r.name), ["Late Read", "Back Today", "Same Name", "No Book"]);
  assert.deepEqual(x.gone, { out: ["Xavier Worthy", "Kenneth Walker III"], down: ["Pulled Line"] });
  assert.match(P.goneNote([x]), /Left out: Kenneth Walker III, Xavier Worthy \(ruled out\); Pulled Line \(no book has a line up now\)\./);
  assert.equal(g.props.length, 7);   // the saved game isn't changed
  assert.deepEqual(P.stillUp(g, null).gone, { out: [], down: ["Pulled Line"] });   // without the news, pulled lines still go
  assert.equal(P.goneNote([P.stillUp({ ...g, props: [] }, news)]), "");
  // The league's report for the game's own day beats ESPN's list, both ways; one for another day doesn't count.
  const note = (to, day = "2027-01-02") => ({ note: { to, day } }), said = { 1: { ...p("Xavier Worthy", "questionable", "2027-01-02"), ...note("out") }, 2: { ...p("Kenneth Walker", "out"), ...note("active") }, 3: { ...p("Late Read", "questionable"), ...note("out", "2027-01-01") } };
  assert.deepEqual(P.stillUp(g, said).gone.out, ["Xavier Worthy"]);
});

test("openers: the edge slider counts bets at or over the edge, with a range by game", () => {
  const bet = (game, edge, units, more = {}) => ({ game, player: "p", edge, units, result: 1, ...more });
  const bets = [bet("a", .02, -1), bet("a", .05, .909), bet("b", .08, .909), bet("b", .2, 1, { result: "void" })];
  assert.deepEqual([P.tallyBets(bets.slice(0, 3)).won, P.tallyBets(bets.slice(0, 3)).lost], [2, 1]);
  const t = P.tallyBets(bets.slice(0, 3)); near(t.range[0] + t.range[1], 2 * t.units);
  assert.equal(P.tallyBets([bets[0]]).range, null);
  assert.match(P.edgeResults(bets, 0), /Every tracked bet<\/b> · 3 bets/);
  assert.match(P.edgeResults(bets, 5), /5% edge or more<\/b> · 2 bets/);
  assert.match(P.edgeResults(bets, 15), /· 0 bets/); assert.doesNotMatch(P.edgeResults(bets, 15), /NaN|undefined/);
});

test("openers: a price beside each number, the book's own when saved", () => {
  const game = { game: "g", kickoff: "2030-01-01T00:00:00Z", home: { abbr: "HOM" }, away: { abbr: "AWY" }, market: {},
    props: [{ player: "p", name: "A", team: "HOM", stat: "REB", line: 2.5, over: .6, books: { betmgm: { open: ["t", 1.5, .66, .8, -200, 150] } }, open: ["t", 1.5, .66, .8, 1] }] };
  const now = Date.parse("2029-01-01T00:00:00Z"), html = P.openerList([game], "diff", "all", 25, new Set(), now);
  assert.match(html, /<b>2\.5<\/b><small>−150<\/small><small>−400 at 1\.5<\/small>/);
  assert.match(html, /<b>1\.5<\/b><small>−200<\/small><small>BetMGM<\/small>/);
  assert.doesNotMatch(html, /margin taken out/);
  const moves = { ...game.props[0], close: ["t", 1.5, .7, .8, 3], books: { betmgm: { open: ["t", 1.5, .66, .8, -200, 150], close: ["t", 1.5, .7, .8, -230, 170] } } };
  assert.match(P.openerList([{ ...game, props: [moves] }], "moves", "all", 25, new Set(), now), /<b>1\.5<\/b><small>−200<\/small><small>BetMGM<\/small>.*<b>1\.5<\/b><small>−230<\/small><small>BetMGM<\/small>/);
  game.props[0].books.betmgm.open.length = 4;
  assert.match(P.openerList([game], "diff", "all", 25, new Set(), now), /<b>1\.5<\/b><small>−194<\/small>[\s\S]*margin taken out/);
});

test("what's at stake says what each result brings, and only when the file has it", () => {
  const { pathname } = new URL("data/stakes.json", import.meta.url), all = JSON.parse(readFileSync(pathname, "utf8")), says = k => P.stakesCard(all[k], "");
  const week17 = says("2026_17_BUF_MIA");
  assert.match(week17, /A win settles the No\. 1 seed, so regulars could rest next week/);
  assert.match(week17, /first pick: 100% with a loss, 83% with a win/);
  assert.ok(!week17.includes("Division<")); // the same whatever happens
  assert.match(says("2026_18_NYJ_BUF"), /93% chance that the seed is settled before this game/);
  assert.match(says("settled"), /the No\. 1 seed is settled.*Expect rest\. In this place since 2013, 23 of 26/s);
  const sure = structuredClone(all["2026_17_BUF_MIA"]); sure.stakes.home.win.first_pick = sure.stakes.home.lose.first_pick = 1;
  assert.match(P.stakesCard(sure, ""), /The first pick is theirs either way\./);
  for (const k in all) assert.ok(!/undefined|NaN|null/.test(says(k)), k);
});

test("openers say whose props are left out because they may rest", () => {
  const g = { game: "g", kickoff: "2027-01-10T18:00:00Z", home: { abbr: "BUF" }, away: { abbr: "NYJ" }, ours: { rest: ["BUF"] }, market: {}, props: [] }, now = Date.parse("2027-01-04T12:00:00Z");
  assert.match(P.openerList([g], "diff", "props", 10, new Set(), now), /No model player props for BUF in the last week/);
  assert.ok(!P.openerList([g], "diff", "game", 10, new Set(), now).includes("No model player props"));
});

test("the line's day: steps that hold, gaps where no line was up, and the model's opener beside them", () => {
  const file = { v: 1, from: 1798321745, game: { ML: [[0, null, 60], [30, null, 66]], SPREAD: [[0, -5.5, 50], [10, -6.5, 49]] }, players: { p: { PTS: [[0, null, null], [10, 20.5, 48], [60, 21.5, 51], [70, null, null], [80, 22.5, 50]], REB: [[0, 4.5, 50]], AST: [[0, null, null]] } } };
  const pts = P.dayPoints(file, "p", "PTS"), end = pts.at(-1).t + 6e5, draw = (p, more) => P.dayHtml(p, { w: 300, end, ...more });
  assert.deepEqual(pts.map(p => p.line), [20.5, 21.5, null, 22.5]);        // it starts when the prop opened
  assert.equal(pts[1].t, (1798321745 + 3600) * 1000);
  const g = { props: [{ player: "p", stat: "PTS", line: 23.5 }], reworked: [{ at: "2026-01-01T00:00:00Z", why: [{ name: "<X>", team: "HOM", from: "active", to: "out", seen: new Date(pts[1].t).toISOString() }] }, { undone: true, why: [{ name: "Gone", seen: new Date(pts[1].t).toISOString() }] }] };
  const { line, news } = P.daySaid(g, "p", "PTS"), html = draw(pts, { stat: "PTS", model: line, news });
  assert.match(html, /20\.5 → 22\.5/); assert.match(html, /Model's opener 23\.5/); assert.match(html, /not any one book's line/); assert.match(html, /&lt;X&gt; \(HOM\) went from active to out/); assert.match(html, /No line up/);
  assert.doesNotMatch(html, /undefined|NaN|null|Gone|<X>/);
  const path = html.match(/class="dayLine" d="([^"]*)"/)[1];
  assert.equal(path.match(/M/g).length, 2); assert.doesNotMatch(path, /L/);   // one break, and only level or upright strokes
  assert.match(draw(P.dayPoints(file, "p", "REB"), { stat: "REB" }), /Still at 4\.5/);
  assert.match(draw(pts.slice(0, 3), { stat: "PTS" }), /Opened 20\.5, no line up now/);
  const ml = draw(P.dayPoints(file, "", "ML"), { stat: "ML", home: "HOM" }); assert.match(ml, /Chance HOM wins/); assert.match(ml, /60% → 66%/); assert.doesNotMatch(ml, /undefined|NaN|null/);
  assert.match(draw(P.dayPoints(file, "", "SPREAD"), { stat: "SPREAD", home: "HOM" }), /HOM −5\.5 → HOM −6\.5/);
  // A missing file, player or stat, and one with nothing but gaps, draw nothing.
  for (const p of [P.dayPoints(null, "p", "PTS"), P.dayPoints(file, "q", "PTS"), P.dayPoints(file, "p", "3PM"), P.dayPoints(file, "p", "AST"), P.dayPoints({ v: 1, players: {} }, "p", "PTS")]) assert.equal(draw(p), "");
});

test("books agree: a tag for each state, nothing without one, and a lone book's line ranks below the rest", () => {
  const all = { p: { PTS: ["agree", 20.5, 7, 7, null], REB: ["one", 5.5, 6, 7, "fanduel"], AST: ["split", 3.5, 3, 7, null], "3PM": ["agree", 1.5, 6, 7, null], PRA: ["new", 1, 1, 1, null], BLK: ["one", 1, 1, 2, null] } }, name = k => ({ fanduel: "<FD>" })[k];
  const tag = s => P.agreeTag(P.agreeOf(all, "p", s, name)).replace(/<[^>]*>/g, "");
  assert.deepEqual(["PTS", "3PM", "REB", "AST", "PRA", "BLK", "STL"].map(tag), ["All 7 books agree", "6 of 7 books agree", "&lt;FD&gt; alone is off", "Books are split", "", "", ""]);
  assert.equal(P.agreeTag(P.agreeOf(undefined, "p", "PTS")), ""); assert.equal(P.agreeNote(null), "");
  assert.match(P.agreeNote(P.agreeOf(all, "p", "REB", name)), /6 of 7 books are at 5\.5 right now\. Only &lt;FD&gt;/);
  const prop = (player, stat, theirs) => ({ player, name: player, team: "HOM", stat, line: 5.5, over: .5, books: { fanduel: { open: ["t", 5.5, .5, theirs] } }, open: ["t", 5.5, .5, theirs] });
  const game = { game: "g", kickoff: "2030-01-01T00:00:00Z", home: { abbr: "HOM" }, away: { abbr: "AWY" }, market: {}, props: [prop("p", "REB", .8), prop("p", "PTS", .6), prop("q", "PTS", .55), prop("q", "REB", .52)] }, now = Date.parse("2029-01-01T00:00:00Z");
  const order = g => [...P.openerList([g], "diff", "all", 25, new Set(), now).matchAll(/data-fold="op-g-([^"]*)"/g)].map(m => m[1]);
  assert.deepEqual(order(game), ["p-REB", "q-PTS", "p-PTS", "q-REB"]);
  assert.deepEqual(order({ ...game, agree: all }), ["p-PTS", "q-PTS", "q-REB", "p-REB"]);
  assert.doesNotMatch(P.openerList([game], "diff", "all", 25, new Set(), now), /smAgree|alone is off/);
  assert.match(P.openerList([{ ...game, agree: all }], "diff", "all", 25, new Set(), now), /fold="op-g-p-REB"[\s\S]*Very large gap, check the news<\/span><span class="smAgree one">FanDuel alone is off/);
  // The Board: the row below, and another prop of the same player ahead of it.
  const x = { mean: 66, q: [30, 45, 66, 80, 100], from: 58, n: [40, 60], line: { value: 58.5, over: .6, push: 0, raw: .62, price: [-110, -110] } }, y = { ...x, n: [44, 56] };
  const d = { meta: { game: "g", kickoff: "2030-01-01T00:00:00Z" }, players: [{ id: "a", name: "A", team: "home", p_play: 1, stats: { RUSHY: x, RECY: y } }, { id: "b", name: "B", team: "home", p_play: 1, stats: { RUSHY: y } }] };
  const list = (every, last) => P.against([d], null, new Map(), 0, every, new Map(), last).map(r => r.p.id + r.stat), lone = (g, id, s) => id === "a" && s === "RUSHY";
  assert.equal(list(true)[0], "aRUSHY"); assert.equal(list(true, lone).at(-1), "aRUSHY");
  assert.deepEqual(list(false), ["aRUSHY", "bRUSHY"]); assert.deepEqual(list(false, lone), ["aRECY", "bRUSHY"]);
});

test("an upcoming game's own tabs have addresses, and its first card lists three absences a team", () => {
  for (const tab of ["charts", "box", "play"]) assert.equal(P.readHash(`#sim/g/${tab}`).tab, tab);
  assert.equal(P.readHash("#sim/g/nothing").tab, "game");
  const out = ["A", "B", "C", "D"].map((name, i) => ({ name, team: "away", status: "Out", per_game: 10 + i })), top = P.topOut({ meta: { league: "nba", out, away: {}, home: {} } });
  assert.deepEqual(top.away.list.map(p => p.name), ["D", "C", "B"]);
  assert.equal(top.count, 4); assert.deepEqual(top.home.list, []);
});

test("row layouts: the main site opens the dense table, ?v= picks another, and the work page keeps its own", () => {
  assert.deepEqual(["", "?v=a", "?v=b", "?v=old", "?v=nonsense", "?x=1"].map(q => P.layoutFor(false, q)), ["a", "a", "b", "", "a", "a"]);
  for (const q of ["", "?v=a", "?v=b"]) assert.equal(P.layoutFor(true, q), "");
  // The same openers drawn by a page with the dense table.
  const src = readFileSync(new URL("../../sim-page.js", import.meta.url), "utf8").split("\nif (typeof module")[0], box = { hasAttribute: () => false };
  const page = search => new Function("require", "document", "location", `${src}; return SimPage;`)(p => need(`../../${p}`), { body: box, getElementById: id => id === "simView" ? box : null }, { search, pathname: "/" });
  const entry = (line, theirs, price) => ["t", line, .5, theirs, price, -110];
  const game = { game: "g", kickoff: "2030-01-01T00:00:00Z", home: { abbr: "HOM" }, away: { abbr: "AWY" }, market: {}, agree: { p: { REB: ["split", 5.5, 2, 5, null] } },
    props: [{ player: "p", name: "Pat <X>", team: "HOM", stat: "REB", line: 6.5, over: .5, books: { fanduel: { open: entry(5.5, .8, 120), close: entry(6.5, .5, 105) } }, open: entry(5.5, .8), close: entry(6.5, .5) }] };
  const draw = (q, view) => page(q).openerList([game], view, "all", 25, new Set(), Date.parse("2029-01-01T00:00:00Z")), a = draw("", "diff"), moves = draw("", "moves");
  assert.match(a, /class="lr lrA/); assert.doesNotMatch(a, /opRow|undefined|NaN|<X>/); assert.match(a, /Books are split/); assert.match(a, /Very large gap, check the news/); assert.match(a, /data-bkorder="FanDuel"/); assert.match(a, /\+30%/);
  // Open to close has the opening line and price beside the latest, and the model's price at the line it opened at.
  assert.match(moves, />Opened</); assert.match(moves, /<b>5\.5 \+120<\/b><small>FanDuel/); assert.match(moves, /−400 at 5\.5/); assert.doesNotMatch(moves, /undefined|NaN|null/);
  assert.match(draw("?v=b", "diff"), /class="lr lrB/); assert.match(draw("?v=old", "diff"), /class="opRow"/);
});

test("the closing price card says it is too early until judged", () => {
  const h = { bets: 451, scored: 243, games: 6, need: { games: 100, bets: 1000 }, value: -0.0053, value_range: [-0.0275, 0.0169], look: null, beat: 88, bands: [[0.06, { scored: 300, beat: 70 }], [0.1, { scored: 219, beat: 27 }]] };
  assert.doesNotMatch(P.closingCard({ ...h, beat: undefined }), /beat the final price\./);
  assert.equal(P.closingCard(null), "");
  assert.match(P.closingCard(h), /−0\.5%[\s\S]*88 of 243 beat[\s\S]*243 of 1,000[\s\S]*Too early to judge/);
  assert.match(P.closingCard({ ...h, scored: 0, value: null, value_range: null }), /none scored yet/);
  assert.match(P.closingCard({ ...h, look: { bets: 1000, value: 0.01, value_range: [0.002, 0.018], beats: true } }), /Judged at 1,000 bets:<\/b> the flagged bets beat/);
});
