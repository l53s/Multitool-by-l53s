"""The work behind the security and monitoring modules (GUI-free): connections, memory,
driver check, Wi-Fi, sandbox, camera/microphone and the VPN kill switch.

Windows is asked through its own functions, never by reading translated program output.
Every decision (what is suspicious, what is outdated, …) is a plain function on plain
data, so it can be tested anywhere."""
import collections
import ctypes
import functools
import hashlib
import io
import ipaddress
import os
import queue
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from core import fetch, fresh_env, launch_target_exists
from l53s_ui.jobs import check_cancel
from l53s_ui import winapi
from l53s_ui.winapi import dll, processes, run_hidden, system_path, windows_dir

u32, u16, u64, ptr = ctypes.c_uint32, ctypes.c_uint16, ctypes.c_uint64, ctypes.c_void_p


class GuardError(RuntimeError):
    """A problem with a text of its own; str(error) is the text key."""


@functools.lru_cache(maxsize=None)
@functools.lru_cache(maxsize=None)         # _func() keeps what it makes for each of them
def _dll(name):
    return dll(name)


@functools.lru_cache(maxsize=None)
def _func(dll, name, restype, *argtypes):
    """A Windows function with its signature, made once. dll[name] is an object of its own for
    every signature, so no thread can change the one another thread is using."""
    f = dll[name]
    f.restype, f.argtypes = restype, argtypes
    return f


def _run(program, *args):
    """Run a console program hidden. Returns (exit code, output)."""
    code, out, err = run_hidden(program, *args)
    return code, (out + err).strip()


# ── connections and open ports ──
TCP_STATES = {1: "CLOSED", 2: "LISTEN", 3: "SYN_SENT", 4: "SYN_RCVD", 5: "ESTABLISHED", 6: "FIN_WAIT1",
              7: "FIN_WAIT2", 8: "CLOSE_WAIT", 9: "CLOSING", 10: "LAST_ACK", 11: "TIME_WAIT", 12: "DELETE_TCB"}
_AF_INET, _AF_INET6 = 2, 23


def _table(func, family, table_class):
    """The raw bytes of a GetExtended…Table call."""
    size = u32(0)
    for _ in range(8):                     # the table may grow between the two calls
        buf = ctypes.create_string_buffer(size.value or 1)
        code = func(buf, ctypes.byref(size), 0, family, table_class, 0)
        if code == 0:
            return buf.raw[:size.value]
        if code != 122:                    # ERROR_INSUFFICIENT_BUFFER
            raise OSError(code, "GetExtendedTable")
        size.value += 1024
    return b""


def _port(value):
    return int.from_bytes(struct.pack("<I", value)[:2], "big")


def parse_rows(raw, proto, v6):
    """Rows of a TCP/UDP owner-pid table as dicts."""
    layout = {("tcp", False): "<I4sI4sII", ("tcp", True): "<16sII16sIIII",
              ("udp", False): "<4sII", ("udp", True): "<16sIII"}[proto, v6]
    step, out = struct.calcsize(layout), []
    if len(raw) < 4:
        return out
    for i in range(struct.unpack_from("<I", raw)[0]):
        if 4 + (i + 1) * step > len(raw):
            break
        f = struct.unpack_from(layout, raw, 4 + i * step)
        remote, rport, state = b"", 0, 0
        if proto == "udp":
            local, lport, pid = (f[0], f[2], f[3]) if v6 else f
        elif v6:
            local, _, lport, remote, _, rport, state, pid = f
        else:
            state, local, lport, remote, rport, pid = f
        out.append({"proto": proto, "local": str(ipaddress.ip_address(local)), "lport": _port(lport),
                    "remote": str(ipaddress.ip_address(remote)) if remote else "", "rport": _port(rport),
                    "state": TCP_STATES.get(state, ""), "pid": pid})
    return out


def process_names():
    """pid → program name of everything that runs (works without administrator rights)."""
    names = {pid: name for pid, _, name in processes()}
    return {**names, 0: "System Idle", 4: "System"} if names else {}


def connections():
    """Every TCP connection and every open TCP/UDP port, with the program it belongs to."""
    ip = _dll("iphlpapi")
    kinds = (("tcp", _func(ip, "GetExtendedTcpTable", u32, ptr, ptr, ctypes.c_int, u32, u32, u32), 5),
             ("udp", _func(ip, "GetExtendedUdpTable", u32, ptr, ptr, ctypes.c_int, u32, u32, u32), 1))
    names, out = process_names(), []
    for proto, func, table_class in kinds:
        for family in (_AF_INET, _AF_INET6):
            try:
                rows = parse_rows(_table(func, family, table_class), proto, family == _AF_INET6)
            except OSError:
                continue                   # e.g. no IPv6 on this PC
            for r in rows:
                r["program"] = names.get(r["pid"]) or f"PID {r['pid']}"
            out += rows
    return out


def _ip(text):
    a = ipaddress.ip_address(text.split("%")[0])
    return getattr(a, "ipv4_mapped", None) or a


def outgoing(conns):
    """Programs that talk to another device: [(program, [(address, port, in own network)])],
    the busiest program first. Connections within this PC don't count."""
    found = {}
    for c in conns:
        if c["proto"] != "tcp" or c["state"] in ("LISTEN", "CLOSED", "TIME_WAIT") or not c["remote"]:
            continue
        a = _ip(c["remote"])
        if a.is_loopback or a.is_unspecified:
            continue
        found.setdefault(c["program"], set()).add((str(a), c["rport"], a.is_private))
    return sorted(((p, sorted(s, key=lambda x: (x[2], x[0], x[1]))) for p, s in found.items()),
                  key=lambda x: (-len(x[1]), x[0].lower()))


DYNAMIC_PORTS = 49152


def listening(conns):
    """Open ports as [(port, proto, program, reach)], sorted by port. reach: True for other
    devices, False for this PC only, None for a UDP socket that most likely just sends: browsers
    and chat programs open them on the ports Windows gives out at random. Those come last."""
    found = {}
    for c in conns:
        if c["proto"] == "tcp" and c["state"] != "LISTEN":
            continue
        a, key = _ip(c["local"]), (c["lport"], c["proto"], c["program"])
        found[key] = found.get(key, False) or not a.is_loopback
    rows = [(*key, None if reach and key[1] == "udp" and key[0] >= DYNAMIC_PORTS else reach) for key, reach in found.items()]
    return sorted(rows, key=lambda r: (r[3] is None, r[0], r[1], r[2].lower()))


# ── memory ──
class _PERFINFO(ctypes.Structure):
    _fields_ = [("cb", u32)] + [(n, ctypes.c_size_t) for n in (
        "commit", "commit_limit", "commit_peak", "total", "available", "cache", "k_total", "k_paged",
        "k_nonpaged", "page")] + [("handles", u32), ("processes", u32), ("threads", u32)]


