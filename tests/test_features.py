import msvcrt
import os
import shutil
import tempfile
import threading
import time
import unittest

from rocketcopy import drives, winutil
from rocketcopy.engine import (CopyOptions, RetryJob, RobocopyRun, build_args, failed_paths,
                             retry_options)
from rocketcopy.gui import clean_cli_path
from rocketcopy.progress import RateMeter, eta_seconds, plural, progress_fraction
from rocketcopy.verify import verify_trees


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def run(opts):
    r = RobocopyRun(opts)
    r.start()
    r.wait()
    return r


class DryRunTests(unittest.TestCase):
    def test_args(self):
        a = build_args(CopyOptions("C:\\a", "C:\\b", dry_run=True))
        self.assertIn("/L", a)
        self.assertNotIn("/NDL", a)
        a = build_args(CopyOptions("C:\\a", "C:\\b", files=["x.txt"], recurse=False))
        self.assertEqual(a[3], "x.txt")
        self.assertNotIn("/E", a)

    def test_mirror_preview_lists_changes_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            for i in range(20):
                write(os.path.join(src, "a", f"{i}.txt"), b"1" * 100)
            old = os.path.join(dst, "a", "0.txt")
            write(old, b"1" * 100)  # same size but older, so it will be replaced
            os.utime(old, (time.time() - 3600, time.time() - 3600))
            write(os.path.join(dst, "old", "gone.txt"), b"2" * 7)
            write(os.path.join(dst, "stale.txt"), b"3" * 5)
            r = run(CopyOptions(src, dst, mode="mirror", threads=8, dry_run=True))
            st = r.snapshot()
            self.assertLess(r.exit_code, 8)
            self.assertEqual(st.copied_files, 20)
            self.assertEqual(st.extra_files, 2)
            self.assertEqual(st.extra_bytes, 12)
            self.assertEqual(st.extra_dirs, 1)
            self.assertTrue(st.extra_dir_list[0].rstrip("\\").endswith("old"))
            self.assertEqual(len(st.copy_list), 20)
            # nothing was touched
            self.assertTrue(os.path.exists(os.path.join(dst, "old", "gone.txt")))
            self.assertFalse(os.path.exists(os.path.join(dst, "a", "5.txt")))


class ErrorsAndRetryTests(unittest.TestCase):
    def test_error_line_is_parsed_as_error(self):
        # Regression: an error line contains a path and no tab, and was once
        # mistaken for a "current file" line.
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            for i in range(5):
                write(os.path.join(src, "sub", f"f{i}.bin"), b"z" * 4000)
            locked = os.path.join(src, "sub", "f2.bin")
            with open(locked, "r+b") as fh:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 4000)
                try:
                    r = run(CopyOptions(src, dst, threads=4, retries=0))
                finally:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 4000)
            st = r.snapshot()
            self.assertGreaterEqual(r.exit_code, 8)
            self.assertEqual(st.errors[0][0], 33)
            self.assertEqual(failed_paths(st.errors), [locked])
            self.assertFalse(os.path.exists(os.path.join(dst, "sub", "f2.bin")))

            jobs = retry_options(CopyOptions(src, dst, mode="mirror"), st.errors)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].files, ["f2.bin"])
            self.assertEqual(jobs[0].mode, "copy")  # retries never delete
            self.assertFalse(jobs[0].recurse)
            job = RetryJob(jobs)
            job.start()
            self.assertEqual(job.wait(), 1)
            self.assertEqual(job.snapshot().copied_files, 1)
            self.assertTrue(os.path.exists(os.path.join(dst, "sub", "f2.bin")))

    def test_retry_grouping(self):
        errors = [
            (5, "Copying File C:\\s\\a\\1.txt", "Access is denied."),
            (5, "Copying File C:\\s\\a\\1.txt", "Access is denied."),   # retried: same file
            (32, "Copying File C:\\s\\a\\2.txt", "in use"),
            (32, "Copying File C:\\s\\3.txt", "in use"),
            (5, "Creating Destination Directory C:\\d\\b\\", "denied"),
            (5, "Copying File C:\\elsewhere\\x.txt", "outside both folders"),
        ]
        jobs = retry_options(CopyOptions("C:\\s", "C:\\d"), errors)
        summary = sorted((j.source, j.dest, tuple(j.files), j.recurse) for j in jobs)
        self.assertEqual(summary, [
            ("C:\\s", "C:\\d", ("3.txt",), False),
            ("C:\\s\\a", "C:\\d\\a", ("1.txt", "2.txt"), False),
            ("C:\\s\\b", "C:\\d\\b", (), True),
        ])


