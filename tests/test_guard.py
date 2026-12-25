"""Tests for guard.py and the parts of core.py that came with 1.5. They run anywhere: what
Windows would answer is made up here."""
import io
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import guard  # noqa: E402
from l53s_ui import jobs  # noqa: E402


def port(n):
    return struct.unpack("<I", n.to_bytes(2, "big") + b"\0\0")[0]


class Connections(unittest.TestCase):
    def test_tcp_and_udp_rows(self):
        raw = struct.pack("<I", 2) + struct.pack("<I4sI4sII", 5, bytes([192, 168, 1, 2]), port(50000), bytes([1, 2, 3, 4]), port(443), 77) \
            + struct.pack("<I4sI4sII", 2, bytes(4), port(445), bytes(4), 0, 4)
        a, b = guard.parse_rows(raw, "tcp", False)
        self.assertEqual((a["remote"], a["rport"], a["lport"], a["state"], a["pid"]), ("1.2.3.4", 443, 50000, "ESTABLISHED", 77))
        self.assertEqual((b["local"], b["lport"], b["state"]), ("0.0.0.0", 445, "LISTEN"))
        six = struct.pack("<I", 1) + struct.pack("<16sII16sIIII", b"\0" * 15 + b"\1", 0, port(80), b"\0" * 16, 0, 0, 2, 9)
        self.assertEqual(guard.parse_rows(six, "tcp", True)[0]["local"], "::1")
        udp = struct.pack("<I", 1) + struct.pack("<16sIII", b"\0" * 16, 0, port(5353), 8)
        self.assertEqual([(r["local"], r["lport"], r["pid"]) for r in guard.parse_rows(udp, "udp", True)], [("::", 5353, 8)])

    def test_cut_off_table_is_no_problem(self):
        self.assertEqual(guard.parse_rows(b"", "tcp", False), [])
        self.assertEqual(guard.parse_rows(struct.pack("<I", 9) + b"\0" * 30, "tcp", False)[1:], [])

    def rows(self):
        def c(program, remote, rport, state="ESTABLISHED", proto="tcp", local="10.0.0.2", lport=5000):
            return dict(program=program, remote=remote, rport=rport, state=state, proto=proto, local=local, lport=lport)
        return [c("a.exe", "8.8.8.8", 443), c("b.exe", "1.1.1.1", 443), c("b.exe", "192.168.0.1", 80), c("b.exe", "1.1.1.1", 443),
                c("x.exe", "127.0.0.1", 9), c("x.exe", "::ffff:127.0.0.1", 9), c("x.exe", "1.1.1.1", 1, "TIME_WAIT"),
                c("s.exe", "0.0.0.0", 0, "LISTEN", local="0.0.0.0", lport=445),
                c("s.exe", "0.0.0.0", 0, "LISTEN", local="127.0.0.1", lport=445),
                c("d.exe", "", 0, "", "udp", local="::1", lport=99)]

    def test_outgoing(self):
        self.assertEqual(guard.outgoing(self.rows()),
                         [("b.exe", [("1.1.1.1", 443, False), ("192.168.0.1", 80, True)]), ("a.exe", [("8.8.8.8", 443, False)])])

    def test_listening(self):
        self.assertEqual(guard.listening(self.rows()), [(99, "udp", "d.exe", False), (445, "tcp", "s.exe", True)])

    def test_sockets_that_only_send(self):
        def udp(program, local, lport, proto="udp"):
            return dict(program=program, remote="", rport=0, state="LISTEN", proto=proto, local=local, lport=lport)
        rows = [udp("chrome.exe", "0.0.0.0", 50001), udp("game.exe", "0.0.0.0", 49151), udp("own.exe", "127.0.0.1", 60000),
                udp("server.exe", "0.0.0.0", 65000, "tcp"), udp("a.exe", "::", 49152)]
        self.assertEqual(guard.listening(rows), [
            (49151, "udp", "game.exe", True), (60000, "udp", "own.exe", False), (65000, "tcp", "server.exe", True),
            (49152, "udp", "a.exe", None), (50001, "udp", "chrome.exe", None)])


POLICY = """<?xml version="1.0"?><SiPolicy xmlns="urn:schemas-microsoft-com:sipolicy"><VersionEx>10.0.1.0</VersionEx><FileRules>
<Allow ID="A" FriendlyName="all" FileName="*"/>
<Deny ID="D1" FriendlyName="bad\\evil.sys Hash Sha1" Hash="ab12"/>
<Deny ID="D2" FriendlyName="x" FileName="Old.sys" MinimumFileVersion="0.0.0.0" MaximumFileVersion="2.5.0.0"/>
<Deny ID="D3" FriendlyName="x" FileName="legacy.sys" MinimumFileVersion="3.0"/>
<FileAttrib ID="F1" FriendlyName="" FileName="signed.sys" MaximumFileVersion="1.0.4.3"/>
</FileRules></SiPolicy>"""


