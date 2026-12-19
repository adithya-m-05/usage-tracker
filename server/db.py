"""SQLite storage, schema init, and Chrome/app overlap math."""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
DB_PATH = Path(os.environ.get("USAGE_TRACKER_DB", DATA_DIR / "usage.db"))

DEFAULT_CATEGORIES = [
    ("Deep Work", "#5B8DEF"),
    ("Browsing", "#D9A14A"),
    ("Entertainment", "#D46A6A"),
    ("Communication", "#4FB08C"),
    ("Uncategorized", "#7C828D"),
]

DEFAULT_MAPPINGS = [
    ("Code.exe", "app", "Deep Work"),
    ("Cursor.exe", "app", "Deep Work"),
    ("WindowsTerminal.exe", "app", "Deep Work"),
    ("wt.exe", "app", "Deep Work"),
    ("powershell.exe", "app", "Deep Work"),
    ("pwsh.exe", "app", "Deep Work"),
    ("pycharm64.exe", "app", "Deep Work"),
    ("idea64.exe", "app", "Deep Work"),
    ("Figma.exe", "app", "Deep Work"),
    ("Obsidian.exe", "app", "Deep Work"),
    ("Notion.exe", "app", "Deep Work"),
    ("Slack.exe", "app", "Communication"),
    ("Discord.exe", "app", "Communication"),
    ("Teams.exe", "app", "Communication"),
    ("ms-teams.exe", "app", "Communication"),
    ("Telegram.exe", "app", "Communication"),
    ("WhatsApp.exe", "app", "Communication"),
    ("chrome.exe", "app", "Browsing"),
    ("Spotify.exe", "app", "Entertainment"),
    ("vlc.exe", "app", "Entertainment"),
    ("github.com", "domain", "Deep Work"),
    ("leetcode.com", "domain", "Deep Work"),
    ("stackoverflow.com", "domain", "Deep Work"),
    ("docs.python.org", "domain", "Deep Work"),
    ("developer.mozilla.org", "domain", "Deep Work"),
    ("linear.app", "domain", "Deep Work"),
    ("figma.com", "domain", "Deep Work"),
    ("localhost", "domain", "Deep Work"),
    ("youtube.com", "domain", "Entertainment"),
    ("netflix.com", "domain", "Entertainment"),
    ("twitch.tv", "domain", "Entertainment"),
    ("reddit.com", "domain", "Entertainment"),
    ("x.com", "domain", "Entertainment"),
    ("twitter.com", "domain", "Entertainment"),
    ("instagram.com", "domain", "Entertainment"),
    ("gmail.com", "domain", "Communication"),
    ("mail.google.com", "domain", "Communication"),
    ("slack.com", "domain", "Communication"),
    ("teams.microsoft.com", "domain", "Communication"),
    ("discord.com", "domain", "Communication"),
    ("news.ycombinator.com", "domain", "Browsing"),
    ("google.com", "domain", "Browsing"),
    ("wikipedia.org", "domain", "Browsing"),
    ("medium.com", "domain", "Browsing"),
]

CHROME_EXECUTABLES = {"chrome.exe", "google chrome"}
PRODUCTIVE_CATEGORIES = {"Deep Work"}
DISTRACTING_CATEGORIES = {"Entertainment"}
SELF_ORIGINS = {"http://127.0.0.1:8765", "http://localhost:8765"}
SELF_HOSTS = {"127.0.0.1", "localhost"}
SELF_APP_TITLE_PREFIX = "screen time — local usage tracker"
_HEARTBEAT_LOCK = threading.Lock()


def is_self_web_entry(domain: str, url_origin: str = "", page_title: str = "") -> bool:
    """Return True if a web entry points to this local Screen Time dashboard."""
    origin = (url_origin or "").strip().lower().rstrip("/")
    if origin in SELF_ORIGINS:
        return True
    dom = (domain or "").strip().lower()
    if dom in SELF_HOSTS and "screen time" in (page_title or "").lower():
        return True
    return False


