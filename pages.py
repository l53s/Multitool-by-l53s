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
from l53s_ui import Page, button, i18n, label, section, font, t
from l53s_ui import brand, motion, tokens, widgets
from l53s_ui.brand import C
from l53s_ui.canvaslist import CanvasList, CardCanvas
from l53s_ui.widgets import animator, copyable, smooth_set, tooltip
from guard_pages import (CameraPage, ConnectionsPage, DriversPage, FolderSizePage, KillSwitchPage, RamPage,
                         SandboxPage, TaskManagerPage, WifiPage, restart_as_admin)


class SystemPage(Page):
    key = "sysinfo"
    category = "system"

    def build(self):
        info = core.system_info()
        self.view = CardCanvas(self)
        self.view.pack(fill="both", expand=True)
        self.initial_focus = self.view.canvas
        self.drives, self.temps = (), ()       # what there is; the values are in self.view
        for key, value in (("computer", info["node"]), ("system", info["os"]), ("cpu", "…"), ("gpu", "…"), ("driver", "…"),
                           ("no_drives", "…"), ("no_temps", "…")):
            self.view.fact(key, value, C.muted if key.startswith("no_") else None)
        self._cards()

        # Live updates, each on its own cadence: CPU load every 1.5 s, RAM/uptime every 2 s,
        # drives every 5 s and temperatures every 20 s (both in a thread). They only run
        # while the page is on screen, between on_shown() and on_hidden().
        self._live = 0                  # number of the current run, 0 = page is hidden
        self._runs = 0
        self._timers = {}
        self._sensors_at = None
        self._late = []                 # results that came while the page was fading in
        self._prepare()

    def _cards(self):
        """What the page consists of; it is only laid out again if that has changed."""
        self.view.set([
            # we can't reliably know the newest driver offline → point to the vendor app
            (t("host"), [("fact", key, name) for key, name in (
                ("computer", t("computer").lower()), ("system", t("cat_system").lower()), ("cpu", "cpu"), ("gpu", "gpu"),
                ("driver", t("driver").lower()), ("uptime", t("uptime").lower()))], "// " + t("drv_check")),
            (t("usage"), [("bar", "load", "cpu"), ("bar", "ram", "mem")], None),
            (t("drives"), [("bar", "drive " + d, d) for d in self.drives] or [("fact", "no_drives", "")], None),
            # the last card: temperatures take a moment, and nothing below has to make room
            (t("temps"), [("fact", key, name) for key, name in self.temps] or [("fact", "no_temps", "")],
             "// " + t("temps_note"))])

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
        self.view.fact("cpu", hw.get("cpu") or "?")
        gpus = hw.get("gpus") or []
        self.view.fact("gpu", "\n".join(g["name"] for g in gpus if g["name"]) or "?")
        lines = []
        for g in gpus:
            bit = " · ".join(x for x in (g["driver"], g["date"]) if x)
            if bit:
                lines.append(bit)
        self.view.fact("driver", "\n".join(lines) or "?")

    def _cpu_tick(self, run, animate=True):
        load = core.cpu_load()             # cheap GetSystemTimes sample
        if isinstance(load, (int, float)):
            self.view.bar("load", load, 100, "", animate)
        self._again("cpu", 1500, self._cpu_tick, run)

    def _show_ram(self, animate=True):
        try:
            used, total = core.ram()
            self.view.bar("ram", used, total, t("used_of", human(used), human(total)), animate)
            self.view.fact("uptime", t("uptimef", *core.uptime()))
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
        for d, used, total in found:
            self.view.bar("drive " + d, used, total, t("used_of", human(used), human(total)), animate and d in self.drives)
        self.drives = tuple(d for d, _, _ in found)
        if not found:
            self.view.fact("no_drives", t("no_drives"), C.muted)
        self._cards()

    def _load_sensors(self, run):
        self._sensors_at = time.monotonic()
        self.bg(core.sensors, self._fill_sensors, failed=lambda e: self._fill_sensors({}),
                always=lambda: self._again("sensors", 20000, self._load_sensors, run))

    @staticmethod
    def _temp_color(c):
        return C.danger if c >= 85 else C.warn if c >= 70 else C.text

    def _fill_sensors(self, s):
        """Update the values; rows are only added or removed with their sensor."""
        found = {"cpu": ("cpu", s.get("cpu_temp"))}
        gpus = s.get("gpus") or [{"name": "gpu", "temp": None}]
        for kind, items in (("gpu", gpus), ("disk", s.get("disks") or [])):
            for i, item in enumerate(items):
                found[f"{kind}{i}"] = (item["name"][:30].lower(), item.get("temp"))
        for key, (_, c) in found.items():
            known = isinstance(c, (int, float))
            self.view.fact("temp " + key, f"{c:.0f} °C" if known else t("temp_na"), self._temp_color(c) if known else C.muted)
        self.temps = tuple(("temp " + key, name) for key, (name, _) in found.items())
        self._cards()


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
        # category folder names in every language, so an existing "Bilder" is reused
        # after a language switch instead of making a second "Images" next to it
        aliases = {cat: list(i18n.S.get(cat, ())) for cat in list(core.CATEGORIES) + ["c_other"]}

        def done(plan):
            then(plan) if plan else self.term.warn(t("nosort"))

        def go(folder):
            self.term.run(f"sort {cmd} \"{folder}\"")
            self.bg(lambda: core.sort_plan(folder, t, aliases), done, other, busy=b)
        self.with_folder(self.folder, go, b)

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
    """One file in the list of duplicates."""
    __slots__ = ("path", "size", "mtime", "on", "first")

    def __init__(self, path, size, mtime, first):
        self.path, self.size, self.mtime, self.first = path, size, mtime, first
        self.on = not first                # everything but the oldest is preselected


