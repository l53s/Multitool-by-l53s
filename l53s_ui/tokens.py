"""Spacing, font sizes and control heights (GUI-free). Use them as `tokens.SPACE_L`, never
with `from … import`: set_density() changes the values and the next build() picks them up."""

_BASE = {"SPACE_XS": 4, "SPACE_S": 8, "SPACE_M": 12, "SPACE_L": 16, "SPACE_XL": 24,
         "H_CONTROL": 36, "H_BUTTON": 38, "H_SMALL": 32}
DENSITIES = {"comfortable": (1.0, 1.0), "compact": (0.75, 0.89)}      # (spacing, heights)

SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL = 4, 8, 12, 16, 24
H_CONTROL, H_BUTTON, H_SMALL = 36, 38, 32
FONT_HINT = 11
FONT_SMALL = 12
FONT_BODY = 13
FONT_SECTION = 13          # bold
FONT_SUBTITLE = 13
FONT_TITLE = 26


def set_density(name):
    """Scale the spacing and the control heights."""
    space, height = DENSITIES.get(name, DENSITIES["comfortable"])
    for key, value in _BASE.items():
        globals()[key] = round(value * (space if key.startswith("SPACE") else height))
