"""Checks on a real Windows screen that nothing is torn, doubled or missing while scrolling and
after a page change. Not part of the exe. Start it with ui_check.bat, or:

    python tools/ui_check.py [--quick] [--out folder] [--app folder]

How: it starts the app with empty settings and made-up data, scrolls like a user and takes
pictures of the screen while the page moves (A). Afterwards it goes to the same positions
once more, has everything painted again with its own function (B) and compares. A and B have
to be identical to the pixel. --app checks another copy of the source, e.g. an older version.

Don't use the mouse and don't put other windows over the app while it runs."""
import argparse
import ctypes
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import traceback
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORT = "ui_check_report.txt"
# mode, app size in %, window, which checks
RUNS = (("dark", 100, "1180x760", "all"), ("light", 85, "1180x760", "scroll"), ("dark", 120, "980x640", "scroll"))
KEEP = 12                  # pictures of errors saved per check
now = time.perf_counter


# ───────────────────────── the screen, on its own: nothing of the app is used here
class Screen:
    def __init__(self):
        p, i, u = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
        self.u, self.g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        for lib, name, restype, *args in (
                (self.u, "GetDC", p, p), (self.u, "ReleaseDC", i, p, p), (self.g, "CreateCompatibleDC", p, p),
                (self.g, "CreateDIBSection", p, p, p, u, p, p, u), (self.g, "SelectObject", p, p, p),
                (self.g, "BitBlt", i, p, i, i, i, i, p, i, i, u), (self.g, "DeleteObject", i, p), (self.g, "DeleteDC", i, p),
                (self.g, "GetDeviceCaps", i, p, i), (self.u, "RedrawWindow", i, p, p, p, u), (self.u, "SetCursorPos", i, i, i)):
            f = getattr(lib, name)
            f.restype, f.argtypes = restype, args
        self.wine = hasattr(ctypes.WinDLL("ntdll"), "wine_get_version")
        self._size = None

    def flush(self):
        """Wait until everything drawn so far is really on the screen (one refresh)."""
        self.g.GdiFlush()
        try:
            ctypes.windll.dwmapi.DwmFlush()
        except (OSError, AttributeError):
            pass
        if self.wine:                          # hands its pictures over only when it waits
            self.u.MsgWaitForMultipleObjects(0, None, 0, 5, 0)
            time.sleep(0.005)

    def _prepare(self, w, h):
        if self._size == (w, h):
            return
        self.close()
        self.dc = self.u.GetDC(None)
        self.mem = self.g.CreateCompatibleDC(self.dc)
        head = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0) + bytes(12)
        self.bits = ctypes.c_void_p()
        self.bmp = self.g.CreateDIBSection(self.dc, head, 0, ctypes.byref(self.bits), None, 0)
        self.old = self.g.SelectObject(self.mem, self.bmp)
        self._size = w, h

    def close(self):
        if self._size:
            self.g.SelectObject(self.mem, self.old)
            self.g.DeleteObject(self.bmp)
            self.g.DeleteDC(self.mem)
            self.u.ReleaseDC(None, self.dc)
            self._size = None

    def picture(self, area):
        """What is on the screen now, 4 bytes per pixel (blue, green, red, –)."""
        x, y, w, h = area
        self.flush()
        self._prepare(w, h)
        self.g.BitBlt(self.mem, 0, 0, w, h, self.dc, x, y, 0x00CC0020)
        self.g.GdiFlush()
        return ctypes.string_at(self.bits, w * h * 4)

    def repaint(self, hwnd):
        # invalidate, erase, all children, frame, now
        self.u.RedrawWindow(hwnd, None, None, 0x1 | 0x4 | 0x80 | 0x400 | 0x100)


