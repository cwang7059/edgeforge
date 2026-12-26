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
