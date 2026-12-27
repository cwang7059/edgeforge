"""List / delete AnyLabeling AI prelabel weight caches under xanylabeling_data/models."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _work_dir() -> Path:
    try:
        from anylabeling.views.common.device_manager import get_work_directory

        return Path(get_work_directory())
    except Exception:  # noqa: BLE001
        return Path.home()


def models_root() -> Path:
    return (_work_dir() / "xanylabeling_data" / "models").resolve()


def _fmt_bytes(n: int) -> str:
    v = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if v < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(v)} {unit}"
            return f"{v:.1f} {unit}"
        v /= 1024.0
    return f"{v:.1f} GB"


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return ""


def list_ai_model_cache(*, limit: int = 100) -> dict[str, Any]:
    root = models_root()
    if not root.is_dir():
        return {
            "ok": True,
            "root": str(root),
            "models": [],
            "count": 0,
            "message": "暂无 AI 预标缓存（首次推理时会按镜像源下载）",
        }
    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        children = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        children = []
    for p in children:
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0.0
        size = _dir_size(p)
        rows.append(
            (
                mtime,
                {
                    "name": p.name,
                    "path": str(p.resolve()),
                    "size_bytes": size,
                    "size_label": _fmt_bytes(size),
                    "modified_at": _mtime_iso(p),
                },
            )
        )
    rows.sort(key=lambda x: x[0], reverse=True)
    models = [r for _, r in rows[: max(1, min(int(limit or 100), 200))]]
    return {
        "ok": True,
        "root": str(root),
        "models": models,
        "count": len(models),
        "message": f"已缓存 {len(models)} 个模型目录",
    }


def delete_ai_model_cache(path: str | Path) -> dict[str, Any]:
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少缓存路径"}
    target = Path(raw).expanduser().resolve()
    root = models_root()
    try:
        target.relative_to(root)
    except ValueError:
        return {"ok": False, "message": "只能删除 xanylabeling_data/models 下的缓存"}
    if not target.exists():
        return {"ok": False, "message": "缓存不存在"}
    try:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除缓存 {target.name}", "path": str(target)}
