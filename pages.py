import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

import core
import media
from core import human
from l53s_ui import Page, Meter, ScrollFrame, button, label, section, font, t
from l53s_ui import brand, i18n
from l53s_ui.brand import C


class SystemPage(Page):
    key = "sysinfo"
    category = "system"

    def build(self):
        info = core.system_info()
        scroll = ScrollFrame(self, fg_color="transparent", corner_radius=0)
        scroll.pack(fill="both", expand=True)
        p = self.panel(scroll)
        section(p, t("host")).pack(anchor="w", padx=16, pady=(12, 4))
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=(0, 10))
        rows = [("computer", t("computer"), info["node"]),
                ("system",   t("cat_system"), info["os"]),
                ("cpu",      "cpu",          "…"),
                ("gpu",      "gpu",          "…"),
                ("driver",   t("driver"),    "…"),
                ("uptime",   t("uptime"),    "")]
        self.vals = {}
        for i, (code, lab, v) in enumerate(rows):
            label(grid, f"{lab.lower():<10}", muted=True).grid(row=i, column=0, sticky="nw", pady=2)
            val = label(grid, v, anchor="w", wraplength=560, justify="left")
            val.grid(row=i, column=1, sticky="w", padx=(12, 0), pady=2)
            self.vals[code] = val
        self.uptime = self.vals["uptime"]
        # we can't reliably know the newest driver offline → point to the vendor app
        label(p, "// " + t("drv_check"), muted=True, size=11, wraplength=640,
              justify="left").pack(anchor="w", padx=16, pady=(0, 10))

        # live usage: CPU load + RAM
        p = self.panel(scroll)
        section(p, t("usage")).pack(anchor="w", padx=16, pady=(12, 6))
        self.cpuload = Meter(p, "cpu")
        self.cpuload.pack(fill="x", padx=16, pady=(0, 8))
        self.ram = Meter(p, "mem")
        self.ram.pack(fill="x", padx=16, pady=(0, 14))

        # temperatures (best-effort)
        p = self.panel(scroll)
        section(p, t("temps")).pack(anchor="w", padx=16, pady=(12, 6))
        self.temp_box = ctk.CTkFrame(p, fg_color="transparent")
        self.temp_box.pack(fill="x", padx=16, pady=(0, 4))
        label(self.temp_box, "…", muted=True).grid(row=0, column=0, sticky="w")
        label(p, "// " + t("temps_note"), muted=True, size=11, wraplength=640,
              justify="left").pack(anchor="w", padx=16, pady=(0, 12))

        p = self.panel(scroll)
        section(p, t("drives")).pack(anchor="w", padx=16, pady=(12, 6))
        self.drive_box = ctk.CTkFrame(p, fg_color="transparent")
        self.drive_box.pack(fill="x", padx=16, pady=(0, 4))
        self.drive_note = label(self.drive_box, "…", muted=True)
        self.drive_note.pack(anchor="w", pady=(0, 10))
        self.drives = {}
        # CPU/GPU/driver come from a slow PowerShell query → load it off the UI thread
        self.bg(core.hardware, self._fill_hw, failed=lambda e: self._fill_hw({}))

        # Live updates, each on its own cadence: CPU load every 1.5 s, RAM/uptime every 2 s,
        # drives every 5 s and temperatures every 20 s (both in a thread). They only run
        # while the page is on screen: <Map> starts them, <Unmap> cancels every timer.
        self._live = 0                  # number of the current run, 0 = page is hidden
        self._runs = 0
        self._timers = {}
        self._sensors_at = None
        # tk.Misc.bind: CTkFrame.bind would bind its inner canvas, which never gets these
        tk.Misc.bind(self, "<Map>", lambda e: self._start_live(), add="+")
        tk.Misc.bind(self, "<Unmap>", lambda e: self._stop_live(), add="+")

    def _start_live(self):
        if self._live:
            return
        self._runs += 1
        run = self._live = self._runs
        # the time since the last sample was spent hidden: take a new baseline and drop
        # the value, or the first reading would be the average of that whole time
        core.cpu_load()
        self._again("cpu", 1000, self._cpu_tick, run)
        self._ram_tick(run)
        self._load_drives(run)
        since = None if self._sensors_at is None else time.monotonic() - self._sensors_at
        if since is None or since >= 20:
            self._load_sensors(run)
        else:
            self._again("sensors", int((20 - since) * 1000), self._load_sensors, run)

    def _stop_live(self):
        self._live = 0
        for job in self._timers.values():
            self.cancel_later(job)
        self._timers.clear()

    def _again(self, name, ms, func, run):
        """Schedule the next func(run), unless the page was hidden since that run began."""
        if run == self._live:
            self._timers[name] = self.later(ms, func, run)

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

    def _cpu_tick(self, run):
        load = core.cpu_load()             # cheap GetSystemTimes sample
        if isinstance(load, (int, float)):
            self.cpuload.set(load, 100, f"{int(load)} %")
        self._again("cpu", 1500, self._cpu_tick, run)

    def _ram_tick(self, run):
        try:
            used, total = core.ram()
            self.ram.set(used, total, t("used_of", human(used), human(total)))
            self.uptime.configure(text=t("uptimef", *core.uptime()))
        except Exception:
            pass
        self._again("ram", 2000, self._ram_tick, run)

    def _load_drives(self, run):
        self.bg(core.drives, self._fill_drives, failed=lambda e: None,
                always=lambda: self._again("drives", 5000, self._load_drives, run))

    def _fill_drives(self, found):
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
        else:
            self.drive_note.configure(text=t("no_drives"))
            self.drive_note.pack(anchor="w", pady=(0, 10))
        for d, used, total in found:
            self.drives[d].set(used, total, t("used_of", human(used), human(total)))

    def _load_sensors(self, run):
        self._sensors_at = time.monotonic()
        self.bg(core.sensors, self._fill_sensors, failed=lambda e: self._fill_sensors({}),
                always=lambda: self._again("sensors", 20000, self._load_sensors, run))

    @staticmethod
    def _temp_color(c):
        return C.danger if c >= 85 else (C.accent if c >= 70 else None)

    def _fill_sensors(self, s):
        for w in self.temp_box.winfo_children():
            w.destroy()
        rows = []
        ct = s.get("cpu_temp")
        rows.append(("cpu", ct if isinstance(ct, (int, float)) else None))
        for g in s.get("gpus", []):
            rows.append((g["name"][:30].lower(), g.get("temp")))
        if not s.get("gpus"):
            rows.append(("gpu", None))
        for d in s.get("disks", []):
            rows.append((d["name"][:30].lower(), d.get("temp")))
        for i, (lab, c) in enumerate(rows):
            label(self.temp_box, f"{lab:<18}", muted=True).grid(row=i, column=0, sticky="w", pady=1)
            if isinstance(c, (int, float)):
                label(self.temp_box, f"{c:.0f} °C", anchor="w",
                      color=self._temp_color(c)).grid(row=i, column=1, sticky="w", padx=(12, 0), pady=1)
            else:
                label(self.temp_box, t("temp_na"), anchor="w", muted=True).grid(
                    row=i, column=1, sticky="w", padx=(12, 0), pady=1)


