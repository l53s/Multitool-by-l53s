"""The l53s app shell: window, sidebar, status bar, boot screen and settings. Subclass BrandApp for a new tool."""
import ctypes
import random
import time
import tkinter as tk
import webbrowser
from pathlib import Path

import customtkinter as ctk

from . import brand, i18n, widgets
from .brand import C, BG, PANEL, MUTED
from .i18n import t
from .widgets import font, button, label, ScrollFrame

HERE = Path(__file__).parent
BLANK_ICON = str(HERE / "blank.ico")

LOGO = """\
██╗     ███████╗██████╗ ███████╗
██║     ██╔════╝╚════██╗██╔════╝
██║     ███████╗ █████╔╝███████╗
██║     ╚════██║ ╚═══██╗╚════██║
███████╗███████║██████╔╝███████║
╚══════╝╚══════╝╚═════╝ ╚══════╝"""

RAIN = "01アイウエオカキクケコサシスセソタチツテト0123456789ABCDEF<>/$#"


def _win32(func, restype, *argtypes):
    func.restype, func.argtypes = restype, argtypes
    return func


class BrandApp(ctk.CTk):
    NAME = "TOOL"          # shown in the sidebar and title bar
    VERSION = "1.0"
    ICON = None            # path to an .ico for the taskbar
    WEBSITE = None         # project page, e.g. a GitHub repo: adds an update button
    PAGES = []             # list of widgets.Page subclasses

    def __init__(self):
        i18n.load()
        brand.load()
        widgets._tool["name"] = self.NAME.lower()
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"l53s.{self.NAME.lower()}")
        except Exception:
            pass
        super().__init__()
        brand.apply()
        self.configure(fg_color=BG)
        if self.ICON:
            self.iconbitmap(self.ICON)
            for ms in (300, 1000, 2500):
                self.after(ms, self._taskbar_only_icon)
        self.title(f"l53s // {self.NAME}")
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.settings_win = None
        self.build(0)
        if brand.settings["boot"]:
            Splash(self)

    # Taskbar: big icon from the .ico (set on the window and its class). Title bar: empty small icon.
    def _taskbar_only_icon(self):
        try:
            u32 = ctypes.windll.user32
            load = _win32(u32.LoadImageW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p,
                          ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
            send = _win32(u32.SendMessageW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                          ctypes.c_size_t, ctypes.c_void_p)
            set_class = _win32(u32.SetClassLongPtrW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
            hwnd = int(self.wm_frame(), 16)
            big = load(None, self.ICON, 1, 0, 0, 0x10 | 0x40)       # LR_LOADFROMFILE | LR_DEFAULTSIZE
            small = load(None, BLANK_ICON, 1, 16, 16, 0x10)
            send(hwnd, 0x80, 1, big)                                  # WM_SETICON, ICON_BIG
            send(hwnd, 0x80, 0, small)                                # WM_SETICON, ICON_SMALL
            set_class(hwnd, -14, big)                                 # GCLP_HICON
            set_class(hwnd, -34, small)                               # GCLP_HICONSM
        except Exception:
            pass

    def status_items(self):
        """Override to show tool specific values in the status bar."""
        return []

    # ── layout ──
    def build(self, page):
        for w in self.winfo_children():
            if w is not self.settings_win and not isinstance(w, Splash):
                w.destroy()

        side = ctk.CTkFrame(self, width=250, corner_radius=0, fg_color=PANEL, border_width=0)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=C.dim).grid(row=0, column=0, sticky="nse")

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(26, 0))
        label(head, self.NAME, color=C.accent, size=26, bold=True).pack(anchor="w")
        line = ctk.CTkFrame(head, fg_color="transparent")
        line.pack(anchor="w")
        label(line, "by l53s", size=14, bold=True).pack(side="left")
        self.cursor = label(line, "█", color=C.accent, size=14)
        self.cursor.pack(side="left", padx=(4, 0))
        label(head, f"v{self.VERSION}  //  {len(self.PAGES)} modules", muted=True, size=11).pack(anchor="w", pady=(2, 0))
        ctk.CTkFrame(side, height=1, corner_radius=0, fg_color=C.dim).pack(fill="x", padx=16, pady=(18, 8))

        button(side, t("settings"), self.open_settings, kind="ghost", height=34).pack(side="bottom", fill="x", padx=16, pady=(8, 18))
        if self.WEBSITE:
            button(side, t("updates"), self.open_website, height=34).pack(side="bottom", fill="x", padx=16, pady=(8, 0))
        menu = ctk.CTkOptionMenu(side, values=i18n.NAMES, command=self.change_lang, height=32, font=font(12))
        menu.set(i18n.NAMES[i18n.current])
        menu.pack(side="bottom", fill="x", padx=16)
        label(side, f"// {t('language').lower()}", muted=True, size=11).pack(side="bottom", anchor="w", padx=18, pady=(0, 2))

        nav = ScrollFrame(side, fg_color="transparent", corner_radius=0)
        nav.pack(fill="both", expand=True, padx=(6, 0))
        if not hasattr(self, "_collapsed"):
            self._collapsed = {}
        self.buttons = [None] * len(self.PAGES)
        self._group_boxes = {}
        self._group_headers = {}

        # Grouped, collapsible nav when pages declare a `category`; flat numbered list otherwise.
        grouped = any(getattr(pc, "category", None) for pc in self.PAGES)
        if grouped:
            order, members = [], {}
            for i, pc in enumerate(self.PAGES):
                cat = getattr(pc, "category", "misc")
                if cat not in members:
                    members[cat] = []
                    order.append(cat)
                members[cat].append(i)
            for cat in order:
                header = ctk.CTkButton(nav, text="", anchor="w", height=26, corner_radius=0, border_width=0,
                                       fg_color="transparent", hover_color=C.tint, text_color=C.accent,
                                       font=font(11, "bold"), command=lambda c=cat: self._toggle_group(c))
                header.pack(fill="x", padx=(6, 8), pady=(10, 2))
                box = ctk.CTkFrame(nav, fg_color="transparent")
                box.pack(fill="x", after=header)
                self._group_headers[cat], self._group_boxes[cat] = header, box
                for i in members[cat]:
                    b = ctk.CTkButton(box, text="", anchor="w", height=34, corner_radius=0, border_width=0,
                                      fg_color="transparent", hover_color=C.tint, text_color=MUTED, font=font(13),
                                      command=lambda i=i: self.show(i))
                    b.pack(fill="x", padx=(18, 8), pady=1)
                    b.name = t(self.PAGES[i].key).lower().replace(" ", "_")
                    self.buttons[i] = b
                self._set_group(cat)
        else:
            for i, page_cls in enumerate(self.PAGES):
                b = ctk.CTkButton(nav, text="", anchor="w", height=36, corner_radius=0, border_width=0,
                                  fg_color="transparent", hover_color=C.tint, text_color=MUTED, font=font(13),
                                  command=lambda i=i: self.show(i))
                b.pack(fill="x", padx=(4, 8), pady=1)
                b.name = f"{i + 1:02d}  {t(page_cls.key).lower().replace(' ', '_')}"
                self.buttons[i] = b

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=32, pady=(24, 12))

        bar = ctk.CTkFrame(self, height=28, corner_radius=0, fg_color=PANEL, border_width=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        ctk.CTkFrame(bar, height=1, corner_radius=0, fg_color=C.dim).pack(fill="x", side="top")
        self.status_left = label(bar, "", color=C.accent, size=11)
        self.status_left.pack(side="left", padx=14)
        self.status_right = label(bar, "", muted=True, size=11)
        self.status_right.pack(side="right", padx=14)

        self.pages, self.current = {}, None
        self.show(page)
        self._tick()

    def _tick(self):
        if not self.status_left.winfo_exists():
            return
        blink = int(time.time() * 2) % 2 == 0
        self.cursor.configure(text_color=C.accent if blink else PANEL)
        self.status_left.configure(text=f"{'●' if blink else '○'} {t('online')}   │   " +
                                   "   │   ".join(self.status_items()))
        self.status_right.configure(text=f"l53s // {self.NAME.lower()}   │   {time.strftime('%H:%M:%S')}")
        self.after(500, self._tick)

    def _set_group(self, cat):
        collapsed = self._collapsed.get(cat, False)
        self._group_headers[cat].configure(text=f"{'▸' if collapsed else '▾'} {t('cat_' + cat).upper()}")
        box = self._group_boxes[cat]
        if collapsed:
            box.pack_forget()
        else:
            box.pack(fill="x", after=self._group_headers[cat])

    def _toggle_group(self, cat):
        self._collapsed[cat] = not self._collapsed.get(cat, False)
        self._set_group(cat)

    def show(self, i):
        cat = getattr(self.PAGES[i], "category", None)
        if cat and cat in self._group_boxes and self._collapsed.get(cat):
            self._collapsed[cat] = False
            self._set_group(cat)
        if self.current is not None:
            self.pages[self.current].pack_forget()
            old = self.buttons[self.current]
            old.configure(fg_color="transparent", text_color=MUTED, text=f"  {old.name}")
        if i not in self.pages:
            self.pages[i] = self.PAGES[i](self.content)
        self.pages[i].pack(fill="both", expand=True)
        b = self.buttons[i]
        b.configure(fg_color=C.tint, text_color=C.accent, text=f"▌ {b.name}")
        for j, other in enumerate(self.buttons):
            if j != i:
                other.configure(text=f"  {other.name}")
        self.current = i

    def open_website(self):
        webbrowser.open(self.WEBSITE.rstrip("/") + "/releases/latest")

    def change_lang(self, name):
        i18n.set_lang(i18n.NAMES.index(name))
        self.build(self.current)
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.draw()

    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            return self.settings_win.bring_up()
        self.settings_win = SettingsWindow(self)

    def restyle(self):
        brand.save()
        brand.apply()
        self.build(self.current)
        self.settings_win.draw()
        for ms in (150, 400):
            self.settings_win.after(ms, self.settings_win.bring_up)


class Splash(tk.Canvas):
    """Matrix rain with the l53s name. Click to skip."""

    def __init__(self, app):
        super().__init__(app, bg=BG, highlightthickness=0, cursor="hand2")
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self)
        self.bind("<Button-1>", lambda e: self.finish())
        self.app = app
        self.family = brand.family()
        self.start = time.time()
        self.drops = None
        self.items = []
        self.after(30, self.frame)

    def frame(self):
        if not self.winfo_exists():
            return
        w, h = max(self.winfo_width(), 200), max(self.winfo_height(), 200)
        if self.drops is None:
            self.drops = [random.uniform(-h, 0) for _ in range(w // 16)]
        elapsed = time.time() - self.start
        for item, born in list(self.items):
            age = elapsed - born
            if age > 0.6:
                self.delete(item)
                self.items.remove((item, born))
            elif age > 0.06:
                self.itemconfigure(item, fill=C.dim)
        if elapsed < 2.4:
            for col, y in enumerate(self.drops):
                item = self.create_text(col * 16 + 8, y, text=random.choice(RAIN), fill=C.accent,
                                        font=(self.family, 12), tags="rain")
                self.items.append((item, elapsed))
                self.drops[col] = y + 18 if y < h else random.uniform(-200, 0)
        self.delete("fg")
        if elapsed > 0.5:
            rows = LOGO.splitlines()
            shown = rows[:min(len(rows), int((elapsed - 0.5) * 14) + 1)]
            box_w, box_h = 440, 170
            x0, y0 = (w - box_w) / 2, (h - box_h) / 2
            self.create_rectangle(x0, y0, x0 + box_w, y0 + box_h, fill=BG, outline=C.accent, tags="fg")
            self.create_text(w / 2, y0 + 30, text="\n".join(shown), anchor="n", fill=C.accent,
                             font=(self.family, 13, "bold"), justify="left", tags="fg")
        if elapsed > 2.9:
            return self.finish()
        self.after(40, self.frame)

    def finish(self):
        if self.winfo_exists():
            self.destroy()


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.resizable(False, False)
        self.transient(app)
        self.iconbitmap(BLANK_ICON)
        self.draw()
        self.after(150, self.bring_up)

    def bring_up(self):
        if self.winfo_exists():
            self.deiconify()
            self.lift()
            self.focus_force()

    def draw(self):
        for w in self.winfo_children():
            w.destroy()
        self.configure(fg_color=BG)
        self.title(f"l53s // {t('settings')}")
        s = brand.settings
        box = ctk.CTkFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=26, pady=22)

        label(box, f"> {t('settings').upper()}", color=C.accent, size=22, bold=True).pack(anchor="w")
        ctk.CTkFrame(box, height=1, corner_radius=0, fg_color=C.dim).pack(fill="x", pady=(8, 4))

        def heading(key):
            label(box, f"// {t(key).lower()}", muted=True, size=12).pack(anchor="w", pady=(16, 6))

        heading("scheme")
        grid = ctk.CTkFrame(box, fg_color="transparent")
        grid.pack(anchor="w")
        for i, (name, sc) in enumerate(brand.SCHEMES.items()):
            chosen = name == s["scheme"]
            ctk.CTkButton(grid, text=("▌ " if chosen else "  ") + t(f"c_{name}"), width=150, height=34, anchor="w",
                          fg_color=sc["tint"], hover_color=sc["hover"], text_color=sc["accent"],
                          border_color=sc["accent"] if chosen else sc["dim"], border_width=2 if chosen else 1,
                          font=font(13, "bold"), command=lambda n=name: self.set("scheme", n)
                          ).grid(row=i // 2, column=i % 2, padx=(0, 8), pady=4, sticky="w")

        heading("fontl")
        fonts = brand.available_fonts()
        menu = ctk.CTkOptionMenu(box, values=fonts, width=240, height=34, command=lambda v: self.set("font", v))
        menu.set(brand.family())
        menu.pack(anchor="w")

        heading("size")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        value = label(row, f"{s['scale']}%", color=C.accent, width=60)
        slider = ctk.CTkSlider(row, from_=brand.SCALE_MIN, to=brand.SCALE_MAX, number_of_steps=7, width=240,
                               command=lambda v: value.configure(text=f"{int(v)}%"))
        slider.set(s["scale"])
        slider.bind("<ButtonRelease-1>", lambda e: self.set("scale", int(slider.get())))
        slider.pack(side="left")
        value.pack(side="left", padx=(10, 0))

        heading("boot")
        switch = ctk.CTkSwitch(box, text="", command=lambda: self.set("boot", bool(switch.get())))
        if s["boot"]:
            switch.select()
        switch.pack(anchor="w")

        button(box, t("reset"), self.reset, kind="ghost").pack(anchor="w", pady=(26, 0))
        self.box = box
        self._fit()
        self.after(250, self._fit)

    def _fit(self):
        if self.winfo_exists():
            self.update_idletasks()
            tk.Toplevel.geometry(self, f"{self.box.winfo_reqwidth() + 60}x{self.box.winfo_reqheight() + 50}")

    def set(self, key, value):
        if brand.settings[key] != value:
            brand.settings[key] = value
            self.app.restyle()

    def reset(self):
        brand.reset()
        self.app.restyle()