def plain(picture):
    """Without the fourth byte: Windows leaves anything in there."""
    out = bytearray(picture)
    out[3::4] = bytes(len(out) // 4)
    return bytes(out)


def rows(picture, width):
    """A checksum per line of pixels."""
    step = width * 4
    return [zlib.crc32(picture[i:i + step]) for i in range(0, len(picture), step)]


def save_png(path, pictures, width, height):
    """Several pictures of the same size next to each other."""
    raw, step = bytearray(), width * 4
    parts = []
    for p in pictures:
        rgb = bytearray(width * height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = p[2::4], p[1::4], p[0::4]
        parts.append(rgb)
    gap = b"\xff\x00\xff" * 6
    for y in range(height):
        raw += b"\0" + gap.join(bytes(p[y * width * 3:(y + 1) * width * 3]) for p in parts)
    total = width * len(parts) + 6 * (len(parts) - 1)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", total, height, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))
    assert step


def difference(a, b, width):
    """A picture that is white where a and b differ."""
    out, step = bytearray(len(a)), width * 4
    for y in range(0, len(a), step):
        la, lb = a[y:y + step], b[y:y + step]
        if la != lb:
            for x in range(0, step, 4):
                if la[x:x + 3] != lb[x:x + 3]:
                    out[y + x:y + x + 3] = b"\xff\xff\xff"
    return bytes(out)


# ───────────────────────── something that scrolls
class Surface:
    """A ScrollFrame, a CanvasList or a Text with one way to ask for and set its position."""

    def __init__(self, widget):
        self.w = widget
        self.text = getattr(widget, "_textbox", widget if widget.winfo_class() == "Text" else None)
        self.canvas = None if self.text is not None else getattr(widget, "_parent_canvas", None) or getattr(widget, "canvas", None)
        self.view = self.text if self.text is not None else self.canvas
        bar = getattr(widget, "_scrollbar", None) or getattr(widget, "scrollbar", None) or getattr(widget, "_y_scrollbar", None) \
            or getattr(widget.master, "scrollbar", None)
        self.bar = bar if bar is not None and bar.winfo_ismapped() else None

    def scrolls(self):
        self.view.update_idletasks()
        return self.view.yview() != (0.0, 1.0)

    def pos(self):
        if self.text is not None:
            return self.text.index("@0,0"), (self.text.bbox("@0,0") or (0, 0))[1]
        return int(round(self.canvas.canvasy(0)))

    def go(self, pos):
        if hasattr(self.w, "jump"):
            self.w.jump(pos)
        elif self.text is not None:
            self.text.yview(pos[0])
            self.text.update_idletasks()
            here = self.text.bbox("@0,0")
            self.text.yview_scroll((here[1] if here else 0) - pos[1], "pixels")
        else:
            self.canvas.yview_scroll(pos - self.pos(), "units")
        self.view.update_idletasks()

    def area(self):
        v = self.view
        return v.winfo_rootx(), v.winfo_rooty(), v.winfo_width(), v.winfo_height()

    def target(self):
        """The widget the wheel turns over: something in the middle, as deep as possible."""
        if self.text is not None or not hasattr(self.w, "_parent_canvas"):
            return self.view
        w = self.w
        while inner := [c for c in w.winfo_children() if c.winfo_ismapped()]:
            w = inner[len(inner) // 2]
        return w

    def drag(self, app, steps=24):
        """Take the scrollbar and pull it down and up again, a bit every 12 ms."""
        c = self.bar._canvas
        h, x = c.winfo_height(), c.winfo_width() // 2
        c.event_generate("<Button-1>", x=x, y=8)
        for k in [*range(steps), *range(steps, -1, -1)]:
            yield c.event_generate("<B1-Motion>", x=x, y=8 + round((h - 16) * k / steps))
        c.event_generate("<ButtonRelease-1>", x=x, y=8)


# ───────────────────────── one run
class Check:
    def __init__(self, root, out, mode, scale, size, what, pictures):
        self.pictures = pictures
        self.out, self.what, self.name = Path(out), what, f"{mode} {scale} % {size}"
        self.tag = f"{mode}{scale}"
        self.errors, self.lines, self.failed = [], [], False
        self._settings(mode, scale)
        sys.path.insert(0, str(root))
        os.chdir(root)
        self._app(size)
        self.screen = Screen()

    def _settings(self, mode, scale):
        """An empty settings folder, before anything of the app is imported."""
        self.home = Path(tempfile.mkdtemp(prefix="ui_check_"))
        os.environ["APPDATA"] = str(self.home)
        data = self.home / "l53s"
        data.mkdir()
        (data / "settings.json").write_text(json.dumps({"boot": False, "mode": mode, "scale": scale, "scheme": "purple"}))
        (data / "language.txt").write_text("en")
        (data / "multitool_settings.json").write_text(json.dumps({
            "startup_update_check": False, "start_page": "backup", "launches": 9, "motion": "normal", "tooltips": False}))
        (data / "multitool_notes.json").write_text(json.dumps([
            {"name": f"Note {i:03}", "path": "C:\\Windows" if i % 3 else f"C:\\missing\\folder {i}\\with a longer name",
             "note": "" if i % 2 else "some words about this entry, long enough for a second line in a small window " * (1 + i % 3)}
            for i in range(200)]))

    def _app(self, size):
        import core
        import guard
        core.sensors = lambda: {"cpu_temp": 72, "gpus": [{"name": "Example GPU", "temp": 41}], "disks": [{"name": "SSD", "temp": 38}]}
        core.drives = lambda *a, **k: [("C:\\", 412 << 30, 931 << 30), ("D:\\", 1700 << 30, 1863 << 30)]
        core.ram, core.uptime, core.cpu_load = (lambda: (9 << 30, 32 << 30)), (lambda: (1, 2, 3)), (lambda *a: 12.0)
        guard.memory = lambda: (9 << 30, 5 << 30, 32 << 30)
        guard.connections, guard.device_use = (lambda: []), (lambda: [])
        import main
        if self.pictures:                      # also where the app would find it too slow
            from l53s_ui import motion
            motion.PictureBudget.SECONDS = 99
        self.main = main
        self.app = app = main.Multitool()
        app.report_callback_exception = lambda *a: self.errors.append("".join(traceback.format_exception(*a)))
        app.tk.call("wm", "geometry", ".", "+30+30")
        app.geometry(size)
        app.attributes("-topmost", True)
        self.index = {p.key: i for i, p in enumerate(main.PAGES)}
        app.update()                           # customtkinter shows its window only here or in mainloop()
        self.pump(1.0)
        app.focus_force()
        app.after_cancel(app._tick_job)        # clock, cursor and the breathing dot stand still
        ctypes.windll.user32.SetCursorPos(app.winfo_rootx() + app.winfo_width() // 2, app.winfo_rooty() + app.winfo_height() - 6)
        self.pump(0.3)

    # ── events
    def pump(self, seconds, look=None, watch=lambda: None):
        """Run the app like its main loop. watch() is called after every event, look() whenever
        there is nothing to do, and at least every 25 ms."""
        end, last = now() + seconds, 0
        while now() < end:
            busy = self.app.tk.dooneevent(2)               # everything, don't wait
            watch()
            if look is not None and (not busy or now() - last > 0.025):
                look()
                last = now()
            elif not busy:
                time.sleep(0.001)

    def repaint(self, widget):
        """Have all of it painted, whatever the app thinks is necessary."""
        for _ in range(2):
            widget.update_idletasks()
            self.screen.repaint(widget.winfo_id())
            quiet = 0
            end = now() + 1.0
            while quiet < 3 and now() < end:
                if self.app.tk.dooneevent(2):
                    quiet = 0
                else:
                    quiet += 1
                    time.sleep(0.002)
        self.screen.flush()

    # ── results
    def say(self, ok, page, text):
        self.failed |= not ok
        line = f"{'PASS' if ok else 'FAIL'}  {page:<26} {text}"
        self.lines.append(line)
        print(line, flush=True)

    def save(self, name, a, b, w, h):
        folder = self.out / "ui_check_images"
        folder.mkdir(parents=True, exist_ok=True)
        save_png(folder / f"{self.tag}_{name}.png".replace(" ", "_").replace("/", "-"), [a, b, difference(a, b, w)], w, h)

    # ── scrolling
    def scroll(self, page, widget):
        s = Surface(widget)
        if not s.scrolls():
            return self.say(True, page, "fits, nothing to scroll")
        area = s.area()
        w, h = area[2:]
        s.go(s.pos() if s.text is not None else 0)
        self.repaint(s.view)
        still = [plain(self.screen.picture(area))]
        self.pump(0.4)
        still.append(plain(self.screen.picture(area)))
        if still[0] != still[1]:
            self.save(f"{page}_unsteady", *still, w, h)
            return self.say(False, page, "changes by itself, can't be compared")
        if len(set(rows(still[0], w))) < 3:
            return self.say(False, page, "the picture is empty: taking pictures of the screen doesn't work here")
        shots, stats = [], {"notch": [], "gaps": []}       # shots: (move, positions, line checksums, picture)
        state = {"passed": [s.pos()], "seen": s.pos(), "move": "", "t": None}

        def watch():
            """Remember every position on the way: the screen may still show an earlier one."""
            pos = s.pos()
            if pos != state["passed"][-1]:
                state["passed"].append(pos)
                if state["t"] is not None:
                    stats["gaps"].append(now() - state["t"])
                state["t"] = now()

        def look():
            pos = state["passed"][-1]
            if pos == state["seen"]:
                return
            a = plain(self.screen.picture(area))
            shots.append((state["move"], list(dict.fromkeys(reversed(state["passed"]))), rows(a, w), zlib.compress(a, 1)))
            state["passed"], state["seen"] = state["passed"][-10:], pos

        def finished(limit=2.5):
            """Until the position hasn't changed for 0.25 s, then one more picture."""
            end, since = now() + limit, now()
            pos = s.pos()
            while now() < end and now() - since < 0.25:
                self.pump(0.01, look, watch)
                if s.pos() != pos:
                    pos, since = s.pos(), now()
            a = plain(self.screen.picture(area))
            shots.append((state["move"] + " (at rest)", [pos], rows(a, w), zlib.compress(a, 1)))
            return since

        def wheel(notches, direction):
            t = s.target()
            for _ in range(notches):
                t.event_generate("<MouseWheel>", delta=-120 * direction)
        for notches in (1, 3, 10):
            for direction, word in ((1, "down"), (1, "down"), (-1, "up")):
                state["move"], state["t"], start = f"{notches} {word}", None, now()
                wheel(notches, direction)
                end = finished()
                if notches == 1:
                    stats["notch"].append(end - start)
        # turning the wheel fast for some seconds
        for direction in (1, -1, 1, -1):
            state["move"], state["t"] = "fast " + ("down" if direction > 0 else "up"), None
            for _ in range(self.fast):
                wheel(1, direction)
                self.pump(0.015, look, watch)
            finished()
        fast = stats["gaps"][:]
        if s.bar is not None:
            state["move"], state["t"] = "scrollbar", None
            for _ in s.drag(self.app):
                self.pump(0.012, look, watch)
            finished()
        self._compare(page, s, shots, area, stats, fast)

    def _compare(self, page, s, shots, area, stats, fast):
        w, h = area[2:]
        right, bad, worst, saved = {}, 0, 0, 0
        moves = {}
        for n, (move, positions, lines, packed) in enumerate(shots):
            best = None
            for pos in positions:
                if pos not in right:
                    s.go(pos)
                    self.repaint(s.view)
                    b = plain(self.screen.picture(area))
                    right[pos] = rows(b, w), zlib.compress(b, 1)
                wrong = sum(x != y for x, y in zip(lines, right[pos][0]))
                if best is None or wrong < best[0]:
                    best = wrong, pos
                if not wrong:
                    break
            if best[0]:
                bad, worst = bad + 1, max(worst, best[0])
                moves[move] = moves.get(move, 0) + 1
                if saved < KEEP and (moves[move] <= 3 or "rest" in move):
                    saved += 1
                    self.save(f"{page}_{n:03}_{move}", zlib.decompress(packed), zlib.decompress(right[best[1]][1]), w, h)
        ms = lambda values: f"{1000 * sum(values) / len(values):.0f}/{1000 * max(values):.0f}" if values else "-"  # noqa: E731
        text = f"{len(shots):>4} pictures, {bad:>4} wrong"
        if bad:
            text += f" (up to {worst} of {h} lines; " + ", ".join(f"{m}: {k}" for m, k in moves.items()) + ")"
        self.say(not bad, page, text + f"   ms average/longest: step {ms(fast)}, one notch {ms(stats['notch'])}")

    # ── page changes
    def show(self, name):
        self.app.show_settings() if name == "settings" else self.app.show_whatsnew() if name == "whatsnew" else \
            self.app.show(self.index[name])

    def view(self, name):
        return self.app._views.get(name) if isinstance(name, str) and name in ("settings", "whatsnew") else \
            self.app.pages.get(self.index[name])

    def opened(self, name, limit=6):
        end = now() + limit
        while now() < end:
            self.app.tk.dooneevent(2) or time.sleep(0.0005)
            if self.app._live is not None and self.app._live is self.view(name) and not self.app.veil.visible:
                return True
        return False

    def content(self):
        c = self.app.content
        return c.winfo_rootx(), c.winfo_rooty(), c.winfo_width(), c.winfo_height()

    def rest(self, name):
        """Open a page and stop what is alive on it."""
        self.show(name)
        if not self.opened(name):
            self.say(False, name, "did not open")
        self.pump(0.5)
        getattr(self.view(name), "on_hidden", lambda: None)()
        self.app.focus_set()                   # no blinking cursor
        self.pump(0.3)

    def switches(self):
        times, pictures = [], [0, 0]
        for name in [*self.index, "settings", "whatsnew"]:
            if name == "terminal":
                continue                       # a real shell prints whenever it likes
            for turn in ("first time", "again"):
                self.rest("network" if name != "network" else "checksum")
                start = now()
                self.show(name)
                pictures[1] += 1
                pictures[0] += bool(getattr(self.app.veil, "_image", None))
                ok = self.opened(name)
                times.append(now() - start)
                self.app.focus_set()
                self.screen.flush()
                area = self.content()
                a = plain(self.screen.picture(area))
                self.pump(0.5)
                b = plain(self.screen.picture(area))
                wrong = sum(x != y for x, y in zip(rows(a, area[2]), rows(b, area[2])))
                # what is read only once the page is open may appear the first time
                fine = ok and (not wrong or turn == "first time")
                if wrong:
                    self.save(f"open_{name}_{turn}", a, b, *area[2:])
                if wrong or not ok:
                    self.say(fine, f"open {name}", f"{turn}: {wrong} lines change within 0.5 s after the fade"
                             + (" (values that arrive)" if fine else ""))
        self.say(True, "opening pages", f"{len(times)} changes, ms average/longest: {1000 * sum(times) / len(times):.0f}/"
                 f"{1000 * max(times):.0f}; with a picture: {pictures[0]} of {pictures[1]}")
        costs = getattr(self.app.veil._budget, "_costs", [])
        if costs:
            self.lines.append(f"      cost of the last pictures, for full HD: {', '.join(f'{c * 1920 * 1080 * 1000:.0f} ms' for c in costs)}")

    def veil(self):
        """The still picture has to lie exactly over the page it shows."""
        for name in ("notes", "settings"):
            self.rest(name)
            area = self.content()
            self.repaint(self.app.content)
            a = plain(self.screen.picture(area))
            if not self.app.veil.show():
                return self.say(False, "still picture", "can't be shown")
            has = self.app.veil._image is not None
            self.pump(0.15)
            self.screen.flush()
            b = plain(self.screen.picture(area))
            style = self.screen.u.GetWindowLongW(self.app.veil._hwnd, -20) & 0xFFFFFFFF
            self.app.veil.drop()
            self.pump(0.1)
            wrong = sum(x != y for x, y in zip(rows(a, area[2]), rows(b, area[2])))
            if wrong:
                self.save(f"veil_{name}", a, b, *area[2:])
            self.say(not has or not wrong, "still picture", f"over {name}: {'no picture, plain area' if not has else f'{wrong} lines differ'}, "
                     f"window style {style:08X}")

    # ── all of it
    def fill(self):
        """Contents for the lists."""
        self.rest("dupes")
        page = self.view("dupes")
        page.done([(5_000_000 - g, [(Path(f"C:\\Users\\me\\Pictures\\holiday {g}\\copy {i} of a picture with a long name.jpg"), i)
                                    for i in range(4)]) for g in range(250)])
        end = now() + 20
        while now() < end and getattr(page, "_job_draw", None):
            self.pump(0.1)
        self.pump(0.5)

    def surfaces(self):
        from l53s_ui import widgets
        kinds = [widgets.ScrollFrame]
        try:
            from l53s_ui.canvaslist import CanvasView
            kinds.append(CanvasView)
        except ImportError:
            pass

        def inside(view):
            found = []
            todo = [view]
            while todo:
                w = todo.pop(0)
                if isinstance(w, tuple(kinds)) or (w.winfo_class() == "Text" and w.winfo_ismapped()):
                    found.append(w)
                else:
                    todo += w.winfo_children()
            return [w for w in found if w.winfo_ismapped() or getattr(w, "_parent_canvas", w).winfo_ismapped()]
        yield "sidebar", self.app._nav
        self.rest("settings")
        view = self.view("settings")
        sections = getattr(view, "SECTIONS", None)
        if sections:
            for section in sections:
                view.open(section)
                self.pump(0.5)
                self.app.focus_set()
                for w in inside(view):
                    yield f"settings/{section}", w
        else:
            yield "settings", view.box
        for name in ("sysinfo", "notes", "dupes", "whatsnew", "cleanup"):
            if name == "dupes":
                self.fill()
            else:
                self.rest(name)
            for w in inside(self.view(name)):
                if name == "cleanup" and w.winfo_class() == "Text":
                    continue                   # the empty terminal
                yield name, w

    def run(self, quick):
        self.fast = 60 if quick else 160
        end = now() + 60                       # let the app prepare its pages first
        while now() < end and self.app._prebuild_job is not None:
            self.pump(0.2)
        self.app.tool_settings["prebuild_pages"] = False
        for page, widget in self.surfaces():
            self.scroll(page, widget)
        if self.what == "all":
            self.veil()
            self.switches()
        if self.errors:
            self.say(False, "errors in the app", f"{len(self.errors)}\n" + "\n".join(dict.fromkeys(self.errors)))
        self.app.tool_settings.locked = True
        self.app.destroy()


def about(app):
    u, g = ctypes.windll.user32, Screen()
    dc = g.u.GetDC(None)
    import customtkinter
    lines = [f"Windows {platform.version()}, Python {platform.python_version()}, Tk {app.tk.call('info', 'patchlevel')}, "
             f"customtkinter {customtkinter.__version__}",
             f"screen {u.GetSystemMetrics(0)}x{u.GetSystemMetrics(1)}, {g.g.GetDeviceCaps(dc, 116)} Hz, Windows scaling "
             f"{round(app._scaling() * 100)} %, screens: {u.GetSystemMetrics(80)}, processors: {os.cpu_count()}"]
    g.u.ReleaseDC(None, dc)
    return lines


def one(args):
    """A single run, in a process of its own: size and colors are set when the app starts."""
    mode, scale, size, what = args.one.split(",")
    check, lines = None, []
    try:
        check = Check(Path(args.app).resolve(), args.out, mode, int(scale), size, what, args.pictures)
        info = about(check.app)
        check.run(args.quick)
        lines = info + check.lines
        failed = check.failed
    except Exception:
        lines, failed = (check.lines if check else []) + ["FAIL  the check itself stopped:", traceback.format_exc()], True
        print(lines[-1], flush=True)
    finally:
        if check:
            shutil.rmtree(check.home, ignore_errors=True)
    Path(args.part).write_text(json.dumps({"lines": lines, "failed": failed}), encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--app", default=HERE.parent, help="folder with the source to check")
    p.add_argument("--out", default=HERE, help="folder for the report and the pictures")
    p.add_argument("--quick", action="store_true", help="only one color mode and size, shorter")
    p.add_argument("--pictures", action="store_true", help="page changes with the still picture, however slow it is")
    p.add_argument("--one", help=argparse.SUPPRESS)
    p.add_argument("--part", help=argparse.SUPPRESS)
    args = p.parse_args()
    args.app, args.out = str(Path(args.app).resolve()), str(Path(args.out).resolve())
    if os.name != "nt":
        sys.exit("This check needs a real Windows screen.")
    if args.one:
        return one(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "ui_check_images", ignore_errors=True)
    report, failed = [f"l53s Multitool, check of the display, {time.strftime('%Y-%m-%d %H:%M')}", f"checked: {args.app}"], False
    for mode, scale, size, what in RUNS[:1 if args.quick else None]:
        part = out / "ui_check_part.json"
        part.unlink(missing_ok=True)
        print(f"\n── {mode}, {scale} %, {size}", flush=True)
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--app", args.app, "--out", args.out, "--part", str(part),
                        "--one", f"{mode},{scale},{size},{what}", *(["--quick"] if args.quick else []), *(["--pictures"] if args.pictures else [])], timeout=1500)
        try:
            result = json.loads(part.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {"lines": ["FAIL  the app stopped without a result"], "failed": True}
        part.unlink(missing_ok=True)
        failed |= result["failed"]
        report += ["", f"── {mode}, {scale} %, {size}", *result["lines"]]
    report += ["", "RESULT: " + ("FAIL" if failed else "PASS")]
    (out / REPORT).write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n" + report[-1], f"\nReport: {out / REPORT}", flush=True)
    sys.exit(failed)


if __name__ == "__main__":
    main()
