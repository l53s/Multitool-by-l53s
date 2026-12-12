import os, time, json, shutil, socket, hashlib, string, platform, subprocess, heapq, ctypes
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


def open_in_explorer(path):
    p = Path(path)
    if p.is_dir():
        subprocess.Popen(["explorer", str(p)])
    else:
        subprocess.Popen(["explorer", "/select,", str(p)])