def memory():
    """(used, cached, total) bytes. Cached is the standby memory: data Windows keeps in case
    it is needed again; it counts as free."""
    info = _PERFINFO()
    info.cb = ctypes.sizeof(info)
    if not _func(_dll("psapi"), "GetPerformanceInfo", ctypes.c_int, ptr, u32)(ctypes.byref(info), info.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    total, free = info.total * info.page, info.available * info.page
    return total - free, min(info.cache * info.page, free), total


class _LUID_ATTR(ctypes.Structure):
    _fields_ = [("count", u32), ("low", u32), ("high", ctypes.c_long), ("attr", u32)]


def _enable_privilege(name):
    k32, adv = _dll("kernel32"), _dll("advapi32")
    token = ptr()
    process = _func(k32, "GetCurrentProcess", ptr)()
    if not _func(adv, "OpenProcessToken", ctypes.c_int, ptr, u32, ptr)(process, 0x28, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        tp = _LUID_ATTR(count=1, attr=2)
        look = _func(adv, "LookupPrivilegeValueW", ctypes.c_int, ctypes.c_wchar_p, ctypes.c_wchar_p, ptr)
        if not look(None, name, ctypes.byref(tp, _LUID_ATTR.low.offset)):
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.set_last_error(0)
        _func(adv, "AdjustTokenPrivileges", ctypes.c_int, ptr, ctypes.c_int, ptr, u32, ptr, ptr)(
            token, 0, ctypes.byref(tp), 0, None, None)
        if ctypes.get_last_error():        # 1300: this account doesn't have the right
            raise GuardError("need_admin")
    finally:
        _func(k32, "CloseHandle", ctypes.c_int, ptr)(token)


def clear_standby():
    """Empty the standby list. Needs administrator rights. Returns the freed bytes."""
    before = memory()[1]
    _enable_privilege("SeProfileSingleProcessPrivilege")
    command = ctypes.c_int(4)              # MemoryPurgeStandbyList
    status = _func(_dll("ntdll"), "NtSetSystemInformation", ctypes.c_long, ctypes.c_int, ptr, u32)(
        80, ctypes.byref(command), ctypes.sizeof(command))      # 80: SystemMemoryListInformation
    if status:
        raise OSError(f"NtSetSystemInformation 0x{status & 0xFFFFFFFF:08X}")
    return max(0, before - memory()[1])


# ── vulnerable drivers ──
DRIVER_LIST_URL = "https://aka.ms/VulnerableDriverBlockList"
_MAX_VERSION = (65535,) * 4


def _version(text, default):
    parts = [int(x) for x in re.findall(r"\d+", text or "")][:4]
    return tuple(parts + [0] * (4 - len(parts))) if parts else default


def parse_driver_list(xml):
    """Microsoft's block list (SiPolicy_Enforced.xml) → {"hashes": {hash: name},
    "names": {file name: [(min, max)]}, "version": …}. The hashes are Authenticode hashes."""
    hashes, names, version = {}, {}, ""
    for _, e in ET.iterparse(io.BytesIO(xml)):
        tag = e.tag.rsplit("}", 1)[-1]
        if tag == "VersionEx" and e.text:
            version = e.text.strip()
        if tag not in ("Deny", "FileAttrib"):
            continue
        name = (e.get("FileName") or "").strip().lower()
        if e.get("Hash"):
            words = (e.get("FriendlyName") or "").replace("\\", " ").replace("/", " ").split()
            hashes[e.get("Hash").strip().upper()] = next((w for w in words if ".sys" in w.lower()), words[0] if words else "")
        elif name and name != "*":
            # Microsoft's documentation ("App Control for Business file rule levels"): with both
            # limits a Deny rule means the range between them. A single limit is turned around
            # compared to an Allow rule: only a minimum blocks this version and everything BELOW,
            # only a maximum blocks this version and everything ABOVE. The list consists of Deny
            # rules and of FileAttrib entries that its denied signers refer to, so it holds for both.
            low, high = e.get("MinimumFileVersion"), e.get("MaximumFileVersion")
            if not (low and high):
                low, high = high, low
            names.setdefault(name, []).append((_version(low, (0,) * 4), _version(high, _MAX_VERSION)))
    if not hashes and not names:
        raise GuardError("drv_badlist")
    return {"hashes": hashes, "names": names, "version": version}


def download_driver_list(cancel=None):
    """Fetch the current list from Microsoft."""
    return read_driver_zip(io.BytesIO(fetch(DRIVER_LIST_URL, timeout=30, limit=50 << 20, total=600, cancel=cancel)))


def read_driver_zip(file):
    try:
        with zipfile.ZipFile(file) as z:
            xmls = [i for i in z.infolist() if i.filename.lower().endswith(".xml") and i.file_size < 100 << 20]
            # the server lists and the audit copy are in there as well: prefer the enforced one
            xmls.sort(key=lambda i: ("enforced" not in i.filename.lower(), "server" in i.filename.lower(), -i.file_size))
            if xmls:
                return parse_driver_list(z.read(xmls[0]))
    except (zipfile.BadZipFile, ET.ParseError):
        pass
    raise GuardError("drv_badlist")


def authenticode(path):
    """(SHA1, SHA256) of a program file the way signatures count it: without the checksum,
    the entry that points to the signature and the signature itself. None if it is no
    program file."""
    data = Path(path).read_bytes()
    try:
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
            return None
        opt = pe + 24
        magic = struct.unpack_from("<H", data, opt)[0]
        checksum, certs = opt + 64, opt + {0x10B: 96, 0x20B: 112}[magic] + 4 * 8
        cert_at, cert_size = struct.unpack_from("<II", data, certs)
    except (struct.error, KeyError):
        return None
    end = cert_at if cert_at and cert_at + cert_size <= len(data) else len(data)
    parts = [data[:checksum], data[checksum + 4:certs], data[certs + 8:end]]
    if end != len(data):
        parts.append(data[cert_at + cert_size:])
    elif len(data) % 8:
        parts.append(b"\0" * (8 - len(data) % 8))           # as signtool does
    out = []
    for algorithm in ("sha1", "sha256"):
        h = hashlib.new(algorithm)
        for part in parts:
            h.update(part)
        out.append(h.hexdigest().upper())
    return tuple(out)


def file_version(path):
    """(original file name, (a, b, c, d)) from the version resource, ("", None) if there is none."""
    ver = _dll("version")
    size = _func(ver, "GetFileVersionInfoSizeW", u32, ctypes.c_wchar_p, ptr)(str(path), None)
    if not size:
        return "", None
    buf = ctypes.create_string_buffer(size)
    if not _func(ver, "GetFileVersionInfoW", ctypes.c_int, ctypes.c_wchar_p, u32, u32, ptr)(str(path), 0, size, buf):
        return "", None
    query = _func(ver, "VerQueryValueW", ctypes.c_int, ptr, ctypes.c_wchar_p, ptr, ptr)
    p, n = ptr(), ctypes.c_uint()

    def value(sub):
        if query(buf, sub, ctypes.byref(p), ctypes.byref(n)) and p.value and n.value:
            return p.value, n.value
        return None, 0
    at, length = value("\\")
    number = None
    if at and length >= 52:
        ms, ls = struct.unpack_from("<II", ctypes.string_at(at, 52), 8)
        number = (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    at, length = value(r"\VarFileInfo\Translation")
    codes = [struct.unpack_from("<HH", ctypes.string_at(at, length), i) for i in range(0, length - 3, 4)] if at else []
    for lang, page in [*codes, (0x409, 1200), (0x409, 1252)]:
        at, length = value(rf"\StringFileInfo\{lang:04x}{page:04x}\OriginalFilename")
        if at:
            return ctypes.wstring_at(at, length).split("\0")[0].strip(), number
    return "", number


@functools.lru_cache(maxsize=1024)
def program_info(path):
    """(description, company) from the version resource, "" for what is missing."""
    ver = _dll("version")
    size = _func(ver, "GetFileVersionInfoSizeW", u32, ctypes.c_wchar_p, ptr)(str(path), None) if path else 0
    if not size:
        return "", ""
    buf = ctypes.create_string_buffer(size)
    _func(ver, "GetFileVersionInfoW", ctypes.c_int, ctypes.c_wchar_p, u32, u32, ptr)(str(path), 0, size, buf)
    query = _func(ver, "VerQueryValueW", ctypes.c_int, ptr, ctypes.c_wchar_p, ptr, ptr)
    p, n = ptr(), ctypes.c_uint()

    def value(sub):
        return (p.value, n.value) if query(buf, sub, ctypes.byref(p), ctypes.byref(n)) and p.value and n.value else (None, 0)
    at, length = value(r"\VarFileInfo\Translation")
    codes = [struct.unpack_from("<HH", ctypes.string_at(at, length), i) for i in range(0, length - 3, 4)] if at else []

    def text(name):
        for lang, page in [*codes, (0x409, 1200), (0x409, 1252)]:
            at, length = value(rf"\StringFileInfo\{lang:04x}{page:04x}\{name}")
            if at and (found := ctypes.wstring_at(at, length).split("\0")[0].strip()):
                return found
        return ""
    return text("FileDescription"), text("CompanyName")


def driver_path(image, name, windir=None):
    """The real path of a service's ImagePath."""
    windir = windir or windows_dir()
    p = (image or "").strip().strip('"')
    if not p:
        return windir + rf"\System32\drivers\{name}.sys"
    if p.startswith("\\??\\"):
        p = p[4:]
    low = p.lower()
    if low.startswith("\\systemroot\\"):
        p = windir + p[11:]
    elif low.startswith(("system32\\", "syswow64\\")):
        p = windir + "\\" + p
    return os.path.expandvars(p)


def installed_drivers():
    """Files of all installed drivers: those with a service and everything in System32\\drivers."""
    import winreg
    files = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services") as services:
        for i in range(winreg.QueryInfoKey(services)[0]):
            name = winreg.EnumKey(services, i)
            try:
                with winreg.OpenKey(services, name) as k:
                    if winreg.QueryValueEx(k, "Type")[0] not in (1, 2):         # kernel, file system
                        continue
                    try:
                        image = winreg.QueryValueEx(k, "ImagePath")[0]
                    except FileNotFoundError:
                        image = ""
            except OSError:
                continue
            path = driver_path(image, name)
            files.setdefault(os.path.normcase(path), path)
    folder = Path(windows_dir()) / "System32" / "drivers"
    for f in folder.glob("*.sys"):
        files.setdefault(os.path.normcase(str(f)), str(f))
    return sorted((f for f in files.values() if os.path.isfile(f)), key=str.lower)


def match_driver(rules, hashes, name, version):
    """"hash": this exact file is on the list. "name": the name and version are on it, but the
    list also asks for a certain signer, which isn't compared here. None: not on the list."""
    if hashes and any(h in rules["hashes"] for h in hashes):
        return "hash"
    if name and version and any(low <= version <= high for low, high in rules["names"].get(name.lower(), ())):
        return "name"
    return None


def check_drivers(rules, progress=None, cancel=None):
    """Compare every installed driver with the list. Returns (number checked, not readable,
    [(kind, path, version)])."""
    files, hits, unread = installed_drivers(), [], 0
    for i, path in enumerate(files, 1):
        check_cancel(cancel)
        try:
            hashes = authenticode(path)
            name, version = file_version(path)
        except OSError:
            unread += 1
            continue
        if kind := match_driver(rules, hashes, name or os.path.basename(path), version):
            hits.append((kind, path, ".".join(map(str, version)) if version else "?"))
        if progress:
            progress(i / len(files))
    return len(files) - unread, unread, hits


def windows_blocklist_on():
    """Whether Windows itself blocks the drivers on the list (None: unknown)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\CI\Config") as k:
            return bool(winreg.QueryValueEx(k, "VulnerableDriverBlocklistEnable")[0])
    except (ImportError, OSError):
        return None


# ── network adapters ──
class _ADAPTER(ctypes.Structure):
    pass


_ADAPTER._fields_ = [
    ("length", u32), ("index", u32), ("next", ctypes.POINTER(_ADAPTER)), ("name", ctypes.c_char_p),
    ("unicast", ptr), ("anycast", ptr), ("multicast", ptr), ("dns", ptr), ("suffix", ctypes.c_wchar_p),
    ("description", ctypes.c_wchar_p), ("friendly", ctypes.c_wchar_p), ("mac", ctypes.c_ubyte * 8), ("mac_len", u32),
    ("flags", u32), ("mtu", u32), ("type", u32), ("status", u32)]

_VPN_WORDS = ("vpn", "wireguard", "wintun", "tap-windows", "tap-", "tun", "nordlynx", "openvpn", "mullvad", "proton",
              "anyconnect", "fortinet", "fortissl", "globalprotect", "pangp", "surfshark", "expressvpn", "tailscale",
              "zerotier", "softether", "warp", "hamachi")


def looks_like_vpn(adapter):
    """PPP and tunnel adapters, and those that carry the name of a VPN."""
    if adapter["type"] in (23, 131):
        # Windows' own IPv6 helpers are tunnels too, but no VPN
        return not re.search(r"isatap|teredo|6to4|ip-https", adapter["description"] + adapter["name"], re.I)
    text = f"{adapter['name']} {adapter['description']}".lower()
    return any(re.search(rf"(?<![a-z]){re.escape(w)}", text) for w in _VPN_WORDS)


def adapters():
    """The network adapters: id, name, description, type, up, mac, vpn."""
    get = _func(_dll("iphlpapi"), "GetAdaptersAddresses", u32, u32, u32, ptr, ptr, ptr)
    size = u32(16384)
    for _ in range(6):
        buf = ctypes.create_string_buffer(size.value)
        code = get(0, 0xE, None, buf, ctypes.byref(size))      # skip anycast, multicast and DNS
        if code != 111:                    # ERROR_BUFFER_OVERFLOW
            break
    if code == 232:                        # ERROR_NO_DATA
        return []
    if code:
        raise OSError(code, "GetAdaptersAddresses")
    out, a = [], ctypes.cast(buf, ctypes.POINTER(_ADAPTER))
    while a:
        x = a.contents
        if x.type != 24:                   # loopback
            d = {"id": (x.name or b"").decode("ascii", "replace"), "name": x.friendly or "", "type": x.type,
                 "description": x.description or "", "up": x.status == 1,
                 "mac": ":".join(f"{b:02X}" for b in x.mac[:min(x.mac_len, 8)])}
            d["vpn"] = looks_like_vpn(d)
            out.append(d)
        a = x.next
    return out


# ── Wi-Fi ──
class _SSID(ctypes.Structure):
    _fields_ = [("length", u32), ("raw", ctypes.c_ubyte * 32)]


class _BSS(ctypes.Structure):
    _fields_ = [("ssid", _SSID), ("phy", u32), ("bssid", ctypes.c_ubyte * 6), ("kind", ctypes.c_int),
                ("phy_type", ctypes.c_int), ("rssi", ctypes.c_long), ("quality", u32), ("in_domain", ctypes.c_ubyte),
                ("beacon", u16), ("stamp", u64), ("host_stamp", u64), ("capability", u16), ("frequency", u32),
                ("rates_len", u32), ("rates", u16 * 126), ("ie_offset", u32), ("ie_size", u32)]


class _WLANIF(ctypes.Structure):
    _fields_ = [("guid", ctypes.c_ubyte * 16), ("description", ctypes.c_wchar * 256), ("state", ctypes.c_int)]


def wifi_security(capability, elements):
    """What protects a network, from its beacon: open, owe, wep, wpa, wpa2, wpa3, wpa2/wpa3
    or enterprise."""
    wpa, suites, i = False, None, 0
    while i + 2 <= len(elements):
        kind, size = elements[i], elements[i + 1]
        body = elements[i + 2:i + 2 + size]
        i += 2 + size
        if kind == 221 and body[:4] == b"\x00\x50\xf2\x01":
            wpa = True
        elif kind == 48 and len(body) >= 8:
            at = 8 + 4 * int.from_bytes(body[6:8], "little")
            n = int.from_bytes(body[at:at + 2], "little")
            suites = {body[at + 2 + 4 * k + 3] for k in range(n) if at + 6 + 4 * k <= len(body)}
    if suites is not None:
        if suites & {1, 3, 5, 11, 12, 13}:
            return "enterprise"
        if 18 in suites:
            return "owe"
        new, old = suites & {8, 9, 24, 25}, suites & {2, 4, 6}
        return "wpa2/wpa3" if new and old else "wpa3" if new else "wpa2"
    return "wpa" if wpa else "wep" if capability & 0x10 else "open"


def guid_text(raw):
    a, b, c = struct.unpack_from("<IHH", bytes(raw))
    rest = bytes(raw[8:]).hex()
    return f"{{{a:08X}-{b:04X}-{c:04X}-{rest[:4]}-{rest[4:]}}}".upper()


class _Wlan:
    """An open connection to Windows' Wi-Fi service."""

    def __init__(self):
        try:
            self.dll = _dll("wlanapi")
        except OSError:
            raise GuardError("wifi_none") from None
        self.handle, version = ptr(), u32()
        code = _func(self.dll, "WlanOpenHandle", u32, u32, ptr, ptr, ptr)(2, None, ctypes.byref(version),
                                                                         ctypes.byref(self.handle))
        if code:                           # the service doesn't run: no Wi-Fi in this PC
            raise GuardError("wifi_none")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        _func(self.dll, "WlanCloseHandle", u32, ptr, ptr)(self.handle, None)

    def _free(self, p):
        _func(self.dll, "WlanFreeMemory", None, ptr)(p)

    def interfaces(self):
        p = ptr()
        if _func(self.dll, "WlanEnumInterfaces", u32, ptr, ptr, ptr)(self.handle, None, ctypes.byref(p)):
            raise GuardError("wifi_none")
        try:
            n = u32.from_address(p.value).value
            items = (_WLANIF * n).from_address(p.value + 8)
            return [(bytes(i.guid), i.description, i.state) for i in items]
        finally:
            self._free(p)

    def scan(self, guid):
        g = (ctypes.c_ubyte * 16)(*guid)
        _func(self.dll, "WlanScan", u32, ptr, ptr, ptr, ptr, ptr)(self.handle, g, None, None, None)

    def networks(self, guid):
        g, p = (ctypes.c_ubyte * 16)(*guid), ptr()
        code = _func(self.dll, "WlanGetNetworkBssList", u32, ptr, ptr, ptr, ctypes.c_int, ctypes.c_int, ptr, ptr)(
            self.handle, g, None, 3, 0, None, ctypes.byref(p))
        if code == 5:                      # Windows 11: only with the location permission
            raise GuardError("wifi_location")
        if code:
            raise OSError(code, "WlanGetNetworkBssList")
        try:
            out, n = [], u32.from_address(p.value + 4).value
            for i in range(n):
                at = p.value + 8 + i * ctypes.sizeof(_BSS)
                b = _BSS.from_address(at)
                ies = ctypes.string_at(at + b.ie_offset, min(b.ie_size, 4096)) if b.ie_size else b""
                out.append({"ssid": bytes(b.ssid.raw[:min(b.ssid.length, 32)]).decode("utf-8", "replace").strip("\0"),
                            "bssid": ":".join(f"{x:02X}" for x in b.bssid), "signal": b.quality,
                            "security": wifi_security(b.capability, ies)})
            return out
        finally:
            self._free(p)


def scan_wifi(cancel=None, wait=4.0, fresh=True):
    """Every access point in range. fresh=False only reads the list Windows has anyway: a real
    scan leaves the channel for a moment, and games and calls notice that."""
    with _Wlan() as w:
        cards = w.interfaces()
        if not cards:
            raise GuardError("wifi_none")
        if fresh:
            for guid, _, _ in cards:
                w.scan(guid)
        end = time.monotonic() + (wait if fresh else 0)      # Windows allows four seconds for a scan
        while time.monotonic() < end:
            check_cancel(cancel)
            time.sleep(0.1)
        found = {}
        for guid, _, _ in cards:
            for n in w.networks(guid):
                found[n["bssid"], n["ssid"]] = n
        return list(found.values())


def _maker(bssid):
    """The part of the address that names the manufacturer. Routers change the first byte for
    their guest and 5-GHz networks, so it is left out."""
    return bssid[3:8]


def evil_twins(networks):
    """Networks that appear more than once and don't fit together:
    [(level, reason, ssid, [networks])], the worst first.
      high  one is open, another one has a password — what a copied network looks like
      med   different kinds of protection
      low   the hardware comes from different makers — normal with repeaters"""
    groups, out = {}, []
    for n in networks:
        if n["ssid"]:
            groups.setdefault(n["ssid"], []).append(n)
    for ssid, items in groups.items():
        kinds = {n["security"] for n in items}
        unprotected = kinds & {"open", "owe"}
        families = {{"wpa2/wpa3": "wpa2", "wpa3": "wpa2", "owe": "open"}.get(k, k) for k in kinds}
        if unprotected and kinds - {"open", "owe"}:
            level, reason = "high", "open"
        elif len(families) > 1:
            level, reason = "med", "security"
        elif len({_maker(n["bssid"]) for n in items}) > 1:
            level, reason = "low", "hardware"
        else:
            continue
        out.append((level, reason, ssid, sorted(items, key=lambda n: -n["signal"])))
    return sorted(out, key=lambda x: (("high", "med", "low").index(x[0]), x[2].lower()))


# ── random hardware address ──
def is_random_mac(mac):
    """Random addresses carry the "locally administered" bit."""
    return bool(re.match(r"[0-9A-Fa-f][26AEae]", mac or ""))


def wifi_cards():
    """The Wi-Fi adapters: name, description, mac, random (whether the address in use is one)."""
    with _Wlan() as w:
        cards = {guid_text(guid): description for guid, description, _ in w.interfaces()}
    known = {a["id"].upper(): a for a in adapters()}
    return [{"name": known[g]["name"], "description": d, "mac": known[g]["mac"],
             "random": is_random_mac(known[g]["mac"])} for g, d in cards.items() if g in known]


def set_random_mac(name, on):
    """Turn random hardware addresses on or off for an adapter, for new connections."""
    code, text = _run("netsh.exe", "wlan", "set", "randomization", f"enabled={'yes' if on else 'no'}", f"interface={name}")
    if code:
        raise OSError(text or f"netsh {code}")
    return text


# ── Windows Sandbox ──
def sandbox_exe():
    p = Path(system_path("WindowsSandbox.exe"))
    return p if p.is_file() else None


def sandbox_name(name):
    """A harmless name for the copy: it ends up in a command line."""
    stem, dot, ext = name.rpartition(".")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem or name).strip("_-") or "file"
    ext = re.sub(r"[^A-Za-z0-9]", "", ext) if dot else ""
    return stem[:60] + (f".{ext}" if ext else "")


def sandbox_config(folder, name, internet=False):
    """The .wsb file: only this folder is visible, read-only, and nothing else is shared."""
    where = "C:\\check"
    start = "msiexec /i" if name.lower().endswith(".msi") else 'start ""'
    command = f"cmd.exe /c copy /y {where}\\{name} %USERPROFILE%\\Desktop && {start} %USERPROFILE%\\Desktop\\{name}"
    off = "".join(f"  <{k}>Disable</{k}>\n" for k in ("ClipboardRedirection", "PrinterRedirection", "AudioInput",
                                                     "VideoInput", "VGpu"))
    return (f"<Configuration>\n  <Networking>{'Enable' if internet else 'Disable'}</Networking>\n{off}"
            f"  <MappedFolders>\n    <MappedFolder>\n      <HostFolder>{escape(str(folder))}</HostFolder>\n"
            f"      <SandboxFolder>{where}</SandboxFolder>\n      <ReadOnly>true</ReadOnly>\n    </MappedFolder>\n"
            f"  </MappedFolders>\n  <LogonCommand>\n    <Command>{escape(command)}</Command>\n  </LogonCommand>\n"
            "</Configuration>\n")


SANDBOX_TYPES = (".exe", ".msi", ".bat", ".cmd")
_SANDBOX_PREFIX = "l53s_sandbox_"


def open_in_sandbox(path, internet=False):
    """Copy the file to a folder of its own and start it in the Windows Sandbox."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    if path.suffix.lower() not in SANDBOX_TYPES:
        raise GuardError("sbx_type")
    exe = sandbox_exe()
    if exe is None:
        raise GuardError("sbx_missing")
    tmp = Path(tempfile.gettempdir())
    for old in tmp.glob(_SANDBOX_PREFIX + "*"):              # copies of earlier runs
        try:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    root = Path(tempfile.mkdtemp(prefix=_SANDBOX_PREFIX))
    share, name = root / "share", sandbox_name(path.name)
    share.mkdir()
    shutil.copyfile(path, share / name)
    config = root / "check.wsb"
    config.write_text(sandbox_config(share, name, internet), encoding="utf-8")
    subprocess.Popen([str(exe), str(config)])
    return config


def _menu_key(ext):
    return rf"Software\Classes\SystemFileAssociations\{ext}\shell\l53s.multitool.sandbox"


def _menu_commands():
    """What the entries start now, one for each of SANDBOX_TYPES that has one."""
    found = []
    try:
        import winreg
    except ImportError:
        return found
    for ext in SANDBOX_TYPES:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _menu_key(ext) + r"\command") as k:
                found.append(winreg.QueryValue(k, None))
        except OSError:
            pass
    return found


def _menu_command(launch):
    return f'{launch} --sandbox "%1"'


def sandbox_menu_enabled(launch=None):
    """True if the entry is there for all SANDBOX_TYPES and starts this program."""
    found = _menu_commands()
    return len(found) == len(SANDBOX_TYPES) and (launch is None or all(c == _menu_command(launch) for c in found))


def repair_sandbox_menu(launch, text):
    """The program was moved: let the entry point to where it is now. Not if the entry belongs
    to another copy that still exists. True if something was changed."""
    found = _menu_commands()
    if not found or sandbox_menu_enabled(launch) or any(launch_target_exists(c) for c in found):
        return False
    set_sandbox_menu(True, launch, text)
    return True


def set_sandbox_menu(on, launch="", text=""):
    """Add or remove the entry in the right-click menu of SANDBOX_TYPES (only for this user).
    launch: the command line that starts the Multitool."""
    import winreg
    icon = sandbox_exe()
    for key in map(_menu_key, SANDBOX_TYPES):
        if not on:
            for part in (key + r"\command", key):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, part)
                except FileNotFoundError:
                    pass
            continue
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, text)
            if icon:
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, str(icon))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, _menu_command(launch))


# ── camera and microphone ──
_CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
DEVICES = ("webcam", "microphone")


def app_name(key):
    """The readable name of an entry: 'C:#Program Files#Zoom#Zoom.exe' → 'Zoom.exe',
    'Microsoft.WindowsCamera_8wekyb3d8bbwe' → 'WindowsCamera'."""
    if "#" in key:
        return key.rsplit("#", 1)[-1]
    return key.split("_")[0].rsplit(".", 1)[-1]


def filetime(value):
    """A Windows time stamp as seconds since 1970, None if it is empty."""
    return value / 1e7 - 11644473600 if value else None


def device_use():
    """Who used the camera and the microphone: [{"device", "app", "key", "since", "until"}],
    until is None while it is still in use."""
    import winreg
    out = []

    def times(k):
        values = []
        for name in ("LastUsedTimeStart", "LastUsedTimeStop"):
            try:
                values.append(int(winreg.QueryValueEx(k, name)[0]))
            except (OSError, ValueError, TypeError):
                values.append(None)
        return values

    def walk(root, path, device):
        try:
            folder = winreg.OpenKey(root, path)
        except OSError:
            return
        with folder:
            for i in range(winreg.QueryInfoKey(folder)[0]):
                name = winreg.EnumKey(folder, i)
                if name == "NonPackaged":
                    walk(root, path + "\\" + name, device)
                    continue
                try:
                    with winreg.OpenKey(folder, name) as k:
                        start, stop = times(k)
                except OSError:
                    continue
                if start:
                    out.append({"device": device, "app": app_name(name), "key": name, "since": filetime(start),
                                "until": filetime(stop) if stop != 0 else None})
    for device in DEVICES:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            walk(root, _CONSENT + "\\" + device, device)
    return without_crashed(out, process_names) if any(u["until"] is None for u in out) else out


def without_crashed(uses, running):
    """A program that crashes never says that it is done with the camera. So one that isn't
    running any more doesn't use it either. running() → {pid: name}. Only for classic programs:
    the entries of store apps don't tell what their program is called."""
    names = {name.lower() for name in running().values()}
    if not names:
        return uses                        # Windows didn't say what is running
    return [{**u, "until": u["since"]} if u["until"] is None and "#" in u["key"] and u["app"].lower() not in names else u
            for u in uses]


def newly_active(before, uses):
    """(devices in use now, those that weren't before) as sets of (device, key, app)."""
    now = {(u["device"], u["key"], u["app"]) for u in uses if u["until"] is None}
    return now, now - before


# ── task manager ──
Process = collections.namedtuple("Process", "pid parent name born cpu ram")    # born, cpu: in 100 ns
# gpu: {pid: [(engine, percent)]}, None: can't be measured here, SOON: not yet
Sample = collections.namedtuple("Sample", "at processes gpu windows connections uses")
SOON = "soon"
# never offered for ending, besides what Windows itself calls critical
PROTECTED = {"system", "system idle", "registry", "memory compression", "memcompression", "secure system", "smss.exe", "csrss.exe", "wininit.exe",
             "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe", "msmpeng.exe"}
HISTORY = 30                               # values of the little curve: one minute


def protected(file, path):
    """Whether this is a part of Windows by its name. Not if it is known to lie elsewhere: malware
    likes to be called svchost.exe."""
    if file.lower() not in PROTECTED:
        return False
    folders = (windows_dir(), os.path.expandvars(r"%ProgramFiles%\Windows Defender"),
               os.path.expandvars(r"%ProgramData%\Microsoft\Windows Defender"))
    return not path or path.lower().startswith(tuple(f.lower() + "\\" for f in folders))


def parse_process_list(raw, base):
    """The answer of NtQuerySystemInformation(5) of a 64-bit Windows as [Process]. base: the
    address where raw was; the names are given as addresses."""
    found, at = [], 0
    while at + 0x60 <= len(raw):
        step, _, ram = struct.unpack_from("<IIq", raw, at)
        born, user, kernel, length, _, name = struct.unpack_from("<qqqHH4xQ", raw, at + 0x20)
        pid, parent = struct.unpack_from("<QQ", raw, at + 0x50)
        name = raw[name - base:name - base + length].decode("utf-16-le", "replace") if name else ""
        found.append(Process(pid, parent, name or {0: "System Idle", 4: "System"}.get(pid, "?"), born, user + kernel, ram))
        if not step:
            break
        at += step
    return found


def process_list():
    """Everything that runs, with CPU time and memory, in one call; also without administrator rights."""
    ask, size = _func(_dll("ntdll"), "NtQuerySystemInformation", u32, u32, ptr, u32, ptr), 1 << 19
    for _ in range(8):
        buf, need = ctypes.create_string_buffer(size), u32()
        code = ask(5, buf, size, ctypes.byref(need))
        if code == 0:
            return parse_process_list(buf.raw[:need.value or size], ctypes.addressof(buf))
        if code != 0xC0000004:             # STATUS_INFO_LENGTH_MISMATCH
            raise OSError(code, "NtQuerySystemInformation")
        size = max(need.value, size) + (1 << 16)
    return []


_ENGINE = re.compile(r"pid_(\d+)_(luid_\w+?_phys_\d+_eng_\d+)")


def gpu_engine(instance):
    """(pid, engine) of a counter such as pid_4711_luid_0x0_0xC1E5_phys_0_eng_0_engtype_3D, or None."""
    m = _ENGINE.match(instance)
    return (int(m[1]), m[2]) if m else None


def busiest(shares):
    """What the Task Manager of Windows shows as well: [(engine, percent)] → the sum of the engine
    that has most to do. None without any."""
    engines = collections.Counter()
    for engine, percent in shares:
        engines[engine] += percent
    return min(100.0, max(engines.values())) if engines else None


class GpuCounter:
    """Reads how busy the graphics card is, for each process. One thread at a time."""
    PATH = r"\GPU Engine(*)\Utilization Percentage"

    class _ITEM(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar_p), ("status", ctypes.c_uint32), ("value", ctypes.c_double)]

    def __init__(self):
        pdh, self.query, self.counter = _dll("pdh"), ptr(), ptr()
        self._collect = _func(pdh, "PdhCollectQueryData", u32, ptr)
        self._array = _func(pdh, "PdhGetFormattedCounterArrayW", u32, ptr, u32, ptr, ptr, ptr)
        if _func(pdh, "PdhOpenQueryW", u32, ptr, ctypes.c_size_t, ptr)(None, 0, ctypes.byref(self.query)):
            raise GuardError("tasks_no_gpu")
        # the English name works on every Windows, the plain one only in its language
        if _func(pdh, "PdhAddEnglishCounterW", u32, ptr, ctypes.c_wchar_p, ctypes.c_size_t, ptr)(
                self.query, self.PATH, 0, ctypes.byref(self.counter)):
            self.close()
            raise GuardError("tasks_no_gpu")
        self._collect(self.query)          # the first of the two readings a percentage needs
        self._since = time.monotonic()

    def read(self):
        """{pid: [(engine, percent)]}, or SOON while the first two readings are too close together."""
        if self._since and time.monotonic() - self._since < 1:
            return SOON
        self._since = None
        self._collect(self.query)
        size, count, found = u32(), u32(), {}
        self._array(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)     # PDH_FMT_DOUBLE
        if size.value:
            buf = ctypes.create_string_buffer(size.value)
            if self._array(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), buf) == 0:
                for item in ctypes.cast(buf, ctypes.POINTER(self._ITEM))[:count.value]:
                    if item.status in (0, 1) and (which := gpu_engine(item.name)):
                        found.setdefault(which[0], []).append((which[1], item.value))
        return found

    def close(self):
        _func(_dll("pdh"), "PdhCloseQuery", u32, ptr)(self.query)


