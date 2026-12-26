"""Task/batch registry: name samples, exports, trains under one project unit."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from edgeai_studio.paths import USERDATA_DIR

TASKS_PATH = USERDATA_DIR / "studio_tasks.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _load() -> dict[str, Any]:
    if not TASKS_PATH.is_file():
        return {"version": 1, "current_id": "", "tasks": []}
    try:
        raw = json.loads(TASKS_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"version": 1, "current_id": "", "tasks": []}
        tasks = raw.get("tasks") if isinstance(raw.get("tasks"), list) else []
        return {
            "version": 1,
            "current_id": str(raw.get("current_id") or ""),
            "tasks": [t for t in tasks if isinstance(t, dict) and t.get("id")],
        }
    except Exception:  # noqa: BLE001
        return {"version": 1, "current_id": "", "tasks": []}


def _save(data: dict[str, Any]) -> None:
    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    TASKS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def list_tasks() -> dict[str, Any]:
    data = _load()
    return {
        "ok": True,
        "current_id": data.get("current_id") or "",
        "tasks": data.get("tasks") or [],
    }


def get_current_task() -> dict[str, Any] | None:
    data = _load()
    cid = str(data.get("current_id") or "")
    for t in data.get("tasks") or []:
        if str(t.get("id")) == cid:
            return t
    return None


def create_task(payload: dict[str, Any] | None) -> dict[str, Any]:
    p = payload if isinstance(payload, dict) else {}
    name = str(p.get("name") or "").strip()
    if not name:
        return {"ok": False, "message": "请填写任务名称"}
    data = _load()
    task = {
        "id": uuid.uuid4().hex[:12],
        "name": name[:80],
        "note": str(p.get("note") or "")[:500],
        "source": str(p.get("source") or "")[:40],
        "location": str(p.get("location") or "")[:80],
        "shift": str(p.get("shift") or "")[:40],
        "annotator": str(p.get("annotator") or "")[:40],
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "dataset_roots": [],
        "train_run_roots": [],
        "archive_roots": [],
        "recommended_train": "",
        "qc": {},
    }
    data["tasks"].insert(0, task)
    data["current_id"] = task["id"]
    _save(data)
    return {"ok": True, "message": f"已创建任务「{task['name']}」", "task": task, **list_tasks()}


def update_task(payload: dict[str, Any] | None) -> dict[str, Any]:
    p = payload if isinstance(payload, dict) else {}
    tid = str(p.get("id") or "").strip()
    if not tid:
        return {"ok": False, "message": "缺少任务 id"}
    data = _load()
    for t in data["tasks"]:
        if str(t.get("id")) != tid:
            continue
        for key in ("name", "note", "source", "location", "shift", "annotator"):
            if key in p and p[key] is not None:
                t[key] = str(p[key])[: (80 if key != "note" else 500)]
        if "recommended_train" in p:
            t["recommended_train"] = str(p.get("recommended_train") or "")
        if isinstance(p.get("qc"), dict):
            t["qc"] = p["qc"]
        t["updated_at"] = _utc_now()
        _save(data)
        return {"ok": True, "message": "已更新任务", "task": t, **list_tasks()}
    return {"ok": False, "message": "任务不存在"}


def set_current_task(task_id: str) -> dict[str, Any]:
    tid = str(task_id or "").strip()
    data = _load()
    if tid and not any(str(t.get("id")) == tid for t in data["tasks"]):
        return {"ok": False, "message": "任务不存在"}
    data["current_id"] = tid
    _save(data)
    cur = get_current_task()
    return {
        "ok": True,
        "message": f"当前任务：{cur['name']}" if cur else "已取消当前任务",
        **list_tasks(),
    }


def delete_task(task_id: str) -> dict[str, Any]:
    tid = str(task_id or "").strip()
    data = _load()
    before = len(data["tasks"])
    data["tasks"] = [t for t in data["tasks"] if str(t.get("id")) != tid]
    if len(data["tasks"]) == before:
        return {"ok": False, "message": "任务不存在"}
    if data.get("current_id") == tid:
        data["current_id"] = data["tasks"][0]["id"] if data["tasks"] else ""
    _save(data)
    return {"ok": True, "message": "已删除任务（不删磁盘文件）", **list_tasks()}


def link_path_to_current(kind: str, path: str) -> None:
    """Attach dataset/train/archive path to the active task (best-effort)."""
    cur = get_current_task()
    if not cur:
        return
    p = str(path or "").strip()
    if not p:
        return
    key = {
        "dataset": "dataset_roots",
        "train": "train_run_roots",
        "archive": "archive_roots",
    }.get(kind)
    if not key:
        return
    data = _load()
    for t in data["tasks"]:
        if str(t.get("id")) != str(cur.get("id")):
            continue
        roots = t.get(key) if isinstance(t.get(key), list) else []
        if p not in roots:
            roots.insert(0, p)
            t[key] = roots[:50]
        t["updated_at"] = _utc_now()
        _save(data)
        return


def compute_qc_summary(frames: list[dict[str, Any]] | None) -> dict[str, Any]:
    frames = frames if isinstance(frames, list) else []
    n = len(frames)
    n_pass = n_reject = n_pending = n_boxes = 0
    by_label: dict[str, int] = {}
    for f in frames:
        if not isinstance(f, dict):
            continue
        st = f.get("status")
        if st == "pass":
            n_pass += 1
        elif st == "reject":
            n_reject += 1
        else:
            n_pending += 1
        boxes = f.get("boxes") if isinstance(f.get("boxes"), list) else []
        n_boxes += len(boxes)
        for b in boxes:
            if not isinstance(b, dict):
                continue
            lab = str(b.get("label") or "object").strip() or "object"
            by_label[lab] = by_label.get(lab, 0) + 1
    verified = n_pass + n_reject
    return {
        "frames": n,
        "pass": n_pass,
        "reject": n_reject,
        "pending": n_pending,
        "boxes": n_boxes,
        "verified": verified,
        "pass_rate": round((n_pass / verified) * 100, 1) if verified else 0.0,
        "by_label": by_label,
        "updated_at": _utc_now(),
    }


def save_qc_to_current(frames: list[dict[str, Any]] | None) -> dict[str, Any]:
    cur = get_current_task()
    if not cur:
        return {"ok": False, "message": "请先创建或选择当前任务"}
    qc = compute_qc_summary(frames)
    return update_task({"id": cur["id"], "qc": qc})


def lineage_for_task(task_id: str) -> dict[str, Any]:
    data = _load()
    task = next((t for t in data["tasks"] if str(t.get("id")) == str(task_id)), None)
    if not task:
        return {"ok": False, "message": "任务不存在"}
    return {
        "ok": True,
        "task": task,
        "lineage": {
            "archives": list(task.get("archive_roots") or []),
            "datasets": list(task.get("dataset_roots") or []),
            "trains": list(task.get("train_run_roots") or []),
            "recommended_train": task.get("recommended_train") or "",
        },
    }
