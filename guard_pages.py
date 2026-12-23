"""The modules around security and monitoring, and the watchers behind them that go on
working while another page is shown."""
import os
import subprocess
import threading
import time
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

import core
import guard
from core import human
from l53s_ui import Meter, Page, button, font, label, section, t
from l53s_ui import tokens
from l53s_ui.brand import C
from l53s_ui.errors import error_detail
from l53s_ui.jobs import Repeat
from l53s_ui.widgets import ask, auto_wrap


# ── watchers ──
class Guards:
    """Lives as long as the app, not as long as a page. on_change: pages that show it."""
    CAMERA_EVERY, WIFI_EVERY = 2000, 60000

    def __init__(self, app):
        self.app = app
        self.switch = guard.KillSwitch()
        self.blocked_before = False        # a block of an earlier run is still active
        self.active = None                 # camera/microphone users, None before the first look
        self.warned = set()                # Wi-Fi findings that were already reported
        self.wifi_problem = None           # why the Wi-Fi check doesn't work (text key, detail)
        self.listeners = {}
        # by the name of their setting; the times are read when they are needed
        self.watches = {
            "cam_watch": Repeat(app.after, app.after_cancel, lambda: self.CAMERA_EVERY, self._look_camera),
            "wifi_watch": Repeat(app.after, app.after_cancel, lambda: self.WIFI_EVERY, self._look_wifi)}

    def start(self):
        for name in self.watches:
            if self.app.tool_settings[name]:
                self.watch(name, True)
        self.app.bg(guard.internet_blocked, self._found_block, failed=lambda e: None)

    def _found_block(self, blocked):
        self.blocked_before = blocked and self.switch.state == "off"
        if self.blocked_before:
            self.app.notify_user(t("killswitch"), t("ks_still"), True)
        self.changed("killswitch")

    def changed(self, what):
        page = self.listeners.get(what)
        if page is not None and page.winfo_exists():
            page.refresh()

    def watch(self, name, on):
        """Start or stop cam_watch / wifi_watch."""
        if name == "cam_watch":
            self.active = None
        else:
            self._set_wifi_problem(None)
        self.watches[name].start() if on else self.watches[name].stop()

    def _look_camera(self, finished, wanted):
        def done(uses):
            if not wanted():
                return
            first = self.active is None
            self.active, new = guard.newly_active(self.active or set(), uses)
            if not first:
                for device, _, app in sorted(new):
                    self.app.notify_user(t("cam_" + device), t("cam_started", app), True)
        self.app.bg(guard.device_use, done, failed=lambda e: None, always=finished)

    def _look_wifi(self, finished, wanted):
        def done(networks):
            if not wanted():
                return
            self._set_wifi_problem(None)
            for level, reason, ssid, _ in guard.evil_twins(networks):
                if level != "low" and (ssid, reason) not in self.warned:
                    self.warned.add((ssid, reason))
                    self.app.notify_user(t("wifi"), t("tw_" + reason, ssid), True)

        def failed(error):
            if wanted():
                known = {"wifi_location": "tw_blind_location", "wifi_none": "tw_blind_none"}.get(str(error))
                self._set_wifi_problem((known, "") if known else ("tw_blind_other", error_detail(error)))
        # only what Windows knows anyway: a real scan every minute would disturb games and calls
        self.app.bg(lambda: guard.scan_wifi(fresh=False), done, failed=failed, always=finished)

    def _set_wifi_problem(self, problem):
        """A watcher that can't see anything has to say so: once as a message, and on its page
        as long as it lasts."""
        before, self.wifi_problem = self.wifi_problem, problem
        if problem and not before:
            self.app.notify_user(t("wifi"), self.wifi_problem_text(), True)
        if problem != before:
            self.changed("wifi")

    def wifi_problem_text(self):
        key, detail = self.wifi_problem
        return t(key) + (f" ({detail})" if detail else "")

    # ── kill switch ──
    def arm(self, adapter):
        self.app.ui_begin()                # listen for the watching thread until it reports

        def lost(state, error):
            self.app.post(self._lost, state, error)
        try:
            self.switch.arm(adapter, lost)
        except Exception:
            self.app.ui_end()
            raise
        self.changed("killswitch")

    def _lost(self, state, error):
        self.app.ui_end()
        if state == "blocked":
            self.app.notify_user(t("killswitch"), t("ks_blocked"), True)
        else:
            self.app.notify_user(t("killswitch"), t("ks_block_fail", error), True)
        self.changed("killswitch")

    def disarm(self):
        if self.switch.state == "armed":
            self.switch.disarm()
            self.app.ui_end()
        self.changed("killswitch")

    @property
    def blocked(self):
        return self.switch.state == "blocked" or self.blocked_before

    def release(self, done=None, failed=None, busy=None):
        elevate = not core.is_admin()

        def finished(_):
            self.blocked_before = False
            self.changed("killswitch")
            if done:
                done()
        self.app.bg(lambda: self.switch.release(elevate), finished, busy=busy, failed=failed)

    def stop(self):
        for watch in self.watches.values():
            watch.stop()
        self.switch.disarm()


