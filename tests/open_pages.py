"""Started by test_gui.py in a process of its own, with a temporary APPDATA: opens every page
and every section of the settings once and prints what went wrong. Nothing is changed on the
PC and nothing goes online."""
import os
import queue
import random
import sys
import threading
import time
import tkinter
import traceback
import types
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


def background():
    """What goes on in the background: looking for connections, the driver check, memory, getting Deno."""
    import core
    import gc
    import guard
    import media
    from l53s_ui import t
    core.check_update = lambda current: {"available": False, "current": current}
    core.repair_autostart = lambda: False
    import main
    if os.name != "nt":
        main.Multitool.ICON = None
    app = main.Multitool()
    watch(app)
    app.tool_settings["prebuild_pages"] = False

    def open_page(key):
        app.show(next(i for i, p in enumerate(app.PAGES) if p.key == key))
        until(app, lambda: app._live is app.pages.get(app.current))
        return app.pages[app.current]

    # connections: switched while it is still looking, the new view comes
    conn = {"proto": "tcp", "state": "ESTABLISHED", "local": "0.0.0.0", "lport": 1, "remote": "8.8.8.8", "rport": 443, "pid": 1, "program": "talks.exe"}
    listen = {**conn, "state": "LISTEN", "remote": "", "rport": 0, "lport": 4711, "program": "listens.exe"}
    go, looks = threading.Event(), []

    def connections():
        looks.append(1)
        go.wait(10)
        return [conn, listen]
    guard.connections = connections
    page = open_page("connections")
    page.btn.invoke()
    pump(app, 0.2)
    page.mode.set(t("cn_ports"))
    page.load()
    go.set()
    expect(until(app, lambda: "4711" in page.term.get("1.0", "end")), "the view that was chosen last doesn't come")
    pump(app, 0.3)
    text = page.term.get("1.0", "end")
    expect("4711" in text and "8.8.8.8" not in text and len(looks) >= 2, f"after switching: {text}")

    # the driver check has a name in the status bar
    release = threading.Event()
    guard.download_driver_list = lambda cancel: release.wait(10) and cancel.is_set() and core.check_cancel(cancel)
    page = open_page("drivers")
    page.btn.invoke()
    expect(until(app, lambda: t("job_drivers") in app.status_job.cget("text"), 4), f"status bar: {app.status_job.cget('text')!r}")
    page.btn.invoke()                      # CANCEL
    release.set()
    expect(until(app, lambda: not app.jobs_running), "the driver check goes on")

    # memory is tidied up in a minimized window too
    collected, real = [], gc.collect
    gc.collect = lambda *a: collected.append(a) or real(*a)
    app.state = lambda *a: "iconic"
    until(app, lambda: not app.anim.busy())
    app.after_cancel(app._tick_job)
    app._ticks = 59
    app._tick()
    expect(collected == [()], f"minimized: {collected}")
    del app.state
    gc.collect = real

    # Deno: only offered if nothing is there, never without a question, and CANCEL works
    runtimes, asked, answers, calls = {}, [], [False, True, True], []
    media.find_js_runtimes, media.ytdlp_version, media.find_ffmpeg = lambda: runtimes, lambda: "1", lambda: "ffmpeg"

    def get_deno(progress, cancel):
        calls.append(1)
        progress(0.5)
        if len(calls) == 1:
            cancel.wait(10)
            raise core.Cancelled
        runtimes["deno"] = "x"
    media.get_deno = get_deno
    page = open_page("download")
    page.confirm = lambda text, **k: (asked.append(text), answers.pop(0))[1]
    expect(until(app, lambda: page.deno_btn.winfo_ismapped()), "no button for Deno")
    page.deno_btn.invoke()
    expect(not calls and media.DENO.url in asked[0] and "42.2 MB" in asked[0], f"asked: {asked}")
    page.deno_btn.invoke()
    expect(until(app, lambda: calls == [1] and t("job_deno") in app.status_job.cget("text"), 4), "the download isn't shown")
    page.deno_btn.invoke()
    expect(until(app, lambda: not app.jobs_running) and page.deno_btn.winfo_ismapped(), "not cancelled")
    page.deno_btn.invoke()
    expect(until(app, lambda: not page.deno_btn.winfo_ismapped()) and "deno" in page.note.cget("text"), "Deno is there, but the page doesn't know")
    app.destroy()


