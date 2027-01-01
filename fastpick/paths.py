import os
import sys
from pathlib import Path

DATA_DIR = Path(os.getenv("APPDATA") or Path.home() / ".config") / "FastPick"
CONFIG_FILE = DATA_DIR / "config.json"
CACHE_DIR = DATA_DIR / "cache"
IMAGE_DIR = CACHE_DIR / "images"
LOG_DIR = DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "fast-pick.log"

FROZEN = bool(getattr(sys, "frozen", False))


def make_dirs():
    for folder in (DATA_DIR, IMAGE_DIR, LOG_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def resource(name):
    """A file from assets/, both from source and inside the exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return str(base / "assets" / name)


def write_atomic(path, text):
    """A crash or power cut leaves the old file or the new one, never half of one."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