class PauseTests(unittest.TestCase):
    def test_pause_stops_progress_and_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "src"), os.path.join(tmp, "dst")
            for d in range(20):
                for i in range(400):
                    write(os.path.join(src, str(d), f"{i}.txt"), b"p" * 200)
            r = RobocopyRun(CopyOptions(src, dst, threads=8))
            r.start()
            deadline = time.time() + 30
            while r.snapshot().processed_files < 200 and time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(r.pause())
            time.sleep(0.3)  # let robocopy's last writes reach the log
            before, t0 = r.snapshot().processed_files, r.elapsed
            time.sleep(1.0)
            self.assertEqual(r.snapshot().processed_files, before)
            self.assertAlmostEqual(r.elapsed, t0, delta=0.05)
            self.assertTrue(r.resume())
            self.assertLess(r.wait(), 8)
            self.assertEqual(r.snapshot().processed_files, 8000)

    def test_cancel_while_paused(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            for i in range(3000):
                write(os.path.join(src, f"{i % 10}", f"{i}.txt"))
            r = RobocopyRun(CopyOptions(src, os.path.join(tmp, "dst")))
            r.start()
            r.pause()
            r.cancel()
            self.assertEqual(r.wait(), -1)


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "src")
        self.dst = os.path.join(self.tmp.name, "dst")
        for i in range(30):
            write(os.path.join(self.src, "d", f"{i}.bin"), os.urandom(1000 + i))
        write(os.path.join(self.src, "node_modules", "skip.js"), b"1")
        run(CopyOptions(self.src, self.dst, exclude_dirs=["node_modules"]))

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, **kw):
        return verify_trees(self.src, self.dst, exclude_dirs=["node_modules"], **kw)

    def test_clean_copy_passes(self):
        res = self.check(compare_contents=True)
        self.assertTrue(res.ok)
        self.assertEqual(res.checked_files, 30)
        self.assertEqual(res.hashed_bytes, res.checked_bytes)

    def test_finds_problems(self):
        os.remove(os.path.join(self.dst, "d", "1.bin"))
        write(os.path.join(self.dst, "d", "2.bin"), b"short")
        with open(os.path.join(self.dst, "d", "3.bin"), "r+b") as f:  # same size, one byte changed
            f.write(b"\0" if f.read(1) != b"\0" else b"\1")
        write(os.path.join(self.dst, "extra.txt"), b"e")
        res = self.check(compare_contents=False)
        self.assertEqual(res.missing, [os.path.join("d", "1.bin")])
        self.assertEqual(res.size_differs, [os.path.join("d", "2.bin")])
        self.assertEqual(res.content_differs, [])  # sizes only
        self.assertEqual(res.extra, [])            # extras only matter after a mirror
        res = self.check(compare_contents=True, mode="mirror")
        self.assertEqual(res.content_differs, [os.path.join("d", "3.bin")])
        self.assertEqual(res.extra, ["extra.txt"])
        self.assertEqual(res.problem_count, 4)
        self.assertFalse(res.ok)

    def test_update_mode_keeps_newer_destination(self):
        p = os.path.join(self.dst, "d", "4.bin")
        write(p, b"edited later")
        future = time.time() + 3600
        os.utime(p, (future, future))
        res = self.check(mode="update")
        self.assertTrue(res.ok)
        self.assertEqual(res.newer_in_dest, 1)

    def test_cancel(self):
        cancel = threading.Event()
        cancel.set()
        res = self.check(cancel=cancel)
        self.assertTrue(res.cancelled)
        self.assertFalse(res.ok)


