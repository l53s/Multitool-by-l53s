import webbrowser
from pathlib import Path

import core
import strings  # noqa: F401  (registers the texts)
from l53s_ui import BrandApp
from pages import PAGES


class Multitool(BrandApp):
    NAME = "MULTITOOL"
    VERSION = "1.4"
    ICON = str(Path(__file__).parent / "icon.ico")
    WEBSITE = "https://github.com/l53s/Multitool-by-l53s"
    PAGES = PAGES

    def status_items(self):
        try:
            used, total = core.ram()
            return [f"RAM {used / total * 100:.0f}%", f"CPU {core.os.cpu_count()} threads"]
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
        """Returns one of: 'updating' (app is quitting to swap the exe),
        'mismatch' (download failed its checksum), or 'manual' (no verified exe
        to auto-install → the release page is opened for a manual download)."""
        info = getattr(self, "_update_info", None) or core.check_update(self.VERSION)
        page = info.get("url") or self.WEBSITE.rstrip("/") + "/releases/latest"
        if info.get("available") and info.get("exe_url"):
            try:
                core.do_update(info["exe_url"], info.get("sha256"))
                self.quit()
                return "updating"
            except RuntimeError as e:
                # no checksum / mismatch / not frozen → never run an unverified exe
                webbrowser.open(page)
                return "mismatch" if str(e) == "checksum-mismatch" else "manual"
        # no ready-made .exe in the release → send the user to the download page
        webbrowser.open(page)
        return "manual"

    def uninstall_app(self):
        core.uninstall()
        self.quit()


if __name__ == "__main__":
    Multitool().mainloop()
