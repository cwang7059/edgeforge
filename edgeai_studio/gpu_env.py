"""训练环境探测：软件依赖 + 显卡 / 驱动 / CUDA，供界面清单展示。"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass, field
from typing import Any


# 产品约定：NVIDIA 独显，算力 ≥ Turing（RTX 2080 起，含同代专业卡）
_MIN_CC_MAJOR = 7
_MIN_CC_MINOR = 5
# 随包 PyTorch CUDA 运行时对应的大致最低驱动（Windows）
_MIN_DRIVER = "550.54.15"
_CUDA_RUNTIME_LABEL = "CUDA 12.8（随 PyTorch 运行时）"
_PRODUCT_GPU_HINT = "NVIDIA 独显，建议 GeForce RTX 2080 及以上（算力 ≥ 7.5）"
_INSTALL_HINT = (
    '在项目目录执行：\n'
    '  uv pip install -e ".[train]"\n'
    '  uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128\n'
    '装完后点「环境检测」刷新；勿装 CPU 版 torch。'
)

@dataclass(frozen=True)
class GpuEnvInfo:
    """界面展示用的训练环境摘要。"""

    status: str  # ok | warn | unsupported
    title: str
    detail: str
    gpu_name: str
    driver_version: str
    cuda_available: bool
    torch_cuda: str
    compute_capability: str
    train_device: str  # 实际将使用的设备：GPU 名 或 CPU
    product_requirement: str
    min_driver: str
    cuda_runtime: str
    checks: list[dict[str, Any]] = field(default_factory=list)
    install_hint: str = ""
    ultralytics_ok: bool = False
    torch_ok: bool = False

    def to_js_dict(self) -> dict:
        return asdict(self)


# 短缓存：避免开训/推状态时重复 nvidia-smi + import torch
_PROBE_CACHE_TTL_SEC = 45.0
_probe_cache: GpuEnvInfo | None = None
_probe_cache_at = 0.0


def _driver_from_nvidia_smi() -> tuple[str, str]:
    """返回 (driver_version, gpu_name_hint)。"""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return "", ""
    try:
        out = subprocess.check_output(
            [
                smi,
                "--query-gpu=driver_version,name",
                "--format=csv,noheader",
            ],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return "", ""
    line = (out or "").strip().splitlines()
    if not line:
        return "", ""
    parts = [p.strip() for p in line[0].split(",")]
    driver = parts[0] if parts else ""
    name = parts[1] if len(parts) > 1 else ""
    return driver, name


def _parse_driver_tuple(ver: str) -> tuple[int, ...] | None:
    if not ver:
        return None
    parts = re.findall(r"\d+", ver)
    if not parts:
        return None
    return tuple(int(x) for x in parts[:4])


def _driver_ok(current: str, minimum: str) -> bool | None:
    """比较驱动版本；无法解析时返回 None。"""
    a, b = _parse_driver_tuple(current), _parse_driver_tuple(minimum)
    if a is None or b is None:
        return None
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a >= b


def _check(
    cid: str, label: str, ok: bool, detail: str, *, required: bool = True
) -> dict[str, Any]:
    return {
        "id": cid,
        "label": label,
        "ok": bool(ok),
        "detail": detail,
        "required": required,
    }


def clear_gpu_env_cache() -> None:
    """Drop cached probe result (after install / explicit refresh)."""
    global _probe_cache, _probe_cache_at
    _probe_cache = None
    _probe_cache_at = 0.0


def probe_gpu_env(*, force: bool = False) -> GpuEnvInfo:
    """探测本机训练环境；不抛异常，始终返回可展示摘要。

    默认短缓存，减少开训路径上的重复探测；``force=True`` 强制刷新。
    """
    global _probe_cache, _probe_cache_at
    now = time.monotonic()
    if (
        not force
        and _probe_cache is not None
        and (now - _probe_cache_at) < _PROBE_CACHE_TTL_SEC
    ):
        return _probe_cache
    info = _probe_gpu_env_uncached()
    _probe_cache = info
    _probe_cache_at = now
    return info


def _probe_gpu_env_uncached() -> GpuEnvInfo:
    """探测本机训练环境（无缓存）。"""
    driver, smi_gpu = _driver_from_nvidia_smi()
    gpu_name = smi_gpu
    cc = ""
    cuda_available = False
    torch_cuda = "未安装"
    train_device = "CPU"
    checks: list[dict[str, Any]] = []

    ultra_spec = importlib.util.find_spec("ultralytics")
    ultralytics_ok = ultra_spec is not None
    ultra_ver = ""
    if ultralytics_ok:
        try:
            from importlib.metadata import version

            ultra_ver = version("ultralytics")
        except Exception:  # noqa: BLE001
            ultra_ver = "已安装"
    checks.append(
        _check(
            "ultralytics",
            "ultralytics",
            ultralytics_ok,
            ultra_ver or "未安装（需 pip install -e \".[train]\"）",
        )
    )

    torch_mod = None
    try:
        import torch as torch_mod
    except ImportError:
        torch_mod = None

    torch_ok = torch_mod is not None
    torch_is_cuda_build = False
    if torch_mod is None:
        checks.append(
            _check("torch", "PyTorch", False, "未安装")
        )
        checks.append(
            _check(
                "torch_cuda",
                "CUDA 版 PyTorch",
                False,
                "未安装（勿装 CPU 版）",
            )
        )
    else:
        ver = getattr(torch_mod, "__version__", "?")
        cuda_tag = getattr(getattr(torch_mod, "version", None), "cuda", None)
        cpu_build = "+cpu" in (ver or "").lower() or not cuda_tag
        torch_is_cuda_build = not cpu_build
        torch_cuda = (
            f"{ver}（CPU 构建，无法 GPU 训练）"
            if cpu_build
            else f"{ver} · CUDA {cuda_tag}"
        )
        checks.append(
            _check("torch", "PyTorch", True, ver)
        )
        checks.append(
            _check(
                "torch_cuda",
                "CUDA 版 PyTorch",
                torch_is_cuda_build,
                "是" if torch_is_cuda_build else f"当前为 CPU 构建：{ver}",
            )
        )

    drv_ok = bool(driver) and (_driver_ok(driver, _MIN_DRIVER) is not False)
    checks.append(
        _check(
            "nvidia_driver",
            "NVIDIA 驱动",
            bool(driver),
            f"{driver}" + ("" if drv_ok or not driver else f"（建议 ≥ {_MIN_DRIVER}）")
            if driver
            else "未检测到 nvidia-smi",
        )
    )

    if torch_mod is None:
        checks.append(
            _check(
                "gpu_cuda",
                "GPU / CUDA 可用",
                False,
                (f"硬件可见：{smi_gpu}" if smi_gpu else "需先安装 CUDA 版 PyTorch"),
            )
        )
        return GpuEnvInfo(
            status="unsupported",
            title="训练环境未就绪",
            detail=(
                "缺少 PyTorch。"
                + (f" 本机已检测到 {smi_gpu}，装好 CUDA 版 torch 后即可开训。" if smi_gpu else "")
                + " 请按下方命令安装后点「环境检测」。"
            ),
            gpu_name=gpu_name or "未检测到",
            driver_version=driver or "未知",
            cuda_available=False,
            torch_cuda=torch_cuda,
            compute_capability=cc or "—",
            train_device="不可用（无法 GPU 训练）",
            product_requirement=_PRODUCT_GPU_HINT,
            min_driver=_MIN_DRIVER,
            cuda_runtime=_CUDA_RUNTIME_LABEL,
            checks=checks,
            install_hint=_INSTALL_HINT,
            ultralytics_ok=ultralytics_ok,
            torch_ok=False,
        )

    if not torch_is_cuda_build:
        checks.append(
            _check(
                "gpu_cuda",
                "GPU / CUDA 可用",
                False,
                f"驱动侧可见 {smi_gpu or 'GPU'}，但当前 torch 无 CUDA",
            )
        )
        return GpuEnvInfo(
            status="unsupported",
            title="训练环境未就绪",
            detail=(
                f"已安装 PyTorch，但是 CPU 构建（{torch_mod.__version__}），"
                "无法使用 GPU。请卸载后安装 CUDA 版，再点「环境检测」。"
            ),
            gpu_name=gpu_name or "未检测到",
            driver_version=driver or "未知",
            cuda_available=False,
            torch_cuda=torch_cuda,
            compute_capability=cc or "—",
            train_device="不可用（无法 GPU 训练）",
            product_requirement=_PRODUCT_GPU_HINT,
            min_driver=_MIN_DRIVER,
            cuda_runtime=_CUDA_RUNTIME_LABEL,
            checks=checks,
            install_hint=_INSTALL_HINT,
            ultralytics_ok=ultralytics_ok,
            torch_ok=True,
        )

    if not ultralytics_ok:
        checks.append(
            _check(
                "gpu_cuda",
                "GPU / CUDA 可用",
                False,
                "待确认（先装 ultralytics）",
            )
        )
        return GpuEnvInfo(
            status="unsupported",
            title="训练环境未就绪",
            detail='已安装 CUDA 版 PyTorch，但缺少 ultralytics。请执行：uv pip install -e ".[train]"',
            gpu_name=gpu_name or "未检测到",
            driver_version=driver or "未知",
            cuda_available=False,
            torch_cuda=torch_cuda,
            compute_capability=cc or "—",
            train_device="不可用（缺少训练组件）",
            product_requirement=_PRODUCT_GPU_HINT,
            min_driver=_MIN_DRIVER,
            cuda_runtime=_CUDA_RUNTIME_LABEL,
            checks=checks,
            install_hint='uv pip install -e ".[train]"',
            ultralytics_ok=False,
            torch_ok=True,
        )

    torch_cuda = getattr(torch_mod, "version", None) and (
        torch_mod.version.cuda or "无 CUDA"
    ) or "未知"
    torch_cuda = f"{torch_mod.__version__} · CUDA {torch_cuda}"

    if torch_mod.cuda.is_available():
        cuda_available = True
        idx = 0
        gpu_name = torch_mod.cuda.get_device_name(idx)
        major, minor = torch_mod.cuda.get_device_capability(idx)
        cc = f"{major}.{minor}"
        train_device = gpu_name
        cc_ok = (major, minor) >= (_MIN_CC_MAJOR, _MIN_CC_MINOR)
        drv_cmp = _driver_ok(driver, _MIN_DRIVER)
        checks.append(
            _check(
                "gpu_cuda",
                "GPU / CUDA 可用",
                True,
                f"{gpu_name} · 算力 {cc}",
            )
        )

        if not cc_ok:
            return GpuEnvInfo(
                status="warn",
                title="显卡低于官方支持范围",
                detail=(
                    f"检测到 {gpu_name}（算力 {cc}）。"
                    f"产品要求算力 ≥ {_MIN_CC_MAJOR}.{_MIN_CC_MINOR}（约 RTX 2080 起）。"
                    "仍可尝试 GPU 训练，但不在官方支持与验收范围内。"
                ),
                gpu_name=gpu_name,
                driver_version=driver or "未知",
                cuda_available=True,
                torch_cuda=str(torch_cuda),
                compute_capability=cc,
                train_device=train_device,
                product_requirement=_PRODUCT_GPU_HINT,
                min_driver=_MIN_DRIVER,
                cuda_runtime=_CUDA_RUNTIME_LABEL,
                checks=checks,
                install_hint="",
                ultralytics_ok=True,
                torch_ok=True,
            )

        if drv_cmp is False:
            return GpuEnvInfo(
                status="warn",
                title="显卡驱动可能过旧",
                detail=(
                    f"当前驱动 {driver or '未知'}，建议 ≥ {_MIN_DRIVER}（{_CUDA_RUNTIME_LABEL}）。"
                    f"训练将优先使用：{gpu_name}。请到 NVIDIA 官网安装较新 Game Ready / Studio 驱动。"
                ),
                gpu_name=gpu_name,
                driver_version=driver or "未知",
                cuda_available=True,
                torch_cuda=str(torch_cuda),
                compute_capability=cc,
                train_device=train_device,
                product_requirement=_PRODUCT_GPU_HINT,
                min_driver=_MIN_DRIVER,
                cuda_runtime=_CUDA_RUNTIME_LABEL,
                checks=checks,
                install_hint="",
                ultralytics_ok=True,
                torch_ok=True,
            )

        return GpuEnvInfo(
            status="ok",
            title="训练环境就绪",
            detail=f"将使用 {gpu_name} 进行 GPU 训练",
            gpu_name=gpu_name,
            driver_version=driver or "未知",
            cuda_available=True,
            torch_cuda=str(torch_cuda),
            compute_capability=cc,
            train_device=train_device,
            product_requirement=_PRODUCT_GPU_HINT,
            min_driver=_MIN_DRIVER,
            cuda_runtime=_CUDA_RUNTIME_LABEL,
            checks=checks,
            install_hint="",
            ultralytics_ok=True,
            torch_ok=True,
        )

    # 有 CUDA 构建但 torch 看不到设备
    checks.append(
        _check(
            "gpu_cuda",
            "GPU / CUDA 可用",
            False,
            (
                f"驱动 {driver}，但 torch.cuda 不可用"
                if driver
                else "未检测到可用 CUDA 设备"
            ),
        )
    )
    if driver:
        detail = (
            f"已检测到 NVIDIA 驱动 {driver}，但当前无法使用 CUDA"
            f"（{torch_cuda}）。本产品不支持 CPU 训练，已禁止开训。"
            "请确认 CUDA 版 torch 与驱动匹配，然后点「环境检测」。"
        )
    else:
        detail = (
            "未检测到可用的 NVIDIA CUDA 设备。本产品只支持 GPU 训练，已禁止开训。"
            f"产品要求：{_PRODUCT_GPU_HINT}；驱动建议 ≥ {_MIN_DRIVER}。"
        )

    return GpuEnvInfo(
        status="unsupported",
        title="无法 GPU 训练（已禁止开训）",
        detail=detail,
        gpu_name=gpu_name or "未检测到 NVIDIA GPU",
        driver_version=driver or "未知",
        cuda_available=False,
        torch_cuda=str(torch_cuda),
        compute_capability=cc or "—",
        train_device="不可用（无法 GPU 训练）",
        product_requirement=_PRODUCT_GPU_HINT,
        min_driver=_MIN_DRIVER,
        cuda_runtime=_CUDA_RUNTIME_LABEL,
        checks=checks,
        install_hint=_INSTALL_HINT,
        ultralytics_ok=ultralytics_ok,
        torch_ok=torch_ok,
    )


def _self_check() -> None:
    assert _driver_ok("610.91", "550.54.15") is True
    assert _driver_ok("472.12", "550.54.15") is False
    info = probe_gpu_env()
    assert info.status in {"ok", "warn", "unsupported"}
    assert info.train_device
    assert isinstance(info.checks, list) and info.checks


if __name__ == "__main__":
    _self_check()
    info = probe_gpu_env()
    print(info.status, info.title)
    print(info.detail)
    for c in info.checks:
        mark = "OK" if c["ok"] else "NO"
        print(f"  [{mark}] {c['label']}: {c['detail']}")
    print("train_device=", info.train_device)
