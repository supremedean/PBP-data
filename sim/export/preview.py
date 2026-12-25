"""Builds one self-contained page showing the simulator tab on sample data, without touching the site.

    python -m sim.export.preview [output.html] [--data folder]
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .sample import OUT

ROOT = Path(__file__).resolve().parents[2]


def lists(files):
    """The saved lists of the Best plays page for the sample games, made the way the live runs make them."""
    from picks import save
    days = {}
    for d in files.values():
        if "players" in d and "margin" in d:
            days.setdefault(save.day_of(d["meta"]["kickoff"]), []).extend(save.listed(d, save.prop_rows(d, {})))
    start = datetime(2000, 1, 1, tzinfo=timezone.utc)
    return {f"../picks/nfl/days/{day}.json": {"schema": 1, "sample": True, "rows": save.day_list([], rows, start)} for day, rows in days.items()}


def build(data):
    css = (ROOT / "template.html").read_text(encoding="utf-8")
    # The site's own colors, so the preview matches it in light and dark.
    light = re.search(r":root\{--pp-bg:#f1f5fb[^}]*\}", css)[0]
    dark = re.search(r'<style id="nightPalette"[^>]*>:root(\{[^}]*\})', css)[1]
    files = {str(p.relative_to(data)).replace("\\", "/"): json.loads(p.read_text(encoding="utf-8")) for p in sorted(data.rglob("*.json"))}
    if not all(f.get("sample") for f in files.values()):
        raise ValueError("the preview is for sample data only")
    files |= lists(files)
    text = json.dumps(files, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Game simulator preview</title>
<meta name="claude:search" content="A preview of an NFL game simulator page on made-up sample data: win probability, score histograms, a drive-by-drive replay on a field graphic, box scores as ranges, player stat charts and a track record.">
<style>{light}:root.afterDark{dark}*{{box-sizing:border-box}}body{{margin:0;background:var(--pp-bg);color:var(--pp-text);font-family:Inter,system-ui,sans-serif;-webkit-text-size-adjust:100%}}
{(ROOT / "sim-page.css").read_text(encoding="utf-8")}</style></head>
<body><main id="simView"></main>
<script>const FILES={text};</script>
<script>{(ROOT / "sim-engine.js").read_text(encoding="utf-8")}</script>
<script>{(ROOT / "sim-page.js").read_text(encoding="utf-8")}</script>
<script>
const night = matchMedia("(prefers-color-scheme:dark)"), theme = () => document.documentElement.classList.toggle("afterDark", document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : night.matches);
theme(); night.addEventListener("change", theme); new MutationObserver(theme).observe(document.documentElement, {{ attributes: true, attributeFilter: ["data-theme"] }});
SimPage.mount(document.getElementById("simView"), {{ load: p => {{ if (!FILES[p]) throw new Error(); return FILES[p]; }}, hash: location.hash, onChange: h => {{ try {{ history.pushState(null, "", h); }} catch {{}} }} }});
addEventListener("popstate", () => SimPage.show(location.hash));
</script></body></html>"""


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default=str(OUT.parent / "preview.html"))
    ap.add_argument("--data", default=str(OUT))
    a = ap.parse_args()
    Path(a.out).write_text(build(Path(a.data)), encoding="utf-8")
    print(a.out)
