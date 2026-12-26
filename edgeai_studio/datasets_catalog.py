"""Local exported YOLO datasets under userdata/datasets/."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from edgeai_studio.paths import DATASETS_DIR
from edgeai_studio.train_dataset import inspect_train_dataset

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _file_url(path: Path) -> str:
    """Build file:// URL without requiring Qt (controller may rehydrate if needed)."""
    try:
        from PyQt6.QtCore import QUrl

        return QUrl.fromLocalFile(str(path)).toString()
    except Exception:  # noqa: BLE001
        resolved = path.resolve().as_posix()
        if resolved.startswith("/"):
            return "file://" + resolved
        return "file:///" + resolved


def _ensure_under_datasets(path: str | Path) -> Path:
    """Resolve path and require it under DATASETS_DIR (file or dir)."""
    raw = str(path or "").strip()
    if not raw:
        raise ValueError("缺少路径")
    target = Path(raw).expanduser().resolve()
    base = DATASETS_DIR.resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("只能访问 userdata/datasets/ 下的导出数据集") from exc
    return target


def _yolo_line_to_box(
    line: str, class_names: list[str], box_id: int
) -> dict[str, Any] | None:
    parts = line.strip().split()
    if len(parts) < 5:
        return None
    try:
        cid = int(float(parts[0]))
        cx, cy, nw, nh = (float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4]))
    except ValueError:
        return None
    if nw <= 0 or nh <= 0:
        return None
    label = (
        class_names[cid]
        if 0 <= cid < len(class_names)
        else f"class_{cid}"
    )
    x = (cx - nw / 2.0) * 100.0
    y = (cy - nh / 2.0) * 100.0
    w = nw * 100.0
    h = nh * 100.0
    return {
        "id": box_id,
        "type": "rect",
        "x": max(0.0, min(100.0, x)),
        "y": max(0.0, min(100.0, y)),
        "w": max(0.0, min(100.0, w)),
        "h": max(0.0, min(100.0, h)),
        "label": label,
        "visible": True,
    }


