"""Save labels / export YOLO flows (annotate IO, not training)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from edgeai_studio.annotate_session import clear_session, load_session, save_session
from edgeai_studio.bridge import fetch_json, wire_worker
from edgeai_studio.workers import ExportYoloWorker, SaveLabelsWorker
from edgeai_studio.yolo_export import default_export_root

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class LabelIoController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._save_worker: SaveLabelsWorker | None = None
        self._export_yolo_worker: ExportYoloWorker | None = None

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
        self.host._call_js("onSaveLabelsResult", result or {})

    def _on_save_labels_failed(self, message: str):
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
        dataset = (result or {}).get("dataset") or {}
        # 数据集绑定放进同一回调，避免与 onTrainDatasetPicked 竞态
        self.host._call_js(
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
        self.host._call_js(
            "onExportYoloResult",
            {"ok": False, "message": f"导出失败：{message}"},
        )

    def _on_export_yolo_thread_finished(self):
        self._export_yolo_worker = None
