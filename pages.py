"""The modules of the Multitool. Each page: input panel(s), an action row, the output."""
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import core
import media
from core import human
from l53s_ui import Page, Meter, ScrollFrame, button, i18n, label, section, font, t
from l53s_ui import brand, motion, tokens, widgets
from l53s_ui.brand import C
from l53s_ui.widgets import animator, auto_wrap, copyable, smooth_set, tooltip
from guard_pages import (CameraPage, ConnectionsPage, DriversPage, FolderSizePage, KillSwitchPage, RamPage,
                         SandboxPage, WifiPage, restart_as_admin)


class SystemPage(Page):
    key = "sysinfo"
    category = "system"

    def build(self):
        info = core.system_info()
        scroll = ScrollFrame(self, fg_color="transparent", corner_radius=0)
        scroll.pack(fill="both", expand=True)
        p = self._card(scroll, t("host"))
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=tokens.SPACE_L, pady=(0, 10))
        rows = [("computer", t("computer"), info["node"]),
                ("system",   t("cat_system"), info["os"]),
                ("cpu",      "cpu",          "…"),
                ("gpu",      "gpu",          "…"),
                ("driver",   t("driver"),    "…"),
                ("uptime",   t("uptime"),    "")]
        self.vals = {}
        for i, (code, lab, v) in enumerate(rows):
            label(grid, f"{lab.lower():<10}", muted=True).grid(row=i, column=0, sticky="nw", pady=2)
            val = auto_wrap(label(grid, v, anchor="w"), 130)
            val.grid(row=i, column=1, sticky="w", padx=(tokens.SPACE_M, 0), pady=2)
            self.vals[code] = val
        self.uptime = self.vals["uptime"]
        # we can't reliably know the newest driver offline → point to the vendor app
        self.note_line(p, "// " + t("drv_check"), (0, 10))

        # live usage: CPU load + RAM
        p = self._card(scroll, t("usage"))
        self.cpuload = Meter(p, "cpu")
        self.cpuload.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_S))
        self.ram = Meter(p, "mem")
        self.ram.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_L))

        p = self._card(scroll, t("drives"))
        self.drive_box = ctk.CTkFrame(p, fg_color="transparent")
        self.drive_box.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_XS))
        self.drive_note = label(self.drive_box, "…", muted=True)
        self.drive_note.pack(anchor="w", pady=(0, 10))
        self.drives = {}

        # temperatures (best-effort). The last card: they take a moment, and nothing below
        # has to make room when they arrive
        p = self._card(scroll, t("temps"))
        self.temp_box = ctk.CTkFrame(p, fg_color="transparent")
        self.temp_box.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_XS))
        self.temps = {}                 # sensor -> (name label, value label)
        self.temp_wait = label(self.temp_box, "…", muted=True)
        self.temp_wait.grid(row=0, column=0, sticky="w")
        self.note_line(p, "// " + t("temps_note"), (0, 12))

        # Live updates, each on its own cadence: CPU load every 1.5 s, RAM/uptime every 2 s,
        # drives every 5 s and temperatures every 20 s (both in a thread). They only run
        # while the page is on screen, between on_shown() and on_hidden().
        self._live = 0                  # number of the current run, 0 = page is hidden
        self._runs = 0
        self._timers = {}
        self._sensors_at = None
        self._late = []                 # results that came while the page was fading in
        self._prepare()

    def _prepare(self):
        """Fill the page before it is shown for the first time (the app builds it in the
        background), so nothing pops in and moves around once it is open."""
        if hw := core.hardware_fast():
            self._fill_hw(hw)
        else:                              # CPU/GPU/driver never change: ask PowerShell only once
            self.bg(core.hardware, lambda hw: self._fill(self._fill_hw, hw),
                    failed=lambda e: self._fill(self._fill_hw, {}))
        self._show_ram(animate=False)
        self.bg(core.drives, lambda found: self._fill(self._fill_drives, found, False), failed=lambda e: None)

    def _fill(self, func, *args):
        """Results that may change the height wait until the page stands still on the screen."""
        if self._root().entering(self):
            self._late.append((func, args))
        else:
            func(*args)

    def _card(self, parent, title):
        p = self.panel(parent)
        section(p, title).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 6))
        return p

    def on_shown(self):
        self._runs += 1
        run = self._live = self._runs
        late, self._late = self._late, []
        for func, args in late:
            func(*args)
        # the time since the last sample was spent hidden: take a new baseline and drop
        # the value, or the first reading would be the average of that whole time
        core.cpu_load()
        # what the page showed last time stays until then; the first values just replace it
        self._again("cpu", 1000, self._cpu_tick, run, False)
        self._ram_tick(run, False)
        self._load_drives(run, False)
        since = None if self._sensors_at is None else time.monotonic() - self._sensors_at
        if since is None or since >= 20:
            self._load_sensors(run)
        else:
            self._again("sensors", int((20 - since) * 1000), self._load_sensors, run)

    def on_hidden(self):
        self._live = 0
        for job in self._timers.values():
            self.cancel_later(job)
        self._timers.clear()

    def _again(self, name, ms, func, run, *args):
        """Schedule the next func(run), unless the page was hidden since that run began."""
        if run == self._live:
            self._timers[name] = self.later(ms, func, run, *args)

    def _fill_hw(self, hw):
        self.vals["cpu"].configure(text=hw.get("cpu") or "?")
        gpus = hw.get("gpus") or []
        self.vals["gpu"].configure(text="\n".join(g["name"] for g in gpus if g["name"]) or "?")
        lines = []
        for g in gpus:
            bit = " · ".join(x for x in (g["driver"], g["date"]) if x)
            if bit:
                lines.append(bit)
        self.vals["driver"].configure(text="\n".join(lines) or "?")

    def _cpu_tick(self, run, animate=True):
        load = core.cpu_load()             # cheap GetSystemTimes sample
        if isinstance(load, (int, float)):
            self.cpuload.set(load, 100, f"{int(load)} %", animate)
        self._again("cpu", 1500, self._cpu_tick, run)

    def _show_ram(self, animate=True):
        try:
            used, total = core.ram()
            self.ram.set(used, total, t("used_of", human(used), human(total)), animate)
            self.uptime.configure(text=t("uptimef", *core.uptime()))
        except Exception:
            pass

    def _ram_tick(self, run, animate=True):
        self._show_ram(animate)
        self._again("ram", 2000, self._ram_tick, run)

    def _load_drives(self, run, animate=True):
        self.bg(core.drives, lambda found: self._fill_drives(found, animate), failed=lambda e: None,
                always=lambda: self._again("drives", 5000, self._load_drives, run))

    def _fill_drives(self, found, animate=True):
        """Update the drive bars; plugged-in drives get a new one, removed ones disappear."""
        roots = [d for d, _, _ in found]
        if roots != list(self.drives):
            for gone in [d for d in self.drives if d not in roots]:
                self.drives.pop(gone).destroy()
            for m in self.drives.values():
                m.pack_forget()
            self.drives = {d: self.drives.get(d) or Meter(self.drive_box, d) for d in roots}
            for m in self.drives.values():
                m.pack(fill="x", pady=(0, 10))
            if roots:
                self.drive_note.pack_forget()
        if not roots:
            self.drive_note.configure(text=t("no_drives"))
            self.drive_note.pack(anchor="w", pady=(0, 10))
        for d, used, total in found:
            self.drives[d].set(used, total, t("used_of", human(used), human(total)), animate)

    def _load_sensors(self, run):
        self._sensors_at = time.monotonic()
        self.bg(core.sensors, self._fill_sensors, failed=lambda e: self._fill_sensors({}),
                always=lambda: self._again("sensors", 20000, self._load_sensors, run))

    @staticmethod
    def _temp_color(c):
        return C.danger if c >= 85 else C.warn if c >= 70 else C.text

    def _fill_sensors(self, s):
        """Update the values in place; rows are only added or removed with their sensor."""
        rows = {"cpu": ("cpu", s.get("cpu_temp"))}
        gpus = s.get("gpus") or [{"name": "gpu", "temp": None}]
        for kind, items in (("gpu", gpus), ("disk", s.get("disks") or [])):
            for i, item in enumerate(items):
                rows[f"{kind}{i}"] = (item["name"][:30].lower(), item.get("temp"))
        self.temp_wait.grid_forget()
        for key in [k for k in self.temps if k not in rows]:
            for w in self.temps.pop(key):
                w.destroy()
        for i, (key, (name, c)) in enumerate(rows.items()):
            if key not in self.temps:
                self.temps[key] = (label(self.temp_box, "", muted=True), label(self.temp_box, "", anchor="w"))
            lab, val = self.temps[key]
            lab.configure(text=f"{name:<18}")
            known = isinstance(c, (int, float))
            val.configure(text=f"{c:.0f} °C" if known else t("temp_na"),
                          text_color=self._temp_color(c) if known else C.muted)
            lab.grid(row=i, column=0, sticky="w", pady=1)
            val.grid(row=i, column=1, sticky="w", padx=(tokens.SPACE_M, 0), pady=1)


