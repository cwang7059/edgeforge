"""Frameless host: product HTML in edgeai_studio/web; labeling backend for import/save."""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView

from edgeai_studio import __appname__, __version__
from edgeai_studio.bridge import call_js, call_js_fn
from edgeai_studio.commands import KNOWN_COMMANDS
from edgeai_studio.controllers import (
    AiController,
    DeployController,
    HistoryController,
    ImportController,
    LabelIoController,
    ManageController,
    TrainController,
)
from edgeai_studio.paths import DEFAULT_PROTOTYPE
from edgeai_studio.prototype import load_prototype_html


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

        self._labeling_wrapper = None
        self._studio_cmd_at: dict[str, float] = {}
        self._allow_close = False

        self.view = QWebEngineView(self)
        self.page = StudioWebPage(self)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.setCentralWidget(self.view)

        self.import_ctl = ImportController(self)
        self.label_io_ctl = LabelIoController(self)
        self.train_ctl = TrainController(self)
        self.deploy_ctl = DeployController(self)
        self.history_ctl = HistoryController(self)
        self.manage_ctl = ManageController(self)
        self.ai_ctl = AiController(self)
        self._cmd_handlers = self._build_command_handlers()
        try:
            from edgeai_studio.studio_prefs import apply_model_hub
            apply_model_hub()
        except Exception:  # noqa: BLE001
            pass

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

        QtGui.QShortcut(QtGui.QKeySequence("Alt+F4"), self, activated=self.request_close)
        QtGui.QShortcut(QtGui.QKeySequence("Ctrl+W"), self, activated=self.request_close)
        QtGui.QShortcut(
            QtGui.QKeySequence("F11"), self, activated=self.toggle_maximize
        )
        QtGui.QShortcut(
            QtGui.QKeySequence("F5"), self, activated=self.reload_prototype
        )

    def _build_command_handlers(self) -> dict[str, Callable[[QUrl | None], None]]:
        """studio:// cmd → handler。与 ``commands.STUDIO_COMMANDS`` 同步维护。"""

        def _mode(url: QUrl | None) -> str:
            if url is None:
                return "replace"
            return QtCore.QUrlQuery(url).queryItemValue("mode") or "replace"

        def _page(url: QUrl | None) -> None:
            section = ""
            if url is not None:
                section = (url.path() or "").lstrip("/").lower()
            if section in ("dataset", "train", "deploy", "annotate"):
                self.show_section(section)

        return {
            "minimize": lambda _url: self.showMinimized(),
            "maximize": lambda _url: self.toggle_maximize(),
            "restore": lambda _url: self.toggle_maximize(),
            "close": lambda _url: self.request_close(),
            "close-confirmed": lambda _url: self.confirm_close(),
            "reload": lambda _url: self.reload_prototype(),
            "annotate": lambda _url: self.show_annotate(),
            "dataset": lambda _url: self.show_section("dataset"),
            "train": lambda _url: self.show_section("train"),
            "deploy": lambda _url: self.show_section("deploy"),
            "page": _page,
            "import-images": lambda url: self.import_ctl.import_images(_mode(url)),
            "import-folder": lambda _url: self.import_ctl.import_folder(),
            "import-video": lambda url: self.import_ctl.import_video(_mode(url)),
            "pick-train-dataset": lambda _url: self.train_ctl.pick_train_dataset(),
            "start-train": lambda _url: self.train_ctl.start_train(),
            "save-labels": lambda _url: self.label_io_ctl.save_labels(),
            "export-yolo": lambda _url: self.label_io_ctl.export_yolo(),
            "export-coco": lambda _url: self.label_io_ctl.export_coco(),
            "session-save": lambda _url: self.label_io_ctl.save_session_draft(),
            "session-load": lambda _url: self.label_io_ctl.load_session_draft(),
            "session-clear": lambda _url: self.label_io_ctl.clear_session_draft(),
            "datasets-list": lambda url: self.label_io_ctl.list_exported_datasets(url),
            "datasets-delete": lambda url: self.label_io_ctl.delete_exported_dataset(url),
            "datasets-use": lambda url: self.label_io_ctl.use_exported_dataset(url),
            "datasets-preview": lambda url: self.label_io_ctl.preview_exported_dataset(url),
            "datasets-load": lambda url: self.label_io_ctl.load_exported_dataset(url),
            "datasets-meta": lambda url: self.manage_ctl.save_dataset_meta(url),
            "archive-list": lambda url: self.manage_ctl.list_archives(url),
            "archive-save": lambda _url: self.manage_ctl.save_archive(),
            "archive-load": lambda url: self.manage_ctl.load_archive(url),
            "archive-delete": lambda url: self.manage_ctl.delete_archive(url),
            "train-runs-list": lambda url: self.manage_ctl.list_train_runs(url),
            "train-runs-delete": lambda url: self.manage_ctl.delete_train_run(url),
            "storage-stats": lambda _url: self.manage_ctl.storage_stats(),
            "storage-cleanup": lambda url: self.manage_ctl.storage_cleanup(url),
            "backup-create": lambda url: self.manage_ctl.create_backup(url),
            "backup-list": lambda _url: self.manage_ctl.list_backups(),
            "backup-verify": lambda url: self.manage_ctl.verify_backup(url),
            "pretrained-list": lambda _url: self.manage_ctl.list_pretrained_weights(),
            "pretrained-delete": lambda url: self.manage_ctl.delete_pretrained_weight(url),
            "tasks-list": lambda _url: self.manage_ctl.list_tasks(),
            "tasks-create": lambda _url: self.manage_ctl.create_task(),
            "tasks-update": lambda _url: self.manage_ctl.update_task(),
            "tasks-set-current": lambda url: self.manage_ctl.set_current_task(url),
            "tasks-delete": lambda url: self.manage_ctl.delete_task(url),
            "tasks-lineage": lambda url: self.manage_ctl.task_lineage(url),
            "tasks-qc-save": lambda _url: self.manage_ctl.save_qc_summary(),
            "tasks-recommend-train": lambda url: self.manage_ctl.recommend_train(url),
            "gpu-status": lambda _url: self.train_ctl.push_gpu_status(force=True),
            "fix-train-env": lambda _url: self.train_ctl.fix_train_env(auto=False),
            "cancel-fix-train-env": lambda _url: self.train_ctl.cancel_fix_train_env(),
            "open-path": lambda url: self.history_ctl.open_path_from_url(url),
            "open-train-dir": lambda _url: self.train_ctl.open_train_artifact_dir(),
            "history-list": lambda url: self.history_ctl.list_history(url),
            "devices-load": lambda _url: self.deploy_ctl.push_devices(),
            "devices-save": lambda _url: self.deploy_ctl.save_devices_from_ui(),
            "device-probe": lambda _url: self.deploy_ctl.probe_device_from_ui(),
            "deploy-start": lambda _url: self.deploy_ctl.start_deploy(),
            "rknn-probe": lambda _url: self.deploy_ctl.probe_rknn(),
            "rknn-convert": lambda _url: self.deploy_ctl.start_rknn_convert(),
            "ai-models": lambda _url: self.ai_ctl.push_models(),
            "ai-set-model-hub": lambda url: self.ai_ctl.set_model_hub_from_url(url),
            "ai-run": lambda _url: self.ai_ctl.start_infer(),
            "ai-cache-list": lambda _url: self.ai_ctl.list_cache(),
            "ai-cache-delete": lambda url: self.ai_ctl.delete_cache(url),
        }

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

    def request_close(self):
        """Ask the HTML UI to confirm; idle/empty may close immediately via JS."""
        if self._allow_close:
            self.close()
            return
        try:
            self._call_js("onStudioCloseRequest", {})
        except RuntimeError:
            self._allow_close = True
            self.close()

    def confirm_close(self):
        """JS confirmed — actually quit."""
        self._allow_close = True
        self.close()

    def closeEvent(self, event):
        # 工作台草稿依赖运行中的防抖 session-save；关闭确认走 onStudioCloseRequest。
        if not self._allow_close:
            event.ignore()
            self.request_close()
            return
        # 产品 UI 已确认退出：勿再走隐藏 anylabeling 的 may_continue（会弹出看不见的原生框并吞掉关闭）
        event.accept()
        super().closeEvent(event)

    def _load_prototype(self):
        """Assemble partials + load HTML (cache-bust via assembled stamp)."""
        html, base = load_prototype_html(self._prototype_path)
        self.view.setHtml(html, base)

    def reload_prototype(self):
        self._load_prototype()

    def toggle_maximize(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def handle_studio_command(self, cmd: str, url: QUrl | None = None):
        # 主框架 + iframe 双通道可能连发；短时去重
        now = time.monotonic()
        last = self._studio_cmd_at.get(cmd, 0.0)
        if now - last < 0.35 and cmd not in {
            "minimize", "maximize", "restore", "close", "close-confirmed",
        }:
            return
        self._studio_cmd_at[cmd] = now

        handler = self._cmd_handlers.get(cmd)
        if handler is None:
            if cmd not in KNOWN_COMMANDS:
                print(f"[Studio] unknown studio://{cmd}")
            return
        handler(url)

    def _call_js_switch_page(self, page_id: str):
        call_js_fn(self.view.page(), "switchPage", page_id, True)

    def _labeling_view(self):
        if self._labeling_wrapper is None:
            return None
        return getattr(self._labeling_wrapper, "view", None)

    def _on_prototype_loaded(self, ok: bool):
        if ok:
            # 启动时清孤儿权重 .part，只探测 GPU，不自动下载体量大的 CUDA torch
            self.train_ctl.cleanup_weight_parts()
            self.train_ctl.push_gpu_status(maybe_auto_fix=False)
            self.deploy_ctl.push_devices()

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
        menu.addAction("关闭 (Ctrl+W)", self.request_close)
        menu.exec(self.view.mapToGlobal(pos))
