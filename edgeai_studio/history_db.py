"""Local SQLite timeline for Studio retrospective (metadata only)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from edgeai_studio.paths import HISTORY_DB_PATH, USERDATA_DIR

KINDS = frozenset(
    {
        "annotate_save",
        "annotate_export",
        "train",
        "deploy",
        "import",
        "archive",
        "backup",
        "cleanup",
    }
)
DEFAULT_LIST_LIMIT = 100
MAX_LIST_LIMIT = 500


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _connect() -> sqlite3.Connection:
    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(HISTORY_DB_PATH), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history_events (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              created_at TEXT NOT NULL,
              kind TEXT NOT NULL,
              title TEXT NOT NULL,
              summary TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'ok',
              detail_json TEXT NOT NULL DEFAULT '{}',
              path TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_created "
            "ON history_events(created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_kind "
            "ON history_events(kind)"
        )
        conn.commit()


def append_event(
    *,
    kind: str,
    title: str,
    summary: str = "",
    status: str = "ok",
    detail: dict[str, Any] | None = None,
    path: str = "",
) -> int | None:
    """Append one milestone event. Failures are logged and return None."""
    kind = str(kind or "").strip()
    if kind not in KINDS:
        print(f"[Studio] history append skipped: bad kind={kind!r}")
        return None
    title = str(title or "").strip() or kind
    summary = str(summary or "").strip()
    status = "ok" if str(status or "ok").lower() in ("ok", "success", "true") else "fail"
    path = str(path or "").strip()
    try:
        detail_json = json.dumps(detail or {}, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        detail_json = "{}"
    # Keep rows small — truncate runaway strings
    if len(detail_json) > 4000:
        detail_json = json.dumps({"_truncated": True}, ensure_ascii=False)
    if len(summary) > 500:
        summary = summary[:497] + "…"
    if len(title) > 200:
        title = title[:197] + "…"
    if len(path) > 1000:
        path = path[:997] + "…"

    try:
        ensure_schema()
        with _connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO history_events
                  (created_at, kind, title, summary, status, detail_json, path)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (_utc_now_iso(), kind, title, summary, status, detail_json, path),
            )
            conn.commit()
            return int(cur.lastrowid)
    except Exception as exc:  # noqa: BLE001
        print(f"[Studio] history append failed: {exc}")
        return None


def list_events(
    *,
    kind: str | None = None,
    kinds: list[str] | None = None,
    limit: int = DEFAULT_LIST_LIMIT,
) -> list[dict[str, Any]]:
    """Newest-first event list for the history UI."""
    limit = max(1, min(int(limit or DEFAULT_LIST_LIMIT), MAX_LIST_LIMIT))
    kind_f = str(kind or "").strip()
    if kind_f and kind_f not in KINDS:
        kind_f = ""
    kind_list = [k for k in (kinds or []) if k in KINDS]
    if kind_f and not kind_list:
        kind_list = [kind_f]

    try:
        ensure_schema()
        with _connect() as conn:
            if kind_list:
                placeholders = ",".join("?" for _ in kind_list)
                rows = conn.execute(
                    f"""
                    SELECT id, created_at, kind, title, summary, status,
                           detail_json, path
                    FROM history_events
                    WHERE kind IN ({placeholders})
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (*kind_list, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, created_at, kind, title, summary, status,
                           detail_json, path
                    FROM history_events
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
    except Exception as exc:  # noqa: BLE001
        print(f"[Studio] history list failed: {exc}")
        return []

    out: list[dict[str, Any]] = []
    for row in rows:
        detail: Any = {}
        raw = row["detail_json"] or "{}"
        try:
            detail = json.loads(raw)
            if not isinstance(detail, dict):
                detail = {}
        except (TypeError, ValueError, json.JSONDecodeError):
            detail = {}
        out.append(
            {
                "id": int(row["id"]),
                "created_at": str(row["created_at"] or ""),
                "kind": str(row["kind"] or ""),
                "title": str(row["title"] or ""),
                "summary": str(row["summary"] or ""),
                "status": str(row["status"] or "ok"),
                "detail": detail,
                "path": str(row["path"] or ""),
            }
        )
    return out
