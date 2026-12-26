"""Ultralytics 真训练薄封装（后台线程 + 进度回调）。"""

from __future__ import annotations

import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from edgeai_studio.paths import PRETRAINED_DIR, REPO_ROOT, USERDATA_DIR, WEIGHTS_DIR
from edgeai_studio.workers.base import StudioWorker

_REPO_ROOT = REPO_ROOT
_PRETRAINED_DIR = PRETRAINED_DIR
_WEIGHTS_DIR = WEIGHTS_DIR

# 官方资源 + 国内常用加速镜像（按顺序尝试；校验文件大小防假成功）
_WEIGHT_URLS: dict[str, list[str]] = {
    "yolov8n.pt": [
        "https://hf-mirror.com/Ultralytics/YOLOv8/resolve/main/yolov8n.pt",
        "https://huggingface.co/Ultralytics/YOLOv8/resolve/main/yolov8n.pt",
        "https://ghproxy.net/https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt",
        "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt",
    ],
    "yolov10n.pt": [
        "https://ghproxy.net/https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov10n.pt",
        "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov10n.pt",
    ],
}


@dataclass(frozen=True)
class TrainRequest:
    data_yaml: str
    display_name: str
    epochs: int
    batch: int
    imgsz: int
    device: str
    seed: int
    workers: int
    pretrained: str
    project_dir: str
    run_name: str
    # 高级：优化器 / 损失 / 增强 → 直接传给 Ultralytics train()
    advanced: dict
    export_onnx: bool = True


def _is_weight_part(path: Path) -> bool:
    """Match our ``name.pt.part`` and Ultralytics/HF ``.name.pt.<hash>.part``."""
    n = path.name.lower()
    if n.endswith(".pt.part"):
        return True
    if n.endswith(".part") and ".pt." in n:
        return True
    return False


def cleanup_orphan_weight_parts() -> list[str]:
    """Remove incomplete weight downloads under userdata and stray roots.

    Downloads must land only in ``userdata/pretrained``; repo-root / cwd
    ``*.part`` leftovers (including Ultralytics hash parts) are deleted.
    """
    removed: list[str] = []
    scan_dirs = (
        _PRETRAINED_DIR,
        _WEIGHTS_DIR,
        USERDATA_DIR,
        _REPO_ROOT,
        Path.cwd(),
    )
    seen: set[Path] = set()
    for folder in scan_dirs:
        try:
            root = folder.resolve()
        except OSError:
            continue
        if root in seen or not root.is_dir():
            continue
        seen.add(root)
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for path in children:
            if not path.is_file():
                continue
            if not _is_weight_part(path):
                continue
            try:
                path.unlink(missing_ok=True)
                removed.append(str(path))
            except OSError:
                continue
    return removed


def _find_local_weights(name: str) -> Path | None:
    """查找已有本地权重；忽略明显未下完的小文件。优先 userdata，不鼓励仓库根。"""
    candidates = (
        _PRETRAINED_DIR / name,
        _WEIGHTS_DIR / name,
        # 兼容历史误落位置（仅接受完整文件）
        _REPO_ROOT / name,
        Path.cwd() / name,
    )
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 1_000_000:
                return cand.resolve()
        except OSError:
            continue
    return None


def resolve_weights(pretrained: str) -> str:
    """解析初始模型：本地 userdata/pretrained 优先。

    不再直接把裸文件名交给 Ultralytics（会默默从 GitHub 慢速下载）。
    缺失时请走 ensure_local_weights()。
    """
    raw = (pretrained or "yolov8n.pt").strip() or "yolov8n.pt"
    # yaml 结构：从零训，交给 Ultralytics
    if raw.lower().endswith(".yaml") or raw.lower().endswith(".yml"):
        name = Path(raw).name
        for cand in (_PRETRAINED_DIR / name, Path(raw)):
            if cand.is_file():
                return str(cand.resolve())
        return name

    name = Path(raw).name
    if Path(raw).is_file() and Path(raw).stat().st_size > 1_000_000:
        return str(Path(raw).resolve())
    found = _find_local_weights(name)
    if found is not None:
        return str(found)
    # 仍返回本地目标路径（尚未下载）；调用方应 ensure
    _PRETRAINED_DIR.mkdir(parents=True, exist_ok=True)
    return str((_PRETRAINED_DIR / name).resolve())


