"""Background workers moved out of StudioMainWindow."""

from __future__ import annotations

from pathlib import Path

from PyQt6 import QtCore
from PyQt6.QtCore import QUrl

from edgeai_studio.deploy_ssh import deploy_artifacts
from edgeai_studio.label_io import load_sidecar_for_image, save_frames_sidecars
from edgeai_studio.train_env_bootstrap import BootstrapCancelled, run_bootstrap
from edgeai_studio.video_frames import default_export_dir, extract_frames
from edgeai_studio.workers.base import StudioWorker
from edgeai_studio.coco_export import export_frames_coco
from edgeai_studio.rknn_convert import convert_to_rknn
from edgeai_studio.yolo_export import export_frames_yolo

_DEFAULT_IMAGE_EXTS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
    ".gif",
    ".heic",
    ".heif",
)


class SaveLabelsWorker(StudioWorker):
    """Write sidecar JSON off the UI thread."""

    def __init__(self, frames: list[dict], parent=None):
        super().__init__(parent)
        self._frames = frames

    def execute(self) -> dict:
        return save_frames_sidecars(self._frames)


class ExportYoloWorker(StudioWorker):
    """Write YOLO train package off the UI thread."""

    def __init__(self, frames: list[dict], out_dir: Path, parent=None):
        super().__init__(parent)
        self._frames = frames
        self._out_dir = out_dir

    def execute(self) -> dict:
        return export_frames_yolo(self._frames, self._out_dir).to_js_dict()


class ExportCocoWorker(StudioWorker):
    """Write COCO detection package off the UI thread."""

    def __init__(self, frames: list[dict], out_dir: Path, parent=None):
        super().__init__(parent)
        self._frames = frames
        self._out_dir = out_dir

    def execute(self) -> dict:
        return export_frames_coco(self._frames, self._out_dir).to_js_dict()


class FixTrainEnvWorker(StudioWorker):
    """Install missing train deps off the UI thread."""

    def __init__(self, repo_root: Path, parent=None):
        super().__init__(parent)
        self._repo_root = repo_root

    def execute(self) -> dict | None:
        def _cb(info: dict) -> None:
            payload = dict(info or {})
            payload.setdefault("busy", True)
            self.progress.emit(payload)

        try:
            return run_bootstrap(on_progress=_cb, repo_root=self._repo_root)
        except BootstrapCancelled as exc:
            self.failed.emit(str(exc) or "安装已取消")
            return None


class DeploySshWorker(StudioWorker):
    """SFTP push model files to selected edge devices."""

    def __init__(
        self, devices: list[dict], local_files: list[str], parent=None
    ):
        super().__init__(parent)
        self._devices = devices
        self._local_files = local_files

    def execute(self) -> dict:
        def _cb(info: dict) -> None:
            self.progress.emit(info)

        result = deploy_artifacts(
            self._devices,
            local_files=self._local_files,
            on_progress=_cb,
        )
        return result.to_js_dict()


class RknnConvertWorker(StudioWorker):
    """PT/ONNX → RKNN off the UI thread."""

    def __init__(
        self,
        *,
        onnx_path: str = "",
        pt_path: str = "",
        target_platform: str = "rk3588",
        imgsz: int = 640,
        parent=None,
    ):
        super().__init__(parent)
        self._onnx_path = onnx_path
        self._pt_path = pt_path
        self._target_platform = target_platform
        self._imgsz = imgsz

    def execute(self) -> dict:
        def _cb(message: str, percent: int) -> None:
            self.progress.emit({"message": message, "percent": percent})

        return convert_to_rknn(
            onnx_path=self._onnx_path,
            pt_path=self._pt_path,
            target_platform=self._target_platform,
            imgsz=self._imgsz,
            on_progress=_cb,
        )


