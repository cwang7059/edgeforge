"""训练环境一键搭建：按探测结果安装 ultralytics / CUDA 版 PyTorch。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from edgeai_studio.gpu_env import probe_gpu_env
from edgeai_studio.paths import REPO_ROOT

# message / percent / busy / stalled / hint
ProgressCb = Callable[[dict], None]

_TORCH_INDEX = "https://download.pytorch.org/whl/cu128"
REPO_ROOT = REPO_ROOT

# 供「取消安装」打断当前子进程
_active_proc: subprocess.Popen | None = None
_active_lock = threading.Lock()
_cancel_flag = threading.Event()

_PCT_RE = re.compile(r"(\d{1,3})\s*%")
_SIZE_RE = re.compile(
    r"Downloading\s+(\S+)\s+\(([\d.]+)\s*([GMK]i?B)\)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BootstrapPlan:
    need_ultralytics: bool
    need_torch_cuda: bool
    uninstall_cpu_torch: bool
    reason: str

    @property
    def needed(self) -> bool:
        return self.need_ultralytics or self.need_torch_cuda or self.uninstall_cpu_torch


class BootstrapCancelled(RuntimeError):
    """用户取消安装。"""


def request_cancel() -> bool:
    """请求取消当前安装；返回是否有进程可杀。"""
    _cancel_flag.set()
    with _active_lock:
        proc = _active_proc
    if proc is None or proc.poll() is not None:
        return False
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    except OSError:
        return False
    return True


def clear_cancel() -> None:
    _cancel_flag.clear()


def plan_from_probe() -> BootstrapPlan:
    info = probe_gpu_env()
    by_id = {c.get("id"): c for c in (info.checks or [])}
    ultra_ok = bool((by_id.get("ultralytics") or {}).get("ok"))
    torch_ok = bool((by_id.get("torch") or {}).get("ok"))
    cuda_ok = bool((by_id.get("torch_cuda") or {}).get("ok"))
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


def _venv_python() -> str:
    return sys.executable


def _has_pip(python: str) -> bool:
    try:
        r = subprocess.run(
            [python, "-m", "pip", "--version"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _emit(
    on_progress: ProgressCb | None,
    message: str,
    percent: int,
    *,
    stalled: bool = False,
    hint: str = "",
) -> None:
    if not on_progress:
        return
    on_progress(
        {
            "message": message,
            "percent": int(percent),
            "busy": True,
            "stalled": bool(stalled),
            "hint": hint or "",
        }
    )


def _ensure_pip(python: str, on_progress: ProgressCb | None) -> None:
    if _has_pip(python):
        return
    _emit(on_progress, "正在为虚拟环境补齐 pip…", 3)
    subprocess.run(
        [python, "-m", "ensurepip", "--upgrade"],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if not _has_pip(python):
        raise RuntimeError("无法启用 pip，请手动在 .venv 中执行 python -m ensurepip")


def _pip_base(python: str) -> list[str]:
    """大包安装优先用 pip，避免本机 uv 锁/缓冲导致进度假死。"""
    return [python, "-m", "pip", "install", "--disable-pip-version-check"]


def _pip_uninstall(python: str) -> list[str]:
    return [python, "-m", "pip", "uninstall", "-y"]


def _parse_line_pct(text: str, pct_start: int, pct_end: int) -> int | None:
    m = _PCT_RE.search(text)
    if not m:
        return None
    raw = int(m.group(1))
    if raw < 0 or raw > 100:
        return None
    span = max(1, pct_end - pct_start)
    return pct_start + int(raw / 100.0 * (span - 1))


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
    if _cancel_flag.is_set():
        raise BootstrapCancelled("安装已取消")
    _emit(on_progress, f"{label}…", pct_start)

    merged = os.environ.copy()
    if env:
        merged.update(env)
    merged.setdefault("PYTHONUTF8", "1")
    merged.setdefault("PYTHONUNBUFFERED", "1")
    merged.setdefault("PIP_PROGRESS_BAR", "on")
    # 若仍走 uv，拉长锁等待
    merged.setdefault("UV_LOCK_TIMEOUT", "1200")
    merged.setdefault("UV_LINK_MODE", "copy")

    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=merged,
        bufsize=1,
        creationflags=creationflags,
    )
    with _active_lock:
        global _active_proc
        _active_proc = proc

    assert proc.stdout is not None
    last_pct = pct_start
    last_line_at = time.monotonic()
    started = last_line_at
    lines = 0
    last_text = label
    stop_hb = threading.Event()
    stall_hint = (
        "进度似乎卡住：可点「取消安装」后重试；或关闭应用，在项目目录手动执行：\n"
        f'  .venv\\Scripts\\python.exe -m pip install torch torchvision '
        f'--index-url {_TORCH_INDEX} --default-timeout 1000'
    )

    def _heartbeat() -> None:
        nonlocal last_pct
        while not stop_hb.wait(3.0):
            if _cancel_flag.is_set() or proc.poll() is not None:
                return
            now = time.monotonic()
            waited = int(now - started)
            silent = int(now - last_line_at)
            # 无新日志时慢速爬升，避免界面「假死」
            creep = min(pct_end - 2, last_pct + 1)
            last_pct = creep
            stalled = silent >= 45
            if stalled:
                msg = (
                    f"{last_text}（已 {waited}s，其中 {silent}s 无新进度）"
                )
                _emit(
                    on_progress,
                    msg,
                    last_pct,
                    stalled=True,
                    hint=stall_hint,
                )
            else:
                _emit(
                    on_progress,
                    f"{last_text}（下载/安装中，已等待 {waited}s，大包约 2GB+）",
                    last_pct,
                )

    hb = threading.Thread(target=_heartbeat, name="bootstrap-hb", daemon=True)
    hb.start()

    try:
        for line in proc.stdout:
            if _cancel_flag.is_set():
                raise BootstrapCancelled("安装已取消")
            text = (line or "").strip()
            if not text:
                continue
            lines += 1
            last_text = text if len(text) <= 140 else text[:137] + "…"
            parsed = _parse_line_pct(text, pct_start, pct_end)
            if parsed is not None:
                last_pct = max(last_pct, parsed)
            else:
                size_m = _SIZE_RE.search(text)
                if size_m:
                    last_text = (
                        f"正在下载 {size_m.group(1)}"
                        f"（{size_m.group(2)}{size_m.group(3)}）…"
                    )
                # 按行数缓步推进
                last_pct = pct_start + min(
                    pct_end - pct_start - 2,
                    int((lines / 80) * (pct_end - pct_start)),
                )
            last_line_at = time.monotonic()
            _emit(on_progress, last_text, last_pct, stalled=False)
        code = proc.wait(timeout=7200)
    finally:
        stop_hb.set()
        with _active_lock:
            if _active_proc is proc:
                _active_proc = None

    if _cancel_flag.is_set():
        raise BootstrapCancelled("安装已取消")
    if code != 0:
        raise RuntimeError(
            f"{label}失败（退出码 {code}）。"
            "请点「一键修复环境」重试；若反复失败，关闭应用后手动安装 CUDA torch，"
            "或结束占用 .venv 的其它 pip/uv 进程。"
        )
    _emit(on_progress, f"{label}完成", pct_end)


def run_bootstrap(
    *,
    on_progress: ProgressCb | None = None,
    repo_root: Path | None = None,
) -> dict:
    """
    按探测结果安装缺失组件。返回摘要 dict。
    注意：在已加载 torch 的进程内可能需重启应用后生效。
    """
    clear_cancel()
    root = (repo_root or REPO_ROOT).resolve()
    python = _venv_python()
    plan = plan_from_probe()
    if not plan.needed:
        _emit(on_progress, "训练环境已就绪，无需安装", 100)
        return {
            "ok": True,
            "message": "训练环境已就绪，无需安装",
            "plan": plan.reason,
            "need_restart": False,
        }

    _emit(on_progress, f"开始安装：{plan.reason}", 2)

    _ensure_pip(python, on_progress)
    install_base = _pip_base(python)

    if plan.uninstall_cpu_torch:
        _run(
            _pip_uninstall(python) + ["torch", "torchvision", "torchaudio"],
            cwd=root,
            on_progress=on_progress,
            label="卸载 CPU 版 PyTorch",
            pct_start=5,
            pct_end=12,
        )

    if plan.need_ultralytics:
        _run(
            install_base + ["-e", f"{root}[train]"],
            cwd=root,
            on_progress=on_progress,
            label="安装 ultralytics（.[train]）",
            pct_start=12,
            pct_end=35,
        )

    if plan.need_torch_cuda:
        # 显式指定较大超时；pip 比 uv 在本机进度更可见
        _run(
            install_base
            + [
                "torch",
                "torchvision",
                "--index-url",
                _TORCH_INDEX,
                "--default-timeout",
                "1000",
            ],
            cwd=root,
            on_progress=on_progress,
            label="安装 CUDA 版 PyTorch（约 2GB+，请保持网络畅通）",
            pct_start=35,
            pct_end=92,
        )

    _emit(on_progress, "正在复核环境…", 95)
    after = probe_gpu_env()
    ok = after.status in {"ok", "warn"}
    need_restart = True
    msg = (
        "安装完成，环境已可用。建议重启应用后再开训。"
        if ok
        else f"安装流程结束，但仍未就绪：{after.detail}"
    )
    _emit(on_progress, msg, 100)
    return {
        "ok": ok,
        "message": msg,
        "plan": plan.reason,
        "status": after.status,
        "need_restart": need_restart,
        "env": after.to_js_dict(),
    }
