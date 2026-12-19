"""Windows foreground window usage tracker daemon.

Polls every 2 seconds, detects user idle (>180s) via GetLastInputInfo,
guards against sleep/hibernate gaps (>15s), and writes merged session rows
to data/usage.db (WAL mode).
"""

from __future__ import annotations

import ctypes
import logging
import signal
import sys
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import psutil

from server import db

if sys.platform == "win32":
    import win32gui
    import win32process

POLL_INTERVAL_SEC = 2.0
IDLE_THRESHOLD_SEC = 180.0
SLEEP_GAP_THRESHOLD_SEC = 15.0

APP_DISPLAY_NAMES = {
    "code.exe": "VS Code",
    "cursor.exe": "Cursor",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "windowsterminal.exe": "Windows Terminal",
    "wt.exe": "Windows Terminal",
    "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell",
    "cmd.exe": "Command Prompt",
    "explorer.exe": "File Explorer",
    "spotify.exe": "Spotify",
    "discord.exe": "Discord",
    "slack.exe": "Slack",
    "teams.exe": "Microsoft Teams",
    "ms-teams.exe": "Microsoft Teams",
    "telegram.exe": "Telegram",
    "whatsapp.exe": "WhatsApp",
    "whatsapp.root.exe": "WhatsApp",
    "obsidian.exe": "Obsidian",
    "notion.exe": "Notion",
    "figma.exe": "Figma",
    "pycharm64.exe": "PyCharm",
    "idea64.exe": "IntelliJ IDEA",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "Microsoft PowerPoint",
    "onenote.exe": "OneNote",
    "outlook.exe": "Outlook",
    "notepad.exe": "Notepad",
    "vlc.exe": "VLC Media Player",
    "taskmgr.exe": "Task Manager",
    "systemsettings.exe": "Settings",
}

IGNORED_EXES = {
    "lockapp.exe",
    "logonui.exe",
    "searchhost.exe",
    "startmenuexperiencehost.exe",
    "shellhost.exe",
    "rainmeter.exe",
}
IGNORED_WINDOW_CLASSES = {
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "notifyiconoverflowwindow",
    "foregroundstaging",
}
DWMWA_CLOAKED = 14


def _is_window_cloaked(hwnd: int) -> bool:
    if sys.platform != "win32":
        return False
    cloaked = ctypes.c_int(0)
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(hwnd),
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _is_window_active_on_screen(hwnd: int) -> bool:
    """Return True only if hwnd is visible, not minimized, not cloaked, and not desktop/taskbar."""
    if not hwnd:
        return False
    if not win32gui.IsWindow(hwnd):
        return False
    if not win32gui.IsWindowVisible(hwnd):
        return False
    if win32gui.IsIconic(hwnd):
        return False
    if _is_window_cloaked(hwnd):
        return False
    try:
        cls = (win32gui.GetClassName(hwnd) or "").lower()
        if cls in IGNORED_WINDOW_CLASSES:
            return False
    except Exception:
        pass
    return True

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [daemon] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("tracker.daemon")


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("dwTime", ctypes.c_uint),
    ]


