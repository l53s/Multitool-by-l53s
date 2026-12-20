"""Where l53s tools keep their data: %APPDATA%\\l53s (one folder for all l53s tools).

The folder is created lazily (ensure_dir), only when something is actually written —
never on import, so importing a module that stores data has no side effects."""
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "l53s"


def ensure_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def data_file(name):
    return DATA_DIR / name
