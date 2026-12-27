import zlib from "node:zlib";

// A small report laid out like the real one: words at fixed places, one compressed stream a page.
const X = { day: 23, time: 119, matchup: 200, team: 264, name: 425, status: 586, reason: 666 };
const HEAD = [[23, 115, "Game"], [53, 115, "Date"], [119, 115, "Game"], [149, 115, "Time"], [200, 115, "Matchup"], [264, 115, "Team"], [425, 115, "Player"], [457, 115, "Name"], [586, 115, "Current"], [624, 115, "Status"], [666, 115, "Reason"]];
export function pdf(title, pages) {
  const parts = [Buffer.from("%PDF-1.4\n")];
  pages.forEach((rows, n) => {
    const put = [...title.split(" ").map((t, i) => [289 + i * 60, 62, t]), ...(n ? [] : HEAD), [398, 545, "Page"], [420, 545, String(n + 1)], [428, 545, "of"], [438, 545, String(pages.length)]];
    for (const [y, cells] of rows) for (const [c, text] of Object.entries(cells)) text.split(" ").forEach((t, i) => put.push([X[c] + i * 9, y, t]));
    const esc = t => t.replace(/[\\()]/g, "\\$&");
    const body = zlib.deflateSync(Buffer.from(put.map(([x, y, t]) => `BT\n/F1 -10 Tf\n${x}.1 ${y}.5 Td (${esc(t)}) Tj\nET`).join("\n"), "latin1"));
    parts.push(Buffer.from(`${n + 5} 0 obj\n<</Length ${body.length}>>\nstream\r\n`), body, Buffer.from("\r\nendstream\nendobj\n"));
  });
  return Buffer.concat(parts);
}
