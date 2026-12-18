"""Single-process windowless launcher for Screen Time Tracker.

Runs FastAPI/uvicorn, the Windows foreground tracker daemon, and the pystray
system tray icon inside ONE Python process to cut RAM usage by >50%.
Opens the dashboard in a standalone Chrome/Edge app window unless --no-window
is passed (used by the Windows Startup shortcut).
"""

from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

DASHBOARD_URL = "http://127.0.0.1:8765"
STATUS_URL = f"{DASHBOARD_URL}/api/status"
DATA_DIR = ROOT_DIR / "data"
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
ERROR_ALREADY_EXISTS = 183


def _redirect_stdio_for_pythonw() -> None:
    # pythonw.exe sets stdout/stderr to None; uvicorn/logging need valid streams.
    if sys.stdout is None or sys.stderr is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        fh = open(DATA_DIR / "app.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh


def _acquire_single_instance_mutex(name: str = "Local\\ScreenTimeTrackerLauncher"):
    if sys.platform != "win32":
        return object()
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
        return None
    return handle


def _is_server_alive(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _wait_for_server(max_wait: float = 10.0) -> bool:
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        if _is_server_alive(timeout=0.6):
            return True
        time.sleep(0.2)
    return False


def _find_app_browser() -> str | None:
    candidates = [
        shutil.which("chrome"),
        shutil.which("chrome.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        shutil.which("msedge"),
        shutil.which("msedge.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in candidates:
        if path and Path(path).exists():
            return path
    return None


def open_dashboard_window() -> None:
    browser = _find_app_browser()
    if browser:
        try:
            subprocess.Popen(
                [browser, f"--app={DASHBOARD_URL}", "--new-window"],
                creationflags=CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except Exception:
            pass
    webbrowser.open(DASHBOARD_URL)


def main() -> None:
    _redirect_stdio_for_pythonw()
    no_window = "--no-window" in sys.argv[1:]
    mutex = _acquire_single_instance_mutex()

    # Already running (or starting up): just surface the standalone window and exit.
    if mutex is None or _is_server_alive():
        if not no_window and _wait_for_server(8.0):
            open_dashboard_window()
        return

    import uvicorn
    from server import app as server_app
    from server import db
    from tracker import tray
    from tracker.daemon import TrackerDaemon

    db.init_db()
    stop_event = threading.Event()

    config = uvicorn.Config(
        server_app.app,
        host="127.0.0.1",
        port=8765,
        log_level="warning",
        access_log=False,
        use_colors=False,
        log_config=None,
    )
    server = uvicorn.Server(config)
    # Signal handlers only work on the main thread; tray owns the main thread.
    server.install_signal_handlers = lambda: None

    server_thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    daemon = TrackerDaemon()
    daemon_thread = threading.Thread(
        target=daemon.run_forever,
        kwargs={"stop_event": stop_event},
        name="tracker-daemon",
        daemon=True,
    )

    server_thread.start()
    daemon_thread.start()

    if not no_window:
        def _launch_ui_when_ready() -> None:
            if _wait_for_server(10.0):
                open_dashboard_window()

        threading.Thread(target=_launch_ui_when_ready, name="open-ui", daemon=True).start()

    def _cleanup() -> None:
        stop_event.set()
        server.should_exit = True
        daemon_thread.join(timeout=3.0)
        server_thread.join(timeout=3.0)

    try:
        tray.main(on_open=open_dashboard_window, on_quit=_cleanup)
    except Exception:
        logging.exception("Launcher tray error")
        _cleanup()
        raise
    finally:
        if sys.platform == "win32" and mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
