"""Tests for the pure logic in core.py (no GUI, no network).

core.py has no GUI imports, so these run with a plain Python — no tkinter needed:

    python -m unittest discover -s tests
"""
import ast
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402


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
        for u in ["outlook.live.com", "amazon.co.uk", "steamcommunity.com",
                  "login.microsoftonline.com", "pineapple.com", "accounts.google.com"]:
            self.assertEqual(core.scan_link(u)["verdict"], "clean", u)

    def test_phishing_still_flagged(self):
        self.assertIn("brand", {f["code"] for f in core.scan_link("paypal-login.xyz")["flags"]})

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


class UninstallTarget(unittest.TestCase):
    def test_source_mode_deletes_nothing(self):
        # not frozen → never touch program files
        self.assertEqual(core._program_target(), ("none", None))
        self.assertEqual(core.uninstall_info()["kind"], "none")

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
