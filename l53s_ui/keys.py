"""The global keyboard shortcuts (GUI-free): one table for the bindings, the list in the
settings and the README. `page:N` opens the Nth module, favorites first."""

SHORTCUTS = [       # (action, Tk sequences, how it is written, text key)
    ("search", ("<Control-k>", "<Control-f>"), "Ctrl+K / Ctrl+F", "k_search"),
    *((f"page:{n}", (f"<Control-Key-{n}>",), f"Ctrl+{n}", "k_page") for n in range(1, 10)),
    ("settings", ("<Control-comma>",), "Ctrl+,", "k_settings"),
    ("next", ("<Control-Tab>",), "Ctrl+Tab", "k_next"),
    ("previous", ("<Control-Shift-Tab>", "<Control-ISO_Left_Tab>"), "Ctrl+Shift+Tab", "k_previous"),
    ("back", ("<Alt-Left>",), "Alt+←", "k_back"),
    ("whatsnew", ("<F1>",), "F1", "k_whatsnew"),
]
# shortcuts that belong to one kind of field; only listed here, bound where the field is
LOCAL = [("Enter", "k_enter"), ("Ctrl+Enter", "k_ctrl_enter"), ("Esc", "k_esc"),
         ("Ctrl+L", "k_clear"), ("Ctrl+C", "k_stop"), ("Ctrl+T / Ctrl+W", "k_tabs"), ("Ctrl+PgUp / Ctrl+PgDn", "k_tab_step")]


def listing():
    """(keys, text key) as shown to the user; the nine page shortcuts become one line."""
    out = [("Ctrl+1 … Ctrl+9", key) if action == "page:1" else (keys, key)
           for action, _, keys, key in SHORTCUTS if action == "page:1" or not action.startswith("page:")]
    return out + LOCAL