class SortPage(Page):
    key = "sort"
    category = "files"

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.DOWNLOADS)
        r = self.row(p, (0, 14))
        self.prev_btn = button(r, t("preview"), self.preview, kind="ghost", width=150)
        self.prev_btn.pack(side="left")
        self.sort_btn = button(r, t("sort_now"), self.sort, width=180)
        self.sort_btn.pack(side="left", padx=10)
        self.term = self.terminal()

    def plan(self, cmd):
        folder = self.get_folder(self.folder)
        if not folder:
            return None
        self.term.run(f"sort {cmd} \"{folder}\"")
        # category folder names in every language, so an existing "Bilder" is reused
        # after a language switch instead of making a second "Images" next to it
        aliases = {cat: list(i18n.S.get(cat, ())) for cat in list(core.CATEGORIES) + ["c_other"]}
        plan = core.sort_plan(folder, t, aliases)
        if not plan:
            self.term.warn(t("nosort"))
        return plan

    def preview(self):
        plan = self.plan("--dry-run")
        if plan:
            counts = {}
            for _, target in plan:
                counts[target.name] = counts.get(target.name, 0) + 1
            for name, n in sorted(counts.items(), key=lambda x: -x[1]):
                self.term.out(f"    {name:<18} {t('nfiles', n)}")

    def sort(self):
        plan = self.plan("--apply")
        if not plan or not self.confirm(t("move_q", len(plan))):
            return
        self.term.info(t("working"))

        def done(res):
            moved, errors = res
            for e in errors:
                self.term.err(e)
            self.term.ok(t("sorted", moved))
        self.bg(lambda: core.apply_sort(plan), done, self.prev_btn, self.sort_btn)


