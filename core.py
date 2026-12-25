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
import queue
import threading
import subprocess
import heapq
import ctypes
import re
import stat
import errno
import tempfile
import types
import unicodedata
import uuid
import zlib
import ipaddress
import urllib.request
import urllib.parse
import urllib.error
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

# l53s_ui.storage / .i18n are GUI-free, so the logic here stays testable without tkinter
from l53s_ui.jobs import Cancelled, check_cancel
from l53s_ui.winapi import (CREATE_NO_WINDOW, PseudoConsole, descendants, dll, end_process, explore, program_path,
                            run_hidden, system_path, window_program, windows_dir)
from l53s_ui.storage import (DATA_DIR, LEGACY_KEYS, SHARED_SETTINGS, atomic_write, data_file,
                             drop_legacy_keys, open_json, tool_settings_name, tool_slug)

TOOL_NAME = "MULTITOOL"         # the only place: main.py and all file names use it

HOME = Path.home()
DOWNLOADS = HOME / "Downloads"
USER_AGENT = "l53s-multitool"


def fetch(url, timeout=10, limit=1 << 20, total=None, headers=(), opener=None, cancel=None):
    """The answer to a GET request as bytes. Raises OSError if it is bigger than `limit` or takes
    longer than `total` seconds (4 x timeout), whatever the other side does: `timeout` alone
    only means a pause in between. opener: another urllib opener, e.g. for a proxy."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **dict(headers)})
    end, data = time.monotonic() + (total or 4 * timeout), bytearray()
    with (opener.open if opener else urllib.request.urlopen)(req, timeout=timeout) as r:
        while chunk := r.read1(1 << 16):
            check_cancel(cancel)
            data += chunk
            if len(data) > limit:
                raise OSError(f"the answer is bigger than {human(limit)}")
            if time.monotonic() > end:
                raise TimeoutError("the answer takes too long")
    return bytes(data)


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
    # it would answer in the old DOS character set, without the umlauts in names of devices
    utf8 = "try{[Console]::OutputEncoding=[System.Text.Encoding]::UTF8}catch{}\n"
    try:
        return run_hidden("powershell.exe", "-NoProfile", "-NonInteractive", "-Command", utf8 + script, encoding="utf-8")[1].strip()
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
    api = dll("setupapi")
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


def _walk(folder, unread=None, cancel=None):
    """Every folder below `folder` with the names of its files: (folder, [names]). Never leaves
    `folder` through a link, and also gets to paths of more than 260 characters. Folders that
    can't be read are added to the list `unread`."""
    todo = [str(folder)]
    while todo:
        root, files, subs = todo.pop(), [], []
        check_cancel(cancel)
        try:
            with os.scandir(_long(root)) as entries:
                for e in entries:
                    try:
                        is_folder = e.is_dir()
                    except OSError:
                        is_folder = False
                    if not is_folder:
                        files.append(e.name)
                    elif not _is_reparse_point(_long(os.path.join(root, e.name))):
                        subs.append(os.path.join(root, e.name))
        except OSError:
            if unread is not None:
                unread.append(root)
        todo += reversed(subs)
        yield root, files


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
def hashes(path, cancel=None, names=("md5", "sha1", "sha256")):
    """The hashes of a file: {name: hex text}."""
    hs = {name: hashlib.new(name) for name in names}
    with open(_long(path), "rb") as fh:
        while block := fh.read(1 << 20):
            check_cancel(cancel)
            for h in hs.values():
                h.update(block)
    return {name: h.hexdigest() for name, h in hs.items()}


_HASH_LENGTHS = (32, 40, 64)           # MD5, SHA1, SHA256


def find_hashes(text):
    """The MD5, SHA1 and SHA256 values in a pasted text, in lower case: on their own, behind
    "sha256:", in front of a file name, or in pairs with spaces between them."""
    text = text.strip().lower()
    found = [h for h in re.findall(r"(?<![0-9a-z])[0-9a-f]{32,64}(?![0-9a-z])", text) if len(h) in _HASH_LENGTHS]
    if not found:
        joined = re.sub(r"^\s*(md5|sha-?1|sha-?256)\s*[:=]?|[\s:.-]", "", text)
        found = [joined] if len(joined) in _HASH_LENGTHS and re.fullmatch("[0-9a-f]+", joined) else []
    return found


def _changed(path, size, mtime):
    """True if the file isn't there any more, or isn't the one that was looked at."""
    try:
        st = os.stat(_long(path))
        return (st.st_size, st.st_mtime) != (size, mtime)
    except OSError:
        return True


def safe_to_delete(groups):
    """Look again right before duplicates are deleted. groups: [[(path, size, mtime, delete?)]],
    each one with the files that are the same. Returns (paths to delete, paths that are left out
    because they changed, or because no unchanged file of their group would stay)."""
    ok, skipped = [], []
    for group in groups:
        chosen = [f for f in group if f[3]]
        stays = any(not _changed(*f[:3]) for f in group if not f[3])
        for path, size, mtime, _ in chosen:
            (ok if stays and not _changed(path, size, mtime) else skipped).append(path)
    return ok, skipped


def _only_online(st):
    """Whether a file is in the cloud and not on this PC: reading it would download it."""
    return bool(getattr(st, "st_file_attributes", 0) & (0x400000 | 0x40000 | 0x1000))    # recall on access, on open, offline


def find_duplicates(folder, progress, cancel=None, unread=None, online=None):
    """Group identical files by content. Each group is (size, [(path, mtime), ...])
    sorted oldest-first. Symlinks are skipped; hardlinks (same device+inode) are
    counted once — deleting them frees no space. What can't be read goes to the list `unread`,
    what is only in the cloud to `online`."""
    unread, online = [] if unread is None else unread, [] if online is None else online
    by_size = defaultdict(list)
    seen_inodes = set()
    for root, files in _walk(folder, unread, cancel):
        for name in files:
            check_cancel(cancel)
            p = Path(root) / name
            try:
                if os.path.islink(_long(p)):
                    continue
                st = os.stat(_long(p))
                if st.st_size <= 0:
                    continue
                if _only_online(st):
                    online.append(p)
                    continue
                ident = (st.st_dev, st.st_ino)
                if st.st_ino and ident in seen_inodes:   # a hardlink to one already seen
                    continue
                if st.st_ino:
                    seen_inodes.add(ident)
                by_size[st.st_size].append((p, st.st_mtime))
            except OSError:
                unread.append(p)
    candidates = [(p, m, s) for s, g in by_size.items() if len(g) > 1 for (p, m) in g]
    total = len(candidates) or 1
    by_hash = defaultdict(list)
    for i, (p, mtime, size) in enumerate(candidates, 1):
        check_cancel(cancel)
        progress(i / total)
        try:
            by_hash[(size, hashes(p, cancel, ("sha256",))["sha256"])].append((p, mtime))
        except OSError:
            unread.append(p)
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


def to_recycle_bin(paths, hwnd=None):
    """Move paths to the Recycle Bin. Uses abspath (not resolve) so a symlink/junction
    is removed instead of its target. hwnd: our window, so Windows' own questions come up in
    front of it. Returns (how many are gone, cancelled) — answering
    "no" to Windows' own warning is not an error. Raises RecycleError otherwise."""
    paths = [os.path.abspath(str(p)) for p in paths if p]
    if not paths:
        return 0, False
    buf = ctypes.create_unicode_buffer("\0".join(paths) + "\0\0")
    op = _SHFILEOP(hwnd=hwnd, wFunc=3, pFrom=ctypes.addressof(buf), fFlags=_FOF_FLAGS)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    cancelled = code in _CANCELLED or bool(op.fAnyOperationsAborted)
    if code and not cancelled:
        raise RecycleError(code)
    return sum(not os.path.lexists(p) for p in paths), cancelled


