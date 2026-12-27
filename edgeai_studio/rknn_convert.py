"""PT/ONNX → RKNN 转换（依赖可选的 rknn-toolkit2）。

未安装工具链时给出中文指引，不假装转换成功。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

ProgressCb = Callable[[str, int], None]


def probe_rknn_toolkit() -> dict[str, Any]:
    """Detect whether rknn-toolkit2 is importable."""
    try:
        from rknn.api import RKNN  # noqa: F401

        return {
            "ok": True,
            "available": True,
            "message": "已检测到 rknn-toolkit2",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": True,
            "available": False,
            "message": (
                "未安装 rknn-toolkit2。"
                "请在 Linux x86_64 环境按瑞芯微文档安装后重试；"
                f"当前导入失败：{exc}"
            ),
        }


def _emit(cb: ProgressCb | None, message: str, percent: int) -> None:
    if cb:
        cb(message, max(0, min(100, int(percent))))


def ensure_onnx(
    *,
    onnx_path: str = "",
    pt_path: str = "",
    imgsz: int = 640,
    on_progress: ProgressCb | None = None,
) -> Path:
    """Return an existing ONNX path; export from PT via Ultralytics if needed."""
    onnx = Path(str(onnx_path or "").strip()).expanduser() if onnx_path else None
    if onnx is not None and onnx.is_file():
        return onnx.resolve()

    pt = Path(str(pt_path or "").strip()).expanduser() if pt_path else None
    if pt is None or not pt.is_file():
        raise FileNotFoundError("缺少可用的 ONNX 或 best.pt，请先完成训练并导出 ONNX")

    _emit(on_progress, f"正在从 {pt.name} 导出 ONNX…", 15)
    try:
        from ultralytics import YOLO
    except ImportError as exc:
        raise RuntimeError(
            "导出 ONNX 需要 ultralytics。请安装：pip install -e \".[train]\""
        ) from exc

    model = YOLO(str(pt))
    out = model.export(format="onnx", imgsz=int(imgsz or 640), simplify=True)
    cand = Path(str(out))
    if not cand.is_file():
        # Ultralytics 通常写到与 pt 同目录
        sibling = pt.with_suffix(".onnx")
        if sibling.is_file():
            cand = sibling
    if not cand.is_file():
        raise RuntimeError(f"ONNX 导出失败：未找到输出文件（源 {pt}）")
    _emit(on_progress, f"ONNX 已就绪：{cand.name}", 40)
    return cand.resolve()


def convert_to_rknn(
    *,
    onnx_path: str = "",
    pt_path: str = "",
    target_platform: str = "rk3588",
    imgsz: int = 640,
    do_quantization: bool = False,
    on_progress: ProgressCb | None = None,
) -> dict[str, Any]:
    """Convert ONNX (or PT→ONNX) to ``.rknn`` beside the ONNX file."""
    probe = probe_rknn_toolkit()
    platform = str(target_platform or "rk3588").strip() or "rk3588"

    try:
        onnx = ensure_onnx(
            onnx_path=onnx_path,
            pt_path=pt_path,
            imgsz=imgsz,
            on_progress=on_progress,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc), "available": probe.get("available")}

    out_rknn = onnx.with_suffix(".rknn")
    if not probe.get("available"):
        # 仍返回 onnx，便于先下发 / 换机转换
        return {
            "ok": False,
            "available": False,
            "onnx": str(onnx),
            "rknn": "",
            "target_platform": platform,
            "message": (
                f"ONNX 已就绪（{onnx.name}），但本机未安装 rknn-toolkit2，无法生成 .rknn。"
                "建议：在装有 toolkit2 的 Linux 主机执行转换，或安装后重试。"
                "安装参考瑞芯微 rknn-toolkit2 官方文档（pip 包名因版本而异）。"
            ),
        }

    _emit(on_progress, f"正在加载 ONNX 并配置 {platform}…", 55)
    try:
        from rknn.api import RKNN

        rknn = RKNN(verbose=False)
        # YOLO 常见预处理：0–255 → /255
        rknn.config(
            mean_values=[[0, 0, 0]],
            std_values=[[255, 255, 255]],
            target_platform=platform,
        )
        ret = rknn.load_onnx(model=str(onnx))
        if ret != 0:
            rknn.release()
            return {
                "ok": False,
                "available": True,
                "onnx": str(onnx),
                "message": f"RKNN load_onnx 失败（code={ret}）",
            }
        _emit(on_progress, "正在构建 RKNN 模型…", 75)
        ret = rknn.build(do_quantization=bool(do_quantization))
        if ret != 0:
            rknn.release()
            return {
                "ok": False,
                "available": True,
                "onnx": str(onnx),
                "message": f"RKNN build 失败（code={ret}）",
            }
        _emit(on_progress, f"正在导出 {out_rknn.name}…", 90)
        if out_rknn.is_file():
            out_rknn.unlink()
        ret = rknn.export_rknn(str(out_rknn))
        rknn.release()
        if ret != 0 or not out_rknn.is_file():
            return {
                "ok": False,
                "available": True,
                "onnx": str(onnx),
                "message": f"RKNN export 失败（code={ret}）",
            }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "available": True,
            "onnx": str(onnx),
            "message": f"RKNN 转换异常：{exc}",
        }

    _emit(on_progress, "RKNN 转换完成", 100)
    return {
        "ok": True,
        "available": True,
        "onnx": str(onnx),
        "rknn": str(out_rknn.resolve()),
        "target_platform": platform,
        "message": f"已生成 RKNN：{out_rknn.name}（{platform}）",
    }


def copy_rknn_sidecar_readme(dest_dir: str | Path) -> Path | None:
    """Write a short conversion note next to artifacts (best-effort)."""
    root = Path(dest_dir)
    if not root.is_dir():
        return None
    note = root / "RKNN_README.txt"
    text = (
        "RKNN 转换说明\n"
        "==============\n"
        "1. 训练完成后优先使用同目录 best.onnx。\n"
        "2. 本机需安装瑞芯微 rknn-toolkit2（常见于 Linux x86_64）。\n"
        "3. 在 Studio 部署页点击「转换为 RKNN」。\n"
        "4. 生成的 .rknn 可与 pt/onnx 一并 SSH 下发。\n"
    )
    try:
        note.write_text(text, encoding="utf-8")
        return note
    except OSError:
        return None
