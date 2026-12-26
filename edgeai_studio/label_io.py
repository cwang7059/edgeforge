"""Load X-AnyLabeling / LabelMe sidecar JSON into Studio HTML box schema."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


_PALETTE = ["#6366f1", "#f43f5e", "#10b981", "#f59e0b", "#06b6d4", "#a855f7"]


def sidecar_json_path(image_path: str | Path) -> Path | None:
    cand = Path(image_path).with_suffix(".json")
    return cand if cand.is_file() else None


def _pct(value: float, total: float) -> float:
    if not total:
        return 0.0
    return round(100.0 * float(value) / float(total), 2)


def _rect_from_points(points: list) -> tuple[float, float, float, float] | None:
    if not points:
        return None
    xs = [float(p[0]) for p in points if len(p) >= 2]
    ys = [float(p[1]) for p in points if len(p) >= 2]
    if not xs or not ys:
        return None
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    return xmin, ymin, max(0.0, xmax - xmin), max(0.0, ymax - ymin)


def shapes_to_studio_boxes(
    data: dict[str, Any], *, box_id_base: int = 1
) -> tuple[list[dict], list[str]]:
    """Convert label JSON shapes → percent-based Studio boxes + label names."""
    width = float(data.get("imageWidth") or 0)
    height = float(data.get("imageHeight") or 0)
    boxes: list[dict] = []
    labels: list[str] = []
    for i, shape in enumerate(data.get("shapes") or []):
        if not isinstance(shape, dict):
            continue
        label = str(shape.get("label") or "object").strip() or "object"
        if label not in labels:
            labels.append(label)
        points = shape.get("points") or []
        shape_type = str(shape.get("shape_type") or "rectangle").lower()
        conf = shape.get("score")
        try:
            conf = float(conf) if conf is not None else None
        except (TypeError, ValueError):
            conf = None
        color = shape.get("fill_color") or shape.get("color")
        if not isinstance(color, str) or not color.startswith("#"):
            color = _PALETTE[len(labels) % len(_PALETTE)]

        box_id = box_id_base + i
        if shape_type in ("rectangle", "rotation"):
            rect = _rect_from_points(points)
            if not rect:
                continue
            x, y, w, h = rect
            boxes.append(
                {
                    "id": box_id,
                    "type": "rect",
                    "label": label,
                    "color": color,
                    "conf": conf,
                    "x": _pct(x, width),
                    "y": _pct(y, height),
                    "w": _pct(w, width),
                    "h": _pct(h, height),
                    "visible": True,
                    "source": "JSON",
                }
            )
        elif shape_type in ("polygon", "linestrip", "line", "lines"):
            if len(points) < 2:
                continue
            pct_pts = [
                {"x": _pct(p[0], width), "y": _pct(p[1], height)}
                for p in points
                if len(p) >= 2
            ]
            if len(pct_pts) < 2:
                continue
            boxes.append(
                {
                    "id": box_id,
                    "type": "polygon" if shape_type == "polygon" else "polyline",
                    "label": label,
                    "color": color,
                    "conf": conf,
                    "points": pct_pts,
                    "visible": True,
                    "source": "JSON",
                }
            )
        elif shape_type == "point" and points:
            p = points[0]
            if len(p) < 2:
                continue
            boxes.append(
                {
                    "id": box_id,
                    "type": "polyline",
                    "label": label,
                    "color": color,
                    "conf": conf,
                    "points": [
                        {"x": _pct(p[0], width), "y": _pct(p[1], height)},
                        {"x": _pct(p[0], width), "y": _pct(p[1], height)},
                    ],
                    "visible": True,
                    "source": "JSON",
                }
            )
    return boxes, labels


def _image_size(image_path: Path) -> tuple[float, float]:
    """Read width/height without fully decoding the image when possible."""
    try:
        from PIL import Image

        with Image.open(image_path) as im:
            w, h = im.size
            if w and h:
                return float(w), float(h)
    except Exception:
        pass
    try:
        from PyQt6.QtGui import QImageReader

        reader = QImageReader(str(image_path))
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            return float(size.width()), float(size.height())
    except Exception:
        pass
    return 0.0, 0.0


def checked_to_studio_status(checked: Any) -> str:
    """Map LabelMe / AnyLabeling ``checked`` → studio QC status."""
    if checked == "failed":
        return "reject"
    if checked is True or checked == "true" or checked == "True":
        return "pass"
    return "pending"


def load_sidecar_for_image(
    image_path: str | Path, *, box_id_base: int = 1
) -> tuple[list[dict], list[str], str]:
    """Return (boxes, label_names, qc_status). Status comes from JSON ``checked`` only."""
    image = Path(image_path)
    path = sidecar_json_path(image)
    if path is None:
        return [], [], "pending"
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return [], [], "pending"
    if not isinstance(data, dict):
        return [], [], "pending"
    if not data.get("imageWidth") or not data.get("imageHeight"):
        w, h = _image_size(image)
        if w and h:
            data = {**data, "imageWidth": w, "imageHeight": h}
    boxes, names = shapes_to_studio_boxes(data, box_id_base=box_id_base)
    status = checked_to_studio_status(data.get("checked"))
    return boxes, names, status


def _px(pct: float, total: float) -> float:
    return round(float(pct) / 100.0 * float(total), 2) if total else 0.0


def studio_boxes_to_shapes(
    boxes: list[dict], width: float, height: float
) -> list[dict]:
    """Studio percent boxes → X-AnyLabeling / LabelMe shapes (pixel points)."""
    shapes: list[dict] = []
    for b in boxes or []:
        if not isinstance(b, dict):
            continue
        label = str(b.get("label") or "object").strip() or "object"
        btype = str(b.get("type") or "rect").lower()
        color = b.get("color") if isinstance(b.get("color"), str) else None
        score = b.get("conf")
        try:
            score = float(score) if score is not None else None
        except (TypeError, ValueError):
            score = None

        shape: dict[str, Any] = {
            "label": label,
            "score": score,
            "points": [],
            "group_id": None,
            "description": "",
            "difficult": False,
            "shape_type": "rectangle",
            "flags": {},
            "attributes": {},
            "kie_linking": [],
        }
        if color and color.startswith("#"):
            shape["fill_color"] = color

        if btype in ("", "rect", "rectangle"):
            x = _px(b.get("x", 0), width)
            y = _px(b.get("y", 0), height)
            w = _px(b.get("w", 0), width)
            h = _px(b.get("h", 0), height)
            shape["shape_type"] = "rectangle"
            shape["points"] = [
                [x, y],
                [x + w, y],
                [x + w, y + h],
                [x, y + h],
            ]
        elif btype == "polygon":
            pts = b.get("points") or []
            if len(pts) < 3:
                continue
            shape["shape_type"] = "polygon"
            shape["points"] = [
                [_px(p.get("x", 0), width), _px(p.get("y", 0), height)]
                for p in pts
                if isinstance(p, dict)
            ]
        elif btype in ("polyline", "linestrip", "line"):
            pts = b.get("points") or []
            if len(pts) < 2:
                continue
            shape["shape_type"] = "linestrip"
            shape["points"] = [
                [_px(p.get("x", 0), width), _px(p.get("y", 0), height)]
                for p in pts
                if isinstance(p, dict)
            ]
        else:
            continue
        if not shape["points"]:
            continue
        shapes.append(shape)
    return shapes


def _status_to_checked(status: str | None):
    if status == "pass":
        return True
    if status == "reject":
        return "failed"
    return False


def save_sidecar_for_image(
    image_path: str | Path,
    boxes: list[dict],
    *,
    note: str = "",
    status: str | None = None,
    description: str = "",
    image_width: float | int | None = None,
    image_height: float | int | None = None,
) -> Path:
    """Write / overwrite image sidecar JSON next to the image file."""
    image = Path(image_path).resolve()
    if not image.is_file():
        raise FileNotFoundError(f"图像不存在：{image}")
    out = image.with_suffix(".json")

    existing: dict[str, Any] = {}
    if out.is_file():
        try:
            with out.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            existing = {}

    # Prefer known size (payload / existing JSON) over opening the image file.
    width = float(image_width or existing.get("imageWidth") or 0)
    height = float(image_height or existing.get("imageHeight") or 0)
    if not width or not height:
        width, height = _image_size(image)
    if not width or not height:
        raise ValueError(f"无法读取图像尺寸：{image.name}")

    shapes = studio_boxes_to_shapes(boxes, width, height)
    desc = description or note or existing.get("description") or ""
    data: dict[str, Any] = {
        "version": existing.get("version") or "3.0.0",
        "flags": existing.get("flags") if isinstance(existing.get("flags"), dict) else {},
        "shapes": shapes,
        "imagePath": image.name,
        "imageData": None,
        "imageHeight": int(height),
        "imageWidth": int(width),
        "description": desc,
        "checked": _status_to_checked(status),
    }
    # Keep unknown custom fields from previous file (except core ones we rewrite).
    for key, value in existing.items():
        if key not in data:
            data[key] = value

    tmp = out.with_suffix(".json.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
        tmp.replace(out)
    finally:
        if tmp.is_file():
            try:
                tmp.unlink()
            except OSError:
                pass
    return out


def save_frames_sidecars(frames: list[dict]) -> dict[str, Any]:
    """Save a list of studio frames to sidecar JSON files."""
    saved = 0
    failed: list[dict[str, str]] = []
    for frame in frames or []:
        path = (frame or {}).get("path") or ""
        if not path:
            failed.append({"path": "", "error": "缺少图像路径"})
            continue
        try:
            save_sidecar_for_image(
                path,
                frame.get("boxes") or [],
                note=str(frame.get("note") or ""),
                status=frame.get("status"),
                description=str(frame.get("vlmText") or frame.get("note") or ""),
                image_width=frame.get("imageWidth"),
                image_height=frame.get("imageHeight"),
            )
            saved += 1
        except Exception as exc:  # noqa: BLE001
            failed.append({"path": str(path), "error": str(exc)})
    return {
        "saved": saved,
        "failed": len(failed),
        "errors": failed[:8],
        "message": (
            f"已保存 {saved} 个标注文件"
            + (f"，失败 {len(failed)} 个" if failed else "")
        ),
    }
