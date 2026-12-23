# l53s_ui – the l53s look

Shared design kit for all l53s tools: terminal style, neon color schemes, monospace font,
boot screen, sidebar, status bar, settings and four languages.
Copy the `l53s_ui` folder next to a new tool and every tool looks the same.
Color scheme, font, size and language are stored once in `%APPDATA%\l53s\`
and apply to all l53s tools. What belongs to one tool only (favorites, shortcuts, update check)
is in its own `<tool>_settings.json`, available as `app.tool_settings`.

`l53s_ui.storage` (paths, `atomic_write`), `l53s_ui.jobs` (the thread queue), `colors`, `motion`, `tokens`, `errors`, `keys`, `winapi` and `l53s_ui.i18n` (texts) need no customtkinter, so
logic modules can use them and stay testable without a GUI.

## A new tool in 20 lines

```python
import customtkinter as ctk
from l53s_ui import BrandApp, Page, button, register, t

register({
    "hello":   ("Hello", "Hallo", "Hola", "Bonjour"),
    "d_hello": ("my first module", "mein erstes Modul", "mi primer módulo", "mon premier module"),
})

class HelloPage(Page):
    key = "hello"                      # title = t("hello"), subtitle = t("d_hello")

    def build(self):
        panel = self.panel()
        button(panel, "run", self.run).pack(padx=16, pady=14, anchor="w")
        self.term = self.terminal()

    def run(self):
        self.term.run("hello --world")
        self.term.ok("it works")

class MyTool(BrandApp):
    NAME = "MYTOOL"
    VERSION = "1.0"
    ICON = "icon.ico"                  # optional, shown in the taskbar only
    PAGES = [HelloPage]

MyTool().mainloop()
```

## Building blocks

| Name | What it does |
|---|---|
| `Page` | one sidebar module; `panel()`, `row()`, `folder_row()`, `terminal()`, `confirm()` |
| `bg(work, done, *buttons, busy=, cancel=, always=, failed=, cancelled=)` | runs `work()` in a thread, then the callbacks in the main thread; on `Page` and `BrandApp`. Inside `work()` use `self.post(func, …)` for progress, never `after()` |
| `action_row(primary, secondary, danger)`, `empty_state(widget, key)` | the standard page anatomy: actions in a fixed order, a hint until there is output |
| `self.toast(text, kind)`, `widgets.ask(app, title, text)` | messages and questions in the look of the app |
| `widgets.tooltip`, `widgets.copyable`, `widgets.auto_wrap` | explain an icon, copy on click, wrap a label to its container |
| `app.anim.animate(key, ms, easing, on_frame)` | the only way to animate; one animation per key, respects the motion setting |
| `button(parent, text, cmd, kind)` | `[ TEXT ]` button, kind = `primary`, `ghost` or `danger` |
| `label`, `section` | text and `── HEADING` labels |
| `Terminal` | output box: `run(cmd)`, `ok()`, `info()`, `warn()`, `err()`, `out()` |
| `Meter` | label + bar that turns yellow / red when full |
| `ScrollFrame` | scroll area for a few widgets; the scrollbar only appears when needed. One jump per step, then everything is painted |
| `CanvasList` | long lists on one surface: `row_height()`, `draw_row()`, `row_selectable()`, `row_key()`; only the visible rows exist |
| `CardCanvas`, `TextView` | cards with facts and bars, and long texts with headings to open and close |
| `paint_now(widget)` | paints everything in the widget before it returns |
| `BrandApp.WEBSITE` | project URL, adds a "check for updates" button that opens `<url>/releases/latest` |
| `BrandApp.status_items()` | override to show live values in the status bar |

## Design rules

- Dark background by default, one accent color per scheme, optional light mode.
- Monospace font everywhere.
- Square corners, thin 1 px accent borders.
- Titles: `> TITLE_IN_CAPS`, subtitles and hints: `// lower case comment`.
- Messages: `[+]` success, `[*]` info, `[!]` warning, `[-]` error.
- Users can only pick from the tested schemes, fonts and sizes, so a tool can't become unreadable.
