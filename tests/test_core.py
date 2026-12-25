"""Tests for the logic in core.py, media.py and the GUI-free parts of l53s_ui (no internet).

None of these modules needs customtkinter, so a plain Python without tkinter is enough:

    python -m unittest discover -s tests
"""
import ast
import ctypes
import http.server
import json
import os
import queue
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402
import media  # noqa: E402
from l53s_ui import colors, errors, i18n, jobs, keys, motion, storage, tokens, winapi  # noqa: E402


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
                "import core, guard, media, strings, l53s_ui.jobs, l53s_ui.storage, l53s_ui.colors, l53s_ui.motion, "
                "l53s_ui.tokens, l53s_ui.rows, l53s_ui.errors, l53s_ui.keys, l53s_ui.winapi, l53s_ui.i18n")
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

    def test_sparkasse_names_are_never_clean_unless_known(self):
        def codes(host):
            return [f["code"] for f in core.scan_link(host)["flags"]]
        for name in ["sparkasse-online", "sparkasse-service", "sparkasse-secure", "sparkasse-tan",
                     "sparkasse-freischaltung", "sparkasse-hilfe", "sparkasse-app", "sparkasse-de", "meine-sparkasse"]:
            self.assertEqual(codes(name + ".de"), ["brand"], name)
            self.assertEqual(core.scan_link(name + ".de")["verdict"], "low", name)
            self.assertEqual(core.scan_link("http://" + name + ".de")["verdict"], "med", name)
        for name in ["sparkasse-dessau", "sparkasse-heidelberg", "foerde-sparkasse"]:
            self.assertEqual(codes(name + ".de"), ["brand_unverified"], name)
            self.assertEqual(core.scan_link(name + ".de")["verdict"], "low", name)
        for host in ["sparkasse.de", "haspa.de", *core._BRAND_ALLOW["sparkasse"]]:
            self.assertEqual(core.scan_link(host)["verdict"], "clean", host)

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

    def test_a_removed_setting_is_ignored_and_leaves_the_file(self):
        self.own.write_text('{"sidebar_compact": true, "clock": "12h"}')
        ts = self.load()
        self.assertNotIn("sidebar_compact", ts)
        self.assertEqual(ts["clock"], "12h")
        self.assertTrue(ts.save())
        stored = json.loads(self.own.read_text())
        self.assertEqual((set(stored), stored["clock"]), (set(storage.TOOL_DEFAULTS), "12h"))
        ts["from_somewhere"] = 1                            # save() writes known keys only
        ts.save()
        self.assertNotIn("from_somewhere", json.loads(self.own.read_text()))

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


def shown(screen):
    """All lines, also those that have moved out at the top."""
    return ["".join(line.chars).rstrip() for line in screen._lines]


