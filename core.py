import os
import sys
import time
import json
import shutil
import socket
import string
import base64
import codecs
import hashlib
import zipfile
import platform
import threading
import subprocess
import heapq
import ctypes
import re
import stat
import errno
import tempfile
import uuid
import ipaddress
import urllib.request
import urllib.parse
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from collections import defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

# l53s_ui.storage / .i18n are GUI-free, so the logic here stays testable without tkinter
from l53s_ui.jobs import Cancelled, check_cancel
from l53s_ui.winapi import CREATE_NO_WINDOW
from l53s_ui.storage import (DATA_DIR, LEGACY_KEYS, SHARED_SETTINGS, atomic_write, data_file,
                             drop_legacy_keys, tool_settings_name, tool_slug)

TOOL_NAME = "MULTITOOL"         # the only place: main.py and all file names use it

HOME = Path.home()
DOWNLOADS = HOME / "Downloads"


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


# ── system ──
def system_info():
    return {
        "node": platform.node(),
        "os": f"{platform.system()} {platform.release()}  ({platform.version()})",
    }


class _MEM(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
               [(n, ctypes.c_ulonglong) for n in ("total", "avail", "a", "b", "c", "d", "e")]


def ram():
    m = _MEM()
    m.dwLength = ctypes.sizeof(_MEM)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.total - m.avail, m.total


# CPU load from GetSystemTimes (no PowerShell): cheap enough to poll every second
# without skewing its own reading. Needs two samples; the first returns None.
class _FILETIME(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]


def _ft(f):
    return (f.high << 32) | f.low


_prev_cpu = {}          # who asks -> (idle, total) of the last sample


def cpu_load(who="page"):
    """CPU load in percent since the last call for the same `who`, or None the first time.
    Each caller has its own baseline, so two displays don't cut each other's interval."""
    idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
    try:
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
    except Exception:
        return None
    if not ok:
        return None
    i = _ft(idle)
    total = _ft(kern) + _ft(user)          # kernel time already includes idle
    pi, pt = _prev_cpu.get(who, (0, 0))
    _prev_cpu[who] = (i, total)
    dt, di = total - pt, i - pi
    if pt == 0 or dt <= 0:
        return None                         # first sample: no interval yet
    return max(0.0, min(100.0, (1 - di / dt) * 100))


def _ps(script):
    """Run a PowerShell script hidden and return stdout, or '' on any failure."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=CREATE_NO_WINDOW, timeout=20)
        return (out.stdout or "").strip()
    except Exception:
        return ""


_HW_PS = r"""
$c = Get-CimInstance Win32_Processor | Select-Object -First 1
$g = Get-CimInstance Win32_VideoController
$o = [ordered]@{
  cpu = $c.Name; cores = $c.NumberOfCores; threads = $c.NumberOfLogicalProcessors
  mhz = $c.MaxClockSpeed
  gpus = @($g | ForEach-Object {
    $dd = ''
    if ($_.DriverDate) { $dd = $_.DriverDate.ToString('yyyy-MM-dd') }
    [ordered]@{ name = $_.Name; driver = $_.DriverVersion; date = $dd }
  })
}
$o | ConvertTo-Json -Depth 4 -Compress
"""


class _DEVINFO(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("guid", ctypes.c_uint32 * 4), ("instance", ctypes.c_uint32),
                ("reserved", ctypes.c_void_p)]


_DISPLAY_CLASS = "{4d36e968-e325-11ce-bfc1-08002be10318}"


def _graphics_cards():
    """The graphics cards that are in the PC now, as [(name, registry key of the driver)]. From
    the device list, because the list of screens leaves out a second card without a screen of
    its own — the fast one in many laptops. Purely virtual adapters don't count."""
    api = ctypes.WinDLL("setupapi")
    ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
    open_, step, read, close = (api.SetupDiGetClassDevsW, api.SetupDiEnumDeviceInfo,
                                api.SetupDiGetDeviceRegistryPropertyW, api.SetupDiDestroyDeviceInfoList)
    open_.restype, open_.argtypes = ptr, (ptr, ctypes.c_wchar_p, ptr, u32)
    step.argtypes, close.argtypes = (ptr, u32, ptr), (ptr,)
    read.argtypes = (ptr, ptr, u32, ptr, ptr, u32, ptr)
    guid = (ctypes.c_ubyte * 16)(*uuid.UUID(_DISPLAY_CLASS).bytes_le)
    devices = open_(guid, None, None, 0x2)             # DIGCF_PRESENT
    if devices in (None, ctypes.c_void_p(-1).value):
        return []

    def text(info, prop):
        buf = ctypes.create_unicode_buffer(512)
        ok = read(devices, ctypes.byref(info), prop, None, buf, ctypes.sizeof(buf) - 2, None)
        return buf.value if ok else ""
    try:
        found, info = [], _DEVINFO(size=ctypes.sizeof(_DEVINFO))
        while step(devices, len(found), ctypes.byref(info)):
            # SPDRP_DEVICEDESC, SPDRP_DRIVER, SPDRP_ENUMERATOR_NAME
            found.append((text(info, 0x0), text(info, 0x9), text(info, 0x16)))
        return [(name, driver) for name, driver, bus in found if name and driver and bus.upper() not in ("ROOT", "SWD")]
    finally:
        close(devices)


def _iso_date(text):
    """'6-5-2024' (month first, as drivers store it) → '2024-06-05'."""
    m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", (text or "").strip())
    return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}" if m else ""


def _physical_cores():
    """Number of real CPU cores, None if unknown."""
    k32, size = ctypes.windll.kernel32, ctypes.c_uint32(0)
    k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
    buf = ctypes.create_string_buffer(size.value or 1)
    if not k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
        return None
    n = at = 0
    while at + 8 <= size.value:
        step = int.from_bytes(buf.raw[at + 4:at + 8], "little")
        if not step:
            break
        n, at = n + 1, at + step
    return n or None


def _reg_text(key, name):
    import winreg
    try:
        return str(winreg.QueryValueEx(key, name)[0])
    except OSError:
        return ""


def hardware_fast():
    """What hardware() returns, read from the registry in a few milliseconds instead of
    asking PowerShell for seconds. None if something is missing there."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = " ".join(winreg.QueryValueEx(k, "ProcessorNameString")[0].split())
            mhz = winreg.QueryValueEx(k, "~MHz")[0]
        gpus = []
        for name, driver in _graphics_cards():
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class" + "\\" + driver) as k:
                gpus.append({"name": name, "driver": _reg_text(k, "DriverVersion"), "date": _iso_date(_reg_text(k, "DriverDate"))})
        if not cpu or not gpus:
            return None
        cores = _physical_cores()
    except (ImportError, OSError, AttributeError):
        return None
    parts = [cpu, f"{cores}C / {os.cpu_count()}T" if cores else f"{os.cpu_count()}T", f"{mhz / 1000:.1f} GHz"]
    return {"cpu": "  ·  ".join(parts), "gpus": gpus}


def hardware():
    """CPU string and GPU list (name/driver/date), via one CIM query.
    Best-effort: returns a dict with empty parts if the query fails."""
    info = {"cpu": "", "gpus": []}
    try:
        d = json.loads(_ps(_HW_PS))
    except Exception:
        return info
    name = (d.get("cpu") or "").strip()
    cores, mhz = d.get("cores"), d.get("mhz")
    threads = d.get("threads") or os.cpu_count()
    parts = [name] if name else []
    if cores and threads:
        parts.append(f"{cores}C / {threads}T")
    elif threads:
        parts.append(f"{threads}T")
    if mhz:
        parts.append(f"{mhz / 1000:.1f} GHz")
    info["cpu"] = "  ·  ".join(parts)
    gpus = d.get("gpus") or []
    if isinstance(gpus, dict):
        gpus = [gpus]
    for g in gpus:
        info["gpus"].append({"name": (g.get("name") or "").strip(),
                             "driver": (g.get("driver") or "").strip(),
                             "date": (g.get("date") or "").strip()})
    return info


def uptime():
    k32 = ctypes.windll.kernel32
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    s = k32.GetTickCount64() // 1000
    return s // 86400, s % 86400 // 3600, s % 3600 // 60


# Drive enumeration via GetLogicalDrives + GetDriveTypeW. Every drive is then asked for
# its size in a thread of its own, so an empty card reader, a disk that is still spinning
# up or a disconnected network drive can't hold up the others.
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
_SEM_FAILCRITICALERRORS = 0x0001


def _drive_letters(types=(DRIVE_FIXED,)):
    k32 = ctypes.windll.kernel32
    try:
        mask = k32.GetLogicalDrives()
    except Exception:
        return []
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << i):
            root = f"{letter}:\\"
            try:
                if k32.GetDriveTypeW(root) in types:
                    out.append(root)
            except Exception:
                pass
    return out


_drive_probes = {}      # root -> thread still waiting for an answer


def drives(include_network=True, timeout=3):
    """Drives that are ready, as (root, used, total). A drive that doesn't answer within
    `timeout` seconds is left out, and isn't asked again while the old request hangs."""
    types = (DRIVE_FIXED, DRIVE_REMOVABLE) + ((DRIVE_REMOTE,) if include_network else ())
    found = {}

    def probe(root):
        try:
            # per thread: no "please insert a disk" popup from an empty card reader
            ctypes.windll.kernel32.SetThreadErrorMode(_SEM_FAILCRITICALERRORS, None)
        except Exception:
            pass
        try:
            u = shutil.disk_usage(root)
            found[root] = (root, u.used, u.total)
        except OSError:
            pass

    roots, started = _drive_letters(types), []
    for root in roots:
        old = _drive_probes.get(root)
        if old is not None and old.is_alive():
            continue
        # plain daemon threads: a pool would make the app wait for a hung drive on exit
        th = _drive_probes[root] = threading.Thread(target=probe, args=(root,), daemon=True)
        th.start()
        started.append(th)
    deadline = time.monotonic() + timeout
    for th in started:
        th.join(max(0.0, deadline - time.monotonic()))
    return [found[root] for root in roots if root in found]