class Drivers(unittest.TestCase):
    def setUp(self):
        self.rules = guard.parse_driver_list(POLICY.encode())

    def test_list(self):
        self.assertEqual(self.rules["hashes"], {"AB12": "evil.sys"})
        self.assertEqual(self.rules["version"], "10.0.1.0")
        self.assertEqual(set(self.rules["names"]), {"old.sys", "legacy.sys", "signed.sys"})

    def test_matching(self):
        m = lambda *a: guard.match_driver(self.rules, *a)      # noqa: E731
        self.assertEqual(m(("AB12", "FF"), "any.sys", (9, 9, 9, 9)), "hash")
        self.assertEqual(m(("CC",), "OLD.SYS", (2, 5, 0, 0)), "name")
        self.assertIsNone(m(("CC",), "old.sys", (2, 5, 0, 1)))             # already fixed
        self.assertEqual(m(None, "legacy.sys", (2, 9, 0, 0)), "name")      # old spelling of the rule
        self.assertIsNone(m(None, "legacy.sys", (3, 0, 0, 1)))
        self.assertIsNone(m(None, "signed.sys", None))                     # no version: no guess

    def test_single_limits_of_deny_rules(self):
        # the first two as Microsoft published them, the others with the limits its documentation describes
        rules = guard.parse_driver_list(b"""<SiPolicy xmlns="urn:schemas-microsoft-com:sipolicy"><FileRules>
<FileAttrib ID="ID_FILEATTRIB_CPUZ_DRIVER" FriendlyName="" FileName="cpuz.sys" MinimumFileVersion="0.0.0.0" MaximumFileVersion="1.0.4.3" />
<FileAttrib ID="ID_FILEATTRIB_ELBY_DRIVER" FriendlyName="" FileName="ElbyCDIO.sys" MinimumFileVersion="0.0.0.0" MaximumFileVersion="6.0.3.2" />
<Deny ID="D1" FriendlyName="" FileName="below.sys" MinimumFileVersion="3.0.0.0" />
<Deny ID="D2" FriendlyName="" FileName="above.sys" MaximumFileVersion="3.0.0.0" />
<FileAttrib ID="F1" FriendlyName="" FileName="attr_below.sys" MinimumFileVersion="3.0.0.0" />
<FileAttrib ID="F2" FriendlyName="" FileName="attr_above.sys" MaximumFileVersion="3.0.0.0" />
<Deny ID="D3" FriendlyName="" FileName="every.sys" /></FileRules></SiPolicy>""")

        def hits(name):
            return [v for v in ((1, 0, 0, 0), (3, 0, 0, 0), (7, 0, 0, 0)) if guard.match_driver(rules, None, name, v)]
        self.assertEqual((hits("cpuz.sys"), hits("elbycdio.sys")), ([(1, 0, 0, 0)], [(1, 0, 0, 0), (3, 0, 0, 0)]))
        for name in ("below.sys", "attr_below.sys"):
            self.assertEqual(hits(name), [(1, 0, 0, 0), (3, 0, 0, 0)])
        for name in ("above.sys", "attr_above.sys"):
            self.assertEqual(hits(name), [(3, 0, 0, 0), (7, 0, 0, 0)])
        self.assertEqual(len(hits("every.sys")), 3)

    def test_zip(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("L/SiPolicy_Audit.xml", POLICY.replace("10.0.1.0", "audit"))
            z.writestr("L/SiPolicy_Enforced.xml", POLICY)
            z.writestr("L/SiPolicy_Enforced.p7b", b"x")
        self.assertEqual(guard.read_driver_zip(data)["version"], "10.0.1.0")
        for junk in (b"<html>moved</html>", b""):
            with self.assertRaises(guard.GuardError):
                guard.read_driver_zip(io.BytesIO(junk))

    def test_authenticode_ignores_checksum_and_signature(self):
        def pe(checksum, signature):
            head = bytearray(512)
            head[:2] = b"MZ"
            struct.pack_into("<I", head, 0x3C, 64)
            head[64:68] = b"PE\0\0"
            struct.pack_into("<H", head, 88, 0x20B)
            struct.pack_into("<I", head, 88 + 64, checksum)
            if signature:
                struct.pack_into("<II", head, 88 + 112 + 32, 512 + 64, len(signature))
            return bytes(head) + b"code" * 16 + signature
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.sys"
            seen = set()
            for data in (pe(0, b""), pe(123, b""), pe(9, b"S" * 40), pe(9, b"T" * 80)):
                f.write_bytes(data)
                seen.add(guard.authenticode(f))
            self.assertEqual(len(seen), 1)
            f.write_bytes(b"MZ no program")
            self.assertIsNone(guard.authenticode(f))

    def test_paths(self):
        p = lambda image: guard.driver_path(image, "svc", r"C:\Windows")   # noqa: E731
        self.assertEqual(p(""), r"C:\Windows\System32\drivers\svc.sys")
        self.assertEqual(p(r"\SystemRoot\System32\drivers\a.sys"), r"C:\Windows\System32\drivers\a.sys")
        self.assertEqual(p(r"system32\DRIVERS\b.sys"), r"C:\Windows\system32\DRIVERS\b.sys")
        self.assertEqual(p(r"\??\D:\Game\c.sys"), r"D:\Game\c.sys")


def rsn(*suites):
    body = b"\1\0" + b"\0\x0f\xac\4" + b"\1\0" + b"\0\x0f\xac\4" + len(suites).to_bytes(2, "little") \
        + b"".join(b"\0\x0f\xac" + bytes([s]) for s in suites)
    return bytes([48, len(body)]) + body


class Wifi(unittest.TestCase):
    def test_security(self):
        name = b"\0\4cafe"
        for expected, cap, ies in (("open", 1, name), ("wep", 0x11, name), ("wpa", 0x11, b"\xdd\x06\0\x50\xf2\1\1\0"),
                                   ("wpa2", 0x11, name + rsn(2)), ("wpa3", 0x11, rsn(8)), ("wpa2/wpa3", 0x11, rsn(2, 8)),
                                   ("enterprise", 0x11, rsn(1)), ("owe", 0x11, rsn(18)), ("open", 1, b"\x30")):
            self.assertEqual(guard.wifi_security(cap, ies), expected)

    def twins(self, *nets):
        return [(level, reason) for level, reason, _, _ in guard.evil_twins(
            [dict(ssid="Cafe", bssid=b, security=s, signal=50) for b, s in nets])]

    def test_twins(self):
        a, same, other = "A4:91:B1:22:33:44", "A6:91:B1:22:33:45", "02:1A:11:F0:12:9C"
        self.assertEqual(self.twins((a, "wpa2")), [])
        self.assertEqual(self.twins((a, "wpa2"), (same, "wpa2")), [])                  # one router, two bands
        self.assertEqual(self.twins((a, "wpa2"), (same, "wpa2/wpa3")), [])             # normal mix
        self.assertEqual(self.twins((a, "wpa2"), (other, "open")), [("high", "open")])
        self.assertEqual(self.twins((a, "wpa2"), (other, "wep")), [("med", "security")])
        self.assertEqual(self.twins((a, "wpa2"), (other, "wpa2")), [("low", "hardware")])
        self.assertEqual(self.twins((a, "open"), (same, "owe")), [])

    def test_hidden_networks_are_no_twins(self):
        self.assertEqual(guard.evil_twins([dict(ssid="", bssid=b, security=s, signal=1) for b, s in (("a", "open"), ("b", "wpa2"))]), [])

    def test_random_address(self):
        self.assertTrue(guard.is_random_mac("DA:A1:19:00:00:01"))
        self.assertFalse(guard.is_random_mac("8C:55:4A:12:34:56"))
        self.assertFalse(guard.is_random_mac(""))

    def test_guid(self):
        self.assertEqual(guard.guid_text(bytes(range(16))), "{03020100-0504-0706-0809-0A0B0C0D0E0F}")

    def test_vpn_adapters(self):
        def vpn(name, description="", kind=6):
            return guard.looks_like_vpn(dict(name=name, description=description, type=kind))
        for yes in (("wg0", "WireGuard Tunnel", 53), ("Ethernet 3", "TAP-Windows Adapter V9"), ("ProtonVPN TUN",), ("Work", "", 23)):
            self.assertTrue(vpn(*yes), yes)
        for no in (("Ethernet", "Realtek PCIe GbE"), ("WLAN", "Intel Wi-Fi 6"), ("x", "Teredo Tunneling Pseudo-Interface", 131)):
            self.assertFalse(vpn(*no), no)


class Sandbox(unittest.TestCase):
    def test_names_are_harmless(self):
        self.assertEqual(guard.sandbox_name("Setup (1) & del.exe"), "Setup_1_del.exe")
        self.assertEqual(guard.sandbox_name("%PATH%.exe"), "PATH.exe")
        self.assertEqual(guard.sandbox_name("я.exe"), "file.exe")

    def test_config(self):
        import xml.etree.ElementTree as ET
        x = ET.fromstring(guard.sandbox_config("C:\\a & b", "x.exe"))
        self.assertEqual(x.findtext("Networking"), "Disable")
        self.assertEqual(x.findtext(".//HostFolder"), "C:\\a & b")
        self.assertEqual(x.findtext(".//ReadOnly"), "true")
        self.assertIn("&& start", x.findtext(".//Command"))
        self.assertEqual(ET.fromstring(guard.sandbox_config("C:\\a", "x.msi", True)).findtext("Networking"), "Enable")

    def test_only_a_copy_is_shared(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "in" / "a b.exe"
            src.parent.mkdir()
            src.write_bytes(b"x")
            (src.parent / "secret.txt").write_text("s")
            with mock.patch.object(guard, "sandbox_exe", lambda: Path("sb.exe")), mock.patch.object(guard.subprocess, "Popen") as run, \
                    mock.patch.object(guard.tempfile, "gettempdir", lambda: d), mock.patch.object(guard.tempfile, "tempdir", d):
                config = guard.open_in_sandbox(src)
                self.assertEqual([f.name for f in (config.parent / "share").iterdir()], ["a_b.exe"])
                run.assert_called_once()
                (src.parent / "x.pdf").write_text("")
                with self.assertRaises(guard.GuardError):
                    guard.open_in_sandbox(src.parent / "x.pdf")
            with mock.patch.object(guard, "sandbox_exe", lambda: None), self.assertRaises(guard.GuardError):
                guard.open_in_sandbox(src)

    def test_command_line(self):
        with mock.patch.object(guard, "open_in_sandbox", side_effect=guard.GuardError("sbx_missing")):
            seen = []
            self.assertTrue(guard.cli(["m.exe", "--sandbox", "f"], seen.append))
            self.assertEqual(str(seen[0]), "sbx_missing")
        self.assertFalse(guard.cli(["m.exe"]))


    def test_right_click_entry(self):
        keys = {}

        class Key:
            def __init__(self, path):
                self.path = path

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

        def open_key(root, path):
            if path not in keys:
                raise FileNotFoundError(path)
            return Key(path)

        def delete(root, path):
            open_key(root, path)
            del keys[path]
        reg = mock.Mock(HKEY_CURRENT_USER=0, REG_SZ=1, OpenKey=open_key, DeleteKey=delete,
                        CreateKey=lambda root, path: Key(path) if keys.setdefault(path, {}) is not None else None,
                        SetValueEx=lambda k, name, _, kind, value: keys[k.path].update({name: value}))
        with mock.patch.dict(sys.modules, {"winreg": reg}), mock.patch.object(guard, "sandbox_exe", lambda: None):
            guard.set_sandbox_menu(True, '"m.exe"', "Open")
            self.assertTrue(guard.sandbox_menu_enabled())
            self.assertEqual(sum(v.get("") == '"m.exe" --sandbox "%1"' for v in keys.values()), len(guard.SANDBOX_TYPES))
            delete(0, guard._menu_key(".bat") + r"\command")
            self.assertFalse(guard.sandbox_menu_enabled())       # one is missing: not on
            guard.set_sandbox_menu(False)
            self.assertEqual(keys, {})


class Camera(unittest.TestCase):
    def test_names_and_times(self):
        self.assertEqual(guard.app_name("C:#Program Files#Zoom#bin#Zoom.exe"), "Zoom.exe")
        self.assertEqual(guard.app_name("Microsoft.WindowsCamera_8wekyb3d8bbwe"), "WindowsCamera")
        self.assertEqual(guard.filetime(116444736000000000 + 10 ** 7), 1)
        self.assertIsNone(guard.filetime(0))

    def test_only_new_users_are_reported(self):
        def use(app, until=None):
            return dict(device="webcam", key=app, app=app, since=1, until=until)
        now, new = guard.newly_active(set(), [use("a"), use("b", 5)])
        self.assertEqual([x[2] for x in new], ["a"])
        now, new = guard.newly_active(now, [use("a"), use("b")])
        self.assertEqual([x[2] for x in new], ["b"])
        now, new = guard.newly_active(now, [use("a", 9), use("b")])
        self.assertEqual((len(now), new), (1, set()))


class KillSwitch(unittest.TestCase):
    def setUp(self):
        self.up, self.log, self.changed = True, [], threading.Event()
        self.fail_block = False

        def block():
            if self.fail_block:
                raise OSError("no")
            self.log.append("block")
        self.ks = guard.KillSwitch(is_up=lambda i: self.up, block=block, allow=lambda e: self.log.append("allow"),
                                   waiter=lambda: lambda s: time.sleep(0.005))
        self.states = []

    def on_change(self, state, error):
        self.states.append((state, type(error).__name__))
        self.changed.set()

    def test_blocks_once_and_waits_for_the_user(self):
        self.ks.arm({"id": "x", "name": "vpn"}, self.on_change)
        time.sleep(0.03)
        self.assertEqual((self.ks.state, self.log), ("armed", []))
        self.up = False
        self.assertTrue(self.changed.wait(2))
        self.up = True                     # the VPN is back: still blocked until the user decides
        time.sleep(0.03)
        self.assertEqual((self.ks.state, self.log, self.states), ("blocked", ["block"], [("blocked", "NoneType")]))
        self.ks.disarm()
        self.assertEqual(self.ks.state, "blocked")
        self.ks.release()
        self.assertEqual((self.ks.state, self.log), ("off", ["block", "allow"]))

    def test_disarmed_does_nothing(self):
        self.ks.arm({"id": "x", "name": "vpn"}, self.on_change)
        self.ks.disarm()
        self.up = False
        time.sleep(0.05)
        self.assertEqual((self.ks.state, self.log, self.states), ("off", [], []))

    def test_problems(self):
        self.up = False
        with self.assertRaises(guard.GuardError):
            self.ks.arm({"id": "x", "name": "vpn"}, self.on_change)
        self.up, self.fail_block = True, True
        self.ks.arm({"id": "x", "name": "vpn"}, self.on_change)
        self.up = False
        self.assertTrue(self.changed.wait(2))
        self.assertEqual(self.states, [("off", "OSError")])       # and the user hears about it

    def test_failed_release_stays_blocked(self):
        self.ks.state = "blocked"
        self.ks._allow = mock.Mock(side_effect=OSError)
        with self.assertRaises(OSError):
            self.ks.release()
        self.assertEqual(self.ks.state, "blocked")

    def test_rule_is_found_by_name_only(self):
        for result, expected in (((0, f"Rule Name: {guard.RULE}"), True), ((1, "No rules match"), False), ((0, ""), False)):
            with mock.patch.object(guard, "_run", lambda *a, r=result: r):
                self.assertEqual(guard.internet_blocked(), expected)


class Uninstall(unittest.TestCase):
    def setUp(self):
        self.rule, self.log = True, []
        p = mock.patch.object(guard, "internet_blocked", lambda: self.rule)
        p.start()
        self.addCleanup(p.stop)
        self.settings = mock.Mock(locked=True)

    def run_it(self, allow):
        switch = guard.KillSwitch(is_up=lambda i: True, block=lambda: None, allow=allow, waiter=lambda: time.sleep)
        guard.uninstall(switch, self.settings, lambda: self.log.append("removed"), elevate=True)

    def test_stops_if_the_internet_stays_blocked(self):
        def declined(elevate):
            raise guard.GuardError("need_admin")
        for allow in (declined, lambda elevate: None):           # refused, or the rule is simply still there
            self.settings.locked = True
            with self.assertRaises(guard.GuardError):
                self.run_it(allow)
            self.assertEqual((self.log, self.settings.locked), ([], False))

    def test_gives_the_internet_back_first(self):
        def allow(elevate):
            self.log.append(("allow", elevate))
            self.rule = False
        self.run_it(allow)
        self.assertEqual((self.log, self.settings.locked), ([("allow", True), "removed"], True))
        self.run_it(allow)                                       # nothing is blocked: no question
        self.assertEqual(self.log[2:], ["removed"])


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, name, size=1, age_hours=0):
        f = self.tmp / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * size)
        when = time.time() - age_hours * 3600
        os.utime(f, (when, when))
        return f

    def test_folder_sizes(self):
        self.write("top.bin", 5)
        self.write("a/one", 100)
        self.write("a/sub/two", 50)
        self.write("b/three", 30)
        deep = "/".join("d" * 1 for _ in range(12))
        self.write(f"{deep}/four", 7)
        try:
            os.symlink(self.tmp / "a", self.tmp / "link", target_is_directory=True)
        except OSError:
            pass
        calls = []
        data = core.FolderSizes(self.tmp).scan(lambda n, size: calls.append((n, size)))
        total, subs, own = data.level(data.root)
        self.assertEqual((total, own), (192, 5))
        self.assertEqual([(Path(p).name, s) for p, s in subs], [("a", 150), ("b", 30), ("d", 7)])
        self.assertEqual(data.level(str(self.tmp / "a"))[1:], ([(str(self.tmp / "a" / "sub"), 50)], 100))
        self.assertTrue(data.can_open(str(self.tmp / "a")))
        self.assertFalse(data.can_open(str(self.tmp / "b")))
        self.assertEqual(calls[-1], (5, 192))
        self.assertLessEqual(len(data.sizes), 4 + core.FolderSizes.DEPTH + 1)

    def test_folder_sizes_can_be_cancelled(self):
        self.write("a/x")
        stop = threading.Event()
        stop.set()
        with self.assertRaises(jobs.Cancelled):
            core.FolderSizes(self.tmp).scan(cancel=stop)

    def names(self, age):
        with mock.patch.object(core, "temp_dir", lambda: self.tmp):
            return sorted(p.name for p, _ in core.old_temp_files(age))

    def test_temp_ages(self):
        for name, age in (("new", 0), ("hours", 3), ("days", 50), ("weeks", 24 * 10), ("old", 24 * 40)):
            self.write(name, age_hours=age)
        self.assertEqual(self.names("all"), ["days", "hours", "new", "old", "weeks"])
        self.assertEqual(self.names("1h"), ["days", "hours", "old", "weeks"])
        self.assertEqual(self.names("24h"), ["days", "old", "weeks"])
        self.assertEqual(self.names("7d"), ["old", "weeks"])
        self.assertEqual(self.names("30d"), ["old"])

    def test_unpacked_programs_are_left_alone(self):
        self.write("_MEI1/own.dll", age_hours=99)
        self.write("_MEI2/other.dll", age_hours=99)          # the folder itself is new: may be running
        self.write("_MEI3/left.dll", age_hours=99)
        old = time.time() - 90 * 3600
        for d in ("_MEI1", "_MEI3"):
            os.utime(self.tmp / d, (old, old))
        with mock.patch.object(sys, "_MEIPASS", str(self.tmp / "_MEI1"), create=True):
            self.assertEqual(self.names("all"), ["left.dll"])

    def test_new_program_starts_without_the_old_hints(self):
        with mock.patch.object(sys, "_MEIPASS", "/t/_MEI1", create=True), \
                mock.patch.dict(os.environ, {"_PYI_APPLICATION_HOME_DIR": "x", "_PYI_ARCHIVE_FILE": "y", "TCL_LIBRARY": "/t/_MEI1/tcl",
                                             "KEEP": "1"}):
            env = core.fresh_env()
        self.assertEqual((env["PYINSTALLER_RESET_ENVIRONMENT"], env["KEEP"]), ("1", "1"))
        self.assertFalse([k for k in env if k.startswith("_PYI") or k == "TCL_LIBRARY"])

    def test_new_program_still_finds_every_other_program(self):
        # with pywin32 in the exe, PyInstaller puts a folder of ours in front of PATH
        own, other = os.path.join(os.sep, "t", "_MEI1"), os.path.join(os.sep, "t", "_MEI12")
        path = os.pathsep.join([os.path.join(own, "pywin32_system32"), "/usr/bin", other, "", "/python"])
        with mock.patch.object(sys, "_MEIPASS", own, create=True), mock.patch.dict(os.environ, {"PATH": path}):
            env = core.fresh_env()
        self.assertEqual(env["PATH"], os.pathsep.join(["/usr/bin", other, "", "/python"]))
        self.assertEqual(core.fresh_env()["PATH"], os.environ["PATH"])

    def test_driver_date(self):
        self.assertEqual(core._iso_date("6-5-2024"), "2024-06-05")
        self.assertEqual(core._iso_date("?"), "")