class DuplicatesPage(Page):
    key = "dupes"
    category = "files"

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
        self.list = CanvasList(self, self)
        self.list.pack(fill="both", expand=True)
        self.groups = []           # [[_Item, …], …]
        self.clear(t("e_dupes"))

    def scan(self):
        self.with_folder(self.folder, self._scan, self.btn)

    def _scan(self, folder):
        self.clear(f"[*] {t('working')}")
        unread, online = [], []

        def progress(f):
            smooth_set(self.bar, f)
            self.job_progress(self.btn, f)
        # throttled: a scan reports once per file, far too often to redraw the bar each time
        self.bg(lambda cancel: core.find_duplicates(folder, self.throttled(progress), cancel, unread, online),
                lambda groups: self.done(groups, len(unread), len(online)),
                self.del_btn, busy=self.btn, cancel=threading.Event(), text=t("job_scan"),
                always=lambda: smooth_set(self.bar, 0, animate=False), failed=self._scan_failed,
                cancelled=lambda: self.clear(f"[!] {t('cancelled')}"))

    def _scan_failed(self, error):
        self.clear()                       # drop the "working" line as well
        self._job_failed(error)

    def clear(self, message=""):
        self.groups = []
        self.list.set_items([message] if message else [])
        self.update_summary()

    def done(self, groups, unread=0, online=0):
        self.bar.set(1)
        self.clear()
        missing = [f"[!] {t(key, n)}" for key, n in (("fs_unread", unread), ("dup_online", online)) if n]
        if not groups:
            return self.list.set_items([f"[+] {t('nodupes')}", *missing])
        # members arrive oldest first
        self.groups = [[_Item(p, size, mtime, i == 0) for i, (p, mtime) in enumerate(members)] for size, members in groups]
        wasted = sum(g[0].size * (len(g) - 1) for g in self.groups)
        lines = [f"[+] {t('wasted', len(groups), human(wasted))}", *missing]
        for n, g in enumerate(self.groups, 1):
            lines += [f"┌─ #{n:03d}  {human(g[0].size)}  ×{len(g)}", *g]
        self.list.set_items(lines)
        self.update_summary()

    # ── the list: a string is a heading or a message, an _Item is a file (see CanvasList)
    def _path_lines(self, view, item):
        text = str(item.path) + (f"   <{t('oldest')}>" if item.first else "")
        return view.wrap(text, view.width - view.px(76), tokens.FONT_SMALL)

    def row_height(self, view, item):
        if isinstance(item, str):
            return view.font()[2] * len(view.wrap(item, view.width - view.px(24))) + view.px(14)
        return view.font(tokens.FONT_SMALL)[2] * len(self._path_lines(view, item)) + view.px(8)

    def draw_row(self, row, item):
        view, px = row.view, row.view.px
        if isinstance(item, str):
            strong = item.startswith(("[+]", "┌"))
            return row.text(px(12), px(10), view.wrap(item, view.width - px(24)), C.accent if strong else C.muted,
                            bold=item.startswith("[+]"))
        box = row.action(lambda: self._toggle(item))
        # wider than the sign, so it is easy to hit
        row.box(px(20), 0, px(54), px(24), C.term, "", box)
        row.text(px(37), px(3) + view.font(tokens.FONT_SMALL)[2] / 2, "☑" if item.on else "☐", C.accent if item.on else C.muted,
                 18, part=box, hover=C.text, anchor="center")
        row.text(px(60), px(3), self._path_lines(view, item), C.text, tokens.FONT_SMALL,
                 part=row.action(lambda: widgets.copy_text(self, str(item.path))), hover=C.accent)

    def row_selectable(self, item):
        return not isinstance(item, str)

    def row_key(self, item, what):
        if what == "space":
            self._toggle(item)
        elif what == "enter" and not isinstance(item, str):
            widgets.copy_text(self, str(item.path))

    # ── selection ──
    def _toggle(self, item):
        item.on = not item.on
        self.list.redraw(item)
        self.update_summary()

    def selected(self):
        return [it for g in self.groups for it in g if it.on]

    def update_summary(self):
        sel = self.selected()
        self.summary.configure(text=t("selected", len(sel), human(sum(it.size for it in sel))) if self.groups else "")

    def select_dupes(self):
        for g in self.groups:
            for it in g:
                it.on = not it.first
        self.list.redraw()
        self.update_summary()

    def select_none(self):
        for g in self.groups:
            for it in g:
                it.on = False
        self.list.redraw()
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
        groups = [[(it.path, it.size, it.mtime, it.on) for it in g] for g in self.groups if any(it.on for it in g)]
        window = int(self._root().wm_frame(), 16)

        def work():
            paths, skipped = core.safe_to_delete(groups)         # minutes may have passed since the scan
            return (*core.to_recycle_bin(paths, window), len(skipped))

        def done(res):
            n, cancelled, skipped = res
            self.toast(t("del_partial" if cancelled else "deleted", n), "warn" if cancelled else "ok", 5000)
            if skipped:
                self.toast(t("del_changed", skipped), "warn", 10000)
            self.scan()

        def failed(error):
            code = getattr(error, "code", None)
            if code:
                self.toast(t("recycle_fail", code), "err", 8000)
            else:
                self._job_failed(error)
        self.bg(work, done, self.btn, busy=self.del_btn, failed=failed)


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
        self.with_folder(self.folder, self._scan, self.btn)

    def _scan(self, folder):
        top, unread = int(self.count.get()), []
        self.term.run(f"find \"{folder}\" --largest {top}")
        self.term.info(t("working"))

        def done(res):
            for i, (s, p) in enumerate(res, 1):
                self.term.out_copy(f"  {i:>3}  {human(s):>10}   ", p)
            self.term.info(t("click_copy"))
            if unread:
                self.term.info(t("fs_unread", len(unread)))
        self.bg(lambda cancel: core.biggest(folder, top, cancel, unread), done, busy=self.btn, cancel=threading.Event(),
                cancelled=self.cancelled, text=t("job_scan"))