class SortPage(Page):
    key = "sort"
    category = "files"

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.DOWNLOADS)
        _, (self.sort_btn, self.prev_btn) = self.action_row(
            (t("sort_now"), self.sort), [(t("preview"), self.preview)], parent=p)
        self.term = self.terminal()
        self.empty_state(self.term, "e_sort")
        self.on_enter(self.prev_btn, self.folder.entry)

    def _plan(self, cmd, b, other, then):
        """Build the move plan in a thread (it looks at every file), then call then(plan)."""
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self.term.run(f"sort {cmd} \"{folder}\"")
        # category folder names in every language, so an existing "Bilder" is reused
        # after a language switch instead of making a second "Images" next to it
        aliases = {cat: list(i18n.S.get(cat, ())) for cat in list(core.CATEGORIES) + ["c_other"]}

        def done(plan):
            then(plan) if plan else self.term.warn(t("nosort"))
        self.bg(lambda: core.sort_plan(folder, t, aliases), done, other, busy=b)

    def preview(self):
        def show(plan):
            counts = {}
            for _, target in plan:
                counts[target.name] = counts.get(target.name, 0) + 1
            for name, n in sorted(counts.items(), key=lambda x: -x[1]):
                self.term.out(f"    {name:<18} {t('nfiles', n)}")
        self._plan("--dry-run", self.prev_btn, self.sort_btn, show)

    def sort(self):
        def move(plan):
            if self.settings["confirm_sort"] and not self.confirm(t("move_q", len(plan))):
                return self.cancelled()
            self.term.info(t("working"))

            def done(res):
                moved, errors = res
                for e in errors:
                    self.term.err(e)
                self.term.ok(t("sorted", moved))
            self.bg(lambda: core.apply_sort(plan), done, self.prev_btn, busy=self.sort_btn)
        self._plan("--apply", self.sort_btn, self.prev_btn, move)


class _Item:
    """One file in the list of duplicates. The list on screen shows only a part of them."""
    __slots__ = ("path", "size", "on", "box")

    def __init__(self, path, size, on):
        self.path, self.size, self.on, self.box = path, size, on, None

    def set(self, on):
        self.on = on
        if self.box is not None:
            self.box.select() if on else self.box.deselect()


class DuplicatesPage(Page):
    key = "dupes"
    category = "files"
    PAGE_SIZE = 50             # groups per "show more"
    MAX_ROWS = 30              # files shown per group
    SLICE_ROWS = 4             # rows drawn before the window gets a turn

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.DOWNLOADS)
        _, (self.btn, _dupes, _none) = self.action_row(
            (t("scan"), self.scan), [(t("sel_dupes"), self.select_dupes), (t("sel_none"), self.select_none)], parent=p)
        self.bar = ctk.CTkProgressBar(p, height=6)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_M))
        self.on_enter(self.btn, self.folder.entry)

        r = self.row(self, (0, tokens.SPACE_S), padx=0)
        # the destructive action stands at the list it belongs to, next to what it would affect
        self.del_btn = button(r, t("del_sel"), self.delete, kind="danger", height=tokens.H_SMALL)
        self.del_btn.pack(side="right", padx=(tokens.SPACE_M, 0))
        self.summary = label(r, "", muted=True)
        self.summary.pack(side="right")
        self.shown = label(r, "", muted=True)
        self.shown.pack(side="left")
        self.list = ScrollFrame(self, border_width=1, fg_color=C.term)
        self.list.pack(fill="both", expand=True)
        self.groups = []           # [[_Item, …], …], all of them
        self._drawn = self._limit = 0
        self._job_draw = self.more_btn = None
        self.empty_state(self.list, "e_dupes")

    def scan(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self.clear(f"[*] {t('working')}")

        def progress(f):
            smooth_set(self.bar, f)
            self.job_progress(self.btn, f)
        # throttled: a scan reports once per file, far too often to redraw the bar each time
        self.bg(lambda cancel: core.find_duplicates(folder, self.throttled(progress), cancel), self.done,
                self.del_btn, busy=self.btn, cancel=threading.Event(), text=t("job_scan"),
                always=lambda: smooth_set(self.bar, 0, animate=False), failed=self._scan_failed,
                cancelled=lambda: self.clear(f"[!] {t('cancelled')}"))

    def _scan_failed(self, error):
        self.clear()                       # drop the "working" line as well
        self._job_failed(error)

    def clear(self, message=""):
        if self._job_draw:
            self.cancel_later(self._job_draw)
        self._job_draw = self.more_btn = None
        for w in self.list.winfo_children():
            w.destroy()
        self.groups, self._drawn, self._limit = [], 0, 0
        self.shown.configure(text="")
        if message:
            label(self.list, message, muted=True).pack(anchor="w", padx=10, pady=6)
        self.update_summary()

    def done(self, groups):
        self.bar.set(1)
        self.clear()
        if not groups:
            return label(self.list, f"[+] {t('nodupes')}", color=C.accent).pack(anchor="w", padx=10, pady=6)
        # members arrive oldest first; everything but the oldest is preselected
        self.groups = [[_Item(p, size, i > 0) for i, (p, _mtime) in enumerate(members)] for size, members in groups]
        wasted = sum(g[0].size * (len(g) - 1) for g in self.groups)
        label(self.list, f"[+] {t('wasted', len(groups), human(wasted))}", color=C.accent,
              bold=True).pack(anchor="w", padx=10, pady=(6, 2))
        self.update_summary()
        self.more()

    # ── drawing: a few rows at a time, so the window never freezes ──
    def more(self):
        if self.more_btn is not None:
            self.more_btn.destroy()
            self.more_btn = None
        self._limit = min(self._limit + self.PAGE_SIZE, len(self.groups))
        self._draw_more()

    def _draw_more(self):
        self._job_draw = None
        rows = 0
        while self._drawn < self._limit and rows < self.SLICE_ROWS:
            rows += self._draw_group(self._drawn)
            self._drawn += 1
        self.shown.configure(text=t("showing", self._drawn, len(self.groups)))
        if self._drawn < self._limit:
            self._job_draw = self.later(5, self._draw_more)
        elif self._drawn < len(self.groups):
            self.more_btn = button(self.list, t("show_more"), self.more, kind="ghost")
            self.more_btn.pack(pady=tokens.SPACE_L)

    def _draw_group(self, n):
        items = self.groups[n]
        label(self.list, f"┌─ #{n + 1:03d}  {human(items[0].size)}  ×{len(items)}",
              color=C.accent).pack(anchor="w", padx=10, pady=(tokens.SPACE_M, 2))
        box = ctk.CTkFrame(self.list, fg_color="transparent")
        box.pack(fill="x", padx=(26, 10))
        box.grid_columnconfigure(1, weight=1)
        paths = []
        small = widgets.raw_font(self, tokens.FONT_SMALL)
        for i, item in enumerate(items[:self.MAX_ROWS]):
            item.box = ctk.CTkCheckBox(box, text="", width=24, command=lambda it=item: self._toggled(it),
                                       checkbox_width=18, checkbox_height=18)
            item.box.grid(row=i, column=0, pady=2, sticky="nw")
            if item.on:
                item.box.select()
            text = f"{item.path}" + (f"   <{t('oldest')}>" if i == 0 else "")
            path = tk.Label(box, text=text, bg=C.term, fg=C.text, font=small, anchor="w", justify="left",
                            cursor="hand2")
            path.grid(row=i, column=1, sticky="ew", pady=2)
            path.bind("<Button-1>", lambda e, it=item, w=path: self._copy(it, w))
            paths.append(path)
        if len(items) > self.MAX_ROWS:
            label(box, t("group_more", len(items) - self.MAX_ROWS), muted=True).grid(
                row=self.MAX_ROWS, column=1, sticky="w")

        def fit(e):
            for w in paths:
                w.configure(wraplength=max(100, e.width - 60))
        tk.Misc.bind(box, "<Configure>", fit, add="+")
        return len(paths)

    def _copy(self, item, w):
        widgets.copy_text(self, str(item.path))
        w.configure(fg=C.accent)
        w.after(300, lambda: w.winfo_exists() and w.configure(fg=C.text))

    # ── selection: always on the data, so files that aren't drawn yet count as well ──
    def _toggled(self, item):
        item.on = bool(item.box.get())
        self.update_summary()

    def selected(self):
        return [it for g in self.groups for it in g if it.on]

    def update_summary(self):
        sel = self.selected()
        self.summary.configure(text=t("selected", len(sel), human(sum(it.size for it in sel))) if self.groups else "")

    def select_dupes(self):
        for g in self.groups:
            for i, it in enumerate(g):
                it.set(i > 0)
        self.update_summary()

    def select_none(self):
        for g in self.groups:
            for it in g:
                it.set(False)
        self.update_summary()

    def delete(self):
        sel = self.selected()
        if not sel:
            return
        if any(all(it.on for it in g) for g in self.groups):
            return self.toast(t("keepone"), "warn", 5000)
        if self.settings["confirm_recycle"] and not self.confirm(
                t("del_q", len(sel), human(sum(it.size for it in sel))), danger=True):
            return
        paths = [it.path for it in sel]

        def done(res):
            n, cancelled = res
            self.toast(t("del_partial" if cancelled else "deleted", n), "warn" if cancelled else "ok", 5000)
            self.scan()

        def failed(error):
            code = getattr(error, "code", None)
            if code:
                self.toast(t("recycle_fail", code), "err", 8000)
            else:
                self._job_failed(error)
        self.bg(lambda: core.to_recycle_bin(paths), done, self.btn, busy=self.del_btn, failed=failed)


class BiggestPage(Page):
    key = "biggest"
    category = "files"

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.HOME)
        r, (self.btn,) = self.action_row((t("scan"), self.scan), parent=p)
        label(r, f"--{t('howmany').lower()}", muted=True).pack(side="left", padx=(tokens.SPACE_XL, tokens.SPACE_S))
        self.count = ctk.CTkSegmentedButton(r, values=["10", "20", "50", "100"], height=tokens.H_CONTROL, font=font())
        self.count.set("20")
        self.count.pack(side="left")
        self.term = self.terminal()
        self.empty_state(self.term, "e_biggest")
        self.on_enter(self.btn, self.folder.entry)

    def scan(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        top = int(self.count.get())
        self.term.run(f"find \"{folder}\" --largest {top}")
        self.term.info(t("working"))

        def done(res):
            for i, (s, p) in enumerate(res, 1):
                self.term.out_copy(f"  {i:>3}  {human(s):>10}   ", p)
            self.term.info(t("click_copy"))
        self.bg(lambda cancel: core.biggest(folder, top, cancel), done, busy=self.btn, cancel=threading.Event(),
                cancelled=self.cancelled, text=t("job_scan"))


class HashPage(Page):
    key = "checksum"
    category = "files"

    def build(self):
        p = self.panel()
        self.path = tk.StringVar()
        r = self.row(p)
        self.field(r, "FILE")
        button(r, t("pickfile"), self.pick, kind="ghost", height=tokens.H_CONTROL).pack(
            side="right", padx=(tokens.SPACE_S, 0))
        self.file = ctk.CTkEntry(r, textvariable=self.path, height=tokens.H_CONTROL)
        self.file.pack(side="left", fill="x", expand=True)
        _, (self.btn,) = self.action_row((t("compute"), self.compute), parent=p)
        self.on_enter(self.btn, self.file)
        self.initial_focus = self.file

        p = self.panel()
        section(p, "hash").pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 6))
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_L))
        grid.grid_columnconfigure(1, weight=1)
        self.vars, self.ready = {}, False
        for i, name in enumerate(("md5", "sha1", "sha256")):
            label(grid, f"{name:<8}", muted=True).grid(row=i, column=0, sticky="w", pady=tokens.SPACE_XS)
            var = self.vars[name] = tk.StringVar()
            entry = ctk.CTkEntry(grid, textvariable=var, height=tokens.H_CONTROL, state="readonly",
                                 text_color=C.accent)
            entry.grid(row=i, column=1, sticky="ew", padx=(10, 0), pady=tokens.SPACE_XS)
            copyable(entry, lambda v=var: v.get() if self.ready else "")
        label(grid, f"{t('expected'):<8}", muted=True).grid(row=3, column=0, sticky="w", pady=(14, 4))
        self.expected = ctk.CTkEntry(grid, height=tokens.H_CONTROL, placeholder_text=t("hash_ph"))
        self.expected.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=(14, 4))
        self.expected.bind("<KeyRelease>", lambda e: self.check())
        self.result = label(grid, " ", bold=True, size=15)
        self.result.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0), padx=(8, 0))
        self.empty = self.empty_state(self, "e_checksum")

    def pick(self):
        if f := filedialog.askopenfilename():
            self.path.set(f)
            self.compute()

    def compute(self):
        p = Path(self.path.get().strip().strip('"'))
        if not p.is_file():
            return self.reject(t("nofile"), self.file)
        self.empty.pack_forget()
        self.ready = False
        for v in self.vars.values():
            v.set(t("working"))

        def reset():                       # also after an error, or the fields stay "working …"
            for v in self.vars.values():
                v.set("")
            self.verdict("")

        def done(res):
            for name, h in res.items():
                self.vars[name].set(h)
            self.ready = True
            self.check()
        self.bg(lambda cancel: core.hashes(p, cancel), done, busy=self.btn, cancel=threading.Event(),
                cancelled=self.cancelled, always=reset)

    def check(self):
        exp = self.expected.get().strip().lower()
        if not exp or not self.ready:
            return self.verdict("")
        match = exp in (v.get() for v in self.vars.values())
        self.verdict(t("hmatch") if match else t("hnomatch"), match)

    def verdict(self, text, good=False):
        """Fade the result in; a mismatch also shakes its head."""
        if text == self.result.cget("text"):
            return
        self.result.configure(text=text or " ")
        color, anim = C.accent if good else C.danger, animator(self)
        anim.animate("hash fade", 200, motion.ease_out_cubic,
                     lambda p: self.result.configure(text_color=motion.lerp_color(C.panel, color, p)))
        if text and not good and anim.enabled:
            def shake(p):
                step = 0 if p >= 1 else (4, -4)[int(p * 6) % 2]
                self.result.grid_configure(padx=(8 + step, 0))
            anim.animate("hash shake", 240, motion.lerp_time, shake)


