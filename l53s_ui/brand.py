"""l53s brand: colors, fonts and the global widget theme. Shared by every l53s tool."""
import json
import tkinter.font

import customtkinter as ctk

from . import colors, tokens
from .colors import DARK, LIGHT, SCHEMES, _with_l
from .storage import SHARED_SETTINGS, atomic_write, data_file, open_json, read_json

FILE = data_file(SHARED_SETTINGS)

# a soft, neutral border/divider used only in light mode (scheme dim is kept in dark mode)
LIGHT_LINE = "#dde1e6"
FONTS = ["Consolas", "Cascadia Mono", "Cascadia Code", "Lucida Console", "Courier New", "DejaVu Sans Mono"]
SCALE_MIN, SCALE_MAX = 85, 120
# appearance only — what belongs to a single tool lives in storage.ToolSettings
DEFAULTS = {"scheme": "purple", "font": "Consolas", "scale": 100, "boot": True, "mode": "dark", "density": "comfortable"}

settings = dict(DEFAULTS)
_may_write = True          # False: the file is there but couldn't be read, so it isn't replaced
mix, contrast_ratio = colors.mix, colors.contrast_ratio


class C:
    """Current theme colors (filled by apply): scheme accents + the active base palette."""
    accent = dim = tint = hover = ""
    bg = panel = panel2 = term = text = muted = warn = danger = line = ""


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


def scheme_display(name, mode=None):
    """Accent set for a scheme in the given (or current) mode, for the theme and the
    previews in the settings."""
    return colors.scheme_display(name, (mode or settings["mode"]) == "light")


def ansi_palette():
    """The terminal's 16 ANSI colors for the current mode and scheme."""
    return colors.ansi_palette(settings["mode"], C.accent)


def console_colors(ansi, *style):
    """Text and background color of a place in a console, see colors.console_colors()."""
    return colors.console_colors(colors.PALETTES[settings["mode"]], ansi, *style)


def _scheme_colors():
    return scheme_display(settings["scheme"])


def load():
    global _may_write
    data, _may_write = open_json(FILE)
    if data is None:                       # missing, broken or not readable: keep defaults
        return
    if data.get("scheme") in list(SCHEMES):    # list: an unhashable value must not raise
        settings["scheme"] = data["scheme"]
    if data.get("font") in FONTS:
        settings["font"] = data["font"]
    if type(data.get("scale")) is int:
        settings["scale"] = min(max(data["scale"], SCALE_MIN), SCALE_MAX)
    if isinstance(data.get("boot"), bool):
        settings["boot"] = data["boot"]
    if data.get("mode") in ("dark", "light"):
        settings["mode"] = data["mode"]
    if data.get("density") in list(tokens.DENSITIES):
        settings["density"] = data["density"]


def save():
    """Store the appearance. Keys of other tools in the shared file are kept.
    Returns False if it could not be written."""
    if not _may_write:
        return True                        # the user knows it, see storage.problems
    others, state = read_json(FILE)
    if state == "locked":
        return False
    try:
        atomic_write(FILE, json.dumps({**(others or {}), **settings}))
        return True
    except OSError:
        return False


def reset():
    """Reset the appearance (scheme, font, scale, boot, mode, density) and nothing else.
    Returns False if it could not be saved."""
    settings.clear()
    settings.update(DEFAULTS)
    return save()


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
    tokens.set_density(settings["density"])
