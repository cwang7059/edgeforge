"""Shared filesystem roots for EdgeAI Studio (avoids circular imports)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = Path(__file__).resolve().parent
DEFAULT_PROTOTYPE = PKG_DIR / "web" / "studio_code.html"
USERDATA_DIR = REPO_ROOT / "userdata"
TRAIN_RUNS_DIR = USERDATA_DIR / "train_runs"
PRETRAINED_DIR = USERDATA_DIR / "pretrained"
WEIGHTS_DIR = USERDATA_DIR / "weights"
DATASETS_DIR = USERDATA_DIR / "datasets"
VIDEO_FRAMES_DIR = USERDATA_DIR / "video_frames"
DEVICES_PATH = USERDATA_DIR / "devices.json"
STUDIO_PREFS_PATH = USERDATA_DIR / "studio_prefs.json"
HISTORY_DB_PATH = USERDATA_DIR / "studio_history.sqlite3"
ANNOTATE_ARCHIVES_DIR = USERDATA_DIR / "annotate_archives"
BACKUPS_DIR = USERDATA_DIR / "backups"
