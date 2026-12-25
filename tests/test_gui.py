"""Opens every page once (needs customtkinter and a screen, on Linux: xvfb-run)."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def window_possible():
    try:
        import tkinter
        importlib.import_module("customtkinter")
        tkinter.Tk().destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(window_possible(), "no customtkinter or no screen")
class OpenEverything(unittest.TestCase):
    def run_it(self, what, **settings):
        with tempfile.TemporaryDirectory() as data:
            (Path(data) / "l53s").mkdir()
            (Path(data) / "l53s" / "settings.json").write_text(json.dumps({"boot": False, **settings}))
            env = {**os.environ, "APPDATA": data, "PYTHONUTF8": "1"}
            r = subprocess.run([sys.executable, str(HERE / "open_pages.py"), what], env=env, capture_output=True, text=True,
                               encoding="utf-8", timeout=240)
        self.assertEqual((r.returncode, r.stdout.strip()[-3000:]), (0, "ALL FINE"), r.stderr[-3000:])

    def test_every_page_and_section(self):
        self.run_it("multitool")

    def test_light_and_large(self):
        self.run_it("multitool", mode="light", scale=120)

    def test_update_closing_and_slow_paths(self):
        self.run_it("flows")

    def test_terminal_output(self):
        self.run_it("terminal")

    def test_terminal_tabs(self):
        self.run_it("tabs")
        self.run_it("tabs", mode="light", scale=120)

    def test_background(self):
        self.run_it("background")

    def test_task_manager(self):
        self.run_it("tasks")
        self.run_it("tasks", mode="light", scale=120)

    def test_readme_example_without_the_multitool(self):
        self.run_it("example")


if __name__ == "__main__":
    unittest.main()
