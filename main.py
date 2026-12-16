from pathlib import Path

import core
import strings  # noqa: F401  (registers the texts)
from l53s_ui import BrandApp
from pages import PAGES


class Multitool(BrandApp):
    NAME = "MULTITOOL"
    VERSION = "1.1"
    ICON = str(Path(__file__).parent / "icon.ico")
    WEBSITE = "https://github.com/l53s/Multitool-by-l53s"
    PAGES = PAGES

    def status_items(self):
        try:
            used, total = core.ram()
            return [f"RAM {used / total * 100:.0f}%", f"CPU {core.os.cpu_count()} threads"]
        except Exception:
            return []


if __name__ == "__main__":
    Multitool().mainloop()