class TerminalScreen(unittest.TestCase):
    def screen(self, *parts, cols=10, rows=4):
        s = core.Screen(cols, rows)
        for part in parts:
            s.feed(part)
        return s

    def test_text_and_cursor(self):
        for parts, wanted in (
                (["abc\r\nde"], ["abc", "de", "", ""]), (["10%\r20%"], ["20%", "", "", ""]), (["abc\x1b[2D-"], ["a-c", "", "", ""]),
                (["0123456789AB"], ["0123456789", "AB", "", ""]),               # wraps with the next character …
                (["0123456789\r\nAB"], ["0123456789", "AB", "", ""]),          # … and not before it
                (["a\tb"], ["a       b", "", "", ""]), (["\x1b[3;4Hx"], ["", "", "   x", ""]),
                (["abcdef\x1b[3G\x1b[K"], ["ab", "", "", ""]), (["abcdef\x1b[3G\x1b[2X"], ["ab  ef", "", "", ""]),
                (["abcdef\x1b[3G\x1b[2P"], ["abef", "", "", ""]), (["abc\x1b[2G\x1b[2@"], ["a  bc", "", "", ""]),
                (["a\r\nb\r\nc\x1b[2;1H\x1b[L"], ["a", "", "b", "c"]), (["a\r\nb\r\nc\x1b[1;1H\x1b[M"], ["b", "c", "", ""]),
                (["a\r\nb\x1b[2J\x1b[Hc"], ["c", "", "", ""]), (["x\x1b]0;a title\x07y"], ["xy", "", "", ""]), (["a\x1b[3b"], ["aaaa", "", "", ""]),
                (["\x1b[?9001h\x1b[?1004hok"], ["ok", "", "", ""])):
            self.assertEqual(shown(self.screen(*parts)), wanted, parts)

    def test_a_stream_cut_anywhere(self):
        stream = "\x1b]0;title\x07\x1b[1;31mred\x1b[m \x1b[38;2;1;2;3mx\x1b[0m\r\n\x1b[?25lab\x1b[1Dc\x1b[2;8Hend"
        whole = self.screen(stream).take()
        for size in range(1, len(stream)):
            cut = self.screen(*(stream[i:i + size] for i in range(0, len(stream), size)))
            self.assertEqual(cut.take(), whole, size)

    def test_live_display(self):
        """What rich & co. do: back up, erase, draw again. Nothing may be left over or pile up."""
        s = self.screen("start\r\n")
        for i in range(50):
            s.feed(("\r\x1b[2K\x1b[1A\x1b[2K" if i else "") + f"user {i}\r\nbar {i}")
        self.assertEqual((shown(s), s.top), (["start", "user 49", "bar 49", ""], 0))

    def test_wide_characters(self):
        s = self.screen("a日b\r\n123456789日")
        self.assertEqual(shown(s)[:3], ["a日b", "123456789", "日"])
        s.feed("\x1b[1;3H-")                 # its second half is overwritten: nothing of it stays
        self.assertEqual(shown(s)[0], "a -b")
        s = self.screen("e\u0301x \u2714\ufe0f")
        self.assertEqual((shown(s)[0], s.x), ("e\u0301x \u2714\ufe0f", 4))

    def test_colors(self):
        s = self.screen("\x1b[31mA\x1b[1;44mB\x1b[39;49;22mC\x1b[38;5;200mD\x1b[48;2;1;2;300mE\x1b[0;7mF\x1b[mG")
        [(_, runs), *_] = s.take().lines
        self.assertEqual([(text, style[:3], style[5]) for text, style, cursor in runs if not cursor], [
            ("A", (1, None, False), False), ("B", (1, 4, True), False), ("C", (None, None, False), False), ("D", (200, None, False), False),
            ("E", (200, "#0102ff", False), False), ("F", (None, None, False), True), ("G", core.PLAIN[:3], False)])

    def test_history_and_what_has_changed(self):
        s = self.screen()
        self.assertEqual([n for n, _ in s.take().lines], [0, 1, 2, 3])
        s.feed("one\r\ntwo")
        self.assertEqual([n for n, _ in s.take().lines], [0, 1])
        self.assertEqual([n for n, _ in s.take().lines], [1])         # only where the cursor is
        s.feed("\r\n3\r\n4\r\n5")
        now = s.take()
        self.assertEqual((now.first, now.end, s.top, [n for n, _ in now.lines]), (0, 5, 1, [1, 2, 3, 4]))
        s.feed("\x1b[1;1Hx")
        self.assertEqual([n for n, _ in s.take().lines], [1, 4])      # the lines keep their numbers
        s.forget_history()
        self.assertEqual((s.take().first, shown(s)[0]), (1, "xwo"))

    def test_history_has_an_end(self):
        s = core.Screen(20, 4, history=100)
        for i in range(3000):
            s.feed(f"{i}\r\n")
        self.assertLessEqual(len(s._lines), 100 + 4 + 500)
        self.assertEqual(shown(s)[-2], "2999")

    def test_editor_and_back(self):
        s = self.screen("before\r\n$ \x1b[?1049h\x1b[2J\x1b[Hfile\r\n1\r\n2\r\n3\r\n4\r\n5")
        self.assertEqual((shown(s), s.top), (["2", "3", "4", "5"], 0))
        s.feed("\x1b[?1049lx")
        self.assertEqual(shown(s), ["before", "$ x", "", ""])

    def test_size(self):
        s = self.screen("1\r\n2\r\n3")
        s.resize(20, 3)                      # the empty line goes …
        self.assertEqual((shown(s), s.top, s.y), (["1", "2", "3"], 0, 2))
        s.resize(20, 2)                      # … then the first one moves out
        self.assertEqual((shown(s), s.top, s.y), (["1", "2", "3"], 1, 1))
        s.resize(20, 4)
        self.assertEqual((len(s._lines), s.top, s.take().end), (5, 1, 5))

    def test_answers(self):
        s = self.screen()
        self.assertTrue(s.feed("\x1b[c").startswith("\x1b[?"))       # without it Windows 11 waits three seconds
        self.assertEqual(s.feed("ab\x1b[6n\x1b[5n"), "\x1b[1;3R\x1b[0n")

    def test_nonsense_does_no_harm(self):
        rnd = random.Random(1)
        s = self.screen()
        for _ in range(3000):
            s.feed("".join(rnd.choice("\x1b[[;?0129abHJKLMPX@rhlm\r\n\t日\u0301") for _ in range(12)))
            if rnd.random() < 0.02:
                s.resize(rnd.randint(1, 30), rnd.randint(1, 9))
            now = s.take()
            self.assertEqual((now.end - s.top, len(s._lines)), (s.rows, now.end - now.first))
            self.assertTrue(0 <= s.x < s.cols and 0 <= s.y < s.rows)


