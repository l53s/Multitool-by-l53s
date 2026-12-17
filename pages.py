import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

import core
import media
from core import human
from l53s_ui import Page, Meter, ScrollFrame, button, label, section, font, t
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
                ("system",   t("system"),   info["os"]),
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
        label(p, "// " + t("temp_note"), muted=True, size=11, wraplength=640,
              justify="left").pack(anchor="w", padx=16, pady=(0, 12))

        p = self.panel(scroll)
        section(p, t("drives")).pack(anchor="w", padx=16, pady=(12, 6))
        self.drives = {}
        for d, _, _ in core.drives():
            m = Meter(p, d)
            m.pack(fill="x", padx=16, pady=(0, 10))
            self.drives[d] = m
        self.refresh()
        # CPU/GPU/driver come from a slow PowerShell query → load off the UI thread,
        # then fill in via the main-thread timer (safe, unlike after() from a thread).
        self._hw = None
        threading.Thread(target=self._load_hw, daemon=True).start()
        self.later(150, self._poll_hw)
        self._refresh_sensors()

    def _load_hw(self):
        try:
            self._hw = core.hardware()
        except Exception:
            self._hw = {"cpu": "", "gpus": [], "ram_total": 0}

    def _poll_hw(self):
        if self._hw is None:
            self.later(150, self._poll_hw)
        else:
            self._fill_hw(self._hw)

    def _fill_hw(self, hw):
        if not self.winfo_exists():
            return
        self.vals["cpu"].configure(text=hw.get("cpu") or "?")
        gpus = hw.get("gpus") or []
        self.vals["gpu"].configure(text="\n".join(g["name"] for g in gpus if g["name"]) or "?")
        lines = []
        for g in gpus:
            bit = " · ".join(x for x in (g["driver"], g["date"]) if x)
            if bit:
                lines.append(bit)
        self.vals["driver"].configure(text="\n".join(lines) or "?")

    # ── live sensors (CPU load + temperatures) ──
    def _refresh_sensors(self):
        self._sensors = None
        threading.Thread(target=self._load_sensors, daemon=True).start()
        self.later(250, self._poll_sensors)

    def _load_sensors(self):
        try:
            self._sensors = core.sensors()
        except Exception:
            self._sensors = {"cpu_load": None, "cpu_temp": None, "gpus": [], "disks": []}

    def _poll_sensors(self):
        if not self.winfo_exists():
            return
        if self._sensors is None:
            self.later(250, self._poll_sensors)
            return
        self._fill_sensors(self._sensors)
        self.later(4000, self._refresh_sensors)

    @staticmethod
    def _temp_color(c):
        return C.danger if c >= 85 else (C.accent if c >= 70 else None)

    def _fill_sensors(self, s):
        if not self.winfo_exists():
            return
        load = s.get("cpu_load")
        if isinstance(load, (int, float)):
            self.cpuload.set(load, 100, f"{int(load)} %")
        else:
            self.cpuload.set(0, 100, t("temp_na"))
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

    def refresh(self):
        used, total = core.ram()
        self.ram.set(used, total, t("used_of", human(used), human(total)))
        self.uptime.configure(text=t("uptimef", *core.uptime()))
        for d, used, total in core.drives():
            if d in self.drives:
                self.drives[d].set(used, total, t("used_of", human(used), human(total)))
        self.later(2000, self.refresh)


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
        plan = core.sort_plan(folder, t)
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
        progress = lambda f: self.after(0, self.bar.set, f)
        self.bg(lambda: core.find_duplicates(folder, progress), self.done, self.btn, self.del_btn)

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
        wasted = sum(size * (len(g) - 1) for size, g in groups)
        info = f"[+] {t('wasted', len(groups), human(wasted))}"
        if len(groups) > self.MAX_GROUPS:
            info += f"   [!] {t('toomany', self.MAX_GROUPS)}"
        label(self.list, info, color=C.accent, bold=True).pack(anchor="w", padx=10, pady=(6, 2))
        for n, (size, paths) in enumerate(groups[:self.MAX_GROUPS], 1):
            paths = sorted(paths, key=lambda p: p.stat().st_mtime)
            label(self.list, f"┌─ #{n:03d}  {human(size)}  ×{len(paths)}", color=C.accent).pack(anchor="w", padx=10, pady=(12, 2))
            items = []
            for i, p in enumerate(paths):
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

        def done(n):
            messagebox.showinfo("l53s", t("deleted", n))
            self.scan()
        self.bg(lambda: core.to_recycle_bin(paths), done, self.del_btn, self.btn)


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
        self.expected = ctk.CTkEntry(grid, height=34, placeholder_text="paste hash …")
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

        def done(res):
            for name, h in res.items():
                self.vars[name].set(h)
            self.check()
        self.bg(lambda: core.hashes(p), done, self.btn)

    def check(self):
        exp = self.expected.get().strip().lower()
        if not exp or self.vars["md5"].get() in ("", t("working")):
            return self.result.configure(text=" ")
        match = exp in (v.get() for v in self.vars.values())
        self.result.configure(text=t("hmatch") if match else t("hnomatch"), text_color=C.accent if match else C.danger)