class NetworkPage(Page):
    key = "network"
    title_key = "cat_network"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (tokens.SPACE_L, 6))
        self.field(r, "HOST", 50)
        self.ping_btn = button(r, "ping", self.ping, height=tokens.H_CONTROL, width=150)
        self.ping_btn.pack(side="right", padx=(tokens.SPACE_S, 0))
        self.ping_host = ctk.CTkEntry(r, height=tokens.H_CONTROL)
        self.ping_host.insert(0, "google.com")
        self.ping_host.pack(side="left", fill="x", expand=True)

        r = self.row(p, (6, 6))
        self.field(r, "PORT", 50)
        self.port_btn = button(r, t("checkport"), self.check_port, height=tokens.H_CONTROL, width=150)
        self.port_btn.pack(side="right", padx=(tokens.SPACE_S, 0))
        self.port = ctk.CTkEntry(r, height=tokens.H_CONTROL, width=70)
        self.port.insert(0, "80")
        self.port.pack(side="right", padx=(6, 0))
        self.port_host = ctk.CTkEntry(r, height=tokens.H_CONTROL)
        self.port_host.insert(0, "localhost")
        self.port_host.pack(side="left", fill="x", expand=True)
        _, (self.ip_btn, self.speed_btn) = self.action_row((t("myip"), self.my_ip), [(t("speed"), self.speed)],
                                                           parent=p)
        self.on_enter(self.ping_btn, self.ping_host)
        self.on_enter(self.port_btn, self.port_host, self.port)
        self.term = self.terminal()
        self.empty_state(self.term, "e_network")

    def my_ip(self):
        self.term.run("ipconfig --short")

        def work():
            def safe(f):
                try:
                    return f()
                except Exception:
                    return None
            return safe(core.local_ip), safe(core.public_ip)

        def done(res):
            for name, ip in zip((t("local"), t("public")), res):
                if ip:
                    self.term.out_copy(f"[+] {name:<12} ", ip, tag="ok")
                else:
                    self.term.err(f"{name:<12} {t('na')}")
        self.bg(work, done, busy=self.ip_btn)

    def speed(self):
        self.term.run("speedtest --download")
        self.term.info(t("dl"))

        def done(res):
            mbps, total, secs = res
            self.term.ok(f"{mbps:.1f} Mbit/s")
            self.term.out(f"    {human(total)} / {secs:.1f} s", "dim")
        self.bg(core.speedtest, done, busy=self.speed_btn, cancel=threading.Event(), cancelled=self.cancelled)

    def ping(self):
        host = self.ping_host.get().strip()
        if not core.valid_host(host):
            return self.reject(t("invalid"), self.ping_host)
        self.term.run(f"ping -n 4 {host}")
        self.term.info(t("working"))
        self.bg(lambda: core.ping(host), lambda text: self.term.out(text), busy=self.ping_btn)

    def check_port(self):
        host, port = self.port_host.get().strip(), core.parse_port(self.port.get())
        if not core.valid_host(host):
            return self.reject(t("invalid"), self.port_host)
        if port is None:
            return self.reject(t("bad_port"), self.port)
        self.term.run(f"portscan {host}:{port}")

        def done(is_open):
            self.term.ok(t("p_open", port, host)) if is_open else self.term.warn(t("closed", port, host))
        self.bg(lambda: core.port_open(host, port), done, busy=self.port_btn)


