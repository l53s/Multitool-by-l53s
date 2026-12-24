"""Started by test_gui.py in a process of its own, with a temporary APPDATA: opens every page
and every section of the settings once and prints what went wrong. Nothing is changed on the
PC and nothing goes online."""
import os
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
problems = []


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.update()
        time.sleep(0.005)


def until(app, what, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not what():
        pump(app, 0.02)
    return what()


def expect(ok, text):
    if not ok:
        problems.append(text)


def watch(app):
    def report(*error):
        problems.append("".join(traceback.format_exception(*error))[-1500:])
    app.report_callback_exception = report
    app._report_exception = lambda: report(*sys.exc_info())


def multitool():
    import core
    import guard
    core.check_update = lambda current: {"available": False, "current": current}
    core.repair_autostart = guard.repair_sandbox_menu = lambda *a: False
    import main
    if os.name != "nt":
        main.Multitool.ICON = None
    app = main.Multitool()
    watch(app)
    app.tool_settings["prebuild_pages"] = False
    pump(app, 0.5)
    for i, page in enumerate(app.PAGES):
        app.show(i)
        expect(until(app, lambda: app._live is app.pages.get(i)), f"{page.key} was not shown")
        pump(app, 0.1)
    app.show_whatsnew()
    pump(app, 0.4)
    app.show_settings()
    until(app, lambda: "settings" in app._views)
    view = app._views["settings"]
    for name in view.sections:
        view.open(name)
        pump(app, 0.1)
        expect(view.section == name, f"section {name} was not shown")

    # a job that runs while the pages are built again (C1): it is told to stop and forgotten
    app.show(next(i for i, p in enumerate(app.PAGES) if p.key == "dupes"))
    pump(app, 0.5)
    page, stopped = app.pages[app.current], threading.Event()

    def work(cancel):
        if cancel.wait(20):
            stopped.set()
    page.bg(work, lambda _: None, busy=page.btn, cancel=threading.Event())
    pump(app, 0.2)
    expect(len(app.jobs_running) == 1, "the job isn't shown")
    app.build(app.current)
    pump(app, 0.3)
    expect(stopped.wait(2), "the job goes on after its page is gone")
    expect(not app.jobs_running, "the status bar still shows the job")

    # and one that runs while the window closes
    page, stopped = app.pages[app.current], threading.Event()
    page.bg(work, lambda _: None, busy=page.btn, cancel=threading.Event())
    app.destroy()
    expect(stopped.is_set(), "the job goes on after the window is closed")


def example():
    """The example in l53s_ui/README.md has to work without the texts of the Multitool."""
    import re
    code = re.search(r"```python\n(.*?)```", (ROOT / "l53s_ui" / "README.md").read_text(encoding="utf-8"), re.S)[1]
    code = code.replace("MyTool().mainloop()", "")
    if os.name != "nt":
        code = code.replace('ICON = "icon.ico"', "ICON = None")
    os.chdir(ROOT)
    space = {"__name__": "example"}
    exec(compile(code, "README.md", "exec"), space)
    app = space["MyTool"]()
    watch(app)
    pump(app, 0.5)
    app.pages[0].run()
    app.show_settings()
    until(app, lambda: "settings" in app._views)
    for name in app._views["settings"].sections:
        app._views["settings"].open(name)
        pump(app, 0.1)
    expect("strings" not in sys.modules, "the example has loaded strings.py")
    app.destroy()


def terminal():
    """Output of programs with colors, \\r and escape codes, in both kinds of terminal."""
    from l53s_ui import BrandApp, Page, register
    register({"x": ("x",) * 4, "d_x": ("x",) * 4})

    class Box(Page):
        key = "x"

        def build(self):
            self.plain, self.shell = self.terminal(), self.terminal()
            self.shell.enable_input(lambda text: None)

    class Tool(BrandApp):
        PAGES = [Box]
    app = Tool()
    watch(app)
    pump(app, 0.3)
    page = app.pages[0]
    for term in (page.plain, page.shell):
        def shown(text, *more, term=term):
            term.clear()
            for part in (text, *more):
                term.write_ansi(part)
            return term.get("1.0", "end-1c")

        def tags(what, term=term):
            return {str(x) for x in term.tag_names(term.search(what, "1.0"))} - {"sel"}
        shown("\x1b[31mred\x1b[39mdefault\x1b[2mpale\x1b[22mfull\x1b[01;31mbold\x1b[0mend")
        expect([tags(w) for w in ("red", "default", "pale", "full", "bold", "end")] == [
            {"ansi_31"}, set(), {"dim"}, set(), {"ansi_31"}, set()], "colors run out")
        for parts, wanted in (
                (("a\nb\x1b[0J",), "a\nb"), (("a\nb\x1b[J",), "a\nb"), (("a\nb\x1b[2Jc",), "c"), (("a\nb\x1b[3J",), ""),
                (("10%\r20%\r", "30%"), "30%"), (("100%\r5%\n", "x"), "5%0%\nx"), (("abc\r\x1b[Kx",), "x"),
                (("abc\rX", "Y", "Z", "!"), "XYZ!"), (("a\rb\nc\rd\n",), "b\nd\n"), (("abc\r\x1b[J",), "")):
            got = shown(*parts)
            expect(got == wanted, f"{parts!r} shows {got!r}")
    term = page.shell
    term.clear()
    term.insert("end", "typed")            # what the user is just typing stays behind the output
    term.write_ansi("\U0001f600 emoji\r")
    term.write_ansi("X\nC:\\>")
    expect(term.get("input", "end-1c") == "typed", f"the input starts at {term.get('input', 'end-1c')!r}")
    expect(term.line_before() == "C:\\>", f"the prompt is {term.line_before()!r}")
    app.destroy()


if __name__ == "__main__":
    try:
        {"multitool": multitool, "example": example, "terminal": terminal}[sys.argv[1]]()
    except Exception:
        problems.append(traceback.format_exc())
    print("\n".join(problems) or "ALL FINE")
    sys.stdout.flush()
    os._exit(bool(problems))               # threads of the pages may still be busy
