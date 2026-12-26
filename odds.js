// Every price on the site is written here. A chance that a bet hits shows as American odds, with the percentage small beside it.
var Odds = (() => {
  // "Needs −120 or better" asks for this much profit per $1 staked, if our chance is right. A fair price alone only breaks even.
  const CUSHION = .05;
  const show = v => v == null || !Number.isFinite(v) ? "—" : (v < 0 ? "−" : "+") + Math.abs(Math.round(v)).toLocaleString("en-US");
  const pct = p => p == null || !Number.isFinite(p) ? "—" : p > 0 && p < .01 ? "<1%" : p < 1 && p > .99 ? ">99%" : Math.round(p * 100) + "%";
  // The worst price that still breaks even when a bet wins and loses this often. What is left over is a push, which returns the bet.
  // Rounded toward the better price, so the one shown never loses by our own numbers. Null when it always or never wins.
  function betAt(win, lose) {
    if (!(win > 0 && lose > 0)) return null;
    const need = lose / win * 100, v = need >= 100 ? Math.ceil(need - 1e-9) : -Math.floor(1e4 / need + 1e-9);
    return v === -100 ? 100 : v;
  }
  const fair = (win, lose = 1 - win) => typeof win === "number" ? betAt(win, lose) : null;
  // The worst price that still leaves the cushion.
  const need = (win, lose = 1 - win) => { const live = win + lose, p = win / live; if (!(p > 0 && p < 1)) return null; const get = (1 + CUSHION) / p - 1; return get >= 1 ? Math.ceil(get * 100 - 1e-9) : get > .0001 ? -Math.floor(100 / get + 1e-9) : null; };
  const text = (win, lose) => { const v = fair(win, lose); return v == null ? pct(win) : `${show(v)} (${pct(win)})`; };
  const html = (win, lose) => { const v = fair(win, lose); return v == null ? `<span class="price"><b>${pct(win).replace("<", "&lt;")}</b></span>` : `<span class="price"><b>${show(v)}</b> <small>${pct(win).replace("<", "&lt;").replace(">", "&gt;")}</small></span>`; };
  // Our fair price against the book's, and what we'd need to bet it.
  const edge = (win, book, side = "") => fair(win) == null ? "" : `<span class="edge"><b>Fair${side && " " + side.toLowerCase()} ${show(fair(win))}</b>${book == null ? "" : `, book ${show(book)}`} <small>needs ${show(need(win))} or better</small></span>`;
  // Every market's name, the way DraftKings writes it. SHORT is for table headings and next to a line, as in "62.5 Rec Yds".
  const NAMES = { PASSY: "Pass Yards", CMP: "Completions", ATT: "Pass Attempts", PASSTD: "Pass TDs", INT: "Interceptions", RUSHY: "Rush Yards", RUSH: "Rush Attempts", LONGRUSH: "Longest Rush", RUSHTD: "Rush TDs", RECY: "Receiving Yards", REC: "Receptions", LONGREC: "Longest Reception", RECTD: "Receiving TDs", TD: "Anytime TD", FGM: "FG Made", KPTS: "Kicking Points",
    PTS: "Points", REB: "Rebounds", AST: "Assists", "3PM": "Threes", PRA: "Pts + Reb + Ast", "P+R": "Pts + Reb", "P+A": "Pts + Ast", "R+A": "Reb + Ast", STL: "Steals", BLK: "Blocks", "S+B": "Steals + Blocks", TOV: "Turnovers" };
  const SHORT = { ...NAMES, PASSY: "Pass Yds", ATT: "Pass Att", RUSHY: "Rush Yds", RUSH: "Rush Att", RECY: "Rec Yds", RECTD: "Rec TDs" };
  return { CUSHION, NAMES, SHORT, show, pct, betAt, fair, need, text, html, edge };
})();
if (typeof module !== "undefined") module.exports = Odds;