def is_self_app_entry(app_name: str, window_title: str = "") -> bool:
    """Return True if an app row is the standalone Screen Time dashboard window."""
    if not is_chrome_app(app_name):
        return False
    return (window_title or "").strip().lower().startswith(SELF_APP_TITLE_PREFIX)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS app_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_name TEXT NOT NULL,
    display_name TEXT NOT NULL,
    window_title TEXT NOT NULL DEFAULT '',
    start_ts REAL NOT NULL,
    end_ts REAL NOT NULL,
    duration_sec REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS web_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    page_title TEXT NOT NULL DEFAULT '',
    url_origin TEXT NOT NULL DEFAULT '',
    start_ts REAL NOT NULL,
    end_ts REAL NOT NULL,
    duration_sec REAL NOT NULL,
    is_incognito INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color_hex TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_category_map (
    identifier TEXT PRIMARY KEY,
    type TEXT NOT NULL CHECK (type IN ('app', 'domain')),
    category_id INTEGER NOT NULL,
    FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tracker_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_app_sessions_start ON app_sessions(start_ts);
CREATE INDEX IF NOT EXISTS idx_app_sessions_end ON app_sessions(end_ts);
CREATE INDEX IF NOT EXISTS idx_web_sessions_start ON web_sessions(start_ts);
CREATE INDEX IF NOT EXISTS idx_web_sessions_end ON web_sessions(end_ts);
"""


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA cache_size=-4000;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Seed default categories only if empty so user edits/deletions persist.
        cat_count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
        if cat_count == 0:
            conn.executemany(
                "INSERT INTO categories (name, color_hex) VALUES (?, ?)",
                DEFAULT_CATEGORIES,
            )
            cat_ids = {
                row["name"]: row["id"]
                for row in conn.execute("SELECT id, name FROM categories").fetchall()
            }
            for identifier, mtype, cname in DEFAULT_MAPPINGS:
                cid = cat_ids.get(cname)
                if cid is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO app_category_map (identifier, type, category_id) VALUES (?, ?, ?)",
                        (identifier.lower(), mtype, cid),
                    )
        # Ensure Uncategorized always exists as fallback.
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, color_hex) VALUES (?, ?)",
            ("Uncategorized", "#7C828D"),
        )
        conn.execute(
            "INSERT OR IGNORE INTO tracker_state (key, value) VALUES ('paused', '0')"
        )


def get_state(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM tracker_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO tracker_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def date_range_bounds(date_str: str | None, range_type: str = "day") -> tuple[float, float, dt.date, dt.date]:
    if date_str:
        target = dt.date.fromisoformat(date_str)
    else:
        target = dt.date.today()

    if range_type == "week":
        start_date = target - dt.timedelta(days=6)
        end_date = target
    else:
        start_date = target
        end_date = target

    start_dt = dt.datetime.combine(start_date, dt.time.min).astimezone()
    end_dt = dt.datetime.combine(end_date + dt.timedelta(days=1), dt.time.min).astimezone()
    return start_dt.timestamp(), end_dt.timestamp(), start_date, end_date


def merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted((s, e) for s, e in intervals if e > s)
    if not ordered:
        return []
    merged: list[list[float]] = [[ordered[0][0], ordered[0][1]]]
    for s, e in ordered[1:]:
        if s <= merged[-1][1]:
            if e > merged[-1][1]:
                merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(a, b) for a, b in merged]


def intersect_intervals(
    a_list: list[tuple[float, float]], b_list: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """Two-pointer intersection of two sorted, disjoint interval lists."""
    out: list[tuple[float, float]] = []
    i = 0
    j = 0
    while i < len(a_list) and j < len(b_list):
        s = max(a_list[i][0], b_list[j][0])
        e = min(a_list[i][1], b_list[j][1])
        if e > s:
            out.append((s, e))
        if a_list[i][1] < b_list[j][1]:
            i += 1
        else:
            j += 1
    return out


def total_length(intervals: list[tuple[float, float]]) -> float:
    return sum(e - s for s, e in intervals if e > s)


def _fetch_categories_and_maps(
    conn: sqlite3.Connection,
) -> tuple[dict[int, dict[str, Any]], dict[tuple[str, str], dict[str, Any]], dict[str, Any]]:
    cats = {}
    uncategorized = {"id": None, "name": "Uncategorized", "color_hex": "#7C828D"}
    for row in conn.execute("SELECT id, name, color_hex FROM categories ORDER BY id").fetchall():
        entry = {"id": row["id"], "name": row["name"], "color_hex": row["color_hex"]}
        cats[row["id"]] = entry
        if row["name"].lower() == "uncategorized":
            uncategorized = entry

    mappings: dict[tuple[str, str], dict[str, Any]] = {}
    for row in conn.execute(
        "SELECT identifier, type, category_id FROM app_category_map"
    ).fetchall():
        cat = cats.get(row["category_id"])
        if cat:
            mappings[(row["type"], row["identifier"].lower())] = cat
    return cats, mappings, uncategorized


def _lookup_category(
    identifier: str,
    mtype: str,
    mappings: dict[tuple[str, str], dict[str, Any]],
    fallback: dict[str, Any],
) -> dict[str, Any]:
    return mappings.get((mtype, identifier.lower()), fallback)


def _fetch_clipped_sessions(
    conn: sqlite3.Connection, start_ts: float, end_ts: float
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    app_rows = conn.execute(
        "SELECT id, app_name, display_name, window_title, start_ts, end_ts "
        "FROM app_sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
        (start_ts, end_ts),
    ).fetchall()
    web_rows = conn.execute(
        "SELECT id, domain, page_title, url_origin, start_ts, end_ts, is_incognito "
        "FROM web_sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
        (start_ts, end_ts),
    ).fetchall()

    apps = []
    for r in app_rows:
        if is_self_app_entry(r["app_name"], r["window_title"]):
            continue
        s = max(r["start_ts"], start_ts)
        e = min(r["end_ts"], end_ts)
        if e > s:
            apps.append(
                {
                    "id": r["id"],
                    "app_name": r["app_name"],
                    "display_name": r["display_name"],
                    "window_title": r["window_title"],
                    "start_ts": s,
                    "end_ts": e,
                }
            )

    webs = []
    for r in web_rows:
        if is_self_web_entry(r["domain"], r["url_origin"], r["page_title"]):
            continue
        s = max(r["start_ts"], start_ts)
        e = min(r["end_ts"], end_ts)
        if e > s:
            webs.append(
                {
                    "id": r["id"],
                    "domain": r["domain"],
                    "page_title": r["page_title"],
                    "url_origin": r["url_origin"],
                    "start_ts": s,
                    "end_ts": e,
                    "is_incognito": r["is_incognito"],
                }
            )
    return apps, webs


def is_chrome_app(app_name: str) -> bool:
    return app_name.lower() in CHROME_EXECUTABLES


def compute_idle_breaks(app_intervals: list[tuple[float, float]]) -> dict[str, Any]:
    """Compute gaps >= 3 minutes between active app sessions within the day span."""
    merged = merge_intervals(app_intervals)
    if len(merged) < 2:
        return {"idle_sec": 0.0, "break_count": 0, "first_active_ts": merged[0][0] if merged else None, "last_active_ts": merged[-1][1] if merged else None}
    idle_sec = 0.0
    breaks = 0
    for prev, curr in zip(merged, merged[1:]):
        gap = curr[0] - prev[1]
        if gap >= 180.0:
            idle_sec += gap
            breaks += 1
    return {
        "idle_sec": round(idle_sec, 1),
        "break_count": breaks,
        "first_active_ts": merged[0][0],
        "last_active_ts": merged[-1][1],
    }


def compute_chrome_domain_overlap(
    chrome_intervals: list[tuple[float, float]],
    web_sessions: list[dict[str, Any]],
) -> tuple[dict[str, float], float, list[tuple[float, float]]]:
    """Return (domain -> overlap_sec, unassigned_sec, covered_intervals)."""
    merged_chrome = merge_intervals(chrome_intervals)
    total_chrome = total_length(merged_chrome)
    if total_chrome <= 0:
        return {}, 0.0, []

    by_domain: dict[str, list[tuple[float, float]]] = {}
    all_web_clipped: list[tuple[float, float]] = []
    for w in web_sessions:
        by_domain.setdefault(w["domain"], []).append((w["start_ts"], w["end_ts"]))

    domain_durations: dict[str, float] = {}
    for domain, raw_intervals in by_domain.items():
        merged_w = merge_intervals(raw_intervals)
        hits = intersect_intervals(merged_chrome, merged_w)
        dur = total_length(hits)
        if dur > 0.01:
            domain_durations[domain] = dur
            all_web_clipped.extend(hits)

    covered = merge_intervals(all_web_clipped)
    covered_sec = total_length(covered)
    unassigned_sec = max(0.0, total_chrome - covered_sec)
    return domain_durations, unassigned_sec, covered


def get_breakdown(conn: sqlite3.Connection, date_str: str | None, range_type: str = "day") -> dict[str, Any]:
    start_ts, end_ts, start_date, end_date = date_range_bounds(date_str, range_type)
    _, mappings, uncategorized = _fetch_categories_and_maps(conn)
    apps, webs = _fetch_clipped_sessions(conn, start_ts, end_ts)

    app_intervals_by_key: dict[str, list[tuple[float, float]]] = {}
    display_by_key: dict[str, str] = {}
    chrome_intervals: list[tuple[float, float]] = []

    for a in apps:
        key = a["app_name"]
        app_intervals_by_key.setdefault(key, []).append((a["start_ts"], a["end_ts"]))
        display_by_key[key] = a["display_name"]
        if is_chrome_app(key):
            chrome_intervals.append((a["start_ts"], a["end_ts"]))

    domain_durations, unassigned_chrome_sec, _ = compute_chrome_domain_overlap(
        chrome_intervals, webs
    )
    total_chrome_sec = total_length(merge_intervals(chrome_intervals))

    domain_items = []
    for domain, dur in sorted(domain_durations.items(), key=lambda x: -x[1]):
        cat = _lookup_category(domain, "domain", mappings, uncategorized)
        domain_items.append(
            {
                "domain": domain,
                "duration_sec": round(dur, 1),
                "pct_of_chrome": round((dur / total_chrome_sec * 100.0) if total_chrome_sec > 0 else 0.0, 1),
                "category": cat,
                "is_unassigned": False,
            }
        )

    if unassigned_chrome_sec >= 1.0:
        domain_items.append(
            {
                "domain": "Other / Unassigned Chrome",
                "duration_sec": round(unassigned_chrome_sec, 1),
                "pct_of_chrome": round((unassigned_chrome_sec / total_chrome_sec * 100.0) if total_chrome_sec > 0 else 0.0, 1),
                "category": uncategorized,
                "is_unassigned": True,
            }
        )

    app_items = []
    all_total = 0.0
    for key, intervals in app_intervals_by_key.items():
        dur = total_length(merge_intervals(intervals))
        if dur < 0.5:
            continue
        all_total += dur
        cat = _lookup_category(key, "app", mappings, uncategorized)
        is_chrome = is_chrome_app(key)
        item: dict[str, Any] = {
            "app_name": key,
            "display_name": display_by_key[key],
            "duration_sec": round(dur, 1),
            "category": cat,
            "is_chrome": is_chrome,
        }
        if is_chrome:
            item["domains"] = domain_items
        app_items.append(item)

    app_items.sort(key=lambda x: -x["duration_sec"])
    for item in app_items:
        item["pct"] = round((item["duration_sec"] / all_total * 100.0) if all_total > 0 else 0.0, 1)

    for d in domain_items:
        d["pct_total"] = round((d["duration_sec"] / all_total * 100.0) if all_total > 0 else 0.0, 1)

    return {
        "date": (date_str or dt.date.today().isoformat()),
        "range": range_type,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total_sec": round(all_total, 1),
        "chrome_total_sec": round(total_chrome_sec, 1),
        "apps": app_items,
        "domains": domain_items,
    }


def _category_totals_from_sessions(
    apps: list[dict[str, Any]],
    webs: list[dict[str, Any]],
    mappings: dict[tuple[str, str], dict[str, Any]],
    uncategorized: dict[str, Any],
) -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    """Attribute non-Chrome app time to app category and Chrome time to domain category."""
    cat_totals: dict[str, float] = {}
    cat_meta: dict[str, dict[str, Any]] = {}
    chrome_intervals: list[tuple[float, float]] = []
    non_chrome_by_app: dict[str, list[tuple[float, float]]] = {}

    for a in apps:
        if is_chrome_app(a["app_name"]):
            chrome_intervals.append((a["start_ts"], a["end_ts"]))
        else:
            non_chrome_by_app.setdefault(a["app_name"], []).append((a["start_ts"], a["end_ts"]))

    for app_name, intervals in non_chrome_by_app.items():
        dur = total_length(merge_intervals(intervals))
        if dur <= 0:
            continue
        cat = _lookup_category(app_name, "app", mappings, uncategorized)
        cat_totals[cat["name"]] = cat_totals.get(cat["name"], 0.0) + dur
        cat_meta[cat["name"]] = cat

    domain_durations, unassigned_sec, _ = compute_chrome_domain_overlap(chrome_intervals, webs)
    for domain, dur in domain_durations.items():
        cat = _lookup_category(domain, "domain", mappings, uncategorized)
        cat_totals[cat["name"]] = cat_totals.get(cat["name"], 0.0) + dur
        cat_meta[cat["name"]] = cat

    if unassigned_sec > 0.01:
        browsing = _lookup_category("chrome.exe", "app", mappings, uncategorized)
        cat_totals[browsing["name"]] = cat_totals.get(browsing["name"], 0.0) + unassigned_sec
        cat_meta[browsing["name"]] = browsing

    return cat_totals, cat_meta


def get_timeline(conn: sqlite3.Connection, date_str: str | None) -> dict[str, Any]:
    start_ts, end_ts, start_date, _ = date_range_bounds(date_str, "day")
    _, mappings, uncategorized = _fetch_categories_and_maps(conn)
    apps, webs = _fetch_clipped_sessions(conn, start_ts, end_ts)

    # Pre-split hourly buckets so DST / local midnight works cleanly.
    hours: list[dict[str, Any]] = []
    for h in range(24):
        b_start = (dt.datetime.combine(start_date, dt.time(h, 0)).astimezone()).timestamp()
        b_end = (
            dt.datetime.combine(start_date + dt.timedelta(days=1), dt.time.min).astimezone().timestamp()
            if h == 23
            else (dt.datetime.combine(start_date, dt.time(h + 1, 0)).astimezone()).timestamp()
        )
        b_apps = [
            {**a, "start_ts": max(a["start_ts"], b_start), "end_ts": min(a["end_ts"], b_end)}
            for a in apps
            if a["end_ts"] > b_start and a["start_ts"] < b_end
        ]
        b_webs = [
            {**w, "start_ts": max(w["start_ts"], b_start), "end_ts": min(w["end_ts"], b_end)}
            for w in webs
            if w["end_ts"] > b_start and w["start_ts"] < b_end
        ]

        cat_totals, cat_meta = _category_totals_from_sessions(b_apps, b_webs, mappings, uncategorized)
        total_sec = sum(cat_totals.values())

        # Determine top app and top domain in this hour for crisp tooltip.
        app_totals: dict[str, tuple[str, float]] = {}
        chrome_iv: list[tuple[float, float]] = []
        for a in b_apps:
            dur = a["end_ts"] - a["start_ts"]
            prev = app_totals.get(a["app_name"], (a["display_name"], 0.0))
            app_totals[a["app_name"]] = (prev[0], prev[1] + dur)
            if is_chrome_app(a["app_name"]):
                chrome_iv.append((a["start_ts"], a["end_ts"]))

        top_app = None
        if app_totals:
            best_name, (best_disp, best_dur) = max(app_totals.items(), key=lambda x: x[1][1])
            top_app = {"app_name": best_name, "display_name": best_disp, "duration_sec": round(best_dur, 1)}

        dom_durs, _, _ = compute_chrome_domain_overlap(chrome_iv, b_webs)
        top_domain = None
        if dom_durs:
            bd, bdur = max(dom_durs.items(), key=lambda x: x[1])
            top_domain = {"domain": bd, "duration_sec": round(bdur, 1)}

        segments = [
            {
                "category": cname,
                "color_hex": cat_meta[cname]["color_hex"],
                "duration_sec": round(dur, 1),
            }
            for cname, dur in sorted(cat_totals.items(), key=lambda x: -x[1])
            if dur >= 0.5
        ]

        hours.append(
            {
                "hour": h,
                "label": f"{h:02d}:00",
                "total_sec": round(total_sec, 1),
                "segments": segments,
                "top_app": top_app,
                "top_domain": top_domain,
            }
        )

    peak = max(hours, key=lambda x: x["total_sec"]) if hours else None
    return {
        "date": start_date.isoformat(),
        "peak_hour": peak["hour"] if peak and peak["total_sec"] > 0 else None,
        "peak_hour_label": peak["label"] if peak and peak["total_sec"] > 0 else None,
        "peak_hour_sec": peak["total_sec"] if peak else 0.0,
        "hours": hours,
    }


def get_overview(conn: sqlite3.Connection, date_str: str | None, range_type: str = "day") -> dict[str, Any]:
    start_ts, end_ts, start_date, end_date = date_range_bounds(date_str, range_type)
    _, mappings, uncategorized = _fetch_categories_and_maps(conn)
    apps, webs = _fetch_clipped_sessions(conn, start_ts, end_ts)

    # Compute app & domain breakdown directly from already-fetched sessions.
    app_intervals_by_key: dict[str, list[tuple[float, float]]] = {}
    display_by_key: dict[str, str] = {}
    chrome_intervals: list[tuple[float, float]] = []
    for a in apps:
        key = a["app_name"]
        app_intervals_by_key.setdefault(key, []).append((a["start_ts"], a["end_ts"]))
        display_by_key[key] = a["display_name"]
        if is_chrome_app(key):
            chrome_intervals.append((a["start_ts"], a["end_ts"]))

    total_sec = 0.0
    top_app_raw = None
    for key, ivs in app_intervals_by_key.items():
        dur = total_length(merge_intervals(ivs))
        if dur < 0.5:
            continue
        total_sec += dur
        if top_app_raw is None or dur > top_app_raw[2]:
            top_app_raw = (key, display_by_key[key], dur)
    total_sec = round(total_sec, 1)

    total_chrome_sec = total_length(merge_intervals(chrome_intervals))
    domain_durations, _, _ = compute_chrome_domain_overlap(chrome_intervals, webs)
    top_domain = None
    if domain_durations:
        bd, bdur = max(domain_durations.items(), key=lambda x: x[1])
        top_domain = {
            "domain": bd,
            "duration_sec": round(bdur, 1),
            "pct_of_chrome": round((bdur / total_chrome_sec * 100.0) if total_chrome_sec > 0 else 0.0, 1),
            "category": _lookup_category(bd, "domain", mappings, uncategorized),
        }

    cat_totals, cat_meta = _category_totals_from_sessions(apps, webs, mappings, uncategorized)
    productive_sec = sum(dur for name, dur in cat_totals.items() if name in PRODUCTIVE_CATEGORIES)
    distracting_sec = sum(dur for name, dur in cat_totals.items() if name in DISTRACTING_CATEGORIES)
    focus_pct = round((productive_sec / total_sec * 100.0) if total_sec > 0 else 0.0, 1)
    distraction_pct = round((distracting_sec / total_sec * 100.0) if total_sec > 0 else 0.0, 1)

    # Idle/breaks computed per day so multi-day overnight gaps aren't counted as breaks.
    idle_sec = 0.0
    break_count = 0
    cursor = start_date
    while cursor <= end_date:
        ds, de, _, _ = date_range_bounds(cursor.isoformat(), "day")
        day_ivs = [
            (max(a["start_ts"], ds), min(a["end_ts"], de))
            for a in apps
            if a["end_ts"] > ds and a["start_ts"] < de
        ]
        ib = compute_idle_breaks(day_ivs)
        idle_sec += ib["idle_sec"]
        break_count += ib["break_count"]
        cursor += dt.timedelta(days=1)

    peak_hour_label = None
    peak_hour_sec = 0.0
    if range_type == "day" and apps:
        best_h = None
        for h in range(24):
            b_start = dt.datetime.combine(start_date, dt.time(h, 0)).astimezone().timestamp()
            b_end = (
                dt.datetime.combine(start_date + dt.timedelta(days=1), dt.time.min).astimezone().timestamp()
                if h == 23
                else dt.datetime.combine(start_date, dt.time(h + 1, 0)).astimezone().timestamp()
            )
            h_ivs = [(max(a["start_ts"], b_start), min(a["end_ts"], b_end)) for a in apps if a["end_ts"] > b_start and a["start_ts"] < b_end]
            h_dur = total_length(merge_intervals(h_ivs))
            if h_dur > peak_hour_sec:
                peak_hour_sec = h_dur
                best_h = h
        if best_h is not None and peak_hour_sec > 0:
            peak_hour_label = f"{best_h:02d}:00"

    top_app = (
        {
            "app_name": top_app_raw[0],
            "display_name": top_app_raw[1],
            "duration_sec": round(top_app_raw[2], 1),
            "pct": round((top_app_raw[2] / total_sec * 100.0) if total_sec > 0 else 0.0, 1),
        }
        if top_app_raw
        else None
    )

    categories_summary = [
        {
            "name": name,
            "color_hex": cat_meta[name]["color_hex"],
            "duration_sec": round(dur, 1),
            "pct": round((dur / total_sec * 100.0) if total_sec > 0 else 0.0, 1),
        }
        for name, dur in sorted(cat_totals.items(), key=lambda x: -x[1])
        if dur >= 0.5
    ]

    return {
        "date": (date_str or dt.date.today().isoformat()),
        "range": range_type,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "total_sec": total_sec,
        "productive_sec": round(productive_sec, 1),
        "distracting_sec": round(distracting_sec, 1),
        "focus_pct": focus_pct,
        "distraction_pct": distraction_pct,
        "peak_hour_label": peak_hour_label,
        "peak_hour_sec": round(peak_hour_sec, 1),
        "top_app": top_app,
        "top_domain": top_domain,
        "idle_sec": round(idle_sec, 1),
        "break_count": break_count,
        "categories": categories_summary,
    }


def record_browser_heartbeat(
    conn: sqlite3.Connection,
    *,
    domain: str,
    page_title: str = "",
    url_origin: str = "",
    timestamp: float | None = None,
    is_incognito: bool = False,
    active: bool = True,
    is_media_active: bool = False,
    merge_gap_sec: float = 45.0,
) -> dict[str, Any]:
    with _HEARTBEAT_LOCK:
        now = float(timestamp if timestamp is not None else time.time())
        set_state(conn, "extension_heartbeat_ts", f"{now:.3f}")

        if get_state(conn, "paused", "0") == "1" or not active:
            set_state(conn, "web_session_broken", "1")
            set_state(conn, "extension_media_active", "0")
            set_state(conn, "extension_last_media_ts", "0")
            conn.commit()
            return {"status": "ignored", "paused": get_state(conn, "paused", "0") == "1", "active": active}

        if not is_incognito and is_self_web_entry(domain, url_origin, page_title):
            set_state(conn, "web_session_broken", "1")
            set_state(conn, "extension_media_active", "0")
            set_state(conn, "extension_last_media_ts", "0")
            conn.commit()
            return {"status": "ignored_self"}

        set_state(conn, "extension_media_active", "1" if is_media_active else "0")
        if is_media_active:
            set_state(conn, "extension_last_media_ts", f"{now:.3f}")

        raw_domain = (domain or "").strip()
        if raw_domain.lower() in {"browser internal", "newtab", ""}:
            clean_domain = "Browser Internal"
        else:
            clean_domain = raw_domain.lower()
            if clean_domain.startswith("www."):
                clean_domain = clean_domain[4:]

        if is_incognito:
            clean_domain = "Incognito"
            clean_title = "Incognito"
            clean_origin = ""
            inc_flag = 1
        else:
            clean_title = (page_title or "")[:200]
            clean_origin = (url_origin or "")[:120]
            inc_flag = 0

        set_state(conn, "last_domain", clean_domain)
        broken = get_state(conn, "web_session_broken", "0") == "1"

        last = conn.execute(
            "SELECT id, domain, page_title, start_ts, end_ts, is_incognito "
            "FROM web_sessions ORDER BY end_ts DESC, id DESC LIMIT 1"
        ).fetchone()

        # Extend previous web session only if not interrupted by minimize/blur/pause and within gap.
        if (
            not broken
            and last
            and last["domain"] == clean_domain
            and last["is_incognito"] == inc_flag
            and -5.0 <= (now - last["end_ts"]) <= merge_gap_sec
        ):
            new_start = min(last["start_ts"], now)
            new_end = max(last["end_ts"], now)
            new_dur = max(0.0, new_end - new_start)
            conn.execute(
                "UPDATE web_sessions SET start_ts = ?, end_ts = ?, duration_sec = ?, page_title = ?, url_origin = ? WHERE id = ?",
                (new_start, new_end, new_dur, clean_title or last["page_title"], clean_origin, last["id"]),
            )
            conn.commit()
            return {"status": "extended", "session_id": last["id"], "domain": clean_domain, "duration_sec": round(new_dur, 1)}

        # On a direct tab switch (not preceded by minimize/blur), close the prior tab at `now`
        # so time between its last 5s tick and the tab switch isn't dropped.
        if (
            not broken
            and last
            and (last["domain"] != clean_domain or last["is_incognito"] != inc_flag)
            and 0 < (now - last["end_ts"]) <= 8.0
        ):
            prev_dur = max(0.0, now - last["start_ts"])
            conn.execute(
                "UPDATE web_sessions SET end_ts = ?, duration_sec = ? WHERE id = ?",
                (now, prev_dur, last["id"]),
            )

        set_state(conn, "web_session_broken", "0")
        cur = conn.execute(
            "INSERT INTO web_sessions (domain, page_title, url_origin, start_ts, end_ts, duration_sec, is_incognito) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (clean_domain, clean_title, clean_origin, now, now + 1.0, 1.0, inc_flag),
        )
        conn.commit()
        return {"status": "created", "session_id": cur.lastrowid, "domain": clean_domain, "duration_sec": 1.0}
