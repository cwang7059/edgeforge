"""Local management: train runs, disk usage, cleanup, backup."""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from edgeai_studio.paths import (
    DATASETS_DIR,
    DEVICES_PATH,
    HISTORY_DB_PATH,
    PRETRAINED_DIR,
    STUDIO_PREFS_PATH,
    TRAIN_RUNS_DIR,
    USERDATA_DIR,
    VIDEO_FRAMES_DIR,
)
from edgeai_studio.session_archives import ARCHIVES_DIR

BACKUPS_DIR = USERDATA_DIR / "backups"


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    try:
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _fmt_bytes(n: int) -> str:
    n = max(0, int(n or 0))
    for unit, div in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= div:
            return f"{n / div:.1f} {unit}"
    return f"{n} B"


def _mtime_iso(path: Path) -> str:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()
    except OSError:
        return ""


def list_train_runs(*, limit: int = 100) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 100), 300))
    root = TRAIN_RUNS_DIR
    if not root.is_dir():
        return []
    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        children = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []
    for child in children:
        try:
            mtime = child.stat().st_mtime
        except OSError:
            mtime = 0.0
        size = _dir_size(child)
        weights = child / "weights"
        has_best = (weights / "best.pt").is_file() or (weights / "best.onnx").is_file()
        rows.append(
            (
                mtime,
                {
                    "name": child.name,
                    "root": str(child.resolve()),
                    "size_bytes": size,
                    "size_label": _fmt_bytes(size),
                    "has_weights": has_best,
                    "modified_at": _mtime_iso(child),
                },
            )
        )
    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def delete_train_run(path: str | Path) -> dict[str, Any]:
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少路径"}
    target = Path(raw).expanduser().resolve()
    base = TRAIN_RUNS_DIR.resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return {"ok": False, "message": "只能删除 userdata/train_runs/ 下的目录"}
    if target == base or not target.is_dir():
        return {"ok": False, "message": "无效训练目录"}
    try:
        shutil.rmtree(target)
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除训练产物 {target.name}", "root": str(target)}


def storage_stats() -> dict[str, Any]:
    parts = {
        "datasets": DATASETS_DIR,
        "train_runs": TRAIN_RUNS_DIR,
        "pretrained": PRETRAINED_DIR,
        "video_frames": VIDEO_FRAMES_DIR,
        "archives": ARCHIVES_DIR,
        "history_db": HISTORY_DB_PATH,
        "backups": BACKUPS_DIR,
    }
    items = []
    total = 0
    for key, p in parts.items():
        sz = _dir_size(p)
        total += sz
        items.append(
            {
                "key": key,
                "label": {
                    "datasets": "导出数据集",
                    "train_runs": "训练产物",
                    "pretrained": "预训练权重缓存",
                    "video_frames": "视频抽帧",
                    "archives": "会话归档",
                    "history_db": "复盘数据库",
                    "backups": "本地备份",
                }.get(key, key),
                "path": str(p.resolve()) if p.exists() else str(p),
                "size_bytes": sz,
                "size_label": _fmt_bytes(sz),
                "exists": p.exists(),
            }
        )
    return {
        "ok": True,
        "total_bytes": total,
        "total_label": _fmt_bytes(total),
        "items": items,
    }


def cleanup_storage(target: str, *, keep_latest: int = 5) -> dict[str, Any]:
    """Delete older folders under datasets or train_runs, keep newest N."""
    key = str(target or "").strip()
    keep = max(0, min(int(keep_latest), 200))
    if key == "datasets":
        root = DATASETS_DIR
        label = "导出数据集"
    elif key == "train_runs":
        root = TRAIN_RUNS_DIR
        label = "训练产物"
    elif key == "video_frames":
        root = VIDEO_FRAMES_DIR
        label = "视频抽帧"
        # video frames may be flat files + dirs
    else:
        return {"ok": False, "message": "不支持的清理目标"}

    if not root.is_dir():
        return {"ok": True, "message": f"{label}目录不存在", "deleted": 0}

    try:
        children = [p for p in root.iterdir() if p.is_dir()]
        loose_files = [p for p in root.iterdir() if p.is_file()] if key == "video_frames" else []
    except OSError as exc:
        return {"ok": False, "message": str(exc)}

    children.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    to_delete = children[keep:] if keep else children
    deleted = 0
    freed = 0
    errors = []
    for p in to_delete:
        sz = _dir_size(p)
        try:
            shutil.rmtree(p)
            deleted += 1
            freed += sz
        except OSError as exc:
            errors.append(f"{p.name}: {exc}")
    if key == "video_frames" and keep == 0:
        for p in loose_files:
            sz = _dir_size(p)
            try:
                p.unlink()
                deleted += 1
                freed += sz
            except OSError as exc:
                errors.append(f"{p.name}: {exc}")
    msg = f"已清理 {label}：删除 {deleted} 个，释放 {_fmt_bytes(freed)}（保留最新 {keep}）"
    if errors:
        msg += f"；失败 {len(errors)}"
    return {
        "ok": True,
        "message": msg,
        "deleted": deleted,
        "freed_bytes": freed,
        "freed_label": _fmt_bytes(freed),
        "errors": errors[:5],
    }


