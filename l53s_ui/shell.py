"""The l53s app shell: window, sidebar, status bar, boot screen and in-menu settings."""
import ctypes
import gc
import os
import random
import threading
import time
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from . import brand, i18n, keys, motion, storage, tokens, widgets, winapi
from .brand import C
from .i18n import t
from .settings_view import SettingsView
from .storage import ToolSettings
from .textview import TextView
from .widgets import (Animator, ScrollFrame, UiJobs, Veil, ask, button, font, label, page_title, toast, tooltip,
                      paint_now, painting, when_settled)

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


class SidebarHover:
    """Lights up the one sidebar item under the pointer.

    Enter and Leave events get lost or arrive late when the mouse moves fast, so they are only
    a hint to look: which item is lit always follows from where the pointer really is. This is
    the only code that paints the background of these items, and with one animation per item."""
    WATCH_MS = 120

    def __init__(self, app, color, *containers):
        self.app, self.color = app, color          # color(item, "rest" | "hover") → hex color
        self.state = motion.HoverState(alive=lambda b: b.winfo_exists())
        self._shown, self._goal = {}, {}           # item → color on screen, color it is heading for
        self._watch = self._soon = None
        for w in containers:
            tk.Misc.bind(w, "<Leave>", self._resolve, add="+")

    def refresh(self, items, now=False):
        """The items or their colors changed: page, theme, favorites, search. now: no fading."""
        for b in items:
            if b not in self._shown:
                self._shown[b] = self._goal[b] = b.cget("fg_color")
                for part in (b, b._canvas, b._text_label, b._image_label):
                    if part is not None:
                        for event in ("<Enter>", "<Leave>", "<Motion>"):
                            tk.Misc.bind(part, event, self._resolve, add="+")
        self.state.set_items(items)
        self._shown = {b: c for b, c in self._shown.items() if b in self.state.items}
        self._goal = {b: self._goal[b] for b in self._shown}
        self._paint(self.state.targets(self.state.items), 0 if now else 160)
        self.check_soon()

    def check_soon(self):
        """Look again as soon as the layout or the focus has settled."""
        if self._soon is None:
            self._soon = self.app.after_idle(self._settled)

    def _settled(self):
        self._soon = None
        self._resolve()

    def stop(self):
        """The sidebar is about to be destroyed."""
        for job in (self._watch, self._soon):
            if job is not None:
                self.app.after_cancel(job)
        self._watch = self._soon = None
        for b in self._shown:
            self.app.anim.cancel(self._key(b))
        self.state.set_items([])

    def _under_pointer(self):
        try:
            if self.app.focus_displayof() is None:
                return None                        # the user is in another program
            w = self.app.winfo_containing(*self.app.winfo_pointerxy())
        except (KeyError, tk.TclError):            # an open menu or a window that isn't ours
            return None
        while w is not None and w not in self.state.items:
            w = w.master
        return w

    def _resolve(self, _=None):
        self._paint(self.state.move(self._under_pointer()))
        # as long as something is lit, keep looking: the last Leave event may never come
        if self.state.hovered is None:
            if self._watch is not None:
                self.app.after_cancel(self._watch)
                self._watch = None
        elif self._watch is None:
            self._watch = self.app.after(self.WATCH_MS, self._look_again)

    def _look_again(self):
        self._watch = None
        self._resolve()

    @staticmethod
    def _key(b):
        return "nav-bg", str(b)

    def _paint(self, targets, ms=None):
        for b, role in targets.items():
            goal = self.color(b, role)
            if self._goal[b] == goal:
                continue                           # there already, or on the way
            self._goal[b] = goal
            self.app.anim.animate(self._key(b), (90 if role == "hover" else 140) if ms is None else ms, motion.ease_out_cubic,
                                  self._fade(b, self._shown[b], goal))

    def _fade(self, b, start, goal):
        def frame(p):
            if b in self._shown and b.winfo_exists():
                self._shown[b] = color = goal if p >= 1 else motion.lerp_color(start, goal, p)
                b.configure(fg_color=color)
                if b is self.app.settings_btn:
                    self.app._dot.configure(bg=color)
        return frame