# ── sort ──
CATEGORIES = {
    "c_img":  {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".svg", ".ico"},
    "c_vid":  {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm"},
    "c_mus":  {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "c_doc":  {".pdf", ".doc", ".docx", ".txt", ".odt", ".rtf", ".md"},
    "c_tab":  {".xls", ".xlsx", ".csv", ".ods"},
    "c_ppt":  {".ppt", ".pptx", ".odp"},
    "c_zip":  {".zip", ".rar", ".7z", ".tar", ".gz"},
    "c_exe":  {".exe", ".msi", ".bat", ".cmd"},
    "c_code": {".py", ".js", ".html", ".css", ".json", ".java", ".c", ".cpp"},
}
# unfinished downloads — never move a file that is still being written
_PARTIAL_EXT = {".crdownload", ".part", ".partial", ".download", ".tmp", ".!ut", ".opdownload"}
# well-known system files, skipped by name too (works even where file attributes aren't readable)
_SKIP_NAMES = {"desktop.ini", "thumbs.db"}
_FILE_ATTRIBUTE_HIDDEN = 0x2
_FILE_ATTRIBUTE_SYSTEM = 0x4


def _is_hidden_or_system(path):
    try:
        attrs = path.stat().st_file_attributes
        return bool(attrs & (_FILE_ATTRIBUTE_HIDDEN | _FILE_ATTRIBUTE_SYSTEM))
    except (OSError, AttributeError):
        return False


_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_NAME_SURROGATE = 0x20000000         # tag bit: "this entry stands for another place"


def _is_reparse_point(path):
    """True for a folder that is really a link to another place: junctions (mklink /J),
    symlinks, mounted volumes. OneDrive marks its ordinary folders as reparse points too,
    but without the name-surrogate bit — those are real folders and must not be skipped."""
    path = Path(path)
    if path.is_symlink() or getattr(os.path, "isjunction", lambda p: False)(path):
        return True
    try:
        st = path.lstat()
        if not st.st_file_attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            return False
        return bool(st.st_reparse_tag & _NAME_SURROGATE)
    except (OSError, AttributeError):
        return False


def _walk(folder):
    """os.walk that never leaves `folder`: os.walk alone follows junctions on Python < 3.12."""
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not _is_reparse_point(os.path.join(root, d))]
        yield root, dirs, files


def _self_path():
    try:
        return os.path.normcase(os.path.abspath(sys.executable))
    except Exception:
        return ""


def _cat_of(suffix):
    return next((c for c, exts in CATEGORIES.items() if suffix in exts), "c_other")


def sort_plan(folder, name_of, aliases=None):
    """Build a move plan: (file, target_dir). Skips hidden/system files, unfinished
    downloads and the running program. `aliases` maps a category key to names it may
    already have on disk (any language), so existing category folders are reused."""
    aliases = aliases or {}
    plan, self_path = [], _self_path()
    for f in folder.iterdir():
        if not f.is_file() or f.is_symlink():
            continue
        if f.suffix.lower() in _PARTIAL_EXT or f.name.lower() in _SKIP_NAMES:
            continue
        if _is_hidden_or_system(f):
            continue
        if self_path and os.path.normcase(os.path.abspath(str(f))) == self_path:
            continue
        cat = _cat_of(f.suffix.lower())
        target_name = name_of(cat)
        # the current language's folder wins; only when it doesn't exist yet, reuse one
        # that is already there under another language's name
        if not (folder / target_name).is_dir():
            target_name = next((a for a in aliases.get(cat, ()) if (folder / a).is_dir()), target_name)
        plan.append((f, folder / target_name))
    return plan


def apply_sort(plan):
    moved, errors = 0, []
    for f, target in plan:
        try:
            target.mkdir(exist_ok=True)
            dest, i = target / f.name, 1
            while dest.exists():
                dest = target / f"{f.stem} ({i}){f.suffix}"
                i += 1
            shutil.move(str(f), str(dest))
            moved += 1
        except Exception as e:
            errors.append(f"{f.name}: {e}")
    return moved, errors


# ── files ──
# Long jobs take an optional `cancel` (threading.Event) and raise jobs.Cancelled soon after
# it is set.
def file_hash(path, cancel=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(1 << 20):
            check_cancel(cancel)
            h.update(block)
    return h.hexdigest()


def find_duplicates(folder, progress, cancel=None):
    """Group identical files by content. Each group is (size, [(path, mtime), ...])
    sorted oldest-first. Symlinks are skipped; hardlinks (same device+inode) are
    counted once — deleting them frees no space."""
    by_size = defaultdict(list)
    seen_inodes = set()
    for root, _, files in _walk(folder):
        for name in files:
            check_cancel(cancel)
            p = Path(root) / name
            try:
                if p.is_symlink():
                    continue
                st = p.stat()
                if st.st_size <= 0:
                    continue
                ident = (st.st_dev, st.st_ino)
                if st.st_ino and ident in seen_inodes:   # a hardlink to one already seen
                    continue
                if st.st_ino:
                    seen_inodes.add(ident)
                by_size[st.st_size].append((p, st.st_mtime))
            except OSError:
                pass
    candidates = [(p, m, s) for s, g in by_size.items() if len(g) > 1 for (p, m) in g]
    total = len(candidates) or 1
    by_hash = defaultdict(list)
    for i, (p, mtime, size) in enumerate(candidates, 1):
        check_cancel(cancel)
        progress(i / total)
        try:
            by_hash[(size, file_hash(p, cancel))].append((p, mtime))
        except OSError:
            pass
    groups = []
    for (size, _), members in by_hash.items():
        if len(members) > 1:
            members.sort(key=lambda pm: pm[1])            # oldest first
            groups.append((size, members))
    return sorted(groups, key=lambda x: -x[0])


class _SHFILEOP(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_void_p),
                ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_void_p)]

# FOF flags: ALLOWUNDO(0x40) NOCONFIRMATION(0x10) SILENT(0x4) NOERRORUI(0x400)
# WANTNUKEWARNING(0x4000): when a target can't go to the Recycle Bin (USB stick,
# network drive), Windows warns before deleting permanently instead of doing it silently.
_FOF_FLAGS = 0x40 | 0x10 | 0x4 | 0x400 | 0x4000


_CANCELLED = (1223, 0x75)      # ERROR_CANCELLED, DE_OPCANCELLED


class RecycleError(OSError):
    """SHFileOperation failed; .code is the Windows error code."""

    def __init__(self, code):
        super().__init__(f"SHFileOperation {code}")
        self.code = code


def to_recycle_bin(paths):
    """Move paths to the Recycle Bin. Uses abspath (not resolve) so a symlink/junction
    is removed instead of its target. Returns (how many are gone, cancelled) — answering
    "no" to Windows' own warning is not an error. Raises RecycleError otherwise."""
    paths = [os.path.abspath(str(p)) for p in paths if p]
    if not paths:
        return 0, False
    buf = ctypes.create_unicode_buffer("\0".join(paths) + "\0\0")
    op = _SHFILEOP(wFunc=3, pFrom=ctypes.addressof(buf), fFlags=_FOF_FLAGS)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    cancelled = code in _CANCELLED or bool(op.fAnyOperationsAborted)
    if code and not cancelled:
        raise RecycleError(code)
    return sum(not os.path.lexists(p) for p in paths), cancelled


def biggest(folder, top, cancel=None):
    heap = []
    for root, _, files in _walk(folder):
        for name in files:
            check_cancel(cancel)
            p = os.path.join(root, name)
            try:
                s = os.path.getsize(p)
            except OSError:
                continue
            if len(heap) < top:
                heapq.heappush(heap, (s, p))
            elif s > heap[0][0]:
                heapq.heapreplace(heap, (s, p))
    return sorted(heap, reverse=True)


