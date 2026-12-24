"""Small Windows calls (GUI-free). Each one falls back quietly where Windows isn't there."""
import ctypes
import os
import socket
import subprocess
import time

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0      # start console programs hidden


# ── programs and libraries of Windows ──
# Always with their full path: for a bare name Windows looks into the folder of our exe first,
# and in Downloads anything can lie next to it.
def windows_dir():
    try:
        buf = ctypes.create_unicode_buffer(300)
        if ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buf, 300):
            return buf.value
    except (AttributeError, OSError):
        pass
    return os.environ.get("SystemRoot") or r"C:\Windows"


_PLACES = {"powershell.exe": r"System32\WindowsPowerShell\v1.0", "explorer.exe": ""}


def system_path(name):
    """Where a program that comes with Windows lies."""
    return "\\".join(part for part in (windows_dir(), _PLACES.get(name, "System32"), name) if part)


def system_exe(name):
    """What to start for a program that comes with Windows."""
    return system_path(name) if os.name == "nt" else name


def dll(name):
    """A library of Windows, taken from System32 only."""
    return ctypes.WinDLL(name, use_last_error=True, winmode=0x800)


def run_hidden(program, *args, timeout=20, encoding="oem"):
    """Run a console program of Windows without a window. Returns (exit code, output, errors)."""
    r = subprocess.run([system_exe(program), *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding=encoding if os.name == "nt" or encoding != "oem" else None, errors="replace",
                       creationflags=CREATE_NO_WINDOW, timeout=timeout)
    return r.returncode, r.stdout or "", r.stderr or ""


def explore(target, select=False):
    """Have Explorer open a folder or an address, or show a file in its folder."""
    exe = system_exe("explorer.exe")
    if os.name != "nt":
        return subprocess.Popen([exe, str(target)])
    # one string: Explorer reads its command line in its own way, and only the quotes keep a
    # comma in the path from being taken for the next option
    return subprocess.Popen(f'"{exe}" {"/select," if select else ""}"{target}"')


# ── processes ──
class _PROCESSENTRY(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("pid", ctypes.c_uint32),
                ("heap", ctypes.c_size_t), ("module", ctypes.c_uint32), ("threads", ctypes.c_uint32),
                ("parent", ctypes.c_uint32), ("prio", ctypes.c_long), ("flags", ctypes.c_uint32), ("exe", ctypes.c_wchar * 260)]


def processes():
    """Everything that runs: [(pid, pid of the parent, program name)]; [] if unknown."""
    try:
        k32, ptr = dll("kernel32"), ctypes.c_void_p
    except (AttributeError, OSError):
        return []
    k32.CreateToolhelp32Snapshot.restype = ptr
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = (ptr, ptr)
    k32.CloseHandle.argtypes = (ptr,)
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    if snap in (None, ptr(-1).value):
        return []
    e, found = _PROCESSENTRY(), []
    e.dwSize = ctypes.sizeof(e)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        found.append((e.pid, e.parent, e.exe))
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return found


def _born(pid):
    """When a process started, as a number that grows; None if Windows doesn't say."""
    try:
        k32, ptr = dll("kernel32"), ctypes.c_void_p
        k32.OpenProcess.restype, k32.CloseHandle.argtypes = ptr, (ptr,)
        k32.GetProcessTimes.argtypes = (ptr,) * 5
        handle = k32.OpenProcess(0x1000, 0, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        times = [ctypes.c_uint64() for _ in range(4)]
        ok = k32.GetProcessTimes(handle, *map(ctypes.byref, times))
        k32.CloseHandle(handle)
        return times[0].value if ok else None
    except (AttributeError, OSError):
        return None


def descendants(pid, running=None, born=_born):
    """[(pid, name)] of everything the process has started, directly or not, the deepest first.
    Windows gives numbers out again: what is older than its "parent" belongs to somebody else."""
    children = {}
    for child, parent, name in processes() if running is None else running:
        if child != parent:
            children.setdefault(parent, []).append((child, name))
    found, todo, seen = [], [pid], {pid}
    while todo:
        parent = todo.pop()
        for child, name in children.get(parent, ()):
            if child not in seen and (born(child) or 0) >= (born(parent) or float("inf")):
                seen.add(child)
                found.append((child, name))
                todo.append(child)
    return found[::-1]


def end_process(pid):
    """End a process at once. False if that isn't possible."""
    try:
        k32, ptr = dll("kernel32"), ctypes.c_void_p
        k32.OpenProcess.restype, k32.TerminateProcess.argtypes, k32.CloseHandle.argtypes = ptr, (ptr, ctypes.c_uint), (ptr,)
        handle = k32.OpenProcess(1, 0, pid)              # PROCESS_TERMINATE
        if not handle:
            return False
        done = bool(k32.TerminateProcess(handle, 1))
        k32.CloseHandle(handle)
        return done
    except (AttributeError, OSError):
        return False


# ── only one window of a tool ──
class OneInstance:
    """A second window would load the same settings and notes, and whoever saves last would
    undo the changes of the other one. first is False if another one is running."""
    _EXISTS, _DENIED = 183, 5              # denied: the other one runs as administrator

    def __init__(self, name, wait=0.0):
        """wait: how many seconds an older one may still need to close (after a restart)."""
        self._handle, self.first = None, True
        end = time.monotonic() + wait
        while not self._take(name):
            if time.monotonic() >= end:
                self.first = False
                return
            time.sleep(0.1)

    def _take(self, name):
        try:
            k32 = dll("kernel32")
            k32.CreateMutexW.restype, k32.CloseHandle.argtypes = ctypes.c_void_p, (ctypes.c_void_p,)
        except (AttributeError, OSError):
            return True                    # not on Windows
        k32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
        ctypes.set_last_error(0)
        handle, code = k32.CreateMutexW(None, 0, "Local\\" + name), ctypes.get_last_error()
        if handle and code != self._EXISTS:
            self._handle = handle          # kept until this process ends
            return True
        if handle:
            k32.CloseHandle(handle)
        return not handle and code != self._DENIED         # no mutex at all: rather start than not


def show_window(title, seconds=5.0):
    """Bring the window with this title to the front. It may just be opening, so wait for it."""
    try:
        u = dll("user32")
        u.FindWindowW.restype, u.FindWindowW.argtypes = ctypes.c_void_p, (ctypes.c_wchar_p, ctypes.c_wchar_p)
        for f in (u.IsIconic, u.SetForegroundWindow):
            f.argtypes = (ctypes.c_void_p,)
        u.ShowWindow.argtypes = (ctypes.c_void_p, ctypes.c_int)
    except (AttributeError, OSError):
        return False
    end = time.monotonic() + seconds
    while True:
        hwnd = u.FindWindowW("TkTopLevel", title)
        if hwnd:
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)      # SW_RESTORE
            return bool(u.SetForegroundWindow(hwnd))
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)