def restart_as_admin(page):
    """Ask, then restart the whole app with administrator rights."""
    if not page.confirm(t("trm_admin_q")):
        return
    try:
        core.relaunch_as_admin()
    except Exception as e:
        return page._job_failed(e)
    app = page._root()
    app.after(200, app.destroy)


class GuardPage(Page):
    """A page whose content is refreshed while it is on screen: look() is called when it has
    appeared and then every EVERY ms."""
    EVERY = 2000
    look = _look_job = None

    def on_shown(self):
        if self.look is not None:
            self._look_job = self.later(self.EVERY, self.on_shown)
            self.look()

    def on_hidden(self):
        if self._look_job is not None:
            self.cancel_later(self._look_job)
            self._look_job = None

    def head(self, parent, key):
        section(parent, t(key)).pack(anchor="w", padx=tokens.SPACE_L, pady=(tokens.SPACE_M, 4))

    def switch_row(self, parent, text_key, on, command, pady=(0, tokens.SPACE_S)):
        r = self.row(parent, pady)
        sw = ctk.CTkSwitch(r, text=t(text_key), font=font(), progress_color=C.accent,
                           command=lambda: command(bool(sw.get())))
        if on:
            sw.select()
        sw.pack(side="left")
        return sw

    def admin_line(self, parent, key):
        """A hint with a button, only without administrator rights."""
        if not core.is_admin():
            self.hint_row(parent, t(key), "as_admin", lambda: restart_as_admin(self))

    def hint_row(self, parent, text, button_key, command):
        """A warning with the button that helps next to it."""
        r = self.row(parent, (tokens.SPACE_XS, tokens.SPACE_M))
        b = button(r, t(button_key), command, kind="ghost", height=tokens.H_SMALL)
        b.pack(side="right")
        auto_wrap(label(r, "[!] " + text, color=C.warn, size=tokens.FONT_SMALL, anchor="w"),
                  b.cget("width") + tokens.SPACE_XL).pack(side="left")
        return r

    def fail(self, error):
        """Errors of guard.py carry their own text key."""
        if isinstance(error, guard.GuardError):
            return self.say(self.term.warn, t(str(error)))
        self._job_failed(error)

    def to_top(self):
        self.term.yview_moveto(0)

    @property
    def guards(self):
        return self._root().guards


# ── system ──
class RamPage(GuardPage):
    key = "ram"
    category = "system"

    def build(self):
        p = self.panel()
        self.head(p, "ram_now")
        self.used = Meter(p, t("ram_used"))
        self.used.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_S))
        self.cached = Meter(p, t("ram_cached"), color=C.accent)       # a full cache is nothing bad
        self.cached.pack(fill="x", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_S))
        self.note_line(p, "// " + t("ram_note"), (tokens.SPACE_XS, tokens.SPACE_S))
        _, (self.btn,) = self.action_row((t("ram_clear"), self.clear), parent=p)
        self.admin_line(p, "ram_admin")
        self.term = self.terminal()
        self.empty_state(self.term, "e_ram")
        self.look()

    def look(self):
        try:
            used, cached, total = guard.memory()
        except Exception:
            return
        self.used.set(used, total, t("used_of", human(used), human(total)))
        self.cached.set(cached, total, human(cached))

    def clear(self):
        if not core.is_admin():
            return restart_as_admin(self)
        self.term.run("memory --purge-standby")

        def done(freed):
            self.term.ok(t("ram_done", human(freed)))
            self.look()
        self.bg(guard.clear_standby, done, busy=self.btn, failed=self.fail)


