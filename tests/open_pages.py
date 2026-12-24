"""Started by test_gui.py in a process of its own, with a temporary APPDATA: opens every page
and every section of the settings once and prints what went wrong. Nothing is changed on the
PC and nothing goes online."""
import os
import sys
import threading
import time
import tkinter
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


def flows():
    """What happens around the end of the app: update, closing, applying settings, slow paths."""
    import core
    import guard
    from l53s_ui import shell, storage, t
    (storage.DATA_DIR / "multitool_notes.json").write_text("[")
    core.check_update = lambda current: {"available": True, "current": current, "latest": "v9", "exe_url": "u", "sha256": "x", "url": "page"}
    core.repair_autostart = guard.repair_sandbox_menu = lambda *a: False
    import main
    if os.name != "nt":
        main.Multitool.ICON = None
    asked, answers, opened, installed = [], [], [], []
    main.webbrowser.open = opened.append
    core.install_update = installed.append
    shell.ask = lambda app, title, text, *a, **k: (asked.append(text), answers.pop(0) if answers else "no")[1]
    app = main.Multitool()
    watch(app)
    app.tool_settings["prebuild_pages"] = False
    app._startup_update()
    expect(until(app, lambda: app._alive("_banner_btn")), "no update banner")

    def said():
        return app._banner_label.cget("text")

    # the reason why there is no update
    for code, key in (("no-permission", "upd_no_right"), ("download-failed", "upd_no_load"), ("no-checksum", "upd_no_sum"),
                      ("checksum-mismatch", "upd_mismatch")):
        def fail(*a, code=code):
            raise RuntimeError(code)
        core.do_update = fail
        app._banner_update()
        expect(until(app, lambda: not app._update_running) and t(key) in said(), f"{code}: {said()}")
    expect(opened == ["page"] * 4, "the release page")

    # progress, and CANCEL on the button that was pressed
    def slow(url, sha, progress, cancel):
        progress(0.42)
        cancel.wait(10)
        raise core.Cancelled
    core.do_update = slow
    app._banner_update()
    expect(until(app, lambda: "42 %" in said()), f"no progress: {said()}")
    expect(t("cancel").upper() in app._banner_btn.cget("text"), "no CANCEL")
    app._banner_btn.invoke()
    expect(until(app, lambda: not app._update_running) and t("cancelled") in said(), f"not cancelled: {said()}")

    # an armed kill switch: asked before the download, and "no" means no
    asked.clear()
    app.guards.switch.state = "armed"
    core.do_update = lambda *a: Path("new.exe")
    app._banner_update()
    pump(app, 0.2)
    expect(asked == [t("ks_close_armed")] and not app._update_running, f"not asked: {asked}")

    # a job runs: closing asks, "no" keeps the app and the job
    app.guards.switch.state = "off"
    app.show(next(i for i, p in enumerate(app.PAGES) if p.key == "dupes"))
    until(app, lambda: app._live is app.pages.get(app.current))
    page, cancel, asked[:] = app.pages[app.current], threading.Event(), []
    page.bg(lambda c: c.wait(30), lambda _: None, busy=page.btn, cancel=cancel, text="JOB")
    app.close()
    expect(len(asked) == 1 and "JOB" in asked[0] and app.winfo_exists() and not cancel.is_set(), f"closing: {asked}")
    app.show_settings()
    until(app, lambda: "settings" in app._views)
    app._views["settings"]._stage("scale", 100 if app._views["settings"].pending["scale"] != 100 else 110)
    app._views["settings"].apply()
    expect(len(asked) == 2 and not cancel.is_set() and app._views["settings"].dirty(), "applying settings didn't ask")

    # a path on a drive that is asleep doesn't freeze the window
    page, seen, start = app.pages[app.PAGES.index(type(page))], [], time.monotonic()
    page.quick(lambda: time.sleep(1) or 7, seen.append)
    expect(time.monotonic() - start < 0.5 and not seen, "the window was frozen")
    expect(until(app, lambda: seen == [7]), "the answer got lost")

    # damaged notes are mentioned, and still there
    app.show(next(i for i, p in enumerate(app.PAGES) if p.key == "notes"))
    until(app, lambda: app._live is app.pages.get(app.current))
    expect(any(".broken-" in f.name for f in storage.DATA_DIR.iterdir()), "the damaged notes are gone")
    expect(not storage.problems, "nobody was told about the damaged notes")
    expect(app._toasts, "no message")

    # the update goes through: the job is stopped, the new exe is installed, the app is gone
    answers[:] = ["yes", "yes"]
    app._banner_update()
    try:
        gone = until(app, lambda: installed and not app.winfo_exists())
    except tkinter.TclError:
        gone = True                        # as it should be: the window doesn't answer any more
    expect(gone, "the app is still open")
    expect(installed == [Path("new.exe")] and cancel.is_set(), f"not installed: {installed}")