def is_online():
    """True if the PC has a network connection. Sends nothing."""
    try:
        flags = ctypes.c_ulong()
        return bool(dll("wininet").InternetGetConnectedState(ctypes.byref(flags), 0))
    except Exception:
        pass
    try:                                    # connect() on UDP only looks up a route
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("1.1.1.1", 53))
        return True
    except OSError:
        return False


def animations_enabled():
    """Windows' own setting "Show animations in Windows" (True if it can't be read)."""
    try:
        on = ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0):
            return bool(on.value)
    except Exception:
        pass
    return True


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]


def flash(hwnd, sound=False):
    """Flash the taskbar button until the window comes to the front."""
    try:
        info = _FLASHWINFO(ctypes.sizeof(_FLASHWINFO), hwnd, 0x2 | 0xC, 0, 0)
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        if sound:
            ctypes.windll.user32.MessageBeep(0)
    except Exception:
        pass


class _NOTIFYICON(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("hwnd", ctypes.c_void_p), ("uid", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("message", ctypes.c_uint32), ("icon", ctypes.c_void_p),
                ("tip", ctypes.c_wchar * 128), ("state", ctypes.c_uint32), ("mask", ctypes.c_uint32),
                ("text", ctypes.c_wchar * 256), ("version", ctypes.c_uint32), ("title", ctypes.c_wchar * 64),
                ("info_flags", ctypes.c_uint32), ("guid", ctypes.c_ubyte * 16), ("big_icon", ctypes.c_void_p)]


class Notifier:
    """Windows notifications of the app. They need a symbol in the corner of the taskbar: there
    is one for all of them, from the first message until close()."""
    _ADD, _MODIFY, _DELETE = 0, 1, 2

    def __init__(self, icon=None):
        self._path, self._icon, self._symbol = icon, None, None

    def _load(self):
        load = dll("user32").LoadImageW
        load.restype = ctypes.c_void_p
        load.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
        return load(None, self._path, 1, 0, 0, 0x10 | 0x40) if self._path else None

    def show(self, hwnd, title, text, warning=False):
        """Show a message. False if Windows doesn't take it."""
        try:
            tell = ctypes.windll.shell32.Shell_NotifyIconW
            if self._symbol is None:
                self._icon = self._icon or self._load()
            n = _NOTIFYICON(cbSize=ctypes.sizeof(_NOTIFYICON), hwnd=hwnd, uid=1000, flags=0x2 | 0x4 | 0x10, icon=self._icon,
                            tip=title[:127], text=text[:255], title=title[:63], info_flags=2 if warning else 1)
            # after a restart of Explorer the symbol is gone and has to be added again
            shown = bool(self._symbol and tell(self._MODIFY, ctypes.byref(n))) or bool(tell(self._ADD, ctypes.byref(n)))
            self._symbol = n if shown else self._symbol
            return shown
        except Exception:
            return False

    def close(self):
        """Take the symbol away: Windows would leave it there when the app ends."""
        try:
            if self._symbol is not None:
                ctypes.windll.shell32.Shell_NotifyIconW(self._DELETE, ctypes.byref(self._symbol))
            if self._icon:
                ctypes.windll.user32.DestroyIcon(ctypes.c_void_p(self._icon))
        except Exception:
            pass
        self._symbol = self._icon = None


# ── the picture of the page that is being left ──
class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("width", ctypes.c_int32), ("height", ctypes.c_int32),
                ("planes", ctypes.c_uint16), ("bits", ctypes.c_uint16), ("compression", ctypes.c_uint32),
                ("image", ctypes.c_uint32), ("x_ppm", ctypes.c_int32), ("y_ppm", ctypes.c_int32),
                ("used", ctypes.c_uint32), ("important", ctypes.c_uint32), ("colors", ctypes.c_uint32 * 3)]


