"""Tests for the temp cleanup in core.py. What Windows would answer about locked and
protected files is made up here, so they run anywhere."""
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core  # noqa: E402

HOUR = 3600


def win_error(code):
    e = PermissionError(13, "no")
    e.winerror = code
    return e


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name) / "Temp"
        self.tmp.mkdir()
        self.outside = Path(tmp.name)
        self.patch(core, "temp_dir", lambda: self.tmp)
        self.patch(core, "_RETRY_WAIT", 0)
        self.patch(core, "file_users", lambda paths: [])

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    def write(self, name, size=10, age_hours=0, root=None):
        f = (root or self.tmp) / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * size)
        self.age(f, age_hours)
        return f

    def age(self, path, hours):
        when = time.time() - hours * HOUR
        os.utime(path, (when, when))

    def fake_unlink(self, answers):
        """answers: file name → list of error codes, one per try (None: it works)."""
        real, self.tries = os.unlink, []

        def unlink(path, *a, **k):
            name = os.path.basename(path)
            self.tries.append(name)
            code = answers[name].pop(0) if answers.get(name) else None
            if code:
                raise win_error(code)
            real(path, *a, **k)
        self.patch(core.os, "unlink", unlink)


class DeleteFiles(TempCase):
    def delete(self, *files, **kw):
        return core.delete_files([(f, f.stat().st_size if f.exists() else 5) for f in files], **kw)

    def test_read_only_file_goes(self):
        f = self.write("ro.tmp", 7)
        f.chmod(stat.S_IREAD)
        self.fake_unlink({"ro.tmp": [5]})
        r = self.delete(f)
        self.assertEqual((r.deleted, r.freed, r.left, f.exists()), (1, 7, [], False))

    def test_read_only_is_put_back_if_it_stays(self):
        f = self.write("ro.tmp")
        f.chmod(stat.S_IREAD)
        self.fake_unlink({"ro.tmp": [5, 5]})
        r = self.delete(f)
        self.assertEqual([x[2] for x in r.left], ["denied"])
        self.assertFalse(f.stat().st_mode & stat.S_IWRITE)

    def test_denied_without_read_only(self):
        f = self.write("a.tmp")
        self.fake_unlink({"a.tmp": [5]})
        self.assertEqual([x[2] for x in self.delete(f).left], ["denied"])
        self.assertEqual(self.tries, ["a.tmp"])

    def test_missing_file_is_gone_but_not_freed(self):
        r = self.delete(self.tmp / "was_here.tmp")
        self.assertEqual((r.deleted, r.freed, r.left), (0, 0, []))

    def test_in_use_for_a_moment(self):
        a, b = self.write("a.tmp", 3), self.write("b.tmp", 4)
        self.fake_unlink({"a.tmp": [32, 33]})
        r = self.delete(a, b)
        self.assertEqual((r.deleted, r.freed, r.left), (2, 7, []))
        self.assertEqual(self.tries, ["a.tmp", "b.tmp", "a.tmp", "a.tmp"])        # together at the end

    def test_in_use_for_good(self):
        f = self.write("a.tmp", 3)
        self.fake_unlink({"a.tmp": [32] * 9})
        r = self.delete(f)
        self.assertEqual((r.deleted, r.left, len(self.tries)), (0, [(f, 3, "in_use")], 3))
        self.assertTrue(f.exists())

    def test_other_error(self):
        f = self.write("a.tmp")
        self.fake_unlink({"a.tmp": [1117]})
        self.assertEqual([x[2] for x in self.delete(f).left], ["other"])

    def test_nothing_outside_the_temp_folder(self):
        own = self.write("letter.txt", root=self.outside)
        sneaky = self.tmp / ".." / "letter.txt"
        r = self.delete(own, sneaky)
        self.assertEqual((r.deleted, len(r.left)), (0, 2))
        self.assertTrue(own.exists())

    def test_folder_exchanged_for_a_link(self):
        own = self.write("mine/letter.txt", root=self.outside)
        try:
            os.symlink(self.outside / "mine", self.tmp / "sub", target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.assertEqual(self.delete(self.tmp / "sub" / "letter.txt").deleted, 0)
        self.assertTrue(own.exists())

    def test_a_link_goes_its_target_stays(self):
        target = self.write("target.txt", root=self.outside)
        link = self.tmp / "link.txt"
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("no links here")
        if not os.path.islink(link):       # Wine
            self.skipTest("no real links here")
        target.chmod(stat.S_IREAD)
        self.fake_unlink({"link.txt": [5]})
        self.assertEqual([x[2] for x in self.delete(link).left], ["denied"])
        self.assertFalse(target.stat().st_mode & stat.S_IWRITE)                  # not even its attributes change
        self.assertEqual(self.delete(link).deleted, 1)
        self.assertTrue(target.exists() and not os.path.lexists(link))

    def test_cancel_in_the_middle(self):
        files, stop = [self.write(f"{i}.tmp", 2) for i in range(5)], threading.Event()
        r = self.delete(*files, progress=lambda n, total: n == 2 and stop.set(), cancel=stop)
        self.assertEqual((r.deleted, r.freed, [p.name for p, _ in r.rest]), (2, 4, ["2.tmp", "3.tmp", "4.tmp"]))
        self.assertTrue(files[2].exists())


class CleanTemp(TempCase):
    def clean(self, age="24h", **kw):
        return core.clean_temp(core.old_temp_files(age), age, **kw)

    def test_folders(self):
        self.write("a/b/c/old.tmp", age_hours=50)           # all of this goes
        self.write("mixed/old.tmp", age_hours=50)
        keep = self.write("mixed/new.tmp")
        (self.tmp / "new_empty").mkdir()                    # a program may just have made it
        (self.tmp / "old_empty" / "deep").mkdir(parents=True)
        (self.tmp / ".git" / "x").mkdir(parents=True)
        for d in ("old_empty/deep", "old_empty", ".git/x", ".git"):
            self.age(self.tmp / d, 50)
        r = self.clean()
        self.assertEqual((r.deleted, r.folders), (2, 6))
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), [".git", "mixed", "new_empty"])
        self.assertTrue(keep.exists() and self.tmp.exists())

    def test_folder_with_a_file_in_use_stays(self):
        self.write("a/one.tmp", age_hours=50)
        self.write("a/two.tmp", age_hours=50)
        self.fake_unlink({"two.tmp": [32] * 9})
        r = self.clean()
        self.assertEqual((r.deleted, r.folders, [x[2] for x in r.left]), (1, 0, ["in_use"]))
        self.assertTrue((self.tmp / "a").is_dir())

    def test_a_running_program_needs_no_rights(self):
        self.write("run.exe", age_hours=50)
        self.write("system.dat", age_hours=50)
        self.fake_unlink({"run.exe": [5], "system.dat": [5]})
        self.patch(core, "file_users", lambda paths: ["Setup"] if any("run.exe" in str(p) for p in paths) else [])
        r = self.clean()
        self.assertEqual({p.name: reason for p, _, reason in r.left}, {"run.exe": "in_use", "system.dat": "denied"})
        self.assertEqual(r.users, ["Setup"])

    def test_own_files_stay(self):
        for name, hours in (("l53s_sandbox_a/share/x.exe", 0), ("l53s_update.bat", 0), ("l53s_uninstall.bat", 0),
                            ("l53s_sandbox_b/share/y.exe", 99), ("sub/plain.tmp", 0)):
            self.write(name)
            self.age((self.tmp / name).parent.parent if "sandbox" in name else self.tmp / name, hours)
        self.assertEqual({p.name for p, _ in core.old_temp_files("all")}, {"y.exe", "plain.tmp"})
        self.age(self.tmp / "l53s_update.bat", 2)
        self.assertIn("l53s_update.bat", {p.name for p, _ in core.old_temp_files("all")})

    def test_many_files(self):
        for i in range(2000):
            (self.tmp / f"{i}").write_bytes(b"")
        seen = []
        r = self.clean("all", progress=lambda n, total: seen.append((n, total)))
        self.assertEqual((r.deleted, seen[-1], len(seen)), (2000, (2000, 2000), 2000))


