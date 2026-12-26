"""AI prelabel flows for StudioMainWindow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from edgeai_studio.auto_label_bridge import AutoLabelWorker, run_list_models_safe
from edgeai_studio.bridge import fetch_json, wire_worker

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class AiController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._ai_worker: AutoLabelWorker | None = None

    def push_models(self):
        """Push AnyLabeling one-shot detection models into the HTML select."""
        payload = run_list_models_safe()
        self.host._call_js("onAIModelsListed", payload)

    def start_infer(self):
        if self._ai_worker is not None and self._ai_worker.isRunning():
            self.host._call_js(
                "onAIInferResult",
                {"ok": False, "message": "正在推理，请稍候…"},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getAIInferPayload",
            self._on_infer_payload,
            on_error=lambda msg: self.host._call_js(
                "onAIInferResult", {"ok": False, "message": msg}
            ),
        )

    def _on_infer_payload(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onAIInferResult",
                {"ok": False, "message": "没有可推理的数据"},
            )
            return
        config_file = str(payload.get("config_file") or "").strip()
        paths = [str(p) for p in (payload.get("paths") or []) if p]
        if not config_file:
            self.host._call_js(
                "onAIInferResult",
                {"ok": False, "message": "请先选择 AI 模型"},
            )
            return
        if not paths:
            self.host._call_js(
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
            parent=self.host,
        )
        worker.status.connect(self._on_status)
        self.host._call_js(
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
            on_progress=self._on_progress,
            on_ok=self._on_ok,
            on_failed=self._on_failed,
            on_finished=self._on_thread_finished,
        )

    def _on_status(self, message: str):
        self.host._call_js(
            "onAIInferProgress",
            {"status": "status", "message": message or ""},
        )

    def _on_progress(self, info: dict):
        self.host._call_js("onAIInferProgress", info or {})

    def _on_ok(self, result: dict):
        payload = dict(result or {})
        payload["ok"] = True
        self.host._call_js("onAIInferResult", payload)

    def _on_failed(self, message: str):
        self.host._call_js(
            "onAIInferResult",
            {"ok": False, "message": f"AI 预标失败：{message}"},
        )

    def _on_thread_finished(self):
        self._ai_worker = None