class CleanupPage(Page):
    key = "cleanup"
    category = "system"
    ALWAYS_ASK = 1 << 30           # deleting this much for good is confirmed whatever the settings say

    def build(self):
        box = self._box = self.scroll_panels()
        p = self.panel(box)
        section(p, t("emptyf")).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 0))
        self.folder = self.folder_row(p)
        _, (self.scan_btn, self.remove_btn) = self.action_row(
            (t("scan"), self.scan_empty), danger=[(t("remove"), self.remove_empty)], parent=p)
        self.on_enter(self.scan_btn, self.folder.entry)

        p = self.panel(box)
        section(p, t("tempf")).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 0))
        self.note_line(p, str(core.temp_dir()), (tokens.SPACE_XS, 0))
        self.note_line(p, t("temp_note"), (2, 0), color=C.warn)
        r = self.row(p, (tokens.SPACE_S, tokens.SPACE_S))
        label(r, t("age_label"), muted=True).pack(side="left", padx=(0, tokens.SPACE_M))
        self.ages = {t("age_" + a): a for a in core.TEMP_AGES}
        self.age = ctk.CTkSegmentedButton(r, values=list(self.ages), height=tokens.H_CONTROL, font=font(),
                                          command=self._age_changed)
        self.age.set(t("age_" + self.settings["temp_age"]))
        self.age.pack(side="left")
        _, (self.tscan_btn, self.clean_btn) = self.action_row(
            (t("scan"), self.scan_temp), danger=[(t("clean"), self.clean_temp)], parent=p)
        # only there while files are left that couldn't be deleted
        self.rest_row = ctk.CTkFrame(p, fg_color="transparent")
        self.retry_btn = button(self.rest_row, t("tc_retry"), self.retry)
        self.retry_btn.pack(side="left")
        self.admin_btn = button(self.rest_row, t("as_admin"), lambda: restart_as_admin(self), kind="ghost")
        self.reboot_btn = button(self.rest_row, t("tc_reboot"), self.delete_at_restart, kind="danger")
        self.term = self.terminal()
        self.empty_state(self.term, "e_cleanup")
        self.empty, self.left = [], []
        self.temp = None                   # (files, empty folders) of the last scan

    def scan_empty(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self.term.run(f"find \"{folder}\" --empty-dirs")

        def done(res):
            self.empty = res
            for f in res:
                self.term.out(f"    {f}")
            self.term.ok(f"{len(res)}") if res else self.term.ok(t("noempty"))
        self.bg(lambda: core.empty_folders(folder), done, self.remove_btn, busy=self.scan_btn)

    def remove_empty(self):
        if not self.empty:
            return self.scan_empty()
        if not self.confirm(t("rm_q", len(self.empty)), danger=True):
            return
        folders, self.empty = self.empty, []
        self.bg(lambda: core.remove_folders(folders), lambda n: self.term.ok(t("removed", n)),
                self.scan_btn, busy=self.remove_btn)

    def _age_changed(self, name):
        self.settings["temp_age"] = self.ages[name]
        self._root().save_soon()
        self.temp = None                   # the old list belongs to the old choice
        self._show_rest([])

    def _age_args(self):
        age = self.settings["temp_age"]
        return "%TEMP% --all" if age == "all" else f"%TEMP% --older-than {age}"

    def _temp_failed(self, error):
        if isinstance(error, core.UnsafeTemp):
            return self.say(self.term.err, t("tc_unsafe", error))
        self._job_failed(error)

    def scan_temp(self):
        self._show_rest([])
        self.term.run("find " + self._age_args())
        age = self.settings["temp_age"]
        if age == "all":
            self.term.warn(t("age_all_warn"))

        def done(res):
            if age != self.settings["temp_age"]:
                return                     # changed while it was looking
            self.temp = files, folders = res
            limit = 40
            for p, s in files[:limit]:
                self.term.out(f"    {human(s):>9}  {p}")
            if len(files) > limit:
                self.term.out(f"    {t('temp_more', len(files) - limit)}", "dim")
            self.term.ok(t("tempinfo", len(files), human(sum(s for _, s in files)), len(folders)))
        self.bg(lambda cancel: (core.old_temp_files(age, cancel), core.old_empty_folders(age, cancel=cancel)), done,
                self.clean_btn, busy=self.tscan_btn, cancel=threading.Event(), cancelled=self.cancelled,
                failed=self._temp_failed)

    def clean_temp(self):
        if not self.temp or not any(self.temp):
            return self.scan_temp()
        files, _ = self.temp
        size = sum(s for _, s in files)
        # without a minimum age the files may still be needed, so that is always asked as well
        if self.settings["confirm_temp"] or size > self.ALWAYS_ASK or self.settings["temp_age"] in ("all", "1h"):
            if not self.confirm(t("temp_q", len(files), human(size)), danger=True):
                return
        self.temp = None
        self.term.run("rm " + self._age_args())
        self._delete(files, self.clean_btn, self.retry_btn)

    def retry(self):
        """Once more, but only the files that were left."""
        self.term.run("rm --left-over")
        self._delete(self.left, self.retry_btn, self.clean_btn)

    def _delete(self, files, b, other):
        age = self.settings["temp_age"]

        def show(n, total):
            self.term.progress(t("tc_progress", n, total))
            self.job_progress(b, n / total)
        progress = self.throttled(show)
        self.bg(lambda cancel: core.clean_temp(files, age, progress, cancel), self._deleted, self.tscan_btn, other,
                self.reboot_btn, busy=b, cancel=threading.Event(), failed=self._temp_failed)

    def _deleted(self, res):
        """Say what is gone, and explain what isn't."""
        groups = {reason: [f for f in res.left if f[2] == reason] for reason in ("in_use", "denied", "other")}
        if res.deleted or res.folders:
            self.say(self.term.ok, t("tc_done", res.deleted, human(res.freed), res.folders))
        elif res.left:
            self.term.warn(t("tc_nothing"))
        else:
            self.term.ok(t("tc_gone"))
        if res.rest:
            self.term.warn(f"{t('cancelled')}: {t('tc_rest', len(res.rest))}")

        def total(files):
            return len(files), human(sum(f[1] for f in files))
        if used := groups["in_use"]:
            names = ", ".join(res.users[:8]) + (" …" if len(res.users) > 8 else "")
            self.say(self.term.warn, t("tc_used", *total(used)) + (f": {names}" if names else ""))
            self.say(self.term.info, t("tc_close"))
        if groups["denied"]:
            self.say(self.term.warn, t("tc_denied" if core.is_admin() else "tc_need_admin", *total(groups["denied"])))
        if groups["other"]:
            self.term.warn(t("tc_other", *total(groups["other"])))
        for path, size, reason in res.left[:20]:
            self.term.out(f"    {human(size):>9}  {t('tc_r_' + reason):<{self.REASON_W}}  {path}", "dim")
        if len(res.left) > 20:
            self.term.out(f"    {t('temp_more', len(res.left) - 20)}", "dim")
        self.term.to_run()                 # what counts is at the top
        self._show_rest([f[:2] for f in res.left] + res.rest, bool(groups["in_use"]), bool(groups["denied"]))

    REASON_W = 16

    def _show_rest(self, files, used=False, denied=False):
        self.left = files
        for w in (self.admin_btn, self.reboot_btn, self.rest_row):
            w.pack_forget()
        if not files:
            return
        self.rest_row.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_L))
        if denied and not core.is_admin():
            self.admin_btn.pack(side="left", padx=(tokens.SPACE_S, 0))
        if used and core.is_admin():
            self.reboot_btn.pack(side="right")
        self.later(50, self._box.scroll_by, 1 << 20)       # the row may be below the edge

    def delete_at_restart(self):
        files = self.left
        if not self.confirm(t("tc_reboot_q", len(files)), danger=True):
            return
        self.term.run("rm --at-next-restart")

        def done(res):
            marked, failed, young = res
            if marked:
                self.term.ok(t("tc_reboot_done", marked))
            if young:
                self.say(self.term.info, t("tc_reboot_young", young))
            if failed:
                self.term.warn(t("tc_reboot_fail", failed))
        self.bg(lambda: core.delete_at_restart(files), done, self.retry_btn, busy=self.reboot_btn, failed=self._temp_failed)


