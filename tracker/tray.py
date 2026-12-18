"""Optional lightweight Windows system tray helper (pystray)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import sys
import webbrowser

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PIL import Image, ImageDraw
import pystray

from server import db

DASHBOARD_URL = "http://127.0.0.1:8765"
ICON_PATH = ROOT_DIR / "screen-time.ico"


def _make_icon(paused: bool) -> Image.Image:
    if not paused and ICON_PATH.exists():
        try:
            return Image.open(ICON_PATH).convert("RGBA").resize((64, 64), Image.LANCZOS)
        except Exception:
            pass
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (11, 12, 14, 255)
    ring = (124, 130, 141, 255) if paused else (91, 141, 239, 255)
    draw.rounded_rectangle((4, 4, size - 4, size - 4), radius=14, fill=bg, outline=ring, width=4)
    if paused:
        draw.rectangle((22, 20, 29, 44), fill=ring)
        draw.rectangle((35, 20, 42, 44), fill=ring)
    else:
        draw.ellipse((24, 24, 40, 40), fill=ring)
    return img


def _is_paused() -> bool:
    with db.db_session() as conn:
        return db.get_state(conn, "paused", "0") == "1"


def _toggle_paused(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
    with db.db_session() as conn:
        new_paused = db.get_state(conn, "paused", "0") != "1"
        db.set_state(conn, "paused", "1" if new_paused else "0")
    icon.icon = _make_icon(new_paused)
    icon.title = "Screen Time Tracker (Paused)" if new_paused else "Screen Time Tracker (Active)"
    icon.update_menu()


def main(
    on_open: Callable[[], None] | None = None,
    on_quit: Callable[[], None] | None = None,
) -> None:
    db.init_db()
    paused = _is_paused()

    def _open_dashboard(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        if on_open is not None:
            on_open()
        else:
            webbrowser.open(DASHBOARD_URL)

    def _quit(icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        icon.stop()
        if on_quit is not None:
            on_quit()

    menu = pystray.Menu(
        pystray.MenuItem("Open Dashboard", _open_dashboard, default=True),
        pystray.MenuItem(
            lambda _item: "Resume Tracking" if _is_paused() else "Pause Tracking",
            _toggle_paused,
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", _quit),
    )
    icon = pystray.Icon(
        "screen-time-tracker",
        _make_icon(paused),
        "Screen Time Tracker (Paused)" if paused else "Screen Time Tracker (Active)",
        menu,
    )
    icon.run()


if __name__ == "__main__":
    main()