def tabs():
    """The tabs of the terminal, with a stand-in for the shell."""
    import core
    import l53s_ui.widgets
    from l53s_ui import t, tokens
    core.check_update = lambda current: {"available": False, "current": current}
    core.repair_autostart = lambda: False
    import main
    if os.name != "nt":
        main.Multitool.ICON = None
    shells = []

    class Shell:
        def __init__(self, shell, on_output, on_exit):
            self.shell, self.out, self.end, self.alive, self.busy, self.sent = shell, on_output, on_exit, True, [], []
            shells.append(self)
            on_output("C:\\>")

        def send(self, text, **more):
            self.sent.append(text)

        def running(self):
            return self.busy

        def held_back(self):
            return 0

        def close(self):
            self.alive = False
            self.end()
    core.ShellSession = Shell
    app = main.Multitool()
    watch(app)
    app.tool_settings["prebuild_pages"] = False
    app.geometry("980x640")
    app.show(next(i for i, p in enumerate(app.PAGES) if p.key == "terminal"))
    expect(until(app, lambda: shells), "no shell")
    page = app.pages[app.current]
    bar = page._bar
    asked, answers = [], []
    page.confirm = lambda text, **k: (asked.append(text), answers.pop(0))[1]

    def names():
        return [bar._tabs[key][1].cget("text") for key in bar._order]

    def close(tab):
        bar._tabs[tab][2].invoke()
        pump(app, 0.2)
    pump(app, 0.3)
    expect(names() == ["CMD 1"] and not bar._tabs[page.tab][2].winfo_ismapped(), f"at the start: {names()}")
    page._close_tab(page.tab)
    pump(app, 0.2)
    expect(len(page._tabs) == 1, "the last tab was closed")

    first, one = page.tab, shells[0]
    bar._plus.invoke()
    pump(app, 0.3)
    second, two = page.tab, shells[-1]
    expect(names() == ["CMD 1", "CMD 2"] and len(shells) == 2 and second is not first, f"+ : {names()}")
    expect(second.term.winfo_ismapped() and not first.term.winfo_ismapped(), "the wrong terminal is shown")

    # each tab has its own shell and its own output
    page.cmd.insert(0, "dir")
    page._send()
    one.out("from one\n")
    pump(app, 1)
    expect((one.sent, two.sent) == ([], ["dir"]), "the command went to the wrong shell")
    expect("from one" in first.term.get("1.0", "end") and "from one" not in second.term.get("1.0", "end"), "mixed output")
    expect(names() == ["CMD 1 ●", "CMD 2"], f"no sign of new output: {names()}")
    bar._tabs[first][1].invoke()
    pump(app, 0.1)
    expect(page.tab is first and names() == ["CMD 1", "CMD 2"], f"selecting: {names()}")

    # another shell only for this tab
    page.shell_sel.set(t("trm_ps"))
    page._restart()
    pump(app, 0.1)
    expect(names() == ["PowerShell 1", "CMD 2"] and not one.alive and two.alive, f"other shell: {names()}")
    page.cmd.focus_force()
    for key, wanted in (("<Control-Next>", second), ("<Control-Next>", first), ("<Control-Prior>", second)):
        page.cmd._entry.event_generate(key)
        pump(app, 0.1)
        expect(page.tab is wanted, f"{key} went to the wrong tab")
    expect(page.shell_sel.get() == t("trm_cmd"), "the switch shows the other tab's shell")

    # closing: asks only if something runs, and takes the shell along
    two.busy, answers[:] = [(7, "ping.exe")], [False, True]
    close(second)
    expect(len(asked) == 1 and "ping.exe" in asked[0] and len(page._tabs) == 2 and two.alive, f"closing: {asked}")
    close(second)
    expect(page._tabs == [first] and page.tab is first and not two.alive and not second.term.winfo_exists(), "not closed")
    two.out("late\n")
    pump(app, 0.6)

    # the hint of a shortcut goes away by itself, also if <Leave> never comes
    def hints():
        return [w for w in app.winfo_children() if w.winfo_class() == "Toplevel" and w.winfo_viewable()
                and any(c.winfo_class() == "Label" and c.cget("text") == t("sk_hint") for c in w.winfo_children())]

    def point(w):
        app.event_generate("<Motion>", warp=True, x=w.winfo_rootx() - app.winfo_rootx() + 12,
                           y=w.winfo_rooty() - app.winfo_rooty() + 8)
        app.update()
    page._shortcuts = [{"name": "one", "commands": ["dir"]}]
    for gone in (page._render_shortcuts,                        # built anew below the pointer
                 lambda: shortcut().event_generate("<Button-3>"),
                 lambda: (shortcut().unbind("<Leave>"), point(page.cmd))):
        page._render_shortcuts()
        point(page.cmd)
        pump(app, 0.2)
        shortcut = lambda: page._sc_bar.winfo_children()[1]._canvas
        point(shortcut())
        if not until(app, hints, 3):
            break                                               # no pointer to move here
        opened = hints()
        with_menu, l53s_ui.widgets.show_menu = l53s_ui.widgets.show_menu, lambda *a: None
        gone()
        l53s_ui.widgets.show_menu = with_menu
        pump(app, 0.4)
        expect(not any(w.winfo_exists() for w in opened), "the hint of a shortcut stays")
    point(page.cmd)

    # up to the limit, in as many lines as it takes
    for _ in range(12):
        page.cmd._entry.event_generate("<Control-t>")
        pump(app, 0.05)
    pump(app, 0.3)
    expect(len(page._tabs) == page.MAX_TABS and not bar._plus.winfo_ismapped(), f"{len(page._tabs)} tabs")
    expect(sorted(tab.number for tab in page._tabs) == list(range(1, page.MAX_TABS + 1)), "numbers")
    expect(all(b.winfo_x() + b.winfo_width() <= bar.winfo_width() + 1 and b.winfo_y() + b.winfo_height() <= bar.winfo_height() + 1
               for b, _, _ in bar._tabs.values()), "a tab is cut off")
    expect(page.term.winfo_height() > 3 * tokens.H_SMALL, f"the terminal is only {page.term.winfo_height()} high")
    page.cmd._entry.event_generate("<Control-w>")
    pump(app, 0.3)
    expect(len(page._tabs) == page.MAX_TABS - 1 and bar._plus.winfo_ismapped(), "Ctrl+W")
    app.destroy()
    expect(not any(s.alive for s in shells), "a shell goes on after the window is closed")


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
        {"multitool": multitool, "example": example, "terminal": terminal, "flows": flows, "tabs": tabs}[sys.argv[1]]()
    except Exception:
        problems.append(traceback.format_exc())
    print("\n".join(problems) or "ALL FINE")
    sys.stdout.flush()
    os._exit(bool(problems))               # threads of the pages may still be busy
