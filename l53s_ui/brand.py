"""l53s brand: colors, fonts and the global widget theme. Shared by every l53s tool."""
import json
import tkinter.font

import customtkinter as ctk

from .storage import data_file

FILE = data_file("settings.json")

BG = "#07090a"
PANEL = "#0c1013"
PANEL2 = "#131a1f"
TERM = "#040606"
TEXT = "#c9d1d9"
MUTED = "#5f6e76"
WARN = "#ffb000"
DANGER = "#ff3b5c"

# Every scheme is a bright accent on the fixed dark background, so text always stays
# readable. Only accent / dim / tint / hover change — never the text or background colors.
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
DEFAULTS = {"scheme": "purple", "font": "Consolas", "scale": 100, "boot": True}

settings = dict(DEFAULTS)


class C:
    """Current scheme colors (filled by apply)."""
    accent = dim = tint = hover = ""


def load():
    try:
        data = json.loads(FILE.read_text())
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


def save():
    FILE.write_text(json.dumps(settings))


def reset():
    settings.update(DEFAULTS)
    save()


def available_fonts():
    installed = set(tkinter.font.families())
    return [f for f in FONTS if f in installed] or ["Courier"]


def family():
    fonts = available_fonts()
    return settings["font"] if settings["font"] in fonts else fonts[0]


def level_color(frac):
    return C.accent if frac < 0.7 else WARN if frac < 0.9 else DANGER


def _set(widget, **values):
    th = ctk.ThemeManager.theme[widget]
    for key, value in values.items():
        th[key] = [value, value] if isinstance(th.get(key), list) else value


def apply():
    s = SCHEMES[settings["scheme"]]
    C.accent, C.dim, C.tint, C.hover = s["accent"], s["dim"], s["tint"], s["hover"]
    ctk.set_appearance_mode("dark")
    ctk.ThemeManager.theme["CTkFont"]["family"] = family()
    _set("CTk", fg_color=BG)
    _set("CTkToplevel", fg_color=BG)
    _set("CTkFrame", fg_color=PANEL, top_fg_color=PANEL2, border_color=C.dim, corner_radius=2)
    _set("CTkButton", fg_color=C.tint, hover_color=C.hover, border_color=C.accent, text_color=C.accent,
         text_color_disabled=MUTED, corner_radius=2, border_width=1)
    _set("CTkLabel", text_color=TEXT)
    _set("CTkEntry", fg_color=TERM, border_color=C.dim, text_color=TEXT, placeholder_text_color=MUTED,
         corner_radius=2, border_width=1)
    _set("CTkCheckBox", fg_color=C.accent, hover_color=C.dim, border_color=C.dim, checkmark_color=BG,
         text_color=TEXT, corner_radius=0, border_width=2)
    _set("CTkSwitch", fg_color=PANEL2, progress_color=C.accent, button_color=TEXT, button_hover_color="#ffffff",
         text_color=TEXT)
    _set("CTkProgressBar", fg_color=PANEL2, progress_color=C.accent, corner_radius=0)
    _set("CTkSlider", fg_color=PANEL2, progress_color=C.accent, button_color=C.accent,
         button_hover_color=TEXT, corner_radius=0, button_corner_radius=0)
    _set("CTkOptionMenu", fg_color=C.tint, button_color=C.dim, button_hover_color=C.hover,
         text_color=C.accent, corner_radius=2)
    _set("CTkScrollbar", button_color=C.dim, button_hover_color=C.accent, corner_radius=0)
    _set("CTkTextbox", fg_color=TERM, border_color=C.dim, text_color=TEXT, corner_radius=2, border_width=1,
         scrollbar_button_color=C.dim, scrollbar_button_hover_color=C.accent)
    _set("CTkScrollableFrame", label_fg_color=PANEL)
    _set("CTkSegmentedButton", fg_color=PANEL2, selected_color=C.tint, selected_hover_color=C.hover,
         unselected_color=PANEL2, unselected_hover_color=C.tint, text_color=TEXT, corner_radius=2)
    _set("DropdownMenu", fg_color=PANEL, hover_color=C.tint, text_color=C.accent)
    ctk.set_widget_scaling(settings["scale"] / 100)
