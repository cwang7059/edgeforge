"""训练环境一键搭建：按探测结果安装 ultralytics / CUDA 版 PyTorch。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from edgeai_studio.gpu_env import probe_gpu_env

ProgressCb = Callable[[str, int], None]  # message, percent 0-100

_TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
_REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class BootstrapPlan:
    need_ultralytics: bool
    need_torch_cuda: bool
    uninstall_cpu_torch: bool
    reason: str

    @property
    def needed(self) -> bool:
        return self.need_ultralytics or self.need_torch_cuda or self.uninstall_cpu_torch


def plan_from_probe() -> BootstrapPlan:
    info = probe_gpu_env()
    by_id = {c.get("id"): c for c in (info.checks or [])}
    ultra_ok = bool((by_id.get("ultralytics") or {}).get("ok"))
    torch_ok = bool((by_id.get("torch") or {}).get("ok"))
    cuda_ok = bool((by_id.get("torch_cuda") or {}).get("ok"))
    # 有 torch 但非 CUDA → 先卸 CPU 再装 CUDA
    uninstall_cpu = torch_ok and not cuda_ok
    need_cuda = not cuda_ok
    need_ultra = not ultra_ok
    parts = []
    if need_ultra:
        parts.append("ultralytics")
    if uninstall_cpu:
        parts.append("替换 CPU 版 PyTorch 为 CUDA 版")
    elif need_cuda:
        parts.append("CUDA 版 PyTorch")
    reason = "、".join(parts) if parts else "环境已满足"
    return BootstrapPlan(
        need_ultralytics=need_ultra,
        need_torch_cuda=need_cuda,
        uninstall_cpu_torch=uninstall_cpu,
        reason=reason,
    )


def _find_uv() -> str | None:
    return shutil.which("uv")


def _venv_python() -> str:
    return sys.executable


def _run(
    cmd: list[str],
    *,
    cwd: Path | None,
    on_progress: ProgressCb | None,
    label: str,
    pct_start: int,
    pct_end: int,
    env: dict[str, str] | None = None,
) -> None:
    if on_progress:
        on_progress(f"{label}…", pct_start)
    merged = os.environ.copy()
    if env:
        merged.update(env)
    # 拉大 uv 锁等待，避免与其它安装冲突
    merged.setdefault("UV_LOCK_TIMEOUT", "1200")
    merged.setdefault("PYTHONUTF8", "1")
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=merged,
    )
    assert proc.stdout is not None
    lines = 0
    for line in proc.stdout:
        lines += 1
        text = (line or "").strip()
        if not text:
            continue
        # 粗略推进进度
        pct = pct_start + min(
            pct_end - pct_start - 1,
            int((lines / 40) * (pct_end - pct_start)),
        )
        if on_progress:
            # 截断过长日志
            shown = text if len(text) <= 160 else text[:157] + "…"
            on_progress(shown, pct)
    code = proc.wait(timeout=3600)
    if code != 0:
        raise RuntimeError(f"{label}失败（退出码 {code}）")
    if on_progress:
        on_progress(f"{label}完成", pct_end)


def _pip_uv_base(python: str) -> tuple[list[str], bool]:
    """返回安装命令前缀，以及是否为 uv。"""
    uv = _find_uv()
    if uv:
        return [uv, "pip", "install", "--python", python], True
    return [python, "-m", "pip", "install"], False


def _pip_uv_uninstall(python: str) -> list[str]:
    uv = _find_uv()
    if uv:
        return [uv, "pip", "uninstall", "--python", python, "-y"]
    return [python, "-m", "pip", "uninstall", "-y"]


def run_bootstrap(
    *,
    on_progress: ProgressCb | None = None,
    repo_root: Path | None = None,
) -> dict:
    """
    按探测结果安装缺失组件。返回摘要 dict。
    注意：在已加载 torch 的进程内可能需重启应用后生效。
    """
    root = (repo_root or _REPO_ROOT).resolve()
    python = _venv_python()
    plan = plan_from_probe()
    if not plan.needed:
        if on_progress:
            on_progress("训练环境已就绪，无需安装", 100)
        return {
            "ok": True,
            "message": "训练环境已就绪，无需安装",
            "plan": plan.reason,
            "need_restart": False,
        }

    if on_progress:
        on_progress(f"开始安装：{plan.reason}", 2)

    install_base, _is_uv = _pip_uv_base(python)
    steps_done = 0

    if plan.uninstall_cpu_torch:
        uninstall = _pip_uv_uninstall(python)
        _run(
            uninstall + ["torch", "torchvision", "torchaudio"],
            cwd=root,
            on_progress=on_progress,
            label="卸载 CPU 版 PyTorch",
            pct_start=5,
            pct_end=15,
        )
        steps_done += 1

    if plan.need_ultralytics:
        # 可编辑安装含 train extra，拉齐 ultralytics
        cmd = install_base + ["-e", f"{root}[train]"]
        _run(
            cmd,
            cwd=root,
            on_progress=on_progress,
            label="安装 ultralytics（.[train]）",
            pct_start=15 if steps_done else 5,
            pct_end=40,
        )
        steps_done += 1

    if plan.need_torch_cuda:
        cmd = install_base + [
            "torch",
            "torchvision",
            "--index-url",
            _TORCH_INDEX,
        ]
        _run(
            cmd,
            cwd=root,
            on_progress=on_progress,
            label="安装 CUDA 版 PyTorch（体积较大，请耐心等待）",
            pct_start=40 if plan.need_ultralytics or plan.uninstall_cpu_torch else 10,
            pct_end=90,
        )
        steps_done += 1

    if on_progress:
        on_progress("正在复核环境…", 95)
    after = probe_gpu_env()
    ok = after.status in {"ok", "warn"}
    need_restart = True  # 新装模块建议重启宿主进程再开训更稳
    msg = (
        "安装完成，环境已可用。建议重启应用后再开训。"
        if ok
        else f"安装流程结束，但仍未就绪：{after.detail}"
    )
    if on_progress:
        on_progress(msg, 100)
    return {
        "ok": ok,
        "message": msg,
        "plan": plan.reason,
        "status": after.status,
        "need_restart": need_restart,
        "env": after.to_js_dict(),
    }
