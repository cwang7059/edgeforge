"""Save labels / export YOLO flows (annotate IO, not training)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import unquote

from PyQt6.QtCore import QUrl, QUrlQuery

from edgeai_studio.annotate_session import clear_session, load_session, save_session
from edgeai_studio.bridge import fetch_json, wire_worker
from edgeai_studio.datasets_catalog import (
    delete_exported_dataset,
    list_exported_datasets,
    load_yolo_dataset_frames,
)
from edgeai_studio.history_db import append_event
from edgeai_studio.train_dataset import inspect_train_dataset
from edgeai_studio.coco_export import default_coco_export_root
from edgeai_studio.workers import ExportCocoWorker, ExportYoloWorker, SaveLabelsWorker
from edgeai_studio.yolo_export import default_export_root

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class LabelIoController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._save_worker: SaveLabelsWorker | None = None
        self._export_yolo_worker: ExportYoloWorker | None = None
        self._export_coco_worker: ExportCocoWorker | None = None

    def _safe_call_js(self, fn: str, payload: dict | None = None) -> None:
        """Ignore callbacks after the web view is already torn down (e.g. window close)."""
        try:
            view = getattr(self.host, "view", None)
            if view is None:
                return
            page = view.page()
            if page is None:
                return
            self.host._call_js(fn, payload)
        except RuntimeError:
            # wrapped C/C++ object of type QWebEngineView has been deleted
            pass

    def save_session_draft(self):
        """Pull workspace snapshot from HTML and write userdata draft."""
        try:
            page = self.host.view.page()
        except RuntimeError:
            return
        if page is None:
            return
        fetch_json(
            page,
            "getSessionPayload",
            self._on_session_payload_json,
            on_error=lambda msg: self._safe_call_js(
                "onSessionSaveResult",
                {"ok": False, "message": msg},
            ),
        )

    def _on_session_payload_json(self, payload):
        result = save_session(payload if isinstance(payload, dict) else None)
        self._safe_call_js("onSessionSaveResult", result or {})

    def load_session_draft(self):
        """Push draft session to HTML for optional restore."""
        self._safe_call_js("onStudioSessionLoaded", load_session())

    def clear_session_draft(self):
        clear_session()
        self._safe_call_js(
            "onSessionClearResult",
            {"ok": True, "message": "已清除工作台草稿"},
        )

    def save_labels(self):
        """Pull frames from HTML and write sidecar LabelMe/X-AnyLabeling JSON."""
        if self._save_worker is not None and self._save_worker.isRunning():
            self.host._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "正在保存，请稍候…"},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getSavePayload",
            self._on_save_payload_json,
            on_error=lambda msg: self.host._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": msg},
            ),
        )

    def _on_save_payload_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "没有可保存的标注数据"},
            )
            return
        frames = payload.get("frames") or []
        if not frames:
            self.host._call_js(
                "onSaveLabelsResult",
                {"saved": 0, "failed": 0, "message": "请先导入图像后再保存"},
            )
            return
        worker = SaveLabelsWorker(frames, parent=self.host)
        self._save_worker = wire_worker(
            worker,
            on_ok=self._on_save_labels_ok,
            on_failed=self._on_save_labels_failed,
            on_finished=self._on_save_thread_finished,
        )

    def _on_save_labels_ok(self, result: dict):
        info = result or {}
        saved = int(info.get("saved") or 0)
        failed = int(info.get("failed") or 0)
        if saved > 0:
            append_event(
                kind="annotate_save",
                title="保存标注",
                summary=str(info.get("message") or f"已保存 {saved} 个标注文件"),
                status="ok" if failed == 0 else "fail",
                detail={"saved": saved, "failed": failed},
            )
        self.host._call_js("onSaveLabelsResult", info)

    def _on_save_labels_failed(self, message: str):
        append_event(
            kind="annotate_save",
            title="保存标注失败",
            summary=str(message or "保存失败"),
            status="fail",
        )
        self.host._call_js(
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
            self.host._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "正在导出，请稍候…"},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getSavePayload",
            self._on_export_yolo_payload_json,
            on_error=lambda msg: self.host._call_js(
                "onExportYoloResult", {"ok": False, "message": msg}
            ),
        )

    def _on_export_yolo_payload_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "没有可导出的标注数据"},
            )
            return
        frames = payload.get("frames") or []
        if not frames:
            self.host._call_js(
                "onExportYoloResult",
                {"ok": False, "message": "当前范围内没有可导出的样本"},
            )
            return
        out_dir = default_export_root()
        worker = ExportYoloWorker(frames, out_dir, parent=self.host)
        self._export_yolo_worker = wire_worker(
            worker,
            on_ok=self._on_export_yolo_ok,
            on_failed=self._on_export_yolo_failed,
            on_finished=self._on_export_yolo_thread_finished,
        )

    def _on_export_yolo_ok(self, result: dict):
        info = result or {}
        dataset = info.get("dataset") or {}
        root = str(info.get("root") or "")
        image_count = int(info.get("image_count") or 0)
        label_count = int(info.get("label_count") or 0)
        message = str(info.get("message") or "YOLO 导出完成")
        try:
            from edgeai_studio.studio_tasks import get_current_task, link_path_to_current

            cur = get_current_task()
            if root:
                link_path_to_current("dataset", root)
            append_event(
                kind="annotate_export",
                title="导出 YOLO 工程"
                + (f" · {cur['name']}" if cur else ""),
                summary=message,
                status="ok",
                detail={
                    "image_count": image_count,
                    "label_count": label_count,
                    "data_yaml": str(info.get("data_yaml") or ""),
                    "task_id": (cur or {}).get("id") or "",
                    "task_name": (cur or {}).get("name") or "",
                },
                path=root,
            )
        except Exception:  # noqa: BLE001
            append_event(
                kind="annotate_export",
                title="导出 YOLO 工程",
                summary=message,
                status="ok",
                detail={
                    "image_count": image_count,
                    "label_count": label_count,
                    "data_yaml": str(info.get("data_yaml") or ""),
                },
                path=root,
            )
        # 数据集绑定放进同一回调，避免与 onTrainDatasetPicked 竞态
        self.host._call_js(
            "onExportYoloResult",
            {
                "ok": True,
                "message": message,
                "data_yaml": info.get("data_yaml") or "",
                "root": root,
                "image_count": image_count,
                "label_count": label_count,
                "dataset": dataset,
                "auto_train": bool(info.get("auto_train")),
            },
        )

    def _on_export_yolo_failed(self, message: str):
        append_event(
            kind="annotate_export",
            title="导出 YOLO 失败",
            summary=str(message or "导出失败"),
            status="fail",
        )
        self.host._call_js(
            "onExportYoloResult",
            {"ok": False, "message": f"导出失败：{message}"},
        )

    def _on_export_yolo_thread_finished(self):
        self._export_yolo_worker = None

    def export_coco(self):
        """Export selected frames as COCO package under userdata/datasets."""
        if (
            self._export_coco_worker is not None
            and self._export_coco_worker.isRunning()
        ):
            self.host._call_js(
                "onExportCocoResult",
                {"ok": False, "message": "正在导出，请稍候…"},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getSavePayload",
            self._on_export_coco_payload_json,
            on_error=lambda msg: self.host._call_js(
                "onExportCocoResult", {"ok": False, "message": msg}
            ),
        )

    def _on_export_coco_payload_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onExportCocoResult",
                {"ok": False, "message": "没有可导出的标注数据"},
            )
            return
        frames = payload.get("frames") or []
        if not frames:
            self.host._call_js(
                "onExportCocoResult",
                {"ok": False, "message": "当前范围内没有可导出的样本"},
            )
            return
        out_dir = default_coco_export_root()
        worker = ExportCocoWorker(frames, out_dir, parent=self.host)
        self._export_coco_worker = wire_worker(
            worker,
            on_ok=self._on_export_coco_ok,
            on_failed=self._on_export_coco_failed,
            on_finished=self._on_export_coco_thread_finished,
        )

    def _on_export_coco_ok(self, result: dict):
        info = result or {}
        root = str(info.get("root") or "")
        message = str(info.get("message") or "COCO 导出完成")
        try:
            from edgeai_studio.studio_tasks import get_current_task, link_path_to_current

            cur = get_current_task()
            if root:
                link_path_to_current("dataset", root)
            append_event(
                kind="annotate_export",
                title="导出 COCO 工程"
                + (f" · {cur['name']}" if cur else ""),
                summary=message,
                status="ok",
                detail={
                    "image_count": info.get("image_count"),
                    "annotation_count": info.get("annotation_count"),
                    "annotations_json": info.get("annotations_json") or "",
                    "task_id": (cur or {}).get("id") or "",
                    "task_name": (cur or {}).get("name") or "",
                    "format": "coco",
                },
                path=root,
            )
        except Exception:  # noqa: BLE001
            append_event(
                kind="annotate_export",
                title="导出 COCO 工程",
                summary=message,
                status="ok",
                detail={"format": "coco"},
                path=root,
            )
        self.host._call_js(
            "onExportCocoResult",
            {
                "ok": True,
                "message": message,
                "root": root,
                "annotations_json": info.get("annotations_json") or "",
                "image_count": info.get("image_count") or 0,
                "annotation_count": info.get("annotation_count") or 0,
            },
        )

    def _on_export_coco_failed(self, message: str):
        append_event(
            kind="annotate_export",
            title="导出 COCO 失败",
            summary=str(message or "导出失败"),
            status="fail",
        )
        self.host._call_js(
            "onExportCocoResult",
            {"ok": False, "message": f"导出失败：{message}"},
        )

    def _on_export_coco_thread_finished(self):
        self._export_coco_worker = None

    def list_exported_datasets(self, url: QUrl | None = None) -> None:
        limit = 200
        if url is not None:
            raw = (QUrlQuery(url).queryItemValue("limit") or "").strip()
            if raw.isdigit():
                limit = int(raw)
        datasets = list_exported_datasets(limit=limit)
        self.host._call_js(
            "onExportedDatasetsListed",
            {"ok": True, "datasets": datasets, "count": len(datasets)},
        )

    def delete_exported_dataset(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        result = delete_exported_dataset(path)
        if result.get("ok"):
            append_event(
                kind="annotate_export",
                title="删除导出数据集",
                summary=str(result.get("message") or "已删除"),
                status="ok",
                path=str(result.get("root") or path),
            )
        self.host._call_js("onExportedDatasetDeleted", result)
        if result.get("ok"):
            self.list_exported_datasets()

    def use_exported_dataset(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        if not path:
            self.host._call_js(
                "onTrainDatasetPicked",
                {"ok": False, "message": "缺少数据集路径"},
            )
            return
        try:
            info = inspect_train_dataset(path)
        except ValueError as exc:
            self.host._call_js(
                "onExportedDatasetUseResult",
                {"ok": False, "message": str(exc)},
            )
            return
        payload = info.to_js_dict()
        payload["ok"] = True
        self.host._call_js("onTrainDatasetPicked", payload)
        self.host._call_js(
            "onExportedDatasetUseResult",
            {
                "ok": True,
                "message": f"已选用数据集：{info.display_name}",
                "dataset": payload,
            },
        )

    def preview_exported_dataset(self, url: QUrl | None = None) -> None:
        path = ""
        limit = 48
        if url is not None:
            q = QUrlQuery(url)
            path = unquote((q.queryItemValue("path") or "").strip())
            raw = (q.queryItemValue("limit") or "").strip()
            if raw.isdigit():
                limit = max(1, min(int(raw), 200))
        result = load_yolo_dataset_frames(path, limit=limit)
        self.host._call_js("onExportedDatasetPreview", result)

    def load_exported_dataset(self, url: QUrl | None = None) -> None:
        path = ""
        mode = "replace"
        if url is not None:
            q = QUrlQuery(url)
            path = unquote((q.queryItemValue("path") or "").strip())
            mode = (q.queryItemValue("mode") or "replace").strip() or "replace"
        result = load_yolo_dataset_frames(path, limit=None)
        if not result.get("ok"):
            self.host._call_js(
                "onExportedDatasetLoadResult",
                {
                    "ok": False,
                    "message": result.get("message") or "载入失败",
                },
            )
            return
        files = result.get("files") or []
        if not files:
            self.host._call_js(
                "onExportedDatasetLoadResult",
                {"ok": False, "message": "该导出没有可载入的图像"},
            )
            return
        # 复用导入回调：带框进入工作台
        self.host._call_js(
            "onStudioImagesImported",
            {
                "mode": mode if mode in ("replace", "append") else "replace",
                "files": files,
                "labels": result.get("labels") or [],
            },
        )
        self.host._call_js(
            "onExportedDatasetLoadResult",
            {
                "ok": True,
                "message": f"已载入标注数据：{result.get('name') or ''}（{len(files)} 张）",
                "count": len(files),
            },
        )