class TaskReader:
    """Takes a Sample. read() belongs in the background."""
    _lock, _gpu = threading.Lock(), None   # one counter, however often the page is built

    def _read_gpu(self):
        with self._lock:
            if self._gpu is None:
                try:
                    TaskReader._gpu = GpuCounter()
                except (GuardError, OSError, AttributeError):
                    TaskReader._gpu = False                    # no such counters on this PC
            return self._gpu.read() if self._gpu else None

    def read(self):
        def attempt(work, otherwise):
            try:
                return work()
            except (OSError, AttributeError):
                return otherwise           # one source less is no reason to show nothing
        return Sample(time.monotonic(), process_list(), attempt(self._read_gpu, None),
                      attempt(winapi.windows_of_programs, {}), attempt(connections, []), attempt(device_use, []))


class Program:
    """One row of the task manager: everything with the same path. The object stays the same as
    long as the program runs, so the list can keep its selection."""

    def __init__(self, key, path, file):
        self.key, self.path, self.file, self.name, self.company = key, path, file, file, ""
        self.cpu = self.gpu = self.since = None                # None: not known (yet)
        self.ram, self.processes, self.windows = 0, [], []
        self.camera = self.microphone = False
        self.remote, self.history = [], ()                     # never changed, only replaced: a thread fills them
        self.locked = None                 # why it can't be ended: a text key
        self.note = None                   # what became of ending it: a text key

    @property
    def net(self):
        """"net", "lan" (only devices in the own network) or None"""
        return None if not self.remote else "lan" if all(private for _, _, private in self.remote) else "net"


