"""Local exported YOLO datasets under userdata/datasets/."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from edgeai_studio.paths import DATASETS_DIR
from edgeai_studio.train_dataset import inspect_train_dataset


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return ""


def list_exported_datasets(*, limit: int = 200) -> list[dict[str, Any]]:
    """Scan DATASETS_DIR for folders that contain a valid-ish data.yaml."""
    limit = max(1, min(int(limit or 200), 500))
    root = DATASETS_DIR
    if not root.is_dir():
        return []

    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        children = list(root.iterdir())
    except OSError as exc:
        print(f"[Studio] datasets list failed: {exc}")
        return []

    for child in children:
        if not child.is_dir():
            continue
        yaml = child / "data.yaml"
        if not yaml.is_file():
            yaml = child / "data.yml"
        if not yaml.is_file():
            continue
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        try:
            info = inspect_train_dataset(yaml)
            rows.append(
                (
                    mtime,
                    {
                        "name": info.display_name or child.name,
                        "root": info.root or str(child.resolve()),
                        "data_yaml": info.data_yaml,
                        "image_count": int(info.image_count or 0),
                        "label_count": int(info.label_count or 0),
                        "class_names": list(info.class_names or ()),
                        "modified_at": _mtime_iso(child),
                        "ok": True,
                    },
                )
            )
        except Exception:  # noqa: BLE001
            rows.append(
                (
                    mtime,
                    {
                        "name": child.name,
                        "root": str(child.resolve()),
                        "data_yaml": str(yaml.resolve()),
                        "image_count": 0,
                        "label_count": 0,
                        "class_names": [],
                        "modified_at": _mtime_iso(child),
                        "ok": False,
                    },
                )
            )

    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def delete_exported_dataset(path: str | Path) -> dict[str, Any]:
    """Delete a dataset folder only if it lives under DATASETS_DIR."""
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少路径"}
    try:
        target = Path(raw).expanduser().resolve()
    except OSError as exc:
        return {"ok": False, "message": f"路径无效：{exc}"}

    base = DATASETS_DIR.resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return {"ok": False, "message": "只能删除 userdata/datasets/ 下的导出数据集"}

    if not target.exists():
        return {"ok": False, "message": "目录不存在（可能已删除）"}
    if not target.is_dir():
        return {"ok": False, "message": "目标不是目录"}
    if target == base:
        return {"ok": False, "message": "不能删除 datasets 根目录"}

    try:
        shutil.rmtree(target)
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除 {target.name}", "root": str(target)}
