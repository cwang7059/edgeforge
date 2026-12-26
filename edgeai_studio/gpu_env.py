"""训练环境探测：显卡 / 驱动 / CUDA，供界面展示是否支持 GPU 训练。"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import asdict, dataclass


# 产品约定：NVIDIA 独显，算力 ≥ Turing（RTX 2080 起，含同代专业卡）
_MIN_CC_MAJOR = 7
_MIN_CC_MINOR = 5
# 随包 PyTorch CUDA 12.4 运行时对应的大致最低驱动（Windows）
_MIN_DRIVER = "550.54.15"
_CUDA_RUNTIME_LABEL = "CUDA 12.4（随 PyTorch 运行时）"
_PRODUCT_GPU_HINT = "NVIDIA 独显，建议 GeForce RTX 2080 及以上（算力 ≥ 7.5）"


@dataclass(frozen=True)
class GpuEnvInfo:
    """界面展示用的训练硬件摘要。"""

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

    def to_js_dict(self) -> dict:
        return asdict(self)


def _driver_from_nvidia_smi() -> str:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return ""
    try:
        out = subprocess.check_output(
            [smi, "--query-gpu=driver_version", "--format=csv,noheader"],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    line = (out or "").strip().splitlines()
    return line[0].strip() if line else ""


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
    # 逐段比较
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a >= b


def probe_gpu_env() -> GpuEnvInfo:
    """探测本机训练环境；不抛异常，始终返回可展示摘要。"""
    driver = _driver_from_nvidia_smi()
    gpu_name = ""
    cc = ""
    cuda_available = False
    torch_cuda = "未安装"
    train_device = "CPU"

    try:
        import torch
    except ImportError:
        return GpuEnvInfo(
            status="unsupported",
            title="训练环境未就绪",
            detail="未安装 PyTorch / CUDA 训练组件。请使用完整安装包，或执行：pip install -e \".[train]\" 并安装 CUDA 版 torch。",
            gpu_name=gpu_name or "未检测到",
            driver_version=driver or "未知",
            cuda_available=False,
            torch_cuda=torch_cuda,
            compute_capability=cc or "—",
            train_device="不可用（无法 GPU 训练）",
            product_requirement=_PRODUCT_GPU_HINT,
            min_driver=_MIN_DRIVER,
            cuda_runtime=_CUDA_RUNTIME_LABEL,
        )

    torch_cuda = getattr(torch, "version", None) and (
        torch.version.cuda or "无 CUDA"
    ) or "未知"
    if "+cpu" in (torch.__version__ or "").lower() or not torch.version.cuda:
        torch_cuda = f"{torch.__version__}（非 CUDA 构建，无法用于本产品训练）"

    if torch.cuda.is_available():
        cuda_available = True
        idx = 0
        gpu_name = torch.cuda.get_device_name(idx)
        major, minor = torch.cuda.get_device_capability(idx)
        cc = f"{major}.{minor}"
        train_device = gpu_name
        cc_ok = (major, minor) >= (_MIN_CC_MAJOR, _MIN_CC_MINOR)
        drv_ok = _driver_ok(driver, _MIN_DRIVER)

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
            )

        if drv_ok is False:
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
            )

        return GpuEnvInfo(
            status="ok",
            title="GPU 训练可用",
            detail=(
                f"将使用：{gpu_name}"
                + (f" · 驱动 {driver}" if driver else "")
                + f" · 算力 {cc} · { _CUDA_RUNTIME_LABEL }"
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
        )

    # 有 NVIDIA 驱动线索但 torch 看不到 CUDA
    if driver:
        detail = (
            f"已检测到 NVIDIA 驱动 {driver}，但当前无法使用 CUDA"
            f"（{torch_cuda}）。本产品不支持 CPU 训练，已禁止开训。"
            "请确认已用完整安装包（含 CUDA 训练运行时），并安装较新的官方显卡驱动。"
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
    )


def _self_check() -> None:
    assert _driver_ok("610.91", "550.54.15") is True
    assert _driver_ok("472.12", "550.54.15") is False
    info = probe_gpu_env()
    assert info.status in {"ok", "warn", "unsupported"}
    assert info.train_device


if __name__ == "__main__":
    _self_check()
    info = probe_gpu_env()
    print(info.status, info.title)
    print(info.detail)
    print("train_device=", info.train_device)
