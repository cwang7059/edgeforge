"""将 Studio 帧导出为 COCO 检测工程（images/ + annotations.json）。"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from edgeai_studio.label_io import _image_size
from edgeai_studio.paths import DATASETS_DIR, REPO_ROOT


@dataclass(frozen=True)
class CocoExportResult:
    root: str
    annotations_json: str
    image_count: int
    annotation_count: int
    class_names: tuple[str, ...]
    skipped: int
    message: str

    def to_js_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["class_names"] = list(self.class_names)
        d["ok"] = True
        return d


def _safe_stem(name: str) -> str:
    stem = Path(name).stem or "image"
    stem = re.sub(r"[^\w\-.]+", "_", stem, flags=re.UNICODE).strip("._") or "image"
    return stem[:80]


def _unique_name(stem: str, suffix: str, used: set[str]) -> str:
    base = f"{stem}{suffix}"
    if base not in used:
        used.add(base)
        return base
    i = 2
    while True:
        cand = f"{stem}_{i}{suffix}"
        if cand not in used:
            used.add(cand)
            return cand
        i += 1


def _collect_class_names(frames: list[dict]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for frame in frames or []:
        for box in frame.get("boxes") or []:
            if not isinstance(box, dict):
                continue
            lab = str(box.get("label") or "object").strip() or "object"
            if lab not in seen:
                seen.add(lab)
                names.append(lab)
    return names


def _box_to_coco_bbox(box: dict, width: float, height: float) -> list[float] | None:
    """Studio percent → COCO xywh pixels."""
    if not isinstance(box, dict):
        return None
    btype = str(box.get("type") or "rect").lower()
    if btype in ("", "rect", "rectangle"):
        x = float(box.get("x") or 0) / 100.0 * width
        y = float(box.get("y") or 0) / 100.0 * height
        w = float(box.get("w") or 0) / 100.0 * width
        h = float(box.get("h") or 0) / 100.0 * height
    elif btype == "polygon":
        pts = box.get("points") or []
        xs = [float(p.get("x") or 0) / 100.0 * width for p in pts if isinstance(p, dict)]
        ys = [float(p.get("y") or 0) / 100.0 * height for p in pts if isinstance(p, dict)]
        if len(xs) < 3:
            return None
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        x, y, w, h = x0, y0, x1 - x0, y1 - y0
    else:
        return None
    if w <= 0 or h <= 0:
        return None
    return [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]


def export_frames_coco(
    frames: list[dict],
    out_dir: str | Path,
    *,
    copy_images: bool = True,
) -> CocoExportResult:
    root = Path(out_dir).expanduser().resolve()
    images_dir = root / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    class_names = _collect_class_names(frames)
    if not class_names:
        raise ValueError("没有可用的类别标签，请先完成标注再导出")
    name_to_id = {n: i + 1 for i, n in enumerate(class_names)}

    categories = [
        {"id": i + 1, "name": n, "supercategory": "object"}
        for i, n in enumerate(class_names)
    ]
    images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    used_names: set[str] = set()
    exported = 0
    skipped = 0
    ann_id = 1

    for frame in frames or []:
        src = Path(str((frame or {}).get("path") or "")).expanduser()
        if not src.is_file():
            skipped += 1
            continue
        boxes = [b for b in (frame.get("boxes") or []) if isinstance(b, dict)]
        w = float(frame.get("imageWidth") or 0)
        h = float(frame.get("imageHeight") or 0)
        if not w or not h:
            w, h = _image_size(src)

        valid: list[tuple[dict, list[float]]] = []
        for box in boxes:
            bbox = _box_to_coco_bbox(box, w, h)
            if bbox:
                valid.append((box, bbox))
        if not valid:
            skipped += 1
            continue

        suffix = src.suffix.lower() or ".jpg"
        if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
            suffix = ".jpg"
        out_name = _unique_name(_safe_stem(src.name), suffix, used_names)
        dest_img = images_dir / out_name
        if copy_images:
            try:
                shutil.copy2(src, dest_img)
            except OSError as exc:
                raise OSError(f"复制图像失败：{src.name} → {exc}") from exc
        else:
            if dest_img.exists() or dest_img.is_symlink():
                dest_img.unlink()
            try:
                dest_img.hardlink_to(src)
            except OSError:
                shutil.copy2(src, dest_img)

        image_id = exported + 1
        images.append(
            {
                "id": image_id,
                "file_name": out_name,
                "width": int(w),
                "height": int(h),
            }
        )
        for box, bbox in valid:
            label = str(box.get("label") or "object").strip() or "object"
            cat = name_to_id.get(label)
            if cat is None:
                continue
            x, y, bw, bh = bbox
            annotations.append(
                {
                    "id": ann_id,
                    "image_id": image_id,
                    "category_id": cat,
                    "bbox": bbox,
                    "area": round(bw * bh, 2),
                    "iscrowd": 0,
                    "segmentation": [],
                }
            )
            ann_id += 1
        exported += 1

    if exported <= 0:
        raise ValueError(
            "没有可导出的检测框样本（矩形/多边形）。"
            "折线等类型不会写入 COCO 检测标注。"
        )

    payload = {
        "info": {
            "description": "EdgeAI Studio COCO export",
            "version": "1.0",
            "year": datetime.now().year,
            "date_created": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        },
        "licenses": [],
        "images": images,
        "annotations": annotations,
        "categories": categories,
    }
    ann_path = root / "annotations.json"
    ann_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (root / "classes.txt").write_text(
        "\n".join(class_names) + ("\n" if class_names else ""),
        encoding="utf-8",
    )
    msg = (
        f"已导出 COCO 工程：{exported} 张图 / {len(annotations)} 个标注"
        + (f"，跳过 {skipped}" if skipped else "")
        + f" → {ann_path}"
    )
    return CocoExportResult(
        root=str(root),
        annotations_json=str(ann_path),
        image_count=exported,
        annotation_count=len(annotations),
        class_names=tuple(class_names),
        skipped=skipped,
        message=msg,
    )


def default_coco_export_root(repo_root: Path | None = None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    root = (repo_root or REPO_ROOT).resolve()
    base = DATASETS_DIR if root == REPO_ROOT.resolve() else (root / "userdata" / "datasets")
    return (base / f"coco_{stamp}").resolve()
