import os, sys, time, json, shutil, socket, hashlib, string, platform, subprocess, heapq, ctypes
import urllib.request
from pathlib import Path
from collections import defaultdict

from l53s_ui.storage import data_file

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


def _ps(script):
    """Run a PowerShell script hidden and return stdout, or '' on any failure."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=0x08000000, timeout=20)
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


def drives():
    result = []
    for letter in string.ascii_uppercase:
        d = f"{letter}:\\"
        if os.path.exists(d):
            try:
                u = shutil.disk_usage(d)
                result.append((d, u.used, u.total))
            except OSError:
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


def sort_plan(folder, name_of):
    plan = []
    for f in folder.iterdir():
        if f.is_file():
            cat = next((c for c, exts in CATEGORIES.items() if f.suffix.lower() in exts), "c_other")
            plan.append((f, folder / name_of(cat)))
    return plan


def apply_sort(plan):
    moved, errors = 0, []
    for f, target in plan:
        target.mkdir(exist_ok=True)
        dest, i = target / f.name, 1
        while dest.exists():
            dest = target / f"{f.stem} ({i}){f.suffix}"
            i += 1
        try:
            shutil.move(f, dest)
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
    by_size = defaultdict(list)
    for root, _, files in os.walk(folder):
        for name in files:
            p = Path(root) / name
            try:
                if (s := p.stat().st_size) > 0:
                    by_size[s].append(p)
            except OSError:
                pass
    candidates = [p for g in by_size.values() if len(g) > 1 for p in g]
    by_hash = defaultdict(list)
    for i, p in enumerate(candidates, 1):
        progress(i / len(candidates))
        try:
            by_hash[file_hash(p)].append(p)
        except OSError:
            pass
    groups = [g for g in by_hash.values() if len(g) > 1]
    return sorted(((g[0].stat().st_size, g) for g in groups), key=lambda x: -x[0])


class _SHFILEOP(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_void_p),
                ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_void_p)]


def to_recycle_bin(paths):
    buf = ctypes.create_unicode_buffer("\0".join(str(Path(p).resolve()) for p in paths) + "\0\0")
    op = _SHFILEOP(wFunc=3, pFrom=ctypes.addressof(buf), fFlags=0x40 | 0x10 | 0x4 | 0x400)  # delete, undo, silent
    if code := ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)):
        raise OSError(f"SHFileOperation {code}")
    return sum(not Path(p).exists() for p in paths)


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
    r = subprocess.run(["ping", "-n", "4", host], capture_output=True, text=True, encoding="oem",
                       errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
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
            t0, total = time.time(), 0
            with urllib.request.urlopen(req, timeout=30) as r:
                while chunk := r.read(1 << 16):
                    total += len(chunk)
            secs = time.time() - t0
            return total * 8 / secs / 1e6, total, secs
        except Exception as e:
            error = e
    raise error


# ── cleanup ──
def empty_folders(folder):
    return [Path(r) for r, _, _ in os.walk(folder, topdown=False) if Path(r) != folder and not os.listdir(r)]


def remove_folders(folders):
    n = 0
    for f in folders:
        try:
            f.rmdir()
            n += 1
        except OSError:
            pass
    return n


def temp_dir():
    return Path(os.environ["TEMP"])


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


def load_notes():
    try:
        data = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
        return [n for n in data if isinstance(n, dict) and n.get("name") and n.get("path")]
    except Exception:
        return []


def save_notes(notes):
    NOTES_FILE.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


# ── backup / restore ──
# Everything the tool stores lives flat in one folder (DATA_DIR = %APPDATA%\l53s):
# notes, settings, language and anything added in future versions. A backup simply
# zips that folder; a restore unzips it back — so new data is covered automatically.
import zipfile
from l53s_ui.storage import DATA_DIR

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
        DATA_DIR.mkdir(parents=True, exist_ok=True)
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


# ── live sensors: CPU load + temperatures (best-effort on Windows) ──
_SENSOR_PS = r"""
$load = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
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
[ordered]@{ load = $load; cpu_temp = $ctemp; disks = $disks } | ConvertTo-Json -Depth 4 -Compress
"""


def _nvidia_temps():
    """GPU name + temperature via nvidia-smi (ships with the NVIDIA driver). [] if absent."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,temperature.gpu",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, creationflags=0x08000000, timeout=8)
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
    """Live readings: CPU load %, CPU temp (if exposed), GPU temps (NVIDIA), disk temps (SMART).
    Everything is best-effort — Windows hides most temps without admin / extra drivers."""
    info = {"cpu_load": None, "cpu_temp": None, "gpus": [], "disks": []}
    try:
        d = json.loads(_ps(_SENSOR_PS))
        info["cpu_load"] = d.get("load")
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