class TaskManager(unittest.TestCase):
    CHROME, OTHER = r"C:\Chrome\chrome.exe", r"D:\Copy\chrome.exe"

    def programs(self, critical=lambda pid: False, own=()):
        self.paths = {10: self.CHROME, 11: self.CHROME, 12: self.OTHER, 13: r"C:\Windows\System32\svchost.exe", 14: ""}
        return guard.Programs(4, own, path_of=lambda pid: self.paths.get(pid, ""), info_of=lambda path: ("", ""),
                              store_of=lambda pid: "Microsoft.WindowsCamera_8wekyb3d8bbwe" if pid == 14 else "", critical=critical)

    def sample(self, at, *processes, gpu=None, windows=None, connections=(), uses=()):
        return guard.Sample(at, [guard.Process(*p) for p in processes], gpu, windows or {}, list(connections), list(uses))

    def test_the_list_of_windows(self):
        """Two entries as a 64-bit Windows lays them out; the name is given as an address."""
        base, name = 0x7000, "a.exe".encode("utf-16-le")

        def entry(step, pid, parent, length, address):
            return (struct.pack("<IIqII", step, 1, 4096, 0, 0) + bytes(8) + struct.pack("<qqqHH4xQ", 1000, 30, 12, length, length, address)
                    + bytes(8) + struct.pack("<QQ", pid, parent)).ljust(0x100, b"\0")
        raw = entry(0x110, 4, 0, 0, 0) + name.ljust(16, b"\0") + entry(0, 77, 4, len(name), base + 0x100)
        self.assertEqual(guard.parse_process_list(raw, base), [guard.Process(4, 0, "System", 1000, 42, 4096),
                                                               guard.Process(77, 4, "a.exe", 1000, 42, 4096)])
        self.assertEqual(guard.parse_process_list(b"", base), [])

    def test_same_path_is_one_row(self):
        rows = self.programs().update(self.sample(1, (10, 1, "chrome.exe", 5, 0, 100), (11, 10, "chrome.exe", 6, 0, 50), (12, 1, "chrome.exe", 7, 0, 9)))
        self.assertEqual([(r.path, len(r.processes), r.ram) for r in rows], [(self.CHROME, 2, 150), (self.OTHER, 1, 9)])

    def test_cpu(self):
        def cpu(programs, at, *processes):
            return [r.cpu for r in programs.update(self.sample(at, *processes))]
        p, second = self.programs(), 10 ** 7
        self.assertEqual(cpu(p, 100, (10, 1, "chrome.exe", 5, 0, 1)), [None])                             # nothing to compare with
        self.assertEqual(cpu(p, 102, (10, 1, "chrome.exe", 5, 4 * second, 1)), [50.0])                    # 4 s in 2 s on 4 cores
        self.assertEqual(cpu(p, 104, (10, 1, "chrome.exe", 5, 4 * second, 1), (11, 1, "chrome.exe", 9, second, 1)), [0.0])      # a new one has no value yet
        self.assertEqual(cpu(p, 106, (10, 1, "chrome.exe", 99, 0, 1)), [None])                            # the same number, another process
        self.assertEqual(cpu(p, 4000, (10, 1, "chrome.exe", 99, second, 1)), [None])                      # after standby

    def test_gpu(self):
        self.assertEqual(guard.gpu_engine("pid_4711_luid_0x00000000_0x0000C1E5_phys_0_eng_3_engtype_VideoDecode"),
                         (4711, "luid_0x00000000_0x0000C1E5_phys_0_eng_3"))
        self.assertIsNone(guard.gpu_engine("_Total"))
        self.assertEqual(guard.busiest([("3d", 20.0), ("video", 30.0), ("3d", 15.0)]), 35.0)
        self.assertIsNone(guard.busiest([]))
        one = (10, 1, "chrome.exe", 5, 0, 1)
        self.assertIsNone(self.programs().update(self.sample(1, one))[0].gpu)                             # can't be measured: not 0
        self.assertEqual(self.programs().update(self.sample(1, one, gpu={}))[0].gpu, 0.0)

    def test_camera_goes_by_the_whole_path(self):
        uses = [{"device": "webcam", "key": self.OTHER.replace("\\", "#"), "until": None},
                {"device": "microphone", "key": self.CHROME.replace("\\", "#"), "until": 5.0},
                {"device": "microphone", "key": "Microsoft.WindowsCamera_8wekyb3d8bbwe", "until": None}]
        rows = self.programs().update(self.sample(1, (10, 1, "chrome.exe", 5, 0, 1), (12, 1, "chrome.exe", 5, 0, 1),
                                                  (14, 1, "WindowsCamera.exe", 5, 0, 1), uses=uses))
        self.assertEqual([(r.camera, r.microphone) for r in rows], [(False, False), (True, False), (False, True)])

    def test_internet(self):
        def talk(pid, remote, state="ESTABLISHED"):
            return {"proto": "tcp", "state": state, "remote": remote, "rport": 443, "pid": pid}
        rows = self.programs().update(self.sample(1, *((pid, 1, "x", 5, 0, 1) for pid in (10, 12, 13)), connections=[
            talk(10, "1.2.3.4"), talk(10, "192.168.0.9"), talk(12, "192.168.0.9"), talk(13, "127.0.0.1"), talk(13, "8.8.8.8", "TIME_WAIT")]))
        self.assertEqual([r.net for r in rows], ["net", "lan", None])

    def test_what_must_not_end(self):
        one = [(pid, 1, name, 5, 0, 1) for pid, name in ((10, "chrome.exe"), (12, "chrome.exe"), (13, "svchost.exe"), (14, "other.exe"))]
        rows = self.programs(critical={10: False, 12: True, 13: False}.get, own=(10,)).update(self.sample(1, *one))
        self.assertEqual([r.locked for r in rows], ["tasks_own", "tasks_protected", "tasks_protected", "tasks_unknown"])
        for row in rows:
            self.assertEqual(guard.end_program(row, end=lambda pid, born, code: self.fail("ended")), (0, 1))

    def test_ending(self):
        row = self.programs().update(self.sample(1, (11, 10, "chrome.exe", 6, 0, 9), (10, 1, "chrome.exe", 5, 0, 1)))[0]
        asked = []
        self.assertEqual(guard.end_program(row, end=lambda pid, born, code: asked.append((pid, born)) or {10: "denied", 11: "gone"}[pid]), (1, 1))
        self.assertEqual(asked, [(10, 5), (11, 6)])            # the one that started the other goes first

    def test_the_desktop_comes_back(self):
        """Windows starts Explorer again only if it hasn't ended with 1."""
        self.paths = {}
        rows = {r.file: r for r in self.programs().update(self.sample(1, (10, 1, "chrome.exe", 5, 0, 1), (20, 1, "explorer.exe", 5, 0, 1)))}
        codes = []
        with mock.patch.object(guard, "desktop_back", lambda: codes.append("back")):
            for row in (rows["chrome.exe"], rows["explorer.exe"]):
                guard.end_program(row, end=lambda pid, born, code: codes.append(code) or "ended")
        self.assertEqual(codes, [1, 0xFFFFFFFF, "back"])
        for there, started in ((True, 0), (False, 1)):
            with mock.patch.object(guard.winapi, "has_taskbar", lambda: there), mock.patch.object(guard.subprocess, "Popen") as start:
                guard.desktop_back(patience=0)
                self.assertEqual(start.call_count, started)

    def test_a_false_svchost_can_be_ended(self):
        with mock.patch.object(guard, "windows_dir", lambda: r"C:\Windows"):
            for path, wanted in ((r"C:\Windows\System32\svchost.exe", True), ("", True), (r"C:\Users\x\svchost.exe", False), (r"C:\WindowsX\svchost.exe", False)):
                self.assertEqual(guard.protected("svchost.exe", path), wanted, path)
            self.assertFalse(guard.protected("notepad.exe", r"C:\Windows\notepad.exe"))

    def test_start_time(self):
        """Some parts of Windows have none, and Windows can't show a time before 1970."""
        now = 134000000000000000
        rows = self.programs().update(self.sample(1, (10, 1, "a.exe", now, 0, 1), (12, 1, "b.exe", 5, 0, 1), (13, 1, "c.exe", 0, 0, 1)))
        self.assertEqual([r.since for r in rows], [guard.filetime(now), None, None])

    def test_nothing_is_made_up(self):
        """GPU: the first look has nothing to compare with yet."""
        one = (10, 1, "chrome.exe", 5, 0, 1)
        self.assertIsNone(self.programs().update(self.sample(1, one, gpu=guard.SOON))[0].gpu)
        counter = guard.GpuCounter.__new__(guard.GpuCounter)
        counter._since = guard.time.monotonic()
        self.assertEqual(counter.read(), guard.SOON)

    def test_rows_stay_and_keep_their_place(self):
        p, a, b = self.programs(), (10, 1, "chrome.exe", 5, 0, 1), (12, 1, "zoom.exe", 5, 0, 2)
        first = p.update(self.sample(1, a, b))
        again = p.update(self.sample(3, a, b, (13, 1, "svchost.exe", 5, 0, 99)))
        self.assertTrue(first[0] is again[0] and first[1] is again[1])
        self.assertEqual([r.ram for r in guard.arrange(again, "all", "ram")], [99, 2, 1])
        self.assertEqual([r.ram for r in guard.arrange(again, "all", "ram", shown=first)], [1, 2, 99])
        self.assertEqual([r.file for r in guard.arrange(again, "all", "name", "ZOOM")], ["zoom.exe"])
        self.assertEqual(guard.arrange(again, "apps", "ram"), [])


if __name__ == "__main__":
    unittest.main()