class NetworkPage(Page):
    key = "network"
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
        button(r, t("remove"), self.remove_empty, width=140).pack(side="left", padx=10)

        p = self.panel()
        section(p, t("tempf")).pack(anchor="w", padx=16, pady=(12, 0))
        label(p, str(core.temp_dir()), muted=True).pack(anchor="w", padx=16, pady=(4, 0))
        r = self.row(p, (10, 14))
        self.tscan_btn = button(r, t("scan"), self.scan_temp, kind="ghost", width=140)
        self.tscan_btn.pack(side="left")
        button(r, t("clean"), self.clean_temp, kind="danger", width=140).pack(side="left", padx=10)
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
        if self.confirm(t("rm_q", len(self.empty))):
            self.term.ok(t("removed", core.remove_folders(self.empty)))
            self.empty = []

    def scan_temp(self):
        self.term.run("find %TEMP% --older-than 24h")

        def done(res):
            self.temp = res
            self.term.ok(t("tempinfo", len(res), human(sum(s for _, s in res))))
        self.bg(core.old_temp_files, done, self.tscan_btn)

    def clean_temp(self):
        if not self.temp:
            return self.scan_temp()
        if self.confirm(t("temp_q", len(self.temp), human(sum(s for _, s in self.temp)))):
            files, self.temp = self.temp, []
            self.term.run("rm %TEMP% --older-than 24h")
            self.bg(lambda: core.delete_files(files), lambda freed: self.term.ok(t("freed", human(freed))))


class NotesPage(Page):
    key = "notes"
    category = "files"

    def build(self):
        self.notes = core.load_notes()
        self.editing = None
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
        self.search.bind("<KeyRelease>", lambda e: self.render())
        self.count = label(r, "", muted=True)
        self.count.pack(side="right")

        self.list = ScrollFrame(self, border_width=1, fg_color=C.term)
        self.list.pack(fill="both", expand=True)
        self.render()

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
        replace = {self.editing, name}
        self.notes = [n for n in self.notes if n["name"] not in replace]
        self.notes.append({"name": name, "path": path, "note": note})
        self.notes.sort(key=lambda n: n["name"].lower())
        core.save_notes(self.notes)
        self.editing = None
        for entry in (self.name, self.path, self.note):
            entry.delete(0, "end")
        self.save_btn.configure(text=f"[ {t('save').upper()} ]")
        self.render()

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
            core.save_notes(self.notes)
            self.render()

    def open(self, n):
        if not Path(n["path"]).exists():
            return messagebox.showerror("l53s", t("n_gone", n["path"]))
        core.open_in_explorer(n["path"])

    def render(self):
        for w in self.list.winfo_children():
            w.destroy()
        query = self.search.get().strip().lower()
        shown = [n for n in self.notes if not query or query in (n["name"] + n["path"] + n.get("note", "")).lower()]
        self.count.configure(text=t("n_count", len(shown)))
        if not self.notes:
            label(self.list, f"[*] {t('n_empty')}", muted=True).pack(anchor="w", padx=10, pady=8)
        for n in shown:
            exists = Path(n["path"]).exists()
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
    VIDEO_Q = ["Best", "4K", "2K", "1080p", "720p", "480p", "360p"]
    AUDIO_Q = ["320k", "256k", "192k", "128k"]
    VMAP = {"Best": None, "4K": 2160, "2K": 1440, "1080p": 1080,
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

        self.folder = self.folder_row(p, media.DOWNLOADS)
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
            self.note.configure(text="// yt-dlp " + media.ytdlp_version() + "  ·  ffmpeg ok", text_color=C.muted)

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

        def on_line(tag, text):
            self.after(0, lambda: getattr(self.term, {"progress": "info", "ok": "ok",
                       "info": "info", "err": "err"}.get(tag, "out"))(text))

        def work():
            try:
                title = media.download(url, fmt, quality, folder, on_line, cookies, bitrate)
                self.after(0, lambda: self.term.ok(f"saved: {title}"))
            except media.BotCheck:
                self.after(0, lambda: self.term.err(t("bot_check")))
            except media.NeedFfmpeg:
                self.after(0, lambda: self.term.err(t("need_ffmpeg")))
            except Exception as e:
                self.after(0, lambda e=e: self.term.err(str(e)))

        self.bg(work, lambda _: None, self.btn)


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
        out = Path(self.folder.get()).expanduser()
        out = out if out.is_dir() else None
        bitrate = self.bitrate.get()
        files = list(self.files)

        def on_line(tag, text):
            self.after(0, lambda: self.term.info(text))

        def work():
            done = []
            for f in files:
                try:
                    dest = media.to_mp3(f, out, bitrate, on_line)
                    self.after(0, lambda d=dest: self.term.ok(f"→ {d.name}"))
                    done.append(dest)
                except Exception as e:
                    self.after(0, lambda e=e, f=f: self.term.err(f"{Path(f).name}: {e}"))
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
                self.term.err(t("bk_bad"))
            else:
                self.term.ok(t("bk_restored", count))
                messagebox.showinfo("l53s", t("bk_restart"))

        self.bg(work, done, self.load_btn)


PAGES = [SystemPage, CleanupPage, BackupPage, NotesPage, SortPage, DuplicatesPage,
         BiggestPage, HashPage, DownloadPage, ConvertPage, NetworkPage]
