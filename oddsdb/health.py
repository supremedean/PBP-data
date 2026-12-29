"""Is collection working? `python -m oddsdb.health [--json] [--home DIR]` reads the database and ends with 1 when something is wrong."""
import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import collect, match, registry, schedule
from . import db as odds

JUMP = 0.25                  # a move in implied chance between two saved prices that is worth a look
QUIET = 3600                 # how often a notification may be shown


def _rows(conn, sql, *args):
    return [dict(r) for r in conn.execute(sql, args)]


def _stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def report(conn, home, config, now=None):
    now = int(time.time() if now is None else now)
    home, day = Path(home), now - 86400
    state = collect.read_json(home / "state.json", {})
    out = {"at": now, "status": state.get("status"), "enabled": config["enabled"], "min_free_gb": config["min_free_gb"], "reserve": config["reserve"]}

    polls = _rows(conn, "SELECT ok, error, ms FROM poll WHERE at > ? AND at <= ?", day, now)
    ms = sorted(p["ms"] for p in polls if p["ok"] and p["ms"] is not None)
    errors = {}
    for p in polls:
        if not p["ok"]:
            errors[p["error"]] = errors.get(p["error"], 0) + 1
    out["requests"] = {"total": len(polls), "failed": sum(errors.values()), "success": round(1 - sum(errors.values()) / len(polls), 4) if polls else None,
                       "errors": errors, "median_ms": ms[len(ms) // 2] if ms else None, "p95_ms": ms[min(len(ms) - 1, int(len(ms) * .95))] if ms else None}
    out["last_good"] = conn.execute("SELECT max(at) FROM poll WHERE ok=1 AND at<=?", (now,)).fetchone()[0]

    # Upcoming games: the ones the source still lists, when the collector has said which those are.
    listed = state.get("listed", {})
    games = [g for g in _rows(conn, "SELECT r.id, r.ref, r.league, r.home, r.away, r.start_at, r.event_id, s.key AS source FROM event_ref r JOIN source s ON s.id = r.source_id WHERE r.start_at > ?", now)
             if g["source"] not in listed or g["ref"] in listed[g["source"]]]
    ids = {g["id"] for g in games}
    out["upcoming"] = len(games)

    main = {g["id"] for g in games if not schedule.light(config, g["league"])}      # a light league's many games would hide a book that has gone quiet
    have_book, have_market = {}, {}
    for r in _rows(conn, """SELECT DISTINCT s.event_ref_id AS id, b.key AS book, m.key AS market FROM selection s JOIN book b ON b.id = s.book_id
            JOIN raw_market w ON w.id = s.raw_market_id JOIN market m ON m.id = w.market_id JOIN event_ref r ON r.id = s.event_ref_id WHERE s.status = 0 AND r.start_at > ?""", now):
        if r["id"] in ids:
            if r["id"] in main:
                have_book.setdefault(r["book"], set()).add(r["id"])
            have_market.setdefault(r["market"], set()).add(r["id"])
    out["books"] = {b: round(len(have_book.get(b, ())) / len(main), 3) if main else None for b in sorted({*config["books"], *have_book})}
    out["markets"] = {m: round(len(v) / len(games), 3) for m, v in sorted(have_market.items())}

    factors, stale, other = state.get("factors", {}), [], schedule.fallback(config)
    for g in games:
        used = config if g["source"] == config["source"] else other
        if used is None:                             # a source the config no longer names
            continue
        if g["league"] not in used["leagues"]:
            continue
        for name, group in schedule.groups_on(used, g["league"]).items():
            found = schedule.band(g["start_at"] - now, group)
            factor = factors.get("light" if schedule.light(used, g["league"]) else str(found and found[0] or 0), 1)
            if not found or factor is None:          # None: a light league with no requests left for its hourly looks
                continue
            expected = found[1] * factor
            last = collect.last_good(conn, g["id"], registry.groups(used["source"])[name][g["league"]], used["books"])
            if last is None or now - last > 2 * expected + 120:
                stale.append({"game": f"{g['away']} at {g['home']}", "group": name, "age": None if last is None else now - last, "expected": round(expected)})
    out["stale"] = stale

    out["unmatched_players"] = match.review(conn)
    out["unmatched_games"] = [f"{g['away']} at {g['home']}" for g in games if g["event_id"] is None and g["league"] not in registry.NO_ROSTERS]
    out["issues"] = {r["kind"]: {"open": r["n"], "times": r["times"]} for r in _rows(conn, "SELECT kind, count(*) AS n, sum(times) AS times FROM issue WHERE done=0 GROUP BY kind")}

    chance = "CASE WHEN {0} > 0 THEN 100.0 / (100 + {0}) ELSE {0} / ({0} - 100.0) END"
    pairs = """WITH t AS (SELECT selection_id, seen_at, line, price, status, lag(line) OVER w AS was_line, lag(price) OVER w AS was_price, lag(status) OVER w AS was_status
        FROM tick WHERE selection_id IN (SELECT id FROM selection WHERE last_at > ?) WINDOW w AS (PARTITION BY selection_id ORDER BY seen_at))"""
    out["moves"] = _rows(conn, pairs + f""" SELECT selection_id, seen_at, was_price, price FROM t WHERE seen_at > ? AND status=0 AND was_status=0 AND price IS NOT NULL
        AND was_price IS NOT NULL AND abs({chance.format('price')} - {chance.format('was_price')}) > {JUMP} ORDER BY seen_at DESC LIMIT 100""", day, day)
    out["duplicates"] = conn.execute(pairs + " SELECT count(*) FROM t WHERE was_status IS NOT NULL AND status IS was_status AND line IS was_line AND price IS was_price", (now - 7 * 86400,)).fetchone()[0]

    mains = {}
    for r in _rows(conn, """SELECT s.event_ref_id, s.book_id, s.raw_market_id, s.player_ref_id, s.team, s.side, s.line, w.name AS market FROM selection s
            JOIN raw_market w ON w.id = s.raw_market_id JOIN event_ref r ON r.id = s.event_ref_id WHERE s.status = 0 AND s.slot = ? AND s.line IS NOT NULL AND r.start_at > ?""", odds.NO_SLOT, now):
        mains.setdefault((r["event_ref_id"], r["book_id"], r["raw_market_id"], r["player_ref_id"], r["team"], r["market"]), {})[r["side"]] = r["line"]
    out["inconsistent"] = [{"game_ref": k[0], "market": k[5], "lines": {s: v / 100 for s, v in sides.items()}} for k, sides in mains.items()
                           if ("over" in sides and "under" in sides and sides["over"] != sides["under"]) or ("home" in sides and "away" in sides and sides["home"] != -sides["away"])]

    size = sum(f.stat().st_size for f in (home / "odds.db", home / "odds.db-wal") if f.exists())
    sizes = sorted(state.get("sizes", {}).items())[-8:]
    days = (datetime.fromisoformat(sizes[-1][0]) - datetime.fromisoformat(sizes[0][0])).days if len(sizes) > 1 else 0
    out["db_bytes"], out["bytes_per_day"] = size, round((sizes[-1][1] - sizes[0][1]) / days) if days else None
    out["disk_free_gb"] = round(shutil.disk_usage(home).free / 1e9, 1)
    month = int(datetime.fromtimestamp(now, timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    named = {c["source"]: c for c in (config, other) if c}
    spent = lambda source, since: conn.execute("SELECT coalesce(sum(p.cost), 0) FROM poll p JOIN source s ON s.id = p.source_id WHERE s.key=? AND p.at>=? AND p.at<=?", (source, since, now)).fetchone()[0]
    left = state.get("left", {})
    out["source"] = config["source"]
    out["source_last_good"] = conn.execute("SELECT max(p.at) FROM poll p JOIN source s ON s.id = p.source_id WHERE s.key=? AND p.ok=1 AND p.at<=?", (config["source"], now)).fetchone()[0]
    out["credits"] = out["today"] = None
    if "the-odds-api" in named:
        out["credits"] = {"left": left.get("the-odds-api"), "spent_this_month": spent("the-odds-api", month)}
        out["reserve"] = named["the-odds-api"]["reserve"]
    if "propline" in named:
        used, size = spent("propline", schedule.day_start(now)), named["propline"]["size"]
        server = left.get("propline") if state.get("left_day", {}).get("propline") == schedule.day_start(now) else None
        out["today"] = {"used": used, "size": size, "reserve": named["propline"]["reserve"], "left": size - used if server is None else min(size - used, server)}

    a = conn.execute("SELECT count(*) AS n, max(written_at) AS written, sum(verified_at IS NULL) AS unverified, min(CASE WHEN verified_at IS NULL THEN written_at END) AS oldest FROM archive").fetchone()
    out["archive"] = {"games": a["n"], "last_written": a["written"], "unverified": a["unverified"] or 0, "oldest_unverified": a["oldest"]}
    target = config.get("backup")                    # where archive.backup puts its dated copies
    copies = [f.stat().st_mtime for f in (Path(target).expanduser() / "db").glob("odds-????-??-??.db")] if target else []
    out["backup"] = {"folder": target, "last": int(max(copies)) if copies else None, "errors": state.get("archive_errors", [])}
    return out


def problems(report):
    """Plain sentences, none when all is well."""
    r, out, now = report, [], report["at"]
    q = r["requests"]
    if r["status"] not in (None, "ok"):
        out.append(f"The collector is waiting: {r['status']}.")
    if r["last_good"] is None:
        out.append("No request has ever worked.")
    elif now - r["last_good"] > 3600 and (r["upcoming"] or q["failed"]):
        out.append(f"The last good request was at {_stamp(r['last_good'])}.")
    if q["total"] >= 5 and q["success"] < 0.9:
        worst = max(q["errors"], key=q["errors"].get)
        out.append(f"{q['failed']} of {q['total']} requests failed in the last day, mostly '{worst}'.")
    if r["stale"]:
        first = r["stale"][0]
        out.append(f"{len(r['stale'])} upcoming game looks are late, such as {first['group']} for {first['game']}.")
    out += [f"{book} has no open price for any upcoming game." for book, share in r["books"].items() if share == 0]
    if r["unmatched_games"]:
        out.append(f"{len(r['unmatched_games'])} upcoming games aren't matched to the site's games, such as {r['unmatched_games'][0]}.")
    if r["unmatched_players"]:
        out.append(f"{len(r['unmatched_players'])} player names are waiting for a match.")
    out += [f"{v['open']} open '{kind}' issues." for kind, v in r["issues"].items()]
    if r["moves"]:
        out.append(f"{len(r['moves'])} prices jumped more than {JUMP:.0%} in implied chance in the last day.")
    if r["inconsistent"]:
        out.append(f"{len(r['inconsistent'])} main markets show different lines on their two sides.")
    if r["duplicates"]:
        out.append(f"{r['duplicates']} saved prices repeat the one before, which should never happen.")
    if r["disk_free_gb"] < r["min_free_gb"]:
        out.append(f"Only {r['disk_free_gb']} GB of disk is free.")
    if r["credits"] and r["credits"]["left"] is not None and r["credits"]["left"] <= r["reserve"]:
        out.append(f"Only {r['credits']['left']} credits are left, which is inside the reserve.")
    if r["today"] and r["today"]["left"] <= r["today"]["reserve"]:
        out.append(f"Only {r['today']['left']} requests are left today, which is inside the reserve. They come back at 00:00 UTC.")
    last = r["source_last_good"]
    if r["last_good"] is not None and r["upcoming"] and (last is None or now - last > 2 * 3600):
        out.append(f"{r['source']} has had no good request " + ("yet." if last is None else f"since {_stamp(last)}."))
    a = r["archive"]
    if a["oldest_unverified"] and now - a["oldest_unverified"] > 2 * 86400:
        out.append(f"{a['unverified']} archived games are still not verified.")
    b = r["backup"]
    if b["folder"] and (b["last"] is None or now - b["last"] > 2 * 86400):
        out.append(f"No backup in {b['folder']} " + ("yet." if b["last"] is None else f"since {_stamp(b['last'])}."))
    if b["errors"]:
        out.append(f"The last daily archive run had {len(b['errors'])} errors, such as: {b['errors'][0]}.")
    return out


def notify(found, home, now, run=subprocess.run, platform=sys.platform):
    """A macOS notification for problems not shown before, at most one an hour. True when one was shown."""
    path = Path(home) / "notified.json"
    seen = collect.read_json(path, {"at": 0, "kinds": []})
    kinds = {re.sub(r"\d[\d.,:-]*", "#", text): text for text in found}
    new = [text for kind, text in kinds.items() if kind not in seen["kinds"]]
    still = [k for k in seen["kinds"] if k in kinds]          # one that goes away may be told again
    if platform != "darwin" or not new or now - seen["at"] < QUIET:
        collect.write_json(path, {"at": seen["at"], "kinds": still})
        return False
    text = new[0] + (f" (and {len(new) - 1} more)" if len(new) > 1 else "")
    script = ["-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Odds collector"', "-e", "end run"]
    try:
        run(["osascript", *script, text], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    collect.write_json(path, {"at": now, "kinds": sorted(kinds)})
    return True


def show(r, found):
    q, c, d = r["requests"], r["credits"], r["today"]
    quota = [f"  requests today       {d['left']} of {d['size']} left, {d['used']} used"] if d else []
    quota += [f"  credits              {c['left']} left, {c['spent_this_month']} spent this month"] if c else []
    growth = "unknown" if r["bytes_per_day"] is None else f"{r['bytes_per_day'] / 1e6:.1f} MB"
    share = lambda d: ", ".join(f"{k} {v:.0%}" for k, v in d.items() if v is not None) or "none"
    lines = [f"Odds collection at {_stamp(r['at'])}: {r['upcoming']} upcoming games",
             f"  requests, last day   {q['total']}, {q['failed']} failed; median {q['median_ms']} ms, p95 {q['p95_ms']} ms",
             f"  books                {share(r['books'])}", f"  markets              {share(r['markets'])}",
             f"  late looks           {len(r['stale'])}", f"  unmatched            {len(r['unmatched_games'])} games, {len(r['unmatched_players'])} players",
             f"  database             {r['db_bytes'] / 1e6:.1f} MB, {growth} a day, {r['disk_free_gb']} GB disk free",
             f"  source               {r['source']}, last good request {_stamp(r['source_last_good']) if r['source_last_good'] else 'none'}", *quota,
             f"  archive              {r['archive']['games']} games, {r['archive']['unverified']} unverified; last backup {_stamp(r['backup']['last']) if r['backup']['last'] else 'none'}", ""]
    return "\n".join(lines + [f"PROBLEM: {p}" for p in found] + ([] if found else ["All well."]))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m oddsdb.health", description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--home", default=str(odds.DEFAULT))
    parser.add_argument("--config")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser()
    path = Path(args.config) if args.config else home / "config.json"
    try:
        if why := collect.unavailable(home):
            raise OSError(why)
        config = collect.settings(path)
        if why := collect.unavailable(home, config["volume"]):
            raise OSError(why)
        conn = odds.connect(home / "odds.db", create=False)
        found_report = report(conn, home, config)
    except (OSError, ValueError, sqlite3.Error) as e:
        found = [f"The database can't be read: {e}."]
        print(json.dumps({"problems": found}) if args.json else f"PROBLEM: {found[0]}")
        return 1
    found = problems(found_report)
    print(json.dumps({**found_report, "problems": found}, indent=1) if args.json else show(found_report, found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
