"""Bridge EdgeAI Studio HTML ↔ AnyLabeling ModelManager (real ONNX inference)."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QImage

from edgeai_studio.label_io import _image_size, shapes_to_studio_boxes
from edgeai_studio.workers.base import StudioWorker

# One-shot detectors that need no interactive marks / text prompts.
_ONESHOT_TYPES = {
    "yolov5",
    "yolov6",
    "yolov7",
    "yolov8",
    "yolov9",
    "yolov10",
    "yolo11",
    "yolo12",
    "yolo26",
    "yolox",
    "yolo_nas",
    "rtdetr",
    "gold_yolo",
    "hyper_yolo",
    "u_rtdetr",
    "doclayout_yolo",
}

_SKIP_SUBSTR = (
    "_sam",
    "sam_",
    "grounding",
    "_track",
    "_cls",
    "_ram",
    "_pose",
    "segment_anything",
    "open_vision",
    "florence",
    "geco",
    "remote_server",
)


_READY_LOCK = threading.Lock()
_ANYLABELING_READY = False
_MODELS_LOCK = threading.Lock()
_MODELS_CACHE: list[dict[str, Any]] | None = None


def ensure_anylabeling_ready() -> None:
    """Initialize AnyLabeling config + Qt resources (safe to call repeatedly)."""
    global _ANYLABELING_READY
    from edgeai_studio.studio_prefs import apply_model_hub

    apply_model_hub()
    if _ANYLABELING_READY:
        return
    with _READY_LOCK:
        if _ANYLABELING_READY:
            return
        from anylabeling import config as anylabeling_config
        from anylabeling.config import get_config, get_work_directory
        from anylabeling.resources import resources as _resources  # noqa: F401

        config_path = os.path.join(get_work_directory(), ".xanylabelingrc")
        anylabeling_config.current_config_file = config_path
        get_config(config_path)
        _ANYLABELING_READY = True


def _is_oneshot_det(model_type: str, *, custom: bool = False) -> bool:
    if custom:
        return True
    t = (model_type or "").lower()
    if not t:
        return False
    if any(s in t for s in _SKIP_SUBSTR):
        return False
    if t in _ONESHOT_TYPES:
        return True
    # yolov8_obb / yolo11_seg etc. — allow plain det variants without skip tokens
    base = t.split("_")[0]
    return base in _ONESHOT_TYPES and "seg" not in t and "obb" not in t


def list_oneshot_models(*, refresh: bool = False) -> list[dict[str, Any]]:
    """Return detection models suitable for Studio one-click prelabel."""
    global _MODELS_CACHE
    if not refresh:
        with _MODELS_LOCK:
            if _MODELS_CACHE is not None:
                return list(_MODELS_CACHE)
    ensure_anylabeling_ready()
    from anylabeling.services.auto_labeling.model_manager import ModelManager

    mm = ModelManager()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cfg in mm.get_model_configs() or []:
        custom = bool(cfg.get("is_custom_model"))
        mtype = str(cfg.get("type") or "")
        if not _is_oneshot_det(mtype, custom=custom):
            continue
        config_file = str(cfg.get("config_file") or "")
        if not config_file or config_file in seen:
            continue
        seen.add(config_file)
        out.append(
            {
                "name": str(cfg.get("name") or ""),
                "display_name": str(
                    cfg.get("display_name") or cfg.get("name") or mtype
                ),
                "type": mtype,
                "config_file": config_file,
                "custom": custom,
            }
        )
    # Prefer smaller / commonly used first among builtins
    prefer = ("yolov8n", "yolo11n", "yolov5n", "yolov8s", "yolo11s")
    def _key(item: dict) -> tuple:
        name = (item.get("name") or "").lower()
        for i, p in enumerate(prefer):
            if p in name:
                return (0, i, item.get("display_name") or "")
        return (1 if not item.get("custom") else 0, 50, item.get("display_name") or "")

    out.sort(key=_key)
    with _MODELS_LOCK:
        _MODELS_CACHE = list(out)
    return out


def get_cached_oneshot_models() -> list[dict[str, Any]] | None:
    """Return cached model list without blocking on YAML scanning."""
    with _MODELS_LOCK:
        return list(_MODELS_CACHE) if _MODELS_CACHE is not None else None


def _shapes_to_studio(
    shapes: list, image_path: str | Path, *, box_id_base: int
) -> tuple[list[dict], list[str]]:
    path = Path(image_path)
    width, height = _image_size(path)
    dict_shapes: list[dict] = []
    for s in shapes or []:
        if hasattr(s, "to_dict"):
            dict_shapes.append(s.to_dict())
        elif isinstance(s, dict):
            dict_shapes.append(s)
    data = {
        "shapes": dict_shapes,
        "imageWidth": width,
        "imageHeight": height,
    }
    boxes, labels = shapes_to_studio_boxes(data, box_id_base=box_id_base)
    for b in boxes:
        b["source"] = "AI预标"
        if b.get("conf") is not None:
            try:
                b["conf"] = round(float(b["conf"]), 2)
            except (TypeError, ValueError):
                pass
    return boxes, labels


class AutoLabelWorker(StudioWorker):
    """Load AnyLabeling model (download if needed) and run inference off UI thread."""

    status = pyqtSignal(str)

    def __init__(
        self,
        *,
        config_file: str,
        paths: list[str],
        conf: float = 0.5,
        replace: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._config_file = config_file
        self._paths = [str(p) for p in paths if p]
        self._conf = float(conf)
        self._replace = bool(replace)
        self._load_hb_stop = threading.Event()
        self._load_hb_thread: threading.Thread | None = None
        self._download_active = False

    def execute(self) -> dict:
        try:
            return self._run()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(_friendly_infer_error(exc)) from exc
        finally:
            self._download_active = False
            self._stop_load_heartbeat()

    def _start_load_heartbeat(self, display: str) -> None:
        """Keep UI alive while sync _load_model blocks (download / ONNX init)."""
        self._stop_load_heartbeat()
        self._load_hb_stop = threading.Event()
        t0 = time.time()

        def _tick() -> None:
            # 下载中有真实百分比，心跳不要覆盖，否则进度条会闪回「不定进度」
            if getattr(self, "_download_active", False):
                return
            elapsed = max(0, int(time.time() - t0))
            # 文案固定，只更新 elapsed；避免提示轮换造成「一闪一闪」
            self.progress.emit(
                {
                    "status": "loading",
                    "phase": "load",
                    "message": f"加载模型：{display}",
                    "pct": 0,
                    "elapsed_sec": elapsed,
                    "indeterminate": True,
                    "heartbeat": True,
                }
            )

        def _loop() -> None:
            _tick()  # 立刻推一条，避免首秒「假死」
            while not self._load_hb_stop.wait(1.0):
                _tick()

        th = threading.Thread(
            target=_loop, name="ai-load-heartbeat", daemon=True
        )
        self._load_hb_thread = th
        th.start()

    def _stop_load_heartbeat(self) -> None:
        stop = getattr(self, "_load_hb_stop", None)
        if stop is not None:
            stop.set()
        th = getattr(self, "_load_hb_thread", None)
        if th is not None and th.is_alive():
            th.join(timeout=0.2)
        self._load_hb_thread = None

    def _on_download_progress(self, downloaded: int, total: int) -> None:
        downloaded = max(0, int(downloaded or 0))
        total = max(0, int(total or 0))
        pct = int(downloaded * 100 / total) if total > 0 else 0
        pct = max(0, min(100, pct))
        self._download_active = True
        self.progress.emit(
            {
                "status": "download",
                "phase": "download",
                "downloaded": downloaded,
                "download_total": total,
                "pct": pct,
                "indeterminate": False,
                "message": (
                    f"下载模型权重 {pct}%（{_fmt_bytes(downloaded)}"
                    + (f" / {_fmt_bytes(total)}" if total else "")
                    + "）"
                ),
            }
        )

    def _run(self) -> dict[str, Any]:
        if not self._config_file:
            raise ValueError("请先选择 AI 模型")
        if not self._paths:
            raise ValueError("没有可推理的本地图像路径")

        self.progress.emit(
            {
                "status": "loading",
                "phase": "load",
                "message": "正在准备标注引擎…",
                "pct": 4,
                "indeterminate": True,
            }
        )
        self.status.emit("正在准备标注引擎…")
        ensure_anylabeling_ready()
        from anylabeling.services.auto_labeling.model_manager import ModelManager

        self.status.emit("正在初始化模型管理器…")
        self.progress.emit(
            {
                "status": "loading",
                "phase": "load",
                "message": "正在初始化模型管理器…",
                "pct": 8,
                "indeterminate": True,
            }
        )
        mm = ModelManager()
        mm.download_progress.connect(self._on_download_progress)
        model_id = None
        for i, cfg in enumerate(mm.model_configs):
            if cfg.get("config_file") == self._config_file:
                model_id = i
                break
        if model_id is None:
            raise ValueError("找不到所选模型配置，请刷新模型列表后重试")

        display = mm.model_configs[model_id].get("display_name") or self._config_file
        self.status.emit(f"正在加载模型：{display}（首次可能下载权重）…")
        self.progress.emit(
            {
                "status": "loading",
                "phase": "load",
                "message": f"加载模型：{display}（首次可能下载权重）…",
                "current": 0,
                "total": len(self._paths),
                "pct": 12,
                "indeterminate": True,
            }
        )
        self._start_load_heartbeat(str(display))
        try:
            loaded = mm._load_model(model_id)  # noqa: SLF001 — sync load in worker
        finally:
            self._download_active = False
            self._stop_load_heartbeat()
        if not loaded or not mm.loaded_model_config:
            raise RuntimeError(
                f"模型加载失败：{display}。请检查网络/权重，或安装 onnxruntime。"
            )
        self.progress.emit(
            {
                "status": "loading",
                "phase": "load_done",
                "message": f"模型已就绪：{display}",
                "pct": 100,
                "indeterminate": False,
            }
        )

        try:
            mm.set_auto_labeling_conf(self._conf)
        except Exception:
            pass

        frames_out: list[dict[str, Any]] = []
        label_names: list[str] = []
        seen: set[str] = set()
        total = len(self._paths)
        for i, path in enumerate(self._paths):
            if self.isInterruptionRequested():
                raise RuntimeError("已取消 AI 预标")
            name = Path(path).name
            self.status.emit(f"推理中 ({i + 1}/{total})：{name}")
            infer_pct = int((i / total) * 100) if total else 0
            self.progress.emit(
                {
                    "status": "progress",
                    "phase": "infer",
                    "message": f"推理 {name}",
                    "current": i,
                    "total": total,
                    "pct": infer_pct,
                }
            )
            if not Path(path).is_file():
                frames_out.append(
                    {
                        "path": path,
                        "boxes": [],
                        "labels": [],
                        "count": 0,
                        "error": "文件不存在",
                    }
                )
                continue
            image = QImage(path)
            if image.isNull():
                frames_out.append(
                    {
                        "path": path,
                        "boxes": [],
                        "labels": [],
                        "count": 0,
                        "error": "无法读取图像",
                    }
                )
                continue
            try:
                auto_result = mm.predict_shapes(image, path, batch=True)
            except Exception as exc:  # noqa: BLE001
                frames_out.append(
                    {
                        "path": path,
                        "boxes": [],
                        "labels": [],
                        "count": 0,
                        "error": _friendly_infer_error(exc),
                    }
                )
                continue
            shapes = []
            if auto_result is not None:
                shapes = getattr(auto_result, "shapes", None) or []
            boxes, labels = _shapes_to_studio(
                shapes, path, box_id_base=(i + 1) * 1000
            )
            for lb in labels:
                if lb not in seen:
                    seen.add(lb)
                    label_names.append(lb)
            frame_item = {
                "path": path,
                "boxes": boxes,
                "labels": labels,
                "count": len(boxes),
            }
            frames_out.append(frame_item)
            done_n = i + 1
            self.progress.emit(
                {
                    "status": "frame_done",
                    "phase": "infer",
                    "message": f"推理 {name}",
                    "current": done_n,
                    "total": total,
                    "pct": int((done_n / total) * 100) if total else 100,
                    "frame": frame_item,
                }
            )

        self.progress.emit(
            {
                "status": "done",
                "phase": "done",
                "message": "推理完成",
                "current": total,
                "total": total,
                "pct": 100,
            }
        )
        total_boxes = sum(int(f.get("count") or 0) for f in frames_out)
        error_frames = [f for f in frames_out if f.get("error")]
        empty_ok = [
            f
            for f in frames_out
            if not f.get("error") and int(f.get("count") or 0) == 0
        ]
        hit_frames = [
            f
            for f in frames_out
            if not f.get("error") and int(f.get("count") or 0) > 0
        ]
        conf_hint = f"（当前置信度 ≥ {self._conf:g}）"
        if error_frames and not hit_frames and not empty_ok:
            # All failed hard
            sample = error_frames[0].get("error") or "未知错误"
            message = f"AI 预标失败：{sample}"
            level = "error"
        elif not hit_frames and empty_ok and not error_frames:
            message = (
                f"未检测到目标：已推理 {len(frames_out)} 张，0 个框"
                f"{conf_hint}。可降低置信度、换模型或确认画面中有目标。"
            )
            level = "empty"
        elif not hit_frames and (empty_ok or error_frames):
            message = (
                f"未得到有效标注：空结果 {len(empty_ok)} 张，失败 {len(error_frames)} 张"
                f"{conf_hint}。"
            )
            if error_frames:
                message += f" 例：{error_frames[0].get('error')}"
            level = "empty"
        else:
            message = (
                f"AI 预标完成：命中 {len(hit_frames)}/{len(frames_out)} 张，"
                f"共 {total_boxes} 框"
            )
            if empty_ok:
                message += f"；{len(empty_ok)} 张未检出"
            if error_frames:
                message += f"；{len(error_frames)} 张失败"
            level = "ok"
        return {
            "frames": frames_out,
            "labels": label_names,
            "replace": self._replace,
            "saved": len(frames_out),
            "total_boxes": total_boxes,
            "hit_frames": len(hit_frames),
            "empty_frames": len(empty_ok),
            "error_frames": len(error_frames),
            "errors": [
                {"path": f.get("path"), "error": f.get("error")}
                for f in error_frames[:5]
            ],
            "level": level,
            "message": message,
        }


def _friendly_infer_error(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    low = text.lower()
    if "onnxruntime" in low or "dll" in low:
        return f"推理引擎异常（检查 onnxruntime）：{text}"
    if "download" in low or "http" in low or "url" in low:
        return f"权重下载/网络异常：{text}"
    if "cuda" in low or "gpu" in low:
        return f"GPU/CUDA 异常：{text}"
    if "memory" in low or "oom" in low:
        return f"内存不足：{text}"
    return text


def _fmt_bytes(n: int) -> str:
    n = float(max(0, n))
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024.0
    return f"{n:.1f}GB"


def run_list_models_safe(*, refresh: bool = False) -> dict[str, Any]:
    """List models; never raise to the UI layer."""
    try:
        models = list_oneshot_models(refresh=refresh)
        return {
            "ok": True,
            "models": models,
            "message": f"共 {len(models)} 个可用检测模型",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "models": [],
            "message": f"加载模型列表失败：{exc}",
        }