class Programs:
    """Turns samples into rows. path_of, info_of, store_of, critical ask Windows, each only once
    for a process."""

    def __init__(self, cores, own=(), path_of=winapi.program_path, info_of=program_info, store_of=winapi.store_name,
                 critical=winapi.is_critical):
        self.cores, self.own = max(1, cores), set(own)
        self._ask = path_of, info_of, store_of, critical
        self._known, self._before, self._at, self.rows = {}, {}, None, {}

    def update(self, sample):
        """The rows of now, as a list without an order."""
        path_of, info_of, store_of, critical = self._ask
        seconds = sample.at - self._at if self._at is not None else 0
        # after standby or a pause the average of that time would be shown as if it were now
        fresh = 0 < seconds < 10
        groups, known, before = {}, {}, {}
        for p in sample.processes:
            if p.pid == 0:
                continue                   # what is left over, not a program
            ident = p.pid, p.born          # Windows gives numbers out again
            if ident not in self._known:
                self._known[ident] = path_of(p.pid), store_of(p.pid), critical(p.pid)
            known[ident], before[ident] = self._known[ident], p.cpu
            path = known[ident][0]
            groups.setdefault(path.lower() or p.name.lower(), []).append(p)
        talks = {}
        for c in sample.connections:
            if c["proto"] == "tcp" and c["state"] not in ("LISTEN", "CLOSED", "TIME_WAIT") and c["remote"]:
                a = _ip(c["remote"])
                if not (a.is_loopback or a.is_unspecified):
                    talks.setdefault(c["pid"], set()).add((str(a), c["rport"], a.is_private))
        active = [u for u in sample.uses if u["until"] is None]
        rows = {}
        for key, members in groups.items():
            facts = [known[p.pid, p.born] for p in members]
            row = self.rows.get(key)
            if row is None:
                row = Program(key, facts[0][0], members[0].name)
                name, row.company = info_of(row.path)
                row.name = name or members[0].name
            row.processes = sorted(members, key=lambda p: -p.ram)
            row.ram, since = sum(p.ram for p in members), filetime(min(p.born for p in members)) or 0
            row.since = since if since > 0 else None           # a few parts of Windows have no real one
            spent = [p.cpu - self._before[p.pid, p.born] for p in members if (p.pid, p.born) in self._before]
            row.cpu = min(100.0, max(0, sum(spent)) / 1e5 / seconds / self.cores) if fresh and spent else None
            if row.cpu is not None:
                row.history = (*row.history, row.cpu)[-HISTORY:]
            row.gpu = None if sample.gpu in (None, SOON) else busiest(x for p in members for x in sample.gpu.get(p.pid, ())) or 0.0
            row.windows = [w for p in members for w in sample.windows.get(p.pid, ())]
            row.remote = sorted(set().union(*(talks.get(p.pid, ()) for p in members)), key=lambda x: (x[2], x[0], x[1]))
            stores = {store for _, store, _ in facts if store}
            as_key = row.path.replace("\\", "#").lower()          # Windows notes programs that way, store apps by their name
            used = {u["device"] for u in active if u["key"] in stores or as_key and u["key"].lower() == as_key}
            row.camera, row.microphone = "webcam" in used, "microphone" in used
            row.locked = ("tasks_own" if any(p.pid in self.own for p in members)
                          else "tasks_protected" if protected(row.file, row.path) or any(c for _, _, c in facts)
                          else "tasks_unknown" if any(c is None for _, _, c in facts) else None)
            rows[key] = row
        self._known, self._before, self._at, self.rows = known, before, sample.at, rows
        return list(rows.values())