def biggest(folder, top, cancel=None, unread=None):
    """The biggest files as [(size, path)]. What can't be read goes to the list `unread`."""
    heap = []
    unread = [] if unread is None else unread
    for root, files in _walk(folder, unread, cancel):
        for name in files:
            check_cancel(cancel)
            p = os.path.join(root, name)
            try:
                s = os.path.getsize(_long(p))
            except OSError:
                unread.append(p)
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
        self._seen = set()                 # (device, number) of files with more than one name

    def scan(self, progress=None, cancel=None):
        """Read the disk. progress(number of files, bytes so far)."""
        self.sizes[self.root] = self.files[self.root] = 0
        todo, count, total = [(self.root, [self.root])], 0, 0
        # Windows only tells about hard links when asked for every single file. That takes too
        # long for a whole disk, but its own folder is full of them (WinSxS).
        windows = os.path.normcase(windows_dir()) if os.name == "nt" else None
        while todo:
            check_cancel(cancel)
            path, above = todo.pop()       # above: the folders on the list this one counts for
            try:
                entries = os.scandir(_long(path))
            except OSError:
                self.unread += 1
                continue
            size, ask = 0, windows is not None and _within(os.path.normcase(path), windows)
            with entries:
                for e in entries:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if _is_link_entry(e):
                                continue
                            listed, sub = above, os.path.join(path, e.name)
                            if len(above) <= self.DEPTH and path == above[-1]:
                                self.sizes[sub] = self.files[sub] = 0
                                self.children.setdefault(path, []).append(sub)
                                listed = [*above, sub]
                            todo.append((sub, listed))
                        elif not e.is_symlink():
                            size += self._size(e, ask)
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

    def _size(self, entry, ask):
        """Its size, or 0 for a further name of a file that was already counted."""
        st = entry.stat(follow_symlinks=False)
        if ask:
            st = os.stat(entry.path, follow_symlinks=False)
        if st.st_nlink > 1:
            if (st.st_dev, st.st_ino) in self._seen:
                return 0
            self._seen.add((st.st_dev, st.st_ino))
        return st.st_size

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


# ── network ──
SPEED_URLS = ["https://speed.cloudflare.com/__down?bytes=25000000",
              "https://proof.ovh.net/files/10Mb.dat",
              "http://speedtest.tele2.net/10MB.zip"]


def local_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]


def public_ip():
    return str(ipaddress.ip_address(fetch("https://api.ipify.org", timeout=5, limit=1000).decode().strip()))


def ping(host):
    host = (host or "").strip()
    if not host or host.startswith("-"):     # no flags; "-t" would ping forever
        raise ValueError("invalid")
    _, out, err = run_hidden("ping.exe", "-n", "4", host, timeout=30)
    return (out or err).strip()


def valid_host(host):
    """True if this can be a host name or IP address (no spaces, no command-line flags)."""
    host = (host or "").strip()
    return bool(re.fullmatch(r"[^\s/\\]{1,253}", host)) and not host.startswith("-")


def parse_port(text):
    """The port as a number, or None if it isn't one between 1 and 65535."""
    text = str(text).strip()
    return int(text) if text.isascii() and text.isdigit() and 0 < int(text) < 65536 else None


def port_open(host, port):
    """True if something answers there (IPv4 or IPv6). An unknown host raises."""
    try:
        with socket.create_connection((host.strip("[]"), port), timeout=2):
            return True
    except socket.gaierror:
        raise
    except OSError:
        return False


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


def empty_folders(folder, cancel=None):
    """All empty folders under `folder`: a folder counts as empty when it holds no files
    and every subfolder is itself empty (so a/b/c all-empty is reported whole). Protected
    and unreadable folders are never entered and count as content, so their parents are
    kept as well."""
    folder = Path(folder)
    if any(part.lower() in _VCS_DIRS for part in folder.parts):
        return []                                  # someone picked the inside of a repository
    seen = []                                      # (path, subfolder names, has other content)
    for root, dirs, files in os.walk(folder):
        check_cancel(cancel)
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
_JOB_PREFIX = "l53s_job_"
_IN_USE_FOR = {"_MEI": _DAY, "l53s_sandbox_": _DAY, _JOB_PREFIX: 3600,
               "l53s_update.bat": 3600, "l53s_uninstall.bat": 3600}        # versions before 1.5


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
        rm = dll("rstrtmgr")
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
    move = dll("kernel32").MoveFileExW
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


_notes_readable = True


def load_notes():
    """The stored notes. A damaged file is put aside; for one that can't be read right now, see
    notes_readable()."""
    global _notes_readable
    data, _notes_readable = open_json(NOTES_FILE, list)
    notes = []
    for n in data or ():
        if not isinstance(n, dict):
            continue
        name, path = n.get("name"), n.get("path")
        if isinstance(name, str) and isinstance(path, str) and name and path:
            n["note"] = str(n.get("note") or "")        # tolerate null/missing notes
            notes.append(n)
    return notes


def notes_readable():
    """False: there is a file with notes, but it couldn't be read. Then nothing may be saved,
    or the new notes would replace all the old ones."""
    return _notes_readable


def save_notes(notes):
    if not _notes_readable:
        raise PermissionError(str(NOTES_FILE))
    atomic_write(NOTES_FILE, json.dumps(notes, ensure_ascii=False, indent=2))


# ── backup / restore ──
# Everything the tool stores lives flat in one folder (DATA_DIR = %APPDATA%\l53s). A backup is
# a zip of the files listed here; a restore takes no other ones. New files have to be added.
BACKUP_MARK = "l53s-multitool-backup"
_MANIFEST = "l53s-backup.json"
TOOL_SETTINGS_NAME = tool_settings_name(TOOL_NAME)
BACKUP_FILES = {SHARED_SETTINGS: dict, "language.txt": str, TOOL_SETTINGS_NAME: dict, NOTES_FILE.name: list}
_MAX_FILE, _MAX_BACKUP = 20 << 20, 50 << 20
# what a restore has replaced; belongs to the Multitool, so uninstall takes it along
BEFORE_RESTORE = tool_slug(TOOL_NAME) + "_before_restore.zip"


def backup_targets():
    """The files the tool currently stores."""
    return [f for f in (DATA_DIR / name for name in sorted(BACKUP_FILES)) if f.is_file()]