class FolderSizes:
    """The size of every folder below a start folder, down to DEPTH levels; what lies deeper
    is counted in the level above it. So the list can be opened level by level without
    looking at the disk again."""
    DEPTH = 6

    def __init__(self, root):
        self.root = os.path.abspath(str(root))
        self.sizes, self.files, self.children, self.unread = {}, {}, {}, 0

    def scan(self, progress=None, cancel=None):
        """Read the disk. progress(number of files, bytes so far)."""
        self.sizes[self.root] = self.files[self.root] = 0
        todo, count, total = [(self.root, [self.root])], 0, 0
        while todo:
            check_cancel(cancel)
            path, above = todo.pop()       # above: the folders on the list this one counts for
            try:
                entries = os.scandir(path)
            except OSError:
                self.unread += 1
                continue
            size = 0
            with entries:
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if _is_link_entry(e):
                                continue
                            listed = above
                            if len(above) <= self.DEPTH and path == above[-1]:
                                self.sizes[e.path] = self.files[e.path] = 0
                                self.children.setdefault(path, []).append(e.path)
                                listed = [*above, e.path]
                            todo.append((e.path, listed))
                        elif not e.is_symlink():
                            size += e.stat(follow_symlinks=False).st_size
                            count += 1
                    except OSError:
                        self.unread += 1
            total += size
            for folder in above:
                self.sizes[folder] += size
            if path == above[-1]:
                self.files[path] += size
            if progress:
                progress(count, total)
        return self

    def level(self, folder):
        """What is in this folder: (total, [(path, size)] biggest first, size of the files
        that lie directly in it)."""
        subs = sorted(((p, self.sizes[p]) for p in self.children.get(folder, ())), key=lambda x: (-x[1], x[0].lower()))
        return self.sizes[folder], subs, self.files[folder]

    def can_open(self, folder):
        return bool(self.children.get(folder))


def _is_link_entry(entry):
    """_is_reparse_point() for a scandir entry; Windows already sent its attributes."""
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(st.st_file_attributes & _FILE_ATTRIBUTE_REPARSE_POINT and st.st_reparse_tag & _NAME_SURROGATE)
    except AttributeError:
        return entry.is_symlink()


def hashes(path, cancel=None):
    hs = {name: hashlib.new(name) for name in ("md5", "sha1", "sha256")}
    with open(path, "rb") as fh:
        while block := fh.read(1 << 20):
            check_cancel(cancel)
            for h in hs.values():
                h.update(block)
    return {name: h.hexdigest() for name, h in hs.items()}


# ── network ──
SPEED_URLS = ["https://speed.cloudflare.com/__down?bytes=25000000",
              "https://proof.ovh.net/files/10Mb.dat",
              "http://speedtest.tele2.net/10MB.zip"]


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]


def public_ip():
    req = urllib.request.Request("https://api.ipify.org", headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=5).read().decode()


def ping(host):
    host = (host or "").strip()
    if not host or host.startswith("-"):     # no flags; "-t" would ping forever
        raise ValueError("invalid")
    r = subprocess.run(["ping", "-n", "4", host], capture_output=True, text=True, encoding="oem",
                       errors="replace", creationflags=CREATE_NO_WINDOW, timeout=30)
    return (r.stdout or r.stderr).strip()


def valid_host(host):
    """True if this can be a host name or IP address (no spaces, no command-line flags)."""
    host = (host or "").strip()
    return bool(re.fullmatch(r"[^\s/\\]{1,253}", host)) and not host.startswith("-")


def parse_port(text):
    """The port as a number, or None if it isn't one between 1 and 65535."""
    text = str(text).strip()
    return int(text) if text.isascii() and text.isdigit() and 0 < int(text) < 65536 else None


def port_open(host, port):
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex((host, port)) == 0


def speedtest(cancel=None):
    error = None
    for url in SPEED_URLS:
        check_cancel(cancel)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                total, t0 = 0, None
                while chunk := r.read(1 << 16):
                    check_cancel(cancel)
                    if t0 is None:
                        t0 = time.perf_counter()    # start timing at the first byte
                    total += len(chunk)
            secs = (time.perf_counter() - t0) if t0 is not None else 0
            if secs <= 0 or total <= 0:
                raise RuntimeError("no data")
            return total * 8 / secs / 1e6, total, secs
        except Cancelled:
            raise
        except Exception as e:
            error = e
    raise error if error else RuntimeError("speedtest failed")


# ── cleanup ──
_VCS_DIRS = {".git", ".svn", ".hg"}


def _is_protected_dir(path):
    """Folders cleanup must never look into: repositories (.git needs its empty folders),
    other dot-folders, hidden/system folders, and links to another place."""
    return path.name.startswith(".") or _is_reparse_point(path) or _is_hidden_or_system(path)


def empty_folders(folder):
    """All empty folders under `folder`: a folder counts as empty when it holds no files
    and every subfolder is itself empty (so a/b/c all-empty is reported whole). Protected
    and unreadable folders are never entered and count as content, so their parents are
    kept as well."""
    folder = Path(folder)
    if any(part.lower() in _VCS_DIRS for part in folder.parts):
        return []                                  # someone picked the inside of a repository
    seen = []                                      # (path, subfolder names, has other content)
    for root, dirs, files in os.walk(folder):
        r = Path(root)
        keep = [d for d in dirs if not _is_protected_dir(r / d)]
        seen.append((r, keep, bool(files) or len(keep) < len(dirs)))
        dirs[:] = keep
    empty = set()
    for r, subs, has_content in reversed(seen):    # children come after their parent
        if r != folder and not has_content and all((r / d) in empty for d in subs):
            empty.add(r)
    # deepest first, so a parent is removed only after its children
    return sorted(empty, key=lambda p: len(p.parts), reverse=True)


def remove_folders(folders):
    n = 0
    for f in sorted(folders, key=lambda p: len(Path(p).parts), reverse=True):
        try:
            os.rmdir(_long(f))
            n += 1
        except OSError:
            pass
    return n


def temp_dir():
    """The user's temp folder. Never the home folder, whatever is missing: everything in here
    may be deleted."""
    for name in ("TEMP", "TMP"):
        if value := os.environ.get(name):
            return Path(value)
    if local := os.environ.get("LOCALAPPDATA"):
        return Path(local) / "Temp"
    return Path(tempfile.gettempdir())


