"""Paste with RocketCopy, and installing/uninstalling (in a scratch area only:
a temporary folder and HKCU\\Software\\RocketCopyTest)."""
import ctypes
import os
import shutil
import tempfile
import unittest
from unittest import mock

from rocketcopy import install, winutil
from rocketcopy.engine import CopyOptions, RetryJob, build_args
from rocketcopy.paste import describe_items, do_renames, files_from_hdrop, plan_paste
from tests.test_features import delete_tree


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def tree(root):
    out = []
    for d, _dirs, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(d, f), root))
    return sorted(out)


class ClipboardFormatTests(unittest.TestCase):
    def test_reads_the_file_list_format(self):
        """Build the same structure Explorer puts on the clipboard (DROPFILES
        followed by a double-NUL-terminated list of wide strings) and read it."""
        paths = [r"C:\one\a.txt", r"D:\two folder\b"]
        data = ("\0".join(paths) + "\0\0").encode("utf-16-le")
        header = (20).to_bytes(4, "little") + bytes(12) + (1).to_bytes(4, "little")  # fWide=1
        k32 = ctypes.windll.kernel32
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        k32.GlobalFree.argtypes = [ctypes.c_void_p]
        h = k32.GlobalAlloc(0x0042, len(header) + len(data))  # GHND
        p = k32.GlobalLock(h)
        ctypes.memmove(p, header + data, len(header) + len(data))
        k32.GlobalUnlock(h)
        try:
            self.assertEqual(files_from_hdrop(h), paths)
        finally:
            k32.GlobalFree(h)


class PastePlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.src = os.path.join(self.tmp, "src")
        self.dst = os.path.join(self.tmp, "dst")
        write(os.path.join(self.src, "Album", "a.jpg"), b"aa")
        write(os.path.join(self.src, "Album", "sub", "b.jpg"), b"bbb")
        write(os.path.join(self.src, "notes.txt"), b"n")
        write(os.path.join(self.src, "todo.txt"), b"t")
        os.makedirs(self.dst)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def items(self):
        return [os.path.join(self.src, n) for n in ("Album", "notes.txt", "todo.txt")]

    def test_move_flags(self):
        self.assertIn("/MOVE", build_args(CopyOptions("C:\\a", "C:\\b", move=True)))
        a = build_args(CopyOptions("C:\\a", "C:\\b", files=["x"], recurse=False, move=True))
        self.assertIn("/MOV", a)
        self.assertNotIn("/MOVE", a)

    def test_plan_groups_files_and_keeps_folder_names(self):
        plan = plan_paste(self.items(), self.dst, move=False)
        self.assertEqual(len(plan.jobs), 2)
        folder, files = plan.jobs
        self.assertEqual(folder.dest, os.path.join(self.dst, "Album"))
        self.assertEqual((files.source, files.files, files.recurse),
                         (self.src, ["notes.txt", "todo.txt"], False))

    def test_skips_what_cannot_be_pasted(self):
        inside = os.path.join(self.src, "Album", "sub")
        plan = plan_paste([os.path.join(self.src, "Album"), os.path.join(self.tmp, "gone")], inside,
                          move=False)
        self.assertEqual(plan.jobs, [])
        reasons = [r for _p, r in plan.skipped]
        self.assertIn("is the destination folder or contains it", reasons)
        self.assertIn("no longer exists", reasons)
        plan = plan_paste([os.path.join(self.src, "notes.txt")], self.src, move=False)
        self.assertEqual(plan.skipped[0][1], "is already in this folder")

    def test_copy_paste_end_to_end(self):
        plan = plan_paste(self.items(), self.dst, move=False, threads=4)
        job = RetryJob(plan.jobs)
        job.start()
        self.assertLess(job.wait(), 8)
        self.assertEqual(tree(self.dst), ["Album\\a.jpg", "Album\\sub\\b.jpg", "notes.txt", "todo.txt"])
        self.assertEqual(len(tree(self.src)), 4)  # copy leaves the originals

    def test_cut_paste_on_same_drive_is_instant_rename(self):
        plan = plan_paste(self.items(), self.dst, move=True)
        self.assertEqual((len(plan.renames), plan.jobs), (3, []))
        done, failed = do_renames(plan)
        self.assertEqual((len(done), failed), (3, []))
        self.assertEqual(tree(self.dst), ["Album\\a.jpg", "Album\\sub\\b.jpg", "notes.txt", "todo.txt"])
        self.assertEqual(tree(self.src), [])

    def test_cut_paste_merging_into_existing_folder_uses_robocopy(self):
        write(os.path.join(self.dst, "Album", "old.jpg"), b"o")
        plan = plan_paste([os.path.join(self.src, "Album")], self.dst, move=True, threads=4)
        self.assertEqual((plan.renames, len(plan.jobs)), ([], 1))
        job = RetryJob(plan.jobs)
        job.start()
        self.assertLess(job.wait(), 8)
        self.assertEqual(tree(os.path.join(self.dst, "Album")), ["a.jpg", "old.jpg", "sub\\b.jpg"])
        self.assertFalse(os.path.exists(os.path.join(self.src, "Album")))

    def test_names(self):
        self.assertEqual(describe_items([r"C:\x\report.docx"]), "\u201creport.docx\u201d")
        self.assertEqual(describe_items(["a", "b", "c"]), "3 items")
        plan = plan_paste(["D:\\"], self.dst, move=False) if os.path.exists("D:\\") else None
        if plan and plan.jobs:
            self.assertEqual(plan.jobs[0].dest, os.path.join(self.dst, "D"))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"ROCKETCOPY_TEST_ROOT": self.tmp})
        self.env.start()
        self.payload = os.path.join(self.tmp, "payload", "RocketCopy.exe")
        write(self.payload, b"MZ fake program")
        self.loc = install.default_locations()

    def tearDown(self):
        self.env.stop()
        delete_tree(r"Software\RocketCopyTest")
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_locations_stay_in_the_scratch_area(self):
        self.assertTrue(self.loc.install_dir.startswith(self.tmp))
        self.assertTrue(self.loc.uninstall_key.startswith(r"Software\RocketCopyTest"))
        self.assertTrue(self.loc.classes.startswith(r"Software\RocketCopyTest"))

    def test_install_dir_is_always_our_own_folder(self):
        self.assertEqual(install.normalize_install_dir(r"D:\Tools"), r"D:\Tools\RocketCopy")
        self.assertEqual(install.normalize_install_dir(r"D:\Tools\RocketCopy"), r"D:\Tools\RocketCopy")

    def test_install_then_uninstall_leaves_nothing(self):
        import winreg
        exe = install.install(self.payload, self.loc, desktop=True, context_menu=True)
        self.assertTrue(os.path.isfile(exe))
        for link in self.loc.shortcuts:
            self.assertTrue(os.path.isfile(link), link)
        info = install.installed_info(self.loc)
        self.assertEqual(info["InstallLocation"], self.loc.install_dir)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.loc.uninstall_key) as k:
            self.assertEqual(winreg.QueryValueEx(k, "UninstallString")[0], f'"{exe}" --uninstall')
        paste_key = self.loc.classes + r"\Directory\Background\shell\RocketCopyPaste\command"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, paste_key) as k:
            self.assertEqual(winreg.QueryValueEx(k, "")[0], f'"{exe}" --paste "%V"')

        # Upgrade without the desktop shortcut removes it.
        install.install(self.payload, self.loc, desktop=False)
        self.assertFalse(os.path.exists(self.loc.shortcuts[1]))

        install.uninstall(install.default_locations())
        self.assertFalse(os.path.exists(self.loc.install_dir))
        for link in self.loc.shortcuts:
            self.assertFalse(os.path.exists(link))
        self.assertIsNone(install.installed_info(self.loc))
        for key, _t, _c in install._with_classes(self.loc, winutil.context_menu_entries):
            with self.assertRaises(OSError):
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, key)

    def test_uninstall_never_deletes_other_files(self):
        install.install(self.payload, self.loc)
        other = os.path.join(self.loc.install_dir, "my notes.txt")
        write(other, b"keep me")
        install.uninstall(install.default_locations())
        self.assertTrue(os.path.exists(other))
        self.assertFalse(os.path.exists(self.loc.exe))


if __name__ == "__main__":
    unittest.main()
