"""Tests for the logic in core.py, media.py and l53s_ui.storage (no GUI, no internet).

None of these modules needs customtkinter, so a plain Python without tkinter is enough:

    python -m unittest discover -s tests
"""
import ast
import ctypes
import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from collections import deque
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import media  # noqa: E402
from l53s_ui import jobs, storage  # noqa: E402


class TempDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)


class NoGuiNeeded(unittest.TestCase):
    def test_logic_imports_without_customtkinter(self):
        code = ("import sys; sys.modules['customtkinter'] = sys.modules['tkinter'] = None; "
                "import core, media, strings, l53s_ui.jobs, l53s_ui.storage, l53s_ui.i18n")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class VersionCompare(unittest.TestCase):
    def test_tuple_order(self):
        self.assertGreater(core._ver_tuple("v1.4"), core._ver_tuple("1.3"))
        self.assertGreater(core._ver_tuple("1.10"), core._ver_tuple("1.9"))

    def test_trailing_zeros(self):
        self.assertEqual(core._ver_tuple("v1.4.0"), core._ver_tuple("1.4"))
        self.assertEqual(core._ver_tuple("1.4.0.0"), core._ver_tuple("1.4"))
        self.assertGreater(core._ver_tuple("1.5.1"), core._ver_tuple("1.5"))
        # the bug this guards against: a 1.4.0 release must not look newer than 1.4
        self.assertFalse(core._ver_tuple("1.4.0") > core._ver_tuple("1.4"))

    def test_prerelease_suffix_is_ignored(self):
        self.assertEqual(core._ver_tuple("v1.5-rc2"), (1, 5))
        self.assertEqual(core._ver_tuple("1.4b1"), (1, 4))
        self.assertEqual(core._ver_tuple("1.5-rc.2"), (1, 5))
        self.assertEqual(core._ver_tuple(""), (0,))


class ParseProxies(unittest.TestCase):
    def test_formats(self):
        text = "\n".join(["1.2.3.4:8080", "user:pass@proxy.example.com:3128",
                          "5.6.7.8:1080:bob:secret", "http://9.9.9.9:80", "   ", "not-a-proxy"])
        self.assertEqual(len(core.parse_proxies(text)), 4)

    def test_password_with_colons(self):
        p = core.parse_proxies("1.2.3.4:80:user:pa:ss")[0]
        self.assertEqual(p["user"], "user")
        self.assertEqual(p["pass"], "pa:ss")       # the colon in the password is kept

    def test_auth_at_form(self):
        p = core.parse_proxies("user:pass@proxy.example.com:3128")[0]
        self.assertEqual((p["host"], p["port"], p["user"], p["pass"]), ("proxy.example.com", 3128, "user", "pass"))

    def test_ipv6_in_brackets(self):
        got = core.parse_proxies("[::1]:8080 user:pass@[2001:db8::1]:3128 http://[fe80::2]:80:bob:pw")
        self.assertEqual([(p["host"], p["port"], p["user"], p["pass"]) for p in got],
                         [("::1", 8080, None, None), ("2001:db8::1", 3128, "user", "pass"),
                          ("fe80::2", 80, "bob", "pw")])
        self.assertEqual(core._proxy_addr(got[0]), "[::1]:8080")
        self.assertEqual(core.parse_proxies("[nonsense]:80 [::1] [::1]:x"), [])

    def test_user_without_password(self):
        p = core.parse_proxies("1.2.3.4:80:bob")[0]
        self.assertEqual((p["host"], p["port"], p["user"], p["pass"]), ("1.2.3.4", 80, "bob", ""))

    def test_check_proxy_talks_to_the_proxy(self):
        seen = []

        class Proxy(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Proxy-Authorization")))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"9.8.7.6")

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        r = core.check_proxy(core.parse_proxies(f"127.0.0.1:{srv.server_port}:bob")[0])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["ip"], "9.8.7.6")
        self.assertEqual(seen, [("http://api.ipify.org", "Basic Ym9iOg==")])       # "bob:"