def _write_zip(out, files):
    """Zip these files. If that fails, nothing is left of it."""
    manifest = {"tool": "l53s-multitool",
                "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "files": [f.name for f in files]}
    part = out.with_name(out.name + ".tmp")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(_MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
            for f in files:
                z.write(f, f.name)          # stored by bare name → flat, portable
        os.replace(part, out)
    except BaseException:
        silent_unlink(part)
        raise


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
    _write_zip(out, files)
    return out


def _read_backup(zip_path):
    """Everything usable in a backup as {name: bytes}, completely read and checked. Raises
    RuntimeError("bad") for a damaged or foreign file, OSError if it can't be read at all."""
    found, total = {}, 0
    try:
        with zipfile.ZipFile(Path(zip_path)) as z:
            names = z.namelist()
            if _MANIFEST not in names:
                raise RuntimeError("bad")
            for name in (n for n in BACKUP_FILES if n in names):
                with z.open(name) as f:          # the size in the zip's own list may be a lie
                    found[name] = f.read(_MAX_FILE + 1)      # reading to the end checks the CRC
                total += len(found[name])
                if len(found[name]) > _MAX_FILE or total > _MAX_BACKUP:
                    raise RuntimeError("bad")
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, ValueError, KeyError):
        raise RuntimeError("bad") from None
    except RuntimeError:                   # also: encrypted
        raise RuntimeError("bad") from None
    for name, raw in found.items():
        try:
            text = raw.decode("utf-8-sig")
            if BACKUP_FILES[name] is not str and not isinstance(json.loads(text), BACKUP_FILES[name]):
                raise RuntimeError("bad")
        except (ValueError, RecursionError):
            raise RuntimeError("bad") from None
    if not found:
        raise RuntimeError("bad")
    return found


def restore_backup(zip_path):
    """Restore a backup zip into DATA_DIR, all of it or nothing. Returns how many files were
    restored. What was there before is kept in BEFORE_RESTORE."""
    new = _read_backup(zip_path)
    count = len(new)
    # a backup of an older version (favorites/shortcuts in the shared settings.json):
    # drop the newer file, so loading takes them over instead of ignoring them
    if TOOL_SETTINGS_NAME not in new and any(key in json.loads(new.get(SHARED_SETTINGS, b"{}").decode("utf-8-sig"))
                                             for key in LEGACY_KEYS):
        new[TOOL_SETTINGS_NAME] = None
    before = {name: (DATA_DIR / name).read_bytes() if (DATA_DIR / name).exists() else None for name in new}
    if there := backup_targets():
        _write_zip(DATA_DIR / BEFORE_RESTORE, there)

    def put(name, raw):
        if raw is not None:
            atomic_write(DATA_DIR / name, raw)
        else:
            (DATA_DIR / name).unlink(missing_ok=True)
    done = []
    try:
        for name, raw in new.items():
            done.append(name)
            put(name, raw)
    except OSError:
        for name in done:
            try:
                put(name, before[name])
            except OSError:
                pass                       # BEFORE_RESTORE still has it
        raise
    return count


def open_in_explorer(path):
    """Open a folder, or show a file in its folder. Raises FileNotFoundError if it is gone:
    Explorer would just open some other folder then."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(str(p))
    explore(p, select=not p.is_dir())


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
        _, out, _ = run_hidden("nvidia-smi.exe", "--query-gpu=name,temperature.gpu", "--format=csv,noheader,nounits",
                               timeout=8, encoding="utf-8")
        gpus = []
        for line in out.strip().splitlines():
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


def _autostart_command():
    """What Windows starts for us, None if there is no entry."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            return str(winreg.QueryValueEx(k, _RUN_NAME)[0])
    except (ImportError, OSError):
        return None


def launch_target_exists(command):
    """True if everything in quotes at the start of a stored command line is still there: the
    program and, when running from source, the script."""
    parts = re.match(r'(?:\s*"[^"%]*")*', command)[0]
    names = re.findall(r'"([^"]*)"', parts)
    return bool(names) and all(os.path.exists(n) for n in names)


def autostart_enabled():
    """True if Windows starts this program, and not one that lay somewhere else once."""
    return _autostart_command() == launch_command()


def repair_autostart():
    """The program was moved: let the entry point to where it is now. Not if it belongs to
    another copy that still exists. True if something was changed."""
    command = _autostart_command()
    if command is None or command == launch_command() or launch_target_exists(command):
        return False
    set_autostart(True)
    return True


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


# ── work for the time after this program has ended ──
def _run_batch(lines, env=None):
    """Run a batch file hidden and on its own. It lies in a new folder with a random name, so
    nobody can put another one in its place, and removes that folder at the end."""
    # as administrator not in the user's own temp folder: programs without rights can write there
    parent = os.path.join(windows_dir(), "Temp") if is_admin() else None
    folder = Path(tempfile.mkdtemp(prefix=_JOB_PREFIX, dir=parent))
    bat = folder / "run.bat"
    # the last line is read as a whole before the file is gone
    end = [f'rd /s /q "{_bat_escape(str(folder))}" & exit']
    bat.write_bytes(("\r\n".join(["@echo off", f'"{system_path("chcp.com")}" 65001 >nul', *lines, *end]) + "\r\n").encode("utf-8"))
    # one string with quotes around the quotes: the only form that survives & and ( in the path
    subprocess.Popen(_batch_command(bat), creationflags=CREATE_NO_WINDOW, cwd=windows_dir() if os.name == "nt" else None, env=env)


def _batch_command(bat):
    return f'"{system_path("cmd.exe")}" /d /s /c ""{bat}""'


def _retry_lines(action, blocker, else_to):
    """Batch lines: do `action` until the file `blocker` is gone, 20 times at most, then go to
    `else_to`. Our own exe is only free once this process and its unpacker have ended."""
    wait = f'"{system_path("ping.exe")}" 127.0.0.1 -n {{}} >nul'
    return [wait.format(3), "set tries=0", ":retry", f"{action} >nul 2>&1", f'if not exist "{blocker}" goto done',
            "set /a tries+=1", f"if %tries% geq 20 goto {else_to}", wait.format(2), "goto retry"]


# ── uninstall ──
# A build drops this marker file in dist\, so uninstall knows that the folder was made for
# the Multitool and may go too — but only if nothing else is left in it.
_MULTITOOL_MARK = ".l53s-multitool"
_HELP_TXT = "Pin to Start for quick access.txt"
# Data files that belong only to the Multitool (notes, favorites, shortcuts, …). The shared
# files settings.json / language.txt may be used by other l53s tools, so they are kept.
_OWN_DATA_PREFIX = tool_slug(TOOL_NAME) + "_"
DENO_FILES = ("deno.exe", "deno.exe.new", "deno.zip")      # the last two only while it is downloaded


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
    lines = [*_retry_lines(f'del /f /q "{exe}"', exe, "done"), ":done"]
    lines += [f'del /f /q "{_bat_escape(str(f))}" >nul 2>&1' for f in plan["files"] if f != plan["exe"]]
    if plan["folder"]:
        lines.append(f'rmdir "{_bat_escape(str(plan["folder"]))}" >nul 2>&1')
    return "\r\n".join(lines)


def uninstall_info():
    """Describe what uninstall will remove, so the UI can show it first."""
    plan = _uninstall_plan()
    more = {"also": [str(f) for f in _deno_files()]} if _deno_files() else {}
    if plan is None:
        return {"kind": "none", "files": [], "folder": None, **more}
    return {"kind": "folder" if plan["folder"] else "exe",
            "files": [str(f) for f in plan["files"]],
            "folder": str(plan["folder"]) if plan["folder"] else None, **more}


def _own_data_files():
    if not DATA_DIR.exists():
        return []
    return [f for f in DATA_DIR.iterdir() if f.is_file() and f.name.lower().startswith(_OWN_DATA_PREFIX)]


def deno_folder():
    """Where media.get_deno() puts what the user has let it download."""
    return DATA_DIR / "deno"


def _deno_files():
    return [f for name in DENO_FILES if (f := deno_folder() / name).is_file()]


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
    for f in _deno_files():
        silent_unlink(f)
    try:
        deno_folder().rmdir()              # stays if something else is in there
    except OSError:
        pass
    drop_legacy_keys(data_file(SHARED_SETTINGS))      # older versions: favorites/shortcuts in the shared settings.json
    try:
        if DATA_DIR.exists() and not any(DATA_DIR.iterdir()):
            DATA_DIR.rmdir()
    except OSError:
        pass

    plan = _uninstall_plan()
    if plan is None:
        return
    _run_batch(_uninstall_batch(plan).split("\r\n"))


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
    """Pull a SHA256 (64 hex) for exe_name out of a checksums file or release body. A hash of
    any other file is worse than none."""
    text = (text or "").lower()
    name = re.compile(r"(?<![\w.-])" + re.escape((exe_name or "").lower()) + r"(?![\w.-]*\w)")
    for line in text.splitlines():
        if exe_name and name.search(line) and (m := re.search(r"\b([a-f0-9]{64})\b", line)):
            return m.group(1)
    # a bare .sha256 sidecar is often just the hash on its own
    m = re.fullmatch(r"\s*([a-f0-9]{64})\s*", text)
    return m.group(1) if m else None


_EXE_NAME = "Multitool.exe"
_CHECKSUM_FILES = (_EXE_NAME.lower() + ".sha256", "sha256sums", "sha256sums.txt", "checksums.txt")


def check_update(current):
    """Compare the installed version to the latest GitHub release.
    Returns {available, current, latest, url, exe_url, sha256} or {error:...}.
    sha256 is the published checksum for the .exe asset, if the release ships one."""
    try:
        data = json.loads(fetch(f"https://api.github.com/repos/{_REPO}/releases/latest", limit=4 << 20,
                                headers={"Accept": "application/vnd.github+json"}))
    except Exception as e:
        return {"error": str(e)}
    latest = data.get("tag_name", "") or ""
    assets = {(a.get("name") or "").lower(): a.get("browser_download_url") for a in data.get("assets") or []}
    exe_url = assets.get(_EXE_NAME.lower())
    # find a published SHA256: a checksums asset first, else the release notes
    sha = None
    if exe_url:
        for url in filter(None, map(assets.get, _CHECKSUM_FILES)):
            try:
                sha = _sha256_for(fetch(url).decode("utf-8", "replace"), _EXE_NAME)
            except Exception:
                continue
            if sha:
                break
        sha = sha or _sha256_for(data.get("body"), _EXE_NAME)
    return {"available": _ver_tuple(latest) > _ver_tuple(current),
            "current": current, "latest": latest,
            "url": data.get("html_url", f"https://github.com/{_REPO}/releases/latest"),
            "exe_url": exe_url, "sha256": sha}


def do_update(exe_url, sha256=None, progress=None, cancel=None):
    """Download a new .exe release asset and VERIFY its SHA256. Returns its path, for
    install_update(). progress(0…1). Raises RuntimeError with a specific code on any problem,
    and never leaves a half-written or unverified file behind:
      no-exe / no-checksum / checksum-mismatch / no-permission / download-failed."""
    if not (getattr(sys, "frozen", False) and exe_url):
        raise RuntimeError("no-exe")
    if not sha256:
        raise RuntimeError("no-checksum")
    exe = Path(sys.executable)
    return fetch_verified(exe_url, exe.with_name(exe.stem + "_new.exe"), sha256, progress, cancel)


def fetch_verified(url, new, sha256, progress=None, cancel=None, limit=None):
    """Download a big file to the path `new` and return it, but only if its SHA256 is right.
    Otherwise nothing is left of it, and a RuntimeError with one of the codes above follows.
    limit: more bytes than that are not even fetched."""
    h, done = hashlib.sha256(), 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with open(new, "wb") as f, urllib.request.urlopen(req, timeout=60) as r:
            size = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(1 << 16):
                check_cancel(cancel)
                h.update(chunk)
                f.write(chunk)
                done += len(chunk)
                if limit and done > limit:
                    break                  # that can't be the right one
                if progress and size:
                    progress(min(1, done / size))
    except Cancelled:
        silent_unlink(new)
        raise
    except PermissionError:
        silent_unlink(new)
        raise RuntimeError("no-permission")
    except Exception:
        silent_unlink(new)
        raise RuntimeError("download-failed")
    if h.hexdigest().lower() != sha256.strip().lower():
        silent_unlink(new)
        raise RuntimeError("checksum-mismatch")
    return new


def _update_batch(exe, new):
    """Retry the move until the old exe's lock is gone, then start the program again. If it
    never frees up, the old exe stays and the download goes."""
    old, new = _bat_escape(str(exe)), _bat_escape(str(new))
    return [*_retry_lines(f'move /y "{new}" "{old}"', new, "giveup"), ":giveup", f'del /f /q "{new}" >nul 2>&1',
            ":done", f'start "" /d "{_bat_escape(str(exe.parent))}" "{old}" {RESTARTED}']


def install_update(new):
    """Put the downloaded exe in our place as soon as we have ended."""
    _run_batch(_update_batch(Path(sys.executable), new), env=fresh_env())


def fresh_env():
    """The environment for a program that outlives this one. A one-file exe tells its child
    processes where it unpacked itself. A new Multitool started with these hints would look for
    its files in that folder, which is gone by then ("Failed to load Python DLL").
    From a list only our own folders go: with pywin32 inside, PyInstaller puts one in front of
    PATH, and without the rest of PATH no program would be found any more."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
    if own := os.path.normcase(getattr(sys, "_MEIPASS", "")):
        for k, v in list(env.items()):
            parts = v.split(os.pathsep)
            kept = [p for p in parts if not (os.path.normcase(p) + os.sep).startswith(own + os.sep)]
            if len(kept) < len(parts):
                env[k] = os.pathsep.join(kept)
                if not env[k]:
                    del env[k]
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
    data = json.loads(fetch(url, timeout=8, limit=64 << 10))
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
        if "@" in raw:                                  # as in a URL, so with %40 for an @
            creds, _, raw = raw.rpartition("@")
            if ":" in creds:
                user, _, pw = creds.partition(":")
            elif creds:
                user = creds
            user, pw = (v and urllib.parse.unquote(v) for v in (user, pw))
        host, rest = _split_proxy(raw)
        if not host or not rest or not rest[0].isdigit():
            continue
        p = int(rest[0])
        if not (0 < p < 65536):
            continue
        if user is None and len(rest) >= 2 and rest[1]:
            user, pw = rest[1], ":".join(rest[2:])      # host:port:user[:pass]
        key = (scheme, host.lower(), p, user, pw)
        if key in seen:
            continue
        seen.add(key)
        out.append({"host": host, "port": p, "user": user, "pass": pw, "scheme": scheme})
    return out


def _proxy_addr(px):
    """host:port as it goes into a URL — an IPv6 address needs its brackets back."""
    host = f"[{px['host']}]" if ":" in px["host"] else px["host"]
    return f"{host}:{px['port']}"


class _Always(urllib.request.ProxyHandler):
    """Sends everything through the proxy. The one it is based on goes there directly if
    NO_PROXY or Windows' list of exceptions says so — then a dead proxy would seem to work."""

    def proxy_open(self, req, proxy, type):
        req.set_proxy(urllib.parse.urlsplit(proxy).netloc, "http")


def check_proxy(px, timeout=6):
    """Test one proxy by fetching our IP through it. Returns a result dict.
    The response must be a real IP address, so captive portals / HTML error pages
    that answer 200 are reported dead. HTTP/HTTPS (with or without auth) only."""
    scheme = (px.get("scheme") or "http").lower()
    label = _proxy_addr(px)
    if scheme.startswith("socks"):
        return {"proxy": label, "ok": False, "err": "socks_unsupported"}
    proxy_url = f"http://{label}"
    opener, headers = urllib.request.build_opener(_Always({"http": proxy_url, "https": proxy_url})), {}
    if px.get("user"):
        tok = base64.b64encode(f"{px['user']}:{px.get('pass') or ''}".encode()).decode()
        headers["Proxy-Authorization"] = "Basic " + tok
    t0 = time.time()
    try:
        body = fetch("http://api.ipify.org", timeout, 64 << 10, total=2 * timeout, headers=headers, opener=opener).decode().strip()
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
               "or.jp", "gov.au", "edu.au", "com.my", "com.ph", "com.vn", "com.ua", "com.be",
               "com.pl", "com.pt", "com.es", "com.gr", "com.cy", "com.mt", "com.ro", "com.tw", "com.sa",
               "com.eg", "com.pk", "com.bd", "com.ng", "com.gh", "com.pe", "com.ec", "com.uy", "com.py",
               "com.bo", "com.ve", "com.gt", "com.pa", "com.do", "com.kw", "com.qa", "com.lb", "co.ke",
               "co.ve", "co.cr", "co.ma", "org.nz", "org.br"}
