"""Deploy / devices flows for StudioMainWindow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from edgeai_studio.bridge import fetch_json, wire_worker
from edgeai_studio.deploy_ssh import (
    load_devices,
    probe_device,
    save_devices,
)
from edgeai_studio.history_db import append_event
from edgeai_studio.rknn_convert import probe_rknn_toolkit
from edgeai_studio.workers import DeploySshWorker, RknnConvertWorker

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class DeployController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._deploy_worker: DeploySshWorker | None = None
        self._rknn_worker: RknnConvertWorker | None = None

    def push_devices(self):
        devices = [d.to_public_dict() for d in load_devices()]
        self.host._call_js("onDevicesLoaded", {"devices": devices})

    def save_devices_from_ui(self):
        fetch_json(
            self.host.view.page(),
            "getDevicesPayload",
            self._on_devices_save_json,
            on_error=lambda msg: self.host._call_js(
                "onDevicesSaved", {"ok": False, "message": msg}
            ),
        )

    def _on_devices_save_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onDevicesSaved",
                {"ok": False, "message": "没有可保存的设备数据"},
            )
            return
        devices = payload.get("devices") or []
        try:
            path = save_devices(devices)
        except Exception as exc:  # noqa: BLE001
            self.host._call_js(
                "onDevicesSaved",
                {"ok": False, "message": f"保存失败：{exc}"},
            )
            return
        self.host._call_js(
            "onDevicesSaved",
            {
                "ok": True,
                "message": f"已保存 {len(devices)} 台设备",
                "path": str(path),
                "devices": [d.to_public_dict() for d in load_devices()],
            },
        )

    def probe_device_from_ui(self):
        fetch_json(
            self.host.view.page(),
            "getProbeDevicePayload",
            self._on_probe_device_json,
            on_error=lambda msg: self.host._call_js(
                "onDeviceProbeResult", {"ok": False, "message": msg}
            ),
        )

    def _on_probe_device_json(self, device):
        if not device or not isinstance(device, dict):
            self.host._call_js(
                "onDeviceProbeResult",
                {"ok": False, "message": "没有待探测设备"},
            )
            return
        try:
            result = probe_device(device)
        except Exception as exc:  # noqa: BLE001
            self.host._call_js(
                "onDeviceProbeResult",
                {
                    "ok": False,
                    "online": False,
                    "id": device.get("id"),
                    "message": str(exc),
                },
            )
            return
        self.host._call_js("onDeviceProbeResult", result)

    def start_deploy(self):
        if self._deploy_worker is not None and self._deploy_worker.isRunning():
            self.host._call_js(
                "onDeployProgress",
                {"message": "正在下发，请稍候…", "percent": -1, "busy": True},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getDeployPayload",
            self._on_deploy_payload_json,
            on_error=lambda msg: self.host._call_js(
                "onDeployResult", {"ok": False, "message": msg}
            ),
        )

    def _on_deploy_payload_json(self, payload):
        if not payload or not isinstance(payload, dict):
            self.host._call_js(
                "onDeployResult",
                {"ok": False, "message": "没有可下发的数据"},
            )
            return
        devices = payload.get("devices") or []
        files = payload.get("files") or []
        # 同步保存设备列表
        try:
            save_devices(devices)
        except Exception:  # noqa: BLE001
            pass
        worker = DeploySshWorker(devices, files, parent=self.host)
        self._deploy_worker = wire_worker(
            worker,
            on_progress=self._on_deploy_progress,
            on_ok=self._on_deploy_ok,
            on_failed=self._on_deploy_failed,
            on_finished=self._on_deploy_thread_finished,
        )

    def _on_deploy_progress(self, info: dict):
        self.host._call_js("onDeployProgress", info or {})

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
        info = result or {}
        rows = info.get("results") or []
        ok_n = sum(1 for r in rows if isinstance(r, dict) and r.get("ok"))
        fail_n = sum(1 for r in rows if isinstance(r, dict) and not r.get("ok"))
        overall_ok = bool(info.get("ok", fail_n == 0 and ok_n > 0))
        names = [
            str(r.get("name") or r.get("host") or r.get("id") or "")
            for r in rows
            if isinstance(r, dict)
        ]
        names = [n for n in names if n][:6]
        summary = str(info.get("message") or "").strip()
        if not summary:
            summary = f"成功 {ok_n} · 失败 {fail_n}"
            if names:
                summary += f" · {', '.join(names)}"
        try:
            from edgeai_studio.studio_tasks import get_current_task

            cur = get_current_task()
        except Exception:  # noqa: BLE001
            cur = None
        append_event(
            kind="deploy",
            title=("端侧部署" if overall_ok else "端侧部署部分失败")
            + (f" · {cur['name']}" if cur else ""),
            summary=summary,
            status="ok" if overall_ok else "fail",
            detail={
                "ok": ok_n,
                "fail": fail_n,
                "devices": names,
                "task_id": (cur or {}).get("id") or "",
                "task_name": (cur or {}).get("name") or "",
                "recommended_train": (cur or {}).get("recommended_train") or "",
            },
        )
        self.host._call_js(
            "onDeployResult",
            {
                **info,
                "devices": [d.to_public_dict() for d in load_devices()],
            },
        )

    def _on_deploy_failed(self, message: str):
        append_event(
            kind="deploy",
            title="端侧部署失败",
            summary=str(message or "下发失败"),
            status="fail",
        )
        self.host._call_js(
            "onDeployResult",
            {"ok": False, "message": f"下发失败：{message}", "results": []},
        )

    def _on_deploy_thread_finished(self):
        self._deploy_worker = None

    def probe_rknn(self) -> None:
        self.host._call_js("onRknnProbeResult", probe_rknn_toolkit())

    def start_rknn_convert(self) -> None:
        if self._rknn_worker is not None and self._rknn_worker.isRunning():
            self.host._call_js(
                "onRknnConvertProgress",
                {"message": "正在转换 RKNN，请稍候…", "percent": -1},
            )
            return
        fetch_json(
            self.host.view.page(),
            "getRknnConvertPayload",
            self._on_rknn_payload,
            on_error=lambda msg: self.host._call_js(
                "onRknnConvertResult", {"ok": False, "message": msg}
            ),
        )

    def _on_rknn_payload(self, payload) -> None:
        if not isinstance(payload, dict):
            self.host._call_js(
                "onRknnConvertResult",
                {"ok": False, "message": "缺少转换参数"},
            )
            return
        onnx = str(payload.get("onnx") or "").strip()
        pt = str(payload.get("best_pt") or payload.get("pt") or "").strip()
        platform = str(payload.get("target_platform") or "rk3588").strip() or "rk3588"
        try:
            imgsz = int(payload.get("imgsz") or 640)
        except (TypeError, ValueError):
            imgsz = 640
        if not onnx and not pt:
            self.host._call_js(
                "onRknnConvertResult",
                {"ok": False, "message": "请先绑定训练产物（best.pt / ONNX）"},
            )
            return
        worker = RknnConvertWorker(
            onnx_path=onnx,
            pt_path=pt,
            target_platform=platform,
            imgsz=imgsz,
            parent=self.host,
        )
        self._rknn_worker = wire_worker(
            worker,
            on_progress=lambda info: self.host._call_js(
                "onRknnConvertProgress", info or {}
            ),
            on_ok=self._on_rknn_ok,
            on_failed=lambda msg: self.host._call_js(
                "onRknnConvertResult",
                {"ok": False, "message": f"转换失败：{msg}"},
            ),
            on_finished=lambda: setattr(self, "_rknn_worker", None),
        )

    def _on_rknn_ok(self, result: dict) -> None:
        info = result or {}
        ok = bool(info.get("ok"))
        append_event(
            kind="deploy",
            title="RKNN 转换" if ok else "RKNN 转换未完成",
            summary=str(info.get("message") or ""),
            status="ok" if ok else "fail",
            detail={
                "onnx": info.get("onnx") or "",
                "rknn": info.get("rknn") or "",
                "target_platform": info.get("target_platform") or "",
                "available": info.get("available"),
            },
            path=str(info.get("rknn") or info.get("onnx") or ""),
        )
        self.host._call_js("onRknnConvertResult", info)