class LinkScanUrlOnly(unittest.TestCase):
    def test_does_not_fetch_by_default(self):
        d = core.scan_link("http://paypa1-login.xyz/verify")
        self.assertFalse(d["fetched"])
        self.assertEqual(d["chain"], [d["input"]])

    def test_bare_input_is_https_not_flagged(self):
        d = core.scan_link("google.com")
        self.assertNotIn("http", {f["code"] for f in d["flags"]})
        self.assertEqual(d["verdict"], "clean")

    def test_explicit_http_is_flagged(self):
        self.assertIn("http", {f["code"] for f in core.scan_link("http://google.com")["flags"]})

    def test_legit_domains_clean(self):
        for u in ["outlook.live.com", "amazon.co.uk", "amazon.de", "steamcommunity.com",
                  "login.microsoftonline.com", "pineapple.com", "accounts.google.com",
                  "fonts.googleapis.com", "thebay.com", "www.paypal.com",
                  "sparkasse-bremen.de", "sparkasse-muensterland-ost.de", "berliner-sparkasse.de",
                  "www.sparkasse-hannover.de", "googlemail.com", "googlesource.com", "amazontrust.com",
                  "paypal-community.com", "microsoftedge.com", "ebaymotors.com", "steamdeck.com"]:
            self.assertEqual(core.scan_link(u)["verdict"], "clean", u)

    def test_brand_lookalikes_flagged(self):
        for u in ["paypal-login.xyz", "paypalsecure.com", "microsoftsupport.net", "appleid-verify.com",
                  "login-microsoftonline.com", "paypal.com.evil.net", "pineapple-appleid.com",
                  "paypal.s3.amazonaws.com", "sparkasse-login.xyz", "sparkasse-verify.com",
                  "sparkasse-login.de"]:
            d = core.scan_link(u)
            self.assertIn("brand", {f["code"] for f in d["flags"]}, u)

    def test_brand_alone_is_low_with_another_sign_med(self):
        for u, verdict in [("paypalsecure.com", "low"), ("sparkasse-verify.com", "low"),
                           ("paypal-login.xyz", "med"), ("sparkasse-login.xyz", "med"),
                           ("http://paypalsecure.com", "med")]:
            self.assertEqual(core.scan_link(u)["verdict"], verdict, u)

    def test_every_allowlist_entry_is_needed(self):
        # outlook is the brand in the subdomain (outlook.live.com), the others are in the domain
        for brand, domains in core._BRAND_ALLOW.items():
            for dom in domains:
                host = dom if brand in dom else f"{brand}.{dom}"
                self.assertIsNone(core._brand_lookalike(host, core._registrable(host)), host)
                without = {**core._BRAND_ALLOW, brand: domains - {dom}}
                with mock.patch.object(core, "_BRAND_ALLOW", without):
                    self.assertEqual(core._brand_lookalike(host, core._registrable(host)), brand, host)

    def test_ip_short_hex_and_octal_forms(self):
        for host in ["127.1", "0x7f000001", "0177.0.0.1", "0x7f.1", "1.2.3.4", "3232235777", "[::1]"]:
            self.assertIn("ip", {f["code"] for f in core.scan_link(f"http://{host}/")["flags"]}, host)
        for host in ["1.2.3.4.com", "0x7f.example.com", "cafe.de", "123.de", "1and1.com"]:
            self.assertNotIn("ip", {f["code"] for f in core.scan_link(f"http://{host}/")["flags"]}, host)

    def test_raw_and_decimal_ip(self):
        self.assertIn("ip", {f["code"] for f in core.scan_link("http://1.2.3.4/x")["flags"]})
        self.assertIn("ip", {f["code"] for f in core.scan_link("http://3232235777/")["flags"]})

    def test_at_trick(self):
        self.assertIn("at", {f["code"] for f in core.scan_link("http://good.com@evil.com")["flags"]})

    def test_broken_url_is_invalid_not_crash(self):
        self.assertEqual(core.scan_link("http://[abc")["verdict"], "invalid")

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            core.scan_link("")