def ensure_local_weights(
    pretrained: str,
    *,
    on_progress: Callable[[str, int], None] | None = None,
) -> str:
    """确保权重在 userdata/pretrained；缺失则按镜像列表下载（带进度）。"""
    cleanup_orphan_weight_parts()

    raw = (pretrained or "yolov8n.pt").strip() or "yolov8n.pt"
    if raw.lower().endswith((".yaml", ".yml")):
        return resolve_weights(raw)

    name = Path(raw).name
    found = _find_local_weights(name)
    if found is not None:
        return str(found)

    urls = list(_WEIGHT_URLS.get(name) or [])
    if Path(raw).is_file() is False and raw.startswith("http"):
        urls.insert(0, raw)
    if not urls:
        raise RuntimeError(
            f"本地缺少预训练权重 {name}，且没有可下载地址。"
            f"请手动放到：{_PRETRAINED_DIR / name}"
        )

    _PRETRAINED_DIR.mkdir(parents=True, exist_ok=True)
    dest = _PRETRAINED_DIR / name
    partial = dest.with_suffix(dest.suffix + ".part")
    try:
        partial.unlink(missing_ok=True)
    except OSError:
        pass
    # 清掉仓库根 / cwd 残缺或完整误下（完整的也应迁到 pretrained，避免双份）
    for junk in (_REPO_ROOT / name, Path.cwd() / name):
        try:
            if not junk.is_file():
                continue
            if junk.resolve() == dest.resolve():
                continue
            if junk.stat().st_size < 1_000_000:
                junk.unlink(missing_ok=True)
        except OSError:
            pass

    last_err: Exception | None = None
    for i, url in enumerate(urls):
        try:
            if on_progress:
                on_progress(
                    f"正在下载预训练权重 {name}（镜像 {i + 1}/{len(urls)}）…",
                    2,
                )
            _download_file(url, partial, on_progress=on_progress, label=name)
            # yolov8n.pt 约 6.2MB；过小视为镜像返回了错误页
            min_bytes = 5_000_000 if name.endswith("n.pt") else 1_000_000
            if partial.stat().st_size < min_bytes:
                raise RuntimeError(
                    f"下载文件过小（{partial.stat().st_size} B），可能镜像失败"
                )
            partial.replace(dest)
            if on_progress:
                on_progress(f"权重已缓存：{dest}", 5)
            return str(dest.resolve())
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                pass
            continue

    raise RuntimeError(
        f"无法获取预训练权重 {name}。"
        f"请检查网络，或手动下载后放到：\n  {dest}\n"
        f"详情：{last_err}"
    )


