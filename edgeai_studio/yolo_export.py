"""将 Studio 帧导出为 Ultralytics YOLO 检测工程（images / labels / data.yaml）。"""

from __future__ import annotations

import re
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from edgeai_studio.label_io import _image_size
from edgeai_studio.paths import DATASETS_DIR, REPO_ROOT
from edgeai_studio.train_dataset import TrainDatasetInfo, inspect_train_dataset


@dataclass(frozen=True)
class YoloExportResult:
    data_yaml: str
    root: str
    image_count: int
    label_count: int
    class_names: tuple[str, ...]
    skipped: int
    message: str
    dataset: dict[str, Any]

    def to_js_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["class_names"] = list(self.class_names)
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


def _box_to_yolo_line(
    box: dict, class_id: int
) -> str | None:
    """Studio percent box → YOLO line ``cls cx cy w h`` (normalized)."""
    if not isinstance(box, dict):
        return None
    btype = str(box.get("type") or "rect").lower()
    if btype in ("", "rect", "rectangle"):
        x = float(box.get("x") or 0)
        y = float(box.get("y") or 0)
        w = float(box.get("w") or 0)
        h = float(box.get("h") or 0)
        if w <= 0 or h <= 0:
            return None
        cx = (x + w / 2.0) / 100.0
        cy = (y + h / 2.0) / 100.0
        nw = w / 100.0
        nh = h / 100.0
    elif btype == "polygon":
        pts = box.get("points") or []
        xs = [float(p.get("x") or 0) for p in pts if isinstance(p, dict)]
        ys = [float(p.get("y") or 0) for p in pts if isinstance(p, dict)]
        if len(xs) < 3:
            return None
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return None
        cx = (x0 + w / 2.0) / 100.0
        cy = (y0 + h / 2.0) / 100.0
        nw = w / 100.0
        nh = h / 100.0
    else:
        # polyline / point 等不进入检测训练
        return None

    def _clamp01(v: float) -> float:
        return max(0.0, min(1.0, v))

    cx, cy, nw, nh = map(_clamp01, (cx, cy, nw, nh))
    if nw <= 0 or nh <= 0:
        return None
    return f"{class_id} {cx:.6f} {cy:.6f} {nw:.6f} {nh:.6f}"


def _collect_class_names(frames: list[dict]) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    for frame in frames or []:
        for box in frame.get("boxes") or []:
            if not isinstance(box, dict):
                continue
            label = str(box.get("label") or "object").strip() or "object"
            if label not in seen:
                seen.add(label)
                names.append(label)
    return names


def _write_data_yaml(root: Path, class_names: list[str]) -> Path:
    root = root.resolve()
    # Ultralytics 在 Windows 上对正斜杠更稳
    path_str = str(root).replace("\\", "/")
    lines = [
        f"path: {path_str}",
        "train: images",
        "val: images",
        "names:",
    ]
    for i, name in enumerate(class_names):
        safe = name.replace(":", "_").replace("\n", " ").strip() or f"class_{i}"
        lines.append(f"  {i}: {safe}")
    lines.append("")
    out = root / "data.yaml"
    out.write_text("\n".join(lines), encoding="utf-8")
    (root / "classes.txt").write_text(
        "\n".join(class_names) + ("\n" if class_names else ""),
        encoding="utf-8",
    )
    return out


def export_frames_yolo(
    frames: list[dict],
    out_dir: str | Path,
    *,
    copy_images: bool = True,
) -> YoloExportResult:
    """
    写出 YOLO 工程目录。

    - ``images/``：复制（或硬链失败则复制）源图
    - ``labels/``：同名 ``.txt``（矩形 / 多边形外接框）
    - ``data.yaml`` + ``classes.txt``
    """
    root = Path(out_dir).expanduser().resolve()
    images_dir = root / "images"
    labels_dir = root / "labels"
    images_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)

    class_names = _collect_class_names(frames)
    if not class_names:
        raise ValueError("没有可用的类别标签，请先完成标注再导出")
    name_to_id = {n: i for i, n in enumerate(class_names)}

    used_names: set[str] = set()
    exported = 0
    skipped = 0
    label_files = 0

    for frame in frames or []:
        src = Path(str((frame or {}).get("path") or "")).expanduser()
        if not src.is_file():
            skipped += 1
            continue
        boxes = frame.get("boxes") or []
        lines: list[str] = []
        for box in boxes:
            label = str((box or {}).get("label") or "object").strip() or "object"
            cid = name_to_id.get(label)
            if cid is None:
                continue
            line = _box_to_yolo_line(box, cid)
            if line:
                lines.append(line)

        # 无有效检测框时跳过（避免空样本进 train）
        if not lines:
            # 仍校验尺寸，便于报错路径
            w = float(frame.get("imageWidth") or 0)
            h = float(frame.get("imageHeight") or 0)
            if not w or not h:
                w, h = _image_size(src)
            skipped += 1
            continue

        suffix = src.suffix.lower() or ".jpg"
        if suffix not in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
            suffix = ".jpg"
        out_name = _unique_name(_safe_stem(src.name), suffix, used_names)
        dest_img = images_dir / out_name
        dest_lbl = labels_dir / (Path(out_name).stem + ".txt")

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

        dest_lbl.write_text("\n".join(lines) + "\n", encoding="utf-8")
        exported += 1
        label_files += 1

    if exported <= 0:
        raise ValueError(
            "没有可导出的检测框样本（矩形/多边形）。"
            "折线等类型不会写入 YOLO 检测标签。"
        )

    yaml_path = _write_data_yaml(root, class_names)
    info: TrainDatasetInfo = inspect_train_dataset(yaml_path)
    msg = (
        f"已导出 YOLO 工程：{exported} 张图 / {label_files} 个标签"
        + (f"，跳过 {skipped}" if skipped else "")
        + f" → {yaml_path}"
    )
    return YoloExportResult(
        data_yaml=str(yaml_path),
        root=str(root),
        image_count=exported,
        label_count=label_files,
        class_names=tuple(class_names),
        skipped=skipped,
        message=msg,
        dataset=info.to_js_dict(),
    )


def default_export_root(repo_root: Path | None = None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    root = (repo_root or REPO_ROOT).resolve()
    base = DATASETS_DIR if root == REPO_ROOT.resolve() else (root / "userdata" / "datasets")
    return (base / f"yolo_{stamp}").resolve()
