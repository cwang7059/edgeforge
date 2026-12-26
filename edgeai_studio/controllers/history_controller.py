"""History timeline list / open-path for StudioMainWindow."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote

from PyQt6 import QtWidgets
from PyQt6.QtCore import QUrl, QUrlQuery

from edgeai_studio.history_db import list_events

if TYPE_CHECKING:
    from edgeai_studio.window import StudioMainWindow


class HistoryController:
    def __init__(self, host: "StudioMainWindow"):
        self.host = host

    def list_history(self, url: QUrl | None = None) -> None:
        kind = ""
        limit = 100
        if url is not None:
            q = QUrlQuery(url)
            kind = (q.queryItemValue("kind") or "").strip()
            raw_limit = (q.queryItemValue("limit") or "").strip()
            if raw_limit.isdigit():
                limit = int(raw_limit)
        if kind == "annotate":
            events = list_events(
                kinds=["annotate_save", "annotate_export", "archive", "import"],
                limit=limit,
            )
        elif kind == "ops":
            events = list_events(
                kinds=["backup", "cleanup", "deploy"],
                limit=limit,
            )
        elif kind in (
            "train",
            "deploy",
            "annotate_save",
            "annotate_export",
            "import",
            "archive",
            "backup",
            "cleanup",
        ):
            events = list_events(kind=kind, limit=limit)
        else:
            events = list_events(limit=limit)
        self.host._call_js(
            "onHistoryListed",
            {"ok": True, "kind": kind or "all", "events": events},
        )

    def open_path_from_url(self, url: QUrl | None) -> None:
        """Open a filesystem path from ``?path=``; else fall back to train artifact."""
        path = ""
        if url is not None:
            path = unquote((QUrlQuery(url).queryItemValue("path") or "").strip())
        if path:
            self._open_folder(path)
            return
        self.host.train_ctl.open_train_artifact_dir()

    def _open_folder(self, path: str) -> None:
        target = Path(path)
        if not target.exists():
            QtWidgets.QMessageBox.warning(
                self.host, "路径不存在", f"找不到：\n{path}"
            )
            return
        folder = str(target.resolve() if target.is_dir() else target.parent.resolve())
        try:
            if os.name == "nt":
                os.startfile(folder)  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", folder], close_fds=True)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(
                self.host, "无法打开目录", f"{folder}\n\n{exc}"
            )
