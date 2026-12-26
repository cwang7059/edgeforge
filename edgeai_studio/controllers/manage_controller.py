"""Local management hub: archives, train runs, storage, backup."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import unquote

from PyQt6.QtCore import QUrl, QUrlQuery

from edgeai_studio.bridge import fetch_json
from edgeai_studio.datasets_catalog import save_dataset_meta
from edgeai_studio.history_db import append_event
from edgeai_studio.session_archives import (
    archive_session,
    delete_archive,
    list_archives,
    load_archive,
)
from edgeai_studio.studio_manage import (
    cleanup_storage,
    create_backup,
    delete_pretrained,
    delete_train_run,
    list_backups,
    list_pretrained,
    list_train_runs,
    storage_stats,
    verify_backup,
)
from edgeai_studio.studio_tasks import (
    create_task,
    delete_task,
    get_current_task,
    lineage_for_task,
    link_path_to_current,
    list_tasks,
    save_qc_to_current,
    set_current_task,
    update_task,
)

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class ManageController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host

    def list_archives(self, url: QUrl | None = None) -> None:
        limit = 100
        if url is not None:
            raw = (QUrlQuery(url).queryItemValue("limit") or "").strip()
            if raw.isdigit():
                limit = int(raw)
        items = list_archives(limit=limit)
        self.host._call_js(
            "onArchivesListed",
            {"ok": True, "archives": items, "count": len(items)},
        )

    def save_archive(self) -> None:
        fetch_json(
            self.host.view.page(),
            "getArchiveSavePayload",
            self._on_archive_payload,
            on_error=lambda msg: self.host._call_js(
                "onArchiveSaveResult", {"ok": False, "message": msg}
            ),
        )

    def _on_archive_payload(self, payload) -> None:
        if not isinstance(payload, dict):
            self.host._call_js(
                "onArchiveSaveResult",
                {"ok": False, "message": "没有可归档的数据"},
            )
            return
        name = str(payload.get("name") or "").strip()
        session = payload.get("session") if isinstance(payload.get("session"), dict) else payload
        result = archive_session(session, name)
        if result.get("ok"):
            root = str(result.get("root") or "")
            try:
                link_path_to_current("archive", root)
                cur = get_current_task()
            except Exception:  # noqa: BLE001
                cur = None
            append_event(
                kind="archive",
                title=f"归档会话 · {result.get('name') or name}"
                + (f" · {cur['name']}" if cur else ""),
                summary=str(result.get("message") or ""),
                status="ok",
                path=root,
                detail={
                    "saved": result.get("saved") or 0,
                    "task_id": (cur or {}).get("id") or "",
                },
            )
        self.host._call_js("onArchiveSaveResult", result)

    def load_archive(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        result = load_archive(path)
        if result.get("ok"):
            # Reuse session restore callback
            self.host._call_js("onStudioSessionLoaded", result)
            append_event(
                kind="archive",
                title=f"恢复归档 · {result.get('archiveName') or ''}",
                summary=str(result.get("message") or ""),
                status="ok",
                path=path,
            )
        self.host._call_js(
            "onArchiveLoadResult",
            {
                "ok": bool(result.get("ok")),
                "message": result.get("message") or "",
            },
        )

    def delete_archive(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        result = delete_archive(path)
        self.host._call_js("onArchiveDeleted", result)
        if result.get("ok"):
            self.list_archives()

    def list_train_runs(self, url: QUrl | None = None) -> None:
        limit = 100
        if url is not None:
            raw = (QUrlQuery(url).queryItemValue("limit") or "").strip()
            if raw.isdigit():
                limit = int(raw)
        runs = list_train_runs(limit=limit)
        self.host._call_js(
            "onTrainRunsListed",
            {"ok": True, "runs": runs, "count": len(runs)},
        )

    def delete_train_run(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        result = delete_train_run(path)
        if result.get("ok"):
            append_event(
                kind="cleanup",
                title="删除训练产物",
                summary=str(result.get("message") or ""),
                status="ok",
                path=str(result.get("root") or path),
            )
        self.host._call_js("onTrainRunDeleted", result)
        if result.get("ok"):
            self.list_train_runs()

    def storage_stats(self) -> None:
        self.host._call_js("onStorageStats", storage_stats())

    def storage_cleanup(self, url: QUrl | None = None) -> None:
        target = "datasets"
        keep = 5
        if url is not None:
            q = QUrlQuery(url)
            target = (q.queryItemValue("target") or "datasets").strip() or "datasets"
            raw = (q.queryItemValue("keep") or "").strip()
            if raw.isdigit():
                keep = int(raw)
        result = cleanup_storage(target, keep_latest=keep)
        if result.get("ok"):
            append_event(
                kind="cleanup",
                title=f"清理存储 · {target}",
                summary=str(result.get("message") or ""),
                status="ok",
                detail={
                    "deleted": result.get("deleted"),
                    "freed": result.get("freed_label"),
                },
            )
        self.host._call_js("onStorageCleanupResult", result)
        self.storage_stats()

    def create_backup(self, url: QUrl | None = None) -> None:
        heavy = False
        if url is not None:
            heavy = (QUrlQuery(url).queryItemValue("full") or "").strip() in (
                "1",
                "true",
                "yes",
            )
        result = create_backup(include_heavy=heavy)
        if result.get("ok"):
            append_event(
                kind="backup",
                title="本地备份",
                summary=str(result.get("message") or ""),
                status="ok",
                path=str(result.get("path") or ""),
                detail={"file_count": result.get("file_count"), "full": heavy},
            )
        self.host._call_js("onBackupResult", result)

    def save_dataset_meta(self, url: QUrl | None = None) -> None:
        path = name = note = ""
        if url is not None:
            q = QUrlQuery(url)
            path = unquote((q.queryItemValue("path") or "").strip())
            name = unquote((q.queryItemValue("name") or "").strip())
            note = unquote((q.queryItemValue("note") or "").strip())
        # Prefer JSON payload if JS sent via getter — also support query for simplicity
        if path:
            result = save_dataset_meta(path, name=name, note=note)
            self.host._call_js("onDatasetMetaSaved", result)
            if result.get("ok"):
                self.host.label_io_ctl.list_exported_datasets()
            return
        fetch_json(
            self.host.view.page(),
            "getDatasetMetaPayload",
            self._on_dataset_meta_json,
            on_error=lambda msg: self.host._call_js(
                "onDatasetMetaSaved", {"ok": False, "message": msg}
            ),
        )

    def _on_dataset_meta_json(self, payload) -> None:
        if not isinstance(payload, dict):
            self.host._call_js(
                "onDatasetMetaSaved",
                {"ok": False, "message": "无效备注数据"},
            )
            return
        result = save_dataset_meta(
            payload.get("path") or "",
            name=str(payload.get("name") or ""),
            note=str(payload.get("note") or ""),
        )
        self.host._call_js("onDatasetMetaSaved", result)
        if result.get("ok"):
            self.host.label_io_ctl.list_exported_datasets()

    # —— 任务 / 批次 ——
    def list_tasks(self) -> None:
        self.host._call_js("onTasksListed", list_tasks())

    def create_task(self) -> None:
        fetch_json(
            self.host.view.page(),
            "getTaskPayload",
            self._on_create_task_json,
            on_error=lambda msg: self.host._call_js(
                "onTaskMutated", {"ok": False, "message": msg}
            ),
        )

    def _on_create_task_json(self, payload) -> None:
        result = create_task(payload if isinstance(payload, dict) else None)
        self.host._call_js("onTaskMutated", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def update_task(self) -> None:
        fetch_json(
            self.host.view.page(),
            "getTaskPayload",
            self._on_update_task_json,
            on_error=lambda msg: self.host._call_js(
                "onTaskMutated", {"ok": False, "message": msg}
            ),
        )

    def _on_update_task_json(self, payload) -> None:
        result = update_task(payload if isinstance(payload, dict) else None)
        self.host._call_js("onTaskMutated", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def set_current_task(self, url: QUrl | None = None) -> None:
        tid = ""
        if url is not None:
            tid = unquote((QUrlQuery(url).queryItemValue("id") or "").strip())
        result = set_current_task(tid)
        self.host._call_js("onTaskMutated", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def delete_task(self, url: QUrl | None = None) -> None:
        tid = ""
        if url is not None:
            tid = unquote((QUrlQuery(url).queryItemValue("id") or "").strip())
        result = delete_task(tid)
        self.host._call_js("onTaskMutated", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def task_lineage(self, url: QUrl | None = None) -> None:
        tid = ""
        if url is not None:
            tid = unquote((QUrlQuery(url).queryItemValue("id") or "").strip())
        if not tid:
            cur = get_current_task()
            tid = str((cur or {}).get("id") or "")
        self.host._call_js("onTaskLineage", lineage_for_task(tid))

    def save_qc_summary(self) -> None:
        fetch_json(
            self.host.view.page(),
            "getQcSummaryPayload",
            self._on_qc_payload,
            on_error=lambda msg: self.host._call_js(
                "onQcSummarySaved", {"ok": False, "message": msg}
            ),
        )

    def _on_qc_payload(self, payload) -> None:
        frames = []
        if isinstance(payload, dict):
            frames = payload.get("frames") or []
        result = save_qc_to_current(frames if isinstance(frames, list) else [])
        self.host._call_js("onQcSummarySaved", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def recommend_train(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        cur = get_current_task()
        if not cur:
            self.host._call_js(
                "onTaskMutated",
                {"ok": False, "message": "请先选择当前任务再标记推荐权重"},
            )
            return
        result = update_task({"id": cur["id"], "recommended_train": path})
        if result.get("ok") and path:
            link_path_to_current("train", path)
        self.host._call_js("onTaskMutated", result)
        if result.get("ok"):
            self.host._call_js("onTasksListed", result)

    def list_backups(self) -> None:
        items = list_backups()
        self.host._call_js(
            "onBackupsListed",
            {"ok": True, "backups": items, "count": len(items)},
        )

    def verify_backup(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        self.host._call_js("onBackupVerified", verify_backup(path))

    def list_pretrained_weights(self) -> None:
        items = list_pretrained()
        self.host._call_js(
            "onPretrainedListed",
            {"ok": True, "weights": items, "count": len(items)},
        )

    def delete_pretrained_weight(self, url: QUrl | None = None) -> None:
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        result = delete_pretrained(path)
        self.host._call_js("onPretrainedDeleted", result)
        if result.get("ok"):
            self.list_pretrained_weights()
            self.storage_stats()
