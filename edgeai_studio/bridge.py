"""Thin helpers for studio:// ↔ JavaScript callbacks."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any


def call_js(page, fn: str, payload: dict | None = None) -> None:
    """Invoke ``fn(payload)`` in the page if the function exists."""
    body = json.dumps(payload if payload is not None else {}, ensure_ascii=False)
    page.runJavaScript(f"if (typeof {fn}==='function') {fn}({body});")


def call_js_void(page, code: str) -> None:
    """Run a raw JS snippet (e.g. hideImportProgress())."""
    page.runJavaScript(code)


def call_js_fn(page, fn: str, *args: Any) -> None:
    """Invoke ``fn(arg0, arg1, …)`` with JSON-encoded arguments."""
    encoded = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
    page.runJavaScript(f"if (typeof {fn}==='function') {fn}({encoded});")


def fetch_json(
    page,
    getter_name: str,
    on_ok: Callable[[Any], None],
    *,
    on_error: Callable[[str], None] | None = None,
) -> None:
    """Call ``getter_name()`` in JS, parse JSON, then ``on_ok(payload)``.

    ``getter_name`` must be a global function returning a plain object / null.
    """

    def _done(raw) -> None:
        try:
            if isinstance(raw, dict):
                on_ok(raw)
                return
            if isinstance(raw, list):
                on_ok(raw)
                return
            if raw is None:
                on_ok(None)
                return
            if isinstance(raw, str):
                text = raw.strip()
                if not text or text == "null":
                    on_ok(None)
                    return
                on_ok(json.loads(text))
                return
            if on_error:
                on_error(f"参数类型异常：{type(raw).__name__}")
            else:
                on_ok(None)
        except json.JSONDecodeError:
            if on_error:
                on_error("参数解析失败")
        except Exception as exc:  # noqa: BLE001
            if on_error:
                on_error(str(exc))

    page.runJavaScript(
        f"typeof {getter_name}==='function' "
        f"? JSON.stringify({getter_name}()) : 'null'",
        _done,
    )


def wire_worker(
    worker,
    *,
    on_progress: Callable[[dict], None] | None = None,
    on_ok: Callable[[dict], None] | None = None,
    on_failed: Callable[[str], None] | None = None,
    on_finished: Callable[[], None] | None = None,
):
    """Connect standard StudioWorker signals and start the thread.

    Returns the same ``worker`` after ``start()``.
    """
    if on_progress is not None and hasattr(worker, "progress"):
        worker.progress.connect(on_progress)
    if on_ok is not None and hasattr(worker, "finished_ok"):
        worker.finished_ok.connect(on_ok)
    if on_failed is not None and hasattr(worker, "failed"):
        worker.failed.connect(on_failed)
    if on_finished is not None:
        worker.finished.connect(on_finished)
    worker.start()
    return worker