class ProgressTests(unittest.TestCase):
    def test_eta_takes_slower_of_files_and_bytes(self):
        # 900 files left at 100/s = 9 s; 9 GB left at 1 GB/s = 9 s; bytes slower here:
        self.assertEqual(eta_seconds(100, 1e9, 1000, 20e9, 100, 1e9), 19.0)
        self.assertEqual(eta_seconds(100, 0, 1000, 0, 100, 0), 9.0)
        self.assertIsNone(eta_seconds(0, 0, 10, 10, 0, 0))
        self.assertEqual(eta_seconds(10, 10, 10, 10, 0, 0), 0.0)

    def test_fraction(self):
        self.assertEqual(progress_fraction(50, 0, 100, 0), 0.5)
        self.assertEqual(progress_fraction(50, 100, 100, 100), 0.75)
        self.assertEqual(progress_fraction(200, 200, 100, 100), 1.0)
        self.assertEqual(progress_fraction(0, 0, 0, 0), 1.0)

    def test_rate_meter_falls_back_to_average(self):
        m = RateMeter(window=2)
        m.add(0, 0, 0)
        m.add(1, 100, 10)
        m.add(10, 100, 10)  # stalled for 9 s (e.g. one huge file)
        m.add(11, 100, 10)
        self.assertEqual(m.recent(), [0.0, 0.0])
        self.assertAlmostEqual(m.rates()[0], 100 / 11)

    def test_plural(self):
        self.assertEqual(plural(1, "file"), "1 file")
        self.assertEqual(plural(1200, "folder"), "1,200 folders")


class DriveTests(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(drives.classify(17, False), drives.NVME)
        self.assertEqual(drives.classify(11, False), drives.SSD)
        self.assertEqual(drives.classify(11, True), drives.HDD)
        self.assertEqual(drives.classify(7, False), drives.USB)   # USB enclosure with an SSD
        self.assertEqual(drives.classify(None, None, removable=True), drives.USB)
        self.assertEqual(drives.classify(None, None), drives.UNKNOWN)

    def test_slowest_side_decides(self):
        self.assertEqual(drives.slowest(drives.NVME, drives.USB), drives.USB)
        self.assertEqual(drives.slowest(drives.SSD, drives.HDD), drives.HDD)
        self.assertEqual(drives.THREADS[drives.slowest(drives.NVME, drives.NVME)], 16)

    def test_this_machine(self):
        n, route = drives.recommended_threads(tempfile.gettempdir(), tempfile.gettempdir())
        self.assertIn(n, set(drives.THREADS.values()))
        self.assertIn("same drive", route)
        self.assertEqual(drives.drive_info("\\\\server\\share\\x").kind, drives.NETWORK)
        self.assertIsNotNone(drives.free_space(os.path.join(tempfile.gettempdir(), "no", "such", "dir")))


class ShellTests(unittest.TestCase):
    def test_cli_paths_from_explorer(self):
        self.assertEqual(clean_cli_path('D:"'), "D:\\")
        self.assertEqual(clean_cli_path("C:\\x\\y"), "C:\\x\\y")
        self.assertIsNone(clean_cli_path(None))

    def test_menu_commands(self):
        entries = winutil.context_menu_entries(r"C:\Apps\RocketCopy.exe")
        commands = {key.split("\\", 2)[2]: cmd for key, _text, cmd in entries}
        self.assertEqual(commands[r"Directory\shell\RocketCopy"],
                         r'"C:\Apps\RocketCopy.exe" --source "%1"')
        self.assertEqual(commands[r"Directory\Background\shell\RocketCopyPaste"],
                         r'"C:\Apps\RocketCopy.exe" --paste "%V"')
        self.assertEqual(commands[r"Directory\shell\RocketCopyPaste"],
                         r'"C:\Apps\RocketCopy.exe" --paste "%1"')
        self.assertIn(r"Drive\shell\RocketCopyPaste", commands)

    def test_install_and_remove_in_a_scratch_key(self):
        import winreg
        saved = winutil._CLASSES
        base = r"Software\RocketCopyTest"
        winutil._CLASSES = base + r"\Classes"
        try:
            winutil.install_context_menu()
            self.assertTrue(winutil.context_menu_installed())
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                base + r"\Classes\Directory\Background\shell\RocketCopyPaste\command") as k:
                self.assertIn("--paste", winreg.QueryValueEx(k, "")[0])
            winutil.uninstall_context_menu()
            self.assertFalse(winutil.context_menu_installed())
            for key, _t, _c in winutil.context_menu_entries():
                with self.assertRaises(OSError):
                    winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)
        finally:
            winutil._CLASSES = saved
            delete_tree(base)


