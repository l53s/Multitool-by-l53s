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
# Kept separate: only these keys were ever stored in the shared settings.json.
LEGACY_KEYS = ("startup_update_check", "favorites", "shortcuts")
TOOL_DEFAULTS = {
    "startup_update_check": True, "favorites": [], "shortcuts": [],
    "motion": "normal", "start_page": "last", "last_page": "",
    "confirm_recycle": True, "confirm_temp": True, "confirm_sort": True,
    "notify_done": "flash", "clock": "24h",
    "term_keep_output": False, "term_default_shell": "cmd", "term_history": True, "term_history_items": [],
    "prebuild_pages": True, "remember_window": True, "window": {},
    "tooltips": True,
    "temp_age": "24h", "cam_watch": False, "wifi_watch": False,
    "collapsed_groups": [], "recent_folders": {}, "launches": 0,
}
_CHOICES = {"motion": ("normal", "fast", "relaxed", "off"), "notify_done": ("off", "flash", "flash_sound"),
            "clock": ("24h", "12h", "off"), "temp_age": ("1h", "24h", "7d", "30d", "all"),
            "term_default_shell": ("cmd", "powershell")}
MAX_RECENT, MAX_HISTORY = 8, 200


def _strings(value):
    return [v for v in value if isinstance(v, str) and v.strip()]


def _unique(items):
    return list(dict.fromkeys(items))


def _clean_window(value):
    keys = ("x", "y", "w", "h")
    if not all(type(value.get(k)) is int and abs(value[k]) < 100000 for k in keys) \
            or value["w"] < 1 or value["h"] < 1:
        return {}
    return {**{k: value[k] for k in keys}, "maximized": value.get("maximized") is True}


def _clean_shortcuts(value):
    clean = []
    for sc in value:
        if isinstance(sc, dict) and isinstance(sc.get("name"), str) and isinstance(sc.get("commands"), list):
            cmds = [c for c in sc["commands"] if isinstance(c, str)]
            if sc["name"].strip() and cmds:
                clean.append({"name": sc["name"], "commands": cmds})
    return clean


def _clean_history(value):
    items = _strings(value)
    return [c for i, c in enumerate(items) if i == 0 or c != items[i - 1]][-MAX_HISTORY:]


def _clean_recent(value):
    return {k: _unique(_strings(v))[:MAX_RECENT] for k, v in value.items()
            if isinstance(k, str) and isinstance(v, list)}


def _clean_tool_value(key, value):
    """A validated copy of a stored value, or None if it is unusable."""
    default = TOOL_DEFAULTS[key]
    if key in _CHOICES:
        return value if isinstance(value, str) and value in _CHOICES[key] else None
    if type(value) is not type(default):           # bool is not an int here
        return None
    if key == "launches":
        return min(max(value, 0), 1000)
    if key in ("favorites", "collapsed_groups"):
        return _unique(_strings(value))
    special = {"shortcuts": _clean_shortcuts, "window": _clean_window,
               "term_history_items": _clean_history, "recent_folders": _clean_recent}.get(key)
    return special(value) if special else value


def tool_slug(tool):
    """The tool's name as it is used in file names: 'MULTITOOL' → 'multitool'."""
    return re.sub(r"[^a-z0-9]+", "_", tool.lower()).strip("_") or "tool"


def tool_settings_name(tool):
    return f"{tool_slug(tool)}_settings.json"


class ToolSettings(dict):
    """The settings of one tool, stored in <tool>_settings.json."""

    def __init__(self, tool):
        super().__init__(copy.deepcopy(TOOL_DEFAULTS))
        self.stored = set()                # the keys that were really in the file
        self.locked = False                # True after an uninstall: never write the file again
        self.file = data_file(tool_settings_name(tool))

    def load(self, migrate=False):
        """Read the file. With migrate=True and no file yet, take over the values that
        older versions (favorites/shortcuts in the shared settings.json) left there, and
        remove them from the shared file."""
        self.clear()
        self.update(copy.deepcopy(TOOL_DEFAULTS))
        self.stored = set()
        if migrate and not self.file.exists():
            return self._migrate()
        self._take(read_json_dict(self.file) or {})

    def _take(self, data):
        for key in TOOL_DEFAULTS:
            if key in data and (value := _clean_tool_value(key, data[key])) is not None:
                self[key] = value
                self.stored.add(key)

    def _migrate(self):
        shared = read_json_dict(self.file.with_name(SHARED_SETTINGS)) or {}
        if not any(key in shared for key in LEGACY_KEYS):
            return
        self._take({key: shared[key] for key in LEGACY_KEYS if key in shared})
        if self.save():                    # only clean up once the new file is safely written
            drop_legacy_keys(self.file.with_name(SHARED_SETTINGS))

    def remember_folder(self, page, folder):
        """Put a folder on top of the page's recently used ones."""
        self["recent_folders"] = _clean_recent(
            {**self["recent_folders"], page: [folder, *self["recent_folders"].get(page, [])]})

    def save(self):
        """Store the settings. Returns False if they could not be written."""
        if self.locked:
            return True
        try:
            # only the settings that exist today, so a removed one also leaves the file
            known = {key: self[key] for key in TOOL_DEFAULTS if key in self}
            atomic_write(self.file, json.dumps(known, ensure_ascii=False, indent=2))
            return True
        except OSError:
            return False


def drop_legacy_keys(shared_file):
    """Remove the tool-specific keys that older versions stored in the shared settings.json."""
    data = read_json_dict(shared_file)
    if data is None or not any(key in data for key in LEGACY_KEYS):
        return
    try:
        atomic_write(shared_file, json.dumps({k: v for k, v in data.items() if k not in LEGACY_KEYS}))
    except OSError:
        pass
