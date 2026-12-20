"""l53s brand: colors, fonts and the global widget theme. Shared by every l53s tool."""
import colorsys
import copy
import json
import os
import tkinter.font

import customtkinter as ctk

from .storage import data_file, ensure_dir

FILE = data_file("settings.json")

# Two base palettes. Dark is the classic l53s terminal look; light is a clean white mode.
# Text and background live here; only the per-scheme accent set changes between schemes.
DARK = {"bg": "#07090a", "panel": "#0c1013", "panel2": "#131a1f", "term": "#040606",
        "text": "#c9d1d9", "muted": "#5f6e76", "warn": "#ffb000", "danger": "#ff3b5c"}
LIGHT = {"bg": "#f1f2f4", "panel": "#ffffff", "panel2": "#e8eaee", "term": "#f6f7f9",
         "text": "#13161a", "muted": "#515963", "warn": "#b26a00", "danger": "#d11a3a"}
# a soft, neutral border/divider used only in light mode (scheme dim is kept in dark mode)
LIGHT_LINE = "#dde1e6"

# Each scheme is defined for the dark theme; the light variants are derived from the accent.
SCHEMES = {
    "purple":  {"accent": "#b26bff", "dim": "#5a3a86", "tint": "#1a0f2b", "hover": "#2a1845"},
    "blue":    {"accent": "#4c8dff", "dim": "#1f4a85", "tint": "#0a1626", "hover": "#12264a"},
    "cyan":    {"accent": "#00e5ff", "dim": "#0b6676", "tint": "#04222a", "hover": "#083844"},
    "teal":    {"accent": "#1fd1b3", "dim": "#0e6b5c", "tint": "#04231f", "hover": "#083a33"},
    "green":   {"accent": "#00ff9c", "dim": "#0d6b45", "tint": "#06231a", "hover": "#0b3a2a"},
    "lime":    {"accent": "#a6e22e", "dim": "#5c7a15", "tint": "#1a2606", "hover": "#2a3a0b"},
    "yellow":  {"accent": "#ffd21f", "dim": "#7a6300", "tint": "#251e00", "hover": "#3a2f00"},
    "orange":  {"accent": "#ffb000", "dim": "#7a5600", "tint": "#251a00", "hover": "#3a2a00"},
    "coral":   {"accent": "#ff7a59", "dim": "#8a3a26", "tint": "#2a0f07", "hover": "#3f1810"},
    "red":     {"accent": "#ff2e4d", "dim": "#7d1a2a", "tint": "#26070d", "hover": "#3d0c16"},
    "pink":    {"accent": "#ff5cad", "dim": "#8a2a5e", "tint": "#2a0a1c", "hover": "#3f0f2a"},
    "magenta": {"accent": "#e24bff", "dim": "#7a2a86", "tint": "#230a2a", "hover": "#380f3f"},
    "mono":    {"accent": "#e6edf3", "dim": "#59636b", "tint": "#1a2026", "hover": "#2a333a"},
}
FONTS = ["Consolas", "Cascadia Mono", "Cascadia Code", "Lucida Console", "Courier New", "DejaVu Sans Mono"]
SCALE_MIN, SCALE_MAX = 85, 120
DEFAULTS = {"scheme": "purple", "font": "Consolas", "scale": 100, "boot": True, "mode": "dark",
            "startup_update_check": True, "favorites": [], "shortcuts": []}

settings = copy.deepcopy(DEFAULTS)   # deepcopy so the mutable favorites/shortcuts lists are our own


class C:
    """Current theme colors (filled by apply): scheme accents + the active base palette."""
    accent = dim = tint = hover = ""
    bg = panel = panel2 = term = text = muted = warn = danger = line = ""


# ── color helpers ──
def _h2r(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _r2h(r, g, b):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v * 255))) for v in (r, g, b))


def _with_l(hexc, lightness, sat_mul=1.0):
    """Recolor hexc to a target lightness (0..1), optionally scaling saturation."""
    r, g, b = _h2r(hexc)
    h, _l, s = colorsys.rgb_to_hls(r, g, b)
    s = max(0.0, min(1.0, s * sat_mul))
    return _r2h(*colorsys.hls_to_rgb(h, max(0.0, min(1.0, lightness)), s))