class NotesPage(Page):
    key = "notes"
    category = "files"

    def build(self):
        self.notes = core.load_notes()
        self.editing = None
        self._exists = {}          # path -> bool, filled off-thread so the search never blocks
        self._rows = {}            # id(note) -> (note, copy of its content, row frame, path label)
        self._search_job = None
        p = self.panel()
        section(p, t("new")).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 0))
        entries = []
        for name, ph, pady in (("NAME", "n_name", (10, 4)), ("PATH", "n_path", (4, 4)), ("NOTE", "n_note", (4, 4))):
            r = self.row(p, pady)
            self.field(r, name, 50)
            if name == "PATH":
                for text, cmd in (("n_file", self.pick_file), ("n_folder", self.pick_folder)):
                    button(r, t(text), cmd, kind="ghost", height=tokens.H_CONTROL).pack(
                        side="right", padx=(tokens.SPACE_S, 0))
            entry = ctk.CTkEntry(r, height=tokens.H_CONTROL, placeholder_text=t(ph))
            entry.pack(side="left", fill="x", expand=True)
            entry.bind("<Escape>", lambda e: self.stop_editing())
            entries.append(entry)
        self.name, self.path, self.note = entries
        _, (self.save_btn, self.stop_btn) = self.action_row((t("save"), self.save), [(t("cancel"), self.stop_editing)],
                                                            parent=p)
        self.stop_btn.pack_forget()
        self.on_enter(self.save_btn, *entries)

        r = self.row(self, (0, tokens.SPACE_S), padx=0)
        self.field(r, "FIND", 50)
        self.count = label(r, "", muted=True)
        self.count.pack(side="right", padx=(tokens.SPACE_M, 0))
        self.search = ctk.CTkEntry(r, height=tokens.H_CONTROL, placeholder_text=t("search"))
        self.search.pack(side="left", fill="x", expand=True)
        self.search.bind("<KeyRelease>", lambda e: self._search_changed())
        self.initial_focus = self.search

        self.list = ScrollFrame(self, border_width=1, fg_color=C.term)
        self.list.pack(fill="both", expand=True)
        self.nothing = label(self.list, f"[*] {t('n_empty')}", muted=True)
        self.render()
        self._recheck_paths()

    def _search_changed(self):
        if self._search_job:
            self.cancel_later(self._search_job)
        self._search_job = self.later(200, self.render)   # debounce: don't re-render per keystroke

    def _recheck_paths(self):
        """Check each note's path once, off the UI thread, so a note on a slow network
        share can't freeze the list or the search box."""
        notes = list(self.notes)

        def work():
            cache = {}
            for n in notes:
                try:
                    cache[n["path"]] = Path(n["path"]).exists()
                except Exception:
                    cache[n["path"]] = False
            return cache

        def done(cache):
            self._exists = cache
            for note, _, _, path_label in self._rows.values():
                self._show_path(note, path_label)
        self.bg(work, done, failed=lambda e: None)

    def pick_folder(self):
        if chosen := filedialog.askdirectory():
            self.set_path(chosen)

    def pick_file(self):
        if chosen := filedialog.askopenfilename():
            self.set_path(chosen)

    def set_path(self, path):
        self.path.delete(0, "end")
        self.path.insert(0, str(Path(path)))
        if not self.name.get().strip():
            self.name.insert(0, Path(path).name or str(path))

    def _store(self, notes):
        """Write the notes; the list in memory only changes if that worked."""
        try:
            core.save_notes(notes)
        except OSError as e:
            self._job_failed(e)
            return False
        self.notes = notes
        self.render()
        return True

    def save(self):
        name, path, note = self.name.get().strip(), self.path.get().strip().strip('"'), self.note.get().strip()
        if not name or not path:
            return self.reject(t("n_need"), *(e for e, v in ((self.name, name), (self.path, path)) if not v))
        if not Path(path).exists():
            return self.reject(t("n_gone", path), self.path)
        lname = name.lower()
        # overwriting a different entry with the same name must be confirmed, not silent
        if any(n["name"].lower() == lname and n["name"] != self.editing for n in self.notes):
            if not self.confirm(t("n_exists", name)):
                return
        notes = [n for n in self.notes if n["name"].lower() != lname and n["name"] != self.editing]
        notes.append({"name": name, "path": path, "note": note})
        notes.sort(key=lambda n: n["name"].lower())
        if self._store(notes):
            self.stop_editing()
            self.toast(t("saved_ok"))
            self._recheck_paths()

    def stop_editing(self):
        """Empty the form; also cancels editing an entry."""
        self.editing = None
        for entry in (self.name, self.path, self.note):
            entry.delete(0, "end")
        self.save_btn.configure(text=widgets.bracket(t("save")))
        self.stop_btn.pack_forget()
        self.search.focus_set()

    def edit(self, n):
        self.editing = n["name"]
        for entry, key in ((self.name, "name"), (self.path, "path"), (self.note, "note")):
            entry.delete(0, "end")
            entry.insert(0, n.get(key, ""))
        self.save_btn.configure(text=widgets.bracket(f"{t('save')} *"))
        self.stop_btn.pack(side="left", padx=(tokens.SPACE_S, 0))
        self.name.focus_set()

    def delete(self, n):
        if self.confirm(t("n_del_q", n["name"]), danger=True):
            self._store([x for x in self.notes if x is not n])

    def open(self, n):
        if not Path(n["path"]).exists():
            return self.toast(t("n_gone", n["path"]), "warn", 5000)
        core.open_in_explorer(n["path"])

    # ── the list: one row per note, made once; searching only packs and unpacks them ──
    def render(self):
        known = {id(n) for n in self.notes}
        for key in [k for k in self._rows if k not in known]:
            self._rows.pop(key)[2].destroy()
        query = self.search.get().strip().lower()
        shown = [n for n in self.notes if query in (n["name"] + n["path"] + (n.get("note") or "")).lower()]
        self.count.configure(text=t("n_count", len(shown)))
        self.nothing.pack_forget()
        if not self.notes:
            self.nothing.pack(anchor="w", padx=10, pady=8)
        for _, _, row, _ in self._rows.values():
            row.pack_forget()
        for n in shown:
            self._row_of(n).pack(fill="x", padx=6, pady=4)

    def _row_of(self, n):
        old = self._rows.get(id(n))
        if old and old[1] == n:
            return old[2]
        if old:
            old[2].destroy()
        item = ctk.CTkFrame(self.list, border_width=1, fg_color=C.panel2)
        buttons = ctk.CTkFrame(item, fg_color="transparent")
        buttons.pack(side="right", padx=10, pady=8)
        button(buttons, t("open"), lambda: self.open(n), height=tokens.H_SMALL).pack(side="left")
        button(buttons, t("edit"), lambda: self.edit(n), kind="ghost", height=tokens.H_SMALL).pack(side="left", padx=6)
        button(buttons, "x", lambda: self.delete(n), kind="danger", width=44, height=tokens.H_SMALL).pack(side="left")
        info = ctk.CTkFrame(item, fg_color="transparent")
        info.pack(side="left", fill="x", expand=True, padx=tokens.SPACE_M, pady=8)
        label(info, f"▸ {n['name']}", color=C.accent, bold=True, size=14, anchor="w").pack(anchor="w")
        path = auto_wrap(label(info, "", size=tokens.FONT_SMALL, anchor="w"), 8)
        path.pack(anchor="w")
        self._show_path(n, path)
        if n.get("note"):
            auto_wrap(label(info, f"// {n['note']}", size=tokens.FONT_SMALL, anchor="w"), 8).pack(anchor="w")
        for w in (item, info, *info.winfo_children()):
            w.bind("<Double-Button-1>", lambda e: self.open(n))
        self._rows[id(n)] = (n, dict(n), item, path)
        return item

    def _show_path(self, n, lab):
        exists = self._exists.get(n["path"], True)   # from the cached check, never blocks here
        lab.configure(text=n["path"] if exists else f"[-] {t('n_missing')}:  {n['path']}",
                      text_color=C.muted if exists else C.danger)