class FakeConsole:
    """Stands in for winapi.PseudoConsole: `out` is what the program prints, b"" ends it."""
    def __init__(self, command, cols, rows, env=None, cwd=None):
        self.command, self.size, self.env, self.pid = command, (cols, rows), env, 1
        self.out, self.typed = queue.Queue(), []

    def read(self):
        return self.out.get()

    def write(self, data):
        self.typed.append(data.decode())

    def resize(self, cols, rows):
        self.size = cols, rows

    def close(self):
        self.out.put(b"")


class Shell(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(core, "PseudoConsole", FakeConsole), mock.patch.object(core, "descendants", lambda pid: self.running)):
            patch.start()
            self.addCleanup(patch.stop)
        self.running, self.told, self.ended = [], [], threading.Event()
        self.s = core.ShellSession("cmd", 20, 5, on_output=self.told.append, on_exit=lambda s: self.ended.set())
        self.addCleanup(self.s.close)

    def until(self, what):
        end = time.monotonic() + 5
        while not what() and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(what())

    def test_it_is_like_the_window_of_cmd(self):
        self.assertTrue(self.s.proc.command.endswith('cmd.exe"'), self.s.proc.command)
        for name in ("PYTHONIOENCODING", "PYTHONUTF8", "PROMPT"):         # nothing of ours
            self.assertEqual(self.s.proc.env.get(name), os.environ.get(name))

    def test_one_message_until_it_is_taken(self):
        for part in (b"C:\\>", "ä".encode()[:1], "ä".encode()[1:]):
            self.s.proc.out.put(part)
        self.until(lambda: shown(self.s.screen)[0] == "C:\\>ä")
        self.assertEqual(self.told, [self.s])
        self.s.take()
        self.s.proc.out.put(b"x")
        self.until(lambda: len(self.told) == 2)

    def test_typing(self):
        self.s.run("cd x\npython y.py")
        self.s.write("\x03")
        self.s.paste("a\r\nb\x1b[c")
        self.s.proc.out.put(b"\x1b[?2004h")
        self.until(lambda: self.s.screen.bracketed)
        self.s.paste("c\nd")
        self.until(lambda: len(self.s.proc.typed) == 4)
        self.assertEqual(self.s.proc.typed, ["cd x\rpython y.py\r", "\x03", "a\rb[c", "\x1b[200~c\rd\x1b[201~"])

    def test_stop(self):
        self.running, ended = [(7, "ping.exe"), (8, "conhost.exe")], []
        with mock.patch.object(core, "end_process", lambda pid: ended.append(pid) or True):
            self.assertEqual((self.s.stop(patience=0.2), ended), (1, [7]))          # it doesn't listen to Ctrl+C
            threading.Timer(0.15, self.running.clear).start()
            self.assertEqual((self.s.stop(patience=5), ended), (0, [7]))            # it does
        self.until(lambda: self.s.proc.typed == ["\x03", "\x03"])

    def test_clear_leaves_a_running_program_alone(self):
        self.s.proc.out.put(b"1\r\n2\r\n3\r\n4\r\n5\r\n6")
        self.until(lambda: self.s.screen.top == 1)
        self.running = [(7, "ping.exe")]
        self.s.clear()
        self.assertEqual((self.s.screen.first, self.s.proc.typed), (1, []))
        self.running = []
        self.s.clear()
        self.until(lambda: self.s.proc.typed == ["\x1b", "cls\r"])

    def test_end(self):
        self.s.proc.out.put(b"")
        self.assertTrue(self.ended.wait(5))
        self.assertFalse(self.s.alive)
        self.s.write("x")
        self.assertEqual(self.s.proc.typed, [])


