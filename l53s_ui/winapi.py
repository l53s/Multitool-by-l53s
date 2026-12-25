"""Small Windows calls (GUI-free). Each one falls back quietly where Windows isn't there."""
import ctypes
import functools
import os
import socket
import subprocess
import sys
import threading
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


def program_path(pid):
    """The full path of a running program, "" if Windows doesn't say."""
    try:
        k32, ptr = dll("kernel32"), ctypes.c_void_p
        k32.OpenProcess.restype, k32.CloseHandle.argtypes = ptr, (ptr,)
        k32.QueryFullProcessImageNameW.argtypes = (ptr, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32))
        handle = k32.OpenProcess(0x1000, 0, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        size = ctypes.c_uint32(32768)
        text = ctypes.create_unicode_buffer(size.value)
        ok = k32.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size))
        k32.CloseHandle(handle)
        return text.value if ok else ""
    except (AttributeError, OSError):
        return ""


@functools.lru_cache(maxsize=512)
def window_program(path):
    """True for a program made for windows (Notepad), False for one that uses the console, or if
    that can't be read. A shell doesn't wait for the first kind."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
            f.seek(int.from_bytes(head[60:64], "little"))
            pe = f.read(94)                # "PE", 20 bytes about the file, then the optional header
        return head[:2] == b"MZ" and pe[:4] == b"PE\0\0" and int.from_bytes(pe[92:94], "little") == 2
    except OSError:
        return False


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


# ── programs, their windows and how to end them (each call has its signature made anew,
# so no thread can change the one another thread is using) ──
@functools.lru_cache(maxsize=None)
def _call(library, name, restype, *argtypes):
    f = _library(library)[name]
    f.restype, f.argtypes = restype, argtypes
    return f


@functools.lru_cache(maxsize=None)
def _library(name):
    return dll(name)


_PTR, _U32 = ctypes.c_void_p, ctypes.c_uint32


def _open(pid, rights=0x1000):             # PROCESS_QUERY_LIMITED_INFORMATION
    return _call("kernel32", "OpenProcess", _PTR, _U32, ctypes.c_int, _U32)(rights, 0, pid)


def _close(handle):
    _call("kernel32", "CloseHandle", ctypes.c_int, _PTR)(handle)


_frames = {}                               # window of a store app → its pid


def windows_of_programs():
    """{pid: [window]} of all windows somebody can see. Store apps live inside a window of
    ApplicationFrameHost.exe: it counts for the app itself, also while it is minimized and has
    left its window (so remember it). The desktop is none of them: asked to
    close, it would offer to shut the PC down."""
    user, found, seen = "user32", {}, {}
    kind = ctypes.WINFUNCTYPE(ctypes.c_int, _PTR, ctypes.c_ssize_t)
    owner = _call(user, "GetWindowThreadProcessId", _U32, _PTR, ctypes.POINTER(_U32))
    name = _call(user, "GetClassNameW", ctypes.c_int, _PTR, ctypes.c_wchar_p, ctypes.c_int)
    cloaked = _call("dwmapi", "DwmGetWindowAttribute", ctypes.c_long, _PTR, _U32, _PTR, _U32)

    def pid_of(window):
        pid = _U32()
        owner(window, ctypes.byref(pid))
        return pid.value

    def class_of(window):
        text = ctypes.create_unicode_buffer(64)
        name(window, text, 64)
        return text.value

    def look(window, _):
        hidden = _U32()
        if (_call(user, "IsWindowVisible", ctypes.c_int, _PTR)(window)
                and _call(user, "GetWindowTextLengthW", ctypes.c_int, _PTR)(window)
                and not _call(user, "GetWindow", _PTR, _PTR, _U32)(window, 4)              # GW_OWNER: a dialog
                and not (cloaked(window, 14, ctypes.byref(hidden), 4) == 0 and hidden.value)           # DWMWA_CLOAKED
                and class_of(window) not in ("Progman", "WorkerW")):
            pid = pid_of(window)
            if class_of(window) == "ApplicationFrameWindow":
                inside = []
                child = kind(lambda w, _: (inside.append(pid_of(w)) if class_of(w) == "Windows.UI.Core.CoreWindow" else None, 1)[1])
                _call(user, "EnumChildWindows", ctypes.c_int, _PTR, kind, ctypes.c_ssize_t)(window, child, 0)
                pid = next((p for p in inside if p != pid), None) or _frames.get(window, pid)
                seen[window] = pid
            found.setdefault(pid, []).append(window)
        return 1
    _call(user, "EnumWindows", ctypes.c_int, kind, ctypes.c_ssize_t)(kind(look), 0)
    _frames.clear()
    _frames.update(seen)
    return found


def has_taskbar():
    return bool(_call("user32", "FindWindowW", _PTR, ctypes.c_wchar_p, ctypes.c_wchar_p)("Shell_TrayWnd", None))


def close_windows(windows):
    """Ask them to close, as a click on their X does. The program may still ask about saving."""
    post = _call("user32", "PostMessageW", ctypes.c_int, _PTR, _U32, ctypes.c_size_t, ctypes.c_ssize_t)
    return sum(bool(post(window, 0x10, 0, 0)) for window in windows)                       # WM_CLOSE


def store_name(pid):
    """The family name of a store app ("Microsoft.WindowsCamera_8wekyb3d8bbwe"), "" for others."""
    handle = _open(pid)
    if not handle:
        return ""
    size, text = _U32(256), ctypes.create_unicode_buffer(256)
    code = _call("kernel32", "GetPackageFamilyName", ctypes.c_long, _PTR, ctypes.POINTER(_U32), ctypes.c_wchar_p)(
        handle, ctypes.byref(size), text)
    _close(handle)
    return text.value if code == 0 else ""


def is_critical(pid):
    """Whether Windows stops when this process ends. None: Windows doesn't say."""
    handle = _open(pid)
    if not handle:
        return None
    answer = ctypes.c_int()
    try:
        ok = _call("kernel32", "IsProcessCritical", ctypes.c_int, _PTR, ctypes.POINTER(ctypes.c_int))(handle, ctypes.byref(answer))
    except AttributeError:                 # before Windows 8.1
        ok = False
    finally:
        _close(handle)
    return bool(answer.value) if ok else None