# ── files ──
class FolderSizePage(GuardPage):
    key = "foldersize"
    category = "files"
    BAR = 20

    def build(self):
        p = self.panel()
        self.folder = self.folder_row(p, core.HOME)
        _, (self.btn, self.up_btn) = self.action_row((t("scan"), self.scan), [(t("fs_up"), self.up)], parent=p)
        self.up_btn.configure(state="disabled")
        self.term = self.terminal()
        self.empty_state(self.term, "e_foldersize")
        self.on_enter(self.btn, self.folder.entry)
        self.data = self.at = None

    def scan(self):
        folder = self.get_folder(self.folder)
        if not folder:
            return
        self.term.clear()
        self.term.run(f'du "{folder}"')
        self.term.info(t("working"))
        progress = self.throttled(lambda n, size: self.term.progress(t("fs_progress", n, human(size))), 0.2)

        def done(data):
            self.data = data
            self.open(data.root)
        self.bg(lambda cancel: core.FolderSizes(folder).scan(progress, cancel), done, self.up_btn, busy=self.btn,
                cancel=threading.Event(), cancelled=self.cancelled, text=t("job_scan"),
                always=lambda: self.later(1, self._up_state))

    def _up_state(self):
        inside = self.data is not None and self.at != self.data.root
        self.up_btn.configure(state="normal" if inside else "disabled")

    def up(self):
        if self.data is not None and self.at != self.data.root:
            self.open(str(Path(self.at).parent))

    def open(self, folder):
        """Show one level of what was scanned."""
        if folder not in self.data.sizes:
            folder = self.data.root
        self.at = folder
        total, subs, own = self.data.level(folder)
        rows = [(size, path, Path(path).name) for path, size in subs]
        if own:
            rows.append((own, None, t("fs_own")))
        rows.sort(key=lambda r: -r[0])
        self.term.clear()
        self.term.run(f'du "{folder}"')
        self.term.ok(t("fs_total", human(total), len(subs)))
        for size, path, name in rows[:300]:
            part = size / total if total else 0
            bar = "█" * round(part * self.BAR)
            line = f"  {human(size):>10}  {bar:<{self.BAR}} {part * 100:5.1f} %  "
            if path and self.data.can_open(path):
                self.term.out_link(line, name + " ▸", lambda f=path: self.open(f), tag=None)
            elif path:
                self.term.out(line + name)
            else:
                self.term.out(line + name, "dim")
        if self.data.unread:
            self.term.out("")
            self.term.info(t("fs_unread", self.data.unread))
        if subs:
            self.term.info(t("fs_hint"))
        self.to_top()
        self._up_state()


# ── network ──
class ConnectionsPage(GuardPage):
    key = "connections"
    category = "network"
    EVERY = 3000

    def build(self):
        p = self.panel()
        r = self.row(p, (tokens.SPACE_L, tokens.SPACE_S))
        self.mode = ctk.CTkSegmentedButton(r, values=[t("cn_out"), t("cn_ports")], height=tokens.H_CONTROL,
                                           font=font(), command=lambda _: self.load())
        self.mode.set(t("cn_out"))
        self.mode.pack(side="left")
        self.auto = ctk.CTkSwitch(r, text=t("cn_auto"), font=font(), progress_color=C.accent)
        self.auto.pack(side="left", padx=tokens.SPACE_L)
        self.btn = button(r, t("refresh"), self.load, height=tokens.H_CONTROL, width=150)
        self.btn.pack(side="right")
        self.note = self.note_line(p, "", (0, tokens.SPACE_M))
        self.term = self.terminal()
        self.empty_state(self.term, "e_connections")
        self._shown = None
        self._first = True

    def look(self):
        if self._first or self.auto.get():
            self._first = False
            self.load(quiet=True)

    def load(self, quiet=False):
        ports = self.mode.get() == t("cn_ports")
        self.note.configure(text="// " + t("cn_ports_note" if ports else "cn_out_note"))

        def done(conns):
            data = guard.listening(conns) if ports else guard.outgoing(conns)
            if quiet and (ports, data) == self._shown:
                return                     # nothing new: leave the list and its position alone
            at = self.term.yview()[0] if quiet and self._shown and self._shown[0] == ports else 0
            self._shown = (ports, data)
            self.term.clear()
            self.term.run("netstat --listening" if ports else "netstat --outgoing")
            self._ports(data) if ports else self._outgoing(data)
            self.term.yview_moveto(at)
        self.bg(guard.connections, done, busy=None if quiet else self.btn,
                failed=(lambda e: None) if quiet else self.fail)

    def _outgoing(self, data):
        if not data:
            return self.term.ok(t("cn_none"))
        for program, targets in data:
            self.term.out("")
            self.term.ok(f"{program}  ({len(targets)})")
            for address, port, private in targets:
                self.term.out_copy("      ", address, f"  :{port}" + (f"   {t('cn_lan')}" if private else ""))
        self.term.out("")
        self.term.info(t("click_copy_ip"))

    def _ports(self, data):
        for port, proto, program, reach in data:
            text = t({True: "cn_reach", False: "cn_local", None: "cn_udp"}[reach])
            self.term.out(f"  {port:>5}/{proto}  {program:<32} {text}", None if reach else "dim")
        sending = sum(1 for row in data if row[3] is None)
        self.term.ok(t("cn_count", len(data) - sending) + (f"  ·  {t('cn_udp_count', sending)}" if sending else ""))


