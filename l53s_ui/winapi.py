"""Small Windows calls (GUI-free). Each one falls back quietly where Windows isn't there."""
import ctypes
import os
import socket

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0      # start console programs hidden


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
        load = ctypes.WinDLL("user32").LoadImageW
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
        u, g, p, i = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.c_void_p, ctypes.c_int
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
        ctypes.windll.dwmapi.DwmFlush()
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
