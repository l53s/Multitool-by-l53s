"""One test for every defect that the review of 1.5 has found (no internet, no window; what
needs a window is in open_pages.py)."""
import hashlib
import http.server
import importlib.util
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
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core  # noqa: E402
import guard  # noqa: E402
import media  # noqa: E402
import strings  # noqa: E402,F401  (registers the texts)
from l53s_ui import colors, i18n, storage, winapi  # noqa: E402
from l53s_ui.errors import error_key  # noqa: E402

LOCKED = PermissionError(13, "in use")


class DataCase(unittest.TestCase):
    """With a data folder of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "l53s"
        self.data.mkdir()
        self.patch(storage, "DATA_DIR", self.data)
        self.patch(core, "DATA_DIR", self.data)
        self.patch(core, "NOTES_FILE", self.data / "multitool_notes.json")
        self.patch(storage, "problems", [])
        self.patch(storage, "_WAIT", 0)
        self.own, self.notes = self.data / "multitool_settings.json", core.NOTES_FILE

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value, create=True)
        p.start()
        self.addCleanup(p.stop)

    def load(self):
        ts = storage.ToolSettings("MULTITOOL")
        ts.load(migrate=True)
        return ts

    def locked(self, *names):
        """Path.read_bytes() fails for these files, as if a virus scanner held them."""
        real = Path.read_bytes

        def read(path):
            if path.name in names:
                raise LOCKED
            return real(path)
        return mock.patch.object(Path, "read_bytes", read)

    def names(self):
        return sorted(f.name for f in self.data.iterdir())


class A1Settings(DataCase):
    def test_a_bom_is_no_damage(self):
        self.own.write_bytes(b"\xef\xbb\xbf" + json.dumps({"favorites": ["dupes"]}).encode())
        self.assertEqual(self.load()["favorites"], ["dupes"])
        self.assertEqual(storage.problems, [])

    def test_a_broken_file_is_put_aside(self):
        self.own.write_text('{"favorites": ["dupes"')
        ts = self.load()
        ts["launches"] += 1
        self.assertTrue(ts.save())
        aside = [n for n in self.names() if ".broken-" in n]
        self.assertEqual(len(aside), 1)
        self.assertEqual((self.data / aside[0]).read_text(), '{"favorites": ["dupes"')
        self.assertEqual(storage.problems, [(self.own.name, "broken", aside[0])])

    def test_a_locked_file_is_never_replaced(self):
        self.own.write_text('{"favorites": ["dupes"]}')
        with self.locked(self.own.name):
            ts = self.load()
        ts["launches"] += 1
        ts.save()
        self.assertEqual(self.own.read_text(), '{"favorites": ["dupes"]}')
        self.assertEqual(storage.problems[0][1], "locked")

    def test_a_file_that_is_locked_for_a_moment(self):
        self.own.write_text('{"favorites": ["dupes"]}')
        real, tries = Path.read_bytes, []

        def read(path):
            tries.append(path)
            if len(tries) < 3:
                raise LOCKED
            return real(path)
        with mock.patch.object(Path, "read_bytes", read):
            self.assertEqual(self.load()["favorites"], ["dupes"])

    def test_the_shared_settings_too(self):
        try:
            from l53s_ui import brand
        except ImportError:
            self.skipTest("no customtkinter")
        shared = self.data / "settings.json"
        self.patch(brand, "FILE", shared)
        self.patch(brand, "settings", dict(brand.DEFAULTS))
        self.patch(brand, "_may_write", True)
        shared.write_text('{"scheme": "red", "other": 1}')
        with self.locked("settings.json"):
            brand.load()
        brand.save()
        self.assertEqual(json.loads(shared.read_text()), {"scheme": "red", "other": 1})
        shared.write_text("{")
        brand.load()
        self.assertTrue(brand.save())
        self.assertEqual(sum(".broken-" in n for n in self.names()), 1)


class A2Notes(DataCase):
    def test_a_broken_file_is_put_aside(self):
        self.notes.write_text('[{"name": "a", "path": "C:/x"}')
        self.assertEqual(core.load_notes(), [])
        core.save_notes([{"name": "b", "path": "C:/y"}])
        self.assertEqual(sum(".broken-" in n for n in self.names()), 1)

    def test_nothing_is_saved_over_a_locked_file(self):
        self.notes.write_text('[{"name": "a", "path": "C:/x"}]')
        with self.locked(self.notes.name):
            core.load_notes()
        with self.assertRaises(OSError):
            core.save_notes([{"name": "b", "path": "C:/y"}])
        self.assertEqual(core.load_notes()[0]["name"], "a")
        core.save_notes([])


class A3Restore(DataCase):
    def setUp(self):
        super().setUp()
        self.own.write_text('{"favorites": ["sort"]}')
        self.notes.write_text('[{"name": "now", "path": "x"}]')
        self.before = {n: (self.data / n).read_bytes() for n in self.names()}
        self.zip = self.tmp / "b.zip"

    def pack(self, **files):
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_STORED) as z:
            z.writestr(core._MANIFEST, "{}")
            for name, text in files.items():
                z.writestr(name.replace("__", "."), text)

    def unchanged(self):
        self.assertEqual({n: (self.data / n).read_bytes() for n in self.before}, self.before)

    def test_damaged_zip_changes_nothing(self):
        # an old backup with favorites in settings.json, and a CRC error in the other file
        self.pack(settings__json='{"favorites": ["dupes"]}', multitool_notes__json='[{"name": "OLD", "path": "x"}]')
        raw = self.zip.read_bytes()
        at = raw.index(b'"OLD"')
        self.zip.write_bytes(raw[:at] + b'"0LD"' + raw[at + 5:])
        with self.assertRaisesRegex(RuntimeError, "bad"):
            core.restore_backup(self.zip)
        self.unchanged()

    def test_wrong_content_changes_nothing(self):
        for name, text in (("settings__json", "[1]"), ("multitool_notes__json", "{"), ("multitool_settings__json", "\0")):
            self.pack(language__txt="de", **{name: text})
            with self.assertRaisesRegex(RuntimeError, "bad"):
                core.restore_backup(self.zip)
            self.unchanged()

    def test_size_limit(self):
        self.patch(core, "_MAX_FILE", 100)
        self.pack(language__txt="x" * 101)
        with self.assertRaisesRegex(RuntimeError, "bad"):
            core.restore_backup(self.zip)

    def test_full_disk_puts_everything_back(self):
        self.pack(multitool_notes__json="[]", multitool_settings__json="{}", settings__json="{}")
        real, written = core.atomic_write, []

        def write(path, data):
            written.append(path)
            if len(written) == 2:
                raise OSError(28, "disk full")
            real(path, data)
        self.patch(core, "atomic_write", write)
        with self.assertRaises(OSError):
            core.restore_backup(self.zip)
        self.unchanged()
        self.assertFalse((self.data / "settings.json").exists())

    def test_only_known_files_and_the_old_state_is_kept(self):
        self.pack(multitool_notes__json="[]", evil__exe="MZ", **{"..__x": "1"})
        self.assertEqual(core.restore_backup(self.zip), 1)
        self.assertEqual(self.names(), sorted(["multitool_before_restore.zip", *self.before]))
        core.restore_backup(self.data / core.BEFORE_RESTORE)          # and back again
        self.unchanged()

    def test_no_access_is_not_a_bad_backup(self):
        with self.assertRaises(OSError):
            core.restore_backup(self.tmp / "missing.zip")


class A4Backup(DataCase):
    def test_no_left_overs(self):
        for name in ("settings.json", "settings.json.tmp", "settings.json.broken-1", "multitool_notes.json", core.BEFORE_RESTORE):
            (self.data / name).write_text("{}")
        self.assertEqual([f.name for f in core.backup_targets()], ["multitool_notes.json", "settings.json"])

    def test_no_half_zip(self):
        (self.data / "settings.json").write_text("{}")
        with mock.patch.object(zipfile.ZipFile, "write", side_effect=OSError("disk full")), self.assertRaises(OSError):
            core.make_backup(self.tmp / "out")
        self.assertEqual(list((self.tmp / "out").iterdir()), [])


class A5OneInstance(unittest.TestCase):
    def start(self, answers, **more):
        """answers: (handle, error code) for each CreateMutexW."""
        code = []
        k32 = mock.Mock()

        def create(*_):
            handle, error = answers.pop(0) if len(answers) > 1 else answers[0]
            code.append(error)
            return handle
        k32.CreateMutexW.side_effect = create
        with mock.patch.object(winapi, "dll", lambda name: k32), mock.patch.object(winapi.time, "sleep"), \
                mock.patch.multiple(winapi.ctypes, set_last_error=lambda n: None, get_last_error=lambda: code[-1], create=True):
            return winapi.OneInstance("x", **more).first

    def test_first_and_second(self):
        self.assertTrue(self.start([(1, 0)]))
        self.assertFalse(self.start([(1, 183)]))
        self.assertFalse(self.start([(None, 5)]))           # the other one runs as administrator

    def test_after_a_restart_it_waits_for_the_old_one(self):
        self.assertTrue(self.start([(1, 183), (None, 5), (1, 0)], wait=5))


class A6KillSwitch(unittest.TestCase):
    def arm(self, is_up, waiter=lambda: lambda s: time.sleep(0.005), block=lambda: None):
        ks = guard.KillSwitch(is_up=is_up, block=block, waiter=waiter)
        ks.POLL, ks.SILENCE = 0.02, 0.2
        seen, done = [], threading.Event()
        ks.arm({"id": "x", "name": "vpn"}, lambda state, error: (seen.append((state, str(error or ""))), done.set()))
        self.addCleanup(ks.disarm)
        return ks, seen, done

    def test_any_error_that_lasts_blocks_and_is_reported(self):
        for error in (ValueError, OSError):
            looks = []

            def is_up(_):
                looks.append(1)
                if len(looks) > 1:
                    raise error("?")
                return True
            ks, seen, done = self.arm(is_up)
            self.assertTrue(done.wait(3), error)
            self.assertEqual((ks.state, seen), ("blocked", [("blocked", "ks_silent")]))

    def test_a_short_silence_is_no_lost_connection(self):
        looks = []

        def is_up(_):
            looks.append(1)
            if 1 < len(looks) < 4:
                raise OSError
            return True
        ks, seen, done = self.arm(is_up)
        self.assertFalse(done.wait(0.5))
        self.assertEqual(ks.state, "armed")

    def test_a_question_that_never_returns(self):
        looks = []

        def is_up(_):
            looks.append(1)
            if len(looks) > 1:
                time.sleep(3)
            return True
        ks, seen, done = self.arm(is_up)
        self.assertTrue(done.wait(2))
        self.assertEqual(ks.state, "blocked")

    def test_a_broken_waiter_is_no_reason_to_stop(self):
        def wait(seconds):
            raise OSError
        state = {"up": True}
        ks, seen, done = self.arm(lambda _: state["up"], waiter=lambda: wait)
        self.assertFalse(done.wait(0.3))
        state["up"] = False
        self.assertTrue(done.wait(2))
        self.assertEqual(ks.state, "blocked")

    def test_failed_wait_is_an_error(self):
        w = guard._AddressChange.__new__(guard._AddressChange)
        w.event, w._wait = 1, lambda event, ms: 0xFFFFFFFF
        with mock.patch.object(guard.ctypes, "get_last_error", lambda: 6, create=True), self.assertRaises(OSError):
            w(0.1)


class A7Unknown(unittest.TestCase):
    def blocked(self, result, stored):
        run = mock.Mock(side_effect=result) if isinstance(result, Exception) else mock.Mock(return_value=result)
        with mock.patch.object(guard, "_run", run), mock.patch.object(guard, "_rule_stored", lambda: stored):
            return guard.internet_blocked()

    def test_no_answer_is_no_no(self):
        import subprocess
        self.assertIsNone(self.blocked(subprocess.TimeoutExpired("netsh", 20), None))
        self.assertIsNone(self.blocked(OSError(), None))
        self.assertIs(self.blocked(OSError(), True), True)
        self.assertIs(self.blocked((1, "?"), True), True)          # the firewall service is off
        self.assertIs(self.blocked((1, "?"), False), False)

    def test_no_uninstall_and_no_success_without_an_answer(self):
        removed, settings = [], mock.Mock(locked=True)
        with mock.patch.object(guard, "internet_blocked", lambda: None):
            with self.assertRaisesRegex(guard.GuardError, "ks_unknown"):
                guard.uninstall(guard.KillSwitch(), settings, lambda: removed.append(1))
            with mock.patch.object(guard, "_run", lambda *a: (1, "")), self.assertRaises(OSError):
                guard.allow_internet()
            with mock.patch.object(guard, "_func", lambda *a: lambda *b: 42), mock.patch.object(guard, "_dll", lambda n: None), \
                    mock.patch.object(guard.time, "sleep"), self.assertRaisesRegex(guard.GuardError, "ks_release_fail"):
                guard.allow_internet(elevate=True)
        self.assertEqual((removed, settings.locked), ([], False))


class A9Paths(unittest.TestCase):
    def test_windows_programs_with_their_full_path(self):
        with mock.patch.object(winapi, "windows_dir", lambda: r"C:\Windows"):
            self.assertEqual(winapi.system_path("netsh.exe"), r"C:\Windows\System32\netsh.exe")
            self.assertEqual(winapi.system_path("explorer.exe"), r"C:\Windows\explorer.exe")
            self.assertEqual(winapi.system_path("powershell.exe"), r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")

    def test_nowhere_a_bare_name(self):
        bare = re.compile(r"""(Popen|\brun|"runas",|call)\(?\s*\[?\s*["'](netsh|powershell|cmd|taskkill|ping|explorer|nvidia-smi)(\.exe)?["']""")
        library = re.compile(r"ctypes\.WinDLL\((?!name, use_last_error=True, winmode=0x800)")
        for path in [*ROOT.glob("*.py"), *(ROOT / "l53s_ui").glob("*.py")]:
            source = path.read_text(encoding="utf-8")
            found = [m[0] for m in bare.finditer(source) if not m[0].endswith('.exe"')] + library.findall(source)
            self.assertEqual(found, [], path.name)


class A10Batches(DataCase):
    def test_random_folder_and_quotes(self):
        started = []
        self.patch(core, "is_admin", lambda: False)
        self.patch(tempfile, "tempdir", str(self.tmp))
        with mock.patch.object(core.subprocess, "Popen", lambda cmd, **k: started.append(cmd)):
            core._run_batch(["echo 1"])
            core._run_batch(["echo 1"])
        folders = sorted(self.tmp.glob("l53s_job_*"))
        self.assertEqual(len(folders), 2)
        for cmd in started:
            self.assertRegex(cmd, r'cmd\.exe" /d /s /c ""[^"]+run\.bat""$')
        text = (folders[0] / "run.bat").read_bytes().decode()
        self.assertTrue(text.rstrip().endswith(f'rd /s /q "{folders[0]}" & exit'))
        self.assertNotIn("\n", text.replace("\r\n", ""))

    def test_the_cleanup_leaves_it_alone(self):
        for name in ("l53s_job_a/run.bat", "x/y.tmp"):
            (self.tmp / "t" / name).parent.mkdir(parents=True)
            (self.tmp / "t" / name).write_text("x")
        self.patch(core, "temp_dir", lambda: self.tmp / "t")
        self.assertEqual([p.name for p, _ in core.old_temp_files("all")], ["y.tmp"])

    def test_update_batch(self):
        lines = [x.replace("\\", "/") for x in core._update_batch(Path("/a & b/100%/Multitool.exe"), Path("/a & b/100%/Multitool_new.exe"))]
        self.assertIn('move /y "/a & b/100%%/Multitool_new.exe" "/a & b/100%%/Multitool.exe" >nul 2>&1', lines)
        self.assertEqual(lines[-1], 'start "" /d "/a & b/100%%" "/a & b/100%%/Multitool.exe" --restarted')


class A11Duplicates(DataCase):
    def test_look_again_before_deleting(self):
        files = {n: self.tmp / n for n in "abcdef"}
        for f in files.values():
            f.write_text("same")

        def entry(name, on):
            st = files[name].stat()
            return files[name], st.st_size, st.st_mtime, on
        groups = [[entry("a", False), entry("b", True)], [entry("c", False), entry("d", True)], [entry("e", False), entry("f", True)]]
        files["c"].unlink()                                  # the one to keep is gone
        os.utime(files["f"], (1, 1))                         # the one to delete was changed
        self.assertEqual(core.safe_to_delete(groups), ([files["b"]], [files["d"], files["f"]]))


class A12History(DataCase):
    def test_off_for_new_users_only(self):
        self.assertFalse(self.load()["term_history"])
        self.own.write_text('{"term_history": true, "term_history_items": ["dir"]}')
        self.assertEqual((self.load()["term_history"], self.load()["term_history_items"]), (True, ["dir"]))


class B1Links(unittest.TestCase):
    def test_table(self):
        for link, verdict, code in (
                ("evil-login.tk/?next=https://paypal.com", "low", "tld"), ("192.168.0.1/x?u=http://a.de", "high", "ip"),
                ("https://www.p\u0430ypal.com", "high", "puny"), ("https://evil.tk.", "low", "tld"), ("HTTP://example.com", "low", "http"),
                ("javascript:alert(1)", "high", "scheme"), ("data:text/html,x", "high", "scheme"), ("file:///C:/x.exe", "high", "scheme"),
                ("https://", "invalid", None), ("mailto:a@b.de", "invalid", "scheme"), ("https://www.paypal.com./", "clean", None)):
            d = core.scan_link(link)
            self.assertEqual(d["verdict"], verdict, link)
            self.assertIn(code, {f["code"] for f in d["flags"]} | {None}, link)

    def test_other_spellings(self):
        for link, host in (("https:\\\\evil.tk\\x", "evil.tk"), ("https:/evil.tk", "evil.tk"), ("EVIL%2Etk", "evil.tk"),
                           ("http://a@b.de:80/x", "b.de"), ("evil\u3002tk", "evil.tk"), ("m\u00fcnchen.de", "xn--mnchen-3ya.de"),
                           ("example.com:8080/x", "example.com"), ("http://[::1]:80/", "::1")):
            self.assertEqual(core.read_link(link)[1], host, link)
        for link in ("https://paypal.com%40evil.com", "http://a b.de", "https://.", "http://[abc", "http://x:99999/", "?x", "//"):
            with self.assertRaises(core.LinkError, msg=link):
                core.read_link(link)

    def test_foreign_letters(self):
        def codes(host):
            return {f["code"] for f in core.scan_link(host)["flags"]}
        self.assertEqual((codes("m\u00fcnchen.de"), core.scan_link("m\u00fcnchen.de")["verdict"]), ({"idn"}, "low"))
        self.assertEqual(core.scan_link("xn--mnchen-3ya.de")["verdict"], "low")
        self.assertEqual(codes("\u043f\u0440\u0438\u043c\u0435\u0440.\u0440\u0444"), {"idn"})         # an ordinary Russian name
        self.assertEqual(core.scan_link("\u0430\u0440\u0440\u04cf\u0435.com")["verdict"], "high")         # "apple", all Cyrillic


class B2Redirects(unittest.TestCase):
    def follow(self, chain, status=200, err=None):
        with mock.patch.object(core, "_follow", lambda url: ([url, *chain], status, err)):
            return core.scan_link("https://example.com", fetch=True)

    def test_every_step_counts(self):
        self.assertEqual(self.follow(["http://1.2.3.4/x", "https://example.org"])["verdict"], "high")
        self.assertEqual(self.follow(["file:///C:/x.exe"])["verdict"], "high")
        self.assertEqual(self.follow(["https://example.org"])["verdict"], "clean")

    def test_never_clean_after_an_error(self):
        for status, err in ((None, "TimeoutError"), (404, None), (503, None)):
            d = self.follow([], status, err)
            self.assertEqual((d["verdict"], d["flags"][-1]["code"]), ("low", "failed"))

    def test_for_real(self):
        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302 if self.path != "/end" else 404)
                self.send_header("Location", {"/a": "/end", "/f": "file:///etc/passwd", "/ftp": "ftp://127.0.0.1:1/x"}.get(self.path, ""))
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        with mock.patch.dict(os.environ, {"no_proxy": "*"}):
            self.assertEqual(core._follow(base + "/a")[:2], ([base + "/a", base + "/end"], 404))
            self.assertIn("scheme", {f["code"] for f in core.scan_link(base + "/f", fetch=True)["flags"]})
            chain, status, err = core._follow(base + "/ftp")
            self.assertEqual((chain[-1], bool(err)), ("ftp://127.0.0.1:1/x", True))
            srv.shutdown()
            srv.server_close()
            chain, status, err = core._follow(base + "/a")
            self.assertEqual((status, bool(err)), (None, True))


class B3Brands(unittest.TestCase):
    def test_imitations(self):
        def codes(host):
            return {f["code"] for f in core.scan_link(host)["flags"]}
        for host in ("paypa1.com", "paypa1-secure.com", "g00gle.com", "rnicrosoft.com", "m1crosoft.com"):
            self.assertIn("typo", codes(host), host)
        for host in ("paypal.co", "google.shop", "amazon.cm"):
            self.assertIn("ending", codes(host), host)
        for host in ("amazon.com.be", "stearns.com", "1and1.com", "discord.gg", "apple.co", "google.co", "google.fr", "amazon.eu", "dkb.de"):
            self.assertEqual(core.scan_link(host)["verdict"], "clean", host)


class LocalServer(unittest.TestCase):
    """A little web server that gives the same answer to everything."""

    def serve(self, body, headers=()):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                for h in headers:
                    self.send_header(*h)
                self.end_headers()
                try:
                    for part in body if isinstance(body, list) else [body]:
                        self.wfile.write(part)
                        self.wfile.flush()
                        time.sleep(0.05 if isinstance(body, list) else 0)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.daemon_threads = True
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv.server_port


class B4B5Proxies(LocalServer):
    def test_exceptions_of_the_system_dont_count(self):
        port = self.serve(b"9.8.7.6")
        with mock.patch.dict(os.environ, {"no_proxy": "*", "NO_PROXY": "*"}):
            r = core.check_proxy(core.parse_proxies(f"127.0.0.1:{port}")[0])
        self.assertEqual((r["ok"], r.get("ip")), (True, "9.8.7.6"))          # so it was asked, not the real site

    def test_what_makes_an_entry_the_same(self):
        self.assertEqual([p["scheme"] for p in core.parse_proxies("http://1.2.3.4:80 socks5://1.2.3.4:80 1.2.3.4:80")], ["http", "socks5"])
        self.assertEqual(len(core.parse_proxies("a:b@1.2.3.4:80 a:c@1.2.3.4:80 a:b@1.2.3.4:80")), 2)
        p = core.parse_proxies("us%40er:p%3Aw@1.2.3.4:80")[0]
        self.assertEqual((p["user"], p["pass"]), ("us@er", "p:w"))


class B6Limits(LocalServer):
    def test_size_and_time(self):
        with mock.patch.dict(os.environ, {"no_proxy": "*"}):
            url = f"http://127.0.0.1:{self.serve(b'x' * 5000)}/"
            self.assertEqual(len(core.fetch(url, limit=5000)), 5000)
            with self.assertRaises(OSError):
                core.fetch(url, limit=4999)
            url = f"http://127.0.0.1:{self.serve([b'x'] * 100)}/"             # a drop every now and then
            with self.assertRaises(TimeoutError):
                core.fetch(url, timeout=5, total=0.3)


class B7Hashes(unittest.TestCase):
    H = {32: "d41d8cd98f00b204e9800998ecf8427e", 64: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}

    def test_found_in_any_form(self):
        h = self.H[64]
        for text in (h, h.upper(), f"{h}  Multitool.exe", f"sha256:{h}", f"SHA256 (a.zip) = {h}", f"  {h} *x\n",
                     " ".join(h[i:i + 2] for i in range(0, 64, 2)), "SHA-256: " + h):
            self.assertEqual(core.find_hashes(text), [h], text)
        self.assertEqual(core.find_hashes(self.H[32]), [self.H[32]])
        for text in ("abc", h[:-1], h + "0", "Multitool.exe", ""):
            self.assertEqual(core.find_hashes(text), [], text)


class B8UpdateHash(unittest.TestCase):
    A, B = "a" * 64, "b" * 64

    def test_no_hash_of_another_file(self):
        self.assertIsNone(core._sha256_for(f"{self.A}  Other.exe", "Multitool.exe"))
        self.assertIsNone(core._sha256_for(f"{self.A}  OldMultitool.exe\n{self.B}  Multitool.exe.sig", "Multitool.exe"))
        self.assertEqual(core._sha256_for(self.A + "\n", "Multitool.exe"), self.A)
        self.assertEqual(core._sha256_for(f"{self.A} *Other.exe\n{self.B} *Multitool.exe", "Multitool.exe"), self.B)

    def test_the_exe_is_chosen_by_its_name(self):
        release = {"tag_name": "v9", "body": "", "assets": [{"name": n, "browser_download_url": "u/" + n} for n in (
            "Setup.exe", "Setup.exe.sha256", "Multitool.exe", "Multitool.exe.sha256")]}
        answers = {"u/Setup.exe.sha256": self.A, "u/Multitool.exe.sha256": f"{self.B}  Multitool.exe"}
        with mock.patch.object(core, "fetch", lambda url, **k: answers.get(url, json.dumps(release)).encode()):
            info = core.check_update("1.5")
        self.assertEqual((info["exe_url"], info["sha256"]), ("u/Multitool.exe", self.B))


class B9Entries(DataCase):
    def test_autostart(self):
        there = self.tmp / "Multitool.exe"
        there.write_text("x")
        store = {}
        self.patch(core, "set_autostart", lambda on: store.update(cmd=core.launch_command()))
        self.patch(core, "_autostart_command", lambda: store.get("cmd"))
        self.assertFalse(core.repair_autostart())                         # never switched on: leave it
        for old, enabled, repaired in ((f'"{self.tmp / "gone.exe"}"', False, True), (f'"{there}"', False, False),
                                       (core.launch_command(), True, False)):
            store["cmd"] = old
            self.assertEqual((core.autostart_enabled(), core.repair_autostart()), (enabled, repaired), old)
            self.assertEqual(store["cmd"] == core.launch_command(), enabled or repaired)

    def test_right_click_entry(self):
        commands, there = [], self.tmp / "m.exe"
        there.write_text("x")
        self.patch(guard, "_menu_commands", lambda: list(commands))
        self.patch(guard, "set_sandbox_menu", lambda on, launch, text: commands.__setitem__(slice(None), [guard._menu_command(launch)] * 4))
        self.assertFalse(guard.repair_sandbox_menu('"new"', ""))
        commands[:] = [f'"{there}" --sandbox "%1"'] * 4
        self.assertFalse(guard.sandbox_menu_enabled('"new"'))
        self.assertFalse(guard.repair_sandbox_menu('"new"', ""))          # belongs to a copy that still exists
        commands[:] = ['"C:\\gone.exe" --sandbox "%1"'] * 4
        self.assertTrue(guard.repair_sandbox_menu('"new"', ""))
        self.assertTrue(guard.sandbox_menu_enabled('"new"'))


class B10B11Files(DataCase):
    def test_what_cant_be_read_is_counted(self):
        for n in ("a", "b", "c"):
            (self.tmp / n).write_text("same")
        real = core.hashes
        self.patch(core, "hashes", lambda p, *a: real(p, *a) if Path(p).name != "c" else (_ for _ in ()).throw(LOCKED))
        unread = []
        groups = core.find_duplicates(self.tmp, lambda f: None, unread=unread)
        self.assertEqual(([Path(p).name for p in unread], len(groups[0][1])), (["c"], 2))
        scan, unread = os.scandir, []

        def scandir(path):
            if str(path).endswith("l53s"):
                raise LOCKED
            return scan(path)
        with mock.patch.object(core.os, "scandir", scandir):
            core.biggest(self.tmp, 3, unread=unread)
        self.assertEqual([Path(p).name for p in unread], ["l53s"])

    @unittest.skipIf(os.name == "nt", "Windows only tells it for its own folder")
    def test_hard_links_count_once(self):
        (self.tmp / "a").write_bytes(b"x" * 1000)
        os.link(self.tmp / "a", self.tmp / "l53s" / "b")
        self.assertEqual(core.FolderSizes(self.tmp).scan().level(str(self.tmp))[0], 1000)


class B12Camera(unittest.TestCase):
    def test_a_crashed_program_is_done(self):
        def use(key, app):
            return dict(device="webcam", key=key, app=app, since=5, until=None)
        uses = [use("C:#Zoom.exe", "Zoom.exe"), use("C:#Obs.exe", "Obs.exe"), use("Microsoft.WindowsCamera_x", "WindowsCamera")]
        found = guard.without_crashed(uses, lambda: {1: "zoom.exe"})
        self.assertEqual([u["until"] for u in found], [None, 5, None])
        self.assertEqual(guard.without_crashed(uses, dict), uses)         # Windows didn't say what runs


@unittest.skipUnless(os.name == "nt", "needs a console of Windows")
class RealConsole(unittest.TestCase):
    def test_a_program_in_it(self):
        code = ("i, o = open('CONIN$'), open('CONOUT$', 'w'); o.write('name?'); o.flush(); "
                "print('hello', i.readline().strip(), file=o, flush=True)")
        console = winapi.PseudoConsole(f'"{sys.executable}" -c "{code}"', 60, 10)
        end, seen = threading.Timer(20, console.close), b""
        end.start()
        while data := console.read():
            if b"name?" in data:
                console.resize(70, 12)
                console.write(b"Bob\r")
            seen += data
        end.cancel()
        self.assertIn(b"hello Bob", seen)
        console.close()                      # once more does no harm

    def test_a_program_that_is_not_there(self):
        with self.assertRaises(OSError):
            winapi.PseudoConsole("no_such_program.exe", 60, 10)


class Descendants(unittest.TestCase):
    def test_a_number_that_was_given_out_again(self):
        running = [(7, 1, "old.exe"), (8, 1, "own.exe")]
        self.assertEqual(winapi.descendants(1, running, born={1: 100, 7: 50, 8: 120}.get), [(8, "own.exe")])


class C13Contrast(unittest.TestCase):
    def test_every_scheme_on_every_background(self):
        for mode, pal in colors.PALETTES.items():
            grounds = {k: pal[k] for k in ("bg", "panel", "panel2", "term")}
            texts = {k: pal[k] for k in ("text", "muted", "warn", "danger")}
            for name in colors.SCHEMES:
                sc = colors.scheme_display(name, mode == "light")
                for what, text in {**texts, name: sc["accent"]}.items():
                    for where, ground in {**grounds, **({"tint": sc["tint"]} if what == name else {})}.items():
                        self.assertGreaterEqual(round(colors.contrast_ratio(text, ground), 2), 4.5, (mode, what, where))


class C14Small(DataCase):
    def test_port_of_ipv6_and_unknown_hosts(self):
        import socket
        try:
            srv = socket.create_server(("::1", 0), family=socket.AF_INET6)
        except OSError:
            self.skipTest("no IPv6")
        with srv:
            self.assertTrue(core.port_open("::1", srv.getsockname()[1]))
        with mock.patch.object(socket, "getaddrinfo", side_effect=socket.gaierror), self.assertRaises(socket.gaierror):
            core.port_open("nowhere.invalid", 80)

    def test_explorer(self):
        started = []
        with mock.patch.object(core, "explore", lambda p, select=False: started.append((p, select))):
            f = self.tmp / "a,b.txt"
            f.write_text("x")
            core.open_in_explorer(f)
            core.open_in_explorer(self.tmp)
            with self.assertRaises(FileNotFoundError):
                core.open_in_explorer(self.tmp / "gone")
        self.assertEqual(started, [(f, True), (self.tmp, False)])
        with mock.patch.object(winapi.subprocess, "Popen", started.append), mock.patch.object(winapi.os, "name", "nt"), \
                mock.patch.object(winapi, "windows_dir", lambda: r"C:\Windows"):
            winapi.explore(r"C:\a,b.txt", select=True)
        self.assertEqual(started[-1], '"C:\\Windows\\explorer.exe" /select,"C:\\a,b.txt"')

    def test_empty_folders_can_be_cancelled(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(core.Cancelled):
            core.empty_folders(self.tmp, stop)


class DMedia(DataCase):
    def download(self, error=None, fmt="mp4", folder=None, **more):
        used = []

        class YDL:
            def __init__(self, opts):
                used.append(opts)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def extract_info(self, url, download):
                if error:
                    raise RuntimeError(error)
                return {"title": "x", "ext": "mp4"}
        with mock.patch.dict(sys.modules, yt_dlp=types.SimpleNamespace(YoutubeDL=YDL)), \
                mock.patch.object(media, "find_ffmpeg", lambda: "ffmpeg"), \
                mock.patch.object(media, "find_js_runtimes", lambda: {"deno": "/d/deno"}):
            media.download("u", fmt, None, folder or self.tmp, lambda *a: None, **more)
        return used[0]

    def test_js_runtime(self):
        self.assertEqual(self.download()["js_runtimes"], {"deno": {"path": "/d/deno"}})
        exe = self.tmp / ("deno.exe" if os.name == "nt" else "deno")
        exe.write_text("")
        with mock.patch.object(media.shutil, "which", lambda n: None), mock.patch.object(media, "_base_dir", lambda: self.tmp):
            self.assertEqual(media.find_js_runtimes(), {"deno": str(exe)})

    def test_locked_cookies_have_their_own_text(self):
        for text in ("Failed to decrypt with DPAPI. See ...", "Could not copy Chrome cookie database."):
            with self.assertRaises(media.CookiesLocked):
                self.download(text)
        with self.assertRaises(media.BotCheck):
            self.download("Sign in to confirm you're not a bot")

    def test_with_the_real_yt_dlp(self):
        """A feed with two files on a little local server."""
        if importlib.util.find_spec("yt_dlp") is None:
            self.skipTest("no yt-dlp")
        wav = b"RIFF$\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0D\xac\0\0\x88X\x01\0\x02\0\x10\0data\0\0\0\0"

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                feed = self.path == "/feed.xml"
                items = "".join(f"<item><title>{i}</title><link>http://127.0.0.1:{srv.server_port}/{i}.wav</link></item>" for i in "ab")
                body = f"<?xml version='1.0'?><rss><channel><title>My list</title>{items}</channel></rss>".encode() if feed else wav
                self.send_response(200)
                self.send_header("Content-Type", "text/xml" if feed else "audio/wav")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body if self.command == "GET" else b"")
            do_HEAD = do_GET

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        folder, url = self.tmp / "$HOME %(x)s", f"http://127.0.0.1:{srv.server_port}/feed.xml"

        def load(**more):
            with mock.patch.dict(os.environ, {"no_proxy": "*", "HOME": str(self.tmp / "wrong")}), \
                    mock.patch.object(media, "find_ffmpeg", lambda: None), open(os.devnull, "w") as quiet, \
                    mock.patch.object(sys, "stdout", quiet), mock.patch.object(sys, "stderr", quiet):
                return media.download(url, "mp4", None, folder, lambda *a: None, **more)
        with self.assertRaises(media.IsPlaylist) as e:
            load()
        self.assertEqual((e.exception.title, e.exception.count, list(folder.iterdir())), ("My list", None, []))        # a feed doesn't say how many
        load(playlist=True)
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["a [a].wav", "b [b].wav"])
        url = f"http://127.0.0.1:{srv.server_port}/single.wav"
        load()                             # one file is no playlist
        self.assertIn("single [single].wav", [f.name for f in folder.iterdir()])

    def test_placeholders_in_the_folder(self):
        folder = self.tmp / "$HOME %(title)s"
        opts = self.download(folder=folder)
        self.assertEqual(opts["paths"], {"home": str(folder)})
        self.assertNotIn("HOME", opts["outtmpl"])

    def test_playlist_is_asked_about(self):
        ask = self.download()["match_filter"]
        for info in ({"title": "one video"}, {"playlist": "x", "playlist_index": 2, "playlist_count": 9}, {"playlist": "x", "playlist_count": 1},
                     {"playlist": None, "playlist_index": None}):       # what yt-dlp sets for every single video
            self.assertIsNone(ask(info, incomplete=True))
        self.assertNotIn("match_filter", self.download(playlist=True))

    def fake_ffmpeg(self, code):
        script = self.tmp / "ff.py"
        script.write_text(code)
        import subprocess
        real = subprocess.Popen
        (self.tmp / "in.wav").write_text("x")
        return mock.patch.multiple(media, find_ffmpeg=lambda: "ffmpeg", _duration=lambda f, s: 10.0), mock.patch.object(
            media.subprocess, "Popen", lambda cmd, **k: real([sys.executable, "-u", str(script)], **k))

    def test_convert_shows_progress_and_real_errors(self):
        a, b = self.fake_ffmpeg("import time\nprint('out_time_us=5000000', flush=True); time.sleep(0.6); print('progress=end')")
        seen = []
        with a, b:
            media.to_mp3(self.tmp / "in.wav", None, "192k", lambda *a: None, progress=seen.append)
        self.assertIn(0.5, seen)
        a, b = self.fake_ffmpeg("print('out_time_us=N/A'); print('in.wav: Invalid data found'); raise SystemExit(1)")
        with a, b, self.assertRaisesRegex(RuntimeError, "^in.wav: Invalid data found$"):
            media.to_mp3(self.tmp / "in.wav", None, "192k", lambda *a: None)

    def test_convert_only_stops_without_progress(self):
        a, b = self.fake_ffmpeg("import time\nfor i in range(1, 9): print(f'out_time_us={i}000', flush=True); time.sleep(0.2)")
        with a, b:
            media.to_mp3(self.tmp / "in.wav", None, "192k", lambda *a: None, limit=1)
        a, b = self.fake_ffmpeg("import time\ntime.sleep(20)")
        with a, b, self.assertRaises(RuntimeError):
            media.to_mp3(self.tmp / "in.wav", None, "192k", lambda *a: None, limit=0.5)


class EProject(unittest.TestCase):
    def test_l53s_ui_brings_its_own_texts(self):
        import subprocess
        code = ("import sys; sys.modules['customtkinter'] = sys.modules['tkinter'] = None\n"
                "from l53s_ui import i18n\nprint(' '.join(i18n.S))")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        own = set(r.stdout.split())
        self.assertGreater(len(own), 100, r.stderr)
        for path in (ROOT / "l53s_ui").glob("*.py"):
            used = set(re.findall(r"""\bt\(["']([a-z0-9_]*[a-z0-9])["'][,)]""", path.read_text(encoding="utf-8")))
            self.assertFalse(used - own, path.name)

    def test_version_stays(self):
        self.assertIn('VERSION = "1.5"', (ROOT / "main.py").read_text(encoding="utf-8"))
        self.assertTrue(i18n.S["cl_v15"])



def program_file(folder, name, subsystem):
    """The first bytes of an exe: 2 = with windows, 3 = for the console."""
    head = b"MZ".ljust(60, b"\0") + (64).to_bytes(4, "little")
    file = folder / name
    file.write_bytes(head + b"PE\0\0".ljust(92, b"\0") + subsystem.to_bytes(2, "little") + bytes(40))
    return str(file)


class TerminalPrograms(DataCase):
    """notepad.exe (5) with a helper (7), and ping.exe (6), all started in the shell (1)."""

    def setUp(self):
        super().setUp()
        self.tree, self.ended, self.sent = {1: [(5, "notepad.exe")], 5: [(7, "helper.exe")]}, [], []
        paths = {5: program_file(self.tmp, "w.exe", 2), 6: program_file(self.tmp, "c.exe", 3), 7: str(self.tmp / "gone.exe")}

        def below(pid):
            return [x for child in self.tree.get(pid, []) for x in (*below(child[0]), child)]
        for name, value in (("descendants", below), ("program_path", paths.get), ("end_process", lambda pid: self.ended.append(pid) or True)):
            self.patch(core, name, value)
        self.shell = core.ShellSession.__new__(core.ShellSession)
        self.shell.alive, self.shell.on_output, self.shell.screen = True, None, core.Screen(80, 25)
        self.shell._lock, self.shell.proc, self.shell.write = threading.Lock(), types.SimpleNamespace(pid=1), self.sent.append

    def test_what_kind_of_program(self):
        self.assertTrue(winapi.window_program(program_file(self.tmp, "a.exe", 2)))
        self.assertFalse(winapi.window_program(program_file(self.tmp, "b.exe", 3)))
        self.assertFalse(winapi.window_program(""))

    def test_stop_leaves_windows_alone(self):
        self.shell.stop(0.1)
        self.assertEqual(self.ended, [])
        self.tree[1].append((6, "ping.exe"))
        self.shell.stop(0.1)
        self.assertEqual(self.ended, [6])

    def test_clear_with_an_open_window(self):
        self.shell.clear()
        self.assertEqual(self.sent, ["\x1b", "cls\r"])

    def test_paste_takes_no_control_characters(self):
        self.shell.paste("a\x03b\tc\x1b[201~\nd")
        self.assertEqual(self.sent, ["ab\tc[201~\rd"])


class Deno(DataCase):
    def setUp(self):
        super().setUp()
        self.zip = self.tmp / "deno.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("deno.exe", b"MZ" + bytes(5000))
        self.sha = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.deno(self.sha)
        self.folder = self.data / "deno"

    def deno(self, sha, size=None):
        self.patch(media, "DENO", types.SimpleNamespace(url=self.zip.as_uri(), sha256=sha, size=size or self.zip.stat().st_size))

    def test_get_find_remove(self):
        seen = []
        path = media.get_deno(seen.append)
        self.assertEqual([f.name for f in self.folder.iterdir()], ["deno.exe"])
        self.patch(media, "_find_program", lambda exe, *a: None)
        self.assertEqual(media.find_js_runtimes(), {"deno": path})
        self.patch(media, "_find_program", lambda exe, *a: "/installed" if exe == "deno" else None)
        self.assertEqual(media.find_js_runtimes(), {"deno": "/installed"})
        self.assertNotIn("deno.exe", [f.name for f in core.backup_targets()])
        self.patch(core, "set_autostart", lambda on: None)
        self.assertEqual(core.uninstall_info()["also"], [path])
        core.uninstall()
        self.assertFalse(self.folder.exists())
        self.assertNotIn("also", core.uninstall_info())

    def test_the_wrong_file(self):
        big = self.tmp / "big.zip"         # goes on and on: stop
        big.write_bytes(bytes(1 << 20))
        for sha, size in (("0" * 64, None), (hashlib.sha256(big.read_bytes()).hexdigest(), 10)):
            self.deno(sha, size)
            self.zip = big
            with self.assertRaises(RuntimeError) as e:
                media.get_deno()
            self.assertEqual((str(e.exception), error_key(e.exception)), ("checksum-mismatch", "err_checksum"))
            self.assertFalse(self.folder.exists())

    def test_cancelled(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(core.Cancelled):
            media.get_deno(cancel=cancel)
        self.assertFalse(self.folder.exists())

    def test_what_is_there_stays_if_it_fails(self):
        self.folder.mkdir()
        (self.folder / "deno.exe").write_text("old")
        self.deno("0" * 64)
        with self.assertRaises(RuntimeError):
            media.get_deno()
        self.assertEqual({f.name: f.read_text() for f in self.folder.iterdir()}, {"deno.exe": "old"})

    def test_foreign_files_stay(self):
        media.get_deno()
        (self.folder / "mine.txt").write_text("x")
        self.patch(core, "set_autostart", lambda on: None)
        core.uninstall()
        self.assertEqual([f.name for f in self.folder.iterdir()], ["mine.txt"])


@unittest.skipUnless(os.name == "nt", "needs Windows")
class RealPrograms(unittest.TestCase):
    """The task manager with a program that really runs."""

    def test_find_and_end(self):
        import guard
        program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(program.kill)
        found = {p.pid: p for p in guard.process_list()}
        mine, me = found[program.pid], found[os.getpid()]
        self.assertEqual((mine.parent, mine.name.lower()), (os.getpid(), Path(sys.executable).name.lower()))
        self.assertLess(abs(guard.filetime(mine.born) - time.time()), 30)
        self.assertGreater(me.cpu, 0)
        self.assertEqual(Path(winapi.program_path(program.pid)).name.lower(), mine.name.lower())
        self.assertFalse(winapi.is_critical(program.pid))
        self.assertIsNone(winapi.is_critical(0xFFFFFFF0))
        self.assertEqual(winapi.end_exactly(program.pid, mine.born + 1), "gone")          # another one had this number
        self.assertIsNone(program.poll())
        self.assertEqual(winapi.end_exactly(program.pid, mine.born, 5), "ended")
        self.assertEqual(program.wait(10), 5)
        self.assertEqual(winapi.end_exactly(program.pid, mine.born), "gone")
        winapi.windows_of_programs()


class OnlineOnly(DataCase):
    def test_duplicates_do_not_download(self):
        for name in "ab":
            (self.tmp / name).write_text("same")
        self.patch(core, "_only_online", lambda st: True)
        read = []
        self.patch(core, "hashes", lambda *a: read.append(a))
        online = []
        self.assertEqual(core.find_duplicates(self.tmp, lambda f: None, online=online), [])
        self.assertEqual((len(online), read), (2, []))


if __name__ == "__main__":
    unittest.main()
