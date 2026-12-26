"""Shared QThread worker base for EdgeAI Studio background tasks."""

from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal


class StudioWorker(QThread):
    """Common signals: progress / finished_ok / failed."""

    progress = pyqtSignal(dict)
    finished_ok = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def run(self) -> None:
        try:
            result = self.execute()
        except Exception as exc:  # noqa: BLE001 — surface to UI
            self.failed.emit(str(exc))
            return
        if result is not None:
            self.finished_ok.emit(result)

    def execute(self) -> dict | None:
        """Override: return a dict for finished_ok, or None if already emitted."""
        raise NotImplementedError
