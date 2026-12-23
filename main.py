import os
import webbrowser
from pathlib import Path

import core
import strings  # noqa: F401  (registers the texts)
from l53s_ui import BrandApp, t
from pages import PAGES


class Multitool(BrandApp):
    NAME = "MULTITOOL"
    VERSION = "1.4"
    ICON = str(Path(__file__).parent / "icon.ico")
    WEBSITE = "https://github.com/l53s/Multitool-by-l53s"
    PAGES = PAGES
    MIGRATE_SETTINGS = True      # before 1.4 favorites and shortcuts were in the shared settings.json

    def status_items(self):
        try:
            used, total = core.ram()
            return [f"RAM {used / total * 100:.0f}%", t("cpu_threads", os.cpu_count())]
        except Exception:
            return []

    # ── settings hooks used by the shell (Windows features) ──
    def autostart_state(self):
        try:
            return core.autostart_enabled()
        except Exception:
            return None

    def set_autostart(self, on):
        try:
            core.set_autostart(on)
        except Exception:
            pass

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
        core.uninstall()
        self.quit()


if __name__ == "__main__":
    Multitool().mainloop()
