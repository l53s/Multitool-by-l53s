"""Where l53s tools keep their data: %APPDATA%\\l53s (one folder for all l53s tools).

GUI-free and the single source for paths and safe writing. The folder is created only
when something is actually written — never on import."""
import copy
import json
import os
import re
from pathlib import Path

DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "l53s"


def data_file(name):
    return DATA_DIR / name


def atomic_write(path, text):
    """Write text to path via a temp file + replace, so a crash mid-write can't leave a
    truncated file behind. Creates the folder if needed. Raises OSError on failure."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def read_json_dict(path):
    """The JSON object stored in path, or None if it is missing, broken or not an object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ── settings that belong to one tool only ──
# Look and language are shared by all l53s tools (settings.json / language.txt).
# Favorites, shortcuts and the like belong to a single tool and live in its own
# <tool>_settings.json, so uninstalling that tool can remove them completely.
SHARED_SETTINGS = "settings.json"
TOOL_DEFAULTS = {"startup_update_check": True, "favorites": [], "shortcuts": []}


def _clean_tool_value(key, value):
    """A validated copy of a stored value, or None if it is unusable."""
    if key == "startup_update_check":
        return value if isinstance(value, bool) else None
    if not isinstance(value, list):
        return None
    if key == "favorites":
        return [k for k in value if isinstance(k, str)]
    clean = []                                              # shortcuts
    for sc in value:
        if isinstance(sc, dict) and isinstance(sc.get("name"), str) and isinstance(sc.get("commands"), list):
            cmds = [c for c in sc["commands"] if isinstance(c, str)]
            if sc["name"].strip() and cmds:
                clean.append({"name": sc["name"], "commands": cmds})
    return clean


def tool_slug(tool):
    """The tool's name as it is used in file names: 'MULTITOOL' → 'multitool'."""
    return re.sub(r"[^a-z0-9]+", "_", tool.lower()).strip("_") or "tool"


def tool_settings_name(tool):
    return f"{tool_slug(tool)}_settings.json"


class ToolSettings(dict):
    """The settings of one tool, stored in <tool>_settings.json."""

    def __init__(self, tool):
        super().__init__(copy.deepcopy(TOOL_DEFAULTS))
        self.file = data_file(tool_settings_name(tool))

    def load(self, migrate=False):
        """Read the file. With migrate=True and no file yet, take over the values that
        older versions (favorites/shortcuts in the shared settings.json) left there, and
        remove them from the shared file."""
        self.clear()
        self.update(copy.deepcopy(TOOL_DEFAULTS))
        if migrate and not self.file.exists():
            return self._migrate()
        self._take(read_json_dict(self.file) or {})

    def _take(self, data):
        for key in TOOL_DEFAULTS:
            if key in data and (value := _clean_tool_value(key, data[key])) is not None:
                self[key] = value

    def _migrate(self):
        shared = read_json_dict(self.file.with_name(SHARED_SETTINGS)) or {}
        if not any(key in shared for key in TOOL_DEFAULTS):
            return
        self._take(shared)
        if self.save():                    # only clean up once the new file is safely written
            drop_legacy_keys(self.file.with_name(SHARED_SETTINGS))

    def save(self):
        """Store the settings. Returns False if they could not be written."""
        try:
            atomic_write(self.file, json.dumps(self, ensure_ascii=False, indent=2))
            return True
        except OSError:
            return False


def drop_legacy_keys(shared_file):
    """Remove the tool-specific keys that older versions stored in the shared settings.json."""
    data = read_json_dict(shared_file)
    if data is None or not any(key in data for key in TOOL_DEFAULTS):
        return
    try:
        atomic_write(shared_file, json.dumps({k: v for k, v in data.items() if k not in TOOL_DEFAULTS}))
    except OSError:
        pass