def _download_file(
    url: str,
    dest: Path,
    *,
    on_progress: Callable[[str, int], None] | None,
    label: str,
) -> None:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "EdgeForge-Studio/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        chunk = 256 * 1024
        last_pct = -1
        t0 = time.time()
        with dest.open("wb") as f:
            while True:
                buf = resp.read(chunk)
                if not buf:
                    break
                f.write(buf)
                done += len(buf)
                if on_progress and total > 0:
                    pct = min(99, int(done / total * 100))
                    if pct != last_pct and (pct % 2 == 0 or pct >= 99):
                        last_pct = pct
                        mb = done / (1024 * 1024)
                        total_mb = total / (1024 * 1024)
                        elapsed = max(0.1, time.time() - t0)
                        speed = done / elapsed / 1024
                        on_progress(
                            f"下载 {label}：{mb:.1f}/{total_mb:.1f} MB"
                            f"（{speed:.0f} KB/s）",
                            max(2, min(8, 2 + pct // 20)),
                        )


def parse_train_request(payload: dict, project_dir: Path) -> TrainRequest:
    """从页面 JSON 构造请求；缺字段或非法时抛 ValueError。"""
    data_yaml = str(payload.get("data_yaml") or "").strip()
    if not data_yaml:
        raise ValueError("缺少 data.yaml 路径")
    if not Path(data_yaml).is_file():
        raise ValueError(f"找不到 data.yaml：{data_yaml}")

    epochs = int(payload.get("epochs") or 0)
    if epochs < 1:
        raise ValueError("训练轮数至少为 1")
    epochs = min(epochs, 1000)

    batch = int(payload.get("batch") or 16)
    if batch < 1:
        raise ValueError("批大小至少为 1")
    batch = min(batch, 256)

    imgsz = int(payload.get("imgsz") or 640)
    if imgsz < 32:
        raise ValueError("输入边长至少为 32")
    if imgsz % 32 != 0:
        raise ValueError("输入边长建议为 32 的倍数（如 128/320/640/1024）")

    seed = int(payload.get("seed") if payload.get("seed") is not None else 42)
    if seed < 0:
        raise ValueError("随机种子须为非负整数")

    workers = int(payload.get("workers") if payload.get("workers") is not None else 0)
    if workers < 0:
        raise ValueError("workers 须为非负整数")
    workers = min(workers, 32)

    device = str(payload.get("device") or "0").strip() or "0"
    pretrained = str(payload.get("pretrained") or "yolov8n.pt").strip()
    advanced = _parse_advanced(payload, epochs)

    display = str(payload.get("display_name") or Path(data_yaml).parent.name)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in display)
    safe_name = (safe_name or "train").strip("_")[:64]
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_name = f"{safe_name}_{stamp}"

    return TrainRequest(
        data_yaml=data_yaml,
        display_name=display,
        epochs=epochs,
        batch=batch,
        imgsz=imgsz,
        device=device,
        seed=seed,
        workers=workers,
        pretrained=pretrained,
        project_dir=str(project_dir.resolve()),
        run_name=run_name,
        advanced=advanced,
        export_onnx=bool(payload.get("export_onnx", True)),
    )


def _f(payload: dict, key: str, default: float) -> float:
    if payload.get(key) is None:
        return float(default)
    return float(payload[key])


def _b(payload: dict, key: str, default: bool) -> bool:
    if payload.get(key) is None:
        return bool(default)
    return bool(payload[key])


def _parse_advanced(payload: dict, epochs: int) -> dict:
    """解析高级训练参数；optimizer=auto 时不带 lr0/momentum。"""
    optimizer = str(payload.get("optimizer") or "auto").strip() or "auto"
    if optimizer not in {"auto", "SGD", "AdamW", "sgd", "adamw"}:
        raise ValueError("优化器仅支持 auto / SGD / AdamW")
    if optimizer.lower() == "sgd":
        optimizer = "SGD"
    elif optimizer.lower() == "adamw":
        optimizer = "AdamW"

    def _clamp01(name: str, val: float, lo: float = 0.0, hi: float = 1.0) -> float:
        if not (lo <= val <= hi):
            raise ValueError(f"{name} 须在 [{lo}, {hi}] 内")
        return val

    lrf = _clamp01("lrf", _f(payload, "lrf", 0.01), 1e-12, 1.0)
    weight_decay = _clamp01("weight_decay", _f(payload, "weight_decay", 0.0005))
    warmup_epochs = _f(payload, "warmup_epochs", 3.0)
    if warmup_epochs < 0:
        raise ValueError("warmup_epochs 须 ≥ 0")

    box = _f(payload, "box", 7.5)
    cls = _f(payload, "cls", 0.5)
    dfl = _f(payload, "dfl", 1.5)
    for n, v in (("box", box), ("cls", cls), ("dfl", dfl)):
        if v <= 0:
            raise ValueError(f"{n} 须 > 0")

    degrees = _f(payload, "degrees", 0.0)
    if not (0 <= degrees <= 180):
        raise ValueError("degrees 须在 [0, 180]")

    close_mosaic = int(payload.get("close_mosaic") if payload.get("close_mosaic") is not None else min(10, epochs))
    if close_mosaic < 0:
        raise ValueError("close_mosaic 须 ≥ 0")
    close_mosaic = min(close_mosaic, epochs)

    adv: dict = {
        "optimizer": optimizer,
        "lrf": lrf,
        "weight_decay": weight_decay,
        "cos_lr": _b(payload, "cos_lr", False),
        "warmup_epochs": warmup_epochs,
        "amp": _b(payload, "amp", True),
        "deterministic": _b(payload, "deterministic", True),
        "box": box,
        "cls": cls,
        "dfl": dfl,
        "hsv_h": _clamp01("hsv_h", _f(payload, "hsv_h", 0.015)),
        "hsv_s": _clamp01("hsv_s", _f(payload, "hsv_s", 0.7)),
        "hsv_v": _clamp01("hsv_v", _f(payload, "hsv_v", 0.4)),
        "degrees": degrees,
        "translate": _clamp01("translate", _f(payload, "translate", 0.1)),
        "scale": _clamp01("scale", _f(payload, "scale", 0.5)),
        "flipud": _clamp01("flipud", _f(payload, "flipud", 0.0)),
        "fliplr": _clamp01("fliplr", _f(payload, "fliplr", 0.5)),
        "mosaic": _clamp01("mosaic", _f(payload, "mosaic", 1.0)),
        "mixup": _clamp01("mixup", _f(payload, "mixup", 0.0)),
        "close_mosaic": close_mosaic,
    }
    # auto 与手动互斥：auto 不传 lr0/momentum，避免界面“已设置”却被覆盖
    if optimizer != "auto":
        lr0 = _f(payload, "lr0", 0.001)
        if not (0 < lr0 <= 1):
            raise ValueError("lr0 须满足 0 < lr0 ≤ 1")
        momentum = _f(payload, "momentum", 0.937)
        if not (0 <= momentum < 1):
            raise ValueError("momentum 须满足 0 ≤ momentum < 1")
        adv["lr0"] = lr0
        adv["momentum"] = momentum
    return adv


class TrainWorker(StudioWorker):
    """在后台线程跑 YOLO.train，经信号回传进度。"""

    def __init__(self, request: TrainRequest, parent=None):
        super().__init__(parent)
        self._req = request
        self._t0 = 0.0
        self._active_trainer = None

    def execute(self) -> dict:
        self._t0 = time.time()
        try:
            return self._train()
        except Exception as exc:  # noqa: BLE001 — 统一回传界面
            raise RuntimeError(_friendly_train_error(exc)) from exc

    def _raise_if_cancelled(self, trainer=None) -> None:
        if not self.isInterruptionRequested():
            return
        if trainer is not None:
            try:
                # Ultralytics：设 stop 后在 batch/epoch 边界退出
                setattr(trainer, "stop", True)
            except Exception:  # noqa: BLE001
                pass
        raise RuntimeError("训练已取消")

    def _emit_progress(
        self,
        *,
        epoch: int,
        total: int,
        map50: float | None = None,
        box_loss: float | None = None,
        recall: float | None = None,
        device: str = "",
        status: str = "running",
        slow_reason: str = "",
    ) -> None:
        elapsed = max(0.0, time.time() - self._t0)
        payload = {
            "status": status,
            "epoch": epoch,
            "total": total,
            "map50": map50,
            "box_loss": box_loss,
            "recall": recall,
            "device": device,
            "elapsed_sec": round(elapsed, 1),
            "run_name": self._req.run_name,
            "display_name": self._req.display_name,
        }
        if slow_reason:
            payload["slow_reason"] = slow_reason
        self.progress.emit(payload)

    def _train(self) -> dict:
        self._emit_progress(
            epoch=0,
            total=self._req.epochs,
            status="starting",
            slow_reason="正在导入 ultralytics / PyTorch…",
        )
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise RuntimeError(
                "未安装训练依赖 ultralytics。请在当前环境执行：pip install ultralytics"
            ) from exc

        self._emit_progress(
            epoch=0,
            total=self._req.epochs,
            status="starting",
            slow_reason="正在检测 GPU / CUDA…",
        )
        from edgeai_studio.gpu_env import probe_gpu_env

        env = probe_gpu_env()
        # 产品硬性：只 GPU 训练，禁止 CPU 降级
        if not env.cuda_available:
            raise RuntimeError(f"{env.title}。{env.detail}")

        project = Path(self._req.project_dir)
        project.mkdir(parents=True, exist_ok=True)

        # 界面可改 device；无 CUDA 已在上方拦截。非 "cpu" 时优先用请求值
        device = self._req.device if self._req.device.lower() != "cpu" else "0"
        device_label = env.train_device
        slow_reason = (
            f"{env.title}：{env.detail}" if env.status == "warn" else ""
        )

        self._emit_progress(
            epoch=0,
            total=self._req.epochs,
            device=device_label,
            status="starting",
            slow_reason=slow_reason or "正在准备预训练权重…",
        )

        def _weight_progress(msg: str, _pct: int) -> None:
            self._emit_progress(
                epoch=0,
                total=self._req.epochs,
                device=device_label,
                status="starting",
                slow_reason=msg,
            )

        self._raise_if_cancelled()
        # 禁止把裸文件名交给 Ultralytics（会走 GitHub 慢下载且无界面提示）
        weights = ensure_local_weights(
            self._req.pretrained, on_progress=_weight_progress
        )
        # 引导 ultralytics 缓存目录到 userdata，避免再次落到 cwd / 仓库根
        os.environ.setdefault("YOLO_CONFIG_DIR", str(USERDATA_DIR))
        self._raise_if_cancelled()
        self._emit_progress(
            epoch=0,
            total=self._req.epochs,
            device=device_label,
            status="starting",
            slow_reason=f"正在加载权重：{Path(weights).name}",
        )
        model = YOLO(weights)
        worker = self
        _batch_last_emit = [0.0]

        def on_pretrain_routine_start(trainer) -> None:  # noqa: ARG001
            worker._active_trainer = trainer
            worker._raise_if_cancelled(trainer)
            worker._emit_progress(
                epoch=0,
                total=self._req.epochs,
                device=device_label,
                status="starting",
                slow_reason="正在初始化训练例程（构建 dataloader）…",
            )

        def on_train_start(trainer) -> None:
            worker._active_trainer = trainer
            worker._raise_if_cancelled(trainer)
            total = int(getattr(trainer, "epochs", self._req.epochs) or self._req.epochs)
            worker._emit_progress(
                epoch=0,
                total=total,
                device=device_label,
                status="starting",
                slow_reason="训练循环已启动，正在预热 CUDA / 跑首个 batch…",
            )

        def on_train_epoch_start(trainer) -> None:
            worker._active_trainer = trainer
            worker._raise_if_cancelled(trainer)
            epoch = int(trainer.epoch) + 1
            total = int(trainer.epochs)
            worker._emit_progress(
                epoch=max(0, epoch - 1),
                total=total,
                device=device_label,
                status="starting" if epoch <= 1 else "running",
                slow_reason=f"开始 Epoch {epoch} / {total}…",
            )

        def on_train_batch_end(trainer) -> None:
            worker._active_trainer = trainer
            worker._raise_if_cancelled(trainer)
            # 首个 epoch 前给心跳，避免长时间无回调
            now = time.time()
            if now - _batch_last_emit[0] < 1.5:
                return
            _batch_last_emit[0] = now
            epoch = int(getattr(trainer, "epoch", 0)) + 1
            total = int(getattr(trainer, "epochs", self._req.epochs) or self._req.epochs)
            batch_i = getattr(trainer, "batch_i", None)
            nb = getattr(trainer, "nb", None)
            if batch_i is not None and nb:
                msg = f"Epoch {epoch}/{total} · batch {int(batch_i) + 1}/{int(nb)}"
            else:
                msg = f"Epoch {epoch}/{total} · 训练中…"
            box_loss = None
            try:
                loss_items = trainer.loss_items
                if loss_items is not None and len(loss_items) > 0:
                    box_loss = float(loss_items[0])
            except Exception:
                box_loss = None
            worker._emit_progress(
                epoch=epoch if epoch > 1 else 0,
                total=total,
                box_loss=box_loss,
                device=device_label,
                status="starting" if epoch <= 1 else "running",
                slow_reason=msg,
            )

        def on_train_epoch_end(trainer) -> None:
            worker._raise_if_cancelled(trainer)
            epoch = int(trainer.epoch) + 1
            total = int(trainer.epochs)
            box_loss = None
            try:
                loss_items = trainer.loss_items
                if loss_items is not None and len(loss_items) > 0:
                    box_loss = float(loss_items[0])
            except Exception:
                box_loss = None
            worker._emit_progress(
                epoch=epoch,
                total=total,
                box_loss=box_loss,
                device=device_label,
                status="running",
                slow_reason=slow_reason,
            )

        def on_fit_epoch_end(trainer) -> None:
            worker._raise_if_cancelled(trainer)
            metrics = getattr(trainer, "metrics", None) or {}
            map50 = _metric(metrics, ("metrics/mAP50(B)", "metrics/mAP50"))
            recall = _metric(
                metrics, ("metrics/recall(B)", "metrics/recall")
            )
            box_loss = None
            try:
                loss_items = trainer.loss_items
                if loss_items is not None and len(loss_items) > 0:
                    box_loss = float(loss_items[0])
            except Exception:
                box_loss = None
            epoch = int(trainer.epoch) + 1
            total = int(trainer.epochs)
            worker._emit_progress(
                epoch=epoch,
                total=total,
                map50=map50,
                box_loss=box_loss,
                recall=recall,
                device=device_label,
                status="running",
                slow_reason=slow_reason,
            )

        for cb_name, cb_fn in (
            ("on_pretrain_routine_start", on_pretrain_routine_start),
            ("on_train_start", on_train_start),
            ("on_train_epoch_start", on_train_epoch_start),
            ("on_train_batch_end", on_train_batch_end),
            ("on_train_epoch_end", on_train_epoch_end),
            ("on_fit_epoch_end", on_fit_epoch_end),
        ):
            try:
                model.add_callback(cb_name, cb_fn)
            except Exception:  # noqa: BLE001 — 旧版 ultralytics 可能缺部分回调
                pass

        self._emit_progress(
            epoch=0,
            total=self._req.epochs,
            device=device_label,
            status="starting",
            slow_reason="正在进入 YOLO.train（缓存数据集 / 编译 CUDA 内核）…",
        )
        train_kwargs = {
            "data": self._req.data_yaml,
            "epochs": self._req.epochs,
            "batch": self._req.batch,
            "imgsz": self._req.imgsz,
            "project": str(project),
            "name": self._req.run_name,
            "exist_ok": True,
            "plots": False,
            "verbose": False,
            "device": device,
            "workers": self._req.workers,
            "seed": self._req.seed,
        }
        train_kwargs.update(self._req.advanced or {})
        results = model.train(**train_kwargs)

        save_dir = Path(str(results.save_dir))
        best_pt = save_dir / "weights" / "best.pt"
        last_pt = save_dir / "weights" / "last.pt"
        weights_path = best_pt if best_pt.is_file() else last_pt
        if not weights_path.is_file():
            raise RuntimeError(f"训练结束但未找到权重：{save_dir / 'weights'}")

        onnx_path = None
        if self._req.export_onnx:
            try:
                export_model = YOLO(str(weights_path))
                out = export_model.export(
                    format="onnx", imgsz=self._req.imgsz, simplify=True
                )
                onnx_cand = Path(str(out))
                if onnx_cand.is_file():
                    onnx_path = str(onnx_cand)
            except Exception as exc:  # noqa: BLE001
                onnx_path = None
                _ = exc

        final_metrics = getattr(results, "results_dict", None) or {}
        map50 = _metric(final_metrics, ("metrics/mAP50(B)", "metrics/mAP50"))
        recall = _metric(
            final_metrics, ("metrics/recall(B)", "metrics/recall")
        )
        box_loss = _metric(
            final_metrics, ("train/box_loss", "val/box_loss")
        )

        elapsed = max(0.0, time.time() - self._t0)
        result = {
            "status": "done",
            "epoch": self._req.epochs,
            "total": self._req.epochs,
            "map50": map50,
            "box_loss": box_loss,
            "recall": recall,
            "device": device_label,
            "elapsed_sec": round(elapsed, 1),
            "run_name": self._req.run_name,
            "display_name": self._req.display_name,
            "best_pt": str(weights_path),
            "onnx": onnx_path,
            "save_dir": str(save_dir),
            "params": {
                "epochs": self._req.epochs,
                "batch": self._req.batch,
                "imgsz": self._req.imgsz,
                "device": device,
                "seed": self._req.seed,
                "workers": self._req.workers,
                "pretrained": self._req.pretrained,
                **(self._req.advanced or {}),
            },
        }
        if slow_reason:
            result["slow_reason"] = slow_reason
        return result


def _friendly_train_error(exc: BaseException) -> str:
    """把常见训练失败译成用户可读原因。"""
    raw = str(exc) or exc.__class__.__name__
    low = raw.lower()
    if "ultralytics" in low and (
        "no module" in low or isinstance(exc, ImportError)
    ):
        return (
            "训练失败：未安装 ultralytics。"
            "请使用完整安装包，或在当前环境执行 pip install ultralytics。"
        )
    if "cuda" in low and (
        "out of memory" in low or "oom" in low or "cudnn" in low
    ):
        return (
            "训练失败：显存不足或 CUDA 异常。可降低批大小(batch)或输入边长(imgsz)后重试。"
            f"详情：{raw}"
        )
    if "no labels found" in low:
        return (
            "训练失败：找不到与图片配对的标签。"
            "请确认 data.yaml 指向含真实 images/ 与 labels/ 的目录"
            "（不要用解析后变成 frame 的联接路径；可改选 yolo_train\\data.yaml）。"
            f"详情：{raw}"
        )
    if "data.yaml" in low or "dataset" in low or "images" in low:
        return f"训练失败：数据集无法读取。请检查 data.yaml 与 images/labels。详情：{raw}"
    if "yolov8" in low or "yolov10" in low or "download" in low or "urlopen" in low or "offline" in low:
        return (
            "训练失败：缺少预训练权重或无法下载。"
            "断网环境请把权重预置到 userdata/pretrained/。"
            f"详情：{raw}"
        )
    return f"训练失败：{raw}"


def _metric(metrics: dict, keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key in metrics and metrics[key] is not None:
            try:
                return float(metrics[key])
            except (TypeError, ValueError):
                continue
    return None


def _self_check() -> None:
    assert resolve_weights("yolov8n.pt").endswith("yolov8n.pt") or Path(
        resolve_weights("yolov8n.pt")
    ).name == "yolov8n.pt"
    assert resolve_weights("yolov10n.yaml").endswith(".yaml")
    # 用自身文件冒充 yaml 路径仅测解析
    req = parse_train_request(
        {
            "data_yaml": __file__,
            "epochs": 2,
            "batch": 8,
            "imgsz": 640,
            "device": "0",
            "seed": 42,
            "workers": 0,
            "pretrained": "yolov8n.pt",
            "optimizer": "auto",
            "display_name": "demo",
        },
        Path("."),
    )
    assert req.batch == 8 and req.imgsz == 640 and req.seed == 42
    assert "lr0" not in req.advanced
    req2 = parse_train_request(
        {
            "data_yaml": __file__,
            "epochs": 5,
            "batch": 2,
            "imgsz": 640,
            "pretrained": "yolov8n.pt",
            "optimizer": "AdamW",
            "lr0": 0.001,
            "momentum": 0.9,
        },
        Path("."),
    )
    assert req2.advanced.get("optimizer") == "AdamW"
    assert req2.advanced.get("lr0") == 0.001
    try:
        parse_train_request(
            {
                "data_yaml": __file__,
                "epochs": 1,
                "batch": 1,
                "imgsz": 100,  # 非 32 倍数
                "pretrained": "yolov8n.pt",
            },
            Path("."),
        )
        raise AssertionError("应拒绝非 32 倍数 imgsz")
    except ValueError:
        pass


if __name__ == "__main__":
    _self_check()
    print("train_runner self-check OK")
