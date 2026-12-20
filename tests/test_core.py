"""Tests for the pure logic in core.py (no GUI, no network).

Run from the project root with the same Python that runs the app
(it needs tkinter, which core imports):

    python -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core  # noqa: E402


class VersionCompare(unittest.TestCase):
    def test_tuple_order(self):
        self.assertGreater(core._ver_tuple("v1.4"), core._ver_tuple("v1.3"))
        self.assertGreater(core._ver_tuple("1.10"), core._ver_tuple("1.9"))
        self.assertEqual(core._ver_tuple("v1.2"), core._ver_tuple("1.2"))


class ParseProxies(unittest.TestCase):
    def test_formats(self):
        text = "\n".join([
            "1.2.3.4:8080",                       # ip:port
            "user:pass@proxy.example.com:3128",   # auth, hostname
            "5.6.7.8:1080:bob:secret",            # ip:port:user:pass
            "http://9.9.9.9:80",                  # with scheme
            "   ",                                 # blank -> ignored
            "not-a-proxy",                        # junk -> ignored
        ])
        proxies = core.parse_proxies(text)
        self.assertEqual(len(proxies), 4)

    def test_auth_extracted(self):
        p = core.parse_proxies("user:pass@proxy.example.com:3128")[0]
        blob = repr(p).lower()
        self.assertIn("proxy.example.com", blob)
        self.assertIn("3128", blob)


class LinkScanUrlOnly(unittest.TestCase):
    def test_does_not_fetch_by_default(self):
        d = core.scan_link("http://paypa1-login.xyz/verify")
        self.assertFalse(d["fetched"])          # the link is NOT opened
        self.assertEqual(d["chain"], [d["input"]])
        self.assertIsNone(d["status"])

    def test_flags_from_url_alone(self):
        codes = {f["code"] for f in core.scan_link("http://paypa1-login.xyz/verify")["flags"]}
        self.assertIn("http", codes)            # no HTTPS
        self.assertIn("tld", codes)             # .xyz

    def test_raw_ip_and_at(self):
        codes = {f["code"] for f in core.scan_link("http://user@1.2.3.4/go")["flags"]}
        self.assertIn("at", codes)
        self.assertIn("ip", codes)

    def test_clean_url(self):
        d = core.scan_link("https://github.com/l53s")
        self.assertEqual(d["verdict"], "clean")

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            core.scan_link("")


class ChecksumParsing(unittest.TestCase):
    def test_from_release_body(self):
        body = "notes\nSHA256 of Multitool.exe: " + "a" * 64 + "\nthanks"
        self.assertEqual(core._sha256_for(body, "Multitool.exe"), "a" * 64)

    def test_from_sums_file(self):
        self.assertEqual(core._sha256_for("B" * 64 + "  Multitool.exe\n", "Multitool.exe"), "b" * 64)

    def test_bare_sidecar(self):
        self.assertEqual(core._sha256_for("C" * 64, "Multitool.exe"), "c" * 64)

    def test_none_when_absent(self):
        self.assertIsNone(core._sha256_for("no hash here", "Multitool.exe"))


class UpdateRefusesUnverified(unittest.TestCase):
    def test_refuses_without_exe_or_checksum(self):
        # not a frozen build and/or no checksum -> never self-replaces
        with self.assertRaises(RuntimeError):
            core.do_update("http://example/Multitool.exe", None)


if __name__ == "__main__":
    unittest.main()