class ConsoleColors(unittest.TestCase):
    def test_readable_in_every_mode(self):
        for mode, pal in colors.PALETTES.items():
            ansi = colors.ansi_palette(mode, colors.scheme_display("purple" if "purple" in colors.SCHEMES else list(colors.SCHEMES)[0], mode == "light")["accent"])
            for fg in (None, *range(256), "#ffffff", "#000000"):
                for bg in (None, 0, 1, 3, 15, 226, "#808080"):
                    for swapped in (False, True):
                        text, ground = colors.console_colors(pal, ansi, fg, bg, swapped=swapped)
                        ratio = colors.contrast_ratio(text or pal["text"], ground or pal["term"])
                        self.assertGreaterEqual(ratio, 2.9, (mode, fg, bg, swapped))
        self.assertEqual(colors.console_colors(colors.PALETTES["dark"], ansi, None, None), (None, None))

    def test_the_256(self):
        self.assertEqual([colors._numbered(n) for n in (16, 21, 196, 231, 232, 255)],
                         ["#000000", "#0000ff", "#ff0000", "#ffffff", "#080808", "#eeeeee"])


class Cancelling(TempDirCase):
    def setUp(self):
        super().setUp()
        for i in range(5):
            (self.tmp / f"{i}.bin").write_bytes(b"x" * 100)
        self.cancel = threading.Event()

    def test_file_jobs_stop(self):
        self.cancel.set()
        for job in (lambda: core.find_duplicates(self.tmp, lambda f: None, self.cancel),
                    lambda: core.biggest(self.tmp, 3, self.cancel),
                    lambda: core.hashes(self.tmp / "0.bin", self.cancel)):
            self.assertRaises(jobs.Cancelled, job)

    def test_duplicates_stop_within_one_file(self):
        seen = []

        def progress(f):
            seen.append(f)
            self.cancel.set()
        with self.assertRaises(jobs.Cancelled):
            core.find_duplicates(self.tmp, progress, self.cancel)
        self.assertEqual(len(seen), 1)

    def test_proxies_dont_start_the_rest(self):
        started = []

        def check(px, timeout):
            started.append(px)
            time.sleep(0.05)
            return {"ok": False}
        with mock.patch.object(core, "check_proxy", check), self.assertRaises(jobs.Cancelled):
            core.check_proxies(list(range(200)), workers=2, cancel=self.cancel,
                               on_result=lambda *a: self.cancel.set())
        time.sleep(0.2)
        self.assertLess(len(started), 12)

    def test_ffmpeg_is_killed(self):
        import strings  # noqa: F401
        fake = self.tmp / "slow.py"
        fake.write_text("import time; time.sleep(30)")
        real = subprocess.Popen
        with mock.patch.object(media, "find_ffmpeg", lambda: "ffmpeg"), \
                mock.patch.object(media.subprocess, "Popen", lambda cmd, **k: real([sys.executable, str(fake)], **k)):
            threading.Timer(0.3, self.cancel.set).start()
            t0 = time.monotonic()
            with self.assertRaises(jobs.Cancelled):
                media.to_mp3(self.tmp / "0.bin", None, "192k", lambda *a: None, self.cancel)
        self.assertLess(time.monotonic() - t0, 10)


