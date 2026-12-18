"""Insert realistic 7-day sample desktop & Chrome usage data for UI review.

Usage:
    python seed_demo.py          # seeds if DB is empty
    python seed_demo.py --reset  # clears sessions and re-seeds fresh demo data
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server import db

SAMPLE_CHROME_SITES = [
    ("github.com", "Pull Request #42 · screen-time-tracker", "https://github.com", 3),
    ("leetcode.com", "Two Sum - LeetCode", "https://leetcode.com", 3),
    ("docs.python.org", "sqlite3 — DB-API 2.0 interface", "https://docs.python.org", 2),
    ("youtube.com", "Systems Design Deep Dive", "https://youtube.com", 3),
    ("news.ycombinator.com", "Hacker News", "https://news.ycombinator.com", 1),
    ("stackoverflow.com", "SQLite WAL mode concurrent readers", "https://stackoverflow.com", 1),
    ("mail.google.com", "Inbox — Mail", "https://mail.google.com", 1),
    ("reddit.com", "r/programming", "https://reddit.com", 1),
]

SAMPLE_APPS = [
    ("Code.exe", "VS Code", "daemon.py — Usage Tracker — Visual Studio Code", 5),
    ("chrome.exe", "Google Chrome", "Google Chrome", 5),
    ("WindowsTerminal.exe", "Windows Terminal", "pwsh — Usage Tracker", 2),
    ("Slack.exe", "Slack", "#engineering — Workspace", 2),
    ("Spotify.exe", "Spotify", "Focus Instrumentals", 1),
    ("Obsidian.exe", "Obsidian", "Architecture Notes — Vault", 1),
    ("explorer.exe", "File Explorer", "Usage Tracker", 1),
]


def _pick_weighted(rng: random.Random, items: list[tuple], idx: int):
    total = sum(x[idx] for x in items)
    r = rng.uniform(0, total)
    acc = 0.0
    for item in items:
        acc += item[idx]
        if r <= acc:
            return item
    return items[-1]


def seed(reset: bool = False) -> None:
    db.init_db()
    rng = random.Random(20261218)
    today = dt.date.today()

    with db.db_session() as conn:
        existing = conn.execute("SELECT COUNT(*) FROM app_sessions").fetchone()[0]
        if existing > 0 and not reset:
            print(f"Database already has {existing} app sessions. Pass --reset to replace them.")
            return
        if reset:
            conn.execute("DELETE FROM app_sessions")
            conn.execute("DELETE FROM web_sessions")

        app_rows = []
        web_rows = []

        for day_offset in range(6, -1, -1):
            day = today - dt.timedelta(days=day_offset)
            # Keep today realistic relative to current hour if late morning/evening.
            max_hour = 21 if day_offset > 0 else max(11, min(21, dt.datetime.now().hour))
            cursor = dt.datetime.combine(day, dt.time(9, rng.randint(5, 25))).astimezone().timestamp()
            day_end = dt.datetime.combine(day, dt.time(max_hour, rng.randint(10, 45))).astimezone().timestamp()

            # Build focused blocks with realistic breaks.
            block_num = 0
            while cursor < day_end:
                app_name, disp_name, title, _ = _pick_weighted(rng, SAMPLE_APPS, 3)
                dur = rng.randint(12, 42) * 60
                end = min(cursor + dur, day_end)
                if end - cursor < 120:
                    break

                app_rows.append((app_name, disp_name, title, cursor, end, end - cursor))

                if app_name == "chrome.exe":
                    w_cursor = cursor
                    # Leave a tiny unmatched tail ~8% of the time so "Other / Unassigned Chrome" is visible.
                    match_end = end - rng.randint(60, 180) if rng.random() < 0.35 and (end - cursor) > 600 else end
                    while w_cursor < match_end:
                        domain, ptitle, origin, _ = _pick_weighted(rng, SAMPLE_CHROME_SITES, 3)
                        wdur = rng.randint(4, 18) * 60
                        wend = min(w_cursor + wdur, match_end)
                        if wend - w_cursor < 30:
                            break
                        web_rows.append((domain, ptitle, origin, w_cursor, wend, wend - w_cursor, 0))
                        w_cursor = wend

                cursor = end
                block_num += 1
                # Occasional breaks >= 3 minutes (lunch / coffee).
                if block_num % 4 == 0:
                    cursor += rng.randint(10, 28) * 60
                elif rng.random() < 0.25:
                    cursor += rng.randint(4, 8) * 60

        conn.executemany(
            "INSERT INTO app_sessions (app_name, display_name, window_title, start_ts, end_ts, duration_sec) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            app_rows,
        )
        conn.executemany(
            "INSERT INTO web_sessions (domain, page_title, url_origin, start_ts, end_ts, duration_sec, is_incognito) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            web_rows,
        )
        # Update demo heartbeat state as offline/idle so live indicator stays honest.
        db.set_state(conn, "daemon_heartbeat_ts", "0")
        db.set_state(conn, "extension_heartbeat_ts", "0")

    print(f"Seeded {len(app_rows)} app sessions and {len(web_rows)} web sessions across 7 days (ending {today.isoformat()}).")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed demo screen time data.")
    parser.add_argument("--reset", action="store_true", help="Clear existing sessions before seeding.")
    args = parser.parse_args()
    seed(reset=args.reset)