class DuplicatesPage(Page):
    key = "dupes"
    category = "files"
    MAX_GROUPS = 200

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.DOWNLOADS)
        r = self.row(p, (0, 14))
        self.btn = button(r, t("scan"), self.scan, width=150)
        self.btn.pack(side="left")
        self.bar = ctk.CTkProgressBar(r, height=6)
        self.bar.set(0)
        self.bar.pack(side="left", fill="x", expand=True, padx=16)

        r = self.row(self, (0, 10), padx=0)
        button(r, t("sel_dupes"), self.select_dupes, kind="ghost").pack(side="left")
        button(r, t("sel_none"), self.select_none, kind="ghost").pack(side="left", padx=8)
        self.del_btn = button(r, t("del_sel"), self.delete, kind="danger")
        self.del_btn.pack(side="right")
        self.summary = label(r, "", muted=True)
        self.summary.pack(side="right", padx=14)

        self.list = ScrollFrame(self, border_width=1, fg_color=C.term)
        self.list.pack(fill="both", expand=True)
        self.groups = []

    def scan(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self.bar.set(0)
        self.clear(f"[*] {t('working')}")
        # throttled: a scan reports once per file, far too often to redraw the bar each time
        self.bg(lambda: core.find_duplicates(folder, self.throttled(self.bar.set)), self.done,
                self.btn, self.del_btn, always=lambda: self.bar.set(0), failed=self._scan_failed)

    def _scan_failed(self, error):
        self.clear()                       # drop the "working" line as well
        self._job_failed(error)

    def clear(self, message=""):
        for w in self.list.winfo_children():
            w.destroy()
        self.groups = []
        if message:
            label(self.list, message, muted=True).pack(anchor="w", padx=10, pady=6)
        self.update_summary()

    def done(self, groups):
        self.bar.set(1)
        self.clear()
        if not groups:
            return label(self.list, f"[+] {t('nodupes')}", color=C.accent).pack(anchor="w", padx=10, pady=6)
        wasted = sum(size * (len(members) - 1) for size, members in groups)
        info = f"[+] {t('wasted', len(groups), human(wasted))}"
        if len(groups) > self.MAX_GROUPS:
            info += f"   [!] {t('toomany', self.MAX_GROUPS)}"
        label(self.list, info, color=C.accent, bold=True).pack(anchor="w", padx=10, pady=(6, 2))
        # members already arrive oldest-first with their size/mtime from the worker,
        # so there is no stat() here (a file deleted meanwhile can't crash the UI)
        for n, (size, members) in enumerate(groups[:self.MAX_GROUPS], 1):
            label(self.list, f"┌─ #{n:03d}  {human(size)}  ×{len(members)}", color=C.accent).pack(anchor="w", padx=10, pady=(12, 2))
            items = []
            for i, (p, _mtime) in enumerate(members):
                var = tk.BooleanVar(value=i > 0)
                text = f"{p}" + (f"   <{t('oldest')}>" if i == 0 else "")
                ctk.CTkCheckBox(self.list, text=text, variable=var, command=self.update_summary,
                                checkbox_width=18, checkbox_height=18, font=font(12)).pack(anchor="w", padx=26, pady=2)
                items.append((p, size, var))
            self.groups.append(items)
        self.update_summary()

    def selected(self):
        return [(p, s) for g in self.groups for p, s, v in g if v.get()]

    def update_summary(self):
        sel = self.selected()
        self.summary.configure(text=t("selected", len(sel), human(sum(s for _, s in sel))) if self.groups else "")

    def select_dupes(self):
        for g in self.groups:
            for i, (_, _, v) in enumerate(g):
                v.set(i > 0)
        self.update_summary()

    def select_none(self):
        for g in self.groups:
            for _, _, v in g:
                v.set(False)
        self.update_summary()

    def delete(self):
        sel = self.selected()
        if not sel:
            return
        if any(all(v.get() for _, _, v in g) for g in self.groups):
            return messagebox.showwarning("l53s", t("keepone"))
        if not self.confirm(t("del_q", len(sel), human(sum(s for _, s in sel)))):
            return
        paths = [p for p, _ in sel]

        def done(res):
            n, cancelled = res
            messagebox.showinfo("l53s", t("del_partial" if cancelled else "deleted", n))
            self.scan()

        def failed(error):
            code = getattr(error, "code", None)
            messagebox.showerror("l53s", t("recycle_fail", code) if code else self._error_text(error))
        self.bg(lambda: core.to_recycle_bin(paths), done, self.del_btn, self.btn, failed=failed)


class BiggestPage(Page):
    key = "biggest"
    category = "files"

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.HOME)
        r = self.row(p, (0, 14))
        self.btn = button(r, t("scan"), self.scan, width=150)
        self.btn.pack(side="left")
        label(r, f"--{t('howmany').lower()}", muted=True).pack(side="left", padx=(20, 8))
        self.count = ctk.CTkSegmentedButton(r, values=["10", "20", "50", "100"], height=36, font=font(13))
        self.count.set("20")
        self.count.pack(side="left")
        self.term = self.terminal()

    def scan(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        top = int(self.count.get())
        self.term.run(f"find \"{folder}\" --largest {top}")
        self.term.info(t("working"))

        def done(res):
            for i, (s, p) in enumerate(res, 1):
                self.term.out(f"  {i:>3}  {human(s):>10}   {p}")
        self.bg(lambda: core.biggest(folder, top), done, self.btn)


class HashPage(Page):
    key = "checksum"
    category = "files"

    def build(self):
        p = self.panel()
        self.path = tk.StringVar()
        r = self.row(p)
        label(r, "FILE>", color=C.accent, bold=True).pack(side="left", padx=(0, 8))
        ctk.CTkEntry(r, textvariable=self.path, height=38).pack(side="left", fill="x", expand=True)

        def pick():
            if f := filedialog.askopenfilename():
                self.path.set(f)
                self.compute()
        button(r, t("pickfile"), pick, kind="ghost", width=160).pack(side="left", padx=(10, 0))
        r = self.row(p, (0, 14))
        self.btn = button(r, t("compute"), self.compute, width=160)
        self.btn.pack(side="left")

        p = self.panel()
        section(p, "hash").pack(anchor="w", padx=16, pady=(12, 6))
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=(0, 14))
        grid.grid_columnconfigure(1, weight=1)
        self.vars = {}
        for i, name in enumerate(("md5", "sha1", "sha256")):
            label(grid, f"{name:<8}", muted=True).grid(row=i, column=0, sticky="w", pady=4)
            var = tk.StringVar()
            ctk.CTkEntry(grid, textvariable=var, height=34, state="readonly", text_color=C.accent).grid(
                row=i, column=1, sticky="ew", padx=(10, 0), pady=4)
            self.vars[name] = var
        label(grid, f"{t('expected'):<8}", muted=True).grid(row=3, column=0, sticky="w", pady=(14, 4))
        self.expected = ctk.CTkEntry(grid, height=34, placeholder_text=t("hash_ph"))
        self.expected.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=(14, 4))
        self.expected.bind("<KeyRelease>", lambda e: self.check())
        self.result = label(grid, " ", bold=True, size=15)
        self.result.grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))

    def compute(self):
        p = Path(self.path.get())
        if not p.is_file():
            return messagebox.showerror("l53s", t("nofile"))
        for v in self.vars.values():
            v.set(t("working"))

        def reset():                       # also after an error, or the fields stay "working …"
            for v in self.vars.values():
                v.set("")
            self.result.configure(text=" ")

        def done(res):
            for name, h in res.items():
                self.vars[name].set(h)
            self.check()
        self.bg(lambda: core.hashes(p), done, self.btn, always=reset)

    def check(self):
        exp = self.expected.get().strip().lower()
        if not exp or self.vars["md5"].get() in ("", t("working")):
            return self.result.configure(text=" ")
        match = exp in (v.get() for v in self.vars.values())
        self.result.configure(text=t("hmatch") if match else t("hnomatch"), text_color=C.accent if match else C.danger)


