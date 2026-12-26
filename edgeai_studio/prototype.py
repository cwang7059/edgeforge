"""Assemble studio_code.html from partial includes (no frontend build chain)."""

from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import QUrl

_INCLUDE_RE = re.compile(
    r"<!--\s*INCLUDE\s+([^\s]+)\s*-->",
    re.IGNORECASE,
)


def expand_includes(html: str, *, base_dir: Path, _depth: int = 0) -> str:
    """Replace ``<!-- INCLUDE relative/path.html -->`` with file contents."""
    if _depth > 8:
        raise RuntimeError("prototype include depth exceeded")

    def _one(match: re.Match[str]) -> str:
        rel = match.group(1).strip().replace("\\", "/")
        path = (base_dir / rel).resolve()
        try:
            path.relative_to(base_dir.resolve())
        except ValueError as exc:
            raise RuntimeError(f"include escapes web root: {rel}") from exc
        if not path.is_file():
            raise FileNotFoundError(f"missing include: {rel}")
        body = path.read_text(encoding="utf-8")
        return expand_includes(body, base_dir=base_dir, _depth=_depth + 1)

    return _INCLUDE_RE.sub(_one, html)


def load_prototype_html(prototype_path: Path) -> tuple[str, QUrl]:
    """Return expanded HTML and base URL for relative js/css/assets."""
    proto = prototype_path.resolve()
    base_dir = proto.parent
    raw = proto.read_text(encoding="utf-8")
    html = expand_includes(raw, base_dir=base_dir)
    # cache-bust comment so setHtml reloads are distinguishable in logs
    import time

    html = html.replace(
        "</head>",
        f"<!-- assembled {int(time.time() * 1000)} -->\n</head>",
        1,
    )
    base = QUrl.fromLocalFile(str(base_dir).rstrip("\\/") + "/")
    return html, base