# ── security ──
class DriversPage(GuardPage):
    key = "drivers"
    category = "security"

    def build(self):
        p = self.panel()
        self.note_line(p, "// " + t("drv_note"), (tokens.SPACE_M, tokens.SPACE_XS))
        state = guard.windows_blocklist_on()
        text, color = {True: ("drv_win_on", C.accent), False: ("drv_win_off", C.warn)}.get(state, ("drv_win_unknown", None))
        self.note_line(p, "[*] " + t(text), (0, tokens.SPACE_XS), color=color)
        _, (self.btn,) = self.action_row((t("drv_check_now"), self.check), parent=p)
        self.term = self.terminal()
        self.empty_state(self.term, "e_drivers")
        self.rules = None

    def check(self):
        self.term.clear()
        self.term.run("drivers --compare microsoft-blocklist")
        progress = self.throttled(lambda f: (self.term.progress(t("drv_progress", int(f * 100))),
                                             self.job_progress(self.btn, f)))

        def work(cancel):
            if self.rules is None:
                self.post(self.term.info, t("drv_load"))
                self.rules = guard.download_driver_list(cancel)
            rules = self.rules
            self.post(self.term.info, t("drv_loaded", len(rules["hashes"]), len(rules["names"]), rules["version"] or "?"))
            return guard.check_drivers(rules, progress, cancel)

        def done(res):
            checked, unread, hits = res
            exact = [h for h in hits if h[0] == "hash"]
            maybe = [h for h in hits if h[0] == "name"]
            self.term.out("")
            for _, path, version in exact:
                self.say(self.term.err, t("drv_hit", path.rsplit("\\", 1)[-1], version))
                self.term.out_copy("      ", path)
            for _, path, version in maybe:
                self.say(self.term.warn, t("drv_maybe", path.rsplit("\\", 1)[-1], version))
                self.term.out_copy("      ", path)
            if hits:
                self.term.out("")
                self.say(self.term.info, t("drv_help"))
            else:
                self.term.ok(t("drv_clean", checked))
            if unread:
                self.term.info(t("drv_unread", unread))
        self.bg(work, done, busy=self.btn, cancel=threading.Event(), cancelled=self.cancelled, failed=self.fail,
                text=t("job_check"))


