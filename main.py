import ctypes
import sys
import webbrowser
from pathlib import Path

import guard

if __name__ == "__main__" and "--sandbox" in sys.argv[1:2]:
    # the entry in the right-click menu: no window needed, so don't load any of it
    def _launch_error(error):
        import importlib
        from l53s_ui import i18n, t
        importlib.import_module("strings")               # registers the texts
        i18n.load()
        text = t(str(error)) if isinstance(error, guard.GuardError) else str(error)
        ctypes.windll.user32.MessageBoxW(None, text, "l53s // MULTITOOL", 0x30)
    guard.cli(sys.argv, _launch_error)
    sys.exit()

import core  # noqa: E402
import strings  # noqa: E402,F401  (registers the texts)
from guard_pages import Guards, confirm_close  # noqa: E402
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
    MIGRATE_SETTINGS = True      # older versions: favorites/shortcuts in the shared settings.json

    def build(self, current):
        first = self.guards is None
        if first:
            self.guards = Guards(self)
        super().build(current)
        if first:
            self.guards.start()

    def close(self):
        if confirm_close(self):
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

    def do_update_flow(self):
        """Runs the update and returns a result code; it does NOT quit the app itself
        (the caller quits on the UI thread when the code is 'updating', since this may
        run in a worker thread):
          'updating' — the verified new exe was staged; quit so the swap can run
          'mismatch' — the download failed its checksum; the release page was opened
          'manual'   — nothing to auto-install; the release page was opened instead"""
        info = getattr(self, "_update_info", None) or core.check_update(self.VERSION)
        page = info.get("url") or self.WEBSITE.rstrip("/") + "/releases/latest"
        if info.get("available") and info.get("exe_url"):
            try:
                core.do_update(info["exe_url"], info.get("sha256"))
                return "updating"
            except RuntimeError as e:
                # no checksum / mismatch / no permission / download failed →
                # never run an unverified exe; fall back to a manual download
                webbrowser.open(page)
                return "mismatch" if str(e) == "checksum-mismatch" else "manual"
        # no ready-made .exe in the release → send the user to the download page
        webbrowser.open(page)
        return "manual"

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
                lambda _: self.quit(), failed=stopped)


if __name__ == "__main__":
    Multitool().mainloop()