class ImportPayloadWorker(StudioWorker):
    """Scan folder / load sidecar JSON off the UI thread."""

    def __init__(
        self,
        *,
        mode: str = "replace",
        paths: list[str] | None = None,
        folder: str | None = None,
        extensions: tuple[str, ...] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._mode = mode or "replace"
        self._paths = list(paths or [])
        self._folder = folder
        self._extensions = extensions

    def _scan_folder(self, folder: str) -> list[str]:
        import os
        import os.path as osp

        try:
            import natsort
        except ImportError:  # pragma: no cover
            natsort = None

        folder_path = osp.normpath(osp.abspath(folder))
        exts = tuple(self._extensions or _DEFAULT_IMAGE_EXTS)
        images: list[str] = []
        for root, _, files in os.walk(folder_path):
            for name in files:
                if name.lower().endswith(exts):
                    images.append(osp.normpath(osp.join(root, name)))
        if natsort is not None:
            try:
                return list(natsort.natsorted(images))
            except (OSError, ValueError):
                pass
        return sorted(images)

    def execute(self) -> dict:
        paths = list(self._paths)
        folder = self._folder
        if folder and not paths:
            self.progress.emit(
                {
                    "status": "progress",
                    "phase": "scan",
                    "current": 0,
                    "total": 1,
                    "name": Path(folder).name,
                    "message": f"正在扫描文件夹：{Path(folder).name}",
                }
            )
            paths = self._scan_folder(folder)

        total = len(paths)
        if total <= 0:
            return {
                "mode": self._mode,
                "paths": [],
                "files": [],
                "labels": [],
                "folder": folder or "",
            }

        self.progress.emit(
            {
                "status": "progress",
                "phase": "image",
                "current": 0,
                "total": total,
                "name": "读取标注…",
                "message": f"共 {total} 张，正在读取同名 JSON…",
                "labeled": 0,
            }
        )

        files: list[dict] = []
        label_names: list[str] = []
        seen: set[str] = set()
        labeled = 0
        last_emit = 0
        for i, p in enumerate(paths):
            path = str(Path(p).resolve())
            name = Path(path).name
            boxes, names, qc_status = load_sidecar_for_image(
                path, box_id_base=(i + 1) * 1000
            )
            phase = "json" if boxes else "image"
            if boxes:
                labeled += 1
            for label_name in names:
                if label_name not in seen:
                    seen.add(label_name)
                    label_names.append(label_name)
            files.append(
                {
                    "path": path,
                    "name": name,
                    "url": QUrl.fromLocalFile(path).toString(),
                    "boxes": boxes,
                    "hasLabel": bool(boxes),
                    "status": qc_status,
                }
            )
            done = i + 1
            now = QtCore.QDateTime.currentMSecsSinceEpoch()
            if done == 1 or done == total or now - last_emit >= 160:
                last_emit = now
                self.progress.emit(
                    {
                        "status": "progress",
                        "phase": phase,
                        "current": done,
                        "total": total,
                        "name": (
                            name
                            if not boxes
                            else Path(path).with_suffix(".json").name
                        ),
                        "labeled": labeled,
                    }
                )

        return {
            "mode": self._mode,
            "paths": [f["path"] for f in files],
            "files": files,
            "labels": label_names,
            "folder": folder or "",
            "labeled": labeled,
        }


class VideoExtractWorker(StudioWorker):
    """Extract JPEG frames from one or more videos off the UI thread."""

    def __init__(
        self,
        videos: list[str],
        *,
        every_n_frames: int,
        mode: str,
        repo_root: Path,
        parent=None,
    ):
        super().__init__(parent)
        self._videos = videos
        self._every_n = max(1, int(every_n_frames))
        self._mode = mode
        self._repo_root = repo_root

    def execute(self) -> dict:
        all_paths: list[str] = []
        for i, video in enumerate(self._videos):
            src = Path(video)
            out_dir = default_export_dir(self._repo_root, src)
            self.progress.emit(
                {
                    "status": "progress",
                    "phase": "video",
                    "current": i,
                    "total": max(1, len(self._videos)),
                    "name": src.name,
                    "message": f"抽帧 {i + 1}/{len(self._videos)}：{src.name}",
                }
            )

            def _cb(info: dict, name=src.name) -> None:
                payload = dict(info or {})
                payload.setdefault("name", name)
                self.progress.emit(payload)

            paths = extract_frames(
                src,
                out_dir,
                every_n_frames=self._every_n,
                on_progress=_cb,
            )
            all_paths.extend(paths)
        return {
            "mode": self._mode,
            "paths": all_paths,
            "video_count": len(self._videos),
            "frame_count": len(all_paths),
            "every_n_frames": self._every_n,
        }