class HashPage(Page):
    key = "checksum"
    category = "files"

    def build(self):
        p = self.panel()
        self.path = self.file_row(p, self.compute)
        self.file = self.path.entry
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
        self.path.trace_add("write", lambda *_: self._forget())

    def _forget(self):
        """Another file: the old results would look as if they were its own."""
        if self.ready:
            self.ready = False
            for v in self.vars.values():
                v.set("")
            self.verdict("")

    def compute(self):
        p = Path(self.path.get().strip().strip('"'))
        self.quick(p.is_file, lambda there: self._compute(p) if there else self.reject(t("nofile"), self.file), self.btn)

    def _compute(self, p):
        name = self.path.get()
        self.empty.pack_forget()
        self.ready = False
        for v in self.vars.values():
            v.set(t("working"))

        def reset():                       # also after an error, or the fields stay "working …"
            for v in self.vars.values():
                v.set("")
            self.verdict("")

        def done(res):
            if self.path.get() != name:
                return                     # another file was chosen meanwhile
            for kind, h in res.items():
                self.vars[kind].set(h)
            self.ready = True
            self.check()
        self.bg(lambda cancel: core.hashes(p, cancel), done, busy=self.btn, cancel=threading.Event(),
                cancelled=self.cancelled, always=reset)

    def check(self):
        text = self.expected.get().strip()
        if not text or not self.ready:
            return self.verdict("")
        expected = core.find_hashes(text)
        if not expected:                   # says nothing about the file
            return self.verdict(t("hnohash"))
        match = any(v.get() in expected for v in self.vars.values())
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

    MAX_LINES = 40

    def scan_empty(self):
        self.with_folder(self.folder, self._scan_empty, self.scan_btn)

    def _scan_empty(self, folder):
        self.term.run(f"find \"{folder}\" --empty-dirs")

        def done(res):
            self.empty = res
            for f in res[:self.MAX_LINES]:
                self.term.out(f"    {f}")
            if len(res) > self.MAX_LINES:
                self.term.out(f"    {t('temp_more', len(res) - self.MAX_LINES)}", "dim")
            self.term.ok(f"{len(res)}") if res else self.term.ok(t("noempty"))
        self.bg(lambda cancel: core.empty_folders(folder, cancel), done, self.remove_btn, busy=self.scan_btn,
                cancel=threading.Event(), cancelled=self.cancelled, text=t("job_scan"))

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
            limit = self.MAX_LINES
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
        self._load()
        self.editing = None
        self._exists = {}          # path -> bool, filled off-thread so the search never blocks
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

        self.list = CanvasList(self, self)
        self.list.pack(fill="both", expand=True)
        self._shown_for = None             # the search the list shows
        self.render()
        self._recheck_paths()

    def _load(self):
        self.notes = core.load_notes()
        self._root().tell_problems()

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
            changed, self._exists = cache != self._exists, cache
            if changed:                    # a missing path needs more room
                self.list.set_items(self.list.items, keep=True)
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
        if not core.notes_readable():      # they couldn't be read before: maybe they can now
            self._load()
            self.render()
            self.toast(t("n_again" if core.notes_readable() else "n_locked"), "warn", 8000)
            return False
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
        self.quick(Path(path).exists, lambda there: self._save(name, path, note) if there else
                   self.reject(t("n_gone", path), self.path), self.save_btn)

    def _save(self, name, path, note):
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
        def show(there):
            if not there:
                return self.toast(t("n_gone", n["path"]), "warn", 5000)
            core.open_in_explorer(n["path"])
        self.quick(Path(n["path"]).exists, show)

    # ── the list: a string is a message, a dict is a note (see CanvasList)
    def render(self):
        query = self.search.get().strip().lower()
        shown = [n for n in self.notes if query in (n["name"] + n["path"] + (n.get("note") or "")).lower()]
        self.count.configure(text=t("n_count", len(shown)))
        keep, self._shown_for = query == self._shown_for, query
        self.list.set_items(shown if self.notes else [f"[*] {t('n_empty')}"], keep)

    def _lines(self, view, n):
        """[(lines, color)] below the name."""
        exists = self._exists.get(n["path"], True)     # from the cached check, never blocks here
        room = view.width - view.px(24) - self._buttons_width(view) - view.px(tokens.SPACE_L)
        out = [(view.wrap(n["path"] if exists else f"[-] {t('n_missing')}:  {n['path']}", room, tokens.FONT_SMALL),
                C.muted if exists else C.danger)]
        if n.get("note"):
            out.append((view.wrap(f"// {n['note']}", room, tokens.FONT_SMALL), C.text))
        return out

    def _buttons_width(self, view):
        char = view.font(tokens.FONT_BODY, True)[1]
        return round(char * (len(t("open")) + len(t("edit")) + 1 + 12)) + 3 * view.px(24) + 2 * view.px(6) + view.px(16)

    def row_height(self, view, item):
        if isinstance(item, str):
            return view.font()[2] + view.px(18)
        text = view.font(14, True)[2] + sum(view.font(tokens.FONT_SMALL)[2] * len(lines) + view.px(3) for lines, _ in self._lines(view, item))
        return max(text, view.px(tokens.H_SMALL)) + view.px(24) + view.px(8)       # inside and between the frames

    def draw_row(self, row, n):
        view, px = row.view, row.view.px
        if isinstance(n, str):
            return row.text(px(12), px(10), n, C.muted)
        height, right = self.row_height(view, n) - px(8), view.width - px(7)
        row.box(px(6), px(4), right, px(4) + height, C.panel2, C.line)
        x, y = right - px(10), px(4) + px(12)
        for text, func, kind in (("x", self.delete, "danger"), (t("edit"), self.edit, "ghost"), (t("open"), self.open, "primary")):
            x = row.button(x, y, text, lambda f=func: f(n), kind) - px(6)
        y += row.text(px(18), y, f"▸ {n['name']}", C.accent, 14, True)
        for lines, color in self._lines(view, n):
            y += px(3)
            y += row.text(px(18), y, lines, color, tokens.FONT_SMALL)

    def row_selectable(self, item):
        return not isinstance(item, str)

    def row_key(self, item, what):
        if what != "space" and not isinstance(item, str):
            self.open(item)

    def row_menu(self, item, event):
        menu = widgets.popup(self)
        for text, func in ((t("open"), self.open), (t("edit"), self.edit), (t("n_delete"), self.delete)):
            menu.add_command(label=text, command=lambda f=func: f(item))
        widgets.show_menu(menu, event.x_root, event.y_root)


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
        # Firefox first: the others lock their cookies away from other programs on Windows
        self.browsers = {"Off": None, "Firefox": "firefox",
                         **{f"{b} (!)": b.lower() for b in ("Chrome", "Edge", "Brave", "Opera")}}
        self.cookies = ctk.CTkOptionMenu(r, values=list(self.browsers), height=tokens.H_CONTROL, width=130)
        self.cookies.set("Off")
        self.cookies.pack(side="right")
        self.field(r, "LOGIN").pack_configure(side="right")
        self.note_line(p, "// " + t("login_hint"), (0, 0))

        self.folder = self.folder_row(p, core.DOWNLOADS)
        _, (self.btn,) = self.action_row((t("download_now"), self.start), parent=p)
        self.on_enter(self.btn, self.url, self.folder.entry)
        self.note_line(p, "// " + t("dl_retry"), (0, tokens.SPACE_XS))
        r = self.row(p, (0, 10))
        self.deno_btn = button(r, t("deno_get"), self.get_deno, kind="ghost", height=tokens.H_SMALL)      # shown if it helps
        self.note = widgets.auto_wrap(label(r, "", muted=True, size=tokens.FONT_SMALL, anchor="w"),
                                      self.deno_btn.cget("width") + tokens.SPACE_XL)
        self.note.pack(side="left")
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
            version, ffmpeg, js = found
            if version and not js:
                self.deno_btn.pack(side="right")
            else:
                self.deno_btn.pack_forget()
            if not version:
                self.note.configure(text="[!] " + t("no_ytdlp"), text_color=C.danger)
            elif not ffmpeg:
                self.note.configure(text="[!] " + t("no_ffmpeg"), text_color=C.warn)
            elif not js:
                self.note.configure(text="[!] " + t("no_js"), text_color=C.warn)
            else:
                self.note.configure(text=f"// yt-dlp {version}  ·  {t('ff_ok')}  ·  {', '.join(js)}", text_color=C.muted)
        self.bg(lambda: (media.ytdlp_version(), media.find_ffmpeg(), media.find_js_runtimes()), done, failed=lambda e: None)

    def get_deno(self):
        deno = media.DENO
        if not self.confirm(t("deno_q", deno.version, deno.url, core.human(deno.size), core.human(deno.unpacked), core.deno_folder())):
            return
        progress = self.throttled(lambda f: self.job_progress(self.deno_btn, f))

        def done(_):
            self.term.ok(t("deno_ok"))
            self._checked = False
            self.check_env()
        self.bg(lambda cancel: media.get_deno(progress, cancel), done, busy=self.deno_btn, cancel=threading.Event(),
                cancelled=self.cancelled, text=t("job_deno"))

    def start(self):
        url = self.url.get().strip()
        if not url:
            return self.reject(t("need_url"), self.url)
        self.with_folder(self.folder, lambda folder: self._start(url, folder), self.btn)

    def _start(self, url, folder, playlist=False):
        fmt = self.fmt.get().lower()
        qsel = self.quality.get()
        if fmt == "mp4":
            quality, bitrate = self.VMAP.get(qsel), "192"
        else:
            quality, bitrate = None, qsel.rstrip("k")
        cookies = self.browsers[self.cookies.get()]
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
            return media.download(url, fmt, quality, folder, on_line, cookies, bitrate, cancel, playlist)

        def failed(error):
            if isinstance(error, media.IsPlaylist):
                if self.confirm(t("dl_playlist", error.title, error.count or "?")):
                    return self._start(url, folder, playlist=True)
                self.cancelled()
            elif isinstance(error, media.CookiesLocked):
                self.say(self.term.err, t("cookies_locked"))
            elif isinstance(error, media.BotCheck):
                self.say(self.term.err, t("bot_check"))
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
        if self.folder.get().strip():
            return self.with_folder(self.folder, self._start, self.btn)
        self._start(None)

    def _start(self, out):
        bitrate = self.bitrate.get()
        files, failed = list(self.files), []

        def show(i, part, name):
            self.job_progress(self.btn, (i + part) / len(files))
            self.term.progress(f"{part * 100:3.0f} %  {name}")
        progress = self.throttled(show)

        def work(cancel):
            for i, f in enumerate(files):
                self.post(self.job_progress, self.btn, i / len(files))
                try:
                    dest = media.to_mp3(f, out, bitrate, lambda tag, text: self.post(self.term.info, text), cancel,
                                        lambda part: progress(i, part, Path(f).name))
                    self.post(self.term.ok, f"→ {dest.name}")
                except media.Cancelled:
                    raise
                except Exception as e:
                    failed.append(f)
                    self.post(self.term.error, e, f"{Path(f).name}: ")
            return len(files) - len(failed)

        def finished(done):
            self.term.ok(t("converted", done))
            self.files = failed
            if failed:                     # they stay in the list for another try
                self.term.warn(t("conv_left", len(failed)))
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
        self.with_folder(self.folder, self._save, self.save_btn)

    def _save(self, folder):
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
        app = self._root()
        if not path or not self.confirm(t("bk_confirm"), danger=True) or not app.may_reload():
            return
        app.save_now()
        app.tool_settings.locked = True    # nothing may be written after the restore any more
        self.term.run(f'backup --restore "{path}"')

        def done(count):
            self.term.ok(t("bk_restored", count))
            self.term.out_copy("    " + t("bk_before") + " ", str(core.DATA_DIR / core.BEFORE_RESTORE), tag="dim")
            # reload the restored data into memory and rebuild the UI, so settings,
            # language and notes can't be overwritten by the still-open old state
            brand.load()
            i18n.load()
            app.load_tool_settings()
            app._reload()
            app.tell_problems()

        def failed(error):
            app.tool_settings.locked = False
            self._job_failed(error)
        self.bg(lambda: core.restore_backup(path), done, busy=self.load_btn, failed=failed)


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
                for r in dead[:40]:
                    self.term.out(f"  x {r['proxy']:<30} {r.get('err', '')}", "dim")
                if len(dead) > 40:
                    self.term.out(f"  {t('temp_more', len(dead) - 40)}", "dim")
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
                self.term.out(f"  {t('sc_tried' if d['err'] else 'sc_fetched')}", "dim")
                if d["status"]:
                    self.term.out(f"  {t('sc_status')}: {d['status']}", "dim")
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