TASK_FILTERS = {"apps": lambda r: bool(r.windows), "all": lambda r: True, "devices": lambda r: r.camera or r.microphone,
                "net": lambda r: bool(r.remote)}
TASK_SORTS = {"cpu": lambda r: (-(r.cpu or 0), -r.ram), "ram": lambda r: -r.ram, "gpu": lambda r: (-(r.gpu or 0), -r.ram),
              "name": lambda r: r.name.lower()}


def arrange(rows, which, sort, search="", shown=None):
    """The rows to show, in their order. shown: what is on the screen, if its order has to stay;
    what is new comes last then."""
    words = search.lower().split()
    rows = [r for r in rows if TASK_FILTERS[which](r) and all(w in f"{r.name} {r.file} {r.company}".lower() for w in words)]
    rows.sort(key=TASK_SORTS[sort])
    if shown is not None:
        place = {id(r): i for i, r in enumerate(shown)}
        rows.sort(key=lambda r: place.get(id(r), len(place)))
    return rows


def end_program(row, end=winapi.end_exactly):
    """End all processes of a row: (how many are over, how many Windows didn't allow). The
    children go last, or a program would start them again."""
    processes = row.processes              # another thread may put a new list there meanwhile
    if row.locked:
        return 0, len(processes)
    own, desktop = {p.pid for p in processes}, row.file.lower() == "explorer.exe"
    # after an exit code of 1 Windows takes it that the desktop was meant to end, and doesn't start it again
    results = [end(p.pid, p.born, 0xFFFFFFFF if desktop else 1) for p in sorted(processes, key=lambda p: p.parent in own)]
    if desktop and "ended" in results:
        desktop_back()
    return len(results) - results.count("denied"), results.count("denied")