def bgra_to_ppm(data, w, h):
    """32-bit pixels as Windows stores them → a binary PPM picture, which Tk can read."""
    rgb = bytearray(w * h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = data[2::4], data[1::4], data[0::4]
    return b"P6\n%d %d\n255\n" % (w, h) + rgb


def _libs():
    """user32 and gdi32 of our own, so that these signatures don't affect anyone else's."""
    if not hasattr(_libs, "both"):
        u, g, p, i = dll("user32"), dll("gdi32"), ctypes.c_void_p, ctypes.c_int
        for f, restype, argtypes in (
                (u.GetDC, p, (p,)), (u.ReleaseDC, i, (p, p)), (g.CreateCompatibleDC, p, (p,)),
                (g.CreateDIBSection, p, (p, p, ctypes.c_uint, p, p, ctypes.c_uint32)), (g.SelectObject, p, (p, p)),
                (g.BitBlt, i, (p, i, i, i, i, p, i, i, ctypes.c_uint32)), (g.DeleteObject, i, (p,)), (g.DeleteDC, i, (p,)),
                (g.CreateRectRgn, p, (i, i, i, i)), (g.CombineRgn, i, (p, p, p, i)), (u.SetWindowRgn, i, (p, p, i)),
                (u.RedrawWindow, i, (p, p, p, ctypes.c_uint)), (u.SendMessageW, p, (p, ctypes.c_uint, ctypes.c_size_t, p)),
                (u.GetWindowLongW, ctypes.c_long, (p, i)), (u.SetWindowLongW, ctypes.c_long, (p, i, ctypes.c_long))):
            f.restype, f.argtypes = restype, argtypes
        _libs.both = u, g
    return _libs.both


def screen_picture(x, y, w, h):
    """This part of the screen as a PPM picture (physical pixels; negative on a monitor to the
    left of the main one). None if it can't be taken."""
    screen = memory = bitmap = old = None
    try:
        u, g = _libs()
    except (AttributeError, OSError):          # not on Windows
        return None
    try:
        screen = u.GetDC(None)
        memory = g.CreateCompatibleDC(screen)
        info, bits = _BITMAPINFO(size=40, width=w, height=-h, planes=1, bits=32), ctypes.c_void_p()
        bitmap = g.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not (screen and memory and bitmap and bits.value):
            return None
        old = g.SelectObject(memory, bitmap)
        if not g.BitBlt(memory, 0, 0, w, h, screen, x, y, 0x00CC0020):       # SRCCOPY
            return None
        g.GdiFlush()
        return bgra_to_ppm(ctypes.string_at(bits, w * h * 4), w, h)
    except Exception:
        return None
    finally:
        if old:
            g.SelectObject(memory, old)
        if bitmap:
            g.DeleteObject(bitmap)
        if memory:
            g.DeleteDC(memory)
        if screen:
            u.ReleaseDC(None, screen)


def let_through(hwnd):
    """Clicks go through this window, and it never becomes the active one."""
    try:
        u, _ = _libs()
        # added to what Tk has set: WS_EX_LAYERED has to stay
        u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x20 | 0x80)
    except Exception:
        pass