class BrandApp(UiJobs, ctk.CTk):
    NAME = "TOOL"          # shown in the sidebar and title bar
    VERSION = "1.0"
    ICON = None            # path to an .ico for the taskbar
    WEBSITE = None         # project page, e.g. a GitHub repo
    CONTACT = None         # Discord name, shows the contact button next to the bell
    PAGES = []             # list of widgets.Page subclasses
    CHANGELOG = []         # [(version, text key)] for the bell, the newest first; none: no bell
    CHILDREN = ()          # programs a job may have started; they end with the app
    MIGRATE_SETTINGS = False   # True: take over tool settings that were once in the shared settings.json
    SIDE_W = 250
    SIZE, MIN_SIZE = (1180, 760), (980, 640)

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
        # Python's automatic garbage collection runs in whatever thread happens to allocate
        # memory. In a worker it would finalize old fonts and variables there, i.e. call Tk
        # from the wrong thread and stall the job. So it is done by _tick(), here.
        gc.disable()
        self.anim = Animator(self)
        self.anim.speed = self.tool_settings["motion"]
        self._notifier = winapi.Notifier(self.ICON)
        self.jobs_running = []             # widgets._Busy of every running job, newest last
        self._update_running = False
        self._overlay = None
        self._online = True
        self._history = []                 # previously shown views, for Alt+←
        self._save_job = self._tick_job = self._online_job = None
        self._update_info, self._update_dismissed, self._update_banner = None, False, None
        self._after_reload = None          # a message for when the rebuilt window is visible
        self._wn_open = {"v" + self.VERSION}      # what's new: only the current version is open
        self._upd_status = self._upd_now = self._banner_btn = self._banner_label = None
        self._hover = self._nav_source = None
        self._bar_glide = False
        self.veil = None
        self._painting, self._after_paint = False, None        # see widgets.paint_now
        self._prebuild_job = None
        self._last_input = 0.0             # when the user last pressed a key or used the mouse
        self._collapsed = {cat: True for cat in self.tool_settings["collapsed_groups"]}
        brand.apply()
        self.configure(fg_color=C.bg)
        if self.ICON:
            self.iconbitmap(self.ICON)
            for ms in (300, 1000, 2500):
                self.after(ms, self._taskbar_only_icon)
        self.title(f"l53s // {self.NAME}")
        # with a size other than 100 % customtkinter holds the window at 600 × 500 for a second
        self.maxsize(self._max_width, self._max_height)
        self.minsize(*self.MIN_SIZE)
        self._restore_window()
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build(self._start_page())
        self._bind_shortcuts()
        for event in ("<FocusIn>", "<FocusOut>", "<Unmap>", "<Deactivate>"):
            tk.Misc.bind(self, event, lambda e: self._hover.check_soon(), add="+")
        tk.Misc.bind(self, "<FocusOut>", lambda e: self.veil.visible and self.after_idle(self._veil_focus), add="+")
        for event in ("<Unmap>", "<Deactivate>"):
            tk.Misc.bind(self, event, lambda e: e.widget is self and self.veil.drop(), add="+")
        for event in ("<KeyPress>", "<ButtonPress>", "<MouseWheel>"):
            tk.Misc.bind_all(self, event, self._user_input, add="+")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.tool_settings["launches"] = min(self.tool_settings["launches"] + 1, 1000)
        self.save_soon()
        if brand.settings["boot"] and self.anim.enabled:
            Splash(self, 1.2 if self.tool_settings["launches"] > 3 else 2.9)
        if hasattr(self, "check_update") and self.tool_settings["startup_update_check"]:
            self.after(1500, self._startup_update)
        self._check_online()
        self._prebuild_soon(3500)
        self.after(800, self.tell_problems)

    def load_tool_settings(self):
        """(Re)load the settings only this tool has: favorites, shortcuts, motion, …"""
        self.tool_settings = ToolSettings(self.NAME)
        self.tool_settings.load(migrate=self.MIGRATE_SETTINGS)
        if "motion" not in self.tool_settings.stored and not winapi.animations_enabled():
            self.tool_settings["motion"] = "off"       # follow Windows until the user decides

    def tell_problems(self):
        """Say which stored files were damaged or can't be read."""
        if not storage.problems:
            return
        if self._overlay is not None or any(isinstance(w, Splash) for w in self.winfo_children()):
            self.after(500, self.tell_problems)      # it would lie below them
            return
        while storage.problems:
            name, state, aside = storage.problems.pop(0)
            self.toast(t("st_broken", name, aside) if state == "broken" else t("st_locked", name), "warn", 20000)

    # ── saving, window state ──
    def save_soon(self):
        """Store the tool settings in a moment; many changes in a row become one write."""
        if self._save_job is None:
            self._save_job = self.after(600, self.save_now)

    def save_now(self):
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        saved = self.tool_settings.save()
        if not saved:
            self.toast(t("save_fail"), "err", 6000)
        return saved

    def _scaling(self):
        return ctk.ScalingTracker.get_window_scaling(self)

    def _restore_window(self):
        """Open where the window was last time, but always completely on a screen that is
        there. Sizes are stored unscaled, positions in pixels."""
        w, h = self.SIZE
        win = self.tool_settings["window"] if self.tool_settings["remember_window"] else {}
        f = self._scaling()
        areas = winapi.screens() or [(0, 0, self.winfo_screenwidth(), self.winfo_screenheight())]
        # the height we set doesn't include the title bar
        areas = [(ax, ay, aw, ah - round(32 * f)) for ax, ay, aw, ah in areas]
        if win:
            x, y, pw, ph = winapi.clamp_window(win["x"], win["y"], round(win["w"] * f), round(win["h"] * f), areas,
                                               [round(v * f) for v in self.MIN_SIZE])
            self.geometry(f"{round(pw / f)}x{round(ph / f)}+{x}+{y}")
            if win["maximized"]:
                self.after(50, self._maximize)
        else:
            self.geometry(f"{w}x{h}")
        self._normal = None
        self.bind("<Configure>", self._window_changed, add="+")

    def _maximize(self):
        try:
            self.state("zoomed")
        except tk.TclError:                # not on Windows
            pass

    def _user_input(self, _):
        self._last_input = time.monotonic()

    def _veil_focus(self):
        if self.focus_displayof() is None:         # the user has gone to another program
            self.veil.drop()

    def _window_changed(self, event):
        if event.widget is self and self.veil is not None:
            self.veil.check()                      # moved or resized
        if event.widget is self and self.state() == "normal":
            self._normal = (self.winfo_x(), self.winfo_y(), event.width, event.height)

    def _remember_window(self):
        if self._normal and self.tool_settings["remember_window"]:
            x, y, w, h = self._normal
            f = self._scaling()
            self.tool_settings["window"] = {"x": x, "y": y, "w": round(w / f), "h": round(h / f),
                                            "maximized": self.state() == "zoomed"}

    def _start_page(self):
        want = self.tool_settings["start_page"]
        if want == "last":
            want = self.tool_settings["last_page"]
        return next((i for i, p in enumerate(self.PAGES) if p.key == want), 0)

    RELOAD_ENDS = ("jobs",)                # what of leaving_ends() also stops when the pages are built again

    def leaving_ends(self):
        """What would stop if the app ended now: {name: question}."""
        names = ", ".join(dict.fromkeys(job.text for job in self.jobs_running))
        return {"jobs": t("leave_jobs", names)} if names else {}

    def may_leave(self, known=()):
        """Ask before the app ends or is built again. known: names from leaving_ends() that were
        already asked about. False: the user wants to stay."""
        return all(ask(self, t("confirm"), text, danger=True) == "yes"
                   for name, text in self.leaving_ends().items() if name not in known)

    def close(self):
        """The user closes the window."""
        if self.may_leave():
            self.destroy()

    def _stop_jobs(self, seconds=2.0):
        """Threads end with the app, but not the programs they have started: give the jobs a
        moment to clean up after themselves."""
        jobs, end = list(self.jobs_running), time.monotonic() + seconds
        for job in jobs:
            job.abandon()
        for job in jobs:
            if job.cancel is not None and job.thread is not None:
                job.thread.join(max(0.0, end - time.monotonic()))
        if self.CHILDREN:
            for pid, name in winapi.descendants(os.getpid()):
                if name.lower() in self.CHILDREN:
                    winapi.end_process(pid)

    def destroy(self):
        """Closing the window (also before an update or a restart as admin)."""
        self._stop_jobs()
        for job in (self._tick_job, self._online_job, self._prebuild_job, self._save_job):
            if job is not None:
                self.after_cancel(job)
        self._remember_window()
        self.tool_settings.save()
        self._notifier.close()
        self._ui_cancel()
        super().destroy()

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
        """Override to show tool specific values in the status bar (asked every 2 s)."""
        return []

    # ── layout ──
    def build(self, current):
        self.configure(fg_color=C.bg)
        if self._hover is not None:
            self._hover.stop()
        if self.veil is not None:
            self.veil.destroy()
        for w in self.winfo_children():
            if w is not self._overlay and not isinstance(w, Splash):
                w.destroy()
        self.pages, self.current, self._views = {}, None, {}
        self._switch = motion.ViewSwitch()
        self._live = None                  # the page whose on_shown() has run
        self._bar_hold = False             # a page change is on, the accent bar waits
        self._update_banner = None
        self._kbd = None                   # module chosen with the arrow keys in the search
        self._build_sidebar()

        # content area: an optional update banner sits in its own strip ABOVE the page,
        # so it is always visible and never covered by a page placed over the content.
        self.contentwrap = ctk.CTkFrame(self, fg_color="transparent")
        self.contentwrap.grid(row=0, column=1, sticky="nsew", padx=32, pady=(24, 12))
        self._banner_host = ctk.CTkFrame(self.contentwrap, fg_color="transparent")
        # packed only while a banner is shown: an empty CTkFrame would still take 200 px
        self.content = ctk.CTkFrame(self.contentwrap, fg_color="transparent")
        self.content.pack(fill="both", expand=True)
        self.veil = Veil(self, self.content)
        tk.Misc.bind(self.content, "<Configure>", lambda e: self.veil.check(), add="+")
        self._build_statusbar()

        if current == "settings":
            self.show_settings()
        elif current == "whatsnew":
            self.show_whatsnew()
        else:
            self.show(current if isinstance(current, int) else 0)
        if self._overlay is not None and self._overlay.winfo_exists():
            self._overlay.tkraise()
        # keep the update banner visible across rebuilds until it is dismissed
        info = self._update_info
        if info and info.get("available") and not self._update_dismissed:
            self.notify_update(info.get("latest", ""), slide=False)

    # ── sidebar ──
    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=self.SIDE_W, corner_radius=0, fg_color=C.panel, border_width=0)
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=C.line).grid(row=0, column=0, sticky="nse")

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(26, 0))
        titlerow = ctk.CTkFrame(head, fg_color="transparent")
        titlerow.pack(anchor="w", fill="x")
        label(titlerow, self.NAME, color=C.accent, size=tokens.FONT_TITLE, bold=True).pack(side="left")
        self.bell_btn = ctk.CTkButton(titlerow, text="🔔", width=30, height=30, corner_radius=2, hover=False,
                                      fg_color=C.panel, text_color=C.muted,
                                      font=font(15), command=self.show_whatsnew)
        if self.CHANGELOG:
            self.bell_btn.pack(side="left", padx=(8, 0), pady=(4, 0))
        tooltip(self.bell_btn, "whatsnew")
        self.contact_btn = None
        if self.CONTACT:
            self.contact_btn = ctk.CTkButton(titlerow, text="💬", width=30, height=30, corner_radius=2, hover=False,
                                             fg_color=C.panel, text_color=C.muted, font=font(15), command=self.show_contact)
            self.contact_btn.pack(side="left", padx=(2, 0), pady=(4, 0))
            tooltip(self.contact_btn, "contact")
        line = ctk.CTkFrame(head, fg_color="transparent")
        line.pack(anchor="w")
        label(line, "by l53s", size=14, bold=True).pack(side="left")
        self.cursor = label(line, "█", color=C.accent, size=14)
        self.cursor.pack(side="left", padx=(4, 0))
        label(head, f"v{self.VERSION}  //  {t('modules_n', len(self.PAGES))}", muted=True,
              size=tokens.FONT_HINT).pack(anchor="w", pady=(2, 0))
        ctk.CTkFrame(side, height=1, corner_radius=0, fg_color=C.line).pack(fill="x", padx=16, pady=(18, 8))

        self.search_entry = ctk.CTkEntry(side, height=30, corner_radius=2, border_width=1,
                                         border_color=C.line, fg_color=C.term, font=font(12),
                                         placeholder_text=t("search_modules"))
        self.search_entry.pack(fill="x", padx=16, pady=(0, 8))
        self.search_entry.bind("<KeyRelease>", self._search_key)
        self.search_entry.bind("<Return>", lambda e: self._open_found())
        self.search_entry.bind("<Escape>", lambda e: self._clear_search())
        self.search_entry.bind("<Down>", lambda e: self._move_found(1))
        self.search_entry.bind("<Up>", lambda e: self._move_found(-1))

        self.settings_btn = ctk.CTkButton(side, text=f"[ {t('settings').upper()} ]", command=self.show_settings,
                                          font=font(tokens.FONT_BODY, "bold"), height=34, corner_radius=2, border_width=1,
                                          hover=False, fg_color=C.panel2, border_color=C.muted, text_color=C.text)
        self.settings_btn.pack(side="bottom", fill="x", padx=16, pady=(8, 18))
        self._dot = tk.Label(self.settings_btn, text="●", fg=C.warn, bg=C.panel2, bd=0,
                             font=(brand.family(), 8))

        nav = self._nav = ScrollFrame(side, fg_color="transparent", corner_radius=0)
        nav.pack(fill="both", expand=True, padx=(6, 0))
        self.favorites = set(self.tool_settings["favorites"])
        self.buttons = [None] * len(self.PAGES)
        self._group_boxes, self._group_headers, self._cat_members = {}, {}, {}
        self._fav_buttons = {}
        self._fav_header = self._fav_box = None

        # Grouped, collapsible nav when pages declare a `category`; flat list otherwise.
        # The favorites live in their own frame that is always packed first, so they can be
        # redrawn whatever the module search currently hides below.
        self._fav_wrap = ctk.CTkFrame(nav, fg_color="transparent", height=1)
        self._fav_wrap.pack(fill="x")
        if any(getattr(pc, "category", None) for pc in self.PAGES):
            for i, pc in enumerate(self.PAGES):
                self._cat_members.setdefault(getattr(pc, "category", "misc"), []).append(i)
            for cat, members in self._cat_members.items():
                header = ctk.CTkButton(nav, text="", anchor="w", height=26, corner_radius=0, border_width=0,
                                       hover=False, fg_color=C.panel, text_color=C.accent,
                                       font=font(tokens.FONT_HINT, "bold"), command=lambda c=cat: self._toggle_group(c))
                box = ctk.CTkFrame(nav, fg_color="transparent", height=1)
                self._group_headers[cat], self._group_boxes[cat] = header, box
                self._group_text(cat)
                for i in members:
                    self.buttons[i] = self._nav_button(box, i)
        else:
            for i in range(len(self.PAGES)):
                self.buttons[i] = self._nav_button(nav, i)
        # one accent bar for the whole list; it glides to the selected module
        self._bar = tk.Frame(nav, bg=C.accent, width=3)
        self._bar_job = None
        tk.Misc.bind(nav, "<Configure>", lambda e: self._bar_soon(), add="+")
        self._hover = SidebarHover(self, self._hover_color, nav, side)
        self._render_favorites()
        self._filter_nav()

    def _nav_button(self, box, i):
        name = page_title(self.PAGES[i]).lower().replace(" ", "_")
        b = ctk.CTkButton(box, text=f"  {name}", anchor="w", height=34, corner_radius=0, border_width=0, hover=False,
                          fg_color=C.panel, text_color=C.muted, font=font(tokens.FONT_BODY),
                          command=lambda: self.show(i, source=b))
        b.index, b.name = i, name
        return b

    def _nav_items(self):
        """Every nav button, favorites first — in the order of the sidebar."""
        return [*self._fav_buttons.values(), *(b for b in self.buttons if b is not None)]

    def _hover_items(self):
        """Everything in the sidebar that lights up under the pointer."""
        return [*self._nav_items(), *self._group_headers.values(), self.settings_btn, self.bell_btn,
                *([self.contact_btn] if self.contact_btn else [])]

    def _hover_color(self, b, role):
        """The background of a sidebar item at "rest" or under the pointer ("hover")."""
        view = "settings" if b is self.settings_btn else "whatsnew" if b is self.bell_btn else getattr(b, "index", None)
        if view is not None and view == self.current:
            return C.tint if role == "rest" else brand.mix(C.tint, C.hover, 0.5)
        if b is self._kbd:
            return C.hover
        return C.tint if role == "hover" else C.panel2 if b is self.settings_btn else C.panel

    def _mark_nav(self, now=False):
        """Highlight the current module (also among the favorites) and nothing else."""
        searching = bool(self._query())
        for b in self._nav_items():
            on = b.index == self.current
            color = C.accent if on else C.text if searching or b is self._kbd else C.muted
            if b.cget("text_color") != color:      # every configure() draws the whole button again
                b.configure(text_color=color)
        self._hover.refresh(self._hover_items(), now)
        self._bar_soon()

    def _bar_soon(self, glide=False):
        """Put the accent bar next to the current module once the layout has settled."""
        self._bar_glide = glide or self._bar_glide
        if self._bar_job is None and not self._bar_hold:
            self._bar_job = self.after_idle(self._place_bar)

    def _place_bar(self):
        self._bar_job = None
        glide, self._bar_glide = self._bar_glide, False
        bar = self._bar
        if not bar.winfo_exists():
            return
        rows = [b for b in self._nav_items() if b.index == self.current and b.winfo_ismapped()]
        if not rows:
            self.anim.cancel("bar")
            return bar.place_forget()
        b = next((r for r in rows if r is self._nav_source), rows[-1])
        y, h = b.winfo_rooty() - self._nav.winfo_rooty(), b.winfo_height()
        if glide:                          # chosen with the keyboard it may be out of sight
            canvas, total = self._nav._parent_canvas, max(1, self._nav.winfo_height())
            top, seen = canvas.canvasy(0), canvas.winfo_height()
            if y < top or y + h > top + seen:
                canvas.yview_moveto(max(0, y - seen / 2) / total)
        info = bar.place_info()
        if not (glide and info):
            if glide or "bar" not in self.anim._running:       # don't disturb a glide with a jump
                bar.place(x=4, y=y, width=3, height=h)
                bar.lift()
            return
        y0, h0 = int(info["y"]), int(info["height"])

        def frame(p):
            bar.place(x=4, y=round(motion.lerp(y0, y, p)), width=3, height=round(motion.lerp(h0, h, p)))
        self.anim.animate("bar", 160, motion.ease_out_cubic, frame)

    # ── groups and favorites ──
    def _slide(self, box, target, on_done=None):
        """Animate the height of a packed frame to target pixels (None: its natural one)."""
        f = ctk.ScalingTracker.get_widget_scaling(box)
        start = max(1, box.winfo_height()) if box.winfo_ismapped() else 1
        box.pack_propagate(True)
        self.update_idletasks()
        end = box.winfo_reqheight() if target is None else target
        box.pack_propagate(False)
        box.configure(height=start / f)

        def finish():
            box.pack_propagate(True)
            if target is None:
                box.configure(height=1)    # only counts while the frame is empty
            if on_done:
                on_done()
            self._bar_soon()
        self.anim.animate(("slide", str(box)), 160, motion.ease_out_cubic,
                          lambda p: box.configure(height=max(1, motion.lerp(start, end, p) / f)), finish)

    def _group_text(self, cat):
        arrow, name = "▸" if self._collapsed.get(cat) else "▾", t("cat_" + cat).upper()
        self._group_headers[cat].configure(text=f"{arrow} {name}")

    def _toggle_group(self, cat):
        folded = self._collapsed[cat] = not self._collapsed.get(cat, False)
        self.tool_settings["collapsed_groups"] = [c for c, on in self._collapsed.items() if on]
        self.save_soon()
        header, box = self._group_headers[cat], self._group_boxes[cat]
        arrow = header.cget("text")

        def turn(p):
            if p >= 0.5:
                header.configure(text=("▸" if folded else "▾") + arrow[1:])
        self.anim.animate(("arrow", cat), 160, motion.lerp_time, turn)
        if folded:
            self._slide(box, 1, box.pack_forget)
        else:
            box.pack(fill="x", after=header)
            self._slide(box, None)

    def _render_favorites(self):
        """(Re)fill only the Favorites frame at the top of the nav, leaving every page —
        and any running terminal session or scan on it — untouched."""
        for w in self._fav_wrap.winfo_children():
            w.destroy()
        self._fav_header = self._fav_box = None
        self._fav_buttons = {}
        fav = [i for i, pc in enumerate(self.PAGES) if pc.key in self.favorites] if self._group_boxes else []
        if fav:
            self._fav_header = label(self._fav_wrap, f"★ {t('favorites').upper()}", color=C.accent, size=tokens.FONT_HINT,
                                     bold=True, anchor="w")
            self._fav_box = ctk.CTkFrame(self._fav_wrap, fg_color="transparent")
        for i in fav:
            self._fav_buttons[i] = self._nav_button(self._fav_box, i)

    def _filter_favorites(self):
        """Show the favorites that match the module search, and the heading only with them."""
        q = self._query()
        shown = [b for b in self._fav_buttons.values() if q in b.name]
        for w in (self._fav_header, self._fav_box, *self._fav_buttons.values()):
            if w is not None:
                w.pack_forget()
        if not shown:
            self._fav_wrap.configure(height=1)     # an emptied frame would keep its old height
            return
        self._fav_header.pack(fill="x", padx=(12, 8), pady=(10, 2), anchor="w")
        self._fav_box.pack(fill="x")
        for b in shown:
            b.pack(fill="x", padx=(18, 8), pady=1)

    def toggle_favorite(self, key):
        """Star / unstar a module (called from the star in a page header). Refreshes just
        the Favorites section — never rebuilds the whole UI, so every page keeps its state."""
        self.favorites ^= {key}
        self.tool_settings["favorites"] = sorted(self.favorites)
        self.save_now()
        # hold the block at its old height, swap what is inside, then slide to the new one
        wrap = self._fav_wrap
        wrap.pack_propagate(False)
        wrap.configure(height=wrap.winfo_height() / ctk.ScalingTracker.get_widget_scaling(wrap))
        self._render_favorites()
        self._filter_nav()
        self._slide(wrap, None if self._fav_buttons else 1)
        page = self.pages.get(self.current) if isinstance(self.current, int) else None
        if page is not None:
            page.set_fav_star(page.key in self.favorites)

    # ── module search ──
    def _query(self):
        return self.search_entry.get().lower().strip()

    def _filter_nav(self):
        """Show only the modules that match the search box, everything if it is empty."""
        q = self._query()
        if not self._group_boxes:
            for b in self.buttons:
                b.pack_forget()
                if q in b.name:
                    b.pack(fill="x", padx=(4, 8), pady=1)
            return self._mark_nav()
        self._filter_favorites()
        for cat, members in self._cat_members.items():
            header, box = self._group_headers[cat], self._group_boxes[cat]
            header.pack_forget()
            box.pack_forget()
        for cat, members in self._cat_members.items():
            header, box = self._group_headers[cat], self._group_boxes[cat]
            found = [i for i in members if q in self.buttons[i].name]
            for i in members:
                self.buttons[i].pack_forget()
            if not found:
                continue
            header.pack(fill="x", padx=(6, 8), pady=(10, 2))
            for i in found:
                self.buttons[i].pack(fill="x", padx=(18, 8), pady=1)
            if q or not self._collapsed.get(cat):      # a search also looks into folded groups
                box.pack(fill="x", after=header)
        self._mark_nav()

    def _found(self):
        q = self._query()
        return [b for b in self._nav_items() if q in b.name and b.winfo_manager()]

    def _search_key(self, event):
        if event.keysym not in ("Return", "Escape", "Up", "Down"):
            self._kbd = None
            self._filter_nav()

    def _move_found(self, step):
        found = self._found()
        if found:
            i = found.index(self._kbd) + step if self._kbd in found else (0 if step > 0 else -1)
            self._kbd = found[i % len(found)]
            self._mark_nav()
        return "break"

    def _open_found(self):
        found = self._found()
        b = self._kbd if self._kbd in found else found[0] if found and self._query() else None
        if b is not None:
            self._clear_search(focus=False)
            self.show(b.index, source=b)
        return "break"

    def _clear_search(self, focus=True):
        self.search_entry.delete(0, "end")
        self._kbd = None
        self._filter_nav()
        if focus:
            self._focus_view()
        return "break"

    # ── switching views ──
    def show(self, i, source=None):
        """Open module number i. source: the nav button that was used, the bar goes there."""
        self._nav_source = source
        cat = getattr(self.PAGES[i], "category", None)
        if self._collapsed.get(cat) and cat in self._group_boxes and source is None:
            self._toggle_group(cat)
        self.tool_settings["last_page"] = self.PAGES[i].key
        self._go(i)

    def show_whatsnew(self):
        if not self.CHANGELOG:
            return
        self._go("whatsnew")

    def show_contact(self):
        """How to reach the developer, with a button that copies the name."""
        if ask(self, t("contact"), t("contact_text", self.CONTACT),
               (("contact_copy", "primary"), ("close", "ghost"))) == "contact_copy":
            widgets.copy_text(self, self.CONTACT)

    def show_settings(self):
        self._go("settings")

    def _view(self, name):
        """The page (by number), "settings" or "whatsnew": built once and then kept."""
        views = self.pages if isinstance(name, int) else self._views
        if name not in views:
            with widgets.building():
                views[name] = self.PAGES[name](self.content) if isinstance(name, int) else \
                    SettingsView(self.content, self) if name == "settings" else self._render_whatsnew(self.content)
        return views[name]

    def _go(self, name, remember=True):
        """Switch the content area to another view (see _view). The user keeps seeing a still
        picture of the old one until the new one stands still, then the picture fades away.
        The newest switch always wins."""
        if name == self.current:
            return
        if painting(self):                 # clicked while something is being painted: in a moment
            self._after_paint = lambda: self._go(name, remember)
            return
        before, first = self.current, self.current is None
        if remember and not first:
            self._history = (self._history + [before])[-20:]
        token = self._switch.request(name)
        # what was clicked answers at once; the accent bar follows together with the page
        self.current, self._bar_hold = name, not first
        self._mark_view()

        def enter():
            if not self._switch.current(token):
                return                     # there was another click: the newer switch goes on
            try:
                view = self._view(name)
                if name == "settings":
                    view.refresh()
            except Exception:              # the page can't be built: stay where we were
                self.current, self._bar_hold = before, False
                self.veil.drop()
                self._mark_view()
                raise
            view.place(x=0, y=0, relwidth=1, relheight=1)
            if covered:
                swap(view)
            else:                          # it gets ready behind the old one
                view.lower()
            when_settled(view, lambda: ready(view))

        def swap(view):
            view.lift()
            for w in map(self._view, self._switch.commit(token)):
                if w is self._live:
                    self._live = None
                    getattr(w, "on_hidden", lambda: None)()
                if w.winfo_exists():
                    w.place_forget()

        def ready(view):
            if not self._switch.current(token):
                if not self._placed(view) and self._view(self.current) is not view:
                    view.place_forget()    # never came to the front
                return
            if not covered:
                swap(view)
            paint_now(view)                # all of it, before anyone sees it
            if self._switch.current(token):
                reveal(view)

        def reveal(view):
            self._bar_hold = False
            self._bar_soon(glide=True)
            self.veil.fade(120, lambda: self._switch.current(token) and arrived(view))

        def arrived(view):
            if view is not self._live:
                self._live = view
                getattr(view, "on_shown", lambda: None)()
            self._focus_view()
        covered = not first and self.anim.enabled and not any(isinstance(w, Splash) for w in self.winfo_children())
        if covered:
            self.update_idletasks()        # paints the highlight
            covered = self.veil.show()
        if covered:
            self.after(1, enter)           # after the veil has been painted
        else:
            self.veil.drop()
            enter()

    def _placed(self, view):
        return any(self._view(name) is view for name in self._switch.placed)

    def entering(self, view):
        """True while a view is placed, but its transition isn't finished yet."""
        return view is not self._live and self._placed(view)

    def _mark_view(self):
        """Show in the sidebar which view is chosen."""
        self.settings_btn.configure(text_color=C.accent if self.current == "settings" else C.text)
        self.bell_btn.configure(text_color=C.accent if self.current == "whatsnew" else C.muted)
        self._mark_nav(now=True)

    def _focus_view(self):
        if any(isinstance(w, ctk.CTkToplevel) for w in self.winfo_children()):
            return                         # a dialog is open, the focus belongs there
        page = self.pages.get(self.current) if isinstance(self.current, int) else None
        target = getattr(page, "initial_focus", None)
        # not while the user is typing into the module search
        if self.focus_get() is not self.search_entry._entry:
            (target if target is not None and target.winfo_exists() else self).focus_set()

    def back(self):
        while self._history:
            name = self._history.pop()
            if name == self.current:
                continue
            self._nav_source = None
            return self._go(name, remember=False)

    def _prebuild(self):
        """Create the pages that weren't opened yet while nothing else is going on, and lay
        them out once behind the current one, so their first opening doesn't stutter. They
        stay hidden and start nothing."""
        self._prebuild_job = None
        if not self.tool_settings["prebuild_pages"]:
            return
        todo = [b.index for b in self._nav_items() if b.index not in self.pages]
        if not todo and "settings" in self._views:
            return
        if self.anim.busy() or self._overlay is not None or self.veil.visible or self._bar_hold or \
                time.monotonic() - self._last_input < 1 or self.state() == "iconic" or \
                any(isinstance(w, Splash) for w in self.winfo_children()):
            return self._prebuild_soon(300)
        view = self._view(todo[0] if todo else "settings")      # of the settings only the first section

        def laid_out():
            if view.winfo_exists() and not self._placed(view):
                view.place_forget()
            self._prebuild_soon(30)
        if self._placed(view):
            return self._prebuild_soon(30)
        view.place(x=0, y=0, relwidth=1, relheight=1)
        view.lower()
        when_settled(view, laid_out)

    def _prebuild_soon(self, ms):
        if self._prebuild_job is not None:
            self.after_cancel(self._prebuild_job)
        self._prebuild_job = self.after(ms, lambda: self.after_idle(self._prebuild))

    # ── keyboard ──
    def _bind_shortcuts(self):
        def handler(action):
            def run(event):
                # not in dialogs, and not for characters typed with AltGr (= Ctrl+Alt)
                if event.widget.winfo_toplevel() is not self or (action != "back" and event.state & 0x20000):
                    return None
                self._shortcut(action)
                return "break"
            return run
        for action, sequences, _keys, _text in keys.SHORTCUTS:
            for seq in sequences:
                variants = {seq, seq[:-2] + seq[-2].upper() + ">"} if seq[-2].isalpha() and seq[-3] == "-" else {seq}
                for s in variants:                     # with caps lock Tk reports the capital letter
                    try:
                        # also for the widget classes: they have own meanings for some of
                        # these keys (Ctrl+K deletes to the end of the line)
                        for tag in ("Text", "Entry"):
                            self.bind_class(tag, s, handler(action))
                        tk.Misc.bind(self, s, handler(action))
                    except tk.TclError:
                        pass                           # a key name this system doesn't know

        tk.Misc.bind(self, "<Control-Return>", lambda e: self.current == "settings" and "settings" in self._views and
                     self._views["settings"].apply())

    def _shortcut(self, action):
        order = [b.index for b in self._nav_items()]
        if action == "search":
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        elif action.startswith("page:"):
            n = int(action[5:]) - 1
            items = self._nav_items()
            unique = [b for k, b in enumerate(items) if b.index not in order[:k]]
            if n < len(unique):
                self.show(unique[n].index, source=unique[n])
        elif action in ("next", "previous"):
            seq = [b.index for b in self.buttons if b is not None]
            step = 1 if action == "next" else -1
            at = seq.index(self.current) if self.current in seq else (-1 if step > 0 else 0)
            self.show(seq[(at + step) % len(seq)])
        else:
            {"settings": self.show_settings, "whatsnew": self.show_whatsnew, "back": self.back}[action]()

    # ── status bar ──
    def _build_statusbar(self):
        bar = ctk.CTkFrame(self, height=24, corner_radius=0, fg_color=C.panel, border_width=0)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew")
        ctk.CTkFrame(bar, height=1, corner_radius=0, fg_color=C.line).pack(fill="x", side="top")
        inner = ctk.CTkFrame(bar, fg_color="transparent", height=24)
        inner.pack(fill="x")
        inner.grid_columnconfigure((0, 2), weight=1, uniform="side")
        left = ctk.CTkFrame(inner, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=14)
        self._net_dot = label(left, "●", color=C.accent, size=tokens.FONT_HINT, height=20)
        self._net_dot.pack(side="left")
        self.status_left = label(left, "", color=C.accent, size=tokens.FONT_HINT, height=20)
        self.status_left.pack(side="left", padx=(6, 0))
        self.status_job = label(inner, "", color=C.text, size=tokens.FONT_HINT, height=20)
        self.status_job.grid(row=0, column=1)
        self.status_right = label(inner, "", muted=True, size=tokens.FONT_HINT, height=20)
        self.status_right.grid(row=0, column=2, sticky="e", padx=14)
        # one ticker only: cancel the one of a previous build() so they don't add up
        if self._tick_job is not None:
            self.after_cancel(self._tick_job)
        self._ticks = 0
        self._tick()

    def _tick(self):
        """Once a second: clock, cursor and job; every second time the live values."""
        self._tick_job = self.after(1000, self._tick)
        self._ticks += 1
        if not self.anim.busy():           # also while minimized: the watchers go on for hours
            if self._ticks % 60 == 0:
                gc.collect()
            elif gc.get_count()[0] > 5000:
                gc.collect(1)
        if self.state() == "iconic":
            return
        on = not self.anim.enabled or self._ticks % 2 == 0
        self.cursor.configure(text_color=C.accent if on else C.panel)
        if self._ticks % 2:
            items = [t("online") if self._online else t("offline"), *self.status_items()]
            self.status_left.configure(text="   │   ".join(items), text_color=C.accent if self._online else C.muted)
        self._net_dot.configure(text="●" if self._online else "○")
        self._pulse(C.accent if on else C.dim)
        job = self.jobs_running[-1] if self.jobs_running else None
        text = "" if job is None else job.text if job.progress is None else f"{job.text} {job.progress * 100:.0f} %"
        if text and len(self.jobs_running) > 1:
            text += f"  (+{len(self.jobs_running) - 1})"
        self.status_job.configure(text=text)
        clock = {"24h": "%H:%M:%S", "12h": "%I:%M:%S %p"}.get(self.tool_settings["clock"])
        self.status_right.configure(text=time.strftime(clock) if clock else "")

    def _pulse(self, color):
        """The dot breathes calmly, once every two seconds."""
        if not self._online:
            self.anim.cancel("dot")
            return self._net_dot.configure(text_color=C.muted)
        start = self._net_dot.cget("text_color")
        if start != color:
            self.anim.animate("dot", 220, motion.ease_in_out_cubic,
                              lambda p: self._net_dot.configure(text_color=motion.lerp_color(start, color, p)))

    def _check_online(self):
        def done(online):
            self._online = online
        self.bg(winapi.is_online, done, failed=lambda e: None,
                always=self._check_online_later)

    def _check_online_later(self):
        self._online_job = self.after(30000, self._check_online)

    def notify_done(self):
        """A long job is finished: make the taskbar button flash if the user is elsewhere."""
        mode = self.tool_settings["notify_done"]
        if mode != "off" and self.focus_displayof() is None:
            winapi.flash(int(self.wm_frame(), 16), sound=mode == "flash_sound")

    def notify_user(self, title, text, warning=False):
        """Tell the user something important, also while another program is in front."""
        self.toast(f"{title}: {text}", "warn" if warning else "info", 8000)
        if self.focus_displayof() is None:
            self._notifier.show(int(self.wm_frame(), 16), f"l53s // {title}", text, warning)

    # ── what's-new view (bell): the changes of every version, the current one open ──
    def _render_whatsnew(self, parent):
        container = ctk.CTkFrame(parent, fg_color="transparent")
        head = ctk.CTkFrame(container, fg_color="transparent")
        head.pack(fill="x", pady=(0, 14))
        label(head, f"> {t('whatsnew').upper()}", color=C.accent, size=22, bold=True).pack(anchor="w")
        label(head, f"// {t('wn_sub2')}", muted=True, size=12).pack(anchor="w", pady=(2, 0))
        box = self._wn = TextView(container)
        box.pack(fill="both", expand=True)
        box.tag("part", size=14, bold=True, above=8, below=3, indent=18)
        box.tag("dot", color=C.accent, size=12, bold=True, above=2, below=2, indent=18, hanging=20)
        box.tag("item", color=C.muted, above=2, below=2, indent=18, hanging=20)
        box.tag("gap", size=4)
        for ver, key in self.CHANGELOG:
            cur = ver == "v" + self.VERSION
            box.tag("head " + ver, color=C.accent if cur else C.text, size=15, bold=True, above=11, below=11, indent=12,
                    background=C.panel, command=lambda v=ver: self._wn_toggle(v))
            box.write("▸", "head " + ver, "sign " + ver)
            box.write(f"  {ver}" + (f"  ({t('wn_current')})" if cur else "") + "\n", "head " + ver)
            body = "body " + ver
            for ln in filter(str.strip, t(key).split("\n")):
                if ln.lstrip().startswith("-"):
                    box.write("▸\t", "dot", body)
                    box.write(ln.lstrip()[1:].strip() + "\n", "item", body)
                else:
                    box.write(ln.strip() + "\n", "part", body)
            box.write("\n", "gap")
            self._wn_set(ver)
        box.done()
        return container

    def _wn_set(self, ver):
        open_, text = ver in self._wn_open, self._wn.text
        text.tag_configure("body " + ver, elide=not open_)
        before = text.cget("state")
        text.configure(state="normal")
        text.replace(f"sign {ver}.first", f"sign {ver}.last", "▾" if open_ else "▸", ("head " + ver, "sign " + ver))
        text.configure(state=before)

    def _wn_toggle(self, ver):
        self._wn_open ^= {ver}
        self._wn_set(ver)

    # ── settings that need more than a stored value ──
    def set_motion(self, speed):
        self.anim.speed = speed

    def mark_pending(self, on):
        """A dot on the settings button while there are visual changes that aren't applied."""
        if on:
            self._dot.place(relx=1.0, x=-6, y=5, anchor="ne")
        else:
            self._dot.place_forget()

    def _alive(self, name):
        """True if the widget stored in self.<name> exists (settings and banner come and go)."""
        w = getattr(self, name)
        return w is not None and bool(w.winfo_exists())

    # ── updates ──
    def _check_update(self):
        self._upd_status.configure(text=t("checking"))
        self._upd_now.pack_forget()

        def finish(info):
            self._update_info = info         # kept even if the settings were left meanwhile
            if info.get("available"):
                self._update_dismissed = False
                self.notify_update(info.get("latest", ""))
            self.show_update_state()
            if self._alive("_upd_status"):
                if info.get("error"):
                    self._upd_status.configure(text=t("update_fail"))
                elif not info.get("available"):
                    self._upd_status.configure(text=t("up_to_date", info.get("current", self.VERSION)))
        self.bg(self.check_update, finish, failed=lambda e: finish({"error": str(e) or "x"}))

    def show_update_state(self):
        """Show a known update in the settings."""
        info = self._update_info or {}
        if info.get("available") and self._alive("_upd_status"):
            self._upd_status.configure(text=t("update_available", info.get("latest", "")))
            self._upd_now.pack(side="left", padx=(8, 0))

    def _do_update(self):
        def status(text):
            if self._alive("_upd_status"):
                self._upd_status.configure(text=text)
        self._run_update_async(status, "_upd_now")

    # what do_update_flow() returns if there was no update → what the user is told
    UPDATE_RESULTS = {"checksum-mismatch": "upd_mismatch", "no-checksum": "upd_no_sum", "no-permission": "upd_no_right",
                      "download-failed": "upd_no_load"}

    def _run_update_async(self, status, name):
        """Run do_update_flow(progress, cancel) off the UI thread (it downloads the exe) and
        report through status(text). name: the attribute with the button that was pressed; it
        turns into CANCEL. Only one update runs at a time, whichever button started it. On
        success the app closes so the swap can run."""
        if self._update_running:
            return status(t("upd_running"))
        known = self.leaving_ends()        # better asked before the download than after it
        if not self.may_leave():
            return
        self._update_running = True
        pressed = getattr(self, name)
        other = [getattr(self, n) for n in ("_upd_now", "_banner_btn") if n != name and self._alive(n)]
        status(t("upd_progress", "…"))

        def show(part):
            status(t("upd_progress", f"{part * 100:.0f} %"))
            self.job_progress(pressed, part)
        progress = self.throttled(show)

        def finished():
            self._update_running = False
            for n in ("_upd_now", "_banner_btn"):        # they may have been built again meanwhile
                if self._alive(n):
                    getattr(self, n).configure(state="normal")

        def done(res):
            if res != "updating":
                return status(t(self.UPDATE_RESULTS.get(res, "upd_manual")))
            leave = self.may_leave(known)
            self.finish_update(leave)
            self.destroy() if leave else status(t("cancelled"))
        self.bg(lambda cancel: self.do_update_flow(progress, cancel), done, *other, busy=pressed, always=finished,
                cancel=threading.Event(), cancelled=lambda: status(t("cancelled")), text=t("job_update"),
                failed=lambda e: status(t("update_fail")))

    def _startup_update(self):
        def finish(info):
            self._update_info = info
            if info.get("available"):
                self.notify_update(info.get("latest", ""))
        self.bg(self.check_update, finish, failed=lambda e: finish({"error": str(e) or "x"}))

    def notify_update(self, latest, slide=True):
        if self._alive("_update_banner"):
            return
        host = self._banner_host
        bar = ctk.CTkFrame(host, fg_color=C.tint, border_width=1, border_color=C.accent)
        bar.pack(fill="x", pady=(0, 10))
        self._banner_label = label(bar, "⬆  " + t("update_banner", latest), color=C.accent, bold=True)
        self._banner_label.pack(side="left", padx=12, pady=8)

        def dismiss():
            self._update_dismissed = True
            self._slide(host, 1, lambda: (bar.destroy(), host.pack_forget()))
        close = ctk.CTkButton(bar, text="✕", width=30, height=28, fg_color="transparent", hover_color=C.hover,
                              text_color=C.muted, command=dismiss)
        close.pack(side="right", padx=(0, 6), pady=6)
        tooltip(close, "tip_dismiss")
        self._banner_btn = button(bar, t("update_now"), self._banner_update, height=28, width=150,
                                  state="disabled" if self._update_running else "normal")
        self._banner_btn.pack(side="right", padx=(0, 4), pady=6)
        self._update_banner = bar
        host.pack(fill="x", before=self.content)
        if slide:
            self._slide(host, None)

    def _banner_update(self):
        if not hasattr(self, "do_update_flow"):
            return self.show_settings()

        def status(text):
            if self._alive("_banner_label"):
                self._banner_label.configure(text="⬆  " + text)
        self._run_update_async(status, "_banner_btn")

    def _uninstall(self):
        if self.tool_settings.locked:
            return                         # already at it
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
            if info.get("also"):                         # what the tool has downloaded for itself
                msg += "\n\n" + t("uninstall_also", "\n".join(info["also"]))
        if ask(self, t("uninstall"), msg, (("uninstall", "primary"), ("cancel", "ghost")), danger=True) == "uninstall":
            self.tool_settings.locked = True       # nothing may bring the deleted file back
            self.uninstall_app()                   # unlocks them if it can't go through with it

    def reset_settings(self):
        if ask(self, t("reset"), t("reset_q"), (("reset", "primary"), ("cancel", "ghost"))) != "reset":
            return
        if not self.may_reload():
            return
        if not brand.reset():   # resets the appearance only; the tool's own settings are kept
            self._after_reload = t("save_fail")
        self._reload()

    # ── apply settings: rebuild the whole UI behind a loading screen ──
    def may_reload(self):
        """The pages are built again, and their jobs end with them."""
        return self.may_leave(known=[name for name in self.leaving_ends() if name not in self.RELOAD_ENDS])

    def _reload(self):
        self._show_overlay(self._do_reload)

    def _do_reload(self):
        self.focus_set()         # customtkinter gives the focus back later, maybe to a destroyed field
        brand.apply()
        self.anim.speed = self.tool_settings["motion"]
        self._history = []
        self.build(self.current)
        gc.collect()             # the old widgets, while the overlay still hides the pause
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
            if self.content.winfo_width() <= 1:
                return False
            visible = [b for b in self.buttons if b is not None and b.winfo_ismapped()]
            if visible and any(b.winfo_width() <= 1 for b in visible):
                return False
            return True
        except Exception:
            return True

    def _show_overlay(self, then):
        if self._overlay is not None and self._overlay.winfo_exists():
            return self._lift_overlay()    # already reloading
        # A separate borderless top-most window, not a child frame: the UI is
        # rebuilt *behind* it, so none of the re-rendering (new language, colors,
        # scheme) ever shows through while widgets are being recreated.
        self.update_idletasks()
        ov = tk.Toplevel(self)
        ov.overrideredirect(True)
        try:
            ov.attributes("-topmost", True)
            ov.attributes("-alpha", 0.0 if self.anim.enabled else 1.0)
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

        def covered():
            self.update()        # paint the overlay fully before the heavy rebuild
            self.after(20, then)
        widgets._fade(ov, "overlay", 120, 0.0, 1.0, covered)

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
        if self.anim.enabled:
            self.after(250, lambda: self._animate_dots(n + 1))

    def _hide_overlay(self):
        ov = self._overlay

        def gone():
            if ov is not None and ov.winfo_exists():
                ov.destroy()
            self._overlay = None
            message, self._after_reload = self._after_reload, None
            if message:
                toast(self, message, "err", 6000)
            self._prebuild_soon(500)
        if ov is None or not ov.winfo_exists():
            return gone()
        widgets._fade(ov, "overlay", 160, 1.0, 0.0, gone)


class Splash(tk.Canvas):
    """Matrix rain with the l53s name, `seconds` long. A click or any key skips it."""

    def __init__(self, app, seconds=2.9):
        super().__init__(app, bg=C.bg, highlightthickness=0, cursor="hand2")
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self)
        self.bind("<Button-1>", lambda e: self.finish())
        self.bind("<Key>", lambda e: self.finish())
        self.focus_set()
        self.app = app
        self.pace = 2.9 / seconds          # the script below is written for 2.9 seconds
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
        elapsed = (time.time() - self.start) * self.pace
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
        self.create_text(w / 2, h - 28, text=t("skip_hint"), fill=C.muted, font=(self.family, 10), tags="fg")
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
            self.app._focus_view()