class DownloadPage(Page):
    key = "download"
    category = "media"

    # MP4 resolutions (max height) and MP3 bitrates
    VIDEO_Q = ["Best", "4K", "1440p", "1080p", "720p", "480p", "360p"]
    AUDIO_Q = ["320k", "256k", "192k", "128k"]
    VMAP = {"Best": None, "4K": 2160, "1440p": 1440, "1080p": 1080,
            "720p": 720, "480p": 480, "360p": 360}

    def build(self):
        p = self.panel()
        r = self.row(p, (tokens.SPACE_L, 6))
        self.field(r, "URL", 50)
        self.url = ctk.CTkEntry(r, height=tokens.H_CONTROL, placeholder_text="https://youtube.com/watch?v=…")
        self.url.pack(side="left", fill="x", expand=True)
        self.initial_focus = self.url

        r = self.row(p, (6, 6))
        self.field(r, "FMT", 50)
        self.fmt = ctk.CTkSegmentedButton(r, values=["MP3", "MP4"], height=tokens.H_CONTROL, command=self.switch_fmt)
        self.fmt.set("MP3")
        self.fmt.pack(side="left")
        self.quality = ctk.CTkOptionMenu(r, values=self.VIDEO_Q, height=tokens.H_CONTROL, width=120)
        self.quality.pack(side="left", padx=(10, 0))
        self.cookies = ctk.CTkOptionMenu(r, values=["Off", "Chrome", "Edge", "Firefox", "Brave", "Opera"],
                                         height=tokens.H_CONTROL, width=130)
        self.cookies.set("Off")
        self.cookies.pack(side="right")
        self.field(r, "LOGIN").pack_configure(side="right")
        self.note_line(p, "// " + t("login_hint"), (0, 0))

        self.folder = self.folder_row(p, core.DOWNLOADS)
        _, (self.btn,) = self.action_row((t("download_now"), self.start), parent=p)
        self.on_enter(self.btn, self.url, self.folder.entry)
        self.note_line(p, "// " + t("dl_retry"), (0, tokens.SPACE_XS))
        self.note = self.note_line(p, "", (0, 10))
        self.term = self.terminal()
        self.empty_state(self.term, "e_download")
        self.switch_fmt("MP3")
        self._checked = False

    def on_shown(self):
        self.check_env()

    def switch_fmt(self, value):
        # same dropdown serves both: resolutions for MP4, bitrates for MP3
        video = value == "MP4"
        self.quality.configure(values=self.VIDEO_Q if video else self.AUDIO_Q)
        self.quality.set("Best" if video else "192k")

    def check_env(self):
        """Say what is missing. In a thread: loading yt-dlp takes a second the first time."""
        if self._checked:
            return
        self._checked = True

        def done(found):
            version, ffmpeg = found
            if not version:
                self.note.configure(text="[!] " + t("no_ytdlp"), text_color=C.danger)
            elif not ffmpeg:
                self.note.configure(text="[!] " + t("no_ffmpeg"), text_color=C.warn)
            else:
                self.note.configure(text=f"// yt-dlp {version}  ·  {t('ff_ok')}", text_color=C.muted)
        self.bg(lambda: (media.ytdlp_version(), media.find_ffmpeg()), done, failed=lambda e: None)

    def start(self):
        url = self.url.get().strip()
        if not url:
            return self.reject(t("need_url"), self.url)
        folder = self.get_folder(self.folder)
        if not folder:
            return
        fmt = self.fmt.get().lower()
        qsel = self.quality.get()
        if fmt == "mp4":
            quality, bitrate = self.VMAP.get(qsel), "192"
        else:
            quality, bitrate = None, qsel.rstrip("k")
        browser = self.cookies.get().lower()
        cookies = None if browser == "off" else browser
        self.term.run(f"download --{fmt} -q {qsel} \"{url}\"")

        def show(text):                    # one live line, not thousands
            self.term.progress(text)
            try:
                self.job_progress(self.btn, float(text.split("%")[0]) / 100)
            except ValueError:
                pass
        progress = self.throttled(show)
        lines = {"ok": self.term.ok, "info": self.term.info, "warn": self.term.warn}

        def on_line(tag, text):            # called from the yt-dlp thread
            if tag == "progress":
                progress(text)
            else:
                self.post(lines.get(tag, self.term.out), text)

        def work(cancel):
            if not media.ytdlp_version():
                raise RuntimeError(t("no_ytdlp"))
            return media.download(url, fmt, quality, folder, on_line, cookies, bitrate, cancel)

        def failed(error):
            if isinstance(error, media.BotCheck):
                self.term.err(t("bot_check"))
            elif isinstance(error, media.NeedFfmpeg):
                self.term.err(t("need_ffmpeg"))
            else:
                self.term.error(error)
        self.bg(work, lambda title: self.term.ok(t("dl_saved", title)), busy=self.btn, cancel=threading.Event(),
                cancelled=self.cancelled, failed=failed, text=t("job_download"))


class ConvertPage(Page):
    key = "convert"
    category = "media"

    def build(self):
        p = self.panel()
        self.files = []
        self.folder = self.folder_row(p)
        self.note_line(p, "// " + t("convert_hint"), (0, 6))
        r = self.row(p, (0, 6))
        self.field(r, "BITRATE")
        self.bitrate = ctk.CTkOptionMenu(r, values=["128k", "192k", "256k", "320k"], height=tokens.H_CONTROL, width=110)
        self.bitrate.set("192k")
        self.bitrate.pack(side="left")
        _, (self.btn, self.pick_btn) = self.action_row(
            (t("convert_now"), self.start), [(t("pick_videos"), self.pick)], parent=p)
        self.note = self.note_line(p, "", (0, 10))
        self.term = self.terminal()
        self.empty_state(self.term, "e_convert")
        if not media.find_ffmpeg():
            self.note.configure(text="[!] " + t("no_ffmpeg"), text_color=C.warn)

    def pick(self):
        chosen = filedialog.askopenfilenames(
            filetypes=[("Video / audio", "*.mp4 *.mkv *.avi *.mov *.webm *.m4a *.wav *.flac *.aac"),
                       ("*.*", "*.*")])
        if chosen:
            self.files = list(chosen)
            self.term.run(f"queue {len(self.files)} file(s)")
            for f in self.files:
                self.term.out(f"    {f}")

    def start(self):
        if not self.files:
            return self.pick()
        if not media.find_ffmpeg():
            return self.toast(t("no_ffmpeg"), "warn", 6000)
        # empty folder field = save next to each file (not the current working dir)
        out = None
        if self.folder.get().strip():
            out = self.get_folder(self.folder)
            if not out:
                return
        bitrate = self.bitrate.get()
        files = list(self.files)

        def work(cancel):
            done = 0
            for i, f in enumerate(files):
                self.post(self.job_progress, self.btn, i / len(files))
                try:
                    dest = media.to_mp3(f, out, bitrate, lambda tag, text: self.post(self.term.info, text), cancel)
                    self.post(self.term.ok, f"→ {dest.name}")
                    done += 1
                except media.Cancelled:
                    raise
                except Exception as e:
                    self.post(self.term.error, e, f"{Path(f).name}: ")
            return done

        def finished(done):
            self.term.ok(t("converted", done))
            self.files = []
        self.bg(work, finished, self.pick_btn, busy=self.btn, cancel=threading.Event(), cancelled=self.cancelled,
                text=t("job_convert"))


class BackupPage(Page):
    key = "backup"
    category = "system"

    def build(self):
        p = self.panel()
        section(p, t("bk_create")).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 4))
        self.note_line(p, "// " + t("bk_hint"), (0, 6))
        self.folder = self.folder_row(p, core.DOWNLOADS)
        _, (self.save_btn,) = self.action_row((t("bk_save"), self.save), parent=p)
        self.on_enter(self.save_btn, self.folder.entry)

        p = self.panel()
        section(p, t("bk_restore")).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 4))
        self.note_line(p, "// " + t("bk_restore_hint"), (0, 6))
        _, (self.load_btn,) = self.action_row((t("bk_pick"), self.restore), parent=p)

        self.term = self.terminal()
        self.empty_state(self.term, "e_backup")

    def save(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self._root().save_now()            # what was changed a moment ago belongs in the backup too
        if not core.backup_targets():
            return self.term.err(t("bk_none"))
        self.term.run(f'backup --save "{folder}"')
        self.bg(lambda: core.make_backup(folder),
                lambda path: self.term.ok(t("bk_done", path)), busy=self.save_btn)

    def restore(self):
        path = filedialog.askopenfilename(
            title="l53s backup",
            initialdir=str(core.DOWNLOADS),
            filetypes=[("l53s backup", "*.zip"), ("*.*", "*.*")])
        if not path or not self.confirm(t("bk_confirm"), danger=True):
            return
        app = self._root()
        app.save_now()                     # nothing may be written after the restore any more
        self.term.run(f'backup --restore "{path}"')

        def done(count):
            self.term.ok(t("bk_restored", count))
            # reload the restored data into memory and rebuild the UI, so settings,
            # language and notes can't be overwritten by the still-open old state
            brand.load()
            i18n.load()
            app.load_tool_settings()
            app._reload()
        self.bg(lambda: core.restore_backup(path), done, busy=self.load_btn,
                failed=lambda e: self.term.err(t("bk_bad")))


class IPLookupPage(Page):
    key = "iplookup"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (tokens.SPACE_L, tokens.SPACE_L))
        self.field(r, "IP", 50)
        self.look_btn = button(r, t("lookup"), self.lookup, height=tokens.H_CONTROL, width=150)
        self.look_btn.pack(side="right", padx=(tokens.SPACE_S, 0))
        self.ip_entry = ctk.CTkEntry(r, height=tokens.H_CONTROL)
        self.ip_entry.pack(side="left", fill="x", expand=True)
        self.on_enter(self.look_btn, self.ip_entry)
        self.initial_focus = self.ip_entry
        self.term = self.terminal()
        self.empty_state(self.term, "e_iplookup")

    def lookup(self):
        target = self.ip_entry.get().strip()
        if not core.valid_host(target):
            return self.reject(t("invalid"), self.ip_entry)
        self.term.run(f"iplookup {target}")
        self.term.info(t("working"))

        def done(d):
            self.term.out_copy("[+] ", d.get("query", target), tag="ok")
            loc = ", ".join(x for x in (d.get("city"), d.get("regionName"), d.get("country")) if x)
            if d.get("zip"):
                loc = f"{loc}  {d['zip']}"
            rows = [
                (t("f_loc"), loc),
                (t("f_coords"), f"{d.get('lat')}, {d.get('lon')}" if d.get("lat") is not None else ""),
                (t("f_tz"), d.get("timezone", "")),
                (t("f_isp"), d.get("isp", "")),
                (t("f_org"), d.get("org", "")),
                (t("f_asn"), d.get("as", "")),
                (t("f_rdns"), d.get("reverse", "")),
            ]
            for name, val in rows:
                if val:
                    self.term.out(f"  {name:<10} {val}", "dim")
            flags = []
            if d.get("proxy"):
                flags.append(t("flag_proxy"))
            if d.get("hosting"):
                flags.append(t("flag_host"))
            if d.get("mobile"):
                flags.append(t("flag_mobile"))
            if flags:
                self.term.warn(f"  {t('f_flags')}: " + ", ".join(flags))
        self.bg(lambda: core.ip_lookup(target), done, busy=self.look_btn)