# A brand's own name with one of these endings is its real page: .com, or the one of a country.
# These two-letter endings are open to everybody or known for typing errors (paypal.co, .cm).
_ODD_COUNTRIES = {"co", "cm", "om", "ne", "me", "io", "ai", "cc", "tv", "ws", "to", "pw", "su", "la", "gg", "sh", "vc", "ly"}
_BRAND_OTHER_DOMAINS = {"discord.gg", "discord.new", "discord.media", "facebook.net", "whatsapp.net", "netflix.net",
                        "google.co", "google.dev", "google.org", "google.net", "microsoft.net", "amazon.dev", "amazon.jobs",
                        "amazon.science", "apple.co", "apple.news", "ebay.org", "telekom.net", "paypal.me", "steam.tv"}
# characters of other alphabets that look like Latin letters
_LOOK_ALIKE = dict(zip("авсԁеһіјӏмнопрԛѕтухԝүѵεικνορτυχωαβɡɩ", "abcdehijlmhonpqstyxwyveikvoptuxwabgi"))
_SAME_LOOK = set("асԁеһіјӏорԛѕухԝүѵινορυαɡɩ")             # those that can't be told apart at all


class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.hops = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class LinkError(ValueError):
    """This can't be checked as a web address; str(error): "empty", "invalid" or a scheme."""