def desktop_back(patience=6):
    """Windows brings the desktop back itself, normally. Blocks; helps if that doesn't happen."""
    time.sleep(min(1, patience))           # the old taskbar may still be there for a moment
    end = time.monotonic() + patience
    while not winapi.has_taskbar():
        if time.monotonic() > end:
            subprocess.Popen([winapi.system_exe("explorer.exe")], env=fresh_env())
            return
        time.sleep(0.3)


# ── VPN kill switch ──
RULE = "l53s Multitool Kill Switch"


def firewall_on():
    """True if the Windows firewall is on for every kind of network, None if unknown."""
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy"
        for profile in ("StandardProfile", "PublicProfile", "DomainProfile"):
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + "\\" + profile) as k:
                if not winreg.QueryValueEx(k, "EnableFirewall")[0]:
                    return False
        return True
    except (ImportError, OSError):
        return None


def _rule_stored():
    """Whether the rule is in the list where Windows stores them, None if that can't be read."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\SharedAccess"
                            r"\Parameters\FirewallPolicy\FirewallRules") as k:
            return any(f"|Name={RULE}|" in str(winreg.EnumValue(k, i)[1]) for i in range(winreg.QueryInfoKey(k)[1]))
    except (ImportError, OSError):
        return None


def internet_blocked():
    """True if our firewall rule exists: it only does while the internet is blocked. False if
    it doesn't, None if Windows gives no answer — which is no "no"."""
    try:
        code, text = _run("netsh.exe", "advfirewall", "firewall", "show", "rule", f"name={RULE}")
    except (OSError, subprocess.SubprocessError):
        return _rule_stored()
    if code == 0:
        return RULE in text
    # 1 means "no such rule", but also "the firewall service doesn't answer"
    stored = _rule_stored()
    return False if stored is None and code == 1 else stored


