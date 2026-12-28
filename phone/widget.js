// The big plays widget for an iPhone's home screen. It runs in the free app Scriptable, and the phone page fills in the two lines below.
// The key can only read the big plays, but keep this copy to yourself.
const SENDER = "__SENDER__", KEY = "__KEY__";
const SITE = "https://supremedean.github.io/PBP-data/";
const ink = Color.dynamic(new Color("#14232a"), new Color("#f2f5f4")), soft = Color.dynamic(new Color("#55656b"), new Color("#a3b2b5")), paper = Color.dynamic(new Color("#ffffff"), new Color("#14232a")), mark = Color.dynamic(new Color("#0f6b5c"), new Color("#6fd3bf"));

async function load() {
  const files = FileManager.local(), saved = files.joinPath(files.cacheDirectory(), "play-by-play-widget.json");
  try {
    const ask = new Request(SENDER + "/widget");
    ask.headers = { Authorization: "Bearer " + KEY }; ask.timeoutInterval = 15;
    const data = await ask.loadJSON();
    if (ask.response.statusCode !== 200) return { plays: [], note: data.error || "The alert sender had a problem." };
    files.writeString(saved, JSON.stringify(data));
    return data;
  } catch {
    // Without a connection the last plays stay up, with their times.
    try { return { ...JSON.parse(files.readString(saved)), old: true }; } catch { return { plays: [], note: "The alert sender didn't answer." }; }
  }
}
const time = at => { const d = new Date(at), f = new DateFormatter(); f.dateFormat = d.toDateString() === new Date().toDateString() ? "h:mm a" : "EEE h:mm a"; return f.string(d); };
function write(box, text, font, color, lines = 1) { const t = box.addText(text); t.font = font; t.textColor = color; t.lineLimit = lines; t.minimumScaleFactor = .85; return t; }

function build(data, size) {
  const w = new ListWidget(), lock = size.startsWith("accessory"), plays = data.plays.slice(0, lock ? 1 : { small: 1, medium: 2, large: 6, extraLarge: 6 }[size] || 2);
  w.url = SITE + "index.html" + (plays[0]?.url || ""); w.refreshAfterDate = new Date(Date.now() + (data.live ? 5 : 20) * 60000);
  if (lock) {
    const p = plays[0];
    if (!p) { write(w, data.note || "No big plays in the last day", Font.systemFont(12), Color.white(), 2); return w; }
    write(w, p.tag, Font.boldSystemFont(13), Color.white()); if (size === "accessoryInline") return w;
    write(w, p.score, Font.systemFont(12), Color.white()); write(w, p.text, Font.systemFont(11), Color.white());
    return w;
  }
  w.backgroundColor = paper; w.setPadding(13, 14, 12, 14);
  const head = w.addStack(); head.centerAlignContent();
  write(head, "Big plays", Font.boldSystemFont(13), mark); head.addSpacer();
  if (size !== "small") write(head, data.old ? "No connection" : data.live ? `${data.live} live game${data.live === 1 ? "" : "s"}` : "No live games", Font.systemFont(11), soft);
  if (!plays.length) { w.addSpacer(); write(w, data.note || "No big plays in the last day.", Font.systemFont(13), soft, 3); }
  for (const p of plays) {
    w.addSpacer(size === "small" ? 6 : 8);
    const row = w.addStack(); row.layoutVertically(); if (size !== "small") row.url = SITE + "index.html" + p.url;
    const top = row.addStack(); top.centerAlignContent();
    write(top, p.tag, Font.boldSystemFont(size === "small" ? 14 : 13), ink, size === "small" ? 2 : 1);
    if (size !== "small") { top.addSpacer(6); write(top, p.score, Font.semiboldSystemFont(12), ink); top.addSpacer(); write(top, time(p.at), Font.systemFont(11), soft); }
    else write(row, p.score, Font.semiboldSystemFont(12), ink);
    write(row, size === "small" ? p.text : `${p.text} (${p.when})`, Font.systemFont(12), soft, size === "small" ? 3 : size === "medium" ? 1 : 2);
  }
  w.addSpacer();
  if (size === "small" && plays[0]) write(w, time(plays[0].at), Font.systemFont(10), soft);
  return w;
}

const data = await load(), widget = build(data, config.widgetFamily || "medium");
if (config.runsInWidget || config.runsInAccessoryWidget) Script.setWidget(widget); else await widget.presentMedium();
Script.complete();