class NetworkPage(Page):
    key = "network"
    title_key = "cat_network"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (14, 6))
        self.ip_btn = button(r, t("myip"), self.my_ip, width=150)
        self.ip_btn.pack(side="left")
        self.speed_btn = button(r, t("speed"), self.speed, width=170)
        self.speed_btn.pack(side="left", padx=10)

        r = self.row(p, (6, 6))
        label(r, "HOST>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.ping_host = ctk.CTkEntry(r, height=36, width=260)
        self.ping_host.insert(0, "google.com")
        self.ping_host.pack(side="left", padx=(0, 10))
        self.ping_btn = button(r, "ping", self.ping, width=120)
        self.ping_btn.pack(side="left")

        r = self.row(p, (6, 14))
        label(r, "PORT>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.port_host = ctk.CTkEntry(r, height=36, width=186)
        self.port_host.insert(0, "localhost")
        self.port_host.pack(side="left")
        self.port = ctk.CTkEntry(r, height=36, width=68)
        self.port.insert(0, "80")
        self.port.pack(side="left", padx=(6, 10))
        self.port_btn = button(r, t("checkport"), self.check_port, width=150)
        self.port_btn.pack(side="left")
        self.term = self.terminal()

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
                self.term.ok(f"{name:<12} {ip}") if ip else self.term.err(f"{name:<12} {t('na')}")
        self.bg(work, done, self.ip_btn)

    def speed(self):
        self.term.run("speedtest --download")
        self.term.info(t("dl"))

        def done(res):
            mbps, total, secs = res
            self.term.ok(f"{mbps:.1f} Mbit/s")
            self.term.out(f"    {human(total)} / {secs:.1f} s", "dim")
        self.bg(core.speedtest, done, self.speed_btn)

    def ping(self):
        host = self.ping_host.get().strip()
        self.term.run(f"ping -n 4 {host}")
        self.term.info(t("working"))
        self.bg(lambda: core.ping(host), lambda text: self.term.out(text), self.ping_btn)

    def check_port(self):
        host = self.port_host.get().strip()
        try:
            port = int(self.port.get())
        except ValueError:
            return messagebox.showerror("l53s", t("invalid"))
        self.term.run(f"portscan {host}:{port}")

        def done(is_open):
            self.term.ok(t("p_open", port, host)) if is_open else self.term.warn(t("closed", port, host))
        self.bg(lambda: core.port_open(host, port), done, self.port_btn)


class CleanupPage(Page):
    key = "cleanup"
    category = "system"

    def build(self):
        p = self.panel()
        section(p, t("emptyf")).pack(anchor="w", padx=16, pady=(12, 0))
        self.folder = self.folder_row(p)
        r = self.row(p, (0, 14))
        self.scan_btn = button(r, t("scan"), self.scan_empty, kind="ghost", width=140)
        self.scan_btn.pack(side="left")
        self.remove_btn = button(r, t("remove"), self.remove_empty, width=140)
        self.remove_btn.pack(side="left", padx=10)

        p = self.panel()
        section(p, t("tempf")).pack(anchor="w", padx=16, pady=(12, 0))
        label(p, str(core.temp_dir()), muted=True).pack(anchor="w", padx=16, pady=(4, 0))
        label(p, t("temp_note"), color=C.warn, size=12).pack(anchor="w", padx=16, pady=(2, 0))
        r = self.row(p, (10, 14))
        self.tscan_btn = button(r, t("scan"), self.scan_temp, kind="ghost", width=140)
        self.tscan_btn.pack(side="left")
        self.clean_btn = button(r, t("clean"), self.clean_temp, kind="danger", width=140)
        self.clean_btn.pack(side="left", padx=10)
        self.term = self.terminal()
        self.empty, self.temp = [], []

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
        self.bg(lambda: core.empty_folders(folder), done, self.scan_btn)

    def remove_empty(self):
        if not self.empty:
            return self.scan_empty()
        if not self.confirm(t("rm_q", len(self.empty))):
            return
        folders, self.empty = self.empty, []
        self.bg(lambda: core.remove_folders(folders),
                lambda n: self.term.ok(t("removed", n)),
                self.scan_btn, self.remove_btn)

    def scan_temp(self):
        self.term.run("find %TEMP% --older-than 24h")

        def done(res):
            self.temp = res
            limit = 40
            for p, s in res[:limit]:
                self.term.out(f"    {human(s):>9}  {p}")
            if len(res) > limit:
                self.term.out(f"    {t('temp_more', len(res) - limit)}", "dim")
            self.term.ok(t("tempinfo", len(res), human(sum(s for _, s in res))))
        self.bg(core.old_temp_files, done, self.tscan_btn)

    def clean_temp(self):
        if not self.temp:
            return self.scan_temp()
        if self.confirm(t("temp_q", len(self.temp), human(sum(s for _, s in self.temp)))):
            files, self.temp = self.temp, []
            self.term.run("rm %TEMP% --older-than 24h")
            self.bg(lambda: core.delete_files(files),
                    lambda freed: self.term.ok(t("freed", human(freed))),
                    self.tscan_btn, self.clean_btn)


class NotesPage(Page):
    key = "notes"
    category = "files"

    def build(self):
        self.notes = core.load_notes()
        self.editing = None
        self._exists = {}          # path -> bool, filled off-thread so the search never blocks
        self._search_job = None
        p = self.panel()
        section(p, t("new")).pack(anchor="w", padx=16, pady=(12, 0))

        r = self.row(p, (10, 4))
        label(r, "NAME>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.name = ctk.CTkEntry(r, height=36, placeholder_text=t("n_name"))
        self.name.pack(side="left", fill="x", expand=True)

        r = self.row(p, (4, 4))
        label(r, "PATH>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.path = ctk.CTkEntry(r, height=36, placeholder_text=t("n_path"))
        self.path.pack(side="left", fill="x", expand=True)
        button(r, t("n_folder"), self.pick_folder, kind="ghost", width=120).pack(side="left", padx=(10, 0))
        button(r, t("n_file"), self.pick_file, kind="ghost", width=110).pack(side="left", padx=(8, 0))

        r = self.row(p, (4, 4))
        label(r, "NOTE>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.note = ctk.CTkEntry(r, height=36, placeholder_text=t("n_note"))
        self.note.pack(side="left", fill="x", expand=True)

        r = self.row(p, (8, 14))
        self.save_btn = button(r, t("save"), self.save, width=150)
        self.save_btn.pack(side="left")

        r = self.row(self, (0, 8), padx=0)
        label(r, "FIND>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.search = ctk.CTkEntry(r, height=34, width=300, placeholder_text=t("search"))
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self._search_changed())
        self.count = label(r, "", muted=True)
        self.count.pack(side="right")

        self.list = ScrollFrame(self, border_width=1, fg_color=C.term)
        self.list.pack(fill="both", expand=True)
        self.render()
        self._recheck_paths()

    def _search_changed(self):
        if self._search_job:
            try:
                self.after_cancel(self._search_job)
            except tk.TclError:
                pass
        self._search_job = self.after(200, self.render)   # debounce: don't re-render per keystroke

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
            self.render()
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

    def save(self):
        name, path, note = self.name.get().strip(), self.path.get().strip().strip('"'), self.note.get().strip()
        if not name or not path:
            return messagebox.showwarning("l53s", t("n_need"))
        if not Path(path).exists():
            return messagebox.showerror("l53s", t("n_gone", path))
        lname = name.lower()
        # overwriting a different entry with the same name must be confirmed, not silent
        if any(n["name"].lower() == lname and n["name"] != self.editing for n in self.notes):
            if not self.confirm(t("n_exists", name)):
                return
        self.notes = [n for n in self.notes
                      if n["name"].lower() != lname and n["name"] != self.editing]
        self.notes.append({"name": name, "path": path, "note": note})
        self.notes.sort(key=lambda n: n["name"].lower())
        try:
            core.save_notes(self.notes)
        except OSError as e:
            return messagebox.showerror("l53s", t("error", e))
        self.editing = None
        for entry in (self.name, self.path, self.note):
            entry.delete(0, "end")
        self.save_btn.configure(text=f"[ {t('save').upper()} ]")
        self.render()
        self._recheck_paths()

    def edit(self, n):
        self.editing = n["name"]
        for entry, key in ((self.name, "name"), (self.path, "path"), (self.note, "note")):
            entry.delete(0, "end")
            entry.insert(0, n.get(key, ""))
        self.save_btn.configure(text=f"[ {t('save').upper()} * ]")
        self.name.focus()

    def delete(self, n):
        if self.confirm(t("n_del_q", n["name"])):
            self.notes = [x for x in self.notes if x is not n]
            try:
                core.save_notes(self.notes)
            except OSError as e:
                return messagebox.showerror("l53s", t("error", e))
            self.render()

    def open(self, n):
        if not Path(n["path"]).exists():
            return messagebox.showerror("l53s", t("n_gone", n["path"]))
        core.open_in_explorer(n["path"])

    def render(self):
        for w in self.list.winfo_children():
            w.destroy()
        query = self.search.get().strip().lower()
        shown = [n for n in self.notes if not query or query in (n["name"] + n["path"] + (n.get("note") or "")).lower()]
        self.count.configure(text=t("n_count", len(shown)))
        if not self.notes:
            label(self.list, f"[*] {t('n_empty')}", muted=True).pack(anchor="w", padx=10, pady=8)
        for n in shown:
            exists = self._exists.get(n["path"], True)   # from the cached check, never blocks here
            item = ctk.CTkFrame(self.list, border_width=1, fg_color=C.panel2)
            item.pack(fill="x", padx=6, pady=4)
            buttons = ctk.CTkFrame(item, fg_color="transparent")
            buttons.pack(side="right", padx=10, pady=8)
            button(buttons, t("open"), lambda n=n: self.open(n), width=110, height=32).pack(side="left")
            button(buttons, t("edit"), lambda n=n: self.edit(n), kind="ghost", width=110, height=32).pack(side="left", padx=6)
            button(buttons, "x", lambda n=n: self.delete(n), kind="danger", width=44, height=32).pack(side="left")
            info = ctk.CTkFrame(item, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            label(info, f"▸ {n['name']}", color=C.accent, bold=True, size=14, anchor="w").pack(anchor="w")
            path_text = n["path"] if exists else f"[-] {t('n_missing')}:  {n['path']}"
            label(info, path_text, color=None if exists else C.danger, muted=exists, size=12, anchor="w").pack(anchor="w")
            if n.get("note"):
                label(info, f"// {n['note']}", size=12, anchor="w", wraplength=520, justify="left").pack(anchor="w")
            for w in (item, info, *info.winfo_children()):
                w.bind("<Double-Button-1>", lambda e, n=n: self.open(n))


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
        r = self.row(p, (14, 6))
        label(r, "URL>", color=C.accent, bold=True, width=50, anchor="w").pack(side="left")
        self.url = ctk.CTkEntry(r, height=38, placeholder_text="https://youtube.com/watch?v=…")
        self.url.pack(side="left", fill="x", expand=True)

        r = self.row(p, (6, 6))
        label(r, "FMT>", color=C.accent, bold=True, width=50, anchor="w").pack(side="left")
        self.fmt = ctk.CTkSegmentedButton(r, values=["MP3", "MP4"], height=36, command=self.switch_fmt)
        self.fmt.set("MP3")
        self.fmt.pack(side="left")
        self.quality = ctk.CTkOptionMenu(r, values=self.VIDEO_Q, height=36, width=120)
        self.quality.set("Best")

        r = self.row(p, (6, 6))
        label(r, "LOGIN>", color=C.accent, bold=True, width=50, anchor="w").pack(side="left")
        self.cookies = ctk.CTkOptionMenu(r, values=["Off", "Chrome", "Edge", "Firefox", "Brave", "Opera"],
                                         height=36, width=130)
        self.cookies.set("Off")
        self.cookies.pack(side="left")
        label(r, "// " + t("login_hint"), muted=True, size=12).pack(side="left", padx=(12, 0))

        self.folder = self.folder_row(p, core.DOWNLOADS)
        r = self.row(p, (0, 10))
        self.btn = button(r, t("download_now"), self.start, width=170)
        self.btn.pack(side="left")
        label(p, "// " + t("dl_retry"), muted=True, size=12, wraplength=620,
              justify="left").pack(anchor="w", padx=16, pady=(0, 4))
        self.note = label(p, "", muted=True, size=12, wraplength=620, justify="left")
        self.note.pack(anchor="w", padx=16, pady=(0, 10))
        self.term = self.terminal()
        self.switch_fmt("MP3")
        self.check_env()

    def switch_fmt(self, value):
        # same dropdown serves both: resolutions for MP4, bitrates for MP3
        if value == "MP4":
            self.quality.configure(values=self.VIDEO_Q)
            self.quality.set("Best")
        else:
            self.quality.configure(values=self.AUDIO_Q)
            self.quality.set("192k")
        self.quality.pack(side="left", padx=(10, 0))

    def check_env(self):
        if not media.ytdlp_version():
            self.note.configure(text="[!] " + t("no_ytdlp"), text_color=C.danger)
        elif not media.find_ffmpeg():
            self.note.configure(text="[!] " + t("no_ffmpeg"), text_color=C.accent)
        else:
            self.note.configure(text="// yt-dlp " + media.ytdlp_version() + "  ·  " + t("ff_ok"), text_color=C.muted)

    def start(self):
        url = self.url.get().strip()
        if not url:
            return
        if not media.ytdlp_version():
            return messagebox.showerror("l53s", t("no_ytdlp"))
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

        progress = self.throttled(self.term.progress)      # one live line, not thousands
        lines = {"ok": self.term.ok, "info": self.term.info, "warn": self.term.warn}

        def on_line(tag, text):            # called from the yt-dlp thread
            if tag == "progress":
                progress(text)
            else:
                self.post(lines.get(tag, self.term.out), text)

        def failed(error):
            if isinstance(error, media.BotCheck):
                self.term.err(t("bot_check"))
            elif isinstance(error, media.NeedFfmpeg):
                self.term.err(t("need_ffmpeg"))
            else:
                self.term.err(str(error) or type(error).__name__)
        self.bg(lambda: media.download(url, fmt, quality, folder, on_line, cookies, bitrate),
                lambda title: self.term.ok(t("dl_saved", title)), self.btn, failed=failed)


class ConvertPage(Page):
    key = "convert"
    category = "media"

    def build(self):
        p = self.panel()
        self.files = []
        r = self.row(p, (14, 6))
        self.pick_btn = button(r, t("pick_videos"), self.pick, kind="ghost", width=170)
        self.pick_btn.pack(side="left")
        label(r, "BITRATE>", color=C.accent, bold=True).pack(side="left", padx=(16, 8))
        self.bitrate = ctk.CTkOptionMenu(r, values=["128k", "192k", "256k", "320k"], height=36, width=110)
        self.bitrate.set("192k")
        self.bitrate.pack(side="left")

        self.folder = self.folder_row(p)
        label(p, "// " + t("convert_hint"), muted=True, size=12).pack(anchor="w", padx=16, pady=(0, 6))
        r = self.row(p, (0, 14))
        self.btn = button(r, t("convert_now"), self.start, width=170)
        self.btn.pack(side="left")
        self.note = label(p, "", muted=True, size=12)
        self.note.pack(anchor="w", padx=16, pady=(0, 10))
        self.term = self.terminal()
        if not media.find_ffmpeg():
            self.note.configure(text="[!] " + t("no_ffmpeg"), text_color=C.danger)

    def pick(self):
        chosen = filedialog.askopenfilenames(
            filetypes=[("Video / audio", "*.mp4 *.mkv *.avi *.mov *.webm *.m4a *.wav *.flac *.aac"),
                       ("All files", "*.*")])
        if chosen:
            self.files = list(chosen)
            self.term.run(f"queue {len(self.files)} file(s)")
            for f in self.files:
                self.term.out(f"    {f}")

    def start(self):
        if not self.files:
            return self.pick()
        if not media.find_ffmpeg():
            return messagebox.showerror("l53s", t("no_ffmpeg"))
        # empty folder field = save next to each file (not the current working dir)
        raw = self.folder.get().strip().strip('"')
        out = Path(raw).expanduser() if raw else None
        if out is not None and not out.is_dir():
            return messagebox.showerror("l53s", t("nofolder", out))
        bitrate = self.bitrate.get()
        files = list(self.files)

        def on_line(tag, text):
            self.post(self.term.info, text)

        def work():
            done = []
            for f in files:
                try:
                    dest = media.to_mp3(f, out, bitrate, on_line)
                    self.post(self.term.ok, f"→ {dest.name}")
                    done.append(dest)
                except Exception as e:
                    self.post(self.term.err, f"{Path(f).name}: {e}")
            return done

        def finished(done):
            self.term.ok(t("converted", len(done)))
            self.files = []
        self.bg(work, finished, self.btn, self.pick_btn)


class BackupPage(Page):
    key = "backup"
    category = "system"

    def build(self):
        p = self.panel()
        section(p, t("bk_create")).pack(anchor="w", padx=16, pady=(12, 4))
        label(p, "// " + t("bk_hint"), muted=True, size=12, wraplength=620,
              justify="left").pack(anchor="w", padx=16, pady=(0, 6))
        self.folder = self.folder_row(p, core.DOWNLOADS)
        r = self.row(p, (0, 14))
        self.save_btn = button(r, t("bk_save"), self.save, width=200)
        self.save_btn.pack(side="left")

        p = self.panel()
        section(p, t("bk_restore")).pack(anchor="w", padx=16, pady=(12, 4))
        label(p, "// " + t("bk_restore_hint"), muted=True, size=12, wraplength=620,
              justify="left").pack(anchor="w", padx=16, pady=(0, 6))
        r = self.row(p, (0, 14))
        self.load_btn = button(r, t("bk_pick"), self.restore, kind="ghost", width=200)
        self.load_btn.pack(side="left")

        self.term = self.terminal()

    def save(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        if not core.backup_targets():
            return self.term.err(t("bk_none"))
        self.term.run(f'backup --save "{folder}"')
        self.bg(lambda: core.make_backup(folder),
                lambda path: self.term.ok(t("bk_done", path)), self.save_btn)

    def restore(self):
        path = filedialog.askopenfilename(
            title="l53s backup",
            initialdir=str(core.DOWNLOADS),
            filetypes=[("l53s backup", "*.zip"), ("All files", "*.*")])
        if not path:
            return
        if not self.confirm(t("bk_confirm")):
            return
        self.term.run(f'backup --restore "{path}"')

        def work():
            try:
                return ("ok", core.restore_backup(path))
            except Exception:
                return ("bad", 0)

        def done(res):
            tag, count = res
            if tag == "bad":
                return self.term.err(t("bk_bad"))
            self.term.ok(t("bk_restored", count))
            # reload the restored data into memory and rebuild the UI, so settings,
            # language and notes can't be overwritten by the still-open old state
            brand.load()
            i18n.load()
            app = self.winfo_toplevel()
            if hasattr(app, "_reload"):
                app.load_tool_settings()
                app._reload()
            else:
                messagebox.showinfo("l53s", t("bk_restart"))

        self.bg(work, done, self.load_btn)


class IPLookupPage(Page):
    key = "iplookup"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (14, 14))
        label(r, "IP>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.ip_entry = ctk.CTkEntry(r, height=36, width=280)
        self.ip_entry.pack(side="left", padx=(0, 10))
        self.ip_entry.bind("<Return>", lambda e: self.lookup())
        self.look_btn = button(r, t("lookup"), self.lookup, width=150)
        self.look_btn.pack(side="left")
        self.term = self.terminal()

    def lookup(self):
        target = self.ip_entry.get().strip()
        if not target:
            return messagebox.showerror("l53s", t("invalid"))
        self.term.run(f"iplookup {target}")
        self.term.info(t("working"))

        def done(d):
            self.term.ok(d.get("query", target))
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
        self.bg(lambda: core.ip_lookup(target), done, self.look_btn)


class ProxyCheckPage(Page):
    key = "proxychk"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (12, 6))
        self.load_btn = button(r, t("p_loadfile"), self.load_file, kind="ghost", width=150)
        self.load_btn.pack(side="left")
        self.check_btn = button(r, t("p_check"), self.check, width=130)
        self.check_btn.pack(side="left", padx=10)
        box = self.row(p, (0, 4))
        self.text = ctk.CTkTextbox(box, height=150, font=font(13), fg_color=C.term,
                                   border_width=1, border_color=C.line)
        self.text.pack(fill="x")
        label(self.row(p, (0, 12)), f"// {t('p_paste')}", muted=True, size=12).pack(side="left")
        self.term = self.terminal()

    def load_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("Text", "*.txt *.csv *.log"), ("All files", "*.*")])
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return messagebox.showerror("l53s", t("error", e))
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)

    def check(self):
        proxies = core.parse_proxies(self.text.get("1.0", "end"))
        if not proxies:
            return messagebox.showwarning("l53s", t("p_none"))
        self.term.run("proxycheck")
        self.term.info(t("p_found", len(proxies)))
        if any((px.get("scheme") or "").startswith("socks") for px in proxies):
            self.term.warn(t("p_socks"))      # SOCKS are parsed but not tested

        progress = self.throttled(self.term.progress)

        def on_result(done, total, r):
            progress(t("p_progress", done, total))         # live "12/80 checked"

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
        self.bg(lambda: core.check_proxies(proxies, on_result=on_result), done,
                self.check_btn, self.load_btn)


class LinkScanPage(Page):
    key = "linkscan"
    category = "network"

    def build(self):
        p = self.panel()
        r = self.row(p, (14, 6))
        label(r, "URL>", color=C.accent, bold=True, width=60, anchor="w").pack(side="left")
        self.url_entry = ctk.CTkEntry(r, height=36, width=380)
        self.url_entry.pack(side="left", padx=(0, 10))
        self.url_entry.bind("<Return>", lambda e: self.scan())
        self.scan_btn = button(r, t("scan"), self.scan, width=130)
        self.scan_btn.pack(side="left")
        # URL-only by default; following redirects actually opens the link (opt-in)
        r2 = self.row(p, (0, 2))
        self.follow_sw = ctk.CTkSwitch(r2, text=t("ls_follow"), font=font(13), progress_color=C.accent)
        self.follow_sw.pack(side="left")
        label(p, t("ls_note"), muted=True).pack(anchor="w", padx=16, pady=(0, 10))
        self.term = self.terminal()

    def scan(self):
        url = self.url_entry.get().strip()
        if not url:
            return messagebox.showerror("l53s", t("invalid"))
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
        self.bg(lambda: core.scan_link(url, fetch=fetch), done, self.scan_btn)


class TerminalPage(Page):
    key = "terminal"
    category = "system"

    def build(self):
        self.session = None
        self._session_id = 0
        self._hist, self._hix = [], 0
        top = self.panel()
        r = self.row(top, (12, 10))
        self.shell_sel = ctk.CTkSegmentedButton(r, values=[t("trm_ps"), t("trm_cmd")],
                                                command=lambda *_: self._restart())
        self.shell_sel.set(t("trm_cmd"))
        self.shell_sel.pack(side="left")
        self.admin_sw = ctk.CTkSwitch(r, text=t("trm_admin"), command=self._toggle_admin,
                                      font=font(13), progress_color=C.accent)
        self.admin_sw.pack(side="left", padx=16)
        if core.is_admin():
            self.admin_sw.select()
            self.admin_sw.configure(state="disabled")
        button(r, t("trm_restart"), self._restart, kind="ghost", width=130).pack(side="left", padx=10)
        button(r, t("trm_clear"), lambda: self.term.clear(), kind="ghost", width=110).pack(side="left")
        # shortcuts bar: saved multi-command macros, one click runs them all in order
        self._settings = self.winfo_toplevel().tool_settings
        self._shortcuts = [dict(name=sc["name"], commands=list(sc["commands"]))
                           for sc in self._settings["shortcuts"]]
        self._sc_bar = ctk.CTkScrollableFrame(self, orientation="horizontal", height=52, fg_color="transparent")
        self._sc_bar.pack(fill="x", pady=(0, 6))
        self._render_shortcuts()
        # input row pinned to the bottom, terminal fills the space above it
        inp = ctk.CTkFrame(self, fg_color="transparent")
        inp.pack(side="bottom", fill="x", pady=(10, 0))
        label(inp, ">", color=C.accent, bold=True, width=22, anchor="w").pack(side="left")
        self.cmd = ctk.CTkEntry(inp, height=38, placeholder_text=t("trm_cmd_ph"))
        self.cmd.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.cmd.bind("<Return>", lambda e: self._send())
        self.cmd.bind("<Up>", self._hist_up)
        self.cmd.bind("<Down>", self._hist_down)
        button(inp, t("trm_send"), self._send, width=120).pack(side="left")
        self.term = self.terminal()
        self.term.enable_input(self._submit_from_terminal)
        # a session keeps the job queue open for as long as it lives: look for output less
        # often while it is silent, and even less while the page isn't shown
        self._ui_idle_ms = 250
        tk.Misc.bind(self, "<Map>", lambda e: self._shown(True), add="+")
        tk.Misc.bind(self, "<Unmap>", lambda e: self._shown(False), add="+")
        self._restart()
        self.cmd.focus_set()

    def _shown(self, visible):
        self._ui_idle_ms = 250 if visible else 500
        if visible and self._ui_timer is not None:
            self.ui_wake()

    def _shell(self):
        return "powershell" if self.shell_sel.get() == t("trm_ps") else "cmd"

    def _toggle_admin(self):
        if core.is_admin():
            self.admin_sw.select()
            return
        if not self.admin_sw.get():
            return
        if messagebox.askyesno("l53s", t("trm_admin_q")):
            try:
                core.relaunch_as_admin()
                top = self.winfo_toplevel()
                top.after(200, top.destroy)
            except Exception as e:
                self.admin_sw.deselect()
                self.term.err(t("error", e))
        else:
            self.admin_sw.deselect()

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
            return self.term.err(t("error", e))
        self.ui_begin()                    # listen until on_exit

    def _on_output(self, sid, text):
        if sid == self._session_id:
            self.term.write_ansi(text)

    def _at_prompt(self, typed=0):
        """True if cmd's prompt stands right in front of the input (or in front of the
        last `typed` characters), i.e. no program is running that would read the line."""
        return self._shell() == "cmd" and core.is_cmd_prompt(self.term.line_before(typed))

    def _run_command(self, command, echo=True):
        if not self.session or not self.session.alive:
            self._restart()
        if command.strip():
            self._hist.append(command)
        self._hix = len(self._hist)
        first, _, more = command.partition("\n")
        # Behind cmd's prompt only the first line is shown here: cmd repeats each further
        # line itself behind the prompt it belongs to. Input for a running program and
        # everything in PowerShell is shown completely, nobody else would do it.
        at_prompt = self._at_prompt(0 if echo else len(command) + 1)
        if echo:
            self.term.write((first if at_prompt else command) + "\n", "hl")
        elif at_prompt and more:
            self.term.erase_before_input(len(more) + 1)
        if self.session:
            self.session.send(command, shown=at_prompt)
            self.ui_wake()

    def _send(self):
        self._run_command(self.cmd.get(), echo=True)
        self.cmd.delete(0, "end")

    def _submit_from_terminal(self, text):
        # text is already visible in the terminal (typed/pasted there), so don't echo
        self._run_command(text, echo=False)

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
        label(self._sc_bar, f"{t('sk_label')}:", muted=True, size=12).pack(side="left", padx=(2, 8))
        for idx, sc in enumerate(self._shortcuts):
            b = button(self._sc_bar, f"▶ {sc['name']}", lambda i=idx: self._run_shortcut(i),
                       kind="ghost", height=32)
            b.pack(side="left", padx=4)
            b.bind("<Button-3>", lambda e, i=idx: self._sc_menu(e, i))
        button(self._sc_bar, "+", self._shortcut_dialog, height=32, width=42).pack(side="left", padx=(8, 2))
        if self._shortcuts:
            label(self._sc_bar, f"// {t('sk_hint')}", muted=True, size=11).pack(side="left", padx=(10, 2))

    def _save_shortcuts(self):
        self._settings["shortcuts"] = [dict(name=sc["name"], commands=list(sc["commands"]))
                                       for sc in self._shortcuts]
        if not self._settings.save():
            messagebox.showerror("l53s", t("save_fail"))

    def _run_shortcut(self, i):
        sc = self._shortcuts[i]
        if not self.session or not self.session.alive:
            self._restart()
        at_prompt = self._at_prompt()
        self.term.write(f"\n[ {sc['name']} ]\n", "ok")
        for n, cmd in enumerate(sc["commands"], 1):
            self.term.write(f"{n}. {cmd}\n", "dim")
        if self.session:
            # an empty line first gives cmd a fresh prompt below the list; from there on
            # it shows each command itself, right where its output begins
            self.session.send("\n".join([""] * at_prompt + sc["commands"]), shown=at_prompt)
            self.ui_wake()

    def _delete_shortcut(self, i):
        sc = self._shortcuts[i]
        if messagebox.askyesno("l53s", t("sk_del_q", sc["name"])):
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
        name = ctk.CTkEntry(dlg, height=36, placeholder_text=t("sk_name"))
        name.pack(fill="x", padx=20)
        label(dlg, f"// {t('sk_cmds')}", muted=True, size=12).pack(anchor="w", padx=20, pady=(12, 4))
        box = ctk.CTkTextbox(dlg, height=200, font=font(13))
        box.pack(fill="both", expand=True, padx=20)
        if editing:
            sc = self._shortcuts[index]
            name.insert(0, sc["name"])
            box.insert("1.0", "\n".join(sc["commands"]))
        btns = ctk.CTkFrame(dlg, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=16)
        button(btns, t("sk_cancel"), dlg.destroy, kind="ghost", width=120).pack(side="right", padx=(8, 0))

        def save():
            nm = name.get().strip()
            cmds = [ln for ln in box.get("1.0", "end").splitlines() if ln.strip()]
            if not nm or not cmds:
                return messagebox.showwarning("l53s", t("sk_req"), parent=dlg)
            entry = {"name": nm, "commands": cmds}
            if editing:
                self._shortcuts[index] = entry
            else:
                self._shortcuts.append(entry)
            self._save_shortcuts()
            self._render_shortcuts()
            dlg.destroy()
        button(btns, t("save"), save, width=150).pack(side="right")
        name.focus_set()

    def destroy(self):
        self._close_session()
        super().destroy()


PAGES = [SystemPage, CleanupPage, BackupPage, TerminalPage, NotesPage, SortPage, DuplicatesPage,
         BiggestPage, HashPage, DownloadPage, ConvertPage, NetworkPage,
         IPLookupPage, ProxyCheckPage, LinkScanPage]
