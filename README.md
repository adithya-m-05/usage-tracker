# Local Windows Screen Time & Chrome Domain Tracker

Lightweight, privacy-first, local-only Windows 11 screen time tracker that measures **desktop application usage** and **exact Chrome website/domain usage**, served as a minimalist web dashboard on `http://127.0.0.1:8765`.

Zero cloud. Zero accounts. Zero external telemetry.

## Highlights

- **Exact Chrome domain breakdown:** Intersects Chrome heartbeat intervals strictly against active `chrome.exe` foreground time so Chrome expands into real sites (e.g., `github.com`, `leetcode.com`, `youtube.com`) plus any unmatched remainder (`Other / Unassigned Chrome`).
- **Accurate foreground tracking:** Uses `pywin32` + `GetLastInputInfo()` to track only visible, active windows. Stops counting immediately on **minimized**, **hidden**, **cloaked**, or **desktop/taskbar** windows, **idle > 180s**, and **sleep/hibernate gaps > 15s**.
- **Low footprint:** `launch.pyw` runs the FastAPI/`uvicorn` server, foreground tracker daemon, and `pystray` system tray icon inside a **single `pythonw.exe` process** (~66 MB RAM, ~0% idle CPU, persistent SQLite handle, 4 MB page cache).
- **Minimalist local dashboard:** Full-window dark/light UI (`Inter` + `JetBrains Mono` with `tabular-nums`), KPI strip, responsive 24-hour SVG stacked activity timeline with hover tooltips, expandable Chrome domain tree, inline category tagging, manual refresh, searchable session log drawer, category manager modal, and CSV export.
- **Privacy by default:** Full URLs, paths, and query strings are stripped inside the Chrome extension before leaving the browser. Only normalized hostnames are written locally to `data/usage.db` (SQLite WAL mode). The tracker automatically excludes its own dashboard (`127.0.0.1:8765` / `localhost:8765`).

## Architecture

```text
Windows Foreground (2s poll) ──┐
                               ├──► SQLite WAL (data/usage.db) ◄── FastAPI (127.0.0.1:8765) ──► Dashboard UI
Chrome MV3 Extension (5s)   ───┘            ▲
                                            │
                              launch.pyw (single process: API + daemon + tray)
```

## Project Structure

```text
├── launch.pyw           # Single-process windowless launcher (API + daemon + tray)
├── screen-time.ico      # Multi-size application icon (16–256 px)
├── tracker/
│   ├── daemon.py        # Foreground window tracker (2s poll, idle/sleep/minimize guards)
│   └── tray.py          # pystray system tray icon (Open Dashboard, Pause/Resume, Quit)
├── server/
│   ├── app.py           # FastAPI routes, strict CORS, static dashboard serving
│   └── db.py            # SQLite schema, WAL setup, overlap merge math, self-exclusion
├── chrome-extension/
│   ├── manifest.json    # Manifest V3 (tabs, idle, alarms, storage)
│   ├── background.js    # Hostname-only heartbeats + minimize/blur/self guards
│   ├── popup.html       # Toolbar popup UI
│   └── popup.js         # Connection status, top domain, pause toggle
├── frontend/
│   ├── index.html       # Dashboard markup
│   ├── style.css        # Full-window dark/light hairline design system
│   └── script.js        # Custom SVG timeline, split breakdown, drawer & modal logic
├── data/
│   └── .gitkeep         # usage.db and logs are generated locally (gitignored)
├── requirements.txt
├── start.bat            # Optional console launcher (shows live logs)
└── seed_demo.py         # Inserts 7 days of realistic sample data for UI preview
```

## Requirements

- **OS:** Windows 11 (or Windows 10)
- **Python:** 3.11+
- **Browser:** Google Chrome (also works in Chromium browsers like Edge or Brave)

## Setup

1. **Clone and install dependencies in a virtual environment:**
   ```powershell
   git clone <your-repo-url>
   cd "Usage Tracker"
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```

2. **(Optional) Seed sample data to preview the dashboard immediately:**
   ```powershell
   .venv\Scripts\python seed_demo.py
   ```
   Pass `--reset` to replace existing sessions with fresh demo data. Delete `data/usage.db` anytime to start from scratch.