class _Tab:
    """One terminal: its screen and the shell behind it."""

    def __init__(self, number, shell):
        self.number, self.shell, self.news = number, shell, False
        self.term = self.session = None


class TerminalPage(Page):
    key = "terminal"
    category = "system"
    MAX_TABS = 8
    _UI_MS = 20             # typing has to feel immediate

    # everything on this page is about the tab in front
    @property
    def term(self):
        return self.tab.term

    initial_focus = term

    @property
    def session(self):
        return self.tab.session

    def build(self):
        self._tabs, self._started = [], False
        self._hist = list(self.settings["term_history_items"]) if self.settings["term_history"] else []
        self._hix = len(self._hist)
        top = self.panel()
        r = self.row(top, (tokens.SPACE_M, 10))
        self.shell_sel = ctk.CTkSegmentedButton(r, values=[t("trm_ps"), t("trm_cmd")],
                                                command=lambda *_: self._ask_restart())
        self.shell_sel.set(t("trm_ps" if self.settings["term_default_shell"] == "powershell" else "trm_cmd"))
        self.shell_sel.pack(side="left")
        self.admin_sw = ctk.CTkSwitch(r, text=t("trm_admin"), command=self._toggle_admin,
                                      font=font(), progress_color=C.accent)
        self.admin_sw.pack(side="left", padx=tokens.SPACE_L)
        if core.is_admin():
            self.admin_sw.select()
            self.admin_sw.configure(state="disabled")
        button(r, t("trm_restart"), self._ask_restart, kind="ghost").pack(side="right")
        stop = button(r, t("trm_stop"), self._stop, kind="danger")
        stop.pack(side="right", padx=tokens.SPACE_S)
        tooltip(stop, "tip_stop")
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
        self._bar = widgets.TabBar(self, self._select, self._close_tab, self._add_tab)
        self._bar.pack(fill="x", pady=(0, tokens.SPACE_XS))
        self._bind_keys(self.cmd)
        self.cmd.bind("<Control-c>", self._stop_key)
        self.tab = self._new_tab(self._shell())
        self.term.pack(fill="both", expand=True)
        self.term.hint(t("e_terminal"))
        self._show_tabs()
        # a session keeps the job queue open for as long as it lives: look for output less
        # often while it is silent, and even less while the page isn't shown
        self._ui_idle_ms = 500

    # ── tabs ──
    def _bind_keys(self, w):
        for keys, action in (("lL", self._clear_key), ("tT", self._add_tab), ("wW", lambda: self._close_tab(self.tab)),
                             (("Prior",), lambda: self._step(-1)), (("Next",), lambda: self._step(1))):
            for key in keys:
                w.bind(f"<Control-{key}>", lambda e, action=action: (action(), "break")[1])

    def _new_tab(self, shell):
        used = {tab.number for tab in self._tabs}
        tab = _Tab(next(n for n in range(1, 99) if n not in used), shell)
        tab.term = widgets.Console(self, lambda text, pasted: self._typed(tab, text, pasted),
                                   lambda cols, rows: self._sized(tab, cols, rows))
        self._bind_keys(tab.term)
        self._tabs.append(tab)
        return tab

    def _tab_name(self, tab):
        return f"{t('trm_ps' if tab.shell == 'powershell' else 'trm_cmd')} {tab.number}"

    def _show_tabs(self):
        self._bar.show([(tab, self._tab_name(tab), tab.news) for tab in self._tabs], self.tab, len(self._tabs) < self.MAX_TABS)

    def _add_tab(self):
        """Another terminal with the same kind of shell, which starts at once."""
        if len(self._tabs) < self.MAX_TABS:
            self._select(self._new_tab(self.tab.shell))
            self._restart()

    def _select(self, tab):
        if tab is self.tab:
            return
        in_field = self.focus_get() is self.cmd._entry
        self.term.pack_forget()
        self.tab, tab.news = tab, False
        tab.term.pack(fill="both", expand=True)
        self.shell_sel.set(t("trm_ps" if tab.shell == "powershell" else "trm_cmd"))
        self._show_tabs()
        (self.cmd if in_field else tab.term).focus_set()
        if self._ui_timer is not None:
            self.ui_wake()

    def _step(self, step):
        self._select(self._tabs[(self._tabs.index(self.tab) + step) % len(self._tabs)])

    def _close_tab(self, tab):
        """Its shell ends with it, and everything that still runs there: so ask then. The last tab
        stays, a terminal without one would be an empty page."""
        def close(running):
            if tab not in self._tabs or len(self._tabs) < 2:
                return                     # closed twice while Windows was asked
            names = ", ".join(dict.fromkeys(name for _, name in running))
            if names and not self.confirm(t("tab_close_q", self._tab_name(tab), names), danger=True):
                return
            at = self._tabs.index(tab)
            if tab is self.tab:            # like in a browser: the next one, or the one before
                self._select(self._tabs[at + 1 if at + 1 < len(self._tabs) else at - 1])
            self._tabs.remove(tab)
            for pid, name in set(running) & set(tab.session.running() if names else ()):
                core.end_process(pid)      # also those with a window of their own: the user has agreed
            self._close_session(tab)
            tab.term.destroy()
            self._show_tabs()
        if len(self._tabs) > 1:
            self.quick(tab.session.running if tab.session and tab.session.alive else list, close)

    def on_shown(self):
        self._ui_idle_ms = 250
        if not self._started:
            self._started = True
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
        if not restart_as_admin(self):
            self.admin_sw.deselect()

    # ── the session ──
    @staticmethod
    def _close_session(tab):
        if tab.session:
            tab.session.close()
        tab.session = None

    def busy_names(self):
        """What the shells of all tabs wait for, as a text; "" if they are all idle."""
        return ", ".join(dict.fromkeys(name for tab in self._tabs if tab.session and tab.session.alive
                                       for _, name in tab.session.busy()))

    def _ask_restart(self):
        """The user wants a new shell: ask first if that ends something."""
        tab = self.tab

        def then(busy):
            if tab is not self.tab:
                return                     # another tab was chosen while Windows was asked
            names = ", ".join(dict.fromkeys(name for _, name in busy))
            if names and not self.confirm(t("trm_restart_q", names), danger=True):
                self.shell_sel.set(t("trm_ps" if tab.shell == "powershell" else "trm_cmd"))
            else:
                self._restart()
        self.quick(tab.session.busy if tab.session and tab.session.alive else list, then)

    def _restart(self):
        """Start the shell of the tab in front (again)."""
        tab = self.tab
        self._close_session(tab)
        tab.term.reset()
        tab.shell = self._shell()
        self._show_tabs()
        size = next(filter(None, (other.term.fitting() for other in (tab, *self._tabs))), None)
        if size:
            self._start(tab, size)         # otherwise the page is just opening, see _sized()

    def _sized(self, tab, cols, rows):
        if tab.session is not None:
            tab.session.resize(cols, rows)
        elif self._started and tab is self.tab:
            self._start(tab, (cols, rows))

    def _start(self, tab, size):
        try:
            tab.session = core.ShellSession(tab.shell, *size, on_output=lambda session: self.post(self._show_screen, tab, session),
                                            on_exit=lambda session: self.post(self._ended, tab, session))
        except Exception as e:
            return tab.term.error(e)
        self.ui_begin()                    # listen until on_exit

    def _show_screen(self, tab, session):
        if session is not tab.session:
            return                         # what an old one still prints
        screen = session.take()
        tab.term.show(screen)
        if screen.news and tab is not self.tab and not tab.news:
            tab.news = True                # a dot, until the user looks at it
            self._show_tabs()

    def _ended(self, tab, session):
        """The user has typed `exit`, or the shell was ended from outside."""
        self.ui_end()
        if session is tab.session:
            session.show(f"\x1b[m\r\n\r\n[ {t('trm_ended')} ]\x1b[?25l")
            self._show_screen(tab, session)

    def _typed(self, tab, text, pasted):
        """Keys pressed in the console go to the shell just as they are."""
        if tab.session is None or not tab.session.alive:
            if "\r" in text:
                self._restart()
            return
        if pasted and not tab.session.screen.bracketed:
            lines = text.strip("\r\n").splitlines()
            if len(lines) < 2:
                text = "".join(lines)      # a line break at its end would run it at once
            elif not self._may_paste(lines) or tab.session is None:
                return
        (tab.session.paste if pasted else tab.session.write)(text)
        self.ui_wake()

    def _may_paste(self, lines):
        """Every line break starts what stands before it, so show it first."""
        shown = [line[:80] + ("…" if len(line) > 80 else "") for line in lines[:6]]
        return self.confirm(t("trm_paste_q", len(lines), "\n".join(shown + ["…"] * (len(lines) > 6))), danger=True)

    def _stop(self):
        """End the program that runs in the shell. The session stays, with its folder and variables."""
        if self.session is not None and self.session.alive:
            self.quick(self.session.stop, lambda n: self.ui_wake())

    def _stop_key(self, _):
        """Ctrl+C in the field copies a selection, as everywhere; without one it goes to the console."""
        if self.cmd._entry.selection_present():
            return None
        self._typed(self.tab, "\x03", False)
        return "break"

    def clear(self):
        if self.session is not None and self.session.alive:
            self.quick(self.session.clear, lambda _: self.ui_wake())

    def _clear_key(self):
        """Ctrl+L: programs have a use of their own for it."""
        session = self.session

        def then(running):
            if running:
                session.write("\x0c")
            else:
                self.clear()
        if session is not None and session.alive:
            self.quick(session.busy, then)

    def _run_command(self, commands):
        if self.session is None or not self.session.alive:
            self._restart()
        self.term.jump_to_end()
        if self.session:
            self.session.run(commands)
            self.ui_wake()
        return self.session is not None

    def _send(self):
        self._remember(self.cmd.get())
        if self._run_command(self.cmd.get()):
            self.cmd.delete(0, "end")      # it stays there if no shell could be started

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
        self._run_command("\n".join(self._shortcuts[i]["commands"]))
        self.term.focus_set()

    def _delete_shortcut(self, i):
        if self.confirm(t("sk_del_q", self._shortcuts[i]["name"]), danger=True):
            del self._shortcuts[i]
            self._save_shortcuts()
            self._render_shortcuts()

    def _sc_menu(self, e, i):
        m = widgets.popup(self)
        m.add_command(label=t("edit"), command=lambda: self._shortcut_dialog(i))
        m.add_command(label=t("sk_delete"), command=lambda: self._delete_shortcut(i))
        widgets.show_menu(m, e.x_root, e.y_root)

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
        for tab in getattr(self, "_tabs", ()):
            self._close_session(tab)
        super().destroy()


PAGES = [SystemPage, TaskManagerPage, CleanupPage, BackupPage, TerminalPage, RamPage, NotesPage, SortPage,
         DuplicatesPage, BiggestPage, FolderSizePage, HashPage, DownloadPage, ConvertPage, NetworkPage, ConnectionsPage,
         IPLookupPage, ProxyCheckPage, LinkScanPage, DriversPage, WifiPage, SandboxPage, CameraPage,
         KillSwitchPage]