class ProxyCheckPage(Page):
    key = "proxychk"
    category = "network"

    def build(self):
        p = self.panel()
        box = self.row(p, (tokens.SPACE_M, 0))
        self.text = ctk.CTkTextbox(box, height=130, font=font(), fg_color=C.term,
                                   border_width=1, border_color=C.line)
        self.text.pack(fill="x")
        self.note_line(p, f"// {t('p_paste')}", (tokens.SPACE_XS, 0))
        r, (self.check_btn, self.load_btn) = self.action_row(
            (t("p_check"), self.check), [(t("p_loadfile"), self.load_file)], parent=p)
        self.bar = ctk.CTkProgressBar(r, height=6)
        self.bar.set(0)
        self.bar.pack(side="left", fill="x", expand=True, padx=(tokens.SPACE_L, 0))
        self.on_enter(self.check_btn, self.text, seq="<Control-Return>")
        self.term = self.terminal()
        self.empty_state(self.term, "e_proxychk")

    def load_file(self):
        path = filedialog.askopenfilename(filetypes=[("Text", "*.txt *.csv *.log"), ("*.*", "*.*")])
        if not path:
            return

        def done(content):
            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)
        self.bg(lambda: Path(path).read_text(encoding="utf-8", errors="ignore"), done, self.load_btn)

    def check(self):
        proxies = core.parse_proxies(self.text.get("1.0", "end"))
        if not proxies:
            return self.reject(t("p_none"), self.text)
        self.term.run("proxycheck")
        self.term.info(t("p_found", len(proxies)))
        if any((px.get("scheme") or "").startswith("socks") for px in proxies):
            self.term.warn(t("p_socks"))      # SOCKS are parsed but not tested

        def show(done, total):
            self.term.progress(t("p_progress", done, total))          # live "12/80 checked"
            smooth_set(self.bar, done / total)
            self.job_progress(self.check_btn, done / total)
        progress = self.throttled(show)

        def done(res):
            alive = sorted((r for r in res if r["ok"]), key=lambda r: r["ms"])
            dead = [r for r in res if not r["ok"]]
            if alive:
                self.term.info(t("p_alive_h", len(alive)))
                for r in alive:
                    self.term.ok(f"  + {r['proxy']:<30} {r['ms']} ms  {r.get('ip', '')}")
            if dead:
                self.term.info(t("p_dead_h", len(dead)))
                for r in dead:
                    self.term.out(f"  x {r['proxy']:<30} {r.get('err', '')}", "dim")
            self.term.out("")
            self.term.ok(t("p_summary", len(alive), len(dead), len(res)))
        self.bg(lambda cancel: core.check_proxies(proxies, on_result=lambda n, total, r: progress(n, total),
                                                  cancel=cancel),
                done, self.load_btn, busy=self.check_btn, cancel=threading.Event(), cancelled=self.cancelled,
                always=lambda: smooth_set(self.bar, 0, animate=False), text=t("job_check"))


class LinkScanPage(Page):
    key = "linkscan"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (tokens.SPACE_L, 6))
        self.field(r, "URL", 50)
        self.scan_btn = button(r, t("scan"), self.scan, height=tokens.H_CONTROL, width=150)
        self.scan_btn.pack(side="right", padx=(tokens.SPACE_S, 0))
        self.url_entry = ctk.CTkEntry(r, height=tokens.H_CONTROL)
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.on_enter(self.scan_btn, self.url_entry)
        self.initial_focus = self.url_entry
        # URL-only by default; following redirects actually opens the link (opt-in)
        r2 = self.row(p, (0, 2))
        self.follow_sw = ctk.CTkSwitch(r2, text=t("ls_follow"), font=font(), progress_color=C.accent)
        self.follow_sw.pack(side="left")
        self.note_line(p, t("ls_note"), (0, 10))
        self.term = self.terminal()
        self.empty_state(self.term, "e_linkscan")

    def scan(self):
        url = self.url_entry.get().strip()
        if not url:
            return self.reject(t("need_url"), self.url_entry)
        fetch = bool(self.follow_sw.get())
        if fetch and not self.confirm(t("ls_warn") + "\n\n" + url):
            return
        self.term.run(f"linkscan {url}")
        self.term.info(t("working"))

        def done(d):
            if d.get("fetched"):
                self.term.out(f"  {t('sc_fetched')}", "dim")
                self.term.out(f"  {t('sc_final')}: {d['final']}", "dim")
                if len(d["chain"]) > 1:
                    for i, u in enumerate(d["chain"]):
                        self.term.out(f"    {i}. {u}", "dim")
            else:
                self.term.out(f"  {t('sc_urlonly')}", "dim")
            if d["flags"]:
                self.term.out("")
                for f in d["flags"]:
                    msg = t("sc_" + f["code"], f["info"]) if f["info"] else t("sc_" + f["code"])
                    line = f"  [{f['sev']}] {msg}"
                    (self.term.err if f["sev"] == "high" else
                     self.term.warn if f["sev"] == "med" else self.term.out)(line)
            self.term.out("")
            v = d["verdict"]
            verdict_fn = {"high": self.term.err, "med": self.term.warn, "low": self.term.info,
                          "clean": self.term.ok, "invalid": self.term.err}[v]
            verdict_fn(f"==> {t('v_' + v)}")
        self.bg(lambda: core.scan_link(url, fetch=fetch), done, busy=self.scan_btn)