_SCHEME_RE = re.compile(r"([a-z][a-z0-9+.-]*):(.*)", re.I | re.S)
# they run something or open a file instead of a web page
_RISKY_SCHEMES = re.compile(r"javascript|vbscript|data|blob|file|filesystem|jar|res|mhtml|view-source|search-ms|search|ms-.*|shell", re.I)


def _to_unicode(label):
    if label.startswith("xn--"):
        try:
            return label[4:].encode("ascii").decode("punycode")
        except (UnicodeError, ValueError):
            pass
    return label


def _to_ascii(label):
    if label.isascii():
        return label
    try:
        return label.encode("idna").decode("ascii")
    except UnicodeError:
        return "xn--" + label.encode("punycode").decode("ascii")


def _read_host(netloc):
    """The host of an address the way browsers read it, in Latin letters (xn--…)."""
    host = netloc.rpartition("@")[2]
    if host.startswith("["):                            # IPv6
        host, end, _ = host[1:].partition("]")
        try:
            return str(ipaddress.IPv6Address(host.partition("%")[0] if end else ""))
        except ValueError:
            raise LinkError("invalid") from None
    host = unicodedata.normalize("NFKC", urllib.parse.unquote(host.partition(":")[0])).lower()
    host = re.sub("[\u3002\uff0e\uff61]", ".", host).rstrip(".")
    if not host or re.search(r"[\s/\\?#@:%<>\[\]^|\x00-\x1f]", host) or ".." in host or host.startswith("."):
        raise LinkError("invalid")
    return ".".join(map(_to_ascii, host.split(".")))


def read_link(text):
    """Read an address as a browser would: (scheme, host, cleaned address, scheme was typed)."""
    text = re.sub(r"[\t\r\n]", "", (text or "").strip())
    if not text:
        raise LinkError("empty")
    m, typed = _SCHEME_RE.fullmatch(text), True
    # "example.com:8080/x" is a host with a port, no scheme
    if not m or re.match(r"\d{1,5}([/?#]|$)", m[2]):
        scheme, rest, typed = "https", text, False      # assume HTTPS, don't flag bare input
    else:
        scheme, rest = m[1].lower(), m[2]
    if scheme not in ("http", "https"):
        raise LinkError(scheme)
    address, tail = re.fullmatch(r"([^?#]*)(.*)", rest, re.S).groups()
    address = address.replace("\\", "/").lstrip("/")
    netloc, slash, path = address.partition("/")
    host = _read_host(netloc)
    login = netloc.rpartition("@")[0]
    port = re.search(r":(\d*)$", netloc.rpartition("@")[2].rpartition("]")[2])
    shown = f"[{host}]" if ":" in host else host
    url = f"{scheme}://{login + '@' if login else ''}{shown}{port[0] if port and port[1] else ''}{slash}{path}{tail}"
    try:
        urllib.parse.urlsplit(url).port
    except ValueError:
        raise LinkError("invalid") from None
    return scheme, host, url, typed


def _host_of(u):
    try:
        return read_link(u)[1]
    except LinkError:
        return ""


def _foreign_letters(host):
    """What is wrong with letters outside a-z: ("puny" | "idn", the readable host) or None.
    "puny": letters of different alphabets in one word, or only ones that pass for Latin."""
    labels = [_to_unicode(x) for x in host.split(".")]
    if all(x.isascii() for x in labels):
        return ("puny", host) if "xn--" in host else None
    kind = "idn"
    for x in labels:
        scripts = {unicodedata.name(c, "?").split()[0] for c in x if c.isalpha()}
        if scripts & {"HIRAGANA", "KATAKANA", "CJK", "HANGUL"}:
            scripts -= {"HIRAGANA", "KATAKANA", "CJK", "HANGUL", "LATIN"}
        letters = [c for c in x if c.isalpha()]
        # a whole word in another alphabet is fine — unless it could be a Latin one in front of a
        # Latin ending
        passes = scripts and scripts != {"LATIN"} and labels[-1].isascii() and all(c in _SAME_LOOK for c in letters)
        if len(scripts) > 1 or passes:
            kind = "puny"
    return kind, ".".join(labels)


def _plain_letters(host):
    """The host as it looks at first glance: pаypal (with a Cyrillic а) and pàypal → paypal."""
    out = []
    for c in ".".join(_to_unicode(x) for x in host.split(".")):
        c = _LOOK_ALIKE.get(c, c)
        out.append(unicodedata.normalize("NFD", c)[0])
    return "".join(out)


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


def _link_opener(recorder):
    """Opens web pages and nothing else: a link may redirect to ftp:// or file://."""
    opener = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler(), urllib.request.UnknownHandler(), urllib.request.HTTPHandler(),
              urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(), recorder,
              urllib.request.HTTPErrorProcessor()):
        opener.add_handler(h)
    opener.addheaders = [("User-Agent", "Mozilla/5.0 (l53s-multitool link scan)")]
    return opener


def _follow(url):
    """Open the link and its redirects: (every address on the way, status, error)."""
    recorder, status, error = _RedirectRecorder(), None, None
    final = url
    try:
        with _link_opener(recorder).open(url, timeout=10) as r:
            final, status = r.geturl(), r.getcode()
    except urllib.error.HTTPError as e:
        final, status = e.url or url, e.code
        e.close()
    except Exception as e:
        final = recorder.hops[-1] if recorder.hops else url
        reason = getattr(e, "reason", None)
        error = type(reason if isinstance(reason, Exception) else e).__name__
    return list(dict.fromkeys([url, *recorder.hops, final])), status, error


_WEIGHT = {"high": 3, "med": 2, "low": 1}


def _verdict(flags):
    score = sum(_WEIGHT[f["sev"]] for f in flags)
    if any(f["sev"] == "high" for f in flags):
        return "high"
    # a brand name (2) needs one more sign to get to "med"
    return "med" if score >= 3 else "low" if score else "clean"


