"""Import / video-extract flows for StudioMainWindow."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6 import QtCore, QtWidgets

from edgeai_studio.bridge import call_js_void, wire_worker
from edgeai_studio.paths import REPO_ROOT
from edgeai_studio.video_frames import probe_video, suggest_interval
from edgeai_studio.workers import ImportPayloadWorker, VideoExtractWorker

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class ImportController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._import_worker: ImportPayloadWorker | None = None
        self._video_worker: VideoExtractWorker | None = None

    def _begin_import_progress(self, total: int, mode: str = "replace"):
        self._import_progress_total = max(0, int(total))
        self._import_progress_last_ms = 0
        self.host._call_js(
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
        self.host._call_js("onImportProgress", info)
        # Only pump the event loop on start/done/error — not every tick.
        if force and status in ("start", "done", "error"):
            QtWidgets.QApplication.processEvents(
                QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
            )

    def _hide_import_progress(self):
        call_js_void(
            self.host.view.page(),
            "if (typeof hideImportProgress==='function') hideImportProgress();",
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
                self.host, "正在导入", "已有导入任务进行中，请稍候…"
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
            parent=self.host,
        )
        self._import_worker = wire_worker(
            worker,
            on_progress=self._on_import_payload_progress,
            on_ok=self._on_import_payload_ok,
            on_failed=self._on_import_payload_failed,
            on_finished=self._on_import_payload_thread_finished,
        )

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
                self.host, "导入", "所选位置没有找到支持的图像文件。"
            )
            return

        view = self.host._labeling_view()
        if view is None:
            if not self.host._ensure_labeling():
                self._emit_import_progress(
                    force=True,
                    status="error",
                    current=0,
                    total=total,
                    message="标注后端未就绪",
                )
                self._hide_import_progress()
                return
            view = self.host._labeling_view()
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
        self.host._call_js("onStudioImagesImported", payload)
        self.host.menuBar().clear()
        self.host.menuBar().hide()
        self.host.statusBar().hide()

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
            self.host, "导入失败", f"导入素材时出错：\n{message}"
        )

    def _on_import_payload_thread_finished(self):
        self._import_worker = None

    def import_images(self, mode: str = "replace"):
        """系统对话框选图 → 后台读标注 → 同步到产品 HTML 界面。"""
        if self._import_busy():
            QtWidgets.QMessageBox.information(
                self.host, "正在导入", "已有导入任务进行中，请稍候…"
            )
            return
        if not self.host._ensure_labeling():
            self._hide_import_progress()
            return
        view = self.host._labeling_view()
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
            self.host,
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
                self.host, "正在导入", "已有导入任务进行中，请稍候…"
            )
            return
        if not self.host._ensure_labeling():
            self._hide_import_progress()
            return
        view = self.host._labeling_view()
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
            self.host,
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
                self.host, "正在抽帧", "已有视频正在抽帧，请稍候…"
            )
            return
        if not self.host._ensure_labeling():
            self._hide_import_progress()
            return
        view = self.host._labeling_view()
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
            self.host,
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
            self.host,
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
            repo_root=REPO_ROOT,
            parent=self.host,
        )
        self._video_worker = wire_worker(
            worker,
            on_progress=self._on_video_extract_progress,
            on_ok=self._on_video_extract_ok,
            on_failed=self._on_video_extract_failed,
            on_finished=self._on_video_extract_thread_finished,
        )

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
        QtWidgets.QMessageBox.warning(self.host, "视频抽帧失败", str(message))

    def _on_video_extract_thread_finished(self):
        self._video_worker = None