def get_idle_seconds() -> float:
    if sys.platform != "win32":
        return 0.0
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick_now = ctypes.windll.kernel32.GetTickCount()
    elapsed_ms = (tick_now - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def _friendly_name(exe_name: str, window_title: str = "") -> str:
    low = exe_name.lower()
    if low in APP_DISPLAY_NAMES:
        return APP_DISPLAY_NAMES[low]
    if low == "applicationframehost.exe":
        cleaned = window_title.strip()
        if cleaned:
            return cleaned.split(" - ")[-1].strip() or "Windows App"
        return "Windows App"
    stem = exe_name[:-4] if low.endswith(".exe") else exe_name
    return stem.replace("_", " ").strip() or "Unknown"


def _resolve_uwp_child(hwnd: int, parent_pid: int) -> tuple[str, str] | None:
    """For ApplicationFrameHost.exe, inspect child HWNDs for the hosted app process."""
    found: list[tuple[str, str]] = []

    def _cb(child_hwnd: int, _: object) -> bool:
        try:
            _, cpid = win32process.GetWindowThreadProcessId(child_hwnd)
            if cpid and cpid != parent_pid:
                cname = psutil.Process(cpid).name()
                if cname.lower() != "applicationframehost.exe":
                    ctitle = win32gui.GetWindowText(child_hwnd) or ""
                    found.append((cname, ctitle))
                    return False
        except (psutil.Error, Exception):
            pass
        return True

    try:
        win32gui.EnumChildWindows(hwnd, _cb, None)
    except Exception:
        return None
    return found[0] if found else None


def get_foreground_app() -> tuple[str, str, str] | None:
    """Return (app_name, display_name, window_title) or None if unavailable/minimized/ignored."""
    if sys.platform != "win32":
        return None
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not _is_window_active_on_screen(hwnd):
            return None
        title = (win32gui.GetWindowText(hwnd) or "").strip()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return None
        exe_name = psutil.Process(pid).name()
        if exe_name.lower() in IGNORED_EXES:
            return None
        # Ignore bare explorer shell windows with no title (e.g. desktop/taskbar click).
        if exe_name.lower() == "explorer.exe" and not title:
            return None

        if exe_name.lower() == "applicationframehost.exe":
            child = _resolve_uwp_child(hwnd, pid)
            if child:
                child_exe, child_title = child
                resolved_title = title or child_title
                display = _friendly_name(child_exe, resolved_title)
                return child_exe, display, resolved_title[:240]
            # Fallback to window title when no child PID resolves.
            fallback_name = title.split(" - ")[-1].strip() if title else "Windows App"
            return f"uwp:{fallback_name}", fallback_name, title[:240]

        return exe_name, _friendly_name(exe_name, title), title[:240]
    except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
        return None


class TrackerDaemon:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path
        self.running = True
        self.active_session_id: int | None = None
        self.active_app_name: str | None = None
        self.active_start_ts: float = 0.0
        self.last_tick_ts: float = time.time()
        self._conn = None

    def _conn_handle(self):
        if self._conn is None:
            self._conn = db.get_connection(self.db_path)
        return self._conn

    def _close_conn(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _close_active(self, conn, end_ts: float) -> None:
        if self.active_session_id is None:
            return
        safe_end = max(self.active_start_ts, end_ts)
        dur = safe_end - self.active_start_ts
        conn.execute(
            "UPDATE app_sessions SET end_ts = ?, duration_sec = ? WHERE id = ?",
            (safe_end, dur, self.active_session_id),
        )
        self.active_session_id = None
        self.active_app_name = None
        self.active_start_ts = 0.0

    def _extend_or_start(self, conn, app_name: str, display_name: str, title: str, now: float) -> None:
        if self.active_session_id is not None and self.active_app_name == app_name:
            dur = max(0.0, now - self.active_start_ts)
            if title:
                conn.execute(
                    "UPDATE app_sessions SET end_ts = ?, duration_sec = ?, window_title = ? WHERE id = ?",
                    (now, dur, title, self.active_session_id),
                )
            else:
                # Preserve previous title if OS briefly returns an empty title (e.g. fullscreen transition).
                conn.execute(
                    "UPDATE app_sessions SET end_ts = ?, duration_sec = ? WHERE id = ?",
                    (now, dur, self.active_session_id),
                )
            return

        if self.active_session_id is not None:
            self._close_active(conn, now)

        cur = conn.execute(
            "INSERT INTO app_sessions (app_name, display_name, window_title, start_ts, end_ts, duration_sec) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (app_name, display_name, title, now, now + POLL_INTERVAL_SEC, POLL_INTERVAL_SEC),
        )
        self.active_session_id = cur.lastrowid
        self.active_app_name = app_name
        self.active_start_ts = now

    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        gap = now - self.last_tick_ts

        conn = self._conn_handle()
        try:
            db.set_state(conn, "daemon_heartbeat_ts", f"{now:.3f}")

            # Sleep / hibernate guard: close at last tick instead of crediting sleep hours.
            if gap > SLEEP_GAP_THRESHOLD_SEC and self.active_session_id is not None:
                log.info("Detected %.1fs gap (sleep/freeze); closing session at last tick.", gap)
                self._close_active(conn, self.last_tick_ts)

            paused = db.get_state(conn, "paused", "0") == "1"
            if paused:
                self._close_active(conn, min(now, self.last_tick_ts))
                conn.commit()
                self.last_tick_ts = now
                return

            fg = get_foreground_app()
            if fg is None:
                # Close at last_tick_ts so minimized/hidden time isn't padded with an extra poll interval.
                self._close_active(conn, min(now, self.last_tick_ts))
                conn.commit()
                self.last_tick_ts = now
                return

            idle_sec = get_idle_seconds()
            if idle_sec > IDLE_THRESHOLD_SEC:
                media_active = False
                if db.is_chrome_app(fg[0]):
                    ext_media = db.get_state(conn, "extension_media_active", "0") == "1"
                    ext_hb = float(db.get_state(conn, "extension_heartbeat_ts", "0") or 0)
                    last_media_ts = float(db.get_state(conn, "extension_last_media_ts", "0") or 0)
                    # Keep a 30s grace window for brief silent pauses during videos or calls.
                    media_active = (ext_media and (now - ext_hb) <= 65.0) or (
                        last_media_ts > 0 and (now - last_media_ts) <= 30.0
                    )
                if not media_active:
                    if self.active_session_id is not None:
                        last_active_ts = max(self.active_start_ts, now - idle_sec)
                        log.info("Idle for %.0fs; closing active session.", idle_sec)
                        self._close_active(conn, last_active_ts)
                    conn.commit()
                    self.last_tick_ts = now
                    return

            app_name, display_name, title = fg
            db.set_state(conn, "last_app", display_name)
            self._extend_or_start(conn, app_name, display_name, title, now)

            conn.commit()
            self.last_tick_ts = now
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            self._close_conn()
            raise

    def shutdown(self) -> None:
        self.running = False
        try:
            conn = self._conn_handle()
            self._close_active(conn, time.time())
            conn.commit()
        except Exception:
            pass
        finally:
            self._close_conn()
        log.info("Tracker daemon stopped cleanly.")

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        db.init_db(self.db_path)
        log.info("Starting foreground tracker (poll=%.1fs, idle=%.0fs, sleep_gap=%.0fs).",
                 POLL_INTERVAL_SEC, IDLE_THRESHOLD_SEC, SLEEP_GAP_THRESHOLD_SEC)

        if threading.current_thread() is threading.main_thread():
            def _handle_signal(_sig: int, _frame: object) -> None:
                self.running = False

            signal.signal(signal.SIGINT, _handle_signal)
            signal.signal(signal.SIGTERM, _handle_signal)

        try:
            while self.running and (stop_event is None or not stop_event.is_set()):
                try:
                    self.tick()
                except Exception as exc:
                    log.warning("Tick error: %s", exc)
                if stop_event is not None:
                    stop_event.wait(POLL_INTERVAL_SEC)
                else:
                    time.sleep(POLL_INTERVAL_SEC)
        finally:
            self.shutdown()


if __name__ == "__main__":
    if sys.platform != "win32":
        log.error("tracker/daemon.py requires Windows (pywin32 + user32.GetLastInputInfo).")
        sys.exit(1)
    TrackerDaemon().run_forever()