class ChecksumParsing(unittest.TestCase):
    def test_from_release_body(self):
        self.assertEqual(core._sha256_for("notes\nSHA256 Multitool.exe " + "a" * 64, "Multitool.exe"), "a" * 64)

    def test_from_sums_file(self):
        self.assertEqual(core._sha256_for("B" * 64 + "  Multitool.exe\n", "Multitool.exe"), "b" * 64)

    def test_none_when_absent(self):
        self.assertIsNone(core._sha256_for("no hash here", "Multitool.exe"))


class UpdateRefusesUnverified(unittest.TestCase):
    def test_refuses_without_exe_or_checksum(self):
        with self.assertRaises(RuntimeError):
            core.do_update("http://example/Multitool.exe", None)


class EmptyFolders(unittest.TestCase):
    def test_nested_empty_found_in_one_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a" / "b" / "c").mkdir(parents=True)        # all empty
            (root / "keep").mkdir()
            (root / "keep" / "file.txt").write_text("x")         # not empty
            found = {p.name for p in core.empty_folders(root)}
            self.assertEqual(found, {"a", "b", "c"})

    def test_remove_deepest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "x" / "y").mkdir(parents=True)
            n = core.remove_folders(core.empty_folders(root))
            self.assertEqual(n, 2)
            self.assertFalse((root / "x").exists())

    def test_repositories_and_dot_folders_are_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "proj" / ".git" / "refs" / "tags").mkdir(parents=True)
            (root / "lib" / "node_modules" / ".cache" / "x").mkdir(parents=True)
            (root / "really" / "empty").mkdir(parents=True)
            self.assertEqual({p.name for p in core.empty_folders(root)}, {"really", "empty"})
            # not even when someone picks the inside of a repository
            self.assertEqual(core.empty_folders(root / "proj" / ".git"), [])


class SortPlanSafety(unittest.TestCase):
    def test_skips_partial_and_system_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "song.mp3").write_text("x")
            (root / "movie.crdownload").write_text("x")          # unfinished download
            (root / "desktop.ini").write_text("x")               # system file
            names = {f.name for f, _ in core.sort_plan(root, lambda c: c)}
            self.assertIn("song.mp3", names)
            self.assertNotIn("movie.crdownload", names)
            self.assertNotIn("desktop.ini", names)

    def test_reuses_existing_category_folder_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pic.png").write_text("x")
            (root / "Bilder").mkdir()                            # German name already present
            aliases = {"c_img": ["Images", "Bilder", "Imágenes"]}
            plan = core.sort_plan(root, lambda c: "Images", aliases)
            target = next(t for f, t in plan if f.name == "pic.png")
            self.assertEqual(target.name, "Bilder")             # reused, not a second "Images"

    def test_current_language_folder_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pic.png").write_text("x")
            (root / "Images").mkdir()
            (root / "Bilder").mkdir()
            aliases = {"c_img": ["Images", "Bilder", "Imágenes"]}
            for current in ("Bilder", "Images"):
                plan = core.sort_plan(root, lambda c: current, aliases)
                self.assertEqual([t.name for _, t in plan], [current])


class UninstallTarget(unittest.TestCase):
    def test_source_mode_deletes_nothing(self):
        # not frozen → never touch program files
        self.assertEqual(core._program_target(), ("none", None))
        self.assertEqual(core.uninstall_info(), {"kind": "none", "files": [], "folder": None})
        self.assertIsNone(core._uninstall_plan())

    def test_frozen_loose_exe_targets_only_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "dist" / "Multitool.exe"
            exe.parent.mkdir(parents=True)
            exe.write_text("x")
            orig_frozen = getattr(sys, "frozen", False)
            orig_exe = sys.executable
            try:
                sys.frozen = True
                sys.executable = str(exe)
                kind, path = core._program_target()
                self.assertEqual(kind, "exe")
                self.assertEqual(Path(path), exe)               # the exe, never dist\ or its parent
                self.assertNotEqual(Path(path), exe.parent)
                self.assertNotEqual(Path(path), exe.parent.parent)
            finally:
                sys.frozen = orig_frozen
                sys.executable = orig_exe

    def test_frozen_marked_folder_targets_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Multitool"
            folder.mkdir()
            (folder / core._MULTITOOL_MARK).write_text("")
            exe = folder / "Multitool.exe"
            exe.write_text("x")
            orig_frozen = getattr(sys, "frozen", False)
            orig_exe = sys.executable
            try:
                sys.frozen = True
                sys.executable = str(exe)
                kind, path = core._program_target()
                self.assertEqual(kind, "folder")
                self.assertEqual(Path(path), folder)
            finally:
                sys.frozen = orig_frozen
                sys.executable = orig_exe


