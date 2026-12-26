"""Annotate workspace session draft under userdata/ (restart resume)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QUrl

from edgeai_studio.paths import USERDATA_DIR

SESSION_PATH = USERDATA_DIR / "annotate_session.json"
SESSION_VERSION = 1


def session_path() -> Path:
    return SESSION_PATH


def clear_session() -> None:
    try:
        if SESSION_PATH.is_file():
            SESSION_PATH.unlink()
    except OSError:
        pass


def save_session(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Persist a lightweight session snapshot (paths + labels + boxes)."""
    if not payload or not isinstance(payload, dict):
        return {"ok": False, "message": "空会话"}
    frames_in = payload.get("frames") or []
    if not isinstance(frames_in, list) or not frames_in:
        clear_session()
        return {"ok": True, "saved": 0, "message": "队列为空，已清除草稿"}

    frames_out: list[dict[str, Any]] = []
    for f in frames_in:
        if not isinstance(f, dict):
            continue
        path = str(f.get("path") or "").strip()
        if not path:
            continue
        frames_out.append(
            {
                "path": path,
                "shortName": str(f.get("shortName") or "")[:64],
                "fullName": str(f.get("fullName") or path),
                "status": f.get("status")
                if f.get("status") in ("pass", "reject", "pending")
                else "pending",
                "note": str(f.get("note") or ""),
                "vlmText": str(f.get("vlmText") or ""),
                "boxes": f.get("boxes") if isinstance(f.get("boxes"), list) else [],
            }
        )
    if not frames_out:
        clear_session()
        return {
            "ok": False,
            "saved": 0,
            "message": "当前样本无本地路径（请用桌面壳导入），无法记忆",
        }

    labels = payload.get("labels") if isinstance(payload.get("labels"), list) else []
    labels_out = []
    for l in labels:
        if not isinstance(l, dict) or not l.get("name"):
            continue
        labels_out.append(
            {
                "name": str(l.get("name")),
                "color": str(l.get("color") or "#6366f1"),
                "visible": l.get("visible") is not False,
            }
        )

    data = {
        "version": SESSION_VERSION,
        "savedAt": time.time(),
        "currentIndex": int(payload.get("currentIndex") or 0),
        "activeLabel": str(payload.get("activeLabel") or ""),
        "currentFilter": str(payload.get("currentFilter") or "all"),
        "labels": labels_out,
        "frames": frames_out,
    }
    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "ok": True,
        "saved": len(frames_out),
        "message": f"已记忆 {len(frames_out)} 张样本",
    }


def load_session() -> dict[str, Any]:
    """Load draft and rehydrate file:// urls; drop missing files."""
    if not SESSION_PATH.is_file():
        return {"ok": False, "frames": [], "message": "无草稿"}
    try:
        raw = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "frames": [], "message": f"草稿损坏：{exc}"}
    if not isinstance(raw, dict):
        return {"ok": False, "frames": [], "message": "草稿格式无效"}

    frames_in = raw.get("frames") or []
    frames_out: list[dict[str, Any]] = []
    missing = 0
    for f in frames_in:
        if not isinstance(f, dict):
            continue
        path = str(f.get("path") or "").strip()
        if not path:
            missing += 1
            continue
        p = Path(path)
        if not p.is_file():
            missing += 1
            continue
        resolved = str(p.resolve())
        frames_out.append(
            {
                "id": len(frames_out) + 1,
                "path": resolved,
                "name": p.name,
                "shortName": str(f.get("shortName") or p.name[:12]),
                "fullName": str(f.get("fullName") or p.name),
                "status": f.get("status")
                if f.get("status") in ("pass", "reject", "pending")
                else "pending",
                "note": str(f.get("note") or ""),
                "vlmText": str(f.get("vlmText") or ""),
                "boxes": f.get("boxes") if isinstance(f.get("boxes"), list) else [],
                "url": QUrl.fromLocalFile(resolved).toString(),
            }
        )
    if not frames_out:
        return {
            "ok": False,
            "frames": [],
            "missing": missing,
            "message": "草稿中的图像文件已不存在",
        }

    idx = int(raw.get("currentIndex") or 0)
    if idx < 0 or idx >= len(frames_out):
        idx = 0
    return {
        "ok": True,
        "savedAt": raw.get("savedAt"),
        "currentIndex": idx,
        "activeLabel": str(raw.get("activeLabel") or ""),
        "currentFilter": str(raw.get("currentFilter") or "all"),
        "labels": raw.get("labels") if isinstance(raw.get("labels"), list) else [],
        "frames": frames_out,
        "missing": missing,
        "message": f"可恢复 {len(frames_out)} 张"
        + (f"（缺 {missing} 张）" if missing else ""),
    }