def end_exactly(pid, born, code=1):
    """End the process that has this number and this start time: "ended", "gone" (it is over, or
    the number belongs to another program now) or "denied"."""
    handle = _open(pid, 0x1001)            # also PROCESS_TERMINATE
    if not handle:
        return "gone" if ctypes.get_last_error() == 87 else "denied"                       # ERROR_INVALID_PARAMETER
    try:
        times = [ctypes.c_uint64() for _ in range(4)]          # started, ended, …

        def look():
            return _call("kernel32", "GetProcessTimes", ctypes.c_int, *[_PTR] * 5)(handle, *map(ctypes.byref, times))
        if not look():
            return "denied"
        if times[0].value != born or times[1].value:
            return "gone"
        if _call("kernel32", "TerminateProcess", ctypes.c_int, _PTR, _U32)(handle, code):
            return "ended"
        # the children of a browser end by themselves when it is gone, maybe just now
        return "gone" if look() and times[1].value else "denied"
    finally:
        _close(handle)


# ── a console of Windows without its window ──
class _STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), *((n, ctypes.c_void_p) for n in ("reserved", "desktop", "title")),
                *((n, ctypes.c_uint32) for n in ("x", "y", "w", "h", "cols", "rows", "fill", "flags")),
                ("show", ctypes.c_uint16), ("reserved2", ctypes.c_uint16), ("reserved3", ctypes.c_void_p),
                *((n, ctypes.c_void_p) for n in ("stdin", "stdout", "stderr")), ("attributes", ctypes.c_void_p)]


class _PROCESSINFO(ctypes.Structure):
    _fields_ = [("process", ctypes.c_void_p), ("thread", ctypes.c_void_p), ("pid", ctypes.c_uint32), ("tid", ctypes.c_uint32)]


def _console_calls():
    """kernel32 of our own with the signatures needed here."""
    if not hasattr(_console_calls, "k32"):
        k32, p, u32, i = dll("kernel32"), ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
        for name, restype, argtypes in (
                ("CreatePipe", i, (p, p, p, u32)), ("CloseHandle", i, (p,)), ("ReadFile", i, (p, p, u32, p, p)),
                ("WriteFile", i, (p, p, u32, p, p)), ("CreatePseudoConsole", ctypes.c_long, (u32, p, p, u32, p)),
                ("ResizePseudoConsole", ctypes.c_long, (p, u32)), ("ClosePseudoConsole", None, (p,)),
                ("InitializeProcThreadAttributeList", i, (p, u32, u32, p)), ("DeleteProcThreadAttributeList", None, (p,)),
                ("UpdateProcThreadAttribute", i, (p, u32, ctypes.c_size_t, p, ctypes.c_size_t, p, p)),
                ("CreateProcessW", i, (ctypes.c_wchar_p, p, p, p, i, u32, p, ctypes.c_wchar_p, p, p)),
                ("SetDllDirectoryW", i, (ctypes.c_wchar_p,)), ("WaitForSingleObject", u32, (p, u32)), ("TerminateProcess", i, (p, u32)), ("SetConsoleCtrlHandler", i, (p, i))):
            f = getattr(k32, name)         # AttributeError before Windows 10 1809
            f.restype, f.argtypes = restype, argtypes
        _console_calls.k32 = k32
    return _console_calls.k32


