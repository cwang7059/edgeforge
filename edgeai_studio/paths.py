"""Shared filesystem roots for EdgeAI Studio (avoids circular imports)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = Path(__file__).resolve().parent
DEFAULT_PROTOTYPE = PKG_DIR / "web" / "studio_code.html"
USERDATA_DIR = REPO_ROOT / "userdata"
TRAIN_RUNS_DIR = USERDATA_DIR / "train_runs"
PRETRAINED_DIR = USERDATA_DIR / "pretrained"
WEIGHTS_DIR = USERDATA_DIR / "weights"