class UninstallPlan(TempDirCase):
    def setUp(self):
        super().setUp()
        self.dir = self.tmp / "100% Tools"
        self.dir.mkdir()
        self.exe = self.dir / "Multitool.exe"
        for name in ("Multitool.exe", "Multitool.exe.sha256", core._MULTITOOL_MARK, "my thesis.docx"):
            (self.dir / name).write_text("x")
        self.patch(sys, "frozen", True)
        self.patch(sys, "executable", str(self.exe))

    def test_foreign_files_are_never_part_of_it(self):
        plan = core._uninstall_plan()
        self.assertEqual({f.name for f in plan["files"]},
                         {"Multitool.exe", "Multitool.exe.sha256", core._MULTITOOL_MARK})
        self.assertEqual(plan["folder"], self.dir)
        bat = core._uninstall_batch(plan)
        self.assertNotIn("thesis", bat)
        self.assertNotIn("rmdir /s", bat.lower())
        self.assertIn(f'rmdir "{self.dir}"'.replace("%", "%%"), bat)

    def test_dialog_describes_the_plan(self):
        info = core.uninstall_info()
        self.assertEqual(info["files"], [str(f) for f in core._uninstall_plan()["files"]])
        self.assertEqual(info["folder"], str(self.dir))

    def test_no_rmdir_without_marker(self):
        (self.dir / core._MULTITOOL_MARK).unlink()
        plan = core._uninstall_plan()
        self.assertIsNone(plan["folder"])
        self.assertNotIn("rmdir", core._uninstall_batch(plan))


