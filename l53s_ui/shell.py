"""The l53s app shell: window, sidebar, status bar, boot screen and in-menu settings."""
import ctypes
import random
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from . import brand, i18n, widgets
from .brand import C
from .i18n import t
from .storage import ToolSettings
from .widgets import font, button, label, page_title, ScrollFrame, UiJobs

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


class BrandApp(UiJobs, ctk.CTk):
    NAME = "TOOL"          # shown in the sidebar and title bar
    VERSION = "1.0"
    ICON = None            # path to an .ico for the taskbar
    WEBSITE = None         # project page, e.g. a GitHub repo
    PAGES = []             # list of widgets.Page subclasses
    MIGRATE_SETTINGS = False   # True: take over tool settings that were once in the shared settings.json

    def __init__(self):
        i18n.load()
        brand.load()
        self.load_tool_settings()
        widgets._tool["name"] = self.NAME.lower()
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"l53s.{self.NAME.lower()}")
        except Exception:
            pass
        super().__init__()
        self._ui_init()
        self._update_running = False
        brand.apply()
        self.configure(fg_color=C.bg)
        if self.ICON:
            self.iconbitmap(self.ICON)
            for ms in (300, 1000, 2500):
                self.after(ms, self._taskbar_only_icon)
        self.title(f"l53s // {self.NAME}")
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._overlay = None
        self.build(0)
        if brand.settings["boot"]:
            Splash(self)
        if hasattr(self, "check_update") and self.tool_settings["startup_update_check"]:
            self.after(1500, self._startup_update)

    def load_tool_settings(self):
        """(Re)load the settings only this tool has: favorites, shortcuts, update check."""
        self.tool_settings = ToolSettings(self.NAME)
        self.tool_settings.load(migrate=self.MIGRATE_SETTINGS)

    # Taskbar: big icon from the .ico; title bar: empty small icon.
    def _taskbar_only_icon(self):
        try:
            u32 = ctypes.windll.user32
            load = _win32(u32.LoadImageW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p,
                          ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
            send = _win32(u32.SendMessageW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                          ctypes.c_size_t, ctypes.c_void_p)
            set_class = _win32(u32.SetClassLongPtrW, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
            hwnd = int(self.wm_frame(), 16)
            big = load(None, self.ICON, 1, 0, 0, 0x10 | 0x40)
            small = load(None, BLANK_ICON, 1, 16, 16, 0x10)
            send(hwnd, 0x80, 1, big)
            send(hwnd, 0x80, 0, small)
            set_class(hwnd, -14, big)
            set_class(hwnd, -34, small)
        except Exception:
            pass

    def status_items(self):
        """Override to show tool specific values in the status bar."""
        return []

    # ── layout ──
    def build(self, current):
        self.configure(fg_color=C.bg)
        for w in self.winfo_children():
            if w is not self._overlay and not isinstance(w, Splash):
                w.destroy()

        side = ctk.CTkFrame(self, width=250, corner_radius=0, fg_color=C.panel, border_width=0)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=C.line).grid(row=0, column=0, sticky="nse")

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(26, 0))
        titlerow = ctk.CTkFrame(head, fg_color="transparent")
        titlerow.pack(anchor="w", fill="x")
        label(titlerow, self.NAME, color=C.accent, size=26, bold=True).pack(side="left")
        self.bell_btn = ctk.CTkButton(titlerow, text="🔔", width=30, height=30, corner_radius=2,
                                      fg_color="transparent", hover_color=C.tint, text_color=C.muted,
                                      font=font(15), command=self.show_whatsnew)
        self.bell_btn.pack(side="left", padx=(8, 0), pady=(4, 0))
        line = ctk.CTkFrame(head, fg_color="transparent")
        line.pack(anchor="w")
        label(line, "by l53s", size=14, bold=True).pack(side="left")
        self.cursor = label(line, "█", color=C.accent, size=14)
        self.cursor.pack(side="left", padx=(4, 0))
        label(head, f"v{self.VERSION}  //  {t('modules_n', len(self.PAGES))}", muted=True, size=11).pack(anchor="w", pady=(2, 0))
        ctk.CTkFrame(side, height=1, corner_radius=0, fg_color=C.line).pack(fill="x", padx=16, pady=(18, 8))

        self.search_entry = ctk.CTkEntry(side, height=30, corner_radius=2, border_width=1,
                                         border_color=C.line, fg_color=C.term, font=font(12),
                                         placeholder_text=t("search_modules"))
        self.search_entry.pack(fill="x", padx=16, pady=(0, 8))
        self.search_entry.bind("<KeyRelease>", self._filter_nav)

        self.settings_btn = ctk.CTkButton(side, text=f"[ {t('settings').upper()} ]", command=self.show_settings,
                                          font=font(13, "bold"), height=34, corner_radius=2, border_width=1,
                                          fg_color=C.panel2, hover_color=C.tint, border_color=C.muted, text_color=C.text)
        self.settings_btn.pack(side="bottom", fill="x", padx=16, pady=(8, 18))

        nav = ScrollFrame(side, fg_color="transparent", corner_radius=0)
        nav.pack(fill="both", expand=True, padx=(6, 0))
        self._nav = nav
        if not hasattr(self, "_collapsed"):
            self._collapsed = {}
        self.favorites = set(self.tool_settings["favorites"])
        self.buttons = [None] * len(self.PAGES)
        self._group_boxes = {}
        self._group_headers = {}
        self._group_order = []
        self._cat_members = {}
        self._fav_buttons = {}
        self._fav_header = self._fav_box = None

        # Grouped, collapsible nav when pages declare a `category`; flat list otherwise.
        grouped = any(getattr(pc, "category", None) for pc in self.PAGES)
        if grouped:
            order, members = [], {}
            for i, pc in enumerate(self.PAGES):
                cat = getattr(pc, "category", "misc")
                if cat not in members:
                    members[cat] = []
                    order.append(cat)
                members[cat].append(i)
            self._cat_members = members
            self._group_order = order

            # the favorites live in their own frame that is always packed first, so they can
            # be redrawn whatever the module search currently hides below
            self._fav_wrap = ctk.CTkFrame(nav, fg_color="transparent", height=1)
            self._fav_wrap.pack(fill="x")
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
                                      fg_color="transparent", hover_color=C.tint, text_color=C.muted, font=font(13),
                                      command=lambda i=i: self.show(i))
                    b.pack(fill="x", padx=(18, 8), pady=1)
                    b.name = page_title(self.PAGES[i]).lower().replace(" ", "_")
                    b.configure(text=f"  {b.name}")
                    self.buttons[i] = b
                self._set_group(cat)
            self._render_favorites()
        else:
            for i, page_cls in enumerate(self.PAGES):
                b = ctk.CTkButton(nav, text="", anchor="w", height=36, corner_radius=0, border_width=0,
                                  fg_color="transparent", hover_color=C.tint, text_color=C.muted, font=font(13),
                                  command=lambda i=i: self.show(i))
                b.pack(fill="x", padx=(4, 8), pady=1)
                b.name = f"{i + 1:02d}  {page_title(page_cls).lower().replace(' ', '_')}"
                b.configure(text=f"  {b.name}")
                self.buttons[i] = b

        # content area: an optional update banner sits in its own strip ABOVE the page,
        # so it is always visible and never covered by a page placed over the content.
        self.contentwrap = ctk.CTkFrame(self, fg_color="transparent")
        self.contentwrap.grid(row=0, column=1, sticky="nsew", padx=32, pady=(24, 12))
        self._banner_host = ctk.CTkFrame(self.contentwrap, fg_color="transparent")
        # packed only while a banner is shown: an empty CTkFrame would still take 200 px
        self.content = ctk.CTkFrame(self.contentwrap, fg_color="transparent")
        self.content.pack(fill="both", expand=True)
        self._update_banner = None

        bar = ctk.CTkFrame(self, height=28, corner_radius=0, fg_color=C.panel, border_width=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        ctk.CTkFrame(bar, height=1, corner_radius=0, fg_color=C.line).pack(fill="x", side="top")
        self.status_left = label(bar, "", color=C.accent, size=11)
        self.status_left.pack(side="left", padx=14)
        self.status_right = label(bar, "", muted=True, size=11)
        self.status_right.pack(side="right", padx=14)

        self.pages, self.current, self._settings_view, self._whatsnew_view = {}, None, None, None
        if current == "settings":
            self.show_settings()
        elif current == "whatsnew":
            self.show_whatsnew()
        else:
            self.show(current if isinstance(current, int) else 0)
        if self._overlay is not None and self._overlay.winfo_exists():
            self._overlay.tkraise()
        # one status-bar ticker only: cancel any ticker from a previous build() so
        # applying settings or starring a module doesn't stack extra loops
        if getattr(self, "_tick_job", None) is not None:
            try:
                self.after_cancel(self._tick_job)
            except tk.TclError:
                pass
        self._tick_job = None
        self._tick()
        # keep the update banner visible across rebuilds until it is dismissed
        info = getattr(self, "_update_info", None)
        if info and info.get("available") and not getattr(self, "_update_dismissed", False):
            self.notify_update(info.get("latest", ""))

    def _tick(self):
        if not self.status_left.winfo_exists():
            return
        blink = int(time.time() * 2) % 2 == 0
        self.cursor.configure(text_color=C.accent if blink else C.panel)
        self.status_left.configure(text=f"{'●' if blink else '○'} {t('online')}   │   " +
                                   "   │   ".join(self.status_items()))
        self.status_right.configure(text=f"l53s // {self.NAME.lower()}   │   {time.strftime('%H:%M:%S')}")
        self._tick_job = self.after(500, self._tick)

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

    def _render_favorites(self):
        """(Re)fill only the Favorites frame at the top of the nav, leaving every page —
        and any running terminal session or scan on it — untouched."""
        for w in self._fav_wrap.winfo_children():
            w.destroy()
        self._fav_header = self._fav_box = None
        self._fav_buttons = {}
        fav_indices = [i for i, pc in enumerate(self.PAGES) if pc.key in self.favorites]
        if fav_indices:
            self._fav_header = label(self._fav_wrap, f"★ {t('favorites').upper()}", color=C.accent,
                                     size=11, bold=True, anchor="w")
            self._fav_box = ctk.CTkFrame(self._fav_wrap, fg_color="transparent")
        for i in fav_indices:
            fb = ctk.CTkButton(self._fav_box, text="", anchor="w", height=34, corner_radius=0, border_width=0,
                               fg_color="transparent", hover_color=C.tint, text_color=C.muted, font=font(13),
                               command=lambda i=i: self.show(i))
            fb.name = page_title(self.PAGES[i]).lower().replace(" ", "_")
            fb.configure(text=f"  {fb.name}")
            self._fav_buttons[i] = fb
        cur = getattr(self, "current", None)       # may run during build(), before current is set
        if isinstance(cur, int) and cur in self._fav_buttons:
            fb = self._fav_buttons[cur]
            fb.configure(fg_color=C.tint, text_color=C.accent, text=f"▌ {fb.name}")
        self._filter_favorites()

    def _filter_favorites(self):
        """Show the favorites that match the module search, and the heading only with them."""
        q = self.search_entry.get().lower().strip()
        shown = [fb for fb in self._fav_buttons.values() if q in fb.name]
        for w in (self._fav_header, self._fav_box, *self._fav_buttons.values()):
            if w is not None:
                w.pack_forget()
        if not shown:
            self._fav_wrap.configure(height=1)     # an emptied frame would keep its old height
            return
        self._fav_header.pack(fill="x", padx=(12, 8), pady=(10, 2), anchor="w")
        self._fav_box.pack(fill="x")
        for fb in shown:
            fb.pack(fill="x", padx=(18, 8), pady=1)

    def toggle_favorite(self, key):
        """Star / unstar a module (called from the star in a page header). Persists and
        refreshes just the Favorites section — never rebuilds the whole UI, so the
        current page keeps its state."""
        favs = set(self.favorites)
        favs.discard(key) if key in favs else favs.add(key)
        self.favorites = favs
        self.tool_settings["favorites"] = sorted(favs)
        saved = self.tool_settings.save()
        if getattr(self, "_group_boxes", None):
            self._render_favorites()
        else:
            self.build(self.current)
        page = self.pages.get(self.current) if isinstance(self.current, int) else None
        if page is not None and hasattr(page, "set_fav_star"):
            page.set_fav_star(page.key in self.favorites)
        if not saved:
            messagebox.showerror("l53s", t("save_fail"))

    def _filter_nav(self, *_):
        """Filter the module list by the sidebar search box."""
        q = self.search_entry.get().lower().strip() if hasattr(self, "search_entry") else ""
        if not self._group_boxes:
            for b in self.buttons:
                if b is not None:
                    b.pack_forget()
            for b in self.buttons:
                if b is not None and (not q or q in b.name):
                    b.pack(fill="x", padx=(4, 8), pady=1)
            return
        self._filter_favorites()
        for cat, box in self._group_boxes.items():
            header, members = self._group_headers[cat], self._cat_members.get(cat, [])
            if not q:
                header.pack(fill="x", padx=(6, 8), pady=(10, 2))
                for i in members:
                    self.buttons[i].pack_forget()
                for i in members:
                    self.buttons[i].pack(fill="x", padx=(18, 8), pady=1)
                self._set_group(cat)
                continue
            matches = [i for i in members if q in self.buttons[i].name]
            if matches:
                header.pack(fill="x", padx=(6, 8), pady=(10, 2))
                box.pack(fill="x", after=header)
                for i in members:
                    self.buttons[i].pack_forget()
                for i in matches:
                    self.buttons[i].pack(fill="x", padx=(18, 8), pady=1)
            else:
                box.pack_forget()
                header.pack_forget()

    def _deselect_current(self):
        """Un-highlight whatever is shown (a module page, settings or what's-new)."""
        if self.current == "settings":
            if self._settings_view is not None:
                self._settings_view.place_forget()
            self.settings_btn.configure(fg_color=C.panel2, text_color=C.text)
        elif self.current == "whatsnew":
            if self._whatsnew_view is not None:
                self._whatsnew_view.place_forget()
            self.bell_btn.configure(fg_color="transparent", text_color=C.muted)
        elif isinstance(self.current, int):
            self.pages[self.current].place_forget()
            b = self.buttons[self.current]
            b.configure(fg_color="transparent", text_color=C.muted, text=f"  {b.name}")
            fb = self._fav_buttons.get(self.current)
            if fb is not None and fb.winfo_exists():
                fb.configure(fg_color="transparent", text_color=C.muted, text=f"  {fb.name}")

    def show(self, i):
        cat = getattr(self.PAGES[i], "category", None)
        if cat and cat in self._group_boxes and self._collapsed.get(cat):
            self._collapsed[cat] = False
            self._set_group(cat)
        self._deselect_current()
        if i not in self.pages:
            self.pages[i] = self.PAGES[i](self.content)
        self._reveal_content(self.pages[i])
        b = self.buttons[i]
        b.configure(fg_color=C.tint, text_color=C.accent, text=f"▌ {b.name}")
        for j, other in enumerate(self.buttons):
            if j != i:
                other.configure(text=f"  {other.name}")
        fb = self._fav_buttons.get(i)
        if fb is not None and fb.winfo_exists():
            fb.configure(fg_color=C.tint, text_color=C.accent, text=f"▌ {fb.name}")
        for j, ofb in self._fav_buttons.items():
            if j != i and ofb.winfo_exists():
                ofb.configure(fg_color="transparent", text_color=C.muted, text=f"  {ofb.name}")
        self.current = i
        self._animate_nav(b)

    def _reveal_content(self, w):
        """Place a page/settings view filling the content area and slide it in smoothly."""
        w.place(relx=0, rely=0, relwidth=1, relheight=1)
        w.lift()
        self._anim_token = getattr(self, "_anim_token", 0) + 1
        self._animate_in(w, self._anim_token, 0)

    def _animate_in(self, w, token, step):
        """Short ease-out slide-in from a small offset, so every menu switch feels smooth."""
        if token != getattr(self, "_anim_token", None) or not w.winfo_exists():
            return
        steps = 7
        t = step / steps
        eased = 1 - (1 - t) ** 3          # ease-out cubic
        w.place_configure(relx=(1 - eased) * 0.035)
        if step < steps:
            self.after(13, lambda: self._animate_in(w, token, step + 1))
        else:
            w.place_configure(relx=0)

    def _animate_nav(self, btn, step=0):
        """A short highlight pulse when a nav item becomes active."""
        steps = 6
        if not btn.winfo_exists() or not isinstance(self.current, int) or self.buttons[self.current] is not btn:
            return
        btn.configure(fg_color=brand.mix(C.hover, C.tint, step / steps))
        if step < steps:
            self.after(16, lambda: self._animate_nav(btn, step + 1))

    # ── what's-new view (bell) — only the changes of the running version ──
    def show_whatsnew(self):
        if self.current == "whatsnew":
            return
        self._deselect_current()
        if self._whatsnew_view is not None and self._whatsnew_view.winfo_exists():
            self._whatsnew_view.destroy()
        self._whatsnew_view = self._render_whatsnew(self.content)
        self._reveal_content(self._whatsnew_view)
        self.bell_btn.configure(fg_color=C.tint, text_color=C.accent)
        self.current = "whatsnew"

    def _render_whatsnew(self, parent):
        container = ctk.CTkFrame(parent, fg_color="transparent")
        head = ctk.CTkFrame(container, fg_color="transparent")
        head.pack(fill="x", pady=(0, 14))
        label(head, f"> {t('whatsnew').upper()}", color=C.accent, size=22, bold=True).pack(anchor="w")
        label(head, f"// {t('wn_sub2')}", muted=True, size=12).pack(anchor="w", pady=(2, 0))
        box = ScrollFrame(container, fg_color="transparent")
        box.pack(fill="both", expand=True)
        versions = [("v1.4", "cl_v14"), ("v1.3", "cl_v13"),
                    ("v1.2", "cl_v12"), ("v1.1", "cl_v11"), ("v1.0", "cl_v10")]
        if not hasattr(self, "_wn_open"):
            self._wn_open = {"v" + self.VERSION}      # only current version expanded by default
        self._wn_sections = {}
        for ver, key in versions:
            cur = (ver == "v" + self.VERSION)
            sec = ctk.CTkFrame(box, fg_color=C.panel, corner_radius=4, border_width=1, border_color=C.line)
            sec.pack(fill="x", pady=(0, 8))
            hdr = ctk.CTkButton(sec, text="", anchor="w", height=42, corner_radius=0, border_width=0,
                                fg_color="transparent", hover_color=C.tint,
                                text_color=C.accent if cur else C.text, font=font(15, "bold"),
                                command=lambda v=ver: self._wn_toggle(v))
            hdr.pack(fill="x")
            body = ctk.CTkFrame(sec, fg_color="transparent")
            for ln in t(key).split("\n"):
                if not ln.strip():
                    continue
                row = ctk.CTkFrame(body, fg_color="transparent")
                row.pack(fill="x", padx=18, pady=3)
                if ln.lstrip().startswith("-"):
                    label(row, "▸", color=C.accent, size=12, bold=True).pack(side="left", anchor="n", padx=(0, 8))
                    label(row, ln.lstrip()[1:].strip(), size=13, color=C.muted,
                          wraplength=720, justify="left", anchor="w").pack(side="left", anchor="w")
                else:
                    label(row, ln.strip(), size=14, color=C.text, bold=True,
                          wraplength=740, justify="left", anchor="w").pack(side="left", anchor="w")
            self._wn_sections[ver] = (hdr, body, cur)
            self._wn_set(ver)
        return container

    def _wn_set(self, ver):
        hdr, body, cur = self._wn_sections[ver]
        open_ = (ver in self._wn_open)
        marker = f"  ({t('wn_current')})" if cur else ""
        hdr.configure(text=f"  {'▾' if open_ else '▸'}  {ver}{marker}")
        if open_:
            body.pack(fill="x", pady=(0, 10))
        else:
            body.pack_forget()

    def _wn_toggle(self, ver):
        if ver in self._wn_open:
            self._wn_open.discard(ver)
        else:
            self._wn_open.add(ver)
        self._wn_set(ver)

    # ── settings view (in the content area, no separate window) ──
    def show_settings(self):
        if self.current == "settings":
            return
        self._deselect_current()
        if self._settings_view is not None and self._settings_view.winfo_exists():
            self._settings_view.destroy()
        self._settings_view = self._render_settings(self.content)
        self._reveal_content(self._settings_view)
        self.settings_btn.configure(fg_color=C.tint, text_color=C.accent)
        self.current = "settings"

    def _render_settings(self, parent):
        s = brand.settings
        # staged changes: nothing takes effect until Apply is pressed
        self._pending = {"scheme": s["scheme"], "mode": s["mode"], "font": brand.family(),
                         "scale": s["scale"], "boot": s["boot"], "lang": i18n.current,
                         "startup_update_check": self.tool_settings["startup_update_check"]}
        if hasattr(self, "autostart_state") and self.autostart_state() is not None:
            self._pending["autostart"] = self.autostart_state()

        container = ctk.CTkFrame(parent, fg_color="transparent")

        # sticky Apply bar — pinned to the bottom, always visible whatever the scroll height
        barwrap = ctk.CTkFrame(container, fg_color="transparent")
        barwrap.pack(side="bottom", fill="x")
        ctk.CTkFrame(barwrap, height=2, corner_radius=0, fg_color=C.accent).pack(fill="x")
        abar = ctk.CTkFrame(barwrap, fg_color=C.panel, corner_radius=0)
        abar.pack(fill="x")
        ctk.CTkButton(abar, text=f"[ {t('apply').upper()} ]", command=self._apply_pending,
                      fg_color=C.accent, hover_color=C.dim, text_color=C.bg, font=font(15, "bold"),
                      width=240, height=44, corner_radius=2, border_width=0).pack(side="right", padx=(8, 2), pady=12)
        button(abar, t("reset"), self.reset_settings, kind="ghost", width=120, height=44).pack(side="right", pady=12)
        label(abar, f"// {t('apply_hint')}", muted=True, size=11, wraplength=360,
              justify="left").pack(side="left", padx=(2, 10), pady=12)

        # scrollable controls above the bar
        box = ScrollFrame(container, fg_color="transparent")
        box.pack(side="top", fill="both", expand=True)
        label(box, f"> {t('settings').upper()}", color=C.accent, size=24, bold=True).pack(anchor="w")
        label(box, f"// {t('d_settings')}", muted=True, size=13).pack(anchor="w")
        ctk.CTkFrame(box, height=1, corner_radius=0, fg_color=C.line).pack(fill="x", pady=(10, 0))

        def heading(key):
            label(box, f"// {t(key).lower()}", muted=True, size=12).pack(anchor="w", pady=(16, 6))

        heading("language")
        lang = ctk.CTkOptionMenu(box, values=i18n.NAMES, width=240, height=34,
                                 command=lambda v: self._pending.update(lang=i18n.NAMES.index(v)))
        lang.set(i18n.NAMES[i18n.current])
        lang.pack(anchor="w")

        heading("scheme")
        grid = ctk.CTkFrame(box, fg_color="transparent")
        grid.pack(anchor="w")
        self._scheme_chips = {}
        for i, name in enumerate(brand.SCHEMES):
            sc = brand.scheme_display(name)
            b = ctk.CTkButton(grid, width=150, height=34, anchor="w", fg_color=sc["tint"], hover_color=sc["hover"],
                              text_color=sc["accent"], font=font(13, "bold"), command=lambda n=name: self._pick_scheme(n))
            b.grid(row=i // 2, column=i % 2, padx=(0, 8), pady=4, sticky="w")
            b._sc = sc
            self._scheme_chips[name] = b
        self._refresh_chips()

        heading("lightmode")
        mode = ctk.CTkSwitch(box, text="", command=lambda: self._pending.update(mode="light" if mode.get() else "dark"))
        if s["mode"] == "light":
            mode.select()
        mode.pack(anchor="w")

        heading("fontl")
        menu = ctk.CTkOptionMenu(box, values=brand.available_fonts(), width=240, height=34,
                                 command=lambda v: self._pending.update(font=v))
        menu.set(brand.family())
        menu.pack(anchor="w")

        heading("size")
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x")
        value = label(row, f"{s['scale']}%", color=C.accent, width=60)
        slider = ctk.CTkSlider(row, from_=brand.SCALE_MIN, to=brand.SCALE_MAX, number_of_steps=7, width=240,
                               command=lambda v: (value.configure(text=f"{int(v)}%"), self._pending.update(scale=int(v))))
        slider.set(s["scale"])
        slider.pack(side="left")
        value.pack(side="left", padx=(10, 0))

        heading("boot")
        boot = ctk.CTkSwitch(box, text="", command=lambda: self._pending.update(boot=bool(boot.get())))
        if s["boot"]:
            boot.select()
        boot.pack(anchor="w")

        if "autostart" in self._pending:
            heading("autostart")
            asw = ctk.CTkSwitch(box, text="", command=lambda: self._pending.update(autostart=bool(asw.get())))
            if self._pending["autostart"]:
                asw.select()
            asw.pack(anchor="w")

        if hasattr(self, "check_update"):
            heading("updates")
            su = ctk.CTkSwitch(box, text=t("startup_update"), font=font(13),
                               command=lambda: self._pending.update(startup_update_check=bool(su.get())))
            if self._pending["startup_update_check"]:
                su.select()
            su.pack(anchor="w", pady=(0, 10))
            urow = ctk.CTkFrame(box, fg_color="transparent")
            urow.pack(fill="x")
            button(urow, t("check_updates"), self._check_update, kind="ghost").pack(side="left")
            self._upd_now = button(urow, t("update_now"), self._do_update, width=160,
                                   state="disabled" if self._update_running else "normal")
            self._upd_status = label(box, "", muted=True, size=12, wraplength=360, justify="left")
            self._upd_status.pack(anchor="w", pady=(6, 0))
            info = getattr(self, "_update_info", None)
            if info and info.get("available"):
                self._upd_now.pack(side="left", padx=(8, 0))
                self._upd_status.configure(text=t("update_available", info.get("latest", "")))

        if hasattr(self, "uninstall_app"):
            heading("danger_zone")
            button(box, t("uninstall"), self._uninstall, kind="danger").pack(anchor="w", pady=(0, 16))
        return container

    def _pick_scheme(self, name):
        self._pending["scheme"] = name
        self._refresh_chips()

    def _refresh_chips(self):
        for name, b in self._scheme_chips.items():
            chosen = name == self._pending["scheme"]
            b.configure(text=("▌ " if chosen else "  ") + t(f"c_{name}"),
                        border_color=b._sc["accent"] if chosen else b._sc["dim"],
                        border_width=2 if chosen else 1)

    def _apply_pending(self):
        p, saved = self._pending, True
        if p["lang"] != i18n.current:
            saved = i18n.set_lang(p["lang"])
        if "autostart" in p and p["autostart"] != bool(self.autostart_state()):
            try:
                self.set_autostart(p["autostart"])
            except Exception:
                pass
        for k in ("scheme", "mode", "font", "scale", "boot"):
            brand.settings[k] = p[k]
        saved = brand.save() and saved
        if p["startup_update_check"] != self.tool_settings["startup_update_check"]:
            self.tool_settings["startup_update_check"] = p["startup_update_check"]
            saved = self.tool_settings.save() and saved
        if not saved:                      # still applied for this session
            messagebox.showerror("l53s", t("save_fail"))
        self._reload()

    def _check_update(self):
        self._upd_status.configure(text=t("checking"))
        self._upd_now.pack_forget()

        def finish(info):
            self._update_info = info         # kept even if the settings were left meanwhile
            if info.get("available"):
                self._update_dismissed = False
                self.notify_update(info.get("latest", ""))
            if not self._alive("_upd_status"):
                return
            if info.get("error"):
                self._upd_status.configure(text=t("update_fail"))
            elif info.get("available"):
                self._upd_status.configure(text=t("update_available", info.get("latest", "")))
                self._upd_now.pack(side="left", padx=(8, 0))
            else:
                self._upd_status.configure(text=t("up_to_date", info.get("current", self.VERSION)))
        self.bg(self.check_update, finish, failed=lambda e: finish({"error": str(e) or "x"}))

    def _alive(self, name):
        """True if the widget stored in self.<name> exists (settings and banner come and go)."""
        w = getattr(self, name, None)
        return w is not None and bool(w.winfo_exists())

    def _do_update(self):
        def status(text):
            if self._alive("_upd_status"):
                self._upd_status.configure(text=text)
        self._run_update_async(status)

    def _set_update_buttons(self, on):
        for name in ("_upd_now", "_banner_btn"):
            if self._alive(name):
                getattr(self, name).configure(state="normal" if on else "disabled")

    def _run_update_async(self, status):
        """Run do_update_flow() off the UI thread (it downloads the exe) and report through
        status(text). Only one update runs at a time, whichever button started it. On
        success the app quits so the swap can run."""
        if self._update_running:
            return status(t("upd_running"))
        self._update_running = True
        self._set_update_buttons(False)
        status(t("update_page"))

        def finished():
            self._update_running = False
            self._set_update_buttons(True)

        def done(res):
            if res == "updating":
                return self.quit()
            status({"mismatch": t("upd_mismatch"), "manual": t("upd_manual")}.get(res, t("update_fail")))
        self.bg(self.do_update_flow, done, always=finished, failed=lambda e: status(t("update_fail")))

    def _uninstall(self):
        msg = t("uninstall_q")
        info = self.uninstall_info() if hasattr(self, "uninstall_info") else None
        if info:
            if not info.get("files"):
                msg = t("uninstall_src_q")               # running from source: nothing on disk is deleted
            else:                                        # show exactly what will be deleted
                what = "\n".join(info["files"])
                if info.get("folder"):
                    what += "\n\n" + t("uninstall_folder", info["folder"])
                msg = t("uninstall_path_q", what)
        if messagebox.askyesno("l53s", msg, icon="warning"):
            self.uninstall_app()

    def reset_settings(self):
        if not messagebox.askyesno("l53s", t("reset_q")):
            return
        if not brand.reset():   # resets appearance only; the tool's own settings are kept
            messagebox.showerror("l53s", t("save_fail"))
        self._reload()

    # ── apply settings: rebuild the whole UI behind a loading screen ──
    def _reload(self):
        self._show_overlay()
        self.update()            # force the overlay to paint fully before the heavy rebuild
        self.after(80, self._do_reload)

    def _do_reload(self):
        self.focus_set()         # customtkinter gives the focus back later, maybe to a destroyed field
        brand.apply()
        self.build(self.current)
        self._reveal_tries = 0
        self._reveal_when_ready()

    def _reveal_when_ready(self):
        # Keep the loading screen (a separate top-most window) up until the
        # rebuilt UI has actually laid itself out, then reveal it in one clean
        # paint. The scrollable nav and the content page settle over a few
        # event-loop turns (see ScrollFrame), so a fixed timer either flashes a
        # half-built menu or waits too long.
        self._lift_overlay()
        self.update_idletasks()
        self._reveal_tries += 1
        if self._reveal_tries < 40 and not self._ui_ready():
            self.after(40, self._reveal_when_ready)
            return
        self.update()  # final layout pass while the overlay window still covers everything
        self._lift_overlay()
        self.after(80, self._hide_overlay)  # brief settle, then reveal the finished UI

    def _ui_ready(self):
        """True once the rebuilt sidebar and content are really drawn (not 1px stubs)."""
        try:
            if getattr(self, "content", None) is None or self.content.winfo_width() <= 1:
                return False
            visible = [b for b in getattr(self, "buttons", []) if b is not None and b.winfo_ismapped()]
            if visible and any(b.winfo_width() <= 1 for b in visible):
                return False
            return True
        except Exception:
            return True

    def _show_overlay(self):
        if self._overlay is not None and self._overlay.winfo_exists():
            self._lift_overlay()
            return
        # A separate borderless top-most window, not a child frame: the UI is
        # rebuilt *behind* it, so none of the re-rendering (new language, colors,
        # scheme) ever shows through while widgets are being recreated.
        self.update_idletasks()
        ov = tk.Toplevel(self)
        ov.overrideredirect(True)
        try:
            ov.attributes("-topmost", True)
        except tk.TclError:
            pass
        ov.configure(bg=C.bg)
        w, h = self.winfo_width(), self.winfo_height()
        x, y = self.winfo_rootx(), self.winfo_rooty()
        ov.geometry(f"{max(w, 1)}x{max(h, 1)}+{x}+{y}")
        fam = brand.settings.get("font") or "Consolas"
        tk.Label(ov, text=self.NAME, bg=C.bg, fg=C.accent,
                 font=(fam, 26, "bold")).place(relx=0.5, rely=0.46, anchor="center")
        self._overlay_dots = tk.Label(ov, text=f"// {t('loading')}", bg=C.bg, fg=C.muted,
                                      font=(fam, 13))
        self._overlay_dots.place(relx=0.5, rely=0.53, anchor="center")
        self._overlay = ov
        ov.lift()
        ov.update_idletasks()
        self._animate_dots(1)

    def _lift_overlay(self):
        ov = self._overlay
        if ov is not None and ov.winfo_exists():
            try:
                ov.lift()
                ov.attributes("-topmost", True)
            except tk.TclError:
                pass

    def _animate_dots(self, n):
        if self._overlay is None or not self._overlay.winfo_exists():
            return
        self._overlay_dots.configure(text=f"// {t('loading')} {'.' * (n % 4)}")
        self.after(250, lambda: self._animate_dots(n + 1))

    def _hide_overlay(self):
        if self._overlay is not None and self._overlay.winfo_exists():
            self._overlay.destroy()
        self._overlay = None

    # ── update check: silent on startup, a banner if a newer version exists ──
    def _startup_update(self):
        def finish(info):
            self._update_info = info
            if info.get("available"):
                self.notify_update(info.get("latest", ""))
        self.bg(self.check_update, finish, failed=lambda e: finish({"error": str(e) or "x"}))

    def notify_update(self, latest):
        host = getattr(self, "_banner_host", None)
        if host is None or not host.winfo_exists():
            return
        if getattr(self, "_update_banner", None) and self._update_banner.winfo_exists():
            return
        bar = ctk.CTkFrame(host, fg_color=C.tint, border_width=1, border_color=C.accent)
        bar.pack(fill="x", pady=(0, 10))
        host.pack(fill="x", before=self.content)
        self._banner_label = label(bar, "⬆  " + t("update_banner", latest), color=C.accent, bold=True, size=13)
        self._banner_label.pack(side="left", padx=12, pady=8)

        def dismiss():
            self._update_dismissed = True
            bar.destroy()
            host.pack_forget()
        ctk.CTkButton(bar, text="✕", width=30, height=28, fg_color="transparent", hover_color=C.hover,
                      text_color=C.muted, command=dismiss).pack(side="right", padx=(0, 6), pady=6)
        self._banner_btn = button(bar, t("update_now"), self._banner_update, height=28, width=150,
                                  state="disabled" if self._update_running else "normal")
        self._banner_btn.pack(side="right", padx=(0, 4), pady=6)
        self._update_banner = bar

    def _banner_update(self):
        if not hasattr(self, "do_update_flow"):
            return self.show_settings()

        def status(text):
            if self._alive("_banner_label"):
                self._banner_label.configure(text="⬆  " + text)
        self._run_update_async(status)


class Splash(tk.Canvas):
    """Matrix rain with the l53s name. Click to skip."""

    def __init__(self, app):
        super().__init__(app, bg=C.bg, highlightthickness=0, cursor="hand2")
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
            self.create_rectangle(x0, y0, x0 + box_w, y0 + box_h, fill=C.bg, outline=C.accent, tags="fg")
            self.create_text(w / 2, y0 + 30, text="\n".join(shown), anchor="n", fill=C.accent,
                             font=(self.family, 13, "bold"), justify="left", tags="fg")
        if elapsed > 2.9:
            return self.finish()
        self.after(40, self.frame)

    def finish(self):
        if self.winfo_exists():
            self.destroy()