3. **Launch the tracker:**
   - **Silent desktop app (recommended):**
     ```powershell
     .venv\Scripts\pythonw.exe launch.pyw
     ```
     Starts the API, tracker daemon, and tray icon in one windowless process, then opens the dashboard in a standalone Chrome/Edge app window (`--app=http://127.0.0.1:8765`). Right-click the tray icon and choose **Quit** to stop everything cleanly.
   - **Silent background mode (for login auto-start):**
     ```powershell
     .venv\Scripts\pythonw.exe launch.pyw --no-window
     ```
   - **Console mode (for debugging):**
     ```powershell
     .\start.bat
     ```

4. **Create Desktop & Startup shortcuts (optional):**
   ```powershell
   $root = (Get-Location).Path
   $pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
   $launcher = Join-Path $root "launch.pyw"
   $icon = Join-Path $root "screen-time.ico"
   $ws = New-Object -ComObject WScript.Shell

   # Desktop shortcut (opens standalone app window)
   $d = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Screen Time.lnk"))
   $d.TargetPath = $pythonw; $d.Arguments = "`"$launcher`""; $d.WorkingDirectory = $root; $d.IconLocation = "$icon,0"; $d.Save()

   # Startup shortcut (runs silently in system tray on sign-in)
   $s = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Startup")) "Screen Time.lnk"))
   $s.TargetPath = $pythonw; $s.Arguments = "`"$launcher`" --no-window"; $s.WorkingDirectory = $root; $s.IconLocation = "$icon,0"; $s.Save()
   ```
   To disable auto-start later, remove `Screen Time.lnk` from `shell:startup` or toggle it in **Task Manager → Startup apps**.

## Load the Chrome Extension

1. Open Chrome and navigate to `chrome://extensions`.
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked** and select this repository's `chrome-extension/` folder.
4. Click the extension toolbar icon while the tracker is running to confirm status shows **Connected**.

> After pulling updates to `chrome-extension/`, click the **Reload** button on the extension card at `chrome://extensions`.

## Privacy & Security

- **Local-only storage:** All data lives in `data/usage.db` (ignored by Git via `.gitignore`).
- **Hostname-only tracking:** Full URLs, paths, and query parameters are stripped in `background.js`. Only normalized hostnames (`www.` removed), `url_origin`, and page titles are stored.
- **Self-exclusion:** Visits to `http://127.0.0.1:8765` and `http://localhost:8765` are excluded from website tracking, breakdowns, session logs, and CSV exports. Other local dev ports (e.g., `localhost:3000`) continue to track normally.
- **Incognito & internal pages:** Incognito tabs are logged solely as `Incognito` with no domain or title. `chrome://`, `chrome-extension://`, `edge://`, `about:`, and `newtab` pages are grouped as `Browser Internal`.
- **Restricted CORS:** FastAPI allows only `http://127.0.0.1:8765`, `http://localhost:8765`, and `chrome-extension://` origins.

## API Reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/overview?date=YYYY-MM-DD&range=day\|week` | KPI totals, focus %, peak hour, top app & domain |
| `GET` | `/api/breakdown?date=YYYY-MM-DD&range=day\|week` | Ranked apps with nested Chrome `domains[]` |
| `GET` | `/api/timeline?date=YYYY-MM-DD` | 24-hour stacked category buckets |
| `GET` | `/api/categories` | Categories and app/domain mappings |
| `POST` | `/api/categories` | Create or update a category |
| `DELETE` | `/api/categories/{id}` | Remove a custom category |
| `POST` | `/api/categories/assign` | Assign an app or domain to a category |
| `POST` | `/api/browser-heartbeat` | Chrome extension active/inactive tab heartbeat |
| `GET` | `/api/status` | Daemon state, extension link state, pause flag |
| `POST` | `/api/tracker/toggle` | Pause or resume tracking |
| `GET` | `/api/sessions?date=YYYY-MM-DD&range=day\|week&type=all\|app\|web&q=` | Searchable raw session log |
| `GET` | `/api/export.csv?date=YYYY-MM-DD&range=day\|week` | Export sessions as CSV |

## Troubleshooting

- **Extension shows Offline:** Confirm the tracker is running (check the system tray icon or `http://127.0.0.1:8765/api/status`).
- **Website list shows `Other / Unassigned Chrome`:** This represents Chrome foreground time without matching extension heartbeats (e.g., before the extension was loaded or while it was paused).
- **Dashboard keeps counting when Chrome is minimized:** Reload the unpacked extension at `chrome://extensions` and restart the tracker from the tray icon (**Quit** → relaunch).
- **Reset all data:** Quit the tracker, delete `data/usage.db` (plus `-wal`/`-shm` if present), and relaunch. A fresh database is created automatically.