def mix(c1, c2, t):
    """Blend two hex colors; t=0 gives c1, t=1 gives c2."""
    a, b = _h2r(c1), _h2r(c2)
    return _r2h(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


def _is_light():
    return settings.get("mode") == "light"


def shade(hexc, role):
    """A fill derived from an accent/danger color, matched to the current light/dark mode."""
    if role == "tint":
        return _with_l(hexc, 0.93 if _is_light() else 0.10, 0.9 if _is_light() else 1.0)
    if role == "hover":
        return _with_l(hexc, 0.87 if _is_light() else 0.16, 0.9 if _is_light() else 1.0)
    if role == "dim":
        return _with_l(hexc, 0.76 if _is_light() else 0.32, 0.9)
    return hexc


def scheme_display(name):
    """Accent set for a scheme in the current mode — the raw dark set, or a derived light set.
    Used both to theme the app and to draw the scheme chips in settings."""
    s = SCHEMES[name]
    if not _is_light():
        return s
    if name == "mono":
        return {"accent": "#2f363d", "dim": "#c9ced4", "tint": "#eceef1", "hover": "#e1e4e8"}
    a = s["accent"]
    return {"accent": _with_l(a, 0.40, 1.1), "dim": _with_l(a, 0.74, 0.9),
            "tint": _with_l(a, 0.93, 0.9), "hover": _with_l(a, 0.86, 0.95)}


def _scheme_colors():
    return scheme_display(settings["scheme"])


def load():
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:
        return
    if data.get("scheme") in SCHEMES:
        settings["scheme"] = data["scheme"]
    if data.get("font") in FONTS:
        settings["font"] = data["font"]
    if isinstance(data.get("scale"), int):
        settings["scale"] = min(max(data["scale"], SCALE_MIN), SCALE_MAX)
    if isinstance(data.get("boot"), bool):
        settings["boot"] = data["boot"]
    if isinstance(data.get("startup_update_check"), bool):
        settings["startup_update_check"] = data["startup_update_check"]
    if data.get("mode") in ("dark", "light"):
        settings["mode"] = data["mode"]
    if isinstance(data.get("favorites"), list):
        settings["favorites"] = [k for k in data["favorites"] if isinstance(k, str)]
    if isinstance(data.get("shortcuts"), list):
        clean = []
        for sc in data["shortcuts"]:
            if isinstance(sc, dict) and isinstance(sc.get("name"), str) and isinstance(sc.get("commands"), list):
                cmds = [c for c in sc["commands"] if isinstance(c, str)]
                if sc["name"].strip() and cmds:
                    clean.append({"name": sc["name"], "commands": cmds})
        settings["shortcuts"] = clean


def save():
    """Write settings atomically (temp file + replace), so a crash mid-write can't
    leave a truncated settings.json behind."""
    try:
        ensure_dir()
        tmp = FILE.with_name(FILE.name + ".tmp")
        tmp.write_text(json.dumps(settings), encoding="utf-8")
        os.replace(tmp, FILE)
    except OSError:
        pass


def reset():
    """Reset only the appearance settings. Favorites and shortcuts are user data and
    are kept, so a theme reset never wipes them."""
    keep_favorites = list(settings.get("favorites", []))
    keep_shortcuts = copy.deepcopy(settings.get("shortcuts", []))
    settings.clear()
    settings.update(copy.deepcopy(DEFAULTS))
    settings["favorites"] = keep_favorites
    settings["shortcuts"] = keep_shortcuts
    save()


def available_fonts():
    installed = set(tkinter.font.families())
    return [f for f in FONTS if f in installed] or ["Courier"]


def family():
    fonts = available_fonts()
    return settings["font"] if settings["font"] in fonts else fonts[0]


def level_color(frac):
    return C.accent if frac < 0.7 else C.warn if frac < 0.9 else C.danger


def _set(widget, **values):
    th = ctk.ThemeManager.theme[widget]
    for key, value in values.items():
        th[key] = [value, value] if isinstance(th.get(key), list) else value


def apply():
    sc = _scheme_colors()
    pal = LIGHT if _is_light() else DARK
    C.accent, C.dim, C.tint, C.hover = sc["accent"], sc["dim"], sc["tint"], sc["hover"]
    C.bg, C.panel, C.panel2, C.term, C.text, C.muted, C.warn, C.danger = (
        pal["bg"], pal["panel"], pal["panel2"], pal["term"], pal["text"], pal["muted"], pal["warn"], pal["danger"])
    C.line = LIGHT_LINE if _is_light() else C.dim
    ctk.set_appearance_mode("light" if _is_light() else "dark")
    ctk.ThemeManager.theme["CTkFont"]["family"] = family()
    _set("CTk", fg_color=C.bg)
    _set("CTkToplevel", fg_color=C.bg)
    _set("CTkFrame", fg_color=C.panel, top_fg_color=C.panel2, border_color=C.line, corner_radius=2)
    _set("CTkButton", fg_color=C.tint, hover_color=C.hover, border_color=C.accent, text_color=C.accent,
         text_color_disabled=C.muted, corner_radius=2, border_width=1)
    _set("CTkLabel", text_color=C.text)
    _set("CTkEntry", fg_color=C.term, border_color=C.line, text_color=C.text, placeholder_text_color=C.muted,
         corner_radius=2, border_width=1)
    _set("CTkCheckBox", fg_color=C.accent, hover_color=C.dim, border_color=C.dim, checkmark_color=C.bg,
         text_color=C.text, corner_radius=0, border_width=2)
    _set("CTkSwitch", fg_color=C.panel2, progress_color=C.accent, button_color=C.text, button_hover_color=C.accent,
         text_color=C.text)
    _set("CTkProgressBar", fg_color=C.panel2, progress_color=C.accent, corner_radius=0)
    _set("CTkSlider", fg_color=C.panel2, progress_color=C.accent, button_color=C.accent,
         button_hover_color=C.text, corner_radius=0, button_corner_radius=0)
    _set("CTkOptionMenu", fg_color=C.tint, button_color=C.dim, button_hover_color=C.hover,
         text_color=C.accent, corner_radius=2)
    _set("CTkScrollbar", button_color=C.dim, button_hover_color=C.accent, corner_radius=0)
    _set("CTkTextbox", fg_color=C.term, border_color=C.line, text_color=C.text, corner_radius=2, border_width=1,
         scrollbar_button_color=C.dim, scrollbar_button_hover_color=C.accent)
    _set("CTkScrollableFrame", label_fg_color=C.panel)
    _set("CTkSegmentedButton", fg_color=C.panel2, selected_color=C.tint, selected_hover_color=C.hover,
         unselected_color=C.panel2, unselected_hover_color=C.tint, text_color=C.text, corner_radius=2)
    _set("DropdownMenu", fg_color=C.panel, hover_color=C.tint, text_color=C.accent)
    ctk.set_widget_scaling(settings["scale"] / 100)