def _personal_folders():
    """Folders that are certainly no temp folder: the user's own ones and those of Windows."""
    found = [HOME, *(HOME / n for n in ("Documents", "Desktop", "Downloads", "Pictures", "Music", "Videos", "OneDrive"))]
    found += [os.environ[n] for n in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial", "APPDATA", "LOCALAPPDATA",
                                      "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "SystemRoot") if os.environ.get(n)]
    try:                                   # where they really are, e.g. moved to OneDrive
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                value = winreg.EnumValue(k, i)[1]
                if isinstance(value, str) and value:
                    found.append(os.path.expandvars(value))
    except (ImportError, OSError):
        pass
    return found


def _real(path):
    """Where a path really is, without links, in one spelling."""
    return os.path.normcase(os.path.realpath(path))


def _within(path, folder):
    """True for the folder itself and everything below it (both in the same spelling)."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _inside_check(root):
    """A function that tells whether a file still lies in root: below it, and no folder on the
    way has been exchanged for a link since the scan."""
    def spelled(path):
        return os.path.normcase(os.path.abspath(path))
    root = spelled(root)
    known = {root: True}

    def real_folder(folder):
        if folder not in known:
            known[folder] = _within(folder, root) and real_folder(os.path.dirname(folder)) and \
                not _is_reparse_point(_long(folder))
        return known[folder]
    return lambda path: real_folder(os.path.dirname(spelled(path)))


def is_safe_temp(path):
    """False for a drive, the home folder, Windows, Documents, Desktop, … and everything above
    them: TEMP can point anywhere, and then cleaning up would delete the user's own files."""
    if not str(path).strip() or not os.path.isabs(path):
        return False
    real = _real(path)
    if os.path.dirname(real) == real or any(_within(_real(p), real) for p in _personal_folders()):
        return False
    windows = os.environ.get("SystemRoot")
    return not windows or not _within(real, _real(windows)) or _within(real, _real(os.path.join(windows, "Temp")))


class UnsafeTemp(RuntimeError):
    """The temp folder isn't one; str(error) is the folder."""


def _safe_temp():
    root = temp_dir()
    if not is_safe_temp(root):
        raise UnsafeTemp(str(root))
    return root


# how old a temp file must be, in hours; "all" takes the new ones as well
TEMP_AGES = {"1h": 1, "24h": 24, "7d": 7 * 24, "30d": 30 * 24, "all": 0}
_DAY = 86400
# what this or another Multitool may still be using, and for how long that is assumed:
# unpacked programs, the files of an open sandbox, the batch of a running update or uninstall
_IN_USE_FOR = {"_MEI": _DAY, "l53s_sandbox_": _DAY, "l53s_update.bat": 3600, "l53s_uninstall.bat": 3600}


def _cutoff(age):
    hours = TEMP_AGES[age]
    return time.time() - hours * 3600 if hours else float("inf")


def _long(path):
    """The spelling in which Windows also accepts paths of more than 260 characters."""
    path = str(path)
    if os.name != "nt" or len(path) < 240 or path.startswith("\\\\?\\"):
        return path
    path = os.path.abspath(path)
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


def _walk_temp(root, cancel=None):
    """The temp folder and everything below it as (folder, its time, [(path, stat)] of the
    files, [subfolders], whether something was left out). Left out are links to other places
    and what is protected by _IN_USE_FOR."""
    now, own = time.time(), _real(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else None

    def used(name, st):
        return any(name.startswith(n) and st.st_mtime > now - age for n, age in _IN_USE_FOR.items())
    todo = [(str(root), 0.0)]
    while todo:
        folder, changed = todo.pop()
        check_cancel(cancel)
        files, subs, skipped = [], [], False
        try:
            with os.scandir(_long(folder)) as entries:
                for e in entries:
                    try:
                        path, st = os.path.join(folder, e.name), e.stat(follow_symlinks=False)
                        folder_here = e.is_dir(follow_symlinks=False)
                        link = _is_reparse_point(path) if folder_here else _is_link_entry(e) and e.is_dir()
                        if used(e.name, st) or link:           # (a link to a single file is a file)
                            skipped = True
                        elif not folder_here:
                            files.append((Path(path), st))
                        elif own and e.name.startswith("_MEI") and _real(path) == own:
                            skipped = True
                        else:
                            subs.append((path, st.st_mtime))
                    except OSError:
                        skipped = True
        except OSError:
            skipped = True
        todo += subs
        yield folder, changed, files, [path for path, _ in subs], skipped


def old_temp_files(age="24h", cancel=None):
    """The temp files older than `age` (a key of TEMP_AGES) as [(path, size)]."""
    cutoff = _cutoff(age)
    return [(p, st.st_size) for _, _, files, _, _ in _walk_temp(_safe_temp(), cancel)
            for p, st in files if st.st_mtime < cutoff]


def old_empty_folders(age="24h", emptied=(), cancel=None):
    """Folders in the temp folder that hold no file at all, deepest first: those older than
    `age` and those in `emptied`. A folder with something left out in it isn't empty."""
    root, cutoff, emptied, gone = str(_safe_temp()), _cutoff(age), {str(f) for f in emptied}, {}
    found = [f for f in _walk_temp(root, cancel) if f[0] != root]
    for folder, changed, files, subs, skipped in reversed(found):          # children come after their parent
        if not files and not skipped and all(s in gone for s in subs) and \
                (folder in emptied or changed < cutoff) and not _is_protected_dir(Path(folder)):
            gone[folder] = True
    return [Path(f) for f in sorted(gone, key=lambda f: -f.count(os.sep))]


@dataclass
class Deleted:
    """What delete_files() has done. left: [(path, size, "in_use" | "denied" | "other")] that
    couldn't be deleted; rest: [(path, size)] that weren't tried any more after a cancel."""
    freed: int = 0
    deleted: int = 0
    left: list = field(default_factory=list)
    rest: list = field(default_factory=list)
    folders: int = 0
    users: list = field(default_factory=list)          # programs that hold the files in use


_ACCESS_DENIED, _IN_USE = 5, (32, 33)
_RETRY_WAIT, _RETRIES = 0.15, 2


def _why(error):
    code = getattr(error, "winerror", None)
    if code is None:
        code = {errno.EACCES: 5, errno.EPERM: 5, errno.EBUSY: 32}.get(error.errno)
    return "in_use" if code in _IN_USE else "denied" if code == _ACCESS_DENIED else "other"


def _unlink(path):
    """Delete one file or link. A read-only file isn't locked: Windows just wants to be asked
    twice. Returns None or the reason why it is still there; missing files raise."""
    name = _long(path)
    try:
        return os.unlink(name)
    except FileNotFoundError:
        raise
    except OSError as e:
        reason = _why(e)
        # not for links: chmod would change the file they point to
        if reason != "denied" or os.path.islink(name):
            return reason
    try:
        mode = os.stat(name).st_mode
        if mode & stat.S_IWRITE:
            return "denied"
        os.chmod(name, stat.S_IWRITE)
        try:
            return os.unlink(name)
        except OSError as e:
            os.chmod(name, mode)
            return _why(e)
    except FileNotFoundError:
        raise
    except OSError:
        return "denied"


def delete_files(files, progress=None, cancel=None):
    """Delete temp files for good: [(path, size)] → Deleted. progress(done, total) is called
    for each. Nothing outside the temp folder is touched. A cancel stops it and returns what
    was done so far."""
    inside, result, files = _inside_check(_safe_temp()), Deleted(), list(files)

    def one(path, size):
        try:
            reason = _unlink(path) if inside(path) else "other"
        except FileNotFoundError:
            return None                    # somebody else was faster
        if reason is None:
            result.deleted += 1
            result.freed += size
        return reason

    def stopped():
        return cancel is not None and cancel.is_set()
    busy = []
    for i, (path, size) in enumerate(files):
        if stopped():
            result.rest = files[i:]
            break
        reason = one(path, size)
        if reason == "in_use":
            busy.append((path, size))
        elif reason:
            result.left.append((path, size, reason))
        if progress:
            progress(i + 1, len(files))
    # virus scanners and the search index hold a file only for a moment
    for _ in range(_RETRIES):
        if not busy or stopped():
            break
        time.sleep(_RETRY_WAIT)
        again, busy = busy, []
        for path, size in again:
            reason = one(path, size)
            if reason == "in_use":
                busy.append((path, size))
            elif reason:
                result.left.append((path, size, reason))
    result.left += [(path, size, "in_use") for path, size in busy]
    result.left.sort(key=lambda f: -f[1])
    return result


def clean_temp(files, age, progress=None, cancel=None):
    """Delete the files, then the folders that are empty now or have been for long, and find
    out who holds the rest."""
    root = str(_safe_temp())
    result = delete_files(files, progress, cancel)
    if cancel is not None and cancel.is_set():
        return result
    left, emptied = {str(p) for p, _, _ in result.left}, set()
    for path, _ in files:
        if str(path) not in left:
            folder = os.path.dirname(str(path))
            while len(folder) > len(root) and folder not in emptied:
                emptied.add(folder)
                folder = os.path.dirname(folder)
    result.folders = remove_folders(old_empty_folders(age, emptied))
    # a program or library that is running is "denied" as well; that has nothing to do with rights
    for i, (path, size, reason) in enumerate(result.left):
        if reason == "denied" and i < 50 and file_users([path]):
            result.left[i] = (path, size, "in_use")
    result.users = file_users([p for p, _, reason in result.left if reason == "in_use"])
    return result


class _RM_PROCESS(ctypes.Structure):
    _fields_ = [("pid", ctypes.c_uint32), ("start", ctypes.c_uint32 * 2), ("name", ctypes.c_wchar * 256),
                ("service", ctypes.c_wchar * 64), ("type", ctypes.c_int), ("status", ctypes.c_uint32),
                ("session", ctypes.c_uint32), ("restartable", ctypes.c_int)]


def file_users(paths):
    """Names of the programs that have these files open, from Windows' Restart Manager (at most
    500 files). It is only asked, never told to close anything. [] if it doesn't know."""
    paths = [str(p) for p in paths][:500]
    if not paths:
        return []
    try:
        rm = ctypes.WinDLL("rstrtmgr")
        session, key = ctypes.c_uint32(), ctypes.create_unicode_buffer(33)
        if rm.RmStartSession(ctypes.byref(session), 0, key):
            return []
        try:
            names = (ctypes.c_wchar_p * len(paths))(*paths)
            if rm.RmRegisterResources(session, len(paths), names, 0, None, 0, None):
                return []
            needed, reasons, count = ctypes.c_uint(), ctypes.c_uint32(), ctypes.c_uint(16)
            for _ in range(5):             # programs may start between two calls
                found = (_RM_PROCESS * count.value)()
                code = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), found, ctypes.byref(reasons))
                if code != 234:            # ERROR_MORE_DATA
                    break
                count = ctypes.c_uint(needed.value + 4)
            if code:
                return []
            return sorted({p.name or p.service or f"PID {p.pid}" for p in found[:count.value]}, key=str.lower)
        finally:
            rm.RmEndSession(session)
    except (AttributeError, OSError):
        return []


def delete_at_restart(files):
    """Have Windows delete these files while it starts (needs administrator rights). Only
    files older than a day: a newer one may belong to an installation that goes on after the
    restart. Returns (marked, refused by Windows, too new)."""
    inside = _inside_check(_safe_temp())
    move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
    done = failed = young = 0
    for path, _ in files:
        try:
            if os.lstat(_long(path)).st_mtime > time.time() - _DAY:
                young += 1
            elif inside(path) and move(_long(path), None, 4):   # DELAY_UNTIL_REBOOT
                done += 1
            else:
                failed += 1
        except OSError:
            failed += 1
    return done, failed, young


# ── notes ──
NOTES_FILE = data_file("multitool_notes.json")


def load_notes():
    try:
        data = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    notes = []
    for n in data:
        if not isinstance(n, dict):
            continue
        name, path = n.get("name"), n.get("path")
        if isinstance(name, str) and isinstance(path, str) and name and path:
            n["note"] = str(n.get("note") or "")        # tolerate null/missing notes
            notes.append(n)
    return notes


def save_notes(notes):
    atomic_write(NOTES_FILE, json.dumps(notes, ensure_ascii=False, indent=2))


# ── backup / restore ──
# Everything the tool stores lives flat in one folder (DATA_DIR = %APPDATA%\l53s):
# notes, settings, language and anything added in future versions. A backup simply
# zips that folder; a restore unzips it back — so new data is covered automatically.
BACKUP_MARK = "l53s-multitool-backup"
_MANIFEST = "l53s-backup.json"
TOOL_SETTINGS_NAME = tool_settings_name(TOOL_NAME)


def backup_targets():
    """All files the tool currently stores (flat list under DATA_DIR)."""
    if not DATA_DIR.exists():
        return []
    return [f for f in sorted(DATA_DIR.iterdir()) if f.is_file()]