class PseudoConsole:
    """A program in a real console, only that we are the window: read() gives what the console
    wants to be drawn (text with escape codes), write() takes what the user types. So programs
    can't tell the difference (Windows Terminal works the same way).

    read() blocks and returns b"" after the end; it has to be called until then."""
    _START = 0x100      # STARTF_USESTDHANDLES, without giving any: never those of our own process

    def __init__(self, command, cols, rows, env=None, cwd=None):
        k32 = self._k32 = _console_calls()
        self._lock, self._console, self._ends = threading.Lock(), None, []
        info, attributes = _PROCESSINFO(), None
        try:
            (console_in, self._in), (self._out, console_out) = self._pipe(), self._pipe()
            console = ctypes.c_void_p()
            code = k32.CreatePseudoConsole(self._size(cols, rows), console_in, console_out, 0, ctypes.byref(console))
            if code:
                raise ctypes.WinError(code & 0xFFFF)
            self._console = console.value
            size = ctypes.c_size_t()
            k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
            attributes = ctypes.create_string_buffer(size.value)
            start = _STARTUPINFO(cb=ctypes.sizeof(_STARTUPINFO), flags=self._START, attributes=ctypes.addressof(attributes))
            block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted((env or os.environ).items())) + "\0")
            k32.SetConsoleCtrlHandler(None, 0)           # else the program might inherit that Ctrl+C is ignored …
            k32.SetDllDirectoryW(None)                   # … and would look for its DLLs in our exe first
            # 0x20016: PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE; 0x80400: EXTENDED_STARTUPINFO, UNICODE_ENVIRONMENT
            if not (k32.InitializeProcThreadAttributeList(attributes, 1, 0, ctypes.byref(size))
                    and k32.UpdateProcThreadAttribute(attributes, 0, 0x20016, self._console, ctypes.sizeof(ctypes.c_void_p), None, None)
                    and k32.CreateProcessW(None, ctypes.create_unicode_buffer(command), None, None, 0, 0x80400, block, cwd,
                                           ctypes.byref(start), ctypes.byref(info))):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            self._close_console()
            self._drop(*self._ends)
            raise
        finally:
            k32.SetDllDirectoryW(getattr(sys, "_MEIPASS", None))
            if attributes:
                k32.DeleteProcThreadAttributeList(attributes)
        k32.CloseHandle(info.thread)
        self._drop(console_in, console_out)              # the console has its own; else read() would never end
        self.pid, self._process = info.pid, info.process
        threading.Thread(target=self._wait, daemon=True).start()

    @staticmethod
    def _size(cols, rows):
        return max(2, min(cols, 9999)) | max(2, min(rows, 9999)) << 16

    def _pipe(self):
        r, w = ctypes.c_void_p(), ctypes.c_void_p()
        if not self._k32.CreatePipe(ctypes.byref(r), ctypes.byref(w), None, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        self._ends += [r.value, w.value]
        return r.value, w.value

    def _drop(self, *handles):
        for handle in handles:
            if handle in self._ends:
                self._ends.remove(handle)
                self._k32.CloseHandle(handle)

    def _wait(self):
        """The console would go on without its program, so close it then. That ends read()."""
        self._k32.WaitForSingleObject(self._process, 0xFFFFFFFF)
        with self._lock:
            self._k32.CloseHandle(self._process)
            self._process = None
        self._close_console()

    def _close_console(self):
        with self._lock:
            console, self._console = self._console, None
        if console:
            self._k32.ClosePseudoConsole(console)        # may wait until everything is read

    def read(self):
        buf, n = ctypes.create_string_buffer(1 << 16), ctypes.c_uint32()
        if self._k32.ReadFile(self._out, buf, len(buf), ctypes.byref(n), None) and n.value:
            return buf.raw[:n.value]
        self._drop(self._out, self._in)
        return b""

    def write(self, data):
        """May block while the program doesn't read, so not for the main thread."""
        n = ctypes.c_uint32()
        while data and self._in in self._ends and self._k32.WriteFile(self._in, data, len(data), ctypes.byref(n), None):
            data = data[n.value:]

    def resize(self, cols, rows):
        with self._lock:
            if self._console:
                self._k32.ResizePseudoConsole(self._console, self._size(cols, rows))

    def close(self):
        """End the program. Its console, and what else runs in there, goes with it."""
        with self._lock:
            if self._process:
                self._k32.TerminateProcess(self._process, 1)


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