def block_internet():
    code, text = _run("netsh.exe", "advfirewall", "firewall", "add", "rule", f"name={RULE}", "dir=out", "action=block",
                      "enable=yes", "profile=any", "remoteip=any")
    if code:
        raise OSError(text or f"netsh {code}")


def allow_internet(elevate=False):
    """Remove the rule again. elevate: ask Windows for administrator rights for this one command."""
    args = f'advfirewall firewall delete rule name="{RULE}"'
    if elevate:
        code = _func(_dll("shell32"), "ShellExecuteW", ctypes.c_ssize_t, ptr, *(ctypes.c_wchar_p,) * 4, ctypes.c_int)(
            None, "runas", system_path("netsh.exe"), args, None, 0)
        if code <= 32:
            raise GuardError("need_admin")
        for _ in range(40):                # it runs on its own, so look for the result
            if internet_blocked() is False:
                return
            time.sleep(0.25)
        raise GuardError("ks_release_fail")
    code, text = _run("netsh.exe", "advfirewall", "firewall", "delete", "rule", f"name={RULE}")
    if code and internet_blocked() is not False:
        raise OSError(text or f"netsh {code}")


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [("a", ptr), ("b", ptr), ("offset", u64), ("event", ptr)]


class _AddressChange:
    """Waits until Windows reports a change of the network addresses, or the time is up."""
    _kept = {}                             # what Windows may still write to; see close()
    _PENDING, _OK = 997, 0

    def __init__(self):
        k32, ip = _dll("kernel32"), _dll("iphlpapi")
        self._wait = _func(k32, "WaitForSingleObject", u32, ptr, u32)
        self._close = _func(k32, "CloseHandle", ctypes.c_int, ptr)
        self._notify = _func(ip, "NotifyAddrChange", u32, ptr, ptr)
        self._cancel = _func(ip, "CancelIPChangeNotify", ctypes.c_int, ptr)
        self.event = _func(k32, "CreateEventW", ptr, ptr, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p)(None, 0, 0, None)
        self.over, self.handle = _OVERLAPPED(event=self.event), ptr()
        self._ask()

    def _ask(self):
        self._kept[id(self)] = self.over, self.handle
        self.open = self._notify(ctypes.byref(self.handle), ctypes.byref(self.over)) in (self._PENDING, self._OK)

    def __call__(self, seconds):
        code = self._wait(self.event, int(seconds * 1000))
        if code == 0:
            self._ask()
        elif code == 0xFFFFFFFF:           # WAIT_FAILED comes back at once, again and again
            raise OSError(ctypes.get_last_error(), "WaitForSingleObject")

    def close(self):
        """Give everything back, but only once the last request has certainly ended: until then
        Windows may write to that memory. Otherwise the few bytes are kept for good."""
        if self.open:
            self._cancel(ctypes.byref(self.over))
            self.open = self._wait(self.event, 1000) != 0          # a cancelled request signals as well
        if not self.open:
            self._close(self.event)
            self._kept.pop(id(self), None)


