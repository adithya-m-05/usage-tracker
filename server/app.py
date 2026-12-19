"""Local FastAPI server for Screen Time & Chrome Domain Tracker."""

from __future__ import annotations

import csv
import datetime as dt
import io
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from server import db

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"

app = FastAPI(title="Screen Time Tracker", docs_url="/api/docs", redoc_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8765",
        "http://localhost:8765",
    ],
    allow_origin_regex=r"^chrome-extension://[a-z]{32}$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()


class HeartbeatPayload(BaseModel):
    domain: str = ""
    page_title: str = ""
    url_origin: str = ""
    timestamp: float | None = None
    is_incognito: bool = False
    active: bool = True
    is_media_active: bool = False


class AssignCategoryPayload(BaseModel):
    identifier: str = Field(min_length=1, max_length=255)
    type: Literal["app", "domain"]
    category_id: int


class CreateCategoryPayload(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    color_hex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class ToggleTrackerPayload(BaseModel):
    paused: bool | None = None


def _validate_date(date_str: str | None) -> str:
    if not date_str:
        return dt.date.today().isoformat()
    try:
        return dt.date.fromisoformat(date_str).isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD") from exc


@app.get("/api/overview")
def api_overview(
    date: str | None = Query(default=None),
    range: Literal["day", "week"] = Query(default="day"),
) -> dict[str, Any]:
    target = _validate_date(date)
    with db.db_session() as conn:
        return db.get_overview(conn, target, range)


@app.get("/api/breakdown")
def api_breakdown(
    date: str | None = Query(default=None),
    range: Literal["day", "week"] = Query(default="day"),
) -> dict[str, Any]:
    target = _validate_date(date)
    with db.db_session() as conn:
        return db.get_breakdown(conn, target, range)


@app.get("/api/timeline")
def api_timeline(date: str | None = Query(default=None)) -> dict[str, Any]:
    target = _validate_date(date)
    with db.db_session() as conn:
        return db.get_timeline(conn, target)


@app.get("/api/categories")
def api_categories() -> dict[str, Any]:
    with db.db_session() as conn:
        cats = [
            dict(r)
            for r in conn.execute("SELECT id, name, color_hex FROM categories ORDER BY id").fetchall()
        ]
        mappings = [
            dict(r)
            for r in conn.execute(
                "SELECT m.identifier, m.type, m.category_id, c.name AS category_name, c.color_hex "
                "FROM app_category_map m "
                "JOIN categories c ON c.id = m.category_id "
                "ORDER BY m.type, m.identifier"
            ).fetchall()
        ]
        return {"categories": cats, "mappings": mappings}


@app.post("/api/categories")
def api_create_category(payload: CreateCategoryPayload) -> dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Category name is required")
    with db.db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM categories WHERE LOWER(name) = LOWER(?)", (name,)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE categories SET name = ?, color_hex = ? WHERE id = ?",
                (name, payload.color_hex, existing["id"]),
            )
            cat_id = existing["id"]
        else:
            cur = conn.execute(
                "INSERT INTO categories (name, color_hex) VALUES (?, ?)",
                (name, payload.color_hex),
            )
            cat_id = cur.lastrowid
        return {"id": cat_id, "name": name, "color_hex": payload.color_hex}


@app.delete("/api/categories/{cat_id}")
def api_delete_category(cat_id: int) -> dict[str, Any]:
    with db.db_session() as conn:
        row = conn.execute("SELECT id, name FROM categories WHERE id = ?", (cat_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Category not found")
        if row["name"].lower() == "uncategorized":
            raise HTTPException(status_code=400, detail="Cannot delete Uncategorized")
        conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))
        return {"deleted": cat_id}


@app.post("/api/categories/assign")
def api_assign_category(payload: AssignCategoryPayload) -> dict[str, Any]:
    identifier = payload.identifier.strip().lower()
    if identifier in {"other / unassigned chrome", "incognito", "browser internal"} and payload.type == "domain":
        if identifier == "other / unassigned chrome":
            raise HTTPException(status_code=400, detail="Cannot categorize unassigned bucket")
    with db.db_session() as conn:
        cat = conn.execute(
            "SELECT id, name, color_hex FROM categories WHERE id = ?", (payload.category_id,)
        ).fetchone()
        if not cat:
            raise HTTPException(status_code=404, detail="Category not found")
        conn.execute(
            "INSERT INTO app_category_map (identifier, type, category_id) VALUES (?, ?, ?) "
            "ON CONFLICT(identifier) DO UPDATE SET type = excluded.type, category_id = excluded.category_id",
            (identifier, payload.type, payload.category_id),
        )
        return {
            "identifier": identifier,
            "type": payload.type,
            "category": dict(cat),
        }


@app.post("/api/browser-heartbeat")
def api_browser_heartbeat(payload: HeartbeatPayload) -> dict[str, Any]:
    with db.db_session() as conn:
        return db.record_browser_heartbeat(
            conn,
            domain=payload.domain,
            page_title=payload.page_title,
            url_origin=payload.url_origin,
            timestamp=payload.timestamp,
            is_incognito=payload.is_incognito,
            active=payload.active,
            is_media_active=payload.is_media_active,
        )


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    now = time.time()
    with db.db_session() as conn:
        paused = db.get_state(conn, "paused", "0") == "1"
        daemon_hb = float(db.get_state(conn, "daemon_heartbeat_ts", "0") or 0)
        ext_hb = float(db.get_state(conn, "extension_heartbeat_ts", "0") or 0)
        last_domain = db.get_state(conn, "last_domain", "")
        last_app = db.get_state(conn, "last_app", "")

    daemon_running = daemon_hb > 0 and (now - daemon_hb) <= 12.0
    extension_connected = ext_hb > 0 and (now - ext_hb) <= 30.0
    return {
        "paused": paused,
        "daemon_running": daemon_running,
        "daemon_heartbeat_ts": daemon_hb or None,
        "extension_connected": extension_connected,
        "extension_heartbeat_ts": ext_hb or None,
        "last_app": last_app or None,
        "last_domain": last_domain or None,
        "server_ts": now,
    }