class TerminalPage(Page):
    key = "terminal"
    category = "system"

    def build(self):
        self.session = None
        self._session_id = 0
        self._hist = list(self.settings["term_history_items"]) if self.settings["term_history"] else []
        self._hix = len(self._hist)
        top = self.panel()
        r = self.row(top, (tokens.SPACE_M, 10))
        self.shell_sel = ctk.CTkSegmentedButton(r, values=[t("trm_ps"), t("trm_cmd")],
                                                command=lambda *_: self._restart())
        self.shell_sel.set(t("trm_ps" if self.settings["term_default_shell"] == "powershell" else "trm_cmd"))
        self.shell_sel.pack(side="left")
        self.admin_sw = ctk.CTkSwitch(r, text=t("trm_admin"), command=self._toggle_admin,
                                      font=font(), progress_color=C.accent)
        self.admin_sw.pack(side="left", padx=tokens.SPACE_L)
        if core.is_admin():
            self.admin_sw.select()
            self.admin_sw.configure(state="disabled")
        button(r, t("trm_restart"), self._restart, kind="ghost").pack(side="right")
        # shortcuts bar: saved multi-command macros, one click runs them all in order
        self._shortcuts = [dict(name=sc["name"], commands=list(sc["commands"]))
                           for sc in self.settings["shortcuts"]]
        self._sc_bar = ctk.CTkScrollableFrame(self, orientation="horizontal", height=52, fg_color="transparent")
        self._sc_bar.pack(fill="x", pady=(0, 6))
        self._render_shortcuts()
        # input row pinned to the bottom, terminal fills the space above it
        inp = ctk.CTkFrame(self, fg_color="transparent")
        inp.pack(side="bottom", fill="x", pady=(10, 0))
        label(inp, ">", color=C.accent, bold=True, width=22, anchor="w").pack(side="left")
        button(inp, t("trm_clear"), self.clear, kind="ghost", height=tokens.H_CONTROL).pack(
            side="right", padx=(tokens.SPACE_S, 0))
        button(inp, t("trm_send"), self._send, height=tokens.H_CONTROL).pack(side="right", padx=(10, 0))
        self.cmd = ctk.CTkEntry(inp, height=tokens.H_CONTROL, placeholder_text=t("trm_cmd_ph"))
        self.cmd.pack(side="left", fill="x", expand=True)
        self.cmd.bind("<Return>", lambda e: self._send())
        self.cmd.bind("<Up>", self._hist_up)
        self.cmd.bind("<Down>", self._hist_down)
        self.initial_focus = self.cmd
        self.term = self.terminal()
        self.term.enable_input(self._submit_from_terminal)
        for w in (self.cmd, self.term):
            w.bind("<Control-l>", self._clear_key)
            w.bind("<Control-L>", self._clear_key)
        self.term.hint(t("e_terminal"))
        # a session keeps the job queue open for as long as it lives: look for output less
        # often while it is silent, and even less while the page isn't shown
        self._ui_idle_ms = 500

    def on_shown(self):
        self._ui_idle_ms = 250
        if self._session_id == 0:
            self._restart()                # the shell starts when the page is opened for the first time
        elif self._ui_timer is not None:
            self.ui_wake()

    def on_hidden(self):
        self._ui_idle_ms = 500

    def _shell(self):
        return "powershell" if self.shell_sel.get() == t("trm_ps") else "cmd"

    def _toggle_admin(self):
        if core.is_admin():
            self.admin_sw.select()
            return
        if not self.admin_sw.get():
            return
        if self.confirm(t("trm_admin_q")):
            try:
                core.relaunch_as_admin()
                top = self.winfo_toplevel()
                top.after(200, top.destroy)
            except Exception as e:
                self.admin_sw.deselect()
                self.term.error(e)
        else:
            self.admin_sw.deselect()

    # ── the session ──
    def _close_session(self):
        if getattr(self, "session", None):
            self.session.close()
        self.session = None

    def _restart(self):
        self._close_session()
        self.term.clear()
        shell = self._shell()
        adm = "  (Administrator)" if core.is_admin() else ""
        self.term.write(f"[ {shell}{adm} ]\n", "dim")
        # each session gets a number: whatever an old one still prints is ignored
        self._session_id += 1
        sid = self._session_id
        try:
            self.session = core.ShellSession(
                shell, on_output=lambda text: self.post(self._on_output, sid, text),
                on_exit=lambda: self.post(self.ui_end))
        except Exception as e:
            return self.term.error(e)
        self.ui_begin()                    # listen until on_exit

    def _on_output(self, sid, text):
        if sid != self._session_id or self.session is None:
            return
        if text:
            self.term.write_ansi(text)
        # a prompt may be held back because an echo is expected behind it; if nothing
        # follows, the line went to a program and the prompt is shown after all
        if waiting := self.session.held_back():
            self.later(150, self._release, sid, waiting)

    def _release(self, sid, waiting):
        if sid == self._session_id and self.session and self.session.held_back() == waiting:
            self.term.write_ansi(self.session.release_held())

    def clear(self):
        """Empty the screen but keep the prompt."""
        line = self.term.line_before()
        self.term.clear()
        if core.is_cmd_prompt(line):
            self.term.write(line)

    def _clear_key(self, _):
        self.clear()
        return "break"

    def _at_prompt(self, typed=0):
        """True if cmd's prompt stands right in front of the input (or in front of the
        last `typed` characters), i.e. no program is running that would read the line."""
        return core.is_cmd_prompt(self.term.line_before(typed))

    def _run_command(self, command, echo=True):
        """One rule for every command, typed here or there, one line or a block: all of its
        lines are shown at once by this page, and ShellSession leaves out what cmd repeats."""
        if not self.session or not self.session.alive:
            self._restart()
        self._remember(command)
        at_prompt = self._at_prompt(0 if echo else len(command) + 1)
        if echo:
            self.term.write(command + "\n", "hl")
        self.term.jump_to_end()
        if self.session:
            self.session.send(command, shown=True, at_prompt=at_prompt)
            self.ui_wake()

    def _send(self):
        self._run_command(self.cmd.get(), echo=True)
        self.cmd.delete(0, "end")

    def _submit_from_terminal(self, text):
        # text is already visible in the terminal (typed/pasted there), so don't echo
        self._run_command(text, echo=False)

    # ── history ──
    def _remember(self, command):
        if command.strip() and (not self._hist or self._hist[-1] != command):
            self._hist = (self._hist + [command])[-200:]
            if self.settings["term_history"]:
                self.settings["term_history_items"] = self._hist
                self._root().save_soon()
        self._hix = len(self._hist)

    def _hist_up(self, _):
        if self._hist:
            self._hix = max(0, self._hix - 1)
            self.cmd.delete(0, "end")
            self.cmd.insert(0, self._hist[self._hix])
        return "break"

    def _hist_down(self, _):
        if not self._hist:
            return "break"
        self._hix = min(len(self._hist), self._hix + 1)
        self.cmd.delete(0, "end")
        if self._hix < len(self._hist):
            self.cmd.insert(0, self._hist[self._hix])
        return "break"

    # ── shortcuts (saved multi-command macros) ──
    def _render_shortcuts(self):
        for w in self._sc_bar.winfo_children():
            w.destroy()
        label(self._sc_bar, f"{t('sk_label')}:", muted=True, size=tokens.FONT_SMALL).pack(side="left", padx=(2, 8))
        for idx, sc in enumerate(self._shortcuts):
            b = button(self._sc_bar, f"▶ {sc['name']}", lambda i=idx: self._run_shortcut(i),
                       kind="ghost", height=tokens.H_SMALL)
            b.pack(side="left", padx=4)
            b.bind("<Button-3>", lambda e, i=idx: self._sc_menu(e, i))
            tooltip(b, "sk_hint")
        add = button(self._sc_bar, "+", self._shortcut_dialog, height=tokens.H_SMALL, width=42)
        add.pack(side="left", padx=(8, 2))
        tooltip(add, "sk_title")

    def _save_shortcuts(self):
        self.settings["shortcuts"] = [dict(name=sc["name"], commands=list(sc["commands"]))
                                      for sc in self._shortcuts]
        self._root().save_now()

    def _run_shortcut(self, i):
        sc = self._shortcuts[i]
        if not self.session or not self.session.alive:
            self._restart()
        at_prompt = self._at_prompt()
        self.term.write(f"\n[ {sc['name']} ]\n", "ok")
        for n, cmd in enumerate(sc["commands"], 1):
            self.term.write(f"{n}. {cmd}\n", "dim")
        if self.session:
            # The list above is an overview, not input, so here cmd shows each command itself
            # right where its output begins. An empty line first gives it a fresh prompt.
            if at_prompt:
                self.session.send("", shown=True)
            self.session.send("\n".join(sc["commands"]))
            self.ui_wake()

    def _delete_shortcut(self, i):
        if self.confirm(t("sk_del_q", self._shortcuts[i]["name"]), danger=True):
            del self._shortcuts[i]
            self._save_shortcuts()
            self._render_shortcuts()

    def _sc_menu(self, e, i):
        m = tk.Menu(self, tearoff=0)
        m.add_command(label=t("edit"), command=lambda: self._shortcut_dialog(i))
        m.add_command(label=t("sk_delete"), command=lambda: self._delete_shortcut(i))
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    def _shortcut_dialog(self, index=None):
        editing = isinstance(index, int)
        dlg = ctk.CTkToplevel(self)
        dlg.title("l53s")
        dlg.geometry("560x440")
        dlg.transient(self.winfo_toplevel())
        dlg.after(20, dlg.grab_set)
        label(dlg, t("sk_edit_title") if editing else t("sk_title"),
              color=C.accent, size=18, bold=True).pack(anchor="w", padx=20, pady=(18, 10))
        name = ctk.CTkEntry(dlg, height=tokens.H_CONTROL, placeholder_text=t("sk_name"))
        name.pack(fill="x", padx=20)
        label(dlg, f"// {t('sk_cmds')}", muted=True, size=tokens.FONT_SMALL).pack(anchor="w", padx=20, pady=(12, 4))
        btns = ctk.CTkFrame(dlg, fg_color="transparent")
        btns.pack(side="bottom", fill="x", padx=20, pady=tokens.SPACE_L)
        box = ctk.CTkTextbox(dlg, height=200, font=font())
        box.pack(fill="both", expand=True, padx=20)
        if editing:
            sc = self._shortcuts[index]
            name.insert(0, sc["name"])
            box.insert("1.0", "\n".join(sc["commands"]))
        button(btns, t("cancel"), dlg.destroy, kind="ghost", width=120).pack(side="right", padx=(8, 0))
        problem = label(btns, "", color=C.warn, size=tokens.FONT_SMALL, wraplength=230, justify="left")
        problem.pack(side="left")

        def save(_=None):
            nm = name.get().strip()
            cmds = [ln for ln in box.get("1.0", "end").splitlines() if ln.strip()]
            if not nm or not cmds:
                problem.configure(text=t("sk_req"))        # a toast would be hidden behind the dialog
                for w, bad in ((name, not nm), (box, not cmds)):
                    if bad:
                        widgets.flag_field(w)
                return "break"
            entry = {"name": nm, "commands": cmds}
            if editing:
                self._shortcuts[index] = entry
            else:
                self._shortcuts.append(entry)
            self._save_shortcuts()
            self._render_shortcuts()
            dlg.destroy()
            return "break"
        button(btns, t("save"), save, width=150).pack(side="right")
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        for w in (name, box):
            w.bind("<Control-Return>", save)
        name.focus_set()

    def destroy(self):
        self._close_session()
        super().destroy()


PAGES = [SystemPage, CleanupPage, BackupPage, TerminalPage, RamPage, NotesPage, SortPage, DuplicatesPage,
         BiggestPage, FolderSizePage, HashPage, DownloadPage, ConvertPage, NetworkPage, ConnectionsPage,
         IPLookupPage, ProxyCheckPage, LinkScanPage, DriversPage, WifiPage, SandboxPage, CameraPage,
         KillSwitchPage]