class SafeTemp(unittest.TestCase):
    def test_home_is_never_the_temp_folder(self):
        env = {k: v for k, v in os.environ.items() if k not in ("TEMP", "TMP", "LOCALAPPDATA")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertNotEqual(core.temp_dir().resolve(), core.HOME.resolve())
            os.environ["LOCALAPPDATA"] = os.path.join(os.sep, "x", "Local")
            self.assertEqual(core.temp_dir(), Path(os.sep, "x", "Local", "Temp"))
            os.environ["TMP"] = "t"
            self.assertEqual(core.temp_dir(), Path("t"))

    def test_refused_folders(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "Users" / "me"
            windows, moved = Path(d) / "Windows", home / "Cloud"
            good = home / "AppData" / "Local" / "Temp"
            for f in (good, windows / "Temp", windows / "System32", moved, *(home / n for n in ("Documents", "Desktop", "Downloads", "OneDrive"))):
                f.mkdir(parents=True)
            with mock.patch.object(core, "HOME", home), \
                    mock.patch.dict(os.environ, {"SystemRoot": str(windows), "OneDrive": str(moved),
                                                 "LOCALAPPDATA": str(home / "AppData" / "Local")}):
                for bad in (Path(d).anchor, home, home.parent, Path(d), windows, windows / "System32", moved, home / "Documents",
                            home / "Desktop", home / "Downloads", home / "OneDrive", home / "AppData", home / "AppData" / "Local",
                            home / "Documents" / ".." / "Desktop", "Temp", ""):
                    self.assertFalse(core.is_safe_temp(bad), bad)
                for fine in (good, windows / "Temp", Path(d) / "Temp"):
                    self.assertTrue(core.is_safe_temp(fine), fine)

    def test_nothing_happens_there(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "letter.txt"
            f.write_text("x")
            os.utime(f, (0, 0))
            with mock.patch.object(core, "HOME", Path(d)), mock.patch.object(core, "temp_dir", lambda: Path(d)):
                for act in (lambda: core.old_temp_files("all"), lambda: core.delete_files([(f, 1)]),
                            lambda: core.old_empty_folders("all"), lambda: core.clean_temp([(f, 1)], "all"),
                            lambda: core.delete_at_restart([(f, 1)])):
                    self.assertRaises(core.UnsafeTemp, act)
            self.assertTrue(f.exists())


if __name__ == "__main__":
    unittest.main()