def make_backup(dest_dir):
    """Zip all l53s data into dest_dir and return the backup file path."""
    files = backup_targets()
    if not files:
        raise RuntimeError("no-data")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M")
    out = dest / f"{BACKUP_MARK}-{stamp}.zip"
    n = 1
    while out.exists():
        out = dest / f"{BACKUP_MARK}-{stamp}-{n}.zip"
        n += 1
    manifest = {"tool": "l53s-multitool",
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "files": [f.name for f in files]}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(_MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        for f in files:
            z.write(f, f.name)          # stored by bare name → flat, portable
    return out


def _has_legacy_keys(zf):
    try:
        data = json.loads(zf.read(SHARED_SETTINGS))
    except (KeyError, ValueError):
        return False
    return isinstance(data, dict) and any(key in data for key in LEGACY_KEYS)


def restore_backup(zip_path):
    """Restore a backup zip into DATA_DIR. Returns how many files were restored.
    Only flat, path-free entries are extracted (protects against zip traversal)."""
    try:
        zf = zipfile.ZipFile(Path(zip_path))
    except Exception:
        raise RuntimeError("bad")
    with zf:
        names = zf.namelist()
        if _MANIFEST not in names:
            raise RuntimeError("bad")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # a backup of an older version (favorites/shortcuts in the shared settings.json):
        # drop the newer file, so loading takes them over instead of ignoring them
        if TOOL_SETTINGS_NAME not in names and _has_legacy_keys(zf):
            silent_unlink(DATA_DIR / TOOL_SETTINGS_NAME)
        count = 0
        for name in names:
            if name == _MANIFEST:
                continue
            base = os.path.basename(name)
            if not base or name != base:     # reject folders / any path or ".."
                continue
            (DATA_DIR / base).write_bytes(zf.read(name))
            count += 1
    if count == 0:
        raise RuntimeError("bad")
    return count


def open_in_explorer(path):
    p = Path(path)
    if p.is_dir():
        subprocess.Popen(["explorer", str(p)])
    else:
        subprocess.Popen(["explorer", "/select,", str(p)])


# ── live sensors: temperatures (best-effort on Windows) ──
_SENSOR_PS = r"""
$ctemp = $null
try {
  $z = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object -First 1
  if ($z) { $ctemp = [math]::Round($z.CurrentTemperature / 10 - 273.15, 1) }
} catch {}
$disks = @(Get-PhysicalDisk -ErrorAction SilentlyContinue | ForEach-Object {
  $t = $null
  try { $t = ($_ | Get-StorageReliabilityCounter -ErrorAction Stop).Temperature } catch {}
  [ordered]@{ name = $_.FriendlyName; temp = $t }
})
[ordered]@{ cpu_temp = $ctemp; disks = $disks } | ConvertTo-Json -Depth 4 -Compress
"""


def _nvidia_temps():
    """GPU name + temperature via nvidia-smi (ships with the NVIDIA driver). [] if absent."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,temperature.gpu",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, creationflags=CREATE_NO_WINDOW, timeout=8)
        gpus = []
        for line in (out.stdout or "").strip().splitlines():
            if "," in line:
                name, temp = line.rsplit(",", 1)
                try:
                    gpus.append({"name": name.strip(), "temp": float(temp.strip())})
                except ValueError:
                    pass
        return gpus
    except Exception:
        return []


def sensors():
    """Temperatures only (CPU/GPU/disk), best-effort. CPU load is read separately via
    cpu_load() so it can update often without this slower PowerShell query."""
    info = {"cpu_temp": None, "gpus": [], "disks": []}
    try:
        d = json.loads(_ps(_SENSOR_PS))
        ct = d.get("cpu_temp")
        if isinstance(ct, (int, float)) and 0 < ct < 150:
            info["cpu_temp"] = ct
        disks = d.get("disks") or []
        if isinstance(disks, dict):
            disks = [disks]
        for dk in disks:
            t = dk.get("temp")
            if isinstance(t, (int, float)) and t > 0:
                info["disks"].append({"name": (dk.get("name") or "disk").strip(), "temp": float(t)})
    except Exception:
        pass
    info["gpus"] = _nvidia_temps()
    return info


# ── Windows autostart (HKCU Run key) ──
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_NAME = "l53s Multitool"


def _pythonw():
    """pythonw.exe next to python.exe when running from source, so a relaunched /
    autostarted copy has no console window; falls back to the current interpreter."""
    exe = sys.executable
    try:
        if exe.lower().endswith("python.exe"):
            cand = Path(exe).with_name("pythonw.exe")
            if cand.exists():
                return str(cand)
    except Exception:
        pass
    return exe


def launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = str(Path(__file__).resolve().parent / "main.py")
    return f'"{_pythonw()}" "{script}"'


def autostart_enabled():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, _RUN_NAME)
        return True
    except Exception:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, _RUN_NAME, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, _RUN_NAME)
            except FileNotFoundError:
                pass


# ── uninstall ──
# A build drops this marker file in dist\, so uninstall knows that the folder was made for
# the Multitool and may go too — but only if nothing else is left in it.
_MULTITOOL_MARK = ".l53s-multitool"
_HELP_TXT = "Pin to Start for quick access.txt"
# Data files that belong only to the Multitool (notes, favorites, shortcuts, …). The shared
# files settings.json / language.txt may be used by other l53s tools, so they are kept.
_OWN_DATA_PREFIX = tool_slug(TOOL_NAME) + "_"


def _program_target():
    """What uninstall may delete on disk, as (kind, path):
      ('none', None)   — running from source: never delete any program files
      ('exe', path)    — a loose frozen exe
      ('folder', path) — an exe in a folder marked by .l53s-multitool"""
    if not getattr(sys, "frozen", False):
        return ("none", None)
    exe = Path(sys.executable)
    if (exe.parent / _MULTITOOL_MARK).exists():
        return ("folder", exe.parent)
    return ("exe", exe)


def _uninstall_plan():
    """Exactly what uninstall deletes: {"exe", "files", "folder"}, or None from source.
    `files` lists only files the Multitool itself put there; `folder` is set for a marked
    folder and is removed only if it is empty afterwards."""
    kind, path = _program_target()
    if kind == "none":
        return None
    exe = Path(sys.executable)
    names = [exe.name + ".sha256", exe.stem + "_new.exe", _HELP_TXT, _MULTITOOL_MARK]
    files = [exe] + [f for f in (exe.with_name(n) for n in names) if f.is_file()]
    return {"exe": exe, "files": files, "folder": path if kind == "folder" else None}


def _uninstall_batch(plan):
    """The batch that carries out the plan once this process has ended. It waits for the
    exe's lock to go away, deletes the listed files one by one and then tries a plain
    rmdir, which Windows refuses for a folder that still contains anything."""
    exe = _bat_escape(str(plan["exe"]))
    lines = ["@echo off", "chcp 65001 >nul", "ping 127.0.0.1 -n 3 >nul",
             "set tries=0",
             ":retry",
             f'del /f /q "{exe}" >nul 2>&1',
             f'if not exist "{exe}" goto gone',
             "set /a tries+=1",
             "if %tries% geq 20 goto gone",
             "ping 127.0.0.1 -n 2 >nul",
             "goto retry",
             ":gone"]
    lines += [f'del /f /q "{_bat_escape(str(f))}" >nul 2>&1' for f in plan["files"] if f != plan["exe"]]
    if plan["folder"]:
        lines.append(f'rmdir "{_bat_escape(str(plan["folder"]))}" >nul 2>&1')
    lines.append('del /f /q "%~f0"')
    return "\r\n".join(lines) + "\r\n"


def uninstall_info():
    """Describe what uninstall will remove, so the UI can show it first."""
    plan = _uninstall_plan()
    if plan is None:
        return {"kind": "none", "files": [], "folder": None}
    return {"kind": "folder" if plan["folder"] else "exe",
            "files": [str(f) for f in plan["files"]],
            "folder": str(plan["folder"]) if plan["folder"] else None}


def _own_data_files():
    if not DATA_DIR.exists():
        return []
    return [f for f in DATA_DIR.iterdir() if f.is_file() and f.name.lower().startswith(_OWN_DATA_PREFIX)]


def uninstall():
    """Remove the autostart entry, the Multitool's own data and — for a built exe — the
    program files from _uninstall_plan(). Shared l53s data (look, language), foreign files
    and the user's source code are never touched."""
    try:
        set_autostart(False)
    except Exception:
        pass
    for f in _own_data_files():
        silent_unlink(f)
    drop_legacy_keys(data_file(SHARED_SETTINGS))      # older versions: favorites/shortcuts in the shared settings.json
    try:
        if DATA_DIR.exists() and not any(DATA_DIR.iterdir()):
            DATA_DIR.rmdir()
    except OSError:
        pass

    plan = _uninstall_plan()
    if plan is None:
        return
    tmp = Path(os.environ.get("TEMP", os.environ.get("TMP", ".")))
    bat = tmp / "l53s_uninstall.bat"
    bat.write_bytes(_uninstall_batch(plan).encode("utf-8"))
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=CREATE_NO_WINDOW, cwd=str(tmp))


def _bat_escape(path):
    """Escape a filesystem path for safe use inside a .bat file (a literal % would
    otherwise be read as a variable)."""
    return path.replace("%", "%%")


# ── update check against GitHub releases ──
_REPO = "l53s/windows-multitool"


def _ver_tuple(s):
    """'v1.4' → (1, 4). Anything after the leading digits of a part is ignored, so a
    pre-release suffix never counts as a number: 'v1.5-rc2' → (1, 5)."""
    m = re.match(r"[vV]?(\d+(?:\.\d+)*)", str(s).strip())
    parts = [int(p) for p in m.group(1).split(".")] if m else [0]
    while len(parts) > 1 and parts[-1] == 0:    # 1.4.0 == 1.4, so trailing zeros don't matter
        parts.pop()
    return tuple(parts)


