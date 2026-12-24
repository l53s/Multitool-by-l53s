"""Color data and color math (GUI-free): palettes, schemes, contrast."""
import colorsys

# Two base palettes. Dark is the classic l53s terminal look; light is a clean white mode.
DARK = {"bg": "#07090a", "panel": "#0c1013", "panel2": "#131a1f", "term": "#040606",
        "text": "#c9d1d9", "muted": "#79858c", "warn": "#ffb000", "danger": "#ff3b5c"}
LIGHT = {"bg": "#f1f2f4", "panel": "#ffffff", "panel2": "#e8eaee", "term": "#f6f7f9",
         "text": "#13161a", "muted": "#515963", "warn": "#995b00", "danger": "#cd1939"}
PALETTES = {"dark": DARK, "light": LIGHT}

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

READABLE = 4.5              # WCAG AA for normal text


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


def _luminance(hexc):
    r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in _h2r(hexc))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(hex_a, hex_b):
    """WCAG contrast ratio of two colors: 1.0 (equal) … 21.0 (black on white)."""
    hi, lo = sorted((_luminance(hex_a), _luminance(hex_b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def readable(hexc, background, ratio=READABLE):
    """hexc itself if it is readable on background, otherwise the nearest shade that is."""
    target = "#000000" if _luminance(background) > 0.18 else "#ffffff"
    for step in range(51):
        shade = mix(hexc, target, step / 50)
        if contrast_ratio(shade, background) >= ratio:
            return shade
    return target


def readable_on(hexc, backgrounds):
    """The nearest shade of hexc that is readable on all of these."""
    for background in sorted(backgrounds, key=lambda b: contrast_ratio(hexc, b)):
        hexc = readable(hexc, background)
    return hexc


def scheme_display(name, light):
    """Accent set of a scheme: the raw dark set, or a derived light set. The accent is made
    readable wherever text in it stands."""
    s, pal = SCHEMES[name], PALETTES["light" if light else "dark"]
    if light and name == "mono":
        s = {"accent": "#2f363d", "dim": "#c9ced4", "tint": "#eceef1", "hover": "#e1e4e8"}
    elif light:
        a = s["accent"]
        s = {"accent": _with_l(a, 0.40, 1.1), "dim": _with_l(a, 0.74, 0.9),
             "tint": _with_l(a, 0.93, 0.9), "hover": _with_l(a, 0.86, 0.95)}
    return {**s, "accent": readable_on(s["accent"], [pal[k] for k in ("bg", "panel", "panel2", "term")] + [s["tint"], s["hover"]])}


def ansi_palette(mode, accent):
    """The 16 terminal colors {SGR code: hex}. They mean something (free is green), so only magenta
    follows the scheme's accent; every color is made readable on the terminal background of the mode."""
    p, light = PALETTES[mode], mode == "light"
    base = {"0": p["muted"], "1": p["danger"], "2": "#1a7f37" if light else "#2fd16a", "3": p["warn"],
            "4": "#1f5fbf" if light else "#5aa9ff", "5": accent,
            "6": "#0b7f7a" if light else "#3fd0c9", "7": p["text"]}
    return {row + n: readable(color, p["term"]) for row in "39" for n, color in base.items()}


# the 16 colors as a background; as text they come from ansi_palette()
_GROUNDS = ("#0c0c0c", "#c50f1f", "#13a10e", "#c19c00", "#0037da", "#881798", "#3a96dd", "#cccccc",
            "#767676", "#e74856", "#16c60c", "#f9f1a5", "#3b78ff", "#b4009e", "#61d6d6", "#f2f2f2")


def _numbered(n):
    """One of the 256 colors of a terminal, from the 17th on: a cube of 6 × 6 × 6, then grays."""
    if n >= 232:
        return "#" + 3 * f"{8 + 10 * (n - 232):02x}"
    return "#" + "".join(f"{55 + 40 * c if c else 0:02x}" for c in ((n - 16) // 36, (n - 16) // 6 % 6, (n - 16) % 6))


def console_colors(palette, ansi, fg, bg, bold=False, dim=False, swapped=False):
    """(text, background) of a place in a console as hex colors; None: the normal one. fg, bg: None,
    a number (0–255) or "#rrggbb". Text always stays readable, in light mode too: programs choose
    their colors for a black background."""
    ground, normal = palette["term"], palette["text"]
    if bg is not None:
        bg = bg if isinstance(bg, str) else _GROUNDS[bg] if bg < 16 else _numbered(bg)
    if isinstance(fg, int):
        fg = ansi[("9" if fg > 7 or bold else "3") + str(fg % 8)] if fg < 16 else _numbered(fg)
    if swapped:
        fg, bg = bg or ground, fg or normal
    if dim:
        fg = mix(fg or normal, bg or ground, 0.4)
    if fg is not None or bg is not None:
        fg = readable(fg or normal, bg or ground, 3.0)
    return fg, bg