class WifiPage(GuardPage):
    key = "wifi"
    category = "security"

    def build(self):
        p = self.panel()
        self.head(p, "tw_title")
        self.note_line(p, "// " + t("tw_note"), (0, tokens.SPACE_S))
        self.switch_row(p, "tw_watch", self.settings["wifi_watch"], self._watch, (0, 0))
        self._blind = ctk.CTkFrame(p, fg_color="transparent", height=1)      # why the watcher sees nothing
        self._blind.pack(fill="x", padx=2)     # leaves the border of the panel free
        _, (self.btn,) = self.action_row((t("tw_scan"), self.scan), parent=p)

        p = self.panel()
        self.head(p, "mac_title")
        self.note_line(p, "// " + t("mac_note"), (0, tokens.SPACE_XS))
        self.mac = self.note_line(p, "…", (0, tokens.SPACE_XS), color=C.text)
        r, (self.on_btn, self.off_btn, _win) = self.action_row(
            (t("turn_on"), lambda: self.set_mac(True)),
            [(t("turn_off"), lambda: self.set_mac(False)), (t("mac_settings"), self.open_settings)], parent=p)
        self.term = self.terminal()
        self.empty_state(self.term, "e_wifi")
        self._mac_box, self._mac_admin = p, None
        self.guards.listeners["wifi"] = self
        self.refresh()
        self.cards = []
        self.load_cards()

    def _watch(self, on):
        self.settings["wifi_watch"] = on
        self._root().save_soon()
        self.guards.watch("wifi_watch", on)

    def refresh(self):
        """Show or hide the reason why the watcher can't check anything."""
        for w in self._blind.winfo_children():
            w.destroy()
        problem = self.guards.wifi_problem
        if problem is None:
            return self._blind.configure(height=1)       # an emptied frame would keep its old height
        text = self.guards.wifi_problem_text()
        if problem[0] == "tw_blind_location":
            self.hint_row(self._blind, text, "tw_privacy", lambda: self._open_uri("ms-settings:privacy-location"))
        else:
            self.note_line(self._blind, "[!] " + text, (tokens.SPACE_XS, tokens.SPACE_M), color=C.warn)

    def scan(self):
        self.term.run("wifi --scan")
        self.term.info(t("tw_scanning"))

        def done(networks):
            for n in sorted(networks, key=lambda n: (n["ssid"].lower(), -n["signal"])):
                self.term.out(f"  {n['signal']:>3} %  {n['bssid']}  {n['security']:<11} {n['ssid'] or t('tw_hidden')}", "dim")
            twins = guard.evil_twins(networks)
            self.term.out("")
            for level, reason, ssid, items in twins:
                show = {"high": self.term.err, "med": self.term.warn, "low": self.term.info}[level]
                self.say(show, t("tw_" + reason, ssid))
                if level != "low":
                    for n in items:
                        self.term.out(f"      {n['bssid']}  {n['security']}  {n['signal']} %")
            if not any(x[0] != "low" for x in twins):
                self.term.ok(t("tw_clean", len(networks)))
        self.bg(guard.scan_wifi, done, busy=self.btn, cancel=threading.Event(), cancelled=self.cancelled,
                failed=self.fail)

    # ── random hardware address ──
    def load_cards(self):
        def done(cards):
            self.cards = cards
            text = "\n".join(f"{c['name']}:  {c['mac']}  ({t('mac_random' if c['random'] else 'mac_real')})" for c in cards)
            self.mac.configure(text=text or t("wifi_none"))
            for b in (self.on_btn, self.off_btn):
                b.configure(state="normal" if cards else "disabled")
        self.bg(guard.wifi_cards, done, failed=lambda e: done([]))

    def set_mac(self, on):
        names = [c["name"] for c in self.cards]
        self.term.run(f"netsh wlan set randomization {'yes' if on else 'no'}")

        def done(_):
            self.term.ok(t("mac_done_on" if on else "mac_done_off"))
            self.load_cards()

        def failed(e):
            # Windows' own words come last, they are rarely of any help
            if core.is_admin():
                self.say(self.term.warn, t("mac_fail"))
            else:
                self.say(self.term.warn, t("mac_fail_rights"))
                if self._mac_admin is None:
                    self._mac_admin = self.hint_row(self._mac_box, t("mac_admin"), "as_admin", lambda: restart_as_admin(self))
            self.term.info(error_detail(e))
        self.bg(lambda: [guard.set_random_mac(n, on) for n in names], done, busy=self.on_btn if on else self.off_btn,
                failed=failed)

    def open_settings(self):
        self._open_uri("ms-settings:network-wifi")

    def _open_uri(self, uri):
        try:
            subprocess.Popen(["explorer", uri])
        except OSError as e:
            self._job_failed(e)