def _sha256_for(text, exe_name):
    """Pull a SHA256 (64 hex) for exe_name out of a checksums file or release body."""
    if not text:
        return None
    exe_l = (exe_name or "").lower()
    for line in text.lower().splitlines():
        if exe_l and exe_l in line:
            m = re.search(r"\b([a-f0-9]{64})\b", line)
            if m:
                return m.group(1)
    # a bare .sha256 sidecar is often just the hash on its own
    m = re.search(r"\b([a-f0-9]{64})\b", text.lower())
    return m.group(1) if m else None


def check_update(current):
    """Compare the installed version to the latest GitHub release.
    Returns {available, current, latest, url, exe_url, sha256} or {error:...}.
    sha256 is the published checksum for the .exe asset, if the release ships one."""
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{_REPO}/releases/latest",
            headers={"User-Agent": "l53s-multitool", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"error": str(e)}
    latest = data.get("tag_name", "") or ""
    assets = data.get("assets", []) or []
    exe_url = exe_name = None
    for a in assets:
        if (a.get("name", "") or "").lower().endswith(".exe"):
            exe_url, exe_name = a.get("browser_download_url"), a.get("name")
            break
    # find a published SHA256: a checksums asset first, else the release notes
    sha = None
    if exe_url:
        for a in assets:
            n = (a.get("name", "") or "").lower()
            if n.endswith(".sha256") or n in ("sha256sums", "sha256sums.txt", "checksums.txt"):
                try:
                    creq = urllib.request.Request(a.get("browser_download_url"),
                                                  headers={"User-Agent": "l53s-multitool"})
                    with urllib.request.urlopen(creq, timeout=10) as cr:
                        sha = _sha256_for(cr.read().decode("utf-8", "replace"), exe_name)
                except Exception:
                    sha = None
                if sha:
                    break
        if not sha:
            sha = _sha256_for(data.get("body", "") or "", exe_name)
    return {"available": _ver_tuple(latest) > _ver_tuple(current),
            "current": current, "latest": latest,
            "url": data.get("html_url", f"https://github.com/{_REPO}/releases/latest"),
            "exe_url": exe_url, "sha256": sha}


def do_update(exe_url, sha256=None):
    """Download a new .exe release asset, VERIFY its SHA256, then self-replace.
    Raises RuntimeError with a specific code on any problem, and never leaves a
    half-written or unverified file behind:
      no-exe / no-checksum / checksum-mismatch / no-permission / download-failed."""
    if not (getattr(sys, "frozen", False) and exe_url):
        raise RuntimeError("no-exe")
    if not sha256:
        raise RuntimeError("no-checksum")
    exe = Path(sys.executable)
    new = exe.with_name(exe.stem + "_new.exe")
    h = hashlib.sha256()
    try:
        req = urllib.request.Request(exe_url, headers={"User-Agent": "l53s-multitool"})
        with urllib.request.urlopen(req, timeout=180) as r, open(new, "wb") as f:
            for chunk in iter(lambda: r.read(65536), b""):
                h.update(chunk)
                f.write(chunk)
    except PermissionError:
        silent_unlink(new)
        raise RuntimeError("no-permission")
    except Exception:
        silent_unlink(new)
        raise RuntimeError("download-failed")
    if h.hexdigest().lower() != sha256.strip().lower():
        silent_unlink(new)
        raise RuntimeError("checksum-mismatch")
    # swap in a batch: retry the move until the old exe's lock is gone, then relaunch;
    # if it never frees up, keep the old exe and clean the download away.
    bat = Path(os.environ.get("TEMP", str(exe.parent))) / "l53s_update.bat"
    old, nw = _bat_escape(str(exe)), _bat_escape(str(new))
    bat.write_bytes((
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "ping 127.0.0.1 -n 3 >nul\r\n"
        "set tries=0\r\n"
        ":retry\r\n"
        f'move /y "{nw}" "{old}" >nul 2>&1\r\n'
        f'if not exist "{nw}" goto done\r\n'
        "set /a tries+=1\r\n"
        "if %tries% geq 20 goto giveup\r\n"
        "ping 127.0.0.1 -n 2 >nul\r\n"
        "goto retry\r\n"
        ":giveup\r\n"
        f'del /f /q "{nw}" >nul 2>&1\r\n'
        ":done\r\n"
        f'start "" "{old}"\r\n'
        'del /f /q "%~f0"\r\n').encode("utf-8"))
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=CREATE_NO_WINDOW, env=fresh_env())
    return True


def fresh_env():
    """The environment for a program that outlives this one. A one-file exe tells its child
    processes where it unpacked itself. A new Multitool started with these hints would look for
    its files in that folder, which is gone by then ("Failed to load Python DLL")."""
    own = getattr(sys, "_MEIPASS", None)
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("_PYI_", "_MEIPASS")) and not (own and v.startswith(own))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def silent_unlink(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


# ── web lookups ──
def ip_lookup(target):
    """Look up public info for an IP or hostname via ip-api.com (no key, http)."""
    target = (target or "").strip()
    if not target:
        raise ValueError("empty")
    fields = ("status,message,query,country,regionName,city,zip,lat,lon,"
              "timezone,isp,org,as,reverse,mobile,proxy,hosting")
    url = "http://ip-api.com/json/" + urllib.parse.quote(target, safe="") + "?fields=" + fields
    req = urllib.request.Request(url, headers={"User-Agent": "l53s-multitool"})
    data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode())
    if data.get("status") != "success":
        raise ValueError(data.get("message") or "lookup failed")
    return data


_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_V6_RE = re.compile(r"^\[([^\]]+)\]:(.+)$")


def _split_proxy(raw):
    """Split a proxy without scheme and 'user:pass@' into (host, rest-after-host parts)."""
    m = _V6_RE.match(raw)
    if m:                                               # [2001:db8::1]:8080
        try:
            ipaddress.IPv6Address(m.group(1))
        except ValueError:
            return None, []
        return m.group(1), m.group(2).split(":")
    host, *rest = raw.split(":")
    return (host if _HOST_RE.match(host) else None), rest


def parse_proxies(text):
    """Parse proxies out of pasted text or a file. Handles host:port, IP:port, [IPv6]:port,
    host:port:user, host:port:user:pass (the password may itself contain ':') and
    user:pass@host:port, with an optional scheme prefix. IPv6 hosts are returned without
    the brackets."""
    out, seen = [], set()
    for raw in re.split(r"[\s,;]+", (text or "").strip()):
        if not raw:
            continue
        scheme = "http"
        m = re.match(r"^(https?|socks5h?|socks4a?)://(.*)$", raw, re.I)
        if m:
            scheme, raw = m.group(1).lower(), m.group(2)
        user = pw = None
        if "@" in raw:
            creds, _, raw = raw.rpartition("@")
            if ":" in creds:
                user, _, pw = creds.partition(":")
            elif creds:
                user = creds
        host, rest = _split_proxy(raw)
        if not host or not rest or not rest[0].isdigit():
            continue
        p = int(rest[0])
        if not (0 < p < 65536):
            continue
        if user is None and len(rest) >= 2 and rest[1]:
            user, pw = rest[1], ":".join(rest[2:])      # host:port:user[:pass]
        key = (host.lower(), p, user)
        if key in seen:
            continue
        seen.add(key)
        out.append({"host": host, "port": p, "user": user, "pass": pw, "scheme": scheme})
    return out


def _proxy_addr(px):
    """host:port as it goes into a URL — an IPv6 address needs its brackets back."""
    host = f"[{px['host']}]" if ":" in px["host"] else px["host"]
    return f"{host}:{px['port']}"


def check_proxy(px, timeout=6):
    """Test one proxy by fetching our IP through it. Returns a result dict.
    The response must be a real IP address, so captive portals / HTML error pages
    that answer 200 are reported dead. HTTP/HTTPS (with or without auth) only."""
    scheme = (px.get("scheme") or "http").lower()
    label = _proxy_addr(px)
    if scheme.startswith("socks"):
        return {"proxy": label, "ok": False, "err": "socks_unsupported"}
    proxy_url = f"http://{label}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    opener.addheaders = [("User-Agent", "l53s-multitool")]
    if px.get("user"):
        tok = base64.b64encode(f"{px['user']}:{px.get('pass') or ''}".encode()).decode()
        opener.addheaders.append(("Proxy-Authorization", "Basic " + tok))
    t0 = time.time()
    try:
        body = opener.open("http://api.ipify.org", timeout=timeout).read().decode().strip()
    except Exception as e:
        return {"proxy": label, "ok": False, "err": type(e).__name__}
    try:
        ipaddress.ip_address(body)                      # a captive portal returns HTML, not an IP
    except ValueError:
        return {"proxy": label, "ok": False, "err": "bad_response"}
    return {"proxy": label, "ok": True, "ms": int((time.time() - t0) * 1000), "ip": body}