def load_yolo_dataset_frames(
    path: str | Path,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    """Parse a YOLO export into Studio import-compatible files (with boxes)."""
    try:
        target = _ensure_under_datasets(path)
    except ValueError as exc:
        return {"ok": False, "message": str(exc), "files": [], "labels": []}

    try:
        info = inspect_train_dataset(target if target.is_file() else target)
    except ValueError as exc:
        return {"ok": False, "message": str(exc), "files": [], "labels": []}

    images_dir = Path(info.train_images_dir)
    labels_dir = Path(info.labels_dir)
    class_names = list(info.class_names or ())
    if not images_dir.is_dir():
        return {
            "ok": False,
            "message": f"找不到图片目录：{images_dir}",
            "files": [],
            "labels": class_names,
        }

    try:
        images = sorted(
            p
            for p in images_dir.iterdir()
            if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
        )
    except OSError as exc:
        return {
            "ok": False,
            "message": f"读取图片失败：{exc}",
            "files": [],
            "labels": class_names,
        }

    total = len(images)
    cap = limit if limit is not None else total
    cap = max(0, min(int(cap), total))
    images = images[:cap] if limit is not None else images

    files: list[dict[str, Any]] = []
    box_seq = 1
    for img in images:
        lbl = labels_dir / f"{img.stem}.txt"
        boxes: list[dict[str, Any]] = []
        if lbl.is_file():
            try:
                text = lbl.read_text(encoding="utf-8")
            except OSError:
                text = ""
            for raw in text.splitlines():
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                box = _yolo_line_to_box(line, class_names, box_seq)
                if box:
                    boxes.append(box)
                    box_seq += 1
        files.append(
            {
                "name": img.name,
                "path": str(img.resolve()),
                "url": _file_url(img.resolve()),
                "boxes": boxes,
                "status": "pending",
            }
        )

    return {
        "ok": True,
        "message": f"已解析 {len(files)} / {total} 张",
        "name": info.display_name,
        "root": info.root,
        "data_yaml": info.data_yaml,
        "total": total,
        "shown": len(files),
        "truncated": limit is not None and total > len(files),
        "files": files,
        "labels": class_names,
    }


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return ""


def _read_dataset_meta(folder: Path) -> dict[str, Any]:
    meta_path = folder / "studio_meta.json"
    if not meta_path.is_file():
        return {}
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _folder_size_bytes(folder: Path) -> int:
    total = 0
    try:
        for p in folder.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def save_dataset_meta(
    path: str | Path, *, name: str = "", note: str = ""
) -> dict[str, Any]:
    """Write display name / note beside a YOLO export folder."""
    try:
        target = _ensure_under_datasets(path)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    if target.is_file():
        target = target.parent
    if not target.is_dir():
        return {"ok": False, "message": "数据集目录不存在"}
    meta = _read_dataset_meta(target)
    title = str(name or "").strip()
    if title:
        meta["display_name"] = title[:80]
    meta["note"] = str(note or "")[:500]
    meta["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    try:
        (target / "studio_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        return {"ok": False, "message": f"保存备注失败：{exc}"}
    return {
        "ok": True,
        "message": "已更新数据集名称/备注",
        "root": str(target.resolve()),
        "display_name": meta.get("display_name") or target.name,
        "note": meta.get("note") or "",
    }


def _list_coco_export_row(child: Path, meta: dict[str, Any], size_b: int, size_label: str) -> dict[str, Any]:
    """Build catalog row for COCO package (images/ + annotations.json)."""
    ann = child / "annotations.json"
    images_dir = child / "images"
    image_count = 0
    label_count = 0
    class_names: list[str] = []
    try:
        if images_dir.is_dir():
            image_count = sum(1 for p in images_dir.iterdir() if p.suffix.lower() in _IMAGE_EXTS)
    except OSError:
        image_count = 0
    try:
        raw = json.loads(ann.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            anns = raw.get("annotations") if isinstance(raw.get("annotations"), list) else []
            cats = raw.get("categories") if isinstance(raw.get("categories"), list) else []
            label_count = len(anns)
            class_names = [
                str(c.get("name") or "").strip()
                for c in cats
                if isinstance(c, dict) and str(c.get("name") or "").strip()
            ]
    except Exception:  # noqa: BLE001
        pass
    display = str(meta.get("display_name") or "").strip() or child.name
    return {
        "name": display,
        "folder_name": child.name,
        "note": str(meta.get("note") or ""),
        "root": str(child.resolve()),
        "data_yaml": "",
        "annotations_json": str(ann.resolve()) if ann.is_file() else "",
        "format": "coco",
        "image_count": image_count,
        "label_count": label_count,
        "class_names": class_names,
        "size_bytes": size_b,
        "size_label": size_label,
        "modified_at": _mtime_iso(child),
        "ok": ann.is_file() and image_count > 0,
    }


def list_exported_datasets(*, limit: int = 200) -> list[dict[str, Any]]:
    """Scan DATASETS_DIR for YOLO (data.yaml) and COCO (annotations.json) exports."""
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
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        meta = _read_dataset_meta(child)
        size_b = _folder_size_bytes(child)
        size_label = (
            f"{size_b / (1024 ** 2):.1f} MB" if size_b >= 1024**2 else f"{max(1, size_b // 1024)} KB"
        )

        yaml = child / "data.yaml"
        if not yaml.is_file():
            yaml = child / "data.yml"
        if yaml.is_file():
            try:
                info = inspect_train_dataset(yaml)
                display = str(meta.get("display_name") or "").strip() or (
                    info.display_name or child.name
                )
                rows.append(
                    (
                        mtime,
                        {
                            "name": display,
                            "folder_name": child.name,
                            "note": str(meta.get("note") or ""),
                            "root": info.root or str(child.resolve()),
                            "data_yaml": info.data_yaml,
                            "format": "yolo",
                            "image_count": int(info.image_count or 0),
                            "label_count": int(info.label_count or 0),
                            "class_names": list(info.class_names or ()),
                            "size_bytes": size_b,
                            "size_label": size_label,
                            "modified_at": _mtime_iso(child),
                            "ok": True,
                        },
                    )
                )
            except Exception:  # noqa: BLE001
                display = str(meta.get("display_name") or "").strip() or child.name
                rows.append(
                    (
                        mtime,
                        {
                            "name": display,
                            "folder_name": child.name,
                            "note": str(meta.get("note") or ""),
                            "root": str(child.resolve()),
                            "data_yaml": str(yaml.resolve()),
                            "format": "yolo",
                            "image_count": 0,
                            "label_count": 0,
                            "class_names": [],
                            "size_bytes": size_b,
                            "size_label": size_label,
                            "modified_at": _mtime_iso(child),
                            "ok": False,
                        },
                    )
                )
            continue

        # COCO package: annotations.json + images/
        if (child / "annotations.json").is_file():
            rows.append((mtime, _list_coco_export_row(child, meta, size_b, size_label)))

    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def delete_exported_dataset(path: str | Path) -> dict[str, Any]:
    """Delete a dataset folder only if it lives under DATASETS_DIR."""
    try:
        target = _ensure_under_datasets(path)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}

    # Allow data.yaml path → delete its parent dataset root
    if target.is_file():
        target = target.parent

    base = DATASETS_DIR.resolve()
    if target == base:
        return {"ok": False, "message": "不能删除 datasets 根目录"}
    if not target.exists():
        return {"ok": False, "message": "目录不存在（可能已删除）"}
    if not target.is_dir():
        return {"ok": False, "message": "目标不是目录"}

    try:
        shutil.rmtree(target)
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除 {target.name}", "root": str(target)}