class SandboxPage(GuardPage):
    key = "sandbox"
    category = "security"

    def build(self):
        p = self.panel()
        there = guard.sandbox_exe() is not None
        r = self.row(p, (tokens.SPACE_L, tokens.SPACE_S))
        self.field(r, "FILE")
        button(r, t("pickfile"), self.pick, kind="ghost", height=tokens.H_CONTROL).pack(
            side="right", padx=(tokens.SPACE_S, 0))
        self.file = ctk.CTkEntry(r, height=tokens.H_CONTROL)
        self.file.pack(side="left", fill="x", expand=True)
        self.initial_focus = self.file
        self.net = self.switch_row(p, "sbx_net", False, lambda on: None, (0, 0))
        self.note_line(p, "// " + t("sbx_note"), (tokens.SPACE_XS, 0))
        _, (self.btn,) = self.action_row((t("sbx_open"), self.open), parent=p)
        self.on_enter(self.btn, self.file)
        if not there:
            self.btn.configure(state="disabled")
            self.hint_row(p, t("sbx_missing"), "sbx_features", self.features)

        p = self.panel()
        self.head(p, "sbx_menu_title")
        self.menu = self.switch_row(p, "sbx_menu", guard.sandbox_menu_enabled(), self.set_menu, (0, tokens.SPACE_XS))
        self.note_line(p, "// " + t("sbx_menu_note"), (0, tokens.SPACE_M))
        if not there:
            self.menu.configure(state="disabled")
        self.term = self.terminal()
        self.empty_state(self.term, "e_sandbox")

    def pick(self):
        if f := filedialog.askopenfilename(filetypes=[("exe, msi, bat, cmd", "*.exe *.msi *.bat *.cmd"), ("*.*", "*.*")]):
            self.file.delete(0, "end")
            self.file.insert(0, str(Path(f)))

    def open(self):
        path = Path(self.file.get().strip().strip('"'))
        if not path.is_file():
            return self.reject(t("nofile"), self.file)
        net = bool(self.net.get())
        self.term.run(f'sandbox "{path}"')
        self.bg(lambda: guard.open_in_sandbox(path, net), lambda _: self.term.ok(t("sbx_started", path.name)),
                busy=self.btn, failed=self.fail)

    def features(self):
        try:
            subprocess.Popen(["explorer", str(Path(os.environ.get("SystemRoot", r"C:\Windows"))
                                         / "System32" / "OptionalFeatures.exe")])
        except OSError as e:
            self._job_failed(e)

    def set_menu(self, on):
        try:
            guard.set_sandbox_menu(on, core.launch_command(), t("sbx_menu_text"))
            self.toast(t("sbx_menu_on" if on else "sbx_menu_off"))
        except Exception as e:
            self.menu.deselect() if on else self.menu.select()
            self._job_failed(e)


class CameraPage(GuardPage):
    key = "camguard"
    category = "security"

    def build(self):
        p = self.panel()
        self.head(p, "cam_now")
        self.state = {}
        for device in guard.DEVICES:
            r = self.row(p, (0, tokens.SPACE_S))
            label(r, t("cam_" + device), bold=True, width=130, anchor="w").pack(side="left")
            self.state[device] = label(r, "…", muted=True, anchor="w")
            self.state[device].pack(side="left")
        self.switch_row(p, "cam_watch", self.settings["cam_watch"], self._watch, (tokens.SPACE_XS, 0))
        self.note_line(p, "// " + t("cam_note"), (tokens.SPACE_XS, tokens.SPACE_M))
        self.term = self.terminal()
        self.empty_state(self.term, "e_camguard")
        self._shown = None

    def _watch(self, on):
        self.settings["cam_watch"] = on
        self._root().save_soon()
        self.guards.watch("cam_watch", on)

    def look(self):
        self.bg(guard.device_use, self.show, failed=lambda e: self.show([]))

    def show(self, uses):
        for device, lab in self.state.items():
            apps = sorted({u["app"] for u in uses if u["device"] == device and u["until"] is None})
            lab.configure(text=t("cam_on", ", ".join(apps)) if apps else t("cam_off"),
                          text_color=C.danger if apps else C.accent)
        recent = sorted(uses, key=lambda u: -(u["until"] or time.time()))[:60]
        if recent == self._shown or not recent:
            return
        self._shown = recent
        self.term.clear()
        self.term.run("camera --history")
        for u in recent:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(u["since"]))
            line = f"  {when}  {t('cam_' + u['device']):<12} {u['app']}"
            self.term.out(f"{line}  ← {t('cam_active')}", "warn") if u["until"] is None else self.term.out(line, "dim")
        self.to_top()