def check_proxies(proxies, timeout=6, workers=25, on_result=None, cancel=None):
    """Check many proxies in parallel. Calls on_result(done, total, result) per proxy."""
    results, total = [], len(proxies)
    if not total:
        return results
    ex = ThreadPoolExecutor(max_workers=min(workers, total))
    try:
        waiting = {ex.submit(check_proxy, px, timeout) for px in proxies}
        while waiting:
            done, waiting = wait(waiting, timeout=0.2, return_when=FIRST_COMPLETED)
            check_cancel(cancel)
            for fut in done:
                results.append(fut.result())
                if on_result:
                    on_result(len(results), total, results[-1])
    finally:
        # after a cancel: drop what hasn't started and don't wait for the checks under way
        ex.shutdown(wait=False, cancel_futures=True)
    return results


# ── phishing / scam link scanner ──
_SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "is.gd", "ow.ly", "buff.ly",
               "rebrand.ly", "cutt.ly", "rb.gy", "shorturl.at", "tiny.cc"}
_BRANDS = ("paypal", "amazon", "apple", "microsoft", "google", "netflix", "facebook",
           "instagram", "whatsapp", "sparkasse", "dkb", "steam", "discord", "coinbase",
           "binance", "ebay", "dhl", "telekom", "outlook", "office365")
# Real domains whose name contains the brand but isn't exactly the brand. paypal.com or
# amazon.co.uk need no entry (the name IS the brand). Every entry here prevents a false
# alarm that would otherwise happen — tests/test_core.py checks that for each of them.
_BRAND_ALLOW = {
    "paypal": {"paypalobjects.com", "paypal-community.com"},
    "amazon": {"amazonaws.com", "media-amazon.com", "ssl-images-amazon.com", "amazon-adsystem.com",
               "amazontrust.com"},
    "apple": {"cdn-apple.com", "apple-cloudkit.com"},
    "microsoft": {"microsoftonline.com", "microsoft365.com", "microsoftstream.com", "microsoftedge.com"},
    "outlook": {"live.com", "office.com", "office365.com"},          # outlook.live.com, …
    "google": {"googleapis.com", "googleusercontent.com", "googletagmanager.com", "google-analytics.com",
               "googlesyndication.com", "googleadservices.com", "googlevideo.com", "googleblog.com",
               "withgoogle.com", "googlemail.com", "googlesource.com"},
    "facebook": {"facebookmail.com"},
    "instagram": {"cdninstagram.com"},
    "steam": {"steampowered.com", "steamcommunity.com", "steamstatic.com", "steamusercontent.com",
              "steamcontent.com", "steamdb.info", "steamdeck.com"},
    "discord": {"discordapp.com", "discordapp.net", "discordstatus.com"},
    "ebay": {"ebayimg.com", "ebaystatic.com", "ebayinc.com", "ebaymotors.com", "ebay-kleinanzeigen.de"},
    "sparkasse": {"berliner-sparkasse.de", "sparkasse-koelnbonn.de", "sparkasse-hannover.de",
                  "sparkasse-nuernberg.de", "sparkasse-bremen.de", "sparkasse-muensterland-ost.de"},
    "dhl": {"dpdhl.com", "dhlparcel.nl"},
    "telekom": {"open-telekom-cloud.com"},
}
# Hundreds of independent savings banks use their town's name (sparkasse-dessau.de). Anyone
# can register such a name, so it is never "clean": it only gets the milder hint
# `brand_unverified` instead of `brand`. Names with typical phishing words get the full flag.
_BRAND_PATTERNS = {
    "sparkasse": re.compile(r"^(sparkasse-?[^.]+|[^.]+-sparkasse)\.de$"),
}
_PHISHING_WORDS = ("online", "service", "secure", "sicher", "tan", "app", "hilfe", "help", "info", "web",
                   "mobil", "freischalt", "aktualisier", "bestaetig", "bestätig", "sperr", "meine", "my",
                   "verif", "login", "konto", "update", "kunde", "support", "banking", "auth", "check",
                   "pruef", "prüf", "kontakt", "sms")
_PHISHING_WHOLE = {"de", "id"}         # only as a word of their own: "sparkasse-de", not "-dessau"
# ordinary words that merely contain a brand name; they are blanked out before searching
_BRAND_FALSE_FRIENDS = {
    "apple": ("pineapple", "grapple", "snapple", "dapple", "applebee", "applesauce", "appleton"),
    "steam": ("steamboat", "steamship", "steampunk"),
    "ebay": ("thebay", "bluebay"),
}
_BAD_TLDS = {"zip", "mov", "tk", "ml", "ga", "cf", "gq", "top", "xyz", "click", "work",
             "country", "kim", "loan", "men", "gdn", "rest", "fit"}
# common multi-part public suffixes, so amazon.co.uk's registrable domain is amazon.co.uk
_MULTI_TLDS = {"co.uk", "com.au", "co.jp", "com.br", "co.nz", "org.uk", "ac.uk", "gov.uk",
               "co.in", "com.mx", "com.tr", "co.za", "com.sg", "co.kr", "com.cn", "co.il",
               "com.hk", "net.au", "org.au", "co.id", "com.ar", "com.co", "co.th", "ne.jp",
               "or.jp", "gov.au", "edu.au", "com.my", "com.ph", "com.vn", "com.ua"}


class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.hops = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _host_of(u):
    try:
        return (urllib.parse.urlsplit(u).hostname or "").lower()
    except ValueError:
        return ""


def _registrable(host):
    """Registrable domain: last two labels, or last three when the last two form a
    known multi-part suffix (amazon.co.uk → amazon.co.uk)."""
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in _MULTI_TLDS:
        return ".".join(labels[-3:])
    if len(labels) >= 2:
        return ".".join(labels[-2:])
    return host


def _is_ip_host(host, netloc):
    """True if the host is an IP address in any spelling browsers accept: 1.2.3.4, an IPv6
    literal, or the short, decimal, hex and octal forms (127.1, 3232235777, 0x7f000001,
    0177.0.0.1)."""
    if not host:
        return False
    if "]" in netloc or ":" in host:                    # IPv6 literal
        return True
    host = host.rstrip(".")
    if not re.match(r"^(0x[0-9a-f]*|\d+)(\.(0x[0-9a-f]*|\d+)){0,3}$", host):
        return False
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def scan_link(url, fetch=False):
    """Analyse a link for common phishing/scam traits.

    By default this is URL-ONLY: the link is never opened, so nothing is sent to
    the site and the sender of a targeted phishing link cannot learn that you
    looked at it. Pass fetch=True to also follow the link's redirects — that
    DOES open the link from your own IP — for a deeper check of where it lands."""
    url = (url or "").strip()
    if not url:
        raise ValueError("empty")
    typed_scheme = "://" in url
    if not typed_scheme:
        url = "https://" + url                          # assume HTTPS, don't flag bare input
    try:
        urllib.parse.urlsplit(url)
    except ValueError:
        return {"input": url, "final": url, "chain": [url], "fetched": False, "status": None,
                "err": "invalid", "flags": [],
                "verdict": "invalid"}
    final, status, err, chain, fetched = url, None, None, [url], False
    if fetch:
        rec = _RedirectRecorder()
        opener = urllib.request.build_opener(rec)
        opener.addheaders = [("User-Agent", "Mozilla/5.0 (l53s-multitool link scan)")]
        try:
            resp = opener.open(url, timeout=10)
            final, status = resp.geturl(), resp.getcode()
            resp.close()
        except urllib.error.HTTPError as e:
            final, status = getattr(e, "url", url) or url, e.code
        except Exception as e:
            err = type(e).__name__
        chain = [url] + list(rec.hops)
        if final and final not in chain:
            chain.append(final)
        fetched = True
    flags = _scan_flags(url, final or url, chain, typed_scheme, fetched)
    weight = {"high": 3, "med": 2, "low": 1}
    score = sum(weight.get(f["sev"], 0) for f in flags)
    if any(f["sev"] == "high" for f in flags):
        verdict = "high"
    elif score >= 3:                    # a brand name (2) needs one more sign to get here
        verdict = "med"
    elif score >= 1:
        verdict = "low"
    else:
        verdict = "clean"
    return {"input": url, "final": final or url, "chain": chain, "fetched": fetched,
            "status": status, "err": err, "flags": flags, "verdict": verdict}


def _may_be_regional(brand, reg):
    """True if reg follows the naming scheme of the brand's independent regional branches."""
    pattern = _BRAND_PATTERNS.get(brand)
    if not (pattern and pattern.match(reg)):
        return False
    label = reg.split(".")[0].replace(brand, "")
    return not (any(w in label for w in _PHISHING_WORDS) or _PHISHING_WHOLE & set(label.split("-")))


def _brand_lookalike(host, reg):
    """The brand whose name appears anywhere in host although the domain isn't that brand's
    (paypalsecure.com, login-microsoftonline.com), or None."""
    sld = reg.split(".")[0]
    for brand in _BRANDS:
        text = host
        for word in _BRAND_FALSE_FRIENDS.get(brand, ()):
            text = text.replace(word, "")
        if brand in text and sld != brand and reg not in _BRAND_ALLOW.get(brand, ()):
            return brand
    return None