def scan_link(url, fetch=False):
    """Analyse a link for common phishing/scam traits.

    By default this is URL-ONLY: the link is never opened, so nothing is sent to
    the site and the sender of a targeted phishing link cannot learn that you
    looked at it. Pass fetch=True to also follow the link's redirects — that
    DOES open the link from your own IP — for a deeper check of where it lands."""
    try:
        _, _, address, typed = read_link(url)
    except LinkError as e:
        if str(e) == "empty":
            raise ValueError("empty") from None
        url, scheme = url.strip(), str(e)
        flags = [] if scheme == "invalid" else [{"sev": "high" if _RISKY_SCHEMES.fullmatch(scheme) else "low",
                                                 "code": "scheme", "info": scheme + ":"}]
        return {"input": url, "final": url, "chain": [url], "fetched": False, "status": None, "err": "invalid",
                "flags": flags, "verdict": "high" if _verdict(flags) == "high" else "invalid"}
    chain, status, err = _follow(_ascii_url(address)) if fetch else ([address], None, None)
    # every address on the way counts, not just the last one: a page in between can do harm too
    flags, verdict = [], "clean"
    for i, step in enumerate(chain):
        found = _scan_flags(step, typed if i == 0 else i == len(chain) - 1)
        verdict = max(verdict, _verdict(found), key=("clean", "low", "med", "high").index)
        flags += [f for f in found if f not in flags]
    if len(chain) >= 5:
        flags.append({"sev": "low", "code": "redir", "info": str(len(chain) - 1)})
    if err or (status or 0) >= 400:        # nobody has seen what is behind it
        flags.append({"sev": "low", "code": "failed", "info": err or f"HTTP {status}"})
    if verdict == "clean" and flags:
        verdict = "low"
    return {"input": address, "final": chain[-1], "chain": chain, "fetched": fetch,
            "status": status, "err": err, "flags": flags, "verdict": verdict}


def _ascii_url(url):
    """The address as it goes over the line."""
    return urllib.parse.quote(url, safe="%/:=&?~#+!$,;'@()*[]")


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


def _brand_typo(host):
    """The brand a host imitates with characters that look the same (paypa1.com, rnicrosoft.com,
    pаypal.com with a foreign letter), or None."""
    plain = _plain_letters(host)
    variants = {plain, *(plain.replace("0", "o").replace("1", x) for x in "li")}
    for brand in _BRANDS:
        if brand not in host and any(brand in v for v in variants):
            return brand
        # only as a word of its own: "rn" is also in ordinary names (stearns.com)
        if brand in re.split(r"[.-]", plain.replace("rn", "m").replace("vv", "w")) and brand not in plain:
            return brand
    return None


def _brand_ending(reg):
    """The brand whose real name stands in front of an ending it doesn't use (paypal.co)."""
    name, _, ending = reg.partition(".")
    if name not in _BRANDS or reg in _BRAND_OTHER_DOMAINS or ending == "com" or ending in _MULTI_TLDS:
        return None
    return None if len(ending) == 2 and ending not in _ODD_COUNTRIES and ending not in _BAD_TLDS else name


def _scan_flags(url, mind_http):
    """The warning signs of one address. mind_http: whether "no HTTPS" counts here — only if the
    user has typed http://, or a redirect ended there."""
    flags = []

    def add(sev, code, info=""):
        flags.append({"sev": sev, "code": code, "info": info})

    try:
        scheme, host, address, _ = read_link(url)
    except LinkError as e:                 # a redirect to something that is no web page
        add("high", "scheme", str(e) + ("" if str(e) == "invalid" else ":"))
        return flags
    netloc = urllib.parse.urlsplit(address).netloc
    if "@" in netloc:
        add("high", "at")
    if _is_ip_host(host, netloc.rpartition("@")[2]):
        add("high", "ip", host)
    if foreign := _foreign_letters(host):
        code, readable = foreign
        add("high" if code == "puny" else "low", code, host if readable == host else f"{readable} = {host}")
    if mind_http and scheme == "http":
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
    elif typo := _brand_typo(host):
        add("high", "typo", typo)
    elif _brand_ending(reg):
        add("med" if tld in _ODD_COUNTRIES else "low", "ending", reg)
    port = urllib.parse.urlsplit(address).port
    if port and port not in (80, 443):
        add("low", "port", str(port))
    return flags


# ── the terminal ──
@lru_cache(8192)
def _cells(ch):
    """How many columns a character takes in a console: 0 (belongs to the one before it), 1 or 2."""
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


# what a console sends: text, or one of these. A sequence that isn't complete yet matches none.
_VT_RE = re.compile(r"(?P<text>[^\x00-\x1f\x7f]+)|\x1b\[(?P<mark>[<-?]?)(?P<params>[0-9;:]*)[ -/]*(?P<csi>[@-~])"
                    r"|\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[ -/]+[0-~]|\x1b(?P<esc>[0-OQ-WYZ\\`-~])"
                    r"|(?P<control>[\x00-\x1a\x1c-\x1f\x7f])")

PLAIN = (None, None, False, False, False, False, False)      # style: text and background color, then:
_STYLE = {1: (2, True), 2: (3, True), 22: (2, False), 4: (4, True), 24: (4, False),      # bold, dim, underlined,
          7: (5, True), 27: (5, False), 9: (6, True), 29: (6, False)}                    # swapped colors, struck through


@lru_cache(4096)
def _restyle(style, params):
    """The style after the escape code `ESC [ params m`. Colors: a number of the 256, or "#rrggbb"."""
    style, codes = list(style), [int(p or 0) for p in re.sub(r":+", ":", params).replace(":", ";").split(";")]
    while codes:
        code = codes.pop(0)
        if code == 0:
            style = list(PLAIN)
        elif code in _STYLE:
            place, on = _STYLE[code]
            style[place] = on
            if code == 22:
                style[3] = False
        elif code in (38, 48):
            kind = codes.pop(0) if codes else 0
            if kind == 5 and codes:
                style[code == 48] = min(codes.pop(0), 255)
            elif kind == 2 and len(codes) >= 3:
                style[code == 48] = "#%02x%02x%02x" % tuple(min(c, 255) for c in codes[:3])
                del codes[:3]
        elif code in (39, 49):
            style[code == 49] = None
        elif 30 <= code <= 37 or 90 <= code <= 97:
            style[0] = code - 30 if code < 90 else code - 82
        elif 40 <= code <= 47 or 100 <= code <= 107:
            style[1] = code - 40 if code < 100 else code - 92
    return tuple(style)


class _Line:
    """One line of the screen: for every column a character ("": the second half of a wide one) and a style."""
    __slots__ = ("chars", "styles")

    def __init__(self):
        self.chars, self.styles = [], []

    def reach(self, x):
        missing = x - len(self.chars)
        if missing > 0:
            self.chars += [" "] * missing
            self.styles += [PLAIN] * missing

    def cut(self, x):
        """Column x becomes a border: of a wide character that lies across it, nothing is left."""
        if 0 < x < len(self.chars) and self.chars[x] == "":
            self.chars[x - 1] = self.chars[x] = " "

    def put(self, x, text, style):
        """text: a string, or a list with one entry per column."""
        end = x + len(text)
        self.reach(x)
        self.cut(x)
        self.cut(end)
        self.chars[x:end] = text
        self.styles[x:end] = [style] * len(text)

    def erase(self, start, end, style):
        self.cut(start)
        self.cut(end)
        if style is PLAIN and end >= len(self.chars):
            del self.chars[start:], self.styles[start:]
        elif start < end:
            self.put(start, " " * (end - start), style)

    def runs(self, cursor=None):
        """[(text, style, whether the cursor stands there)]."""
        chars, styles = self.chars, self.styles
        if cursor is not None and cursor >= len(chars):
            missing = cursor + 1 - len(chars)
            chars, styles = chars + [" "] * missing, styles + [PLAIN] * missing
        cuts = [i for i in range(1, len(chars)) if styles[i] != styles[i - 1]]
        if cursor is not None:
            cursor -= cursor > 0 and chars[cursor] == ""         # a wide one is marked as a whole
            behind = cursor + 1 + (chars[cursor + 1:cursor + 2] == [""])
            cuts = sorted({*cuts, cursor, behind} - {0, len(chars)})
        return [("".join(chars[a:b]), styles[a], a == cursor) for a, b in zip([0, *cuts], [*cuts, len(chars)]) if b > a]