class OwnData(TempDirCase):
    """Settings files: broken ones don't stop the app, old ones are migrated, and
    uninstall removes exactly what belongs to the Multitool."""
    OLD = {"scheme": "red", "favorites": ["dupes"], "startup_update_check": False,
           "shortcuts": [{"name": "x", "commands": ["dir"]}]}

    def setUp(self):
        super().setUp()
        self.patch(storage, "DATA_DIR", self.tmp)
        self.patch(core, "DATA_DIR", self.tmp)
        self.patch(core, "NOTES_FILE", self.tmp / "multitool_notes.json")
        self.shared = self.tmp / "settings.json"
        self.own = self.tmp / "multitool_settings.json"

    def load(self):
        ts = storage.ToolSettings("MULTITOOL")
        ts.load(migrate=True)
        return ts

    def test_one_name_for_the_settings_file(self):
        self.assertEqual(storage.tool_settings_name("MULTITOOL"), "multitool_settings.json")
        self.assertEqual(core.TOOL_SETTINGS_NAME, "multitool_settings.json")
        self.assertEqual(storage.ToolSettings(core.TOOL_NAME).file.name, core.TOOL_SETTINGS_NAME)
        self.assertEqual(core._OWN_DATA_PREFIX, "multitool_")
        self.assertEqual(storage.tool_settings_name("My Tool 2!"), "my_tool_2_settings.json")

    def test_broken_notes_are_ignored(self):
        for text in ('{"a": 1}', '"x"', "123", "not json", '[{"name": 5, "path": "x"}]', '[{"name": "a", "path": null}, 7]'):
            core.NOTES_FILE.write_text(text)
            self.assertEqual(core.load_notes(), [], text)
        core.NOTES_FILE.write_text('[{"name": "a", "path": "C:/x", "note": null}, {"name": 5, "path": "x"}]')
        self.assertEqual(core.load_notes(), [{"name": "a", "path": "C:/x", "note": ""}])

    def test_broken_settings_fall_back_to_defaults(self):
        for text in ("[]", '"x"', "123", "{", '{"favorites": 5, "shortcuts": [1, {"name": 2}], "startup_update_check": "no"}'):
            self.own.write_text(text)
            self.assertEqual(dict(self.load()), storage.TOOL_DEFAULTS, text)
            self.assertIn(type(storage.read_json_dict(self.own)), (dict, type(None)))

    def test_migration_moves_the_old_keys(self):
        self.shared.write_text(json.dumps(self.OLD))
        ts = self.load()
        self.assertEqual((ts["favorites"], ts["startup_update_check"], ts["shortcuts"][0]["name"]),
                         (["dupes"], False, "x"))
        self.assertEqual(json.loads(self.shared.read_text()), {"scheme": "red"})
        self.assertEqual(self.load(), ts)                   # and they are really stored

    def test_migration_keeps_the_old_keys_if_saving_fails(self):
        self.shared.write_text(json.dumps(self.OLD))
        with mock.patch.object(storage, "atomic_write", side_effect=OSError):
            self.assertEqual(self.load()["favorites"], ["dupes"])
        self.assertEqual(json.loads(self.shared.read_text()), self.OLD)

    def test_failed_save_is_reported_and_leaves_the_old_file(self):
        ts = self.load()
        self.assertTrue(ts.save())
        before = self.own.read_text()
        with mock.patch.object(storage.os, "replace", side_effect=PermissionError):
            self.assertFalse(ts.save())
        self.assertEqual(self.own.read_text(), before)
        self.assertEqual([f.name for f in self.tmp.iterdir()], [self.own.name])      # no .tmp left

    def test_restoring_an_old_backup_brings_its_favorites_back(self):
        z = self.tmp / "old.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr(core._MANIFEST, "{}")
            f.writestr("settings.json", json.dumps(self.OLD))
        ts = self.load()
        ts["favorites"] = ["sort"]
        ts.save()
        core.restore_backup(z)
        self.assertEqual(self.load()["favorites"], ["dupes"])

    def test_uninstall_removes_own_data_only(self):
        self.shared.write_text(json.dumps(self.OLD))
        for name in ("multitool_notes.json", "multitool_settings.json", "language.txt", "l53s-multitool-backup-1.zip"):
            (self.tmp / name).write_text("x")
        core.uninstall()
        self.assertEqual({f.name for f in self.tmp.iterdir()},
                         {"settings.json", "language.txt", "l53s-multitool-backup-1.zip"})
        self.assertEqual(json.loads(self.shared.read_text()), {"scheme": "red"})


class RecycleBin(TempDirCase):
    def recycle(self, code, aborted=0, delete=0):
        files = [self.tmp / f"{i}.txt" for i in range(3)]
        for f in files:
            f.write_text("x")

        def fake(op):
            op._obj.fAnyOperationsAborted = aborted
            for f in files[:delete]:
                f.unlink()
            return code
        shell32 = types.SimpleNamespace(SHFileOperationW=fake)
        with mock.patch.object(ctypes, "windll", types.SimpleNamespace(shell32=shell32), create=True):
            return core.to_recycle_bin(files)

    def test_result(self):
        self.assertEqual(self.recycle(0, delete=3), (3, False))
        self.assertEqual(self.recycle(1223, delete=1), (1, True))
        self.assertEqual(self.recycle(0, aborted=1, delete=2), (2, True))
        with self.assertRaises(core.RecycleError) as e:
            self.recycle(5)
        self.assertEqual(e.exception.code, 5)


class Drives(unittest.TestCase):
    def test_hanging_drive_does_not_block_the_others(self):
        release = threading.Event()
        self.addCleanup(release.set)
        asked = []

        def usage(root):
            asked.append(root)
            if root == "Z:\\":
                release.wait(20)
            if root == "E:\\":
                raise OSError("not ready")
            return types.SimpleNamespace(used=1, total=2)
        with mock.patch.object(core, "_drive_letters", lambda types: ["C:\\", "E:\\", "Z:\\"]), \
                mock.patch.object(core.shutil, "disk_usage", usage):
            t0 = time.monotonic()
            for _ in range(2):
                self.assertEqual(core.drives(timeout=0.3), [("C:\\", 1, 2)])
            self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(asked.count("Z:\\"), 1)             # not asked again while it hangs

    def test_network_drives_are_optional(self):
        seen = []
        with mock.patch.object(core, "_drive_letters", lambda types: seen.append(types) or []):
            core.drives()
            core.drives(include_network=False)
        self.assertIn(core.DRIVE_REMOTE, seen[0])
        self.assertNotIn(core.DRIVE_REMOTE, seen[1])