class KillSwitchPage(GuardPage):
    key = "killswitch"
    category = "security"

    def build(self):
        p = self.panel()
        self.head(p, "ks_state")
        self.status = auto_wrap(label(p, "", bold=True, size=15, anchor="w"))
        self.status.pack(anchor="w", padx=tokens.SPACE_L, pady=(0, tokens.SPACE_S))
        r = self.row(p, (tokens.SPACE_XS, tokens.SPACE_XS))
        self.field(r, "VPN")
        self.menu = ctk.CTkOptionMenu(r, values=["…"], height=tokens.H_CONTROL, width=320, dynamic_resizing=False)
        self.menu.pack(side="left")
        button(r, t("refresh"), self.load, kind="ghost", height=tokens.H_CONTROL).pack(side="left", padx=(tokens.SPACE_S, 0))
        self.note_line(p, "// " + t("ks_pick"), (0, 0))
        _, (self.arm_btn, self.off_btn, self.free_btn) = self.action_row(
            (t("turn_on"), self.arm), [(t("turn_off"), self.disarm)], [(t("ks_release"), self.release)], parent=p)
        self.admin_line(p, "ks_admin")
        self.note_line(p, "// " + t("ks_note"), (0, tokens.SPACE_XS))
        self.note_line(p, "// " + t("ks_rescue"), (0, tokens.SPACE_M))
        self.term = self.terminal()
        self.empty_state(self.term, "e_killswitch")
        self.found = {}
        self.guards.listeners["killswitch"] = self
        self.refresh()
        self._loaded = False

    def on_shown(self):
        if not self._loaded:
            self._loaded = True
            self.load()

    def load(self):
        def done(found):
            found = sorted(found, key=lambda a: (not a["vpn"], not a["up"], a["name"].lower()))
            self.found = {f"{'★ ' if a['vpn'] else ''}{a['name']}  ({t('ks_up' if a['up'] else 'ks_down')})": a for a in found}
            self.menu.configure(values=list(self.found) or [t("na")])
            self.menu.set(next(iter(self.found), t("na")))
        self.bg(guard.adapters, done, failed=self.fail)

    def refresh(self):
        g = self.guards
        state = "blocked" if g.blocked else g.switch.state
        text, color = {"off": ("ks_is_off", C.muted), "armed": ("ks_is_armed", C.accent),
                       "blocked": ("ks_is_blocked", C.danger)}[state]
        name = g.switch.adapter["name"] if state == "armed" else ""
        self.status.configure(text=t(text) + (f"  ·  {name}" if name else ""), text_color=color)
        for b, on in ((self.arm_btn, state == "off" and core.is_admin()), (self.off_btn, state == "armed"),
                      (self.free_btn, state == "blocked")):
            b.configure(state="normal" if on else "disabled")

    def arm(self):
        adapter = self.found.get(self.menu.get())
        if adapter is None:
            return self.toast(t("ks_pick"), "warn")
        self.term.run(f'killswitch --watch "{adapter["name"]}"')
        if guard.firewall_on() is False:
            return self.say(self.term.err, t("ks_firewall"))
        if not adapter["vpn"] and not self.confirm(t("ks_no_vpn", adapter["name"])):
            return self.cancelled()
        try:
            self.guards.arm(adapter)
        except Exception as e:
            return self.fail(e)
        self.term.ok(t("ks_armed", adapter["name"]))

    def disarm(self):
        self.guards.disarm()
        self.term.info(t("ks_disarmed"))

    def release(self):
        if self.confirm(t("ks_release_q"), danger=True):
            self.guards.release(lambda: self.term.ok(t("ks_released")), self.fail, self.free_btn)


def confirm_close(app):
    """Before closing: the kill switch ends with the app. False: stay open."""
    g = app.guards
    if g.blocked:
        answer = ask(app, t("killswitch"), t("ks_close_blocked"),
                     (("ks_release", "primary"), ("ks_keep", "ghost"), ("cancel", "ghost")), danger=True)
        if answer == "ks_release":
            g.release(app.destroy, lambda e: app._job_failed(e))
            return False                   # closes itself once the internet is back
        return answer == "ks_keep"
    if g.switch.state == "armed":
        return ask(app, t("killswitch"), t("ks_close_armed"), danger=True) == "yes"
    return True