class Screen:
    """What a console shows: takes the stream of text and escape codes and keeps the lines, those
    that have moved out at the top too. Lines are counted from the start and keep their number, so
    a view only has to exchange the changed ones, see take()."""

    def __init__(self, cols=80, rows=25, history=5000):
        self.cols, self.rows, self.history = max(2, cols), max(2, rows), history
        self.first = self.top = 0          # the number of the oldest line, and of the first one on the screen
        self._lines = [_Line() for _ in range(self.rows)]
        self._changed = set(range(self.rows))
        self._rest, self._cursor_was, self._news = "", None, False
        self._reset()

    def _reset(self):
        self.x = self.y = 0
        self.style, self._saved, self._other = PLAIN, (0, 0, PLAIN), None
        self._full = False                 # the last column is written: the next character wraps
        self._from, self._to = 0, self.rows - 1          # the part that scrolls
        self._wrap = self.cursor = True
        self.app_keys = self.bracketed = False

    # ── lines ──
    def _at(self, y):
        self._changed.add(self.top + y)
        return self._lines[self.top - self.first + y]

    def _blank(self):
        """The style of erased places: only the background color stays."""
        return PLAIN if self.style[1] is None else (None, self.style[1], *PLAIN[2:])

    def _scroll(self, start, end, n, delete=False):
        """Move the lines start…end of the screen up by n (down if negative). delete: those that
        move out at the top are gone, instead of being the newest part of the history."""
        n = max(-(end - start + 1), min(n, end - start + 1))
        if n > 0 and not delete and start == 0 and end == self.rows - 1 and self._other is None:
            self._lines += [_Line() for _ in range(n)]
            self.top += n
            self._changed.update(range(self.top + self.rows - n, self.top + self.rows))
            if len(self._lines) > self.history + self.rows + 500:
                self._forget(self.top - self.history)
            return
        base = self.top - self.first
        part = self._lines[base + start:base + end + 1]
        new = [_Line() for _ in range(abs(n))]
        self._lines[base + start:base + end + 1] = part[n:] + new if n >= 0 else new + part[:n]
        self._changed.update(range(self.top + start, self.top + end + 1))

    def _forget(self, before):
        """Drop the lines older than this one."""
        if before > self.first:
            del self._lines[:before - self.first]
            self.first = before

    def forget_history(self):
        self._forget(self.top)

    def _line_feed(self):
        self._full = False
        if self.y == self._to:
            self._scroll(self._from, self._to, 1)
        elif self.y < self.rows - 1:
            self.y += 1

    # ── what arrives ──
    def feed(self, text):
        """Returns what the console wants to be answered (mostly nothing)."""
        data, pos, answers = self._rest + text, 0, []
        while pos < len(data):
            m = _VT_RE.match(data, pos)
            if m is None:
                if len(data) - pos < 4096:
                    break                  # goes on with the next piece
                pos += 1                   # nothing we know: drop its ESC
                continue
            pos = m.end()
            if m["text"]:
                self._write(m["text"])
            elif m["csi"]:
                self._csi(m["mark"], m["params"], m["csi"], answers)
            elif m["control"]:
                self._control(m["control"])
            elif m["esc"]:
                self._escape(m["esc"])
        self._rest = data[pos:]
        return "".join(answers)

    def _write(self, text):
        self._news = self._news or not text.isspace()
        if text.isascii() or all(_cells(ch) == 1 for ch in text):
            while text:
                self._make_room(1)
                part, text = text[:self.cols - self.x], text[self.cols - self.x:]
                self._put(part)
            return
        for ch in text:
            n = _cells(ch)
            if n:
                self._make_room(n)
                self._put([ch, ""][:n])
            else:                          # an accent, or a part of an emoji
                line, x = self._at(self.y), self.x if self._full else self.x - 1
                if 0 < x < len(line.chars) and line.chars[x] == "":
                    x -= 1
                if 0 <= x < len(line.chars) and len(line.chars[x]) < 8:
                    line.chars[x] += ch

    def _make_room(self, n):
        if self._full or self.x + n > self.cols:
            if self._wrap:
                self.x = 0
                self._line_feed()
            else:
                self.x, self._full = self.cols - n, False

    def _put(self, part):
        self._at(self.y).put(self.x, part, self.style)
        self.x += len(part)
        if self.x >= self.cols:
            self.x, self._full = self.cols - 1, True

    def _control(self, ch):
        if ch == "\r":
            self.x, self._full = 0, False
        elif ch in "\n\v\f":
            self._line_feed()
        elif ch == "\b":
            self.x, self._full = max(0, self.x - 1), False
        elif ch == "\t":
            self.x = min(self.cols - 1, self.x // 8 * 8 + 8)

    def _escape(self, ch):
        if ch == "7":
            self._saved = (self.x, self.y, self.style)
        elif ch == "8":
            self._back()
        elif ch in "DE":
            self.x = 0 if ch == "E" else self.x
            self._line_feed()
        elif ch == "M":
            if self.y == self._from:
                self._scroll(self._from, self._to, -1)
            else:
                self._go(self.x, self.y - 1)
        elif ch == "c":
            self._other_screen(False)
            self._reset()
            self._erase_screen(0, self.rows)

    def _go(self, x, y):
        self.x, self.y, self._full = max(0, min(x, self.cols - 1)), max(0, min(y, self.rows - 1)), False

    def _back(self):
        x, y, self.style = self._saved
        self._go(x, y)

    def _erase_screen(self, start, end):
        for y in range(start, end):
            self._at(y).erase(0, self.cols, self._blank())

    def _csi(self, mark, params, code, answers):
        if code == "m":
            if not mark:
                self.style = _restyle(self.style, params)
            return
        if mark:
            if mark == "?" and code in "hl":
                for number in params.split(";"):
                    self._mode(number, code == "h")
            return
        p = [min(int(n or 0), 9999) for n in params.replace(":", ";").split(";")]
        n, x, y = max(1, p[0]), self.x, self.y
        if code in "Hf":
            self._go((p[1] if len(p) > 1 else 1) - 1, n - 1)
        elif code in "AF":
            self._go(0 if code == "F" else x, max(y - n, self._from if y >= self._from else 0))
        elif code in "BEe":
            self._go(0 if code == "E" else x, min(y + n, self._to if y <= self._to else self.rows))
        elif code in "Ca":
            self._go(x + n, y)
        elif code == "D":
            self._go(x - n, y)
        elif code in "G`":
            self._go(n - 1, y)
        elif code == "d":
            self._go(x, n - 1)
        elif code == "K":
            self._at(y).erase(x if p[0] == 0 else 0, x + 1 if p[0] == 1 else self.cols, self._blank())
        elif code == "J":
            if p[0] == 3:
                self.forget_history()
            elif p[0] == 2:
                self._erase_screen(0, self.rows)
            elif p[0] == 1:
                self._erase_screen(0, y)
                self._at(y).erase(0, x + 1, self._blank())
            else:
                self._at(y).erase(x, self.cols, self._blank())
                self._erase_screen(y + 1, self.rows)
        elif code == "X":
            self._at(y).erase(x, min(x + n, self.cols), self._blank())
        elif code in "P@":
            line = self._at(y)
            n = min(n, self.cols - x)
            line.reach(x)
            line.cut(x)
            if code == "P":
                line.cut(x + n)
                del line.chars[x:x + n], line.styles[x:x + n]
            else:
                line.cut(self.cols - n)
                line.chars[x:x], line.styles[x:x] = [" "] * n, [self._blank()] * n
                del line.chars[self.cols:], line.styles[self.cols:]
        elif code in "LM":
            if self._from <= y <= self._to:
                self._scroll(y, self._to, n if code == "M" else -n, delete=True)
                self.x = 0
        elif code in "ST":
            self._scroll(self._from, self._to, n if code == "S" else -n)
        elif code == "b":
            line = self._at(y)
            before = self.x if self._full else self.x - 1
            if 0 <= before < len(line.chars) and line.chars[before]:
                self._write(line.chars[before] * min(n, self.cols * self.rows))
        elif code == "r":
            start, end = n - 1, min(p[1] if len(p) > 1 and p[1] else self.rows, self.rows) - 1
            if start < end:
                self._from, self._to = start, end
                self._go(0, 0)
        elif code == "s":
            self._saved = (x, y, self.style)
        elif code == "u":
            self._back()
        elif code == "c":                  # a new Windows 11 asks this first and waits for the answer
            answers.append("\x1b[?61;6;7;21;22;28;32c")
        elif code == "n" and p[0] in (5, 6):
            answers.append("\x1b[0n" if p[0] == 5 else f"\x1b[{y + 1};{x + 1}R")

    def _mode(self, number, on):
        if number == "1":
            self.app_keys = on
        elif number == "7":
            self._wrap = on
        elif number == "25":
            self.cursor = on
        elif number == "2004":
            self.bracketed = on
        elif number in ("47", "1047", "1049"):
            self._other_screen(on)

    def _other_screen(self, on):
        """Programs such as editors draw on a second screen without history, and what was there
        before comes back at their end."""
        if on == (self._other is not None):
            return
        base = self.top - self.first
        if on:
            self._other = self._lines[base:], (self.x, self.y, self.style)
            self._lines[base:] = [_Line() for _ in range(self.rows)]
        else:
            lines, self._saved = self._other
            self._lines[base:] = (lines + [_Line() for _ in range(self.rows)])[:self.rows]
            self._other = None
            self._back()
        self._changed.update(range(self.top, self.top + self.rows))

    # ── the view ──
    def resize(self, cols, rows):
        """The console draws its screen again after that, for the new size."""
        cols, rows = max(2, cols), max(2, rows)
        while self.rows > rows:            # empty lines below the cursor go first, then the upper ones move out
            if self._other is not None or (self.y < self.rows - 1 and not "".join(self._lines[-1].chars).strip()):
                self._lines.pop()
            else:
                self.top += 1
                self.y = max(0, self.y - 1)
            self.rows -= 1
        while self.rows < rows:
            self._lines.append(_Line())
            self.rows += 1
            self._changed.add(self.top + self.rows - 1)
        self.cols, self._from, self._to = cols, 0, rows - 1
        self._go(self.x, self.y)

    def take(self):
        """What a view has to draw since the last time: the lines first…end exist, `lines` are
        those that look different: [(number, runs)]. news: whether a program has written something."""
        end, cursor = self.top + self.rows, self.top + self.y if self.cursor else None
        numbers = {n for n in self._changed | {cursor, self._cursor_was} if n is not None and self.first <= n < end}
        lines = [(n, self._lines[n - self.first].runs(self.x if n == cursor else None)) for n in sorted(numbers)]
        news, self._news, self._changed, self._cursor_was = self._news, False, set(), cursor
        return types.SimpleNamespace(first=self.first, end=end, lines=lines, news=news, app_keys=self.app_keys)


class ShellSession:
    """A shell in a console of its own, so everything runs in it as in the window of CMD or
    PowerShell: live displays, questions, Tab, the arrow keys, Ctrl+C. `screen` is what it shows.
    on_output(session) says that there is something new to take(), on_exit(session) follows once
    at the end; both are called from another thread."""

    def __init__(self, shell="cmd", cols=100, rows=30, on_output=None, on_exit=None):
        self.shell, self.on_output, self.on_exit = shell, on_output, on_exit
        self.alive, self.screen = True, Screen(cols, rows)
        self._lock, self._told, self._typed = threading.Lock(), False, queue.SimpleQueue()
        self._taken, self._ahead = threading.Event(), 0
        self.proc = PseudoConsole(f'"{system_path("powershell.exe" if shell == "powershell" else "cmd.exe")}"', cols, rows,
                                  env=fresh_env(), cwd=str(Path.home()))
        for work in (self._read_loop, self._write_loop):
            threading.Thread(target=work, daemon=True).start()

    def _read_loop(self):
        dec = codecs.getincrementaldecoder("utf-8")("replace")       # a character may be cut in two
        try:
            while data := self.proc.read():
                self.show(dec.decode(data))
                self._ahead += len(data)
                if self._ahead > 1 << 15:  # a flood of output: let the view keep up, or the window hangs
                    self._taken.clear()
                    self._taken.wait(0.5)
                    self._ahead = 0
        finally:
            self.alive = False
            self._typed.put(None)
            if self.on_exit:
                self.on_exit(self)

    def _write_loop(self):
        while (text := self._typed.get()) is not None:
            self.proc.write(text.encode("utf-8", "replace"))

    def show(self, text):
        """Put something on the screen, as if the shell had written it."""
        with self._lock:
            answer = self.screen.feed(text)
            tell, self._told = not self._told, True
        if answer:
            self.write(answer)
        if tell and self.on_output:
            self.on_output(self)

    def take(self):
        with self._lock:
            self._told = False
            new = self.screen.take()
        self._taken.set()
        return new

    def write(self, text):
        """What the user types: characters, and escape codes for the other keys."""
        if self.alive:
            self._typed.put(text)

    def paste(self, text):
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", re.sub(r"\r?\n", "\r", text))
        self.write(f"\x1b[200~{text}\x1b[201~" if self.screen.bracketed else text)

    def run(self, commands):
        """Type one or more commands, each with Enter. What a program is still busy with waits."""
        self.write("".join(line + "\r" for line in commands.split("\n")))

    def resize(self, cols, rows):
        with self._lock:
            if (cols, rows) == (self.screen.cols, self.screen.rows):
                return
            self.screen.resize(cols, rows)
        self.proc.resize(cols, rows)

    def clear(self):
        """Empty the screen, and the lines above it. May block for a moment. A program that is
        running keeps its screen, only it knows what is on there."""
        idle = self.alive and not self.busy()
        with self._lock:
            self.screen.forget_history()
        if idle:
            self.write("\x1b")             # whatever is typed already must not become a part of "cls"
            time.sleep(0.1)
            self.run("cls")
        elif self.on_output:
            self.on_output(self)

    def running(self):
        """[(pid, name)] of what runs in the shell, without the shell itself."""
        return [(pid, name) for pid, name in descendants(self.proc.pid) if name.lower() != "conhost.exe"]

    def busy(self):
        """[(pid, name)] of what the shell waits for: running() without programs that have a
        window instead of the console, and without what those have started."""
        found = self.running()
        apart = {pid for pid, _ in found if window_program(program_path(pid))}
        for pid in list(apart):
            apart.update(child for child, _ in descendants(pid))
        return [(pid, name) for pid, name in found if pid not in apart]

    def stop(self, patience=1.5):
        """Ctrl+C, and what is still there after a moment is ended, but no program with a window
        of its own. Blocks. Returns how many programs that were."""
        found = [pid for pid, _ in self.busy()]
        self.write("\x03")
        end = time.monotonic() + patience
        while found and time.monotonic() < end:
            time.sleep(0.1)
            found = [pid for pid, _ in self.busy() if pid in found]
        return sum(end_process(pid) for pid in found)

    def close(self):
        """End the shell and what runs in its console. Programs with a window of their own stay
        open, as they do when a window of CMD is closed."""
        self.alive = False
        self.proc.close()


# ── admin / elevation ──
RESTARTED = "--restarted"       # the older window is just closing, so wait for it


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
        exe, params = sys.executable, RESTARTED
    else:
        exe = _pythonw()
        params = f'"{os.path.abspath(sys.argv[0])}" {RESTARTED}'
    workdir = os.path.dirname(os.path.abspath(sys.argv[0])) or None
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"      # see fresh_env()
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
    if int(rc) <= 32:
        raise OSError("elevation was cancelled or failed")