class ShellPrompt(unittest.TestCase):
    P = "C:\\Users\\R&D>"

    def test_nothing_is_sent_after_a_command(self):
        # an extra line would be read by the program the command starts (python -i, set /p)
        for shell in ("cmd", "powershell"):
            s = core.ShellSession.__new__(core.ShellSession)
            s._echo, out = core._CmdEchoFilter() if shell == "cmd" else None, []
            s.send_raw = out.append
            s.send("set /p N=Name:\nBob", shown=True)
            self.assertEqual(out, ["set /p N=Name:\r\nBob\r\n"])

    def test_strip_cmd_echo(self):
        pending = deque(["dir /b"])
        out, rest = core._strip_cmd_echo(f"{self.P}dir /b\na.txt\n\n{self.P}", pending)
        self.assertEqual((out, rest, list(pending)), (f"{self.P}a.txt\n\n", self.P, []))

    def test_only_a_command_behind_a_prompt_is_echo(self):
        pending = deque(["dir"])
        text = f"dir\n{self.P}other\nx {self.P}dir\n"
        self.assertEqual(core._strip_cmd_echo(text, pending), (text, ""))
        self.assertEqual(list(pending), ["dir"])

    def test_prompt_detection(self):
        for line in (self.P, "Z:\\>", "(my venv) C:\\x y>"):
            self.assertTrue(core.is_cmd_prompt(line), line)
        for line in ("", ">>> ", "Name: ", self.P + "dir", "a>"):
            self.assertFalse(core.is_cmd_prompt(line), line)

    def test_stream_split_anywhere(self):
        """What the app shows is the same however the pipe cuts the stream."""
        stream = f"echo hi\nhi\n\n{self.P}echo two\ntwo\n\n{self.P}"
        want = f"hi\n\n{self.P}echo two\ntwo\n\n{self.P}"       # the 2nd was not shown by the app
        for size in range(1, len(stream) + 1):
            f = core._CmdEchoFilter()
            self.assertEqual(f.feed("\n" + self.P), "\n" + self.P)  # a waiting prompt shows at once
            f.expect("echo hi")
            got = "".join(f.feed(stream[i:i + size]) for i in range(0, len(stream), size))
            self.assertEqual(got + f.rest(), want, size)

    def test_held_back_start_is_not_lost(self):
        f = core._CmdEchoFilter()
        f.expect("dir")
        self.assertEqual(f.feed(self.P + "di"), self.P)
        self.assertEqual(f.feed("sk"), "disk")
        f.feed("\n" + self.P + "d")
        self.assertEqual(f.rest(), "d")


