import sys
import webbrowser
from pathlib import Path

import guard
from l53s_ui import winapi

if __name__ == "__main__" and "--sandbox" in sys.argv[1:2]:
    # the entry in the right-click menu: no window needed, so don't load any of it
    def _launch_error(error):
        import importlib
        from l53s_ui import i18n, t
        importlib.import_module("strings")               # registers the texts
        i18n.load()
        text = t(str(error)) if isinstance(error, guard.GuardError) else str(error)
        winapi.dll("user32").MessageBoxW(None, text, "l53s // MULTITOOL", 0x30)
    guard.cli(sys.argv, _launch_error)
    sys.exit()

import core  # noqa: E402
import strings  # noqa: E402,F401  (registers the texts)
from guard_pages import Guards, close_blocked  # noqa: E402
from l53s_ui import BrandApp, t  # noqa: E402
from l53s_ui.widgets import ask, copy_text  # noqa: E402
from pages import PAGES  # noqa: E402


class Multitool(BrandApp):
    NAME = core.TOOL_NAME
    VERSION = "1.5"
    ICON = str(Path(__file__).parent / "icon.ico")
    WEBSITE = "https://github.com/l53s/windows-multitool"
    CONTACT = "l53s"
    PAGES = PAGES
    guards = None
    _ui_idle_ms = 250            # the kill switch keeps the queue open for hours
    CHILDREN = ("ffmpeg.exe", "ffprobe.exe", "deno.exe")
    CHANGELOG = [("v1.5", "cl_v15"), ("v1.4", "cl_v14"), ("v1.3", "cl_v13"),
                 ("v1.2", "cl_v12"), ("v1.1", "cl_v11"), ("v1.0", "cl_v10")]
    MIGRATE_SETTINGS = True      # older versions: favorites/shortcuts in the shared settings.json

    def build(self, current):
        first = self.guards is None
        if first:
            self.guards = Guards(self)
        super().build(current)
        if first:
            self.guards.start()
            self.bg(self._repair_entries, lambda _: None, failed=lambda e: None)

    @staticmethod
    def _repair_entries():
        """The exe may have been moved since autostart and the right-click entry were set."""
        core.repair_autostart()
        guard.repair_sandbox_menu(core.launch_command(), t("sbx_menu_text"))

    RELOAD_ENDS = ("jobs", "terminal")

    def leaving_ends(self):
        found = super().leaving_ends()
        terminal = next((p for p in self.pages.values() if p.key == "terminal"), None)
        if terminal is not None and (names := terminal.busy_names()):
            found["terminal"] = t("trm_leave_q", names)
        if self.guards.switch.state == "armed":
            found["killswitch"] = t("ks_close_armed")
        return found

    def close(self):
        if self.may_leave() and close_blocked(self):
            self.destroy()

    def destroy(self):
        self.guards.stop()
        super().destroy()

    def status_items(self):
        items = []
        if self.guards.blocked:
            items.append(t("ks_bar_blocked"))
        elif self.guards.switch.state == "armed":
            items.append(t("ks_bar_armed"))
        load = core.cpu_load("status bar")
        if load is not None:
            items.append(f"CPU {load:.0f}%")
        try:
            used, total = core.ram()
            items.append(f"RAM {used / total * 100:.0f}%")
        except Exception:
            pass
        return items

    # ── settings hooks used by the shell (Windows features) ──
    def autostart_state(self):
        try:
            return core.autostart_enabled()
        except Exception:
            return None

    def set_autostart(self, on):
        core.set_autostart(on)

    def check_update(self):
        return core.check_update(self.VERSION)

    def do_update_flow(self, progress=None, cancel=None):
        """In a worker thread: download and check the new version. Returns 'updating' if
        it is ready for finish_update(). Otherwise the release page was opened, and the result
        says why: the code of core.do_update(), or 'manual' if there is no exe to install."""
        info = self._update_info or core.check_update(self.VERSION)
        reason = "manual"
        if info.get("available") and info.get("exe_url"):
            try:
                self._new_exe = core.do_update(info["exe_url"], info.get("sha256"), progress, cancel)
                return "updating"
            except RuntimeError as e:      # never run an unverified exe
                reason = str(e)
        webbrowser.open(info.get("url") or self.WEBSITE.rstrip("/") + "/releases/latest")
        return reason

    def finish_update(self, install):
        """The user has agreed, or not: the caller closes the app right after this."""
        core.install_update(self._new_exe) if install else core.silent_unlink(self._new_exe)

    def uninstall_info(self):
        return core.uninstall_info()

    def uninstall_app(self):
        """In the background: giving the internet back can take ten seconds."""
        def remove():
            guard.cleanup()
            core.uninstall()

        def stopped(error):
            if self.tool_settings.locked:              # the internet is free, something else went wrong
                self.tool_settings.locked = False
                return self._job_failed(error)
            self.guards.changed("killswitch")
            reason = t(str(error)) if isinstance(error, guard.GuardError) else str(error)
            command = f'netsh advfirewall firewall delete rule name="{guard.RULE}"'
            if ask(self, t("uninstall"), t("un_stopped", reason, command),
                   (("un_copy", "primary"), ("close", "ghost"))) == "un_copy":
                copy_text(self, command)
        self.guards.disarm()
        self.toast(t("working"), "info", 10000)
        self.bg(lambda: guard.uninstall(self.guards.switch, self.tool_settings, remove, not core.is_admin()),
                lambda _: self.destroy(), failed=stopped)


if __name__ == "__main__":
    # after a restart the older window needs a moment to close
    only = winapi.OneInstance("l53s." + core.TOOL_NAME.lower(), wait=15 if core.RESTARTED in sys.argv[1:] else 0)
    if only.first:
        Multitool().mainloop()
    else:
        winapi.show_window(f"l53s // {core.TOOL_NAME}")