def create_backup(*, include_heavy: bool = False) -> dict[str, Any]:
    """Zip critical userdata. Heavy=include datasets + train_runs (can be large)."""
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = BACKUPS_DIR / f"studio_backup_{stamp}.zip"
    manifest = {
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "include_heavy": bool(include_heavy),
        "files": [],
    }

    def _add(zf: zipfile.ZipFile, path: Path, arc: str) -> None:
        if not path.exists():
            return
        if path.is_file():
            zf.write(path, arcname=arc)
            manifest["files"].append(arc)
            return
        for p in path.rglob("*"):
            if p.is_file():
                rel = p.relative_to(path).as_posix()
                name = f"{arc}/{rel}"
                zf.write(p, arcname=name)
                manifest["files"].append(name)

    try:
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            _add(zf, HISTORY_DB_PATH, "studio_history.sqlite3")
            _add(zf, STUDIO_PREFS_PATH, "studio_prefs.json")
            _add(zf, DEVICES_PATH, "devices.json")
            secret = USERDATA_DIR / ".device_secret"
            _add(zf, secret, ".device_secret")
            if ARCHIVES_DIR.is_dir():
                _add(zf, ARCHIVES_DIR, "annotate_archives")
            if include_heavy:
                if DATASETS_DIR.is_dir():
                    _add(zf, DATASETS_DIR, "datasets")
                if TRAIN_RUNS_DIR.is_dir():
                    _add(zf, TRAIN_RUNS_DIR, "train_runs")
            zf.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            )
    except Exception as exc:  # noqa: BLE001
        try:
            if out.is_file():
                out.unlink()
        except OSError:
            pass
        return {"ok": False, "message": f"备份失败：{exc}"}

    size = _dir_size(out)
    return {
        "ok": True,
        "message": f"备份完成：{out.name}（{_fmt_bytes(size)}）"
        + (" · 含数据集/训练产物" if include_heavy else " · 轻量包"),
        "path": str(out.resolve()),
        "root": str(BACKUPS_DIR.resolve()),
        "size_bytes": size,
        "size_label": _fmt_bytes(size),
        "file_count": len(manifest["files"]),
    }


def list_backups(*, limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 50), 200))
    if not BACKUPS_DIR.is_dir():
        return []
    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        files = [p for p in BACKUPS_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".zip"]
    except OSError:
        return []
    for p in files:
        try:
            mtime = p.stat().st_mtime
            size = p.stat().st_size
        except OSError:
            continue
        rows.append(
            (
                mtime,
                {
                    "name": p.name,
                    "path": str(p.resolve()),
                    "size_bytes": size,
                    "size_label": _fmt_bytes(size),
                    "modified_at": _mtime_iso(p),
                },
            )
        )
    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def verify_backup(path: str | Path) -> dict[str, Any]:
    """Open zip and check manifest / critical members exist."""
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少备份路径"}
    target = Path(raw).expanduser().resolve()
    try:
        target.relative_to(BACKUPS_DIR.resolve())
    except ValueError:
        return {"ok": False, "message": "只能校验 userdata/backups/ 下的 zip"}
    if not target.is_file():
        return {"ok": False, "message": "备份文件不存在"}
    try:
        with zipfile.ZipFile(target, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                return {"ok": False, "message": f"压缩包损坏：{bad}"}
            names = set(zf.namelist())
            has_manifest = "manifest.json" in names
            has_history = "studio_history.sqlite3" in names
            has_prefs = "studio_prefs.json" in names
            manifest = {}
            if has_manifest:
                try:
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                except Exception:  # noqa: BLE001
                    manifest = {}
            return {
                "ok": True,
                "message": "校验通过"
                + (" · 含复盘库" if has_history else " · 缺复盘库")
                + (" · 含偏好" if has_prefs else ""),
                "path": str(target),
                "members": len(names),
                "has_manifest": has_manifest,
                "has_history": has_history,
                "has_prefs": has_prefs,
                "manifest": manifest if isinstance(manifest, dict) else {},
            }
    except zipfile.BadZipFile:
        return {"ok": False, "message": "不是有效的 zip 备份"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"校验失败：{exc}"}


def list_pretrained(*, limit: int = 100) -> list[dict[str, Any]]:
    """List cached weight files under userdata/pretrained."""
    limit = max(1, min(int(limit or 100), 200))
    if not PRETRAINED_DIR.is_dir():
        return []
    rows: list[tuple[float, dict[str, Any]]] = []
    try:
        files = [
            p
            for p in PRETRAINED_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in {".pt", ".pth", ".onnx", ".engine"}
        ]
    except OSError:
        return []
    for p in files:
        try:
            st = p.stat()
            mtime = st.st_mtime
            size = st.st_size
        except OSError:
            continue
        rows.append(
            (
                mtime,
                {
                    "name": p.name,
                    "path": str(p.resolve()),
                    "size_bytes": size,
                    "size_label": _fmt_bytes(size),
                    "modified_at": _mtime_iso(p),
                },
            )
        )
    rows.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in rows[:limit]]


def delete_pretrained(path: str | Path) -> dict[str, Any]:
    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "message": "缺少权重路径"}
    target = Path(raw).expanduser().resolve()
    try:
        target.relative_to(PRETRAINED_DIR.resolve())
    except ValueError:
        return {"ok": False, "message": "只能删除 userdata/pretrained/ 下的文件"}
    if not target.is_file():
        return {"ok": False, "message": "文件不存在"}
    try:
        target.unlink()
        part = target.with_suffix(target.suffix + ".part")
        if part.is_file():
            part.unlink(missing_ok=True)
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "message": f"已删除权重 {target.name}", "path": str(target)}