class ThrottledCalls(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.q = jobs.CallQueue(clock=lambda: self.now)
        self.progress = self.q.throttled("progress", every=0.1)

    def drain(self):
        return [(f, *a) for f, a in iter(self.q.next, None)]

    def test_newest_dropped_call_is_delivered_once(self):
        for i in range(5):
            self.progress(i)
        self.assertEqual(self.drain(), [("progress", 0)])
        self.assertFalse(self.q.empty())                    # so the timer keeps running
        self.now += 0.11
        self.assertEqual(self.drain(), [("progress", 4)])
        self.assertTrue(self.q.empty())

    def test_last_progress_comes_before_the_result(self):
        self.progress("97%")
        self.progress("100%")
        self.q.put("done")
        self.now += 1
        self.assertEqual(self.drain(), [("progress", "97%"), ("progress", "100%"), ("done",)])

    def test_rate_is_limited(self):
        got = 0
        for i in range(1000):                               # one second, a call per millisecond
            self.progress(i)
            got += len(self.drain())
            self.now += 0.001
        self.assertLessEqual(got, 11)


class LinkedFolders(TempDirCase):
    def test_links_are_not_entered(self):
        (self.tmp / "junction" / "empty").mkdir(parents=True)
        (self.tmp / "parent" / "junction").mkdir(parents=True)
        (self.tmp / "real" / "empty").mkdir(parents=True)
        for d in ("junction", "real"):
            (self.tmp / d / f"{d}.bin").write_text("same content")
        with mock.patch.object(core, "_is_reparse_point", lambda p: Path(p).name == "junction"):
            self.assertEqual({p.name for p in core.empty_folders(self.tmp)}, {"empty"})
            self.assertEqual([p.parent.name for p in core.empty_folders(self.tmp)], ["real"])
            self.assertEqual([Path(p).name for _, p in core.biggest(self.tmp, 9)], ["real.bin"])
            self.assertEqual(core.find_duplicates(self.tmp, lambda f: None), [])
            with mock.patch.object(core, "temp_dir", lambda: self.tmp):
                os.utime(self.tmp / "junction" / "junction.bin", (0, 0))
                self.assertEqual(core.old_temp_files(), [])

    def test_onedrive_folders_are_real_folders(self):
        def tagged(attributes, tag):
            st = types.SimpleNamespace(st_file_attributes=attributes, st_reparse_tag=tag)
            with mock.patch.object(Path, "lstat", lambda self: st), \
                    mock.patch.object(Path, "is_symlink", lambda self: False), \
                    mock.patch.object(os.path, "isjunction", lambda p: False, create=True):
                return core._is_reparse_point("x")
        self.assertTrue(tagged(0x410, 0xA0000003))          # junction
        self.assertFalse(tagged(0x410, 0x9000601A))         # OneDrive
        self.assertFalse(tagged(0x10, 0))                   # ordinary folder


class MediaOptions(TempDirCase):
    def test_resolution_beats_codec(self):
        used = []

        class YDL:
            def __init__(self, opts):
                used.append(opts)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def extract_info(self, url, download):
                return {"title": "x", "ext": "mp4"}
        import strings  # noqa: F401  (registers the texts)
        with mock.patch.dict(sys.modules, yt_dlp=types.SimpleNamespace(YoutubeDL=YDL)), \
                mock.patch.object(media, "find_ffmpeg", lambda: "ffmpeg"):
            media.download("u", "mp4", 2160, self.tmp, lambda *a: None)
        self.assertEqual(used[0]["format_sort"][:2], ["res", "vcodec:h264"])


class StringsIntegrity(unittest.TestCase):
    """Guard the 4-language text tables: no duplicate keys, 4 entries each, and the
    same number of {} placeholders across all four languages."""

    FILES = [os.path.join(ROOT, "strings.py"), os.path.join(ROOT, "l53s_ui", "i18n.py")]

    def _entries(self):
        for path in self.FILES:
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Dict):
                    for k, v in zip(node.keys, node.values):
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            yield path, k.value, v

    def test_no_duplicate_keys(self):
        seen = {}
        for path, key, _ in self._entries():
            self.assertNotIn(key, seen, f"duplicate text key '{key}' (also in {seen.get(key)})")
            seen[key] = path

    def test_used_keys_exist(self):
        have = {key for _, key, _ in self._entries()}
        for path in ["main.py", "media.py", "pages.py", "l53s_ui/shell.py", "l53s_ui/widgets.py"]:
            with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                used = set(re.findall(r"""\bt\(["']([a-z0-9_]+)["'][,)]""", fh.read()))
            self.assertFalse(used - have, f"unknown text keys in {path}")

    def test_four_langs_same_placeholders(self):
        for path, key, v in self._entries():
            if not isinstance(v, ast.Tuple):
                continue
            self.assertEqual(len(v.elts), 4, f"'{key}' must have 4 languages")
            counts = []
            for e in v.elts:
                s = "".join(x.value for x in ast.walk(e)
                            if isinstance(x, ast.Constant) and isinstance(x.value, str))
                counts.append(len(re.findall(r"\{\}", s)))
            self.assertEqual(len(set(counts)), 1, f"'{key}' placeholder mismatch: {counts}")


if __name__ == "__main__":
    unittest.main()
