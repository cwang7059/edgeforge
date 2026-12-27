"""AI prelabel flows for StudioMainWindow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6 import QtCore
from PyQt6.QtCore import QUrl

from urllib.parse import unquote

from edgeai_studio.ai_model_cache import delete_ai_model_cache, list_ai_model_cache
from edgeai_studio.auto_label_bridge import (
    AutoLabelWorker,
    get_cached_oneshot_models,
    run_list_models_safe,
)
from edgeai_studio.bridge import fetch_json, wire_worker
from edgeai_studio.studio_prefs import get_model_hub, set_model_hub
from edgeai_studio.workers.base import StudioWorker

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class _ListAiModelsWorker(StudioWorker):
    """Scan AnyLabeling YAML configs off the Qt UI thread."""

    def __init__(self, *, refresh: bool = False, parent=None):
        super().__init__(parent)
        self._refresh = bool(refresh)

    def execute(self) -> dict:
        return run_list_models_safe(refresh=self._refresh)


class AiController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._ai_worker: AutoLabelWorker | None = None
        self._list_worker: _ListAiModelsWorker | None = None
        self._ai_conflict = "replace"

    def _emit_models_payload(self, payload: dict) -> None:
        out = dict(payload or {})
        out["model_hub"] = get_model_hub()
        self.host._call_js("onAIModelsListed", out)

    def push_models(self, *, refresh: bool = False):
        """Push AnyLabeling one-shot detection models without blocking UI."""
        if not refresh:
            cached = get_cached_oneshot_models()
            if cached is not None:
                self._emit_models_payload(
                    {
                        "ok": True,
                        "models": cached,
                        "message": f"共 {len(cached)} 个可用检测模型",
                    }
                )
                return
        if self._list_worker is not None and self._list_worker.isRunning():
            return
        worker = _ListAiModelsWorker(refresh=refresh, parent=self.host)
        self._list_worker = wire_worker(
            worker,
            on_ok=self._emit_models_payload,
            on_failed=lambda msg: self._emit_models_payload(
                {
                    "ok": False,
                    "models": [],
                    "message": f"加载模型列表失败：{msg}",
                }
            ),
            on_finished=lambda: setattr(self, "_list_worker", None),
        )

    def list_cache(self) -> None:
        self.host._call_js("onAiCacheListed", list_ai_model_cache())

    def delete_cache(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QtCore.QUrlQuery(url).queryItemValue("path") or "").strip())
        result = delete_ai_model_cache(path)
        self.host._call_js("onAiCacheDeleted", result)
        if result.get("ok"):
            self.list_cache()

    def set_model_hub_from_url(self, url: QUrl | None):
        hub = ""
        if url is not None:
            hub = QtCore.QUrlQuery(url).queryItemValue("hub") or ""
        value = set_model_hub(hub)
        self.host._call_js(
            "onAIModelHubChanged",
            {
                "ok": True,
                "model_hub": value,
                "message": (
                    "已切换到魔搭 ModelScope（国内更快）"
                    if value == "modelscope"
                    else "已切换到 GitHub Releases"
                ),
            },
        )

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
        # 开跑前再落盘一次，确保本次下载源与界面一致
        hub = str(payload.get("model_hub") or "").strip()
        if hub:
            set_model_hub(hub)
        else:
            set_model_hub(get_model_hub())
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
        conflict = str(payload.get("conflict") or "replace").strip().lower()
        if conflict not in ("replace", "append", "merge"):
            conflict = "replace"
        # 后端仍按 replace 开关推理；append/merge 在前端合并结果
        replace = conflict == "replace"
        self._ai_conflict = conflict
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
        payload["conflict"] = getattr(self, "_ai_conflict", None) or "replace"
        self.host._call_js("onAIInferResult", payload)

    def _on_failed(self, message: str):
        self.host._call_js(
            "onAIInferResult",
            {"ok": False, "message": f"AI 预标失败：{message}"},
        )

    def _on_thread_finished(self):
        self._ai_worker = None
