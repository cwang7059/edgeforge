"""Shared filesystem roots for EdgeAI Studio (avoids circular imports)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = Path(__file__).resolve().parent
DEFAULT_PROTOTYPE = PKG_DIR / "web" / "studio_code.html"
TRAIN_RUNS_DIR = REPO_ROOT / "userdata" / "train_runs"