def _launch_cmd():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = str(Path(__file__).resolve().parent / "main.py")
    return f'"{sys.executable}" "{script}"'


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


# ── uninstall: remove autostart, all app data, and the whole extracted folder ──
_MARKERS = {"build_exe.bat", "main.py", "pages.py", "media.py", "l53s_ui", "Multitool.spec"}


def _program_root():
    """The extracted Multitool folder to delete on uninstall, or None when the program
    sits loose in a shared folder (then we only remove the exe, never the folder)."""
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).parent
        # built in place → .../Multitool/dist/Multitool.exe: remove the whole project
        if folder.name.lower() == "dist" and any((folder.parent / m).exists() for m in _MARKERS):
            return folder.parent
        # exe lives inside the extracted folder (has project files next to it)
        if any((folder / m).exists() for m in _MARKERS):
            return folder
        return None
    root = Path(__file__).resolve().parent
    return root if any((root / m).exists() for m in _MARKERS) else None


def uninstall():
    """Remove the autostart entry, delete all app data in %APPDATA%\\l53s, and the whole
    extracted Multitool folder. Backups the user saved elsewhere are NOT touched."""
    try:
        set_autostart(False)
    except Exception:
        pass
    try:
        shutil.rmtree(DATA_DIR, ignore_errors=True)
    except Exception:
        pass
    root = _program_root()
    exe = Path(sys.executable) if getattr(sys, "frozen", False) else None
    tmp = Path(os.environ.get("TEMP", os.environ.get("TMP", ".")))
    bat = tmp / "l53s_uninstall.bat"
    target = str(root) if root is not None else None
    lines = ["@echo off", "ping 127.0.0.1 -n 3 >nul"]
    if target:
        # the running exe locks itself; retry the delete until the process has exited
        lines += ["set tries=0",
                  ":retry",
                  f'rmdir /s /q "{target}" >nul 2>&1',
                  f'if not exist "{target}" goto done',
                  "set /a tries+=1",
                  "if %tries% geq 20 goto done",
                  "ping 127.0.0.1 -n 2 >nul",
                  "goto retry",
                  ":done"]
    elif exe is not None:
        lines.append(f'del /f /q "{exe}" >nul 2>&1')
    lines.append('del /f /q "%~f0"')
    bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000, cwd=str(tmp))
    return True


# ── update check against GitHub releases ──
_REPO = "l53s/Multitool-by-l53s"


def _ver_tuple(s):
    parts = []
    for p in str(s).lstrip("vV").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(num) if num else 0)
    return tuple(parts) or (0,)


def check_update(current):
    """Compare the installed version to the latest GitHub release.
    Returns {available, current, latest, url, exe_url} or {error:...}."""
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{_REPO}/releases/latest",
            headers={"User-Agent": "l53s-multitool", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"error": str(e)}
    latest = data.get("tag_name", "") or ""
    exe_url = None
    for a in data.get("assets", []) or []:
        if (a.get("name", "") or "").lower().endswith(".exe"):
            exe_url = a.get("browser_download_url")
            break
    return {"available": _ver_tuple(latest) > _ver_tuple(current),
            "current": current, "latest": latest,
            "url": data.get("html_url", f"https://github.com/{_REPO}/releases/latest"),
            "exe_url": exe_url}


def do_update(exe_url):
    """Download a new .exe release asset and self-replace via a batch, then relaunch.
    Only works on a frozen exe when the release ships an .exe asset."""
    if not (getattr(sys, "frozen", False) and exe_url):
        raise RuntimeError("no-exe")
    exe = Path(sys.executable)
    new = exe.with_name(exe.stem + "_new.exe")
    req = urllib.request.Request(exe_url, headers={"User-Agent": "l53s-multitool"})
    with urllib.request.urlopen(req, timeout=180) as r, open(new, "wb") as f:
        shutil.copyfileobj(r, f)
    bat = Path(os.environ.get("TEMP", str(exe.parent))) / "l53s_update.bat"
    bat.write_text(
        "@echo off\r\n"
        "ping 127.0.0.1 -n 3 >nul\r\n"
        f'move /y "{new}" "{exe}" >nul 2>&1\r\n'
        f'start "" "{exe}"\r\n'
        'del /f /q "%~f0"\r\n', encoding="utf-8")
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=0x08000000)
    return True
