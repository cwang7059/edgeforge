"""Train / save / export / GPU env flows for StudioMainWindow."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6 import QtWidgets

from edgeai_studio.bridge import fetch_json, wire_worker
from edgeai_studio.gpu_env import clear_gpu_env_cache, probe_gpu_env
from edgeai_studio.paths import REPO_ROOT, TRAIN_RUNS_DIR
from edgeai_studio.train_dataset import inspect_train_dataset
from edgeai_studio.train_env_bootstrap import plan_from_probe, request_cancel
from edgeai_studio.train_runner import (
    TrainWorker,
    cleanup_orphan_weight_parts,
    parse_train_request,
)
from edgeai_studio.workers import (
    ExportYoloWorker,
    FixTrainEnvWorker,
    SaveLabelsWorker,
)
from edgeai_studio.yolo_export import default_export_root

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class TrainController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host
        self._train_worker: TrainWorker | None = None
        self._save_worker: SaveLabelsWorker | None = None
        self._export_yolo_worker: ExportYoloWorker | None = None
        self._fix_train_env_worker: FixTrainEnvWorker | None = None
        self._auto_fix_train_env_done = False
        self._last_artifact_dir: str | None = None

    def push_gpu_status(
        self, *, maybe_auto_fix: bool = True, force: bool = False
    ):
        info = probe_gpu_env(force=force)
        payload = info.to_js_dict()
        self.host._call_js("onGpuEnv", payload)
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
            self.host._call_js(
                "onFixTrainEnvProgress",
                {"message": "正在安装训练环境，请稍候…", "percent": -1, "busy": True},
            )
            return
        plan = plan_from_probe()
        if not plan.needed:
            self.push_gpu_status(maybe_auto_fix=False)
            self.host._call_js(
                "onFixTrainEnvResult",
                {
                    "ok": True,
                    "message": "训练环境已就绪，无需安装",
                    "auto": auto,
                },
            )
            return
        self.host._call_js(
            "onFixTrainEnvProgress",
            {
                "message": ("自动安装" if auto else "开始安装") + f"：{plan.reason}",
                "percent": 0,
                "busy": True,
                "auto": auto,
            },
        )
        worker = FixTrainEnvWorker(REPO_ROOT, parent=self.host)
        self._fix_train_env_worker = wire_worker(
            worker,
            on_progress=self._on_fix_train_env_progress,
            on_ok=self._on_fix_train_env_ok,
            on_failed=self._on_fix_train_env_failed,
            on_finished=self._on_fix_train_env_thread_finished,
        )

    def cancel_fix_train_env(self):
        killed = request_cancel()
        self.host._call_js(
            "onFixTrainEnvProgress",
            {
                "message": "正在取消安装…" if killed else "没有进行中的安装进程",
                "percent": -1,
                "busy": True,
            },
        )

    def _on_fix_train_env_progress(self, info: dict):
        self.host._call_js("onFixTrainEnvProgress", info or {})

    def _on_fix_train_env_ok(self, result: dict):
        clear_gpu_env_cache()
        env = (result or {}).get("env")
        if isinstance(env, dict):
            self.host._call_js("onGpuEnv", env)
        else:
            self.push_gpu_status(maybe_auto_fix=False, force=True)
        self.host._call_js(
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
        self.host._call_js(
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
                self.host, "尚无产物", "请先完成一次训练后再打开产物目录。"
            )
            return
        target = Path(path)
        if not target.exists():
            QtWidgets.QMessageBox.warning(
                self.host, "路径不存在", f"找不到：\n{path}"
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
                self.host, "无法打开目录", f"{folder}\n\n{exc}"
            )

    def _latest_train_run_dir(self) -> str | None:
        root = TRAIN_RUNS_DIR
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
            self.host,
            "选择训练数据集 (data.yaml)",
            str(start),
            "YOLO data.yaml (*.yaml *.yml);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            info = inspect_train_dataset(path)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self.host, "数据集无效", str(exc))
            return
        self.host._call_js("onTrainDatasetPicked", info.to_js_dict())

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
        out_dir = default_export_root(REPO_ROOT)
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
        self.host._call_js(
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

    def cleanup_weight_parts(self) -> None:
        """Drop incomplete pretrained downloads (repo root / userdata)."""
        removed = cleanup_orphan_weight_parts()
        if removed:
            print(f"[Studio] cleaned {len(removed)} orphan weight .part file(s)")

    def _stop_train_worker(self, *, wait_ms: int = 8000) -> None:
        """Prefer cooperative cancel; terminate only as last resort."""
        worker = self._train_worker
        if worker is None:
            return
        if not worker.isRunning():
            self._train_worker = None
            return
        print("[Studio] requesting TrainWorker interruption")
        try:
            worker.requestInterruption()
            trainer = getattr(worker, "_active_trainer", None)
            if trainer is not None:
                try:
                    setattr(trainer, "stop", True)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
        if worker.wait(wait_ms):
            self._train_worker = None
            return
        print("[Studio] TrainWorker still running — terminate as last resort")
        try:
            worker.terminate()
            worker.wait(2000)
        except Exception:  # noqa: BLE001
            pass
        self._train_worker = None

    def start_train(self):
        print("[Studio] start_train requested")
        if self._train_worker is not None and self._train_worker.isRunning():
            # 允许强制重启卡住的任务（先协作取消）
            self._stop_train_worker()
        # 立刻回写准备态，避免等 getTrainRequest / 探卡期间界面空白
        self._emit_train_starting(message="正在读取训练参数…")
        fetch_json(
            self.host.view.page(),
            "getTrainRequest",
            self._on_train_request_json,
            on_error=lambda msg: self.host._call_js(
                "onTrainFailed", {"message": msg}
            ),
        )

    def _on_train_request_json(self, payload):
        try:
            self._emit_train_starting(message="正在校验数据集与训练参数…")
            if not payload or not isinstance(payload, dict) or not payload.get(
                "data_yaml"
            ):
                self.host._call_js(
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
                self.host._call_js(
                    "onTrainFailed",
                    {"message": f"{env.title}。{env.detail}"},
                )
                self.push_gpu_status(force=True)
                return
            try:
                self._emit_train_starting(
                    message="正在检查 data.yaml 与样本路径…",
                    total=epochs_hint,
                    display_name=display_hint,
                    device=env.train_device,
                )
                inspect_train_dataset(payload["data_yaml"])
                request = parse_train_request(payload, TRAIN_RUNS_DIR)
            except Exception as exc:  # noqa: BLE001
                self.host._call_js("onTrainFailed", {"message": str(exc)})
                return

            worker = TrainWorker(request, parent=self.host)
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
            self._train_worker = wire_worker(
                worker,
                on_progress=self._on_train_progress,
                on_ok=self._on_train_finished,
                on_failed=self._on_train_failed,
                on_finished=self._on_train_thread_finished,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[Studio] start_train error: {exc}")
            self.host._call_js(
                "onTrainFailed",
                {"message": f"启动训练异常：{exc}"},
            )

    def _on_train_progress(self, info: dict):
        self.host._call_js("onTrainProgress", info)

    def _on_train_finished(self, info: dict):
        save_dir = (info or {}).get("save_dir")
        if save_dir:
            self._last_artifact_dir = str(save_dir)
        self.host._call_js("onTrainFinished", info)

    def _on_train_failed(self, message: str):
        self.host._call_js("onTrainFailed", {"message": message})

    def _on_train_thread_finished(self):
        self._train_worker = None