def adapter_up(adapter_id):
    return any(a["id"] == adapter_id and a["up"] for a in adapters())


class KillSwitch:
    """Watches a VPN adapter and blocks the internet the moment it goes down.

    States: "off" → arm() → "armed" → connection lost → "blocked" → release() → "off". It never
    unblocks by itself: that is the user's decision. on_change(state, error) is called from
    the watching thread, whatever ends it: nobody may believe to be protected and isn't.

    One thread asks Windows, another one decides, so a question without an answer doesn't stop
    the decision: after SILENCE seconds it is taken for a lost connection."""
    POLL, SILENCE = 0.5, 5.0

    def __init__(self, is_up=adapter_up, block=block_internet, allow=allow_internet, waiter=_AddressChange):
        self._is_up, self._block, self._allow, self._waiter = is_up, block, allow, waiter
        self.state, self.adapter = "off", None
        self._lock = threading.Lock()
        self._run = 0                      # a new number makes the old thread stop

    def arm(self, adapter, on_change):
        if not self._is_up(adapter["id"]):
            raise GuardError("ks_not_up")
        with self._lock:
            self._run += 1
            run, self.state, self.adapter = self._run, "armed", adapter
        answers = queue.Queue()
        threading.Thread(target=self._look, args=(run, adapter["id"], answers), daemon=True).start()
        threading.Thread(target=self._watch, args=(run, answers, on_change), daemon=True).start()

    def _armed(self, run):
        return run == self._run and self.state == "armed"

    def _look(self, run, adapter_id, answers):
        """Ask again and again whether the adapter is up: True, False or None (no answer)."""
        wait = None
        try:
            wait = self._waiter()
        except Exception:
            pass                           # then it only looks twice a second
        while self._armed(run):
            try:
                answers.put(bool(self._is_up(adapter_id)))
            except Exception:
                answers.put(None)
            try:
                wait(self.POLL) if wait else time.sleep(self.POLL)
            except Exception:
                wait = self._give_back(wait)
                time.sleep(self.POLL)
        self._give_back(wait)

    @staticmethod
    def _give_back(wait):
        try:
            if hasattr(wait, "close"):
                wait.close()
        except Exception:
            pass

    def _watch(self, run, answers, on_change):
        silent, step = 0.0, self.POLL / 2
        while self._armed(run):
            asked = time.monotonic()
            try:
                up = answers.get(timeout=step)
            except queue.Empty:
                up = None
            # at most two steps at a time: after standby the clock jumps, but nobody was silent
            silent = 0.0 if up else silent + min(time.monotonic() - asked, 2 * step)
            if up is False or silent >= self.SILENCE:
                return self._lost(run, None if up is False else GuardError("ks_silent"), on_change)

    def _lost(self, run, reason, on_change):
        with self._lock:
            if not self._armed(run):
                return
            try:
                self._block()
                self.state = "blocked"
            except Exception as e:
                self.state, reason = "off", e
        on_change(self.state, reason)

    def disarm(self):
        """Stop watching. A block that is already active stays."""
        with self._lock:
            self._run += 1
            if self.state == "armed":
                self.state = "off"

    def release(self, elevate=False):
        """Allow the internet again."""
        self._allow(elevate)
        with self._lock:
            self._run += 1
            self.state = "off"


def uninstall(switch, settings, remove, elevate=False):
    """Give the internet back, then remove(). If the block can't be removed, nothing else is
    touched and the reason is raised: the program is the only easy way to get rid of it."""
    try:
        switch.disarm()                    # or it could still block in the last moment
        blocked = switch.state == "blocked" or internet_blocked()
        if blocked is None:
            raise GuardError("ks_unknown")
        if blocked:
            switch.release(elevate)
            if internet_blocked() is not False:
                raise GuardError("ks_release_fail")
    except Exception:
        settings.locked = False            # the app goes on and has to save its settings again
        raise
    remove()


def cleanup():
    """What uninstall has to undo outside the data folder."""
    try:
        set_sandbox_menu(False)
    except (ImportError, OSError):
        pass


def cli(argv, launch_error=None):
    """`Multitool.exe --sandbox <file>`, the entry in the right-click menu. True if handled."""
    if len(argv) != 3 or argv[1] != "--sandbox":
        return False
    try:
        open_in_sandbox(argv[2])
    except Exception as e:
        if launch_error:
            launch_error(e)
    return True
