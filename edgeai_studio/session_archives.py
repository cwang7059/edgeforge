"""Named annotate session archives under userdata/annotate_archives/."""

from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QUrl

from edgeai_studio.annotate_session import SESSION_VERSION, load_session, save_session
from edgeai_studio.paths import USERDATA_DIR

ARCHIVES_DIR = USERDATA_DIR / "annotate_archives"


def _safe_name(name: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", (name or "").strip(), flags=re.UNICODE)
    s = s.strip("._") or "archive"
    return s[:48]


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return ""


def archive_session(payload: dict[str, Any] | None, name: str = "") -> dict[str, Any]:
    """Save a named copy of the current session payload."""
    title = str(name or "").strip() or datetime.now().strftime("归档_%Y%m%d_%H%M%S")
    # Reuse save_session shaping via temp write then copy
    result = save_session(payload)
    if not result.get("ok") or int(result.get("saved") or 0) <= 0:
        return {
            "ok": False,
            "message": result.get("message") or "当前没有可归档的样本",
        }
    from edgeai_studio.annotate_session import SESSION_PATH

    if not SESSION_PATH.is_file():
        return {"ok": False, "message": "草稿写入失败，无法归档"}

    ARCHIVES_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    folder = ARCHIVES_DIR / f"{stamp}_{_safe_name(title)}"
    folder.mkdir(parents=True, exist_ok=False)
    dest = folder / "session.json"
    try:
        raw = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw["archiveName"] = title
            raw["archivedAt"] = time.time()
            dest.write_text(
                json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        else:
            shutil.copy2(SESSION_PATH, dest)
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(folder, ignore_errors=True)
        return {"ok": False, "message": f"归档失败：{exc}"}

    n = int(result.get("saved") or 0)
    return {
        "ok": True,
        "message": f"已归档「{title}」（{n} 张）",
        "name": title,
        "root": str(folder.resolve()),
        "path": str(dest.resolve()),
        "saved": n,
    }


def list_archives(*, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 300))
    if not ARCHIVES_DIR.is_dir():
        return []
    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        children = [p for p in ARCHIVES_DIR.iterdir() if p.is_dir()]
    except OSError:
        return []
    for child in children:
        sess = child / "session.json"
        if not sess.is_file():
            continue
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        name = child.name
        frame_n = 0
        box_n = 0
        try:
            raw = json.loads(sess.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                name = str(raw.get("archiveName") or name)
                frames = raw.get("frames") or []
                if isinstance(frames, list):
                    frame_n = len(frames)
                    for f in frames:
                        if isinstance(f, dict) and isinstance(f.get("boxes"), list):
                            box_n += len(f["boxes"])
        except Exception:  # noqa: BLE001
            pass
        rows.append(
            (
                mtime,
                {
                    "name": name,
                    "root": str(child.resolve()),
                    "path": str(sess.resolve()),
                    "frame_count": frame_n,
                    "box_count": box_n,
                    "modified_at": _mtime_iso(child),
                },
            )
        )
    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def load_archive(path: str | Path) -> dict[str, Any]:
    """Load an archive into the same shape as load_session()."""
    raw_path = str(path or "").strip()
    if not raw_path:
        return {"ok": False, "frames": [], "message": "缺少路径"}
    target = Path(raw_path).expanduser().resolve()
    if target.is_dir():
        target = target / "session.json"
    try:
        target.relative_to(ARCHIVES_DIR.resolve())
    except ValueError:
        return {"ok": False, "frames": [], "message": "只能加载 annotate_archives/ 下的归档"}
    if not target.is_file():
        return {"ok": False, "frames": [], "message": "归档不存在"}

    # Temporarily swap SESSION_PATH content via load logic
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "frames": [], "message": f"归档损坏：{exc}"}
    if not isinstance(data, dict):
        return {"ok": False, "frames": [], "message": "归档格式无效"}

    # Write as current draft then load_session for URL rehydrate
    from edgeai_studio.annotate_session import SESSION_PATH

    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    loaded = load_session()
    if loaded.get("ok"):
        loaded["archiveName"] = str(data.get("archiveName") or target.parent.name)
        loaded["message"] = f"已恢复归档「{loaded['archiveName']}」· {loaded.get('message') or ''}"
    return loaded


def delete_archive(path: str | Path) -> dict[str, Any]:
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少路径"}
    target = Path(raw).expanduser().resolve()
    if target.is_file():
        target = target.parent
    base = ARCHIVES_DIR.resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return {"ok": False, "message": "只能删除 annotate_archives/ 下的归档"}
    if target == base or not target.is_dir():
        return {"ok": False, "message": "无效归档目录"}
    try:
        shutil.rmtree(target)
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除归档 {target.name}", "root": str(target)}