def tasks():
    """The task manager with programs that are made up."""
    import core
    import guard
    import guard_pages
    from l53s_ui import t
    core.check_update = lambda current: {"available": False, "current": current}
    core.repair_autostart = lambda: False
    core.ram, core.cpu_load, core.is_admin = lambda: (6 << 30, 16 << 30), lambda who="": 20.0, lambda: False
    import main
    if os.name != "nt":
        main.Multitool.ICON = None
    paths = {n: rf"C:\Programs\a rather long folder\{n}\program{n:03}.exe" for n in range(1, 401)}
    ram = {n: n << 20 for n in paths}

    class Reader:
        def read(self):
            now = time.monotonic()
            talks = [{"proto": "tcp", "state": "ESTABLISHED", "remote": f"8.8.{n % 200}.8", "rport": 443, "pid": 400} for n in range(20)]
            uses = [{"device": d, "key": paths[400].replace("\\", "#"), "until": None} for d in guard.DEVICES]
            return guard.Sample(now, [guard.Process(n, 0, f"program{n:03}.exe", 5, int(now * 1e6), ram[n]) for n in paths], {400: [("3d", 80.0)]},
                                {n: [n] for n in paths if n % 2 == 0}, talks, uses)
    made, ended = guard.Programs, []
    guard.TaskReader = Reader
    guard.Programs = lambda cores, own: made(cores, (398,), path_of=paths.get, store_of=lambda pid: "", critical=lambda pid: pid == 396,
                                             info_of=lambda path: (f"A program with a really long name {Path(path).stem[-13:]}", "Somebody"))
    guard.end_program = lambda row: (ended.append(row.file), (1, 0))[1]
    guard_pages.close_windows = lambda windows: ended.append(windows) or 1
    app = main.Multitool()
    watch(app)
    app.tool_settings["prebuild_pages"] = False
    app.geometry("980x640")
    app.show(next(i for i, p in enumerate(app.PAGES) if p.key == "tasks"))
    page = lambda: app.pages[app.current]                       # noqa: E731
    pump(app, 0.2)
    expect(app.winfo_width() >= 980, f"the window opens too small: {app.winfo_geometry()}")
    expect(until(app, lambda: len(page().list.items) > 1), "no programs")
    page, view = page(), page().list
    page._settled = lambda: page.open is not None               # wherever the pointer is
    expect(len(view.items) == 201 and view.items[1].file == "program400.exe", f"{len(view.items)} rows")

    # an open row keeps its place, its size and the selection while the numbers change
    top = view.items[1]
    view.move(1)
    page._toggle(top)
    ram[2] = 9 << 30
    page.look()
    pump(app, 0.5)
    expect(view.items[1] is top and view.cursor == 1 and page.open is top, "the list moved below an open row")
    page._toggle(top)
    page.look()
    expect(until(app, lambda: view.items[1].file == "program002.exe", 3), "not sorted again")
    expect(view.items[view.cursor] is top, "the selection went to another program")

    # nothing overlaps or sticks out, in any view and also in a narrow list
    for name in guard.TASK_FILTERS:
        page._keep("tasks_view", name)
        for sort in guard.TASK_SORTS:
            page._keep("tasks_sort", sort)
        for row in view.items[1:3]:
            page._toggle(row)
            pump(app, 0.1)
            low, high = view.map.span(view.items.index(row))
            texts = [view.canvas.bbox(i) for i in view.canvas.find_all() if view.canvas.type(i) == "text"]
            texts = [b for b in texts if low <= b[1] < high]
            expect(all(b[3] <= high and b[0] >= 0 and b[2] <= view.width for b in texts), f"{name}: a text sticks out")
            expect(not any(a[0] < b[2] - 1 and b[0] < a[2] - 1 and a[1] < b[3] - 1 and b[1] < a[3] - 1
                           for i, a in enumerate(texts) for b in texts[i + 1:]), f"{name}: texts overlap")
            page._toggle(row)

    # opened at the lower edge, its buttons come into view
    page._keep("tasks_view", "all")
    pump(app, 0.3)
    last = max(i for i in view._drawn if view.map.span(i)[1] <= view.position() + view.view_height())
    page._toggle(view.items[last])
    pump(app, 0.6)
    low, high = view.map.span(last)        # with large letters it may be higher than the list itself
    expect(high <= view.position() + view.view_height() + 1 or high - low > view.view_height(), "the buttons of an open row are out of sight")
    page._toggle(view.items[last])

    # ending: never without a question, never what is locked, and closing never becomes ending
    page._keep("tasks_view", "all")
    by, answers, asked = {r.file: r for r in view.items[1:]}, [False, True], []
    page.confirm = lambda text, **k: (asked.append(text), answers.pop(0))[1]
    page.PATIENCE = 300
    for file, count in (("program398.exe", 0), ("program396.exe", 0), ("program394.exe", 2), ("program393.exe", 1)):
        kinds = [func for text, func, kind in page._actions(by[file]) if kind in ("danger", "primary")]
        expect(len(kinds) == count, f"{file}: {len(kinds)} ways to end it")
    page.kill(by["program394.exe"])
    pump(app, 0.2)
    expect(asked and not ended, f"without an answer: {ended}")
    page.kill(by["program394.exe"])
    pump(app, 0.3)
    expect(ended == ["program394.exe"], f"ended {ended}")
    page.end(by["program392.exe"])
    pump(app, 0.7)
    expect(ended[1:] == [[392]] and by["program392.exe"].note == "tasks_still", f"closing: {ended}")
    expect(t("tasks_still") in " ".join(view.canvas.itemcget(i, "text") for i in view.canvas.find_all() if view.canvas.type(i) == "text")
           or by["program392.exe"] not in [view.items[i] for i in view._drawn], "it doesn't say that it is still open")
    app.show(0)
    pump(app, 0.5)
    expect(page._look_job is None, "goes on measuring while another page is shown")
    app.destroy()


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

    class Console:
        """Instead of winapi.PseudoConsole: `out` is what the shell prints."""
        def __init__(self, command, cols, rows, env=None, cwd=None):
            self.size, self.out, self.sent, self.busy, self.pid = (cols, rows), queue.Queue(), "", [], 1000 + len(shells)
            self.shell, self.alive = "powershell" if "powershell" in command else "cmd", True
            shells.append(self)
            self.out.put(b"C:\\>")

        def read(self):
            return self.out.get()

        def write(self, data):
            self.sent += data.decode()

        def resize(self, cols, rows):
            self.size = cols, rows

        def close(self):
            self.alive = False
            self.out.put(b"")
    core.PseudoConsole = Console
    core.descendants = lambda pid: next(c.busy for c in shells if c.pid == pid)
    core.end_process = lambda pid: ended.append(pid) or True
    ended = []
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
    one.out.put(b"from one\r\n")
    pump(app, 1)
    expect((one.sent, two.sent) == ("", "dir\r"), "the command went to the wrong shell")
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

    # the chosen shell stands out like the current page in the sidebar
    from l53s_ui.brand import C
    for value, b in page.shell_sel._buttons_dict.items():
        on = value == page.shell_sel.get()
        ground = b.cget("fg_color")        # a pair (light, dark) if it comes from the theme
        expect((b.cget("text_color"), ground if isinstance(ground, str) else ground[0]) == ((C.accent, C.tint) if on else (C.muted, C.panel2)), f"{value}: the colors")
        expect(b.winfo_width() >= b.winfo_reqwidth() - 1, f"{value} is cut off")
        if on:
            expect(page.shell_sel._line.winfo_rootx() == b.winfo_rootx(), "the line stands at the wrong one")
    row = page.shell_sel.master
    expect(all(w.winfo_width() >= w.winfo_reqwidth() - 1 for w in row.winfo_children() if w.winfo_manager()), "something is cut off beside it: " + str([(w.winfo_width(), w.winfo_reqwidth()) for w in row.winfo_children()]))

    # nothing that runs ends without a question, and several lines are not run by accident
    first.session.proc.busy = [(9, "robocopy.exe")]
    expect("robocopy.exe" in app.leaving_ends().get("terminal", ""), f"closing the app: {app.leaving_ends()}")
    l53s_ui.shell.ask = lambda app, title, text, **k: (asked.append(text), "no")[1]
    expect(not app.may_reload() and len(asked) == 1, f"a new look: {asked}")
    page._select(first)
    answers[:], three = [False, False, True], first.session.proc
    page._ask_restart()
    pump(app, 0.3)
    expect(len(asked) == 2 and three.alive and first.session.proc is three, f"restart: {asked}")
    three.sent = ""
    for text in ("dir\r\n", "one\ntwo\n", "one\ntwo\n"):
        page._typed(first, text, True)
    pump(app, 0.3)
    expect(three.sent == "dirone\rtwo\r" and len(asked) == 4 and "two" in asked[-1], f"pasting: {three.sent!r} {asked}")
    three.busy = []
    page._select(second)
    asked.clear()

    # closing: asks only if something runs, and takes the shell along
    two.busy, answers[:] = [(7, "ping.exe")], [False, True]
    close(second)
    expect(len(asked) == 1 and "ping.exe" in asked[0] and len(page._tabs) == 2 and two.alive and not ended, f"closing: {asked}")
    close(second)
    expect(page._tabs == [first] and page.tab is first and not two.alive and not second.term.winfo_exists(), "not closed")
    expect(ended == [7], "what the user agreed to end goes on")
    two.out.put(b"late\r\n")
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
    """The window of a console: what it draws, its size, its keys, copy and paste."""
    import core
    from l53s_ui import BrandApp, Page, register, widgets
    register({"x": ("x",) * 4, "d_x": ("x",) * 4})
    typed, sizes = [], []

    class Box(Page):
        key = "x"

        def build(self):
            self.console = widgets.Console(self, lambda text, pasted: typed.append((text, pasted)), lambda *size: sizes.append(size))
            self.console.pack(fill="both", expand=True)

    class Tool(BrandApp):
        PAGES = [Box]
    app = Tool()
    watch(app)
    app.geometry("1000x700")
    pump(app, 0.8)
    console = app.pages[0].console
    inner = console._textbox
    expect(until(app, lambda: sizes and sizes[-1] == console.fitting(), 5),
           f"told {sizes}, it is {console.fitting()} in {console.winfo_width()}x{console.winfo_height()} of {app.winfo_geometry()}")

    # what it shows is always what the screen holds, however it got there
    rnd, screen = random.Random(3), core.Screen(40, 8, history=30)

    def lines(content):
        return [line.rstrip() for line in content]

    def check(what):
        console.show(screen.take())
        got = lines(inner.get("1.0", "end-1c").split("\n"))
        wanted = lines("".join(line.chars) for line in screen._lines)
        expect(got == wanted, f"{what}: shows {got} instead of {wanted}")
        chars = screen._lines[screen.top - screen.first + screen.y].chars
        x = len("".join(chars[:screen.x - (chars[screen.x:screen.x + 1] == [""])])) + max(0, screen.x - len(chars))
        if screen.cursor and not problems:
            expect(inner.index("cursor.first") == f"{screen.top - screen.first + screen.y + 1}.{x}", f"{what}: the cursor is wrong")
    for step in range(400):
        if problems:
            break
        for _ in range(rnd.choice((1, 3, 60 if step % 20 == 0 else 5))):
            screen.feed(rnd.choice((
                "some text ", "\r\n", "\r\n", "\r", "\x1b[31mred\x1b[m", "\x1b[44m on blue \x1b[m", "\x1b[2A", "\x1b[K", "\x1b[3;5H",
                "\x1b[J", "\x1b[1;1H\x1b[L", "日本", "\x1b[7mswapped\x1b[27m", f"line {step}\r\n", "\x1b[8;1H")))
        if step % 25 == 24:
            screen.resize(rnd.randint(10, 50), rnd.randint(3, 12))
        if step % 90 == 89:
            screen.forget_history()
        check(f"step {step}")
    screen.feed("\x1b[?25l")
    console.show(screen.take())
    expect(not inner.tag_ranges("cursor"), "a hidden cursor is drawn")

    # scrolled up it stays there, at the end it follows
    screen = core.Screen(40, 10)
    console.reset()
    screen.feed("".join(f"{i}\r\n" for i in range(200)))
    console.show(screen.take())
    pump(app, 0.2)
    expect(inner.yview()[1] == 1.0, "it doesn't follow the output")
    console.yview("moveto", 0.2)
    top = inner.index("@0,0")
    screen.feed("new\r\n")
    console.show(screen.take())
    pump(app, 0.1)
    expect(inner.index("@0,0") == top and console._pill is not None, "it jumped to the end while the user reads further up")

    # keys: (event, what the console gets, what is left to the app)
    console.focus_force()
    pump(app, 0.2)
    ctrl, alt = console.CTRL, console.ALT
    for (keysym, char, state), wanted in {
            ("a", "a", 0): "a", ("Return", "\r", 0): "\r", ("BackSpace", "\x08", 0): "\x7f", ("Tab", "\t", 0): "\t", ("Tab", "", 1): "\x1b[Z",
            ("Escape", "\x1b", 0): "\x1b", ("c", "\x03", ctrl): "\x03", ("d", "\x04", ctrl): "\x04", ("Up", "", 0): "\x1b[A",
            ("Left", "", ctrl): "\x1b[1;5D", ("Delete", "\x7f", 0): "\x1b[3~", ("End", "", 0): "\x1b[F", ("F5", "", 0): "\x1b[15~",
            ("F2", "", 0): "\x1bOQ", ("at", "@", ctrl | alt): "@", ("b", "b", alt): "\x1bb", ("adiaeresis", "ä", 0): "ä",
            ("F1", "", 0): None, ("Left", "", alt): None, ("F4", "", alt): None, ("Tab", "\t", ctrl): None, ("k", "\x0b", ctrl): None,
            ("Shift_L", "", 0): None, ("1", "1", ctrl): None}.items():
        event = types.SimpleNamespace(keysym=keysym, char=char, state=state)
        expect(console._code(event) == wanted, f"{keysym} {state:#x} sends {console._code(event)!r}")
    screen.feed("\x1b[?1h")
    console.show(screen.take())
    expect(console._code(types.SimpleNamespace(keysym="Up", char="", state=0)) == "\x1bOA", "arrow keys in an editor")
    typed.clear()
    inner.event_generate("<Key>", keysym="x")
    pump(app, 0.1)
    expect(typed == [("x", False)] and console._follow, f"typing gives {typed}")

    # thousands of colors: the looks that are gone are forgotten
    screen = core.Screen(80, 10)
    for n in range(40):
        screen.feed("\x1b[H" + "".join(f"\x1b[38;2;{(n * 7 + i) % 256};{i % 256};{n * 5 % 256}m#" for i in range(700)))
        console.show(screen.take())
    expect(len(console._styles) < 3 * console.MAX_STYLES, f"{len(console._styles)} tags")

    # a list that changes its order between pressing and letting go: no click on another row
    hit, rows = [], ["chrome", "explorer"]
    owner = types.SimpleNamespace(row_height=lambda view, item: 30, row_selectable=lambda item: True, row_key=lambda item, what: None,
                                  draw_row=lambda row, item: row.button(200, 3, "END", lambda: hit.append(item)))
    from l53s_ui.canvaslist import CanvasList
    with widgets.building():               # as for every page
        view = CanvasList(app, owner)
    view.place(x=0, y=0, relwidth=1, relheight=1)
    view.set_items(rows)
    pump(app, 0.5)
    for order, wanted in ((rows[::-1], []), (rows, ["chrome"])):
        view.set_items(rows)
        app.update()
        press = types.SimpleNamespace(x=170, y=15)
        view._press(press)
        view.set_items(order, keep=True)
        app.update()
        view._release(press)
        expect(hit == wanted, f"clicked {hit}")
    view.destroy()

    # Ctrl+C copies what is selected (without the spaces at the ends of lines), then it stops again
    screen = core.Screen(40, 10)
    console.reset()
    screen.feed("one   \r\ntwo")
    console.show(screen.take())
    inner.tag_add("sel", "1.0", "2.3")
    console._key(types.SimpleNamespace(keysym="c", char="\x03", state=ctrl))
    expect(app.clipboard_get() == "one\ntwo" and not inner.tag_ranges("sel") and len(typed) == 1, "copying")
    console._key(types.SimpleNamespace(keysym="c", char="\x03", state=ctrl))
    console._right_click(None)
    expect(typed[1:] == [("\x03", False), ("one\ntwo", True)], f"Ctrl+C and paste give {typed[1:]}")
    app.destroy()


if __name__ == "__main__":
    try:
        {"multitool": multitool, "example": example, "terminal": terminal, "flows": flows, "tabs": tabs, "tasks": tasks,
         "background": background}[sys.argv[1]]()
    except Exception:
        problems.append(traceback.format_exc())
    print("\n".join(problems) or "ALL FINE")
    sys.stdout.flush()
    os._exit(bool(problems))               # threads of the pages may still be busy
