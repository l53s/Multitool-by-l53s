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
import ipaddress
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

HOME = Path.home()
DOWNLOADS = HOME / "Downloads"

# Where l53s tools keep their data. core computes this itself (no GUI import) so the
# logic here stays testable without customtkinter/tkinter. The folder is created
# lazily, only when something is actually written — never on import.
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "l53s"


def data_file(name):
    return DATA_DIR / name


def _ensure_data_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)


CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010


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
        "cpu": f"{platform.processor()}  ·  {os.cpu_count()} Threads",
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


_prev_cpu = {"idle": 0, "total": 0}


def cpu_load():
    """Current CPU load in percent, or None until a baseline sample exists."""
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
    pi, pt = _prev_cpu["idle"], _prev_cpu["total"]
    _prev_cpu["idle"], _prev_cpu["total"] = i, total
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
$r = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$o = [ordered]@{
  cpu = $c.Name; cores = $c.NumberOfCores; threads = $c.NumberOfLogicalProcessors
  mhz = $c.MaxClockSpeed; ram = $r
  gpus = @($g | ForEach-Object {
    $dd = ''
    if ($_.DriverDate) { $dd = $_.DriverDate.ToString('yyyy-MM-dd') }
    [ordered]@{ name = $_.Name; driver = $_.DriverVersion; date = $dd }
  })
}
$o | ConvertTo-Json -Depth 4 -Compress
"""


def hardware():
    """CPU string, GPU list (name/driver/date) and total RAM, via one CIM query.
    Best-effort: returns a dict with empty parts if the query fails."""
    info = {"cpu": "", "gpus": [], "ram_total": 0}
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
    try:
        info["ram_total"] = int(d.get("ram") or 0)
    except (TypeError, ValueError):
        pass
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


# Drive enumeration via GetLogicalDrives + GetDriveTypeW, so empty card readers and
# disconnected network drives are never touched (no "no disk" dialog, no hang).
DRIVE_FIXED = 3
DRIVE_REMOVABLE = 2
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


def drives():
    """Fixed drives with (root, used, total). Removable drives are only included
    when they are actually ready (disk_usage succeeds under a silenced error mode)."""
    k32 = ctypes.windll.kernel32
    try:
        old = k32.SetErrorMode(_SEM_FAILCRITICALERRORS)   # no "no disk" popups
    except Exception:
        old = None
    result = []
    try:
        for d in _drive_letters((DRIVE_FIXED, DRIVE_REMOVABLE)):
            try:
                u = shutil.disk_usage(d)
                result.append((d, u.used, u.total))
            except OSError:
                pass
    finally:
        if old is not None:
            try:
                k32.SetErrorMode(old)
            except Exception:
                pass
    return result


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
        # reuse a category folder that already exists under another language's name
        for alias in aliases.get(cat, ()):
            if alias != target_name and (folder / alias).is_dir():
                target_name = alias
                break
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
def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def find_duplicates(folder, progress):
    """Group identical files by content. Each group is (size, [(path, mtime), ...])
    sorted oldest-first. Symlinks are skipped; hardlinks (same device+inode) are
    counted once — deleting them frees no space."""
    by_size = defaultdict(list)
    seen_inodes = set()
    for root, _, files in os.walk(folder):
        for name in files:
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
        progress(i / total)
        try:
            by_hash[(size, file_hash(p))].append((p, mtime))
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


def to_recycle_bin(paths):
    """Move paths to the Recycle Bin. Uses abspath (not resolve) so a symlink/junction
    is removed instead of its target. Returns how many are gone afterwards."""
    paths = [p for p in paths if p]
    if not paths:
        return 0
    joined = "\0".join(os.path.abspath(str(p)) for p in paths) + "\0\0"
    buf = ctypes.create_unicode_buffer(joined)
    op = _SHFILEOP(wFunc=3, pFrom=ctypes.addressof(buf), fFlags=_FOF_FLAGS)
    if code := ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)):
        raise OSError(f"SHFileOperation {code}")
    return sum(not os.path.exists(os.path.abspath(str(p))) for p in paths)


def biggest(folder, top):
    heap = []
    for root, _, files in os.walk(folder):
        for name in files:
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


def hashes(path):
    hs = {name: hashlib.new(name) for name in ("md5", "sha1", "sha256")}
    with open(path, "rb") as fh:
        while block := fh.read(1 << 20):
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


def port_open(host, port):
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex((host, port)) == 0


def speedtest():
    error = None
    for url in SPEED_URLS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                total, t0 = 0, None
                while chunk := r.read(1 << 16):
                    if t0 is None:
                        t0 = time.perf_counter()    # start timing at the first byte
                    total += len(chunk)
            secs = (time.perf_counter() - t0) if t0 is not None else 0
            if secs <= 0 or total <= 0:
                raise RuntimeError("no data")
            return total * 8 / secs / 1e6, total, secs
        except Exception as e:
            error = e
    raise error if error else RuntimeError("speedtest failed")


# ── cleanup ──
def empty_folders(folder):
    """All empty folders under `folder`, computed bottom-up: a folder counts as empty
    when it holds no files and every subfolder is itself empty (so a/b/c all-empty is
    reported whole). Unreadable folders are treated as not empty."""
    folder = Path(folder)
    empty = set()
    for root, dirs, files in os.walk(folder, topdown=False):
        r = Path(root)
        if r == folder:
            continue
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        has_file = bool(files)
        subdirs_all_empty = all((r / d) in empty for d in dirs)
        if not has_file and (not entries or subdirs_all_empty):
            empty.add(r)
    # deepest first, so a parent is removed only after its children
    return sorted(empty, key=lambda p: len(p.parts), reverse=True)


def remove_folders(folders):
    n = 0
    for f in sorted(folders, key=lambda p: len(Path(p).parts), reverse=True):
        try:
            Path(f).rmdir()
            n += 1
        except OSError:
            pass
    return n


def temp_dir():
    return Path(os.environ.get("TEMP") or os.environ.get("TMP") or HOME)


def old_temp_files():
    cutoff = time.time() - 86400
    files = []
    for r, _, fs in os.walk(temp_dir()):
        for name in fs:
            p = Path(r) / name
            try:
                st = p.stat()
                if st.st_mtime < cutoff:
                    files.append((p, st.st_size))
            except OSError:
                pass
    return files


def delete_files(files):
    freed = 0
    for p, s in files:
        try:
            p.unlink()
            freed += s
        except OSError:
            pass
    return freed


# ── notes ──
NOTES_FILE = data_file("multitool_notes.json")


def _atomic_write(path, text):
    """Write text to path atomically (write a temp file, then replace). Raises on failure."""
    _ensure_data_dir()
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_notes():
    try:
        data = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    notes = []
    for n in data:
        if isinstance(n, dict) and n.get("name") and n.get("path"):
            n["note"] = str(n.get("note") or "")        # tolerate null/missing notes
            notes.append(n)
    return notes


def save_notes(notes):
    _atomic_write(NOTES_FILE, json.dumps(notes, ensure_ascii=False, indent=2))


# ── backup / restore ──
# Everything the tool stores lives flat in one folder (DATA_DIR = %APPDATA%\l53s):
# notes, settings, language and anything added in future versions. A backup simply
# zips that folder; a restore unzips it back — so new data is covered automatically.
BACKUP_MARK = "l53s-multitool-backup"
_MANIFEST = "l53s-backup.json"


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
        _ensure_data_dir()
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


def _launch_cmd():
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
            winreg.SetValueEx(k, _RUN_NAME, 0, winreg.REG_SZ, _launch_cmd())
        else:
            try:
                winreg.DeleteValue(k, _RUN_NAME)
            except FileNotFoundError:
                pass


# ── uninstall ──
# A build drops this marker file in dist\ so uninstall can recognise a folder as a
# genuine, self-contained Multitool folder that is safe to remove whole.
_MULTITOOL_MARK = ".l53s-multitool"
# Data files that belong only to the Multitool. The shared files settings.json /
# language.txt may be used by other l53s tools, so they are kept.
_OWN_DATA_PREFIXES = ("multitool_", "l53s-multitool")


def _program_target():
    """What uninstall may delete on disk, as (kind, path):
      ('none', None)   — running from source: never delete any program files
      ('exe', path)    — a loose frozen exe: delete only the exe (+ its sidecars)
      ('folder', path) — a self-contained Multitool folder marked by .l53s-multitool
    The parent of dist\\ is never returned."""
    if not getattr(sys, "frozen", False):
        return ("none", None)
    exe = Path(sys.executable)
    folder = exe.parent
    if (folder / _MULTITOOL_MARK).exists():
        return ("folder", folder)
    return ("exe", exe)


def uninstall_info():
    """Describe what uninstall will remove, so the UI can show the exact path first."""
    kind, path = _program_target()
    return {"kind": kind, "path": str(path) if path else None,
            "frozen": bool(getattr(sys, "frozen", False))}


def _own_data_files():
    if not DATA_DIR.exists():
        return []
    out = []
    for f in DATA_DIR.iterdir():
        if f.is_file() and f.name.lower().startswith(_OWN_DATA_PREFIXES):
            out.append(f)
    return out


def uninstall():
    """Remove the autostart entry and the Multitool's own data, and — only when it is
    clearly a self-contained Multitool folder or a loose exe — the program itself.
    Shared l53s data (settings.json, language.txt) and the user's source code are
    never touched. Returns the path scheduled for deletion, or None."""
    try:
        set_autostart(False)
    except Exception:
        pass
    # delete only our own data files; drop the shared folder only if it ends up empty
    for f in _own_data_files():
        try:
            f.unlink()
        except OSError:
            pass
    try:
        if DATA_DIR.exists() and not any(DATA_DIR.iterdir()):
            DATA_DIR.rmdir()
    except OSError:
        pass

    kind, path = _program_target()
    if kind == "none" or path is None:
        return None

    tmp = Path(os.environ.get("TEMP", os.environ.get("TMP", ".")))
    bat = tmp / "l53s_uninstall.bat"
    lines = ["@echo off", "chcp 65001 >nul", "ping 127.0.0.1 -n 3 >nul"]
    if kind == "folder":
        target = _bat_escape(str(path))
        lines += ["set tries=0",
                  ":retry",
                  f'rmdir /s /q "{target}" >nul 2>&1',
                  f'if not exist "{target}" goto done',
                  "set /a tries+=1",
                  "if %tries% geq 20 goto done",
                  "ping 127.0.0.1 -n 2 >nul",
                  "goto retry",
                  ":done"]
    else:  # exe: remove the exe and its sidecar files, not the folder
        exe = Path(path)
        for sidecar in (exe, exe.with_name(exe.name + ".sha256"),
                        exe.parent / "Pin to Start for quick access.txt"):
            lines.append(f'del /f /q "{_bat_escape(str(sidecar))}" >nul 2>&1')
    lines.append('del /f /q "%~f0"')
    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=CREATE_NO_WINDOW, cwd=str(tmp))
    return str(path)


def _bat_escape(path):
    """Escape a filesystem path for safe use inside a .bat file (a literal % would
    otherwise be read as a variable)."""
    return path.replace("%", "%%")


# ── update check against GitHub releases ──
_REPO = "l53s/Multitool-by-l53s"


def _ver_tuple(s):
    parts = []
    for p in str(s).lstrip("vV").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) > 1 and parts[-1] == 0:    # 1.4.0 == 1.4, so trailing zeros don't matter
        parts.pop()
    return tuple(parts) or (0,)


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
        _silent_unlink(new)
        raise RuntimeError("no-permission")
    except Exception:
        _silent_unlink(new)
        raise RuntimeError("download-failed")
    if h.hexdigest().lower() != sha256.strip().lower():
        _silent_unlink(new)
        raise RuntimeError("checksum-mismatch")
    # swap in a batch: retry the move until the old exe's lock is gone, then relaunch;
    # if it never frees up, keep the old exe and clean the download away.
    bat = Path(os.environ.get("TEMP", str(exe.parent))) / "l53s_update.bat"
    old, nw = _bat_escape(str(exe)), _bat_escape(str(new))
    bat.write_text(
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
        'del /f /q "%~f0"\r\n', encoding="utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=CREATE_NO_WINDOW)
    return True


def _silent_unlink(path):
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


def parse_proxies(text):
    """Parse proxies out of pasted text or a file. Handles host:port, IP:port,
    host:port:user:pass (password may itself contain ':') and user:pass@host:port,
    with an optional scheme prefix."""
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
        parts = raw.split(":")
        if len(parts) >= 4 and user is None:            # host:port:user:pass (pass may hold ':')
            host, port, user = parts[0], parts[1], parts[2]
            pw = ":".join(parts[3:])
        elif len(parts) >= 2:                           # host:port
            host, port = parts[0], parts[1]
        else:
            continue
        if not host or not _HOST_RE.match(host) or not port.isdigit():
            continue
        p = int(port)
        if not (0 < p < 65536):
            continue
        key = (host.lower(), p, user)
        if key in seen:
            continue
        seen.add(key)
        out.append({"host": host, "port": p, "user": user, "pass": pw, "scheme": scheme})
    return out


def check_proxy(px, timeout=6):
    """Test one proxy by fetching our IP through it. Returns a result dict.
    The response must be a real IP address, so captive portals / HTML error pages
    that answer 200 are reported dead. HTTP/HTTPS (with or without auth) only."""
    host, port = px["host"], px["port"]
    scheme = (px.get("scheme") or "http").lower()
    label = f"{host}:{port}"
    if scheme.startswith("socks"):
        return {"proxy": label, "ok": False, "err": "socks_unsupported"}
    proxy_url = f"http://{host}:{port}"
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


def check_proxies(proxies, timeout=6, workers=25, on_result=None):
    """Check many proxies in parallel. Calls on_result(done, total, result) per proxy."""
    results, total = [], len(proxies)
    if not total:
        return results
    with ThreadPoolExecutor(max_workers=min(workers, total)) as ex:
        futs = [ex.submit(check_proxy, px, timeout) for px in proxies]
        for i, fut in enumerate(as_completed(futs), 1):
            r = fut.result()
            results.append(r)
            if on_result:
                on_result(i, total, r)
    return results


# ── phishing / scam link scanner ──
_SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "is.gd", "ow.ly", "buff.ly",
               "rebrand.ly", "cutt.ly", "rb.gy", "shorturl.at", "tiny.cc"}
_BRANDS = ("paypal", "amazon", "apple", "microsoft", "google", "netflix", "facebook",
           "instagram", "whatsapp", "sparkasse", "dkb", "steam", "discord", "coinbase",
           "binance", "ebay", "dhl", "telekom", "outlook", "office365")
# Official registrable domains per brand, for the ones that legitimately live on a
# domain whose second-level label isn't the brand name (e.g. outlook.live.com). When
# the brand label IS the registrable second level (paypal.com, amazon.co.uk) no entry
# is needed — that case is allowed automatically.
_BRAND_ALLOW = {
    "paypal": {"paypal.com", "paypal.me"},
    "amazon": {"amazon.com", "amazonaws.com", "media-amazon.com", "ssl-images-amazon.com", "primevideo.com"},
    "apple": {"apple.com", "icloud.com", "me.com", "mzstatic.com", "cdn-apple.com"},
    "microsoft": {"microsoft.com", "microsoftonline.com", "live.com", "office.com", "outlook.com",
                  "windows.com", "msn.com", "xbox.com", "bing.com", "sharepoint.com", "azure.com",
                  "office365.com", "microsoft365.com"},
    "outlook": {"outlook.com", "live.com", "office.com", "microsoft.com", "microsoftonline.com", "hotmail.com"},
    "office365": {"office.com", "office365.com", "microsoft.com", "microsoftonline.com", "microsoft365.com"},
    "google": {"google.com", "googleapis.com", "gstatic.com", "youtube.com", "goo.gl",
               "withgoogle.com", "googleusercontent.com", "ggpht.com"},
    "netflix": {"netflix.com", "nflximg.net", "nflxvideo.net", "nflxext.com"},
    "facebook": {"facebook.com", "fb.com", "fbcdn.net", "fbsbx.com", "meta.com"},
    "instagram": {"instagram.com", "cdninstagram.com"},
    "whatsapp": {"whatsapp.com", "whatsapp.net"},
    "steam": {"steampowered.com", "steamcommunity.com", "steamstatic.com", "valvesoftware.com"},
    "discord": {"discord.com", "discord.gg", "discordapp.com", "discord.media", "discordapp.net"},
    "ebay": {"ebay.com", "ebayimg.com", "ebaystatic.com"},
    "coinbase": {"coinbase.com", "cbhq.net"},
    "binance": {"binance.com", "binance.us"},
    "dhl": {"dhl.com", "dhl.de", "dpdhl.com"},
    "telekom": {"telekom.de", "telekom.com", "t-online.de"},
    "sparkasse": {"sparkasse.de"},
    "dkb": {"dkb.de", "dkb.ag"},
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
    """True if the host is an IPv4, IPv6 literal or a decimal/dword IP (e.g. 3232235777)."""
    if not host:
        return False
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host):
        return True
    if "]" in netloc or ":" in host:                    # IPv6 literal
        return True
    if host.isdigit() and int(host) > 255:              # decimal/dword IP
        return True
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
                "err": "invalid", "flags": [{"sev": "high", "code": "invalid", "info": ""}],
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
    elif score >= 3:
        verdict = "med"
    elif score >= 1:
        verdict = "low"
    else:
        verdict = "clean"
    return {"input": url, "final": final or url, "chain": chain, "fetched": fetched,
            "status": status, "err": err, "flags": flags, "verdict": verdict}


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
    # brand look-alike: the brand must appear as a whole label-word (split on '.'/'-'),
    # and the registrable domain must not be the brand's own or an allow-listed one.
    words = set()
    for lab in labels:
        for w in lab.split("-"):
            if w:
                words.add(w)
    sld = reg.split(".")[0] if reg else ""
    for brand in _BRANDS:
        if brand in words:
            if sld != brand and reg not in _BRAND_ALLOW.get(brand, ()):
                add("med", "brand", brand)
            break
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
class ShellSession:
    """A persistent PowerShell/CMD process with piped I/O. Output streams back
    through on_output(text) (called from a reader thread). State (cwd, env,
    variables) persists across commands within the session."""

    def __init__(self, shell="cmd", on_output=None):
        self.on_output = on_output
        self.alive = True
        if shell == "powershell":
            args = ["powershell", "-NoLogo", "-NoProfile", "-NoExit", "-Command", "-"]
            init = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                    "try{$PSStyle.OutputRendering='PlainText'}catch{}\r\n")
        else:
            # /Q disables cmd's own echo of piped commands, so a command the app
            # already printed doesn't appear a second time
            args = ["cmd.exe", "/Q"]
            init = "@echo off\r\nchcp 65001>nul\r\n"
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"            # Python children emit UTF-8 instead of cp1252
        env["PYTHONIOENCODING"] = "utf-8"  # so tools printing box-drawing/emoji don't crash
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
                if not data:
                    tail = dec.decode(b"", final=True)
                    if tail and self.on_output:
                        self.on_output(tail.replace("\r\n", "\n").replace("\r", ""))
                    break
                text = dec.decode(data)
                if text and self.on_output:
                    self.on_output(text.replace("\r\n", "\n").replace("\r", ""))
        except Exception:
            pass
        finally:
            self.alive = False

    def send(self, command):
        self.send_raw(command + "\r\n")

    def send_raw(self, text):
        try:
            self.proc.stdin.write(text.encode("utf-8", "replace"))
            self.proc.stdin.flush()
        except Exception:
            pass

    def close(self):
        self.alive = False
        pid = getattr(self.proc, "pid", None)
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        if pid:                                         # kill the shell AND its children
            try:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                               creationflags=CREATE_NO_WINDOW, capture_output=True, timeout=5)
            except Exception:
                pass
        for step in (self.proc.terminate, self.proc.kill):
            try:
                step()
            except Exception:
                pass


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
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params or None, workdir, 1)
    if int(rc) <= 32:
        raise OSError("elevation was cancelled or failed")