class Colors(unittest.TestCase):
    def test_contrast_ratio(self):
        self.assertAlmostEqual(colors.contrast_ratio("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(colors.contrast_ratio("#4c8dff", "#4c8dff"), 1.0)

    def test_terminal_colors_are_readable_in_every_scheme(self):
        for mode, pal in colors.PALETTES.items():
            for scheme in colors.SCHEMES:
                ansi = colors.ansi_palette(mode, colors.scheme_display(scheme, mode == "light")["accent"])
                self.assertEqual(len(ansi), 16)
                for code, color in ansi.items():
                    self.assertGreaterEqual(colors.contrast_ratio(color, pal["term"]), 4.5, (mode, scheme, code))


    def test_scheme_chips_are_readable_in_both_modes(self):
        for name in colors.SCHEMES:
            for light in (False, True):
                c = colors.scheme_display(name, light)
                self.assertGreaterEqual(colors.contrast_ratio(colors.readable(c["accent"], c["tint"]), c["tint"]), 4.5)


class Motion(unittest.TestCase):
    def test_easing(self):
        for ease in (motion.ease_out_cubic, motion.ease_in_out_cubic, motion.ease_out_back):
            self.assertAlmostEqual(ease(0), 0)
            self.assertAlmostEqual(ease(1), 1)
            values = [ease(i / 200) for i in range(201)]
            if ease is motion.ease_out_back:
                self.assertTrue(all(-1e-9 <= v <= 1.04 for v in values))
            else:
                self.assertEqual(values, sorted(values))

    def test_tween(self):
        tw = motion.Tween(10, 20, 0.2, start_time=5)
        self.assertEqual([tw.value(4), tw.value(5), tw.value(5.2), tw.value(99)], [10, 10, 20, 20])
        self.assertFalse(tw.done(5.1))
        self.assertTrue(tw.done(5.2))
        self.assertEqual(motion.Tween(1, 2, 0).value(0), 2)

    def test_colors_and_speed(self):
        self.assertEqual(motion.lerp_color("#102030", "#ffffff", 0), "#102030")
        self.assertEqual(motion.lerp_color("#102030", "#ffffff", 1), "#ffffff")
        self.assertEqual(motion.duration(200, "off"), 0)
        self.assertAlmostEqual(motion.duration(200, "fast"), 140)

    def test_only_the_newest_switch_counts(self):
        sw = motion.ViewSwitch()
        self.assertEqual(sw.commit(sw.request("a")), set())
        old, new = sw.request("b"), sw.request("c")
        self.assertIsNone(sw.commit(old))
        self.assertEqual(sw.commit(new), {"a"})
        self.assertEqual(sw.placed, {"c"})


class PageSwitch(unittest.TestCase):
    """The parts of a page switch that need no window."""

    def test_three_quick_clicks(self):
        sw = motion.ViewSwitch()
        sw.commit(sw.request("a"))
        tokens_ = [sw.request(v) for v in "bcd"]
        self.assertEqual([sw.commit(token) for token in tokens_], [None, None, {"a"}])
        self.assertEqual(sw.placed, {"d"})

    def test_settled(self):
        s = motion.Settled(0.150, now=10.0)
        self.assertFalse(s.look((1, 2), False, 10.00))
        self.assertFalse(s.look((1, 3), False, 10.01))      # still moving
        self.assertFalse(s.look((1, 3), True, 10.02))       # the same, but there is a job left
        self.assertTrue(s.look((1, 3), False, 10.03))

    def test_a_restless_page_runs_into_the_limit(self):
        s = motion.Settled(0.150, now=0.0)
        self.assertEqual([s.look(i, True, i * 0.05) for i in range(4)], [False, False, False, True])

    def test_picture(self):
        blue_green_red_white = bytes([255, 0, 0, 0, 0, 255, 0, 0, 0, 0, 255, 0, 255, 255, 255, 0])
        self.assertEqual(winapi.bgra_to_ppm(blue_green_red_white, 2, 2),
                         b"P6\n2 2\n255\n" + bytes([0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255]))

    def test_slow_pictures_are_given_up(self):
        full, budget = 1920 * 1080, motion.PictureBudget()
        budget.note(full, 0.5)
        self.assertTrue(budget.allowed())                    # one slow start means nothing
        budget.note(full // 2, 0.010)
        budget.note(full, 0.5)
        self.assertTrue(budget.allowed())
        for _ in range(4):
            budget.note(full, 0.050)
        self.assertFalse(budget.allowed())

    def test_wheel_over_the_scrollbar(self):
        self.assertEqual(motion.wheel_pixels(3, 60), 60)     # three units are one notch
        self.assertEqual(motion.wheel_pixels(-6, 75), -150)


class RepeatedChecks(unittest.TestCase):
    def setUp(self):
        self.timers, self.running, self.n = {}, [], 0

        def after(ms, func, *args):
            self.n += 1
            self.timers[self.n] = (ms, lambda: func(*args))
            return self.n
        self.watch = jobs.Repeat(after, self.timers.pop, lambda: 2000, lambda finished, wanted: self.running.append((finished, wanted)))

    def fire(self):
        (job, (_, func)), = self.timers.items()
        del self.timers[job]
        func()

    def test_off_and_on_during_a_check_leaves_one_chain(self):
        self.watch.start()
        self.fire()
        (finished, wanted), = self.running
        self.watch.stop()
        self.assertFalse(wanted())
        self.watch.start()
        finished()                                           # the old check ends only now
        self.assertEqual(len(self.timers), 1)
        self.fire()
        self.running[1][0]()
        self.assertEqual([ms for ms, _ in self.timers.values()], [2000])
        self.watch.stop()
        self.assertEqual(self.timers, {})


class Hover(unittest.TestCase):
    """motion.HoverState: only the item under the pointer is lit."""

    def setUp(self):
        self.dead = set()
        self.state = motion.HoverState("ABC", alive=lambda i: i not in self.dead)
        self.look = dict.fromkeys("ABC", "rest")

    def move(self, *path):
        for item in path:
            self.look.update(self.state.move(item))

    def lit(self):
        return [i for i, role in self.look.items() if role == "hover"]

    def test_fast_sweep_lights_only_the_last_item(self):
        self.move("A", "B", "C")
        self.assertEqual(self.look, {"A": "rest", "B": "rest", "C": "hover"})
        self.assertEqual(self.state.move("C"), {})          # nothing new, nothing to repaint

    def test_leaving_the_sidebar_clears_everything(self):
        self.move("A", "C", None)
        self.assertEqual(self.lit(), [])
        self.move("B", "something else")
        self.assertEqual(self.lit(), [])

    def color(self, item, selected):
        return ("selected " if item == selected else "") + self.look[item]

    def test_hovering_the_selected_item(self):
        self.move("B")
        self.assertEqual(self.color("B", selected="B"), "selected hover")
        self.move(None)
        self.assertEqual(self.color("B", selected="B"), "selected rest")

    def test_selection_changes_while_another_item_is_hovered(self):
        self.move("C")                                      # selected: A, then B
        self.assertEqual(self.state.targets("AB"), {"A": "rest", "B": "rest"})
        self.assertEqual(self.state.targets("CA"), {"C": "hover", "A": "rest"})     # A, then C itself
        self.assertEqual(self.state.hovered, "C")

    def test_destroyed_items_are_ignored(self):
        self.move("A")
        self.dead.add("A")
        self.assertEqual(self.state.move("B"), {"B": "hover"})
        self.assertEqual(self.state.move("A"), {"B": "rest"})
        self.assertIsNone(self.state.hovered)
        self.state.move("B")
        self.dead.add("B")
        self.state.set_items("ABC")
        self.assertIsNone(self.state.hovered)
        self.assertEqual(self.state.targets("ABC"), {"C": "rest"})


class WindowPosition(unittest.TestCase):
    def test_clamp(self):
        one = [(0, 0, 1920, 1040)]
        self.assertEqual(winapi.clamp_window(100, 50, 800, 600, one), (100, 50, 800, 600))
        self.assertEqual(winapi.clamp_window(2500, 200, 800, 600, one), (1120, 200, 800, 600))   # monitor is gone
        self.assertEqual(winapi.clamp_window(-50, -30, 800, 600, one), (0, 0, 800, 600))
        self.assertEqual(winapi.clamp_window(0, 0, 5000, 3000, one), (0, 0, 1920, 1040))
        two = one + [(1920, 0, 1280, 1000)]
        self.assertEqual(winapi.clamp_window(2000, 100, 800, 600, two), (2000, 100, 800, 600))
        self.assertEqual(winapi.clamp_window(0, 0, 10, 10, one, (980, 640))[2:], (980, 640))


class ToolValues(unittest.TestCase):
    def test_wrong_types_are_rejected(self):
        for key, default in storage.TOOL_DEFAULTS.items():
            for bad in (None, 1.5, object()):
                self.assertIsNone(storage._clean_tool_value(key, bad), key)
            if not isinstance(default, str):
                self.assertIsNone(storage._clean_tool_value(key, "x"), key)
            if isinstance(default, bool):
                self.assertIsNone(storage._clean_tool_value(key, 1), key)

    def test_choices_and_ranges(self):
        clean = storage._clean_tool_value
        for key, choices in storage._CHOICES.items():
            self.assertIsNone(clean(key, "nonsense"))
            for c in choices:
                self.assertEqual(clean(key, c), c)
        self.assertEqual((clean("launches", -5), clean("launches", 10 ** 9)), (0, 1000))
        self.assertEqual(clean("window", {"x": 1, "y": 2, "w": 0, "h": 5}), {})
        self.assertEqual(clean("window", {"x": 1, "y": 2, "w": 3, "h": 5, "maximized": "yes", "z": 1}),
                         {"x": 1, "y": 2, "w": 3, "h": 5, "maximized": False})
        self.assertEqual(clean("term_history_items", ["a", "a", "", 5, "b", "a"]), ["a", "b", "a"])
        self.assertEqual(len(clean("term_history_items", [str(i) for i in range(500)])), 200)
        many = [f"C:/{i % 12}" for i in range(40)]
        self.assertEqual(clean("recent_folders", {"sort": many, "x": 5}), {"sort": [f"C:/{i}" for i in range(8)]})

    def test_remember_folder(self):
        ts = storage.ToolSettings("x")
        for f in ("a", "b", "a"):
            ts.remember_folder("sort", f)
        self.assertEqual(ts["recent_folders"], {"sort": ["a", "b"]})

    def test_locked_settings_are_not_written(self):
        ts = storage.ToolSettings("x")
        ts.locked = True
        with mock.patch.object(storage, "atomic_write", side_effect=AssertionError):
            self.assertTrue(ts.save())

    def test_density(self):
        self.addCleanup(tokens.set_density, "comfortable")
        tokens.set_density("compact")
        self.assertEqual((tokens.SPACE_L, tokens.H_CONTROL), (12, 32))
        tokens.set_density("comfortable")
        self.assertEqual((tokens.SPACE_L, tokens.H_CONTROL), (16, 36))


class ErrorsAndKeys(unittest.TestCase):
    def test_error_texts(self):
        for error, key in [(socket.gaierror(11001, "x"), "err_host"), (socket.timeout("x"), "err_timeout"),
                           (urllib.error.URLError(socket.gaierror(1, "x")), "err_host"),
                           (PermissionError(13, "x"), "err_access"), (FileNotFoundError(2, "x"), "nofile"),
                           (ConnectionRefusedError(1, "x"), "err_refused"), (ConnectionResetError(1, "x"), "err_connection"),
                           (RuntimeError("bad"), "bk_bad"), (RuntimeError("something else"), None)]:
            self.assertEqual(errors.error_key(error), key, error)
        self.assertEqual(errors.error_detail(ValueError()), "ValueError")

    def test_input_checks(self):
        for host in ("", "a b", "-t", "http://x", None):
            self.assertFalse(core.valid_host(host), host)
        for host in ("localhost", "example.com", "::1", "10.0.0.1"):
            self.assertTrue(core.valid_host(host), host)
        self.assertEqual([core.parse_port(p) for p in ("80", " 65535 ", "0", "65536", "x", "-1", "²")],
                         [80, 65535, None, None, None, None, None])

    def test_no_key_is_used_twice(self):
        combos = [seq.lower() for _, seqs, _, _ in keys.SHORTCUTS for seq in seqs]
        self.assertEqual(len(combos), len(set(combos)))
        self.assertEqual(len({a for a, *_ in keys.SHORTCUTS}), len(keys.SHORTCUTS))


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
        for path in self.SOURCES:
            with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                used = set(re.findall(r"""\bt\(["']([a-z0-9_]+)["'][,)]""", fh.read()))
            self.assertFalse(used - have, f"unknown text keys in {path}")

    SOURCES = ["main.py", "media.py", "pages.py", "guard.py", "guard_pages.py", "l53s_ui/shell.py", "l53s_ui/widgets.py",
               "l53s_ui/settings_view.py", "l53s_ui/textview.py", "l53s_ui/canvaslist.py", "l53s_ui/errors.py", "l53s_ui/keys.py"]
    # these are put together from a prefix and a value
    DYNAMIC = re.compile(r"(cat|d|sc|v|c|cl|density|motion|notify|clock|age|cam|tw|tc_r|tasks_[vm])_")

    def test_no_text_is_left_over(self):
        source = ""
        for path in self.SOURCES:
            with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                source += fh.read()
        for _, key, _ in self._entries():
            if not self.DYNAMIC.match(key):
                self.assertRegex(source, f"[\"']{key}[\"']", "text key is never used")

    def test_keys_of_tables_exist(self):
        have = {key for _, key, _ in self._entries()}
        wanted = {key for _, key in keys.listing()} | {key for _, key in errors._TYPES} | set(errors._CODES.values())
        for key, prefix in (("motion", "motion_"), ("notify_done", "notify_"), ("clock", "clock_"), ("temp_age", "age_")):
            wanted |= {prefix + c for c in storage._CHOICES[key]}
        self.assertFalse(wanted - have)
        self.assertEqual(len(i18n.LANGS), 4)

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
