"""Frameless host: product HTML in edgeai_studio/web; labeling backend for import/save."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView

from edgeai_studio import __appname__, __version__
from edgeai_studio.auto_label_bridge import AutoLabelWorker, run_list_models_safe
from edgeai_studio.deploy_ssh import (
    deploy_artifacts,
    load_devices,
    probe_device,
    save_devices,
)
from edgeai_studio.gpu_env import probe_gpu_env
from edgeai_studio.label_io import load_sidecar_for_image, save_frames_sidecars
from edgeai_studio.train_dataset import inspect_train_dataset
from edgeai_studio.train_env_bootstrap import (
    BootstrapCancelled,
    plan_from_probe,
    request_cancel,
    run_bootstrap,
)
from edgeai_studio.train_runner import TrainWorker, parse_train_request
from edgeai_studio.video_frames import (
    default_export_dir,
    extract_frames,
    probe_video,
    suggest_interval,
)
from edgeai_studio.yolo_export import default_export_root, export_frames_yolo

_REPO_ROOT = Path(__file__).resolve().parents[1]
_PKG_DIR = Path(__file__).resolve().parent
_DEFAULT_PROTOTYPE = _PKG_DIR / "web" / "studio_code.html"
_TRAIN_RUNS_DIR = _REPO_ROOT / "userdata" / "train_runs"


class SaveLabelsWorker(QThread):
    """Write sidecar JSON off the UI thread so the shell stays responsive."""

    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, frames: list[dict], parent=None):
        super().__init__(parent)
        self._frames = frames

    def run(self) -> None:
        try:
            result = save_frames_sidecars(self._frames)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result)


class ExportYoloWorker(QThread):
    """Write YOLO train package off the UI thread."""

    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, frames: list[dict], out_dir: Path, parent=None):
        super().__init__(parent)
        self._frames = frames
        self._out_dir = out_dir

    def run(self) -> None:
        try:
            result = export_frames_yolo(self._frames, self._out_dir)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result.to_js_dict())


class FixTrainEnvWorker(QThread):
    """Install missing train deps (ultralytics / CUDA torch) off the UI thread."""

    progress = pyqtSignal(dict)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def run(self) -> None:
        def _cb(info: dict) -> None:
            payload = dict(info or {})
            payload.setdefault("busy", True)
            self.progress.emit(payload)

        try:
            result = run_bootstrap(on_progress=_cb, repo_root=_REPO_ROOT)
        except BootstrapCancelled as exc:
            self.failed.emit(str(exc) or "安装已取消")
            return
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result)


class DeploySshWorker(QThread):
    """SFTP push model files to selected edge devices."""

    progress = pyqtSignal(dict)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(
        self, devices: list[dict], local_files: list[str], parent=None
    ):
        super().__init__(parent)
        self._devices = devices
        self._local_files = local_files

    def run(self) -> None:
        def _cb(info: dict) -> None:
            self.progress.emit(info)

        try:
            result = deploy_artifacts(
                self._devices,
                local_files=self._local_files,
                on_progress=_cb,
            )
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result.to_js_dict())


class ImportPayloadWorker(QThread):
    """Scan folder / load sidecar JSON off the UI thread for responsive import."""

    progress = pyqtSignal(dict)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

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
        exts = tuple(
            self._extensions
            or (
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
        )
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

    def run(self) -> None:
        try:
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
                self.finished_ok.emit(
                    {
                        "mode": self._mode,
                        "paths": [],
                        "files": [],
                        "labels": [],
                        "folder": folder or "",
                    }
                )
                return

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
                # ~6 updates/sec + first/last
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

            self.finished_ok.emit(
                {
                    "mode": self._mode,
                    "paths": [f["path"] for f in files],
                    "files": files,
                    "labels": label_names,
                    "folder": folder or "",
                    "labeled": labeled,
                }
            )
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class VideoExtractWorker(QThread):
    """Extract JPEG frames from one or more videos off the UI thread."""

    progress = pyqtSignal(dict)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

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

    def run(self) -> None:
        all_paths: list[str] = []
        try:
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
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(
            {
                "mode": self._mode,
                "paths": all_paths,
                "video_count": len(self._videos),
                "frame_count": len(all_paths),
                "every_n_frames": self._every_n,
            }
        )


class StudioWebPage(QWebEnginePage):
    def __init__(self, host: "StudioMainWindow"):
        super().__init__(host.view)
        self._host = host

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if url.scheme() == "studio":
            cmd = (url.host() or url.path().lstrip("/")).lower()
            print(f"[Studio] nav studio://{cmd} main={is_main_frame}")
            self._host.handle_studio_command(cmd, url)
            return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def javaScriptConsoleMessage(self, level, message, line, source):
        text = str(message)
        # 训练启动相关日志全部打印，便于排查「点了没反应」
        low = text.lower()
        if "error" in low or "studio" in low or "train" in low:
            print(f"[Studio JS] {text} ({source}:{line})")


class StudioMainWindow(QtWidgets.QMainWindow):
    """Keep EdgeAI Studio HTML UI; use anylabeling only as hidden import backend."""

    def __init__(self, prototype_path: str | None = None):
        super().__init__()

        self.setWindowFlags(
            QtCore.Qt.WindowType.Window
            | QtCore.Qt.WindowType.FramelessWindowHint
        )
        self.setWindowTitle(f"{__appname__}  EdgeAI Studio  v{__version__}")
        self.setMinimumSize(1280, 800)
        self.resize(1440, 900)
        self.setStyleSheet(
            "QMainWindow { background: #0B0F17; border: none; }"
            "QWebEngineView { border: none; background: #0B0F17; }"
        )
        self.menuBar().hide()
        self.statusBar().hide()

        self._train_worker: TrainWorker | None = None
        self._save_worker: SaveLabelsWorker | None = None
        self._export_yolo_worker: ExportYoloWorker | None = None
        self._fix_train_env_worker: FixTrainEnvWorker | None = None
        self._deploy_worker: DeploySshWorker | None = None
        self._video_worker: VideoExtractWorker | None = None
        self._import_worker: ImportPayloadWorker | None = None
        self._ai_worker: AutoLabelWorker | None = None
        self._last_artifact_dir: str | None = None
        self._labeling_wrapper = None
        self._auto_fix_train_env_done = False
        self._studio_cmd_at: dict[str, float] = {}

        self.view = QWebEngineView(self)
        self.page = StudioWebPage(self)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.setCentralWidget(self.view)

        proto = Path(prototype_path) if prototype_path else _DEFAULT_PROTOTYPE
        if not proto.is_file():
            QtWidgets.QMessageBox.critical(
                self,
                "缺少原型文件",
                f"未找到原型 HTML：\n{proto}",
            )
            return

        self._prototype_path = proto.resolve()
        self.view.loadFinished.connect(self._on_prototype_loaded)
        self._load_prototype()

        QtGui.QShortcut(QtGui.QKeySequence("Alt+F4"), self, activated=self.close)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+W"), self, activated=self.close)
        QtGui.QShortcut(
            QtGui.QKeySequence("F11"), self, activated=self.toggle_maximize
        )
        QtGui.QShortcut(
            QtGui.QKeySequence("F5"), self, activated=self.reload_prototype
        )

    def show_section(self, section: str):
        if section == "annotate":
            self.show_annotate()
            return
        if section not in ("dataset", "train", "deploy"):
            return
        self._call_js_switch_page(section)

    def show_annotate(self):
        """Stay on product HTML annotate page — do not swap in AnyLabeling chrome."""
        self.menuBar().clear()
        self.menuBar().hide()
        self.statusBar().hide()
        self._call_js_switch_page("annotate")

    def _ensure_labeling(self) -> bool:
        if self._labeling_wrapper is not None:
            return True
        try:
            from anylabeling import config as anylabeling_config
            from anylabeling.config import get_config, get_work_directory
            from anylabeling.resources import resources as _anylabeling_resources  # noqa: F401
            from anylabeling.views.labeling.label_wrapper import LabelingWrapper
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(
                self,
                "无法加载标注模块",
                "导入 anylabeling 失败，请确认已安装依赖：\n"
                "pip install -e .\n\n"
                f"{exc}",
            )
            return False
        try:
            config_path = os.path.join(get_work_directory(), ".xanylabelingrc")
            anylabeling_config.current_config_file = config_path
            config = get_config(config_path)
            for dock in ("flag_dock", "description_dock"):
                if dock in config:
                    config[dock]["show"] = False
            # Parent must be this QMainWindow (LabelingWidget 用 parent.parent.menuBar)
            # 但保持隐藏，不替换产品 HTML 界面
            wrapper = LabelingWrapper(self, config=config)
            wrapper.hide()
            wrapper.setFixedSize(1, 1)
        except Exception as exc:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(
                self,
                "标注后端初始化失败",
                str(exc),
            )
            return False

        self._slim_labeling_ui(wrapper)
        self._labeling_wrapper = wrapper
        self.menuBar().clear()
        self.menuBar().hide()
        self.statusBar().hide()
        return True

    def _slim_labeling_ui(self, wrapper) -> None:
        view = getattr(wrapper, "view", None)
        if view is None:
            return
        for name in ("auto_labeling_widget", "label_instruction"):
            w = getattr(view, name, None)
            if w is not None:
                w.hide()
        for dock_name in ("flag_dock", "description_dock"):
            dock = getattr(view, dock_name, None)
            if dock is not None:
                dock.hide()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.isMaximized():
            self.showMaximized()

    def closeEvent(self, event):
        if self._labeling_wrapper is not None:
            self._labeling_wrapper.closeEvent(event)
            if not event.isAccepted():
                return
        super().closeEvent(event)

    def _load_prototype(self):
        """Load HTML from disk with cache-bust so prototype edits show up immediately."""
        url = QUrl.fromLocalFile(str(self._prototype_path))
        url.setQuery(f"v={int(QtCore.QDateTime.currentMSecsSinceEpoch())}")
        self.view.load(url)

    def reload_prototype(self):
        self._load_prototype()

    def toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def handle_studio_command(self, cmd: str, url: QUrl | None = None):
        # 主框架 + iframe 双通道可能连发；短时去重
        import time as _time

        now = _time.monotonic()
        last = self._studio_cmd_at.get(cmd, 0.0)
        if now - last < 0.35 and cmd not in {"minimize", "maximize", "restore", "close"}:
            return
        self._studio_cmd_at[cmd] = now

        if cmd == "minimize":
            self.showMinimized()
        elif cmd in ("maximize", "restore"):
            self.toggle_maximize()
        elif cmd == "close":
            self.close()
        elif cmd == "annotate":
            self.show_annotate()
        elif cmd in ("dataset", "train", "deploy"):
            self.show_section(cmd)
        elif cmd == "page":
            section = ""
            if url is not None:
                section = (url.path() or "").lstrip("/").lower()
            if section in ("dataset", "train", "deploy", "annotate"):
                self.show_section(section)
        elif cmd == "import-images":
            mode = "replace"
            if url is not None:
                mode = QtCore.QUrlQuery(url).queryItemValue("mode") or "replace"
            self.import_images(mode)
        elif cmd == "import-folder":
            self.import_folder()
        elif cmd == "import-video":
            mode = "replace"
            if url is not None:
                mode = QtCore.QUrlQuery(url).queryItemValue("mode") or "replace"
            self.import_video(mode)
        elif cmd == "pick-train-dataset":
            self.pick_train_dataset()
        elif cmd == "start-train":
            self.start_train()
        elif cmd == "save-labels":
            self.save_labels()
        elif cmd == "export-yolo":
            self.export_yolo()
        elif cmd == "ai-models":
            self.push_ai_models()
        elif cmd == "ai-run":
            self.start_ai_infer()
        elif cmd == "gpu-status":
            self.push_gpu_status()
        elif cmd == "fix-train-env":
            self.fix_train_env(auto=False)
        elif cmd == "cancel-fix-train-env":
            self.cancel_fix_train_env()
        elif cmd == "devices-load":
            self.push_devices()
        elif cmd == "devices-save":
            self.save_devices_from_ui()
        elif cmd == "device-probe":
            self.probe_device_from_ui()
        elif cmd == "deploy-start":
            self.start_deploy()
        elif cmd in ("open-path", "open-train-dir"):
            self.open_train_artifact_dir()
        elif cmd == "reload":
            self.reload_prototype()

    def _call_js_switch_page(self, page_id: str):
        self.view.page().runJavaScript(
            f"if (typeof switchPage==='function') switchPage({json.dumps(page_id)}, true);"
        )

    def _labeling_view(self):
        if self._labeling_wrapper is None:
            return None
        return getattr(self._labeling_wrapper, "view", None)

    def _begin_import_progress(self, total: int, mode: str = "replace"):
        self._import_progress_total = max(0, int(total))
        self._import_progress_last_ms = 0
        self._call_js(
            "onImportProgress",
            {
                "status": "start",
                "current": 0,
                "total": self._import_progress_total,
                "mode": mode,
                "labeled": 0,
            },
        )
        QtWidgets.QApplication.processEvents(
            QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
        )

    def _emit_import_progress(self, *, force: bool = False, **info):
        """Throttle JS progress updates; avoid processEvents thrash/flicker."""
        now = QtCore.QDateTime.currentMSecsSinceEpoch()
        status = info.get("status") or "progress"
        last = getattr(self, "_import_progress_last_ms", 0)
        if (
            not force
            and status == "progress"
            and last
            and now - last < 160
        ):
            return
        self._import_progress_last_ms = now
        self._call_js("onImportProgress", info)
        # Only pump the event loop on start/done/error — not every tick.
        if force and status in ("start", "done", "error"):
            QtWidgets.QApplication.processEvents(
                QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
            )

    def _files_payload(
        self,
        paths: list[str],
        mode: str = "replace",
        *,
        emit_start: bool = True,
    ) -> tuple[list[dict], list[str]]:
        """Build import payload; attach sidecar JSON boxes when present."""
        total = len(paths)
        out: list[dict] = []
        label_names: list[str] = []
        seen: set[str] = set()
        labeled = 0

        if emit_start:
            self._begin_import_progress(total, mode)
        elif total > 0:
            # Update total after folder scan without resetting the panel.
            self._emit_import_progress(
                force=True,
                status="progress",
                current=0,
                total=total,
                name="读取标注…",
                phase="image",
                labeled=0,
            )

        if total <= 0:
            return out, label_names

        try:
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
                out.append(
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
                self._emit_import_progress(
                    force=(done == total or done == 1),
                    status="progress",
                    current=done,
                    total=total,
                    name=name if not boxes else Path(path).with_suffix(".json").name,
                    phase=phase,
                    labeled=labeled,
                )
            self._emit_import_progress(
                force=True,
                status="done",
                current=total,
                total=total,
                labeled=labeled,
            )
        except Exception as exc:
            self._emit_import_progress(
                force=True,
                status="error",
                current=len(out),
                total=total,
                labeled=labeled,
                message=str(exc),
            )
            raise
        return out, label_names

    def _push_imported_to_ui(
        self, mode: str, paths: list[str], *, emit_start: bool = True
    ):
        try:
            files, labels = self._files_payload(
                paths, mode=mode, emit_start=emit_start
            )
        except Exception as exc:
            self._emit_import_progress(
                force=True,
                status="error",
                current=0,
                total=len(paths),
                message=str(exc),
            )
            self.view.page().runJavaScript(
                "if (typeof hideImportProgress==='function') hideImportProgress();"
            )
            QtWidgets.QMessageBox.warning(
                self, "导入失败", f"导入素材时出错：\n{exc}"
            )
            return
        payload = {"mode": mode, "files": files, "labels": labels}
        # JS 内一次性切到标注页并渲染；勿再 show_annotate，否则会二次 switchPage 闪烁
        self._call_js("onStudioImagesImported", payload)
        self.menuBar().clear()
        self.menuBar().hide()
        self.statusBar().hide()

    def _hide_import_progress(self):
        self.view.page().runJavaScript(
            "if (typeof hideImportProgress==='function') hideImportProgress();"
        )

    def _import_busy(self) -> bool:
        return (
            self._import_worker is not None and self._import_worker.isRunning()
        )

    def _bind_labeling_paths(
        self,
        view,
        paths: list[str],
        *,
        replace: bool = True,
        dirpath: str | None = None,
    ) -> None:
        """轻量写入标注后端文件列表：跳过逐文件读 JSON / 加载首图，避免卡顿。"""
        import os.path as osp

        if dirpath:
            view.last_open_dir = dirpath
        if replace:
            view.file_list_widget.clear()
            view.fn_to_index.clear()
            view.filename = None

        fl = view.file_list_widget
        fl.setUpdatesEnabled(False)
        try:
            for raw in paths:
                path = str(raw)
                if path in view.fn_to_index:
                    continue
                label_file = osp.splitext(path)[0] + ".json"
                output_dir = getattr(view, "output_dir", None)
                if output_dir:
                    label_file = output_dir + "/" + osp.basename(label_file)
                item = QtWidgets.QListWidgetItem(path)
                item.setToolTip(path)
                flags = (
                    QtCore.Qt.ItemFlag.ItemIsEnabled
                    | QtCore.Qt.ItemFlag.ItemIsSelectable
                )
                item.setFlags(flags)
                has_json = QtCore.QFile.exists(label_file)
                item.setCheckState(
                    QtCore.Qt.CheckState.Checked
                    if has_json
                    else QtCore.Qt.CheckState.Unchecked
                )
                icons = getattr(view, "file_status_icons", None)
                if isinstance(icons, dict) and False in icons:
                    item.setIcon(icons[False])
                    item.setData(QtCore.Qt.ItemDataRole.UserRole, False)
                fl.addItem(item)
                view.fn_to_index[path] = fl.count() - 1
        finally:
            fl.setUpdatesEnabled(True)

        if paths:
            view.filename = str(paths[0])
        actions = getattr(view, "actions", None)
        if actions is not None:
            for name in (
                "open_next_image",
                "open_prev_image",
                "open_next_unchecked_image",
                "open_prev_unchecked_image",
            ):
                act = getattr(actions, name, None)
                if act is not None:
                    act.setEnabled(True)
        if hasattr(view, "toggle_actions"):
            view.toggle_actions(True)
        if hasattr(view, "update_browse_actions"):
            view.update_browse_actions()

    def _start_import_payload_worker(
        self,
        *,
        mode: str,
        paths: list[str] | None = None,
        folder: str | None = None,
    ) -> None:
        if self._import_busy():
            QtWidgets.QMessageBox.information(
                self, "正在导入", "已有导入任务进行中，请稍候…"
            )
            return
        extensions = None
        try:
            from anylabeling.views.labeling import utils as labeling_utils

            extensions = tuple(labeling_utils.get_supported_image_extensions())
        except Exception:  # noqa: BLE001
            extensions = None

        total_hint = len(paths or []) or 1
        self._begin_import_progress(total_hint, mode)
        self._emit_import_progress(
            force=True,
            status="progress",
            current=0,
            total=total_hint,
            name="扫描文件夹…" if folder else "读取标注…",
            phase="scan" if folder else "image",
            labeled=0,
            message=(
                f"正在扫描：{Path(folder).name}"
                if folder
                else f"准备导入 {total_hint} 张…"
            ),
        )
        worker = ImportPayloadWorker(
            mode=mode,
            paths=list(paths or []),
            folder=folder,
            extensions=extensions,
            parent=self,
        )
        worker.progress.connect(self._on_import_payload_progress)
        worker.finished_ok.connect(self._on_import_payload_ok)
        worker.failed.connect(self._on_import_payload_failed)
        worker.finished.connect(self._on_import_payload_thread_finished)
        self._import_worker = worker
        worker.start()

    def _on_import_payload_progress(self, info: dict):
        payload = dict(info or {})
        payload.setdefault("status", "progress")
        self._emit_import_progress(force=True, **payload)

    def _on_import_payload_ok(self, result: dict):
        mode = str((result or {}).get("mode") or "replace")
        paths = list((result or {}).get("paths") or [])
        files = list((result or {}).get("files") or [])
        labels = list((result or {}).get("labels") or [])
        folder = str((result or {}).get("folder") or "")
        labeled = int((result or {}).get("labeled") or 0)
        total = len(paths)

        if total <= 0:
            self._emit_import_progress(
                force=True,
                status="error",
                current=0,
                total=1,
                message="未找到可导入的图像",
            )
            self._hide_import_progress()
            QtWidgets.QMessageBox.information(
                self, "导入", "所选位置没有找到支持的图像文件。"
            )
            return

        view = self._labeling_view()
        if view is None:
            if not self._ensure_labeling():
                self._emit_import_progress(
                    force=True,
                    status="error",
                    current=0,
                    total=total,
                    message="标注后端未就绪",
                )
                self._hide_import_progress()
                return
            view = self._labeling_view()
        if view is None:
            self._hide_import_progress()
            return

        self._emit_import_progress(
            force=True,
            status="progress",
            current=total,
            total=total,
            name="写入列表…",
            phase="image",
            labeled=labeled,
            message=f"正在同步 {total} 张到标注队列…",
        )
        QtWidgets.QApplication.processEvents(
            QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
        )
        self._bind_labeling_paths(
            view,
            paths,
            replace=(mode != "append"),
            dirpath=folder or None,
        )
        self._emit_import_progress(
            force=True,
            status="done",
            current=total,
            total=total,
            labeled=labeled,
        )
        payload = {"mode": mode, "files": files, "labels": labels}
        self._call_js("onStudioImagesImported", payload)
        self.menuBar().clear()
        self.menuBar().hide()
        self.statusBar().hide()

    def _on_import_payload_failed(self, message: str):
        self._emit_import_progress(
            force=True,
            status="error",
            current=0,
            total=1,
            message=message or "导入失败",
        )
        self._hide_import_progress()
        QtWidgets.QMessageBox.warning(
            self, "导入失败", f"导入素材时出错：\n{message}"
        )

    def _on_import_payload_thread_finished(self):
        self._import_worker = None

    def import_images(self, mode: str = "replace"):
        """系统对话框选图 → 后台读标注 → 同步到产品 HTML 界面。"""
        if self._import_busy():
            QtWidgets.QMessageBox.information(
                self, "正在导入", "已有导入任务进行中，请稍候…"
            )
            return
        if not self._ensure_labeling():
            self._hide_import_progress()
            return
        view = self._labeling_view()
        if view is None:
            self._hide_import_progress()
            return
        if hasattr(view, "may_continue") and not view.may_continue():
            self._hide_import_progress()
            return

        start = Path.home() / "Desktop"
        if not start.is_dir():
            start = Path.home()
        filters = (
            "图像文件 (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp *.gif);;"
            "所有文件 (*.*)"
        )
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "选择图片",
            str(start),
            filters,
        )
        if not paths:
            self._hide_import_progress()
            return

        self._start_import_payload_worker(mode=mode, paths=list(paths))

    def import_folder(self):
        """系统对话框选目录 → 后台扫描/读标注 → 同步到产品 HTML 界面。"""
        if self._import_busy():
            QtWidgets.QMessageBox.information(
                self, "正在导入", "已有导入任务进行中，请稍候…"
            )
            return
        if not self._ensure_labeling():
            self._hide_import_progress()
            return
        view = self._labeling_view()
        if view is None:
            self._hide_import_progress()
            return
        if hasattr(view, "may_continue") and not view.may_continue():
            self._hide_import_progress()
            return

        start = view.last_open_dir if getattr(view, "last_open_dir", None) else ""
        if not start or not Path(start).is_dir():
            desktop = Path.home() / "Desktop"
            start = str(desktop if desktop.is_dir() else Path.home())

        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "选择图片文件夹",
            start,
            QtWidgets.QFileDialog.Option.ShowDirsOnly
            | QtWidgets.QFileDialog.Option.DontResolveSymlinks,
        )
        if not folder:
            self._hide_import_progress()
            return

        self._start_import_payload_worker(mode="replace", folder=folder)

    def import_video(self, mode: str = "replace"):
        """选视频 → 抽帧到 userdata/video_frames → 写入标注队列。"""
        if (
            self._video_worker is not None
            and self._video_worker.isRunning()
        ):
            QtWidgets.QMessageBox.information(
                self, "正在抽帧", "已有视频正在抽帧，请稍候…"
            )
            return
        if not self._ensure_labeling():
            self._hide_import_progress()
            return
        view = self._labeling_view()
        if view is None:
            self._hide_import_progress()
            return
        if hasattr(view, "may_continue") and not view.may_continue():
            self._hide_import_progress()
            return

        start = Path.home() / "Desktop"
        if not start.is_dir():
            start = Path.home()
        filters = (
            "视频文件 (*.mp4 *.avi *.mov *.mkv *.wmv *.m4v *.webm *.mpeg *.mpg);;"
            "所有文件 (*.*)"
        )
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "选择视频（将抽帧后进入标注）",
            str(start),
            filters,
        )
        if not paths:
            self._hide_import_progress()
            return

        # 用第一个视频建议抽帧间隔
        try:
            info = probe_video(paths[0])
            suggested = suggest_interval(info.fps, prefer_fps=2.0)
            tip = (
                f"{Path(paths[0]).name} ≈ {info.fps:.1f} FPS，"
                f"约 {info.frame_count} 帧。"
                f"建议每隔 {suggested} 帧取 1 张（约 2 张/秒）。"
            )
        except Exception as exc:  # noqa: BLE001
            suggested = 15
            tip = f"无法读取视频信息（{exc}），默认每隔 15 帧取 1 张。"

        every_n, ok = QtWidgets.QInputDialog.getInt(
            self,
            "视频抽帧间隔",
            tip + "\n\n每隔多少帧保存 1 张？（1 = 全量，越大越稀）",
            suggested,
            1,
            10000,
            1,
        )
        if not ok:
            self._hide_import_progress()
            return

        self._begin_import_progress(1, mode)
        self._emit_import_progress(
            force=True,
            status="progress",
            current=0,
            total=1,
            name="准备抽帧…",
            phase="video",
            labeled=0,
        )
        worker = VideoExtractWorker(
            list(paths),
            every_n_frames=every_n,
            mode=mode,
            repo_root=_REPO_ROOT,
            parent=self,
        )
        worker.progress.connect(self._on_video_extract_progress)
        worker.finished_ok.connect(self._on_video_extract_ok)
        worker.failed.connect(self._on_video_extract_failed)
        worker.finished.connect(self._on_video_extract_thread_finished)
        self._video_worker = worker
        worker.start()

    def _on_video_extract_progress(self, info: dict):
        payload = dict(info or {})
        payload.setdefault("status", "progress")
        payload.setdefault("phase", "video")
        self._emit_import_progress(force=True, **payload)

    def _on_video_extract_ok(self, result: dict):
        paths = list((result or {}).get("paths") or [])
        mode = str((result or {}).get("mode") or "replace")
        if not paths:
            self._emit_import_progress(
                force=True,
                status="error",
                current=0,
                total=1,
                message="抽帧结果为空",
            )
            self._hide_import_progress()
            return
        self._emit_import_progress(
            force=True,
            status="progress",
            current=0,
            total=len(paths),
            name="写入标注队列…",
            phase="image",
            labeled=0,
            message=f"抽帧完成 {(result or {}).get('frame_count') or len(paths)} 张，正在导入…",
        )
        self._start_import_payload_worker(mode=mode, paths=paths)

    def _on_video_extract_failed(self, message: str):
        self._emit_import_progress(
            force=True,
            status="error",
            current=0,
            total=1,
            message=f"视频抽帧失败：{message}",
        )
        QtWidgets.QMessageBox.warning(self, "视频抽帧失败", str(message))

    def _on_video_extract_thread_finished(self):
        self._video_worker = None

    def _on_prototype_loaded(self, ok: bool):
        if ok:
            # 启动时只探测，不自动下载体量大的 CUDA torch；进入训练页再自动修复
            self.push_gpu_status(maybe_auto_fix=False)
            self.push_devices()

    def push_devices(self):
        devices = [d.to_public_dict() for d in load_devices()]
        self._call_js("onDevicesLoaded", {"devices": devices})

    def save_devices_from_ui(self):
        self.view.page().runJavaScript(
            "typeof getDevicesPayload==='function' ? JSON.stringify(getDevicesPayload()) : 'null'",
            self._on_devices_save_json,
        )

    def _on_devices_save_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onDevicesSaved",
                {"ok": False, "message": "没有可保存的设备数据"},
            )
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onDevicesSaved",
                {"ok": False, "message": "设备数据解析失败"},
            )
            return
        devices = (payload or {}).get("devices") or []
        try:
            path = save_devices(devices)
        except Exception as exc:  # noqa: BLE001
            self._call_js(
                "onDevicesSaved",
                {"ok": False, "message": f"保存失败：{exc}"},
            )
            return
        self._call_js(
            "onDevicesSaved",
            {
                "ok": True,
                "message": f"已保存 {len(devices)} 台设备",
                "path": str(path),
                "devices": [d.to_public_dict() for d in load_devices()],
            },
        )

    def probe_device_from_ui(self):
        self.view.page().runJavaScript(
            "typeof getProbeDevicePayload==='function' ? JSON.stringify(getProbeDevicePayload()) : 'null'",
            self._on_probe_device_json,
        )

    def _on_probe_device_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onDeviceProbeResult",
                {"ok": False, "message": "没有待探测设备"},
            )
            return
        try:
            device = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onDeviceProbeResult",
                {"ok": False, "message": "设备数据解析失败"},
            )
            return
        try:
            result = probe_device(device or {})
        except Exception as exc:  # noqa: BLE001
            self._call_js(
                "onDeviceProbeResult",
                {
                    "ok": False,
                    "online": False,
                    "id": (device or {}).get("id"),
                    "message": str(exc),
                },
            )
            return
        self._call_js("onDeviceProbeResult", result)

    def start_deploy(self):
        if self._deploy_worker is not None and self._deploy_worker.isRunning():
            self._call_js(
                "onDeployProgress",
                {"message": "正在下发，请稍候…", "percent": -1, "busy": True},
            )
            return
        self.view.page().runJavaScript(
            "typeof getDeployPayload==='function' ? JSON.stringify(getDeployPayload()) : 'null'",
            self._on_deploy_payload_json,
        )

    def _on_deploy_payload_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onDeployResult",
                {"ok": False, "message": "没有可下发的数据"},
            )
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onDeployResult",
                {"ok": False, "message": "下发数据解析失败"},
            )
            return
        devices = (payload or {}).get("devices") or []
        files = (payload or {}).get("files") or []
        # 同步保存设备列表
        try:
            save_devices(devices)
        except Exception:  # noqa: BLE001
            pass
        worker = DeploySshWorker(devices, files, parent=self)
        worker.progress.connect(self._on_deploy_progress)
        worker.finished_ok.connect(self._on_deploy_ok)
        worker.failed.connect(self._on_deploy_failed)
        worker.finished.connect(self._on_deploy_thread_finished)
        self._deploy_worker = worker
        worker.start()

    def _on_deploy_progress(self, info: dict):
        self._call_js("onDeployProgress", info or {})

    def _on_deploy_ok(self, result: dict):
        # 用成功结果回写设备 model
        devices = load_devices()
        by_id = {d.id: d for d in devices}
        for row in (result or {}).get("results") or []:
            did = str(row.get("id") or "")
            if did in by_id and row.get("ok"):
                by_id[did].model = str(row.get("model") or by_id[did].model)
                by_id[did].online = True
                by_id[did].last_error = ""
            elif did in by_id:
                by_id[did].online = False
                by_id[did].last_error = str(row.get("message") or "")
        try:
            save_devices(list(by_id.values()))
        except Exception:  # noqa: BLE001
            pass
        self._call_js(
            "onDeployResult",
            {
                **(result or {}),
                "devices": [d.to_public_dict() for d in load_devices()],
            },
        )

    def _on_deploy_failed(self, message: str):
        self._call_js(
            "onDeployResult",
            {"ok": False, "message": f"下发失败：{message}", "results": []},
        )

    def _on_deploy_thread_finished(self):
        self._deploy_worker = None

    def push_gpu_status(self, *, maybe_auto_fix: bool = True):
        info = probe_gpu_env()
        payload = info.to_js_dict()
        self._call_js("onGpuEnv", payload)
        if (
            maybe_auto_fix
            and not self._auto_fix_train_env_done
            and info.status == "unsupported"
        ):
            plan = plan_from_probe()
            if plan.needed:
                self._auto_fix_train_env_done = True
                # 软件依赖缺失时默认自动搭建（硬件缺失不会进 plan.needed）
                self.fix_train_env(auto=True)

    def fix_train_env(self, *, auto: bool = False):
        if (
            self._fix_train_env_worker is not None
            and self._fix_train_env_worker.isRunning()
        ):
            self._call_js(
                "onFixTrainEnvProgress",
                {"message": "正在安装训练环境，请稍候…", "percent": -1, "busy": True},
            )
            return
        plan = plan_from_probe()
        if not plan.needed:
            self.push_gpu_status(maybe_auto_fix=False)
            self._call_js(
                "onFixTrainEnvResult",
                {
                    "ok": True,
                    "message": "训练环境已就绪，无需安装",
                    "auto": auto,
                },
            )
            return
        self._call_js(
            "onFixTrainEnvProgress",
            {
                "message": ("自动安装" if auto else "开始安装") + f"：{plan.reason}",
                "percent": 0,
                "busy": True,
                "auto": auto,
            },
        )
        worker = FixTrainEnvWorker(parent=self)
        worker.progress.connect(self._on_fix_train_env_progress)
        worker.finished_ok.connect(self._on_fix_train_env_ok)
        worker.failed.connect(self._on_fix_train_env_failed)
        worker.finished.connect(self._on_fix_train_env_thread_finished)
        self._fix_train_env_worker = worker
        worker.start()

    def cancel_fix_train_env(self):
        killed = request_cancel()
        self._call_js(
            "onFixTrainEnvProgress",
            {
                "message": "正在取消安装…" if killed else "没有进行中的安装进程",
                "percent": -1,
                "busy": True,
            },
        )

    def _on_fix_train_env_progress(self, info: dict):
        self._call_js("onFixTrainEnvProgress", info or {})

    def _on_fix_train_env_ok(self, result: dict):
        env = (result or {}).get("env")
        if isinstance(env, dict):
            self._call_js("onGpuEnv", env)
        else:
            self.push_gpu_status(maybe_auto_fix=False)
        self._call_js(
            "onFixTrainEnvResult",
            {
                "ok": bool((result or {}).get("ok")),
                "message": (result or {}).get("message") or "安装结束",
                "need_restart": bool((result or {}).get("need_restart")),
            },
        )

    def _on_fix_train_env_failed(self, message: str):
        self.push_gpu_status(maybe_auto_fix=False)
        cancelled = "取消" in (message or "")
        detail = (message or "").strip()
        if cancelled:
            msg = "已取消安装，可稍后重试「一键修复环境」"
        else:
            msg = (
                f"自动安装失败：{detail}"
                if detail
                else "自动安装失败"
            )
            if "重试" not in msg:
                msg += "。请点「一键修复环境」重试；若反复失败，可取消后按界面提示手动安装。"
        self._call_js(
            "onFixTrainEnvResult",
            {
                "ok": False,
                "cancelled": cancelled,
                "message": msg,
            },
        )

    def _on_fix_train_env_thread_finished(self):
        self._fix_train_env_worker = None

    def open_train_artifact_dir(self):
        path = self._last_artifact_dir
        if not path:
            path = self._latest_train_run_dir()
        if not path:
            QtWidgets.QMessageBox.information(
                self, "尚无产物", "请先完成一次训练后再打开产物目录。"
            )
            return
        target = Path(path)
        if not target.exists():
            QtWidgets.QMessageBox.warning(
                self, "路径不存在", f"找不到：\n{path}"
            )
            return
        folder = str(target.resolve())
        try:
            if os.name == "nt":
                os.startfile(folder)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", folder], close_fds=True)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(
                self, "无法打开目录", f"{folder}\n\n{exc}"
            )

    def _latest_train_run_dir(self) -> str | None:
        root = _TRAIN_RUNS_DIR
        if not root.is_dir():
            return None
        dirs = [p for p in root.iterdir() if p.is_dir()]
        if not dirs:
            return None
        return str(max(dirs, key=lambda p: p.stat().st_mtime))

    def pick_train_dataset(self):
        start = Path.home() / "Desktop"
        if not start.is_dir():
            start = Path.home()
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "选择训练数据集 (data.yaml)",
            str(start),
            "YOLO data.yaml (*.yaml *.yml);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            info = inspect_train_dataset(path)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "数据集无效", str(exc))
            return
        payload = json.dumps(info.to_js_dict(), ensure_ascii=False)
        self.view.page().runJavaScript(
            f"if (typeof onTrainDatasetPicked==='function') onTrainDatasetPicked({payload});"
        )

    def save_labels(self):
        """Pull frames from HTML and write sidecar LabelMe/X-AnyLabeling JSON."""
        if self._save_worker is not None and self._save_worker.isRunning():
            self._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "正在保存，请稍候…"},
            )
            return
        self.view.page().runJavaScript(
            "typeof getSavePayload==='function' ? JSON.stringify(getSavePayload()) : 'null'",
            self._on_save_payload_json,
        )

    def _on_save_payload_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "没有可保存的标注数据"},
            )
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 1, "message": "保存数据解析失败"},
            )
            return
        frames = (payload or {}).get("frames") or []
        if not frames:
            self._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "请先导入图像后再保存"},
            )
            return
        worker = SaveLabelsWorker(frames, parent=self)
        worker.finished_ok.connect(self._on_save_labels_ok)
        worker.failed.connect(self._on_save_labels_failed)
        worker.finished.connect(self._on_save_thread_finished)
        self._save_worker = worker
        worker.start()

    def _on_save_labels_ok(self, result: dict):
        self._call_js("onSaveLabelsResult", result or {})

    def _on_save_labels_failed(self, message: str):
        self._call_js(
            "onSaveLabelsResult",
            {"saved": 0, "failed": 1, "message": f"保存失败：{message}"},
        )

    def _on_save_thread_finished(self):
        self._save_worker = None

    def export_yolo(self):
        """Export selected frames as YOLO package and bind train dataset."""
        if (
            self._export_yolo_worker is not None
            and self._export_yolo_worker.isRunning()
        ):
            self._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "正在导出，请稍候…"},
            )
            return
        self.view.page().runJavaScript(
            "typeof getSavePayload==='function' ? JSON.stringify(getSavePayload()) : 'null'",
            self._on_export_yolo_payload_json,
        )

    def _on_export_yolo_payload_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "没有可导出的标注数据"},
            )
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "导出数据解析失败"},
            )
            return
        frames = (payload or {}).get("frames") or []
        if not frames:
            self._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "当前范围内没有可导出的样本"},
            )
            return
        out_dir = default_export_root(_REPO_ROOT)
        worker = ExportYoloWorker(frames, out_dir, parent=self)
        worker.finished_ok.connect(self._on_export_yolo_ok)
        worker.failed.connect(self._on_export_yolo_failed)
        worker.finished.connect(self._on_export_yolo_thread_finished)
        self._export_yolo_worker = worker
        worker.start()

    def _on_export_yolo_ok(self, result: dict):
        dataset = (result or {}).get("dataset") or {}
        # 数据集绑定放进同一回调，避免与 onTrainDatasetPicked 竞态
        self._call_js(
            "onExportYoloResult",
            {
                "ok": True,
                "message": (result or {}).get("message") or "YOLO 导出完成",
                "data_yaml": (result or {}).get("data_yaml") or "",
                "root": (result or {}).get("root") or "",
                "image_count": (result or {}).get("image_count") or 0,
                "label_count": (result or {}).get("label_count") or 0,
                "dataset": dataset,
                "auto_train": bool((result or {}).get("auto_train")),
            },
        )

    def _on_export_yolo_failed(self, message: str):
        self._call_js(
            "onExportYoloResult",
            {"ok": False, "message": f"导出失败：{message}"},
        )

    def _on_export_yolo_thread_finished(self):
        self._export_yolo_worker = None

    def push_ai_models(self):
        """Push AnyLabeling one-shot detection models into the HTML select."""
        payload = run_list_models_safe()
        self._call_js("onAIModelsListed", payload)

    def start_ai_infer(self):
        if self._ai_worker is not None and self._ai_worker.isRunning():
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "正在推理，请稍候…"},
            )
            return
        self.view.page().runJavaScript(
            "typeof getAIInferPayload==='function' ? JSON.stringify(getAIInferPayload()) : 'null'",
            self._on_ai_infer_payload_json,
        )

    def _on_ai_infer_payload_json(self, raw: str | None):
        if not raw or raw == "null":
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "没有可推理的数据"},
            )
            return
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "推理参数解析失败"},
            )
            return
        config_file = str((payload or {}).get("config_file") or "").strip()
        paths = [
            str(p)
            for p in ((payload or {}).get("paths") or [])
            if p
        ]
        if not config_file:
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "请先选择 AI 模型"},
            )
            return
        if not paths:
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "请先用壳导入本地图像后再预标"},
            )
            return
        conf = (payload or {}).get("conf")
        try:
            conf = float(conf) if conf is not None else 0.5
        except (TypeError, ValueError):
            conf = 0.5
        replace = bool((payload or {}).get("replace", True))
        worker = AutoLabelWorker(
            config_file=config_file,
            paths=paths,
            conf=conf,
            replace=replace,
            parent=self,
        )
        worker.status.connect(self._on_ai_status)
        worker.progress.connect(self._on_ai_progress)
        worker.finished_ok.connect(self._on_ai_ok)
        worker.failed.connect(self._on_ai_failed)
        worker.finished.connect(self._on_ai_thread_finished)
        self._ai_worker = worker
        self._call_js(
            "onAIInferProgress",
            {
                "status": "start",
                "message": "开始 AI 预标…",
                "current": 0,
                "total": len(paths),
            },
        )
        worker.start()

    def _on_ai_status(self, message: str):
        self._call_js(
            "onAIInferProgress",
            {"status": "status", "message": message or ""},
        )

    def _on_ai_progress(self, info: dict):
        self._call_js("onAIInferProgress", info or {})

    def _on_ai_ok(self, result: dict):
        payload = dict(result or {})
        payload["ok"] = True
        self._call_js("onAIInferResult", payload)

    def _on_ai_failed(self, message: str):
        self._call_js(
            "onAIInferResult",
            {"ok": False, "message": f"AI 预标失败：{message}"},
        )

    def _on_ai_thread_finished(self):
        self._ai_worker = None

    def _emit_train_starting(
        self,
        *,
        message: str,
        total: int = 0,
        run_name: str = "",
        display_name: str = "",
        device: str = "",
        elapsed_sec: float = 0,
    ) -> None:
        self._call_js(
            "onTrainProgress",
            {
                "status": "starting",
                "epoch": 0,
                "total": max(0, int(total or 0)),
                "run_name": run_name or "",
                "display_name": display_name or run_name or "",
                "device": device or "",
                "elapsed_sec": round(float(elapsed_sec or 0), 1),
                "slow_reason": message,
            },
        )

    def start_train(self):
        print("[Studio] start_train requested")
        if self._train_worker is not None and self._train_worker.isRunning():
            # 允许强制重启卡住的任务
            print("[Studio] terminating previous TrainWorker")
            try:
                self._train_worker.requestInterruption()
            except Exception:  # noqa: BLE001
                pass
            self._train_worker.terminate()
            self._train_worker.wait(2000)
            self._train_worker = None
        # 立刻回写准备态，避免等 getTrainRequest / 探卡期间界面空白
        self._emit_train_starting(message="正在读取训练参数…")
        self.view.page().runJavaScript(
            "typeof getTrainRequest==='function' ? JSON.stringify(getTrainRequest()) : 'null'",
            self._on_train_request_json,
        )

    def _on_train_request_json(self, raw):
        try:
            self._emit_train_starting(message="正在校验数据集与训练参数…")
            payload = None
            if isinstance(raw, dict):
                payload = raw
            elif isinstance(raw, str):
                text = raw.strip()
                if not text or text == "null":
                    payload = None
                else:
                    try:
                        payload = json.loads(text)
                    except json.JSONDecodeError:
                        self._call_js(
                            "onTrainFailed", {"message": "训练参数解析失败"}
                        )
                        return
            elif raw is None:
                payload = None
            else:
                self._call_js(
                    "onTrainFailed",
                    {"message": f"训练参数类型异常：{type(raw).__name__}"},
                )
                return
            if not payload or not payload.get("data_yaml"):
                self._call_js(
                    "onTrainFailed",
                    {"message": "请先选择或导出训练数据集（data.yaml）"},
                )
                return
            epochs_hint = int(payload.get("epochs") or 0)
            display_hint = str(
                payload.get("display_name")
                or payload.get("run_name")
                or Path(str(payload.get("data_yaml"))).stem
            )
            self._emit_train_starting(
                message="正在检测 GPU / CUDA 环境…",
                total=epochs_hint,
                display_name=display_hint,
            )
            env = probe_gpu_env()
            if not env.cuda_available:
                self._call_js(
                    "onTrainFailed",
                    {"message": f"{env.title}。{env.detail}"},
                )
                self.push_gpu_status()
                return
            try:
                self._emit_train_starting(
                    message="正在检查 data.yaml 与样本路径…",
                    total=epochs_hint,
                    display_name=display_hint,
                    device=env.train_device,
                )
                inspect_train_dataset(payload["data_yaml"])
                request = parse_train_request(payload, _TRAIN_RUNS_DIR)
            except Exception as exc:  # noqa: BLE001
                self._call_js("onTrainFailed", {"message": str(exc)})
                return

            worker = TrainWorker(request, parent=self)
            worker.progress.connect(self._on_train_progress)
            worker.finished_ok.connect(self._on_train_finished)
            worker.failed.connect(self._on_train_failed)
            worker.finished.connect(self._on_train_thread_finished)
            self._train_worker = worker
            print(
                f"[Studio] TrainWorker start epochs={request.epochs} "
                f"data={request.data_yaml}"
            )
            self._emit_train_starting(
                message="训练进程已启动，正在加载依赖与权重…",
                total=request.epochs,
                run_name=request.run_name,
                display_name=request.display_name,
                device=env.train_device,
            )
            worker.start()
        except Exception as exc:  # noqa: BLE001
            print(f"[Studio] start_train error: {exc}")
            self._call_js(
                "onTrainFailed",
                {"message": f"启动训练异常：{exc}"},
            )

    def _on_train_progress(self, info: dict):
        self._call_js("onTrainProgress", info)

    def _on_train_finished(self, info: dict):
        save_dir = (info or {}).get("save_dir")
        if save_dir:
            self._last_artifact_dir = str(save_dir)
        self._call_js("onTrainFinished", info)

    def _on_train_failed(self, message: str):
        self._call_js("onTrainFailed", {"message": message})

    def _on_train_thread_finished(self):
        self._train_worker = None

    def _call_js(self, fn: str, payload: dict):
        body = json.dumps(payload, ensure_ascii=False)
        self.view.page().runJavaScript(
            f"if (typeof {fn}==='function') {fn}({body});"
        )

    def _context_menu(self, pos):
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #111827; color: #e2e8f0; border: 1px solid #334155; }"
            "QMenu::item:selected { background: #2563eb; }"
        )
        menu.addAction(
            "还原窗口" if self.isMaximized() else "最大化",
            self.toggle_maximize,
        )
        menu.addAction("最小化", self.showMinimized)
        menu.addAction("刷新 (F5)", self.reload_prototype)
        menu.addSeparator()
        menu.addAction("关闭 (Ctrl+W)", self.close)
        menu.exec(self.view.mapToGlobal(pos))
