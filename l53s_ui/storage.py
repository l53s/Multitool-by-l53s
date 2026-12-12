"""Where l53s tools keep their data: %APPDATA%\\l53s (one folder for all l53s tools)."""
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "l53s"


def data_file(name):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / name