def delete_tree(key):
    """Delete a registry key under HKCU with everything below it."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            subs = []
            i = 0
            while True:
                try:
                    subs.append(winreg.EnumKey(k, i))
                    i += 1
                except OSError:
                    break
        for sub in subs:
            delete_tree(key + "\\" + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except OSError:
        pass


class MigrationTests(unittest.TestCase):
    """Moving over from the app's old name (ParaCopy)."""

    def setUp(self):
        import winreg
        self.winreg = winreg
        self.base = r"Software\RocketCopyMigrationTest"
        self.saved = winutil._CLASSES, winutil._OLD_KEYS
        winutil._CLASSES = self.base + r"\Classes"
        winutil._OLD_KEYS = [self.base + r"\old_folder", self.base + r"\old_background"]
        self.tmp = tempfile.mkdtemp()
        self.new_settings = os.path.join(self.tmp, "RocketCopy", "settings.json")
        self.old_settings = os.path.join(self.tmp, "ParaCopy", "settings.json")

    def tearDown(self):
        winutil._CLASSES, winutil._OLD_KEYS = self.saved
        delete_tree(self.base)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_old_settings_are_copied_once(self):
        self._write(self.old_settings, '{"mode": "mirror"}')
        winutil.migrate_from_old_name(self.new_settings)
        with open(self.new_settings, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"mode": "mirror"}')
        # An existing new settings file is never overwritten.
        self._write(self.old_settings, '{"mode": "copy"}')
        winutil.migrate_from_old_name(self.new_settings)
        with open(self.new_settings, encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"mode": "mirror"}')

    def test_nothing_to_migrate(self):
        winutil.migrate_from_old_name(self.new_settings)
        self.assertFalse(os.path.exists(self.new_settings))
        self.assertFalse(winutil.context_menu_installed())

    def test_old_menu_is_replaced(self):
        for key in winutil._OLD_KEYS:
            with self.winreg.CreateKey(self.winreg.HKEY_CURRENT_USER, key + r"\command") as k:
                self.winreg.SetValueEx(k, "", 0, self.winreg.REG_SZ, "old.exe")
        winutil.migrate_from_old_name(self.new_settings)
        self.assertTrue(winutil.context_menu_installed())
        for key in winutil._OLD_KEYS:
            with self.assertRaises(OSError):
                self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, key)


class PlatformTests(unittest.TestCase):
    def test_refuses_to_start_off_windows(self):
        from unittest import mock
        from rocketcopy import gui
        with mock.patch.object(gui.sys, "platform", "linux"), \
                mock.patch.object(gui.tk, "Tk", side_effect=gui.tk.TclError("no display")), \
                mock.patch("sys.stderr"):
            with self.assertRaises(SystemExit) as cm:
                gui.main([])
        self.assertEqual(cm.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