def _scan_flags(url, final, chain, typed_scheme, fetched):
    flags = []

    def add(sev, code, info=""):
        flags.append({"sev": sev, "code": code, "info": info})

    try:
        parts_u = urllib.parse.urlsplit(url)
        netloc = parts_u.netloc
    except ValueError:
        netloc = ""
    host = _host_of(final) or _host_of(url)
    if "@" in netloc:
        add("high", "at")
    if _is_ip_host(host, netloc):
        add("high", "ip", host)
    if "xn--" in host:
        add("high", "puny", host)
    # "no HTTPS" only when the user actually typed http://, or a redirect LANDED on http://
    if (typed_scheme and url.startswith("http://")) or (fetched and (final or "").startswith("http://")):
        add("med", "http")
    labels = host.split(".") if host else []
    if len(labels) >= 5:
        add("med", "subs", host)
    if len(host) > 35:
        add("low", "long", str(len(host)))
    tld = labels[-1] if labels else ""
    if tld in _BAD_TLDS:
        add("med", "tld", "." + tld)
    reg = _registrable(host)
    if reg in _SHORTENERS:
        add("low", "short", reg)
    brand = _brand_lookalike(host, reg)
    if brand and _may_be_regional(brand, reg):
        add("low", "brand_unverified", brand)
    elif brand:
        add("med", "brand", brand)
    if len(chain) >= 5:
        add("low", "redir", str(len(chain) - 1))
    try:
        port = urllib.parse.urlsplit(final).port
        if port and port not in (80, 443):
            add("low", "port", str(port))
    except ValueError:
        pass
    return flags


# ── interactive embedded terminal session ──
# cmd's own prompt (PROMPT=$P$G), with the "(venv) " a Python environment puts in front
_CMD_PROMPT_RE = re.compile(r"((?:\([^()\n]*\) )?[A-Za-z]:\\[^\n>]*>)(.*)")

# what can still become a prompt when more characters arrive
_CMD_PROMPT_START_RE = re.compile(r"(?:\([^()\n]*(?:\) ?)?)?(?:[A-Za-z](?::(?:\\[^\n>]*)?)?)?")


def is_cmd_prompt(line):
    """True if the line is just cmd's prompt, waiting for a command."""
    m = _CMD_PROMPT_RE.fullmatch(line)
    return bool(m) and not m.group(2)


class _Ahead(str):
    """A command the app has shown before cmd printed the prompt it belongs to: the further
    lines of a block, or a command typed while another one was still running."""


def _strip_cmd_echo(text, pending, passed_on=0):
    """cmd repeats every command it reads from a pipe behind its prompt. Cut out the
    commands in `pending` (a deque), which the app has already shown itself. `text` starts
    at the beginning of a line, of which the user already sees `passed_on` characters.
    Returns (output, rest): the finished lines and the unfinished last one, which has to
    be passed in again with the next text."""
    *lines, rest = text.split("\n")
    out = []
    for line in lines:
        m = _CMD_PROMPT_RE.fullmatch(line) if pending else None
        hit = next((i for i, cmd in enumerate(pending) if cmd.rstrip() == m.group(2).rstrip()), None) if m else None
        if hit is None:
            out.append(line + "\n")
        else:
            cmd = pending[hit]
            for _ in range(hit + 1):       # those before it were read by a program, not by cmd
                pending.popleft()
            # Behind a visible prompt only the command goes (with its line break). If the
            # command stands further up already, a second prompt would belong to nothing.
            if passed_on or not isinstance(cmd, _Ahead):
                out.append(m.group(1))
        passed_on = 0
    return "".join(out), rest


class _CmdEchoFilter:
    """Applies _strip_cmd_echo to a stream that arrives in pieces.

    The rule: the app shows every line it sends as a command, and the filter expects every
    one of them. An unfinished line is passed on at once — that is how a waiting prompt
    looks — except for characters that may turn out to be an expected command. If one was
    sent ahead, the prompt itself waits too; release() gives it out when nothing follows."""
    MAX_PENDING = 50

    def __init__(self):
        self.pending = deque()
        self._line = ""                    # the unfinished line …
        self._shown = 0                    # … and how much of it was already passed on
        self._lock = threading.Lock()      # feed() runs in the reader thread, the rest in the main thread

    def expect(self, command, at_prompt=True):
        """The app has shown this command (or block of lines) itself. at_prompt: its first
        line stands behind cmd's waiting prompt; then nothing older can still be echoed."""
        first, *more = command.split("\n")
        new = [first if at_prompt else _Ahead(first), *map(_Ahead, more)]
        with self._lock:
            old = [] if at_prompt else list(self.pending)
            self.pending = deque((old + new)[-self.MAX_PENDING:])

    def feed(self, text):
        with self._lock:
            pending = self.pending
            out, self._line = _strip_cmd_echo(self._line + text, pending, self._shown)
            visible = self._line
            m = _CMD_PROMPT_RE.fullmatch(visible) if pending else None
            ahead = bool(pending) and isinstance(pending[0], _Ahead) and not (self._shown and not out)
            if ahead and _CMD_PROMPT_START_RE.fullmatch(visible):
                visible = ""
            elif m and any(cmd.startswith(m.group(2)) or cmd.rstrip() == m.group(2).rstrip() for cmd in pending):
                visible = "" if ahead else m.group(1)
            result = (out + visible)[self._shown:]
            self._shown = len(visible)
            return result

    @property
    def holding(self):
        """How much is held back at the moment, as a number that changes with new input."""
        return len(self._line) if self._shown < len(self._line) else 0

    def release(self):
        """Give out a prompt that was held back for an echo that didn't come (its command
        was read by a program, e.g. `set /p`)."""
        with self._lock:
            if self._shown:
                return ""
            m = _CMD_PROMPT_RE.fullmatch(self._line)
            visible = m.group(1) if m else self._line
            self._shown = len(visible)
            return visible

    def rest(self):
        """What is still held back when the stream ends."""
        return self._line[self._shown:]


class ShellSession:
    """A persistent PowerShell/CMD process with piped I/O. Output streams back
    through on_output(text), and on_exit() follows once when the process is gone — both
    are called from a reader thread. State (cwd, env, variables) persists across
    commands within the session."""

    def __init__(self, shell="cmd", on_output=None, on_exit=None):
        self.shell = shell
        self.on_output = on_output
        self.on_exit = on_exit
        self.alive = True
        self._echo = _CmdEchoFilter() if shell == "cmd" else None
        if shell == "powershell":
            args = ["powershell", "-NoLogo", "-NoProfile", "-NoExit", "-Command", "-"]
            init = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                    "try{$PSStyle.OutputRendering='PlainText'}catch{}\r\n")
        else:
            # echo stays on: only cmd itself knows when a program is done, so its own
            # prompt is the one that never ends up as input of `python -i` or `set /p`
            args = ["cmd.exe", "/K", "chcp 65001>nul"]
            init = ""
        env = fresh_env()
        env["PYTHONUTF8"] = "1"            # Python children emit UTF-8 instead of cp1252
        env["PYTHONIOENCODING"] = "utf-8"  # so tools printing box-drawing/emoji don't crash
        env["PROMPT"] = "$P$G"             # the form _CMD_PROMPT_RE knows
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            bufsize=0, creationflags=CREATE_NO_WINDOW, env=env)
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        if init:
            self.send_raw(init)

    def _read_loop(self):
        # Decode incrementally so a multi-byte character split across two 4 KB reads
        # is reassembled instead of turning into a replacement char.
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        try:
            while True:
                data = self.proc.stdout.read(4096)
                text = dec.decode(data, final=not data).replace("\r", "")
                if self._echo:
                    text = self._echo.feed(text)
                    if not data:
                        text += self._echo.rest()
                if self.on_output and (text or (self._echo and self._echo.holding)):
                    self.on_output(text)   # may be empty: then something is held back
                if not data:
                    break
        except Exception:
            pass
        finally:
            self.alive = False
            if self.on_exit:
                self.on_exit()

    def send(self, command, shown=False, at_prompt=True):
        """Send a command (or several lines) to the shell. shown=True: the app has already
        written it on the screen, so cmd's echo of it is left out."""
        if self._echo and shown:
            self._echo.expect(command, at_prompt)
        self.send_raw("".join(line + "\r\n" for line in command.split("\n")))

    def held_back(self):
        """A marker for output that is waiting (0: none), see release_held()."""
        return self._echo.holding if self._echo else 0

    def release_held(self):
        return self._echo.release() if self._echo else ""

    def send_raw(self, text):
        try:
            self.proc.stdin.write(text.encode("utf-8", "replace"))
            self.proc.stdin.flush()
        except Exception:
            pass

    def close(self):
        """End the shell AND its children without blocking the caller: taskkill is only
        started here (so it also does its work when the app exits right after), waiting
        for it happens in a thread."""
        self.alive = False
        killer = None
        if self.proc.poll() is None:
            try:
                killer = subprocess.Popen(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)],
                                          creationflags=CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass

        def finish():
            try:
                if killer:
                    killer.wait(timeout=5)
            except Exception:
                pass
            for step in (self.proc.kill, self.proc.stdin.close):
                try:
                    step()
                except Exception:
                    pass
        threading.Thread(target=finish, daemon=True).start()


# ── admin / elevation ──
def is_admin():
    """True if this process is running with Administrator rights."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """Relaunch the whole app elevated (UAC). Raises if the user cancels.
    The caller should close the current instance afterwards."""
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, ""
    else:
        exe = _pythonw()
        params = '"' + os.path.abspath(sys.argv[0]) + '"'
    workdir = os.path.dirname(os.path.abspath(sys.argv[0])) or None
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"      # see fresh_env()
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params or None, workdir, 1)
    if int(rc) <= 32:
        raise OSError("elevation was cancelled or failed")
