"""Frameless host: product HTML in edgeai_studio/web; labeling backend for import/save."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView

from edgeai_studio import __appname__, __version__
from edgeai_studio.auto_label_bridge import AutoLabelWorker, run_list_models_safe
from edgeai_studio.bridge import (
    call_js,
    call_js_fn,
    fetch_json,
    wire_worker,
)
from edgeai_studio.controllers import (
    DeployController,
    ImportController,
    TrainController,
)
from edgeai_studio.paths import DEFAULT_PROTOTYPE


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

        self._ai_worker: AutoLabelWorker | None = None
        self._labeling_wrapper = None
        self._studio_cmd_at: dict[str, float] = {}

        self.view = QWebEngineView(self)
        self.page = StudioWebPage(self)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.setCentralWidget(self.view)

        self.import_ctl = ImportController(self)
        self.train_ctl = TrainController(self)
        self.deploy_ctl = DeployController(self)

        proto = Path(prototype_path) if prototype_path else DEFAULT_PROTOTYPE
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
            self.import_ctl.import_images(mode)
        elif cmd == "import-folder":
            self.import_ctl.import_folder()
        elif cmd == "import-video":
            mode = "replace"
            if url is not None:
                mode = QtCore.QUrlQuery(url).queryItemValue("mode") or "replace"
            self.import_ctl.import_video(mode)
        elif cmd == "pick-train-dataset":
            self.train_ctl.pick_train_dataset()
        elif cmd == "start-train":
            self.train_ctl.start_train()
        elif cmd == "save-labels":
            self.train_ctl.save_labels()
        elif cmd == "export-yolo":
            self.train_ctl.export_yolo()
        elif cmd == "ai-models":
            self.push_ai_models()
        elif cmd == "ai-run":
            self.start_ai_infer()
        elif cmd == "gpu-status":
            self.train_ctl.push_gpu_status(force=True)
        elif cmd == "fix-train-env":
            self.train_ctl.fix_train_env(auto=False)
        elif cmd == "cancel-fix-train-env":
            self.train_ctl.cancel_fix_train_env()
        elif cmd == "devices-load":
            self.deploy_ctl.push_devices()
        elif cmd == "devices-save":
            self.deploy_ctl.save_devices_from_ui()
        elif cmd == "device-probe":
            self.deploy_ctl.probe_device_from_ui()
        elif cmd == "deploy-start":
            self.deploy_ctl.start_deploy()
        elif cmd in ("open-path", "open-train-dir"):
            self.train_ctl.open_train_artifact_dir()
        elif cmd == "reload":
            self.reload_prototype()

    def _call_js_switch_page(self, page_id: str):
        call_js_fn(self.view.page(), "switchPage", page_id, True)

    def _labeling_view(self):
        if self._labeling_wrapper is None:
            return None
        return getattr(self._labeling_wrapper, "view", None)

    def _on_prototype_loaded(self, ok: bool):
        if ok:
            # 启动时只探测，不自动下载体量大的 CUDA torch；进入训练页再自动修复
            self.train_ctl.push_gpu_status(maybe_auto_fix=False)
            self.deploy_ctl.push_devices()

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
        fetch_json(
            self.view.page(),
            "getAIInferPayload",
            self._on_ai_infer_payload_json,
            on_error=lambda msg: self._call_js(
                "onAIInferResult", {"ok": False, "message": msg}
            ),
        )

    def _on_ai_infer_payload_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self._call_js(
                "onAIInferResult",
                {"ok": False, "message": "没有可推理的数据"},
            )
            return
        config_file = str(payload.get("config_file") or "").strip()
        paths = [str(p) for p in (payload.get("paths") or []) if p]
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
        conf = payload.get("conf")
        try:
            conf = float(conf) if conf is not None else 0.5
        except (TypeError, ValueError):
            conf = 0.5
        replace = bool(payload.get("replace", True))
        worker = AutoLabelWorker(
            config_file=config_file,
            paths=paths,
            conf=conf,
            replace=replace,
            parent=self,
        )
        worker.status.connect(self._on_ai_status)
        self._call_js(
            "onAIInferProgress",
            {
                "status": "start",
                "message": "开始 AI 预标…",
                "current": 0,
                "total": len(paths),
            },
        )
        self._ai_worker = wire_worker(
            worker,
            on_progress=self._on_ai_progress,
            on_ok=self._on_ai_ok,
            on_failed=self._on_ai_failed,
            on_finished=self._on_ai_thread_finished,
        )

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

    def _call_js(self, fn: str, payload: dict | None = None):
        call_js(self.view.page(), fn, payload)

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
