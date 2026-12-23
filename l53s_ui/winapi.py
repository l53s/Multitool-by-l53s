"""Small Windows calls (GUI-free). Each one falls back quietly where Windows isn't there."""
import ctypes
import socket


def is_online():
    """True if the PC has a network connection. Sends nothing."""
    try:
        flags = ctypes.c_ulong()
        return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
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
