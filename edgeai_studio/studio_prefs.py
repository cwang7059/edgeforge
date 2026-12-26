"""Studio UI preferences persisted under userdata/."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from edgeai_studio.paths import STUDIO_PREFS_PATH, USERDATA_DIR

PREFS_PATH = STUDIO_PREFS_PATH
VALID_MODEL_HUBS = frozenset({"github", "modelscope"})
DEFAULT_MODEL_HUB = "modelscope"  # 国内默认走魔搭，GitHub 常更慢


def _read() -> dict[str, Any]:
    path = PREFS_PATH
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write(data: dict[str, Any]) -> None:
    USERDATA_DIR.mkdir(parents=True, exist_ok=True)
    PREFS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def get_model_hub() -> str:
    hub = str(_read().get("model_hub") or "").strip().lower()
    if hub in VALID_MODEL_HUBS:
        return hub
    env = str(os.getenv("XANYLABELING_MODEL_HUB") or "").strip().lower()
    if env in VALID_MODEL_HUBS:
        return env
    return DEFAULT_MODEL_HUB


def set_model_hub(hub: str) -> str:
    value = str(hub or "").strip().lower()
    if value not in VALID_MODEL_HUBS:
        value = DEFAULT_MODEL_HUB
    data = _read()
    data["model_hub"] = value
    _write(data)
    apply_model_hub(value)
    return value


def apply_model_hub(hub: str | None = None) -> str:
    """Push hub into env + AnyLabeling user config so downloads use it."""
    value = str(hub or get_model_hub()).strip().lower()
    if value not in VALID_MODEL_HUBS:
        value = DEFAULT_MODEL_HUB
    os.environ["XANYLABELING_MODEL_HUB"] = value
    try:
        from anylabeling.config import get_config, get_work_directory, save_config
        from anylabeling import config as anylabeling_config

        config_path = os.path.join(get_work_directory(), ".xanylabelingrc")
        anylabeling_config.current_config_file = config_path
        cfg = get_config(config_path)
        if cfg.get("model_hub") != value:
            cfg["model_hub"] = value
            save_config(cfg)
    except Exception:  # noqa: BLE001
        pass
    return value