@app.post("/api/tracker/toggle")
def api_tracker_toggle(payload: ToggleTrackerPayload | None = None) -> dict[str, Any]:
    with db.db_session() as conn:
        current = db.get_state(conn, "paused", "0") == "1"
        new_paused = (not current) if (payload is None or payload.paused is None) else payload.paused
        db.set_state(conn, "paused", "1" if new_paused else "0")
        return {"paused": new_paused}


@app.get("/api/sessions")
def api_sessions(
    date: str | None = Query(default=None),
    range: Literal["day", "week"] = Query(default="day"),
    type: Literal["all", "app", "web"] = Query(default="all"),
    q: str = Query(default=""),
    limit: int = Query(default=250, ge=1, le=1000),
) -> dict[str, Any]:
    target = _validate_date(date)
    start_ts, end_ts, _, _ = db.date_range_bounds(target, range)
    needle = f"%{q.strip().lower()}%"
    items: list[dict[str, Any]] = []

    with db.db_session() as conn:
        if type in ("all", "app"):
            rows = conn.execute(
                "SELECT id, app_name, display_name, window_title, start_ts, end_ts, duration_sec "
                "FROM app_sessions "
                "WHERE end_ts > ? AND start_ts < ? "
                "AND (? = '%%' OR LOWER(app_name) LIKE ? OR LOWER(display_name) LIKE ? OR LOWER(window_title) LIKE ?) "
                "ORDER BY start_ts DESC LIMIT ?",
                (start_ts, end_ts, needle, needle, needle, needle, limit),
            ).fetchall()
            for r in rows:
                if db.is_self_app_entry(r["app_name"], r["window_title"]):
                    continue
                items.append(
                    {
                        "source": "app",
                        "id": r["id"],
                        "name": r["display_name"],
                        "identifier": r["app_name"],
                        "detail": r["window_title"],
                        "start_ts": r["start_ts"],
                        "end_ts": r["end_ts"],
                        "duration_sec": round(r["duration_sec"], 1),
                    }
                )

        if type in ("all", "web"):
            rows = conn.execute(
                "SELECT id, domain, page_title, url_origin, start_ts, end_ts, duration_sec, is_incognito "
                "FROM web_sessions "
                "WHERE end_ts > ? AND start_ts < ? "
                "AND (? = '%%' OR LOWER(domain) LIKE ? OR LOWER(page_title) LIKE ?) "
                "ORDER BY start_ts DESC LIMIT ?",
                (start_ts, end_ts, needle, needle, needle, limit),
            ).fetchall()
            for r in rows:
                if db.is_self_web_entry(r["domain"], r["url_origin"], r["page_title"]):
                    continue
                items.append(
                    {
                        "source": "web",
                        "id": r["id"],
                        "name": r["domain"],
                        "identifier": r["domain"],
                        "detail": r["page_title"],
                        "start_ts": r["start_ts"],
                        "end_ts": r["end_ts"],
                        "duration_sec": round(r["duration_sec"], 1),
                        "is_incognito": bool(r["is_incognito"]),
                    }
                )

    items.sort(key=lambda x: -x["start_ts"])
    return {"date": target, "range": range, "sessions": items[:limit]}


@app.get("/api/export.csv")
def api_export_csv(
    date: str | None = Query(default=None),
    range: Literal["day", "week"] = Query(default="day"),
) -> StreamingResponse:
    target = _validate_date(date)
    start_ts, end_ts, start_date, end_date = db.date_range_bounds(target, range)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["source", "identifier", "display_name", "title", "start_iso", "end_iso", "duration_sec"])

    with db.db_session() as conn:
        for r in conn.execute(
            "SELECT app_name, display_name, window_title, start_ts, end_ts, duration_sec "
            "FROM app_sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
            (start_ts, end_ts),
        ).fetchall():
            if db.is_self_app_entry(r["app_name"], r["window_title"]):
                continue
            writer.writerow(
                [
                    "app",
                    r["app_name"],
                    r["display_name"],
                    r["window_title"],
                    dt.datetime.fromtimestamp(r["start_ts"]).astimezone().isoformat(timespec="seconds"),
                    dt.datetime.fromtimestamp(r["end_ts"]).astimezone().isoformat(timespec="seconds"),
                    round(r["duration_sec"], 1),
                ]
            )
        for r in conn.execute(
            "SELECT domain, page_title, url_origin, start_ts, end_ts, duration_sec "
            "FROM web_sessions WHERE end_ts > ? AND start_ts < ? ORDER BY start_ts",
            (start_ts, end_ts),
        ).fetchall():
            if db.is_self_web_entry(r["domain"], r["url_origin"], r["page_title"]):
                continue
            writer.writerow(
                [
                    "web",
                    r["domain"],
                    r["domain"],
                    r["page_title"],
                    dt.datetime.fromtimestamp(r["start_ts"]).astimezone().isoformat(timespec="seconds"),
                    dt.datetime.fromtimestamp(r["end_ts"]).astimezone().isoformat(timespec="seconds"),
                    round(r["duration_sec"], 1),
                ]
            )

    filename = f"usage-{start_date.isoformat()}.csv" if range == "day" else f"usage-{start_date.isoformat()}_to_{end_date.isoformat()}.csv"
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/style.css")
def serve_css() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "style.css", media_type="text/css")


@app.get("/script.js")
def serve_js() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "script.js", media_type="application/javascript")