def cut_holes(hwnd, w, h, holes):
    """Leave these rectangles (x, y, w, h) out of a window; without any it is whole again."""
    try:
        u, g = _libs()
        region = g.CreateRectRgn(0, 0, w, h) if holes else None
        for x, y, hole_w, hole_h in holes:
            hole = g.CreateRectRgn(x, y, x + hole_w, y + hole_h)
            g.CombineRgn(region, region, hole, 4)            # RGN_DIFF
            g.DeleteObject(hole)
        u.SetWindowRgn(hwnd, region, 1)                      # the region belongs to Windows now
    except Exception:
        pass


def repaint(hwnd):
    """Declare everything a window and its children show invalid and have Windows ask for it
    now. The program still has to answer (see widgets.paint_now). False if not on Windows."""
    try:
        u, _ = _libs()
        return bool(u.RedrawWindow(hwnd, None, None, 0x1 | 0x4 | 0x80 | 0x100))   # INVALIDATE, ERASE, ALLCHILDREN, UPDATENOW
    except (AttributeError, OSError):
        return False


def drawing(hwnd, on):
    """Turn drawing for a window off or on (WM_SETREDRAW). While it is off, moving what is in
    it doesn't copy the old picture along."""
    try:
        u, _ = _libs()
        u.SendMessageW(hwnd, 0xB, 1 if on else 0, None)
    except (AttributeError, OSError):
        pass


def next_picture():
    """Wait until Windows has shown everything drawn so far (one screen refresh at most)."""
    try:
        dll("dwmapi").DwmFlush()
    except Exception:
        pass


class _RECT(ctypes.Structure):
    _fields_ = [(n, ctypes.c_long) for n in ("left", "top", "right", "bottom")]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


def screens():
    """The usable area of each monitor as (x, y, w, h), primary first; [] if unknown."""
    found = []
    try:
        user32 = ctypes.windll.user32
        proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.c_ssize_t)

        def one(monitor, _dc, _rect, _data):
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                r = info.rcWork
                area = (r.left, r.top, r.right - r.left, r.bottom - r.top)
                found.insert(0, area) if info.dwFlags & 1 else found.append(area)
            return 1
        user32.EnumDisplayMonitors(None, None, proto(one), 0)
    except Exception:
        return []
    return found


def clamp_window(x, y, w, h, areas, minimum=(0, 0)):
    """Move and shrink a window rectangle so it lies completely on one of the screens: the
    one it overlaps most, or the primary screen if it is off all of them."""
    def overlap(a):
        return (max(0, min(x + w, a[0] + a[2]) - max(x, a[0])) *
                max(0, min(y + h, a[1] + a[3]) - max(y, a[1])))
    if not areas:
        return x, y, w, h
    ax, ay, aw, ah = max(areas, key=overlap)
    w, h = min(max(w, minimum[0]), aw), min(max(h, minimum[1]), ah)
    return min(max(x, ax), ax + aw - w), min(max(y, ay), ay + ah - h), w, h
