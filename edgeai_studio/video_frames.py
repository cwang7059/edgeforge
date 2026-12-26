"""从视频文件抽取帧图，供标注队列导入。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from edgeai_studio.paths import REPO_ROOT, VIDEO_FRAMES_DIR

ProgressCb = Callable[[dict], None]

_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".m4v", ".webm", ".mpeg", ".mpg"}


@dataclass(frozen=True)
class VideoInfo:
    path: str
    fps: float
    frame_count: int
    width: int
    height: int


def is_video_file(path: str | Path) -> bool:
    return Path(path).suffix.lower() in _VIDEO_EXTS


def default_export_dir(repo_root: Path | None, video_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = re.sub(r"[^\w\-.]+", "_", video_path.stem)[:48] or "video"
    root = (repo_root or REPO_ROOT).resolve()
    base = (
        VIDEO_FRAMES_DIR
        if root == REPO_ROOT.resolve()
        else (root / "userdata" / "video_frames")
    )
    return (base / f"{stem}_{stamp}").resolve()


def probe_video(video_path: str | Path) -> VideoInfo:
    import cv2

    path = Path(video_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"视频不存在：{path}")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频：{path.name}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if fps <= 0:
            fps = 30.0
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        cap.release()
    return VideoInfo(
        path=str(path),
        fps=fps,
        frame_count=count,
        width=w,
        height=h,
    )


def suggest_interval(fps: float, *, prefer_fps: float = 2.0) -> int:
    """建议每隔 N 帧取一张（默认约 prefer_fps 张/秒）。"""
    fps = fps if fps and fps > 0 else 30.0
    n = int(round(fps / max(0.1, prefer_fps)))
    return max(1, n)


def extract_frames(
    video_path: str | Path,
    out_dir: str | Path,
    *,
    every_n_frames: int = 1,
    prefix: str | None = None,
    max_frames: int = 0,
    on_progress: ProgressCb | None = None,
) -> list[str]:
    """
    按帧间隔抽取 JPEG。

    every_n_frames: 每隔 N 帧保存 1 张（1=全量）。
    max_frames: >0 时最多保存这么多张。
    返回已保存的绝对路径列表。
    """
    import cv2

    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"视频不存在：{src}")
    interval = max(1, int(every_n_frames))
    out = Path(out_dir).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    stem = prefix or re.sub(r"[^\w\-.]+", "_", src.stem)[:40] or "frame"

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频：{src.name}")

    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    saved: list[str] = []
    idx = 0
    saved_i = 0
    try:
        if on_progress:
            on_progress(
                {
                    "status": "progress",
                    "phase": "video",
                    "current": 0,
                    "total": max(1, total),
                    "name": src.name,
                    "message": f"正在抽帧：{src.name}",
                }
            )
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % interval == 0:
                name = f"{stem}_{saved_i:06d}.jpg"
                dest = out / name
                # 质量约 92
                if not cv2.imwrite(
                    str(dest), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92]
                ):
                    raise OSError(f"写帧失败：{dest}")
                saved.append(str(dest.resolve()))
                saved_i += 1
                if max_frames > 0 and saved_i >= max_frames:
                    break
            idx += 1
            if on_progress and (idx == 1 or idx % 15 == 0 or (total and idx >= total)):
                on_progress(
                    {
                        "status": "progress",
                        "phase": "video",
                        "current": min(idx, total) if total else idx,
                        "total": max(1, total or idx),
                        "name": src.name,
                        "labeled": saved_i,
                        "message": f"已抽取 {saved_i} 帧 · 读到第 {idx} 帧",
                    }
                )
    finally:
        cap.release()

    if not saved:
        raise ValueError(
            f"未抽到任何帧：{src.name}（请检查视频是否损坏，或减小抽帧间隔）"
        )
    if on_progress:
        on_progress(
            {
                "status": "progress",
                "phase": "video",
                "current": total or idx,
                "total": max(1, total or idx),
                "name": src.name,
                "labeled": len(saved),
                "message": f"抽帧完成：{len(saved)} 张 → {out}",
            }
        )
    return saved
