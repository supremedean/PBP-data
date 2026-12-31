// FanDuel's own price for a same game parlay, from our private relay (phone/sender/sgp.js). Books don't pay same game legs multiplied together.
// The relay's address and passcode are typed once and kept on this device only. Neither is ever in the repo.
var BDSgp = (() => {
  const KEY = "betdesk-sgp";
  const STATS = new Set(["SPREAD", "TOTAL", "ML", "PASSY", "PASSTD", "INT", "CMP", "ATT", "RUSHY", "RUSH", "RECY", "REC",
    "PTS", "REB", "AST", "3PM", "STL", "BLK", "P+R", "P+A", "R+A", "PRA", "S+B"]);      // what the relay can name
  let open = false, busy = false, said = null, got = null;                                // said: {key, text}. got: {key, price, apart, at}
  const kept = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
  const keep = v => { try { localStorage.setItem(KEY, JSON.stringify(v)); } catch {} };
  const key = slip => JSON.stringify(slip.map(l => [l.mid, l.side, l.line]));
  const fits = legs => legs.length >= 2 && legs.length <= 10 && legs.every(x => x.m.gid === legs[0].m.gid && STATS.has(x.m.code));

  // What the relay is asked: the game, and each pick in its own words. A spread's line here is the home team's.
  function ask(legs) {
    const g = BD.game(legs[0].m.gid);
    return { league: g.lg, home: g.home.name, away: g.away.name, kickoff: g.kick, legs: legs.map(({ m, l }) => {
      if (m.code === "SPREAD" || m.code === "ML") return { stat: m.code, side: g[l.side ? "away" : "home"].name, line: m.code === "ML" ? null : l.side ? -l.line : l.line };
      return { stat: m.code, side: l.side ? "under" : "over", line: l.line, ...(m.kind === "player" ? { player: m.who } : {}) };
    }) };
  }

  function address(text) {
    try { const u = new URL(/^https?:/i.test(text) ? text : "https://" + text); return u.protocol === "https:" && u.hostname.endsWith(".workers.dev") ? u.origin : null; } catch { return null; }
  }

  // legs: the slip's figures. filled: the key of the slip whose parlay box now holds FanDuel's price.
  function html(legs, slip, filled) {
    if (!fits(legs)) return "";
    const k = key(slip), mine = got && got.key === k && filled === k ? got : null, set = kept(), form = open || !set.url || !set.code ? open : false;
    const when = mine?.at ? " at " + new Date(mine.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) : "";
    return `<div class="together"><h3>FanDuel's own price</h3>
      ${mine ? `<p class="note" role="status">FanDuel offered <b class="num">${BD.show(mine.price)}</b>${when}, filled in above.${mine.apart == null ? "" : ` Priced as if unrelated, these legs would pay ${BD.show(mine.apart)} there.`}</p>` : ""}
      ${said?.key === k ? `<p class="warn" role="alert">${BD.esc(said.text)}</p>` : ""}
      ${form ? `<div class="fields"><label class="field"><span>Link address</span><input id="sgpUrl" type="url" autocapitalize="none" autocomplete="off" placeholder="name.account.workers.dev" value="${BD.esc(set.url || "")}"></label>
        <label class="field"><span>Passcode</span><input id="sgpCode" type="password" autocomplete="off"></label></div><p class="note">Private: kept on this device only. Your picks are sent to the link when you ask.</p>` : ""}
      <div class="row"><button type="button" class="btn ghost sm" data-fanduel ${busy ? "disabled" : ""}>${busy ? "Asking FanDuel…" : mine ? "Ask again" : "Get FanDuel's price"}</button>
      ${set.url && !form ? `<button type="button" class="btn ghost sm" data-fanduel-change>Change code</button>` : ""}</div></div>`;
  }

  const change = draw => { open = true; said = null; draw(); };

  // Reads the form if it is open, asks, and hands the price to `use` unless the slip changed while it waited.
  async function press(legs, now, root, draw, use) {
    const k = key(now()), set = kept(), url = root.querySelector("#sgpUrl"), code = root.querySelector("#sgpCode");
    const fail = text => { said = { key: k, text }; draw(); };
    if (url) {
      const u = address(url.value.trim()), c = code.value.trim() || set.code;
      if (!u || !c) return fail("Type the link's address (it ends in workers.dev) and your passcode.");
      keep({ url: u, code: c }); open = false;
    } else if (!set.url || !set.code) { open = true; said = null; return draw(); }
    const { url: to, code: pass } = kept(), body = ask(legs);
    busy = true; said = null; got = null; draw();
    let answer, status;
    try {
      const res = await fetch(to + "/sgp", { method: "POST", headers: { "content-type": "application/json", authorization: "Bearer " + pass }, body: JSON.stringify(body), signal: AbortSignal.timeout(45000) });
      status = res.status; answer = await res.json();
    } catch { busy = false; return fail("The price link didn't answer. Check the address, or try again."); }
    busy = false;
    if (status === 401) { open = true; keep({ url: to }); }
    if (status !== 200 || !Number.isFinite(answer.price)) return fail(answer.error || "No price came back.");
    if (key(now()) !== k) return draw();
    got = { key: k, price: answer.price, apart: answer.apart, at: answer.at };
    use(answer.price, k);
  }
  const answer = slip => got && got.key === key(slip) ? got : null;   // FanDuel's last answer, if it was for this slip
  return { key, html, press, change, answer };
})();
